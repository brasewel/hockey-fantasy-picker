"""Offline trade analysis orchestration.

The caller must hold the protected refresh lock
when invoking ensure_trade_analysis().
"""

import hashlib
import json

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from config import TEAM_KEY
from analysis.championship.games_limits import load_games_usage

from analysis.trades.trade_intelligence import (
    build_trade_analysis,
    validate_ownership_source,
)

from analysis.trades.sustainable_valuation import (
    build_analysis as build_valuation,
    fingerprints as valuation_fingerprints,
    save_result as save_valuation,
)

from analysis.trades.sustainable_trade_impact import (
    build_analysis as build_impact,
    impact_fingerprints,
)

from collectors.nhl.historical_intelligence import previous_seasons
from analysis.championship.season_forecast import build_forecast
from analysis.trades.trade_impact import save_json


BASE_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = BASE_DIR / "data"

MANIFEST = "trade_manifest.json"
MANIFEST_VERSION = 1

INPUTS = (
    "collection_validation.json",
    "player_analysis.json",
    "league_analysis.json",
    "player_intelligence.json",
    "historical_intelligence.json",
    "games_usage.json",
)

OUTPUTS = (
    "trade_analysis.json",
    "sustainable_valuation.json",
    "sustainable_trade_impact.json",
)

# Model changes must also invalidate the cache.
MODEL_FILES = (
    "infrastructure/trade_refresh.py",
    "analysis/trades/trade_intelligence.py",
    "analysis/trades/sustainable_valuation.py",
    "analysis/trades/sustainable_trade_impact.py",
    "collectors/nhl/historical_intelligence.py",
    "analysis/trades/trade_impact.py",
    "analysis/championship/season_forecast.py",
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

    from analysis.championship.daily_standings import scoreboard_fingerprint
    result.update(scoreboard_fingerprint(DATA_DIR))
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


def load_valid_trade_analysis():
    before = input_hashes()

    manifest = read_json(MANIFEST)

    if manifest.get("version") != MANIFEST_VERSION:
        raise ValueError(
            "Trade manifest version changed."
        )

    if manifest.get("team_key") != TEAM_KEY:
        raise ValueError(
            "Trade analysis belongs to another team."
        )

    if manifest.get("inputs") != before:
        raise ValueError(
            "Trade analysis inputs changed."
        )

    outputs = output_hashes()

    if manifest.get("outputs") != outputs:
        raise ValueError(
            "Trade analysis outputs changed."
        )

    ownership = read_json(
        "collection_validation.json"
    )

    validate_ownership_source(ownership)

    screening = read_json("trade_analysis.json")
    valuation = read_json("sustainable_valuation.json")
    impact = read_json("sustainable_trade_impact.json")

    if (
        screening["ownership_source_hashes"]
        != ownership["source_hashes"]
    ):
        raise ValueError(
            "Trade ownership source changed."
        )

    current_valuation = valuation_fingerprints()

    if valuation["source_hashes"] != current_valuation:
        raise ValueError(
            "Sustainable valuation is outdated."
        )

    if (
        impact["valuation_source_hashes"]
        != current_valuation
    ):
        raise ValueError(
            "Trade impact valuation is outdated."
        )

    if (
        impact["valuation_generated_at"]
        != valuation["generated_at"]
    ):
        raise ValueError(
            "Trade analysis versions differ."
        )

    if (
        impact.get("impact_source_hashes")
        != impact_fingerprints()
    ):
        raise ValueError(
            "Championship forecast inputs changed."
        )

    if (
        input_hashes() != before
        or output_hashes() != outputs
        or read_json(MANIFEST) != manifest
    ):
        raise RuntimeError(
            "Trade files changed while loading."
        )

    return screening, valuation, impact


def rebuild_trade_analysis():
    """Rebuild locally under the caller's refresh lock."""

    before = input_hashes()

    (DATA_DIR / MANIFEST).unlink(
        missing_ok=True
    )

    ownership = read_json(
        "collection_validation.json"
    )

    validate_ownership_source(ownership)

    analysis = read_json("player_analysis.json")
    from analysis.championship.daily_standings import analytical_league
    usage = load_games_usage()
    league = analytical_league(read_json, usage)
    historical = read_json(
        "historical_intelligence.json"
    )
    intelligence = read_json(
        "player_intelligence.json"
    )

    print(
        "[Trade 1/3] League-wide trade screening",
        flush=True,
    )

    screening = build_trade_analysis(
        analysis,
        ownership,
        league,
        TEAM_KEY,
    )

    save_json(
        "trade_analysis.json",
        screening,
    )

    print(
        "[Trade 2/3] Sustainable historical valuation",
        flush=True,
    )

    valuation_before = valuation_fingerprints()

    seasons = previous_seasons(
        intelligence["season"]
    )

    valuation = build_valuation(
        screening,
        historical["players"],
        seasons,
    )

    if valuation_fingerprints() != valuation_before:
        raise RuntimeError(
            "Valuation inputs changed during analysis."
        )

    valuation["source_hashes"] = valuation_before

    save_valuation(valuation)

    print(
        "[Trade 3/3] Championship impact simulation",
        flush=True,
    )

    impact_before = impact_fingerprints()

    forecast = build_forecast(
        league["standings"],
        usage,
    )

    impact = build_impact(
        valuation,
        league["standings"],
        forecast,
    )

    if impact_fingerprints() != impact_before:
        raise RuntimeError(
            "Championship inputs changed during analysis."
        )

    impact["impact_source_hashes"] = impact_before

    save_json(
        "sustainable_trade_impact.json",
        impact,
    )

    validate_ownership_source(ownership)

    if input_hashes() != before:
        raise RuntimeError(
            "Trade inputs changed during analysis."
        )

    manifest = {
        "version": MANIFEST_VERSION,
        "team_key": TEAM_KEY,
        "generated_at": timestamp(),
        "inputs": before,
        "outputs": output_hashes(),
        "trades_screened":
            screening["trades_evaluated"],
        "scenario_count":
            impact["scenario_count"],
        "decision": impact["decision"],
    }

    save_json(MANIFEST, manifest)

    load_valid_trade_analysis()

    print(
        "Trade analysis rebuilt and validated.",
        flush=True,
    )

    return manifest


def ensure_trade_analysis():
    """Reuse valid analysis or rebuild using cached inputs."""

    if not (
        DATA_DIR / "historical_intelligence.json"
    ).is_file():
        (DATA_DIR / MANIFEST).unlink(
            missing_ok=True
        )

        print(
            "Trade analysis unavailable: "
            "historical cache has not been collected.",
            flush=True,
        )

        return "UNAVAILABLE"

    try:
        load_valid_trade_analysis()

    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        RuntimeError,
    ) as exc:
        print(
            f"Trade analysis requires rebuild: {exc}",
            flush=True,
        )

        rebuild_trade_analysis()

        return "REBUILT"

    print(
        "Trade analysis cache is valid.",
        flush=True,
    )

    return "REUSED"


def main():
    """Explicit offline rebuild with rollback protection."""

    from infrastructure.refresh_safety import protected_refresh

    target_date = datetime.now(
        ZoneInfo("America/Toronto")
    ).date().isoformat()

    with protected_refresh(
        "cached",
        target_date,
    ):
        status = ensure_trade_analysis()

    print("Trade refresh status:", status)
    print("No external API requests performed.")
    print("No Yahoo transactions performed.")


if __name__ == "__main__":
    main()
