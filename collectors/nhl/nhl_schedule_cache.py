"""Persistent NHL schedule response cache."""

import json
import math
import sqlite3

from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[2]
DB_PATH = ROOT / "runtime" / "nhl_schedule.sqlite3"

EASTERN = ZoneInfo("America/Toronto")


def utc_now():
    return datetime.now(timezone.utc)


def normalize_date(value):
    return date.fromisoformat(str(value)).isoformat()


def ttl_seconds(schedule_date, now=None):
    now = now or utc_now()

    if now.tzinfo is None:
        raise ValueError("Timezone required.")

    today = now.astimezone(EASTERN).date()

    delta = (
        date.fromisoformat(normalize_date(schedule_date))
        - today
    ).days

    if delta < 0:
        return 86400

    if delta == 0:
        return 900

    if delta == 1:
        return 7200

    if delta <= 7:
        return 21600

    return 86400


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
                CREATE TABLE IF NOT EXISTS schedules (
                    schedule_date TEXT PRIMARY KEY,
                    fetched_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                )
            """)

            yield db

    finally:
        db.close()


def validate_payload(schedule_date, payload):
    schedule_date = normalize_date(schedule_date)

    if not isinstance(payload, dict):
        raise ValueError("Invalid schedule response.")

    if payload.get("error"):
        raise ValueError("Schedule provider error.")


    # NHL score endpoint response.
    if "games" in payload:
        games = payload["games"]

        if not isinstance(games, list):
            raise ValueError("Invalid score games.")

        response_date = payload.get("currentDate")

        if response_date != schedule_date:
            raise ValueError(
                "Score response date not verified."
            )

        for game in games:
            if not isinstance(game, dict):
                raise ValueError("Invalid score game.")

            game_date = game.get("gameDate")

            if game_date and game_date != schedule_date:
                raise ValueError(
                    "Score game date mismatch."
                )

            start = game.get("startTimeUTC")

            if not isinstance(start, str):
                raise ValueError("Missing game start time.")

            parsed = datetime.fromisoformat(
                start.replace("Z", "+00:00")
            )

            if parsed.tzinfo is None:
                raise ValueError(
                    "Game start timezone missing."
                )

        # Reuse the existing game identity validation.
        validate_payload(
            schedule_date,
            {
                "gameWeek": [
                    {
                        "date": schedule_date,
                        "games": games,
                    }
                ]
            },
        )

        return payload

    game_week = payload.get("gameWeek")

    if not isinstance(game_week, list):
        raise ValueError("Missing schedule gameWeek.")

    matches = [
        row for row in game_week
        if isinstance(row, dict)
        and row.get("date") == schedule_date
    ]

    if len(matches) != 1:
        raise ValueError(
            "Requested schedule date not verified."
        )

    games = matches[0].get("games")

    if not isinstance(games, list):
        raise ValueError("Invalid schedule games.")

    ids = set()

    for game in games:
        if not isinstance(game, dict):
            raise ValueError("Invalid game record.")

        game_id = game.get("id")

        if (
            isinstance(game_id, bool)
            or not isinstance(game_id, int)
            or game_id <= 0
            or game_id in ids
        ):
            raise ValueError("Invalid or duplicate game ID.")

        ids.add(game_id)

        for side in ("homeTeam", "awayTeam"):
            team = game.get(side)

            if (
                not isinstance(team, dict)
                or not team.get("abbrev")
            ):
                raise ValueError(
                    "Missing game team identity."
                )

    return payload


def store(schedule_date, payload, now=None):
    schedule_date = normalize_date(schedule_date)
    validate_payload(schedule_date, payload)

    now = now or utc_now()

    if now.tzinfo is None:
        raise ValueError("Timezone required.")

    serialized = json.dumps(
        payload,
        separators=(",", ":"),
        allow_nan=False,
    )

    with connection() as db:
        db.execute("""
            INSERT INTO schedules (
                schedule_date,
                fetched_at,
                payload
            )
            VALUES (?, ?, ?)
            ON CONFLICT(schedule_date)
            DO UPDATE SET
                fetched_at = excluded.fetched_at,
                payload = excluded.payload
        """, (
            schedule_date,
            now.astimezone(timezone.utc).isoformat(),
            serialized,
        ))


def lookup(schedule_date, now=None):
    schedule_date = normalize_date(schedule_date)

    now = now or utc_now()

    if now.tzinfo is None:
        raise ValueError("Timezone required.")

    if not DB_PATH.exists():
        return None

    with connection() as db:
        row = db.execute("""
            SELECT fetched_at, payload
            FROM schedules
            WHERE schedule_date = ?
        """, (schedule_date,)).fetchone()

    if row is None:
        return None

    try:
        fetched_at = datetime.fromisoformat(row[0])

        if fetched_at.tzinfo is None:
            return None

        age = (now - fetched_at).total_seconds()

        if not math.isfinite(age) or age < 0:
            return None

        if age >= ttl_seconds(schedule_date, now):
            return None

        payload = json.loads(row[1])

        return validate_payload(
            schedule_date,
            payload,
        )

    except (ValueError, TypeError, KeyError):
        return None


def get_schedule(
    schedule_date,
    fetcher,
    force=False,
    now=None,
):
    schedule_date = normalize_date(schedule_date)

    if not force:
        cached = lookup(schedule_date, now)

        if cached is not None:
            return cached

    payload = fetcher(schedule_date)

    validate_payload(schedule_date, payload)

    store(schedule_date, payload, now)

    return payload


def summary(now=None):
    now = now or utc_now()

    result = {
        "initialized": DB_PATH.exists(),
        "cached_dates": 0,
        "fresh_dates": 0,
        "expired_dates": 0,
        "dates": [],
    }

    if not DB_PATH.exists():
        return result

    with connection() as db:
        rows = db.execute("""
            SELECT schedule_date, fetched_at
            FROM schedules
            ORDER BY schedule_date
        """).fetchall()

    for schedule_date, fetched_at in rows:
        fresh = lookup(schedule_date, now) is not None

        result["cached_dates"] += 1

        if fresh:
            result["fresh_dates"] += 1
        else:
            result["expired_dates"] += 1

        result["dates"].append({
            "date": schedule_date,
            "fetched_at": fetched_at,
            "fresh": fresh,
            "ttl_seconds": ttl_seconds(
                schedule_date, now
            ),
        })

    return result


if __name__ == "__main__":
    print("=" * 65)
    print("NHL SCHEDULE CACHE")
    print("=" * 65)

    print(json.dumps(summary(), indent=2))

    print("\nNo external API requests performed.")
    print("No Yahoo transactions performed.")
