"""Offline tests for waiver refresh orchestration."""

import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

import infrastructure.waiver_refresh as wr


class WaiverRefreshTests(unittest.TestCase):

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)

        self.data = Path(temporary.name)

        patcher = patch.object(
            wr, "DATA_DIR", self.data
        )

        patcher.start()
        self.addCleanup(patcher.stop)

        self.history = (
            self.data / "historical_intelligence.json"
        )

        self.history.write_text('{"players": {}}')

    def test_valid_cache_reused(self):
        with (
            patch.object(
                wr, "load_valid_waiver_analysis"
            ),
            patch.object(
                wr, "rebuild_waiver_analysis"
            ) as rebuild,
        ):
            result = wr.ensure_waiver_analysis()

        self.assertEqual(result, "REUSED")
        rebuild.assert_not_called()

    def test_stale_cache_rebuilt(self):
        with (
            patch.object(
                wr,
                "load_valid_waiver_analysis",
                side_effect=ValueError("Stale"),
            ),
            patch.object(
                wr, "rebuild_waiver_analysis"
            ) as rebuild,
        ):
            result = wr.ensure_waiver_analysis()

        self.assertEqual(result, "REBUILT")
        rebuild.assert_called_once_with(None)

    def test_missing_manifest_rebuilt(self):
        with (
            patch.object(
                wr,
                "load_valid_waiver_analysis",
                side_effect=FileNotFoundError(),
            ),
            patch.object(
                wr, "rebuild_waiver_analysis"
            ) as rebuild,
        ):
            result = wr.ensure_waiver_analysis()

        self.assertEqual(result, "REBUILT")
        rebuild.assert_called_once_with(None)

    def test_missing_history_skips_rebuild(self):
        self.history.unlink()

        with patch.object(
            wr, "rebuild_waiver_analysis"
        ) as rebuild:
            result = wr.ensure_waiver_analysis()

        self.assertEqual(result, "UNAVAILABLE")
        rebuild.assert_not_called()

    def test_missing_history_removes_manifest(self):
        self.history.unlink()

        manifest = self.data / wr.MANIFEST
        manifest.write_text("{}")

        wr.ensure_waiver_analysis()

        self.assertFalse(manifest.exists())

    def test_rebuild_failure_propagates(self):
        with (
            patch.object(
                wr,
                "load_valid_waiver_analysis",
                side_effect=ValueError("Stale"),
            ),
            patch.object(
                wr,
                "rebuild_waiver_analysis",
                side_effect=RuntimeError("Failed"),
            ),
        ):
            with self.assertRaises(RuntimeError):
                wr.ensure_waiver_analysis()

    def test_requested_date_forwarded(self):
        with (
            patch.object(
                wr,
                "load_valid_waiver_analysis",
                side_effect=ValueError("Wrong date"),
            ) as load,
            patch.object(
                wr, "rebuild_waiver_analysis"
            ) as rebuild,
        ):
            wr.ensure_waiver_analysis("2026-12-01")

        load.assert_called_once_with("2026-12-01")
        rebuild.assert_called_once_with("2026-12-01")

    def test_modified_output_detectable(self):
        for filename in wr.OUTPUTS:
            (self.data / filename).write_text("{}")

        before = wr.output_hashes()

        (self.data / wr.OUTPUTS[0]).write_text(
            '{"changed": true}'
        )

        self.assertNotEqual(
            before,
            wr.output_hashes(),
        )

    def test_trade_manifest_is_dependency(self):
        self.assertIn(
            "trade_manifest.json",
            wr.INPUTS,
        )

    def test_model_sources_are_dependencies(self):
        self.assertIn(
            "analysis/waivers/sustainable_waivers.py",
            wr.MODEL_FILES,
        )

        self.assertIn(
            "analysis/waivers/waiver_watchlist.py",
            wr.MODEL_FILES,
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
