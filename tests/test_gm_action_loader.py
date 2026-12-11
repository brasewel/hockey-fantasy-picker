"""Offline regression tests for consolidated GM loading."""

import unittest

from datetime import datetime
from unittest.mock import patch

import reporting.gm_action_loader as loader


DATE = "2026-12-01"

NOW = datetime.fromisoformat(
    "2026-12-01T14:00:00-05:00"
)


class GMActionLoaderTests(unittest.TestCase):

    def setUp(self):
        self.daily = {
            "date": DATE,
            "generated_at":
                "2026-12-01T13:00:00-05:00",
            "refresh_quality": "COMPLETE",
            "changes": [],
            "skaters": [],
            "goalies": [],
        }

        self.forecast = {
            "snapshot_date": "2026-11-30",
            "current_rank": 2,
            "current_points": 78.5,
            "scenarios": {},
        }

        self.strategy = {
            "priority_order": [],
            "categories": {},
        }

        self.trades = {
            "snapshot_date": "2026-11-30",
            "results": [],
            "decision": "HOLD",
        }

        self.waivers = {
            "date": DATE,
            "caps_enforced": True,
            "roster_decision": "HOLD",
            "protected_players": [],
            "priority_candidates": [],
            "candidates_evaluated": 10,
            "decision_counts": {"HOLD": 10},
        }

        self.watchlist = {
            "eligible_candidates": 25,
            "sustainable_rankings": [],
            "historical_collection_targets": [],
        }

        self.ir = {
            "date": DATE,
            "occupancy": {"available_slots": 0},
            "sustainable_rankings": [],
        }

        self.goalies = {
            "date": DATE,
            "season": {
                "limit": 168,
                "projected_games": 139,
            },
            "workload": {
                "complete": True,
                "expected_usable_starts": 9.84,
            },
            "stress": {
                "transactions": [
                    {"positive_scenarios": 0}
                ],
                "scenario_count": 54,
            },
            "recovery": {
                "status": "NOT APPLICABLE",
            },
        }


        self.daily["skaters"] = [
            {"player_key": "A"}
        ]

        self.ownership = {
            "status": "PASSED",
            "errors": [],
            "ownership_conflicts": [],
            "owned_player_count": 1,
            "my_player_count": 1,
            "teams": {
                loader.TEAM_KEY: {
                    "player_keys": ["A"],
                },
            },
            "ownership": {
                "A": {
                    "player_key": "A",
                    "name": "Test Player",
                    "team_key": loader.TEAM_KEY,
                    "my_player": True,
                },
            },
        }

        self.mocks = {}

        replacements = {
            "build_daily_goalie_review": {
                "decision": "PARTIAL REVIEW",
                "recommendations": [],
                "best_combination": None,
            },
            "load_ownership_evidence": (
                self.ownership, set()
            ),
            "resolve_target_date": DATE,
            "fingerprints": {"source": "hash"},
            "load_daily_snapshot": self.daily,
            "validate_daily_snapshot": {},
            "load_enhanced": {},
            "load_valid_trade_analysis": (
                {}, {}, self.trades
            ),
            "load_valid_waiver_analysis": (
                self.waivers, self.watchlist
            ),
            "load_valid_ir_analysis": self.ir,
            "load_valid_goalie_analysis": self.goalies,
        }

        for name, value in replacements.items():
            patcher = patch.object(
                loader,
                name,
                return_value=value,
            )

            self.mocks[name] = patcher.start()
            self.addCleanup(patcher.stop)

        patcher = patch.object(
            loader,
            "read_json",
            side_effect=lambda name: {
                "league_analysis.json": {
                    "standings": [],
                },
                "category_strategy.json":
                    self.strategy,
                "season_forecast.json":
                    self.forecast,
            }[name],
        )

        patcher.start()
        self.addCleanup(patcher.stop)

    def load(self):
        return loader.load_action_center(
            DATE, now=NOW
        )

    def test_valid_sources_loaded(self):
        result = self.load()

        self.assertEqual(
            result["action_counts"]["BLOCKED"],
            0,
        )

        self.assertEqual(
            result["evidence_status"],
            "AVAILABLE",
        )

    def test_trade_tuple_unpacked(self):
        result = self.load()

        actions = [
            row for row in result["actions"]
            if row["source"] == "Trade intelligence"
        ]

        self.assertEqual(
            actions[0]["classification"],
            "HOLD",
        )

    def test_waiver_tuple_unpacked(self):
        result = self.load()

        self.assertEqual(
            result["waiver_discovery"][
                "eligible_candidates"
            ],
            25,
        )

    def test_requested_date_forwarded(self):
        self.load()

        for name in (
            "load_daily_snapshot",
            "load_enhanced",
            "load_valid_waiver_analysis",
            "load_valid_ir_analysis",
            "load_valid_goalie_analysis",
        ):
            self.mocks[name].assert_called_once_with(
                DATE
            )

    def test_missing_trade_source_isolated(self):
        self.mocks[
            "load_valid_trade_analysis"
        ].side_effect = ValueError("Stale trade cache")

        result = self.load()

        self.assertEqual(
            result["source_health"][
                "Trade intelligence"
            ]["status"],
            "UNAVAILABLE",
        )

        self.assertEqual(
            result["source_health"][
                "Championship goalies"
            ]["status"],
            "AVAILABLE",
        )

    def test_trade_snapshot_mismatch_blocked(self):
        self.trades["snapshot_date"] = "2026-11-29"

        result = self.load()

        self.assertEqual(
            result["source_health"][
                "Trade intelligence"
            ]["status"],
            "UNAVAILABLE",
        )

    def test_missing_daily_snapshot_blocked(self):
        self.mocks[
            "load_daily_snapshot"
        ].return_value = None

        self.mocks[
            "validate_daily_snapshot"
        ].side_effect = ValueError("Missing snapshot")

        result = self.load()

        self.assertIsNone(
            result["daily_snapshot"]
        )

        self.assertEqual(
            result["evidence_status"],
            "PARTIAL",
        )

    def test_partial_snapshot_preserved(self):
        self.daily["refresh_quality"] = "PARTIAL"

        result = self.load()

        self.assertEqual(
            result["daily_snapshot"][
                "refresh_quality"
            ],
            "PARTIAL",
        )

    def test_concurrent_source_change_rejected(self):
        self.mocks["fingerprints"].side_effect = [
            {"source": "before"},
            {"source": "after"},
        ]

        with self.assertRaises(RuntimeError):
            self.load()


    def test_daily_goalie_review_loaded(self):
        result = self.load()

        self.assertIsNotNone(
            result["daily_goalie_review"]
        )

        self.assertTrue(
            result["daily_goalie_review"]["advisory_only"]
        )

        self.mocks[
            "build_daily_goalie_review"
        ].assert_called_once()

    def test_daily_goalie_failure_isolated(self):
        self.mocks[
            "build_daily_goalie_review"
        ].side_effect = ValueError("Missing projections")

        result = self.load()

        self.assertIsNone(
            result["daily_goalie_review"]
        )

        self.assertEqual(
            result["evidence_status"], "PARTIAL"
        )

    def test_goalie_review_requires_roster_match(self):
        self.daily["skaters"] = [
            {"player_key": "X"}
        ]

        result = self.load()

        self.assertIsNone(
            result["daily_goalie_review"]
        )

        self.mocks[
            "build_daily_goalie_review"
        ].assert_not_called()

    def test_no_transaction_authorization(self):
        result = self.load()

        self.assertFalse(
            result["automatic_transactions"]
        )

        self.assertTrue(all(
            not row["transaction_authorized"]
            for row in result["actions"]
        ))


if __name__ == "__main__":
    unittest.main(verbosity=2)


class DetailedReportRosterTests(unittest.TestCase):
    def test_owned_unevaluated_goalie_and_mismatch(self):
        team = "mine"
        ownership = {k: {"player_key": k, "team_key": team, "my_player": True} for k in ("A", "Demko")}
        payload = {"status": "PASSED", "errors": [], "ownership_conflicts": [],
                   "ownership": ownership, "owned_player_count": 2,
                   "my_player_count": 2, "teams": {team: {"player_keys": ["A", "Demko"]}},
                   "unevaluated_owned_keys": ["Demko"]}
        daily = {"date": DATE, "generated_at": datetime.now().astimezone().isoformat(),
                 "skaters": [{"player_key": "A"}], "goalies": [{"player_key": "Demko"}]}
        with patch.object(loader, "TEAM_KEY", team), patch.object(loader, "load_ownership_evidence", return_value=(payload, set())):
            loader.validate_report_roster(daily, DATE)
            daily["goalies"] = [{"player_key": "unexpected"}]
            with self.assertRaises(ValueError):
                loader.validate_report_roster(daily, DATE)
            with self.assertRaises(ValueError):
                loader.validate_report_roster(None, DATE)
