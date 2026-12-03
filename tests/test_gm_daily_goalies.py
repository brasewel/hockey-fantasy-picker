"""Offline daily goalie integration regression tests."""

import unittest

from unittest.mock import patch

import analysis.goalies.gm_daily_goalies as gm


DATE = "2026-12-01"


class GMDailyGoalieTests(unittest.TestCase):

    def setUp(self):
        self.daily = {
            "date": DATE,
            "generated_at": "2026-12-01T12:00:00-05:00",
            "refresh_quality": "PARTIAL",
            "goalies": [
                {
                    "name": "Goalie A",
                    "player_key": "A",
                }
            ],
        }

        self.standings = []

        self.optimized = {
            "decision": "PARTIAL REVIEW",
            "remaining_games": 143,
            "projected_shortfall": 29,
            "snapshot_stale": False,
            "recommendations": [
                {
                    "name": "Goalie A",
                    "action": "PREFERRED START",
                    "reason": "Test",
                }
            ],
            "best_combination": {
                "goalies": ["Goalie A"],
                "expected_roto_gain": 0.308,
            },
            "unresolved_goalies": [],
            "combinations": [],
            "limitations": [],
        }

        patcher = patch.object(
            gm,
            "optimize_goalies",
            return_value=self.optimized,
        )

        self.optimizer = patcher.start()
        self.addCleanup(patcher.stop)

    def build(self):
        return gm.build_daily_goalie_review(
            self.daily,
            self.standings,
            DATE,
        )

    def test_optimizer_called_with_daily_snapshot(self):
        self.build()

        self.optimizer.assert_called_once_with(
            self.standings,
            self.daily["goalies"],
        )

    def test_snapshot_date_preserved(self):
        self.assertEqual(
            self.build()["date"], DATE
        )

    def test_snapshot_timestamp_preserved(self):
        self.assertEqual(
            self.build()["snapshot_generated_at"],
            self.daily["generated_at"],
        )

    def test_partial_quality_preserved(self):
        self.assertEqual(
            self.build()["refresh_quality"],
            "PARTIAL",
        )

    def test_wrong_date_rejected(self):
        self.daily["date"] = "2026-12-02"

        with self.assertRaises(ValueError):
            self.build()

        self.optimizer.assert_not_called()

    def test_empty_roster_rejected(self):
        self.daily["goalies"] = []

        with self.assertRaises(ValueError):
            self.build()

    def test_duplicate_goalie_rejected(self):
        self.daily["goalies"].append(
            self.daily["goalies"][0].copy()
        )

        with self.assertRaises(ValueError):
            self.build()

    def test_unknown_goalie_rejected(self):
        self.optimized["recommendations"][0][
            "name"
        ] = "Unknown"

        with self.assertRaises(ValueError):
            self.build()

    def test_best_combination_preserved(self):
        self.assertEqual(
            self.build()["best_combination"],
            self.optimized["best_combination"],
        )

    def test_manual_verification_required(self):
        self.assertTrue(
            self.build()["manual_verification_required"]
        )

    def test_no_automatic_transactions(self):
        self.assertFalse(
            self.build()["automatic_transactions"]
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
