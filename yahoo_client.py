
import json
import requests

from auth import get_access_token
from config import API_BASE_URL, BASE_DIR


class YahooFantasyClient:

    def get(self, endpoint, params=None):
        token = get_access_token()

        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        }

        query = {"format": "json"}
        query.update(params or {})

        response = requests.get(
            f"{API_BASE_URL}/{endpoint.lstrip('/')}",
            headers=headers,
            params=query,
            timeout=30,
        )

        if not response.ok:
            raise RuntimeError(
                f"Yahoo API request failed: "
                f"HTTP {response.status_code}"
            )

        return response.json()

    def get_my_leagues(self):
        return self.get(
            "users;use_login=1/games;game_codes=nhl/leagues"
        )

    def get_league(self, league_key):
        return self.get(f"league/{league_key}")

    def get_standings(self, league_key):
        return self.get(f"league/{league_key}/standings")

    def get_settings(self, league_key):
        return self.get(f"league/{league_key}/settings")

    def get_teams(self, league_key):
        return self.get(f"league/{league_key}/teams")

    def get_roster(self, team_key):
        return self.get(f"team/{team_key}/roster")

    def get_available_players(self, league_key, start=0):
        return self.get(
            f"league/{league_key}/players;"
            f"status=A;start={start};count=25/stats"
        )


def find_leagues(node):
    leagues = []

    if isinstance(node, dict):
        if "league_key" in node and "name" in node:
            leagues.append(node)

        for value in node.values():
            leagues.extend(find_leagues(value))

    elif isinstance(node, list):
        for item in node:
            leagues.extend(find_leagues(item))

    return leagues


if __name__ == "__main__":
    print("Connecting to Yahoo Fantasy Sports API...")

    client = YahooFantasyClient()
    result = client.get_my_leagues()

    data_dir = BASE_DIR / "data"
    data_dir.mkdir(mode=0o700, exist_ok=True)

    output = data_dir / "my_leagues.json"

    with output.open("w") as file:
        json.dump(result, file, indent=2)

    output.chmod(0o600)

    print("Yahoo Fantasy API connection successful!")
    print("\nYour fantasy hockey leagues:\n")

    for league in find_leagues(result):
        print(f"League: {league['name']}")
        print(f"League key: {league['league_key']}")
        print(f"Season: {league.get('season', 'Unknown')}")
        print("-" * 40)

    print(f"\nLeague data saved to: {output.name}")
