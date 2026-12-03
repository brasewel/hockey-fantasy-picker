"""Offline regression tests for goalie stress scenarios."""

import unittest

from copy import deepcopy

from analysis.goalies.goalie_championship import goalie_rates

from analysis.goalies.goalie_stress import (
    stress_profile,
    stress_workload,
    summarize_candidate,
    classify,
    category_changes,
)

from tests.test_goalie_workload import workload
from tests.test_goalie_championship import profile


DATE = "2026-12-01"


class GoalieStressTests(unittest.TestCase):

    def test_neutral_production_preserved(self):
        original = profile()

        result = stress_profile(
            original, "neutral"
        )

        for key, value in goalie_rates(original).items():
            self.assertAlmostEqual(
                goalie_rates(result)[key],
                value,
            )

    def test_conservative_production(self):
        result = stress_profile(
            profile(), "conservative"
        )

        rates = result["rates"]

        self.assertAlmostEqual(
            rates["win_rate"], 0.4
        )

        self.assertAlmostEqual(
            rates["gaa"], 3.0
        )

        self.assertAlmostEqual(
            rates["save_percentage"], 0.9
        )

    def test_favorable_production(self):
        result = stress_profile(
            profile(), "favorable"
        )

        rates = result["rates"]

        self.assertAlmostEqual(
            rates["win_rate"], 0.6
        )

        self.assertAlmostEqual(
            rates["gaa"], 2.4
        )

        self.assertAlmostEqual(
            rates["save_percentage"], 0.92
        )

    def test_minutes_preserved(self):
        original = profile()

        stressed = stress_profile(
            original, "conservative"
        )

        self.assertAlmostEqual(
            goalie_rates(original)["minutes"],
            goalie_rates(stressed)["minutes"],
        )

    def test_original_profile_not_modified(self):
        original = profile()
        before = deepcopy(original)

        stress_profile(
            original, "conservative"
        )

        self.assertEqual(original, before)

    def test_win_rate_upper_bound(self):
        result = stress_profile(
            profile(win=0.98),
            "favorable",
        )

        self.assertEqual(
            result["rates"]["win_rate"], 1.0
        )

    def test_win_rate_lower_bound(self):
        result = stress_profile(
            profile(win=0.03),
            "conservative",
        )

        self.assertEqual(
            result["rates"]["win_rate"], 0.0
        )

    def test_workload_capped_by_schedule(self):
        row = workload("A", "DAL", starts=1)

        result = stress_workload(
            row, "increased", DATE
        )

        self.assertEqual(
            result["estimated_starts_next_14"], 1
        )

    def test_reduced_workload(self):
        row = workload("A", "DAL", starts=0.8)

        result = stress_workload(
            row, "reduced", DATE
        )

        self.assertAlmostEqual(
            result["estimated_starts_next_14"],
            0.6,
        )

    def test_expected_workload_preserved(self):
        row = workload("A", "DAL", starts=0.8)

        result = stress_workload(
            row, "expected", DATE
        )

        self.assertEqual(row, result)

    def test_incomplete_workload_rejected(self):
        row = workload(
            "A", "DAL", complete=False
        )

        with self.assertRaises(ValueError):
            stress_workload(
                row, "expected", DATE
            )

    def test_gaa_category_loss(self):
        before = {
            "roto_points": {
                "19": 6,
                "23": 10,
                "26": 9,
                "27": 10,
            }
        }

        after = deepcopy(before)
        after["roto_points"]["23"] = 9

        changes = category_changes(
            before, after
        )

        self.assertEqual(changes["gaa"], -1)
        self.assertEqual(changes["wins"], 0)

    def sample_summary(self):
        return {
            "worst_margin_change": 0,
            "worst_ratio_point_loss": 0,
            "rank_regression": False,
            "average_neutral_margin_change": 1,
            "worst_roto_gain": 0,
            "best_margin_change": 2,
        }

    def test_downside_risk_blocks_review(self):
        summary = self.sample_summary()
        summary["worst_margin_change"] = -1

        self.assertEqual(
            classify(summary, "HIGH"),
            "HOLD - DOWNSIDE RISK",
        )

    def test_ratio_loss_blocks_review(self):
        summary = self.sample_summary()
        summary["worst_ratio_point_loss"] = 1

        self.assertEqual(
            classify(summary, "HIGH"),
            "HOLD - DOWNSIDE RISK",
        )

    def test_low_confidence_not_priority(self):
        self.assertEqual(
            classify(self.sample_summary(), "LOW"),
            "MONITOR",
        )

    def test_robust_high_confidence_review(self):
        self.assertEqual(
            classify(self.sample_summary(), "HIGH"),
            "PRIORITY MANUAL REVIEW",
        )

    def test_empty_scenarios_rejected(self):
        with self.assertRaises(ValueError):
            summarize_candidate([])

    def test_scenario_summary(self):
        neutral = {
            "production": "neutral",
            "workload": "expected",
            "roto_gain": 0,
            "margin_change": 0,
            "ratio_point_loss": 0,
            "rank_regression": False,
        }

        adverse = {
            **neutral,
            "production": "conservative",
            "roto_gain": -1,
            "margin_change": -2,
            "ratio_point_loss": 1,
        }

        result = summarize_candidate([
            neutral, adverse
        ])

        self.assertEqual(
            result["scenario_count"], 2
        )

        self.assertEqual(
            result["worst_margin_change"], -2
        )

        self.assertEqual(
            result["worst_ratio_point_loss"], 1
        )

        self.assertEqual(
            result["negative_scenarios"], 1
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
