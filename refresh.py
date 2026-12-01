"""Read-only refresh and enhanced analysis orchestration."""
import hashlib
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

BASE_DIR = Path(__file__).resolve().parent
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
    return {name: hashlib.sha256((DATA / name).read_bytes()).hexdigest() for name in INPUTS + OUTPUTS}


def write(name, value):
    path = DATA / name
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value, indent=2, allow_nan=False))
    tmp.chmod(0o600)
    tmp.replace(path)


def run(script, *args):
    subprocess.run([sys.executable, str(BASE_DIR / script), *args], cwd=BASE_DIR, check=True)


def refresh_enhanced(target_date=None):
    from category_strategy import build_category_strategy
    from games_limits import remaining_games
    MANIFEST.unlink(missing_ok=True)
    target_date = target_date or datetime.now(ZoneInfo('America/Toronto')).date().isoformat()
    remaining_games(require_fresh=True)
    before = {name: hashlib.sha256((DATA / name).read_bytes()).hexdigest() for name in INPUTS}
    write('category_strategy.json', build_category_strategy(read('league_analysis.json')['standings']))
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
    from games_limits import remaining_games
    remaining_games(require_fresh=True)
    manifest = read(MANIFEST.name)
    if manifest['date'] != target_date or manifest['hashes'] != fingerprints():
        raise ValueError('Analysis date or source files changed.')
    age = (datetime.now(ZoneInfo('America/Toronto')) - datetime.fromisoformat(manifest['generated_at'])).total_seconds()
    if not 0 <= age <= 86400:
        raise ValueError('Enhanced analysis is stale.')
    return read('guarded_transactions.json'), read('category_strategy.json')


def refresh_data(on_progress=None, target_date=None):
    MANIFEST.unlink(missing_ok=True)
    total = len(PIPELINE) + 1
    for index, (description, script) in enumerate(PIPELINE, 1):
        print(f'[{index}/{total}] {description}', flush=True)
        if on_progress:
            on_progress(index, total, description)
        run(script)
    if on_progress:
        on_progress(total, total, 'Enhanced roster analysis')
    refresh_enhanced(target_date)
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


def refresh_mode(mode, target_date):
    if mode == 'full':
        refresh_data(target_date=target_date)
    elif mode == 'cached':
        refresh_enhanced(target_date)
    elif mode == 'quick':
        # Daily network calls are performed by the dashboard only.
        # Never escalate to a full collection implicitly.
        for name in ('league_analysis.json', 'player_analysis.json', 'transaction_analysis.json'):
            read(name)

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

            refresh_enhanced(target_date)

            load_enhanced(target_date)

            print(
                "Enhanced analysis rebuilt and validated.",
                flush=True,
            )
    else:
        raise ValueError('Unknown refresh mode')


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--enhanced':
        refresh_enhanced(sys.argv[2] if len(sys.argv) > 2 else None)
    else:
        refresh_data()
