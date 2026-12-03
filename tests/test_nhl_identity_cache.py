"""Offline NHL identity cache tests."""

import json
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

import collectors.nhl.nhl_identity_cache as cache


class NHLIdentityCacheTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        self.root = Path(temp.name)

        for name, value in (
            ("DB_PATH", self.root / "identity.sqlite3"),
            ("DATA", self.root),
        ):
            patcher = patch.object(cache, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def remember(self):
        return cache.remember(
            "player-A", "Connor McDavid",
            8478402, "test",
        )

    def test_missing_cache(self):
        self.assertIsNone(
            cache.lookup("player-A", "Connor McDavid")
        )

        self.assertFalse(cache.DB_PATH.exists())

    def test_identity_saved(self):
        self.assertTrue(self.remember())

        self.assertEqual(
            cache.lookup("player-A", "Connor McDavid"),
            8478402,
        )

    def test_duplicate_is_idempotent(self):
        self.remember()

        self.assertFalse(self.remember())
        self.assertEqual(cache.summary()["identities"], 1)

    def test_name_normalization(self):
        cache.remember(
            "player-B", "Leevi Meriläinen",
            12345, "test",
        )

        self.assertEqual(
            cache.lookup("player-B", "Leevi Merilainen"),
            12345,
        )

    def test_name_mismatch_rejected(self):
        self.remember()

        with self.assertRaises(ValueError):
            cache.lookup("player-A", "Different Player")

    def test_conflicting_id_rejected(self):
        self.remember()

        with self.assertRaises(ValueError):
            cache.remember(
                "player-A", "Connor McDavid",
                99999, "test",
            )

    def test_duplicate_nhl_id_rejected(self):
        self.remember()

        with self.assertRaises(ValueError):
            cache.remember(
                "player-B", "Different Player",
                8478402, "test",
            )

    def test_invalid_id_rejected(self):
        for value in (None, 0, -1, True, "123"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    cache.remember(
                        "player-A", "Player",
                        value, "test",
                    )

    def test_seed_existing(self):
        payload = {
            "players": {
                "player-A": {
                    "name": "Connor McDavid",
                    "nhl_player_id": 8478402,
                },
            },
        }

        path = self.root / "player_intelligence.json"
        path.write_text(json.dumps(payload))

        first = cache.seed_existing()
        second = cache.seed_existing()

        self.assertEqual(first["inserted"], 1)
        self.assertEqual(second["inserted"], 0)
        self.assertEqual(second["already_cached"], 1)

    def test_seed_conflict_reported(self):
        self.remember()

        path = self.root / "historical_intelligence.json"

        path.write_text(json.dumps({
            "players": {
                "player-A": {
                    "name": "Connor McDavid",
                    "nhl_player_id": 99999,
                },
            },
        }))

        result = cache.seed_existing()

        self.assertEqual(result["rejected"], 1)
        self.assertEqual(len(result["conflicts"]), 1)

        self.assertEqual(
            cache.lookup("player-A", "Connor McDavid"),
            8478402,
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
