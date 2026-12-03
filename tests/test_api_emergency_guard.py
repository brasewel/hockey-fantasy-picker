"""Offline emergency API protection tests."""

import json
import os
import sqlite3
import tempfile
import unittest

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import infrastructure.api_emergency_guard as guard
import infrastructure.api_protection as protection
import infrastructure.api_monitor as monitor


class APIEmergencyGuardTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        self.root = Path(temp.name)

        patches = [
            patch.object(
                guard,
                "MARKER",
                self.root / "emergency.json",
            ),
            patch.object(
                guard,
                "_memory_blocked",
                False,
            ),
            patch.object(
                monitor,
                "DB_PATH",
                self.root / "usage.sqlite3",
            ),
            patch.dict(os.environ, {
                "FANTASY_GM_API_PROTECTION": "1",
            }),
        ]

        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def response(self, status=429):
        return SimpleNamespace(
            status_code=status,
            headers={},
        )

    def test_initial_state_available(self):
        self.assertFalse(guard.blocked())
        guard.ensure_available()

    def test_activation_blocks_requests(self):
        guard.activate("nhl")

        with self.assertRaises(guard.EmergencyStop):
            guard.ensure_available()

    def test_marker_survives_process_restart(self):
        guard.activate("nhl")

        guard._memory_blocked = False

        self.assertTrue(guard.blocked())

    def test_marker_contains_safe_metadata(self):
        guard.activate("nhl")

        payload = json.loads(
            guard.MARKER.read_text()
        )

        self.assertEqual(
            payload["provider"], "nhl"
        )

        self.assertTrue(
            payload["manual_review_required"]
        )

    def test_original_marker_preserved(self):
        guard.activate("nhl")

        original = guard.MARKER.read_bytes()

        guard.activate("yahoo")

        self.assertEqual(
            guard.MARKER.read_bytes(),
            original,
        )

    def test_corrupt_marker_still_blocks(self):
        guard.MARKER.write_text("invalid JSON")

        self.assertTrue(guard.blocked())

    def test_storage_failure_blocks_current_process(self):
        with patch.object(
            Path,
            "open",
            side_effect=OSError("Simulated failure"),
        ):
            with self.assertRaises(OSError):
                guard.activate("nhl")

        self.assertTrue(guard.blocked())

    def test_blocked_request_not_reserved(self):
        guard.activate("nhl")

        with patch.object(
            protection, "reserve"
        ) as reserve:

            with self.assertRaises(
                guard.EmergencyStop
            ):
                protection.before_request("nhl")

        reserve.assert_not_called()

    def test_blocked_request_never_reaches_provider(self):
        guard.activate("nhl")

        fetch = Mock()

        with self.assertRaises(
            guard.EmergencyStop
        ):
            monitor.monitored_call(
                "nhl",
                "schedule",
                "GET",
                fetch,
            )

        fetch.assert_not_called()

    def test_cooldown_failure_activates_guard(self):
        with patch.object(
            protection,
            "observe_response",
            side_effect=sqlite3.Error("Simulated"),
        ):
            with self.assertRaises(sqlite3.Error):
                protection.after_response(
                    "nhl",
                    self.response(),
                )

        self.assertTrue(guard.blocked())

    def test_normal_cooldown_does_not_activate_guard(self):
        with patch.object(
            protection,
            "observe_response",
            return_value="cooldown recorded",
        ):
            protection.after_response(
                "nhl",
                self.response(),
            )

        self.assertFalse(guard.blocked())

    def test_non_rate_limit_failure_not_latched(self):
        with patch.object(
            protection,
            "observe_response",
            side_effect=sqlite3.Error("Simulated"),
        ):
            with self.assertRaises(sqlite3.Error):
                protection.after_response(
                    "nhl",
                    self.response(200),
                )

        self.assertFalse(guard.blocked())

    def test_disabled_protection_preserves_behavior(self):
        guard.activate("nhl")

        with patch.dict(os.environ, {
            "FANTASY_GM_API_PROTECTION": "0",
        }):
            with patch.object(
                protection, "reserve"
            ) as reserve:

                protection.before_request("nhl")

        reserve.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
