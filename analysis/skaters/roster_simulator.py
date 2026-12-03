"""Read-only fantasy roster utilization and transaction simulation."""

import json
import sys

from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[2] / "data"

POSITIONS = ("C", "LW", "RW", "D")

DAILY_SLOTS = {
    "C": 2,
    "LW": 2,
    "RW": 2,
    "D": 4,
}

CATEGORIES = (
    "goals",
    "assists",
    "plus_minus",
    "ppp",
    "shots",
    "blocks",
)

# Initial category utility weights.
# These will later come from league category analysis.
CATEGORY_WEIGHTS = {
    "goals": 2.5,
    "assists": 1.0,
    "plus_minus": 1.2,
    "ppp": 1.8,
    "shots": 0.65,
    "blocks": 0.15,
}

UNAVAILABLE = {
    "IR",
    "IR+",
    "IR-LT",
    "O",
    "OUT",
    "DTD",
    "SUSP",
    "NA",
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


def eligible_positions(player):
    positions = player.get("positions", [])

    if isinstance(positions, str):
        positions = positions.replace(
            "/", ","
        ).split(",")

    return tuple(
        position
        for position in POSITIONS
        if position in positions
    )


def player_available(player):
    status = str(
        player.get("status") or ""
    ).upper().strip()

    return (
        status not in UNAVAILABLE
        and bool(eligible_positions(player))
        and not player.get("missing_categories")
        and player.get("schedule_complete", False)
    )


def player_utility(player, weights):
    rates = player["rates"]

    if any(
        rates.get(category) is None
        for category in CATEGORIES
    ):
        raise ValueError(
            f"Incomplete rates: {player['name']}"
        )

    return sum(
        rates[category] * weights[category]
        for category in CATEGORIES
    )


def empty_totals():
    return {
        category: 0.0
        for category in CATEGORIES
    }


def optimize_day(players, slots, weights):
    """Find the highest-utility legal daily assignment."""

    players = sorted(
        players,
        key=lambda p: p["player_key"],
    )

    utilities = [
        player_utility(player, weights)
        for player in players
    ]

    eligibility = [
        eligible_positions(player)
        for player in players
    ]

    initial_capacity = tuple(
        slots.get(position, 0)
        for position in POSITIONS
    )

    @lru_cache(maxsize=None)
    def solve(index, capacity):
        if index == len(players):
            return 0.0, ()

        # Option 1: bench this player.
        best_score, best_assignments = solve(
            index + 1,
            capacity,
        )

        # Option 2: start at an eligible position.
        for position in eligibility[index]:
            slot_index = POSITIONS.index(position)

            if capacity[slot_index] <= 0:
                continue

            remaining = list(capacity)
            remaining[slot_index] -= 1

            score, assignments = solve(
                index + 1,
                tuple(remaining),
            )

            score += utilities[index]

            if score > best_score + 1e-9:
                best_score = score
                best_assignments = (
                    (index, position),
                ) + assignments

        return best_score, best_assignments

    score, assignments = solve(
        0,
        initial_capacity,
    )

    starters = [
        {
            "player_key": players[index]["player_key"],
            "name": players[index]["name"],
            "position": position,
            "rates": players[index]["rates"],
        }
        for index, position in assignments
    ]

    starting_keys = {
        player["player_key"]
        for player in starters
    }

    bench = [
        player["name"]
        for player in players
        if player["player_key"] not in starting_keys
    ]

    return {
        "utility": score,
        "starters": starters,
        "bench": bench,
    }


def simulate_roster(
    roster,
    start_date,
    days=14,
    weights=None,
    remaining_games=None,
):
    weights = (
        CATEGORY_WEIGHTS
        if weights is None
        else weights
    )

    start = date.fromisoformat(
        str(start_date)
    )

    remaining = None

    if remaining_games is not None:
        remaining = {
            position: max(
                0,
                int(remaining_games[position]),
            )
            for position in POSITIONS
        }

    totals = empty_totals()

    appearances = {
        player["player_key"]: 0
        for player in roster
    }

    scheduled_appearances = {
        player["player_key"]: 0
        for player in roster
    }

    position_usage = {
        position: 0
        for position in POSITIONS
    }

    daily = []
    total_utility = 0.0

    excluded = [
        player["name"]
        for player in roster
        if not player_available(player)
    ]

    for offset in range(days):
        current_date = (
            start + timedelta(days=offset)
        ).isoformat()

        playing = [
            player
            for player in roster
            if player_available(player)
            and current_date in player.get(
                "schedule_14", []
            )
        ]

        for player in playing:
            scheduled_appearances[
                player["player_key"]
            ] += 1

        slots = dict(DAILY_SLOTS)

        if remaining is not None:
            slots = {
                position: min(
                    slots[position],
                    remaining[position],
                )
                for position in POSITIONS
            }

        result = optimize_day(
            playing,
            slots,
            weights,
        )

        total_utility += result["utility"]

        for player in result["starters"]:
            key = player["player_key"]
            position = player["position"]

            appearances[key] += 1
            position_usage[position] += 1

            if remaining is not None:
                remaining[position] -= 1

            for category in CATEGORIES:
                totals[category] += (
                    player["rates"][category]
                )

        daily.append({
            "date": current_date,
            "starters": result["starters"],
            "bench_with_games": result["bench"],
        })

    utilization = []

    for player in roster:
        key = player["player_key"]
        scheduled = scheduled_appearances[key]
        used = appearances[key]

        utilization.append({
            "player_key": key,
            "name": player["name"],
            "scheduled": scheduled,
            "usable": used,
            "benched_games": scheduled - used,
        })

    return {
        "days": days,
        "start_date": str(start_date),
        "totals": {
            category: round(value, 4)
            for category, value in totals.items()
        },
        "utility": round(total_utility, 4),
        "total_starts": sum(appearances.values()),
        "position_usage": position_usage,
        "remaining_games": remaining,
        "caps_enforced": remaining is not None,
        "utilization": utilization,
        "excluded_players": excluded,
        "daily": daily,
    }


def compare_transaction(
    roster,
    add_player,
    drop_player,
    baseline,
    start_date,
    days=14,
    weights=None,
    remaining_games=None,
):
    replacement = [
        player
        for player in roster
        if player["player_key"]
        != drop_player["player_key"]
    ]

    replacement.append(add_player)

    after = simulate_roster(
        replacement,
        start_date,
        days,
        weights,
        remaining_games,
    )

    changes = {
        category: round(
            after["totals"][category]
            - baseline["totals"][category],
            4,
        )
        for category in CATEGORIES
    }

    add_usage = next(
        player
        for player in after["utilization"]
        if player["player_key"]
        == add_player["player_key"]
    )

    drop_usage = next(
        player
        for player in baseline["utilization"]
        if player["player_key"]
        == drop_player["player_key"]
    )

    return {
        "add": add_player["name"],
        "add_key": add_player["player_key"],
        "drop": drop_player["name"],
        "drop_key": drop_player["player_key"],
        "days": days,
        "category_changes": changes,
        "utility_gain": round(
            after["utility"] - baseline["utility"],
            4,
        ),
        "starts_gained": (
            after["total_starts"]
            - baseline["total_starts"]
        ),
        "add_scheduled_games":
            add_usage["scheduled"],
        "add_usable_games":
            add_usage["usable"],
        "drop_scheduled_games":
            drop_usage["scheduled"],
        "drop_usable_games":
            drop_usage["usable"],
        "add_confidence":
            add_player.get("confidence"),
        "drop_confidence":
            drop_player.get("confidence"),
        "decision": "REVIEW",
    }


def preserves_position_coverage(
    roster,
    add_player,
    drop_player,
):
    replacement = [
        player
        for player in roster
        if player["player_key"]
        != drop_player["player_key"]
    ] + [add_player]

    for position, minimum in DAILY_SLOTS.items():
        before = sum(
            position in eligible_positions(player)
            for player in roster
            if player_available(player)
        )

        after = sum(
            position in eligible_positions(player)
            for player in replacement
            if player_available(player)
        )

        if after < min(before, minimum):
            return False

    return True


def screen_transactions(
    roster,
    candidates,
    start_date,
    days=14,
    remaining_games=None,
    weights=None,
):
    baseline = simulate_roster(
        roster,
        start_date,
        days,
        weights=weights,
        remaining_games=remaining_games,
    )

    results = []
    evaluated = 0

    roster_keys = {
        player["player_key"]
        for player in roster
    }

    for add_player in candidates:
        if add_player["player_key"] in roster_keys:
            continue

        if not player_available(add_player):
            continue

        for drop_player in roster:
            if not player_available(drop_player):
                continue

            if drop_player.get("undroppable"):
                continue

            if not preserves_position_coverage(
                roster,
                add_player,
                drop_player,
            ):
                continue

            result = compare_transaction(
                roster,
                add_player,
                drop_player,
                baseline,
                start_date,
                days,
                weights=weights,
                remaining_games=remaining_games,
            )

            evaluated += 1

            if result["utility_gain"] > 0:
                results.append(result)

    results.sort(
        key=lambda item: item["utility_gain"],
        reverse=True,
    )

    return {
        "baseline": baseline,
        "evaluated": evaluated,
        "positive_candidates": len(results),
        "transactions": results,
    }


def main():
    projection_data = load_json(
        "player_projections.json"
    )

    analysis = load_json(
        "player_analysis.json"
    )

    projections = projection_data["players"]

    start_date = (
        sys.argv[1]
        if len(sys.argv) > 1
        else projection_data["date"]
    )

    if start_date != projection_data["date"]:
        raise SystemExit(
            "Projection date mismatch. "
            "Run projection_engine.py first."
        )

    roster = []
    candidates = []
    missing_roster = []

    for player in analysis["skaters"]:
        key = player["player_key"]
        projection = projections.get(key)

        if projection is None:
            if player.get("my_player"):
                missing_roster.append(
                    player["name"]
                )
            continue

        record = {
            **projection,
            "undroppable": player.get(
                "is_undroppable",
                False,
            ) in (True, 1, "1"),
        }

        if player.get("my_player"):
            roster.append(record)

        elif (
            player.get("available")
            and player.get("healthy")
        ):
            candidates.append(record)

    if missing_roster:
        raise SystemExit(
            "Missing roster projections: "
            + ", ".join(missing_roster)
        )

    if not roster:
        raise SystemExit(
            "No rostered skaters found."
        )

    if any(
        not player.get("schedule_complete")
        or player.get("missing_categories")
        for player in roster
    ):
        raise SystemExit(
            "Incomplete roster data. "
            "Refresh before simulation."
        )

    # Optional explicit remaining games file.
    # Do not infer caps from projected games.
    from analysis.championship.games_limits import remaining_games as get_remaining_games

    remaining_games = get_remaining_games(
        require_fresh=True
    )

    print("=" * 65)
    print("FANTASY ROSTER UTILIZATION SIMULATOR")
    print("=" * 65)

    print("Start date:", start_date)
    print("Rostered skaters:", len(roster))
    print("Waiver candidates:", len(candidates))
    print(
        "Season games caps:",
        "ENFORCED"
        if remaining_games is not None
        else "NOT PROVIDED",
    )

    strategy = load_json("category_strategy.json")
    weights = strategy["skater_weights"]

    if set(weights) != set(CATEGORIES):
        raise ValueError("Invalid category weights.")

    from math import isfinite

    if any(
        not isfinite(float(value)) or float(value) <= 0
        for value in weights.values()
    ):
        raise ValueError("Invalid category weight values.")

    weights = {
        key: float(value)
        for key, value in weights.items()
    }

    print("\nDynamic category weights:")
    print(weights)

    output = {
        "date": start_date,
        "category_weights": weights,
        "horizons": {},
        "limitations": [
            "Daily optimization is sequential.",
            "Future player availability is uncertain.",
            "Short-term utility is not roto points.",
            "No live lineup lock validation.",
            "Goalies evaluated separately.",
            "Transactions are screening candidates only.",
        ],
    }

    for days in (7, 14):
        result = screen_transactions(
            roster,
            candidates,
            start_date,
            days,
            remaining_games,
            weights=weights,
        )

        output["horizons"][str(days)] = result

        baseline = result["baseline"]

        print("\n" + "=" * 65)
        print(f"{days}-DAY ROSTER SIMULATION")
        print("=" * 65)

        print(
            "Projected starts:",
            baseline["total_starts"],
        )

        print(
            "Position usage:",
            baseline["position_usage"],
        )

        print("\nROSTER UTILIZATION")

        for player in baseline["utilization"]:
            print(
                f"{player['name']:24} "
                f"Scheduled: {player['scheduled']:2} "
                f"Usable: {player['usable']:2} "
                f"Benched: {player['benched_games']:2}"
            )

        print("\nProjected category totals:")
        print(baseline["totals"])

        print(
            "\nTransactions evaluated:",
            result["evaluated"],
        )

        print(
            "Positive utility candidates:",
            result["positive_candidates"],
        )

        print("\nTOP 10 TRANSACTION SCENARIOS")

        for item in result["transactions"][:10]:
            print(
                f"\nADD {item['add']} / "
                f"DROP {item['drop']}"
            )

            print(
                "Utility improvement:",
                item["utility_gain"],
            )

            print(
                "Additional roster starts:",
                item["starts_gained"],
            )

            print(
                "Incoming usable games:",
                item["add_usable_games"],
                "/",
                item["add_scheduled_games"],
            )

            print(
                "Outgoing usable games:",
                item["drop_usable_games"],
                "/",
                item["drop_scheduled_games"],
            )

            print(
                "Category changes:",
                item["category_changes"],
            )

            print("Decision:", item["decision"])

    save_json(
        "roster_simulation.json",
        output,
    )

    print("\nSaved: data/roster_simulation.json")
    print("No Yahoo transactions performed.")


if __name__ == "__main__":
    main()