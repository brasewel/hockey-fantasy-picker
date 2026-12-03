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


if __name__ == "__main__":
    unittest.main(verbosity=2)
