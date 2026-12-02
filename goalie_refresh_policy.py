"""Offline schedule-aware goalie refresh decisions."""

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo


EASTERN = ZoneInfo("America/Toronto")

INITIAL_WINDOW_MINUTES = 90
FINAL_WINDOW_MINUTES = 30
CONFIRMATION_MAX_AGE_MINUTES = 120
MAX_SNAPSHOT_AGE_HOURS = 18


def normalize_now(now=None):
    now = now or datetime.now(EASTERN)

    if now.tzinfo is None:
        raise ValueError("Timezone-aware time required.")

    return now.astimezone(EASTERN)


def parse_timestamp(value):
    if not isinstance(value, str):
        raise ValueError("Missing timestamp.")

    result = datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )

    if result.tzinfo is None:
        raise ValueError("Timestamp timezone missing.")

    return result


def elapsed_minutes(now, previous):
    return (
        now.astimezone(timezone.utc)
        - previous.astimezone(timezone.utc)
    ).total_seconds() / 60


def parse_game_start(target_date, value):
    day = date.fromisoformat(target_date)

    clock = datetime.strptime(
        value.strip().upper(),
        "%I:%M %p",
    ).time()

    return datetime.combine(
        day,
        clock,
        tzinfo=EASTERN,
    )


def fresh_confirmation(goalie, now):
    if goalie.get("starter_status") != (
        "CONFIRMED STARTER"
    ):
        return False

    if goalie.get("externally_confirmed") is not True:
        return False

    if goalie.get("stale") is not False:
        return False

    try:
        generated = parse_timestamp(
            goalie.get("generated_at")
        )

        age = elapsed_minutes(now, generated)

    except (TypeError, ValueError):
        return False

    return (
        0 <= age <= CONFIRMATION_MAX_AGE_MINUTES
    )


def evaluate_goalie(goalie, target_date, now=None):
    now = normalize_now(now)

    result = {
        "player_key": goalie.get("player_key"),
        "name": goalie.get("name"),
        "team": goalie.get("team"),
        "decision": "SKIP",
        "reason": None,
        "window": None,
        "minutes_to_start": None,
        "game_start": None,
        "nhl_game_id": goalie.get("nhl_game_id"),
        "authoritative_game_time": False,
    }

    if (
        goalie.get("unavailable") is True
        or goalie.get("current") in {"IR", "IR-LT"}
    ):
        result["reason"] = "UNAVAILABLE"
        return result

    if goalie.get("unavailable") is not False:
        result.update(
            decision="BLOCK",
            reason="AVAILABILITY_UNKNOWN",
        )
        return result

    if goalie.get("has_game") is False:
        result["reason"] = "NO_GAME"
        return result

    if goalie.get("has_game") is not True:
        result.update(
            decision="BLOCK",
            reason="SCHEDULE_UNKNOWN",
        )
        return result

    if goalie.get("locked") is True:
        result["reason"] = "GAME_LOCKED"
        return result

    if goalie.get("locked") is not False:
        result.update(
            decision="BLOCK",
            reason="LOCK_STATUS_UNKNOWN",
        )
        return result

    try:
        if goalie.get("game_start_utc") is not None:
            start = parse_timestamp(
                goalie["game_start_utc"]
            ).astimezone(EASTERN)

            if start.date().isoformat() != target_date:
                raise ValueError("Game date mismatch.")

        else:
            start = parse_game_start(
                target_date,
                goalie.get("start_time"),
            )

    except (AttributeError, TypeError, ValueError):
        result.update(
            decision="BLOCK",
            reason="INVALID_GAME_TIME",
        )
        return result

    minutes = elapsed_minutes(start, now)

    result.update(
        game_start=start.isoformat(),
        authoritative_game_time=(
            goalie.get("game_start_utc") is not None
        ),
        minutes_to_start=round(minutes, 2),
    )

    # Recalculate locks instead of trusting an old
    # snapshot's unlocked status.
    if minutes <= 0:
        result["reason"] = "GAME_STARTED"
        return result

    if minutes > INITIAL_WINDOW_MINUTES:
        result.update(
            decision="WAIT",
            reason="OUTSIDE_REFRESH_WINDOW",
        )
        return result

    result["window"] = (
        "FINAL"
        if minutes <= FINAL_WINDOW_MINUTES
        else "INITIAL"
    )

    if fresh_confirmation(goalie, now):
        result["reason"] = "FRESH_CONFIRMATION"
        return result

    result.update(
        decision="REFRESH",
        reason="STARTER_VERIFICATION_REQUIRED",
    )

    return result


def evaluate_snapshot(snapshot, now=None):
    now = normalize_now(now)
    target_date = now.date().isoformat()

    result = {
        "date": target_date,
        "evaluated_at": now.isoformat(),
        "decision": "BLOCK",
        "reason": None,
        "goalies": [],
        "candidates": [],
        "external_requests": 0,
    }

    if not isinstance(snapshot, dict):
        result["reason"] = "MISSING_SNAPSHOT"
        return result

    if snapshot.get("date") != target_date:
        result["reason"] = "SNAPSHOT_DATE_MISMATCH"
        return result

    try:
        generated = parse_timestamp(
            snapshot.get("generated_at")
        )

        age = elapsed_minutes(now, generated)

    except (TypeError, ValueError):
        result["reason"] = "INVALID_SNAPSHOT_TIMESTAMP"
        return result

    if not 0 <= age <= MAX_SNAPSHOT_AGE_HOURS * 60:
        result["reason"] = "SNAPSHOT_STALE"
        return result

    goalies = snapshot.get("goalies")

    if not isinstance(goalies, list) or not goalies:
        result["reason"] = "MISSING_GOALIES"
        return result

    keys = set()

    for goalie in goalies:
        if not isinstance(goalie, dict):
            result["reason"] = "INVALID_GOALIE_RECORD"
            return result

        key = goalie.get("player_key")

        if not isinstance(key, str) or not key:
            result["reason"] = "MISSING_PLAYER_ID"
            return result

        if key in keys:
            result["reason"] = "DUPLICATE_GOALIE"
            return result

        keys.add(key)

    rows = [
        evaluate_goalie(
            goalie,
            target_date,
            now,
        )
        for goalie in goalies
    ]

    candidates = [
        row for row in rows
        if row["decision"] == "REFRESH"
    ]

    result["goalies"] = rows
    result["candidates"] = candidates

    if candidates:
        result.update(
            decision="REFRESH",
            reason="GOALIE_VERIFICATION_DUE",
        )

    elif any(
        row["decision"] == "BLOCK"
        for row in rows
    ):
        result.update(
            decision="BLOCK",
            reason="INCOMPLETE_GOALIE_EVIDENCE",
        )

    else:
        result.update(
            decision="SKIP",
            reason="NO_REFRESH_REQUIRED",
        )

    return result
