"""Offline GM execution health regression tests."""

import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

import automation.gm_run_health as health
import automation.gm_runner as runner


class GMRunHealthTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        patcher = patch.object(
            health,
            "HEALTH_DIR",
            Path(temp.name) / "health",
        )

        patcher.start()
        self.addCleanup(patcher.stop)

    def begin(self):
        return health.begin_run(
            "report",
            "2026-12-01",
        )

    def test_missing_health_directory(self):
        result = health.summary()

        self.assertFalse(result["initialized"])
        self.assertEqual(result["recorded_runs"], 0)

    def test_running_event_persisted(self):
        event = self.begin()

        self.assertEqual(
            health.summary()["latest_run"]["status"],
            "RUNNING",
        )

        self.assertTrue(
            (
                health.HEALTH_DIR
                / f"{event['run_id']}.json"
            ).exists()
        )

    def test_successful_run(self):
        event = self.begin()

        result = health.finish_run(event, 0)

        self.assertEqual(result["status"], "SUCCESS")

    def test_failed_run(self):
        event = self.begin()

        result = health.finish_run(
            event,
            1,
            error_type="RuntimeError",
        )

        self.assertEqual(result["status"], "FAILED")

        self.assertEqual(
            result["error_type"],
            "RuntimeError",
        )

    def test_partial_run(self):
        result = health.finish_run(
            self.begin(), 2
        )

        self.assertEqual(result["status"], "PARTIAL")

    def test_cooldown_run(self):
        result = health.finish_run(
            self.begin(), 3
        )

        self.assertEqual(result["status"], "COOLDOWN")

    def test_history_preserved(self):
        health.finish_run(self.begin(), 0)
        health.finish_run(self.begin(), 1)

        self.assertEqual(
            health.summary()["recorded_runs"],
            2,
        )

    def test_unique_run_ids(self):
        first = self.begin()
        second = self.begin()

        self.assertNotEqual(
            first["run_id"],
            second["run_id"],
        )

    def test_invalid_mode_rejected(self):
        with self.assertRaises(ValueError):
            health.begin_run(
                "full", "2026-12-01"
            )

    def test_invalid_exit_code_rejected(self):
        with self.assertRaises(ValueError):
            health.finish_run(self.begin(), 99)

    def test_automatic_transactions_disabled(self):
        event = self.begin()

        self.assertFalse(
            event["automatic_transactions"]
        )

    def test_main_records_success(self):
        with patch.object(
            runner, "run", return_value=0
        ), patch("sys.argv", [
            "gm_runner.py", "--mode", "report"
        ]):
            self.assertEqual(runner.main(), 0)

        self.assertEqual(
            health.summary()["latest_run"]["status"],
            "SUCCESS",
        )

    def test_main_records_failure(self):
        with patch.object(
            runner,
            "run",
            side_effect=RuntimeError("Simulated"),
        ), patch("sys.argv", [
            "gm_runner.py", "--mode", "report"
        ]):
            self.assertEqual(runner.main(), 1)

        self.assertEqual(
            health.summary()["latest_run"]["status"],
            "FAILED",
        )

    def test_health_failure_prevents_execution(self):
        with patch.object(
            health,
            "begin_run",
            side_effect=OSError("Simulated"),
        ), patch.object(
            runner, "run"
        ) as execute, patch("sys.argv", [
            "gm_runner.py", "--mode", "quick"
        ]):
            self.assertEqual(runner.main(), 1)

        execute.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
