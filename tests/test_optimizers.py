
"""Offline regression tests for fantasy optimizers."""

import unittest

from analysis.skaters.roster_simulator import (
    optimize_day,
    simulate_roster,
    CATEGORY_WEIGHTS,
)

from analysis.goalies.goalie_optimizer import outcome_options


def skater(key, positions, goals):
    return {
        "player_key": key,
        "name": key,
        "positions": positions,
        "status": "",
        "schedule_complete": True,
        "missing_categories": [],
        "schedule_14": [
            "2026-12-01",
            "2026-12-02",
        ],
        "rates": {
            "goals": goals,
            "assists": 0.5,
            "plus_minus": 0.0,
            "ppp": 0.2,
            "shots": 2.0,
            "blocks": 0.5,
        },
    }


class RosterOptimizerTests(unittest.TestCase):

    def test_position_capacity(self):
        players = [
            skater("A", ["C"], 1.0),
            skater("B", ["C"], 0.5),
            skater("C", ["C"], 0.1),
        ]

        result = optimize_day(
            players,
            {"C": 2},
            CATEGORY_WEIGHTS,
        )

        self.assertEqual(
            len(result["starters"]), 2
        )

        self.assertEqual(
            {
                p["player_key"]
                for p in result["starters"]
            },
            {"A", "B"},
        )

    def test_multi_position_assignment(self):
        players = [
            skater("A", ["C", "RW"], 1.0),
            skater("B", ["C"], 0.5),
        ]

        result = optimize_day(
            players,
            {"C": 1, "RW": 1},
            CATEGORY_WEIGHTS,
        )

        assignments = {
            p["player_key"]: p["position"]
            for p in result["starters"]
        }

        self.assertEqual(
            assignments,
            {"A": "RW", "B": "C"},
        )

    def test_season_cap_is_enforced(self):
        players = [
            skater("A", ["C"], 1.0),
            skater("B", ["C"], 0.5),
        ]

        result = simulate_roster(
            players,
            "2026-12-01",
            days=2,
            remaining_games={
                "C": 1,
                "LW": 0,
                "RW": 0,
                "D": 0,
            },
        )

        self.assertEqual(
            result["total_starts"], 1
        )

        self.assertEqual(
            result["remaining_games"]["C"], 0
        )

        self.assertTrue(
            result["caps_enforced"]
        )

    def test_zero_remaining_games(self):
        result = simulate_roster(
            [skater("A", ["C"], 1.0)],
            "2026-12-01",
            days=2,
            remaining_games={
                "C": 0,
                "LW": 0,
                "RW": 0,
                "D": 0,
            },
        )

        self.assertEqual(
            result["total_starts"], 0
        )

    def test_injured_player_excluded(self):
        player = skater("A", ["C"], 1.0)
        player["status"] = "IR"

        result = simulate_roster(
            [player],
            "2026-12-01",
            days=2,
        )

        self.assertEqual(
            result["total_starts"], 0
        )


class GoalieOptimizerTests(unittest.TestCase):

    def test_outcome_probabilities(self):
        outcomes = outcome_options({
            "start_probability": 0.8,
            "win_probability": 0.6,
        })

        self.assertAlmostEqual(
            sum(item[0] for item in outcomes),
            1.0,
        )

    def test_expected_wins(self):
        outcomes = outcome_options({
            "start_probability": 0.8,
            "win_probability": 0.6,
        })

        expected_wins = sum(
            probability * won
            for probability, started, won
            in outcomes
        )

        self.assertAlmostEqual(
            expected_wins, 0.48
        )

    def test_confirmed_starter(self):
        outcomes = outcome_options({
            "start_probability": 1.0,
            "win_probability": 0.616,
        })

        self.assertAlmostEqual(
            outcomes[0][0], 0.0
        )

        self.assertAlmostEqual(
            outcomes[2][0], 0.616
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
