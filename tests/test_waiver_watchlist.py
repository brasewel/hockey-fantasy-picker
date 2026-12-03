"""Offline tests for sustainable waiver discovery."""

import unittest

from analysis.waivers.waiver_watchlist import sustainable_profile
from analysis.trades.sustainable_valuation import MODELS
from analysis.trades.trade_intelligence import CATEGORIES


SEASONS = ["20252026", "20242025"]


def historical_season(rate):
    return {
        "status": "AVAILABLE",
        "games": 82,
        "rates": {
            category: (
                None if category == "blocks"
                else rate
            )
            for category in CATEGORIES
        },
    }


class WaiverWatchlistTests(unittest.TestCase):

    def setUp(self):
        self.player = {
            "player_key": "player.1",
            "name": "Example Player",
            "games": 30,
            "rates": {
                category: 1.0
                for category in CATEGORIES
            },
        }

        self.history = {
            "seasons": {
                SEASONS[0]: historical_season(0.5),
                SEASONS[1]: historical_season(0.25),
            }
        }

        self.baselines = {
            category: {
                "center": 0.5,
                "scale": 1.0,
            }
            for category in CATEGORIES
        }

        self.weights = {
            category: 1 / len(CATEGORIES)
            for category in CATEGORIES
        }

    def profile(self):
        return sustainable_profile(
            self.player,
            self.history,
            SEASONS,
            self.baselines,
            self.weights,
        )

    def test_all_models_evaluated(self):
        self.assertEqual(
            set(self.profile()["models"]),
            set(MODELS),
        )

    def test_high_confidence_ranking(self):
        result = self.profile()

        self.assertEqual(
            result["confidence"], "HIGH"
        )
        self.assertTrue(result["ranking_eligible"])

    def test_missing_history_not_ranked(self):
        self.history = {}

        self.assertFalse(
            self.profile()["ranking_eligible"]
        )

    def test_rookie_history_not_ranked(self):
        self.history = {
            "seasons": {
                season: {
                    "status": "NO_NHL_HISTORY",
                    "games": 0,
                    "rates": {},
                }
                for season in SEASONS
            }
        }

        result = self.profile()

        self.assertEqual(
            result["confidence"], "LOW"
        )
        self.assertFalse(result["ranking_eligible"])

    def test_minimum_utility(self):
        result = self.profile()

        self.assertEqual(
            result["minimum_utility"],
            min(
                model["category_utility"]
                for model in result["models"].values()
            ),
        )

    def test_model_spread(self):
        result = self.profile()

        self.assertAlmostEqual(
            result["model_spread"],
            result["maximum_utility"]
            - result["minimum_utility"],
            places=6,
        )

    def test_blocks_preserved(self):
        result = self.profile()

        for model in result["models"].values():
            self.assertEqual(
                model["rates"]["blocks"], 1.0
            )

    def test_no_transaction_authorization(self):
        result = self.profile()

        self.assertNotIn("transaction_approved", result)
        self.assertNotIn("add_key", result)
        self.assertNotIn("drop_key", result)


if __name__ == "__main__":
    unittest.main(verbosity=2)
