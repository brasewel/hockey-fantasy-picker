"""Offline unfinished-refresh protection tests."""

import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

import infrastructure.refresh_recovery_guard as guard


class RefreshRecoveryGuardTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        patcher = patch.object(
            guard,
            "MARKER",
            Path(temp.name) / "active_refresh.json",
        )

        patcher.start()
        self.addCleanup(patcher.stop)

        self.event = {
            "snapshot": "snapshot-test",
            "mode": "quick",
            "target_date": "2026-12-01",
            "started_at": "2026-12-01T08:00:00-05:00",
        }

    def test_initial_state_clear(self):
        guard.ensure_clear()
        self.assertFalse(guard.summary()["blocked"])

    def test_begin_persists_marker(self):
        guard.begin(self.event)
        self.assertTrue(guard.MARKER.exists())

    def test_active_refresh_blocks_new_refresh(self):
        guard.begin(self.event)

        with self.assertRaises(guard.UnfinishedRefresh):
            guard.ensure_clear()

    def test_recovery_snapshot_preserved(self):
        guard.begin(self.event)

        self.assertEqual(
            guard.summary()["details"]["snapshot"],
            "snapshot-test",
        )

    def test_duplicate_marker_rejected(self):
        guard.begin(self.event)

        original = guard.MARKER.read_bytes()

        with self.assertRaises(FileExistsError):
            guard.begin(self.event)

        self.assertEqual(
            guard.MARKER.read_bytes(),
            original,
        )

    def test_successful_finish_clears_marker(self):
        guard.begin(self.event)
        guard.finish()

        guard.ensure_clear()
        self.assertFalse(guard.MARKER.exists())

    def test_corrupt_marker_blocks_refresh(self):
        guard.MARKER.write_text("invalid JSON")

        with self.assertRaises(guard.UnfinishedRefresh):
            guard.ensure_clear()

        self.assertTrue(guard.summary()["blocked"])

    def test_storage_failure_not_ignored(self):
        with patch.object(
            Path,
            "open",
            side_effect=OSError("Storage unavailable"),
        ):
            with self.assertRaises(OSError):
                guard.begin(self.event)


if __name__ == "__main__":
    unittest.main(verbosity=2)
