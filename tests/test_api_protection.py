"""Offline API protection integration tests."""

import os
import tempfile
import unittest

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, AsyncMock, patch

import infrastructure.api_budget as budget
import infrastructure.api_monitor as monitor
import infrastructure.api_protection as protection


class APIProtectionTests(unittest.IsolatedAsyncioTestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        root = Path(temp.name)

        for module, path in (
            (budget, root / "budget.sqlite3"),
            (monitor, root / "usage.sqlite3"),
        ):
            patcher = patch.object(
                module, "DB_PATH", path
            )

            patcher.start()
            self.addCleanup(patcher.stop)

        patcher = patch.dict(os.environ, {
            "FANTASY_GM_API_PROTECTION": "1",
            "FANTASY_GM_BUDGET_NHL": "2",
            "FANTASY_GM_BUDGET_GOALIE": "1",
        })

        patcher.start()
        self.addCleanup(patcher.stop)

    def row(self, provider):
        return next(
            row for row in budget.summary()["providers"]
            if row["provider"] == provider
        )

    def response(self, status=200):
        return SimpleNamespace(
            status_code=status,
            headers={},
        )

    def call(self, fetch):
        return monitor.monitored_call(
            "nhl",
            "test_request",
            "GET",
            fetch,
        )

    def test_disabled_protection_preserves_behavior(self):
        with patch.dict(os.environ, {
            "FANTASY_GM_API_PROTECTION": "0",
        }):
            fetch = Mock(return_value=self.response())

            self.call(fetch)

            fetch.assert_called_once()
            self.assertFalse(budget.DB_PATH.exists())

    def test_invalid_configuration_rejected(self):
        with patch.dict(os.environ, {
            "FANTASY_GM_API_PROTECTION": "invalid",
        }):
            with self.assertRaises(ValueError):
                protection.enabled()

    def test_allowed_request_reserved(self):
        fetch = Mock(return_value=self.response())

        self.call(fetch)

        fetch.assert_called_once()

        self.assertEqual(
            self.row("nhl")["reserved"], 1
        )

    def test_budget_exhaustion_blocks_provider(self):
        fetch = Mock(return_value=self.response())

        self.call(fetch)
        self.call(fetch)

        with self.assertRaises(budget.BudgetExceeded):
            self.call(fetch)

        self.assertEqual(fetch.call_count, 2)

    def test_blocked_request_not_counted_as_http_call(self):
        fetch = Mock(return_value=self.response())

        self.call(fetch)
        self.call(fetch)

        with self.assertRaises(budget.BudgetExceeded):
            self.call(fetch)

        self.assertEqual(
            monitor.usage_summary()["total_calls"],
            2,
        )

    def test_transport_failure_consumes_reservation(self):
        fetch = Mock(
            side_effect=RuntimeError("Provider unavailable")
        )

        with self.assertRaises(RuntimeError):
            self.call(fetch)

        self.assertEqual(
            self.row("nhl")["reserved"], 1
        )

    def test_rate_limit_creates_cooldown(self):
        fetch = Mock(
            return_value=self.response(429)
        )

        response = self.call(fetch)

        self.assertEqual(response.status_code, 429)

        self.assertTrue(
            self.row("nhl")["cooldown_active"]
        )

    def test_cooldown_blocks_provider(self):
        budget.impose_cooldown("nhl")

        fetch = Mock(return_value=self.response())

        with self.assertRaises(budget.ProviderCooldown):
            self.call(fetch)

        fetch.assert_not_called()

    def test_success_preserves_response(self):
        response = self.response()

        fetch = Mock(return_value=response)

        self.assertIs(self.call(fetch), response)

    def test_http_exception_creates_cooldown(self):
        error = RuntimeError("HTTP 429")
        error.response = self.response(429)

        fetch = Mock(side_effect=error)

        with self.assertRaises(RuntimeError):
            self.call(fetch)

        self.assertTrue(
            self.row("nhl")["cooldown_active"]
        )

    async def test_async_operation_reserved(self):
        fetch = AsyncMock(return_value={"games": []})

        await monitor.monitored_async_call(
            "goalie",
            "starting_goalies",
            fetch,
        )

        fetch.assert_awaited_once()

        self.assertEqual(
            self.row("goalie")["reserved"], 1
        )

    async def test_async_budget_blocks_provider(self):
        fetch = AsyncMock(return_value={"games": []})

        await monitor.monitored_async_call(
            "goalie",
            "starting_goalies",
            fetch,
        )

        with self.assertRaises(budget.BudgetExceeded):
            await monitor.monitored_async_call(
                "goalie",
                "starting_goalies",
                fetch,
            )

        fetch.assert_awaited_once()

    async def test_async_cooldown_blocks_provider(self):
        budget.impose_cooldown("goalie")

        fetch = AsyncMock(return_value={})

        with self.assertRaises(budget.ProviderCooldown):
            await monitor.monitored_async_call(
                "goalie",
                "starting_goalies",
                fetch,
            )

        fetch.assert_not_awaited()


    async def test_async_http_429_creates_cooldown(self):
        error = RuntimeError("Provider rate limited")
        error.response = self.response(429)

        fetch = AsyncMock(side_effect=error)

        with self.assertRaises(RuntimeError):
            await monitor.monitored_async_call(
                "goalie",
                "starting_goalies",
                fetch,
            )

        self.assertTrue(
            self.row("goalie")["cooldown_active"]
        )

        self.assertEqual(
            monitor.usage_summary()["rate_limited_calls"],
            1,
        )

    def test_cooldown_write_failure_preserves_status(self):
        import sqlite3

        fetch = Mock(return_value=self.response(429))

        with patch.object(
            monitor,
            "after_response",
            side_effect=sqlite3.Error("Simulated failure"),
        ):
            with self.assertRaises(sqlite3.Error):
                self.call(fetch)

        rows = monitor.recent_requests()

        self.assertEqual(rows[0]["status_code"], 429)

        self.assertEqual(
            self.row("nhl")["reserved"], 1
        )

    def test_http_exception_survives_cooldown_failure(self):
        import sqlite3

        error = RuntimeError("Original provider failure")
        error.response = self.response(429)

        fetch = Mock(side_effect=error)

        with patch.object(
            monitor,
            "after_response",
            side_effect=sqlite3.Error("Simulated failure"),
        ):
            with self.assertRaisesRegex(
                RuntimeError,
                "Original provider failure",
            ):
                self.call(fetch)

        self.assertEqual(
            monitor.recent_requests()[0]["status_code"],
            429,
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
