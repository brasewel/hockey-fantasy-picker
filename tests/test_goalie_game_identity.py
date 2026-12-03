"""Offline authoritative goalie game identity tests."""

import tempfile
import unittest

from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import automation.goalie_refresh_policy as policy
import automation.goalie_refresh_history as history


NOW = datetime.fromisoformat(
    "2026-12-01T18:00:00-05:00"
)

DAY = NOW.date().isoformat()


class GoalieGameIdentityTests(unittest.TestCase):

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

        self.goalie = {
            "player_key": "goalie-a",
            "name": "Test Goalie",
            "team": "DET",
            "current": "G",
            "has_game": True,
            "locked": False,
            "unavailable": False,
            "start_time": "07:00 PM",
            "game_start_utc": "2026-12-02T00:00:00Z",
            "nhl_game_id": 2026020456,
            "starter_status": "EXPECTED STARTER",
            "externally_confirmed": False,
            "stale": False,
            "generated_at": NOW.isoformat(),
        }

    def evaluate(self, now=NOW):
        return policy.evaluate_goalie(
            self.goalie,
            DAY,
            now,
        )

    def test_authoritative_timestamp_used(self):
        result = self.evaluate()

        self.assertTrue(
            result["authoritative_game_time"]
        )

        self.assertEqual(
            result["minutes_to_start"], 60
        )

    def test_authoritative_timestamp_overrides_display(self):
        self.goalie["start_time"] = "11:00 PM"

        result = self.evaluate()

        self.assertEqual(
            result["minutes_to_start"], 60
        )

    def test_game_identity_preserved(self):
        result = self.evaluate()

        self.assertEqual(
            result["nhl_game_id"], 2026020456
        )

    def test_invalid_authoritative_timestamp_blocks(self):
        self.goalie["game_start_utc"] = "invalid"

        self.assertEqual(
            self.evaluate()["decision"], "BLOCK"
        )

    def test_naive_authoritative_timestamp_blocks(self):
        self.goalie["game_start_utc"] = (
            "2026-12-01T19:00:00"
        )

        self.assertEqual(
            self.evaluate()["decision"], "BLOCK"
        )

    def test_wrong_local_game_date_blocks(self):
        self.goalie["game_start_utc"] = (
            "2026-12-03T00:00:00Z"
        )

        self.assertEqual(
            self.evaluate()["decision"], "BLOCK"
        )

    def test_legacy_snapshot_supported(self):
        del self.goalie["game_start_utc"]
        del self.goalie["nhl_game_id"]

        result = self.evaluate()

        self.assertEqual(result["decision"], "REFRESH")
        self.assertFalse(
            result["authoritative_game_time"]
        )

    def test_rescheduled_game_not_attempted_twice(self):
        first = self.evaluate()

        result = history.reserve(
            DAY, [first], now=NOW
        )

        self.assertTrue(result["allowed"])

        self.goalie["game_start_utc"] = (
            "2026-12-02T00:30:00Z"
        )

        second = self.evaluate()

        result = history.reserve(
            DAY, [second], now=NOW
        )

        self.assertFalse(result["allowed"])
        self.assertEqual(
            result["reason"], "ALREADY_ATTEMPTED"
        )

    def test_different_game_identity_allowed(self):
        history.reserve(
            DAY, [self.evaluate()], now=NOW
        )

        self.goalie["nhl_game_id"] = 2026020457

        result = history.reserve(
            DAY, [self.evaluate()], now=NOW
        )

        self.assertTrue(result["allowed"])

    def test_final_window_remains_independent(self):
        history.reserve(
            DAY, [self.evaluate()], now=NOW
        )

        later = NOW + timedelta(minutes=35)

        result = history.reserve(
            DAY,
            [self.evaluate(later)],
            now=later,
        )

        self.assertTrue(result["allowed"])

    def test_numeric_and_string_identity_equivalent(self):
        first = self.evaluate()

        history.reserve(
            DAY, [first], now=NOW
        )

        self.goalie["nhl_game_id"] = "2026020456"

        result = history.reserve(
            DAY, [self.evaluate()], now=NOW
        )

        self.assertFalse(result["allowed"])

    def test_invalid_game_identity_rejected(self):
        self.goalie["nhl_game_id"] = "invalid"

        with self.assertRaises(ValueError):
            history.reserve(
                DAY, [self.evaluate()], now=NOW
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)