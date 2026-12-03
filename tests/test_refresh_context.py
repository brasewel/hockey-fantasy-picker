"""Offline refresh correlation regression tests."""

import os
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

import infrastructure.api_monitor as api_monitor
import infrastructure.refresh_context as context


class RefreshContextTests(unittest.TestCase):

    def setUp(self):
        patcher = patch.dict(os.environ, {})
        patcher.start()
        self.addCleanup(patcher.stop)

        os.environ.pop(context.ENV_KEY, None)

    def test_context_sets_id(self):
        with context.refresh_context("refresh-123"):
            self.assertEqual(
                context.current_refresh_id(),
                "refresh-123",
            )

    def test_context_clears_id(self):
        with context.refresh_context("refresh-123"):
            pass

        self.assertIsNone(
            context.current_refresh_id()
        )

    def test_previous_id_restored(self):
        os.environ[context.ENV_KEY] = "previous"

        with context.refresh_context("refresh-123"):
            pass

        self.assertEqual(
            context.current_refresh_id(),
            "previous",
        )

    def test_exception_restores_context(self):
        with self.assertRaises(RuntimeError):
            with context.refresh_context("refresh-123"):
                raise RuntimeError("Simulated failure")

        self.assertIsNone(
            context.current_refresh_id()
        )

    def test_nested_context_restored(self):
        with context.refresh_context("outer"):
            with context.refresh_context("inner"):
                self.assertEqual(
                    context.current_refresh_id(),
                    "inner",
                )

            self.assertEqual(
                context.current_refresh_id(),
                "outer",
            )

    def test_invalid_id_rejected(self):
        for value in (
            None,
            "",
            "unsafe/value",
            "a" * 101,
        ):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    with context.refresh_context(value):
                        pass

    def test_api_telemetry_correlated(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "usage.sqlite3"

            with patch.object(
                api_monitor, "DB_PATH", path
            ):
                with context.refresh_context("refresh-123"):
                    api_monitor.record_request(
                        "nhl",
                        "schedule",
                        "GET",
                        status_code=200,
                        outcome="HTTP_RESPONSE",
                    )

                rows = api_monitor.recent_requests()

                self.assertEqual(
                    rows[0]["refresh_id"],
                    "refresh-123",
                )

    def test_unrelated_request_not_correlated(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "usage.sqlite3"

            with patch.object(
                api_monitor, "DB_PATH", path
            ):
                with context.refresh_context("refresh-123"):
                    pass

                api_monitor.record_request(
                    "nhl",
                    "schedule",
                    "GET",
                    status_code=200,
                    outcome="HTTP_RESPONSE",
                )

                rows = api_monitor.recent_requests()

                self.assertIsNone(
                    rows[0]["refresh_id"]
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
