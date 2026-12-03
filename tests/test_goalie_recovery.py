"""Offline regression tests for goalie recovery planning."""

import unittest

from copy import deepcopy

from analysis.goalies.goalie_recovery import (
    recovery_schedule,
    restrict_before_recovery,
    activation_requirements,
)

from tests.test_goalie_workload import workload


DATE = "2026-12-01"

DATES = [
    "2026-12-01",
    "2026-12-03",
    "2026-12-05",
    "2026-12-09",
    "2026-12-12",
]


class GoalieRecoveryTests(unittest.TestCase):

    def setUp(self):
        self.incoming = workload(
            "Shesterkin",
            "NYR",
            starts=None,
            dates=DATES,
            status="IR-LT",
        )

        self.outgoing = workload(
            "Garand",
            "NYR",
            starts=3,
            dates=DATES,
        )

        self.intelligence = {
            "schedule_complete": True,
            "upcoming_games": [
                {"date": day}
                for day in DATES
            ],
        }

    def recover(self, offset=0, probability=0.6):
        return recovery_schedule(
            self.incoming,
            self.intelligence,
            DATE,
            offset,
            probability,
        )

    def test_immediate_recovery(self):
        result = self.recover()

        self.assertEqual(
            result["status"], "Unflagged"
        )

        self.assertAlmostEqual(
            result["estimated_starts_next_14"],
            3.0,
        )

    def test_delayed_recovery(self):
        result = self.recover(offset=4)

        self.assertEqual(
            result["game_dates"],
            DATES[2:],
        )

        self.assertAlmostEqual(
            result["estimated_starts_next_14"],
            1.8,
        )

    def test_late_recovery(self):
        result = self.recover(offset=9)

        self.assertEqual(
            result["game_dates"],
            ["2026-12-12"],
        )

    def test_original_player_not_modified(self):
        original = deepcopy(self.incoming)

        self.recover()

        self.assertEqual(
            self.incoming, original
        )

    def test_incomplete_schedule_rejected(self):
        self.intelligence[
            "schedule_complete"
        ] = False

        with self.assertRaises(ValueError):
            self.recover()

    def test_invalid_probability_rejected(self):
        with self.assertRaises(ValueError):
            self.recover(probability=1.1)

    def test_invalid_recovery_day_rejected(self):
        with self.assertRaises(ValueError):
            self.recover(offset=14)

    def test_outgoing_retained_before_recovery(self):
        result = restrict_before_recovery(
            self.outgoing,
            DATE,
            4,
        )

        self.assertEqual(
            result["game_dates"],
            DATES[:2],
        )

        self.assertAlmostEqual(
            result["estimated_starts_next_14"],
            1.2,
        )

    def test_immediate_replacement(self):
        result = restrict_before_recovery(
            self.outgoing,
            DATE,
            0,
        )

        self.assertEqual(
            result["estimated_starts_next_14"],
            0,
        )

    def test_no_schedule_overlap(self):
        incoming = self.recover(offset=4)

        outgoing = restrict_before_recovery(
            self.outgoing, DATE, 4
        )

        self.assertFalse(
            set(incoming["game_dates"])
            & set(outgoing["game_dates"])
        )

    def test_full_roster_requires_review(self):
        result = activation_requirements(
            {"active_vacancies": 0},
            False,
        )

        self.assertEqual(
            result[
                "vacancies_needed_without_replacement"
            ],
            1,
        )

        self.assertTrue(
            result["replacement_review_required"]
        )

    def test_existing_vacancy(self):
        result = activation_requirements(
            {"active_vacancies": 1},
            False,
        )

        self.assertEqual(
            result[
                "vacancies_needed_without_replacement"
            ],
            0,
        )

    def test_protected_replacement_blocked(self):
        result = activation_requirements(
            {"active_vacancies": 0},
            True,
        )

        self.assertTrue(
            result["protected_replacement_blocked"]
        )

    def test_no_automatic_authorization(self):
        result = activation_requirements(
            {"active_vacancies": 0},
            False,
        )

        self.assertFalse(
            result["activation_authorized"]
        )

        self.assertFalse(
            result["drop_authorized"]
        )

        self.assertFalse(
            result["recovery_verified"]
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
