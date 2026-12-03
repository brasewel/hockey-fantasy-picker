"""Offline championship goalie sensitivity analysis."""

import json
import math

from copy import deepcopy
from itertools import product
from pathlib import Path

import analysis.goalies.goalie_championship as gc

from analysis.skaters.roster_opportunities import (
    goalie_workload,
    load_roster_capacity,
)

from analysis.championship.games_limits import remaining_games
from analysis.goalies.goalie_workload import build_probability_schedule


DATA = Path(__file__).resolve().parents[2] / "data"

POLICIES = (
    "ratio_protection",
    "balanced",
    "wins_emphasis",
)

PRODUCTION_SCENARIOS = {
    "conservative": (-0.10, 0.30, -0.010),
    "neutral": (0.0, 0.0, 0.0),
    "favorable": (0.10, -0.30, 0.010),
}

WORKLOAD_SCENARIOS = {
    "reduced": 0.75,
    "expected": 1.0,
    "increased": 1.25,
}

GOALIE_CATEGORIES = {
    "19": "wins",
    "23": "gaa",
    "26": "save_percentage",
    "27": "shutouts",
}


def read_json(filename):
    return json.loads(
        (DATA / filename).read_text()
    )


def clamp(value, minimum, maximum):
    return max(minimum, min(maximum, value))


def stress_profile(profile, scenario):
    """Change incoming goalie production assumptions."""

    result = deepcopy(profile)

    win_delta, gaa_delta, sv_delta = (
        PRODUCTION_SCENARIOS[scenario]
    )

    rates = result["rates"]

    rates["win_rate"] = clamp(
        rates["win_rate"] + win_delta,
        0.0,
        1.0,
    )

    rates["gaa"] = max(
        0.1,
        rates["gaa"] + gaa_delta,
    )

    rates["save_percentage"] = clamp(
        rates["save_percentage"] + sv_delta,
        0.001,
        0.999,
    )

    # Preserve baseline inferred minutes while
    # maintaining consistency between GAA and SV%.
    baseline = gc.goalie_rates(profile)

    goals_against = (
        rates["gaa"] * baseline["minutes"] / 60
    )

    result["shots_per_game"] = (
        goals_against
        / (1 - rates["save_percentage"])
    )

    gc.goalie_rates(result)

    return result


def stress_workload(row, scenario, target_date):
    """Adjust workload without exceeding schedule capacity."""

    result = deepcopy(row)

    _, unresolved = build_probability_schedule(
        [result], target_date
    )

    if unresolved:
        raise ValueError(
            "Incomplete incoming goalie workload."
        )

    from datetime import date, timedelta

    start = date.fromisoformat(target_date)

    dates = {
        (start + timedelta(days=i)).isoformat()
        for i in range(14)
    }

    scheduled = len(
        set(result["game_dates"]) & dates
    )

    estimated = result["estimated_starts_next_14"]

    result["estimated_starts_next_14"] = min(
        scheduled,
        estimated * WORKLOAD_SCENARIOS[scenario],
    )

    return result


def competitor_baselines(forecast):
    """Vary rival utilization, preserving our baseline."""

    scenarios = forecast["scenarios"]

    current = deepcopy(
        scenarios["current_pace"]["standings"]
    )

    full = deepcopy(
        scenarios["full_utilization"]["standings"]
    )

    current_keys = {
        team["team_key"] for team in current
    }

    full_keys = {
        team["team_key"] for team in full
    }

    if current_keys != full_keys:
        raise ValueError(
            "Competitor forecast teams differ."
        )

    if (
        len(current_keys) != len(current)
        or len(full_keys) != len(full)
    ):
        raise ValueError(
            "Duplicate forecast team."
        )

    mine = deepcopy(gc.find_team(current))

    mixed = [
        deepcopy(mine)
        if team["team_key"] == gc.TEAM_KEY
        else team
        for team in full
    ]

    return {
        "current_pace":
            gc.calculate_standings(current),

        "rivals_full_utilization":
            gc.calculate_standings(mixed),
    }


def category_changes(before, after):
    return {
        name: (
            after["roto_points"][stat]
            - before["roto_points"][stat]
        )
        for stat, name in GOALIE_CATEGORIES.items()
    }


def evaluate_delta(
    standings,
    delta,
    goalie_limit,
):
    before = gc.find_team(standings)

    projected = gc.apply_forecast_delta(
        standings,
        delta,
        goalie_limit,
    )

    after = gc.find_team(projected)

    changes = category_changes(before, after)

    return {
        "roto_gain": (
            after["total_roto_points"]
            - before["total_roto_points"]
        ),
        "margin_change": (
            gc.championship_margin(projected)
            - gc.championship_margin(standings)
        ),
        "projected_rank": after["rank"],
        "rank_regression":
            after["rank"] > before["rank"],
        "category_changes": changes,
        "ratio_point_loss": (
            max(0, -changes["gaa"])
            + max(0, -changes["save_percentage"])
        ),
        "projected_wins": after["stats"]["19"],
        "projected_gaa": after["stats"]["23"],
        "projected_sv": after["stats"]["26"],
    }


def summarize_candidate(scenarios):
    if not scenarios:
        raise ValueError("No valid scenarios.")

    neutral = [
        row for row in scenarios
        if row["production"] == "neutral"
        and row["workload"] == "expected"
    ]

    if not neutral:
        raise ValueError("Missing neutral scenarios.")

    return {
        "scenario_count": len(scenarios),

        "average_neutral_roto_gain": (
            sum(row["roto_gain"] for row in neutral)
            / len(neutral)
        ),

        "average_neutral_margin_change": (
            sum(row["margin_change"] for row in neutral)
            / len(neutral)
        ),

        "worst_roto_gain": min(
            row["roto_gain"] for row in scenarios
        ),

        "best_roto_gain": max(
            row["roto_gain"] for row in scenarios
        ),

        "worst_margin_change": min(
            row["margin_change"] for row in scenarios
        ),

        "best_margin_change": max(
            row["margin_change"] for row in scenarios
        ),

        "worst_ratio_point_loss": max(
            row["ratio_point_loss"]
            for row in scenarios
        ),

        "rank_regression": any(
            row["rank_regression"]
            for row in scenarios
        ),

        "positive_scenarios": sum(
            row["margin_change"] > 0
            for row in scenarios
        ),

        "negative_scenarios": sum(
            row["margin_change"] < 0
            for row in scenarios
        ),
    }


def classify(summary, confidence):
    """Conservative review classification."""

    if (
        summary["worst_margin_change"] < 0
        or summary["worst_ratio_point_loss"] > 0
        or summary["rank_regression"]
    ):
        return "HOLD - DOWNSIDE RISK"

    if (
        summary["average_neutral_margin_change"] > 0
        and summary["worst_roto_gain"] >= 0
        and confidence == "HIGH"
    ):
        return "PRIORITY MANUAL REVIEW"

    if summary["best_margin_change"] > 0:
        return "MONITOR"

    return "HOLD"


def build_analysis(
    rows,
    acquisition,
    forecast,
    target_date,
    remaining,
    slots,
    goalie_limit,
):
    roster = [
        row for row in rows
        if row["rostered"]
    ]

    by_key = {
        row["player_key"]: row
        for row in rows
    }

    profiles = {
        row["player_key"]: row
        for row in acquisition["roster"]
    }

    competitors = competitor_baselines(forecast)

    baseline_production = {}

    for policy in POLICIES:
        _, production = gc.evaluate_rotation(
            roster,
            profiles,
            target_date,
            remaining,
            slots,
            policy,
        )

        baseline_production[policy] = production

    results = []
    excluded = []

    for transaction in acquisition["transactions"]:
        add_key = transaction["add_key"]
        drop_key = transaction["drop_key"]

        incoming = by_key.get(add_key)
        outgoing = by_key.get(drop_key)

        if (
            incoming is None
            or outgoing is None
            or incoming["rostered"]
            or not outgoing["rostered"]
            or transaction["outgoing"].get("protected")
            or incoming["status"] != "Unflagged"
        ):
            continue

        scenarios = []

        try:
            for policy, production, workload in product(
                POLICIES,
                PRODUCTION_SCENARIOS,
                WORKLOAD_SCENARIOS,
            ):
                stressed = stress_workload(
                    incoming,
                    workload,
                    target_date,
                )

                stressed_profiles = {
                    **profiles,
                    add_key: stress_profile(
                        transaction["incoming"],
                        production,
                    ),
                }

                replacement = [
                    row for row in roster
                    if row["player_key"] != drop_key
                ] + [stressed]

                _, totals = gc.evaluate_rotation(
                    replacement,
                    stressed_profiles,
                    target_date,
                    remaining,
                    slots,
                    policy,
                )

                delta = gc.production_difference(
                    baseline_production[policy],
                    totals,
                )

                for competitor, standings in (
                    competitors.items()
                ):
                    impact = evaluate_delta(
                        standings,
                        delta,
                        goalie_limit,
                    )

                    scenarios.append({
                        "policy": policy,
                        "production": production,
                        "workload": workload,
                        "competitors": competitor,
                        "usable_start_gain":
                            delta["games"],
                        "expected_win_gain":
                            delta["wins"],
                        **impact,
                    })

            expected_count = (
                len(POLICIES)
                * len(PRODUCTION_SCENARIOS)
                * len(WORKLOAD_SCENARIOS)
                * len(competitors)
            )

            if len(scenarios) != expected_count:
                raise ValueError(
                    "Incomplete scenario matrix."
                )

            summary = summarize_candidate(scenarios)

        except (ValueError, KeyError, TypeError) as exc:
            excluded.append({
                "add": incoming["name"],
                "drop": outgoing["name"],
                "reason": str(exc),
            })

            continue

        confidence = transaction["incoming"][
            "confidence"
        ]

        results.append({
            "add": incoming["name"],
            "drop": outgoing["name"],
            "confidence": confidence,
            **summary,
            "decision": classify(summary, confidence),
            "scenarios": scenarios,
        })

    results.sort(
        key=lambda row: (
            row["worst_margin_change"],
            row["worst_roto_gain"],
            -row["worst_ratio_point_loss"],
            row["average_neutral_margin_change"],
            row["best_margin_change"],
        ),
        reverse=True,
    )

    return {
        "date": target_date,
        "horizon_days": 14,
        "transactions": results,
        "excluded": excluded,
        "scenario_count": sum(
            row["scenario_count"] for row in results
        ),
        "roster_decision": "HOLD",
        "automatic_transactions": False,
        "limitations": [
            "Conditional sensitivity scenarios.",
            "Scenario ranges are not probabilities.",
            "Only incoming goalie rates are stressed.",
            "Baseline roster rates remain fixed.",
            "Rival full utilization is theoretical.",
            "Shutout production remains unchanged.",
            "Fourteen-day incremental impact only.",
            "No injury recovery dates assumed.",
            "No automatic Yahoo transactions.",
        ],
    }


def main():
    analysis = read_json("player_analysis.json")
    intelligence = read_json("player_intelligence.json")
    acquisition = read_json("goalie_acquisition.json")
    forecast = read_json("season_forecast.json")
    guarded = read_json("guarded_transactions.json")
    usage = read_json("games_usage.json")

    target_date = guarded["date"]

    if not (
        usage["date"]
        == forecast["snapshot_date"]
        == acquisition["snapshot_date"]
    ):
        raise ValueError(
            "Goalie source snapshot dates differ."
        )

    remaining = remaining_games(
        require_fresh=True
    )["G"]

    slots = load_roster_capacity()["G"]

    limit = (
        int(usage["positions"]["G"]["played"])
        + remaining
    )

    rows = goalie_workload(
        analysis,
        intelligence,
        target_date,
    )

    result = build_analysis(
        rows,
        acquisition,
        forecast,
        target_date,
        remaining,
        slots,
        limit,
    )

    print("=" * 75)
    print("CHAMPIONSHIP GOALIE STRESS TEST")
    print("=" * 75)

    print("Analysis date:", target_date)

    print(
        "Transactions evaluated:",
        len(result["transactions"]),
    )

    print(
        "Total scenarios:",
        result["scenario_count"],
    )

    for row in result["transactions"]:
        print("\n" + "-" * 65)

        print(
            f"ADD {row['add']} / DROP {row['drop']}"
        )

        for key, value in row.items():
            if key not in (
                "add", "drop", "scenarios"
            ):
                if isinstance(value, float):
                    value = round(value, 4)

                print(key, ":", value)

    print("\nEXCLUDED SCENARIOS")
    print(json.dumps(result["excluded"], indent=2))

    print("\nFINAL ROSTER DECISION")
    print(result["roster_decision"])

    print("\nNo project data files modified.")
    print("No external API requests performed.")
    print("No Yahoo transactions performed.")


if __name__ == "__main__":
    main()
