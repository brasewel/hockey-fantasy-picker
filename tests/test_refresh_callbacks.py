"""Offline protected refresh callback ordering tests."""

import tempfile
import unittest

from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock, patch

import infrastructure.refresh_safety as safety
import infrastructure.refresh_recovery_guard as guard


class RefreshCallbackTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        self.root = Path(temp.name)
        self.events = []
        self.locked = False

        @contextmanager
        def lock():
            self.locked = True
            self.events.append("LOCK")

            try:
                yield
            finally:
                self.locked = False
                self.events.append("UNLOCK")

        def cooldown(mode):
            self.assertTrue(self.locked)
            self.events.append("COOLDOWN")

        def snapshot():
            self.events.append("SNAPSHOT")
            return self.root / "snapshot-test"

        patches = [
            patch.object(
                guard,
                "MARKER",
                self.root / "active_refresh.json",
            ),
            patch.object(
                safety,
                "DATA_DIR",
                self.root,
            ),
            patch.object(
                safety,
                "refresh_lock",
                side_effect=lock,
            ),
            patch.object(
                safety,
                "create_snapshot",
                side_effect=snapshot,
            ),
            patch.object(
                safety,
                "record_event",
            ),
            patch.object(
                safety,
                "prune_snapshots",
            ),
            patch(
                "infrastructure.api_protection.enabled",
                return_value=True,
            ),
            patch(
                "infrastructure.refresh_cooldown.reserve_refresh",
                side_effect=cooldown,
            ),
        ]

        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def preflight(self):
        self.assertTrue(self.locked)
        self.events.append("PREFLIGHT")

    def authorize(self):
        self.assertTrue(self.locked)
        self.events.append("AUTHORIZE")

    def test_callbacks_execute_under_lock(self):
        with safety.protected_refresh(
            "quick",
            "2026-12-01",
            preflight=self.preflight,
            authorize=self.authorize,
        ):
            self.events.append("BODY")

        self.assertEqual(
            self.events,
            [
                "LOCK",
                "PREFLIGHT",
                "COOLDOWN",
                "AUTHORIZE",
                "SNAPSHOT",
                "BODY",
                "UNLOCK",
            ],
        )

    def test_preflight_failure_prevents_cooldown(self):
        preflight = Mock(
            side_effect=RuntimeError("Skip")
        )

        with self.assertRaises(RuntimeError):
            with safety.protected_refresh(
                "quick",
                "2026-12-01",
                preflight=preflight,
            ):
                self.fail("Body must not execute.")

        self.assertNotIn("COOLDOWN", self.events)
        self.assertNotIn("SNAPSHOT", self.events)

    def test_cooldown_failure_prevents_authorization(self):
        authorize = Mock()

        with patch(
            "infrastructure.refresh_cooldown.reserve_refresh",
            side_effect=RuntimeError("Cooldown"),
        ):
            with self.assertRaises(RuntimeError):
                with safety.protected_refresh(
                    "quick",
                    "2026-12-01",
                    authorize=authorize,
                ):
                    self.fail("Body must not execute.")

        authorize.assert_not_called()

    def test_authorization_failure_prevents_snapshot(self):
        authorize = Mock(
            side_effect=RuntimeError("Skip")
        )

        with self.assertRaises(RuntimeError):
            with safety.protected_refresh(
                "quick",
                "2026-12-01",
                authorize=authorize,
            ):
                self.fail("Body must not execute.")

        self.assertNotIn("SNAPSHOT", self.events)
        self.assertFalse(guard.MARKER.exists())

    def test_existing_callers_remain_compatible(self):
        with safety.protected_refresh(
            "cached",
            "2026-12-01",
        ):
            self.events.append("BODY")

        self.assertIn("BODY", self.events)
        self.assertFalse(guard.MARKER.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)