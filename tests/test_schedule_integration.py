"""Offline shared NHL schedule integration tests."""

import tempfile
import unittest

from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import analysis.skaters.lineup_optimizer as lineup
import collectors.nhl.player_intelligence as intelligence
import collectors.nhl.nhl_schedule_cache as cache


class ScheduleIntegrationTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        patcher = patch.object(
            cache,
            "DB_PATH",
            Path(temp.name) / "schedule.sqlite3",
        )

        patcher.start()
        self.addCleanup(patcher.stop)

        self.date = datetime.now(
            cache.EASTERN
        ).date()

        self.date_string = self.date.isoformat()

        self.payload = {
            "currentDate": self.date_string,
            "games": [
                {
                    "id": 2026020442,
                    "gameDate": self.date_string,
                    "homeTeam": {"abbrev": "DAL"},
                    "awayTeam": {"abbrev": "FLA"},
                    "startTimeUTC": (
                        datetime.now(timezone.utc)
                        + timedelta(hours=2)
                    ).isoformat(),
                    "gameState": "FUT",
                    "gameScheduleState": "OK",
                }
            ],
        }

    def test_player_collector_reuses_cache(self):
        cache.store(self.date_string, self.payload)

        with patch.object(
            intelligence,
            "get_json",
            side_effect=RuntimeError("Network prohibited"),
        ) as fetch:
            result = intelligence.fetch_upcoming_schedule(
                self.date,
                days=1,
            )

        fetch.assert_not_called()

        self.assertEqual(result["failed_dates"], [])
        self.assertEqual(
            len(result["dates"][self.date_string]),
            1,
        )

    def test_lineup_collector_reuses_cache(self):
        cache.store(self.date_string, self.payload)

        with patch.object(
            lineup.requests,
            "get",
            side_effect=RuntimeError("Network prohibited"),
        ) as fetch:
            result = lineup.fetch_schedule(
                self.date_string
            )

        fetch.assert_not_called()

        self.assertIn("DAL", result)
        self.assertIn("FLA", result)

    def test_collectors_share_one_response(self):
        with patch.object(
            intelligence,
            "get_json",
            return_value=self.payload,
        ) as first_fetch:

            result = intelligence.fetch_upcoming_schedule(
                self.date,
                days=1,
            )

        first_fetch.assert_called_once()
        self.assertEqual(result["failed_dates"], [])

        with patch.object(
            lineup.requests,
            "get",
            side_effect=RuntimeError("Network prohibited"),
        ) as second_fetch:

            result = lineup.fetch_schedule(
                self.date_string
            )

        second_fetch.assert_not_called()
        self.assertIn("DAL", result)

    def test_game_lock_recalculated(self):
        self.payload["games"][0]["startTimeUTC"] = (
            datetime.now(timezone.utc)
            - timedelta(minutes=10)
        ).isoformat()

        cache.store(self.date_string, self.payload)

        result = lineup.fetch_schedule(
            self.date_string
        )

        self.assertTrue(result["DAL"]["locked"])
        self.assertTrue(result["FLA"]["locked"])

    def test_empty_day_shared(self):
        self.payload["games"] = []

        cache.store(self.date_string, self.payload)

        with patch.object(
            lineup.requests,
            "get",
            side_effect=RuntimeError("Network prohibited"),
        ) as fetch:

            result = lineup.fetch_schedule(
                self.date_string
            )

        fetch.assert_not_called()
        self.assertEqual(result, {})

    def test_invalid_response_not_reused(self):
        with patch.object(
            intelligence,
            "get_json",
            return_value={"games": []},
        ):
            result = intelligence.fetch_upcoming_schedule(
                self.date,
                days=1,
            )

        self.assertEqual(
            result["failed_dates"],
            [self.date_string],
        )

        self.assertIsNone(
            cache.lookup(self.date_string)
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
