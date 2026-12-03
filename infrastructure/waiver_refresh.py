"""Offline sustainable waiver refresh orchestration.

The caller must hold the protected refresh lock
when invoking ensure_waiver_analysis().
"""

import hashlib
import json

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from config import TEAM_KEY

import analysis.waivers.sustainable_waivers as sw
import analysis.waivers.waiver_watchlist as ww

from infrastructure.trade_refresh import load_valid_trade_analysis
from analysis.trades.trade_intelligence import validate_ownership_source
from analysis.trades.trade_impact import save_json


BASE_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = BASE_DIR / "data"

MANIFEST = "waiver_manifest.json"
MANIFEST_VERSION = 1

INPUTS = tuple(sorted(
    set(sw.INPUTS)
    | set(ww.INPUTS)
    | {"trade_manifest.json"}
))

OUTPUTS = (
    "sustainable_waivers.json",
    "waiver_watchlist.json",
)

MODEL_FILES = (
    "infrastructure/waiver_refresh.py",
    "analysis/waivers/sustainable_waivers.py",
    "analysis/waivers/waiver_watchlist.py",
    "analysis/trades/sustainable_valuation.py",
    "collectors/nhl/historical_intelligence.py",
    "analysis/trades/trade_intelligence.py",
    "analysis/trades/transaction_guard.py",
    "analysis/skaters/roster_simulator.py",
    "analysis/skaters/projection_engine.py",
    "analysis/championship/games_limits.py",
    "analysis/championship/category_strategy.py",
)


def timestamp():
    return datetime.now(
        ZoneInfo("America/Toronto")
    ).isoformat()


def read_json(filename):
    return json.loads(
        (DATA_DIR / filename).read_text()
    )


def digest(path):
    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


def input_hashes():
    result = {
        name: digest(DATA_DIR / name)
        for name in INPUTS
    }

    result.update({
        f"model:{name}": digest(BASE_DIR / name)
        for name in MODEL_FILES
    })

    return result


def output_hashes():
    return {
        name: digest(DATA_DIR / name)
        for name in OUTPUTS
    }


def load_valid_waiver_analysis(target_date=None):
    load_valid_trade_analysis()

    before = input_hashes()

    manifest = read_json(MANIFEST)

    if manifest.get("version") != MANIFEST_VERSION:
        raise ValueError(
            "Waiver manifest version changed."
        )

    if manifest.get("team_key") != TEAM_KEY:
        raise ValueError(
            "Waiver analysis belongs to another team."
        )

    if manifest.get("inputs") != before:
        raise ValueError(
            "Waiver analysis inputs changed."
        )

    outputs = output_hashes()

    if manifest.get("outputs") != outputs:
        raise ValueError(
            "Waiver analysis outputs changed."
        )

    waivers = read_json(
        "sustainable_waivers.json"
    )

    watchlist = read_json(
        "waiver_watchlist.json"
    )

    if waivers.get("source_hashes") != sw.fingerprints():
        raise ValueError(
            "Sustainable waiver analysis outdated."
        )

    if watchlist.get("source_hashes") != ww.fingerprints():
        raise ValueError(
            "Waiver watchlist outdated."
        )

    dates = {
        waivers["date"],
        watchlist["date"],
        manifest["date"],
        read_json("guarded_transactions.json")["date"],
        read_json("player_projections.json")["date"],
        read_json("roster_simulation.json")["date"],
    }

    if len(dates) != 1:
        raise ValueError(
            "Waiver analysis dates differ."
        )

    if target_date and waivers["date"] != target_date:
        raise ValueError(
            "Waiver analysis date does not match "
            "the requested recommendation date."
        )

    if not waivers["caps_enforced"]:
        raise ValueError(
            "Season games caps were not enforced."
        )

    if (
        input_hashes() != before
        or output_hashes() != outputs
        or read_json(MANIFEST) != manifest
    ):
        raise RuntimeError(
            "Waiver files changed while loading."
        )

    return waivers, watchlist


def rebuild_waiver_analysis(target_date=None):
    """Rebuild locally under the caller's refresh lock."""

    load_valid_trade_analysis()

    before = input_hashes()

    (DATA_DIR / MANIFEST).unlink(
        missing_ok=True
    )

    ownership = read_json(
        "collection_validation.json"
    )

    validate_ownership_source(ownership)

    analysis = read_json("player_analysis.json")
    intelligence = read_json("player_intelligence.json")
    historical = read_json("historical_intelligence.json")
    guarded = read_json("guarded_transactions.json")
    projections = read_json("player_projections.json")
    simulation = read_json("roster_simulation.json")
    trades = read_json("trade_analysis.json")

    if len({
        guarded["date"],
        projections["date"],
        simulation["date"],
    }) != 1:
        raise RuntimeError(
            "Upstream roster analysis dates differ."
        )

    if target_date and guarded["date"] != target_date:
        raise RuntimeError(
            "Upstream roster analysis requires rebuilding."
        )

    if not guarded["caps_enforced"]:
        raise RuntimeError(
            "Season games caps are not enforced."
        )

    waiver_before = sw.fingerprints()
    watchlist_before = ww.fingerprints()

    print(
        "[Waiver 1/2] Sustainable roster protection",
        flush=True,
    )

    waivers = sw.build_analysis(
        analysis,
        guarded,
        historical,
        intelligence,
        trades,
    )

    waivers["source_hashes"] = waiver_before

    print(
        "[Waiver 2/2] Discovery and sustainable rankings",
        flush=True,
    )

    watchlist = ww.build_watchlist(
        analysis,
        projections,
        guarded,
        historical,
        intelligence,
        trades,
        ownership,
    )

    watchlist["source_hashes"] = watchlist_before

    validate_ownership_source(ownership)

    if (
        input_hashes() != before
        or sw.fingerprints() != waiver_before
        or ww.fingerprints() != watchlist_before
    ):
        raise RuntimeError(
            "Waiver inputs changed during analysis."
        )

    save_json(
        "sustainable_waivers.json",
        waivers,
    )

    save_json(
        "waiver_watchlist.json",
        watchlist,
    )

    manifest = {
        "version": MANIFEST_VERSION,
        "team_key": TEAM_KEY,
        "date": waivers["date"],
        "generated_at": timestamp(),
        "inputs": before,
        "outputs": output_hashes(),
        "candidates_evaluated":
            waivers["candidates_evaluated"],
        "eligible_candidates":
            watchlist["eligible_candidates"],
        "decision": waivers["roster_decision"],
    }

    save_json(MANIFEST, manifest)

    load_valid_waiver_analysis(target_date)

    print(
        "Waiver analysis rebuilt and validated.",
        flush=True,
    )

    return manifest


def ensure_waiver_analysis(target_date=None):
    """Reuse valid analysis or rebuild from cached inputs."""

    if not (
        DATA_DIR / "historical_intelligence.json"
    ).is_file():
        (DATA_DIR / MANIFEST).unlink(
            missing_ok=True
        )

        print(
            "Waiver analysis unavailable: "
            "historical cache missing.",
            flush=True,
        )

        return "UNAVAILABLE"

    try:
        load_valid_waiver_analysis(target_date)

    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        RuntimeError,
    ) as exc:
        print(
            f"Waiver analysis requires rebuild: {exc}",
            flush=True,
        )

        rebuild_waiver_analysis(target_date)

        return "REBUILT"

    print(
        "Waiver analysis cache is valid.",
        flush=True,
    )

    return "REUSED"


def main():
    from infrastructure.refresh_safety import protected_refresh
    from infrastructure.trade_refresh import ensure_trade_analysis

    target_date = read_json(
        "guarded_transactions.json"
    )["date"]

    with protected_refresh(
        "cached",
        target_date,
    ):
        trade_status = ensure_trade_analysis()

        if trade_status == "UNAVAILABLE":
            print("Waiver analysis unavailable.")
            return

        status = ensure_waiver_analysis(
            target_date
        )

    print("Waiver refresh status:", status)
    print("No external API requests performed.")
    print("No Yahoo transactions performed.")


if __name__ == "__main__":
    main()
