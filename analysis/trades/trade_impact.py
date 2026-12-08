"""Read-only championship impact simulation for proposed trades."""

import json

from copy import deepcopy
from datetime import datetime
from itertools import product
from pathlib import Path
from zoneinfo import ZoneInfo

from config import TEAM_KEY
from analysis.championship.games_limits import load_games_usage

from analysis.championship.season_forecast import (
    build_forecast,
    forecast_team,
    calculate_standings,
    SKATER_LIMIT,
    GOALIE_LIMIT,
)

from analysis.trades.trade_intelligence import (
    CATEGORIES,
    validate_ownership_source,
)


BASE_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = BASE_DIR / "data"

GAME_SCENARIOS = (20, 35, 50)

PRODUCTION_SCENARIOS = {
    "conservative": 0.75,
    "neutral": 1.0,
    "favorable": 1.25,
}

COMPETITOR_SCENARIOS = (
    "current_pace",
    "full_utilization",
)


def load_json(filename):
    return json.loads(
        (DATA_DIR / filename).read_text()
    )


def save_json(filename, payload):
    path = DATA_DIR / filename
    temporary = path.with_suffix(".tmp")

    temporary.write_text(
        json.dumps(
            payload,
            indent=2,
            allow_nan=False,
        )
    )

    temporary.chmod(0o600)
    temporary.replace(path)


def find_team(teams, team_key):
    return next(
        team for team in teams
        if team["team_key"] == team_key
    )


def championship_margin(standings, team_key):
    mine = find_team(standings, team_key)

    rival = max(
        team["total_roto_points"]
        for team in standings
        if team["team_key"] != team_key
    )

    return round(
        mine["total_roto_points"] - rival,
        2,
    )


def build_baseline(
    standings,
    forecast,
    competitor_assumption,
    my_team_key,
):
    baseline = deepcopy(
        forecast["scenarios"][
            "current_pace"
        ]["standings"]
    )

    if competitor_assumption == "current_pace":
        return calculate_standings(baseline)

    if competitor_assumption != "full_utilization":
        raise ValueError(
            "Unknown competitor assumption."
        )

    projected = []

    for team in standings:
        if team["team_key"] == my_team_key:
            projected.append(
                deepcopy(
                    find_team(
                        baseline,
                        my_team_key,
                    )
                )
            )
        else:
            projected.append(
                forecast_team(
                    team,
                    SKATER_LIMIT,
                    GOALIE_LIMIT,
                )
            )

    return calculate_standings(projected)


def remaining_projected_games(team):
    return max(
        0,
        float(
            team["forecast_games"][
                "additional_skater_games"
            ]
        ),
    )


def apply_trade(
    baseline,
    trade,
    effective_games,
    production_factor,
    my_team_key,
):
    """Adjust future production only.

    Effective games are equal for both players
    within each team's scenario.

    The production factor stresses the magnitude
    of the estimated trade-related differences.
    """

    projected = deepcopy(baseline)

    mine = find_team(
        projected, my_team_key
    )

    partner = find_team(
        projected, trade["partner_key"]
    )

    my_games = min(
        effective_games,
        remaining_projected_games(mine),
    )

    partner_games = min(
        effective_games,
        remaining_projected_games(partner),
    )

    for category, stat_id in CATEGORIES.items():
        delta = float(
            trade[
                "category_changes_per_game"
            ][category]
        )

        # Conservative scenarios reduce benefits
        # and increase category losses.
        if delta >= 0:
            my_delta = delta * production_factor
        else:
            my_delta = delta / production_factor

        # Stress-test the partner's benefit in
        # the opposite direction.
        partner_delta = -delta

        if partner_delta >= 0:
            partner_delta /= production_factor
        else:
            partner_delta *= production_factor

        mine["stats"][stat_id] = round(
            float(mine["stats"][stat_id])
            + my_delta * my_games,
            4,
        )

        partner["stats"][stat_id] = round(
            float(partner["stats"][stat_id])
            + partner_delta * partner_games,
            4,
        )

        if category != "plus_minus":
            if (
                mine["stats"][stat_id] < 0
                or partner["stats"][stat_id] < 0
            ):
                raise ValueError(
                    "Trade produces invalid "
                    "negative counting statistics."
                )

    return calculate_standings(projected)


def category_point_changes(before, after):
    return {
        category: round(
            after["roto_points"][stat_id]
            - before["roto_points"][stat_id],
            2,
        )
        for category, stat_id in CATEGORIES.items()
    }


def evaluate_scenario(
    baseline,
    trade,
    games,
    quality,
    factor,
    competitor_assumption,
    my_team_key,
):
    before = find_team(
        baseline, my_team_key
    )

    partner_before = find_team(
        baseline, trade["partner_key"]
    )

    after_standings = apply_trade(
        baseline,
        trade,
        games,
        factor,
        my_team_key,
    )

    after = find_team(
        after_standings, my_team_key
    )

    partner_after = find_team(
        after_standings,
        trade["partner_key"],
    )

    margin_before = championship_margin(
        baseline, my_team_key
    )

    margin_after = championship_margin(
        after_standings, my_team_key
    )

    changes = category_point_changes(
        before, after
    )

    protected_losses = {
        category: change
        for category, change in changes.items()
        if change < 0
        and before["roto_points"][
            CATEGORIES[category]
        ] >= 9
    }

    return {
        "competitor_assumption":
            competitor_assumption,
        "production_assumption": quality,
        "production_factor": factor,
        "effective_games": games,
        "my_effective_games": min(
            games,
            remaining_projected_games(before),
        ),
        "partner_effective_games": min(
            games,
            remaining_projected_games(
                partner_before
            ),
        ),
        "baseline_rank": before["rank"],
        "projected_rank": after["rank"],
        "baseline_points":
            before["total_roto_points"],
        "projected_points":
            after["total_roto_points"],
        "my_roto_gain": round(
            after["total_roto_points"]
            - before["total_roto_points"],
            2,
        ),
        "partner_roto_gain": round(
            partner_after["total_roto_points"]
            - partner_before["total_roto_points"],
            2,
        ),
        "margin_before": margin_before,
        "margin_after": margin_after,
        "margin_change": round(
            margin_after - margin_before,
            2,
        ),
        "category_point_changes": changes,
        "protected_category_losses":
            protected_losses,
    }


def summarize_trade(trade, scenarios):
    neutral = [
        scenario for scenario in scenarios
        if scenario["production_assumption"]
        == "neutral"
    ]

    conservative = [
        scenario for scenario in scenarios
        if scenario["production_assumption"]
        == "conservative"
    ]

    neutral_gain = sum(
        s["my_roto_gain"] for s in neutral
    ) / len(neutral)

    neutral_margin = sum(
        s["margin_change"] for s in neutral
    ) / len(neutral)

    worst_gain = min(
        s["my_roto_gain"] for s in scenarios
    )

    worst_margin = min(
        s["margin_change"] for s in scenarios
    )

    worst_conservative_margin = min(
        s["margin_change"]
        for s in conservative
    )

    worst_protected_loss = max(
        -sum(
            s["protected_category_losses"].values()
        )
        for s in scenarios
    )

    rank_regression = any(
        s["projected_rank"] > s["baseline_rank"]
        for s in scenarios
    )

    positive_margin_count = sum(
        s["margin_change"] > 0
        for s in scenarios
    )

    if (
        neutral_gain >= 1.0
        and neutral_margin >= 1.0
        and worst_gain >= 0
        and worst_conservative_margin >= 0
        and worst_margin >= 0
        and worst_protected_loss <= 1.0
        and not rank_regression
    ):
        decision = "PRIORITY TRADE REVIEW"

    elif (
        neutral_gain > 0
        and neutral_margin > 0
    ):
        decision = "TRADE REVIEW"

    else:
        decision = "HOLD"

    return {
        "offer": trade["offer"],
        "offer_key": trade["offer_key"],
        "request": trade["request"],
        "request_key": trade["request_key"],
        "partner": trade["partner"],
        "partner_key": trade["partner_key"],
        "fair_value_ratio":
            trade["fair_value_ratio"],
        "average_neutral_roto_gain":
            round(neutral_gain, 3),
        "average_neutral_margin_change":
            round(neutral_margin, 3),
        "worst_roto_gain": worst_gain,
        "best_roto_gain": max(
            s["my_roto_gain"]
            for s in scenarios
        ),
        "worst_margin_change": worst_margin,
        "worst_conservative_margin_change":
            worst_conservative_margin,
        "worst_protected_category_loss":
            worst_protected_loss,
        "rank_regression": rank_regression,
        "positive_margin_scenarios":
            positive_margin_count,
        "scenario_count": len(scenarios),
        "decision": decision,
        "scenarios": scenarios,
    }


def build_trade_impact(
    standings,
    forecast,
    trade_analysis,
    my_team_key,
):
    baselines = {
        assumption: build_baseline(
            standings,
            forecast,
            assumption,
            my_team_key,
        )
        for assumption in COMPETITOR_SCENARIOS
    }

    results = []

    for trade in trade_analysis["trades"]:
        scenarios = []

        for assumption, games, quality in product(
            COMPETITOR_SCENARIOS,
            GAME_SCENARIOS,
            PRODUCTION_SCENARIOS,
        ):
            scenarios.append(
                evaluate_scenario(
                    baselines[assumption],
                    trade,
                    games,
                    quality,
                    PRODUCTION_SCENARIOS[quality],
                    assumption,
                    my_team_key,
                )
            )

        results.append(
            summarize_trade(trade, scenarios)
        )

    priority = {
        "PRIORITY TRADE REVIEW": 2,
        "TRADE REVIEW": 1,
        "HOLD": 0,
    }

    results.sort(
        key=lambda row: (
            priority[row["decision"]],
            row["worst_margin_change"],
            row["average_neutral_margin_change"],
            row["average_neutral_roto_gain"],
        ),
        reverse=True,
    )

    return {
        "generated_at": datetime.now(
            ZoneInfo("America/Toronto")
        ).isoformat(),
        "snapshot_date":
            forecast["snapshot_date"],
        "trade_analysis_generated_at":
            trade_analysis["generated_at"],
        "ownership_source_hashes":
            trade_analysis["ownership_source_hashes"],
        "trades_evaluated": len(results),
        "scenario_count": sum(
            row["scenario_count"]
            for row in results
        ),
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
            "Conditional sensitivity analysis.",
            "Not a championship probability.",
            "Effective games are hypothetical.",
            "Individual schedules are not simulated.",
            "Historical player rates are not forecasts.",
            "Future injuries are not modeled.",
            "Competitor utilization is estimated.",
            "Trade acceptance is not predicted.",
            "No automatic Yahoo transactions.",
        ],
    }


def main():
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
            "Trade analysis is outdated. "
            "Rebuild trade intelligence first."
        )

    from analysis.championship.daily_standings import analytical_league
    usage = load_games_usage()
    league = analytical_league(load_json, usage)

    forecast = build_forecast(
        league["standings"],
        usage,
    )

    result = build_trade_impact(
        league["standings"],
        forecast,
        trades,
        TEAM_KEY,
    )

    validate_ownership_source(ownership)

    print("=" * 70)
    print("TRADE CHAMPIONSHIP IMPACT")
    print("=" * 70)

    print(
        "Trades evaluated:",
        result["trades_evaluated"],
    )

    print(
        "Scenarios evaluated:",
        result["scenario_count"],
    )

    for trade in result["results"]:
        print("\n" + "-" * 65)

        print("OFFER:", trade["offer"])
        print("REQUEST:", trade["request"])
        print("PARTNER:", trade["partner"])

        for key in (
            "average_neutral_roto_gain",
            "average_neutral_margin_change",
            "worst_roto_gain",
            "best_roto_gain",
            "worst_margin_change",
            "worst_protected_category_loss",
            "rank_regression",
            "positive_margin_scenarios",
            "scenario_count",
            "decision",
        ):
            print(
                key.replace("_", " ").title()
                + ":",
                trade[key],
            )

    print("\nFINAL TRADE DECISION")
    print(result["decision"])

    save_json(
        "trade_impact.json",
        result,
    )

    print("\nSaved: data/trade_impact.json")
    print("No external API requests performed.")
    print("No Yahoo transactions performed.")


if __name__ == "__main__":
    main()
