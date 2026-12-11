# Fantasy Hockey GM

A personal, local-first decision-support application for Yahoo Fantasy Hockey rotisserie leagues. It combines Yahoo league and player statistics, NHL schedules and recent performance, starting-goalie intelligence and category-aware simulations to help you manage your team throughout the season.

**Read-only by design:** the application recommends actions; you make all lineup changes, trades, waiver claims, adds, drops and IR moves yourself in Yahoo. No ChatGPT subscription or AI API is required to run the analytical engines. ChatGPT review and Pushbullet phone notifications are optional.

## Contents

- [What it does](#what-it-does)
- [Compatibility and league configuration](#compatibility-and-league-configuration)
- [Install and authenticate](#install-and-authenticate)
- [First-time data setup](#first-time-data-setup)
- [Daily and weekly use](#daily-and-weekly-use)
- [Dashboard guide](#dashboard-guide)
- [Automatic refreshes on macOS](#automatic-refreshes-on-macos)
- [Pushbullet phone notifications](#pushbullet-phone-notifications)
- [How the analysis works](#how-the-analysis-works)
- [Data freshness and API protection](#data-freshness-and-api-protection)
- [Troubleshooting](#troubleshooting)
- [Development and project structure](#development-and-project-structure)
- [Security and limitations](#security-and-limitations)

## What it does

| Feature | Purpose |
| --- | --- |
| Daily league scoreboard | Current roto points, rank and category gaps, collected separately from the season forecast |
| Skater lineup optimizer | Match scheduled games to eligible slots, preserve locked players and suggest start/bench swaps |
| Goalie intelligence | Distinguish confirmed and expected starters, estimate matchup performance and compare eligible goalie combinations |
| Player intelligence | Season rates, recent form, historical valuation and upcoming schedule |
| Roster simulation | Compare usable games and potential production over seven- and 14-day windows |
| Trade intelligence | Evaluate league-wide opportunities, partner benefit, historical valuations and adverse scenarios |
| Sustainable waivers | Screen replacements without sacrificing valuable long-term players for short-term schedule gains |
| IR intelligence | Identify injured-player research candidates, check capacity and plan eventual activation |
| Championship forecasting | Compare season pace, games utilization and goalie workload scenarios |
| GM Action Center | Consolidated recommendations, evidence health and downloadable Markdown review |
| Automation | Morning refresh and schedule-aware pre-game checks using macOS launchd |
| Pushbullet | Optional personal phone notifications after headless refreshes; repeated content suppressed |

## Compatibility and league configuration

This is a personal project, not a hosted multi-user service. The reference installation is macOS, Python 3.15, Yahoo NHL rotisserie, 2026–27. Other Python versions and operating systems have not been verified. The analytical code is not fully league-agnostic yet. Changing `.env` alone is **not sufficient** for every league.

Before collecting data, compare your Yahoo league settings with these assumptions:

| Setting | Reference league | Where to review |
| --- | --- | --- |
| League/team identity | Your own Yahoo keys | `.env`, `config.py`; legacy `scripts/decision_engine.py` contains a fixed team key |
| Number of teams | 10 | `collectors/yahoo/fetch_league.py`, `analysis/championship/league_analyzer.py`, `infrastructure/collection_validator.py`, `analysis/championship/daily_standings.py`; other scoring and display assumptions |
| Starting skaters | 2 C, 2 LW, 2 RW, 4 D | `analysis/skaters/lineup_optimizer.py`, `analysis/skaters/roster_simulator.py`, `analysis/trades/trade_intelligence.py`, `app.py` |
| Goalies | 2 starting slots | `analysis/goalies/goalie_optimizer.py`, goalie workload and championship modules |
| Bench / IR | 4 bench, 2 IR in reference league | Yahoo settings; `analysis/skaters/roster_opportunities.py` reads capacity; review related tests |
| Season games caps | C/LW/RW/G: 168 each; D: 336 | `analysis/championship/games_limits.py`, dashboard tracker and related simulations |
| Season | 2026–27, forecast end April 10, 2027 | `collectors/yahoo/fetch_season_stats.py`, `analysis/championship/games_limits.py`, season-dependent collectors |
| Scoring | G, A, +/-, PPP, SOG, BLK, W, GAA, SV%, SHO | `analysis/championship/league_analyzer.py`, category strategy, player and transaction models |
| Protected core | Original manager's explicit player IDs | `analysis/trades/transaction_guard.py` (`protected_players`); replace with your own core before using drop advice |
| Time zone | America/Toronto (Eastern) | Date handling throughout the project; launchd calendar uses Mac local time |
| Display name | Original team name in some headings | `app.py` and legacy dashboard/collector headings; `FANTASY_TEAM_NAME` in `.env` |

For a different scoring format, roster layout, season or league size, update all affected assumptions and tests together. Head-to-head, points leagues, utility slots and other custom formats are not certified. Search for fixed team/player keys, team counts, dates and capacities rather than assuming the table is exhaustive. Use a separate checkout and private data directory for each league; do not mix caches across teams or seasons.

## Install and authenticate

### 1. Install dependencies

You need Git, Python, internet access, a Yahoo Fantasy account and approved Yahoo Fantasy Sports API read access. OpenSSL is needed for the local HTTPS OAuth callback.

```bash
git clone https://github.com/brasewel/hockey-fantasy-picker.git
cd hockey-fantasy-picker
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Use the checked-in dependency manifest. If a pinned package is unavailable for your Python/platform, resolve that compatibility issue before proceeding; do not blindly replace the MCP or OAuth dependencies. A clean installation on another machine has not yet been validated end to end.

### 2. Register a Yahoo application

Request Fantasy Sports API read access through [Yahoo's developer access page](https://sports.yahoo.com/developer/access/). Register a redirect URI matching the local callback exactly (the reference setup uses `https://localhost:8080/callback`). Obtain your own client ID and client secret. Do not use another manager's credentials or request write access for this application.

```bash
cp .env.example .env
chmod 600 .env
nano .env
```

Set the following values (placeholders are not valid credentials):

```dotenv
YAHOO_CLIENT_ID=your_client_id_here
YAHOO_CLIENT_SECRET=your_client_secret_here
YAHOO_REDIRECT_URI=https://localhost:8080/callback
YAHOO_LEAGUE_KEY=your_league_key_here
YAHOO_TEAM_KEY=your_team_key_here
FANTASY_TEAM_NAME="Your fantasy team"
# Optional; leave unset until you configure notifications:
# PUSHBULLET_ACCESS_TOKEN=your_token_here
# PUSHBULLET_DEVICE_IDEN=your_device_id_here
```

You can fill in the league and team keys after discovery below. `config.py` loads `.env` from the project directory.

### 3. Prepare the local HTTPS callback and authorize

`collectors/yahoo/auth.py` expects `certs/cert.pem` and `certs/key.pem`. If you do not already have suitable local certificates, create a localhost-only self-signed pair:

```bash
mkdir -p certs
chmod 700 certs
openssl req -x509 -newkey rsa:2048 -nodes -days 365 \
  -keyout certs/key.pem -out certs/cert.pem \
  -subj '/CN=localhost' -addext 'subjectAltName=DNS:localhost,IP:127.0.0.1'
chmod 600 certs/key.pem certs/cert.pem
python config.py
FANTASY_GM_API_PROTECTION=1 python -m collectors.yahoo.auth
```

Complete Yahoo consent in the browser. The callback is local HTTPS on port 8080 (or the registered port). A self-signed certificate may require local trust configuration; verify it belongs to your own localhost server and follow your device's security policy. Do not disable TLS verification globally. Once the success page appears, stop the authorization server with Ctrl+C. Tokens are stored locally in `tokens.json`; the client refreshes expiring access tokens as needed.

### 4. Discover your league and team keys

```bash
FANTASY_GM_API_PROTECTION=1 python -m collectors.yahoo.yahoo_client
```

This lists your NHL leagues and saves `data/my_leagues.json`. Choose the correct season and league. Yahoo keys look like `<game_id>.l.<league_id>` and `<game_id>.l.<league_id>.t.<team_id>`; use the actual keys from your account, not these placeholders. The numeric game ID changes by season.

If the team key is not apparent in the saved response, enter the league key in `.env` and list teams using the existing read-only client:

```bash
FANTASY_GM_API_PROTECTION=1 python - <<'PY'
from config import LEAGUE_KEY
from collectors.yahoo.yahoo_client import YahooFantasyClient
from collectors.yahoo.yahoo_parser import parse_teams
for team in parse_teams(YahooFantasyClient().get_teams(LEAGUE_KEY)):
    print(team['team_key'], team['name'])
PY
```

Set `YAHOO_TEAM_KEY` to your own team, not a competitor. Review the compatibility table before proceeding.

## First-time data setup

A fresh checkout has no private league data. The dashboard needs initial analysis files before its tabs (including the games tracker) can render. Seed the tracker first using actual Yahoo **My Team → Maximum Games** values. The following interactive bootstrap writes only a local JSON file and uses today's Eastern date. Enter the date of the actual Yahoo snapshot, not an invented date.

```bash
mkdir -p data
chmod 700 data
python - <<'PY'
import json
from datetime import datetime, date
from pathlib import Path
from zoneinfo import ZoneInfo
from analysis.championship.games_limits import SEASON_LIMITS
p = Path('data/games_usage.json')
if p.exists():
    raise SystemExit('Tracker already exists; update it in the dashboard instead.')
today = datetime.now(ZoneInfo('America/Toronto')).date()
snapshot = date.fromisoformat(input(f'Yahoo snapshot date [{today}]: ') or str(today))
if not 0 <= (today - snapshot).days <= 1:
    raise SystemExit('Use a current Yahoo snapshot.')
positions = {}
for pos, cap in SEASON_LIMITS.items():
    played = int(input(f'{pos} played (cap {cap}): '))
    projected = int(input(f'{pos} projected: '))
    if played < 0 or projected < played:
        raise SystemExit('Invalid totals; check Yahoo.')
    positions[pos] = {'played': played, 'projected': projected}
p.write_text(json.dumps({'date': str(snapshot), 'positions': positions}, indent=2))
p.chmod(0o600)
PY
```

Start the protected full collection from the project directory:

```bash
FANTASY_GM_API_PROTECTION=1 python - <<'PY'
from datetime import datetime
from zoneinfo import ZoneInfo
from infrastructure.refresh import refresh_mode
refresh_mode('full', datetime.now(ZoneInfo('America/Toronto')).date().isoformat())
PY
```

This collects league settings, rosters, available players, season stats, recent form and schedules, builds the enhanced analyses and generates today's lineup snapshot. It may take several minutes and consume a substantial portion of your daily API budget. If it fails, stop and inspect the error. The full forecast requires the tracker totals to match Yahoo's collected skater/goalie games totals. Do not guess values to satisfy validation.

### Historical valuation (optional initial enrichment)

The full pipeline does not automatically collect all historical player records. Trade, sustainable waiver and IR analyses may be unavailable until a historical cache exists. After a successful initial collection and ownership validation, build the trade shortlist and collect a small batch of historical targets:

```bash
python -m infrastructure.collection_validator
python -m analysis.trades.trade_intelligence
FANTASY_GM_API_PROTECTION=1 python -m collectors.nhl.historical_intelligence --collect --max-players 5
```

Then use **Analyze Cached Data** in the dashboard to rebuild dependent analyses. Historical coverage is incremental, not a complete league-wide history. Check API budgets before additional batches. Once watchlist/IR analysis exists, optional targeted commands are `python -m collectors.nhl.historical_intelligence --collect-waivers --max-players 5` and `python -m collectors.nhl.historical_intelligence --collect-ir --max-players 5`, both with protection enabled. Missing history must remain an uncertainty, not be treated as zero production.

### Open the dashboard

```bash
FANTASY_GM_API_PROTECTION=1 python -m streamlit run app.py \
  --server.address 127.0.0.1 --server.port 8501
```

Open [http://127.0.0.1:8501](http://127.0.0.1:8501). Use `app.py`, not the legacy `dashboard/app_games_tracker.py`. Stop Streamlit with Ctrl+C. Background scheduled jobs do not require Streamlit to be running.

## Daily and weekly use

### Daily (normally 2–5 minutes of manager time)

1. Allow the scheduled morning refresh to run, or use **Quick Refresh & Analyze** once if automation is not installed.
2. Open/reload the dashboard, select today's recommendation date, and check **GM Action Center → Today's Actions** and **Data Health**.
3. Apply appropriate start/bench swaps in Yahoo before the earliest affected game locks. Verify eligibility, injuries and remaining games first.
4. Recheck goalies before games; a scheduled NHL game is not proof that your goalie starts. If automation is enabled, wait for an eligible refresh or use a manual refresh if necessary.
5. Optionally download **GM Action Center → Review with ChatGPT → Download consolidated review** and share the Markdown report with an assistant for a second opinion. You can also manage routine actions directly from Pushbullet and Yahoo on your phone.

### Weekly (e.g. Monday)

- Obtain current Maximum Games values from Yahoo and save them under **Daily Lineup → Maximum Games Tracker**.
- Check API budget and run **Full Data Refresh** once. This is the expensive collection, not a daily task.
- Verify the new analytical snapshot, category gaps, trade/waiver/IR candidates, workload and championship forecasts. Update historical coverage selectively if needed.
- If Yahoo standings and positional games totals disagree, resolve the discrepancy using actual Yahoo data before rebuilding. Weekly full-refresh synchronization is still an operational acceptance item; do not assume it always succeeds unattended.

### Refresh buttons

| Button | What it does | When to use |
| --- | --- | --- |
| Quick Refresh & Analyze | Live daily roster, schedule, goalie feed; daily scoreboard collected once per Eastern day; reuse/rebuild analytical caches when eligible | Morning fallback, after lineup changes, or before games if needed |
| Full Data Refresh | Comprehensive league/player collection plus enhanced analysis and daily snapshot | Weekly or after meaningful ownership changes, within budget |
| Analyze Cached Data | Rebuild or reuse analyses from saved inputs; does not make the daily snapshot newer | After tracker or local analytical input updates |

Do not click all three every day. A browser rerun/reload reads saved data; it is not a network refresh. Dashboard Quick Refresh is not the same as the headless runner for notification delivery. After a roster acquisition or trade, refresh ownership before trusting recommendations; a quick roster read alone does not refresh the entire waiver database.

## Dashboard guide

| Main tab | Purpose |
| --- | --- |
| GM Action Center | Prioritized actions, roster/trade strategy, championship outlook, data health and consolidated export |
| Overview | League/category overview; distinguish daily and cached figures |
| My Roster | Player production and roster evaluation |
| Waiver Scanner | Available-player screening |
| Transactions | Hypothetical replacement comparisons |
| Goalies | Goalie statistics and alternatives |
| Weekly Report | On-demand strategy review, not a scheduled weekly notification |
| Daily Lineup | Date-specific assignments, goalie evidence and Maximum Games Tracker |
| Trade Intelligence | Trade candidates and modeled effects |
| Sustainable Roster | Long-term waiver and roster protection analysis |
| IR Intelligence | Injured-player opportunities and activation planning |

The date selector supports today through seven days ahead for planning. Future-date recommendations are provisional; headless live Quick Refresh is restricted to today. Check the selected date before applying anything in Yahoo.

## Automatic refreshes on macOS

The Python runners are included; launchd job definitions are local configuration, not installed automatically by cloning the repository. Start with manual operation and enable automation after the first data setup succeeds. Keep the Mac powered on, logged in, connected and awake when timely updates matter. A sleeping Mac may miss or defer jobs; a powered-off Mac cannot run them. Screen locking is fine. Calendar schedules use the Mac's local timezone; set it to Eastern if you want 8 AM ET.

### Headless commands

```bash
# Generate a report from saved evidence (no live collection)
python gm_runner.py --mode report

# Protected live refresh and report for today; may send Pushbullet
python gm_runner.py --mode quick

# Offline pre-game inspection; no live refresh
python gm_pregame.py

# Execute a protected refresh only if policy says it is due
python gm_pregame.py --execute
```

Reports are written under `runtime/reports/YYYY-MM-DD/`, with a `latest.json` pointer to the newest text and JSON report. Do not use `gm_runner.py --mode full` (unsupported). Do not run `python -m infrastructure.refresh --help`: the legacy entry point does not implement help and can start a full collection.

### Install the two local jobs

Run from the repository root with the virtual environment created. The following one-time setup generates plists using your actual project path. It refuses to overwrite existing job files; existing installations should inspect and retain their working definitions instead.

```bash
python - <<'PY'
import plistlib
from pathlib import Path
root = Path.cwd().resolve()
python = root / '.venv/bin/python'
assert python.exists(), 'Create the virtual environment first'
assert (root / 'gm_runner.py').exists(), 'Run from the repository root'
logs = root / 'runtime/logs'
logs.mkdir(parents=True, exist_ok=True)
agents = Path.home() / 'Library/LaunchAgents'
agents.mkdir(parents=True, exist_ok=True)
base = 'com.fantasyhockey.gm.'
jobs = {
    'morning': (['gm_runner.py', '--mode', 'quick'],
                {'StartCalendarInterval': {'Hour': 8, 'Minute': 0}}),
    'pregame': (['gm_pregame.py'], {'StartInterval': 900}),
}
if any((agents / (base + name + '.plist')).exists() for name in jobs):
    raise SystemExit('Existing job found; inspect it instead of overwriting.')
for name, (args, schedule) in jobs.items():
    label = base + name
    job = dict(Label=label,
        ProgramArguments=[str(python), '-u', str(root / args[0]), *args[1:]],
        WorkingDirectory=str(root), RunAtLoad=False, KeepAlive=False,
        ExitTimeOut=120, StandardInPath='/dev/null',
        StandardOutPath=str(logs / (name + '.stdout.log')),
        StandardErrorPath=str(logs / (name + '.stderr.log')),
        EnvironmentVariables={'FANTASY_GM_API_PROTECTION': '1',
            'FANTASY_GM_SUBPROCESS_TIMEOUT': '300', 'PYTHONUNBUFFERED': '1'},
        **schedule)
    path = agents / (label + '.plist')
    with path.open('wb') as f:
        plistlib.dump(job, f)
    path.chmod(0o600)
    print(path)
PY

for job in morning pregame; do
  plist="$HOME/Library/LaunchAgents/com.fantasyhockey.gm.$job.plist"
  plutil -lint "$plist" && launchctl bootstrap "gui/$(id -u)" "$plist"
done
```

The morning job runs at 8 AM local time. The pre-game job initially runs in dry-run mode every 15 minutes. Confirm that today's goalie records have `nhl_game_id` and timezone-aware `game_start_utc`, and that `python gm_pregame.py` produces a sensible inspection. Then enable live execution once:

```bash
plist="$HOME/Library/LaunchAgents/com.fantasyhockey.gm.pregame.plist"
cp "$plist" "$plist.backup"
/usr/libexec/PlistBuddy -c 'Add :ProgramArguments:3 string --execute' "$plist"
plutil -lint "$plist"
launchctl bootout "gui/$(id -u)/com.fantasyhockey.gm.pregame"
launchctl bootstrap "gui/$(id -u)" "$plist"
```

If a command fails, stop and inspect; restore the backup if necessary before reloading. Do not add `--execute` twice. The pre-game policy uses actual game times, initial/final windows of 90/30 minutes, confirmation freshness and a maximum of four reserved attempts per day. It skips ineligible games and avoids duplicate attempts. A 15-minute inspection is not a 15-minute API polling loop. A 7 PM game generally becomes eligible within the 90-minute window, not at 3 PM. No guarantee of a confirmation before lock.

### Check or stop automation

```bash
for job in morning pregame; do
  launchctl print "gui/$(id -u)/com.fantasyhockey.gm.$job" \
    | grep -E 'state =|runs =|last exit code|interval'
done
tail -n 40 runtime/logs/morning.stdout.log
tail -n 40 runtime/logs/pregame.stdout.log
```

`state = not running` is normal between invocations. Inspect stderr logs for failures. To disable a job, use `launchctl bootout "gui/$(id -u)/com.fantasyhockey.gm.pregame"` (or `morning`); move its plist out of `~/Library/LaunchAgents` if you want it to stay disabled at future logins. Re-enable with `launchctl bootstrap` using the plist path. Do not force repeated runs to test a cooldown.

## Pushbullet phone notifications

Optional. Use your own personal Pushbullet account and phone app. No access to the ChatGPT workspace on your phone is needed. Only locally generated fantasy hockey recommendations are sent, not ChatGPT conversations.

1. Obtain an access token from [Pushbullet Account Settings](https://www.pushbullet.com/#settings/account).
2. Add `PUSHBULLET_ACCESS_TOKEN=...` to your local `.env`. Keep the token private. Optionally set `PUSHBULLET_DEVICE_IDEN` to the identifier of a specific device on your account; otherwise delivery is account-wide.
3. Test once from the project directory:

```bash
python gm_pushbullet.py --test
```

You should receive a test note. This sends a real Pushbullet request but does not call Yahoo or NHL. The headless Quick Refresh runner sends a daily report after report generation; eligible pre-game executions use the same notification path. Identical consecutive message content is suppressed per date, with separate allowance for the morning report. A change in content can trigger a new note; this is not a guarantee of one alert per confirmed starter. Notification errors are best-effort and do not invalidate a saved GM report.

Example (illustrative, not current advice):

```text
Fantasy Hockey GM - Daily report
Rank 1 | 84.0 roto points
Player A: BN -> C (before 07:00 PM ET)
Player B: C -> BN (before 07:00 PM ET)
Goalie A: PREFERRED START
Goalie B: MONITOR
Review only: potential trade candidate
Verify starters, locks and games limits in Yahoo. No automatic transactions.
```

When evidence is unsafe, the notification asks for manual verification rather than presenting definitive lineup instructions. `MONITOR` and `PREFERRED START` do not establish a confirmed starter. Open Yahoo on your phone to act. Dedicated failure alerts, weekly push summaries, two-way commands and automatic Yahoo writes are not implemented. Remove the token to disable delivery. The reference installation has passed a real phone test; scheduled delivery of a full report remains to be observed.

## How the analysis works

- **Rotisserie:** ten categories; higher is better except GAA. Ties share average rank points. Category gaps measure opportunities and cushions relative to neighboring teams. Counting stats and goalie ratios are treated differently.
- **Skaters:** season production, recent form, sample-aware projections and positional eligibility inform screening and schedule simulations. Daily assignment uses player scores and preserves locked positions; it is not a guarantee of the best single-game outcome.
- **Goalies:** starting probabilities and external confirmations are separate. Category-aware combinations estimate wins, appearances and ratio effects using available projections and games limits. Workload models account for daily slots and mutually exclusive starters on the same NHL team. Missing projections remain unresolved; no assumption that every confirmed starter should be used.
- **Trades and waivers:** compare historical valuation models, category impacts, usable games, partner benefit and adverse scenarios. Protected players and positional coverage help prevent damaging short-term moves. Ownership and injury status must be verified live before transactions.
- **IR:** consider available IR capacity, acquisition eligibility and future active roster space. Direct-to-IR acquisition is not assumed to be allowed. Never drop a valuable player merely to create a stash.
- **Season forecast:** conditional current-pace, improved-goalie and full-utilization scenarios plus stress tests. These are not calibrated probabilities of winning; competitors and production rates can change. Model downside estimates are not guarantees.

### Interpret action labels

| Label | Meaning |
| --- | --- |
| START / BENCH | Proposed assignment, subject to eligibility, locks and current games limits |
| PREFERRED START | Best modeled option among evaluated goalies; check actual starter confirmation |
| MONITOR / CHECK START | Missing or uncertain information; revisit before lock |
| VERIFY NOW / BLOCKED | Evidence requires verification or is unavailable; do not act blindly |
| TRADE REVIEW / ROSTER REVIEW / RESEARCH | Investigate a candidate, not authorization to transact |
| HOLD / KEEP / NO GAME | No change indicated by the available evidence; HOLD is not proof no better option exists |

## Data freshness and API protection

Daily scoreboard (`data/daily_league_analysis.json`) is separate from the synchronized analytical baseline (`data/league_analysis.json`). Quick Refresh normally reuses a scoreboard already collected that Eastern day. A fresh rank can coexist with an older forecast; check both dates. The report exposes `daily_standings_fresh`, `forecast_basis`, snapshot quality and source health. Some legacy dashboard views still use cached analytical data.

The Maximum Games tracker is manual. Enter actual played and projected totals for each position, with the actual snapshot date. The current loader considers snapshots older than one calendar day stale; the dashboard may warn even when the snapshot is from yesterday. Forecast validation also compares skater and goalie totals with standings. Update when necessary, especially after games or before a full rebuild. Stale evidence can restrict championship and goalie decisions even when daily lineup collection succeeds.

Default protected daily request budgets (application safeguards, not provider-published quotas):

| Provider | Logical reservations/day |
| --- | ---: |
| Yahoo Fantasy | 150 |
| Yahoo OAuth | 10 |
| NHL | 250 |
| Goalie MCP | 12 |

Pushbullet is a separate outbound service. Protected refreshes use locking, cooldowns (Quick: 5 minutes; Full: 60 minutes), backups and validation. Rate limiting can trigger provider cooldown/emergency protection. Never bypass protection to force a successful collection. Standalone collectors should be run with `FANTASY_GM_API_PROTECTION=1`; the dashboard and headless Quick Refresh enable it themselves. Full collections can approach the Yahoo budget, especially on a cold cache. Historical collection adds requests. Monitor actual consumption rather than assuming a fixed call count.

## Troubleshooting

| Symptom | What to do |
| --- | --- |
| Dashboard shows old rank | Check today's date and daily scoreboard timestamp; rerun the page; Quick Refresh once if no current scoreboard exists |
| Forecast shows older rank | Expected if the forecast baseline is older; do not mistake it for live standings |
| Games tracker stale or mismatched | Update from Yahoo, verify positional totals and synchronize the analytical baseline; do not edit counts to force a match |
| Goalie feed partial or missing projections | Verify starters independently; do not invent matchup data or assume no game |
| No morning report | Check Mac power/login/network, launchd job and stderr; inspect recovery and budget status |
| No pre-game alert | Check policy window, eligibility, attempt limit, snapshot and confirmation freshness; unchanged content may be suppressed |
| No Pushbullet note | Test token/device, inspect runner logs, check that the headless job ran; dashboard refresh alone does not send a note |
| OAuth error | Check read access, credentials, exact redirect, localhost certificate and token validity |
| Missing trade/waiver/IR evidence | Check collection validation and historical cache coverage; collect bounded historical targets if needed |
| API cooldown or recovery block | Stop retrying; inspect status and resolve the underlying issue before running again |
| New league fails validation | Review hard-coded league size, slots, season, scoring and protected-player assumptions |

Read-only diagnostics (no external collection intended):

```bash
python -m infrastructure.api_monitor
python -m infrastructure.api_budget
python -m infrastructure.api_emergency_guard
python -m infrastructure.refresh_recovery_guard
python -m automation.goalie_refresh_history
python -m analysis.championship.games_limits
python gm_pregame.py
```

Do not delete recovery markers, budget databases or caches merely to clear warnings. Preserve the existing data and investigate failed refreshes. Avoid publishing raw logs or reports containing personal league information.

## Development and project structure

```mermaid
flowchart TD
  Y[Yahoo read API] --> C[Protected refresh]
  N[NHL schedules and game logs] --> C
  G[Goalie MCP feed] --> C
  C --> D[Daily roster and scoreboard]
  C --> W[Synchronized analytical baseline]
  W --> A[Trade waiver IR and season models]
  D --> R[GM report]
  A --> R
  R --> S[Streamlit dashboard]
  R --> P[Optional Pushbullet via headless runner]
  S --> H[Human manager]
  P --> H
  H --> M[Manual Yahoo changes]
```

| Modules | Responsibility |
| --- | --- |
| `config.py`, `collectors/yahoo/auth.py`, `collectors/yahoo/yahoo_client.py`, `collectors/yahoo/yahoo_parser.py` | Configuration, OAuth, read-only API and normalization |
| `collectors/yahoo/fetch_league.py`, `collectors/yahoo/complete_collection.py`, `collectors/yahoo/fetch_season_stats.py`, `infrastructure/collection_validator.py` | League/player collection and ownership validation |
| `analysis/championship/league_analyzer.py`, `analysis/championship/daily_standings.py`, `analysis/championship/category_strategy.py` | Roto scoring, daily scoreboard and category priorities |
| `analysis/skaters/player_analyzer.py`, `collectors/nhl/player_intelligence.py`, `collectors/nhl/historical_intelligence.py`, `analysis/skaters/projection_engine.py` | Player rates, form, history and projections |
| `analysis/skaters/lineup_optimizer.py`, `analysis/skaters/roster_simulator.py`, `analysis/championship/games_limits.py`, `analysis/trades/transaction_guard.py` | Lineup assignment, games usage and roster simulation/protection |
| `collectors/nhl/goalie_intelligence.py`, `analysis/goalies/goalie_optimizer.py`, `analysis/goalies/goalie_workload.py`, `analysis/goalies/goalie_championship.py`, `analysis/goalies/goalie_recovery.py` | Starter feed, daily combinations, workload, acquisition and recovery scenarios |
| `analysis/trades/trade_intelligence.py`, `analysis/trades/trade_impact.py`, `analysis/trades/sustainable_trade_impact.py`, `analysis/trades/sustainable_valuation.py`, `analysis/waivers/sustainable_waivers.py`, `analysis/injuries/ir_intelligence.py` | Transaction and IR analysis |
| `analysis/championship/season_forecast.py`, `analysis/goalies/goalie_stress.py` | Conditional championship and sensitivity scenarios |
| `infrastructure/refresh.py`, `infrastructure/refresh_safety.py`, `*_refresh.py`, `api_*.py` | Protected orchestration, cache validation, API monitoring and budgets |
| `reporting/gm_action_center.py`, `reporting/gm_action_loader.py`, `reporting/gm_action_safety.py`, `dashboard/gm_action_dashboard.py` | Consolidated actions, validation and report export |
| `gm_runner.py`, `gm_pregame*.py`, `automation/goalie_refresh_policy.py`, `automation/goalie_refresh_history.py`, `gm_pushbullet.py` | Headless reports, schedule-aware refresh and optional notifications |
| `app.py` | Canonical Streamlit entry point |
| `run_offline_tests.py`, `tests/test_*.py` | Offline regression suite |

Run tests after code changes:

```bash
FANTASY_GM_API_PROTECTION=0 python run_offline_tests.py
git diff --check
```

The protection override above is for the offline test harness only, not live collection. The reference installation reported **667 passing tests, zero failures/errors and zero blocked network attempts** after the Pushbullet integration (December 3, 2026). This is historical verification, not a promise that a new environment or changed league configuration will pass. Live provider accuracy and model predictive quality require separate review.

## Security and limitations

- Keep `.env`, `tokens.json`, `certs/`, `data/`, `runtime/`, logs and `.venv/` private and out of Git. The repository ignores these paths, but ignored files that were already tracked remain tracked. Rotate exposed credentials and address Git history if necessary.
- Bind Streamlit to localhost; do not expose the dashboard publicly. Use only permitted devices and external services, particularly on employer-managed equipment. Never transfer enterprise chat data into personal notification channels.
- Yahoo/NHL/MCP evidence can be incomplete or delayed. Manual approval and actual Yahoo game locks always take precedence. The project does not guarantee a championship.
- The application is optimized for a single personal league. Portability, fresh installation, season rollover and custom league formats require verification.
- Operational status as of December 3, 2026: morning refresh, manual Quick Refresh, daily standings separation, report export and Pushbullet test delivery verified on the reference installation. Live scheduled pre-game refresh, automatic recommendation delivery, stale-tracker fallback under live stale conditions and protected weekly synchronization still need end-to-end confirmation.

Keep development focused on better hockey decisions and easier daily operation. No enterprise deployment stack, separate database service, dedicated mobile app or automated Yahoo transaction execution is required.

## Source layout

The root keeps `app.py`, `config.py`, `run_offline_tests.py` and compatibility launchers for the existing scheduled jobs and Pushbullet test. Implementation modules live in `analysis/`, `collectors/`, `dashboard/`, `automation/`, `notifications/`, `reporting/`, `infrastructure/`, `scripts/` and `tests/`. Run module commands from the repository root using `python -m package.module`. Data, runtime files, credentials and certificates stay at their original root-relative paths.

### Roster transactions between weekly refreshes

After an add, drop or trade, run **Quick Refresh & Analyze**. It compares the
selected daily roster with cached ownership and, on a mismatch, collects the
league's ten rosters under the existing protected refresh lock. It filters the
cached waiver pool, rebuilds player and transaction analysis, and validates
ownership before publishing. Missing season statistics may require additional
protected requests. No full waiver pagination is triggered by this path.
Newly dropped players are not assumed available; the next full collection
rediscovers them. Other teams' changes alone do not trigger this synchronization.
Cached analysis does not collect ownership. The weekly refresh remains necessary
for current waiver availability and comprehensive player intelligence.

### Automatic Maximum Games (reconciled historical appearances)

Quick Refresh (including the existing morning job) attempts to advance a
confirmed morning tracker baseline using Yahoo's historical roster/statistics
endpoint, at most seven days per attempt. Only save when inferred skater and
goalie totals match the current daily scoreboard. Bench and IR are excluded.
No browser login is needed. Automatic projections are local remaining-pace
estimates, not Yahoo projections. Ambiguous stats, cap crossings, corrections
or mismatches require a verified manual baseline; daily evidence remains usable.
Manual entry must explicitly confirm that totals cover completed games through
the previous day before automatic catch-up. For the verified Dec 10 baseline
only, run `python -m analysis.championship.games_usage_sync --confirm-dec10-baseline`
once before the next protected Quick Refresh. Cached mode makes no new tracker
requests. Full refresh does not independently advance the tracker.
