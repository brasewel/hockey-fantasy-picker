"""Offline asynchronous API monitoring tests."""

import asyncio
import sqlite3
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

import infrastructure.api_monitor as monitor


class AsyncMonitorTests(unittest.IsolatedAsyncioTestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        patcher = patch.object(
            monitor,
            "DB_PATH",
            Path(temp.name) / "usage.sqlite3",
        )

        patcher.start()
        self.addCleanup(patcher.stop)

    async def test_successful_operation(self):
        async def request():
            return {"games": []}

        result = await monitor.monitored_async_call(
            "goalie", "starting_goalies", request
        )

        self.assertEqual(result, {"games": []})

        summary = monitor.usage_summary()

        self.assertEqual(summary["total_calls"], 1)
        self.assertEqual(summary["successful_calls"], 1)

    async def test_failure_preserved(self):
        async def request():
            raise RuntimeError("Provider failure")

        with self.assertRaisesRegex(
            RuntimeError, "Provider failure"
        ):
            await monitor.monitored_async_call(
                "goalie", "starting_goalies", request
            )

        self.assertEqual(
            monitor.usage_summary()["failed_calls"], 1
        )

    async def test_no_fabricated_http_status(self):
        async def request():
            return {}

        await monitor.monitored_async_call(
            "goalie", "starting_goalies", request
        )

        row = monitor.recent_requests()[0]

        self.assertIsNone(row["status_code"])
        self.assertEqual(row["outcome"], "MCP_SUCCESS")

    async def test_timeout_preserved(self):
        async def request():
            raise TimeoutError("Timed out")

        with self.assertRaises(TimeoutError):
            await monitor.monitored_async_call(
                "goalie", "starting_goalies", request
            )

        self.assertEqual(
            monitor.usage_summary()["failed_calls"], 1
        )

    async def test_telemetry_failure_preserves_result(self):
        async def request():
            return {"valid": True}

        with patch.object(
            monitor,
            "record_request",
            side_effect=sqlite3.Error("Simulated failure"),
        ):
            result = await monitor.monitored_async_call(
                "goalie", "starting_goalies", request
            )

        self.assertEqual(result, {"valid": True})

    async def test_cancellation_preserved(self):
        async def request():
            raise asyncio.CancelledError()

        with self.assertRaises(asyncio.CancelledError):
            await monitor.monitored_async_call(
                "goalie", "starting_goalies", request
            )

        self.assertEqual(
            monitor.usage_summary()["unknown_outcomes"], 1
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
