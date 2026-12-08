
"""Read-only goalie acquisition and championship impact analysis."""

import json

from copy import deepcopy
from math import isfinite
from pathlib import Path

from analysis.championship.season_forecast import (
    TEAM_KEY,
    GOALIE_LIMIT,
    calculate_standings,
    forecast_team,
    SKATER_LIMIT,
)

DATA_DIR = Path(__file__).resolve().parents[2] / "data"

PROTECTED_GOALIES = {
    "Jake Oettinger",
    "Daniil Tarasov",
    "Igor Shesterkin",
}

MIN_SEASON_GAMES = 8
PRIOR_GAMES = 12

# Provisional regression targets.
LEAGUE_PRIOR = {
    "win_rate": 0.50,
    "gaa": 2.80,
    "save_percentage": 0.900,
}

WORKLOAD_SCENARIOS = (10, 20, 30)


def load_json(filename):
    return json.loads(
        (DATA_DIR / filename).read_text()
    )


def number(value):
    try:
        result = float(value)
        return result if isfinite(result) else None
    except (TypeError, ValueError):
        return None


def project_goalie(player, intelligence):
    games = number(player.get("games"))

    if games is None or games <= 0:
        return None

    season = {
        category: number(player.get(category))
        for category in LEAGUE_PRIOR
    }

    if any(value is None for value in season.values()):
        return None

    recent = intelligence.get(
        "recent_form", {}
    ).get("14", {})

    recent_games = number(recent.get("games")) or 0

    recent_weight = (
        0.20 * min(1.0, recent_games / 6)
        if recent.get("complete")
        else 0.0
    )

    rates = {}

    for category, prior in LEAGUE_PRIOR.items():
        adjusted = (
            season[category] * games
            + prior * PRIOR_GAMES
        ) / (games + PRIOR_GAMES)

        recent_value = number(
            recent.get(category)
        )

        if recent_value is not None:
            adjusted = (
                adjusted * (1 - recent_weight)
                + recent_value * recent_weight
            )

        rates[category] = adjusted

    if not (
        0 <= rates["win_rate"] <= 1
        and rates["gaa"] > 0
        and 0 < rates["save_percentage"] < 1
    ):
        return None

    # Internally consistent estimated shot volume.
    shots = (
        rates["gaa"]
        / (1 - rates["save_percentage"])
    )

    return {
        "player_key": player["player_key"],
        "name": player["name"],
        "nhl_team": player.get("nhl_team"),
        "season_games": games,
        "recent_games": recent_games,
        "rates": rates,
        "shots_per_game": shots,
        "saves_per_game": shots - rates["gaa"],
        "upcoming_games": intelligence.get(
            "games_next_14_days"
        ),
        "confidence": (
            "MEDIUM" if games >= 15
            else "LOW"
        ),
    }


def find_team(standings):
    return next(
        team for team in standings
        if team["team_key"] == TEAM_KEY
    )


def margin(standings):
    mine = find_team(standings)

    rival = max(
        team["total_roto_points"]
        for team in standings
        if team["team_key"] != TEAM_KEY
    )

    return mine["total_roto_points"] - rival


def evaluate_replacement(
    baseline,
    incoming,
    outgoing,
    games,
    adverse=False,
):
    teams = deepcopy(baseline)
    mine = find_team(teams)
    stats = mine["stats"]

    incoming_rates = dict(incoming["rates"])
    outgoing_rates = outgoing["rates"]

    if adverse:
        incoming_rates["win_rate"] = max(
            0, incoming_rates["win_rate"] - 0.10
        )

        incoming_rates["gaa"] += 0.30

        incoming_rates["save_percentage"] = max(
            0.01,
            incoming_rates["save_percentage"] - 0.010,
        )

    incoming_shots = (
        incoming_rates["gaa"]
        / (1 - incoming_rates["save_percentage"])
    )

    incoming_saves = (
        incoming_shots - incoming_rates["gaa"]
    )

    # Replace an equal number of projected appearances.
    # Total goalie games and minutes remain unchanged.
    minutes = stats["22"] * 60 / stats["23"]

    stats["19"] += games * (
        incoming_rates["win_rate"]
        - outgoing_rates["win_rate"]
    )

    stats["22"] += games * (
        incoming_rates["gaa"]
        - outgoing_rates["gaa"]
    )

    stats["24"] += games * (
        incoming_shots
        - outgoing["shots_per_game"]
    )

    stats["25"] += games * (
        incoming_saves
        - outgoing["saves_per_game"]
    )

    if (
        stats["22"] < 0
        or stats["24"] <= 0
        or not 0 <= stats["25"] <= stats["24"]
        or minutes <= 0
        or not 0 <= stats["19"] <= stats["30"]
    ):
        raise ValueError(
            "Invalid projected goalie totals."
        )

    stats["23"] = stats["22"] * 60 / minutes
    stats["26"] = stats["25"] / stats["24"]

    final = calculate_standings(teams)

    before = find_team(baseline)
    after = find_team(final)

    return {
        "replacement_games": games,
        "adverse": adverse,
        "projected_rank": after["rank"],
        "projected_points":
            after["total_roto_points"],
        "roto_gain": round(
            after["total_roto_points"]
            - before["total_roto_points"],
            4,
        ),
        "margin_change": round(
            margin(final) - margin(baseline),
            4,
        ),
        "wins_change": round(
            stats["19"] - before["stats"]["19"],
            4,
        ),
        "projected_gaa": round(stats["23"], 4),
        "projected_sv": round(stats["26"], 6),
        "gaa_change": round(
            stats["23"] - before["stats"]["23"],
            4,
        ),
        "sv_change": round(
            stats["26"] - before["stats"]["26"],
            6,
        ),
    }


def build_acquisition_analysis(
    analysis,
    intelligence,
    forecast,
    league,
):
    records = intelligence["players"]

    baseline = forecast["scenarios"][
        "current_pace"
    ]["standings"]

    baseline_mine = find_team(baseline)

    strong_competitors = calculate_standings([
        deepcopy(baseline_mine)
        if team["team_key"] == TEAM_KEY
        else forecast_team(
            team, SKATER_LIMIT, GOALIE_LIMIT
        )
        for team in league["standings"]
    ])

    baselines = {
        "current_pace": baseline,
        "full_competitor_utilization":
            strong_competitors,
    }

    future_games = int(
        baseline_mine["forecast_games"][
            "additional_goalie_games"
        ]
    )

    roster = []
    candidates = []

    for player in analysis["goalies"]:
        key = player["player_key"]

        if key not in records:
            continue

        projection = project_goalie(
            player, records[key]
        )

        if projection is None:
            continue

        projection["status"] = player.get("status")

        if player.get("my_player"):
            projection["protected"] = (
                player["name"] in PROTECTED_GOALIES
                or not player.get("healthy")
            )

            roster.append(projection)

        elif (
            player.get("available")
            and player.get("healthy")
            and projection["season_games"]
            >= MIN_SEASON_GAMES
        ):
            candidates.append(projection)

    results = []

    for outgoing in roster:
        if outgoing["protected"]:
            continue

        for incoming in candidates:
            scenarios = []

            for games in WORKLOAD_SCENARIOS:
                if games > future_games:
                    continue

                for assumption, teams in baselines.items():
                    for adverse in (False, True):
                        result = evaluate_replacement(
                            teams,
                            incoming,
                            outgoing,
                            games,
                            adverse,
                        )

                        result["competitors"] = assumption
                        scenarios.append(result)

            if not scenarios:
                continue

            normal = [
                item for item in scenarios
                if not item["adverse"]
            ]

            worst_gain = min(
                item["roto_gain"]
                for item in scenarios
            )

            average_gain = sum(
                item["roto_gain"]
                for item in normal
            ) / len(normal)

            best_gain = max(
                item["roto_gain"]
                for item in normal
            )

            if (
                average_gain > 0
                and worst_gain >= 0
                and incoming["confidence"] != "LOW"
            ):
                decision = "UPGRADE REVIEW"

            elif best_gain > 0:
                decision = "WATCHLIST"

            else:
                decision = "HOLD"

            results.append({
                "add": incoming["name"],
                "add_key": incoming["player_key"],
                "drop": outgoing["name"],
                "drop_key": outgoing["player_key"],
                "incoming": incoming,
                "outgoing": outgoing,
                "average_normal_roto_gain": round(
                    average_gain, 4
                ),
                "worst_roto_gain": worst_gain,
                "best_normal_roto_gain": best_gain,
                "decision": decision,
                "scenarios": scenarios,
            })

    results.sort(
        key=lambda item: (
            item["decision"] == "UPGRADE REVIEW",
            item["worst_roto_gain"],
            item["average_normal_roto_gain"],
        ),
        reverse=True,
    )

    upgrades = [
        item for item in results
        if item["decision"] == "UPGRADE REVIEW"
    ]

    return {
        "snapshot_date": forecast["snapshot_date"],
        "roster": roster,
        "available_goalies_evaluated": len(candidates),
        "transactions_evaluated": len(results),
        "priority_candidates": upgrades[:3],
        "transactions": results,
        "roster_decision": (
            "REVIEW POTENTIAL UPGRADES"
            if upgrades else "HOLD"
        ),
        "limitations": [
            "Equal-workload replacement scenarios only.",
            "Individual future workloads are not verified.",
            "Upcoming team games are not guaranteed starts.",
            "Regression targets are heuristic assumptions.",
            "Adverse scenarios are not calibrated probabilities.",
            "Shutout changes are not modeled.",
            "Availability and Yahoo eligibility require review.",
            "No automatic Yahoo transactions.",
        ],
    }


def main():
    from analysis.championship.daily_standings import analytical_league
    from analysis.championship.games_limits import load_games_usage
    result = build_acquisition_analysis(
        load_json("player_analysis.json"),
        load_json("player_intelligence.json"),
        load_json("season_forecast.json"),
        analytical_league(load_json, load_games_usage()),
    )

    print("=" * 70)
    print("GOALIE ACQUISITION INTELLIGENCE")
    print("=" * 70)

    print("\nCURRENT ROTATION")

    for goalie in result["roster"]:
        print(
            goalie["name"],
            "| Protected:", goalie["protected"],
            "| Rates:", {
                key: round(value, 4)
                for key, value
                in goalie["rates"].items()
            },
        )

    print(
        "\nAvailable goalies evaluated:",
        result["available_goalies_evaluated"],
    )

    print(
        "Transactions evaluated:",
        result["transactions_evaluated"],
    )

    print("\nTOP 10 ACQUISITION SCENARIOS")

    for item in result["transactions"][:10]:
        print(
            f"\nADD {item['add']} / "
            f"DROP {item['drop']}"
        )

        print(
            "Average normal roto gain:",
            item["average_normal_roto_gain"],
        )

        print(
            "Worst modeled roto gain:",
            item["worst_roto_gain"],
        )

        print(
            "Best normal roto gain:",
            item["best_normal_roto_gain"],
        )

        print("Decision:", item["decision"])

    print("\nFINAL ROSTER DECISION")
    print(result["roster_decision"])

    path = DATA_DIR / "goalie_acquisition.json"
    temporary = path.with_suffix(".tmp")

    temporary.write_text(
        json.dumps(
            result,
            indent=2,
            allow_nan=False,
        )
    )

    temporary.chmod(0o600)
    temporary.replace(path)

    print("\nSaved:", path)
    print("No Yahoo transactions performed.")


if __name__ == "__main__":
    main()
