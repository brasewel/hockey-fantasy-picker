"""Read-only league-wide skater trade intelligence."""

import hashlib
import json
import math

from datetime import datetime
from pathlib import Path
from statistics import median
from zoneinfo import ZoneInfo


BASE_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = BASE_DIR / "data"

CATEGORIES = {
    "goals": "1",
    "assists": "2",
    "plus_minus": "4",
    "ppp": "8",
    "shots": "14",
    "blocks": "32",
}

POSITIONS = ("C", "LW", "RW", "D")

STARTING_SLOTS = {
    "C": 2,
    "LW": 2,
    "RW": 2,
    "D": 4,
}

FRANCHISE_PLAYERS = {
    "Connor McDavid",
    "Mikko Rantanen",
}

MIN_GAMES = 10
PRIOR_GAMES = 15

MIN_MY_GAIN = 0.10
MIN_PARTNER_GAIN = 0.02

MIN_FAIR_VALUE_RATIO = 0.85
MAX_FAIR_VALUE_RATIO = 1.20


def load_json(filename):
    return json.loads(
        (DATA_DIR / filename).read_text()
    )


def numeric(value):
    try:
        result = float(value)

        return result if math.isfinite(result) else None

    except (ValueError, TypeError):
        return None


def validate_ownership_source(ownership):
    if ownership.get("status") != "PASSED":
        raise RuntimeError(
            "Collection validation must pass before "
            "trade analysis."
        )

    for filename, expected in ownership[
        "source_hashes"
    ].items():
        actual = hashlib.sha256(
            (DATA_DIR / filename).read_bytes()
        ).hexdigest()

        if actual != expected:
            raise RuntimeError(
                f"Ownership source changed: {filename}"
            )


def extract_rates(player):
    rates = player.get("rates", {})

    result = {}

    for category, stat_id in CATEGORIES.items():
        value = numeric(
            rates.get(stat_id, rates.get(category))
        )

        if value is None:
            return None

        result[category] = value

    return result


def build_player_pool(analysis, ownership):
    players = []

    for player in analysis["skaters"]:
        key = player["player_key"]

        owner = ownership["ownership"].get(key)

        if owner is None:
            continue

        games = numeric(player.get("games"))
        rates = extract_rates(player)

        if (
            games is None
            or games < MIN_GAMES
            or rates is None
        ):
            continue

        positions = [
            position
            for position in player.get("positions", [])
            if position in POSITIONS
        ]

        if not positions:
            continue

        players.append({
            "player_key": key,
            "name": player["name"],
            "team_key": owner["team_key"],
            "team_name": owner["team_name"],
            "my_player": owner["my_player"],
            "positions": positions,
            "games": games,
            "healthy": bool(player.get("healthy")),
            "rates": rates,
        })

    return players


def category_baselines(players):
    baselines = {}

    for category in CATEGORIES:
        values = [
            player["rates"][category]
            for player in players
        ]

        center = median(values)

        deviations = [
            abs(value - center)
            for value in values
        ]

        scale = max(
            median(deviations) * 1.4826,
            0.05,
        )

        baselines[category] = {
            "center": center,
            "scale": scale,
        }

    return baselines


def value_players(players, baselines):
    result = []

    for player in players:
        row = dict(player)
        adjusted = {}
        standardized = {}

        for category in CATEGORIES:
            baseline = baselines[category]

            adjusted[category] = (
                player["rates"][category]
                * player["games"]
                + baseline["center"] * PRIOR_GAMES
            ) / (
                player["games"] + PRIOR_GAMES
            )

            standardized[category] = (
                adjusted[category]
                - baseline["center"]
            ) / baseline["scale"]

        row["adjusted_rates"] = adjusted
        row["category_values"] = standardized

        # Positive composite value used for
        # approximate trade fairness comparisons.
        average = (
            sum(standardized.values())
            / len(CATEGORIES)
        )

        row["general_value"] = math.exp(
            max(-3.0, min(3.0, average))
        )

        result.append(row)

    return result


def team_category_weights(standings, team_key):
    team = next(
        team for team in standings
        if team["team_key"] == team_key
    )

    weights = {}

    for category, stat_id in CATEGORIES.items():
        current = numeric(
            team["stats"].get(stat_id)
        )

        if current is None:
            weights[category] = 1.0
            continue

        values = [
            numeric(other["stats"].get(stat_id))
            for other in standings
            if other["team_key"] != team_key
        ]

        values = [
            value for value in values
            if value is not None
        ]

        if not values:
            weights[category] = 1.0
            continue

        ahead = [
            value - current
            for value in values
            if value > current
        ]

        behind = [
            current - value
            for value in values
            if value < current
        ]

        all_values = values + [current]

        spread = max(
            max(all_values) - min(all_values),
            1.0,
        )

        upside = (
            1 / (1 + 10 * min(ahead) / spread)
            if ahead else 0.0
        )

        downside = (
            1 / (1 + 10 * min(behind) / spread)
            if behind else 0.0
        )

        weights[category] = (
            0.35 + upside + 0.5 * downside
        )

    total = sum(weights.values())

    return {
        category: value / total
        for category, value in weights.items()
    }


def team_value(player, weights):
    return sum(
        player["category_values"][category]
        * weights[category]
        for category in CATEGORIES
    )


def filled_positions(roster):
    """Maximum number of distinct eligible starting slots."""

    slots = [
        position
        for position, count in STARTING_SLOTS.items()
        for _ in range(count)
    ]

    assigned = {}

    def assign(index, visited):
        player = roster[index]

        for slot_index, position in enumerate(slots):
            if position not in player["positions"]:
                continue

            if slot_index in visited:
                continue

            visited.add(slot_index)

            if (
                slot_index not in assigned
                or assign(
                    assigned[slot_index],
                    visited,
                )
            ):
                assigned[slot_index] = index
                return True

        return False

    for index in range(len(roster)):
        assign(index, set())

    return len(assigned)


def preserves_coverage(roster, outgoing, incoming):
    healthy_roster = [
        player for player in roster
        if player.get("healthy")
    ]

    replacement = [
        player for player in healthy_roster
        if player["player_key"]
        != outgoing["player_key"]
    ]

    replacement.append(incoming)

    if (
        filled_positions(replacement)
        < filled_positions(healthy_roster)
    ):
        return False

    # Protect position-specific depth as well as
    # aggregate starting-slot capacity.
    for position, capacity in STARTING_SLOTS.items():
        before = sum(
            position in player["positions"]
            for player in healthy_roster
        )

        after = sum(
            position in player["positions"]
            for player in replacement
        )

        if min(after, capacity) < min(before, capacity):
            return False

    return True


def evaluate_trade(
    outgoing,
    incoming,
    my_roster,
    partner_roster,
    my_weights,
    partner_weights,
):
    if outgoing["name"] in FRANCHISE_PLAYERS:
        return None

    if not (
        outgoing["healthy"]
        and incoming["healthy"]
    ):
        return None

    fairness = (
        incoming["general_value"]
        / outgoing["general_value"]
    )

    if not (
        MIN_FAIR_VALUE_RATIO
        <= fairness
        <= MAX_FAIR_VALUE_RATIO
    ):
        return None

    my_gain = (
        team_value(incoming, my_weights)
        - team_value(outgoing, my_weights)
    )

    partner_gain = (
        team_value(outgoing, partner_weights)
        - team_value(incoming, partner_weights)
    )

    if (
        my_gain < MIN_MY_GAIN
        or partner_gain < MIN_PARTNER_GAIN
    ):
        return None

    if not preserves_coverage(
        my_roster, outgoing, incoming
    ):
        return None

    if not preserves_coverage(
        partner_roster, incoming, outgoing
    ):
        return None

    changes = {
        category: round(
            incoming["adjusted_rates"][category]
            - outgoing["adjusted_rates"][category],
            4,
        )
        for category in CATEGORIES
    }

    return {
        "offer": outgoing["name"],
        "offer_key": outgoing["player_key"],
        "request": incoming["name"],
        "request_key": incoming["player_key"],
        "partner": incoming["team_name"],
        "partner_key": incoming["team_key"],
        "offer_positions": outgoing["positions"],
        "request_positions": incoming["positions"],
        "my_utility_gain": round(my_gain, 4),
        "partner_utility_gain": round(
            partner_gain, 4
        ),
        "fair_value_ratio": round(fairness, 4),
        "category_changes_per_game": changes,
        "decision": "TRADE REVIEW",
        "limitations": [
            "Season-rate screening only.",
            "Utility is not projected roto points.",
            "Future schedules not yet simulated.",
            "Trade acceptance is not predicted.",
            "Verify current ownership and eligibility.",
        ],
    }


def build_trade_analysis(
    analysis,
    ownership,
    league,
    my_team_key,
):
    players = build_player_pool(
        analysis, ownership
    )

    if not players:
        raise RuntimeError(
            "No eligible owned skaters found."
        )

    baselines = category_baselines(players)
    players = value_players(players, baselines)

    # Coverage checks include owned skaters that
    # were excluded from statistical valuation.
    coverage_rosters = {}

    for player in analysis["skaters"]:
        owner = ownership["ownership"].get(
            player["player_key"]
        )

        if owner is not None:
            coverage_rosters.setdefault(
                owner["team_key"], []
            ).append(player)

    rosters = {}

    for player in players:
        rosters.setdefault(
            player["team_key"], []
        ).append(player)

    my_roster = rosters.get(my_team_key, [])

    if not my_roster:
        raise RuntimeError(
            "Your roster is missing from trade analysis."
        )

    standings = league["standings"]

    weights = {
        team["team_key"]: team_category_weights(
            standings, team["team_key"]
        )
        for team in standings
    }

    trades = []
    evaluated = 0

    for team_key, roster in rosters.items():
        if team_key == my_team_key:
            continue

        for outgoing in my_roster:
            for incoming in roster:
                evaluated += 1

                trade = evaluate_trade(
                    outgoing,
                    incoming,
                    coverage_rosters[my_team_key],
                    coverage_rosters[team_key],
                    weights[my_team_key],
                    weights[team_key],
                )

                if trade is not None:
                    trades.append(trade)

    trades.sort(
        key=lambda trade: (
            trade["my_utility_gain"],
            trade["partner_utility_gain"],
        ),
        reverse=True,
    )

    return {
        "generated_at": datetime.now(
            ZoneInfo("America/Toronto")
        ).isoformat(),
        "ownership_generated_at": ownership.get(
            "generated_at"
        ),
        "ownership_source_hashes": ownership.get(
            "source_hashes"
        ),
        "players_valued": len(players),
        "my_players_valued": len(my_roster),
        "trade_partners": len(rosters) - 1,
        "trades_evaluated": evaluated,
        "franchise_players": sorted(
            FRANCHISE_PLAYERS
        ),
        "team_category_weights": weights,
        "player_values": sorted(
            players,
            key=lambda p: p["general_value"],
            reverse=True,
        ),
        "trades": trades,
        "priority_candidates": trades[:10],
        "decision": (
            "REVIEW POTENTIAL TRADES"
            if trades else "HOLD"
        ),
        "limitations": [
            "One-for-one skater trades only.",
            "Minimum season sample of 10 games.",
            "Historical rates are not calibrated forecasts.",
            "Category weights use current standings.",
            "Trade fairness is a heuristic.",
            "No transaction-specific season simulation yet.",
            "Injured players excluded from trade screening.",
            "Cached ownership requires live verification.",
            "No automatic Yahoo transactions.",
        ],
    }


def main():
    from config import TEAM_KEY
    from analysis.championship.daily_standings import analytical_league
    from analysis.championship.games_limits import load_games_usage

    ownership = load_json(
        "collection_validation.json"
    )

    validate_ownership_source(ownership)

    result = build_trade_analysis(
        load_json("player_analysis.json"),
        ownership,
        analytical_league(load_json, load_games_usage()),
        TEAM_KEY,
    )

    validate_ownership_source(ownership)

    print("=" * 70)
    print("LEAGUE-WIDE TRADE INTELLIGENCE")
    print("=" * 70)

    print("Players valued:", result["players_valued"])
    print("Your players:", result["my_players_valued"])
    print("Trade partners:", result["trade_partners"])
    print("Trades evaluated:", result["trades_evaluated"])
    print("Qualified trades:", len(result["trades"]))

    print("\nYOUR ROSTER VALUATION")

    for player in result["player_values"]:
        if player["my_player"]:
            print(
                f"{player['name']:25}"
                f"Value: {player['general_value']:.3f}"
            )

    print("\nTOP TRADE CANDIDATES")

    for trade in result["priority_candidates"]:
        print("\nOFFER:", trade["offer"])
        print("REQUEST:", trade["request"])
        print("PARTNER:", trade["partner"])

        print(
            "Your utility gain:",
            trade["my_utility_gain"],
        )

        print(
            "Partner utility gain:",
            trade["partner_utility_gain"],
        )

        print(
            "Fair value ratio:",
            trade["fair_value_ratio"],
        )

        print(
            "Per-game category changes:",
            trade["category_changes_per_game"],
        )

        print("Decision:", trade["decision"])

    print("\nFINAL TRADE DECISION")
    print(result["decision"])

    path = DATA_DIR / "trade_analysis.json"
    temporary = path.with_suffix(".tmp")

    temporary.write_text(
        json.dumps(
            result,
            indent=2,
            allow_nan=False,
        )
    )

    temporary.chmod(0o600)
    temporary.replace(path)

    print("\nSaved:", path)
    print("No external API requests performed.")
    print("No Yahoo transactions performed.")


if __name__ == "__main__":
    main()
