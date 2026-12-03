"""Optional personal notifications; no Yahoo writes."""
import hashlib
import json
import os
from pathlib import Path

from automation.gm_runner import ROOT, atomic_write

STATE = ROOT / 'runtime' / 'pushbullet'


def message(report):
    lines = []
    standings = report.get('daily_standings') or {}
    if report.get('daily_standings_fresh') and standings:
        lines.append(f"Rank {standings['rank']} | {standings['points']} roto points")
    safety = report.get('safety') or {}
    safe = (safety.get('daily_fresh') is True and
            safety.get('ownership_valid') is True and
            (safety.get('roster_reconciliation') or {}).get('consistent') is True)
    if not safe:
        lines.append('Daily evidence incomplete: verify Yahoo lineup manually.')
    actions = report.get('actions', [])
    moves, notes, research = [], [], []
    for row in actions:
        if row.get('source') == 'Daily lineup' and safe:
            for p in row.get('evidence', {}).get('changes', []):
                verb = 'BENCH' if p['recommended'] == 'BN' else 'START'
                moves.append(f"{verb} {p['name']}: {p['current']} -> {p['recommended']} (before {p['start_time']} ET)")
        elif row.get('classification') in ('TRADE REVIEW', 'ROSTER REVIEW', 'RESEARCH'):
            research.append('Review only: ' + row['title'])

    review = report.get('daily_goalie_review') or {}
    goalie_safe = (safe and review.get('daily_fresh') is True
                   and review.get('snapshot_stale') is False)
    # Daily goalie actions carry the actual Yahoo slot and starter evidence.
    evidence = {}
    for row in actions:
        if row.get('source') == 'Daily goalies':
            name = row['title'].split(':', 1)[0]
            evidence[name] = row.get('evidence', {})
    recommendations = review.get('recommendations', [])
    selected = set((review.get('best_combination') or {}).get('goalies', []))
    confirmed = []
    for p in recommendations:
        e = evidence.get(p['name'], {})
        if (p['action'] == 'PREFERRED START' and p['name'] in selected
                and e.get('externally_confirmed') is True
                and e.get('starter_status') == 'CONFIRMED STARTER'
                and e.get('locked') is False and e.get('current') in ('G', 'BN')):
            confirmed.append(p['name'])
    # Only propose a complete, capacity-safe swap. Never infer a bench
    # instruction from MONITOR alone or displace a locked goalie.
    incoming = [n for n in confirmed if evidence[n]['current'] == 'BN']
    outgoing = [n for n, e in evidence.items()
                if e.get('current') == 'G' and e.get('locked') is False
                and n not in selected and e.get('starter_status') == 'NOT EXPECTED TO START']
    occupied = sum(e.get('current') == 'G' for e in evidence.values())
    needed = max(0, occupied + len(incoming) - 2)
    remaining = review.get('remaining_games')
    can_move = (goalie_safe and len(evidence) == len(recommendations)
                and all(p['name'] in evidence for p in recommendations)
                and isinstance(remaining, int) and remaining >= len(selected)
                and occupied <= 2 and len(outgoing) >= needed
                and len(confirmed) == len(selected) and bool(incoming)
                and all(e.get('locked') is False for e in evidence.values() if e.get('current') == 'G'))
    moved = set()
    if can_move:
        for name in outgoing[:needed]:
            moves.append(f'BENCH {name}: G -> BN (paired goalie swap)')
            moved.add(name)
        for name in incoming:
            moves.append(f"START {name}: BN -> G (before {evidence[name]['start_time']} ET)")
            moved.add(name)
    for p in recommendations:
        name, action = p['name'], p['action']
        e = evidence.get(name, {})
        if not goalie_safe:
            action = 'VERIFY MANUALLY'
        elif name in moved:
            continue
        elif name in confirmed and e.get('current') == 'G':
            action = 'KEEP at G'
        elif name in incoming:
            action = 'REVIEW START - verify available slot'
        elif e.get('locked') is True:
            action = 'KEEP - locked'
        notes.append(f"{name}: {action} | {e.get('starter_status', 'Unknown')} | {e.get('start_time', '-')} ET")
    if moves:
        lines.extend(['LINEUP ACTIONS (verify in Yahoo):', *moves])
    else:
        lines.append('No explicit lineup moves recommended; review goalie status below.')
    if notes:
        lines.extend(['GOALIES:', *notes])
    if research:
        lines.extend(['ROSTER RESEARCH (not transactions):', *research])
    lines.append('Verify starters, locks and games limits in Yahoo. No automatic transactions.')
    return '\n'.join(lines)


def send(title, body):
    from config import BASE_DIR  # loads local .env
    import requests
    token = os.getenv('PUSHBULLET_ACCESS_TOKEN')
    if not token:
        return False
    payload = {'type': 'note', 'title': title, 'body': body}
    device = os.getenv('PUSHBULLET_DEVICE_IDEN')
    if device:
        payload['device_iden'] = device
    response = requests.post('https://api.pushbullet.com/v2/pushes',
                             headers={'Access-Token': token}, json=payload,
                             timeout=10, allow_redirects=False)
    if not 200 <= response.status_code < 300:
        raise RuntimeError('Pushbullet HTTP ' + str(response.status_code))
    return True


def notify(report, *, pregame=False):
    """Best effort; a notification failure must not invalidate a GM report."""
    try:
        from config import BASE_DIR
        if not os.getenv('PUSHBULLET_ACCESS_TOKEN'):
            return False
        import fcntl
        STATE.mkdir(parents=True, exist_ok=True)
        body = message(report)
        digest = hashlib.sha256(body.encode()).hexdigest()
        path = STATE / (report['date'] + '.json')
        with (STATE / 'lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            old = json.loads(path.read_text()) if path.exists() else {}
            if old.get('digest') == digest and (pregame or old.get('morning')):
                return False
            if not send('Fantasy Hockey GM - ' + ('Pre-game update' if pregame else 'Daily report'), body):
                return False
            atomic_write(path, json.dumps({'digest': digest, 'morning': not pregame or old.get('morning', False)}))
            return True
    except Exception as exc:
        print('Pushbullet notification failed:', type(exc).__name__)
        return False


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--test', action='store_true', required=True)
    parser.parse_args()
    try:
        ok = send('Fantasy Hockey GM', 'Test notification. No Yahoo changes performed.')
        print('Test sent.' if ok else 'Pushbullet token not configured.')
    except Exception as exc:
        print('Test failed:', type(exc).__name__)
        ok = False
    raise SystemExit(0 if ok else 1)
