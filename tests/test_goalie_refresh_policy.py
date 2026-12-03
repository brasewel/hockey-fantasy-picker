"""Offline schedule-aware goalie policy tests."""

import unittest

from datetime import datetime, timedelta

import automation.goalie_refresh_policy as policy


NOW = datetime.fromisoformat(
    "2026-12-01T18:00:00-05:00"
)

DAY = NOW.date().isoformat()


class GoalieRefreshPolicyTests(unittest.TestCase):

    def setUp(self):
        self.goalie = {
            "player_key": "test-goalie",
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

    def evaluate(self, now=NOW):
        return policy.evaluate_goalie(
            self.goalie, DAY, now
        )

    def test_initial_window(self):
        result = self.evaluate()

        self.assertEqual(result["decision"], "REFRESH")
        self.assertEqual(result["window"], "INITIAL")

    def test_final_window(self):
        result = self.evaluate(
            NOW + timedelta(minutes=35)
        )

        self.assertEqual(result["window"], "FINAL")

    def test_exact_initial_boundary(self):
        self.goalie["start_time"] = "07:30 PM"

        self.assertEqual(
            self.evaluate()["window"], "INITIAL"
        )

    def test_exact_final_boundary(self):
        self.goalie["start_time"] = "06:30 PM"

        self.assertEqual(
            self.evaluate()["window"], "FINAL"
        )

    def test_outside_window(self):
        self.goalie["start_time"] = "09:00 PM"

        self.assertEqual(
            self.evaluate()["decision"], "WAIT"
        )

    def test_no_game(self):
        self.goalie["has_game"] = False

        self.assertEqual(
            self.evaluate()["reason"], "NO_GAME"
        )

    def test_injured_goalie(self):
        self.goalie["unavailable"] = True

        self.assertEqual(
            self.evaluate()["reason"], "UNAVAILABLE"
        )

    def test_ir_slot_excluded(self):
        self.goalie["current"] = "IR"

        self.assertEqual(
            self.evaluate()["reason"], "UNAVAILABLE"
        )

    def test_cached_locked_game(self):
        self.goalie["locked"] = True

        self.assertEqual(
            self.evaluate()["reason"], "GAME_LOCKED"
        )

    def test_lock_recalculated(self):
        result = self.evaluate(
            NOW + timedelta(minutes=61)
        )

        self.assertEqual(
            result["reason"], "GAME_STARTED"
        )

    def test_exact_puck_drop_locked(self):
        result = self.evaluate(
            NOW + timedelta(minutes=60)
        )

        self.assertEqual(result["decision"], "SKIP")

    def confirm(self):
        self.goalie.update({
            "starter_status": "CONFIRMED STARTER",
            "externally_confirmed": True,
        })

    def test_fresh_confirmation_skipped(self):
        self.confirm()

        self.assertEqual(
            self.evaluate()["reason"],
            "FRESH_CONFIRMATION",
        )

    def test_stale_confirmation_refreshes(self):
        self.confirm()

        self.goalie["stale"] = True

        self.assertEqual(
            self.evaluate()["decision"], "REFRESH"
        )

    def test_old_confirmation_refreshes(self):
        self.confirm()

        self.goalie["generated_at"] = (
            NOW - timedelta(hours=3)
        ).isoformat()

        self.assertEqual(
            self.evaluate()["decision"], "REFRESH"
        )

    def test_future_confirmation_not_fresh(self):
        self.confirm()

        self.goalie["generated_at"] = (
            NOW + timedelta(minutes=10)
        ).isoformat()

        self.assertEqual(
            self.evaluate()["decision"], "REFRESH"
        )

    def test_missing_external_confirmation(self):
        self.confirm()

        self.goalie["externally_confirmed"] = False

        self.assertEqual(
            self.evaluate()["decision"], "REFRESH"
        )

    def test_invalid_game_time(self):
        self.goalie["start_time"] = "invalid"

        self.assertEqual(
            self.evaluate()["decision"], "BLOCK"
        )

    def test_unknown_availability(self):
        del self.goalie["unavailable"]

        self.assertEqual(
            self.evaluate()["decision"], "BLOCK"
        )

    def test_unknown_schedule(self):
        del self.goalie["has_game"]

        self.assertEqual(
            self.evaluate()["decision"], "BLOCK"
        )

    def test_unknown_lock(self):
        del self.goalie["locked"]

        self.assertEqual(
            self.evaluate()["decision"], "BLOCK"
        )

    def test_missing_snapshot(self):
        result = policy.evaluate_snapshot(None, NOW)

        self.assertEqual(result["decision"], "BLOCK")

    def test_wrong_snapshot_date(self):
        self.snapshot["date"] = "2026-11-30"

        result = policy.evaluate_snapshot(
            self.snapshot, NOW
        )

        self.assertEqual(
            result["reason"], "SNAPSHOT_DATE_MISMATCH"
        )

    def test_future_snapshot_rejected(self):
        self.snapshot["generated_at"] = (
            NOW + timedelta(minutes=1)
        ).isoformat()

        result = policy.evaluate_snapshot(
            self.snapshot, NOW
        )

        self.assertEqual(result["decision"], "BLOCK")

    def test_stale_snapshot_rejected(self):
        self.snapshot["generated_at"] = (
            NOW - timedelta(hours=19)
        ).isoformat()

        result = policy.evaluate_snapshot(
            self.snapshot, NOW
        )

        self.assertEqual(result["reason"], "SNAPSHOT_STALE")

    def test_duplicate_goalie_rejected(self):
        self.snapshot["goalies"].append(
            dict(self.goalie)
        )

        result = policy.evaluate_snapshot(
            self.snapshot, NOW
        )

        self.assertEqual(result["reason"], "DUPLICATE_GOALIE")

    def test_missing_player_key_rejected(self):
        del self.goalie["player_key"]

        result = policy.evaluate_snapshot(
            self.snapshot, NOW
        )

        self.assertEqual(result["reason"], "MISSING_PLAYER_ID")

    def test_snapshot_refresh_candidate(self):
        result = policy.evaluate_snapshot(
            self.snapshot, NOW
        )

        self.assertEqual(result["decision"], "REFRESH")
        self.assertEqual(len(result["candidates"]), 1)

    def test_all_confirmed_snapshot_skipped(self):
        self.confirm()

        result = policy.evaluate_snapshot(
            self.snapshot, NOW
        )

        self.assertEqual(result["decision"], "SKIP")

    def test_policy_performs_no_external_requests(self):
        result = policy.evaluate_snapshot(
            self.snapshot, NOW
        )

        self.assertEqual(result["external_requests"], 0)

    def test_naive_evaluation_time_rejected(self):
        with self.assertRaises(ValueError):
            self.evaluate(NOW.replace(tzinfo=None))


if __name__ == "__main__":
    unittest.main(verbosity=2)
