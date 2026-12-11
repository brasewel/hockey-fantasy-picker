"""Read-only refresh and enhanced analysis orchestration."""
import hashlib
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

BASE_DIR = Path(__file__).resolve().parents[1]
DATA = BASE_DIR / 'data'
PIPELINE = [
    ('Collect league data', 'fetch_league.py'),
    ('Collect competitor rosters', 'complete_collection.py'),
    ('Collect season statistics', 'fetch_season_stats.py'),
    ('Analyze league standings', 'league_analyzer.py'),
    ('Evaluate players', 'player_analyzer.py'),
    ('Evaluate transactions', 'transaction_simulator.py'),
    ('Collect player intelligence', 'player_intelligence.py'),
]
INPUTS = ('league_analysis.json', 'player_analysis.json', 'player_intelligence.json', 'games_usage.json')
OUTPUTS = ('category_strategy.json', 'player_projections.json', 'roster_simulation.json', 'guarded_transactions.json', 'season_forecast.json', 'goalie_acquisition.json')
MANIFEST = DATA / 'enhanced_manifest.json'


def read(name):
    return json.loads((DATA / name).read_text())


def fingerprints():
    from analysis.championship.daily_standings import scoreboard_fingerprint
    return {**scoreboard_fingerprint(DATA), **{name: hashlib.sha256((DATA / name).read_bytes()).hexdigest() for name in INPUTS + OUTPUTS}}


def write(name, value):
    path = DATA / name
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value, indent=2, allow_nan=False))
    tmp.chmod(0o600)
    tmp.replace(path)


SCRIPT_MODULES = {'player_analyzer.py': 'analysis.skaters.player_analyzer', 'projection_engine.py': 'analysis.skaters.projection_engine', 'roster_simulator.py': 'analysis.skaters.roster_simulator', 'transaction_simulator.py': 'analysis.skaters.transaction_simulator', 'goalie_acquisition.py': 'analysis.goalies.goalie_acquisition', 'transaction_guard.py': 'analysis.trades.transaction_guard', 'league_analyzer.py': 'analysis.championship.league_analyzer', 'season_forecast.py': 'analysis.championship.season_forecast', 'fetch_league.py': 'collectors.yahoo.fetch_league', 'fetch_season_stats.py': 'collectors.yahoo.fetch_season_stats', 'complete_collection.py': 'collectors.yahoo.complete_collection', 'player_intelligence.py': 'collectors.nhl.player_intelligence'}


def run(script, *args):
    import os

    timeout = int(
        os.environ.get(
            "FANTASY_GM_SUBPROCESS_TIMEOUT",
            "1800",
        )
    )

    if not 1 <= timeout <= 7200:
        raise ValueError(
            "Invalid subprocess timeout."
        )

    subprocess.run(
        [
            sys.executable,
            "-m",
            SCRIPT_MODULES[script],
            *args,
        ],
        cwd=BASE_DIR,
        check=True,
        timeout=timeout,
    )


def _refresh_enhanced(target_date=None):
    from analysis.championship.category_strategy import build_category_strategy
    from analysis.championship.games_limits import remaining_games
    MANIFEST.unlink(missing_ok=True)
    target_date = target_date or datetime.now(ZoneInfo('America/Toronto')).date().isoformat()
    remaining_games(require_fresh=True)
    from analysis.championship.daily_standings import analytical_league, scoreboard_fingerprint
    from analysis.championship.games_limits import load_games_usage
    before = {**scoreboard_fingerprint(DATA), **{name: hashlib.sha256((DATA / name).read_bytes()).hexdigest() for name in INPUTS}}
    usage = load_games_usage()
    league = analytical_league(read, usage)
    from config import TEAM_KEY
    stats = next(t['stats'] for t in league['standings'] if t['team_key'] == TEAM_KEY)
    positions = usage['positions']
    if (float(stats['29']) != sum(positions[p]['played'] for p in ('C', 'LW', 'RW', 'D'))
            or float(stats['30']) != positions['G']['played']):
        raise ValueError('Games tracker and league standings disagree.')
    write('category_strategy.json', build_category_strategy(league['standings']))
    run('projection_engine.py', target_date)
    run('roster_simulator.py', target_date)
    run('transaction_guard.py')
    run('season_forecast.py')
    run('goalie_acquisition.py')
    hashes = fingerprints()
    if any(hashes[name] != value for name, value in before.items()):
        raise RuntimeError('Inputs changed during analysis; rebuild required.')
    write(MANIFEST.name, {'date': target_date, 'generated_at': datetime.now(ZoneInfo('America/Toronto')).isoformat(), 'hashes': hashes})


def load_enhanced(target_date):
    from analysis.championship.games_limits import remaining_games, load_games_usage
    from analysis.championship.daily_standings import analytical_league
    remaining_games(require_fresh=True)
    analytical_league(read, load_games_usage())
    manifest = read(MANIFEST.name)
    if manifest['date'] != target_date or manifest['hashes'] != fingerprints():
        raise ValueError('Analysis date or source files changed.')
    age = (datetime.now(ZoneInfo('America/Toronto')) - datetime.fromisoformat(manifest['generated_at'])).total_seconds()
    if not 0 <= age <= 86400:
        raise ValueError('Enhanced analysis is stale.')
    return read('guarded_transactions.json'), read('category_strategy.json')


def _refresh_data(on_progress=None, target_date=None):
    MANIFEST.unlink(missing_ok=True)
    total = len(PIPELINE) + 1
    for index, (description, script) in enumerate(PIPELINE, 1):
        print(f'[{index}/{total}] {description}', flush=True)
        if on_progress:
            on_progress(index, total, description)
        run(script)
    if on_progress:
        on_progress(total, total, 'Enhanced roster analysis')
    _collect_scoreboard_for_analysis()
    _refresh_enhanced(target_date)
    print('Refresh pipeline finished.', flush=True)


def save_daily_snapshot(result):
    from datetime import date
    day = date.fromisoformat(result['date']).isoformat()
    write(f'gm_daily_{day}.json', result)


def load_daily_snapshot(target_date):
    from datetime import date
    day = date.fromisoformat(target_date).isoformat()
    try:
        result = read(f'gm_daily_{day}.json')
        if result.get('date') == day and all(k in result for k in ('generated_at', 'goalies', 'skaters', 'changes')):
            return result
    except (OSError, ValueError, TypeError):
        pass
    return None


def _collect_scoreboard_for_analysis():
    from analysis.championship.daily_standings import collect_once
    collect_once()


def _refresh_mode(mode, target_date):
    if mode == 'full':
        _refresh_data(target_date=target_date)
    elif mode in ('cached', 'quick'):
        # Reuse valid enhanced analysis in both modes.
        # Rebuild locally only when validation fails.
        # Never escalate to a full collection implicitly.
        for name in ('league_analysis.json', 'player_analysis.json', 'transaction_analysis.json'):
            read(name)

        if mode in ("quick", "cached"):
            from analysis.championship.games_limits import load_games_usage

            if load_games_usage()["stale"]:
                print(
                    "Games usage is stale. "
                    + (
                        "Refreshing daily lineup only."
                        if mode == "quick"
                        else "Retaining saved daily analysis."
                    ),
                    flush=True,
                )
                return

        if mode == "quick":
            _collect_scoreboard_for_analysis()

        try:
            load_enhanced(target_date)
            print(
                "Enhanced analysis cache is valid.",
                flush=True,
            )

        except (OSError, ValueError, KeyError, RuntimeError) as exc:
            print(
                f"Enhanced analysis requires recovery: {exc}",
                flush=True,
            )

            _refresh_enhanced(target_date)

            load_enhanced(target_date)

            print(
                "Enhanced analysis rebuilt and validated.",
                flush=True,
            )
    else:
        raise ValueError('Unknown refresh mode')




# Protected public refresh entry points.
from infrastructure.refresh_safety import (
    protected_refresh,
    validate_json_files,
)


def resolve_target_date(target_date=None):
    if target_date is None:
        return datetime.now(
            ZoneInfo("America/Toronto")
        ).date().isoformat()

    from datetime import date

    return date.fromisoformat(
        str(target_date)
    ).isoformat()


def validate_refresh_outputs(
    target_date, *, daily_only=False
):
    if not daily_only:
        validate_json_files()

    if daily_only:
        daily = load_daily_snapshot(target_date)

        if daily is None:
            raise RuntimeError(
                "Daily snapshot validation failed."
            )

        print(
            "Daily snapshot validated. "
            "Championship analysis requires updated games usage.",
            flush=True,
        )
        return

    load_enhanced(target_date)

    from infrastructure.collection_validator import (
        validate_collection,
        save_result,
    )

    result = validate_collection()

    if result["status"] != "PASSED":
        raise RuntimeError(
            "League collection validation failed: "
            + "; ".join(result["errors"])
        )

    # Preserve identical validation results so that
    # timestamp-only changes do not invalidate caches.
    existing = None

    try:
        existing = read("collection_validation.json")
    except (OSError, ValueError):
        pass

    def comparable(payload):
        return {
            key: value
            for key, value in payload.items()
            if key != "generated_at"
        }

    if (
        not isinstance(existing, dict)
        or comparable(existing) != comparable(result)
    ):
        save_result(result)

    print(
        "Collection validation passed:",
        result["team_count"], "teams;",
        result["owned_player_count"], "owned players;",
        result["available_player_count"], "available players.",
        flush=True,
    )


    from infrastructure.trade_refresh import ensure_trade_analysis

    trade_status = ensure_trade_analysis()

    print(
        "Trade analysis status:",
        trade_status,
        flush=True,
    )

    from infrastructure.waiver_refresh import ensure_waiver_analysis

    if trade_status != "UNAVAILABLE":
        waiver_status = ensure_waiver_analysis()
    else:
        waiver_status = "UNAVAILABLE"

    print(
        "Waiver analysis status:",
        waiver_status,
        flush=True,
    )

    from infrastructure.ir_refresh import ensure_ir_analysis

    if trade_status != "UNAVAILABLE":
        ir_status = ensure_ir_analysis(target_date)
    else:
        ir_status = "UNAVAILABLE"

    print(
        "IR analysis status:",
        ir_status,
        flush=True,
    )


    from infrastructure.goalie_refresh import ensure_goalie_analysis

    goalie_status = ensure_goalie_analysis(target_date)

    print(
        "Goalie analysis status:",
        goalie_status,
        flush=True,
    )



def refresh_enhanced(target_date=None):
    target_date = resolve_target_date(target_date)

    with protected_refresh(
        "cached",
        target_date,
        validator=lambda: validate_refresh_outputs(
            target_date
        ),
    ):
        return _refresh_enhanced(target_date)


def refresh_data(on_progress=None, target_date=None):
    target_date = resolve_target_date(target_date)

    with protected_refresh(
        "full",
        target_date,
        validator=lambda: validate_refresh_outputs(
            target_date
        ),
    ):
        return _refresh_data(
            on_progress=on_progress,
            target_date=target_date,
        )


def refresh_mode(
    mode,
    target_date,
    *,
    preflight=None,
    authorize=None,
):
    if mode not in ("quick", "full", "cached"):
        raise ValueError("Unknown refresh mode")

    target_date = resolve_target_date(target_date)

    from analysis.championship.games_limits import load_games_usage

    try:
        daily_only = (
            mode in ("quick", "cached")
            and load_games_usage()["stale"]
        )
    except (OSError, ValueError, KeyError, TypeError):
        if mode != "quick":
            raise
        daily_only = True
    validated = False

    def validate():
        if not validated:
            if daily_only:
                validate_refresh_outputs(target_date, daily_only=True)
            else:
                validate_refresh_outputs(target_date)

    with protected_refresh(
        mode,
        target_date,
        **(
            {"preflight": preflight}
            if preflight is not None else {}
        ),
        **(
            {"authorize": authorize}
            if authorize is not None else {}
        ),
        validator=validate,
    ):
        if mode == "quick":
            daily = _generate_daily_snapshot(target_date)
            # Keep a reconciled tracker even if secondary models fail later.
            from analysis.championship.games_usage_sync import synchronize
            if 'standings_refresh_error' not in daily:
                try:
                    synchronize(read, write)
                    daily_only = load_games_usage()['stale']
                except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
                    print('Maximum Games synchronization unavailable:', type(exc).__name__, flush=True)
            from infrastructure.ownership_refresh import synchronize_if_changed
            from infrastructure.refresh_safety import secondary_checkpoint
            try:
                with secondary_checkpoint():
                    synchronize_if_changed(daily, read, run)
                    _refresh_mode(mode, target_date)
                    validate()
            except (OSError, ValueError, KeyError, TypeError, RuntimeError,
                    subprocess.SubprocessError) as exc:
                # The checkpoint has restored secondary data. Keep the daily
                # evidence, but do not authorize dependent recommendations.
                daily_only = True
                daily["secondary_refresh_error"] = type(exc).__name__
                MANIFEST.unlink(missing_ok=True)
                save_daily_snapshot(daily)
                print("Secondary analysis unavailable:", type(exc).__name__, flush=True)
                validate()
            validated = True
            return daily

        _refresh_mode(mode, target_date)

        if mode == "cached":
            return load_daily_snapshot(target_date)

        return _generate_daily_snapshot(target_date)


def _generate_daily_snapshot(target_date):
    """Generate and persist daily analysis inside the refresh lock."""

    from datetime import date
    from analysis.skaters.lineup_optimizer import analyze_lineup
    from collectors.nhl.goalie_intelligence import enrich_goalies

    selected_date = date.fromisoformat(target_date)

    print("Analyzing daily roster and schedule...", flush=True)

    result = analyze_lineup(selected_date)

    if result.get("date") != target_date:
        raise RuntimeError(
            "Daily analysis returned an unexpected date."
        )

    required = ("generated_at", "goalies", "skaters", "changes")

    if not all(key in result for key in required):
        raise RuntimeError("Incomplete daily analysis.")

    print("Retrieving starting goalie intelligence...", flush=True)

    feed = enrich_goalies(
        result["goalies"],
        selected_date,
    )

    if not isinstance(feed, dict) or "goalies" not in feed:
        raise RuntimeError("Invalid goalie provider response.")

    scheduled_goalies = [
        goalie for goalie in result["goalies"]
        if goalie.get("has_game")
    ]

    game_ids = {
        str(goalie["nhl_game_id"])
        for goalie in scheduled_goalies
        if goalie.get("nhl_game_id") is not None
    }

    identities_complete = all(
        goalie.get("nhl_game_id") is not None
        for goalie in scheduled_goalies
    )

    relevant_warnings = []

    for warning in feed.get("warnings") or []:
        unrelated = (
            isinstance(warning, dict)
            and warning.get("code")
                == "model_projection_unavailable"
            and warning.get("nhl_game_id") is not None
            and identities_complete
            and str(warning["nhl_game_id"]) not in game_ids
        )

        if not unrelated:
            relevant_warnings.append(warning)

    result["goalies"] = feed["goalies"]
    result["goalie_feed"] = feed
    result["relevant_goalie_warnings"] = relevant_warnings

    result["refresh_quality"] = (
        "PARTIAL"
        if feed.get("error") or relevant_warnings
        else "COMPLETE"
    )

    # A scoreboard failure must not discard usable daily lineup evidence.
    from analysis.championship.daily_standings import collect_once
    try:
        collect_once()
    except Exception as exc:
        result["standings_refresh_error"] = type(exc).__name__
        print("Daily standings unavailable:", type(exc).__name__, flush=True)

    save_daily_snapshot(result)

    saved = load_daily_snapshot(target_date)

    if saved is None:
        raise RuntimeError(
            "Saved daily recommendations could not be validated."
        )

    print(
        "Daily recommendations saved:",
        result["refresh_quality"],
        flush=True,
    )

    return result


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--enhanced':
        refresh_enhanced(sys.argv[2] if len(sys.argv) > 2 else None)
    else:
        refresh_data()
