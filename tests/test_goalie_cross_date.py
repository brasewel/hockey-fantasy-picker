"""Cross-date goalie verification regression tests."""

import tempfile
import unittest

from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import automation.goalie_refresh_history as history


NOW = datetime.fromisoformat(
    "2026-12-01T18:00:00-05:00"
)


class GoalieCrossDateTests(unittest.TestCase):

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

    def candidate(self, now=NOW):
        return {
            "player_key": "goalie-a",
            "decision": "REFRESH",
            "nhl_game_id": 2026020456,
            "game_start": (
                now + timedelta(hours=1)
            ).isoformat(),
            "window": "INITIAL",
        }

    def reserve(self, row, now=NOW):
        return history.reserve(
            now.date().isoformat(),
            [row],
            now=now,
        )

    def test_rescheduled_game_blocked_next_day(self):
        first = self.reserve(self.candidate())
        self.assertTrue(first["allowed"])

        later = NOW + timedelta(days=1)

        second = self.reserve(
            self.candidate(later),
            later,
        )

        self.assertFalse(second["allowed"])
        self.assertEqual(
            second["reason"],
            "ALREADY_ATTEMPTED",
        )

    def test_duplicate_does_not_consume_new_day_budget(self):
        self.reserve(self.candidate())

        later = NOW + timedelta(days=1)

        self.reserve(self.candidate(later), later)

        result = history.summary(
            later.date().isoformat()
        )

        self.assertEqual(result["attempts_used"], 0)
        self.assertEqual(result["attempts_remaining"], 4)

    def test_different_game_allowed_next_day(self):
        self.reserve(self.candidate())

        later = NOW + timedelta(days=1)
        row = self.candidate(later)

        row["nhl_game_id"] = 2026020457

        result = self.reserve(row, later)

        self.assertTrue(result["allowed"])

    def test_final_window_remains_available(self):
        self.reserve(self.candidate())

        later = NOW + timedelta(days=1)
        row = self.candidate(later)

        row["window"] = "FINAL"

        result = self.reserve(
            row,
            later + timedelta(minutes=35),
        )

        self.assertTrue(result["allowed"])

    def test_read_only_lookup_across_dates(self):
        self.reserve(self.candidate())

        later = NOW + timedelta(days=1)

        self.assertTrue(
            history.already_attempted(
                later.date().isoformat(),
                self.candidate(later),
            )
        )

    def test_missing_database_lookup_is_read_only(self):
        self.assertFalse(
            history.already_attempted(
                NOW.date().isoformat(),
                self.candidate(),
            )
        )

        self.assertFalse(history.DB_PATH.exists())

    def test_legacy_identity_remains_date_specific(self):
        first = self.candidate()
        del first["nhl_game_id"]

        self.reserve(first)

        later = NOW + timedelta(days=1)
        second = self.candidate(later)

        del second["nhl_game_id"]

        result = self.reserve(second, later)

        self.assertTrue(result["allowed"])


if __name__ == "__main__":
    unittest.main(verbosity=2)