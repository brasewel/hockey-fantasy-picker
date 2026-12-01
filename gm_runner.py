"""Headless Fantasy Hockey GM report runner."""

import argparse
import io
import json
import os
import sys
import tempfile

from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parent
REPORTS = ROOT / "runtime" / "reports"

EASTERN = ZoneInfo("America/Toronto")

EXIT_SUCCESS = 0
EXIT_FAILURE = 1
EXIT_PARTIAL = 2
EXIT_COOLDOWN = 3


def resolve_date(target_date=None):
    from datetime import date

    today = datetime.now(EASTERN).date()

    if target_date is None:
        return today.isoformat()

    return date.fromisoformat(target_date).isoformat()


def atomic_write(path, content):
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    temporary = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            delete=False,
        ) as handle:
            temporary = Path(handle.name)

            handle.write(content)
            handle.flush()

            os.fsync(handle.fileno())

        os.replace(temporary, path)

    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def refresh_daily(target_date):
    from refresh import refresh_mode

    return refresh_mode(
        "quick",
        target_date,
    )


def load_report(target_date):
    from gm_action_loader import load_action_center

    return load_action_center(target_date)


def render_report(result):
    from gm_action_center import print_report

    buffer = io.StringIO()

    with redirect_stdout(buffer):
        print_report(result)

    return buffer.getvalue()


def save_report(result, metadata):
    target_date = resolve_date(result["date"])

    directory = REPORTS / target_date

    run_id = datetime.now(EASTERN).strftime(
        "%Y%m%d-%H%M%S-%f"
    )

    text_path = directory / f"{run_id}.txt"
    json_path = directory / f"{run_id}.json"

    payload = {
        "run": metadata,
        "report": result,
    }

    text = (
        "FANTASY HOCKEY GM - HEADLESS REPORT\n"
        f"Run mode: {metadata['mode']}\n"
        f"Run status: {metadata['status']}\n"
        f"Generated: {metadata['generated_at']}\n"
        f"Daily quality: {metadata['daily_quality']}\n"
        "\n"
        + render_report(result)
    )

    serialized = json.dumps(
        payload,
        indent=2,
        default=str,
        allow_nan=False,
    )

    atomic_write(text_path, text)
    atomic_write(json_path, serialized)

    # Publish the latest pointer only after both
    # report files have been written successfully.
    atomic_write(
        directory / "latest.json",
        json.dumps({
            "text": text_path.name,
            "json": json_path.name,
            "status": metadata["status"],
        }, indent=2),
    )

    return {
        "text": str(text_path),
        "json": str(json_path),
    }


def run(mode="report", target_date=None):
    if mode not in ("report", "quick"):
        raise ValueError("Unsupported GM runner mode.")

    target_date = resolve_date(target_date)

    if mode == "quick":
        today = resolve_date()

        if target_date != today:
            raise ValueError(
                "Live quick refresh requires today's date."
            )

    started = datetime.now(EASTERN)

    daily_quality = "CACHED"
    status = "CACHED_REPORT"
    exit_code = EXIT_SUCCESS

    if mode == "quick":
        # Automated network refreshes must always
        # use the existing API protection layer.
        previous = os.environ.get(
            "FANTASY_GM_API_PROTECTION"
        )

        os.environ[
            "FANTASY_GM_API_PROTECTION"
        ] = "1"

        try:
            from refresh_cooldown import RefreshCooldown

            try:
                daily = refresh_daily(target_date)

            except RefreshCooldown:
                print(
                    "Refresh skipped: cooldown active.",
                    file=sys.stderr,
                )

                return EXIT_COOLDOWN

            if not isinstance(daily, dict):
                raise RuntimeError(
                    "Daily refresh returned no snapshot."
                )

            if daily.get("date") != target_date:
                raise RuntimeError(
                    "Daily snapshot date mismatch."
                )

            daily_quality = daily.get(
                "refresh_quality", "UNKNOWN"
            )

            if daily_quality == "COMPLETE":
                status = "SUCCESS"

            else:
                status = "PARTIAL"
                exit_code = EXIT_PARTIAL

        finally:
            if previous is None:
                os.environ.pop(
                    "FANTASY_GM_API_PROTECTION",
                    None,
                )
            else:
                os.environ[
                    "FANTASY_GM_API_PROTECTION"
                ] = previous

    result = load_report(target_date)

    if result.get("date") != target_date:
        raise RuntimeError(
            "GM report date mismatch."
        )

    metadata = {
        "mode": mode,
        "status": status,
        "date": target_date,
        "started_at": started.isoformat(),
        "generated_at": datetime.now(
            EASTERN
        ).isoformat(),
        "daily_quality": daily_quality,
        "evidence_status": result.get(
            "evidence_status"
        ),
        "automatic_transactions": False,
    }

    paths = save_report(result, metadata)

    print("=" * 70)
    print("FANTASY HOCKEY GM - HEADLESS RUNNER")
    print("=" * 70)

    print("Date:", target_date)
    print("Mode:", mode)
    print("Status:", status)
    print("Daily quality:", daily_quality)
    print(
        "Evidence:",
        result.get("evidence_status"),
    )

    print(
        "Roster decision:",
        result.get("roster_decision"),
    )

    print("\nREPORT FILES")
    print("Text:", paths["text"])
    print("JSON:", paths["json"])

    print("\nNo automatic Yahoo transactions.")

    return exit_code


def main():
    parser = argparse.ArgumentParser(
        description="Headless Fantasy Hockey GM"
    )

    parser.add_argument(
        "--mode",
        choices=("report", "quick"),
        default="report",
    )

    parser.add_argument(
        "--date",
        default=None,
    )

    args = parser.parse_args()

    try:
        return run(
            mode=args.mode,
            target_date=args.date,
        )

    except Exception as exc:
        # Avoid logging raw provider exceptions,
        # which could contain sensitive URLs.
        print(
            "GM runner failed:",
            type(exc).__name__,
            file=sys.stderr,
        )

        return EXIT_FAILURE


if __name__ == "__main__":
    sys.exit(main())
