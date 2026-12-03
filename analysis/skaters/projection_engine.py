"""Sample-adjusted fantasy hockey player projections."""

from datetime import date, timedelta
from math import isfinite

CATEGORY_MAP = {
    "goals": "1",
    "assists": "2",
    "plus_minus": "4",
    "ppp": "8",
    "shots": "14",
    "blocks": "32",
}

# Configurable model assumptions.
SEASON_WEIGHT = 0.50
MONTH_WEIGHT = 0.30
RECENT_WEIGHT = 0.20

MONTH_SAMPLE_TARGET = 12
RECENT_SAMPLE_TARGET = 6


def numeric(value):
    try:
        result = float(value)
        return result if isfinite(result) else None
    except (TypeError, ValueError):
        return None


def season_rate(player, category):
    games = numeric(player.get("games"))

    if games is None or games <= 0:
        return None

    total = numeric(
        player.get("stats", {}).get(
            CATEGORY_MAP[category]
        )
    )

    return total / games if total is not None else None


def recent_rate(intelligence, period, category):
    form = intelligence.get(
        "recent_form", {}
    ).get(str(period), {})

    games = numeric(form.get("games")) or 0

    value = numeric(
        form.get("rates", {}).get(category)
    )

    return value, games


def blended_rate(player, intelligence, category):
    season = season_rate(player, category)

    month, month_games = recent_rate(
        intelligence, 30, category
    )

    recent, recent_games = recent_rate(
        intelligence, 14, category
    )

    if category == "blocks":
        if season is None:
            season = numeric(
                intelligence.get("season_blocks_per_game")
            )

    month_weight = MONTH_WEIGHT * min(
        1, month_games / MONTH_SAMPLE_TARGET
    )

    recent_weight = RECENT_WEIGHT * min(
        1, recent_games / RECENT_SAMPLE_TARGET
    )

    season_weight = (
        1 - month_weight - recent_weight
    )

    components = [
        (season, season_weight),
        (month, month_weight),
        (recent, recent_weight),
    ]

    valid = [
        (value, weight)
        for value, weight in components
        if value is not None and weight > 0
    ]

    if not valid:
        return None

    total_weight = sum(
        weight for _, weight in valid
    )

    return round(
        sum(
            value * weight
            for value, weight in valid
        ) / total_weight,
        4,
    )


def scheduled_games(intelligence, start_date, days):
    start = date.fromisoformat(str(start_date))
    end = start + timedelta(days=days)

    return sorted({
        game["date"]
        for game in intelligence.get(
            "upcoming_games", []
        )
        if start.isoformat()
        <= game["date"]
        < end.isoformat()
    })


def project_skater(player, intelligence, start_date):
    rates = {
        category: blended_rate(
            player, intelligence, category
        )
        for category in CATEGORY_MAP
    }

    games_7 = scheduled_games(
        intelligence, start_date, 7
    )

    games_14 = scheduled_games(
        intelligence, start_date, 14
    )

    form = intelligence.get("recent_form", {})

    recent_games = form.get(
        "14", {}
    ).get("games", 0)

    season_games = numeric(
        player.get("games")
    ) or 0

    missing = [
        category
        for category, value in rates.items()
        if value is None
    ]

    if missing or season_games < 5:
        confidence = "LOW"
    elif season_games >= 20 and recent_games >= 5:
        confidence = "HIGH"
    else:
        confidence = "MEDIUM"

    def totals(games):
        return {
            category: (
                round(rate * games, 3)
                if rate is not None else None
            )
            for category, rate in rates.items()
        }

    return {
        "player_key": player["player_key"],
        "name": player["name"],
        "positions": player.get("positions", []),
        "status": player.get("status"),
        "season_games": season_games,
        "recent_games": recent_games,
        "confidence": confidence,
        "rates": rates,
        "games_next_7_days": len(games_7),
        "games_next_14_days": len(games_14),
        "schedule_7": games_7,
        "schedule_14": games_14,
        "potential_totals_7": totals(len(games_7)),
        "potential_totals_14": totals(len(games_14)),
        "missing_categories": missing,
        "schedule_complete": intelligence.get(
            "schedule_complete", False
        ),
    }


def build_projections(players, intelligence, start_date):
    records = intelligence.get("players", {})
    results = {}

    for player in players:
        key = player["player_key"]

        if key not in records:
            continue

        results[key] = project_skater(
            player,
            records[key],
            start_date,
        )

    return results


if __name__ == "__main__":
    import json
    import sys
    from pathlib import Path
    from datetime import datetime
    from zoneinfo import ZoneInfo

    data_dir = Path(__file__).resolve().parents[2] / "data"

    start_date = (
        sys.argv[1]
        if len(sys.argv) > 1
        else datetime.now(
            ZoneInfo("America/Toronto")
        ).date().isoformat()
    )

    players = json.loads(
        (data_dir / "player_analysis.json").read_text()
    )

    intelligence = json.loads(
        (data_dir / "player_intelligence.json").read_text()
    )

    projections = build_projections(
        players["skaters"],
        intelligence,
        start_date,
    )

    output = {
        "date": start_date,
        "generated_at": datetime.now(
            ZoneInfo("America/Toronto")
        ).isoformat(),
        "source_generated_at": intelligence.get(
            "generated_at"
        ),
        "players": projections,
        "limitations": [
            "Historical rates are estimates.",
            "Scheduled games are not guaranteed starts.",
            "Injuries and lineup conflicts are not yet applied.",
            "Confidence describes sample coverage, not accuracy.",
        ],
    }

    path = data_dir / "player_projections.json"
    temporary = path.with_suffix(".tmp")

    temporary.write_text(
        json.dumps(output, indent=2, allow_nan=False)
    )
    temporary.chmod(0o600)
    temporary.replace(path)

    print("=" * 65)
    print("PLAYER PROJECTION ENGINE")
    print("=" * 65)
    print("Projection date:", start_date)
    print("Players projected:", len(projections))

    print("\nYOUR ROSTER")

    for player in players["skaters"]:
        if not player.get("my_player"):
            continue

        projection = projections.get(
            player["player_key"]
        )

        if not projection:
            print(player["name"], "- Missing intelligence")
            continue

        print("\n" + player["name"])
        print("Confidence:", projection["confidence"])
        print("Rates:", projection["rates"])
        print(
            "Next 7 days:",
            projection["games_next_7_days"],
        )
        print(
            "Potential production:",
            projection["potential_totals_7"],
        )

    print("\nSaved:", path)
    print("No Yahoo transactions performed.")