"""Offline goalie verification history tests."""

import tempfile
import unittest

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import automation.goalie_refresh_history as history


NOW = datetime.fromisoformat(
    "2026-12-01T18:00:00-05:00"
)

DAY = NOW.date().isoformat()


class GoalieRefreshHistoryTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        patcher = patch.object(
            history,
            "DB_PATH",
            Path(temp.name) / "history.sqlite3",
        )

        patcher.start()
        self.addCleanup(patcher.stop)

    def candidate(self, key="goalie-a"):
        return {
            "player_key": key,
            "decision": "REFRESH",
            "game_start": (
                "2026-12-01T19:00:00-05:00"
            ),
            "window": "INITIAL",
        }

    def reserve(self, rows=None, now=NOW):
        if rows is None:
            rows = [self.candidate()]

        return history.reserve(
            DAY,
            rows,
            now=now,
        )

    def test_empty_history(self):
        result = history.summary(DAY)

        self.assertEqual(result["attempts_used"], 0)
        self.assertEqual(result["attempts_remaining"], 4)

    def test_first_attempt_allowed(self):
        result = self.reserve()

        self.assertTrue(result["allowed"])
        self.assertIsNotNone(result["attempt_id"])

    def test_duplicate_window_blocked(self):
        self.reserve()

        result = self.reserve()

        self.assertFalse(result["allowed"])
        self.assertEqual(
            result["reason"], "ALREADY_ATTEMPTED"
        )

    def test_final_window_allowed(self):
        self.reserve()

        row = self.candidate()
        row["window"] = "FINAL"

        result = self.reserve(
            [row],
            NOW + timedelta(minutes=35),
        )

        self.assertTrue(result["allowed"])

    def test_multiple_goalies_batched(self):
        result = self.reserve([
            self.candidate("a"),
            self.candidate("b"),
            self.candidate("c"),
        ])

        self.assertEqual(len(result["candidates"]), 3)

        self.assertEqual(
            history.summary(DAY)["attempts_used"], 1
        )

    def test_duplicate_candidates_deduplicated(self):
        row = self.candidate()

        result = self.reserve([row, dict(row)])

        self.assertEqual(len(result["candidates"]), 1)

    def test_daily_limit_enforced(self):
        for i in range(4):
            result = self.reserve([
                self.candidate(str(i))
            ])

            self.assertTrue(result["allowed"])

        result = self.reserve([
            self.candidate("extra")
        ])

        self.assertFalse(result["allowed"])

        self.assertEqual(
            result["reason"], "DAILY_LIMIT_REACHED"
        )

    def test_failed_attempt_remains_consumed(self):
        result = self.reserve()

        history.finish(
            result["attempt_id"], "FAILED"
        )

        self.assertFalse(self.reserve()["allowed"])

    def test_reserved_attempt_survives_restart(self):
        self.reserve()

        result = history.summary(DAY)

        self.assertEqual(
            result["attempts"][0]["outcome"],
            "RESERVED",
        )

        self.assertFalse(self.reserve()["allowed"])

    def test_successful_outcome_persisted(self):
        result = self.reserve()

        history.finish(
            result["attempt_id"], "SUCCESS"
        )

        self.assertEqual(
            history.summary(DAY)["attempts"][0]["outcome"],
            "SUCCESS",
        )

    def test_partial_outcome_persisted(self):
        result = self.reserve()

        history.finish(
            result["attempt_id"], "PARTIAL"
        )

        self.assertEqual(
            history.summary(DAY)["attempts"][0]["outcome"],
            "PARTIAL",
        )

    def test_no_candidates_no_database(self):
        result = self.reserve([])

        self.assertFalse(result["allowed"])
        self.assertFalse(history.DB_PATH.exists())

    def test_invalid_window_rejected(self):
        row = self.candidate()
        row["window"] = "INVALID"

        with self.assertRaises(ValueError):
            self.reserve([row])

    def test_ineligible_candidate_rejected(self):
        row = self.candidate()
        row["decision"] = "SKIP"

        with self.assertRaises(ValueError):
            self.reserve([row])

    def test_wrong_date_rejected(self):
        with self.assertRaises(ValueError):
            history.reserve(
                "2026-11-30",
                [self.candidate()],
                now=NOW,
            )

    def test_invalid_outcome_rejected(self):
        result = self.reserve()

        with self.assertRaises(ValueError):
            history.finish(
                result["attempt_id"], "UNKNOWN"
            )

    def test_finalized_attempt_cannot_be_rewritten(self):
        result = self.reserve()

        history.finish(
            result["attempt_id"], "SUCCESS"
        )

        with self.assertRaises(RuntimeError):
            history.finish(
                result["attempt_id"], "FAILED"
            )

    def test_started_game_rejected(self):
        with self.assertRaises(ValueError):
            self.reserve(
                now=NOW + timedelta(minutes=61)
            )

    def test_outside_window_rejected(self):
        with self.assertRaises(ValueError):
            self.reserve(
                now=NOW - timedelta(hours=2)
            )

    def test_concurrent_reservations_atomic(self):
        def attempt(_):
            return self.reserve()["allowed"]

        with ThreadPoolExecutor(
            max_workers=8
        ) as executor:
            results = list(
                executor.map(attempt, range(20))
            )

        self.assertEqual(sum(results), 1)

    def test_next_day_has_separate_budget(self):
        self.reserve()

        result = history.summary("2026-12-02")

        self.assertEqual(result["attempts_used"], 0)
        self.assertEqual(result["attempts_remaining"], 4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
