"""Category-aware, read-only goalie combination optimization."""

from itertools import combinations, product
from math import isfinite

from scripts.decision_engine import (
    find_my_team,
    simulate_category_changes,
)

from analysis.championship.games_limits import load_games_usage


MAX_GOALIE_SLOTS = 2

# Initial configurable strategy parameters.
MIN_START_PROBABILITY = 0.75
WIN_UTILITY = 0.25
APPEARANCE_UTILITY = 0.10


def number(value):
    try:
        value = float(value)
        return value if isfinite(value) else None
    except (TypeError, ValueError):
        return None


def goalie_projection(goalie):
    probability = number(
        goalie.get("start_probability")
    )

    if goalie.get("starter_status") == "CONFIRMED STARTER":
        probability = 1.0

    win_probability = number(
        goalie.get("team_win_probability")
    )

    shots = number(
        goalie.get("projected_shots")
    )

    saves = number(
        goalie.get("projected_saves")
    )

    if any(
        value is None
        for value in (
            probability,
            win_probability,
            shots,
            saves,
        )
    ):
        return None

    if not (
        0 <= probability <= 1
        and 0 <= win_probability <= 1
        and shots > 0
        and 0 <= saves <= shots
    ):
        return None

    return {
        "name": goalie["name"],
        "start_probability": probability,
        "win_probability": win_probability,
        "shots": shots,
        "saves": saves,
        "goals_against": shots - saves,
        "minutes": 60.0,
    }


def team_goalie_totals(standings):
    stats = find_my_team(standings)["stats"]

    shots = number(stats.get("24"))
    saves = number(stats.get("25"))
    goals_against = number(stats.get("22"))
    gaa = number(stats.get("23"))
    sv = number(stats.get("26"))

    if any(
        value is None
        for value in (
            shots, saves, goals_against, gaa, sv
        )
    ):
        raise ValueError(
            "Missing team goaltending totals."
        )

    if (
        gaa <= 0
        or shots <= 0
        or goals_against <= 0
        or not 0 <= saves <= shots
    ):
        raise ValueError(
            "Invalid team goaltending totals."
        )

    return {
        "shots": shots,
        "saves": saves,
        "goals_against": goals_against,
        "gaa": gaa,
        "sv": sv,
        "minutes": goals_against * 60 / gaa,
    }


def outcome_options(goalie):
    start = goalie["start_probability"]
    win = goalie["win_probability"]

    return [
        (1 - start, False, 0),
        (start * (1 - win), True, 0),
        (start * win, True, 1),
    ]


def evaluate_combination(
    standings,
    goalies,
    shortfall,
):
    totals = team_goalie_totals(standings)

    expected_roto_gain = 0.0
    expected_gap_reduction = 0.0
    expected_wins = 0.0
    expected_appearances = 0.0
    expected_gaa = 0.0
    expected_sv = 0.0
    downside_probability = 0.0

    outcomes = [
        outcome_options(goalie)
        for goalie in goalies
    ]

    for scenario in product(*outcomes):
        probability = 1.0
        wins = 0
        appearances = 0

        shots = totals["shots"]
        saves = totals["saves"]
        ga = totals["goals_against"]
        minutes = totals["minutes"]

        for goalie, outcome in zip(
            goalies, scenario
        ):
            chance, started, won = outcome
            probability *= chance

            if not started:
                continue

            appearances += 1
            wins += won

            shots += goalie["shots"]
            saves += goalie["saves"]
            ga += goalie["goals_against"]
            minutes += goalie["minutes"]

        if probability <= 0:
            continue

        gaa = ga * 60 / minutes
        sv = saves / shots

        changes = {
            "19": wins,
            "23": gaa - totals["gaa"],
            "26": sv - totals["sv"],
        }

        # Avoid changing ratios in a no-start scenario.
        if appearances == 0:
            changes["23"] = 0
            changes["26"] = 0
            gaa = totals["gaa"]
            sv = totals["sv"]

        impact = simulate_category_changes(
            standings,
            changes,
        )

        expected_roto_gain += (
            probability * impact["roto_gain"]
        )

        expected_gap_reduction += (
            probability * impact["gap_reduction"]
        )

        expected_wins += probability * wins

        expected_appearances += (
            probability * appearances
        )

        expected_gaa += probability * gaa
        expected_sv += probability * sv

        if impact["roto_gain"] < 0:
            downside_probability += probability

    utilization_bonus = (
        APPEARANCE_UTILITY
        * min(expected_appearances, shortfall)
    )

    utility = (
        expected_roto_gain
        + WIN_UTILITY * expected_wins
        + utilization_bonus
    )

    return {
        "goalies": [
            goalie["name"] for goalie in goalies
        ],
        "expected_roto_gain": round(
            expected_roto_gain, 4
        ),
        "expected_gap_reduction": round(
            expected_gap_reduction, 4
        ),
        "expected_wins": round(
            expected_wins, 4
        ),
        "expected_appearances": round(
            expected_appearances, 4
        ),
        "expected_team_gaa": round(
            expected_gaa, 4
        ),
        "expected_team_sv": round(
            expected_sv, 4
        ),
        "modeled_downside_probability": round(
            downside_probability, 4
        ),
        "utility": round(utility, 4),
    }


def optimize_goalies(standings, goalies):
    usage = load_games_usage()
    limits = usage["positions"]["G"]

    result = {
        "remaining_games": limits["remaining"],
        "projected_shortfall": limits["shortfall"],
        "snapshot_stale": usage["stale"],
        "recommendations": [],
        "combinations": [],
        "decision": "REVIEW",
    }

    eligible = []
    unresolved = []

    for goalie in goalies:
        name = goalie["name"]

        if goalie.get("unavailable"):
            action = "HOLD ON IR"
            reason = "Injury or availability flag."

        elif goalie.get("locked"):
            action = "KEEP"
            reason = "Game already locked."
            unresolved.append(name)

        elif not goalie.get("has_game"):
            action = "NO GAME"
            reason = "No scheduled game."

        elif usage["stale"]:
            action = "MONITOR"
            reason = "Games usage snapshot is stale."
            unresolved.append(name)

        elif goalie.get("stale"):
            action = "MONITOR"
            reason = "Goalie projections are stale."
            unresolved.append(name)

        else:
            projection = goalie_projection(goalie)

            if projection is None:
                action = "MONITOR"
                reason = "Matchup projections unavailable."
                unresolved.append(name)

            elif (
                projection["start_probability"]
                < MIN_START_PROBABILITY
            ):
                action = "MONITOR"
                reason = "Starting probability too low."
                unresolved.append(name)

            else:
                action = "REVIEW START"
                reason = "Eligible for combination analysis."
                eligible.append(projection)

        result["recommendations"].append({
            "name": name,
            "action": action,
            "reason": reason,
        })

    if usage["stale"]:
        result["best_combination"] = None
        result["unresolved_goalies"] = unresolved
        result["limitations"] = ["Verify current Yahoo games limits."]
        return result

    capacity = min(
        MAX_GOALIE_SLOTS,
        limits["remaining"],
    )

    scenarios = []

    for size in range(
        min(capacity, len(eligible)) + 1
    ):
        for group in combinations(eligible, size):
            scenarios.append(
                evaluate_combination(
                    standings,
                    group,
                    limits["shortfall"],
                )
            )

    scenarios.sort(
        key=lambda item: (
            item["utility"],
            item["expected_roto_gain"],
        ),
        reverse=True,
    )

    result["combinations"] = scenarios
    result["best_combination"] = scenarios[0]
    result["unresolved_goalies"] = unresolved

    selected = set(scenarios[0]["goalies"])

    for item in result["recommendations"]:
        if item["action"] != "REVIEW START":
            continue

        if item["name"] in selected:
            item["action"] = "PREFERRED START"
            item["reason"] = (
                "Selected by category-aware "
                "combination analysis."
            )
        else:
            item["action"] = "REVIEW BENCH"
            item["reason"] = (
                "Not selected by the current model."
            )

    # Do not issue definitive lineup changes while
    # projections or locked-slot information are missing.
    result["decision"] = (
        "PARTIAL REVIEW"
        if unresolved
        else "COMBINATION REVIEW"
    )

    result["limitations"] = [
        "Competitor totals are held constant.",
        "Goalie minutes are approximated.",
        "Projected appearances assume 60 minutes.",
        "Start and win outcomes are modeled independently "
        "between goalies.",
        "Actual scoring variability is not modeled.",
        "Shutout probabilities are not modeled.",
        "Locked and unresolved goalie slots require review.",
        "No Yahoo transactions are performed.",
    ]

    return result


def main():
    import json
    import sys
    from pathlib import Path

    if len(sys.argv) != 2:
        raise SystemExit(
            "Usage: python goalie_optimizer.py "
            "<gm-review-file>"
        )

    text = Path(sys.argv[1]).read_text(
        encoding="utf-8"
    )

    start = text.index("{")

    report, _ = json.JSONDecoder().raw_decode(
        text[start:]
    )

    result = optimize_goalies(
        report["standings"],
        report["daily"]["goalies"],
    )

    print("=" * 65)
    print("CATEGORY-AWARE GOALIE OPTIMIZER")
    print("=" * 65)

    print(
        "\nRemaining games:",
        result["remaining_games"],
    )

    print(
        "Projected shortfall:",
        result["projected_shortfall"],
    )

    print("\nGOALIE RECOMMENDATIONS")

    for item in result["recommendations"]:
        print(
            item["name"],
            "|",
            item["action"],
            "|",
            item["reason"],
        )

    print("\nCOMBINATION SCENARIOS")

    for item in result["combinations"]:
        print(json.dumps(item, indent=2))

    print("\nFINAL DECISION")
    print(result["decision"])

    path = (
        Path(__file__).resolve().parents[2]
        / "data"
        / "goalie_optimization.json"
    )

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