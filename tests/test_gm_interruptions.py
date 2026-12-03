"""Offline graceful interruption regression tests."""

import signal
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

import automation.gm_interruptions as interruptions
import automation.gm_run_health as health
import automation.gm_runner as runner


class GMInterruptionTests(unittest.TestCase):

    def test_sigterm_handler_installed(self):
        with interruptions.graceful_interruptions():
            handler = signal.getsignal(signal.SIGTERM)

            self.assertTrue(callable(handler))

    def test_original_handlers_restored(self):
        original = {
            sig: signal.getsignal(sig)
            for sig in (signal.SIGTERM, signal.SIGINT)
        }

        with interruptions.graceful_interruptions():
            pass

        for sig, handler in original.items():
            self.assertEqual(
                signal.getsignal(sig), handler
            )

    def test_sigterm_raises_interruption(self):
        with interruptions.graceful_interruptions():
            handler = signal.getsignal(signal.SIGTERM)

            with self.assertRaises(
                interruptions.GMInterrupted
            ):
                handler(signal.SIGTERM, None)

    def test_sigint_raises_interruption(self):
        with interruptions.graceful_interruptions():
            handler = signal.getsignal(signal.SIGINT)

            with self.assertRaises(
                interruptions.GMInterrupted
            ):
                handler(signal.SIGINT, None)

    def test_repeated_signal_does_not_interrupt_cleanup(self):
        with interruptions.graceful_interruptions():
            handler = signal.getsignal(signal.SIGTERM)

            with self.assertRaises(
                interruptions.GMInterrupted
            ):
                handler(signal.SIGTERM, None)

            handler(signal.SIGTERM, None)

    def test_handlers_restored_after_exception(self):
        original = signal.getsignal(signal.SIGTERM)

        with self.assertRaises(RuntimeError):
            with interruptions.graceful_interruptions():
                raise RuntimeError("Simulated failure")

        self.assertEqual(
            signal.getsignal(signal.SIGTERM),
            original,
        )

    def test_interruption_not_ordinary_exception(self):
        self.assertFalse(
            issubclass(
                interruptions.GMInterrupted,
                Exception,
            )
        )

    def test_runner_records_interruption(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(
                health,
                "HEALTH_DIR",
                Path(temp) / "health",
            ), patch.object(
                runner,
                "run",
                side_effect=interruptions.GMInterrupted(
                    "Simulated interruption"
                ),
            ), patch("sys.argv", [
                "gm_runner.py",
                "--mode",
                "quick",
            ]):
                self.assertEqual(runner.main(), 1)

                event = health.summary()["latest_run"]

                self.assertEqual(
                    event["status"], "FAILED"
                )

                self.assertEqual(
                    event["error_type"],
                    "GMInterrupted",
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
