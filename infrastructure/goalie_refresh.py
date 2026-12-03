"""Protected offline championship goalie analysis."""

import hashlib
import json

from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from config import TEAM_KEY

import analysis.goalies.goalie_championship as gc
import analysis.goalies.goalie_stress as gs
import analysis.goalies.goalie_recovery as gr

from analysis.championship.games_limits import remaining_games

from analysis.goalies.goalie_workload import simulate_workload

from analysis.skaters.roster_opportunities import (
    goalie_workload,
    load_roster_capacity,
    assess_ir_capacity,
)

from analysis.trades.trade_impact import save_json

from infrastructure.ir_refresh import validate_daily_snapshot


BASE = Path(__file__).resolve().parents[1]
DATA = BASE / "data"

OUTPUT = "goalie_championship.json"
MANIFEST = "goalie_manifest.json"
VERSION = 1

MODEL_FILES = (
    "infrastructure/goalie_refresh.py",
    "analysis/goalies/goalie_workload.py",
    "analysis/goalies/goalie_championship.py",
    "analysis/goalies/goalie_stress.py",
    "analysis/goalies/goalie_recovery.py",
    "analysis/goalies/goalie_acquisition.py",
    "analysis/championship/season_forecast.py",
    "analysis/skaters/roster_opportunities.py",
    "analysis/championship/games_limits.py",
    "infrastructure/ir_refresh.py",
)

INPUT_FILES = (
    "player_analysis.json",
    "player_intelligence.json",
    "goalie_acquisition.json",
    "season_forecast.json",
    "guarded_transactions.json",
    "games_usage.json",
    "league_settings.json",
    "collection_validation.json",
    "enhanced_manifest.json",
)


def read_json(filename):
    return json.loads(
        (DATA / filename).read_text()
    )


def digest(path):
    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


def input_hashes(target_date):
    target_date = date.fromisoformat(
        target_date
    ).isoformat()

    filenames = (
        *INPUT_FILES,
        f"gm_daily_{target_date}.json",
    )

    hashes = {
        name: digest(DATA / name)
        for name in filenames
    }

    hashes.update({
        f"model:{name}": digest(BASE / name)
        for name in MODEL_FILES
    })

    return hashes


def category_thresholds(forecast):
    standings = forecast["scenarios"][
        "current_pace"
    ]["standings"]

    mine = gc.find_team(standings)

    result = {}

    for stat, name in gs.GOALIE_CATEGORIES.items():
        value = float(mine["stats"][stat])
        direction = -1 if stat == "23" else 1

        rivals = [
            {
                "team": team["name"],
                "value": float(team["stats"][stat]),
                "difference": (
                    float(team["stats"][stat])
                    - value
                ) * direction,
            }
            for team in standings
            if team["team_key"] != TEAM_KEY
        ]

        ahead = sorted(
            [
                row for row in rivals
                if row["difference"] > 0
            ],
            key=lambda row: row["difference"],
        )

        behind = sorted(
            [
                row for row in rivals
                if row["difference"] < 0
            ],
            key=lambda row: row["difference"],
            reverse=True,
        )

        tied = [
            row for row in rivals
            if row["difference"] == 0
        ]

        result[name] = {
            "value": value,
            "roto_points": mine["roto_points"][stat],
            "next_ahead": ahead[0] if ahead else None,
            "next_behind": behind[0] if behind else None,
            "tied_teams": tied,
        }

    return result


def validate_result(result, target_date):
    if result["date"] != target_date:
        raise ValueError("Goalie result date mismatch.")

    if result["automatic_transactions"] is not False:
        raise ValueError("Invalid transaction policy.")

    if result["roster_decision"] != "HOLD":
        raise ValueError("Unexpected roster decision.")

    if not result["workload"]["complete"]:
        raise ValueError("Incomplete roster workload.")

    stress = result["stress"]

    expected = sum(
        len(row["scenarios"])
        for row in stress["transactions"]
    )

    if stress["scenario_count"] != expected:
        raise ValueError("Stress scenario count mismatch.")

    for row in stress["transactions"]:
        if (
            row["scenario_count"] != 54
            or len(row["scenarios"]) != 54
        ):
            raise ValueError(
                "Incomplete acquisition stress matrix."
            )

    recovery = result["recovery"]

    if recovery["status"] == "AVAILABLE":
        analysis = recovery["analysis"]

        if (
            analysis["scenario_count"] != 162
            or len(analysis["scenarios"]) != 162
        ):
            raise ValueError(
                "Incomplete recovery scenario matrix."
            )

        if (
            analysis["activation"]["drop_authorized"]
            or analysis["activation"]["activation_authorized"]
        ):
            raise ValueError(
                "Unexpected activation authorization."
            )


def build_analysis(target_date):
    analysis = read_json("player_analysis.json")
    intelligence = read_json("player_intelligence.json")
    acquisition = read_json("goalie_acquisition.json")
    forecast = read_json("season_forecast.json")
    guarded = read_json("guarded_transactions.json")
    usage = read_json("games_usage.json")

    if guarded["date"] != target_date:
        raise ValueError("Guarded analysis date mismatch.")

    if not guarded["caps_enforced"]:
        raise ValueError("Season caps not enforced.")

    if not (
        usage["date"]
        == forecast["snapshot_date"]
        == acquisition["snapshot_date"]
    ):
        raise ValueError(
            "Goalie source snapshot dates differ."
        )

    daily = read_json(
        f"gm_daily_{target_date}.json"
    )

    validate_daily_snapshot(
        daily, target_date
    )

    capacity = load_roster_capacity()

    occupancy = assess_ir_capacity(
        daily, capacity
    )

    remaining = remaining_games(
        require_fresh=True
    )["G"]

    played = int(
        usage["positions"]["G"]["played"]
    )

    limit = played + remaining
    slots = capacity["G"]

    rows = goalie_workload(
        analysis,
        intelligence,
        target_date,
    )

    roster = [
        row for row in rows
        if row["rostered"]
    ]

    workload = simulate_workload(
        roster,
        target_date,
        remaining,
        slots,
    )

    championship = gc.build_analysis(
        rows,
        acquisition,
        forecast,
        target_date,
        remaining,
        slots,
        limit,
    )

    stress = gs.build_analysis(
        rows,
        acquisition,
        forecast,
        target_date,
        remaining,
        slots,
        limit,
    )

    # Recovery is optional because the injured goalie
    # or outgoing player may no longer be on the roster.
    names = {
        row["name"]: row
        for row in roster
    }

    shesterkin = names.get("Igor Shesterkin")
    garand = names.get("Dylan Garand")

    if (
        shesterkin is None
        or garand is None
        or shesterkin.get("status")
            not in ("IR", "IR-LT")
    ):
        recovery = {
            "status": "NOT APPLICABLE",
            "analysis": None,
            "reason": (
                "Original recovery rotation "
                "is no longer applicable."
            ),
        }

    else:
        try:
            recovery = {
                "status": "AVAILABLE",
                "analysis": gr.build_analysis(
                    rows,
                    acquisition,
                    intelligence,
                    forecast,
                    occupancy,
                    target_date,
                    remaining,
                    slots,
                    limit,
                ),
            }

        except (ValueError, KeyError, TypeError) as exc:
            recovery = {
                "status": "UNAVAILABLE",
                "analysis": None,
                "reason": str(exc),
            }

    forecast_team = gc.find_team(
        forecast["scenarios"][
            "current_pace"
        ]["standings"]
    )

    result = {
        "date": target_date,
        "generated_at": datetime.now(
            ZoneInfo("America/Toronto")
        ).isoformat(),
        "snapshot_date": usage["date"],
        "season": {
            "played": played,
            "remaining": remaining,
            "limit": limit,
            "projected_games": forecast_team[
                "forecast_games"
            ]["goalie_games"],
        },
        "rotation": roster,
        "occupancy": occupancy,
        "workload": workload,
        "championship": championship,
        "stress": stress,
        "recovery": recovery,
        "thresholds": category_thresholds(forecast),
        "roster_decision": "HOLD",
        "automatic_transactions": False,
    }

    validate_result(result, target_date)

    return result


def load_valid_goalie_analysis(target_date):
    from infrastructure.refresh import load_enhanced

    load_enhanced(target_date)

    before = input_hashes(target_date)
    manifest = read_json(MANIFEST)

    if manifest["version"] != VERSION:
        raise ValueError("Goalie manifest version changed.")

    if manifest["team_key"] != TEAM_KEY:
        raise ValueError("Goalie manifest team mismatch.")

    if manifest["date"] != target_date:
        raise ValueError("Goalie manifest date mismatch.")

    if manifest["inputs"] != before:
        raise ValueError("Goalie analysis inputs changed.")

    output_hash = digest(DATA / OUTPUT)

    if manifest["output_hash"] != output_hash:
        raise ValueError("Goalie output changed.")

    result = read_json(OUTPUT)

    validate_result(result, target_date)

    freshness = validate_daily_snapshot(
        read_json(f"gm_daily_{target_date}.json"),
        target_date,
    )

    if (
        input_hashes(target_date) != before
        or digest(DATA / OUTPUT) != output_hash
        or read_json(MANIFEST) != manifest
    ):
        raise RuntimeError(
            "Goalie files changed during validation."
        )

    result["daily_freshness"] = freshness

    return result


def rebuild_goalie_analysis(target_date):
    """Caller must hold the protected refresh lock."""

    from infrastructure.refresh import load_enhanced

    load_enhanced(target_date)

    before = input_hashes(target_date)

    result = build_analysis(target_date)

    if input_hashes(target_date) != before:
        raise RuntimeError(
            "Goalie inputs changed during analysis."
        )

    (DATA / MANIFEST).unlink(missing_ok=True)

    save_json(OUTPUT, result)

    manifest = {
        "version": VERSION,
        "team_key": TEAM_KEY,
        "date": target_date,
        "generated_at": result["generated_at"],
        "inputs": before,
        "output_hash": digest(DATA / OUTPUT),
    }

    save_json(MANIFEST, manifest)

    load_valid_goalie_analysis(target_date)

    print(
        "Goalie analysis rebuilt and validated.",
        flush=True,
    )


def ensure_goalie_analysis(target_date):
    target_date = date.fromisoformat(
        target_date
    ).isoformat()

    if not (
        DATA / f"gm_daily_{target_date}.json"
    ).is_file():
        (DATA / MANIFEST).unlink(missing_ok=True)

        print("Goalie daily snapshot unavailable.")

        return "UNAVAILABLE"

    try:
        load_valid_goalie_analysis(target_date)

    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        RuntimeError,
    ) as exc:
        print(
            f"Goalie analysis requires rebuild: {exc}",
            flush=True,
        )

        rebuild_goalie_analysis(target_date)

        return "REBUILT"

    print("Goalie analysis cache is valid.")

    return "REUSED"


def main():
    from infrastructure.refresh_safety import protected_refresh

    target_date = read_json(
        "guarded_transactions.json"
    )["date"]

    with protected_refresh("cached", target_date):
        status = ensure_goalie_analysis(target_date)

    print("Goalie refresh status:", status)

    if status != "UNAVAILABLE":
        result = load_valid_goalie_analysis(
            target_date
        )

        print(
            "Acquisition scenarios:",
            result["stress"]["scenario_count"],
        )

        print(
            "Recovery status:",
            result["recovery"]["status"],
        )

        print(
            "Expected usable starts:",
            result["workload"]["expected_usable_starts"],
        )

        print(
            "Roster decision:",
            result["roster_decision"],
        )

    print("No external API requests performed.")
    print("No Yahoo transactions performed.")


if __name__ == "__main__":
    main()
