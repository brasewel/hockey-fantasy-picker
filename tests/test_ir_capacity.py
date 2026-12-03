"""Offline regression tests for IR roster capacity."""

import unittest

from analysis.skaters.roster_opportunities import assess_ir_capacity


CAPACITY = {
    "C": 2,
    "LW": 2,
    "RW": 2,
    "D": 4,
    "G": 2,
    "BN": 4,
    "IR": 2,
}


def daily_roster(*positions):
    return {
        "skaters": [
            {"current": position}
            for position in positions
        ],
        "goalies": [],
    }


class IRCapacityTests(unittest.TestCase):

    def test_empty_ir(self):
        result = assess_ir_capacity(
            daily_roster("C"), CAPACITY
        )
        self.assertEqual(result["available_slots"], 2)

    def test_one_occupied_ir(self):
        result = assess_ir_capacity(
            daily_roster("C", "IR"), CAPACITY
        )
        self.assertEqual(result["available_slots"], 1)

    def test_full_ir(self):
        result = assess_ir_capacity(
            daily_roster("IR", "IR"), CAPACITY
        )
        self.assertEqual(result["available_slots"], 0)

    def test_active_capacity(self):
        result = assess_ir_capacity(
            daily_roster(), CAPACITY
        )
        self.assertEqual(result["active_capacity"], 16)

    def test_ir_not_counted_as_active(self):
        result = assess_ir_capacity(
            daily_roster("C", "IR"), CAPACITY
        )
        self.assertEqual(result["active_occupied"], 1)

    def test_full_active_roster(self):
        positions = [
            position
            for position, count in CAPACITY.items()
            if position != "IR"
            for _ in range(count)
        ]

        result = assess_ir_capacity(
            daily_roster(*positions, "IR"),
            CAPACITY,
        )

        self.assertEqual(result["active_vacancies"], 0)
        self.assertEqual(result["available_slots"], 1)

    def test_unknown_position_rejected(self):
        with self.assertRaises(ValueError):
            assess_ir_capacity(
                daily_roster("UNKNOWN"), CAPACITY
            )

    def test_overcapacity_rejected(self):
        with self.assertRaises(ValueError):
            assess_ir_capacity(
                daily_roster("IR", "IR", "IR"),
                CAPACITY,
            )

    def test_direct_to_ir_not_assumed(self):
        result = assess_ir_capacity(
            daily_roster(), CAPACITY
        )
        self.assertFalse(
            result["direct_to_ir_verified"]
        )

    def test_acquisition_requires_review(self):
        result = assess_ir_capacity(
            daily_roster(), CAPACITY
        )
        self.assertTrue(
            result["acquisition_requires_review"]
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
