"""Historical waiver valuation and permanent roster safeguards."""

import json
import hashlib
from collections import Counter
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from config import TEAM_KEY

from analysis.trades.trade_intelligence import (
    extract_rates,
    category_baselines,
    team_value,
    preserves_coverage,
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

from analysis.trades.transaction_guard import protected_players
from analysis.trades.trade_impact import save_json
from infrastructure.refresh_safety import refresh_lock


DATA_DIR = Path(__file__).resolve().parents[2] / "data"

MIN_CURRENT_GAMES = 20
MIN_VALUE_RATIO = 1.15
MIN_CATEGORY_GAIN = 0.10
DYNAMIC_CORE_COUNT = 5
MAX_HISTORY_TARGETS = 10

INPUTS = (
    "player_analysis.json",
    "player_intelligence.json",
    "historical_intelligence.json",
    "guarded_transactions.json",
    "player_projections.json",
    "roster_simulation.json",
    "collection_validation.json",
    "trade_analysis.json",
    "games_usage.json",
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


def prepare_players(analysis):
    players = {}

    for player in analysis["skaters"]:
        rates = extract_rates(player)

        if rates is None:
            continue

        if player.get("games", 0) <= 0:
            continue

        players[player["player_key"]] = {
            **player,
            "rates": rates,
        }

    return players


def build_protection(
    roster,
    history,
    seasons,
    baselines,
    weights,
):
    persistent = protected_players(roster, weights)

    protected = {
        key: ["Persistent core protection"]
        for key in persistent
    }

    ranked = []

    for player in roster:
        key = player["player_key"]

        if player.get("undroppable") or player.get("keeper"):
            protected.setdefault(key, []).append(
                "Yahoo undroppable or keeper flag"
            )

        record = history.get(key, {})

        valued = value_player(
            player,
            record,
            seasons,
            baselines,
            MODELS["balanced"],
        )

        ranked.append({
            "player_key": key,
            "name": player["name"],
            "value": valued["general_value"],
            "confidence": valued["historical_confidence"],
        })

    ranked.sort(
        key=lambda row: row["value"],
        reverse=True,
    )

    for row in ranked[:DYNAMIC_CORE_COUNT]:
        protected.setdefault(
            row["player_key"], []
        ).append("Dynamic sustainable core protection")

    return protected, ranked


def evaluate_models(
    incoming,
    outgoing,
    history,
    seasons,
    baselines,
    weights,
):
    results = {}

    for name, model_weights in MODELS.items():
        add = value_player(
            incoming,
            history.get(incoming["player_key"], {}),
            seasons,
            baselines,
            model_weights,
        )

        drop = value_player(
            outgoing,
            history.get(outgoing["player_key"], {}),
            seasons,
            baselines,
            model_weights,
        )

        ratio = (
            add["general_value"]
            / drop["general_value"]
        )

        gain = (
            team_value(add, weights)
            - team_value(drop, weights)
        )

        changes = {
            category: (
                add["adjusted_rates"][category]
                - drop["adjusted_rates"][category]
            )
            for category in add["adjusted_rates"]
        }

        results[name] = {
            "value_ratio": round(ratio, 6),
            "category_utility_gain": round(gain, 6),
            "category_changes_per_game": changes,
            "passed": (
                ratio >= MIN_VALUE_RATIO
                and gain >= MIN_CATEGORY_GAIN
            ),
        }

    return results


def evaluate_candidate(
    candidate,
    players,
    roster,
    protected,
    history,
    seasons,
    baselines,
    weights,
    caps_enforced,
):
    add_key = candidate["add_key"]
    drop_key = candidate["drop_key"]

    result = {
        **candidate,
        "original_decision": candidate["decision"],
        "decision": "HOLD",
        "historical_reasons": [],
        "models": {},
        "models_passed": 0,
        "history_required": [],
    }

    reasons = result["historical_reasons"]

    incoming = players.get(add_key)
    outgoing = players.get(drop_key)

    if incoming is None or outgoing is None:
        reasons.append("Missing current-season rates.")
        return result

    if (
        not incoming.get("available")
        or not incoming.get("healthy")
        or incoming.get("my_player")
        or not outgoing.get("my_player")
    ):
        reasons.append("Ownership or eligibility mismatch.")
        return result

    if drop_key in protected:
        result["decision"] = "PROTECT / TRADE REVIEW"
        reasons.extend(protected[drop_key])
        return result

    if candidate["decision"] in (
        "HOLD",
        "PROTECT / TRADE REVIEW",
    ):
        result["decision"] = candidate["decision"]
        reasons.append("Existing transaction guard rejected move.")
        return result

    if not caps_enforced:
        reasons.append("Season games caps not enforced.")
        return result

    if not preserves_coverage(
        roster, outgoing, incoming
    ):
        reasons.append("Transaction reduces positional coverage.")
        return result

    add_history = history.get(add_key, {})
    drop_history = history.get(drop_key, {})

    result["incoming_history_confidence"] = (
        historical_confidence(add_history, seasons)
    )

    result["outgoing_history_confidence"] = (
        historical_confidence(drop_history, seasons)
    )

    for key, record in (
        (add_key, add_history),
        (drop_key, drop_history),
    ):
        if not cache_valid(record, seasons):
            result["history_required"].append(key)

    if result["history_required"]:
        result["decision"] = "INSUFFICIENT EVIDENCE"
        reasons.append("Comparable historical data required.")
        return result

    if (
        result["incoming_history_confidence"] != "HIGH"
        or result["outgoing_history_confidence"] != "HIGH"
    ):
        result["decision"] = "INSUFFICIENT EVIDENCE"
        reasons.append("Limited or incomplete historical sample.")
        return result

    if (
        incoming["games"] < MIN_CURRENT_GAMES
        or outgoing["games"] < MIN_CURRENT_GAMES
    ):
        result["decision"] = "INSUFFICIENT EVIDENCE"
        reasons.append("Current-season sample is too small.")
        return result

    models = evaluate_models(
        incoming,
        outgoing,
        history,
        seasons,
        baselines,
        weights,
    )

    result["models"] = models

    result["models_passed"] = sum(
        model["passed"]
        for model in models.values()
    )

    result["minimum_value_ratio"] = min(
        model["value_ratio"]
        for model in models.values()
    )

    result["minimum_category_gain"] = min(
        model["category_utility_gain"]
        for model in models.values()
    )

    if result["models_passed"] != len(MODELS):
        reasons.append(
            "Sustainable improvement does not pass every model."
        )

        if candidate["starts_gained"] > 0:
            reasons.append(
                "Schedule benefit is not a permanent upgrade."
            )

        return result

    # Preserve important categories conservatively.
    for category in ("goals", "shots", "ppp", "blocks"):
        current_rate = outgoing["rates"][category]

        if current_rate <= 0:
            continue

        if any(
            model["category_changes_per_game"][category]
            < -0.20 * current_rate
            for model in models.values()
        ):
            reasons.append(
                f"Material deterioration in {category}."
            )
            return result

    if candidate["decision"] != "PRIORITY REVIEW":
        result["decision"] = "CAUTION - WAIVER REVIEW"
        reasons.append(
            "Historical improvement found, but existing "
            "short-term safeguards are not fully satisfied."
        )
        return result

    result["decision"] = "PERMANENT UPGRADE REVIEW"

    reasons.append(
        "All historical models and existing safeguards passed."
    )

    return result


def collection_shortlist(results, players):
    targets = {}

    for row in results:
        if row["decision"] != "INSUFFICIENT EVIDENCE":
            continue

        if row["fourteen_day_utility_gain"] <= 0:
            continue

        for key in row["history_required"]:
            player = players[key]

            if player["games"] < MIN_CURRENT_GAMES:
                continue

            score = row["fourteen_day_utility_gain"]

            previous = targets.get(key)

            if previous is None or score > previous["priority"]:
                targets[key] = {
                    "player_key": key,
                    "name": player["name"],
                    "priority": score,
                    "current_games": player["games"],
                    "my_player": player.get("my_player", False),
                    "example_add": row["add"],
                    "example_drop": row["drop"],
                }

    return sorted(
        targets.values(),
        key=lambda row: row["priority"],
        reverse=True,
    )[:MAX_HISTORY_TARGETS]


def build_analysis(
    analysis,
    guarded,
    historical,
    intelligence,
    trades,
):
    players = prepare_players(analysis)

    roster = [
        player for player in players.values()
        if player.get("my_player")
    ]

    expected = {
        player["player_key"]
        for player in analysis["skaters"]
        if player.get("my_player")
    }

    if {p["player_key"] for p in roster} != expected:
        raise RuntimeError("Incomplete roster valuation.")

    seasons = previous_seasons(
        intelligence["season"]
    )

    history = historical["players"]

    # Reuse the same comparison scales as trade valuation.
    baselines = category_baselines(
        trades["player_values"]
    )

    weights = trades["team_category_weights"][TEAM_KEY]

    protected, ranked = build_protection(
        roster,
        history,
        seasons,
        baselines,
        weights,
    )

    results = [
        evaluate_candidate(
            candidate,
            players,
            roster,
            protected,
            history,
            seasons,
            baselines,
            weights,
            guarded["caps_enforced"],
        )
        for candidate in guarded["all_candidates"]
    ]

    priority = [
        row for row in results
        if row["decision"] == "PERMANENT UPGRADE REVIEW"
    ]

    priority.sort(
        key=lambda row: (
            row["minimum_category_gain"],
            row["minimum_value_ratio"],
        ),
        reverse=True,
    )

    return {
        "date": guarded["date"],
        "generated_at": datetime.now(
            ZoneInfo("America/Toronto")
        ).isoformat(),
        "historical_seasons": seasons,
        "caps_enforced": guarded["caps_enforced"],
        "roster_values": ranked,
        "protected_players": [
            {
                "player_key": key,
                "name": players[key]["name"],
                "reasons": reasons,
            }
            for key, reasons in protected.items()
        ],
        "candidates_evaluated": len(results),
        "decision_counts": dict(Counter(
            row["decision"] for row in results
        )),
        "priority_candidates": priority[:3],
        "historical_collection_targets":
            collection_shortlist(results, players),
        "all_candidates": results,
        "roster_decision": (
            "REVIEW POTENTIAL UPGRADES"
            if priority else "HOLD"
        ),
        "automatic_transactions": False,
        "limitations": [
            "Historical weights are heuristic.",
            "Historical blocks are unavailable.",
            "Current blocks rates are retained.",
            "Cached ownership requires live verification.",
            "Streaming slots require explicit designation.",
            "No automatic Yahoo transactions.",
        ],
    }


def main():
    with refresh_lock():
        before = fingerprints()

        ownership = read_json("collection_validation.json")
        validate_ownership_source(ownership)

        trades = read_json("trade_analysis.json")

        if (
            trades["ownership_source_hashes"]
            != ownership["source_hashes"]
        ):
            raise RuntimeError("Trade ownership data is outdated.")

        guarded = read_json("guarded_transactions.json")
        projections = read_json("player_projections.json")
        simulation = read_json("roster_simulation.json")

        if len({
            guarded["date"],
            projections["date"],
            simulation["date"],
        }) != 1:
            raise RuntimeError("Analysis dates differ.")

        result = build_analysis(
            read_json("player_analysis.json"),
            guarded,
            read_json("historical_intelligence.json"),
            read_json("player_intelligence.json"),
            trades,
        )

        validate_ownership_source(ownership)

        if fingerprints() != before:
            raise RuntimeError("Source files changed during analysis.")

        result["source_hashes"] = before

        save_json("sustainable_waivers.json", result)

    print("=" * 70)
    print("SUSTAINABLE WAIVER INTELLIGENCE")
    print("=" * 70)

    print("Candidates evaluated:", result["candidates_evaluated"])
    print("Season caps enforced:", result["caps_enforced"])

    print("\nPROTECTED PLAYERS")

    for player in result["protected_players"]:
        print(player["name"], "|", "; ".join(player["reasons"]))

    print("\nDECISION COUNTS")

    for decision, count in result["decision_counts"].items():
        print(decision, ":", count)

    print("\nHISTORICAL COLLECTION SHORTLIST")

    for player in result["historical_collection_targets"]:
        print(
            player["name"],
            "| GP:", player["current_games"],
            "| Priority:", player["priority"],
            "| Example:",
            player["example_add"],
            "/",
            player["example_drop"],
        )

    print("\nPERMANENT UPGRADE CANDIDATES")

    for row in result["priority_candidates"]:
        print(
            "ADD", row["add"],
            "/ DROP", row["drop"],
            "| Models:", row["models_passed"],
            "| Minimum value ratio:",
            row["minimum_value_ratio"],
        )

    print("\nFINAL ROSTER DECISION")
    print(result["roster_decision"])

    print("\nSaved: data/sustainable_waivers.json")
    print("No external API requests performed.")
    print("No Yahoo transactions performed.")


if __name__ == "__main__":
    main()
