"""Offline waiver discovery independent of transaction approval."""

import hashlib
import json
import math

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from config import TEAM_KEY

from analysis.trades.trade_intelligence import (
    extract_rates,
    category_baselines,
    team_value,
    validate_ownership_source,
)

from analysis.trades.sustainable_valuation import (
    MODELS,
    value_player,
    historical_confidence,
)

from collectors.nhl.historical_intelligence import (
    previous_seasons,
    cache_valid,
)

from analysis.skaters.roster_simulator import player_utility
from infrastructure.refresh_safety import refresh_lock
from analysis.trades.trade_impact import save_json


DATA_DIR = Path(__file__).resolve().parents[2] / "data"

MIN_GAMES = 20
MAX_WATCHLIST = 15
MAX_HISTORY_TARGETS = 10

INPUTS = (
    "player_analysis.json",
    "player_intelligence.json",
    "player_projections.json",
    "historical_intelligence.json",
    "guarded_transactions.json",
    "collection_validation.json",
    "trade_analysis.json",
)


def read_json(filename):
    return json.loads(
        (DATA_DIR / filename).read_text()
    )


def fingerprints():
    return {
        name: hashlib.sha256(
            (DATA_DIR / name).read_bytes()
        ).hexdigest()
        for name in INPUTS
    }



def sustainable_profile(
    player,
    history,
    seasons,
    baselines,
    weights,
):
    """Describe sustainable value without approving a move."""

    confidence = historical_confidence(
        history, seasons
    )

    models = {}

    for name, model_weights in MODELS.items():
        valued = value_player(
            player,
            history,
            seasons,
            baselines,
            model_weights,
        )

        models[name] = {
            "general_value": round(
                valued["general_value"], 6
            ),
            "category_utility": round(
                team_value(valued, weights), 6
            ),
            "rates": valued["adjusted_rates"],
        }

    utilities = [
        model["category_utility"]
        for model in models.values()
    ]

    return {
        "confidence": confidence,
        "models": models,
        "balanced_utility":
            models["balanced"]["category_utility"],
        "minimum_utility": min(utilities),
        "maximum_utility": max(utilities),
        "model_spread": round(
            max(utilities) - min(utilities), 6
        ),
        "ranking_eligible": confidence == "HIGH",
    }


def build_watchlist(
    analysis,
    projections,
    guarded,
    historical,
    intelligence,
    trades,
    ownership,
):
    seasons = previous_seasons(
        intelligence["season"]
    )

    history = historical["players"]
    weights = guarded["category_weights"]

    baselines = category_baselines(
        trades["player_values"]
    )

    # Keep the existing trade valuation scales.
    # These are used only for descriptive valuation.
    owned = ownership["ownership"]

    opportunities = {}

    for row in guarded["all_candidates"]:
        key = row["add_key"]

        gain = row["fourteen_day_utility_gain"]

        if not math.isfinite(gain) or gain <= 0:
            continue

        previous = opportunities.get(key)

        if previous is None or gain > previous["gain"]:
            opportunities[key] = {
                "gain": gain,
                "starts_gained": row["starts_gained"],
                "usable_games": row["add_usable_games"],
                "original_decision": row["decision"],
            }

    sustainable_weights = (
        trades["team_category_weights"][TEAM_KEY]
    )

    results = []

    for player in analysis["skaters"]:
        key = player["player_key"]

        if (
            key in owned
            or player.get("my_player")
            or not player.get("available")
            or not player.get("healthy")
        ):
            continue

        if player.get("games", 0) < MIN_GAMES:
            continue

        projection = projections["players"].get(key)

        if projection is None:
            continue

        if not projection.get("schedule_complete"):
            continue

        if projection.get("confidence") == "LOW":
            continue

        rates = extract_rates(player)

        if rates is None:
            continue

        opportunity = opportunities.get(key)

        if opportunity is None:
            continue

        record = history.get(key, {})

        prepared = {
            **player,
            "rates": rates,
        }

        valued = value_player(
            prepared,
            record,
            seasons,
            baselines,
            MODELS["balanced"],
        )

        confidence = historical_confidence(
            record, seasons
        )

        utility = player_utility(
            projection, weights
        )

        if not math.isfinite(utility):
            continue

        history_required = not cache_valid(
            record, seasons
        )

        results.append({
            "player_key": key,
            "name": player["name"],
            "positions": player["positions"],
            "season_games": player["games"],
            "projected_per_game_utility": round(
                utility, 6
            ),
            "games_next_7_days":
                projection["games_next_7_days"],
            "games_next_14_days":
                projection["games_next_14_days"],
            "best_hypothetical_14_day_gain":
                opportunity["gain"],
            "historical_confidence": confidence,
            "historical_collection_required":
                history_required,
            "descriptive_value": round(
                valued["general_value"], 6
            ),
            "sustainable_profile": sustainable_profile(
                prepared,
                record,
                seasons,
                baselines,
                sustainable_weights,
            ),
            "decision": "WATCHLIST ONLY",
            "transaction_approved": False,
        })

    # Rank using comparable current projection metrics,
    # not mixed historical valuation scores.
    results.sort(
        key=lambda row: (
            row["projected_per_game_utility"],
            row["best_hypothetical_14_day_gain"],
            row["player_key"],
        ),
        reverse=True,
    )

    watchlist = results[:MAX_WATCHLIST]

    sustainable_rankings = sorted(
        [
            row for row in results
            if row["sustainable_profile"]["ranking_eligible"]
        ],
        key=lambda row: (
            row["sustainable_profile"]["minimum_utility"],
            row["sustainable_profile"]["balanced_utility"],
            row["player_key"],
        ),
        reverse=True,
    )[:MAX_WATCHLIST]

    targets = [
        {
            "player_key": row["player_key"],
            "name": row["name"],
            "season_games": row["season_games"],
            "priority":
                row["projected_per_game_utility"],
        }
        for row in watchlist
        if row["historical_collection_required"]
    ][:MAX_HISTORY_TARGETS]

    return {
        "date": guarded["date"],
        "generated_at": datetime.now(
            ZoneInfo("America/Toronto")
        ).isoformat(),
        "eligible_candidates": len(results),
        "watchlist": watchlist,
        "sustainable_rankings": sustainable_rankings,
        "historical_collection_targets": targets,
        "roster_decision": "HOLD",
        "automatic_transactions": False,
        "limitations": [
            "Watchlist discovery is not transaction approval.",
            "Hypothetical gains may involve protected players.",
            "Historical scores have unequal data coverage.",
            "Ranking uses comparable current projections.",
            "Current availability requires verification.",
            "No automatic Yahoo transactions.",
        ],
    }


def main():
    with refresh_lock():
        before = fingerprints()

        ownership = read_json(
            "collection_validation.json"
        )

        validate_ownership_source(ownership)

        trades = read_json("trade_analysis.json")

        if (
            trades["ownership_source_hashes"]
            != ownership["source_hashes"]
        ):
            raise RuntimeError(
                "Trade ownership data is outdated."
            )

        guarded = read_json(
            "guarded_transactions.json"
        )

        projections = read_json(
            "player_projections.json"
        )

        if guarded["date"] != projections["date"]:
            raise RuntimeError(
                "Projection and guard dates differ."
            )

        result = build_watchlist(
            read_json("player_analysis.json"),
            projections,
            guarded,
            read_json("historical_intelligence.json"),
            read_json("player_intelligence.json"),
            trades,
            ownership,
        )

        validate_ownership_source(ownership)

        if fingerprints() != before:
            raise RuntimeError(
                "Source files changed during analysis."
            )

        result["source_hashes"] = before

        save_json("waiver_watchlist.json", result)

    print("=" * 70)
    print("WAIVER DISCOVERY WATCHLIST")
    print("=" * 70)

    print(
        "Eligible candidates:",
        result["eligible_candidates"],
    )

    print("\nRANKED WATCHLIST")

    for index, row in enumerate(
        result["watchlist"], 1
    ):
        print(
            f"{index:2}. {row['name']:25}"
            f" GP: {row['season_games']:3}"
            f" Utility: "
            f"{row['projected_per_game_utility']:.3f}"
            f" Upcoming: "
            f"{row['games_next_14_days']}"
            f" History: "
            f"{row['historical_confidence']}"
        )

    print("\nSUSTAINABLE WAIVER RANKINGS")

    for index, row in enumerate(
        result["sustainable_rankings"], 1
    ):
        profile = row["sustainable_profile"]

        print(
            f"{index:2}. {row['name']:25}"
            f" Balanced: {profile['balanced_utility']:+.3f}"
            f" Minimum: {profile['minimum_utility']:+.3f}"
            f" Spread: {profile['model_spread']:.3f}"
            f" History: {profile['confidence']}"
        )

    print("\nHISTORICAL COLLECTION TARGETS")

    for row in result[
        "historical_collection_targets"
    ]:
        print(
            row["name"],
            "| GP:", row["season_games"],
            "| Priority:", row["priority"],
        )

    print("\nFINAL ROSTER DECISION")
    print(result["roster_decision"])

    print("\nSaved: data/waiver_watchlist.json")
    print("No external API requests performed.")
    print("No Yahoo transactions performed.")


if __name__ == "__main__":
    main()
