
"""Dynamic rotisserie category priorities."""

import json
import sys

from pathlib import Path
from statistics import median
from math import exp, isfinite

from scripts.decision_engine import (
    find_my_team,
    calculate_roto_points,
)

DATA_DIR = Path(__file__).resolve().parents[2] / "data"

CATEGORIES = {
    "goals": "1",
    "assists": "2",
    "plus_minus": "4",
    "ppp": "8",
    "shots": "14",
    "blocks": "32",
    "wins": "19",
    "gaa": "23",
    "save_percentage": "26",
    "shutouts": "27",
}

SKATER_CATEGORIES = (
    "goals",
    "assists",
    "plus_minus",
    "ppp",
    "shots",
    "blocks",
)

# Provisional scales representing meaningful
# changes over a short evaluation horizon.
CATEGORY_SCALES = {
    "goals": 5.0,
    "assists": 8.0,
    "plus_minus": 5.0,
    "ppp": 4.0,
    "shots": 20.0,
    "blocks": 12.0,
    "wins": 2.0,
    "gaa": 0.05,
    "save_percentage": 0.005,
    "shutouts": 1.0,
}

MIN_PRIORITY = 0.35
OFFENSIVE_WEIGHT = 0.55
DEFENSIVE_WEIGHT = 0.45


def numeric(value):
    result = float(value)

    if not isfinite(result):
        raise ValueError(
            "Non-finite category statistic."
        )

    return result


def analyze_category(
    standings,
    my_team,
    roto_points,
    category,
    stat_id,
):
    current = numeric(
        my_team["stats"][stat_id]
    )

    direction = -1 if stat_id == "23" else 1

    scale = CATEGORY_SCALES[category]

    ahead = []
    behind = []
    tied = []

    for team in standings:
        if (
            team["team_key"]
            == my_team["team_key"]
        ):
            continue

        value = numeric(
            team["stats"][stat_id]
        )

        difference = (
            value - current
        ) * direction

        record = {
            "team_key": team["team_key"],
            "value": value,
            "gap": abs(difference),
        }

        if difference > 1e-9:
            ahead.append(record)

        elif difference < -1e-9:
            behind.append(record)

        else:
            tied.append(record)

    ahead.sort(key=lambda x: x["gap"])
    behind.sort(key=lambda x: x["gap"])

    # Smooth proximity scores instead of
    # discontinuous rank thresholds.
    upside = sum(
        exp(-item["gap"] / scale)
        for item in ahead
    )

    downside = sum(
        exp(-item["gap"] / scale)
        for item in behind
    )

    # Tied teams represent both opportunities
    # and risks.
    upside += len(tied) * 0.5
    downside += len(tied) * 0.5

    points = roto_points[stat_id]
    maximum = len(standings)

    headroom = maximum - points

    priority = (
        MIN_PRIORITY
        + OFFENSIVE_WEIGHT * upside
        + DEFENSIVE_WEIGHT * downside
    )

    if not ahead and not tied:
        strategy = "PROTECT"

    elif downside > upside:
        strategy = "DEFEND / IMPROVE"

    elif headroom >= 3:
        strategy = "TARGET"

    else:
        strategy = "MAINTAIN / IMPROVE"

    return {
        "category": category,
        "stat_id": stat_id,
        "current": current,
        "roto_points": points,
        "maximum_points": maximum,
        "headroom": headroom,
        "next_above": (
            ahead[0] if ahead else None
        ),
        "next_below": (
            behind[0] if behind else None
        ),
        "tied_teams": len(tied),
        "upside_score": round(upside, 4),
        "downside_score": round(downside, 4),
        "priority": round(priority, 4),
        "category_scale": scale,
        "raw_weight": priority / scale,
        "strategy": strategy,
    }


def build_category_strategy(standings):
    if len(standings) < 2:
        raise ValueError(
            "Insufficient league standings."
        )

    my_team = find_my_team(standings)

    points = calculate_roto_points(
        standings
    )[my_team["team_key"]]

    categories = {}

    for category, stat_id in CATEGORIES.items():
        categories[category] = analyze_category(
            standings,
            my_team,
            points,
            category,
            stat_id,
        )

    raw_weights = {
        category: categories[category][
            "raw_weight"
        ]
        for category in SKATER_CATEGORIES
    }

    # Normalize the skater weights so that
    # their median is 1.0.
    normalization = median(
        raw_weights.values()
    )

    skater_weights = {
        category: round(
            weight / normalization, 6
        )
        for category, weight
        in raw_weights.items()
    }

    return {
        "team_key": my_team["team_key"],
        "team_count": len(standings),
        "categories": categories,
        "skater_weights": skater_weights,
        "priority_order": sorted(
            categories,
            key=lambda category: (
                categories[category]["priority"]
            ),
            reverse=True,
        ),
        "limitations": [
            "Category scales are configurable assumptions.",
            "Competitor totals are held constant.",
            "Weights are not calibrated probabilities.",
            "Current standings may become stale.",
            "Goalie ratios require separate simulation.",
            "No Yahoo transactions performed.",
        ],
    }


def main():
    if len(sys.argv) != 2:
        raise SystemExit(
            "Usage: python category_strategy.py "
            "<gm-review-file>"
        )

    report_path = Path(sys.argv[1])

    text = report_path.read_text(
        encoding="utf-8"
    )

    start = text.index("{")

    report, _ = json.JSONDecoder().raw_decode(
        text[start:]
    )

    result = build_category_strategy(
        report["standings"]
    )

    print("=" * 70)
    print("DYNAMIC ROTISSERIE CATEGORY STRATEGY")
    print("=" * 70)

    print("\nCATEGORY PRIORITIES")

    for category in result["priority_order"]:
        item = result["categories"][category]

        print("\n" + category.upper())

        print(
            "Roto points:",
            item["roto_points"],
            "/",
            item["maximum_points"],
        )

        print("Strategy:", item["strategy"])
        print("Priority:", item["priority"])
        print("Upside:", item["upside_score"])
        print("Downside:", item["downside_score"])

        if item["next_above"]:
            print(
                "Gap to next above:",
                item["next_above"]["gap"],
            )

        if item["next_below"]:
            print(
                "Cushion over next below:",
                item["next_below"]["gap"],
            )

    print("\nDYNAMIC SKATER WEIGHTS")

    for category, weight in (
        result["skater_weights"].items()
    ):
        print(
            f"{category:20} {weight:.6f}"
        )

    result["source_report"] = report_path.name

    path = DATA_DIR / "category_strategy.json"
    temporary = path.with_suffix(".tmp")

    temporary.write_text(
        json.dumps(
            result,
            indent=2,
            allow_nan=False,
        ),
        encoding="utf-8",
    )

    temporary.chmod(0o600)
    temporary.replace(path)

    print("\nSaved:", path)
    print("No Yahoo transactions performed.")


if __name__ == "__main__":
    main()
