"""Offline regression tests for goalie forecast adjustments."""

import unittest

from copy import deepcopy
from unittest.mock import patch

import analysis.goalies.goalie_championship as gc


class GoalieForecastDeltaTests(unittest.TestCase):

    def setUp(self):
        self.standings = [
            {
                "team_key": gc.TEAM_KEY,
                "stats": {
                    "19": 60.0,
                    "22": 300.0,
                    "23": 2.5,
                    "24": 3600.0,
                    "25": 3300.0,
                    "26": 3300 / 3600,
                    "30": 120.0,
                },
                "forecast_games": {
                    "goalie_games": 120.0,
                    "additional_goalie_games": 95.0,
                },
            }
        ]

        self.delta = {
            "games": 0.0,
            "wins": 0.0,
            "shots": 0.0,
            "saves": 0.0,
            "goals_against": 0.0,
            "minutes": 0.0,
        }

    def apply(self, delta=None, limit=168):
        with patch.object(
            gc,
            "calculate_standings",
            side_effect=lambda teams: teams,
        ):
            return gc.apply_forecast_delta(
                self.standings,
                self.delta if delta is None else delta,
                limit,
            )

    def test_zero_delta_preserves_statistics(self):
        result = self.apply()

        before = self.standings[0]["stats"]
        after = result[0]["stats"]

        for key in before:
            self.assertAlmostEqual(
                before[key], after[key]
            )

    def test_original_standings_not_modified(self):
        original = deepcopy(self.standings)

        self.apply({
            **self.delta,
            "games": 1,
            "wins": 1,
        })

        self.assertEqual(
            self.standings,
            original,
        )

    def test_weighted_save_percentage(self):
        result = self.apply({
            **self.delta,
            "games": 1,
            "shots": 40,
            "saves": 35,
            "goals_against": 5,
            "minutes": 60,
        })

        self.assertAlmostEqual(
            result[0]["stats"]["26"],
            3335 / 3640,
        )

    def test_weighted_gaa(self):
        result = self.apply({
            **self.delta,
            "games": 1,
            "shots": 40,
            "saves": 35,
            "goals_against": 5,
            "minutes": 60,
        })

        self.assertAlmostEqual(
            result[0]["stats"]["23"],
            305 / 121,
        )

    def test_games_limit_rejected(self):
        with self.assertRaises(ValueError):
            self.apply({
                **self.delta,
                "games": 49,
            })

    def test_exact_games_limit_allowed(self):
        result = self.apply({
            **self.delta,
            "games": 48,
        })

        self.assertEqual(
            result[0]["stats"]["30"],
            168,
        )

    def test_negative_wins_rejected(self):
        with self.assertRaises(ValueError):
            self.apply({
                **self.delta,
                "wins": -61,
            })

    def test_invalid_save_totals_rejected(self):
        with self.assertRaises(ValueError):
            self.apply({
                **self.delta,
                "saves": 301,
            })

    def test_forecast_games_updated(self):
        result = self.apply({
            **self.delta,
            "games": 2,
        })

        games = result[0]["forecast_games"]

        self.assertEqual(
            games["goalie_games"], 122
        )

        self.assertEqual(
            games["additional_goalie_games"], 97
        )

    def test_negative_workload_delta(self):
        result = self.apply({
            **self.delta,
            "games": -1,
            "wins": -0.5,
            "shots": -30,
            "saves": -27.5,
            "goals_against": -2.5,
            "minutes": -60,
        })

        stats = result[0]["stats"]

        self.assertEqual(stats["30"], 119)

        self.assertAlmostEqual(
            stats["23"], 2.5
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
