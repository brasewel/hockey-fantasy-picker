"""Offline IR intelligence refresh orchestration.

The caller must hold the protected refresh lock
when invoking ensure_ir_analysis().
"""

import hashlib
import json

from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from config import TEAM_KEY

import analysis.injuries.ir_intelligence as ir

from infrastructure.trade_refresh import load_valid_trade_analysis
from analysis.trades.trade_intelligence import validate_ownership_source
from analysis.trades.trade_impact import save_json

from analysis.skaters.roster_opportunities import (
    load_roster_capacity,
    assess_ir_capacity,
)


BASE_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = BASE_DIR / "data"

MANIFEST = "ir_manifest.json"
OUTPUT = "ir_intelligence.json"
MANIFEST_VERSION = 1

MODEL_FILES = (
    "infrastructure/ir_refresh.py",
    "analysis/injuries/ir_intelligence.py",
    "analysis/skaters/roster_opportunities.py",
    "collectors/nhl/historical_intelligence.py",
    "analysis/trades/sustainable_valuation.py",
    "analysis/waivers/waiver_watchlist.py",
    "analysis/trades/trade_intelligence.py",
)


def read_json(filename):
    return json.loads(
        (DATA_DIR / filename).read_text()
    )


def digest(path):
    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


def input_hashes(target_date):
    target_date = date.fromisoformat(
        target_date
    ).isoformat()

    hashes = ir.fingerprints(target_date)

    hashes.update({
        f"model:{name}": digest(BASE_DIR / name)
        for name in MODEL_FILES
    })

    return hashes


def validate_daily_snapshot(daily, target_date):
    if not isinstance(daily, dict):
        raise ValueError(
            "Daily roster snapshot unavailable or invalid."
        )

    if daily.get("date") != target_date:
        raise ValueError(
            "Daily roster date mismatch."
        )

    for group in ("skaters", "goalies"):
        if not isinstance(daily.get(group), list):
            raise ValueError(
                f"Invalid daily roster group: {group}"
            )

    roster = daily["skaters"] + daily["goalies"]

    if not roster:
        raise ValueError("Daily roster is empty.")

    generated = datetime.fromisoformat(
        daily["generated_at"]
    )

    if generated.tzinfo is None:
        raise ValueError(
            "Daily snapshot timezone unavailable."
        )

    age = (
        datetime.now(ZoneInfo("America/Toronto"))
        - generated
    ).total_seconds() / 3600

    if age < -0.1:
        raise ValueError(
            "Daily snapshot timestamp is in the future."
        )

    return {
        "generated_at": daily["generated_at"],
        "refresh_quality": daily.get(
            "refresh_quality", "UNKNOWN"
        ),
        "age_hours": round(max(0, age), 2),
    }


def load_valid_ir_analysis(target_date):
    load_valid_trade_analysis()

    before = input_hashes(target_date)

    manifest = read_json(MANIFEST)

    if manifest.get("version") != MANIFEST_VERSION:
        raise ValueError("IR manifest version changed.")

    if manifest.get("team_key") != TEAM_KEY:
        raise ValueError("IR analysis team mismatch.")

    if manifest.get("date") != target_date:
        raise ValueError("IR analysis date mismatch.")

    if manifest.get("inputs") != before:
        raise ValueError("IR analysis inputs changed.")

    output_hash = digest(DATA_DIR / OUTPUT)

    if manifest.get("output_hash") != output_hash:
        raise ValueError("IR analysis output changed.")

    result = read_json(OUTPUT)

    if result.get("date") != target_date:
        raise ValueError("IR result date mismatch.")

    if result.get("source_hashes") != ir.fingerprints(
        target_date
    ):
        raise ValueError("IR source fingerprints changed.")

    if result.get("automatic_transactions") is not False:
        raise ValueError("Invalid IR transaction policy.")

    if result.get("roster_decision") != "HOLD":
        raise ValueError("Unexpected IR roster decision.")

    daily = read_json(
        f"gm_daily_{target_date}.json"
    )

    freshness = validate_daily_snapshot(
        daily, target_date
    )

    if (
        input_hashes(target_date) != before
        or digest(DATA_DIR / OUTPUT) != output_hash
        or read_json(MANIFEST) != manifest
    ):
        raise RuntimeError(
            "IR files changed while loading."
        )

    # Calculate age at read time, not at build time.
    result["daily_freshness"] = freshness

    return result


def rebuild_ir_analysis(target_date):
    """Rebuild locally under the caller's refresh lock."""

    load_valid_trade_analysis()

    before = input_hashes(target_date)
    source_hashes = ir.fingerprints(target_date)

    ownership = read_json(
        "collection_validation.json"
    )

    validate_ownership_source(ownership)

    guarded = read_json(
        "guarded_transactions.json"
    )

    if guarded["date"] != target_date:
        raise ValueError(
            "Upstream roster analysis date mismatch."
        )

    if not guarded["caps_enforced"]:
        raise ValueError(
            "Season games caps were not enforced."
        )

    daily = read_json(
        f"gm_daily_{target_date}.json"
    )

    validate_daily_snapshot(daily, target_date)

    occupancy = assess_ir_capacity(
        daily,
        load_roster_capacity(),
    )

    result = ir.build_analysis(
        read_json("player_analysis.json"),
        read_json("historical_intelligence.json"),
        read_json("player_intelligence.json"),
        guarded,
        read_json("trade_analysis.json"),
        ownership,
        occupancy,
        target_date,
    )

    validate_ownership_source(ownership)

    if (
        input_hashes(target_date) != before
        or ir.fingerprints(target_date) != source_hashes
    ):
        raise RuntimeError(
            "IR inputs changed during analysis."
        )

    result["source_hashes"] = source_hashes

    (DATA_DIR / MANIFEST).unlink(missing_ok=True)

    save_json(OUTPUT, result)

    manifest = {
        "version": MANIFEST_VERSION,
        "team_key": TEAM_KEY,
        "date": target_date,
        "generated_at": datetime.now(
            ZoneInfo("America/Toronto")
        ).isoformat(),
        "inputs": before,
        "output_hash": digest(DATA_DIR / OUTPUT),
    }

    save_json(MANIFEST, manifest)

    load_valid_ir_analysis(target_date)

    print(
        "IR analysis rebuilt and validated.",
        flush=True,
    )

    return manifest


def ensure_ir_analysis(target_date):
    target_date = date.fromisoformat(
        target_date
    ).isoformat()

    required = (
        "historical_intelligence.json",
        f"gm_daily_{target_date}.json",
    )

    missing = [
        name for name in required
        if not (DATA_DIR / name).is_file()
    ]

    if missing:
        (DATA_DIR / MANIFEST).unlink(missing_ok=True)

        print(
            "IR analysis unavailable:",
            ", ".join(missing),
            flush=True,
        )

        return "UNAVAILABLE"

    try:
        load_valid_ir_analysis(target_date)

    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        RuntimeError,
    ) as exc:
        print(
            f"IR analysis requires rebuild: {exc}",
            flush=True,
        )

        rebuild_ir_analysis(target_date)

        return "REBUILT"

    print("IR analysis cache is valid.", flush=True)

    return "REUSED"


def main():
    from infrastructure.refresh_safety import protected_refresh
    from infrastructure.trade_refresh import ensure_trade_analysis

    target_date = read_json(
        "guarded_transactions.json"
    )["date"]

    with protected_refresh("cached", target_date):
        trade_status = ensure_trade_analysis()

        if trade_status == "UNAVAILABLE":
            status = "UNAVAILABLE"
        else:
            status = ensure_ir_analysis(target_date)

    print("IR refresh status:", status)
    print("No external API requests performed.")
    print("No Yahoo transactions performed.")


if __name__ == "__main__":
    main()
