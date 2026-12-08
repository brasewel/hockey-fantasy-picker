"""Offline regression tests for enhanced cache reuse."""

import unittest
from unittest.mock import patch

import infrastructure.refresh as refresh


class CacheEfficiencyTests(unittest.TestCase):

    def setUp(self):
        usage = patch("analysis.championship.games_limits.load_games_usage", return_value={"stale": False})
        usage.start()
        self.addCleanup(usage.stop)
        scoreboard = patch.object(refresh, "_collect_scoreboard_for_analysis")
        scoreboard.start()
        self.addCleanup(scoreboard.stop)
        self.date = "2026-12-01"

    def test_cached_reuses_valid_analysis(self):
        with (
            patch.object(refresh, "read"),
            patch.object(refresh, "load_enhanced") as load,
            patch.object(
                refresh, "_refresh_enhanced"
            ) as rebuild,
        ):
            refresh._refresh_mode(
                "cached", self.date
            )

        load.assert_called_once_with(self.date)
        rebuild.assert_not_called()

    def test_quick_reuses_valid_analysis(self):
        with (
            patch.object(refresh, "read"),
            patch.object(refresh, "load_enhanced") as load,
            patch.object(
                refresh, "_refresh_enhanced"
            ) as rebuild,
        ):
            refresh._refresh_mode(
                "quick", self.date
            )

        load.assert_called_once_with(self.date)
        rebuild.assert_not_called()

    def test_cached_rebuilds_stale_analysis(self):
        with (
            patch.object(refresh, "read"),
            patch.object(
                refresh,
                "load_enhanced",
                side_effect=[
                    ValueError("Stale analysis"),
                    ({}, {}),
                ],
            ) as load,
            patch.object(
                refresh, "_refresh_enhanced"
            ) as rebuild,
        ):
            refresh._refresh_mode(
                "cached", self.date
            )

        rebuild.assert_called_once_with(self.date)
        self.assertEqual(load.call_count, 2)

    def test_missing_manifest_rebuilt(self):
        with (
            patch.object(refresh, "read"),
            patch.object(
                refresh,
                "load_enhanced",
                side_effect=[
                    FileNotFoundError(),
                    ({}, {}),
                ],
            ),
            patch.object(
                refresh, "_refresh_enhanced"
            ) as rebuild,
        ):
            refresh._refresh_mode(
                "cached", self.date
            )

        rebuild.assert_called_once_with(self.date)

    def test_invalid_rebuild_propagates(self):
        with (
            patch.object(refresh, "read"),
            patch.object(
                refresh,
                "load_enhanced",
                side_effect=ValueError("Invalid"),
            ),
            patch.object(
                refresh, "_refresh_enhanced"
            ),
        ):
            with self.assertRaises(ValueError):
                refresh._refresh_mode(
                    "cached", self.date
                )

    def test_cached_never_escalates_to_full(self):
        with (
            patch.object(refresh, "read"),
            patch.object(
                refresh,
                "load_enhanced",
                side_effect=[
                    ValueError("Stale"),
                    ({}, {}),
                ],
            ),
            patch.object(
                refresh, "_refresh_enhanced"
            ),
            patch.object(
                refresh, "_refresh_data"
            ) as full,
        ):
            refresh._refresh_mode(
                "cached", self.date
            )

        full.assert_not_called()

    def test_quick_skips_enhanced_when_usage_stale(self):
        with (
            patch(
                "analysis.championship.games_limits.load_games_usage",
                return_value={"stale": True},
            ),
            patch.object(refresh, "read"),
            patch.object(refresh, "load_enhanced") as load,
            patch.object(refresh, "_refresh_enhanced") as rebuild,
            patch.object(refresh, "_refresh_data") as full,
        ):
            refresh._refresh_mode("quick", self.date)

        load.assert_not_called()
        rebuild.assert_not_called()
        full.assert_not_called()

    def test_daily_only_validation_accepts_snapshot(self):
        with (
            patch.object(refresh, "validate_json_files") as validate,
            patch.object(
                refresh,
                "load_daily_snapshot",
                return_value={"date": self.date},
            ) as daily,
            patch.object(refresh, "load_enhanced") as enhanced,
        ):
            refresh.validate_refresh_outputs(
                self.date, daily_only=True
            )

        validate.assert_called_once_with()
        daily.assert_called_once_with(self.date)
        enhanced.assert_not_called()

    def test_daily_only_validation_rejects_missing_snapshot(self):
        with (
            patch.object(refresh, "validate_json_files"),
            patch.object(
                refresh,
                "load_daily_snapshot",
                return_value=None,
            ),
            patch.object(refresh, "load_enhanced") as enhanced,
        ):
            with self.assertRaises(RuntimeError):
                refresh.validate_refresh_outputs(
                    self.date, daily_only=True
                )

        enhanced.assert_not_called()

    def test_full_refresh_preserved(self):
        with patch.object(
            refresh, "_refresh_data"
        ) as full:
            refresh._refresh_mode(
                "full", self.date
            )

        full.assert_called_once_with(
            target_date=self.date
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
