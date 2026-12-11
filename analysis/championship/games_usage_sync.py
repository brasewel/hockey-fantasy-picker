"""Reconcile inferred historical appearances with Yahoo's official totals.

A snapshot dated D is a morning baseline through D-1. Manual snapshots
must be confirmed against the scoreboard for their date before use.
"""
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo
from analysis.championship.games_limits import SEASON_LIMITS, SEASON_END
from collectors.yahoo.yahoo_parser import find_sections, normalize_record

MAX_CATCHUP = 7
SKATERS = ('C', 'LW', 'RW', 'D')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def number(value):
    try:
        n = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError('Invalid Yahoo statistic') from exc
    require(n.is_finite(), 'Nonfinite Yahoo statistic')
    return n


def appearances(raw, day):
    counts = dict.fromkeys(SEASON_LIMITS, 0)
    seen = set()
    records = find_sections(raw, 'player')
    require(bool(records), 'Historical roster missing')
    for record in records:
        p = normalize_record(record)
        key = p['player_key']
        require(bool(key) and key not in seen, 'Duplicate historical player')
        seen.add(key)
        slot = normalize_record(p['selected_position'])
        require(slot.get('date') == day and slot.get('coverage_type') == 'date', 'Historical position date mismatch')
        pos = slot['position']
        if pos in ('BN', 'IR', 'IR+', 'IR-LT'):
            continue
        require(pos in counts, 'Unknown historical position')
        stats = p['player_stats']
        # Yahoo places coverage metadata under '0' but stats alongside it.
        stats = {**stats.get('0', {}), **stats}
        require(stats.get('date') == day and stats.get('coverage_type') == 'date', 'Historical statistics date mismatch')
        values = {}
        for entry in stats['stats']:
            item = entry['stat']
            require(item['stat_id'] not in values, 'Duplicate statistic')
            values[item['stat_id']] = item['value']
        required = ('19','22','23','25','24','26','27') if pos == 'G' else ('1','2','4','8','14','32')
        require(all(k in values for k in required), 'Incomplete historical statistics')
        observed = [values[k] for k in required]
        if all(v == '-' for v in observed):
            continue
        if pos == 'G':
            # No minutes or GP field was present in the discovered response.
            # Numeric counting stats indicate an appearance, subject to aggregate reconciliation.
            for k in ('19', '22', '25', '24', '27'):
                require(values[k] != '-', 'Ambiguous goalie appearance')
                require(number(values[k]) >= 0, 'Invalid goalie statistic')
            require(any(number(values[k]) > 0 for k in ('19','22','25','24','27')), 'Ambiguous all-zero goalie appearance')
        else:
            require(all(v != '-' for v in observed), 'Ambiguous skater appearance')
            for v in observed:
                number(v)
        counts[pos] += 1
    return counts


def totals(snapshot, team_key):
    matches = [t for t in snapshot['standings'] if t['team_key'] == team_key]
    require(len(matches) == 1, 'Missing or duplicate team standings')
    stats = matches[0]['stats']
    return number(stats['29']), number(stats['30'])


def reconstruct(baseline, scoreboard, fetch, team_key, today):
    start = date.fromisoformat(baseline['date'])
    require(scoreboard['date'] == today.isoformat(), 'Current scoreboard unavailable')
    require(0 <= (today-start).days <= MAX_CATCHUP, 'Tracker catch-up exceeds safe range; enter verified baseline')
    require(today <= SEASON_END, 'Season ended')
    counts = {}
    for pos, cap in SEASON_LIMITS.items():
        item = baseline['positions'][pos]
        played, projected = item['played'], item['projected']
        require(type(played) is int and 0 <= played <= cap and type(projected) is int and projected >= played, 'Invalid baseline')
        counts[pos] = played
    expected = totals(scoreboard, team_key)
    if start == today:
        require((sum(counts[p] for p in SKATERS), counts['G']) == expected, 'Same-day tracker mismatch')
        return baseline
    # Legacy manual snapshots are not necessarily morning snapshots. The
    # caller must explicitly confirm the cutoff before advancing them.
    require(baseline.get('through_date') == (start-timedelta(days=1)).isoformat(), 'Confirm baseline cutoff before automatic tracking')
    for offset in range((today-start).days):
        day = (start+timedelta(days=offset)).isoformat()
        delta = appearances(fetch(day), day)
        for pos, cap in SEASON_LIMITS.items():
            counts[pos] += delta[pos]
            require(counts[pos] <= cap, 'Season cap edge case requires manual reconciliation')
    require((sum(counts[p] for p in SKATERS), counts['G']) == expected, 'Inferred appearances disagree with Yahoo standings')
    # Preserve the prior projected remaining-games pace, scaled by days left.
    old_days = max(1, (SEASON_END-start).days)
    new_days = max(0, (SEASON_END-today).days)
    positions = {p: {'played': counts[p], 'projected': counts[p]+round((baseline['positions'][p]['projected']-baseline['positions'][p]['played'])*new_days/old_days)} for p in counts}
    return {'date': today.isoformat(), 'through_date': (today-timedelta(days=1)).isoformat(), 'positions': positions, 'source': 'reconciled_yahoo_daily_appearances', 'projection_source': 'local_remaining_pace_estimate'}


def synchronize(read, write):
    from config import TEAM_KEY
    today = datetime.now(ZoneInfo('America/Toronto')).date()
    baseline = read('games_usage.json')
    scoreboard = read('daily_league_analysis.json')
    def fetch(day):
        from collectors.yahoo.fetch_league import client
        return client.get(f'team/{TEAM_KEY}/roster;date={day}/players/stats')
    updated = reconstruct(baseline, scoreboard, fetch, TEAM_KEY, today)
    if updated != baseline:
        write('games_usage.json', updated)
        print('Maximum Games synchronized with Yahoo aggregate totals.', flush=True)
    return updated


def confirm_initial_baseline(read, write):
    """Explicit migration for the user-confirmed December 10 morning baseline."""
    baseline = read('games_usage.json')
    require(baseline['date'] == '2026-12-10', 'Unexpected baseline date')
    require([baseline['positions'][p]['played'] for p in SEASON_LIMITS] == [62,60,60,120,32], 'Unexpected baseline totals')
    baseline['through_date'] = '2026-12-09'
    write('games_usage.json', baseline)


if __name__ == '__main__':
    import argparse
    from infrastructure.refresh import read, write
    from infrastructure.refresh_safety import refresh_lock
    from infrastructure.refresh_recovery_guard import ensure_clear
    parser = argparse.ArgumentParser()
    parser.add_argument('--confirm-dec10-baseline', action='store_true', required=True)
    parser.parse_args()
    with refresh_lock():
        ensure_clear()
        confirm_initial_baseline(read, write)
    print('Baseline cutoff confirmed locally. No external requests.')
