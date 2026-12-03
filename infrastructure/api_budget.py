"""Persistent API request budgets and provider cooldowns."""

import json
import math
import os
import sqlite3

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "runtime" / "api_budget.sqlite3"

EASTERN = ZoneInfo("America/Toronto")

DEFAULT_LIMITS = {
    "yahoo": 150,
    "yahoo_auth": 10,
    "nhl": 250,
    "goalie": 12,
}

DEFAULT_COOLDOWN_SECONDS = 900


class BudgetExceeded(RuntimeError):
    pass


class ProviderCooldown(RuntimeError):
    pass


def utc_now():
    return datetime.now(timezone.utc)


def validate_provider(provider):
    if provider not in DEFAULT_LIMITS:
        raise ValueError("Unknown API provider.")


def provider_limit(provider):
    validate_provider(provider)

    key = f"FANTASY_GM_BUDGET_{provider.upper()}"

    value = int(
        os.environ.get(
            key,
            DEFAULT_LIMITS[provider],
        )
    )

    if value < 0:
        raise ValueError("Invalid API request budget.")

    return value


def normalize_now(now=None):
    now = now or utc_now()

    if now.tzinfo is None:
        raise ValueError("Timezone required.")

    return now.astimezone(timezone.utc)


@contextmanager
def connection():
    DB_PATH.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    db = sqlite3.connect(
        DB_PATH,
        timeout=10,
    )

    try:
        with db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS reservations (
                    local_date TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    calls INTEGER NOT NULL,
                    PRIMARY KEY (local_date, provider)
                )
            """)

            db.execute("""
                CREATE TABLE IF NOT EXISTS cooldowns (
                    provider TEXT PRIMARY KEY,
                    until_utc TEXT NOT NULL
                )
            """)

            yield db

    finally:
        db.close()


def reserve(provider, now=None):
    """Atomically reserve one logical provider call."""

    validate_provider(provider)

    now = normalize_now(now)
    limit = provider_limit(provider)

    local_date = now.astimezone(
        EASTERN
    ).date().isoformat()

    with connection() as db:
        db.execute("BEGIN IMMEDIATE")

        cooldown = db.execute("""
            SELECT until_utc
            FROM cooldowns
            WHERE provider = ?
        """, (provider,)).fetchone()

        if cooldown:
            until = datetime.fromisoformat(
                cooldown[0]
            )

            if until > now:
                raise ProviderCooldown(
                    f"{provider} cooldown active "
                    f"until {until.isoformat()}"
                )

        row = db.execute("""
            SELECT calls
            FROM reservations
            WHERE local_date = ?
            AND provider = ?
        """, (
            local_date,
            provider,
        )).fetchone()

        used = row[0] if row else 0

        if used >= limit:
            raise BudgetExceeded(
                f"{provider} daily logical-call "
                f"budget exhausted: {used}/{limit}"
            )

        db.execute("""
            INSERT INTO reservations (
                local_date, provider, calls
            )
            VALUES (?, ?, 1)
            ON CONFLICT(local_date, provider)
            DO UPDATE SET calls = calls + 1
        """, (
            local_date,
            provider,
        ))

        return {
            "provider": provider,
            "date": local_date,
            "reserved": used + 1,
            "limit": limit,
            "remaining": limit - used - 1,
        }


def retry_after_seconds(value, now=None):
    """Parse Retry-After seconds or HTTP date."""

    now = normalize_now(now)

    if value is None:
        return DEFAULT_COOLDOWN_SECONDS

    try:
        seconds = float(value)

        if math.isfinite(seconds) and seconds >= 0:
            return max(
                DEFAULT_COOLDOWN_SECONDS,
                math.ceil(seconds),
            )

    except (TypeError, ValueError, OverflowError):
        pass

    try:
        until = parsedate_to_datetime(str(value))

        if until.tzinfo is None:
            until = until.replace(
                tzinfo=timezone.utc
            )

        seconds = math.ceil(
            (until - now).total_seconds()
        )

        return max(
            DEFAULT_COOLDOWN_SECONDS,
            seconds,
        )

    except (
        TypeError,
        ValueError,
        OverflowError,
    ):
        return DEFAULT_COOLDOWN_SECONDS


def impose_cooldown(
    provider,
    retry_after=None,
    now=None,
):
    validate_provider(provider)

    now = normalize_now(now)

    seconds = retry_after_seconds(
        retry_after,
        now,
    )

    until = now + timedelta(
        seconds=seconds
    )

    with connection() as db:
        db.execute("BEGIN IMMEDIATE")

        existing = db.execute("""
            SELECT until_utc
            FROM cooldowns
            WHERE provider = ?
        """, (provider,)).fetchone()

        if existing:
            previous = datetime.fromisoformat(
                existing[0]
            )

            until = max(until, previous)

        db.execute("""
            INSERT INTO cooldowns (
                provider, until_utc
            )
            VALUES (?, ?)
            ON CONFLICT(provider)
            DO UPDATE SET
                until_utc = excluded.until_utc
        """, (
            provider,
            until.isoformat(),
        ))

    return until.isoformat()


def observe_response(provider, response):
    """Record a cooldown for an observed HTTP 429."""

    validate_provider(provider)

    if getattr(response, "status_code", None) != 429:
        return None

    headers = getattr(response, "headers", {}) or {}

    return impose_cooldown(
        provider,
        headers.get("Retry-After"),
    )


def summary(now=None):
    now = normalize_now(now)

    local_date = now.astimezone(
        EASTERN
    ).date().isoformat()

    reservations = {}
    cooldowns = {}

    if DB_PATH.exists():
        with connection() as db:
            reservations = dict(db.execute("""
                SELECT provider, calls
                FROM reservations
                WHERE local_date = ?
            """, (local_date,)).fetchall())

            cooldowns = dict(db.execute("""
                SELECT provider, until_utc
                FROM cooldowns
            """).fetchall())

    rows = []

    for provider in DEFAULT_LIMITS:
        limit = provider_limit(provider)
        used = reservations.get(provider, 0)

        until = cooldowns.get(provider)

        active = bool(
            until
            and datetime.fromisoformat(until) > now
        )

        rows.append({
            "provider": provider,
            "limit": limit,
            "reserved": used,
            "remaining": max(0, limit - used),
            "cooldown_active": active,
            "cooldown_until": until if active else None,
        })

    return {
        "date": local_date,
        "initialized": DB_PATH.exists(),
        "providers": rows,
    }


if __name__ == "__main__":
    print("=" * 65)
    print("FANTASY HOCKEY GM - API REQUEST BUDGETS")
    print("=" * 65)

    print(json.dumps(summary(), indent=2))

    print("\nNo requests reserved.")
    print("No external API requests performed.")
    print("No Yahoo transactions performed.")
