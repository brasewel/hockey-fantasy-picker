"""Offline tests for sustainable player valuation."""

import unittest

from analysis.trades.sustainable_valuation import (
    blend_category,
    historical_confidence,
    MODELS,
)


SEASONS = ["20252026", "20242025"]


def make_season(rate, games=82):
    return {
        "status": "AVAILABLE",
        "games": games,
        "rates": {
            "goals": rate,
            "assists": rate,
            "plus_minus": rate,
            "ppp": rate,
            "shots": rate,
            "blocks": None,
        },
    }


class SustainableValuationTests(unittest.TestCase):

    def setUp(self):
        self.player = {
            "games": 30,
            "rates": {
                "goals": 1.0,
                "blocks": 2.5,
            },
        }

        self.history = {
            "seasons": {
                SEASONS[0]: make_season(0.5),
                SEASONS[1]: make_season(0.25),
            }
        }

    def test_balanced_weighting(self):
        rate, weights = blend_category(
            self.player,
            self.history,
            SEASONS,
            "goals",
            MODELS["balanced"],
        )

        self.assertAlmostEqual(rate, 0.7)
        self.assertAlmostEqual(
            sum(weights.values()), 1.0
        )

    def test_missing_history_uses_current(self):
        rate, weights = blend_category(
            self.player,
            {},
            SEASONS,
            "goals",
            MODELS["balanced"],
        )

        self.assertEqual(rate, 1.0)
        self.assertEqual(weights["current"], 1.0)

    def test_blocks_preserved(self):
        rate, weights = blend_category(
            self.player,
            self.history,
            SEASONS,
            "blocks",
            MODELS["balanced"],
        )

        self.assertEqual(rate, 2.5)
        self.assertEqual(weights["current"], 1.0)

    def test_small_current_sample(self):
        self.player["games"] = 10

        _, weights = blend_category(
            self.player,
            self.history,
            SEASONS,
            "goals",
            MODELS["balanced"],
        )

        self.assertLess(weights["current"], 0.5)

    def test_small_historical_sample(self):
        self.history["seasons"][SEASONS[0]]["games"] = 5

        _, weights = blend_category(
            self.player,
            self.history,
            SEASONS,
            "goals",
            MODELS["balanced"],
        )

        self.assertEqual(weights["previous"], 0.0)

    def test_multiteam_season_excluded(self):
        self.history["seasons"][SEASONS[0]][
            "status"
        ] = "MULTI_TEAM_REVIEW"

        _, weights = blend_category(
            self.player,
            self.history,
            SEASONS,
            "goals",
            MODELS["balanced"],
        )

        self.assertEqual(weights["previous"], 0.0)

    def test_high_confidence(self):
        self.assertEqual(
            historical_confidence(
                self.history, SEASONS
            ),
            "HIGH",
        )

    def test_moderate_confidence(self):
        del self.history["seasons"][SEASONS[1]]

        self.assertEqual(
            historical_confidence(
                self.history, SEASONS
            ),
            "MODERATE",
        )

    def test_partial_confidence(self):
        self.history["seasons"][SEASONS[0]][
            "status"
        ] = "MULTI_TEAM_REVIEW"

        self.assertEqual(
            historical_confidence(
                self.history, SEASONS
            ),
            "PARTIAL",
        )

    def test_missing_confidence(self):
        self.assertEqual(
            historical_confidence({}, SEASONS),
            "MISSING",
        )

    def test_missing_current_rate_rejected(self):
        with self.assertRaises(ValueError):
            blend_category(
                self.player,
                self.history,
                SEASONS,
                "assists",
                MODELS["balanced"],
            )

    def test_missing_category_not_zero(self):
        self.history["seasons"][SEASONS[0]][
            "rates"
        ]["goals"] = None

        rate, weights = blend_category(
            self.player,
            self.history,
            SEASONS,
            "goals",
            MODELS["balanced"],
        )

        self.assertEqual(weights["previous"], 0.0)
        self.assertGreater(rate, 0.5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
