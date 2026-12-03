"""Offline tests for historical NHL team-stint aggregation."""

import unittest

from collectors.nhl.historical_intelligence import (
    combine_team_splits,
    extract_season_totals,
)


SEASON = "20252026"


def make_row(team, sequence, games, goals):
    return {
        "teamName": {"default": team},
        "sequence": sequence,
        "season": int(SEASON),
        "leagueAbbrev": "NHL",
        "gameTypeId": 2,
        "gamesPlayed": games,
        "goals": goals,
        "assists": 10,
        "plusMinus": -2,
        "powerPlayPoints": 5,
        "shots": 40,
    }


class HistoricalIntelligenceTests(unittest.TestCase):

    def setUp(self):
        self.rows = [
            make_row("Team A", 1, 50, 20),
            make_row("Team B", 2, 30, 10),
        ]

    def test_combined_games(self):
        result = combine_team_splits(
            self.rows, SEASON
        )

        self.assertEqual(result["games"], 80)

    def test_counting_totals(self):
        result = combine_team_splits(
            self.rows, SEASON
        )

        self.assertEqual(result["totals"]["goals"], 30)
        self.assertEqual(result["totals"]["assists"], 20)

    def test_weighted_per_game_rate(self):
        result = combine_team_splits(
            self.rows, SEASON
        )

        self.assertAlmostEqual(
            result["rates"]["goals"], 30 / 80
        )

    def test_missing_blocks_preserved(self):
        result = combine_team_splits(
            self.rows, SEASON
        )

        self.assertIsNone(result["rates"]["blocks"])

    def test_negative_plus_minus_preserved(self):
        result = combine_team_splits(
            self.rows, SEASON
        )

        self.assertEqual(
            result["totals"]["plus_minus"], -4
        )

    def test_duplicate_team_rejected(self):
        self.rows[1]["teamName"] = {
            "default": "Team A"
        }

        with self.assertRaises(ValueError):
            combine_team_splits(self.rows, SEASON)

    def test_duplicate_sequence_rejected(self):
        self.rows[1]["sequence"] = 1

        with self.assertRaises(ValueError):
            combine_team_splits(self.rows, SEASON)

    def test_wrong_season_rejected(self):
        self.rows[1]["season"] = 20242025

        with self.assertRaises(ValueError):
            combine_team_splits(self.rows, SEASON)

    def test_excessive_games_rejected(self):
        self.rows[1]["gamesPlayed"] = 60

        with self.assertRaises(ValueError):
            combine_team_splits(self.rows, SEASON)

    def test_missing_category_not_partially_summed(self):
        del self.rows[1]["shots"]

        result = combine_team_splits(
            self.rows, SEASON
        )

        self.assertIsNone(result["rates"]["shots"])

    def test_aggregate_row_rejected(self):
        self.rows[1]["teamName"] = {
            "default": "Total"
        }

        with self.assertRaises(ValueError):
            combine_team_splits(self.rows, SEASON)

    def test_collector_automatically_combines(self):
        result = extract_season_totals(
            {"seasonTotals": self.rows},
            [SEASON],
        )

        self.assertEqual(
            result[SEASON]["status"], "AVAILABLE"
        )

        self.assertEqual(
            result[SEASON]["games"], 80
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
