"""Cached NHL historical season intelligence for trade valuation."""

import argparse
import json
import math
import os
import tempfile
import time

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from collectors.nhl.player_intelligence import (
    NHL_API,
    get_json,
    find_nhl_player,
)

from analysis.trades.trade_intelligence import (
    validate_ownership_source,
)

from infrastructure.refresh_safety import refresh_lock


BASE_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = BASE_DIR / "data"
CACHE_PATH = DATA_DIR / "historical_intelligence.json"

EASTERN = ZoneInfo("America/Toronto")

CACHE_VERSION = 1
REQUEST_INTERVAL = 0.5
DEFAULT_MAX_PLAYERS = 5

FIELDS = {
    "goals": "goals",
    "assists": "assists",
    "plus_minus": "plusMinus",
    "ppp": "powerPlayPoints",
    "shots": "shots",
    "blocks": "blockedShots",
}


def timestamp():
    return datetime.now(EASTERN).isoformat()


def load_json(filename):
    return json.loads(
        (DATA_DIR / filename).read_text()
    )


def numeric(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def previous_seasons(current_season):
    year = int(str(current_season)[:4])

    return [
        f"{year - 1}{year}",
        f"{year - 2}{year - 1}",
    ]


def load_cache():
    if not CACHE_PATH.exists():
        return {
            "version": CACHE_VERSION,
            "players": {},
            "failures": {},
        }

    cache = json.loads(CACHE_PATH.read_text())

    if cache.get("version") != CACHE_VERSION:
        raise RuntimeError(
            "Unsupported historical cache version."
        )

    return cache


def save_cache(cache):
    cache["generated_at"] = timestamp()

    fd, temporary = tempfile.mkstemp(
        prefix=".historical-",
        suffix=".tmp",
        dir=DATA_DIR,
    )

    try:
        with os.fdopen(fd, "w") as handle:
            json.dump(
                cache,
                handle,
                indent=2,
                allow_nan=False,
            )

        os.chmod(temporary, 0o600)
        os.replace(temporary, CACHE_PATH)

    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)



def combine_team_splits(rows, season):
    """Combine validated NHL regular-season team stints."""

    if len(rows) < 2:
        raise ValueError("Expected multiple team stints.")

    teams = []
    sequences = []
    games = 0

    for row in rows:
        if (
            str(row.get("season")) != str(season)
            or row.get("leagueAbbrev") != "NHL"
            or str(row.get("gameTypeId")) != "2"
        ):
            raise ValueError("Inconsistent season metadata.")

        name = row.get("teamName", {})

        if isinstance(name, dict):
            name = name.get("default", "")

        name = str(name).strip()

        if (
            not name
            or name.lower() in (
                "total", "totals", "all teams"
            )
            or name.lower().endswith(" teams")
            or row.get("teamAbbrev") == "TOT"
        ):
            raise ValueError("Ambiguous team record.")

        teams.append(name.casefold())

        sequence = numeric(row.get("sequence"))

        if sequence is None or not sequence.is_integer():
            raise ValueError("Invalid stint sequence.")

        sequences.append(int(sequence))

        gp = numeric(row.get("gamesPlayed"))

        if (
            gp is None
            or not gp.is_integer()
            or not 0 < gp <= 100
        ):
            raise ValueError("Invalid games played.")

        games += int(gp)

    if len(set(teams)) != len(teams):
        raise ValueError("Duplicate team records.")

    if sorted(sequences) != list(
        range(1, len(rows) + 1)
    ):
        raise ValueError("Incomplete or duplicate stints.")

    if not 0 < games <= 100:
        raise ValueError("Invalid combined games played.")

    totals = {}
    rates = {}

    for category, field in FIELDS.items():
        values = [
            numeric(row.get(field))
            for row in rows
        ]

        if category != "plus_minus" and any(
            value is not None and value < 0
            for value in values
        ):
            raise ValueError(
                f"Invalid counting statistic: {category}"
            )

        total = (
            sum(values)
            if all(value is not None for value in values)
            else None
        )

        totals[category] = total

        rates[category] = (
            round(total / games, 6)
            if total is not None
            else None
        )

    return {
        "status": "AVAILABLE",
        "games": games,
        "totals": totals,
        "rates": rates,
        "missing_categories": [
            category
            for category, value in rates.items()
            if value is None
        ],
        "aggregation": "VALIDATED_TEAM_SPLITS",
        "team_count": len(rows),
        "source_rows": rows,
    }


def extract_season_totals(payload, seasons):
    """Extract completed NHL regular-season summaries.

    Missing fields remain None rather than becoming zero.
    """

    rows = payload.get("seasonTotals")

    if not isinstance(rows, list):
        raise ValueError(
            "Unexpected NHL seasonTotals response."
        )

    result = {}

    for season in seasons:
        matches = [
            row for row in rows
            if str(row.get("season")) == str(season)
            and row.get("leagueAbbrev") == "NHL"
            and str(row.get("gameTypeId")) == "2"
        ]

        if not matches:
            result[season] = {
                "status": "NO_NHL_HISTORY",
                "games": 0,
                "rates": {
                    category: None
                    for category in FIELDS
                },
            }
            continue

        # Avoid double-counting aggregate totals
        # and individual team splits.
        aggregate = []

        for row in matches:
            name = row.get("teamName", {})

            if isinstance(name, dict):
                name = name.get("default", "")

            label = str(name).strip().lower()

            if (
                label in ("total", "totals", "all teams")
                or label.endswith(" teams")
                or row.get("teamAbbrev") == "TOT"
            ):
                aggregate.append(row)

        if len(aggregate) == 1:
            matches = aggregate

        elif len(aggregate) > 1:
            raise ValueError(
                f"Ambiguous aggregate totals: {season}"
            )

        elif len(matches) > 1:
            try:
                result[season] = combine_team_splits(
                    matches, season
                )

            except ValueError as exc:
                result[season] = {
                    "status": "MULTI_TEAM_REVIEW",
                    "games": None,
                    "rates": {
                        category: None
                        for category in FIELDS
                    },
                    "source_rows": matches,
                    "warning": str(exc),
                }

            continue

        games = numeric(
            matches[0].get("gamesPlayed")
        )

        if games is None or not 0 < games <= 100:
            raise ValueError(
                f"Invalid games played: {season}"
            )

        totals = {}
        rates = {}

        for category, field in FIELDS.items():
            total = numeric(matches[0].get(field))

            if (
                total is not None
                and category != "plus_minus"
                and total < 0
            ):
                raise ValueError(
                    f"Invalid {category}: {season}"
                )

            totals[category] = total

            rates[category] = (
                round(total / games, 6)
                if total is not None
                else None
            )

        result[season] = {
            "status": "AVAILABLE",
            "games": int(games),
            "totals": totals,
            "rates": rates,
            "missing_categories": [
                category
                for category, value in rates.items()
                if value is None
            ],
        }

    return result


def build_targets(analysis, trades):
    skaters = {
        player["player_key"]: player
        for player in analysis["skaters"]
    }

    targets = {
        key: player
        for key, player in skaters.items()
        if player.get("my_player")
    }

    for trade in trades["trades"]:
        for field in ("offer_key", "request_key"):
            key = trade[field]

            if key in skaters:
                targets[key] = skaters[key]

    return targets


def cache_valid(record, seasons):
    if not record:
        return False

    if not record.get("nhl_player_id"):
        return False

    return all(
        season in record.get("seasons", {})
        for season in seasons
    )



def build_waiver_targets(analysis, ownership):
    """Load validated historical waiver collection targets."""

    from analysis.waivers.waiver_watchlist import fingerprints

    watchlist = load_json("waiver_watchlist.json")

    if watchlist.get("source_hashes") != fingerprints():
        raise RuntimeError(
            "Waiver watchlist is outdated. "
            "Rebuild cached trade and waiver analysis first."
        )

    skaters = {
        player["player_key"]: player
        for player in analysis["skaters"]
    }

    targets = {}

    for row in watchlist["historical_collection_targets"]:
        key = row["player_key"]

        player = skaters.get(key)

        if player is None:
            raise RuntimeError(
                f"Waiver target missing from analysis: {key}"
            )

        if (
            key in ownership["ownership"]
            or player.get("my_player")
            or not player.get("available")
            or not player.get("healthy")
        ):
            raise RuntimeError(
                f"Waiver target no longer eligible: "
                f"{player['name']}"
            )

        targets[key] = player

    return targets



def build_ir_targets(analysis, ownership):
    """Load validated injured skater research targets."""

    from analysis.injuries.ir_intelligence import (
        fingerprints,
        eligible_ir_skater,
    )

    result = load_json("ir_intelligence.json")

    if result.get("source_hashes") != fingerprints(
        result["date"]
    ):
        raise RuntimeError(
            "IR research is outdated. Rebuild analysis."
        )

    skaters = {
        player["player_key"]: player
        for player in analysis["skaters"]
    }

    targets = {}

    for row in result["historical_collection_targets"]:
        key = row["player_key"]
        player = skaters.get(key)

        if player is None or not eligible_ir_skater(
            player, ownership
        ):
            raise RuntimeError(
                f"IR target no longer eligible: {key}"
            )

        targets[key] = player

    if len(targets) > 5:
        raise RuntimeError(
            "IR research budget exceeded."
        )

    return targets


def collect(
    max_players=DEFAULT_MAX_PLAYERS,
    waiver_mode=False,
    ir_mode=False,
):
    if waiver_mode and ir_mode:
        raise ValueError("Conflicting collection modes.")

    if ir_mode and not 1 <= max_players <= 5:
        raise ValueError(
            "IR collection permits 1 to 5 players."
        )

    ownership = load_json(
        "collection_validation.json"
    )

    validate_ownership_source(ownership)

    analysis = load_json("player_analysis.json")
    trades = load_json("trade_analysis.json")
    intelligence = load_json(
        "player_intelligence.json"
    )

    if (
        trades["ownership_source_hashes"]
        != ownership["source_hashes"]
    ):
        raise RuntimeError(
            "Trade analysis is outdated."
        )

    seasons = previous_seasons(
        intelligence["season"]
    )

    if ir_mode:
        targets = build_ir_targets(
            analysis, ownership
        )
    elif waiver_mode:
        targets = build_waiver_targets(
            analysis, ownership
        )
    else:
        targets = build_targets(analysis, trades)

    known_ids = {
        key: player["nhl_player_id"]
        for key, player in intelligence["players"].items()
        if player.get("nhl_player_id")
    }

    cache = load_cache()

    pending = [
        (key, player)
        for key, player in targets.items()
        if not cache_valid(
            cache["players"].get(key),
            seasons,
        )
    ]

    print("=" * 65)
    print("HISTORICAL PLAYER INTELLIGENCE")
    print("=" * 65)

    print(
        "Collection mode:",
        "IR RESEARCH" if ir_mode
        else "WAIVER WATCHLIST" if waiver_mode
        else "ROSTER AND TRADES",
    )

    print("Historical seasons:", seasons)
    print("Target players:", len(targets))
    print("Already cached:", len(targets) - len(pending))
    print("Pending players:", len(pending))
    print("Maximum player attempts:", max_players)

    attempts = 0
    landing_requests = 0
    identification_attempts = 0
    successes = 0

    for key, player in pending[:max_players]:
        attempts += 1

        print(
            f"\n[{attempts}/{min(max_players, len(pending))}] "
            f"{player['name']}",
            flush=True,
        )

        nhl_id = None

        try:
            old_record = cache["players"].get(key, {})

            nhl_id = (
                known_ids.get(key)
                or old_record.get("nhl_player_id")
                or cache["failures"].get(key, {}).get(
                    "nhl_player_id"
                )
            )

            if not nhl_id:
                identification_attempts += 1
                nhl_id = find_nhl_player(player)

                time.sleep(REQUEST_INTERVAL)

            if not nhl_id:
                raise ValueError(
                    "Unable to identify NHL player."
                )

            landing_requests += 1

            payload = get_json(
                f"{NHL_API}/player/{nhl_id}/landing"
            )

            returned_id = payload.get("playerId")

            if (
                returned_id is None
                or int(returned_id) != int(nhl_id)
            ):
                raise ValueError(
                    "NHL player identity mismatch."
                )

            historical = extract_season_totals(
                payload,
                seasons,
            )

            cache["players"][key] = {
                "name": player["name"],
                "nhl_player_id": nhl_id,
                "collected_at": timestamp(),
                "seasons": historical,
            }

            cache["failures"].pop(key, None)

            successes += 1

            for season, record in historical.items():
                print(
                    season,
                    "|", record["status"],
                    "| GP:", record["games"],
                )

                if record.get("missing_categories"):
                    print(
                        "Missing:",
                        record["missing_categories"],
                    )

        except Exception as exc:
            cache["failures"][key] = {
                "name": player["name"],
                "attempted_at": timestamp(),
                "error_type": type(exc).__name__,
                "error": str(exc),
                "nhl_player_id": nhl_id,
            }

            print(
                "WARNING:",
                type(exc).__name__,
                str(exc),
            )

            save_cache(cache)

            # Stop the batch after a failure instead
            # of repeatedly contacting an unhealthy API.
            print("Stopping batch after failure.")
            break

        save_cache(cache)
        time.sleep(REQUEST_INTERVAL)

    remaining = sum(
        not cache_valid(
            cache["players"].get(key),
            seasons,
        )
        for key in targets
    )

    print("\n" + "=" * 65)
    print("COLLECTION SUMMARY")
    print("=" * 65)

    print("Players attempted:", attempts)
    print("Players collected:", successes)
    print("Landing requests:", landing_requests)
    print("Identification attempts:", identification_attempts)
    print("Remaining uncached:", remaining)

    print("\nSaved:", CACHE_PATH)
    print("No Yahoo transactions performed.")

    return cache


def show_status():
    cache = load_cache()

    print("=" * 65)
    print("HISTORICAL CACHE STATUS")
    print("=" * 65)

    print("Cached players:", len(cache["players"]))
    print("Recorded failures:", len(cache["failures"]))

    for player in cache["players"].values():
        print("\n" + player["name"])

        for season, record in player["seasons"].items():
            print(
                season,
                "|", record["status"],
                "| GP:", record["games"],
                "| Rates:", record["rates"],
            )

    print("\nNo external API requests performed.")


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--collect",
        action="store_true",
        help="Collect missing historical player records.",
    )

    parser.add_argument(
        "--max-players",
        type=int,
        default=DEFAULT_MAX_PLAYERS,
    )

    parser.add_argument(
        "--collect-waivers",
        action="store_true",
        help="Collect historical waiver watchlist targets.",
    )

    parser.add_argument(
        "--collect-ir",
        action="store_true",
        help="Collect historical injured skater records.",
    )

    args = parser.parse_args()

    if sum((
        args.collect,
        args.collect_waivers,
        args.collect_ir,
    )) > 1:
        parser.error("Choose one collection mode.")

    if args.collect_ir and not 1 <= args.max_players <= 5:
        parser.error(
            "IR collection requires --max-players 1 to 5."
        )

    if not 1 <= args.max_players <= 50:
        parser.error(
            "--max-players must be between 1 and 50."
        )

    if args.collect or args.collect_waivers or args.collect_ir:
        with refresh_lock():
            collect(
                args.max_players,
                waiver_mode=args.collect_waivers,
                ir_mode=args.collect_ir,
            )
    else:
        show_status()


if __name__ == "__main__":
    main()
