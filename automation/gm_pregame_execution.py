"""Protected schedule-aware pre-game refresh."""

import os

from unittest.mock import patch

import automation.gm_runner as gm_runner
import automation.goalie_refresh_history as history

from automation.gm_interruptions import graceful_interruptions
from automation.gm_pregame_authorization import (
    PreGameAuthorization,
    PreGameSkipped,
    PreGameBlocked,
)


def execute():
    from automation.gm_pregame import inspect

    inspection = inspect()

    result = {
        "date": inspection["date"],
        "evaluated_at": inspection["evaluated_at"],
        "decision": inspection["decision"],
        "reason": inspection["reason"],
        "attempt_id": None,
        "refresh_invoked": False,
        "automatic_transactions": False,
        "exit_code": 0,
    }

    if inspection["decision"] == "BLOCK":
        result["exit_code"] = 2
        return result

    if inspection["decision"] != "REFRESH":
        return result

    authorization = PreGameAuthorization(
        inspection["date"]
    )

    outcome = "FAILED"

    try:
        with patch.dict(os.environ, {
            "FANTASY_GM_API_PROTECTION": "1",
            "FANTASY_GM_SUBPROCESS_TIMEOUT": "300",
        }):
            with graceful_interruptions():
                code = gm_runner.run(
                    mode="quick",
                    target_date=inspection["date"],
                    preflight=authorization.preflight,
                    authorize=authorization.authorize,
                )

        outcomes = {
            0: "SUCCESS",
            1: "FAILED",
            2: "PARTIAL",
            3: "COOLDOWN",
        }

        if code not in outcomes:
            raise RuntimeError("Unexpected runner exit code.")

        outcome = outcomes[code]

        result.update(
            decision=outcome,
            reason="PROTECTED_REFRESH_" + outcome,
            exit_code=code,
        )

    except PreGameSkipped as exc:
        result.update(
            decision="SKIP",
            reason=str(exc),
            exit_code=0,
        )

    except PreGameBlocked as exc:
        outcome = "BLOCKED"

        result.update(
            decision="BLOCK",
            reason=str(exc),
            exit_code=2,
        )

    finally:
        attempt_id = authorization.attempt_id

        result["attempt_id"] = attempt_id
        result["refresh_invoked"] = attempt_id is not None

        if attempt_id is not None:
            history.finish(attempt_id, outcome)

    return result