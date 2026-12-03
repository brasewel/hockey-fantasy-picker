"""Persistent schedule-aware goalie verification history."""

import sqlite3

from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[1]

DB_PATH = (
    ROOT / "runtime" / "goalie_refresh_history.sqlite3"
)

EASTERN = ZoneInfo("America/Toronto")

MAX_DAILY_ATTEMPTS = 4

VALID_WINDOWS = {"INITIAL", "FINAL"}


def initialize(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS attempts (
            attempt_id TEXT PRIMARY KEY,
            target_date TEXT NOT NULL,
            attempted_at TEXT NOT NULL,
            outcome TEXT NOT NULL
        )
    """)

    db.execute("""
        CREATE TABLE IF NOT EXISTS verifications (
            target_date TEXT NOT NULL,
            player_key TEXT NOT NULL,
            game_start TEXT NOT NULL,
            window TEXT NOT NULL,
            attempt_id TEXT NOT NULL,
            PRIMARY KEY (
                target_date,
                player_key,
                game_start,
                window
            )
        )
    """)



def verification_identity(row):
    game_id = row.get("nhl_game_id")

    if game_id is not None:
        if isinstance(game_id, bool):
            raise ValueError("Invalid NHL game identity.")

        value = str(game_id)

        if not value.isdigit() or int(value) <= 0:
            raise ValueError("Invalid NHL game identity.")

        return "nhl:" + str(int(value))

    start = datetime.fromisoformat(row["game_start"])

    if start.utcoffset() is None:
        raise ValueError("Game start timezone missing.")

    return start.astimezone(EASTERN).isoformat()


def validate_candidates(candidates):
    if not isinstance(candidates, list):
        raise ValueError("Invalid candidate collection.")

    unique = {}

    for row in candidates:
        if row.get("decision") != "REFRESH":
            raise ValueError("Ineligible refresh candidate.")

        player_key = row.get("player_key")
        game_start = row.get("game_start")
        window = row.get("window")

        if not isinstance(player_key, str) or not player_key:
            raise ValueError("Missing player identity.")

        if window not in VALID_WINDOWS:
            raise ValueError("Invalid verification window.")

        if not isinstance(game_start, str):
            raise ValueError("Missing game start.")

        start = datetime.fromisoformat(game_start)

        if start.utcoffset() is None:
            raise ValueError("Game start timezone missing.")

        start = start.astimezone(EASTERN)

        normalized = dict(row)
        normalized["game_start"] = start.isoformat()

        key = (
            player_key,
            verification_identity(normalized),
            window,
        )

        unique[key] = normalized

    return list(unique.values())


def reserve(target_date, candidates, now=None):
    target_date = date.fromisoformat(
        target_date
    ).isoformat()

    now = now or datetime.now(EASTERN)

    if now.utcoffset() is None:
        raise ValueError("Timezone-aware time required.")

    now = now.astimezone(EASTERN)

    if now.date().isoformat() != target_date:
        raise ValueError("Reservation date mismatch.")

    candidates = validate_candidates(candidates)

    for row in candidates:
        start = datetime.fromisoformat(
            row["game_start"]
        )

        if start.date().isoformat() != target_date:
            raise ValueError("Game date mismatch.")

        minutes = (start - now).total_seconds() / 60

        valid = (
            0 < minutes <= 30
            if row["window"] == "FINAL"
            else 30 < minutes <= 90
        )

        if not valid:
            raise ValueError(
                "Candidate outside verification window."
            )

    result = {
        "allowed": False,
        "reason": "NO_CANDIDATES",
        "attempt_id": None,
        "candidates": [],
    }

    if not candidates:
        return result

    DB_PATH.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with closing(
        sqlite3.connect(DB_PATH, timeout=10)
    ) as db:

        with db:
            initialize(db)

            db.execute("BEGIN IMMEDIATE")

            used = db.execute("""
                SELECT COUNT(*)
                FROM attempts
                WHERE target_date = ?
            """, (target_date,)).fetchone()[0]

            if used >= MAX_DAILY_ATTEMPTS:
                result["reason"] = "DAILY_LIMIT_REACHED"
                return result

            eligible = []

            for row in candidates:
                identity = verification_identity(row)

                if identity.startswith("nhl:"):
                    existing = db.execute("""
                        SELECT 1
                        FROM verifications
                        WHERE player_key = ?
                          AND game_start = ?
                          AND window = ?
                    """, (
                        row["player_key"],
                        identity,
                        row["window"],
                    )).fetchone()

                else:
                    existing = db.execute("""
                        SELECT 1
                        FROM verifications
                        WHERE target_date = ?
                          AND player_key = ?
                          AND game_start = ?
                          AND window = ?
                    """, (
                        target_date,
                        row["player_key"],
                        identity,
                        row["window"],
                    )).fetchone()

                if existing is None:
                    eligible.append(row)

            if not eligible:
                result["reason"] = "ALREADY_ATTEMPTED"
                return result

            attempt_id = uuid4().hex

            db.execute("""
                INSERT INTO attempts (
                    attempt_id,
                    target_date,
                    attempted_at,
                    outcome
                )
                VALUES (?, ?, ?, ?)
            """, (
                attempt_id,
                target_date,
                now.isoformat(),
                "RESERVED",
            ))

            for row in eligible:
                db.execute("""
                    INSERT INTO verifications (
                        target_date,
                        player_key,
                        game_start,
                        window,
                        attempt_id
                    )
                    VALUES (?, ?, ?, ?, ?)
                """, (
                    target_date,
                    row["player_key"],
                    verification_identity(row),
                    row["window"],
                    attempt_id,
                ))

            result.update(
                allowed=True,
                reason="RESERVED",
                attempt_id=attempt_id,
                candidates=eligible,
            )

    return result



def already_attempted(target_date, row):
    identity = verification_identity(row)

    if not DB_PATH.exists():
        return False

    with closing(
        sqlite3.connect(DB_PATH, timeout=10)
    ) as db:

        if identity.startswith("nhl:"):
            existing = db.execute("""
                SELECT 1
                FROM verifications
                WHERE player_key = ?
                  AND game_start = ?
                  AND window = ?
            """, (
                row["player_key"],
                identity,
                row["window"],
            )).fetchone()

        else:
            existing = db.execute("""
                SELECT 1
                FROM verifications
                WHERE target_date = ?
                  AND player_key = ?
                  AND game_start = ?
                  AND window = ?
            """, (
                target_date,
                row["player_key"],
                identity,
                row["window"],
            )).fetchone()

    return existing is not None


def finish(attempt_id, outcome):
    if outcome not in {
        "SUCCESS",
        "PARTIAL",
        "FAILED",
        "COOLDOWN",
        "BLOCKED",
    }:
        raise ValueError("Invalid attempt outcome.")

    with closing(
        sqlite3.connect(DB_PATH, timeout=10)
    ) as db:

        with db:
            cursor = db.execute("""
                UPDATE attempts
                SET outcome = ?
                WHERE attempt_id = ?
                  AND outcome = 'RESERVED'
            """, (
                outcome,
                attempt_id,
            ))

            if cursor.rowcount != 1:
                raise RuntimeError(
                    "Attempt missing or already finalized."
                )


def summary(target_date=None):
    target_date = target_date or datetime.now(
        EASTERN
    ).date().isoformat()

    target_date = date.fromisoformat(
        target_date
    ).isoformat()

    result = {
        "date": target_date,
        "daily_limit": MAX_DAILY_ATTEMPTS,
        "attempts_used": 0,
        "attempts_remaining": MAX_DAILY_ATTEMPTS,
        "attempts": [],
        "verifications": [],
    }

    if not DB_PATH.exists():
        return result

    with closing(
        sqlite3.connect(DB_PATH, timeout=10)
    ) as db:

        db.row_factory = sqlite3.Row

        attempts = db.execute("""
            SELECT *
            FROM attempts
            WHERE target_date = ?
            ORDER BY attempted_at
        """, (target_date,)).fetchall()

        verifications = db.execute("""
            SELECT *
            FROM verifications
            WHERE target_date = ?
            ORDER BY game_start, player_key, window
        """, (target_date,)).fetchall()

    result["attempts"] = [
        dict(row) for row in attempts
    ]

    result["verifications"] = [
        dict(row) for row in verifications
    ]

    result["attempts_used"] = len(attempts)

    result["attempts_remaining"] = max(
        0,
        MAX_DAILY_ATTEMPTS - len(attempts),
    )

    return result


if __name__ == "__main__":
    import json

    print(json.dumps(summary(), indent=2))

    print("No external API requests performed.")
    print("No Yahoo transactions performed.")
