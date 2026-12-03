"""Explicitly invoked Yahoo diagnostic."""

def main():

    import json

    from config import BASE_DIR
    from collectors.yahoo.yahoo_parser import parse_teams, parse_players

    DATA_DIR = BASE_DIR / "data"


    def load_json(filename):
        with (DATA_DIR / filename).open() as file:
            return json.load(file)


    print("=" * 60)
    print("YAHOO DATA PARSER TEST")
    print("=" * 60)

    # Test fantasy teams
    teams = parse_teams(load_json("teams.json"))

    print(f"\nFantasy teams found: {len(teams)}\n")

    for team in teams:
        print(f"{team['team_key']} | {team['name']}")

    if len(teams) != 10:
        raise RuntimeError("Expected exactly 10 fantasy teams.")

    # Test our roster
    roster = parse_players(load_json("my_roster.json"))

    print(f"\nOur roster: {len(roster)} players\n")

    for player in roster:
        name = player.get("name", {})

        if isinstance(name, dict):
            name = name.get("full", "Unknown")

        print(
            f"{name:25} | "
            f"{player.get('display_position', 'Unknown'):8} | "
            f"{player.get('status', 'Active')}"
        )

    # Test available player statistics
    available = parse_players(
        load_json("available_page_0000.json")
    )

    print(f"\nFirst waiver page: {len(available)} players")

    if available:
        player = available[0]

        print("\nFirst player fields:")
        print(sorted(player.keys()))

        print(
            "\nPlayer statistics present:",
            "player_stats" in player
        )

        print(
            "Eligible positions present:",
            "eligible_positions" in player
        )

    print("\nPARSER TEST COMPLETE")


if __name__ == "__main__":
    main()
