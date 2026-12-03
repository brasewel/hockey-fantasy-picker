
import json

from datetime import datetime, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

import requests

from config import BASE_DIR, TEAM_KEY
from collectors.yahoo.yahoo_client import YahooFantasyClient
from collectors.yahoo.yahoo_parser import parse_players

from infrastructure.api_monitor import monitored_call

DATA_DIR = BASE_DIR / "data"
EASTERN = ZoneInfo("America/Toronto")

SLOTS = (
    "C", "C",
    "LW", "LW",
    "RW", "RW",
    "D", "D", "D", "D",
)

TEAM_ALIASES = {
    "LA": "LAK",
    "NJ": "NJD",
    "SJ": "SJS",
    "TB": "TBL",
    "MON": "MTL",
    "WAS": "WSH",
    "VEG": "VGK",
}

UNAVAILABLE = {
    "IR", "IR-LT", "IR+", "O", "OUT",
    "NA", "SUSP", "DTD",
}


def today():
    return datetime.now(EASTERN).date()


def load_json(filename):
    with (DATA_DIR / filename).open() as f:
        return json.load(f)


def normalize_team(team):
    team = str(team or "").upper()
    return TEAM_ALIASES.get(team, team)


def selected_position(player):
    for entry in player.get("selected_position", []):
        if "position" in entry:
            return entry["position"]
    return "UNKNOWN"


def fetch_current_roster(date):
    client = YahooFantasyClient()

    response = client.get(
        f"team/{TEAM_KEY}/roster;date={date}"
        "/players"
    )

    roster = parse_players(response)

    if not roster:
        raise RuntimeError(
            "Yahoo returned an empty roster."
        )

    return roster


def fetch_schedule(date):
    url = (
        "https://api-web.nhle.com/v1/score/"
        f"{date}"
    )

    from collectors.nhl.nhl_schedule_cache import get_schedule

    def fetch_payload(requested_date):
        response = monitored_call(
            "nhl",
            "daily_schedule",
            "GET",
            requests.get,
            "https://api-web.nhle.com/v1/score/"
            + requested_date,
            timeout=20,
        )

        response.raise_for_status()
        return response.json()

    payload = get_schedule(
        str(date),
        fetch_payload,
    )

    if "games" not in payload:
        raise RuntimeError(
            "Unexpected NHL schedule response."
        )

    schedule = {}

    for game in payload["games"]:
        away = game["awayTeam"]["abbrev"]
        home = game["homeTeam"]["abbrev"]

        start = datetime.fromisoformat(
            game["startTimeUTC"].replace(
                "Z", "+00:00"
            )
        )

        state = game.get("gameState", "UNKNOWN")

        locked = (
            start <= datetime.now(timezone.utc)
            or state not in {"FUT", "PRE"}
        )

        for team, opponent in [
            (away, f"@{home}"),
            (home, f"vs {away}"),
        ]:
            schedule[team] = {
                "opponent": opponent,
                "nhl_game_id": game.get("id"),
                "game_start_utc": start.isoformat(),
                "start": start.astimezone(
                    EASTERN
                ).strftime("%I:%M %p"),
                "locked": locked,
                "state": state,
            }

    return schedule


def assign_skaters(players, slots):
    """
    Find the highest-scoring valid lineup.

    A player can occupy only one eligible slot.
    Existing assignments are preferred on ties.
    """

    @lru_cache(maxsize=None)
    def solve(index, used):
        if index == len(slots):
            return 0, ()

        position = slots[index]

        best_score, rest = solve(index + 1, used)
        best_assignment = (None,) + rest

        for i, player in enumerate(players):
            if used & (1 << i):
                continue

            if position not in player["positions"]:
                continue

            # Prefer filling a useful active slot,
            # even for below-average players.
            value = 100 + player["score"]

            if player["current"] == position:
                value += 0.001

            score, remaining = solve(
                index + 1,
                used | (1 << i),
            )

            score += value

            if score > best_score:
                best_score = score
                best_assignment = (
                    player["player_key"],
                ) + remaining

        return best_score, best_assignment

    _, assignment = solve(0, 0)

    return {
        key: slot
        for slot, key in zip(slots, assignment)
        if key is not None
    }


def analyze_lineup(date=None):
    date = str(date or today())

    roster = fetch_current_roster(date)
    schedule = fetch_schedule(date)

    analysis = load_json("player_analysis.json")

    ranked = {
        p["player_key"]: p
        for p in analysis["skaters"]
    }

    goalie_stats = {
        p["player_key"]: p
        for p in analysis["goalies"]
    }

    skaters = []
    goalies = []

    for raw in roster:
        key = raw["player_key"]
        name = raw.get("name", {}).get(
            "full", "Unknown"
        )

        positions = [
            entry["position"]
            for entry in raw.get(
                "eligible_positions", []
            )
            if "position" in entry
        ]

        team = normalize_team(
            raw.get("editorial_team_abbr")
        )

        current = selected_position(raw)
        status = str(raw.get("status") or "")
        status = status.upper()

        game = schedule.get(team)

        row = {
            "player_key": key,
            "name": name,
            "positions": positions,
            "team": team,
            "current": current,
            "status": status or "Unflagged",
            "opponent": (
                game["opponent"]
                if game else "No scheduled game"
            ),
            "start_time": (
                game["start"]
                if game else "-"
            ),
            "nhl_game_id": (
                game.get("nhl_game_id")
                if game else None
            ),
            "game_start_utc": (
                game.get("game_start_utc")
                if game else None
            ),
            "has_game": game is not None,
            "locked": (
                game["locked"]
                if game else False
            ),
            "unavailable": (
                status in UNAVAILABLE
                or current.startswith("IR")
                or current == "NA"
            ),
        }

        if "G" in positions:
            stats = goalie_stats.get(key, {})

            row.update({
                "wins": stats.get("wins"),
                "gaa": stats.get("gaa"),
                "sv": stats.get("save_percentage"),
                "win_rate": stats.get("win_rate"),
            })

            goalies.append(row)

        else:
            stats = ranked.get(key, {})
            row["score"] = stats.get("score")
            skaters.append(row)

    # Reserve positions occupied by locked players.
    free_slots = list(SLOTS)
    fixed = {}

    for player in skaters:
        if (
            player["locked"]
            and player["current"] in free_slots
        ):
            position = player["current"]
            free_slots.remove(position)
            fixed[player["player_key"]] = position

    candidates = [
        p for p in skaters
        if p["has_game"]
        and not p["unavailable"]
        and not p["locked"]
        and p["score"] is not None
        and p["current"] != "UNKNOWN"
    ]

    assignment = assign_skaters(
        candidates, tuple(free_slots)
    )

    assignment.update(fixed)

    # Preserve existing assignments when slots
    # are not needed by players with games.

    remaining_slots = list(SLOTS)

    for position in assignment.values():
        remaining_slots.remove(position)

    for player in skaters:
        key = player["player_key"]
        current = player["current"]

        if (
            key not in assignment
            and not player["has_game"]
            and not player["unavailable"]
            and current in remaining_slots
        ):
            assignment[key] = current
            remaining_slots.remove(current)

    for player in skaters:
        current = player["current"]
        key = player["player_key"]

        if player["locked"]:
            recommendation = current
            reason = "Game started or locked"

        elif current.startswith("IR"):
            recommendation = current
            reason = "Keep on injured reserve"

        elif current == "UNKNOWN":
            recommendation = current
            reason = "Verify Yahoo lineup assignment"

        elif player["unavailable"]:
            recommendation = "BN"
            reason = "Injury or availability flag"

        elif not player["has_game"]:
            recommendation = assignment.get(key, "BN")

            if recommendation == current:
                reason = "No game today - no change needed"
            else:
                reason = "Free slot for an active player"

        elif player["score"] is None:
            recommendation = current
            reason = "Insufficient ranking data"

        else:
            recommendation = assignment.get(
                key, "BN"
            )

            reason = (
                "Highest-scoring eligible lineup"
                if recommendation != "BN"
                else "Other players prioritized"
            )

        player["recommended"] = recommendation
        player["reason"] = reason

    # Do not guess confirmed NHL goalie starters.
    for goalie in goalies:
        if goalie["locked"]:
            action = "KEEP"
            reason = "Game started or locked"

        elif goalie["unavailable"]:
            action = "HOLD"
            reason = "Injury or availability flag"

        elif not goalie["has_game"]:
            action = "NO GAME"
            reason = "No matched NHL game"

        else:
            action = "CHECK START"
            reason = (
                "Scheduled game; NHL starter "
                "not independently confirmed"
            )

        goalie["action"] = action
        goalie["reason"] = reason

    goalies.sort(
        key=lambda g: (
            g["unavailable"],
            not g["has_game"],
            g["gaa"] if g["gaa"] is not None else 99,
        )
    )

    changes = [
        p for p in skaters
        if p["current"] != p["recommended"]
        and not p["locked"]
        and p["current"] != "UNKNOWN"
        and (
            p["current"] in SLOTS
            or p["recommended"] in SLOTS
        )
    ]

    return {
        "date": date,
        "skaters": skaters,
        "goalies": goalies,
        "changes": changes,
        "games": len(schedule) // 2,
        "generated_at": datetime.now(
            EASTERN
        ).isoformat(),
    }
