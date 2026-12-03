"""Offline workload-adjusted goalie championship analysis."""

import json
import math

from copy import deepcopy
from pathlib import Path

from config import TEAM_KEY

from analysis.goalies.goalie_workload import allocate_workload

from analysis.skaters.roster_opportunities import (
    goalie_workload,
    load_roster_capacity,
)

from analysis.championship.games_limits import remaining_games

from analysis.championship.season_forecast import calculate_standings


DATA = Path(__file__).resolve().parents[2] / "data"


def read_json(filename):
    return json.loads(
        (DATA / filename).read_text()
    )


def find_team(standings):
    matches = [
        team for team in standings
        if team["team_key"] == TEAM_KEY
    ]

    if len(matches) != 1:
        raise ValueError("Unable to identify our team.")

    return matches[0]


def championship_margin(standings):
    mine = find_team(standings)

    rivals = [
        team["total_roto_points"]
        for team in standings
        if team["team_key"] != TEAM_KEY
    ]

    return mine["total_roto_points"] - max(rivals)


def goalie_rates(profile):
    rates = profile["rates"]

    wins = float(rates["win_rate"])
    gaa = float(rates["gaa"])
    sv = float(rates["save_percentage"])
    shots = float(profile["shots_per_game"])

    if not all(map(
        math.isfinite,
        (wins, gaa, sv, shots),
    )):
        raise ValueError("Nonfinite goalie rates.")

    if not (
        0 <= wins <= 1
        and gaa > 0
        and 0 < sv < 1
        and shots > 0
    ):
        raise ValueError("Invalid goalie rates.")

    goals_against = shots * (1 - sv)

    # Infer minutes from internally consistent
    # projected shots, save percentage and GAA.
    minutes = 60 * goals_against / gaa

    return {
        "wins": wins,
        "shots": shots,
        "saves": shots * sv,
        "goals_against": goals_against,
        "minutes": minutes,
    }


def selection_priority(profile, policy):
    rates = profile["rates"]

    win = rates["win_rate"]
    gaa = rates["gaa"]
    sv = rates["save_percentage"]

    if policy == "ratio_protection":
        return (
            win
            + 40 * (sv - 0.900)
            - 0.5 * (gaa - 2.5)
        )

    if policy == "wins_emphasis":
        return (
            2 * win
            + 15 * (sv - 0.900)
            - 0.2 * (gaa - 2.5)
        )

    if policy == "balanced":
        return (
            1.5 * win
            + 25 * (sv - 0.900)
            - 0.35 * (gaa - 2.5)
        )

    raise ValueError("Unknown selection policy.")


def aggregate_production(allocation, profiles):
    totals = {
        "games": 0.0,
        "wins": 0.0,
        "shots": 0.0,
        "saves": 0.0,
        "goals_against": 0.0,
        "minutes": 0.0,
    }

    for key, starts in allocation["player_starts"].items():
        if starts <= 0:
            continue

        rates = goalie_rates(profiles[key])

        totals["games"] += starts

        for category, rate in rates.items():
            totals[category] += starts * rate

    return totals


def production_difference(before, after):
    return {
        key: after[key] - before[key]
        for key in before
    }


def apply_forecast_delta(
    standings,
    delta,
    goalie_limit,
):
    teams = deepcopy(standings)
    mine = find_team(teams)
    stats = mine["stats"]

    old_ga = float(stats["22"])
    old_gaa = float(stats["23"])

    if old_gaa <= 0:
        raise ValueError("Invalid baseline GAA.")

    old_minutes = 60 * old_ga / old_gaa

    games = float(stats["30"]) + delta["games"]

    if not 0 <= games <= goalie_limit + 1e-8:
        raise ValueError("Projected games cap exceeded.")

    wins = float(stats["19"]) + delta["wins"]
    ga = old_ga + delta["goals_against"]
    shots = float(stats["24"]) + delta["shots"]
    saves = float(stats["25"]) + delta["saves"]
    minutes = old_minutes + delta["minutes"]

    if not (
        0 <= wins <= games
        and ga >= 0
        and shots > 0
        and 0 <= saves <= shots
        and minutes > 0
    ):
        raise ValueError(
            "Invalid projected goalie totals."
        )

    stats.update({
        "30": games,
        "19": wins,
        "22": ga,
        "23": 60 * ga / minutes,
        "24": shots,
        "25": saves,
        "26": saves / shots,
    })

    # Shutouts deliberately remain unchanged.
    mine["forecast_games"]["goalie_games"] = games

    mine["forecast_games"][
        "additional_goalie_games"
    ] += delta["games"]

    return calculate_standings(teams)


def evaluate_rotation(
    rows,
    profiles,
    target_date,
    remaining,
    slots,
    policy,
):
    priorities = {
        row["player_key"]: selection_priority(
            profiles[row["player_key"]],
            policy,
        )
        for row in rows
        if row["player_key"] in profiles
    }

    allocation = allocate_workload(
        rows,
        target_date,
        remaining,
        priorities,
        slots,
    )

    if not allocation["complete"]:
        raise ValueError(
            "Incomplete goalie workload evidence."
        )

    production = aggregate_production(
        allocation, profiles
    )

    return allocation, production


def build_analysis(
    rows,
    acquisition,
    forecast,
    target_date,
    remaining,
    slots,
    goalie_limit,
):
    standings = forecast["scenarios"][
        "current_pace"
    ]["standings"]

    baseline_team = find_team(standings)
    baseline_margin = championship_margin(standings)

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

    policies = (
        "ratio_protection",
        "balanced",
        "wins_emphasis",
    )

    baselines = {}

    for policy in policies:
        allocation, production = evaluate_rotation(
            roster,
            profiles,
            target_date,
            remaining,
            slots,
            policy,
        )

        baselines[policy] = {
            "allocation": allocation,
            "production": production,
        }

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

        replacement = [
            row for row in roster
            if row["player_key"] != drop_key
        ] + [incoming]

        replacement_profiles = {
            **profiles,
            add_key: transaction["incoming"],
        }

        scenarios = []

        try:
            for policy in policies:
                allocation, production = evaluate_rotation(
                    replacement,
                    replacement_profiles,
                    target_date,
                    remaining,
                    slots,
                    policy,
                )

                delta = production_difference(
                    baselines[policy]["production"],
                    production,
                )

                projected = apply_forecast_delta(
                    standings,
                    delta,
                    goalie_limit,
                )

                mine = find_team(projected)

                scenarios.append({
                    "policy": policy,
                    "usable_start_gain": delta["games"],
                    "expected_win_gain": delta["wins"],
                    "projected_gaa": mine["stats"]["23"],
                    "projected_sv": mine["stats"]["26"],
                    "projected_rank": mine["rank"],
                    "roto_gain": (
                        mine["total_roto_points"]
                        - baseline_team["total_roto_points"]
                    ),
                    "margin_change": (
                        championship_margin(projected)
                        - baseline_margin
                    ),
                    "player_starts":
                        allocation["player_starts"],
                    "production_delta": delta,
                })

        except (ValueError, KeyError) as exc:
            excluded.append({
                "add": incoming["name"],
                "reason": str(exc),
            })
            continue

        balanced = next(
            row for row in scenarios
            if row["policy"] == "balanced"
        )

        results.append({
            "add": incoming["name"],
            "drop": outgoing["name"],
            "confidence":
                transaction["incoming"]["confidence"],
            "balanced": balanced,
            "worst_roto_gain": min(
                row["roto_gain"]
                for row in scenarios
            ),
            "worst_margin_change": min(
                row["margin_change"]
                for row in scenarios
            ),
            "scenarios": scenarios,
            "decision": "HOLD",
        })

    results.sort(
        key=lambda row: (
            row["worst_margin_change"],
            row["worst_roto_gain"],
            row["balanced"]["margin_change"],
            row["balanced"]["expected_win_gain"],
        ),
        reverse=True,
    )

    return {
        "date": target_date,
        "horizon_days": 14,
        "baselines": baselines,
        "transactions": results,
        "excluded": excluded,
        "roster_decision": "HOLD",
        "limitations": [
            "Fourteen-day workload differences only.",
            "No season-long schedule extrapolation.",
            "Selection priorities are heuristic.",
            "Available starters assumed known.",
            "Competitor forecast held fixed.",
            "Minutes inferred from projected rates.",
            "Shutout changes not modeled.",
            "No injury recovery date assumed.",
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

    goalie_limit = (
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
        goalie_limit,
    )

    print("=" * 75)
    print("WORKLOAD-ADJUSTED CHAMPIONSHIP IMPACT")
    print("=" * 75)

    names = {
        row["player_key"]: row["name"]
        for row in rows
    }

    for policy, baseline in result["baselines"].items():
        print("\nBASELINE:", policy)

        for key, starts in baseline[
            "allocation"
        ]["player_starts"].items():
            print(
                names[key],
                "| Allocated starts:",
                round(starts, 4),
            )

        print(
            "Production:",
            {
                key: round(value, 4)
                for key, value
                in baseline["production"].items()
            },
        )

    print("\nREPLACEMENT SCENARIOS")

    for row in result["transactions"]:
        print(
            f"\nADD {row['add']} / DROP {row['drop']}"
        )

        balanced = row["balanced"]

        for key in (
            "usable_start_gain",
            "expected_win_gain",
            "projected_gaa",
            "projected_sv",
            "roto_gain",
            "margin_change",
        ):
            print(
                key, ":",
                round(balanced[key], 6),
            )

        print(
            "Worst roto gain:",
            row["worst_roto_gain"],
        )

        print(
            "Worst margin change:",
            row["worst_margin_change"],
        )

        print("Confidence:", row["confidence"])
        print("Decision:", row["decision"])

    print("\nEXCLUDED SCENARIOS")
    print(json.dumps(result["excluded"], indent=2))

    print(
        "\nTransactions evaluated:",
        len(result["transactions"]),
    )

    print("Roster decision: HOLD")
    print("No project data files modified.")
    print("No external API requests performed.")
    print("No Yahoo transactions performed.")


if __name__ == "__main__":
    main()
