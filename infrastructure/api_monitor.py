"""Persistent, credential-safe API request monitoring."""

import argparse
import os
import sqlite3
import time

from infrastructure.api_protection import (
    before_request,
    after_response,
)


from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[1]

DB_PATH = ROOT / "runtime" / "api_usage.sqlite3"

EASTERN = ZoneInfo("America/Toronto")

PROVIDERS = {
    "yahoo",
    "yahoo_auth",
    "nhl",
    "goalie",
}

OUTCOMES = {
    "HTTP_RESPONSE",
    "TRANSPORT_ERROR",
    "UNKNOWN",
    "MCP_SUCCESS",
    "MCP_ERROR",
}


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
        db.row_factory = sqlite3.Row

        with db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS api_requests (
                    id INTEGER PRIMARY KEY,
                    timestamp TEXT NOT NULL,
                    local_date TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    operation TEXT NOT NULL,
                    method TEXT NOT NULL,
                    status_code INTEGER,
                    outcome TEXT NOT NULL,
                    duration_ms REAL NOT NULL,
                    refresh_id TEXT
                )
            """)

            db.execute("""
                CREATE INDEX IF NOT EXISTS
                    api_requests_date_provider
                ON api_requests (
                    local_date,
                    provider
                )
            """)

            yield db

    finally:
        db.close()


def record_request(
    provider,
    operation,
    method,
    status_code=None,
    outcome="UNKNOWN",
    duration_ms=0,
):
    if provider not in PROVIDERS:
        raise ValueError("Unknown API provider.")

    if outcome not in OUTCOMES:
        raise ValueError("Unknown request outcome.")

    if not operation or len(operation) > 80:
        raise ValueError("Invalid operation label.")

    if not all(
        char.isalnum() or char in "_-."
        for char in operation
    ):
        raise ValueError("Unsafe operation label.")

    if status_code is not None:
        if not 100 <= int(status_code) <= 599:
            raise ValueError("Invalid HTTP status.")

    if duration_ms < 0:
        raise ValueError("Invalid request duration.")

    now = datetime.now(EASTERN)

    with connection() as db:
        db.execute("""
            INSERT INTO api_requests (
                timestamp,
                local_date,
                provider,
                operation,
                method,
                status_code,
                outcome,
                duration_ms,
                refresh_id
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            now.isoformat(),
            now.date().isoformat(),
            provider,
            operation,
            method.upper(),
            status_code,
            outcome,
            round(duration_ms, 2),
            os.environ.get("FANTASY_GM_REFRESH_ID"),
        ))


def monitored_call(
    provider,
    operation,
    method,
    request_function,
    *args,
    **kwargs,
):
    """Monitor one logical HTTP invocation.

    Reserve capacity before provider access.
    Preserve original transport exceptions.
    Preserve observed HTTP status in telemetry.
    """

    before_request(provider)

    started = time.monotonic()
    status_code = None
    outcome = "UNKNOWN"

    try:
        response = request_function(
            *args,
            **kwargs,
        )

    except Exception as exc:
        response = getattr(exc, "response", None)

        if response is not None:
            status_code = getattr(
                response,
                "status_code",
                None,
            )

        outcome = (
            "HTTP_RESPONSE"
            if status_code is not None
            else "TRANSPORT_ERROR"
        )

        if response is not None:
            try:
                after_response(provider, response)

            except (
                OSError,
                sqlite3.Error,
                ValueError,
                OverflowError,
            ):
                import sys

                print(
                    "WARNING: Provider cooldown persistence failed.",
                    file=sys.stderr,
                )

        # Preserve the original provider exception.
        raise

    else:
        status_code = getattr(
            response,
            "status_code",
            None,
        )

        outcome = (
            "HTTP_RESPONSE"
            if status_code is not None
            else "UNKNOWN"
        )

        # If protection persistence fails here,
        # propagate the error without losing HTTP telemetry.
        after_response(provider, response)

        return response

    finally:
        try:
            record_request(
                provider,
                operation,
                method,
                status_code=status_code,
                outcome=outcome,
                duration_ms=(
                    time.monotonic() - started
                ) * 1000,
            )

        except (
            OSError,
            sqlite3.Error,
            ValueError,
        ):
            import sys

            print(
                "WARNING: API telemetry write failed.",
                file=sys.stderr,
            )



async def monitored_async_call(
    provider,
    operation,
    request_function,
    *args,
    **kwargs,
):
    """Record one logical asynchronous MCP operation."""

    before_request(provider)

    started = time.monotonic()
    outcome = "UNKNOWN"
    status_code = None

    try:
        response = await request_function(
            *args,
            **kwargs,
        )

        outcome = "MCP_SUCCESS"
        return response

    except Exception as exc:
        outcome = "MCP_ERROR"

        from scripts.api_error_inspection import (
            find_rate_limit_response,
        )

        rate_limit = find_rate_limit_response(exc)

        if rate_limit is not None:
            status_code = 429

            try:
                after_response(provider, rate_limit)

            except (OSError, sqlite3.Error, ValueError, OverflowError):
                import sys

                print(
                    "WARNING: Provider cooldown persistence failed.",
                    file=sys.stderr,
                )

        raise

    finally:
        try:
            record_request(
                provider,
                operation,
                "MCP",
                status_code=status_code,
                outcome=outcome,
                duration_ms=(
                    time.monotonic() - started
                ) * 1000,
            )

        except (OSError, sqlite3.Error, ValueError):
            import sys

            print(
                "WARNING: API telemetry write failed.",
                file=sys.stderr,
            )


def usage_summary(target_date=None):
    target_date = (
        target_date
        or datetime.now(EASTERN).date().isoformat()
    )

    target_date = date.fromisoformat(
        target_date
    ).isoformat()

    result = {
        "date": target_date,
        "monitoring_initialized": DB_PATH.exists(),
        "total_calls": 0,
        "successful_calls": 0,
        "failed_calls": 0,
        "rate_limited_calls": 0,
        "unknown_outcomes": 0,
        "providers": [],
    }

    if not DB_PATH.exists():
        return result

    with connection() as db:
        rows = db.execute("""
            SELECT
                provider,
                COUNT(*) AS calls,
                SUM(
                    CASE WHEN status_code
                        BETWEEN 200 AND 399
                        OR outcome = 'MCP_SUCCESS'
                    THEN 1 ELSE 0 END
                ) AS successful,
                SUM(
                    CASE WHEN status_code >= 400
                        OR outcome IN ('TRANSPORT_ERROR', 'MCP_ERROR')
                    THEN 1 ELSE 0 END
                ) AS failed,
                SUM(
                    CASE WHEN status_code = 429
                    THEN 1 ELSE 0 END
                ) AS rate_limited,
                SUM(
                    CASE WHEN outcome = 'UNKNOWN'
                    THEN 1 ELSE 0 END
                ) AS unknown_outcomes,
                AVG(duration_ms) AS average_duration_ms
            FROM api_requests
            WHERE local_date = ?
            GROUP BY provider
            ORDER BY calls DESC
        """, (target_date,)).fetchall()

    for row in rows:
        item = dict(row)

        item["average_duration_ms"] = round(
            item["average_duration_ms"], 2
        )

        result["providers"].append(item)

        result["total_calls"] += item["calls"]
        result["successful_calls"] += item["successful"]
        result["failed_calls"] += item["failed"]
        result["rate_limited_calls"] += item["rate_limited"]
        result["unknown_outcomes"] += item["unknown_outcomes"]

    return result


def recent_requests(limit=20):
    if not 1 <= limit <= 1000:
        raise ValueError("Invalid history limit.")

    if not DB_PATH.exists():
        return []

    with connection() as db:
        rows = db.execute("""
            SELECT *
            FROM api_requests
            ORDER BY id DESC
            LIMIT ?
        """, (limit,)).fetchall()

    return [dict(row) for row in rows]


def daily_history(days=7):
    if not 1 <= days <= 90:
        raise ValueError("Invalid history window.")

    if not DB_PATH.exists():
        return []

    start = (
        datetime.now(EASTERN).date()
        - timedelta(days=days - 1)
    ).isoformat()

    with connection() as db:
        rows = db.execute("""
            SELECT
                local_date,
                provider,
                COUNT(*) AS calls
            FROM api_requests
            WHERE local_date >= ?
            GROUP BY local_date, provider
            ORDER BY local_date, provider
        """, (start,)).fetchall()

    return [dict(row) for row in rows]


def main():
    parser = argparse.ArgumentParser(
        description="Read local API usage history."
    )

    parser.add_argument("--date", default=None)
    parser.add_argument("--recent", type=int, default=10)

    args = parser.parse_args()

    summary = usage_summary(args.date)

    print("=" * 70)
    print("FANTASY HOCKEY GM - API USAGE")
    print("=" * 70)

    print("Date:", summary["date"])
    print(
        "Monitoring initialized:",
        summary["monitoring_initialized"],
    )

    print("Logical API calls:", summary["total_calls"])
    print("Successful:", summary["successful_calls"])
    print("Failed:", summary["failed_calls"])
    print("Rate limited:", summary["rate_limited_calls"])
    print("Unknown:", summary["unknown_outcomes"])

    print("\nPROVIDER USAGE")

    for row in summary["providers"]:
        print(
            row["provider"],
            "| Calls:", row["calls"],
            "| Failed:", row["failed"],
            "| 429:", row["rate_limited"],
            "| Avg ms:", row["average_duration_ms"],
        )

    print("\nRECENT REQUESTS")

    for row in recent_requests(args.recent):
        print(
            row["timestamp"],
            "|", row["provider"],
            "|", row["operation"],
            "|", row["status_code"],
            "|", row["outcome"],
        )

    print("\nNo external API requests performed.")
    print("No Yahoo transactions performed.")


if __name__ == "__main__":
    main()
