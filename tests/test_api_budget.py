"""Offline API budget and cooldown regression tests."""

import os
import tempfile
import unittest

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import infrastructure.api_budget as budget


NOW = datetime.fromisoformat(
    "2026-12-01T12:00:00-05:00"
)


class APIBudgetTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        patcher = patch.object(
            budget,
            "DB_PATH",
            Path(temp.name) / "budget.sqlite3",
        )

        patcher.start()
        self.addCleanup(patcher.stop)

        patcher = patch.dict(os.environ, {
            "FANTASY_GM_BUDGET_YAHOO": "3",
            "FANTASY_GM_BUDGET_NHL": "5",
            "FANTASY_GM_BUDGET_YAHOO_AUTH": "2",
            "FANTASY_GM_BUDGET_GOALIE": "2",
        })

        patcher.start()
        self.addCleanup(patcher.stop)

    def row(self, provider, now=NOW):
        return next(
            row for row in budget.summary(now)["providers"]
            if row["provider"] == provider
        )

    def test_missing_database(self):
        result = budget.summary(NOW)

        self.assertFalse(result["initialized"])
        self.assertFalse(budget.DB_PATH.exists())

    def test_reservation_counted(self):
        result = budget.reserve("yahoo", NOW)

        self.assertEqual(result["reserved"], 1)
        self.assertEqual(result["remaining"], 2)

    def test_exact_budget_allowed(self):
        for _ in range(3):
            budget.reserve("yahoo", NOW)

        self.assertEqual(
            self.row("yahoo")["remaining"], 0
        )

    def test_exhausted_budget_rejected(self):
        for _ in range(3):
            budget.reserve("yahoo", NOW)

        with self.assertRaises(budget.BudgetExceeded):
            budget.reserve("yahoo", NOW)

        self.assertEqual(
            self.row("yahoo")["reserved"], 3
        )

    def test_provider_separation(self):
        budget.reserve("yahoo", NOW)
        budget.reserve("nhl", NOW)
        budget.reserve("nhl", NOW)

        self.assertEqual(
            self.row("yahoo")["reserved"], 1
        )

        self.assertEqual(
            self.row("nhl")["reserved"], 2
        )

    def test_next_day_budget_resets(self):
        budget.reserve("yahoo", NOW)

        tomorrow = NOW + timedelta(days=1)

        self.assertEqual(
            self.row("yahoo", tomorrow)["reserved"],
            0,
        )

    def test_unknown_provider_rejected(self):
        with self.assertRaises(ValueError):
            budget.reserve("unknown", NOW)

    def test_zero_budget_blocks_requests(self):
        with patch.dict(os.environ, {
            "FANTASY_GM_BUDGET_NHL": "0",
        }):
            with self.assertRaises(
                budget.BudgetExceeded
            ):
                budget.reserve("nhl", NOW)

    def test_negative_budget_rejected(self):
        with patch.dict(os.environ, {
            "FANTASY_GM_BUDGET_NHL": "-1",
        }):
            with self.assertRaises(ValueError):
                budget.reserve("nhl", NOW)

    def test_default_cooldown(self):
        budget.impose_cooldown("nhl", now=NOW)

        self.assertTrue(
            self.row("nhl")["cooldown_active"]
        )

        with self.assertRaises(
            budget.ProviderCooldown
        ):
            budget.reserve("nhl", NOW)

    def test_retry_after_seconds(self):
        self.assertEqual(
            budget.retry_after_seconds("1800", NOW),
            1800,
        )

    def test_minimum_cooldown(self):
        self.assertEqual(
            budget.retry_after_seconds("10", NOW),
            900,
        )

    def test_invalid_retry_after(self):
        for value in (
            None, "invalid", "-1", "nan", "inf"
        ):
            with self.subTest(value=value):
                self.assertEqual(
                    budget.retry_after_seconds(
                        value, NOW
                    ),
                    900,
                )

    def test_retry_after_http_date(self):
        from email.utils import format_datetime

        until = NOW + timedelta(hours=1)

        self.assertEqual(
            budget.retry_after_seconds(
                format_datetime(until),
                NOW,
            ),
            3600,
        )

    def test_cooldown_expires(self):
        budget.impose_cooldown("nhl", now=NOW)

        later = NOW + timedelta(minutes=16)

        self.assertFalse(
            self.row("nhl", later)["cooldown_active"]
        )

        budget.reserve("nhl", later)

    def test_cooldown_not_shortened(self):
        first = budget.impose_cooldown(
            "nhl", "3600", NOW
        )

        second = budget.impose_cooldown(
            "nhl", "900", NOW
        )

        self.assertEqual(first, second)

    def test_blocked_call_not_reserved(self):
        budget.impose_cooldown("nhl", now=NOW)

        with self.assertRaises(
            budget.ProviderCooldown
        ):
            budget.reserve("nhl", NOW)

        self.assertEqual(
            self.row("nhl")["reserved"], 0
        )

    def test_cooldown_survives_midnight(self):
        late = NOW.replace(hour=23, minute=55)

        budget.impose_cooldown(
            "nhl", "3600", late
        )

        tomorrow = late + timedelta(minutes=10)

        with self.assertRaises(
            budget.ProviderCooldown
        ):
            budget.reserve("nhl", tomorrow)

    def test_success_does_not_create_cooldown(self):
        response = SimpleNamespace(
            status_code=200,
            headers={},
        )

        self.assertIsNone(
            budget.observe_response("nhl", response)
        )

    def test_http_429_creates_cooldown(self):
        response = SimpleNamespace(
            status_code=429,
            headers={"Retry-After": "1800"},
        )

        with patch.object(
            budget, "utc_now", return_value=NOW
        ):
            budget.observe_response("nhl", response)

        self.assertTrue(
            self.row("nhl")["cooldown_active"]
        )

    def test_concurrent_reservations_atomic(self):
        def attempt(_):
            try:
                budget.reserve("nhl", NOW)
                return True
            except budget.BudgetExceeded:
                return False

        with ThreadPoolExecutor(
            max_workers=8
        ) as executor:
            results = list(
                executor.map(attempt, range(20))
            )

        self.assertEqual(sum(results), 5)

        self.assertEqual(
            self.row("nhl")["reserved"], 5
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
