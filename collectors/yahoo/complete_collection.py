
import json
import time

from datetime import datetime, timezone

from config import BASE_DIR, LEAGUE_KEY, TEAM_KEY
from collectors.yahoo.yahoo_client import YahooFantasyClient
from collectors.yahoo.yahoo_parser import parse_teams, parse_players
from collectors.yahoo.fetch_league import save_json

DATA_DIR = BASE_DIR / "data"
client = YahooFantasyClient()


def load_json(filename):
    with (DATA_DIR / filename).open() as file:
        return json.load(file)


def collect_team_rosters():
    teams = parse_teams(load_json("teams.json"))

    if len(teams) != 10:
        raise RuntimeError(
            f"Expected 10 teams, found {len(teams)}"
        )

    all_rosters = []
    staged_files = {}

    for team in teams:
        team_key = team["team_key"]
        team_name = team["name"]
        team_id = team_key.split(".")[-1]

        print(f"\nFetching: {team_name}")

        response = client.get(
            f"team/{team_key}/roster/players/stats"
        )

        staged_files[
            f"roster_stats_team_{team_id}.json"
        ] = response

        players = parse_players(response)

        if not players:
            raise RuntimeError(
                f"No players found for {team_name}"
            )

        stats_count = sum(
            "player_stats" in player
            for player in players
        )

        print(f"  Players: {len(players)}")
        print(f"  With statistics: {stats_count}")

        if stats_count != len(players):
            raise RuntimeError(
                f"Incomplete player stats for {team_name}"
            )

        all_rosters.append({
            "team_key": team_key,
            "team_name": team_name,
            "players": players,
        })

        if team_key == TEAM_KEY:
            staged_files[
                "my_roster_normalized.json"
            ] = players

        time.sleep(0.5)

    if len(all_rosters) != 10:
        raise RuntimeError(
            "Incomplete roster collection."
        )

    for filename, payload in staged_files.items():
        save_json(filename, payload)

    save_json("all_team_rosters.json", all_rosters)

    return all_rosters


def rebuild_available_players():
    print("\nRebuilding available-player index...")

    players = {}
    pages = sorted(DATA_DIR.glob("available_page_*.json"))

    if not pages:
        raise RuntimeError("No waiver pages found.")

    for page in pages:
        with page.open() as file:
            response = json.load(file)

        for player in parse_players(response):
            players[player["player_key"]] = player

    normalized = list(players.values())

    stats_count = sum(
        "player_stats" in player
        for player in normalized
    )

    print(f"  Pages processed: {len(pages)}")
    print(f"  Unique players: {len(normalized)}")
    print(f"  With statistics: {stats_count}")

    if not normalized or stats_count != len(normalized):
        raise RuntimeError(
            "Available-player statistics incomplete."
        )

    save_json(
        "available_players_normalized.json",
        normalized,
    )

    return normalized


def main():
    print("=" * 60)
    print("B'S WINNING SQUAD - COMPLETE DATA COLLECTION")
    print("=" * 60)

    rosters = collect_team_rosters()
    available = rebuild_available_players()

    total_rostered = sum(
        len(team["players"]) for team in rosters
    )

    summary = {
        "completed_at": datetime.now(
            timezone.utc
        ).isoformat(),
        "league_key": LEAGUE_KEY,
        "team_key": TEAM_KEY,
        "teams": len(rosters),
        "rostered_players": total_rostered,
        "available_players": len(available),
        "waiver_source": "Previously downloaded pages",
    }

    save_json("collection_summary.json", summary)

    print("\n" + "=" * 60)
    print("COLLECTION COMPLETE")
    print("=" * 60)
    print(f"Fantasy teams: {len(rosters)}")
    print(f"Rostered players: {total_rostered}")
    print(f"Available players: {len(available)}")
    print("No roster transactions performed.")


if __name__ == "__main__":
    main()
