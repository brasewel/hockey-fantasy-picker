"""Persistent execution health for the headless GM runner."""

import json
import os
import tempfile

from datetime import datetime
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[1]
HEALTH_DIR = ROOT / "runtime" / "gm_health"

EASTERN = ZoneInfo("America/Toronto")

EXIT_STATUS = {
    0: "SUCCESS",
    1: "FAILED",
    2: "PARTIAL",
    3: "COOLDOWN",
}


def now():
    return datetime.now(EASTERN).isoformat()


def write_json(path, payload):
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

            json.dump(
                payload,
                handle,
                indent=2,
                allow_nan=False,
            )

            handle.flush()
            os.fsync(handle.fileno())

        os.replace(temporary, path)

    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def begin_run(mode, target_date):
    if mode not in ("report", "quick"):
        raise ValueError("Unsupported run mode.")

    event = {
        "run_id": uuid4().hex,
        "mode": mode,
        "date": target_date,
        "started_at": now(),
        "status": "RUNNING",
        "pid": os.getpid(),
        "automatic_transactions": False,
    }

    write_json(
        HEALTH_DIR / f"{event['run_id']}.json",
        event,
    )

    return event


def finish_run(event, exit_code, error_type=None):
    if exit_code not in EXIT_STATUS:
        raise ValueError("Unsupported exit code.")

    result = dict(event)

    result.update({
        "finished_at": now(),
        "exit_code": exit_code,
        "status": EXIT_STATUS[exit_code],
        "error_type": error_type,
    })

    started = datetime.fromisoformat(
        result["started_at"]
    )

    finished = datetime.fromisoformat(
        result["finished_at"]
    )

    result["duration_seconds"] = round(
        (finished - started).total_seconds(),
        3,
    )

    write_json(
        HEALTH_DIR / f"{result['run_id']}.json",
        result,
    )

    return result


def summary():
    events = []

    if HEALTH_DIR.exists():
        for path in HEALTH_DIR.glob("*.json"):
            try:
                event = json.loads(path.read_text())

                if isinstance(event, dict):
                    events.append(event)

            except (OSError, ValueError):
                continue

    events.sort(
        key=lambda row: row.get("started_at", ""),
        reverse=True,
    )

    return {
        "initialized": HEALTH_DIR.exists(),
        "recorded_runs": len(events),
        "latest_run": events[0] if events else None,
        "recent_runs": events[:10],
    }


if __name__ == "__main__":
    print("=" * 70)
    print("FANTASY HOCKEY GM - EXECUTION HEALTH")
    print("=" * 70)

    print(json.dumps(summary(), indent=2))

    print("\nNo external API requests performed.")
    print("No Yahoo transactions performed.")
