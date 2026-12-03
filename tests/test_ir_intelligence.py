"""Offline tests for injured skater intelligence."""

import unittest

from analysis.injuries.ir_intelligence import (
    eligible_ir_skater,
    research_score,
    activation_plan,
)


class IRIntelligenceTests(unittest.TestCase):

    def setUp(self):
        self.player = {
            "player_key": "player.1",
            "available": True,
            "my_player": False,
            "status": "IR",
            "positions": ["RW", "IR"],
        }

        self.ownership = {"ownership": {}}

    def eligible(self):
        return eligible_ir_skater(
            self.player, self.ownership
        )

    def test_available_ir_player(self):
        self.assertTrue(self.eligible())

    def test_owned_player_rejected(self):
        self.ownership["ownership"]["player.1"] = (
            "team.2"
        )

        self.assertFalse(self.eligible())

    def test_my_player_rejected(self):
        self.player["my_player"] = True
        self.assertFalse(self.eligible())

    def test_unavailable_player_rejected(self):
        self.player["available"] = False
        self.assertFalse(self.eligible())

    def test_missing_ir_eligibility(self):
        self.player["positions"] = ["RW"]
        self.assertFalse(self.eligible())

    def test_healthy_status_rejected(self):
        self.player["status"] = ""
        self.assertFalse(self.eligible())

    def test_long_term_ir_eligible(self):
        self.player["status"] = "IR-LT"
        self.assertTrue(self.eligible())

    def test_goalie_excluded(self):
        self.player["positions"] = ["G", "IR"]
        self.assertFalse(self.eligible())

    def test_small_sample_discount(self):
        rates = {"goals": 1.0}
        weights = {"goals": 2.0}

        _, small = research_score(
            rates, weights, 5
        )

        _, large = research_score(
            rates, weights, 30
        )

        self.assertLess(small, large)

    def test_zero_games_rejected(self):
        with self.assertRaises(ValueError):
            research_score(
                {"goals": 1.0},
                {"goals": 1.0},
                0,
            )

    def test_full_roster_activation_conflict(self):
        result = activation_plan({
            "active_vacancies": 0,
            "ir_occupied": 1,
        })

        self.assertEqual(
            result["space_needed_for_stash_activation"],
            1,
        )

        self.assertEqual(
            result[
                "space_needed_if_all_ir_players_return"
            ],
            2,
        )

    def test_activation_with_vacancy(self):
        result = activation_plan({
            "active_vacancies": 1,
            "ir_occupied": 1,
        })

        self.assertEqual(
            result["space_needed_for_stash_activation"],
            0,
        )

    def test_protected_drop_never_authorized(self):
        result = activation_plan({
            "active_vacancies": 0,
            "ir_occupied": 1,
        })

        self.assertFalse(
            result["protected_drop_authorized"]
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
