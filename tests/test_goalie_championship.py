"""Offline championship goalie regression tests."""

import unittest

from analysis.goalies.goalie_workload import (
    allocate_workload,
    simulate_workload,
)

from analysis.goalies.goalie_championship import (
    goalie_rates,
    aggregate_production,
    production_difference,
    selection_priority,
)

from tests.test_goalie_workload import workload


DATE = "2026-12-01"


def profile(
    win=0.5,
    gaa=2.7,
    sv=0.91,
    shots=30,
):
    return {
        "rates": {
            "win_rate": win,
            "gaa": gaa,
            "save_percentage": sv,
        },
        "shots_per_game": shots,
    }


class GoalieChampionshipTests(unittest.TestCase):

    def test_priority_allocation(self):
        rows = [
            workload("A", "DAL"),
            workload("B", "DET"),
            workload("C", "NYR"),
        ]

        result = allocate_workload(
            rows, DATE, 143,
            {"A": 3, "B": 2, "C": 1},
        )

        self.assertAlmostEqual(
            result["player_starts"]["A"], 1
        )

        self.assertAlmostEqual(
            result["player_starts"]["B"], 1
        )

        self.assertAlmostEqual(
            result["player_starts"]["C"], 0
        )

    def test_allocation_preserves_total(self):
        rows = [
            workload("A", "DAL", 0.8),
            workload("B", "DET", 0.8),
            workload("C", "NYR", 0.8),
        ]

        allocated = allocate_workload(
            rows, DATE, 143,
            {"A": 3, "B": 2, "C": 1},
        )

        original = simulate_workload(
            rows, DATE, 143
        )

        self.assertAlmostEqual(
            allocated["expected_usable_starts"],
            original["expected_usable_starts"],
        )

    def test_same_team_allocation(self):
        rows = [
            workload("A", "NYR", 0.7),
            workload("B", "NYR", 0.3),
        ]

        result = allocate_workload(
            rows, DATE, 143,
            {"A": 2, "B": 1},
        )

        self.assertAlmostEqual(
            result["expected_usable_starts"], 1
        )

    def test_season_cap_allocation(self):
        rows = [
            workload("A", "DAL"),
            workload("B", "DET"),
        ]

        result = allocate_workload(
            rows, DATE, 1,
            {"A": 2, "B": 1},
        )

        self.assertAlmostEqual(
            result["expected_usable_starts"], 1
        )

    def test_zero_remaining_games(self):
        result = allocate_workload(
            [workload("A", "DAL")],
            DATE, 0, {"A": 1},
        )

        self.assertEqual(
            result["player_starts"]["A"], 0
        )

    def test_missing_priority_rejected(self):
        with self.assertRaises(ValueError):
            allocate_workload(
                [workload("A", "DAL")],
                DATE, 143, {},
            )

    def test_consistent_goalie_totals(self):
        rates = goalie_rates(profile())

        self.assertAlmostEqual(
            rates["goals_against"], 2.7
        )

        self.assertAlmostEqual(
            rates["saves"], 27.3
        )

        self.assertAlmostEqual(
            rates["minutes"], 60
        )

    def test_invalid_win_rate(self):
        with self.assertRaises(ValueError):
            goalie_rates(profile(win=1.1))

    def test_invalid_save_percentage(self):
        with self.assertRaises(ValueError):
            goalie_rates(profile(sv=1.1))

    def test_nonfinite_gaa(self):
        with self.assertRaises(ValueError):
            goalie_rates(profile(gaa=float("nan")))

    def test_aggregate_expected_production(self):
        result = aggregate_production(
            {"player_starts": {"A": 2}},
            {"A": profile()},
        )

        self.assertAlmostEqual(result["games"], 2)
        self.assertAlmostEqual(result["wins"], 1)
        self.assertAlmostEqual(result["shots"], 60)
        self.assertAlmostEqual(result["saves"], 54.6)

    def test_identical_production_zero_delta(self):
        production = aggregate_production(
            {"player_starts": {"A": 2}},
            {"A": profile()},
        )

        delta = production_difference(
            production, production
        )

        self.assertTrue(
            all(value == 0 for value in delta.values())
        )

    def test_ratio_policy_prefers_quality(self):
        good = profile(gaa=2.1, sv=0.925)
        poor = profile(gaa=3.2, sv=0.885)

        self.assertGreater(
            selection_priority(
                good, "ratio_protection"
            ),
            selection_priority(
                poor, "ratio_protection"
            ),
        )

    def test_unknown_policy_rejected(self):
        with self.assertRaises(ValueError):
            selection_priority(
                profile(), "unknown"
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
