"""Verified Yahoo positional games limits."""

import json

from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

DATA_DIR = Path(__file__).resolve().parents[2] / "data"

# Verified against Yahoo Maximum Games,
# November 30, 2026.
SEASON_LIMITS = {
    "C": 168,
    "LW": 168,
    "RW": 168,
    "D": 336,
    "G": 168,
}

SEASON_END = date(2027, 4, 10)
MAX_SNAPSHOT_AGE_DAYS = 1


def load_games_usage():
    path = DATA_DIR / "games_usage.json"

    if not path.exists():
        raise FileNotFoundError(
            "Enter games usage in the dashboard first."
        )

    data = json.loads(path.read_text())

    snapshot_date = date.fromisoformat(
        data["date"]
    )

    today = datetime.now(
        ZoneInfo("America/Toronto")
    ).date()

    age = (today - snapshot_date).days

    if age < 0:
        raise ValueError(
            "Games usage snapshot is future-dated."
        )

    positions = {}

    for position, maximum in SEASON_LIMITS.items():
        record = data["positions"][position]

        played = record["played"]
        projected = record["projected"]

        if type(played) is not int or played < 0:
            raise ValueError(
                f"Invalid games played: {position}"
            )

        if (
            type(projected) is not int
            or projected < played
        ):
            raise ValueError(
                f"Invalid projection: {position}"
            )

        remaining = max(0, maximum - played)
        shortfall = max(0, maximum - projected)
        excess = max(0, projected - maximum)

        positions[position] = {
            "maximum": maximum,
            "played": played,
            "remaining": remaining,
            "projected": projected,
            "shortfall": shortfall,
            "excess": excess,
            "utilization_pct": round(
                projected / maximum * 100, 2
            ),
        }

    return {
        "snapshot_date": snapshot_date.isoformat(),
        "snapshot_age_days": age,
        "stale": age > MAX_SNAPSHOT_AGE_DAYS,
        "season_end": SEASON_END.isoformat(),
        "days_remaining": max(
            0, (SEASON_END - today).days
        ),
        "positions": positions,
    }


def remaining_games(require_fresh=True):
    usage = load_games_usage()

    if require_fresh and usage["stale"]:
        raise ValueError(
            "Games usage snapshot is stale. "
            "Update it from Yahoo before optimization."
        )

    return {
        position: record["remaining"]
        for position, record
        in usage["positions"].items()
    }


def main():
    usage = load_games_usage()

    print("=" * 65)
    print("VERIFIED YAHOO GAMES LIMITS")
    print("=" * 65)

    print("Snapshot:", usage["snapshot_date"])
    print("Season ends:", usage["season_end"])
    print("Snapshot stale:", usage["stale"])

    print(
        f"\n{'POS':<5}"
        f"{'MAX':>7}"
        f"{'PLAYED':>9}"
        f"{'LEFT':>8}"
        f"{'PROJ':>8}"
        f"{'SHORT':>8}"
    )

    for position, record in usage["positions"].items():
        print(
            f"{position:<5}"
            f"{record['maximum']:>7}"
            f"{record['played']:>9}"
            f"{record['remaining']:>8}"
            f"{record['projected']:>8}"
            f"{record['shortfall']:>8}"
        )

    print("\nRemaining games:")
    print(remaining_games(require_fresh=False))

    if usage["stale"]:
        print("\nWARNING: Update games usage.")

    print("\nNo Yahoo transactions performed.")


if __name__ == "__main__":
    main()