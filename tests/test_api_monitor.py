"""Offline API monitoring regression tests."""

import sqlite3
import tempfile
import unittest

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import infrastructure.api_monitor as monitor


class APIMonitorTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.path = (
            Path(self.temp.name) / "usage.sqlite3"
        )

        patcher = patch.object(
            monitor,
            "DB_PATH",
            self.path,
        )

        patcher.start()
        self.addCleanup(patcher.stop)

    def record(self, provider="yahoo", status=200):
        monitor.record_request(
            provider,
            "test_operation",
            "GET",
            status_code=status,
            outcome="HTTP_RESPONSE",
            duration_ms=10,
        )

    def test_missing_database_is_not_initialized(self):
        result = monitor.usage_summary()

        self.assertFalse(
            result["monitoring_initialized"]
        )

        self.assertFalse(self.path.exists())

    def test_successful_request_counted(self):
        self.record()

        result = monitor.usage_summary()

        self.assertEqual(result["total_calls"], 1)
        self.assertEqual(result["successful_calls"], 1)

    def test_failed_request_counted(self):
        self.record(status=503)

        result = monitor.usage_summary()

        self.assertEqual(result["failed_calls"], 1)

    def test_rate_limit_counted(self):
        self.record(status=429)

        result = monitor.usage_summary()

        self.assertEqual(
            result["rate_limited_calls"], 1
        )

        self.assertEqual(result["failed_calls"], 1)

    def test_provider_separation(self):
        self.record("yahoo")
        self.record("nhl")
        self.record("nhl")

        result = monitor.usage_summary()

        counts = {
            row["provider"]: row["calls"]
            for row in result["providers"]
        }

        self.assertEqual(
            counts,
            {"yahoo": 1, "nhl": 2},
        )

    def test_unknown_provider_rejected(self):
        with self.assertRaises(ValueError):
            self.record("unknown")

    def test_unsafe_operation_rejected(self):
        with self.assertRaises(ValueError):
            monitor.record_request(
                "yahoo",
                "https://example.com/?token=secret",
                "GET",
            )

    def test_response_preserved(self):
        response = SimpleNamespace(
            status_code=200
        )

        result = monitor.monitored_call(
            "nhl",
            "schedule",
            "GET",
            lambda: response,
        )

        self.assertIs(result, response)

    def test_transport_error_preserved(self):
        def fail():
            raise RuntimeError("Simulated failure")

        with self.assertRaises(RuntimeError):
            monitor.monitored_call(
                "nhl",
                "schedule",
                "GET",
                fail,
            )

        result = monitor.usage_summary()

        self.assertEqual(result["failed_calls"], 1)

    def test_request_arguments_not_logged(self):
        def request(url, headers):
            return SimpleNamespace(status_code=200)

        monitor.monitored_call(
            "yahoo",
            "roster",
            "GET",
            request,
            "https://example.com/?token=SECRET_URL",
            headers={
                "Authorization": "SECRET_HEADER"
            },
        )

        raw = self.path.read_bytes()

        self.assertNotIn(b"SECRET_URL", raw)
        self.assertNotIn(b"SECRET_HEADER", raw)

    def test_recent_requests_newest_first(self):
        self.record(status=200)
        self.record(status=429)

        rows = monitor.recent_requests()

        self.assertEqual(
            rows[0]["status_code"], 429
        )

    def test_history_available(self):
        self.record("nhl")

        rows = monitor.daily_history()

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["calls"], 1)

    def test_monitor_failure_preserves_response(self):
        response = SimpleNamespace(status_code=200)

        with patch.object(
            monitor,
            "record_request",
            side_effect=sqlite3.Error("Test"),
        ):
            result = monitor.monitored_call(
                "nhl",
                "schedule",
                "GET",
                lambda: response,
            )

        self.assertIs(result, response)

    def test_monitor_failure_preserves_exception(self):
        def fail():
            raise RuntimeError("Original failure")

        with patch.object(
            monitor,
            "record_request",
            side_effect=sqlite3.Error("Test"),
        ):
            with self.assertRaisesRegex(
                RuntimeError,
                "Original failure",
            ):
                monitor.monitored_call(
                    "nhl",
                    "schedule",
                    "GET",
                    fail,
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
