"""Reconcile ownership on a protected quick refresh, without waiver pagination."""
from config import TEAM_KEY
from infrastructure.collection_validator import build_ownership_index


def keys(players):
    result = [p['player_key'] for p in players]
    if not result or len(result) != len(set(result)):
        raise ValueError('Empty or duplicate roster keys.')
    return set(result)


def reconcile_pool(rosters, available, database, standings, daily_keys, team_key):
    owned = {p['player_key'] for t in rosters for p in t['players']}
    mine = next(t['players'] for t in rosters if t['team_key'] == team_key)
    if keys(mine) != daily_keys:
        raise ValueError('Live league roster differs from daily roster; retry later.')
    old = {p['player_key']: p for p in database}
    # Only retain previously observed available players. A newly dropped player
    # may be on waivers; defer discovery until the next full collection.
    pool = []
    for p in available:
        key = p['player_key']
        if key not in owned:
            record = dict(p)
            if key in old:
                from collectors.yahoo.fetch_season_stats import valid_season_stats
                if valid_season_stats(old[key]):
                    record['player_stats'] = old[key]['player_stats']
            pool.append(record)
    result = build_ownership_index(rosters, pool, mine, standings, team_key)
    if result['status'] != 'PASSED':
        raise ValueError('; '.join(result['errors']))
    return pool


def synchronize_if_changed(daily, read, run):
    actual = keys(daily['skaters'] + daily['goalies'])
    if actual == keys(read('my_roster_normalized.json')):
        return False
    from collectors.yahoo import complete_collection as collector
    from collectors.yahoo.fetch_league import save_json
    from infrastructure.collection_validator import validate_collection, save_result
    from datetime import datetime, timezone
    print('Roster changed; synchronizing league ownership.', flush=True)
    available = read('available_players_normalized.json')
    database = read('player_database.json')
    rosters = collector.collect_team_rosters()
    pool = reconcile_pool(rosters, available, database,
                          read('league_analysis.json')['standings'], actual, TEAM_KEY)
    save_json('available_players_normalized.json', pool)
    index = read('available_player_index.json')
    pool_keys = {p['player_key'] for p in pool}
    save_json('available_player_index.json', [p for p in index if p['player_key'] in pool_keys])
    summary = read('collection_summary.json')
    summary.update(ownership_refreshed_at=datetime.now(timezone.utc).isoformat(),
                   rostered_players=sum(len(t['players']) for t in rosters),
                   available_players=len(pool),
                   waiver_source='Cached waiver pool filtered against refreshed ownership')
    save_json('collection_summary.json', summary)
    run('fetch_season_stats.py')
    if not read('player_database_summary.json')['complete']:
        raise ValueError('Ownership refresh has incomplete season statistics.')
    run('player_analyzer.py')
    run('transaction_simulator.py')
    result = validate_collection()
    if result['status'] != 'PASSED':
        raise ValueError('; '.join(result['errors']))
    save_result(result)
    return True
