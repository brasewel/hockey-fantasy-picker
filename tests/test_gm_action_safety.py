"""Offline GM recommendation safety tests."""

import unittest

from copy import deepcopy
from datetime import datetime

import reporting.gm_action_center as gm
import reporting.gm_action_safety as safety


DATE = "2026-12-01"
NOW = datetime.fromisoformat(
    "2026-12-01T18:00:00-05:00"
)

MY_TEAM = "team-1"
PARTNER = "team-2"


class GMActionSafetyTests(unittest.TestCase):

    def setUp(self):
        self.payload = {
            "status": "PASSED",
            "errors": [],
            "ownership_conflicts": [],
            "owned_player_count": 2,
            "my_player_count": 1,
            "teams": {
                MY_TEAM: {
                    "player_keys": ["A"],
                },
                PARTNER: {
                    "player_keys": ["B"],
                },
            },
            "ownership": {
                "A": {
                    "player_key": "A",
                    "name": "Outgoing",
                    "team_key": MY_TEAM,
                    "my_player": True,
                },
                "B": {
                    "player_key": "B",
                    "name": "Incoming",
                    "team_key": PARTNER,
                    "my_player": False,
                },
            },
        }

        self.daily = {
            "date": DATE,
            "generated_at":
                "2026-12-01T17:00:00-05:00",
            "refresh_quality": "COMPLETE",
            "skaters": [
                {"player_key": "A"}
            ],
            "goalies": [],
        }

        self.screening = {
            "franchise_players": [],
            "trades": [
                {
                    "offer_key": "A",
                    "request_key": "B",
                    "partner": "Partner",
                    "partner_key": PARTNER,
                }
            ],
        }

        self.trade = gm.recommendation(
            "Trade intelligence",
            "TRADE REVIEW",
            "Review trade",
            "Test",
            players=["A", "B"],
            evidence={
                "offer_key": "A",
                "request_key": "B",
                "offer": "Outgoing",
                "request": "Incoming",
                "partner": "Partner",
            },
            transaction=True,
        )

        self.waiver = gm.recommendation(
            "Sustainable waivers",
            "ROSTER REVIEW",
            "Review waiver",
            "Test",
            players=["A", "C"],
            evidence={
                "add_key": "C",
                "drop_key": "A",
            },
            transaction=True,
        )

    def ownership(self):
        return safety.validate_ownership(
            self.payload,
            MY_TEAM,
        )

    def test_valid_ownership(self):
        self.assertEqual(
            len(self.ownership()), 2
        )

    def test_failed_validation_rejected(self):
        self.payload["status"] = "FAILED"

        with self.assertRaises(ValueError):
            self.ownership()

    def test_ownership_count_mismatch(self):
        self.payload["owned_player_count"] = 3

        with self.assertRaises(ValueError):
            self.ownership()

    def test_player_identity_mismatch(self):
        self.payload["ownership"]["A"][
            "player_key"
        ] = "X"

        with self.assertRaises(ValueError):
            self.ownership()

    def test_ownership_flag_mismatch(self):
        self.payload["ownership"]["A"][
            "my_player"
        ] = False

        with self.assertRaises(ValueError):
            self.ownership()

    def test_matching_daily_roster(self):
        result = safety.reconcile_daily_roster(
            self.daily,
            self.ownership(),
            MY_TEAM,
        )

        self.assertTrue(result["consistent"])

    def test_daily_roster_mismatch(self):
        self.daily["skaters"] = [
            {"player_key": "X"}
        ]

        result = safety.reconcile_daily_roster(
            self.daily,
            self.ownership(),
            MY_TEAM,
        )

        self.assertFalse(result["consistent"])
        self.assertEqual(
            result["missing_from_daily"], ["A"]
        )

    def test_duplicate_daily_player_rejected(self):
        self.daily["goalies"] = [
            {"player_key": "A"}
        ]

        with self.assertRaises(ValueError):
            safety.reconcile_daily_roster(
                self.daily,
                self.ownership(),
                MY_TEAM,
            )

    def test_valid_trade(self):
        result = safety.validate_trade(
            self.trade,
            self.ownership(),
            self.screening,
            MY_TEAM,
        )

        self.assertTrue(
            result["ownership_verified"]
        )

        self.assertFalse(
            result["live_ownership_verified"]
        )

    def test_wrong_trade_partner(self):
        self.screening["trades"][0][
            "partner_key"
        ] = "team-3"

        with self.assertRaises(ValueError):
            safety.validate_trade(
                self.trade,
                self.ownership(),
                self.screening,
                MY_TEAM,
            )

    def test_franchise_trade_blocked(self):
        self.screening["franchise_players"] = [
            "Outgoing"
        ]

        with self.assertRaises(ValueError):
            safety.validate_trade(
                self.trade,
                self.ownership(),
                self.screening,
                MY_TEAM,
            )

    def test_missing_trade_screening_rejected(self):
        self.screening["trades"] = []

        with self.assertRaises(ValueError):
            safety.validate_trade(
                self.trade,
                self.ownership(),
                self.screening,
                MY_TEAM,
            )

    def test_valid_waiver(self):
        result = safety.validate_waiver(
            self.waiver,
            self.ownership(),
            set(),
            MY_TEAM,
            {"C"},
        )

        self.assertTrue(
            result["cached_availability_verified"]
        )

    def test_protected_drop_rejected(self):
        with self.assertRaises(ValueError):
            safety.validate_waiver(
                self.waiver,
                self.ownership(),
                {"A"},
                MY_TEAM,
                {"C"},
            )

    def test_owned_waiver_player_rejected(self):
        self.waiver["evidence"]["add_key"] = "B"

        with self.assertRaises(ValueError):
            safety.validate_waiver(
                self.waiver,
                self.ownership(),
                set(),
                MY_TEAM,
                {"B"},
            )

    def test_missing_availability_rejected(self):
        with self.assertRaises(ValueError):
            safety.validate_waiver(
                self.waiver,
                self.ownership(),
                set(),
                MY_TEAM,
            )

    def test_absent_available_player_rejected(self):
        with self.assertRaises(ValueError):
            safety.validate_waiver(
                self.waiver,
                self.ownership(),
                set(),
                MY_TEAM,
                {"X"},
            )

    def apply(self, actions):
        return safety.apply_safeguards(
            {
                "date": DATE,
                "actions": actions,
                "evidence_status": "AVAILABLE",
            },
            self.payload,
            self.daily,
            self.screening,
            {"protected_players": []},
            MY_TEAM,
            NOW,
            available_keys={"C"},
        )

    def test_stale_complete_snapshot_is_partial(self):
        self.daily["generated_at"] = (
            "2026-12-01T00:00:00-05:00"
        )

        result = self.apply([self.trade])

        self.assertEqual(
            result["evidence_status"], "PARTIAL"
        )

        self.assertFalse(
            result["safety"]["daily_fresh"]
        )

    def test_roster_mismatch_blocks_trade(self):
        self.daily["skaters"] = [
            {"player_key": "X"}
        ]

        result = self.apply([self.trade])

        self.assertEqual(
            result["actions"][0]["classification"],
            "BLOCKED",
        )

    def test_stale_lineup_review_blocked(self):
        self.daily["refresh_quality"] = "PARTIAL"

        action = gm.recommendation(
            "Daily lineup",
            "LINEUP REVIEW",
            "Review lineup",
            "Test",
        )

        result = self.apply([action])

        self.assertEqual(
            result["actions"][0]["classification"],
            "BLOCKED",
        )

    def test_original_recommendation_not_modified(self):
        before = deepcopy(self.trade)

        self.apply([self.trade])

        self.assertEqual(self.trade, before)

    def test_no_automatic_authorization(self):
        result = self.apply([
            self.trade,
            self.waiver,
        ])

        self.assertFalse(
            result["automatic_transactions"]
        )

        self.assertTrue(all(
            not row["transaction_authorized"]
            for row in result["actions"]
        ))


if __name__ == "__main__":
    unittest.main(verbosity=2)
