
import json
import time
import math

from datetime import datetime, timezone

from config import BASE_DIR
from yahoo_client import YahooFantasyClient
from yahoo_parser import parse_players
from fetch_league import save_json

DATA_DIR = BASE_DIR / "data"
client = YahooFantasyClient()

BATCH_SIZE = 25
SEASON = "2026"


def load_json(filename):
    with (DATA_DIR / filename).open() as f:
        return json.load(f)



def valid_season_stats(player):
    stats = player.get("player_stats", {})

    if not isinstance(stats, dict):
        return False

    coverage = stats.get("0", {})

    if not (
        coverage.get("coverage_type") == "season"
        and str(coverage.get("season")) == SEASON
        and isinstance(stats.get("stats"), list)
        and bool(stats["stats"])
    ):
        return False

    stat_ids = {
        str(entry.get("stat", {}).get("stat_id"))
        for entry in stats["stats"]
    }

    is_goalie = (
        player.get("position_type") == "G"
        or player.get("primary_position") == "G"
    )

    if is_goalie:
        required = {
            "0",   # Games played
            "19",  # Wins
            "22",  # Goals against
            "23",  # GAA
            "24",  # Shots against
            "25",  # Saves
            "26",  # Save percentage
            "27",  # Shutouts
            "28",  # Minutes played
        }
    else:
        required = {
            "0",   # Games played
            "1",   # Goals
            "2",   # Assists
            "4",   # Plus/minus
            "8",   # Powerplay points
            "14",  # Shots
            "32",  # Blocks
        }

    return required.issubset(stat_ids)



def normalize_stats(player):
    result = {}

    for entry in player.get(
        "player_stats", {}
    ).get("stats", []):

        stat = entry.get("stat", {})
        stat_id = str(stat.get("stat_id"))
        value = stat.get("value")

        if value in (None, "", "-"):
            result[stat_id] = None
            continue

        try:
            number = float(
                str(value).replace(",", "")
            )

            result[stat_id] = (
                number if math.isfinite(number)
                else None
            )

        except (ValueError, TypeError):
            result[stat_id] = value

    return result


def fetch_batch(keys):
    joined = ",".join(keys)

    response = client.get(
        f"players;player_keys={joined}"
        "/stats;type=season"
    )

    players = parse_players(response)

    return {
        player["player_key"]: player
        for player in players
        if valid_season_stats(player)
    }


def main():
    print("=" * 60)
    print("FANTASY HOCKEY SEASON STATISTICS")
    print("=" * 60)

    rosters = load_json("all_team_rosters.json")
    available = load_json(
        "available_players_normalized.json"
    )

    database = {}
    ownership = {}

    # Collect all rostered players.
    for team in rosters:
        for player in team["players"]:
            key = player["player_key"]

            database[key] = player.copy()

            ownership[key] = {
                "team_key": team["team_key"],
                "team_name": team["team_name"],
            }

    # Collect available players.
    for player in available:
        key = player["player_key"]

        if key not in database:
            database[key] = player.copy()
    
    # Reuse previously retrieved complete season records.
    cache_path = DATA_DIR / "player_database.json"

    if cache_path.exists():
        with cache_path.open() as f:
            cached_players = json.load(f)

        reused = 0

        for player in cached_players:
            key = player.get("player_key")

            if key in database and valid_season_stats(player):
                database[key]["player_stats"] = (
                    player["player_stats"]
                )
                reused += 1

        print(f"Reused complete cached records: {reused}")

    print(f"\nUnique players: {len(database)}")

    missing = [
        key for key, player in database.items()
        if not valid_season_stats(player)
    ]

    print(
        "Existing season records:",
        len(database) - len(missing)
    )

    print("Players requiring updates:", len(missing))

    total_batches = math.ceil(
        len(missing) / BATCH_SIZE
    )

    for start in range(0, len(missing), BATCH_SIZE):
        keys = missing[start:start + BATCH_SIZE]

        batch_number = start // BATCH_SIZE + 1

        print(
            f"\nFetching batch "
            f"{batch_number}/{total_batches}"
        )

        fetched = fetch_batch(keys)

        print(
            f"  Received: {len(fetched)}/{len(keys)}"
        )

        for key, player in fetched.items():
            if key in keys:
                # Preserve roster metadata and
                # daily selected positions.
                database[key]["player_stats"] = (
                    player["player_stats"]
                )

        time.sleep(0.75)

    output = []
    incomplete = []

    for key, player in database.items():
        player["ownership"] = ownership.get(key)

        player["season_stats"] = (
            normalize_stats(player)
            if valid_season_stats(player)
            else {}
        )

        if not valid_season_stats(player):
            incomplete.append(key)

        output.append(player)

    save_json("player_database.json", output)

    summary = {
        "generated_at": datetime.now(
            timezone.utc
        ).isoformat(),
        "season": SEASON,
        "total_players": len(output),
        "rostered_players": len(ownership),
        "unrostered_candidates": (
            len(output) - len(ownership)
        ),
        "missing_season_records": len(incomplete),
        "missing_player_keys": incomplete,
        "complete": not incomplete,
    }

    save_json("player_database_summary.json", summary)

    print("\n" + "=" * 60)
    print("PLAYER DATABASE RESULTS")
    print("=" * 60)

    print("Total players:", len(output))
    print("Rostered players:", len(ownership))
    print("Missing season records:", len(incomplete))

    if incomplete:
        print(
            "WARNING: Database incomplete. "
            "Do not generate recommendations yet."
        )
    else:
        print("SEASON STATISTICS COLLECTION COMPLETE")

    print("No roster transactions performed.")


if __name__ == "__main__":
    main()
