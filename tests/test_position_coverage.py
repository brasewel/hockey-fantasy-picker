"""Offline tests for position-specific roster protection."""

import unittest

from analysis.trades.trade_intelligence import preserves_coverage


def player(key, positions, healthy=True):
    return {
        "player_key": key,
        "positions": positions,
        "healthy": healthy,
    }


class PositionCoverageTests(unittest.TestCase):

    def test_equal_capacity_different_position(self):
        outgoing = player("1", ["C"])
        incoming = player("2", ["D"])

        self.assertFalse(
            preserves_coverage(
                [outgoing], outgoing, incoming
            )
        )

    def test_same_position_replacement(self):
        outgoing = player("1", ["C"])
        incoming = player("2", ["C"])

        self.assertTrue(
            preserves_coverage(
                [outgoing], outgoing, incoming
            )
        )

    def test_surplus_center_can_be_replaced(self):
        roster = [
            player("1", ["C"]),
            player("2", ["C"]),
            player("3", ["C"]),
        ]

        incoming = player("4", ["D"])

        self.assertTrue(
            preserves_coverage(
                roster, roster[2], incoming
            )
        )

    def test_required_center_depth_preserved(self):
        roster = [
            player("1", ["C"]),
            player("2", ["C"]),
        ]

        incoming = player("3", ["D"])

        self.assertFalse(
            preserves_coverage(
                roster, roster[1], incoming
            )
        )

    def test_multi_position_flexibility_preserved(self):
        outgoing = player("1", ["C", "LW"])
        incoming = player("2", ["C", "LW", "RW"])

        self.assertTrue(
            preserves_coverage(
                [outgoing], outgoing, incoming
            )
        )

    def test_multi_position_flexibility_loss(self):
        outgoing = player("1", ["C", "LW"])
        incoming = player("2", ["C"])

        self.assertFalse(
            preserves_coverage(
                [outgoing], outgoing, incoming
            )
        )

    def test_injured_player_not_counted_as_depth(self):
        roster = [
            player("1", ["C"]),
            player("2", ["C"]),
            player("3", ["C"], healthy=False),
        ]

        incoming = player("4", ["D"])

        self.assertFalse(
            preserves_coverage(
                roster, roster[1], incoming
            )
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
