"""Offline pre-game automation tests."""

import tempfile
import unittest

from contextlib import nullcontext
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import automation.gm_pregame as pregame
import automation.goalie_refresh_history as history


NOW = datetime.fromisoformat(
    "2026-12-01T18:00:00-05:00"
)

DAY = NOW.date().isoformat()


class GMPreGameTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        self.root = Path(temp.name)

        self.goalie = {
            "player_key": "goalie-a",
            "name": "Test Goalie",
            "team": "DET",
            "current": "G",
            "has_game": True,
            "locked": False,
            "unavailable": False,
            "start_time": "07:00 PM",
            "starter_status": "EXPECTED STARTER",
            "externally_confirmed": False,
            "stale": False,
            "generated_at": NOW.isoformat(),
        }

        self.snapshot = {
            "date": DAY,
            "generated_at": NOW.isoformat(),
            "goalies": [self.goalie],
        }

        patches = [
            patch.object(
                history,
                "DB_PATH",
                self.root / "history.sqlite3",
            ),
            patch.object(
                pregame,
                "DATA",
                self.root,
            ),
            patch.object(
                pregame,
                "load_snapshot",
                return_value=self.snapshot,
            ),
            patch.object(
                pregame,
                "refresh_lock",
                side_effect=nullcontext,
            ),
            patch.object(
                pregame,
                "ensure_clear",
            ),
        ]

        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def inspect(self):
        return pregame.inspect(NOW)

    def test_due_goalie_identified(self):
        result = self.inspect()

        self.assertEqual(result["decision"], "REFRESH")
        self.assertEqual(len(result["candidates"]), 1)

    def test_dry_run_never_reserves_attempt(self):
        self.inspect()

        self.assertFalse(history.DB_PATH.exists())

    def test_network_execution_disabled(self):
        result = self.inspect()

        self.assertFalse(
            result["network_execution_enabled"]
        )

    def test_automatic_transactions_disabled(self):
        result = self.inspect()

        self.assertFalse(
            result["automatic_transactions"]
        )

    def test_no_game_skipped(self):
        self.goalie["has_game"] = False

        self.assertEqual(
            self.inspect()["decision"], "SKIP"
        )

    def test_confirmed_goalie_skipped(self):
        self.goalie.update({
            "starter_status": "CONFIRMED STARTER",
            "externally_confirmed": True,
        })

        self.assertEqual(
            self.inspect()["decision"], "SKIP"
        )

    def test_previous_attempt_skipped(self):
        result = self.inspect()

        history.reserve(
            DAY,
            result["candidates"],
            now=NOW,
        )

        result = self.inspect()

        self.assertEqual(result["decision"], "SKIP")
        self.assertEqual(
            result["reason"], "ALREADY_ATTEMPTED"
        )

    def test_daily_limit_skipped(self):
        candidate = self.inspect()["candidates"][0]

        for index in range(4):
            row = dict(candidate)
            row["player_key"] = str(index)

            history.reserve(
                DAY,
                [row],
                now=NOW,
            )

        result = self.inspect()

        self.assertEqual(result["decision"], "SKIP")
        self.assertEqual(
            result["reason"], "DAILY_LIMIT_REACHED"
        )

    def test_missing_snapshot_blocks(self):
        pregame.load_snapshot.return_value = None

        result = self.inspect()

        self.assertEqual(result["decision"], "BLOCK")

    def test_recovery_guard_blocks_inspection(self):
        pregame.ensure_clear.side_effect = RuntimeError(
            "Unresolved recovery state"
        )

        with self.assertRaises(RuntimeError):
            self.inspect()

        pregame.load_snapshot.assert_not_called()

    def test_history_storage_failure_propagates(self):
        with patch.object(
            pregame,
            "summary",
            side_effect=OSError("Storage unavailable"),
        ):
            with self.assertRaises(OSError):
                self.inspect()

    def test_naive_timestamp_rejected(self):
        with self.assertRaises(ValueError):
            pregame.inspect(NOW.replace(tzinfo=None))


if __name__ == "__main__":
    unittest.main(verbosity=2)