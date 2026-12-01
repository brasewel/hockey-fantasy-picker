
import json
import os
import time

from datetime import datetime, timezone

from config import BASE_DIR, LEAGUE_KEY, TEAM_KEY
from yahoo_client import YahooFantasyClient


DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(mode=0o700, exist_ok=True)

client = YahooFantasyClient()


def save_json(filename, data):
    path = DATA_DIR / filename
    temp = path.with_suffix(".tmp")

    fd = os.open(
        temp,
        os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
        0o600,
    )

    with os.fdopen(fd, "w") as file:
        json.dump(data, file, indent=2)

    os.replace(temp, path)
    path.chmod(0o600)

    print(f"  Saved: {filename}")


def find_objects(node, required_keys):
    results = []

    if isinstance(node, dict):
        if all(key in node for key in required_keys):
            results.append(node)

        for value in node.values():
            results.extend(
                find_objects(value, required_keys)
            )

    elif isinstance(node, list):
        for item in node:
            results.extend(
                find_objects(item, required_keys)
            )

    return results


def fetch_all_available_players():
    print("\nFetching available players...")

    players = {}
    start = 0
    page_size = 25

    while True:
        result = client.get_available_players(
            LEAGUE_KEY, start=start
        )

        page = find_objects(result, ["player_key"])

        if not page:
            break

        previous_count = len(players)

        for player in page:
            players[player["player_key"]] = player

        print(
            f"  Offset {start}: "
            f"{len(players)} unique players collected"
        )

        if len(players) == previous_count:
            raise RuntimeError(
                "Pagination returned duplicate players. "
                "Check Yahoo's response structure."
            )

        # Preserve full Yahoo responses, including stats.
        save_json(
            f"available_page_{start:04d}.json",
            result,
        )

        if len(page) < page_size:
            break

        start += page_size
        time.sleep(0.5)

    save_json(
        "available_player_index.json",
        list(players.values()),
    )

    return len(players)


def main():
    if not LEAGUE_KEY or not TEAM_KEY:
        raise RuntimeError(
            "League or team key missing from .env"
        )

    print("=" * 55)
    print("B'S WINNING SQUAD - LEAGUE DATA COLLECTOR")
    print("=" * 55)

    print(f"League: {LEAGUE_KEY}")
    print(f"Team:   {TEAM_KEY}")

    print("\nFetching league settings...")
    settings = client.get_settings(LEAGUE_KEY)
    save_json("league_settings.json", settings)

    print("\nFetching league standings...")
    standings = client.get_standings(LEAGUE_KEY)
    save_json("standings.json", standings)

    print("\nFetching all fantasy teams...")
    teams_data = client.get_teams(LEAGUE_KEY)
    save_json("teams.json", teams_data)

    teams = find_objects(
        teams_data, ["team_key", "name"]
    )

    unique_teams = {
        team["team_key"]: team for team in teams
    }

    print(f"  Found {len(unique_teams)} teams")

    print("\nFetching your roster...")
    my_roster = client.get_roster(TEAM_KEY)
    save_json("my_roster.json", my_roster)

    print("\nFetching all competitors' rosters...")

    for team_key, team in unique_teams.items():
        print(f"  Team: {team['name']}")

        roster = client.get_roster(team_key)

        team_id = team_key.split(".")[-1]

        save_json(
            f"roster_team_{team_id}.json",
            roster,
        )

        time.sleep(0.5)

    print("\nFetching team season statistics...")

    team_stats = client.get(
        f"league/{LEAGUE_KEY}/teams/stats"
    )

    save_json("team_stats.json", team_stats)

    available_count = fetch_all_available_players()

    summary = {
        "fetched_at": datetime.now(
            timezone.utc
        ).isoformat(),
        "league_key": LEAGUE_KEY,
        "team_key": TEAM_KEY,
        "teams_found": len(unique_teams),
        "available_players_found": available_count,
    }

    save_json("fetch_summary.json", summary)

    print("\n" + "=" * 55)
    print("DATA COLLECTION COMPLETE")
    print("=" * 55)

    print(f"Fantasy teams: {len(unique_teams)}")
    print(f"Available players: {available_count}")
    print(f"Data directory: {DATA_DIR}")
    print("No roster transactions performed.")


if __name__ == "__main__":
    main()
