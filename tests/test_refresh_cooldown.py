"""Offline refresh cooldown regression tests."""

import tempfile
import unittest

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import infrastructure.refresh_cooldown as cooldown


class RefreshCooldownTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        patcher = patch.object(
            cooldown,
            "DB_PATH",
            Path(temp.name) / "cooldown.sqlite3",
        )

        patcher.start()
        self.addCleanup(patcher.stop)

    def test_first_quick_refresh_allowed(self):
        cooldown.reserve_refresh("quick", now=10000)

        self.assertTrue(cooldown.DB_PATH.exists())

    def test_duplicate_quick_refresh_blocked(self):
        cooldown.reserve_refresh("quick", now=10000)

        with self.assertRaises(cooldown.RefreshCooldown):
            cooldown.reserve_refresh("quick", now=10001)

    def test_quick_refresh_after_interval(self):
        cooldown.reserve_refresh("quick", now=10000)
        cooldown.reserve_refresh("quick", now=10300)

    def test_duplicate_full_refresh_blocked(self):
        cooldown.reserve_refresh("full", now=10000)

        with self.assertRaises(cooldown.RefreshCooldown):
            cooldown.reserve_refresh("full", now=10600)

    def test_full_refresh_after_interval(self):
        cooldown.reserve_refresh("full", now=10000)
        cooldown.reserve_refresh("full", now=13600)

    def test_cached_analysis_unrestricted(self):
        for _ in range(20):
            cooldown.reserve_refresh("cached", now=10000)

        self.assertFalse(cooldown.DB_PATH.exists())

    def test_cached_analysis_during_network_cooldown(self):
        cooldown.reserve_refresh("quick", now=10000)

        for _ in range(20):
            cooldown.reserve_refresh("cached", now=10001)

    def test_full_then_quick_blocked(self):
        cooldown.reserve_refresh("full", now=10000)

        with self.assertRaises(cooldown.RefreshCooldown):
            cooldown.reserve_refresh("quick", now=10001)

    def test_quick_then_full_blocked(self):
        cooldown.reserve_refresh("quick", now=10000)

        with self.assertRaises(cooldown.RefreshCooldown):
            cooldown.reserve_refresh("full", now=10001)

    def test_failed_attempt_still_consumes_cooldown(self):
        cooldown.reserve_refresh("quick", now=10000)

        # Simulate a refresh failing after reservation.
        with self.assertRaises(cooldown.RefreshCooldown):
            cooldown.reserve_refresh("quick", now=10002)

    def test_rejected_attempt_does_not_extend_cooldown(self):
        cooldown.reserve_refresh("quick", now=10000)

        with self.assertRaises(cooldown.RefreshCooldown):
            cooldown.reserve_refresh("quick", now=10299)

        cooldown.reserve_refresh("quick", now=10300)

    def test_invalid_mode_rejected(self):
        with self.assertRaises(ValueError):
            cooldown.reserve_refresh("unknown", now=10000)

    def test_invalid_timestamp_rejected(self):
        for value in (-1, float("nan"), float("inf")):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    cooldown.reserve_refresh(
                        "quick", now=value
                    )

    def test_clock_rollback_blocks_refresh(self):
        cooldown.reserve_refresh("quick", now=10000)

        with self.assertRaises(cooldown.RefreshCooldown):
            cooldown.reserve_refresh("quick", now=9900)

    def test_concurrent_reservations_atomic(self):
        def attempt(_):
            try:
                cooldown.reserve_refresh(
                    "quick", now=10000
                )
                return True

            except cooldown.RefreshCooldown:
                return False

        with ThreadPoolExecutor(max_workers=8) as executor:
            results = list(
                executor.map(attempt, range(20))
            )

        self.assertEqual(sum(results), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
