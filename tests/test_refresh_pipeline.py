"""Offline tests for unified refresh orchestration."""

import unittest

from contextlib import contextmanager, nullcontext
from unittest.mock import patch

import infrastructure.refresh as refresh


TARGET_DATE = "2026-12-01"


class RefreshPipelineTests(unittest.TestCase):

    def setUp(self):
        usage = patch("analysis.championship.games_limits.load_games_usage", return_value={"stale": False})
        usage.start()
        self.addCleanup(usage.stop)
        self.events = []

        @contextmanager
        def fake_protection(mode, target_date, validator=None):
            self.events.append("lock acquired")

            try:
                yield

                if validator:
                    validator()

                self.events.append("success")

            except BaseException:
                self.events.append("failure")
                raise

            finally:
                self.events.append("lock released")

        protection = patch.object(
            refresh,
            "protected_refresh",
            side_effect=fake_protection,
        )

        validation = patch.object(
            refresh,
            "validate_refresh_outputs",
            side_effect=lambda *args: self.events.append(
                "validated"
            ),
        )

        core = patch.object(
            refresh,
            "_refresh_mode",
            side_effect=lambda *args: self.events.append(
                "core analysis"
            ),
        )

        sync = patch("infrastructure.ownership_refresh.synchronize_if_changed")
        checkpoint = patch("infrastructure.refresh_safety.secondary_checkpoint", side_effect=nullcontext)
        tracker = patch("analysis.championship.games_usage_sync.synchronize")
        for patcher in (protection, validation, core, sync, checkpoint, tracker):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_quick_daily_inside_lock(self):
        result = {"date": TARGET_DATE}

        def generate(target_date):
            self.events.append("daily analysis")
            return result

        with patch.object(
            refresh,
            "_generate_daily_snapshot",
            side_effect=generate,
        ):
            actual = refresh.refresh_mode(
                "quick", TARGET_DATE
            )

        self.assertEqual(actual, result)

        self.assertEqual(
            self.events,
            [
                "lock acquired",
                "daily analysis",
                "core analysis",
                "validated",
                "success",
                "lock released",
            ],
        )

    def test_stale_usage_quick_refresh_inside_lock(self):
        result = {
            "date": TARGET_DATE,
            "refresh_quality": "COMPLETE",
        }

        def generate(target_date):
            self.events.append("daily analysis")
            return result

        def validate(target_date, *, daily_only=False):
            self.assertEqual(target_date, TARGET_DATE)
            self.assertTrue(daily_only)
            self.events.append("validated")

        with (
            patch(
                "analysis.championship.games_limits.load_games_usage",
                return_value={"stale": True},
            ),
            patch.object(
                refresh,
                "_generate_daily_snapshot",
                side_effect=generate,
            ),
            patch.object(
                refresh,
                "validate_refresh_outputs",
                side_effect=validate,
            ) as validator,
        ):
            actual = refresh.refresh_mode(
                "quick", TARGET_DATE
            )

        self.assertEqual(actual, result)
        validator.assert_called_once_with(
            TARGET_DATE, daily_only=True
        )

        self.assertEqual(
            self.events,
            [
                "lock acquired",
                "daily analysis",
                "core analysis",
                "validated",
                "success",
                "lock released",
            ],
        )

    def test_full_daily_inside_lock(self):
        result = {"date": TARGET_DATE}

        with patch.object(
            refresh,
            "_generate_daily_snapshot",
            return_value=result,
        ) as generate:
            actual = refresh.refresh_mode(
                "full", TARGET_DATE
            )

        generate.assert_called_once_with(TARGET_DATE)
        self.assertEqual(actual, result)

    def test_cached_never_generates_live_daily(self):
        saved = {"date": TARGET_DATE}

        with patch.object(
            refresh,
            "_generate_daily_snapshot",
        ) as generate:

            with patch.object(
                refresh,
                "load_daily_snapshot",
                return_value=saved,
            ):
                actual = refresh.refresh_mode(
                    "cached", TARGET_DATE
                )

        generate.assert_not_called()
        self.assertEqual(actual, saved)

    def test_cached_missing_snapshot(self):
        with patch.object(
            refresh,
            "_generate_daily_snapshot",
        ) as generate:

            with patch.object(
                refresh,
                "load_daily_snapshot",
                return_value=None,
            ):
                result = refresh.refresh_mode(
                    "cached", TARGET_DATE
                )

        generate.assert_not_called()
        self.assertIsNone(result)

    def test_daily_failure_propagates(self):
        with patch.object(
            refresh,
            "_generate_daily_snapshot",
            side_effect=RuntimeError(
                "Simulated daily API failure"
            ),
        ):
            with self.assertRaises(RuntimeError):
                refresh.refresh_mode(
                    "quick", TARGET_DATE
                )

        self.assertIn("failure", self.events)
        self.assertNotIn("success", self.events)
        self.assertNotIn("validated", self.events)
        self.assertEqual(
            self.events[-1], "lock released"
        )

    def test_secondary_failure_keeps_daily_evidence(self):
        result = {"date": TARGET_DATE, "refresh_quality": "COMPLETE"}
        with (
            patch.object(refresh, "_generate_daily_snapshot", return_value=result),
            patch.object(refresh, "_refresh_mode", side_effect=ValueError("mismatch")),
            patch.object(refresh, "MANIFEST"),
            patch.object(refresh, "save_daily_snapshot") as save,
            patch.object(refresh, "validate_refresh_outputs") as validate,
        ):
            actual = refresh.refresh_mode("quick", TARGET_DATE)
        self.assertEqual(actual["refresh_quality"], "COMPLETE")
        self.assertEqual(actual["secondary_refresh_error"], "ValueError")
        save.assert_called_once_with(actual)
        validate.assert_called_once_with(TARGET_DATE, daily_only=True)

    def test_invalid_mode_rejected(self):
        with self.assertRaises(ValueError):
            refresh.refresh_mode(
                "invalid", TARGET_DATE
            )

        self.assertEqual(self.events, [])

    def test_invalid_date_rejected(self):
        with self.assertRaises(ValueError):
            refresh.refresh_mode(
                "quick", "not-a-date"
            )

        self.assertEqual(self.events, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
