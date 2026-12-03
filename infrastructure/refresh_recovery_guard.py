"""Persistent unfinished-refresh protection."""

import json
import os

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MARKER = ROOT / "runtime" / "active_refresh.json"


class UnfinishedRefresh(RuntimeError):
    pass


def ensure_clear():
    try:
        MARKER.stat()

    except FileNotFoundError:
        return

    raise UnfinishedRefresh(
        "Unresolved refresh recovery state. "
        "Inspect the active refresh marker."
    )


def begin(event):
    MARKER.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    payload = {
        "snapshot": event["snapshot"],
        "mode": event["mode"],
        "target_date": event["target_date"],
        "started_at": event["started_at"],
        "pid": os.getpid(),
    }

    with MARKER.open("x", encoding="utf-8") as handle:
        json.dump(
            payload,
            handle,
            indent=2,
            allow_nan=False,
        )

        handle.flush()
        os.fsync(handle.fileno())


def finish():
    MARKER.unlink()


def summary():
    try:
        payload = json.loads(
            MARKER.read_text()
        )

        return {
            "blocked": True,
            "details": payload,
        }

    except FileNotFoundError:
        return {
            "blocked": False,
            "details": None,
        }

    except (OSError, ValueError):
        return {
            "blocked": True,
            "details": None,
            "warning": "Recovery marker unreadable.",
        }


if __name__ == "__main__":
    print(json.dumps(summary(), indent=2))
    print("\nNo recovery performed.")
    print("No external API requests performed.")
