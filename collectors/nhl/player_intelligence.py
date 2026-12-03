"""Read-only NHL recent form and upcoming schedule collection."""
import json
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
import requests

from infrastructure.api_monitor import monitored_call

BASE_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = BASE_DIR / 'data'
NHL_API = 'https://api-web.nhle.com/v1'
NHL_SEARCH = 'https://search.d3.nhle.com/api/v1/search/player'
EASTERN = ZoneInfo('America/Toronto')
SESSION = requests.Session()
SESSION.headers.update({'User-Agent': 'FantasyHockeyGM/1.0', 'Accept': 'application/json'})
TEAM_ALIASES = {'LA':'LAK','NJ':'NJD','SJ':'SJS','TB':'TBL','MON':'MTL','WAS':'WSH','VEG':'VGK'}

def normalize_name(name):
    return ''.join(c.lower() for c in unicodedata.normalize('NFKD', str(name or '')) if c.isalnum())

def normalize_team(team):
    team = str(team or '').upper()
    return TEAM_ALIASES.get(team, team)

def get_json(url, params=None):
    response = monitored_call(
        "nhl",
        "player_intelligence",
        "GET",
        SESSION.get,
        url,
        params=params,
        timeout=20,
    )
    response.raise_for_status()
    return response.json()

def load_json(filename):
    return json.loads((DATA_DIR / filename).read_text())

def save_json(filename, payload):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = DATA_DIR / filename
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(payload, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    temporary.replace(path)

def _search_nhl_player(player):
    name = player['name']
    team = normalize_team(player.get('nhl_team'))
    for query in dict.fromkeys([name, name.replace('-', ' '), name.split()[-1], name.split()[-1].split('-')[-1]]):
        results = get_json(NHL_SEARCH, {'culture':'en-us','limit':50,'q':query})
        if not isinstance(results, list):
            continue
        matches = [p for p in results if normalize_name(p.get('name')) == normalize_name(name)]
        team_matches = [p for p in matches if normalize_team(p.get('teamAbbrev')) == team]
        ids = {p['playerId'] for p in (team_matches or matches) if p.get('playerId')}
        if len(ids) == 1:
            return int(ids.pop())
    return None


def find_nhl_player(player):
    from collectors.nhl.nhl_identity_cache import lookup, remember

    key = player.get("player_key")
    name = player["name"]

    if key:
        cached = lookup(key, name)

        if cached is not None:
            return cached

    nhl_id = _search_nhl_player(player)

    if nhl_id is not None and key:
        remember(
            key,
            name,
            nhl_id,
            "nhl_search",
        )

    return nhl_id


def fetch_game_log(player_id, season):
    games = get_json(f'{NHL_API}/player/{player_id}/game-log/{season}/2').get('gameLog')
    if not isinstance(games, list):
        raise ValueError('Unexpected NHL game-log response')
    return games

def summarize_skater(games):
    fields = {'goals':'goals','assists':'assists','plus_minus':'plusMinus','ppp':'powerPlayPoints','shots':'shots','blocks':'blockedShots'}
    totals, rates = {}, {}
    for label, field in fields.items():
        values = [g.get(field) for g in games]
        total = sum(map(float, values)) if values and all(v is not None for v in values) else None
        totals[label] = total
        rates[label] = round(total / len(games), 4) if total is not None else None
    return {'games':len(games),'totals':totals,'rates':rates}

def summarize_goalie(games):
    result = {'games':len(games),'complete':False,'wins':None,'starts':None,'shutouts':None,'saves':None,'shots_against':None,'gaa':None,'save_percentage':None,'win_rate':None,'minutes':None}
    if not games:
        return result
    shots = ga = seconds = 0
    try:
        for g in games:
            s, a = int(g['shotsAgainst']), int(g['goalsAgainst'])
            m, sec = map(int, g['toi'].split(':'))
            if not 0 <= a <= s or m < 0 or not 0 <= sec < 60:
                raise ValueError('Invalid goalie totals')
            pct = g.get('savePctg')
            if s and pct is not None and abs((s-a)/s-float(pct)) > .002:
                raise ValueError('Save percentage mismatch')
            shots += s; ga += a; seconds += m*60+sec
    except (KeyError, TypeError, ValueError) as exc:
        result['warning'] = str(exc)
        return result
    wins = sum(g.get('decision') == 'W' for g in games)
    result.update(saves=shots-ga, shots_against=shots, goals_against=ga, minutes=seconds/60,
                  gaa=round(ga*3600/seconds, 3) if seconds else None,
                  save_percentage=round((shots-ga)/shots,4) if shots else None,
                  wins=wins, win_rate=round(wins/len(games),4),
                  starts=sum(int(g['gamesStarted']) for g in games) if all(g.get('gamesStarted') is not None for g in games) else None,
                  shutouts=sum(int(g['shutouts']) for g in games) if all(g.get('shutouts') is not None for g in games) else None,
                  complete=bool(seconds and shots))
    return result

def recent_form(games, is_goalie, as_of):
    return {str(days):(summarize_goalie if is_goalie else summarize_skater)([g for g in games if (as_of-timedelta(days=days-1)).isoformat() <= g.get('gameDate','') <= as_of.isoformat()]) for days in (7,14,30)}

def fetch_upcoming_schedule(start_date, days=21):
    schedule, failed = {}, []
    now = datetime.now(timezone.utc)
    for offset in range(days):
        date = (start_date+timedelta(days=offset)).isoformat()
        try:
            from collectors.nhl.nhl_schedule_cache import get_schedule

            payload = get_schedule(
                date,
                lambda requested_date: get_json(
                    f'{NHL_API}/score/{requested_date}'
                ),
            )

            games = payload.get('games')
            if not isinstance(games,list):
                raise ValueError('Missing schedule data')
            entries = []
            for g in games:
                start = datetime.fromisoformat(g['startTimeUTC'].replace('Z','+00:00'))
                if start <= now or g.get('gameState') not in ('FUT','PRE') or g.get('gameScheduleState') in ('PPD','CNCL'):
                    continue
                entries.append({'game_id':g.get('id'),'home':g['homeTeam']['abbrev'],'away':g['awayTeam']['abbrev'],'start':g['startTimeUTC'],'state':g.get('gameState')})
            schedule[date] = entries
        except Exception as exc:
            failed.append(date)
            print(f'Schedule unavailable: {date}: {exc}')
        time.sleep(.15)
    return {'dates':schedule,'failed_dates':failed}

def player_schedule(team, schedule):
    team = normalize_team(team)
    return [{'date':date,'opponent':f"vs {g['away']}" if team==g['home'] else f"@{g['home']}",'start':g['start']} for date, entries in schedule['dates'].items() for g in entries if team in (g['home'],g['away'])]

def collect_player_intelligence():
    as_of = datetime.now(EASTERN).date()
    year = as_of.year if as_of.month >= 7 else as_of.year-1
    season = f'{year}{year+1}'
    analysis = load_json('player_analysis.json')
    skaters, goalies = analysis['skaters'], analysis['goalies']
    mine = [p for p in skaters+goalies if p.get('my_player')]
    available_skaters = sorted([p for p in skaters if p.get('available') and p.get('healthy') and p.get('games',0)>=10],key=lambda p:p['score'],reverse=True)[:40]
    available_goalies = sorted([p for p in goalies if p.get('available') and p.get('healthy') and p.get('games',0)>=5],key=lambda p:p['wins'],reverse=True)[:25]
    injured = sorted([p for p in skaters+goalies if p.get('available') and 'IR' in p.get('positions',[]) and p.get('games',0)>=5],key=lambda p:p.get('score') or 0,reverse=True)[:10]
    targets = {p['player_key']:p for p in mine+available_skaters+available_goalies+injured}
    schedule = fetch_upcoming_schedule(as_of)
    results, failures = {}, []
    for i,(key,p) in enumerate(targets.items(),1):
        print(f'[{i}/{len(targets)}] {p["name"]}',flush=True)
        try:
            nhl_id = find_nhl_player(p)
            if nhl_id is None: raise ValueError('Unable to match NHL player')
            games = fetch_game_log(nhl_id,season)
            is_goalie = 'G' in p['positions']
            upcoming = player_schedule(p.get('nhl_team'),schedule)
            results[key] = {'name':p['name'],'nhl_player_id':nhl_id,'team':p.get('nhl_team'),'positions':p['positions'],'my_player':p.get('my_player',False),'available':p.get('available',False),'status':p.get('status'),'recent_form':recent_form(games,is_goalie,as_of),'season_blocks_per_game':p.get('rates',{}).get('32'),'upcoming_games':upcoming,'games_next_7_days':sum(g['date']<=(as_of+timedelta(days=6)).isoformat() for g in upcoming),'games_next_14_days':sum(g['date'] <= (as_of+timedelta(days=13)).isoformat() for g in upcoming),'schedule_complete':not schedule['failed_dates']}
        except Exception as exc:
            failures.append({'player':p['name'],'player_key':key,'error':str(exc)})
            print('  WARNING:',exc)
        time.sleep(.2)
    payload = {'generated_at':datetime.now(EASTERN).isoformat(),'season':season,'players_requested':len(targets),'players_analyzed':len(results),'players':results,'schedule':schedule,'failures':failures}
    save_json('player_intelligence.json',payload)
    print('\nCOLLECTION SUMMARY')
    print('Requested:',len(targets),'Analyzed:',len(results),'Failed:',len(failures))
    print('Missing schedule dates:',schedule['failed_dates'])
    for p in results.values():
        if p['my_player']:
            print(p['name'],json.dumps(p['recent_form']['14']), 'Upcoming:',p['games_next_7_days'])
    print('Saved: data/player_intelligence.json\nNo Yahoo transactions performed.')
    return payload

if __name__ == '__main__':
    collect_player_intelligence()
