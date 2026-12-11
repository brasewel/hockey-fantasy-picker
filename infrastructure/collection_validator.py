"""Offline league collection validation and player ownership index."""

import hashlib
import json
import os

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


BASE_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = BASE_DIR / "data"

EXPECTED_TEAMS = 10
MAX_ROSTER_SIZE = 18

INPUT_FILES = (
    "all_team_rosters.json",
    "my_roster_normalized.json",
    "available_players_normalized.json",
    "league_analysis.json",
    "player_analysis.json",
    "player_database.json",
)


def load_json(filename):
    with (DATA_DIR / filename).open() as handle:
        return json.load(handle)


def fingerprint(filename):
    return hashlib.sha256(
        (DATA_DIR / filename).read_bytes()
    ).hexdigest()


def player_name(player):
    name = player.get("name")

    if isinstance(name, dict):
        return name.get("full") or player["player_key"]

    return name or player["player_key"]


def build_ownership_index(
    rosters,
    available,
    my_roster,
    standings,
    my_team_key,
):
    errors = []
    warnings = []
    ownership = {}
    teams = {}

    expected_keys = {
        team["team_key"] for team in standings
    }

    if len(expected_keys) != EXPECTED_TEAMS:
        errors.append(
            "Unexpected number of teams in standings."
        )

    for team in rosters:
        key = team["team_key"]
        name = team["team_name"]
        players = team["players"]

        if key in teams:
            errors.append(f"Duplicate team: {key}")
            continue

        teams[key] = {
            "team_key": key,
            "team_name": name,
            "player_count": len(players),
            "player_keys": [],
        }

        if not players:
            errors.append(f"Empty roster: {name}")

        if len(players) > MAX_ROSTER_SIZE:
            errors.append(
                f"Roster exceeds configured capacity: {name}"
            )

        for player in players:
            player_key = player.get("player_key")

            if not player_key:
                errors.append(
                    f"Missing player key: {name}"
                )
                continue

            if player_key in ownership:
                errors.append(
                    f"Duplicate ownership: {player_key}"
                )
                continue

            ownership[player_key] = {
                "player_key": player_key,
                "name": player_name(player),
                "team_key": key,
                "team_name": name,
                "my_player": key == my_team_key,
                "has_statistics": bool(
                    player.get("player_stats")
                ),
            }

            teams[key]["player_keys"].append(
                player_key
            )

    if set(teams) != expected_keys:
        errors.append(
            "Collected teams do not match standings."
        )

    if my_team_key not in teams:
        errors.append("Your team is missing.")

    available_keys = set()

    for player in available:
        key = player.get("player_key")

        if not key:
            errors.append(
                "Available player missing player key."
            )
            continue

        if key in available_keys:
            errors.append(
                f"Duplicate available player: {key}"
            )

        available_keys.add(key)

    if not available_keys:
        errors.append("Available player pool is empty.")

    overlap = sorted(
        available_keys.intersection(ownership)
    )

    if overlap:
        errors.append(
            f"{len(overlap)} players appear both owned "
            "and available."
        )

    own_keys = {
        key for key, player in ownership.items()
        if player["my_player"]
    }

    normalized_keys = {
        player.get("player_key")
        for player in my_roster
    }

    if own_keys != normalized_keys:
        errors.append(
            "Your normalized roster does not match "
            "the collected league roster."
        )

    missing_stats = [
        player["name"]
        for player in ownership.values()
        if not player["has_statistics"]
    ]

    if missing_stats:
        warnings.append(
            f"{len(missing_stats)} owned players "
            "have missing or empty statistics."
        )

    return {
        "status": "FAILED" if errors else "PASSED",
        "team_count": len(teams),
        "owned_player_count": len(ownership),
        "available_player_count": len(available_keys),
        "my_player_count": len(own_keys),
        "ownership_conflicts": overlap,
        "teams": teams,
        "ownership": ownership,
        "errors": errors,
        "warnings": warnings,
    }


def validate_collection():
    from config import TEAM_KEY

    before = {
        name: fingerprint(name)
        for name in INPUT_FILES
    }

    league = load_json("league_analysis.json")
    analysis = load_json("player_analysis.json")

    result = build_ownership_index(
        load_json("all_team_rosters.json"),
        load_json("available_players_normalized.json"),
        load_json("my_roster_normalized.json"),
        league["standings"],
        TEAM_KEY,
    )

    owned_keys = {
        key
        for key, player in result["ownership"].items()
        if player["my_player"]
    }

    analyzed_keys = {
        player["player_key"]
        for player in (
            analysis["skaters"] + analysis["goalies"]
        )
        if player.get("my_player")
    }

    # An owned player can lack usable season statistics. Verify explicit
    # exclusions against the same raw database used by the analyzer.
    from analysis.skaters import player_analyzer as analyzer

    excluded = analysis.get("unevaluated_owned", [])
    excluded_keys = [row["player_key"] for row in excluded]
    database = load_json("player_database.json")
    raw = {row["player_key"]: row for row in database}
    valid_exclusions = set()
    for key in excluded_keys:
        player = raw.get(key)
        if player is None or not analyzer.is_my_player(player):
            continue
        if analyzer.is_goalie(player):
            insufficient = analyzer.evaluate_goalie(player) is None
        else:
            insufficient = analyzer.skater_rates(player) is None
        if insufficient:
            valid_exclusions.add(key)

    if (
        len(excluded_keys) != len(set(excluded_keys))
        or set(excluded_keys) != valid_exclusions
        or analyzed_keys & valid_exclusions
        or owned_keys != analyzed_keys | valid_exclusions
    ):
        result["errors"].append(
            "Analyzed roster differs from collected ownership."
        )
    result["unevaluated_owned_keys"] = sorted(valid_exclusions)
    if valid_exclusions:
        result["warnings"].append(
            f"{len(valid_exclusions)} owned players lack evaluable season statistics."
        )

    available_conflicts = [
        player["player_key"]
        for player in (
            analysis["skaters"] + analysis["goalies"]
        )
        if player.get("available")
        and player["player_key"] in result["ownership"]
    ]

    if available_conflicts:
        result["errors"].append(
            "Player analysis marks owned players "
            "as available."
        )

    after = {
        name: fingerprint(name)
        for name in INPUT_FILES
    }

    if before != after:
        result["errors"].append(
            "Source files changed during validation."
        )

    result["status"] = (
        "FAILED" if result["errors"] else "PASSED"
    )

    result["generated_at"] = datetime.now(
        ZoneInfo("America/Toronto")
    ).isoformat()

    result["source_hashes"] = before

    result["limitations"] = [
        "Validation uses existing local data.",
        "Ownership is not verified against live Yahoo.",
        "Collection timestamps may differ.",
        "Structural consistency does not prove freshness.",
        "No Yahoo transactions performed.",
    ]

    return result


def save_result(result):
    path = DATA_DIR / "collection_validation.json"
    temporary = path.with_suffix(".tmp")

    temporary.write_text(
        json.dumps(result, indent=2, allow_nan=False)
    )

    os.chmod(temporary, 0o600)
    temporary.replace(path)


def main():
    result = validate_collection()

    print("=" * 70)
    print("LEAGUE COLLECTION AND OWNERSHIP VALIDATION")
    print("=" * 70)

    print("Status:", result["status"])
    print("Teams:", result["team_count"])
    print("Owned players:", result["owned_player_count"])
    print("Available players:", result["available_player_count"])
    print("Your roster:", result["my_player_count"])

    print("\nTEAM ROSTERS")

    for team in result["teams"].values():
        print(
            f"{team['team_name']:35}"
            f"{team['player_count']:3} players"
        )

    print("\nERRORS")

    for error in result["errors"]:
        print("-", error)

    if not result["errors"]:
        print("None")

    print("\nWARNINGS")

    for warning in result["warnings"]:
        print("-", warning)

    if not result["warnings"]:
        print("None")

    save_result(result)

    print("\nSaved: data/collection_validation.json")
    print("No external API requests performed.")
    print("No Yahoo transactions performed.")

    if result["status"] != "PASSED":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
