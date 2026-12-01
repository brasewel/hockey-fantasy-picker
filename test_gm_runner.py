"""Offline headless GM runner regression tests."""

import io
import json
import os
import tempfile
import unittest

from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest.mock import Mock, patch

import gm_runner as runner

from refresh_cooldown import RefreshCooldown


class GMRunnerTests(unittest.TestCase):

    def setUp(self):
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

        code = runner.run("quick", self.date)

        self.assertEqual(code, 2)

        self.assertEqual(
            self.latest()["run"]["status"],
            "PARTIAL",
        )

    def test_unknown_quality_not_complete(self):
        del self.daily["refresh_quality"]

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


if __name__ == "__main__":
    unittest.main(verbosity=2)
