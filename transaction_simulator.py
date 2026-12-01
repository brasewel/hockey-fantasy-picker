
import json

from config import BASE_DIR

DATA_DIR = BASE_DIR / "data"

CATEGORIES = {
    "1": "Goals",
    "2": "Assists",
    "4": "Plus/Minus",
    "8": "PPP",
    "14": "Shots",
    "32": "Blocks",
}

PLAYABLE_POSITIONS = {"C", "LW", "RW", "D"}

# Equal-appearance comparison, not a season forecast.
SCENARIO_GAMES = 20
MIN_ADD_GAMES = 10
MIN_SCORE_GAIN = 1.0


def load_json(filename):
    with (DATA_DIR / filename).open() as f:
        return json.load(f)


def positions(player):
    return (
        set(player.get("positions", []))
        & PLAYABLE_POSITIONS
    )


def roster_coverage(roster):
    return {
        position: sum(
            position in positions(player)
            for player in roster
        )
        for position in PLAYABLE_POSITIONS
    }


def preserves_coverage(roster, drop, add):
    updated = [
        p for p in roster
        if p["player_key"] != drop["player_key"]
    ] + [add]

    before = roster_coverage(roster)
    after = roster_coverage(updated)

    minimum = {
        "C": 2,
        "LW": 2,
        "RW": 2,
        "D": 4,
    }

    for position, required in minimum.items():
        if after[position] < required:
            return False

    return True


def compare_players(drop, add):
    changes = {}

    for stat_id, category in CATEGORIES.items():
        difference = (
            add["rates"][stat_id]
            - drop["rates"][stat_id]
        )

        changes[category] = round(
            difference * SCENARIO_GAMES, 2
        )

    return changes


def simulate_transactions(my_roster, available):
    results = []
    evaluated = 0

    for drop in my_roster:

        if drop.get("undroppable"):
            continue

        if drop.get("keeper"):
            continue

        for add in available:

            # Compare players with overlapping
            # positional eligibility.
            if not positions(drop) & positions(add):
                continue

            if not preserves_coverage(
                my_roster, drop, add
            ):
                continue

            evaluated += 1

            score_gain = (
                add["score"] - drop["score"]
            )

            if score_gain < MIN_SCORE_GAIN:
                continue

            changes = compare_players(drop, add)

            results.append({
                "drop": drop["name"],
                "drop_key": drop["player_key"],
                "add": add["name"],
                "add_key": add["player_key"],
                "drop_score": drop["score"],
                "add_score": add["score"],
                "score_gain": round(score_gain, 4),
                "drop_positions": sorted(
                    positions(drop)
                ),
                "add_positions": sorted(
                    positions(add)
                ),
                "category_changes": changes,
                "scenario_games": SCENARIO_GAMES,
                "decision": "REVIEW",
            })

    results.sort(
        key=lambda move: move["score_gain"],
        reverse=True,
    )

    return results, evaluated


def main():
    print("=" * 70)
    print("B'S WINNING SQUAD - TRANSACTION SIMULATOR")
    print("=" * 70)

    analysis = load_json("player_analysis.json")

    skaters = analysis["skaters"]

    my_roster = [
        p for p in skaters
        if p["my_player"]
    ]

    available = [
        p for p in skaters
        if p["available"]
        and p["healthy"]
        and p["games"] >= MIN_ADD_GAMES
    ]

    print("\nMy skaters:", len(my_roster))
    print("Eligible available skaters:", len(available))

    print("\nCURRENT POSITION COVERAGE")

    for position, count in sorted(
        roster_coverage(my_roster).items()
    ):
        print(f"  {position}: {count}")

    results, evaluated = simulate_transactions(
        my_roster, available
    )

    print("\nCOMBINATIONS EVALUATED:", evaluated)
    print("Candidates passing threshold:", len(results))

    print("\nTOP 15 POTENTIAL TRANSACTIONS")

    for rank, move in enumerate(
        results[:15], start=1
    ):
        print("\n" + "-" * 60)
        print(f"{rank}. ADD: {move['add']}")
        print(f"   DROP: {move['drop']}")

        print(
            f"   Score improvement: "
            f"{move['score_gain']:+.2f}"
        )

        print(
            f"   Equal-{SCENARIO_GAMES}-game "
            "category comparison:"
        )

        for category, change in (
            move["category_changes"].items()
        ):
            print(
                f"     {category:12} "
                f"{change:+.2f}"
            )

    if not results:
        print("\nNo qualifying swaps found.")

    report = {
        "evaluated_combinations": evaluated,
        "qualifying_candidates": len(results),
        "scenario_games": SCENARIO_GAMES,
        "baseline": "HOLD",
        "recommendations": results,
        "approval_required": True,
        "screening_only": True,
    }

    output = DATA_DIR / "transaction_analysis.json"

    with output.open("w") as f:
        json.dump(report, f, indent=2)

    output.chmod(0o600)

    print("\nTransaction analysis saved.")
    print("Final decision: REVIEW or HOLD.")
    print("No roster transactions performed.")


if __name__ == "__main__":
    main()
