"""Offline GM Action Center regression tests."""

import unittest

from datetime import datetime

import reporting.gm_action_center as gm


DATE = "2026-12-01"

NOW = datetime.fromisoformat(
    "2026-12-01T13:50:00-05:00"
)


class GMActionCenterTests(unittest.TestCase):

    def daily(self):
        return {
            "date": DATE,
            "generated_at":
                "2026-12-01T12:00:00-05:00",
            "refresh_quality": "COMPLETE",
            "changes": [],
            "skaters": [],
            "goalies": [],
        }

    def waiver(self):
        return {
            "date": DATE,
            "caps_enforced": True,
            "roster_decision": "HOLD",
            "protected_players": [],
            "priority_candidates": [],
            "candidates_evaluated": 126,
            "decision_counts": {"HOLD": 126},
        }

    def transaction(self, title, keys):
        return gm.recommendation(
            "Test",
            "TRADE REVIEW",
            title,
            "Test transaction",
            players=keys,
            transaction=True,
        )

    def test_missing_sources_are_blocked(self):
        result = gm.build_action_center(
            DATE, now=NOW
        )

        self.assertEqual(
            result["action_counts"]["BLOCKED"], 7
        )

        self.assertEqual(
            result["evidence_status"], "PARTIAL"
        )

    def test_complete_daily_hold(self):
        actions = gm.daily_actions(
            self.daily(), DATE, NOW
        )

        self.assertEqual(len(actions), 1)
        self.assertEqual(
            actions[0]["classification"], "HOLD"
        )

    def test_partial_daily_requires_verification(self):
        daily = self.daily()
        daily["refresh_quality"] = "PARTIAL"

        actions = gm.daily_actions(
            daily, DATE, NOW
        )

        self.assertEqual(
            actions[0]["classification"],
            "VERIFY NOW",
        )

    def test_stale_daily_requires_verification(self):
        daily = self.daily()

        daily["generated_at"] = (
            "2026-12-01T00:00:00-05:00"
        )

        actions = gm.daily_actions(
            daily, DATE, NOW
        )

        self.assertEqual(
            actions[0]["classification"],
            "VERIFY NOW",
        )

    def test_wrong_daily_date_rejected(self):
        with self.assertRaises(ValueError):
            gm.daily_actions(
                self.daily(),
                "2026-12-02",
                NOW,
            )

    def test_future_snapshot_rejected(self):
        daily = self.daily()

        daily["generated_at"] = (
            "2026-12-01T15:00:00-05:00"
        )

        with self.assertRaises(ValueError):
            gm.daily_actions(daily, DATE, NOW)

    def test_naive_timestamp_rejected(self):
        daily = self.daily()

        daily["generated_at"] = (
            "2026-12-01T12:00:00"
        )

        with self.assertRaises(ValueError):
            gm.daily_actions(daily, DATE, NOW)

    def test_waiver_hold_preserved(self):
        actions = gm.waiver_actions(
            self.waiver()
        )

        self.assertEqual(
            actions[0]["classification"], "HOLD"
        )

    def test_missing_caps_rejected(self):
        payload = self.waiver()
        payload["caps_enforced"] = False

        with self.assertRaises(ValueError):
            gm.waiver_actions(payload)

    def test_protected_drop_blocked(self):
        payload = self.waiver()

        payload["protected_players"] = [
            {"player_key": "A"}
        ]

        payload["priority_candidates"] = [
            {
                "add": "Incoming",
                "add_key": "B",
                "drop": "Protected",
                "drop_key": "A",
            }
        ]

        actions = gm.waiver_actions(payload)

        self.assertEqual(
            actions[0]["classification"], "BLOCKED"
        )

    def test_overlapping_trades_are_alternatives(self):
        first = self.transaction(
            "Trade A for B", ["A", "B"]
        )

        second = self.transaction(
            "Trade A for C", ["A", "C"]
        )

        gm.resolve_conflicts([first, second])

        self.assertEqual(
            len(first["alternatives"]), 1
        )

        self.assertEqual(
            len(second["alternatives"]), 1
        )

    def test_independent_transactions_not_conflicting(self):
        first = self.transaction(
            "Trade A for B", ["A", "B"]
        )

        second = self.transaction(
            "Trade C for D", ["C", "D"]
        )

        gm.resolve_conflicts([first, second])

        self.assertEqual(first["alternatives"], [])
        self.assertEqual(second["alternatives"], [])

    def test_no_automatic_transaction_authorization(self):
        action = self.transaction(
            "Trade A for B", ["A", "B"]
        )

        self.assertFalse(
            action["transaction_authorized"]
        )

        self.assertTrue(
            action["manual_review_required"]
        )

    def test_actions_sorted_by_priority(self):
        result = gm.build_action_center(
            DATE,
            daily=self.daily(),
            waivers=self.waiver(),
            now=NOW,
        )

        priorities = [
            row["priority"]
            for row in result["actions"]
        ]

        self.assertEqual(
            priorities, sorted(priorities)
        )

    def test_wrong_waiver_date_blocked(self):
        payload = self.waiver()
        payload["date"] = "2026-12-02"

        result = gm.build_action_center(
            DATE,
            waivers=payload,
            now=NOW,
        )

        actions = [
            row for row in result["actions"]
            if row["source"] == "Sustainable waivers"
        ]

        self.assertEqual(
            actions[0]["classification"], "BLOCKED"
        )

    def test_automatic_policy_rejected(self):
        payload = self.waiver()
        payload["automatic_transactions"] = True

        result = gm.build_action_center(
            DATE,
            waivers=payload,
            now=NOW,
        )

        actions = [
            row for row in result["actions"]
            if row["source"] == "Sustainable waivers"
        ]

        self.assertEqual(
            actions[0]["classification"], "BLOCKED"
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
