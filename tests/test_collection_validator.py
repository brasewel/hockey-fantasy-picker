"""Offline tests for collection and ownership validation."""

import unittest

from copy import deepcopy

from infrastructure.collection_validator import build_ownership_index


class CollectionValidatorTests(unittest.TestCase):

    def setUp(self):
        self.rosters = [
            {
                "team_key": f"team.{i}",
                "team_name": f"Team {i}",
                "players": [
                    {
                        "player_key": f"player.{i}",
                        "name": f"Player {i}",
                        "player_stats": {"stats": []},
                    }
                ],
            }
            for i in range(1, 11)
        ]

        self.standings = [
            {"team_key": f"team.{i}"}
            for i in range(1, 11)
        ]

        self.available = [
            {
                "player_key": "player.100",
                "name": "Free Agent",
            }
        ]

        self.my_roster = deepcopy(
            self.rosters[0]["players"]
        )

    def validate(self):
        return build_ownership_index(
            self.rosters,
            self.available,
            self.my_roster,
            self.standings,
            "team.1",
        )

    def test_valid_collection(self):
        result = self.validate()

        self.assertEqual(result["status"], "PASSED")
        self.assertEqual(result["team_count"], 10)
        self.assertEqual(result["owned_player_count"], 10)

    def test_player_ownership(self):
        result = self.validate()

        player = result["ownership"]["player.2"]

        self.assertEqual(player["team_key"], "team.2")
        self.assertFalse(player["my_player"])

    def test_missing_team(self):
        self.rosters.pop()

        self.assertEqual(
            self.validate()["status"], "FAILED"
        )

    def test_duplicate_team(self):
        self.rosters.append(
            deepcopy(self.rosters[0])
        )

        self.assertEqual(
            self.validate()["status"], "FAILED"
        )

    def test_duplicate_player_ownership(self):
        self.rosters[1]["players"].append(
            deepcopy(self.rosters[0]["players"][0])
        )

        self.assertEqual(
            self.validate()["status"], "FAILED"
        )

    def test_owned_available_conflict(self):
        self.available.append(
            deepcopy(self.rosters[0]["players"][0])
        )

        result = self.validate()

        self.assertEqual(result["status"], "FAILED")

        self.assertIn(
            "player.1",
            result["ownership_conflicts"],
        )

    def test_my_roster_mismatch(self):
        self.my_roster = []

        self.assertEqual(
            self.validate()["status"], "FAILED"
        )

    def test_empty_available_pool(self):
        self.available = []

        self.assertEqual(
            self.validate()["status"], "FAILED"
        )

    def test_empty_team_roster(self):
        self.rosters[1]["players"] = []

        self.assertEqual(
            self.validate()["status"], "FAILED"
        )

    def test_duplicate_available_player(self):
        self.available.append(
            deepcopy(self.available[0])
        )

        self.assertEqual(
            self.validate()["status"], "FAILED"
        )

    def test_owned_unevaluated_reconciliation(self):
        from unittest.mock import patch
        from infrastructure import collection_validator as validator
        from config import TEAM_KEY

        self.rosters[0]["team_key"] = TEAM_KEY
        self.standings[0]["team_key"] = TEAM_KEY
        for position, stats, expected in (
            ("G", {"0": 0}, "PASSED"),
            ("C", {"0": 0}, "PASSED"),
            ("G", {"0": 5}, "PASSED"),
            ("G", {"0": 5, "19": 2, "23": 2.5, "26": .91, "27": 0}, "FAILED"),
        ):
            with self.subTest(position=position, stats=stats):
                files = {
                    "league_analysis.json": {"standings": self.standings},
                    "all_team_rosters.json": self.rosters,
                    "my_roster_normalized.json": self.my_roster,
                    "available_players_normalized.json": self.available,
                    "player_database.json": [{"player_key": "player.1", "position_type": position,
                        "ownership": {"team_key": TEAM_KEY}, "season_stats": stats}],
                    "player_analysis.json": {"skaters": [], "goalies": [],
                        "unevaluated_owned": [{"player_key": "player.1"}]},
                }
                with patch.object(validator, "load_json", side_effect=files.__getitem__), patch.object(validator, "fingerprint", return_value="hash"):
                    self.assertEqual(validator.validate_collection()["status"], expected)
                    files["player_analysis.json"]["unevaluated_owned"] = []
                    self.assertEqual(validator.validate_collection()["status"], "FAILED")

    def test_analyzer_records_zero_game_owned_players(self):
        import tempfile
        import json
        from pathlib import Path
        from unittest.mock import patch
        from analysis.skaters import player_analyzer as analyzer
        from config import TEAM_KEY

        players = [{"player_key": key, "position_type": pos, "name": key,
                    "ownership": {"team_key": TEAM_KEY}, "season_stats": {"0": 0}}
                   for key, pos in (("goalie", "G"), ("skater", "C"))]
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(analyzer, "DATA_DIR", Path(directory)), patch.object(analyzer, "load_json", return_value=players), patch.object(analyzer, "build_baselines", return_value={}):
                analyzer.main()
            report = json.loads((Path(directory) / "player_analysis.json").read_text())
        self.assertEqual(report["goalies"], [])
        self.assertEqual(report["skaters"], [])
        self.assertEqual({row["player_key"] for row in report["unevaluated_owned"]}, {"goalie", "skater"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
