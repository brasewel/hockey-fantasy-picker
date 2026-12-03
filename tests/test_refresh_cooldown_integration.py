"""Offline protected refresh cooldown integration tests."""

import os
import tempfile
import unittest

from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock, patch

import infrastructure.refresh_cooldown as cooldown
import infrastructure.refresh_safety as safety


class RefreshCooldownIntegrationTests(unittest.TestCase):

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
        self.events = []

        self.snapshot = (
            self.root / "snapshot-test"
        )

        @contextmanager
        def fake_lock():
            self.events.append("lock acquired")

            try:
                yield
            finally:
                self.events.append("lock released")

        def create_snapshot():
            self.events.append("snapshot created")
            return self.snapshot

        self.create = Mock(
            side_effect=create_snapshot
        )

        self.restore = Mock()
        self.record = Mock()
        self.prune = Mock()

        patches = [
            patch.dict(os.environ, {
                "FANTASY_GM_API_PROTECTION": "1",
            }),
            patch.object(
                cooldown,
                "DB_PATH",
                self.root / "cooldown.sqlite3",
            ),
            patch.object(
                safety,
                "DATA_DIR",
                self.root,
            ),
            patch.object(
                safety,
                "refresh_lock",
                fake_lock,
            ),
            patch.object(
                safety,
                "create_snapshot",
                self.create,
            ),
            patch.object(
                safety,
                "restore_snapshot",
                self.restore,
            ),
            patch.object(
                safety,
                "record_event",
                self.record,
            ),
            patch.object(
                safety,
                "prune_snapshots",
                self.prune,
            ),
        ]

        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def execute(self, mode, body=None):
        with safety.protected_refresh(
            mode,
            "2026-12-01",
        ):
            self.events.append("refresh body")

            if body:
                body()

    def test_first_refresh_allowed(self):
        self.execute("quick")

        self.assertEqual(
            self.events,
            [
                "lock acquired",
                "snapshot created",
                "refresh body",
                "lock released",
            ],
        )

    def test_duplicate_refresh_body_not_executed(self):
        self.execute("quick")

        body = Mock()

        with self.assertRaises(
            cooldown.RefreshCooldown
        ):
            self.execute("quick", body)

        body.assert_not_called()

    def test_rejected_refresh_creates_no_snapshot(self):
        self.execute("quick")

        with self.assertRaises(
            cooldown.RefreshCooldown
        ):
            self.execute("quick")

        self.create.assert_called_once()

    def test_rejected_refresh_does_not_rollback(self):
        self.execute("quick")

        with self.assertRaises(
            cooldown.RefreshCooldown
        ):
            self.execute("quick")

        self.restore.assert_not_called()

    def test_cached_analysis_remains_available(self):
        self.execute("quick")

        self.execute("cached")
        self.execute("cached")

        self.assertEqual(
            self.create.call_count,
            3,
        )

    def test_cross_mode_refresh_blocked(self):
        self.execute("quick")

        with self.assertRaises(
            cooldown.RefreshCooldown
        ):
            self.execute("full")

    def test_failed_refresh_retains_reservation(self):
        def fail():
            raise RuntimeError(
                "Simulated refresh failure"
            )

        with self.assertRaises(RuntimeError):
            self.execute("quick", fail)

        self.restore.assert_called_once_with(
            self.snapshot
        )

        with self.assertRaises(
            cooldown.RefreshCooldown
        ):
            self.execute("quick")

    def test_disabled_protection_preserves_behavior(self):
        with patch.dict(os.environ, {
            "FANTASY_GM_API_PROTECTION": "0",
        }):
            self.execute("quick")
            self.execute("quick")

        self.assertFalse(
            cooldown.DB_PATH.exists()
        )

    def test_reservation_occurs_inside_lock(self):
        original = cooldown.reserve_refresh

        def reserve(mode):
            self.assertEqual(
                self.events[-1],
                "lock acquired",
            )

            self.events.append(
                "cooldown reserved"
            )

            return original(mode)

        with patch.object(
            cooldown,
            "reserve_refresh",
            side_effect=reserve,
        ):
            self.execute("quick")

        self.assertEqual(
            self.events,
            [
                "lock acquired",
                "cooldown reserved",
                "snapshot created",
                "refresh body",
                "lock released",
            ],
        )

    def test_storage_failure_blocks_refresh(self):
        import sqlite3

        body = Mock()

        with patch.object(
            cooldown,
            "reserve_refresh",
            side_effect=sqlite3.Error(
                "Simulated storage failure"
            ),
        ):
            with self.assertRaises(sqlite3.Error):
                self.execute("quick", body)

        body.assert_not_called()
        self.create.assert_not_called()
        self.restore.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
