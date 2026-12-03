
import json
import math

from config import BASE_DIR, TEAM_KEY
from collectors.yahoo.yahoo_parser import parse_teams

DATA_DIR = BASE_DIR / "data"

CATEGORIES = {
    "1": "Goals",
    "2": "Assists",
    "4": "Plus/Minus",
    "8": "Powerplay Points",
    "14": "Shots on Goal",
    "32": "Blocks",
    "19": "Wins",
    "23": "GAA",
    "26": "Save Percentage",
    "27": "Shutouts",
}

LOWER_IS_BETTER = {"23"}


def load_json(filename):
    with (DATA_DIR / filename).open() as f:
        return json.load(f)


def numeric(value):
    try:
        number = float(str(value).replace(",", ""))
        return number if math.isfinite(number) else None
    except (ValueError, TypeError):
        return None


def extract_stats(node):
    result = {}

    if isinstance(node, dict):
        if "stat_id" in node and "value" in node:
            result[str(node["stat_id"])] = numeric(
                node["value"]
            )
        else:
            for value in node.values():
                result.update(extract_stats(value))

    elif isinstance(node, list):
        for item in node:
            result.update(extract_stats(item))

    return result


def get_league_data(raw=None):
    if raw is None:
        raw = load_json("team_stats.json")
    teams = parse_teams(raw)

    if len(teams) != 10:
        raise RuntimeError(
            f"Expected 10 teams, found {len(teams)}"
        )

    result = []

    for team in teams:
        stats = extract_stats(
            team.get("team_stats", {})
        )

        missing = [
            stat_id
            for stat_id in CATEGORIES
            if stats.get(stat_id) is None
        ]

        if missing:
            raise RuntimeError(
                f"Missing category statistics for "
                f"{team['name']}: {missing}"
            )

        result.append({
            "team_key": team["team_key"],
            "name": team["name"],
            "stats": stats,
            "roto_points": {},
        })

    return result


def calculate_roto_points(teams):
    for stat_id in CATEGORIES:
        ordered = sorted(
            teams,
            key=lambda team: team["stats"][stat_id],
            reverse=stat_id not in LOWER_IS_BETTER,
        )

        total = len(ordered)
        index = 0

        while index < total:
            end = index + 1

            while (
                end < total
                and ordered[end]["stats"][stat_id]
                == ordered[index]["stats"][stat_id]
            ):
                end += 1

            points = sum(
                total - position
                for position in range(index, end)
            ) / (end - index)

            for position in range(index, end):
                ordered[position]["roto_points"][
                    stat_id
                ] = points

            index = end

    for team in teams:
        team["total_roto_points"] = sum(
            team["roto_points"].values()
        )

    return sorted(
        teams,
        key=lambda team: team["total_roto_points"],
        reverse=True,
    )


def category_opportunities(teams, my_team):
    opportunities = []

    for stat_id, category in CATEGORIES.items():
        my_value = my_team["stats"][stat_id]
        lower = stat_id in LOWER_IS_BETTER

        better = []
        worse = []

        for team in teams:
            if team["team_key"] == my_team["team_key"]:
                continue

            value = team["stats"][stat_id]

            difference = (
                my_value - value
                if lower
                else value - my_value
            )

            record = {
                "team": team["name"],
                "value": value,
                "gap": abs(difference),
            }

            if difference > 0:
                better.append(record)
            elif difference < 0:
                worse.append(record)

        better.sort(key=lambda item: item["gap"])
        worse.sort(key=lambda item: item["gap"])

        opportunities.append({
            "stat_id": stat_id,
            "category": category,
            "current_value": my_value,
            "roto_points": my_team[
                "roto_points"
            ][stat_id],
            "potential_points": (
                len(teams)
                - my_team["roto_points"][stat_id]
            ),
            "next_above": better[0] if better else None,
            "next_below": worse[0] if worse else None,
        })

    return opportunities


def main():
    print("=" * 65)
    print("B'S WINNING SQUAD - LEAGUE INTELLIGENCE")
    print("=" * 65)

    teams = calculate_roto_points(
        get_league_data()
    )

    my_team = next(
        team for team in teams
        if team["team_key"] == TEAM_KEY
    )

    print("\nLEAGUE STANDINGS\n")

    for rank, team in enumerate(teams, start=1):
        marker = (
            " <-- YOUR TEAM"
            if team["team_key"] == TEAM_KEY
            else ""
        )

        print(
            f"{rank:2}. {team['name']:30} "
            f"{team['total_roto_points']:5.1f}"
            f"{marker}"
        )

    leader = teams[0]

    print(
        "\nGap to first:",
        leader["total_roto_points"]
        - my_team["total_roto_points"],
    )

    opportunities = category_opportunities(
        teams, my_team
    )

    print("\nCATEGORY OPPORTUNITIES\n")

    for item in opportunities:
        print(item["category"])
        print(
            f"  Current value: "
            f"{item['current_value']}"
        )
        print(
            f"  Roto points: "
            f"{item['roto_points']}/10"
        )
        print(
            f"  Potential additional points: "
            f"{item['potential_points']}"
        )

        above = item["next_above"]
        below = item["next_below"]

        if above:
            print(
                f"  Next above: {above['team']} "
                f"| Gap: {above['gap']:.4g}"
            )
        else:
            print("  No team strictly ahead")

        if below:
            print(
                f"  Next below: {below['team']} "
                f"| Cushion: {below['gap']:.4g}"
            )

        print()

    report = {
        "standings": teams,
        "my_team": my_team,
        "category_opportunities": opportunities,
    }

    output = DATA_DIR / "league_analysis.json"

    with output.open("w") as f:
        json.dump(report, f, indent=2)

    output.chmod(0o600)

    print("League analysis saved.")
    print("No roster transactions performed.")


if __name__ == "__main__":
    main()
