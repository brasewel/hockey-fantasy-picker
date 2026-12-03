"""Persistent refresh cooldown protection."""

import math
import sqlite3
import time

from pathlib import Path
from contextlib import closing


ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "runtime" / "refresh_cooldown.sqlite3"

INTERVALS = {
    "quick": 300,
    "full": 3600,
    "cached": 0,
}


class RefreshCooldown(RuntimeError):
    pass


def validate_mode(mode):
    if mode not in INTERVALS:
        raise ValueError("Unknown refresh mode.")


def timestamp(now=None):
    value = time.time() if now is None else float(now)

    if not math.isfinite(value) or value < 0:
        raise ValueError("Invalid refresh timestamp.")

    return value


def initialize(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS refresh_attempts (
            mode TEXT PRIMARY KEY,
            attempted_at REAL NOT NULL
        )
    """)


def reserve_refresh(mode, now=None):
    """Atomically reserve a network refresh attempt."""

    validate_mode(mode)

    if mode == "cached":
        return

    now = timestamp(now)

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

            rows = dict(db.execute("""
                SELECT mode, attempted_at
                FROM refresh_attempts
            """).fetchall())

            last_network = max(
                rows.values(),
                default=None,
            )

            remaining = 0

            if last_network is not None:
                remaining = max(
                    remaining,
                    INTERVALS["quick"]
                    - (now - last_network),
                )

            if mode in rows:
                remaining = max(
                    remaining,
                    INTERVALS[mode]
                    - (now - rows[mode]),
                )

            if remaining > 0:
                raise RefreshCooldown(
                    f"{mode} refresh cooldown active. "
                    f"Try again in "
                    f"{math.ceil(remaining)} seconds."
                )

            db.execute("""
                INSERT INTO refresh_attempts (
                    mode, attempted_at
                )
                VALUES (?, ?)
                ON CONFLICT(mode)
                DO UPDATE SET
                    attempted_at = excluded.attempted_at
            """, (mode, now))
