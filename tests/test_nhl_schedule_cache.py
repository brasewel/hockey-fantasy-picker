"""Offline NHL schedule cache regression tests."""

import tempfile
import unittest

from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import collectors.nhl.nhl_schedule_cache as cache


DATE = "2026-12-01"

NOW = datetime.fromisoformat(
    "2026-12-01T12:00:00-05:00"
)


class NHLScheduleCacheTests(unittest.TestCase):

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

    def payload(self, schedule_date=DATE):
        return {
            "gameWeek": [
                {
                    "date": schedule_date,
                    "games": [
                        {
                            "id": 2026020442,
                            "homeTeam": {"abbrev": "DAL"},
                            "awayTeam": {"abbrev": "FLA"},
                        }
                    ],
                }
            ]
        }

    def test_missing_cache(self):
        self.assertIsNone(cache.lookup(DATE, NOW))
        self.assertFalse(cache.DB_PATH.exists())

    def test_valid_response_cached(self):
        payload = self.payload()

        cache.store(DATE, payload, NOW)

        self.assertEqual(
            cache.lookup(DATE, NOW),
            payload,
        )

    def test_today_ttl(self):
        self.assertEqual(
            cache.ttl_seconds(DATE, NOW), 900
        )

    def test_tomorrow_ttl(self):
        self.assertEqual(
            cache.ttl_seconds("2026-12-02", NOW),
            7200,
        )

    def test_near_future_ttl(self):
        self.assertEqual(
            cache.ttl_seconds("2026-12-07", NOW),
            21600,
        )

    def test_distant_future_ttl(self):
        self.assertEqual(
            cache.ttl_seconds("2026-12-14", NOW),
            86400,
        )

    def test_expired_response_rejected(self):
        cache.store(DATE, self.payload(), NOW)

        later = NOW + timedelta(minutes=15)

        self.assertIsNone(
            cache.lookup(DATE, later)
        )

    def test_future_timestamp_rejected(self):
        cache.store(
            DATE,
            self.payload(),
            NOW + timedelta(hours=1),
        )

        self.assertIsNone(
            cache.lookup(DATE, NOW)
        )

    def test_wrong_schedule_date_rejected(self):
        with self.assertRaises(ValueError):
            cache.store(
                DATE,
                self.payload("2026-12-02"),
                NOW,
            )

    def test_empty_game_day_is_valid(self):
        payload = self.payload()
        payload["gameWeek"][0]["games"] = []

        cache.store(DATE, payload, NOW)

        self.assertEqual(
            cache.lookup(DATE, NOW),
            payload,
        )

    def test_duplicate_game_rejected(self):
        payload = self.payload()

        games = payload["gameWeek"][0]["games"]
        games.append(games[0].copy())

        with self.assertRaises(ValueError):
            cache.store(DATE, payload, NOW)

    def test_provider_error_not_cached(self):
        with self.assertRaises(ValueError):
            cache.store(
                DATE,
                {"error": "Unavailable"},
                NOW,
            )

        self.assertFalse(cache.DB_PATH.exists())

    def test_cache_hit_avoids_fetch(self):
        fetcher = Mock(return_value=self.payload())

        first = cache.get_schedule(
            DATE, fetcher, now=NOW
        )

        second = cache.get_schedule(
            DATE, fetcher, now=NOW
        )

        self.assertEqual(first, second)
        fetcher.assert_called_once_with(DATE)

    def test_expired_cache_refetches(self):
        fetcher = Mock(return_value=self.payload())

        cache.get_schedule(
            DATE, fetcher, now=NOW
        )

        cache.get_schedule(
            DATE,
            fetcher,
            now=NOW + timedelta(minutes=16),
        )

        self.assertEqual(fetcher.call_count, 2)

    def test_force_refresh(self):
        fetcher = Mock(return_value=self.payload())

        cache.get_schedule(
            DATE, fetcher, now=NOW
        )

        cache.get_schedule(
            DATE, fetcher, force=True, now=NOW
        )

        self.assertEqual(fetcher.call_count, 2)

    def test_fetch_failure_not_cached(self):
        fetcher = Mock(
            side_effect=RuntimeError("Unavailable")
        )

        with self.assertRaises(RuntimeError):
            cache.get_schedule(
                DATE, fetcher, now=NOW
            )

        self.assertIsNone(cache.lookup(DATE, NOW))

    def test_invalid_response_not_cached(self):
        fetcher = Mock(return_value={})

        with self.assertRaises(ValueError):
            cache.get_schedule(
                DATE, fetcher, now=NOW
            )

        self.assertIsNone(cache.lookup(DATE, NOW))


    def score_payload(self):
        games = self.payload()["gameWeek"][0]["games"]

        games[0]["startTimeUTC"] = (
            "2026-12-02T00:00:00Z"
        )

        return {
            "currentDate": DATE,
            "games": games,
        }

    def test_score_response_cached(self):
        payload = self.score_payload()

        cache.store(DATE, payload, NOW)

        self.assertEqual(
            cache.lookup(DATE, NOW), payload
        )

    def test_score_wrong_date_rejected(self):
        payload = self.score_payload()
        payload["currentDate"] = "2026-12-02"

        with self.assertRaises(ValueError):
            cache.store(DATE, payload, NOW)

    def test_score_missing_date_rejected(self):
        payload = self.score_payload()
        del payload["currentDate"]

        with self.assertRaises(ValueError):
            cache.store(DATE, payload, NOW)

    def test_score_empty_day_cached(self):
        payload = {
            "currentDate": DATE,
            "games": [],
        }

        cache.store(DATE, payload, NOW)

        self.assertEqual(
            cache.lookup(DATE, NOW), payload
        )

    def test_score_invalid_start_rejected(self):
        payload = self.score_payload()
        payload["games"][0]["startTimeUTC"] = "invalid"

        with self.assertRaises(ValueError):
            cache.store(DATE, payload, NOW)

    def test_score_game_date_mismatch_rejected(self):
        payload = self.score_payload()
        payload["games"][0]["gameDate"] = "2026-12-03"

        with self.assertRaises(ValueError):
            cache.store(DATE, payload, NOW)

    def test_score_cache_hit_avoids_fetch(self):
        fetcher = Mock(return_value=self.score_payload())

        cache.get_schedule(DATE, fetcher, now=NOW)
        cache.get_schedule(DATE, fetcher, now=NOW)

        fetcher.assert_called_once_with(DATE)

    def test_summary(self):
        cache.store(DATE, self.payload(), NOW)

        result = cache.summary(NOW)

        self.assertEqual(result["cached_dates"], 1)
        self.assertEqual(result["fresh_dates"], 1)
        self.assertEqual(result["expired_dates"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
