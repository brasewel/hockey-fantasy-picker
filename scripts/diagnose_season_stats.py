"""Explicitly invoked Yahoo diagnostic."""

def main():

    import json

    from config import BASE_DIR
    from collectors.yahoo.yahoo_client import YahooFantasyClient
    from collectors.yahoo.yahoo_parser import parse_players

    client = YahooFantasyClient()

    with open(BASE_DIR / "data/my_roster_normalized.json") as f:
        roster = json.load(f)

    targets = [
        player for player in roster
        if player.get("name", {}).get("full") in (
            "Connor McDavid",
            "Jake Oettinger",
        )
    ]

    print("=" * 60)
    print("YAHOO SEASON STATISTICS TEST")
    print("=" * 60)

    for player in targets:
        player_key = player["player_key"]
        name = player["name"]["full"]

        print(f"\nPlayer: {name}")
        print(f"Player key: {player_key}")

        response = client.get(
            f"player/{player_key}/stats;type=season"
        )

        players = parse_players(response)

        if not players:
            print("ERROR: No player data returned")
            continue

        stats = players[0].get("player_stats", {})

        print("\nSeason statistics:")
        print(json.dumps(stats, indent=2))

    print("\nTEST COMPLETE")


if __name__ == "__main__":
    main()
