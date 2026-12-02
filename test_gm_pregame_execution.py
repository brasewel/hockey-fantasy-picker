"""Offline protected pre-game execution tests."""

import os
import sys
import unittest

from unittest.mock import Mock, patch

import gm_pregame
import gm_pregame_execution as execution


class GMPreGameExecutionTests(unittest.TestCase):

    def setUp(self):
        self.candidate = {
            "player_key": "goalie-a",
            "decision": "REFRESH",
            "nhl_game_id": 2026020456,
            "authoritative_game_time": True,
            "game_start": "2026-12-01T19:00:00-05:00",
            "window": "INITIAL",
        }

        self.inspection = {
            "date": "2026-12-01",
            "decision": "REFRESH",
            "reason": "GOALIE_VERIFICATION_DUE",
            "candidates": [self.candidate],
        }

        self.reservation = {
            "allowed": True,
            "reason": "RESERVED",
            "attempt_id": "test-attempt",
            "candidates": [self.candidate],
        }

        patches = {
            "inspect": patch.object(
                gm_pregame,
                "inspect",
                return_value=self.inspection,
            ),
            "reserve": patch.object(
                execution.history,
                "reserve",
                return_value=self.reservation,
            ),
            "finish": patch.object(
                execution.history,
                "finish",
            ),
            "recovery": patch.object(
                execution,
                "ensure_clear",
            ),
            "emergency": patch.object(
                execution,
                "ensure_available",
            ),
            "refresh": patch.object(
                execution,
                "run_protected_refresh",
                return_value=0,
            ),
        }

        for name, patcher in patches.items():
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)

    def test_successful_refresh(self):
        result = execution.execute()

        self.assertEqual(result["decision"], "SUCCESS")
        self.assertTrue(result["refresh_invoked"])

        self.refresh.assert_called_once_with(
            self.inspection["date"]
        )

        self.finish.assert_called_once_with(
            "test-attempt", "SUCCESS"
        )

    def test_skip_never_refreshes(self):
        self.inspection["decision"] = "SKIP"

        result = execution.execute()

        self.assertEqual(result["decision"], "SKIP")
        self.reserve.assert_not_called()
        self.refresh.assert_not_called()

    def test_block_never_refreshes(self):
        self.inspection["decision"] = "BLOCK"

        result = execution.execute()

        self.assertEqual(result["exit_code"], 2)
        self.reserve.assert_not_called()
        self.refresh.assert_not_called()

    def test_legacy_timestamp_blocks_execution(self):
        self.candidate["authoritative_game_time"] = False

        result = execution.execute()

        self.assertEqual(result["decision"], "BLOCK")
        self.reserve.assert_not_called()
        self.refresh.assert_not_called()

    def test_missing_game_id_blocks_execution(self):
        self.candidate["nhl_game_id"] = None

        result = execution.execute()

        self.assertEqual(result["decision"], "BLOCK")
        self.reserve.assert_not_called()
        self.refresh.assert_not_called()

    def test_invalid_game_id_blocks_execution(self):
        self.candidate["nhl_game_id"] = "invalid"

        result = execution.execute()

        self.assertEqual(result["decision"], "BLOCK")
        self.refresh.assert_not_called()

    def test_recovery_guard_blocks_execution(self):
        self.recovery.side_effect = RuntimeError(
            "Unresolved recovery"
        )

        with self.assertRaises(RuntimeError):
            execution.execute()

        self.reserve.assert_not_called()
        self.refresh.assert_not_called()

    def test_emergency_guard_blocks_execution(self):
        self.emergency.side_effect = RuntimeError(
            "Emergency stop"
        )

        with self.assertRaises(RuntimeError):
            execution.execute()

        self.reserve.assert_not_called()
        self.refresh.assert_not_called()

    def test_duplicate_reservation_skips_refresh(self):
        self.reservation.update(
            allowed=False,
            reason="ALREADY_ATTEMPTED",
        )

        result = execution.execute()

        self.assertEqual(result["decision"], "SKIP")
        self.refresh.assert_not_called()

    def test_daily_limit_skips_refresh(self):
        self.reservation.update(
            allowed=False,
            reason="DAILY_LIMIT_REACHED",
        )

        result = execution.execute()

        self.assertEqual(
            result["reason"], "DAILY_LIMIT_REACHED"
        )

        self.refresh.assert_not_called()

    def test_reservation_failure_prevents_refresh(self):
        self.reserve.side_effect = OSError(
            "Storage unavailable"
        )

        with self.assertRaises(OSError):
            execution.execute()

        self.refresh.assert_not_called()

    def test_partial_outcome_recorded(self):
        self.refresh.return_value = 2

        result = execution.execute()

        self.assertEqual(result["decision"], "PARTIAL")

        self.finish.assert_called_once_with(
            "test-attempt", "PARTIAL"
        )

    def test_cooldown_outcome_recorded(self):
        self.refresh.return_value = 3

        result = execution.execute()

        self.assertEqual(result["decision"], "COOLDOWN")

        self.finish.assert_called_once_with(
            "test-attempt", "COOLDOWN"
        )

    def test_failed_outcome_recorded(self):
        self.refresh.return_value = 1

        result = execution.execute()

        self.assertEqual(result["decision"], "FAILED")

        self.finish.assert_called_once_with(
            "test-attempt", "FAILED"
        )

    def test_refresh_exception_recorded(self):
        self.refresh.side_effect = RuntimeError(
            "Simulated failure"
        )

        with self.assertRaises(RuntimeError):
            execution.execute()

        self.finish.assert_called_once_with(
            "test-attempt", "FAILED"
        )

    def test_unexpected_exit_code_rejected(self):
        self.refresh.return_value = 99

        with self.assertRaises(RuntimeError):
            execution.execute()

        self.finish.assert_called_once_with(
            "test-attempt", "FAILED"
        )

    def test_automatic_transactions_disabled(self):
        result = execution.execute()

        self.assertFalse(
            result["automatic_transactions"]
        )

    def test_historical_execution_rejected(self):
        with patch.object(sys, "argv", [
            "gm_pregame.py",
            "--execute",
            "--now",
            "2026-12-01T18:00:00-05:00",
        ]):
            with self.assertRaises(SystemExit):
                gm_pregame.main()

        self.refresh.assert_not_called()


class ProtectedRefreshAdapterTests(unittest.TestCase):

    def test_adapter_enables_protection(self):
        def main():
            self.assertEqual(
                os.environ["FANTASY_GM_API_PROTECTION"],
                "1",
            )

            self.assertEqual(
                os.environ["FANTASY_GM_SUBPROCESS_TIMEOUT"],
                "300",
            )

            self.assertEqual(
                sys.argv[-4:],
                [
                    "--mode",
                    "quick",
                    "--date",
                    "2026-12-01",
                ],
            )

            return 0

        with patch.object(
            execution.gm_runner,
            "main",
            side_effect=main,
        ):
            result = execution.run_protected_refresh(
                "2026-12-01"
            )

        self.assertEqual(result, 0)

    def test_adapter_restores_environment(self):
        original_argv = list(sys.argv)

        with patch.dict(os.environ, {
            "FANTASY_GM_API_PROTECTION": "0",
        }):
            with patch.object(
                execution.gm_runner,
                "main",
                return_value=0,
            ):
                execution.run_protected_refresh(
                    "2026-12-01"
                )

            self.assertEqual(
                os.environ["FANTASY_GM_API_PROTECTION"],
                "0",
            )

        self.assertEqual(sys.argv, original_argv)


if __name__ == "__main__":
    unittest.main(verbosity=2)