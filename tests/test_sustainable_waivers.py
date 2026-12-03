"""Offline tests for sustainable waiver protection."""

import unittest

from unittest.mock import patch

from analysis.waivers.sustainable_waivers import (
    evaluate_candidate,
    collection_shortlist,
    MODELS,
)


CATEGORIES = (
    "goals", "assists", "plus_minus",
    "ppp", "shots", "blocks",
)

SEASONS = ["20252026", "20242025"]


class SustainableWaiverTests(unittest.TestCase):

    def setUp(self):
        self.incoming = {
            "player_key": "add.1",
            "name": "Incoming",
            "games": 30,
            "available": True,
            "healthy": True,
            "my_player": False,
            "positions": ["C"],
            "rates": {
                category: 2.0
                for category in CATEGORIES
            },
        }

        self.outgoing = {
            "player_key": "drop.1",
            "name": "Outgoing",
            "games": 30,
            "available": False,
            "healthy": True,
            "my_player": True,
            "positions": ["C"],
            "rates": {
                category: 1.0
                for category in CATEGORIES
            },
        }

        self.players = {
            "add.1": self.incoming,
            "drop.1": self.outgoing,
        }

        self.candidate = {
            "add": "Incoming",
            "drop": "Outgoing",
            "add_key": "add.1",
            "drop_key": "drop.1",
            "decision": "PRIORITY REVIEW",
            "starts_gained": 2,
            "fourteen_day_utility_gain": 5.0,
        }

        self.protected = {}
        self.caps = True

        self.weights = {
            category: 1 / len(CATEGORIES)
            for category in CATEGORIES
        }

        self.baselines = {
            category: {
                "center": 1.0,
                "scale": 1.0,
            }
            for category in CATEGORIES
        }

        self.history = {}

    def evaluate(self):
        return evaluate_candidate(
            self.candidate,
            self.players,
            [self.outgoing],
            self.protected,
            self.history,
            SEASONS,
            self.baselines,
            self.weights,
            self.caps,
        )

    def test_protected_player_cannot_be_dropped(self):
        self.protected["drop.1"] = [
            "Core protection"
        ]

        self.assertEqual(
            self.evaluate()["decision"],
            "PROTECT / TRADE REVIEW",
        )

    def test_existing_hold_preserved(self):
        self.candidate["decision"] = "HOLD"

        self.assertEqual(
            self.evaluate()["decision"],
            "HOLD",
        )

    def test_missing_caps_rejected(self):
        self.caps = False

        self.assertEqual(
            self.evaluate()["decision"],
            "HOLD",
        )

    def test_unavailable_player_rejected(self):
        self.incoming["available"] = False

        self.assertEqual(
            self.evaluate()["decision"],
            "HOLD",
        )

    def test_injured_player_rejected(self):
        self.incoming["healthy"] = False

        self.assertEqual(
            self.evaluate()["decision"],
            "HOLD",
        )

    def test_missing_history_requires_evidence(self):
        result = self.evaluate()

        self.assertEqual(
            result["decision"],
            "INSUFFICIENT EVIDENCE",
        )

        self.assertIn(
            "add.1", result["history_required"]
        )

    def test_position_loss_rejected(self):
        self.incoming["positions"] = ["D"]

        self.assertEqual(
            self.evaluate()["decision"],
            "HOLD",
        )

    def test_collection_targets_deduplicated(self):
        row = {
            **self.candidate,
            "decision": "INSUFFICIENT EVIDENCE",
            "history_required": ["add.1"],
        }

        targets = collection_shortlist(
            [row, row], self.players
        )

        self.assertEqual(len(targets), 1)

    def test_small_sample_not_collected(self):
        self.incoming["games"] = 5

        row = {
            **self.candidate,
            "decision": "INSUFFICIENT EVIDENCE",
            "history_required": ["add.1"],
        }

        self.assertEqual(
            collection_shortlist(
                [row], self.players
            ),
            [],
        )

    def test_all_models_required(self):
        models = {
            name: {
                "value_ratio": 1.2,
                "category_utility_gain": 0.2,
                "category_changes_per_game": {
                    category: 0.1
                    for category in CATEGORIES
                },
                "passed": True,
            }
            for name in MODELS
        }

        models["balanced"]["passed"] = False

        with (
            patch(
                "analysis.waivers.sustainable_waivers.cache_valid",
                return_value=True,
            ),
            patch(
                "analysis.waivers.sustainable_waivers.historical_confidence",
                return_value="HIGH",
            ),
            patch(
                "analysis.waivers.sustainable_waivers.evaluate_models",
                return_value=models,
            ),
        ):
            result = self.evaluate()

        self.assertEqual(result["decision"], "HOLD")

    def test_permanent_upgrade_requires_all_safeguards(self):
        models = {
            name: {
                "value_ratio": 1.2,
                "category_utility_gain": 0.2,
                "category_changes_per_game": {
                    category: 0.1
                    for category in CATEGORIES
                },
                "passed": True,
            }
            for name in MODELS
        }

        with (
            patch(
                "analysis.waivers.sustainable_waivers.cache_valid",
                return_value=True,
            ),
            patch(
                "analysis.waivers.sustainable_waivers.historical_confidence",
                return_value="HIGH",
            ),
            patch(
                "analysis.waivers.sustainable_waivers.evaluate_models",
                return_value=models,
            ),
        ):
            result = self.evaluate()

        self.assertEqual(
            result["decision"],
            "PERMANENT UPGRADE REVIEW",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
