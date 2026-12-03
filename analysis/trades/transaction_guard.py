
"""Conservative roster transaction screening."""

import json
from pathlib import Path

from analysis.skaters.roster_simulator import (
    CATEGORY_WEIGHTS,
    CATEGORIES,
    player_utility,
)

DATA_DIR = Path(__file__).resolve().parents[2] / "data"

# Initial configurable thresholds.
MIN_LONG_TERM_GAIN = 0.10
MIN_SHORT_TERM_GAIN = 2.0
PROTECTED_TOP_SKATERS = 5
MAX_RATE_DECLINE = 0.10


def load_json(filename):
    return json.loads(
        (DATA_DIR / filename).read_text()
    )


def rate_changes(incoming, outgoing):
    return {
        category: round(
            incoming["rates"][category]
            - outgoing["rates"][category],
            4,
        )
        for category in CATEGORIES
    }


def protected_players(roster, weights):
    # Explicit core IDs are independent of weekly category weights.
    core = {"477.p." + key for key in (
        "6743", "6777", "6752", "7147", "7115", "4930",
        "6384", "7516", "8296", "8284", "6766",
    )}
    return {p["player_key"] for p in roster if p["player_key"] in core}


def evaluate_candidate(
    candidate,
    projections,
    protected,
    seven_day_candidates,
    caps_enforced,
    weights,
):
    incoming = projections[
        candidate["add_key"]
    ]

    outgoing = projections[
        candidate["drop_key"]
    ]

    incoming_value = player_utility(
        incoming, weights
    )

    outgoing_value = player_utility(
        outgoing, weights
    )

    rate_gain = (
        incoming_value - outgoing_value
    )

    relative_gain = (
        rate_gain / abs(outgoing_value)
        if abs(outgoing_value) > 1e-9
        else None
    )

    pair = (
        candidate["add_key"],
        candidate["drop_key"],
    )

    seven_day = seven_day_candidates.get(pair)

    short_gain = (
        seven_day["utility_gain"]
        if seven_day else 0
    )

    reasons = []
    risks = []

    if candidate["drop_key"] in protected:
        decision = "PROTECT / TRADE REVIEW"

        reasons.append(
            "Outgoing player is on the "
            "persistent core protection list."
        )

    elif (
        relative_gain is not None
        and relative_gain < -MAX_RATE_DECLINE
    ):
        decision = "HOLD"

        reasons.append(
            "Short-term schedule advantage "
            "does not justify the decline "
            "in projected per-game production."
        )

    elif (
        incoming.get("confidence") == "LOW"
        or outgoing.get("confidence") == "LOW"
    ):
        decision = "REVIEW"

        reasons.append(
            "Insufficient projection coverage."
        )

    elif (
        caps_enforced
        and incoming.get("season_games", 0) >= 20
        and outgoing.get("season_games", 0) >= 20
        and incoming.get("confidence") == "HIGH"
        and outgoing.get("confidence") == "HIGH"
        and player_utility(incoming, CATEGORY_WEIGHTS) >= 1.15 * max(0, player_utility(outgoing, CATEGORY_WEIGHTS))
        and relative_gain is not None
        and relative_gain >= MIN_LONG_TERM_GAIN
        and short_gain >= MIN_SHORT_TERM_GAIN
        and candidate["utility_gain"]
        >= MIN_SHORT_TERM_GAIN
    ):
        decision = "PRIORITY REVIEW"

        reasons.append(
            "Improves projected per-game value "
            "and both schedule horizons."
        )

    elif (
        candidate["starts_gained"] > 0
        and rate_gain <= 0
    ):
        decision = "STREAMING ONLY"

        reasons.append(
            "Benefit primarily comes from "
            "additional scheduled appearances."
        )

    else:
        decision = "REVIEW"

        reasons.append(
            "Potential improvement, but "
            "long-term superiority is unclear."
        )

    if not caps_enforced:
        risks.append(
            "Season games limits not enforced."
        )

    changes = rate_changes(
        incoming, outgoing
    )

    for category in (
        "goals",
        "plus_minus",
        "ppp",
        "shots",
    ):
        if changes[category] < 0:
            risks.append(
                f"Lower projected {category} "
                "per appearance."
            )

    if candidate["starts_gained"] > 0:
        risks.append(
            "Some improvement depends on "
            "short-term scheduling."
        )

    risks.extend([
        "Future availability is uncertain.",
        "Verify Yahoo transaction eligibility.",
        "Long-term value uses historical rates, "
        "not a rest-of-season forecast.",
    ])

    return {
        **candidate,
        "decision": decision,
        "reasons": reasons,
        "risks": risks,
        "incoming_per_game_utility": round(
            incoming_value, 4
        ),
        "outgoing_per_game_utility": round(
            outgoing_value, 4
        ),
        "per_game_gain": round(
            rate_gain, 4
        ),
        "per_game_gain_pct": (
            round(relative_gain * 100, 2)
            if relative_gain is not None
            else None
        ),
        "seven_day_utility_gain": short_gain,
        "fourteen_day_utility_gain":
            candidate["utility_gain"],
        "per_game_category_changes": changes,
    }


def build_guarded_recommendations():
    projection_data = load_json(
        "player_projections.json"
    )

    simulation = load_json(
        "roster_simulation.json"
    )

    analysis = load_json(
        "player_analysis.json"
    )

    if projection_data["date"] != simulation["date"]:
        raise ValueError(
            "Projection and simulation dates differ."
        )

    projections = projection_data["players"]

    roster = [
        projections[player["player_key"]]
        for player in analysis["skaters"]
        if player.get("my_player")
        and player["player_key"] in projections
    ]

    expected_roster = {
        player["player_key"]
        for player in analysis["skaters"]
        if player.get("my_player")
    }

    if {
        player["player_key"]
        for player in roster
    } != expected_roster:
        raise ValueError(
            "Missing roster projections."
        )

    weights = simulation["category_weights"]

    protected = protected_players(
        roster, weights
    )

    seven_day = simulation["horizons"]["7"]
    fourteen_day = simulation["horizons"]["14"]

    seven_day_candidates = {
        (item["add_key"], item["drop_key"]): item
        for item in seven_day["transactions"]
    }

    caps_enforced = (
        seven_day["baseline"]["caps_enforced"]
        and fourteen_day["baseline"]["caps_enforced"]
    )

    available_keys = {
        player["player_key"]
        for player in analysis["skaters"]
        if player.get("available")
        and player.get("healthy")
        and not player.get("my_player")
    }

    results = []

    for candidate in fourteen_day["transactions"]:
        if candidate["add_key"] not in available_keys:
            continue

        if candidate["drop_key"] not in expected_roster:
            continue

        result = evaluate_candidate(
            candidate,
            projections,
            protected,
            seven_day_candidates,
            caps_enforced,
            weights,
        )

        results.append(result)

    priority = [
        item for item in results
        if item["decision"] == "PRIORITY REVIEW"
    ]

    priority.sort(
        key=lambda item: (
            item["per_game_gain_pct"],
            item["fourteen_day_utility_gain"],
        ),
        reverse=True,
    )

    output = {
        "date": simulation["date"],
        "category_weights": weights,
        "roster_decision": (
            "REVIEW POTENTIAL UPGRADES"
            if priority
            else "HOLD"
        ),
        "caps_enforced": caps_enforced,
        "protected_players": sorted(
            projections[key]["name"]
            for key in protected
        ),
        "priority_candidates": priority[:3],
        "all_candidates": results,
        "automatic_transactions": False,
    }

    path = DATA_DIR / "guarded_transactions.json"
    temporary = path.with_suffix(".tmp")

    temporary.write_text(
        json.dumps(
            output,
            indent=2,
            allow_nan=False,
        )
    )

    temporary.chmod(0o600)
    temporary.replace(path)

    return output


def main():
    result = build_guarded_recommendations()

    print("=" * 65)
    print("LONG-TERM ROSTER PROTECTION")
    print("=" * 65)

    print("\nProtected players:")

    for name in result["protected_players"]:
        print("-", name)

    print("\nSeason caps enforced:",
          result["caps_enforced"])

    print("\nCandidate decisions:")

    counts = {}

    for item in result["all_candidates"]:
        decision = item["decision"]

        counts[decision] = (
            counts.get(decision, 0) + 1
        )

    for decision, count in sorted(counts.items()):
        print(f"{decision}: {count}")

    print("\nPRIORITY REVIEW CANDIDATES")

    for item in result["priority_candidates"][:10]:
        print(
            f"\nADD {item['add']} / "
            f"DROP {item['drop']}"
        )

        print(
            "Per-game improvement:",
            item["per_game_gain_pct"],
            "%",
        )

        print(
            "7-day utility gain:",
            item["seven_day_utility_gain"],
        )

        print(
            "14-day utility gain:",
            item["fourteen_day_utility_gain"],
        )

        print(
            "Additional starts:",
            item["starts_gained"],
        )

        for risk in item["risks"]:
            print("Risk:", risk)

    print("\nFINAL ROSTER DECISION")
    print(result["roster_decision"])

    print(
        "\nSaved: data/guarded_transactions.json"
    )

    print("No Yahoo transactions performed.")


if __name__ == "__main__":
    main()
