
import json
import time
import unicodedata

from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"

NHL_API = "https://api-web.nhle.com/v1"
NHL_SEARCH = (
    "https://search.d3.nhle.com/api/v1/search/player"
)

EASTERN = ZoneInfo("America/Toronto")

SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": "FantasyHockeyGM/1.0",
    "Accept": "application/json",
})

TEAM_ALIASES = {
    "LA": "LAK",
    "NJ": "NJD",
    "SJ": "SJS",
    "TB": "TBL",
    "MON": "MTL",
    "WAS": "WSH",
    "VEG": "VGK",
}


def normalize_name(name):
    return "".join(
        c.lower()
        for c in unicodedata.normalize(
            "NFKD", str(name or "")
        )
        if c.isalnum()
    )


def normalize_team(team):
    team = str(team or "").upper()
    return TEAM_ALIASES.get(team, team)


def get_json(url, params=None):
    response = SESSION.get(
        url,
        params=params,
        timeout=20,
    )

    response.raise_for_status()
    return response.json()


def load_json(filename):
    with (DATA_DIR / filename).open() as f:
        return json.load(f)


def save_json(filename, payload):
    DATA_DIR.mkdir(
        parents=True, exist_ok=True
    )

    path = DATA_DIR / filename
    temporary = path.with_suffix(".tmp")

    temporary.write_text(
        json.dumps(payload, indent=2),
        encoding="utf-8",
    )

    temporary.replace(path)


def find_nhl_player(player):
    name = player["name"]

    results = get_json(
        NHL_SEARCH,
        params={
            "culture": "en-us",
            "limit": 20,
            "q": name,
        },
    )

    if not isinstance(results, list):
        return None

    matches = [
        item for item in results
        if normalize_name(
            item.get("name")
        ) == normalize_name(name)
    ]

    if not matches:
        return None

    team = normalize_team(
        player.get("nhl_team")
    )

    team_matches = [
        item for item in matches
        if normalize_team(
            item.get("teamAbbrev")
        ) == team
    ]

    if len(team_matches) == 1:
        match = team_matches[0]

    elif len(matches) == 1:
        match = matches[0]

    else:
        return None

    player_id = match.get("playerId")

    return int(player_id) if player_id else None


def fetch_game_log(player_id, season):
    payload = get_json(
        f"{NHL_API}/player/{player_id}"
        f"/game-log/{season}/2"
    )

    games = payload.get("gameLog")

    if not isinstance(games, list):
        raise ValueError(
            "Unexpected NHL game-log response"
        )

    return games


def summarize_skater(games):
    fields = {
        "goals": "goals",
        "assists": "assists",
        "plus_minus": "plusMinus",
        "ppp": "powerPlayPoints",
        "shots": "shots",
        "blocks": "blockedShots",
    }

    totals = {}
    rates = {}

    for label, field in fields.items():
        values = [
            game.get(field)
            for game in games
        ]

        if not games or any(
            value is None for value in values
        ):
            totals[label] = None
            rates[label] = None
            continue

        total = sum(
            float(value) for value in values
        )

        totals[label] = total
        rates[label] = round(
            total / len(games), 4
        )

    return {
        "games": len(games),
        "totals": totals,
        "rates": rates,
    }


def summarize_goalie(games):
    saves = 0
    shots = 0
    goals_against = 0
    minutes = 0
    wins = 0
    shutouts = 0

    for game in games:
        required = (
            "saves",
            "shotsAgainst",
            "goalsAgainst",
            "toi",
            "decision",
        )

        if any(
            game.get(key) is None
            for key in required
        ):
            return {
                "games": len(games),
                "complete": False,
            }

        saves += int(game["saves"])
        shots += int(game["shotsAgainst"])
        goals_against += int(
            game["goalsAgainst"]
        )

        wins += game["decision"] == "W"

        shutouts += int(
            game.get("shutouts") or 0
        )

        mins, secs = game["toi"].split(":")
        minutes += int(mins) + int(secs) / 60

    return {
        "games": len(games),
        "complete": bool(games),
        "wins": wins,
        "shutouts": shutouts,
        "saves": saves,
        "shots_against": shots,
        "gaa": (
            round(goals_against * 60 / minutes, 3)
            if minutes else None
        ),
        "save_percentage": (
            round(saves / shots, 4)
            if shots else None
        ),
        "win_rate": (
            round(wins / len(games), 4)
            if games else None
        ),
    }


def recent_form(games, is_goalie, as_of):
    result = {}

    for days in (7, 14, 30):
        cutoff = as_of - timedelta(
            days=days - 1
        )

        selected = [
            game for game in games
            if cutoff.isoformat()
            <= game.get("gameDate", "")
            <= as_of.isoformat()
        ]

        result[str(days)] = (
            summarize_goalie(selected)
            if is_goalie
            else summarize_skater(selected)
        )

    return result


def fetch_upcoming_schedule(start_date, days=14):
    schedule = {}
    failed_dates = []

    for offset in range(days):
        date = (
            start_date + timedelta(days=offset)
        ).isoformat()

        try:
            payload = get_json(
                f"{NHL_API}/score/{date}"
            )

            games = payload.get("games")

            if not isinstance(games, list):
                raise ValueError(
                    "Missing schedule data"
                )

            schedule[date] = []

            for game in games:
                schedule[date].append({
                    "game_id": game.get("id"),
                    "home": game["homeTeam"]["abbrev"],
                    "away": game["awayTeam"]["abbrev"],
                    "start": game.get("startTimeUTC"),
                    "state": game.get("gameState"),
                })

        except Exception as exc:
            failed_dates.append(date)
            print(
                f"Schedule unavailable: "
                f"{date}: {exc}"
            )

        time.sleep(0.15)

    return {
        "dates": schedule,
        "failed_dates": failed_dates,
    }


def player_schedule(team, schedule):
    team = normalize_team(team)
    games = []

    for date, entries in (
        schedule["dates"].items()
    ):
        for game in entries:
            if team == game["home"]:
                opponent = f"vs {game['away']}"

            elif team == game["away"]:
                opponent = f"@{game['home']}"

            else:
                continue

            games.append({
                "date": date,
                "opponent": opponent,
                "start": game["start"],
            })

    return games


def collect_player_intelligence():
    as_of = datetime.now(EASTERN).date()

    year = (
        as_of.year
        if as_of.month >= 7
        else as_of.year - 1
    )

    season = f"{year}{year + 1}"

    analysis = load_json(
        "player_analysis.json"
    )

    skaters = analysis["skaters"]
    goalies = analysis["goalies"]

    my_players = [
        player
        for player in skaters + goalies
        if player.get("my_player")
    ]

    available_skaters = sorted(
        [
            p for p in skaters
            if p.get("available")
            and p.get("healthy")
            and p.get("games", 0) >= 10
        ],
        key=lambda p: p["score"],
        reverse=True,
    )[:40]

    available_goalies = sorted(
        [
            p for p in goalies
            if p.get("available")
            and p.get("healthy")
            and p.get("games", 0) >= 5
        ],
        key=lambda p: p["wins"],
        reverse=True,
    )[:25]

    injured = [
        p for p in skaters + goalies
        if p.get("available")
        and "IR" in p.get("positions", [])
        and p.get("games", 0) >= 5
    ]

    injured.sort(
        key=lambda p: p.get("score") or 0,
        reverse=True,
    )

    targets = {
        p["player_key"]: p
        for p in (
            my_players
            + available_skaters
            + available_goalies
            + injured[:10]
        )
    }

    print("=" * 65)
    print("PLAYER FORM AND SCHEDULE INTELLIGENCE")
    print("=" * 65)
    print("Season:", season)
    print("Players to analyze:", len(targets))

    schedule = fetch_upcoming_schedule(
        as_of, days=14
    )

    results = {}
    failures = []

    for index, (key, player) in enumerate(
        targets.items(), 1
    ):
        print(
            f"[{index}/{len(targets)}] "
            f"{player['name']}",
            flush=True,
        )

        try:
            nhl_id = find_nhl_player(player)

            if nhl_id is None:
                raise ValueError(
                    "Unable to match NHL player"
                )

            games = fetch_game_log(
                nhl_id, season
            )

            is_goalie = (
                "G" in player.get(
                    "positions", []
                )
            )

            upcoming = player_schedule(
                player.get("nhl_team"),
                schedule,
            )

            first_week_end = (
                as_of + timedelta(days=6)
            ).isoformat()

            results[key] = {
                "name": player["name"],
                "nhl_player_id": nhl_id,
                "team": player.get("nhl_team"),
                "positions": player["positions"],
                "my_player": player.get(
                    "my_player", False
                ),
                "available": player.get(
                    "available", False
                ),
                "status": player.get("status"),
                "recent_form": recent_form(
                    games, is_goalie, as_of
                ),
                "upcoming_games": upcoming,
                "games_next_7_days": sum(
                    g["date"] <= first_week_end
                    for g in upcoming
                ),
                "games_next_14_days": len(upcoming),
                "schedule_complete": not (
                    schedule["failed_dates"]
                ),
            }

        except Exception as exc:
            failures.append({
                "player": player["name"],
                "player_key": key,
                "error": str(exc),
            })

            print("  WARNING:", exc)

        time.sleep(0.2)

    payload = {
        "generated_at": datetime.now(
            EASTERN
        ).isoformat(),
        "season": season,
        "players_requested": len(targets),
        "players_analyzed": len(results),
        "players": results,
        "schedule": schedule,
        "failures": failures,
    }

    save_json(
        "player_intelligence.json",
        payload,
    )

    print("\n" + "=" * 65)
    print("COLLECTION SUMMARY")
    print("=" * 65)
    print("Requested:", len(targets))
    print("Analyzed:", len(results))
    print("Failed:", len(failures))
    print(
        "Missing schedule dates:",
        schedule["failed_dates"],
    )

    print("\nYOUR ROSTER - LAST 14 DAYS")

    for player in results.values():
        if not player["my_player"]:
            continue

        form = player["recent_form"]["14"]

        print(
            f"\n{player['name']}"
            f" | GP: {form['games']}"
            f" | Upcoming: "
            f"{player['games_next_7_days']}"
        )

        print(
            json.dumps(
                form.get("rates", form)
            )
        )

    print(
        "\nSaved: data/player_intelligence.json"
    )
    print("No Yahoo transactions performed.")

    return payload


if __name__ == "__main__":
    collect_player_intelligence()
