"""Persistent NHL player identity cache."""

import argparse
import json
import sqlite3
import unicodedata

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
DB_PATH = ROOT / "runtime" / "nhl_identity.sqlite3"


def normalize_name(name):
    value = unicodedata.normalize(
        "NFKD", str(name or "")
    )

    return "".join(
        char.casefold()
        for char in value
        if char.isalnum()
    )


@contextmanager
def connection():
    DB_PATH.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    db = sqlite3.connect(DB_PATH, timeout=10)

    try:
        with db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS identities (
                    player_key TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    normalized_name TEXT NOT NULL,
                    nhl_player_id INTEGER NOT NULL,
                    source TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)

            yield db

    finally:
        db.close()


def remember(player_key, name, nhl_id, source):
    normalized = normalize_name(name)

    if (
        not isinstance(player_key, str)
        or not player_key
        or not normalized
        or isinstance(nhl_id, bool)
        or not isinstance(nhl_id, int)
        or nhl_id <= 0
    ):
        raise ValueError("Invalid NHL player identity.")

    with connection() as db:
        db.execute("BEGIN IMMEDIATE")

        existing = db.execute("""
            SELECT normalized_name, nhl_player_id
            FROM identities
            WHERE player_key = ?
        """, (player_key,)).fetchone()

        if existing:
            if existing != (normalized, nhl_id):
                raise ValueError(
                    "Conflicting cached player identity."
                )

            return False

        other = db.execute("""
            SELECT player_key
            FROM identities
            WHERE nhl_player_id = ?
            AND player_key != ?
        """, (nhl_id, player_key)).fetchone()

        if other:
            raise ValueError(
                "NHL ID associated with another Yahoo key."
            )

        db.execute("""
            INSERT INTO identities VALUES (?, ?, ?, ?, ?, ?)
        """, (
            player_key,
            name,
            normalized,
            nhl_id,
            source,
            datetime.now(timezone.utc).isoformat(),
        ))

        return True


def lookup(player_key, name):
    if not player_key or not DB_PATH.exists():
        return None

    with connection() as db:
        row = db.execute("""
            SELECT normalized_name, nhl_player_id
            FROM identities
            WHERE player_key = ?
        """, (player_key,)).fetchone()

    if row is None:
        return None

    if row[0] != normalize_name(name):
        raise ValueError(
            "Cached player name does not match."
        )

    return row[1]


def seed_existing():
    result = {
        "records_examined": 0,
        "inserted": 0,
        "already_cached": 0,
        "rejected": 0,
        "conflicts": [],
    }

    for filename in (
        "player_intelligence.json",
        "historical_intelligence.json",
    ):
        path = DATA / filename

        if not path.exists():
            continue

        payload = json.loads(path.read_text())

        for key, row in payload["players"].items():
            result["records_examined"] += 1

            try:
                inserted = remember(
                    key,
                    row["name"],
                    row["nhl_player_id"],
                    filename,
                )

                if inserted:
                    result["inserted"] += 1
                else:
                    result["already_cached"] += 1

            except (KeyError, TypeError, ValueError) as exc:
                result["rejected"] += 1

                result["conflicts"].append({
                    "player_key": key,
                    "reason": str(exc),
                })

    return result


def summary():
    if not DB_PATH.exists():
        return {
            "initialized": False,
            "identities": 0,
        }

    with connection() as db:
        count = db.execute("""
            SELECT COUNT(*) FROM identities
        """).fetchone()[0]

    return {
        "initialized": True,
        "identities": count,
    }


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--seed",
        action="store_true",
        help="Import identities from existing local data.",
    )

    args = parser.parse_args()

    print("=" * 65)
    print("NHL PLAYER IDENTITY CACHE")
    print("=" * 65)

    if args.seed:
        print(json.dumps(
            seed_existing(), indent=2
        ))

    print("\nCACHE SUMMARY")
    print(json.dumps(summary(), indent=2))

    print("\nNo external API requests performed.")
    print("No Yahoo transactions performed.")


if __name__ == "__main__":
    main()
