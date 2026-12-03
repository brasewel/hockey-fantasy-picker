"""Offline regression tests for goalie workload simulation."""

import unittest

from analysis.goalies.goalie_workload import (
    daily_start_distribution,
    simulate_workload,
)


DATE = "2026-12-01"


def goalie(key, team, probability):
    return {
        "player_key": key,
        "name": key,
        "team": team,
        "probability": probability,
    }


def workload(
    key,
    team,
    starts=1,
    dates=None,
    status="Unflagged",
    complete=True,
):
    return {
        "player_key": key,
        "name": key,
        "team": team,
        "status": status,
        "schedule_complete": complete,
        "estimated_starts_next_14": starts,
        "game_dates": dates if dates is not None else [DATE],
    }


class GoalieWorkloadTests(unittest.TestCase):

    def test_empty_schedule(self):
        result = daily_start_distribution([])
        self.assertEqual(result, {0: 1.0})

    def test_confirmed_single_starter(self):
        result = daily_start_distribution([
            goalie("A", "DAL", 1.0)
        ])

        self.assertAlmostEqual(result[1], 1.0)

    def test_independent_starters(self):
        result = daily_start_distribution([
            goalie("A", "DAL", 0.8),
            goalie("B", "DET", 0.8),
        ])

        self.assertAlmostEqual(result[2], 0.64)
        self.assertAlmostEqual(result[0], 0.04)

    def test_probability_mass_preserved(self):
        result = daily_start_distribution([
            goalie("A", "DAL", 0.8),
            goalie("B", "DET", 0.7),
            goalie("C", "NYR", 0.6),
        ])

        self.assertAlmostEqual(sum(result.values()), 1.0)

    def test_same_team_exclusive(self):
        result = daily_start_distribution([
            goalie("A", "NYR", 0.7),
            goalie("B", "NYR", 0.3),
        ])

        self.assertAlmostEqual(result[1], 1.0)
        self.assertNotIn(2, result)

    def test_same_team_overallocation_normalized(self):
        result = daily_start_distribution([
            goalie("A", "NYR", 0.8),
            goalie("B", "NYR", 0.8),
        ])

        self.assertAlmostEqual(result[1], 1.0)

    def test_two_slot_capacity(self):
        result = simulate_workload([
            workload("A", "DAL", 0.8),
            workload("B", "DET", 0.8),
            workload("C", "NYR", 0.8),
        ], DATE, 143)

        self.assertAlmostEqual(
            result["expected_usable_starts"], 1.888
        )

        self.assertAlmostEqual(
            result["expected_daily_slot_losses"], 0.512
        )

    def test_season_cap(self):
        result = simulate_workload([
            workload("A", "DAL", 2, [
                DATE, "2026-12-02"
            ]),
        ], DATE, 1)

        self.assertEqual(
            result["expected_usable_starts"], 1
        )

        self.assertEqual(
            result["expected_season_cap_losses"], 1
        )

    def test_zero_remaining_games(self):
        result = simulate_workload([
            workload("A", "DAL"),
        ], DATE, 0)

        self.assertEqual(
            result["expected_usable_starts"], 0
        )

    def test_injured_goalie_excluded(self):
        result = simulate_workload([
            workload("A", "NYR", status="IR-LT"),
        ], DATE, 143)

        self.assertEqual(
            result["expected_usable_starts"], 0
        )

    def test_incomplete_schedule_flagged(self):
        result = simulate_workload([
            workload("A", "DAL", complete=False),
        ], DATE, 143)

        self.assertFalse(result["complete"])
        self.assertEqual(result["unresolved_goalies"], ["A"])

    def test_missing_workload_flagged(self):
        result = simulate_workload([
            workload("A", "DAL", starts=None),
        ], DATE, 143)

        self.assertFalse(result["complete"])

    def test_duplicate_goalie_rejected(self):
        with self.assertRaises(ValueError):
            simulate_workload([
                workload("A", "DAL"),
                workload("A", "DAL"),
            ], DATE, 143)

    def test_excessive_workload_rejected(self):
        with self.assertRaises(ValueError):
            simulate_workload([
                workload("A", "DAL", starts=2),
            ], DATE, 143)

    def test_invalid_probability_rejected(self):
        with self.assertRaises(ValueError):
            daily_start_distribution([
                goalie("A", "DAL", 1.1),
            ])

    def test_nonfinite_probability_rejected(self):
        with self.assertRaises(ValueError):
            daily_start_distribution([
                goalie("A", "DAL", float("nan")),
            ])

    def test_outside_window_excluded(self):
        result = simulate_workload([
            workload("A", "DAL", 0, ["2027-01-01"]),
        ], DATE, 143)

        self.assertEqual(
            result["expected_usable_starts"], 0
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
