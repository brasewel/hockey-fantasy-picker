"""Read-only validated data loader for the GM Action Center."""

import hashlib

from datetime import date
from pathlib import Path

from reporting.gm_action_center import (
    build_action_center,
    print_report,
    read_json,
)

from infrastructure.refresh import (
    load_enhanced,
    load_daily_snapshot,
    resolve_target_date,
)

from infrastructure.trade_refresh import load_valid_trade_analysis
from infrastructure.waiver_refresh import load_valid_waiver_analysis
from infrastructure.ir_refresh import (
    load_valid_ir_analysis,
    validate_daily_snapshot,
)
from infrastructure.goalie_refresh import load_valid_goalie_analysis



from config import TEAM_KEY
from reporting.gm_action_safety import apply_safeguards
from analysis.goalies.gm_daily_goalies import build_daily_goalie_review

DATA = Path(__file__).resolve().parents[1] / "data"

SOURCE_ERRORS = (
    OSError,
    ValueError,
    KeyError,
    TypeError,
    RuntimeError,
)

TRACKED_FILES = (
    "league_analysis.json",
    "daily_league_analysis.json",
    "games_usage.json",
    "all_team_rosters.json",
    "my_roster_normalized.json",
    "available_players_normalized.json",
    "player_analysis.json",
    "trade_analysis.json",
    "collection_validation.json",
    "category_strategy.json",
    "season_forecast.json",
    "guarded_transactions.json",
    "enhanced_manifest.json",
    "trade_manifest.json",
    "sustainable_trade_impact.json",
    "waiver_manifest.json",
    "sustainable_waivers.json",
    "waiver_watchlist.json",
    "ir_manifest.json",
    "ir_intelligence.json",
    "goalie_manifest.json",
    "goalie_championship.json",
)


def fingerprints(target_date):
    filenames = (
        *TRACKED_FILES,
        f"gm_daily_{target_date}.json",
    )

    result = {}

    for name in filenames:
        path = DATA / name

        try:
            result[name] = hashlib.sha256(
                path.read_bytes()
            ).hexdigest()

        except FileNotFoundError:
            result[name] = None

    return result



def load_ownership_evidence():
    payload = read_json("collection_validation.json")

    hashes = payload["source_hashes"]

    if not hashes:
        raise ValueError("Ownership source hashes missing.")

    for name, expected in hashes.items():
        if Path(name).name != name:
            raise ValueError("Invalid ownership source path.")

        actual = hashlib.sha256(
            (DATA / name).read_bytes()
        ).hexdigest()

        if actual != expected:
            raise ValueError(
                f"Ownership source changed: {name}"
            )

    analysis = read_json("player_analysis.json")

    available = {
        row["player_key"]
        for row in analysis["skaters"] + analysis["goalies"]
        if row.get("available") is True
        and row.get("my_player") is False
    }

    return payload, available


def validate_report_roster(daily, target_date):
    """Use the same ownership evidence as the Action Center."""
    from reporting.gm_action_safety import (
        validate_ownership, reconcile_daily_roster,
    )

    validate_daily_snapshot(daily, target_date)
    payload, _ = load_ownership_evidence()
    ownership = validate_ownership(payload, TEAM_KEY)
    if not reconcile_daily_roster(daily, ownership, TEAM_KEY)["consistent"]:
        raise ValueError("Daily roster differs from validated ownership.")


def load_action_center(target_date=None, now=None):
    target_date = str(
        resolve_target_date(target_date)
    )

    target_date = date.fromisoformat(
        target_date
    ).isoformat()

    before = fingerprints(target_date)

    errors = {}
    health = {}

    def attempt(name, loader):
        try:
            result = loader()

            if result is None:
                raise ValueError(
                    "Validated result unavailable."
                )

            health[name] = {
                "status": "AVAILABLE",
            }

            return result

        except SOURCE_ERRORS as exc:
            errors[name] = str(exc)

            health[name] = {
                "status": "UNAVAILABLE",
                "reason": str(exc),
            }

            return None

    def daily_loader():
        daily = load_daily_snapshot(target_date)

        validate_daily_snapshot(
            daily, target_date
        )

        return daily

    def enhanced_loader():
        load_enhanced(target_date)

        return {
            "strategy": read_json(
                "category_strategy.json"
            ),
            "forecast": read_json(
                "season_forecast.json"
            ),
        }

    daily = attempt(
        "Daily lineup",
        daily_loader,
    )

    enhanced = attempt(
        "Enhanced analysis",
        enhanced_loader,
    )

    trade_bundle = attempt(
        "Trade intelligence",
        load_valid_trade_analysis,
    )

    waiver_bundle = attempt(
        "Sustainable waivers",
        lambda: load_valid_waiver_analysis(
            target_date
        ),
    )

    ir = attempt(
        "IR intelligence",
        lambda: load_valid_ir_analysis(
            target_date
        ),
    )

    goalies = attempt(
        "Championship goalies",
        lambda: load_valid_goalie_analysis(
            target_date
        ),
    )

    strategy = (
        enhanced["strategy"]
        if enhanced else None
    )

    forecast = (
        enhanced["forecast"]
        if enhanced else None
    )

    trades = (
        trade_bundle[2]
        if trade_bundle else None
    )

    waivers = (
        waiver_bundle[0]
        if waiver_bundle else None
    )

    watchlist = (
        waiver_bundle[1]
        if waiver_bundle else None
    )

    # Trade analysis uses the season snapshot,
    # rather than the daily recommendation date.
    if trades is not None:
        if (
            forecast is None
            or trades.get("snapshot_date")
                != forecast.get("snapshot_date")
        ):
            reason = (
                "Trade and championship forecast "
                "snapshots cannot be reconciled."
            )

            errors["Trade intelligence"] = reason

            health["Trade intelligence"] = {
                "status": "UNAVAILABLE",
                "reason": reason,
            }

            trades = None

    from analysis.championship.daily_standings import FILENAME, summary
    from analysis.championship.category_strategy import build_category_strategy

    scoreboard = None
    daily_league = None
    try:
        candidate = read_json(FILENAME)
        scoreboard = summary(candidate)
        if candidate["date"] == target_date:
            daily_league = candidate
            strategy = build_category_strategy(candidate["standings"])
    except SOURCE_ERRORS:
        pass

    result = build_action_center(
        target_date,
        daily=daily,
        strategy=strategy,
        waivers=waivers,
        trades=trades,
        ir=ir,
        goalies=goalies,
        forecast=forecast,
        source_errors=errors,
        now=now,
    )


    result["daily_standings"] = scoreboard
    result["daily_standings_fresh"] = daily_league is not None
    # Historical display only; never feed this into transaction builders.
    if forecast is None:
        try:
            manifest = read_json("enhanced_manifest.json")
            expected = manifest["hashes"]["season_forecast.json"]
            if hashlib.sha256((DATA / "season_forecast.json").read_bytes()).hexdigest() == expected:
                result["historical_forecast"] = read_json("season_forecast.json")
        except SOURCE_ERRORS:
            pass
    result["forecast_basis"] = "Validated analytical snapshot; not live standings"

    try:
        ownership, available_keys = load_ownership_evidence()

    except SOURCE_ERRORS as exc:
        ownership = {
            "status": "FAILED",
            "errors": [str(exc)],
        }

        available_keys = None

    from datetime import datetime

    result = apply_safeguards(
        result,
        ownership,
        daily,
        trade_bundle[0] if trade_bundle else None,
        waivers,
        TEAM_KEY,
        datetime.fromisoformat(result["generated_at"]),
        available_keys=available_keys,
    )

    reconciled = result["safety"].get("roster_reconciliation") or {}
    health["Ownership reconciliation"] = {
        "status": (
            "AVAILABLE"
            if result["safety"]["ownership_valid"] and reconciled.get("consistent")
            else "UNAVAILABLE"
        ),
        "reason": result["safety"]["ownership_error"] or (
            None if reconciled.get("consistent") else "Daily roster reconciliation required."
        ),
    }


    def daily_goalie_loader():
        if daily is None:
            raise ValueError(
                "Validated daily or league evidence unavailable."
            )

        reconciliation = result["safety"].get(
            "roster_reconciliation"
        )

        if not reconciliation or not reconciliation["consistent"]:
            raise ValueError(
                "Daily roster reconciliation required."
            )

        league = daily_league or read_json("league_analysis.json")

        review = build_daily_goalie_review(
            daily,
            league["standings"],
            target_date,
        )

        if daily_league is not None:
            from analysis.championship.games_limits import load_games_usage
            usage = load_games_usage()
            stats = daily_league["my_team"]["stats"]
            if usage["stale"] or usage["positions"]["G"]["played"] != stats["30"]:
                review["decision"] = "PARTIAL REVIEW"
                review["best_combination"] = None
                review["combinations"] = []
                for row in review["recommendations"]:
                    if row["action"] in ("PREFERRED START", "REVIEW BENCH", "REVIEW START"):
                        row.update(action="MONITOR", reason="Verify current Yahoo goalie games limit.")
        review["advisory_only"] = True
        review["daily_fresh"] = result["safety"]["daily_fresh"]

        return review

    result["daily_goalie_review"] = attempt(
        "Daily goalie optimization",
        daily_goalie_loader,
    )

    if result["daily_goalie_review"] is None:
        result["evidence_status"] = "PARTIAL"

    result["source_health"] = health

    result["daily_snapshot"] = (
        {
            "generated_at": daily["generated_at"],
            "refresh_quality":
                daily["refresh_quality"],
        }
        if daily else None
    )

    result["waiver_discovery"] = (
        {
            "eligible_candidates":
                watchlist["eligible_candidates"],
            "ranked_candidates":
                len(watchlist["sustainable_rankings"]),
            "historical_collection_targets":
                watchlist["historical_collection_targets"],
        }
        if watchlist else None
    )

    if fingerprints(target_date) != before:
        raise RuntimeError(
            "GM source files changed during loading. "
            "Retry after the current refresh finishes."
        )

    return result


def main():
    import argparse

    parser = argparse.ArgumentParser(
        description="Read-only GM Action Center"
    )

    parser.add_argument(
        "--date",
        default=None,
    )

    args = parser.parse_args()

    result = load_action_center(args.date)

    print_report(result)

    print("\nSOURCE HEALTH")

    for name, health in result["source_health"].items():
        print(name, "|", health["status"])

        if health.get("reason"):
            print("  Reason:", health["reason"])

    print("\nNo project data files modified.")
    print("No external API requests performed.")
    print("No Yahoo transactions performed.")


if __name__ == "__main__":
    main()
