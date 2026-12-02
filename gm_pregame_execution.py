"""Protected execution of schedule-aware pre-game refreshes."""

import os
import sys

from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

import gm_runner
import goalie_refresh_history as history

from api_emergency_guard import ensure_available
from refresh_recovery_guard import ensure_clear


EASTERN = ZoneInfo("America/Toronto")

OUTCOMES = {
    0: "SUCCESS",
    1: "FAILED",
    2: "PARTIAL",
    3: "COOLDOWN",
}


def authoritative_candidate(row):
    if row.get("authoritative_game_time") is not True:
        return False

    if row.get("nhl_game_id") is None:
        return False

    try:
        identity = history.verification_identity(row)

    except (TypeError, ValueError, KeyError):
        return False

    return identity.startswith("nhl:")


def run_protected_refresh(target_date):
    with patch.dict(os.environ, {
        "FANTASY_GM_API_PROTECTION": "1",
        "FANTASY_GM_SUBPROCESS_TIMEOUT": "300",
    }):
        with patch.object(sys, "argv", [
            "gm_runner.py",
            "--mode",
            "quick",
            "--date",
            target_date,
        ]):
            return gm_runner.main()


def execute():
    from gm_pregame import inspect

    now = datetime.now(EASTERN)

    inspection = inspect(now)

    result = {
        "date": inspection["date"],
        "evaluated_at": now.isoformat(),
        "decision": inspection["decision"],
        "reason": inspection["reason"],
        "attempt_id": None,
        "candidates": [],
        "refresh_invoked": False,
        "exit_code": 0,
        "automatic_transactions": False,
    }

    if inspection["decision"] == "BLOCK":
        result["exit_code"] = 2
        return result

    if inspection["decision"] != "REFRESH":
        return result

    candidates = [
        row
        for row in inspection["candidates"]
        if authoritative_candidate(row)
    ]

    if not candidates:
        result.update(
            decision="BLOCK",
            reason="AUTHORITATIVE_GAME_EVIDENCE_REQUIRED",
            exit_code=2,
        )
        return result

    ensure_clear()
    ensure_available()

    reservation = history.reserve(
        inspection["date"],
        candidates,
        now=datetime.now(EASTERN),
    )

    if not reservation["allowed"]:
        result.update(
            decision="SKIP",
            reason=reservation["reason"],
        )
        return result

    attempt_id = reservation["attempt_id"]

    result.update(
        attempt_id=attempt_id,
        candidates=reservation["candidates"],
    )

    try:
        result["refresh_invoked"] = True

        code = run_protected_refresh(
            inspection["date"]
        )

        if code not in OUTCOMES:
            raise RuntimeError(
                "Unexpected GM runner exit code."
            )

    except BaseException:
        history.finish(attempt_id, "FAILED")
        raise

    outcome = OUTCOMES[code]

    history.finish(attempt_id, outcome)

    result.update(
        decision=outcome,
        reason="PROTECTED_REFRESH_" + outcome,
        exit_code=code,
    )

    return result