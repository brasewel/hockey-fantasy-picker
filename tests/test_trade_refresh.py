"""Offline regression tests for trade refresh orchestration."""

import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

import infrastructure.trade_refresh as tr


class TradeRefreshTests(unittest.TestCase):

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)

        self.data = Path(self.temporary.name)

        self.patcher = patch.object(
            tr, "DATA_DIR", self.data
        )

        self.patcher.start()
        self.addCleanup(self.patcher.stop)

        self.history = (
            self.data / "historical_intelligence.json"
        )

        self.history.write_text('{"players": {}}')

    def test_valid_cache_reused(self):
        with (
            patch.object(
                tr, "load_valid_trade_analysis"
            ),
            patch.object(
                tr, "rebuild_trade_analysis"
            ) as rebuild,
        ):
            result = tr.ensure_trade_analysis()

        self.assertEqual(result, "REUSED")
        rebuild.assert_not_called()

    def test_stale_cache_rebuilt(self):
        with (
            patch.object(
                tr,
                "load_valid_trade_analysis",
                side_effect=ValueError("Stale"),
            ),
            patch.object(
                tr, "rebuild_trade_analysis"
            ) as rebuild,
        ):
            result = tr.ensure_trade_analysis()

        self.assertEqual(result, "REBUILT")
        rebuild.assert_called_once_with()

    def test_missing_manifest_rebuilt(self):
        with (
            patch.object(
                tr,
                "load_valid_trade_analysis",
                side_effect=FileNotFoundError(),
            ),
            patch.object(
                tr, "rebuild_trade_analysis"
            ) as rebuild,
        ):
            result = tr.ensure_trade_analysis()

        self.assertEqual(result, "REBUILT")
        rebuild.assert_called_once_with()

    def test_missing_history_skips_rebuild(self):
        self.history.unlink()

        with patch.object(
            tr, "rebuild_trade_analysis"
        ) as rebuild:
            result = tr.ensure_trade_analysis()

        self.assertEqual(result, "UNAVAILABLE")
        rebuild.assert_not_called()

    def test_missing_history_invalidates_manifest(self):
        self.history.unlink()

        manifest = self.data / tr.MANIFEST
        manifest.write_text("{}")

        tr.ensure_trade_analysis()

        self.assertFalse(manifest.exists())

    def test_rebuild_failure_propagates(self):
        with (
            patch.object(
                tr,
                "load_valid_trade_analysis",
                side_effect=ValueError("Stale"),
            ),
            patch.object(
                tr,
                "rebuild_trade_analysis",
                side_effect=RuntimeError("Failed"),
            ),
        ):
            with self.assertRaises(RuntimeError):
                tr.ensure_trade_analysis()

    def test_file_change_changes_digest(self):
        path = self.data / "example.json"

        path.write_text('{"value": 1}')
        before = tr.digest(path)

        path.write_text('{"value": 2}')
        after = tr.digest(path)

        self.assertNotEqual(before, after)

    def test_unchanged_file_preserves_digest(self):
        path = self.data / "example.json"

        path.write_text('{"value": 1}')
        before = tr.digest(path)

        path.write_text('{"value": 1}')
        after = tr.digest(path)

        self.assertEqual(before, after)

    def test_output_fingerprints(self):
        for filename in tr.OUTPUTS:
            (self.data / filename).write_text("{}")

        result = tr.output_hashes()

        self.assertEqual(
            set(result),
            set(tr.OUTPUTS),
        )

    def test_modified_output_detectable(self):
        for filename in tr.OUTPUTS:
            (self.data / filename).write_text("{}")

        before = tr.output_hashes()

        (self.data / tr.OUTPUTS[0]).write_text(
            '{"modified": true}'
        )

        self.assertNotEqual(
            before,
            tr.output_hashes(),
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
