"""Offline goalie cache orchestration tests."""

import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

import infrastructure.goalie_refresh as gf


class GoalieRefreshTests(unittest.TestCase):

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)

        self.data = Path(temporary.name)
        self.date = "2026-12-01"

        patcher = patch.object(
            gf, "DATA", self.data
        )

        patcher.start()
        self.addCleanup(patcher.stop)

        self.daily = (
            self.data
            / f"gm_daily_{self.date}.json"
        )

        self.daily.write_text("{}")

    def test_valid_cache_reused(self):
        with (
            patch.object(
                gf, "load_valid_goalie_analysis"
            ),
            patch.object(
                gf, "rebuild_goalie_analysis"
            ) as rebuild,
        ):
            result = gf.ensure_goalie_analysis(
                self.date
            )

        self.assertEqual(result, "REUSED")
        rebuild.assert_not_called()

    def test_stale_cache_rebuilt(self):
        with (
            patch.object(
                gf,
                "load_valid_goalie_analysis",
                side_effect=ValueError("Stale"),
            ),
            patch.object(
                gf, "rebuild_goalie_analysis"
            ) as rebuild,
        ):
            result = gf.ensure_goalie_analysis(
                self.date
            )

        self.assertEqual(result, "REBUILT")
        rebuild.assert_called_once_with(self.date)

    def test_missing_daily_unavailable(self):
        self.daily.unlink()

        with patch.object(
            gf, "rebuild_goalie_analysis"
        ) as rebuild:
            result = gf.ensure_goalie_analysis(
                self.date
            )

        self.assertEqual(result, "UNAVAILABLE")
        rebuild.assert_not_called()

    def test_missing_daily_invalidates_manifest(self):
        self.daily.unlink()

        manifest = self.data / gf.MANIFEST
        manifest.write_text("{}")

        gf.ensure_goalie_analysis(self.date)

        self.assertFalse(manifest.exists())

    def test_invalid_date_rejected(self):
        with self.assertRaises(ValueError):
            gf.ensure_goalie_analysis("invalid")

    def test_rebuild_failure_propagates(self):
        with (
            patch.object(
                gf,
                "load_valid_goalie_analysis",
                side_effect=ValueError("Stale"),
            ),
            patch.object(
                gf,
                "rebuild_goalie_analysis",
                side_effect=RuntimeError("Failed"),
            ),
        ):
            with self.assertRaises(RuntimeError):
                gf.ensure_goalie_analysis(self.date)

    def sample_result(self):
        return {
            "date": self.date,
            "automatic_transactions": False,
            "roster_decision": "HOLD",
            "workload": {"complete": True},
            "stress": {
                "scenario_count": 54,
                "transactions": [
                    {
                        "scenario_count": 54,
                        "scenarios": [{}] * 54,
                    }
                ],
            },
            "recovery": {
                "status": "NOT APPLICABLE",
                "analysis": None,
            },
        }

    def test_valid_result(self):
        gf.validate_result(
            self.sample_result(), self.date
        )

    def test_automatic_transactions_rejected(self):
        result = self.sample_result()
        result["automatic_transactions"] = True

        with self.assertRaises(ValueError):
            gf.validate_result(result, self.date)

    def test_incomplete_workload_rejected(self):
        result = self.sample_result()
        result["workload"]["complete"] = False

        with self.assertRaises(ValueError):
            gf.validate_result(result, self.date)

    def test_incomplete_stress_matrix_rejected(self):
        result = self.sample_result()

        row = result["stress"]["transactions"][0]
        row["scenarios"].pop()

        result["stress"]["scenario_count"] = 53

        with self.assertRaises(ValueError):
            gf.validate_result(result, self.date)

    def test_unavailable_recovery_allowed(self):
        result = self.sample_result()

        result["recovery"] = {
            "status": "UNAVAILABLE",
            "analysis": None,
        }

        gf.validate_result(result, self.date)

    def test_incomplete_recovery_matrix_rejected(self):
        result = self.sample_result()

        result["recovery"] = {
            "status": "AVAILABLE",
            "analysis": {
                "scenario_count": 161,
                "scenarios": [{}] * 161,
            },
        }

        with self.assertRaises(ValueError):
            gf.validate_result(result, self.date)


if __name__ == "__main__":
    unittest.main(verbosity=2)
