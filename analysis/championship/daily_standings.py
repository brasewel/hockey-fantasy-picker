"""Independent daily league scoreboard; never changes weekly model inputs."""
from datetime import datetime
from zoneinfo import ZoneInfo
from analysis.championship.league_analyzer import get_league_data, calculate_roto_points, category_opportunities
from config import TEAM_KEY, LEAGUE_KEY

EASTERN = ZoneInfo("America/Toronto")
FILENAME = "daily_league_analysis.json"


def build_snapshot(raw, now):
    teams = calculate_roto_points(get_league_data(raw))
    if len({t["team_key"] for t in teams}) != 10:
        raise ValueError("Duplicate league teams")
    mine = next(t for t in teams if t["team_key"] == TEAM_KEY)
    if any(t["stats"].get(k) is None for t in teams for k in ("29", "30")):
        raise ValueError("Missing games totals")
    return {"date": now.date().isoformat(), "generated_at": now.isoformat(),
            "standings": teams, "my_team": mine,
            "category_opportunities": category_opportunities(teams, mine)}


def collect_once():
    from infrastructure.refresh import read, write
    now = datetime.now(EASTERN)
    try:
        existing = read(FILENAME)
        if existing["date"] == now.date().isoformat():
            return existing
    except (OSError, ValueError, KeyError, TypeError):
        pass
    from collectors.yahoo.fetch_league import client
    snapshot = build_snapshot(client.get(f"league/{LEAGUE_KEY}/teams/stats"), now)
    write(FILENAME, snapshot)
    return snapshot


def summary(snapshot):
    mine = snapshot["my_team"]
    points = mine["total_roto_points"]
    return {"date": snapshot["date"], "generated_at": snapshot["generated_at"],
            "rank": 1 + sum(t["total_roto_points"] > points for t in snapshot["standings"]),
            "points": points, "category_opportunities": snapshot["category_opportunities"]}


def analytical_league(read, usage):
    """Use the scoreboard for the tracker date; preserve weekly collection.

    Forecast reconciliation still checks actual games totals. A missing or
    differently dated scoreboard leaves the weekly snapshot as fallback.
    """
    try:
        daily = read(FILENAME)
    except FileNotFoundError:
        daily = None
    if daily is not None:
        if daily['date'] == usage['snapshot_date']:
            return daily
        if daily['date'] > usage['snapshot_date']:
            raise ValueError('Maximum Games tracker predates daily standings; update tracker.')
    return read('league_analysis.json')


def scoreboard_fingerprint(data_dir):
    import hashlib
    path = data_dir / FILENAME
    return {FILENAME: hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None}
