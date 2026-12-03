"""Multi-season player valuation and historical trade safeguards."""

import hashlib
import json
import math
import os
import tempfile

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from config import TEAM_KEY

from analysis.trades.trade_intelligence import (
    CATEGORIES,
    category_baselines,
    validate_ownership_source,
    team_value,
    MIN_FAIR_VALUE_RATIO,
    MAX_FAIR_VALUE_RATIO,
    MIN_MY_GAIN,
    MIN_PARTNER_GAIN,
)

from collectors.nhl.historical_intelligence import previous_seasons
from infrastructure.refresh_safety import refresh_lock


BASE_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = BASE_DIR / "data"

MODELS = {
    "current_emphasis": (0.70, 0.20, 0.10),
    "balanced": (0.50, 0.30, 0.20),
    "historical_emphasis": (0.30, 0.40, 0.30),
}

MIN_HISTORICAL_GAMES = 20
CURRENT_SAMPLE_TARGET = 30
HISTORICAL_SAMPLE_TARGET = 60

INPUTS = (
    "collection_validation.json",
    "trade_analysis.json",
    "historical_intelligence.json",
    "player_intelligence.json",
)


def load_json(filename):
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


def numeric(value):
    try:
        result = float(value)

        return result if math.isfinite(result) else None

    except (TypeError, ValueError):
        return None


def historical_confidence(record, seasons):
    if not record:
        return "MISSING"

    available = []
    unresolved = False

    for season in seasons:
        row = record.get("seasons", {}).get(season, {})

        if row.get("status") == "MULTI_TEAM_REVIEW":
            unresolved = True

        games = numeric(row.get("games"))

        if (
            row.get("status") == "AVAILABLE"
            and games is not None
            and games >= MIN_HISTORICAL_GAMES
            and all(
                numeric(row.get("rates", {}).get(c))
                is not None
                for c in CATEGORIES
                if c != "blocks"
            )
        ):
            available.append(games)

    if unresolved:
        return "PARTIAL"

    if len(available) == 2 and sum(available) >= 100:
        return "HIGH"

    if available:
        return "MODERATE"

    return "LOW"


def blend_category(
    player,
    history,
    seasons,
    category,
    weights,
):
    current = numeric(
        player["rates"].get(category)
    )

    if current is None:
        raise ValueError(
            f"Missing current rate: {category}"
        )

    # Historical blocks are not available.
    if category == "blocks":
        return current, {
            "current": 1.0,
            "previous": 0.0,
            "second_previous": 0.0,
        }

    current_games = numeric(player["games"])

    if current_games is None or current_games <= 0:
        raise ValueError("Invalid current games.")

    evidence = [
        (
            "current",
            current,
            weights[0] * min(
                1.0,
                current_games / CURRENT_SAMPLE_TARGET,
            ),
        )
    ]

    records = history.get("seasons", {})

    for index, season in enumerate(seasons):
        row = records.get(season, {})

        if row.get("status") != "AVAILABLE":
            continue

        games = numeric(row.get("games"))
        rate = numeric(
            row.get("rates", {}).get(category)
        )

        if (
            games is None
            or games < MIN_HISTORICAL_GAMES
            or rate is None
        ):
            continue

        label = (
            "previous"
            if index == 0
            else "second_previous"
        )

        weight = weights[index + 1] * min(
            1.0,
            games / HISTORICAL_SAMPLE_TARGET,
        )

        evidence.append((label, rate, weight))

    total_weight = sum(
        weight for _, _, weight in evidence
    )

    blended = sum(
        rate * weight
        for _, rate, weight in evidence
    ) / total_weight

    effective_weights = {
        "current": 0.0,
        "previous": 0.0,
        "second_previous": 0.0,
    }

    for label, _, weight in evidence:
        effective_weights[label] = round(
            weight / total_weight, 6
        )

    return blended, effective_weights


def value_player(
    player,
    history,
    seasons,
    baselines,
    weights,
):
    result = dict(player)

    blended = {}
    standardized = {}
    effective_weights = {}

    for category in CATEGORIES:
        rate, evidence = blend_category(
            player,
            history,
            seasons,
            category,
            weights,
        )

        blended[category] = rate
        effective_weights[category] = evidence

        baseline = baselines[category]

        standardized[category] = (
            rate - baseline["center"]
        ) / baseline["scale"]

    average = (
        sum(standardized.values())
        / len(CATEGORIES)
    )

    result.update({
        "adjusted_rates": blended,
        "category_values": standardized,
        "general_value": math.exp(
            max(-3.0, min(3.0, average))
        ),
        "effective_weights": effective_weights,
        "historical_confidence":
            historical_confidence(history, seasons),
    })

    return result


def evaluate_model(
    trade,
    outgoing,
    incoming,
    my_weights,
    partner_weights,
):
    fairness = (
        incoming["general_value"]
        / outgoing["general_value"]
    )

    my_gain = (
        team_value(incoming, my_weights)
        - team_value(outgoing, my_weights)
    )

    partner_gain = (
        team_value(outgoing, partner_weights)
        - team_value(incoming, partner_weights)
    )

    changes = {
        category: round(
            incoming["adjusted_rates"][category]
            - outgoing["adjusted_rates"][category],
            6,
        )
        for category in CATEGORIES
    }

    passed = (
        MIN_FAIR_VALUE_RATIO
        <= fairness
        <= MAX_FAIR_VALUE_RATIO
        and my_gain >= MIN_MY_GAIN
        and partner_gain >= MIN_PARTNER_GAIN
    )

    return {
        "fair_value_ratio": round(fairness, 6),
        "my_utility_gain": round(my_gain, 6),
        "partner_utility_gain": round(
            partner_gain, 6
        ),
        "category_changes_per_game": changes,
        "passed": passed,
    }


def evaluate_candidate(
    trade,
    players,
    history,
    seasons,
    baselines,
    team_weights,
):
    outgoing = players[trade["offer_key"]]
    incoming = players[trade["request_key"]]

    outgoing_history = history.get(
        outgoing["player_key"], {}
    )

    incoming_history = history.get(
        incoming["player_key"], {}
    )

    outgoing_confidence = historical_confidence(
        outgoing_history, seasons
    )

    incoming_confidence = historical_confidence(
        incoming_history, seasons
    )

    models = {}

    for model, weights in MODELS.items():
        offer = value_player(
            outgoing,
            outgoing_history,
            seasons,
            baselines,
            weights,
        )

        request = value_player(
            incoming,
            incoming_history,
            seasons,
            baselines,
            weights,
        )

        models[model] = evaluate_model(
            trade,
            offer,
            request,
            team_weights[TEAM_KEY],
            team_weights[trade["partner_key"]],
        )

    passed_count = sum(
        model["passed"]
        for model in models.values()
    )

    minimum_fairness = min(
        model["fair_value_ratio"]
        for model in models.values()
    )

    minimum_gain = min(
        model["my_utility_gain"]
        for model in models.values()
    )

    reasons = []

    if minimum_fairness < MIN_FAIR_VALUE_RATIO:
        reasons.append(
            "Historical valuation indicates "
            "insufficient return."
        )

    if minimum_gain < 0:
        reasons.append(
            "At least one historical model "
            "reduces your category utility."
        )

    if passed_count < len(MODELS):
        reasons.append(
            "Trade does not pass all "
            "historical valuation models."
        )

    confidence = (
        outgoing_confidence,
        incoming_confidence,
    )

    if any(
        level in ("MISSING", "LOW", "PARTIAL")
        for level in confidence
    ):
        reasons.append(
            "Incomplete historical evidence."
        )

    if "MODERATE" in confidence:
        reasons.append(
            "Limited historical sample."
        )

    if (
        minimum_fairness < MIN_FAIR_VALUE_RATIO
        or minimum_gain < 0
        or passed_count == 0
    ):
        decision = "HOLD"

    elif (
        passed_count == len(MODELS)
        and confidence == ("HIGH", "HIGH")
    ):
        decision = "SUSTAINABLE TRADE REVIEW"

    else:
        decision = "CAUTION - TRADE REVIEW"

    return {
        **trade,
        "original_decision": trade["decision"],
        "offer_confidence": outgoing_confidence,
        "request_confidence": incoming_confidence,
        "models": models,
        "models_passed": passed_count,
        "minimum_fair_value_ratio":
            minimum_fairness,
        "minimum_my_utility_gain": minimum_gain,
        "balanced_utility_gain":
            models["balanced"]["my_utility_gain"],
        "decision": decision,
        "reasons": reasons,
    }


def build_analysis(trades, history, seasons):
    players = {
        player["player_key"]: player
        for player in trades["player_values"]
    }

    # Freeze the original season-rate baseline.
    # Do not mix historical and unadjusted players
    # when constructing comparison scales.
    baselines = category_baselines(
        list(players.values())
    )

    results = []

    for trade in trades["trades"]:
        results.append(
            evaluate_candidate(
                trade,
                players,
                history,
                seasons,
                baselines,
                trades["team_category_weights"],
            )
        )

    priority = {
        "SUSTAINABLE TRADE REVIEW": 2,
        "CAUTION - TRADE REVIEW": 1,
        "HOLD": 0,
    }

    results.sort(
        key=lambda row: (
            priority[row["decision"]],
            row["models_passed"],
            row["minimum_my_utility_gain"],
            row["balanced_utility_gain"],
        ),
        reverse=True,
    )

    roster_values = []

    for player in players.values():
        if not player["my_player"]:
            continue

        record = history.get(
            player["player_key"], {}
        )

        valued = value_player(
            player,
            record,
            seasons,
            baselines,
            MODELS["balanced"],
        )

        roster_values.append({
            "name": player["name"],
            "player_key": player["player_key"],
            "original_value": player["general_value"],
            "sustainable_value": valued["general_value"],
            "confidence":
                valued["historical_confidence"],
            "rates": valued["adjusted_rates"],
            "effective_weights":
                valued["effective_weights"],
        })

    roster_values.sort(
        key=lambda row: row["sustainable_value"],
        reverse=True,
    )

    return {
        "generated_at": datetime.now(
            ZoneInfo("America/Toronto")
        ).isoformat(),
        "historical_seasons": seasons,
        "models": MODELS,
        "trades_evaluated": len(results),
        "model_evaluations": len(results) * len(MODELS),
        "roster_values": roster_values,
        "results": results,
        "decision": (
            "REVIEW POTENTIAL TRADES"
            if any(
                row["decision"] != "HOLD"
                for row in results
            )
            else "HOLD"
        ),
        "limitations": [
            "Historical production is not a forecast.",
            "Model weights are heuristic.",
            "Historical blocks are unavailable.",
            "Current blocks rates are retained.",
            "Unresolved multi-team seasons are excluded.",
            "Only previously screened trades are evaluated.",
            "Current and historical roles may differ.",
            "Ownership requires live verification.",
            "No automatic Yahoo transactions.",
        ],
    }


def save_result(result):
    path = DATA_DIR / "sustainable_valuation.json"

    fd, temporary = tempfile.mkstemp(
        prefix=".valuation-",
        suffix=".tmp",
        dir=DATA_DIR,
    )

    try:
        with os.fdopen(fd, "w") as handle:
            json.dump(
                result,
                handle,
                indent=2,
                allow_nan=False,
            )

        os.chmod(temporary, 0o600)
        os.replace(temporary, path)

    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def main():
    with refresh_lock():
        before = fingerprints()

        ownership = load_json(
            "collection_validation.json"
        )

        validate_ownership_source(ownership)

        trades = load_json("trade_analysis.json")

        if (
            trades["ownership_source_hashes"]
            != ownership["source_hashes"]
        ):
            raise RuntimeError(
                "Trade analysis is outdated."
            )

        historical = load_json(
            "historical_intelligence.json"
        )

        intelligence = load_json(
            "player_intelligence.json"
        )

        seasons = previous_seasons(
            intelligence["season"]
        )

        result = build_analysis(
            trades,
            historical["players"],
            seasons,
        )

        validate_ownership_source(ownership)

        if before != fingerprints():
            raise RuntimeError(
                "Source files changed during analysis."
            )

        result["source_hashes"] = before

        save_result(result)

    print("=" * 70)
    print("SUSTAINABLE PLAYER VALUATION")
    print("=" * 70)

    print("Trades evaluated:", result["trades_evaluated"])
    print("Model evaluations:", result["model_evaluations"])

    print("\nYOUR ROSTER")

    for player in result["roster_values"]:
        print(
            f"{player['name']:25}"
            f" Original: {player['original_value']:.3f}"
            f" Sustainable: {player['sustainable_value']:.3f}"
            f" Confidence: {player['confidence']}"
        )

    print("\nHISTORICALLY VALIDATED TRADES")

    for trade in result["results"]:
        print("\n" + "-" * 65)

        print("OFFER:", trade["offer"])
        print("REQUEST:", trade["request"])
        print("PARTNER:", trade["partner"])

        print(
            "Historical confidence:",
            trade["offer_confidence"],
            "/",
            trade["request_confidence"],
        )

        for name, model in trade["models"].items():
            print(
                f"{name:22}"
                f" Fairness: {model['fair_value_ratio']:.3f}"
                f" Your gain: {model['my_utility_gain']:+.3f}"
                f" Partner: {model['partner_utility_gain']:+.3f}"
                f" Pass: {model['passed']}"
            )

        print("Models passed:", trade["models_passed"])
        print("Decision:", trade["decision"])

        for reason in trade["reasons"]:
            print("Risk:", reason)

    print("\nFINAL TRADE DECISION")
    print(result["decision"])

    print("\nSaved: data/sustainable_valuation.json")
    print("No external API requests performed.")
    print("No Yahoo transactions performed.")


if __name__ == "__main__":
    main()
