"""Offline regression tests for refresh protection."""

import json
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

import infrastructure.refresh_safety as safety


class RefreshSafetyTests(unittest.TestCase):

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

        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        root = Path(self.temp.name)
        data = root / "data"
        backups = root / "backups"

        data.mkdir()

        self.patcher = patch.multiple(
            safety,
            BASE_DIR=root,
            DATA_DIR=data,
            BACKUP_DIR=backups,
            LOCK_FILE=backups / "refresh.lock",
            HISTORY_FILE=backups / "history.jsonl",
        )

        self.patcher.start()
        self.addCleanup(self.patcher.stop)

        self.file = data / "example.json"

        self.file.write_text(
            json.dumps({"version": 1})
        )

    def test_secondary_rollback_keeps_daily_checkpoint(self):
        daily = safety.DATA_DIR / "gm_daily_2026-12-01.json"
        with safety.protected_refresh("test", "2026-12-01"):
            daily.write_text('{"date":"2026-12-01"}')
            with self.assertRaises(ValueError):
                with safety.secondary_checkpoint():
                    self.file.write_text('{"version":2}')
                    daily.unlink()
                    raise ValueError("secondary failure")
            self.assertTrue(daily.exists())
            self.assertEqual(json.loads(self.file.read_text()), {"version": 1})
        self.assertTrue(daily.exists())

    def test_snapshot_created(self):
        snapshot = safety.create_snapshot()

        self.assertEqual(
            json.loads(
                (snapshot / "example.json").read_text()
            ),
            {"version": 1},
        )

    def test_successful_refresh(self):
        with safety.protected_refresh(
            "test", "2026-12-01"
        ):
            self.file.write_text(
                json.dumps({"version": 2})
            )

        self.assertEqual(
            json.loads(self.file.read_text()),
            {"version": 2},
        )

    def test_failed_refresh_rolls_back(self):
        with self.assertRaises(RuntimeError):

            with safety.protected_refresh(
                "test", "2026-12-01"
            ):
                self.file.write_text(
                    json.dumps({"version": 2})
                )

                raise RuntimeError(
                    "Simulated API failure"
                )

        self.assertEqual(
            json.loads(self.file.read_text()),
            {"version": 1},
        )

    def test_new_files_removed_on_rollback(self):
        extra = safety.DATA_DIR / "partial.json"

        with self.assertRaises(RuntimeError):

            with safety.protected_refresh(
                "test", "2026-12-01"
            ):
                extra.write_text("{}")

                raise RuntimeError(
                    "Simulated collection failure"
                )

        self.assertFalse(extra.exists())

    def test_deleted_files_restored(self):
        with self.assertRaises(RuntimeError):

            with safety.protected_refresh(
                "test", "2026-12-01"
            ):
                self.file.unlink()

                raise RuntimeError(
                    "Simulated collection failure"
                )

        self.assertTrue(self.file.exists())

    def test_validation_failure_rolls_back(self):
        def reject():
            raise ValueError(
                "Incomplete collection"
            )

        with self.assertRaises(ValueError):

            with safety.protected_refresh(
                "test",
                "2026-12-01",
                validator=reject,
            ):
                self.file.write_text("{}")

        self.assertEqual(
            json.loads(self.file.read_text()),
            {"version": 1},
        )

    def test_concurrent_refresh_rejected(self):
        with safety.refresh_lock():

            with self.assertRaises(RuntimeError):
                with safety.refresh_lock():
                    pass

    def test_lock_released_after_failure(self):
        with self.assertRaises(RuntimeError):
            with safety.refresh_lock():
                raise RuntimeError("Test failure")

        with safety.refresh_lock():
            pass

    def test_failure_history(self):
        with self.assertRaises(RuntimeError):

            with safety.protected_refresh(
                "test", "2026-12-01"
            ):
                raise RuntimeError("Test failure")

        events = [
            json.loads(line)
            for line in
            safety.HISTORY_FILE.read_text().splitlines()
        ]

        self.assertEqual(
            events[-1]["status"], "FAILED"
        )

        self.assertEqual(
            events[-1]["rollback"], "SUCCESS"
        )

    def test_success_history(self):
        with safety.protected_refresh(
            "test", "2026-12-01"
        ):
            pass

        events = [
            json.loads(line)
            for line in
            safety.HISTORY_FILE.read_text().splitlines()
        ]

        self.assertEqual(
            events[-1]["status"], "SUCCESS"
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
