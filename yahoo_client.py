
import json
import requests
import time

from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from auth import get_access_token
from config import API_BASE_URL, BASE_DIR


class YahooFantasyClient:

    def __init__(self):
        self.session = requests.Session()

        retries = Retry(
            total=4,
            connect=4,
            read=3,
            status=3,
            other=2,
            backoff_factor=2,
            backoff_max=30,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset({"GET"}),
            respect_retry_after_header=True,
            raise_on_status=False,
        )

        adapter = HTTPAdapter(
            max_retries=retries,
            pool_connections=4,
            pool_maxsize=4,
        )

        self.session.mount("https://", adapter)
        self.last_request = 0.0
        self.minimum_interval = 0.75

    def get(self, endpoint, params=None):
        elapsed = time.monotonic() - self.last_request

        if elapsed < self.minimum_interval:
            time.sleep(self.minimum_interval - elapsed)

        token = get_access_token()

        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        }

        query = {"format": "json"}
        query.update(params or {})

        try:
            response = self.session.get(
                f"{API_BASE_URL}/{endpoint.lstrip('/')}",
                headers=headers,
                params=query,
                timeout=(10, 45),
            )

        except requests.exceptions.RequestException as exc:
            raise RuntimeError(
                f"Yahoo connection failed after retries: "
                f"{type(exc).__name__}: {endpoint}"
            ) from exc

        finally:
            self.last_request = time.monotonic()

        if not response.ok:
            raise RuntimeError(
                f"Yahoo API request failed: "
                f"HTTP {response.status_code}: {endpoint}"
            )

        return response.json()

    def close(self):
        self.session.close()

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
