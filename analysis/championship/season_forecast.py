
"""Read-only rest-of-season rotisserie scenario forecasting."""

import json

from copy import deepcopy
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from scripts.decision_engine import (
    TEAM_KEY,
    SCORING_CATEGORIES,
    calculate_roto_points,
)

from analysis.championship.games_limits import (
    SEASON_LIMITS,
    SEASON_END,
    load_games_usage,
)


DATA_DIR = Path(__file__).resolve().parents[2] / "data"

SKATER_STATS = ("1", "2", "4", "8", "14", "32")
GOALIE_COUNTING_STATS = ("19", "22", "24", "25", "27")

SKATER_LIMIT = sum(
    SEASON_LIMITS[position]
    for position in ("C", "LW", "RW", "D")
)

GOALIE_LIMIT = SEASON_LIMITS["G"]

SCENARIOS = {
    "current_pace": "Current pace",
    "improved_goalies": "Improved goalie utilization",
    "full_utilization": "Full games utilization",
}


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


def capped_target(played, projected, maximum):
    """Never project fewer games than already played."""
    return max(
        played,
        min(maximum, projected),
    )


def forecast_team(team, skater_target, goalie_target):
    result = deepcopy(team)
    stats = result["stats"]

    skater_games = float(stats["29"])
    goalie_games = float(stats["30"])

    if skater_games <= 0 or goalie_games <= 0:
        raise ValueError(
            f"Insufficient games: {team['name']}"
        )

    skater_target = capped_target(
        skater_games,
        skater_target,
        SKATER_LIMIT,
    )

    goalie_target = capped_target(
        goalie_games,
        goalie_target,
        GOALIE_LIMIT,
    )

    additional_skater_games = (
        skater_target - skater_games
    )

    additional_goalie_games = (
        goalie_target - goalie_games
    )

    for stat_id in SKATER_STATS:
        current = float(stats[stat_id])
        rate = current / skater_games

        stats[stat_id] = round(
            current
            + rate * additional_skater_games,
            4,
        )

    current_gaa = float(stats["23"])
    current_ga = float(stats["22"])

    if current_gaa <= 0 or current_ga <= 0:
        raise ValueError(
            f"Invalid goalie totals: {team['name']}"
        )

    current_minutes = (
        current_ga * 60 / current_gaa
    )

    minutes_per_game = (
        current_minutes / goalie_games
    )

    for stat_id in GOALIE_COUNTING_STATS:
        current = float(stats[stat_id])
        rate = current / goalie_games

        stats[stat_id] = round(
            current
            + rate * additional_goalie_games,
            4,
        )

    projected_minutes = (
        current_minutes
        + minutes_per_game
        * additional_goalie_games
    )

    stats["23"] = round(
        stats["22"] * 60 / projected_minutes,
        6,
    )

    stats["26"] = round(
        stats["25"] / stats["24"],
        6,
    )

    stats["29"] = skater_target
    stats["30"] = goalie_target

    result["forecast_games"] = {
        "skater_games": skater_target,
        "goalie_games": goalie_target,
        "additional_skater_games":
            additional_skater_games,
        "additional_goalie_games":
            additional_goalie_games,
    }

    return result


def calculate_standings(teams):
    points = calculate_roto_points(teams)

    results = []

    for team in teams:
        record = deepcopy(team)

        record["roto_points"] = points[
            team["team_key"]
        ]

        record["total_roto_points"] = round(
            sum(record["roto_points"].values()),
            2,
        )

        results.append(record)

    results.sort(
        key=lambda team: team["total_roto_points"],
        reverse=True,
    )

    for team in results:
        team["rank"] = 1 + sum(
            other["total_roto_points"]
            > team["total_roto_points"]
            for other in results
        )

    return results


def build_forecast(standings, usage):
    if usage["stale"]:
        raise ValueError(
            "Games usage is stale. Update the tracker."
        )

    positions = usage["positions"]

    my_team = next(
        team for team in standings
        if team["team_key"] == TEAM_KEY
    )

    played_skaters = sum(
        positions[position]["played"]
        for position in ("C", "LW", "RW", "D")
    )

    played_goalies = positions["G"]["played"]

    # Require consistent standings and tracker snapshots.
    if (
        float(my_team["stats"]["29"])
        != played_skaters
        or float(my_team["stats"]["30"])
        != played_goalies
    ):
        raise ValueError(
            "Games tracker and league standings disagree. "
            "Refresh league data and update games usage."
        )

    if played_skaters <= 0 or played_goalies <= 0:
        raise ValueError(
            "Insufficient historical games."
        )

    my_skater_target = sum(
        capped_target(
            positions[position]["played"],
            positions[position]["projected"],
            SEASON_LIMITS[position],
        )
        for position in ("C", "LW", "RW", "D")
    )

    my_goalie_target = capped_target(
        played_goalies,
        positions["G"]["projected"],
        GOALIE_LIMIT,
    )

    # Competitor utilization is estimated using
    # our Yahoo projected-to-played multiplier.
    # Competitors' individual Yahoo projections
    # are not currently collected.
    skater_multiplier = (
        my_skater_target / played_skaters
    )

    goalie_multiplier = (
        my_goalie_target / played_goalies
    )

    current = calculate_standings(standings)

    current_my_team = next(
        team for team in current
        if team["team_key"] == TEAM_KEY
    )

    output = {
        "snapshot_date": usage["snapshot_date"],
        "season_end": SEASON_END.isoformat(),
        "generated_at": datetime.now(
            ZoneInfo("America/Toronto")
        ).isoformat(),
        "current_rank": current_my_team["rank"],
        "current_points":
            current_my_team["total_roto_points"],
        "scenarios": {},
        "limitations": [
            "Scenario estimates, not calibrated predictions.",
            "Current production rates are assumed constant.",
            "Competitor games usage is estimated.",
            "Competitor positional limits are aggregated.",
            "Future injuries and roster changes are not modeled.",
            "Goalie minutes are inferred from reported GAA.",
            "Full utilization is a theoretical target.",
            "Additional goalie appearances may have lower quality.",
            "No Yahoo transactions performed.",
        ],
    }

    for scenario, description in SCENARIOS.items():
        projected = []

        for team in standings:
            stats = team["stats"]

            skater_target = round(
                float(stats["29"])
                * skater_multiplier
            )

            goalie_target = round(
                float(stats["30"])
                * goalie_multiplier
            )

            if team["team_key"] == TEAM_KEY:
                skater_target = my_skater_target
                goalie_target = my_goalie_target

                if scenario in (
                    "improved_goalies",
                    "full_utilization",
                ):
                    goalie_target = GOALIE_LIMIT

                if scenario == "full_utilization":
                    skater_target = SKATER_LIMIT

            projected.append(
                forecast_team(
                    team,
                    skater_target,
                    goalie_target,
                )
            )

        final = calculate_standings(projected)

        mine = next(
            team for team in final
            if team["team_key"] == TEAM_KEY
        )

        leader = final[0]

        category_changes = {}

        for stat_id, name in (
            SCORING_CATEGORIES.items()
        ):
            category_changes[name] = round(
                mine["roto_points"][stat_id]
                - current_my_team[
                    "roto_points"
                ][stat_id],
                2,
            )

        output["scenarios"][scenario] = {
            "description": description,
            "projected_rank": mine["rank"],
            "projected_points":
                mine["total_roto_points"],
            "points_change": round(
                mine["total_roto_points"]
                - current_my_team[
                    "total_roto_points"
                ],
                2,
            ),
            "gap_to_first": round(
                leader["total_roto_points"]
                - mine["total_roto_points"],
                2,
            ),
            "projected_leader": leader["name"],
            "category_changes": category_changes,
            "my_team": mine,
            "standings": final,
        }

    return output



def build_sensitivity(standings, forecast):
    """Stress-test additional goalie utilization."""

    baseline = forecast["scenarios"]["current_pace"]
    baseline_teams = baseline["standings"]

    quality_scenarios = {
        "conservative": (0.40, 3.00, 0.890),
        "moderate": (0.50, 2.70, 0.900),
        "favorable": (0.60, 2.40, 0.915),
    }

    baseline_mine = next(
        team for team in baseline_teams
        if team["team_key"] == TEAM_KEY
    )

    shortfall = max(
        0,
        int(GOALIE_LIMIT - baseline_mine["stats"]["30"]),
    )

    extra_options = sorted({
        0,
        min(10, shortfall),
        min(20, shortfall),
        shortfall,
    })

    results = []

    for competitor_full in (False, True):

        for quality, assumptions in quality_scenarios.items():

            win_rate, gaa, sv = assumptions

            for extra in extra_options:

                projected = deepcopy(baseline_teams)

                if competitor_full:
                    projected = [
                        forecast_team(
                            team,
                            SKATER_LIMIT,
                            GOALIE_LIMIT,
                        )
                        if team["team_key"] != TEAM_KEY
                        else deepcopy(baseline_mine)
                        for team in standings
                    ]

                mine = next(
                    team for team in projected
                    if team["team_key"] == TEAM_KEY
                )

                stats = mine["stats"]

                minutes = (
                    stats["22"] * 60 / stats["23"]
                )

                additional_ga = extra * gaa
                additional_shots = (
                    additional_ga / (1 - sv)
                )
                additional_saves = (
                    additional_shots - additional_ga
                )

                stats["19"] += extra * win_rate
                stats["22"] += additional_ga
                stats["24"] += additional_shots
                stats["25"] += additional_saves
                stats["30"] += extra

                if extra:
                    stats["23"] = (
                        stats["22"] * 60
                        / (minutes + extra * 60)
                    )

                    stats["26"] = (
                        stats["25"] / stats["24"]
                    )

                final = calculate_standings(projected)

                result = next(
                    team for team in final
                    if team["team_key"] == TEAM_KEY
                )

                rival = max(
                    team["total_roto_points"]
                    for team in final
                    if team["team_key"] != TEAM_KEY
                )

                results.append({
                    "competitor_assumption": (
                        "full_utilization"
                        if competitor_full
                        else "current_pace"
                    ),
                    "quality": quality,
                    "extra_goalie_games": extra,
                    "assumed_win_rate": win_rate,
                    "assumed_gaa": gaa,
                    "assumed_sv": sv,
                    "additional_expected_wins": round(
                        extra * win_rate, 4
                    ),
                    "projected_rank": result["rank"],
                    "projected_points":
                        result["total_roto_points"],
                    "margin": round(
                        result["total_roto_points"] - rival,
                        2,
                    ),
                    "projected_gaa": round(stats["23"], 4),
                    "projected_sv": round(stats["26"], 6),
                    "category_points":
                        result["roto_points"],
                })

    summaries = []

    for extra in extra_options:
        group = [
            item for item in results
            if item["extra_goalie_games"] == extra
        ]

        summaries.append({
            "extra_goalie_games": extra,
            "minimum_points": min(
                item["projected_points"]
                for item in group
            ),
            "maximum_points": max(
                item["projected_points"]
                for item in group
            ),
            "minimum_margin": min(
                item["margin"] for item in group
            ),
            "maximum_margin": max(
                item["margin"] for item in group
            ),
            "worst_rank": max(
                item["projected_rank"] for item in group
            ),
        })

    # Maximize worst-case margin among tested scenarios.
    # Prefer fewer additional games when margins tie.
    preferred = max(
        summaries,
        key=lambda item: (
            item["minimum_margin"],
            -item["extra_goalie_games"],
        ),
    )

    return {
        "scenario_count": len(results),
        "scenarios": results,
        "summaries": summaries,
        "preferred_tested_target": preferred,
        "limitations": [
            "Scenario coverage is not a win probability.",
            "Baseline production rates remain constant.",
            "Extra appearances assume 60 minutes.",
            "No additional shutouts assumed.",
            "Goalie quality assumptions are hypothetical.",
            "Schedule feasibility is not evaluated.",
            "Only tested appearance targets are compared.",
        ],
    }


def main():
    from analysis.championship.daily_standings import analytical_league
    usage = load_games_usage()
    league = analytical_league(load_json, usage)

    result = build_forecast(
        league["standings"],
        usage,
    )

    print("=" * 70)
    print("REST-OF-SEASON CHAMPIONSHIP SCENARIOS")
    print("=" * 70)

    print("Snapshot:", result["snapshot_date"])
    print("Season ends:", result["season_end"])
    print("Current rank:", result["current_rank"])
    print("Current points:", result["current_points"])

    for scenario in result["scenarios"].values():
        print("\n" + "=" * 70)
        print(scenario["description"].upper())
        print("=" * 70)

        print(
            "Projected rank:",
            scenario["projected_rank"],
        )

        print(
            "Projected points:",
            scenario["projected_points"],
        )

        print(
            "Gap to first:",
            scenario["gap_to_first"],
        )

        print(
            "Projected leader:",
            scenario["projected_leader"],
        )

        print("\nPROJECTED FINAL STANDINGS")

        for team in scenario["standings"]:
            print(
                f"{team['rank']:2}. "
                f"{team['name']:30} "
                f"{team['total_roto_points']:6.1f}"
            )

        print("\nCATEGORY POINT CHANGES")

        for category, change in (
            scenario["category_changes"].items()
        ):
            print(
                f"{category:24} {change:+.1f}"
            )

        print("\nPROJECTED GAMES")
        print(
            scenario["my_team"]["forecast_games"]
        )

    print("\nLIMITATIONS")

    for limitation in result["limitations"]:
        print("-", limitation)

    result["sensitivity"] = build_sensitivity(
        league["standings"],
        result,
    )

    sensitivity = result["sensitivity"]

    print("\n" + "=" * 70)
    print("CHAMPIONSHIP SENSITIVITY SUMMARY")
    print("=" * 70)

    print(
        "Scenarios:",
        sensitivity["scenario_count"],
    )

    for item in sensitivity["summaries"]:
        print(
            "Extra goalie games:",
            item["extra_goalie_games"],
            "| Points:",
            item["minimum_points"],
            "to",
            item["maximum_points"],
            "| Worst margin:",
            item["minimum_margin"],
            "| Worst rank:",
            item["worst_rank"],
        )

    print("\nPreferred tested utilization target:")
    print(sensitivity["preferred_tested_target"])

    save_json("season_forecast.json", result)

    print("\nSaved: data/season_forecast.json")
    print("No Yahoo transactions performed.")


if __name__ == "__main__":
    main()
