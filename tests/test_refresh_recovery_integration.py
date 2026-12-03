"""Offline persistent refresh recovery integration tests."""

import tempfile
import unittest

from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

import infrastructure.refresh_safety as safety
import infrastructure.refresh_recovery_guard as guard

from automation.gm_interruptions import GMInterrupted


class RefreshRecoveryIntegrationTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        self.root = Path(temp.name)
        self.data = self.root / "data"
        self.data.mkdir()

        self.snapshot = self.root / "snapshot-test"

        self.create = Mock(
            return_value=self.snapshot
        )

        self.restore = Mock()
        self.record = Mock()
        self.prune = Mock()

        patches = [
            patch.object(
                guard,
                "MARKER",
                self.root / "active_refresh.json",
            ),
            patch.object(
                safety, "DATA_DIR", self.data
            ),
            patch.object(
                safety,
                "refresh_lock",
                side_effect=nullcontext,
            ),
            patch.object(
                safety, "create_snapshot", self.create
            ),
            patch.object(
                safety, "restore_snapshot", self.restore
            ),
            patch.object(
                safety, "record_event", self.record
            ),
            patch.object(
                safety, "prune_snapshots", self.prune
            ),
            patch(
                "infrastructure.api_protection.enabled",
                return_value=False,
            ),
        ]

        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def execute(self, body=None, validator=None):
        with safety.protected_refresh(
            "cached",
            "2026-12-01",
            validator=validator,
        ):
            if body:
                body()

    def test_marker_exists_during_refresh(self):
        def body():
            self.assertTrue(guard.MARKER.exists())

            details = guard.summary()["details"]

            self.assertEqual(
                details["snapshot"],
                self.snapshot.name,
            )

        self.execute(body)

    def test_success_clears_marker(self):
        self.execute()

        self.assertFalse(guard.MARKER.exists())

    def test_failure_with_rollback_clears_marker(self):
        body = Mock(
            side_effect=RuntimeError("Simulated failure")
        )

        with self.assertRaises(RuntimeError):
            self.execute(body)

        self.restore.assert_called_once_with(
            self.snapshot
        )

        self.assertFalse(guard.MARKER.exists())

    def test_failed_rollback_retains_marker(self):
        self.restore.side_effect = OSError(
            "Simulated recovery failure"
        )

        body = Mock(
            side_effect=RuntimeError("Simulated failure")
        )

        with self.assertRaises(RuntimeError):
            self.execute(body)

        self.assertTrue(guard.MARKER.exists())

        self.prune.assert_not_called()

    def test_existing_marker_blocks_refresh(self):
        guard.MARKER.write_text("{}")

        body = Mock()

        with self.assertRaises(guard.UnfinishedRefresh):
            self.execute(body)

        body.assert_not_called()
        self.create.assert_not_called()

    def test_corrupt_marker_blocks_refresh(self):
        guard.MARKER.write_text("invalid JSON")

        with self.assertRaises(guard.UnfinishedRefresh):
            self.execute()

        self.create.assert_not_called()

    def test_interruption_clears_marker_after_rollback(self):
        body = Mock(
            side_effect=GMInterrupted(
                "Simulated interruption"
            )
        )

        with self.assertRaises(GMInterrupted):
            self.execute(body)

        self.restore.assert_called_once()

        self.assertFalse(guard.MARKER.exists())

    def test_validator_failure_clears_after_rollback(self):
        validator = Mock(
            side_effect=ValueError("Invalid output")
        )

        with self.assertRaises(ValueError):
            self.execute(validator=validator)

        self.restore.assert_called_once()

        self.assertFalse(guard.MARKER.exists())

    def test_marker_storage_failure_blocks_body(self):
        body = Mock()

        with patch.object(
            guard,
            "begin",
            side_effect=OSError("Storage unavailable"),
        ):
            with self.assertRaises(OSError):
                self.execute(body)

        body.assert_not_called()

    def test_history_failure_retains_marker(self):
        self.record.side_effect = OSError(
            "History storage unavailable"
        )

        with self.assertRaises(OSError):
            self.execute()

        self.assertTrue(guard.MARKER.exists())

    def test_marker_cleared_before_snapshot_pruning(self):
        def prune():
            self.assertFalse(guard.MARKER.exists())

        self.prune.side_effect = prune

        self.execute()

        self.prune.assert_called_once()


if __name__ == "__main__":
    unittest.main(verbosity=2)
