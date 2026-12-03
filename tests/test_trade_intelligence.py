"""Offline regression tests for trade intelligence."""

import unittest

from analysis.trades.trade_intelligence import (
    CATEGORIES,
    extract_rates,
    category_baselines,
    value_players,
    filled_positions,
    preserves_coverage,
    evaluate_trade,
)


def make_player(
    name,
    key,
    positions,
    rates=None,
    healthy=True,
):
    rates = rates or {
        category: 1.0
        for category in CATEGORIES
    }

    return {
        "name": name,
        "player_key": key,
        "team_key": "team.1",
        "team_name": "Example Team",
        "positions": positions,
        "healthy": healthy,
        "games": 25,
        "rates": rates,
        "adjusted_rates": dict(rates),
        "category_values": dict(rates),
        "general_value": 1.0,
    }


class TradeIntelligenceTests(unittest.TestCase):

    def test_extract_numeric_rates(self):
        player = {
            "rates": {
                stat_id: 1.0
                for stat_id in CATEGORIES.values()
            }
        }

        result = extract_rates(player)

        self.assertEqual(
            set(result), set(CATEGORIES)
        )

    def test_missing_rate_rejected(self):
        self.assertIsNone(
            extract_rates({"rates": {"1": 0.5}})
        )

    def test_nonfinite_rate_rejected(self):
        rates = {
            stat_id: 1.0
            for stat_id in CATEGORIES.values()
        }

        rates["1"] = float("nan")

        self.assertIsNone(
            extract_rates({"rates": rates})
        )

    def test_sample_regression(self):
        players = [
            make_player(
                "Average", "1", ["C"]
            ),
            make_player(
                "Average Two", "2", ["C"]
            ),
            make_player(
                "High Rate",
                "3",
                ["C"],
                {
                    category: 3.0
                    for category in CATEGORIES
                },
            ),
        ]

        baseline = category_baselines(players)

        valued = value_players(
            players, baseline
        )

        adjusted = valued[2][
            "adjusted_rates"
        ]["goals"]

        self.assertGreater(adjusted, 1.0)
        self.assertLess(adjusted, 3.0)

    def test_single_player_not_double_counted(self):
        roster = [
            make_player(
                "Flexible",
                "1",
                ["C", "LW", "RW"],
            )
        ]

        self.assertEqual(
            filled_positions(roster), 1
        )

    def test_position_capacity(self):
        roster = [
            make_player(
                f"Center {i}", str(i), ["C"]
            )
            for i in range(5)
        ]

        self.assertEqual(
            filled_positions(roster), 2
        )

    def test_position_coverage_loss(self):
        roster = [
            make_player("Center One", "1", ["C"]),
            make_player("Center Two", "2", ["C"]),
            make_player("Defense", "3", ["D"]),
        ]

        incoming = make_player(
            "Another Center", "4", ["C"]
        )

        self.assertFalse(
            preserves_coverage(
                roster, roster[2], incoming
            )
        )

    def test_position_coverage_preserved(self):
        outgoing = make_player(
            "Defense One", "1", ["D"]
        )

        incoming = make_player(
            "Defense Two", "2", ["D"]
        )

        self.assertTrue(
            preserves_coverage(
                [outgoing], outgoing, incoming
            )
        )

    def test_franchise_protection(self):
        outgoing = make_player(
            "Connor McDavid", "1", ["C"]
        )

        incoming = make_player(
            "Other Player", "2", ["C"]
        )

        weights = {
            category: 1 / len(CATEGORIES)
            for category in CATEGORIES
        }

        self.assertIsNone(
            evaluate_trade(
                outgoing,
                incoming,
                [outgoing],
                [incoming],
                weights,
                weights,
            )
        )

    def test_injured_player_rejected(self):
        outgoing = make_player(
            "Healthy", "1", ["C"]
        )

        incoming = make_player(
            "Injured",
            "2",
            ["C"],
            healthy=False,
        )

        weights = {
            category: 1 / len(CATEGORIES)
            for category in CATEGORIES
        }

        self.assertIsNone(
            evaluate_trade(
                outgoing,
                incoming,
                [outgoing],
                [incoming],
                weights,
                weights,
            )
        )

    def test_mutually_beneficial_trade(self):
        outgoing_rates = {
            category: 0.0
            for category in CATEGORIES
        }

        incoming_rates = dict(outgoing_rates)

        outgoing_rates["assists"] = 1.0
        incoming_rates["goals"] = 1.0

        outgoing = make_player(
            "Outgoing", "1", ["C"],
            outgoing_rates,
        )

        incoming = make_player(
            "Incoming", "2", ["C"],
            incoming_rates,
        )

        my_weights = {
            category: 0.0
            for category in CATEGORIES
        }

        partner_weights = dict(my_weights)

        my_weights["goals"] = 1.0
        partner_weights["assists"] = 1.0

        result = evaluate_trade(
            outgoing,
            incoming,
            [outgoing],
            [incoming],
            my_weights,
            partner_weights,
        )

        self.assertIsNotNone(result)

        self.assertGreater(
            result["my_utility_gain"], 0
        )

        self.assertGreater(
            result["partner_utility_gain"], 0
        )

    def test_unfair_trade_rejected(self):
        outgoing = make_player(
            "Outgoing", "1", ["C"]
        )

        incoming = make_player(
            "Incoming", "2", ["C"]
        )

        incoming["general_value"] = 0.5

        weights = {
            category: 1 / len(CATEGORIES)
            for category in CATEGORIES
        }

        self.assertIsNone(
            evaluate_trade(
                outgoing,
                incoming,
                [outgoing],
                [incoming],
                weights,
                weights,
            )
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
