
import json
import math
import statistics

from config import BASE_DIR, TEAM_KEY

DATA_DIR = BASE_DIR / "data"

SKATER_CATEGORIES = {
    "1": "Goals",
    "2": "Assists",
    "4": "Plus/Minus",
    "8": "PPP",
    "14": "Shots",
    "32": "Blocks",
}

# Initial category weights.
# These are heuristics, not projected roto points.
WEIGHTS = {
    "1": 1.8,
    "2": 1.0,
    "4": 1.2,
    "8": 1.2,
    "14": 1.6,
    "32": 0.8,
}

MIN_SKATER_GAMES = 10
MIN_GOALIE_GAMES = 5


def load_json(filename):
    with (DATA_DIR / filename).open() as f:
        return json.load(f)


def player_name(player):
    name = player.get("name", {})

    if isinstance(name, dict):
        return name.get("full", "Unknown")

    return str(name)


def get_positions(player):
    positions = []

    for item in player.get("eligible_positions", []):
        if isinstance(item, dict):
            position = item.get("position")

            if position:
                positions.append(position)

    return positions


def get_stat(player, stat_id):
    value = player.get(
        "season_stats", {}
    ).get(str(stat_id))

    if isinstance(value, (int, float)):
        if math.isfinite(value):
            return value

    return None


def games_played(player):
    return get_stat(player, "0")


def is_goalie(player):
    return (
        player.get("position_type") == "G"
        or "G" in get_positions(player)
    )


def is_available(player):
    return player.get("ownership") is None


def is_my_player(player):
    ownership = player.get("ownership") or {}

    return ownership.get("team_key") == TEAM_KEY


def healthy(player):
    status = player.get("status", "")

    return status not in {
        "IR", "IR-LT", "IR+", "O", "DTD",
        "NA", "SUSP"
    }


def skater_rates(player):
    gp = games_played(player)

    if not gp or gp <= 0:
        return None

    rates = {}

    for stat_id in SKATER_CATEGORIES:
        value = get_stat(player, stat_id)

        if value is None:
            return None

        rates[stat_id] = value / gp

    return rates


def build_baselines(players):
    samples = {
        stat_id: []
        for stat_id in SKATER_CATEGORIES
    }

    for player in players:
        if is_goalie(player):
            continue

        gp = games_played(player) or 0

        if gp < MIN_SKATER_GAMES:
            continue

        rates = skater_rates(player)

        if rates is None:
            continue

        for stat_id, value in rates.items():
            samples[stat_id].append(value)

    baselines = {}

    for stat_id, values in samples.items():
        if len(values) < 2:
            raise RuntimeError(
                f"Insufficient samples: {stat_id}"
            )

        baselines[stat_id] = {
            "mean": statistics.mean(values),
            "stdev": statistics.pstdev(values),
        }

    return baselines


def evaluate_skater(player, baselines):
    rates = skater_rates(player)

    if rates is None:
        return None

    gp = games_played(player)

    # Shrink small-sample production toward
    # the population average.
    reliability = gp / (gp + 15)

    score = 0

    for stat_id, rate in rates.items():
        baseline = baselines[stat_id]

        if baseline["stdev"] == 0:
            continue

        z = (
            rate - baseline["mean"]
        ) / baseline["stdev"]

        score += (
            z
            * WEIGHTS[stat_id]
            * reliability
        )

    return {
        "player_key": player["player_key"],
        "name": player_name(player),
        "positions": get_positions(player),
        "nhl_team": player.get(
            "editorial_team_abbr"
        ),
        "games": gp,
        "status": player.get("status", ""),
        "healthy": healthy(player),
        "score": round(score, 4),
        "rates": rates,
        "stats": player.get("season_stats", {}),
        "available": is_available(player),
        "my_player": is_my_player(player),
        "undroppable": str(
            player.get("is_undroppable", 0)
        ) == "1",
        "keeper": str(
            player.get("is_keeper", 0)
        ) == "1",
    }


def evaluate_goalie(player):
    gp = games_played(player)

    if not gp or gp <= 0:
        return None

    wins = get_stat(player, "19")
    gaa = get_stat(player, "23")
    sv = get_stat(player, "26")
    shutouts = get_stat(player, "27")

    if any(
        value is None
        for value in (wins, gaa, sv, shutouts)
    ):
        return None

    return {
        "player_key": player["player_key"],
        "name": player_name(player),
        "positions": get_positions(player),
        "nhl_team": player.get(
            "editorial_team_abbr"
        ),
        "games": gp,
        "wins": wins,
        "win_rate": wins / gp,
        "gaa": gaa,
        "save_percentage": sv,
        "shutouts": shutouts,
        "status": player.get("status", ""),
        "healthy": healthy(player),
        "available": is_available(player),
        "my_player": is_my_player(player),
    }


def print_skater(player):
    positions = "/".join(player["positions"])

    print(
        f"{player['name']:25} "
        f"{positions:7} "
        f"GP {player['games']:4.0f} "
        f"Score {player['score']:7.2f}"
    )


def main():
    print("=" * 70)
    print("B'S WINNING SQUAD - PLAYER INTELLIGENCE")
    print("=" * 70)

    players = load_json("player_database.json")
    baselines = build_baselines(players)

    skaters = []
    goalies = []
    skipped = []
    unevaluated_owned = []

    for player in players:
        if is_goalie(player):
            result = evaluate_goalie(player)

            if result:
                goalies.append(result)
            else:
                skipped.append(player_name(player))
                if is_my_player(player):
                    unevaluated_owned.append({
                        "player_key": player["player_key"],
                        "name": player_name(player),
                        "status": player.get("status", ""),
                        "reason": "INSUFFICIENT_SEASON_STATISTICS",
                    })

        else:
            result = evaluate_skater(
                player, baselines
            )

            if result:
                skaters.append(result)
            else:
                skipped.append(player_name(player))
                if is_my_player(player):
                    unevaluated_owned.append({
                        "player_key": player["player_key"],
                        "name": player_name(player),
                        "status": player.get("status", ""),
                        "reason": "INSUFFICIENT_SEASON_STATISTICS",
                    })

    skaters.sort(
        key=lambda p: p["score"],
        reverse=True,
    )

    my_skaters = [
        p for p in skaters
        if p["my_player"]
    ]

    available_skaters = [
        p for p in skaters
        if p["available"]
        and p["healthy"]
        and p["games"] >= MIN_SKATER_GAMES
    ]

    print("\nYOUR SKATERS\n")

    for player in my_skaters:
        print_skater(player)

    print("\nTOP 25 AVAILABLE SKATERS\n")

    for player in available_skaters[:25]:
        print_skater(player)

    print("\nTOP 15 AVAILABLE WINGERS\n")

    available_wingers = [
        p for p in available_skaters
        if set(p["positions"]) & {"LW", "RW"}
    ]

    for player in available_wingers[:15]:
        print_skater(player)

    print("\nYOUR GOALIES\n")

    for player in goalies:
        if player["my_player"]:
            print(
                f"{player['name']:25} "
                f"GP {player['games']:3.0f} "
                f"W {player['wins']:3.0f} "
                f"GAA {player['gaa']:.2f} "
                f"SV% {player['save_percentage']:.3f}"
            )

    print("\nAVAILABLE GOALIES - BY WINS\n")

    available_goalies = [
        p for p in goalies
        if p["available"]
        and p["healthy"]
        and p["games"] >= MIN_GOALIE_GAMES
    ]

    available_goalies.sort(
        key=lambda p: p["wins"],
        reverse=True,
    )

    for player in available_goalies[:20]:
        print(
            f"{player['name']:25} "
            f"GP {player['games']:3.0f} "
            f"W {player['wins']:3.0f} "
            f"GAA {player['gaa']:.2f} "
            f"SV% {player['save_percentage']:.3f}"
        )

    print("\nANALYSIS COVERAGE")
    print("Total records:", len(players))
    print("Skaters evaluated:", len(skaters))
    print("Goalies evaluated:", len(goalies))
    print("Insufficient data:", len(skipped))

    report = {
        "weights": WEIGHTS,
        "baselines": baselines,
        "skaters": skaters,
        "goalies": goalies,
        "insufficient_data": skipped,
        "unevaluated_owned": unevaluated_owned,
    }

    output = DATA_DIR / "player_analysis.json"

    with output.open("w") as f:
        json.dump(report, f, indent=2)

    output.chmod(0o600)

    print("\nPlayer analysis saved.")
    print("Screening only - no transactions recommended.")


if __name__ == "__main__":
    main()
