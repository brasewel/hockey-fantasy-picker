"""Offline subprocess timeout regression tests."""

import subprocess
import unittest

from unittest.mock import patch

import infrastructure.refresh as refresh


class RefreshSubprocessTests(unittest.TestCase):

    def test_default_timeout(self):
        with patch.dict("os.environ", {}, clear=True):
            with patch.object(
                refresh.subprocess, "run"
            ) as execute:

                refresh.run("projection_engine.py")

        self.assertEqual(
            execute.call_args.kwargs["timeout"],
            1800,
        )

    def test_configured_timeout(self):
        with patch.dict("os.environ", {
            "FANTASY_GM_SUBPROCESS_TIMEOUT": "300",
        }):
            with patch.object(
                refresh.subprocess, "run"
            ) as execute:

                refresh.run("projection_engine.py")

        self.assertEqual(
            execute.call_args.kwargs["timeout"],
            300,
        )

        self.assertTrue(
            execute.call_args.kwargs["check"]
        )

    def test_timeout_propagates(self):
        with patch.object(
            refresh.subprocess,
            "run",
            side_effect=subprocess.TimeoutExpired(
                cmd="simulated",
                timeout=300,
            ),
        ):
            with self.assertRaises(
                subprocess.TimeoutExpired
            ):
                refresh.run("projection_engine.py")

    def test_invalid_timeout_blocks_execution(self):
        for value in ("0", "-1", "7201", "invalid"):
            with self.subTest(value=value):
                with patch.dict("os.environ", {
                    "FANTASY_GM_SUBPROCESS_TIMEOUT": value,
                }):
                    with patch.object(
                        refresh.subprocess, "run"
                    ) as execute:

                        with self.assertRaises(ValueError):
                            refresh.run(
                                "projection_engine.py"
                            )

                        execute.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
