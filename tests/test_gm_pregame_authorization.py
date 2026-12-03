"""Offline execution-time authorization tests."""

import unittest

from datetime import datetime
from unittest.mock import patch

import automation.gm_pregame_authorization as authorization


class PreGameAuthorizationTests(unittest.TestCase):

    def setUp(self):
        self.now = datetime.fromisoformat(
            "2026-12-01T18:00:00-05:00"
        )

        self.day = self.now.date().isoformat()

        self.candidate = {
            "player_key": "goalie-a",
            "decision": "REFRESH",
            "nhl_game_id": 2026020456,
            "authoritative_game_time": True,
            "game_start": "2026-12-01T19:00:00-05:00",
            "window": "INITIAL",
        }

        self.inspection = {
            "decision": "REFRESH",
            "reason": "GOALIE_VERIFICATION_DUE",
            "candidates": [self.candidate],
        }

        self.auth = authorization.PreGameAuthorization(
            self.day
        )

        patches = {
            "clock": patch.object(
                authorization, "datetime"
            ),
            "inspect": patch.object(
                authorization,
                "inspect_locked",
                return_value=self.inspection,
            ),
            "emergency": patch.object(
                authorization,
                "ensure_available",
            ),
            "reserve": patch.object(
                authorization.history,
                "reserve",
                return_value={
                    "allowed": True,
                    "attempt_id": "test-attempt",
                    "candidates": [self.candidate],
                },
            ),
        }

        for name, patcher in patches.items():
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)

        self.clock.now.return_value = self.now

    def test_preflight_does_not_reserve(self):
        self.auth.preflight()

        self.reserve.assert_not_called()
        self.assertIsNone(self.auth.attempt_id)

    def test_authorization_reserves_attempt(self):
        self.auth.preflight()
        self.auth.authorize()

        self.assertEqual(
            self.auth.attempt_id,
            "test-attempt",
        )

        self.reserve.assert_called_once()

    def test_fresh_confirmation_skips(self):
        self.inspection.update(
            decision="SKIP",
            reason="NO_REFRESH_REQUIRED",
        )

        with self.assertRaises(
            authorization.PreGameSkipped
        ):
            self.auth.preflight()

        self.reserve.assert_not_called()

    def test_changed_evidence_revalidated(self):
        self.auth.preflight()

        self.inspection.update(
            decision="SKIP",
            reason="NO_REFRESH_REQUIRED",
        )

        with self.assertRaises(
            authorization.PreGameSkipped
        ):
            self.auth.authorize()

        self.reserve.assert_not_called()

    def test_missing_authoritative_timestamp_blocks(self):
        self.candidate[
            "authoritative_game_time"
        ] = False

        with self.assertRaises(
            authorization.PreGameBlocked
        ):
            self.auth.preflight()

    def test_missing_game_identity_blocks(self):
        self.candidate["nhl_game_id"] = None

        with self.assertRaises(
            authorization.PreGameBlocked
        ):
            self.auth.preflight()

    def test_missing_snapshot_blocks(self):
        self.inspection.update(
            decision="BLOCK",
            reason="MISSING_SNAPSHOT",
        )

        with self.assertRaises(
            authorization.PreGameBlocked
        ):
            self.auth.preflight()

    def test_emergency_guard_blocks(self):
        self.emergency.side_effect = RuntimeError(
            "Emergency stop"
        )

        with self.assertRaises(RuntimeError):
            self.auth.preflight()

        self.reserve.assert_not_called()

    def test_duplicate_reservation_skips(self):
        self.reserve.return_value = {
            "allowed": False,
            "reason": "ALREADY_ATTEMPTED",
        }

        with self.assertRaises(
            authorization.PreGameSkipped
        ):
            self.auth.authorize()

        self.assertIsNone(self.auth.attempt_id)

    def test_calendar_date_change_skips(self):
        self.auth.target_date = "2026-11-30"

        with self.assertRaises(
            authorization.PreGameSkipped
        ):
            self.auth.preflight()

        self.inspect.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)