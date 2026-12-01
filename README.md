# Fantasy Hockey GM

A local, read-only fantasy hockey decision-support application for Yahoo rotisserie leagues. It combines league standings, roster and waiver data, NHL schedules, player performance and starting-goalie intelligence to help a human manager make better decisions.

**The application never submits lineup changes, waiver claims, adds or drops.** Review recommendations, optionally discuss the exported report with ChatGPT, and manually apply approved changes in Yahoo Fantasy.

## Current milestone

As of November 30, 2026 (2026–27 season), the Streamlit dashboard, Yahoo refresh pipeline, daily lineup screening, seven-day advance planning, goalie feed, manual games tracker and GM report have been exercised locally. The standalone category-aware decision engine and recent-form collector have also run successfully, but are not yet integrated into the dashboard or refresh pipeline. Recent goalie parsing and future-schedule filtering require fixes before the next release.

## Quick start (existing installation)

```bash
cd ~/Projects/fantasy-hockey-gm
source .venv/bin/activate
python -m streamlit run app.py --server.address 127.0.0.1
```

Open http://127.0.0.1:8501. Use the sidebar **Refresh Yahoo Data** button when league data or roster ownership needs updating. In **GM Recommendations**, select the lineup date, generate recommendations and download the review report. Review it before acting in Yahoo. Stop the server with Ctrl+C.

## Installation and configuration

Requirements: Python, Git, internet access, a Yahoo Fantasy account and approved Yahoo Fantasy Sports API read access. The current installation has been exercised on macOS with Python 3.15. Other versions/platforms have not been verified. The application uses Streamlit, pandas, requests, the MCP Python SDK and the existing Yahoo OAuth dependencies.

```bash
git clone https://github.com/brasewel/hockey-fantasy-picker.git
cd hockey-fantasy-picker
# If the working code is on a non-default branch, check out that existing branch.
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Keep the requirements file synchronized with the working environment, including `mcp`. If the manifest is missing or incomplete, recover the dependency versions from the known-working virtual environment rather than guessing OAuth package versions.

### Yahoo setup

1. Register an application and request read access at https://sports.yahoo.com/developer/access/.
2. Configure the client ID, client secret, redirect URI and league/team settings using the variable names expected by `config.py` and `auth.py`. The existing installation uses `https://localhost:8080/callback`; the registered redirect must match the local OAuth configuration exactly.
3. Keep credentials in a local `.env` file, never in source control. On macOS/Linux, use `chmod 600 .env`.
4. Run the existing authentication flow and complete Yahoo consent in the browser. Keep the resulting token files private. Check the current `auth.py` for the exact authorization entry point.
5. Validate configuration and discover leagues:

```bash
python config.py
python yahoo_client.py
```

Select the correct league and team in the configuration. This project currently contains league-specific assumptions (team key, category IDs, positional capacities, season and timezone); it is not yet a plug-and-play multi-league application. Update these consistently when changing leagues or seasons.

### First data collection

Run the existing refresh pipeline via the dashboard if analysis data already exists. For a fresh installation, the individual stages can also be run in order:

```bash
python fetch_league.py
python complete_collection.py
python fetch_season_stats.py
python league_analyzer.py
python player_analyzer.py
python transaction_simulator.py
python validate_data.py
```

The refresh wrapper coordinates these stages. Prefer the wrapper's normal refresh behavior over manually reusing cached season statistics. Verify collection timestamps, ownership and missing-record counts before relying on the results.

## Daily workflow

1. Refresh Yahoo data after roster transactions or when standings/player statistics are stale.
2. Open GM Recommendations and select today or a future date within the supported seven-day planning window.
3. Generate the report. Review exact start/bench instructions, goalie confirmation, injuries, category gaps and roster candidates.
4. Update the Maximum Games Tracker from Yahoo's My Team page when needed. Enter actual played and projected values, then save.
5. Download the GM review report and share it with ChatGPT if a second opinion is desired.
6. Manually apply only approved changes in Yahoo. Reanalyze the lineup afterward; refresh the full data pipeline after an add/drop.
7. Recheck goalie confirmations and injury news before the relevant games lock. A scheduled game is not proof that a goalie will start.

## Dashboard guide

| Tab | Purpose |
| --- | --- |
| GM Recommendations | Consolidated daily instructions, roster candidates and review export |
| Overview | Standings and category opportunities |
| My Roster | Current roster and player statistics |
| Waiver Scanner | Ranked available players |
| Transactions | Hypothetical add/drop comparisons |
| Goalies | Season goalie statistics and available alternatives |
| Weekly Report | On-demand strategy/report view (not scheduled delivery) |
| Daily Lineup | Date-specific lineup screening, goalie feed, injury flags and games tracker |

## Architecture and source files

```mermaid
flowchart TD
  Y[Yahoo Fantasy read API] --> C[Collection and normalization]
  C --> D[Local JSON data]
  D --> A[League and player analysis]
  A --> T[Transaction simulator]
  N[NHL schedule] --> L[Daily lineup optimizer]
  Y --> L
  G[Starting-goalie MCP feed] --> U[Streamlit GM dashboard]
  L --> U
  T --> U
  A --> U
  U --> R[Exported GM review report]
  R --> E[Standalone category-aware decision engine]
  N2[NHL game logs and schedules] --> P[Standalone player intelligence collector]
  R --> H[Human review]
  H --> M[Manual changes in Yahoo]
```

| File | Responsibility |
| --- | --- |
| `config.py` | Local application configuration |
| `auth.py` | Yahoo OAuth authentication/token handling |
| `yahoo_client.py` | Read-only Yahoo API client and league discovery |
| `yahoo_parser.py` | Normalize nested Yahoo response structures |
| `fetch_league.py` | Collect settings, standings, roster and paginated available players |
| `complete_collection.py` | Complete league-wide roster collection |
| `fetch_season_stats.py` | Collect and normalize player season statistics |
| `league_analyzer.py` | Calculate standings and category gaps |
| `player_analyzer.py` | Screen rostered and available players |
| `transaction_simulator.py` | Compare eligible skater replacements |
| `refresh.py` | Coordinate collection and analysis stages |
| `lineup_optimizer.py` | Date-specific roster and schedule matching; skater assignment |
| `goalie_intelligence.py` | Starting probabilities, external confirmations and matchup projections |
| `decision_engine.py` | Standalone static roto-impact, goalie ratio and IR opportunity analysis |
| `player_intelligence.py` | Standalone recent-form and upcoming-schedule collector |
| `app.py` | Canonical Streamlit application |
| `test_parser.py`, `test_season_stats.py`, `validate_data.py`, `inspect_data.py` | Diagnostics and validation utilities |

Historical dashboard replacement files and `.bak` copies are not separate applications; use `app.py` as the canonical entry point.

## Data and analytical methodology

Yahoo supplies league settings, ownership, standings and season statistics. NHL public endpoints supply schedules and game logs. NHL Fantasy Data (`https://nhlfantasydata.com/mcp`) supplies projected and externally confirmed goalie starters. External data may be delayed, incomplete or unavailable; a provider confirmation is not an independent guarantee.

Local `data/` contains raw and normalized JSON, including `league_settings.json`, `standings.json`, `teams.json`, `my_roster.json`, `team_stats.json`, `available_page_*.json`, `available_player_index.json`, `player_database.json`, `league_analysis.json`, `player_analysis.json`, `transaction_analysis.json`, `games_usage.json` and `player_intelligence.json`. GM review exports contain a readable summary followed by JSON. These are local runtime artifacts, not source files.

### Rotisserie scoring

The current league uses ten scored categories: goals, assists, plus/minus, powerplay points, shots, blocks, wins, GAA, save percentage and shutouts. Higher is better except GAA. Tied teams share the average rank points. Goals against, saves and shots against are supporting totals, not separate scored categories in this league.

League analysis measures gaps to neighboring teams. Games-adjusted efficiency divides counting totals by the corresponding skater or goalie appearances; it does not guarantee future results or account for positional mix. The player model uses historical production rates and a preliminary category-weighted score. The transaction simulator compares equal 20-game scenarios and checks positional coverage. These are screening tools, not forecasts of actual starts or future league points.

### Category-aware scenarios (standalone)

The decision engine recalculates roto points after applying a hypothetical statistical change to the user's team, holding competitor totals constant. It also evaluates a conservative scenario that halves positive statistical changes while retaining negative changes. This is a heuristic sensitivity test, not a calibrated confidence interval. It ranks review candidates by potential gap reduction and keeps the final roster decision pending review.

### Lineup and goalie intelligence

The skater optimizer matches NHL schedules and eligible Yahoo slots, prefers useful active appearances, preserves locked assignments and avoids unnecessary off-day bench moves. Injury flags are conservative and absence of a flag is not proof of health. The goalie feed labels confirmed, expected, unconfirmed or stale data; expected starts currently use a 75% threshold and feed freshness a six-hour threshold. These thresholds are configurable assumptions.

The standalone goalie scenario calculates combined save percentage from saves and shots, and estimates GAA using historical minutes inferred from rounded GAA and a projected 60-minute appearance. It compares win and no-win outcomes. Joint goalie-slot optimization and games-cap enforcement are not yet implemented.

### Games management and recent form

The current league has two C, two LW, two RW, four D, two G, four bench and two IR slots. Historical Yahoo screenshots establish season limits of 168 games each for C/LW/RW/G and 336 for D. The tracker stores manually entered played/projected totals in `data/games_usage.json`; it is advisory, not an automatic cap enforcement system.

The recent-form collector retrieves 7/14/30-day game logs and a 14-day schedule for the roster and a shortlist (40 healthy skaters, 25 healthy goalies and up to 10 injured candidates). The broader waiver pool is screened by the existing season model. Missing recent blocks remain null; the intended fallback is season block rates. Recent goalie logs currently need saves derived from shots minus goals against. The schedule currently includes the collection date even when games are completed; this is a known bug. Recent form is not yet used in final dashboard rankings.

## Running individual analyses

```bash
# Starting-goalie feed (replace date with a supported date)
python goalie_intelligence.py 2026-12-01

# Recent form and schedule collection (may take several minutes)
python player_intelligence.py

# Export a GM report from the dashboard and save it under data/ first
python decision_engine.py data/gm-review-2026-12-01.txt

# Syntax and data checks
python -m py_compile app.py lineup_optimizer.py goalie_intelligence.py decision_engine.py player_intelligence.py
python validate_data.py
```

The standalone tools do not change the Yahoo roster. Their output is not automatically reflected in the dashboard at this milestone.

## Interpreting recommendations

- **HOLD:** No change indicated by the available screening, or hold pending further review as explicitly stated.
- **REVIEW:** Candidate needs additional validation; not an instruction to execute.
- **START / BENCH:** Proposed lineup action for the selected date, subject to eligibility, availability and game limits.
- **MONITOR / CHECK START:** Recheck uncertain or missing goalie/availability information.
- **KEEP / NO GAME:** No useful change identified for that player.

Review report timestamps and underlying evidence. Do not treat a missing feed, incomplete collection or unconfirmed player as a verified negative result. An IR stash requires checking league rules, roster space and recovery outlook.

## Troubleshooting

| Symptom | Action |
| --- | --- |
| OAuth failure | Check credentials, redirect URI, token validity and Yahoo access; never paste secrets into logs or chat |
| Dashboard missing tabs | Verify the complete `app.py` was copied, run `python -m py_compile app.py`, restart Streamlit |
| Missing analysis JSON | Run collection/analysis stages in order and inspect errors |
| Old add/drop candidate | Refresh ownership after roster changes and regenerate the report |
| MCP SDK import/stream errors | Use the known-working SDK version; current code uses `streamable_http_client` and the first two returned streams |
| Goalie projections missing | Retain uncertainty; do not invent projections or treat expected starters as confirmed |
| Recent goalie form incomplete | Known game-log schema mismatch; correction pending |
| Missing recent blocks | NHL sample game logs omit this field; do not substitute zero |
| Player matching failure | Inspect name/team mapping; Ryan Nugent-Hopkins is a known example |

## Security and Git hygiene

Bind Streamlit to localhost. Do not commit `.env`, OAuth tokens, raw league data, reports, virtual environments, caches, logs or backup files. Check `git status`, `git diff --cached` and tracked files before pushing. Ignoring a file does not untrack it or erase history. If credentials were committed, revoke/rotate them and address repository history. Do not expose the dashboard publicly without appropriate authentication and security review.

## Roadmap

1. Fix recent goalie parsing, player matching and future schedule filtering.
2. Blend season and recent form with sample-size-aware weighting and explicit missing-data handling.
3. Simulate actual fantasy lineup opportunities for baseline and candidate rosters, enforcing positional caps and eligibility.
4. Optimize goalie combinations using starting probabilities, workload, projected ratios and category needs.
5. Produce category-aware final add/drop decisions, including IR opportunities and uncertainty; retain HOLD when improvement is not clear.
6. Integrate the decision engine and recent-form collector into the existing dashboard and refresh pipeline.
7. Add safe refresh validation and prevent incomplete data from replacing a good snapshot.
8. Add local scheduled reports (proposed: 8 AM and 5 PM ET daily; Monday full league review) using macOS launchd, with delivery and failure handling to be configured. The Mac must be available; scheduled jobs are not implemented yet.
9. Validate end-to-end with fixtures and live read-only data.

Yahoo write access, automated transactions and unattended roster modifications are deliberately out of scope.
