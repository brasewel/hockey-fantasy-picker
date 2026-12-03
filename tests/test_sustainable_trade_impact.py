"""Offline tests for sustainable trade championship analysis."""

import unittest

from analysis.trades.sustainable_trade_impact import (
    adjusted_trade,
    summarize,
    PRODUCTION_CASES,
)


def make_trade():
    return {
        "offer": "Outgoing Player",
        "offer_key": "player.1",
        "request": "Incoming Player",
        "request_key": "player.2",
        "partner": "Example Team",
        "partner_key": "team.2",
        "decision": "SUSTAINABLE TRADE REVIEW",
        "models_passed": 3,
        "offer_confidence": "HIGH",
        "request_confidence": "HIGH",
        "reasons": [],
        "models": {
            "balanced": {
                "category_changes_per_game": {
                    "goals": 0.2,
                    "assists": 0.3,
                    "plus_minus": -0.1,
                    "ppp": 0.1,
                    "shots": 0.5,
                    "blocks": -0.4,
                }
            }
        },
    }


def make_scenarios():
    return [
        {
            "production_assumption": quality,
            "my_roto_gain": gain,
            "margin_change": margin,
            "protected_category_losses": {},
            "baseline_rank": 1,
            "projected_rank": 1,
        }
        for quality, gain, margin in (
            ("conservative", 1, 1),
            ("neutral", 2, 3),
            ("favorable", 3, 4),
            ("zero_impact", 0, 0),
            ("adverse_reversal", -1, -2),
        )
    ]


class SustainableTradeImpactTests(unittest.TestCase):

    def setUp(self):
        self.trade = make_trade()
        self.scenarios = make_scenarios()

    def test_neutral_rates(self):
        result = adjusted_trade(
            self.trade, "balanced", 1.0
        )

        self.assertAlmostEqual(
            result["category_changes_per_game"]["goals"],
            0.2,
        )

    def test_zero_impact_rates(self):
        result = adjusted_trade(
            self.trade, "balanced", 0.0
        )

        self.assertTrue(all(
            value == 0
            for value in result[
                "category_changes_per_game"
            ].values()
        ))

    def test_adverse_reversal(self):
        result = adjusted_trade(
            self.trade, "balanced", -0.5
        )

        self.assertAlmostEqual(
            result["category_changes_per_game"]["goals"],
            -0.1,
        )

        self.assertAlmostEqual(
            result["category_changes_per_game"]["blocks"],
            0.2,
        )

    def test_original_trade_unchanged(self):
        adjusted_trade(
            self.trade, "balanced", -0.5
        )

        self.assertEqual(
            self.trade["models"]["balanced"][
                "category_changes_per_game"
            ]["goals"],
            0.2,
        )

    def test_priority_review(self):
        result = summarize(
            self.trade, self.scenarios
        )

        self.assertEqual(
            result["decision"],
            "PRIORITY MANUAL REVIEW",
        )

    def test_historical_caution_not_promoted(self):
        self.trade["decision"] = (
            "CAUTION - TRADE REVIEW"
        )
        self.trade["models_passed"] = 2

        result = summarize(
            self.trade, self.scenarios
        )

        self.assertEqual(
            result["decision"],
            "CAUTION - MANUAL REVIEW",
        )

    def test_negative_normal_gain_rejected(self):
        self.scenarios[0]["my_roto_gain"] = -1

        result = summarize(
            self.trade, self.scenarios
        )

        self.assertEqual(result["decision"], "HOLD")

    def test_negative_conservative_margin_rejected(self):
        self.scenarios[0]["margin_change"] = -1

        result = summarize(
            self.trade, self.scenarios
        )

        self.assertEqual(result["decision"], "HOLD")

    def test_protected_category_loss_rejected(self):
        self.scenarios[0][
            "protected_category_losses"
        ] = {"blocks": -2}

        result = summarize(
            self.trade, self.scenarios
        )

        self.assertEqual(result["decision"], "HOLD")

    def test_rank_regression_rejected(self):
        self.scenarios[0]["projected_rank"] = 2

        result = summarize(
            self.trade, self.scenarios
        )

        self.assertEqual(result["decision"], "HOLD")

    def test_severe_adverse_risk_prevents_priority(self):
        self.scenarios[-1]["my_roto_gain"] = -3

        result = summarize(
            self.trade, self.scenarios
        )

        self.assertEqual(
            result["decision"],
            "CAUTION - MANUAL REVIEW",
        )

    def test_all_production_cases_present(self):
        self.assertEqual(
            set(PRODUCTION_CASES),
            {
                "conservative",
                "neutral",
                "favorable",
                "zero_impact",
                "adverse_reversal",
            },
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
