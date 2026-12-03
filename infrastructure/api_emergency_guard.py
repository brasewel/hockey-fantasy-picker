"""Emergency protection following cooldown storage failures."""

import json
import os

from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

MARKER = ROOT / "runtime" / "api_emergency_stop.json"

_memory_blocked = False


class EmergencyStop(RuntimeError):
    pass


def blocked():
    if _memory_blocked:
        return True

    try:
        MARKER.stat()
        return True

    except FileNotFoundError:
        return False

    except OSError:
        # Unknown storage state must not permit requests.
        return True


def ensure_available():
    if blocked():
        raise EmergencyStop(
            "Emergency API stop active. "
            "Manual investigation required."
        )


def activate(provider):
    global _memory_blocked

    # Block the current process even if disk storage fails.
    _memory_blocked = True

    MARKER.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    payload = {
        "provider": provider,
        "reason": "COOLDOWN_PERSISTENCE_FAILURE",
        "activated_at": datetime.now(
            timezone.utc
        ).isoformat(),
        "manual_review_required": True,
    }

    try:
        with MARKER.open("x", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            handle.flush()
            os.fsync(handle.fileno())

    except FileExistsError:
        # Preserve the original emergency record.
        pass


def summary():
    result = {
        "blocked": blocked(),
        "persistent_marker": str(MARKER),
        "details": None,
    }

    try:
        result["details"] = json.loads(
            MARKER.read_text()
        )

    except (OSError, ValueError):
        pass

    return result


if __name__ == "__main__":
    print("=" * 65)
    print("FANTASY HOCKEY GM - EMERGENCY API GUARD")
    print("=" * 65)

    print(json.dumps(summary(), indent=2))

    print("\nNo external API requests performed.")
    print("No Yahoo transactions performed.")
