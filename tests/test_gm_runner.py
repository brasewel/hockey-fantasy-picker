"""Offline headless GM runner regression tests."""

import io
import json
import os
import tempfile
import unittest

from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest.mock import Mock, patch

import automation.gm_runner as runner

from infrastructure.refresh_cooldown import RefreshCooldown


class GMRunnerTests(unittest.TestCase):

    def setUp(self):

        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        recovery_temp = tempfile.TemporaryDirectory()
        self.addCleanup(recovery_temp.cleanup)

        recovery_patch = patch(
            "infrastructure.refresh_recovery_guard.MARKER",
            Path(recovery_temp.name) / "active_refresh.json",
        )

        recovery_patch.start()
        self.addCleanup(recovery_patch.stop)

        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        self.root = Path(temp.name)
        self.date = runner.resolve_date()

        self.result = {
            "date": self.date,
            "evidence_status": "COMPLETE",
            "roster_decision": "HOLD",
        }

        self.daily = {
            "date": self.date,
            "refresh_quality": "COMPLETE",
        }

        from datetime import datetime

        self.daily["generated_at"] = (
            datetime.now(runner.EASTERN).isoformat()
        )

        self.result["evidence_status"] = "AVAILABLE"

        self.result["daily_snapshot"] = {
            "generated_at": self.daily["generated_at"],
            "refresh_quality": "COMPLETE",
        }

        self.result["safety"] = {
            "daily_fresh": True,
            "ownership_valid": True,
            "roster_reconciliation": {
                "consistent": True,
            },
        }

        from contextlib import nullcontext

        lock_patcher = patch(
            "infrastructure.refresh_safety.refresh_lock",
            side_effect=nullcontext,
        )

        self.lock = lock_patcher.start()
        self.addCleanup(lock_patcher.stop)

        self.refresh = Mock(
            return_value=self.daily
        )

        self.load = Mock(
            return_value=self.result
        )

        patches = [
            patch.object(
                runner, "REPORTS", self.root
            ),
            patch.object(
                runner, "refresh_daily", self.refresh
            ),
            patch.object(
                runner, "load_report", self.load
            ),
            patch.object(
                runner,
                "render_report",
                return_value="GM report\nHOLD\n",
            ),
        ]

        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

        output = redirect_stdout(io.StringIO())
        output.__enter__()
        self.addCleanup(
            output.__exit__, None, None, None
        )

        errors = redirect_stderr(io.StringIO())
        errors.__enter__()
        self.addCleanup(
            errors.__exit__, None, None, None
        )

    def latest(self):
        directory = self.root / self.date

        pointer = json.loads(
            (directory / "latest.json").read_text()
        )

        return json.loads(
            (directory / pointer["json"]).read_text()
        )

    def test_report_mode_never_refreshes(self):
        code = runner.run("report", self.date)

        self.assertEqual(code, 0)
        self.refresh.assert_not_called()

    def test_report_mode_loads_requested_date(self):
        runner.run("report", self.date)

        self.load.assert_called_once_with(self.date)

    def test_report_files_created(self):
        runner.run("report", self.date)

        directory = self.root / self.date

        self.assertEqual(
            len(list(directory.glob("*.txt"))),
            1,
        )

        self.assertEqual(
            len(list(directory.glob("*.json"))),
            2,
        )

    def test_cached_report_labeled(self):
        runner.run("report", self.date)

        self.assertEqual(
            self.latest()["run"]["status"],
            "CACHED_REPORT",
        )

    def test_quick_refresh_once(self):
        code = runner.run("quick", self.date)

        self.assertEqual(code, 0)

        self.refresh.assert_called_once_with(
            self.date
        )

    def test_quick_refresh_enables_protection(self):
        def refresh(target_date):
            self.assertEqual(
                os.environ.get(
                    "FANTASY_GM_API_PROTECTION"
                ),
                "1",
            )

            return self.daily

        self.refresh.side_effect = refresh

        runner.run("quick", self.date)

    def test_previous_environment_restored(self):
        with patch.dict(os.environ, {
            "FANTASY_GM_API_PROTECTION": "0",
        }):
            runner.run("quick", self.date)

            self.assertEqual(
                os.environ[
                    "FANTASY_GM_API_PROTECTION"
                ],
                "0",
            )

    def test_partial_refresh_reported(self):
        self.daily["refresh_quality"] = "PARTIAL"
        self.result["daily_snapshot"][
            "refresh_quality"
        ] = "PARTIAL"

        code = runner.run("quick", self.date)

        self.assertEqual(code, 2)

        self.assertEqual(
            self.latest()["run"]["status"],
            "PARTIAL",
        )

    def test_unknown_quality_not_complete(self):
        del self.daily["refresh_quality"]
        self.result["daily_snapshot"][
            "refresh_quality"
        ] = "UNKNOWN"

        code = runner.run("quick", self.date)

        self.assertEqual(code, 2)

    def test_cooldown_skips_report(self):
        self.refresh.side_effect = RefreshCooldown(
            "Simulated cooldown"
        )

        code = runner.run("quick", self.date)

        self.assertEqual(code, 3)
        self.load.assert_not_called()

        self.assertFalse(
            (self.root / self.date / "latest.json")
            .exists()
        )

    def test_failed_refresh_does_not_publish(self):
        self.refresh.side_effect = RuntimeError(
            "Simulated provider failure"
        )

        with self.assertRaises(RuntimeError):
            runner.run("quick", self.date)

        self.load.assert_not_called()

    def test_previous_report_preserved_on_failure(self):
        runner.run("report", self.date)

        path = self.root / self.date / "latest.json"
        previous = path.read_bytes()

        self.refresh.side_effect = RuntimeError(
            "Simulated provider failure"
        )

        with self.assertRaises(RuntimeError):
            runner.run("quick", self.date)

        self.assertEqual(
            path.read_bytes(), previous
        )

    def test_full_mode_rejected(self):
        with self.assertRaises(ValueError):
            runner.run("full", self.date)

        self.refresh.assert_not_called()

    def test_historical_live_refresh_rejected(self):
        with self.assertRaises(ValueError):
            runner.run("quick", "2000-01-01")

        self.refresh.assert_not_called()

    def test_wrong_daily_date_rejected(self):
        self.daily["date"] = "2000-01-01"

        with self.assertRaises(RuntimeError):
            runner.run("quick", self.date)

        self.load.assert_not_called()

    def test_wrong_report_date_rejected(self):
        self.result["date"] = "2000-01-01"

        with self.assertRaises(RuntimeError):
            runner.run("report", self.date)

    def test_report_history_preserved(self):
        runner.run("report", self.date)
        runner.run("report", self.date)

        directory = self.root / self.date

        self.assertEqual(
            len(list(directory.glob("*.txt"))),
            2,
        )

    def test_automatic_transactions_disabled(self):
        runner.run("report", self.date)

        self.assertFalse(
            self.latest()["run"][
                "automatic_transactions"
            ]
        )


    def test_cached_snapshot_quality_preserved(self):
        runner.run("report", self.date)

        self.assertEqual(
            self.latest()["run"]["daily_quality"],
            "COMPLETE",
        )

    def test_cached_snapshot_timestamp_preserved(self):
        runner.run("report", self.date)

        self.assertEqual(
            self.latest()["run"][
                "daily_snapshot_generated_at"
            ],
            self.daily["generated_at"],
        )

    def test_cached_stale_snapshot_flagged(self):
        self.result["safety"]["daily_fresh"] = False

        runner.run("report", self.date)

        self.assertFalse(
            self.latest()["run"]["daily_fresh"]
        )

    def test_missing_cached_snapshot_not_complete(self):
        self.result["daily_snapshot"] = None

        runner.run("report", self.date)

        self.assertEqual(
            self.latest()["run"]["daily_quality"],
            "UNKNOWN",
        )

    def test_changed_daily_snapshot_rejected(self):
        self.result["daily_snapshot"][
            "generated_at"
        ] = "2000-01-01T00:00:00-05:00"

        with self.assertRaisesRegex(
            RuntimeError,
            "Daily snapshot changed",
        ):
            runner.run("quick", self.date)

    def test_partial_evidence_not_successful(self):
        self.result["evidence_status"] = "PARTIAL"

        code = runner.run("quick", self.date)

        self.assertEqual(code, runner.EXIT_PARTIAL)

        self.assertEqual(
            self.latest()["run"]["status"],
            "PARTIAL",
        )

    def test_report_loaded_under_refresh_lock(self):
        from contextlib import contextmanager

        state = {"locked": False}

        @contextmanager
        def lock():
            state["locked"] = True
            try:
                yield
            finally:
                state["locked"] = False

        def load(target_date):
            self.assertTrue(state["locked"])
            return self.result

        self.lock.side_effect = lock
        self.load.side_effect = load

        runner.run("report", self.date)

        self.assertFalse(state["locked"])

    def test_refresh_lock_failure_prevents_report(self):
        self.lock.side_effect = RuntimeError(
            "Another refresh is running."
        )

        with self.assertRaises(RuntimeError):
            runner.run("report", self.date)

        self.load.assert_not_called()

        self.assertFalse(
            (self.root / self.date / "latest.json")
            .exists()
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
