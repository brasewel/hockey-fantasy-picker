"""Offline category-aware injured skater intelligence."""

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
    validate_ownership_source,
)

from collectors.nhl.historical_intelligence import (
    previous_seasons,
    cache_valid,
)

from analysis.waivers.waiver_watchlist import sustainable_profile

from analysis.skaters.roster_opportunities import (
    load_roster_capacity,
    assess_ir_capacity,
)

from infrastructure.trade_refresh import load_valid_trade_analysis
from analysis.trades.trade_impact import save_json
from infrastructure.refresh_safety import refresh_lock


DATA_DIR = Path(__file__).resolve().parents[2] / "data"

MAX_HISTORY_TARGETS = 5
MAX_DISPLAY = 15
SAMPLE_PRIOR = 15


def read_json(filename):
    return json.loads(
        (DATA_DIR / filename).read_text()
    )


def fingerprints(target_date):
    filenames = (
        "player_analysis.json",
        "player_intelligence.json",
        "historical_intelligence.json",
        "guarded_transactions.json",
        "collection_validation.json",
        "league_settings.json",
        "trade_analysis.json",
        "trade_manifest.json",
        f"gm_daily_{target_date}.json",
    )

    return {
        name: hashlib.sha256(
            (DATA_DIR / name).read_bytes()
        ).hexdigest()
        for name in filenames
    }


def eligible_ir_skater(player, ownership):
    return (
        player["player_key"]
        not in ownership["ownership"]
        and player.get("available")
        and not player.get("my_player")
        and player.get("status") in ("IR", "IR-LT")
        and "IR" in player.get("positions", [])
        and "G" not in player.get("positions", [])
    )


def research_score(rates, weights, games):
    if games <= 0:
        raise ValueError("Invalid games played.")

    utility = sum(
        rates[category] * weight
        for category, weight in weights.items()
    )

    if not math.isfinite(utility):
        raise ValueError("Invalid player utility.")

    reliability = games / (games + SAMPLE_PRIOR)

    return utility, utility * reliability


def activation_plan(occupancy):
    vacancies = occupancy["active_vacancies"]

    return {
        "active_vacancies": vacancies,
        "space_needed_for_stash_activation":
            max(0, 1 - vacancies),
        "space_needed_if_all_ir_players_return":
            max(
                0,
                occupancy["ir_occupied"]
                + 1
                - vacancies,
            ),
        "protected_drop_authorized": False,
        "activation_requires_review": True,
    }


def build_analysis(
    analysis,
    historical,
    intelligence,
    guarded,
    trades,
    ownership,
    occupancy,
    target_date,
):
    seasons = previous_seasons(
        intelligence["season"]
    )

    history = historical["players"]
    weights = guarded["category_weights"]

    sustainable_weights = (
        trades["team_category_weights"][TEAM_KEY]
    )

    baselines = category_baselines(
        trades["player_values"]
    )

    results = []

    for player in analysis["skaters"]:
        if not eligible_ir_skater(
            player, ownership
        ):
            continue

        key = player["player_key"]
        games = player.get("games", 0)
        rates = extract_rates(player)

        if games <= 0 or rates is None:
            continue

        utility, score = research_score(
            rates, weights, games
        )

        record = history.get(key, {})

        profile = sustainable_profile(
            {
                **player,
                "rates": rates,
            },
            record,
            seasons,
            baselines,
            sustainable_weights,
        )

        history_required = not cache_valid(
            record, seasons
        )

        reasons = [
            "Recovery timeline unverified.",
            "Live Yahoo eligibility unverified.",
        ]

        if occupancy["available_slots"] <= 0:
            decision = "HOLD"
            reasons.append("No available IR slot.")

        elif history_required:
            decision = "RESEARCH REQUIRED"
            reasons.append(
                "Historical production not cached."
            )

        elif not profile["ranking_eligible"]:
            decision = "SPECULATIVE MONITOR"
            reasons.append(
                "Limited historical evidence."
            )

        else:
            decision = "MONITOR"

        if occupancy["active_vacancies"] <= 0:
            reasons.append(
                "Active roster full; direct-to-IR "
                "acquisition must be verified."
            )

        results.append({
            "player_key": key,
            "name": player["name"],
            "positions": player["positions"],
            "status": player["status"],
            "season_games": games,
            "current_utility": round(utility, 6),
            "research_score": round(score, 6),
            "current_rates": rates,
            "historical_collection_required":
                history_required,
            "sustainable_profile": profile,
            "recovery_timeline": None,
            "recovery_verified": False,
            "decision": decision,
            "reasons": reasons,
            "transaction_approved": False,
        })

    results.sort(
        key=lambda row: (
            row["research_score"],
            row["player_key"],
        ),
        reverse=True,
    )

    # Fixed research cohort: do not automatically
    # replenish the original five-player shortlist.
    research_cohort = results[:MAX_HISTORY_TARGETS]

    targets = [
        {
            "player_key": row["player_key"],
            "name": row["name"],
            "research_score": row["research_score"],
        }
        for row in research_cohort
        if row["historical_collection_required"]
    ]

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
    )

    injured_goalies = [
        {
            "player_key": player["player_key"],
            "name": player["name"],
            "status": player["status"],
            "decision": "GOALIE RESEARCH REQUIRED",
            "transaction_approved": False,
        }
        for player in analysis["goalies"]
        if player.get("available")
        and not player.get("my_player")
        and player["player_key"]
            not in ownership["ownership"]
        and player.get("status") in ("IR", "IR-LT")
        and "IR" in player.get("positions", [])
    ]

    return {
        "date": target_date,
        "generated_at": datetime.now(
            ZoneInfo("America/Toronto")
        ).isoformat(),
        "occupancy": occupancy,
        "activation_plan": (
            activation_plan(occupancy)
            if occupancy["available_slots"] > 0
            else None
        ),
        "candidates_evaluated": len(results),
        "research_rankings": results[:MAX_DISPLAY],
        "sustainable_rankings":
            sustainable_rankings[:MAX_DISPLAY],
        "historical_collection_targets": targets,
        "injured_goalies": injured_goalies,
        "roster_decision": "HOLD",
        "automatic_transactions": False,
        "limitations": [
            "Recovery timelines are unverified.",
            "Historical blocks remain unavailable.",
            "Historical valuation is conditional "
            "on healthy production.",
            "No future recovery date is assumed.",
            "Direct-to-IR acquisition is unverified.",
            "Goalies require separate valuation.",
            "No automatic Yahoo transactions.",
        ],
    }


def main():
    with refresh_lock():
        load_valid_trade_analysis()

        guarded = read_json(
            "guarded_transactions.json"
        )

        target_date = guarded["date"]

        before = fingerprints(target_date)

        ownership = read_json(
            "collection_validation.json"
        )

        validate_ownership_source(ownership)

        daily = read_json(
            f"gm_daily_{target_date}.json"
        )

        occupancy = assess_ir_capacity(
            daily,
            load_roster_capacity(),
        )

        result = build_analysis(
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

        if fingerprints(target_date) != before:
            raise RuntimeError(
                "IR analysis inputs changed."
            )

        result["source_hashes"] = before

        save_json("ir_intelligence.json", result)

    print("=" * 70)
    print("SUSTAINABLE IR INTELLIGENCE")
    print("=" * 70)

    print(
        "Candidates evaluated:",
        result["candidates_evaluated"],
    )

    print("\nROSTER OCCUPANCY")
    print(json.dumps(
        result["occupancy"], indent=2
    ))

    print("\nIR RESEARCH RANKINGS")

    for index, row in enumerate(
        result["research_rankings"], 1
    ):
        print(
            f"{index:2}. {row['name']:25}"
            f" Score: {row['research_score']:.3f}"
            f" | {row['decision']}"
        )

    print("\nSUSTAINABLE IR RANKINGS")

    for index, row in enumerate(
        result["sustainable_rankings"], 1
    ):
        profile = row["sustainable_profile"]

        print(
            f"{index:2}. {row['name']:25}"
            f" Balanced: "
            f"{profile['balanced_utility']:+.3f}"
            f" Minimum: "
            f"{profile['minimum_utility']:+.3f}"
        )

    print("\nHISTORICAL COLLECTION TARGETS")

    for row in result[
        "historical_collection_targets"
    ]:
        print(row["name"])

    print("\nINJURED GOALIES")

    for row in result["injured_goalies"]:
        print(row["name"], "|", row["decision"])

    print("\nACTIVATION PLAN")
    print(json.dumps(
        result["activation_plan"], indent=2
    ))

    print("\nFINAL ROSTER DECISION")
    print(result["roster_decision"])

    print("\nSaved: data/ir_intelligence.json")
    print("No external API requests performed.")
    print("No Yahoo transactions performed.")


if __name__ == "__main__":
    main()
