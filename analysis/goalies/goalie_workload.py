"""Offline goalie workload and schedule capacity simulation."""

import math

from collections import defaultdict
from datetime import date, timedelta
from itertools import product


def validate_probability(value):
    value = float(value)

    if not math.isfinite(value) or not 0 <= value <= 1:
        raise ValueError("Invalid starter probability.")

    return value


def build_probability_schedule(rows, target_date):
    """Convert individual workload estimates into daily probabilities.

    Probabilities are heuristic estimates, not confirmed starts.
    """

    target = date.fromisoformat(str(target_date))

    dates = [
        (target + timedelta(days=i)).isoformat()
        for i in range(14)
    ]

    schedule = {day: [] for day in dates}
    unresolved = []
    seen = set()

    for row in rows:
        key = row["player_key"]

        if key in seen:
            raise ValueError("Duplicate goalie.")

        seen.add(key)

        if row.get("status") not in ("", "Unflagged"):
            continue

        estimated = row.get("estimated_starts_next_14")

        if (
            not row.get("schedule_complete")
            or estimated is None
            or not row.get("team")
        ):
            unresolved.append(row["name"])
            continue

        game_dates = sorted(
            set(row["game_dates"]) & set(dates)
        )

        estimated = float(estimated)

        if not math.isfinite(estimated):
            raise ValueError("Invalid workload estimate.")

        if not 0 <= estimated <= len(game_dates):
            raise ValueError(
                "Estimated starts exceed scheduled games."
            )

        if not game_dates:
            continue

        probability = validate_probability(
            estimated / len(game_dates)
        )

        for day in game_dates:
            schedule[day].append({
                "player_key": key,
                "name": row["name"],
                "team": row["team"],
                "probability": probability,
            })

    return schedule, unresolved


def team_outcomes(goalies):
    """Mutually exclusive starting outcomes for one NHL team."""

    probabilities = [
        validate_probability(g["probability"])
        for g in goalies
    ]

    total = sum(probabilities)

    # If independent workload estimates exceed the
    # team's capacity, normalize them proportionally.
    scale = max(1.0, total)

    outcomes = [
        (g["player_key"], p / scale)
        for g, p in zip(goalies, probabilities)
    ]

    remaining = max(
        0.0,
        1.0 - sum(p for _, p in outcomes),
    )

    outcomes.append((None, remaining))

    return outcomes


def daily_start_distribution(goalies):
    """Distribution of available starters for one day."""

    teams = defaultdict(list)
    seen = set()

    for goalie in goalies:
        key = goalie["player_key"]

        if key in seen:
            raise ValueError("Duplicate daily goalie.")

        seen.add(key)

        if not goalie.get("team"):
            raise ValueError("Missing NHL team.")

        teams[goalie["team"]].append(goalie)

    groups = [
        team_outcomes(group)
        for group in teams.values()
    ]

    distribution = defaultdict(float)

    for outcome in product(*groups):
        probability = math.prod(
            chance for _, chance in outcome
        )

        starters = sum(
            key is not None for key, _ in outcome
        )

        distribution[starters] += probability

    return dict(distribution)


def simulate_workload(
    rows,
    target_date,
    remaining_games,
    goalie_slots=2,
):
    """Estimate usable starts under daily and season limits."""

    if type(remaining_games) is not int or remaining_games < 0:
        raise ValueError("Invalid remaining games.")

    if type(goalie_slots) is not int or goalie_slots < 1:
        raise ValueError("Invalid goalie slot capacity.")

    schedule, unresolved = build_probability_schedule(
        rows, target_date
    )

    # Distribution of cumulative usable starts.
    cumulative = {0: 1.0}

    daily_results = []
    raw_expected = 0.0
    daily_capacity_expected = 0.0

    for day, goalies in schedule.items():
        distribution = daily_start_distribution(
            goalies
        )

        expected = sum(
            count * chance
            for count, chance in distribution.items()
        )

        usable = sum(
            min(count, goalie_slots) * chance
            for count, chance in distribution.items()
        )

        raw_expected += expected
        daily_capacity_expected += usable

        next_cumulative = defaultdict(float)

        for used, previous_probability in cumulative.items():
            for count, chance in distribution.items():
                total = min(
                    remaining_games,
                    used + min(count, goalie_slots),
                )

                next_cumulative[total] += (
                    previous_probability * chance
                )

        cumulative = dict(next_cumulative)

        daily_results.append({
            "date": day,
            "goalies_scheduled": len(goalies),
            "expected_starters": round(expected, 6),
            "expected_usable_starts": round(usable, 6),
            "expected_slot_conflicts": round(
                expected - usable, 6
            ),
            "probability_no_starter": round(
                distribution.get(0, 0.0), 6
            ),
            "probability_exceeding_slots": round(
                sum(
                    chance
                    for count, chance in distribution.items()
                    if count > goalie_slots
                ),
                6,
            ),
        })

    expected_usable = sum(
        count * chance
        for count, chance in cumulative.items()
    )

    return {
        "goalie_slots": goalie_slots,
        "remaining_season_games": remaining_games,
        "expected_available_starts": round(
            raw_expected, 6
        ),
        "expected_usable_starts": round(
            expected_usable, 6
        ),
        "expected_daily_slot_losses": round(
            raw_expected - daily_capacity_expected,
            6,
        ),
        "expected_season_cap_losses": round(
            daily_capacity_expected - expected_usable,
            6,
        ),
        "unresolved_goalies": unresolved,
        "complete": not unresolved,
        "daily_results": daily_results,
        "limitations": [
            "Starter probabilities are workload heuristics.",
            "Different NHL teams are modeled independently.",
            "Daily outcomes are modeled independently.",
            "Same-team starters are mutually exclusive.",
            "Matchup quality is not yet included.",
            "Relief appearances are not modeled.",
            "No future injury recovery is assumed.",
            "No automatic Yahoo transactions.",
        ],
    }

def daily_selected_outcomes(goalies, priorities, slots):
    """Enumerate selected goalie identities.

    Assumes available starters are known before
    lineup selection. This is an optimistic
    capacity model, not a lineup-lock simulation.
    """

    if type(slots) is not int or slots < 1:
        raise ValueError("Invalid goalie slot capacity.")

    teams = defaultdict(list)
    seen = set()

    for goalie in goalies:
        key = goalie["player_key"]

        if key in seen:
            raise ValueError("Duplicate daily goalie.")

        seen.add(key)

        if not goalie.get("team"):
            raise ValueError("Missing NHL team.")

        if key not in priorities:
            raise ValueError(
                f"Missing selection priority: {key}"
            )

        if not math.isfinite(float(priorities[key])):
            raise ValueError("Invalid selection priority.")

        teams[goalie["team"]].append(goalie)

    groups = [
        team_outcomes(group)
        for group in teams.values()
    ]

    distribution = defaultdict(float)

    for outcome in product(*groups):
        chance = math.prod(
            probability
            for _, probability in outcome
        )

        if chance <= 0:
            continue

        starters = [
            key for key, _ in outcome
            if key is not None
        ]

        starters.sort(
            key=lambda key: (
                -priorities[key],
                key,
            )
        )

        selected = tuple(starters[:slots])

        distribution[selected] += chance

    return dict(distribution)


def allocate_workload(
    rows,
    target_date,
    remaining_games,
    priorities,
    goalie_slots=2,
):
    """Expected player-specific usable starts."""

    if (
        type(remaining_games) is not int
        or remaining_games < 0
    ):
        raise ValueError("Invalid remaining games.")

    if (
        type(goalie_slots) is not int
        or goalie_slots < 1
    ):
        raise ValueError("Invalid goalie slot capacity.")

    schedule, unresolved = build_probability_schedule(
        rows, target_date
    )

    cumulative = {0: 1.0}

    allocated = {
        row["player_key"]: 0.0
        for row in rows
    }

    daily_results = []

    for day, goalies in schedule.items():
        outcomes = daily_selected_outcomes(
            goalies,
            priorities,
            goalie_slots,
        )

        next_cumulative = defaultdict(float)
        daily_allocated = defaultdict(float)

        for used, previous_chance in cumulative.items():
            capacity = max(
                0, remaining_games - used
            )

            for selected, chance in outcomes.items():
                probability = previous_chance * chance

                accepted = selected[:capacity]

                for key in accepted:
                    allocated[key] += probability
                    daily_allocated[key] += probability

                next_cumulative[
                    used + len(accepted)
                ] += probability

        cumulative = dict(next_cumulative)

        daily_results.append({
            "date": day,
            "expected_starts": dict(daily_allocated),
            "expected_total": sum(
                daily_allocated.values()
            ),
        })

    expected_total = sum(allocated.values())

    distribution_total = sum(
        used * chance
        for used, chance in cumulative.items()
    )

    if not math.isclose(
        expected_total,
        distribution_total,
        abs_tol=1e-8,
    ):
        raise RuntimeError(
            "Workload allocation is inconsistent."
        )

    if expected_total > remaining_games + 1e-8:
        raise RuntimeError("Season cap exceeded.")

    return {
        "expected_usable_starts": expected_total,
        "player_starts": allocated,
        "daily_results": daily_results,
        "unresolved_goalies": unresolved,
        "complete": not unresolved,
        "goalie_slots": goalie_slots,
        "remaining_season_games": remaining_games,
    }
