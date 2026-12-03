"""Offline protected pre-game execution tests."""

import os
import sys
import unittest

from unittest.mock import patch

import automation.gm_pregame as gm_pregame
import automation.gm_pregame_execution as execution
import automation.gm_pregame_authorization as authorization


class GMPreGameExecutionTests(unittest.TestCase):

    def setUp(self):
        self.inspection = {
            "date": "2026-12-01",
            "evaluated_at": "2026-12-01T18:00:00-05:00",
            "decision": "REFRESH",
            "reason": "GOALIE_VERIFICATION_DUE",
            "candidates": [],
        }

        patches = {
            "inspect": patch.object(
                gm_pregame,
                "inspect",
                return_value=self.inspection,
            ),
            "auth": patch.object(
                execution,
                "PreGameAuthorization",
            ),
            "runner": patch.object(
                execution.gm_runner,
                "run",
                side_effect=self.successful_run,
            ),
            "finish": patch.object(
                execution.history,
                "finish",
            ),
        }

        for name, patcher in patches.items():
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)

        self.auth.return_value.attempt_id = None

    def successful_run(self, **kwargs):
        kwargs["preflight"]()
        kwargs["authorize"]()
        self.auth.return_value.attempt_id = "test-attempt"
        return 0

    def test_successful_refresh(self):
        result = execution.execute()

        self.assertEqual(result["decision"], "SUCCESS")
        self.assertTrue(result["refresh_invoked"])

        self.finish.assert_called_once_with(
            "test-attempt", "SUCCESS"
        )

    def test_callbacks_forwarded(self):
        execution.execute()

        self.runner.assert_called_once_with(
            mode="quick",
            target_date=self.inspection["date"],
            preflight=self.auth.return_value.preflight,
            authorize=self.auth.return_value.authorize,
        )

    def test_skip_never_refreshes(self):
        self.inspection["decision"] = "SKIP"

        result = execution.execute()

        self.assertEqual(result["decision"], "SKIP")
        self.runner.assert_not_called()
        self.finish.assert_not_called()

    def test_block_never_refreshes(self):
        self.inspection["decision"] = "BLOCK"

        result = execution.execute()

        self.assertEqual(result["exit_code"], 2)
        self.runner.assert_not_called()

    def test_changed_eligibility_skips(self):
        self.runner.side_effect = authorization.PreGameSkipped(
            "NO_REFRESH_REQUIRED"
        )

        result = execution.execute()

        self.assertEqual(result["decision"], "SKIP")
        self.assertEqual(result["exit_code"], 0)
        self.finish.assert_not_called()

    def test_missing_authoritative_evidence_blocks(self):
        self.runner.side_effect = authorization.PreGameBlocked(
            "AUTHORITATIVE_GAME_EVIDENCE_REQUIRED"
        )

        result = execution.execute()

        self.assertEqual(result["decision"], "BLOCK")
        self.assertEqual(result["exit_code"], 2)
        self.finish.assert_not_called()

    def test_cooldown_consumes_no_attempt(self):
        self.runner.side_effect = None
        self.runner.return_value = 3

        result = execution.execute()

        self.assertEqual(result["decision"], "COOLDOWN")
        self.assertIsNone(result["attempt_id"])
        self.finish.assert_not_called()

    def test_partial_outcome_recorded(self):
        self.auth.return_value.attempt_id = "test-attempt"
        self.runner.side_effect = None
        self.runner.return_value = 2

        result = execution.execute()

        self.assertEqual(result["decision"], "PARTIAL")

        self.finish.assert_called_once_with(
            "test-attempt", "PARTIAL"
        )

    def test_failed_outcome_recorded(self):
        self.auth.return_value.attempt_id = "test-attempt"
        self.runner.side_effect = None
        self.runner.return_value = 1

        result = execution.execute()

        self.assertEqual(result["decision"], "FAILED")

        self.finish.assert_called_once_with(
            "test-attempt", "FAILED"
        )

    def test_failure_before_reservation(self):
        self.runner.side_effect = RuntimeError("Failure")

        with self.assertRaises(RuntimeError):
            execution.execute()

        self.finish.assert_not_called()

    def test_failure_after_reservation(self):
        self.auth.return_value.attempt_id = "test-attempt"
        self.runner.side_effect = RuntimeError("Failure")

        with self.assertRaises(RuntimeError):
            execution.execute()

        self.finish.assert_called_once_with(
            "test-attempt", "FAILED"
        )

    def test_unexpected_exit_code_rejected(self):
        self.auth.return_value.attempt_id = "test-attempt"
        self.runner.side_effect = None
        self.runner.return_value = 99

        with self.assertRaises(RuntimeError):
            execution.execute()

        self.finish.assert_called_once_with(
            "test-attempt", "FAILED"
        )

    def test_api_protection_enabled(self):
        def run(**kwargs):
            self.assertEqual(
                os.environ["FANTASY_GM_API_PROTECTION"],
                "1",
            )

            self.assertEqual(
                os.environ["FANTASY_GM_SUBPROCESS_TIMEOUT"],
                "300",
            )

            return self.successful_run(**kwargs)

        self.runner.side_effect = run
        execution.execute()

    def test_environment_restored(self):
        with patch.dict(os.environ, {
            "FANTASY_GM_API_PROTECTION": "0",
        }):
            execution.execute()

            self.assertEqual(
                os.environ["FANTASY_GM_API_PROTECTION"],
                "0",
            )

    def test_automatic_transactions_disabled(self):
        result = execution.execute()

        self.assertFalse(result["automatic_transactions"])

    def test_historical_execution_rejected(self):
        with patch.object(sys, "argv", [
            "gm_pregame.py",
            "--execute",
            "--now",
            "2026-12-01T18:00:00-05:00",
        ]):
            with self.assertRaises(SystemExit):
                gm_pregame.main()

        self.runner.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)