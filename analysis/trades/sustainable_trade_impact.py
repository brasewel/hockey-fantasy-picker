"""Historically adjusted championship trade sensitivity analysis."""

import hashlib
import json

from copy import deepcopy
from datetime import datetime
from itertools import product
from zoneinfo import ZoneInfo

from config import TEAM_KEY
from analysis.championship.games_limits import load_games_usage
from infrastructure.refresh_safety import refresh_lock
from analysis.championship.season_forecast import build_forecast
from analysis.trades.trade_intelligence import validate_ownership_source

from analysis.trades.trade_impact import (
    load_json,
    save_json,
    build_baseline,
    evaluate_scenario,
    GAME_SCENARIOS,
    COMPETITOR_SCENARIOS,
)

from analysis.trades.sustainable_valuation import fingerprints


PRODUCTION_CASES = {
    "conservative": (0.75, 1.0),
    "neutral": (1.0, 1.0),
    "favorable": (1.25, 1.0),
    "zero_impact": (1.0, 0.0),
    "adverse_reversal": (1.0, -0.5),
}



def impact_fingerprints():
    """Fingerprint all direct championship analysis inputs."""

    from pathlib import Path

    data_dir = Path(__file__).resolve().parents[2] / "data"

    filenames = (
        "league_analysis.json",
        "games_usage.json",
        "sustainable_valuation.json",
    )

    from analysis.championship.daily_standings import scoreboard_fingerprint
    return {
        **scoreboard_fingerprint(data_dir),
        **{name: hashlib.sha256((data_dir / name).read_bytes()).hexdigest() for name in filenames},
    }


def adjusted_trade(trade, model, multiplier):
    result = deepcopy(trade)

    rates = trade["models"][model][
        "category_changes_per_game"
    ]

    result["category_changes_per_game"] = {
        category: rate * multiplier
        for category, rate in rates.items()
    }

    return result


def summarize(trade, scenarios):
    neutral = [
        s for s in scenarios
        if s["production_assumption"] == "neutral"
    ]

    conservative = [
        s for s in scenarios
        if s["production_assumption"] == "conservative"
    ]

    adverse = [
        s for s in scenarios
        if s["production_assumption"] == "adverse_reversal"
    ]

    normal = [
        s for s in scenarios
        if s["production_assumption"] in (
            "conservative", "neutral", "favorable"
        )
    ]

    neutral_gain = sum(
        s["my_roto_gain"] for s in neutral
    ) / len(neutral)

    neutral_margin = sum(
        s["margin_change"] for s in neutral
    ) / len(neutral)

    worst_normal = min(
        s["my_roto_gain"] for s in normal
    )

    worst_conservative_margin = min(
        s["margin_change"] for s in conservative
    )

    worst_adverse = min(
        s["my_roto_gain"] for s in adverse
    )

    worst_adverse_margin = min(
        s["margin_change"] for s in adverse
    )

    protected_loss = max(
        -sum(s["protected_category_losses"].values())
        for s in normal
    )

    rank_regression = any(
        s["projected_rank"] > s["baseline_rank"]
        for s in normal
    )

    reasons = list(trade.get("reasons", []))

    if worst_normal < 0:
        reasons.append(
            "Negative roto impact in a normal scenario."
        )

    if worst_conservative_margin < 0:
        reasons.append(
            "Championship margin can deteriorate."
        )

    if worst_adverse < -2:
        reasons.append(
            "Material downside under adverse reversal."
        )

    if protected_loss > 1:
        reasons.append(
            "Potential loss of protected category points."
        )

    if rank_regression:
        reasons.append(
            "Projected rank deteriorates in a normal scenario."
        )

    if (
        neutral_gain <= 0
        or neutral_margin <= 0
        or worst_normal < 0
        or worst_conservative_margin < 0
        or protected_loss > 1
        or rank_regression
    ):
        decision = "HOLD"

    elif (
        trade["decision"] == "SUSTAINABLE TRADE REVIEW"
        and neutral_gain >= 1
        and neutral_margin >= 1
        and worst_adverse >= -2
        and worst_adverse_margin >= -3
    ):
        decision = "PRIORITY MANUAL REVIEW"

    else:
        decision = "CAUTION - MANUAL REVIEW"

    return {
        "offer": trade["offer"],
        "offer_key": trade["offer_key"],
        "request": trade["request"],
        "request_key": trade["request_key"],
        "partner": trade["partner"],
        "partner_key": trade["partner_key"],
        "valuation_decision": trade["decision"],
        "models_passed": trade["models_passed"],
        "offer_confidence": trade["offer_confidence"],
        "request_confidence": trade["request_confidence"],
        "average_neutral_roto_gain": round(
            neutral_gain, 3
        ),
        "average_neutral_margin_change": round(
            neutral_margin, 3
        ),
        "worst_normal_roto_gain": worst_normal,
        "worst_conservative_margin_change":
            worst_conservative_margin,
        "worst_adverse_roto_gain": worst_adverse,
        "worst_adverse_margin_change":
            worst_adverse_margin,
        "worst_protected_category_loss": protected_loss,
        "rank_regression": rank_regression,
        "scenario_count": len(scenarios),
        "decision": decision,
        "reasons": reasons,
        "scenarios": scenarios,
    }


def build_analysis(valuation, standings, forecast):
    baselines = {
        assumption: build_baseline(
            standings,
            forecast,
            assumption,
            TEAM_KEY,
        )
        for assumption in COMPETITOR_SCENARIOS
    }

    results = []
    excluded = []

    for trade in valuation["results"]:
        if trade["decision"] == "HOLD":
            excluded.append({
                "offer": trade["offer"],
                "request": trade["request"],
                "decision": "HOLD",
                "reasons": trade.get("reasons", []),
            })
            continue

        scenarios = []

        for model, competitor, games, quality in product(
            trade["models"],
            COMPETITOR_SCENARIOS,
            GAME_SCENARIOS,
            PRODUCTION_CASES,
        ):
            factor, multiplier = PRODUCTION_CASES[quality]

            candidate = adjusted_trade(
                trade, model, multiplier
            )

            result = evaluate_scenario(
                baselines[competitor],
                candidate,
                games,
                quality,
                factor,
                competitor,
                TEAM_KEY,
            )

            result["valuation_model"] = model

            if quality == "zero_impact":
                if (
                    result["my_roto_gain"] != 0
                    or result["partner_roto_gain"] != 0
                    or result["margin_change"] != 0
                ):
                    raise RuntimeError(
                        "Zero-impact scenario changed standings."
                    )

            scenarios.append(result)

        results.append(
            summarize(trade, scenarios)
        )

    priority = {
        "PRIORITY MANUAL REVIEW": 2,
        "CAUTION - MANUAL REVIEW": 1,
        "HOLD": 0,
    }

    results.sort(
        key=lambda row: (
            priority[row["decision"]],
            row["worst_conservative_margin_change"],
            row["average_neutral_margin_change"],
            row["average_neutral_roto_gain"],
        ),
        reverse=True,
    )

    return {
        "generated_at": datetime.now(
            ZoneInfo("America/Toronto")
        ).isoformat(),
        "snapshot_date": forecast["snapshot_date"],
        "valuation_generated_at":
            valuation["generated_at"],
        "valuation_source_hashes":
            valuation["source_hashes"],
        "trades_evaluated": len(results),
        "trades_excluded": len(excluded),
        "scenario_count": sum(
            row["scenario_count"]
            for row in results
        ),
        "results": results,
        "excluded": excluded,
        "decision": (
            "REVIEW POTENTIAL TRADES"
            if any(
                row["decision"] != "HOLD"
                for row in results
            )
            else "HOLD"
        ),
        "limitations": [
            "Conditional scenarios, not probabilities.",
            "Historical rates are not calibrated forecasts.",
            "Effective appearances are hypothetical.",
            "Historical blocks remain unavailable.",
            "Adverse reversal is a heuristic stress test.",
            "Future schedules and injuries are not modeled.",
            "Verify live ownership before proposing trades.",
            "No automatic Yahoo transactions.",
        ],
    }


def main():
    with refresh_lock():
        before = fingerprints()
        impact_before = impact_fingerprints()

        ownership = load_json(
            "collection_validation.json"
        )

        validate_ownership_source(ownership)

        valuation = load_json(
            "sustainable_valuation.json"
        )

        if valuation["source_hashes"] != before:
            raise RuntimeError(
                "Sustainable valuation is outdated. "
                "Rebuild it before running trade impact."
            )

        from analysis.championship.daily_standings import analytical_league
        usage = load_games_usage()
        league = analytical_league(load_json, usage)

        forecast = build_forecast(
            league["standings"],
            usage,
        )

        result = build_analysis(
            valuation,
            league["standings"],
            forecast,
        )

        validate_ownership_source(ownership)

        if fingerprints() != before:
            raise RuntimeError(
                "Source data changed during analysis."
            )

        if impact_fingerprints() != impact_before:
            raise RuntimeError(
                "Championship inputs changed during analysis."
            )

        result["impact_source_hashes"] = impact_before

        save_json(
            "sustainable_trade_impact.json",
            result,
        )

    print("=" * 70)
    print("SUSTAINABLE TRADE CHAMPIONSHIP IMPACT")
    print("=" * 70)

    print("Trades evaluated:", result["trades_evaluated"])
    print("Trades excluded:", result["trades_excluded"])
    print("Scenarios evaluated:", result["scenario_count"])

    for trade in result["results"]:
        print("\n" + "-" * 65)

        print("OFFER:", trade["offer"])
        print("REQUEST:", trade["request"])
        print("PARTNER:", trade["partner"])

        for key in (
            "models_passed",
            "average_neutral_roto_gain",
            "average_neutral_margin_change",
            "worst_normal_roto_gain",
            "worst_conservative_margin_change",
            "worst_adverse_roto_gain",
            "worst_adverse_margin_change",
            "worst_protected_category_loss",
            "rank_regression",
            "scenario_count",
            "decision",
        ):
            print(
                key.replace("_", " ").title() + ":",
                trade[key],
            )

        for reason in trade["reasons"]:
            print("Risk:", reason)

    print("\nFINAL TRADE DECISION")
    print(result["decision"])

    print("\nSaved: data/sustainable_trade_impact.json")
    print("No external API requests performed.")
    print("No Yahoo transactions performed.")


if __name__ == "__main__":
    main()
