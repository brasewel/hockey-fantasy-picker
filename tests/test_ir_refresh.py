"""Offline tests for IR refresh orchestration."""

import tempfile
import unittest

from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

import infrastructure.ir_refresh as ir


class IRRefreshTests(unittest.TestCase):

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)

        self.data = Path(temporary.name)
        self.date = "2026-12-01"

        patcher = patch.object(
            ir, "DATA_DIR", self.data
        )

        patcher.start()
        self.addCleanup(patcher.stop)

        self.history = (
            self.data / "historical_intelligence.json"
        )

        self.daily = (
            self.data
            / f"gm_daily_{self.date}.json"
        )

        self.history.write_text("{}")
        self.daily.write_text("{}")

    def test_missing_snapshot_rejected_cleanly(self):
        with self.assertRaisesRegex(ValueError, "unavailable or invalid"):
            ir.validate_daily_snapshot(None, self.date)

    def test_valid_cache_reused(self):
        with (
            patch.object(
                ir, "load_valid_ir_analysis"
            ),
            patch.object(
                ir, "rebuild_ir_analysis"
            ) as rebuild,
        ):
            result = ir.ensure_ir_analysis(self.date)

        self.assertEqual(result, "REUSED")
        rebuild.assert_not_called()

    def test_stale_cache_rebuilt(self):
        with (
            patch.object(
                ir,
                "load_valid_ir_analysis",
                side_effect=ValueError("Stale"),
            ),
            patch.object(
                ir, "rebuild_ir_analysis"
            ) as rebuild,
        ):
            result = ir.ensure_ir_analysis(self.date)

        self.assertEqual(result, "REBUILT")
        rebuild.assert_called_once_with(self.date)

    def test_missing_daily_unavailable(self):
        self.daily.unlink()

        with patch.object(
            ir, "rebuild_ir_analysis"
        ) as rebuild:
            result = ir.ensure_ir_analysis(self.date)

        self.assertEqual(result, "UNAVAILABLE")
        rebuild.assert_not_called()

    def test_missing_history_unavailable(self):
        self.history.unlink()

        self.assertEqual(
            ir.ensure_ir_analysis(self.date),
            "UNAVAILABLE",
        )

    def test_missing_daily_invalidates_manifest(self):
        self.daily.unlink()

        manifest = self.data / ir.MANIFEST
        manifest.write_text("{}")

        ir.ensure_ir_analysis(self.date)

        self.assertFalse(manifest.exists())

    def test_rebuild_failure_propagates(self):
        with (
            patch.object(
                ir,
                "load_valid_ir_analysis",
                side_effect=ValueError("Stale"),
            ),
            patch.object(
                ir,
                "rebuild_ir_analysis",
                side_effect=RuntimeError("Failed"),
            ),
        ):
            with self.assertRaises(RuntimeError):
                ir.ensure_ir_analysis(self.date)

    def test_invalid_date_rejected(self):
        with self.assertRaises(ValueError):
            ir.ensure_ir_analysis("invalid-date")

    def sample_daily(self):
        return {
            "date": self.date,
            "generated_at": datetime.now(
                ZoneInfo("America/Toronto")
            ).isoformat(),
            "refresh_quality": "PARTIAL",
            "skaters": [{"name": "Example"}],
            "goalies": [],
        }

    def test_partial_snapshot_preserved(self):
        result = ir.validate_daily_snapshot(
            self.sample_daily(), self.date
        )

        self.assertEqual(
            result["refresh_quality"], "PARTIAL"
        )

    def test_daily_date_mismatch(self):
        daily = self.sample_daily()
        daily["date"] = "2026-12-02"

        with self.assertRaises(ValueError):
            ir.validate_daily_snapshot(
                daily, self.date
            )

    def test_empty_roster_rejected(self):
        daily = self.sample_daily()
        daily["skaters"] = []

        with self.assertRaises(ValueError):
            ir.validate_daily_snapshot(
                daily, self.date
            )

    def test_timezone_required(self):
        daily = self.sample_daily()
        daily["generated_at"] = (
            "2026-12-01T12:00:00"
        )

        with self.assertRaises(ValueError):
            ir.validate_daily_snapshot(
                daily, self.date
            )

    def test_model_fingerprints_present(self):
        self.assertIn(
            "analysis/injuries/ir_intelligence.py", ir.MODEL_FILES
        )

        self.assertIn(
            "analysis/skaters/roster_opportunities.py", ir.MODEL_FILES
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
