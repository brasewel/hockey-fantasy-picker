"""Schedule-aware pre-game GM automation."""

import argparse
import json

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from goalie_refresh_policy import evaluate_snapshot
from goalie_refresh_history import summary, verification_identity
from refresh_recovery_guard import ensure_clear
from refresh_safety import refresh_lock


ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"

EASTERN = ZoneInfo("America/Toronto")


def load_snapshot(target_date):
    path = DATA / f"gm_daily_{target_date}.json"

    try:
        return json.loads(path.read_text())

    except FileNotFoundError:
        return None


def inspect(now=None):
    now = now or datetime.now(EASTERN)

    if now.utcoffset() is None:
        raise ValueError("Timezone-aware time required.")

    now = now.astimezone(EASTERN)
    target_date = now.date().isoformat()

    with refresh_lock():
        ensure_clear()

        snapshot = load_snapshot(target_date)

        policy = evaluate_snapshot(
            snapshot,
            now=now,
        )

        history = summary(target_date)

    result = {
        "date": target_date,
        "evaluated_at": now.isoformat(),
        "mode": "DRY_RUN",
        "decision": policy["decision"],
        "reason": policy["reason"],
        "goalies": policy["goalies"],
        "candidates": policy["candidates"],
        "attempts_used": history["attempts_used"],
        "attempts_remaining": history["attempts_remaining"],
        "network_execution_enabled": False,
        "automatic_transactions": False,
    }

    if result["decision"] != "REFRESH":
        return result

    if history["attempts_remaining"] <= 0:
        result.update(
            decision="SKIP",
            reason="DAILY_LIMIT_REACHED",
            candidates=[],
        )
        return result

    attempted = {
        (
            row["player_key"],
            row["game_start"],
            row["window"],
        )
        for row in history["verifications"]
    }

    eligible = [
        row
        for row in result["candidates"]
        if (
            row["player_key"],
            verification_identity(row),
            row["window"],
        ) not in attempted
    ]

    result["candidates"] = eligible

    if not eligible:
        result.update(
            decision="SKIP",
            reason="ALREADY_ATTEMPTED",
        )

    return result


def print_report(result):
    print("=" * 70)
    print("FANTASY HOCKEY GM - PRE-GAME AUTOMATION")
    print("=" * 70)

    print("Date:", result["date"])
    print("Evaluated:", result["evaluated_at"])
    print("Mode:", result["mode"])
    print("Decision:", result["decision"])
    print("Reason:", result["reason"])

    print()
    print("GOALIE DECISIONS")

    for row in result["goalies"]:
        print(
            row["name"],
            "|", row["decision"],
            "|", row["reason"],
            "| Window:", row["window"],
            "| Minutes:", row["minutes_to_start"],
        )

    print()
    print("Eligible candidates:", len(result["candidates"]))
    print("Attempts used:", result["attempts_used"])
    print("Attempts remaining:", result["attempts_remaining"])

    print()
    print("Dry run only.")
    print("No external API requests performed.")
    print("No Yahoo transactions performed.")


def main():
    parser = argparse.ArgumentParser(
        description="Schedule-aware pre-game GM automation"
    )

    parser.add_argument(
        "--now",
        default=None,
        help="Optional ISO timestamp for offline simulation.",
    )

    parser.add_argument(
        "--execute",
        action="store_true",
        help="Execute an eligible protected refresh.",
    )

    args = parser.parse_args()

    if args.execute and args.now:
        parser.error(
            "--execute cannot be combined with --now."
        )

    if args.execute:
        from gm_pregame_execution import execute

        try:
            result = execute()
            print(json.dumps(result, indent=2))
            return result["exit_code"]

        except Exception as exc:
            print(
                "Pre-game execution failed:",
                type(exc).__name__,
            )
            return 1

    try:
        now = (
            datetime.fromisoformat(args.now)
            if args.now
            else None
        )

        result = inspect(now)

        print_report(result)

        return 2 if result["decision"] == "BLOCK" else 0

    except Exception as exc:
        print("Pre-game inspection failed:", type(exc).__name__)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())