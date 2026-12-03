"""Optional personal notifications; no Yahoo writes."""
import hashlib
import json
import os
from pathlib import Path

from gm_runner import ROOT, atomic_write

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
    for row in report.get('actions', []):
        if row.get('source') == 'Daily lineup' and safe:
            for p in row.get('evidence', {}).get('changes', []):
                lines.append(f"{p['name']}: {p['current']} -> {p['recommended']} (before {p['start_time']} ET)")
        elif row.get('classification') in ('TRADE REVIEW', 'ROSTER REVIEW', 'RESEARCH'):
            lines.append('Review only: ' + row['title'])
    review = report.get('daily_goalie_review') or {}
    for p in review.get('recommendations', []):
        action = p['action']
        if not safe or not review.get('daily_fresh') or review.get('snapshot_stale') is not False:
            action = 'VERIFY MANUALLY'
        lines.append(f"{p['name']}: {action}")
    for row in report.get('actions', []):
        if row.get('source') == 'Daily goalies':
            e = row.get('evidence', {})
            if e.get('start_time') not in (None, '-'):
                lines.append(f"{row['title']} | {e.get('starter_status')} | {e['start_time']} ET")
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
