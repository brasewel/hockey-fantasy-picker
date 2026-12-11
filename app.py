import json
import os

os.environ["FANTASY_GM_API_PROTECTION"] = "1"
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from infrastructure.refresh import refresh_data, refresh_enhanced
from analysis.goalies.goalie_optimizer import optimize_goalies
from analysis.skaters.lineup_optimizer import analyze_lineup
from collectors.nhl.goalie_intelligence import enrich_goalies

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"

st.set_page_config(
    page_title="Fantasy Hockey GM",
    page_icon="🏒",
    layout="wide",
)


def load_json(filename):
    with (DATA_DIR / filename).open() as f:
        return json.load(f)


def player_table(players):
    rows = []

    for player in players:
        stats = player.get("stats", {})

        rows.append({
            "Player": player["name"],
            "Position": "/".join(player["positions"]),
            "Team": player.get("nhl_team"),
            "GP": player["games"],
            "G": stats.get("1"),
            "A": stats.get("2"),
            "+/-": stats.get("4"),
            "PPP": stats.get("8"),
            "SOG": stats.get("14"),
            "BLK": stats.get("32"),
            "Score": player["score"],
            "Status": player.get("status") or "Unflagged",
        })

    return pd.DataFrame(rows)


st.title("🏒 Fantasy Hockey GM")
st.caption("B's Winning Squad | Yahoo Rotisserie")

st.sidebar.header("General Manager")
st.sidebar.caption("Read-only. Manual transactions only.")

today = datetime.now(ZoneInfo("America/Toronto")).date()
gm_date = st.sidebar.date_input("Recommendation date", value=today,
    min_value=today, max_value=today + timedelta(days=7), key="gm_date")

from infrastructure.refresh import refresh_mode, load_daily_snapshot, save_daily_snapshot

mode = None
if st.sidebar.button("Quick Refresh & Analyze", type="primary", width="stretch"):
    mode = "quick"
if st.sidebar.button("Full Data Refresh", width="stretch"):
    mode = "full"
if st.sidebar.button("Analyze Cached Data", width="stretch"):
    mode = "cached"

if mode:
    try:
        with st.spinner("Running " + mode + " refresh..."):
            result = refresh_mode(mode, str(gm_date))

            if result is not None:
                st.session_state["gm_daily"] = result
                st.session_state["daily_analysis"] = result

            elif mode == "cached":
                st.session_state.pop("gm_daily", None)
                st.session_state.pop("daily_analysis", None)

        if mode == "cached":
            notice = (
                "Cached analysis completed. "
                "Daily recommendations retain their original timestamp."
            )

        elif result and result.get("secondary_refresh_error"):
            notice = (
                "Daily refresh saved; secondary analysis unavailable. "
                "Review Data Health before acting."
            )
        elif result and result.get("refresh_quality") == "PARTIAL":
            notice = (
                "Refresh completed with partial goalie data. "
                "Verify starting goalies before acting."
            )

        else:
            notice = (
                mode + " refresh completed. "
                "Review freshness warnings."
            )

        st.session_state["refresh_notice"] = notice
        st.rerun()
    except Exception as exc:
        from infrastructure.refresh_cooldown import RefreshCooldown

        st.session_state.pop("refresh_notice", None)

        if isinstance(exc, RefreshCooldown):
            st.info(
                f"Refresh temporarily unavailable: {exc}. "
                "Displaying the last saved analysis."
            )
        else:
            st.error(f"{mode} refresh failed: {exc}")
            st.warning(
                "Refresh did not complete. "
                "Previous recommendations are historical only."
            )
            st.stop()

if st.session_state.get("refresh_notice"):
    st.sidebar.info(st.session_state["refresh_notice"])
saved = load_daily_snapshot(str(gm_date))
if saved:
    current = st.session_state.get("gm_daily") or {}

    if (
        current.get("date") != saved.get("date")
        or current.get("generated_at") != saved.get("generated_at")
    ):
        st.session_state["gm_daily"] = saved
        st.session_state["daily_analysis"] = saved

with st.sidebar.expander("Data freshness"):
    for name in ("league_analysis.json", "player_analysis.json", "player_intelligence.json", "games_usage.json", "enhanced_manifest.json"):
        path = DATA_DIR / name
        stamp = datetime.fromtimestamp(path.stat().st_mtime, ZoneInfo("America/Toronto")).strftime("%Y-%m-%d %H:%M ET") if path.exists() else "Missing"
        st.caption(f"{name}: {stamp}")
st.sidebar.caption("Quick refresh uses cached season and waiver data. Verify availability in Yahoo.")


try:
    league = load_json("league_analysis.json")
    players = load_json("player_analysis.json")
    transactions = load_json("transaction_analysis.json")

except (FileNotFoundError, json.JSONDecodeError) as exc:
    st.error(f"Analysis data unavailable: {exc}")
    st.stop()


analysis_path = DATA_DIR / "league_analysis.json"

updated = datetime.fromtimestamp(
    analysis_path.stat().st_mtime
)

st.caption(
    f"League analysis file updated: "
    f"{updated:%Y-%m-%d %H:%M}"
)

st.warning(
    "Screening model only. Confirm current player "
    "availability, injuries and league rules before "
    "making transactions."
)

standings = league["standings"]
my_team = league["my_team"]

rank = next(
    index
    for index, team in enumerate(standings, start=1)
    if team["team_key"] == my_team["team_key"]
)

points = my_team["total_roto_points"]
gap = standings[0]["total_roto_points"] - points

col1, col2, col3, col4 = st.columns(4)

# Keep weekly analytical inputs unchanged; display daily scoreboard separately.
try:
    from analysis.championship.daily_standings import summary, FILENAME
    daily_board = load_json(FILENAME)
    board = summary(daily_board)
    if datetime.fromisoformat(board["generated_at"]).timestamp() < analysis_path.stat().st_mtime:
        raise ValueError("Weekly standings are newer")
    st.caption(f"Daily standings: {board['generated_at']} | Other analytical tabs use the weekly snapshot.")
    col1.metric("League Rank", f"{board['rank']}/{len(daily_board['standings'])}")
    col2.metric("Roto Points", f"{board['points']:.1f}")
    col3.metric("Gap to First", f"{daily_board['standings'][0]['total_roto_points'] - board['points']:.1f}")
except (OSError, ValueError, KeyError, TypeError):
    col1.metric("Cached League Rank", f"{rank}/{len(standings)}")
    col2.metric("Cached Roto Points", f"{points:.1f}")
    col3.metric("Cached Gap to First", f"{gap:.1f}")
col4.metric(
    "Transactions Screened",
    transactions["evaluated_combinations"],
)

tabs = st.tabs([
    "GM Action Center",
    "Overview",
    "My Roster",
    "Waiver Scanner",
    "Transactions",
    "Goalies",
    "Weekly Report",
    "Daily Lineup",
    "Trade Intelligence",
    "Sustainable Roster",
    "IR Intelligence",
])

my_skaters = [
    p for p in players["skaters"]
    if p["my_player"]
]

my_goalies = [
    p for p in players["goalies"]
    if p["my_player"]
]

available_skaters = [
    p for p in players["skaters"]
    if p["available"]
]

moves = transactions["recommendations"]


# LEAGUE OVERVIEW
with tabs[1]:
    st.subheader("League Standings")

    standings_df = pd.DataFrame([
        {
            "Team": team["name"],
            "Roto Points": team["total_roto_points"],
        }
        for team in standings
    ])

    st.dataframe(
        standings_df,
        hide_index=True,
        width="stretch",
    )

    st.subheader("Category Performance")

    categories = pd.DataFrame([
        {
            "Category": item["category"],
            "Current": item["current_value"],
            "Roto Points": item["roto_points"],
            "Gap to Next": (
                item["next_above"]["gap"]
                if item["next_above"] else None
            ),
            "Cushion": (
                item["next_below"]["gap"]
                if item["next_below"] else None
            ),
        }
        for item in league["category_opportunities"]
    ])

    st.bar_chart(
        categories.set_index("Category")["Roto Points"]
    )

    st.dataframe(
        categories,
        hide_index=True,
        width="stretch",
    )


# MY ROSTER
with tabs[2]:
    st.subheader("Your Skaters")

    st.dataframe(
        player_table(my_skaters),
        hide_index=True,
        width="stretch",
    )

    st.subheader("Your Goalies")

    st.dataframe(
        pd.DataFrame(my_goalies)[[
            "name", "games", "wins", "gaa",
            "save_percentage", "shutouts", "status"
        ]],
        hide_index=True,
        width="stretch",
    )


# WAIVER SCANNER
with tabs[3]:
    st.subheader("Available Skaters")

    search = st.text_input("Search player")

    positions = st.multiselect(
        "Position",
        ["C", "LW", "RW", "D"],
        default=["C", "LW", "RW", "D"],
    )

    min_games = st.slider(
        "Minimum games played",
        0, 30, 10,
    )

    healthy_only = st.checkbox(
        "Exclude flagged injuries",
        value=True,
    )

    filtered = [
        p for p in available_skaters
        if search.lower() in p["name"].lower()
        and set(p["positions"]) & set(positions)
        and p["games"] >= min_games
        and (not healthy_only or p["healthy"])
    ]

    filtered.sort(
        key=lambda p: p["score"],
        reverse=True,
    )

    st.caption(f"{len(filtered)} matching players")

    st.dataframe(
        player_table(filtered),
        hide_index=True,
        width="stretch",
    )


# TRANSACTION SIMULATOR
with tabs[4]:
    st.subheader("Potential Roster Improvements")

    st.caption(
        "Equal-appearance comparisons, "
        "not projected roto-point gains."
    )

    if not moves:
        st.info("HOLD — No qualifying swaps found.")

    else:
        for index, move in enumerate(moves[:20], 1):
            title = (
                f"{index}. Add {move['add']} / "
                f"Drop {move['drop']} "
                f"({move['score_gain']:+.2f})"
            )

            with st.expander(
                title,
                expanded=index == 1,
            ):
                changes = pd.DataFrame([
                    {
                        "Category": category,
                        "Difference": value,
                    }
                    for category, value in
                    move["category_changes"].items()
                ])

                st.dataframe(
                    changes,
                    hide_index=True,
                    width="stretch",
                )

                st.caption(
                    f"Assumes {move['scenario_games']} "
                    "equal appearances."
                )

                st.info(
                    "REVIEW — Requires availability, "
                    "health and future-role validation."
                )


# GOALIE ANALYSIS
with tabs[5]:
    from dashboard.goalie_dashboard import render_goalie_dashboard

    render_goalie_dashboard(str(gm_date))

    with st.expander("Raw goalie season statistics"):
        st.subheader("Goalie Rotation")

        st.dataframe(
            pd.DataFrame(my_goalies)[[
                "name", "games", "wins", "gaa",
                "save_percentage", "shutouts", "status"
            ]],
            hide_index=True,
            width="stretch",
        )

        st.subheader("Available Goalies")

        available_goalies = [
            p for p in players["goalies"]
            if p["available"]
            and p["healthy"]
            and p["games"] >= 5
        ]

        available_goalies.sort(
            key=lambda p: p["wins"],
            reverse=True,
        )

        st.dataframe(
            pd.DataFrame(available_goalies)[[
                "name", "games", "wins", "gaa",
                "save_percentage", "shutouts"
            ]],
            hide_index=True,
            width="stretch",
        )

        st.info(
            "For date-specific starting-goalie information, open Daily Lineup "
            "and analyze the selected date."
        )


# WEEKLY REPORT
with tabs[6]:
    st.subheader("Weekly General Manager Report")

    lines = [
        "# Fantasy Hockey GM",
        "",
        f"League rank: {rank}/{len(standings)}",
        f"Roto points: {points:.1f}",
        f"Gap to first: {gap:.1f}",
        "",
        "## Category opportunities",
    ]

    for item in sorted(
        league["category_opportunities"],
        key=lambda x: x["roto_points"],
    ):
        lines.append(
            f"- {item['category']}: "
            f"{item['roto_points']}/10 points"
        )

    lines.extend([
        "",
        "## Transaction candidates",
    ])

    if moves:
        for move in moves[:3]:
            lines.append(
                f"- REVIEW: Add {move['add']}, "
                f"drop {move['drop']}. "
                f"Screening gain: "
                f"{move['score_gain']:+.2f}"
            )
    else:
        lines.append("- HOLD: No qualifying swaps.")

    lines.extend([
        "",
        "## Decision",
        "HOLD pending verification of candidate moves.",
        "",
        "No automatic transactions.",
        "Screening is not a rest-of-season forecast.",
    ])

    report = "\n".join(lines)

    st.markdown(report)

    st.download_button(
        "Download Weekly Report",
        report,
        file_name="weekly_report.md",
        mime="text/markdown",
    )

# DAILY LINEUP INTELLIGENCE
with tabs[7]:
    st.subheader("Daily Lineup Intelligence")

    st.caption(
        "Fresh Yahoo roster and NHL schedule. "
        "Player rankings use the last full refresh."
    )

    eastern_today = datetime.now(
        ZoneInfo("America/Toronto")
    ).date()

    selected_date = st.date_input(
        "Lineup date",
        value=eastern_today,
        min_value=eastern_today,
        max_value=eastern_today + timedelta(days=7),
        key="lineup_date",
    )

    if selected_date > eastern_today:
        st.caption(
            "Advance planning: injury status and goalie "
            "availability may change before game time."
        )

    # Yahoo positional games totals are entered from its Maximum Games table.
    limits = {"C": 168, "LW": 168, "RW": 168, "D": 336, "G": 168}
    games_path = DATA_DIR / "games_usage.json"
    usage = {}
    if games_path.exists():
        try:
            usage = json.loads(games_path.read_text())
        except (OSError, ValueError):
            st.warning("Saved games usage could not be read.")
    with st.expander("Maximum Games Tracker", expanded=True):
        st.caption("Quick Refresh reconciles historical Yahoo appearances. Manual entry is a fallback. Automatic projections are local estimates.")
        with st.form("games_usage_form"):
            snapshot_date = st.date_input("Snapshot date", value=eastern_today, max_value=eastern_today)
            cols = st.columns(3)
            cols[0].write("Position / maximum")
            cols[1].write("Played")
            cols[2].write("Projected")
            entered = {}
            for pos, cap in limits.items():
                old = usage.get("positions", {}).get(pos, {})
                cols = st.columns(3)
                cols[0].write(f"{pos} / {cap}")
                played = cols[1].number_input(f"{pos} played", min_value=0, value=old.get("played"), step=1, key=f"used_{pos}", label_visibility="collapsed")
                projected = cols[2].number_input(f"{pos} projected", min_value=0, value=old.get("projected"), step=1, key=f"proj_{pos}", label_visibility="collapsed")
                entered[pos] = {"played": played, "projected": projected}
            morning_baseline = st.checkbox("Totals include completed games through the day before the snapshot date (required for automatic catch-up)")
            if st.form_submit_button("Save games usage"):
                if any(v["played"] is None or v["projected"] is None or v["projected"] < v["played"] for v in entered.values()):
                    st.error("Enter all totals; projected must be at least played.")
                else:
                    usage = {"date": str(snapshot_date), "positions": entered, "source": "manual_yahoo", "projection_source": "manual_yahoo"}
                    if morning_baseline:
                        usage["through_date"] = (snapshot_date - timedelta(days=1)).isoformat()
                    DATA_DIR.mkdir(exist_ok=True)
                    tmp = games_path.with_suffix(".tmp")
                    tmp.write_text(json.dumps(usage, indent=2))
                    tmp.chmod(0o600)
                    tmp.replace(games_path)
                    st.success("Games usage saved locally.")
        if usage.get("positions"):
            st.caption(f"Snapshot: {usage.get('date', 'Unknown')} | Projection source: {usage.get('projection_source', 'manual / unspecified')}")
            if usage.get("date") != str(eastern_today):
                st.warning("Snapshot is not from today. Verify totals before applying changes.")
            rows = []
            for pos, cap in limits.items():
                v = usage["positions"].get(pos, {})
                if v.get("played") is None or v.get("projected") is None:
                    continue
                rows.append({"Position": pos, "Played": v["played"], "Remaining": max(0, cap-v["played"]), "Projected": v["projected"], "Maximum": cap, "Projected shortfall": cap-v["projected"]})
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        else:
            st.info("No games usage entered yet. Positional limits cannot be checked.")

    if st.button(
        "Analyze Selected Lineup",
        type="primary",
        key="daily_lineup",
    ):
        try:
            with st.spinner(
                "Checking roster, NHL schedule and goalie starts..."
            ):
                daily_result = analyze_lineup(selected_date)
                goalie_result = enrich_goalies(
                    daily_result["goalies"], selected_date
                )
                daily_result["goalies"] = goalie_result["goalies"]
                daily_result["goalie_feed"] = goalie_result
                st.session_state["daily_analysis"] = daily_result

        except Exception as exc:
            st.session_state.pop(
                "daily_analysis", None
            )
            st.error(f"Lineup analysis failed: {exc}")

    daily = st.session_state.get("daily_analysis")

    if daily and daily["date"] != str(selected_date):
        daily = None
        st.info("Click Analyze Selected Lineup to analyze this date.")

    if daily:
        st.caption(
            f"Date: {daily['date']} | "
            f"Generated: {daily['generated_at']}"
        )

        col1, col2, col3 = st.columns(3)

        col1.metric(
            "NHL Games",
            daily["games"],
        )

        col2.metric(
            "Proposed Lineup Changes",
            len(daily["changes"]),
        )

        col3.metric(
            "Injury / Availability Flags",
            sum(
                p["unavailable"]
                for p in (
                    daily["skaters"]
                    + daily["goalies"]
                )
            ),
        )

        if usage.get("positions"):
            for pos, cap in limits.items():
                used = usage["positions"].get(pos, {}).get("played")
                if used is not None and used >= cap:
                    st.warning(f"{pos}: maximum reached in saved snapshot. Do not apply starts at this position without verifying Yahoo rules.")
            st.caption("Games tracker is advisory; the optimizer does not enforce remaining games or forecast usage for the selected date.")

        st.subheader("Recommended Changes")

        st.warning(
            "Check remaining positional games "
            "and current availability before "
            "applying lineup changes."
        )

        if not daily["changes"]:
            st.success(
                "HOLD — No skater lineup changes identified "
                "by the current screening model."
            )

        else:
            for player in daily["changes"]:
                st.info(
                    f"{player['name']}: "
                    f"{player['current']} -> "
                    f"{player['recommended']} | "
                    f"{player['reason']}"
                )

        st.subheader("Skater Lineup")

        skater_rows = [{
            "Player": p["name"],
            "Current": p["current"],
            "Suggested": p["recommended"],
            "Opponent": p["opponent"],
            "Game Time (ET)": p["start_time"],
            "Status": p["status"],
            "Score": p["score"],
            "Reason": p["reason"],
        } for p in daily["skaters"]]

        st.dataframe(
            pd.DataFrame(skater_rows),
            hide_index=True,
            width="stretch",
        )

        st.subheader("Goalie Intelligence")

        feed = daily.get("goalie_feed", {})
        if feed.get("error"):
            st.warning("Goalie feed unavailable. Verify starts manually.")
        if feed.get("generated_at"):
            st.caption(f"Goalie provider timestamp: {feed['generated_at']}")
        if feed.get("warnings"):
            st.caption("Provider reports missing projections for some games.")

        def goalie_display(p):
            if p["unavailable"]:
                return "Injury / IR"
            if not p["has_game"]:
                return "No scheduled game"
            if p.get("generated_at"):
                try:
                    generated = datetime.fromisoformat(p["generated_at"].replace("Z", "+00:00"))
                    age = (datetime.now(ZoneInfo("America/Toronto")) - generated).total_seconds()
                    if not -360 <= age <= 21600:
                        return "STALE DATA"
                except (ValueError, TypeError):
                    return "DATA UNAVAILABLE"
            return p.get("starter_status", "UNCONFIRMED")

        def pct(value):
            return f"{value:.1%}" if value is not None else "—"

        def goalie_action(p):
            if p["locked"]:
                return "KEEP — locked"
            if p["unavailable"]:
                return "HOLD"
            if not p["has_game"]:
                return "NO GAME"
            if goalie_display(p) in {"STALE DATA", "DATA UNAVAILABLE", "UNCONFIRMED"}:
                return "CHECK START"
            return p["action"]

        goalie_rows = [{
            "Goalie": p["name"],
            "Current": p["current"],
            "Opponent": p["opponent"],
            "Game Time (ET)": p["start_time"],
            "Wins": p["wins"],
            "GAA": p["gaa"],
            "SV%": p["sv"],
            "Status": p["status"],
            "Starter status": goalie_display(p),
            "Start chance": pct(p.get("start_probability")) if goalie_display(p) not in {"STALE DATA", "DATA UNAVAILABLE", "No scheduled game", "Injury / IR"} else "—",
            "Team win chance": pct(p.get("team_win_probability")),
            "Projected SV%": pct(p.get("projected_sv")),
            "Action": goalie_action(p),
            "Reason": p.get("reason", ""),
        } for p in daily["goalies"]]

        st.dataframe(
            pd.DataFrame(goalie_rows),
            hide_index=True,
            width="stretch",
        )

        st.caption(
            "Source: NHL Fantasy Data. Confirmed means provider-reported "
            "external confirmation; probabilities are model estimates. "
            "Actions are advisory, not a goalie-slot or games-limit optimizer. "
            "Reanalyze before puck drop; projections may be missing or stale."
        )

        st.link_button(
            "Check NHL Starting Goalies",
            "https://www.dailyfaceoff.com/starting-goalies",
        )

        st.subheader("Injury Watch")

        injured = [
            p for p in (
                daily["skaters"]
                + daily["goalies"]
            )
            if p["unavailable"]
        ]

        if injured:
            for player in injured:
                st.warning(
                    f"{player['name']} — "
                    f"{player['status']} | "
                    f"Roster: {player['current']}"
                )
        else:
            st.info(
                "No availability flags returned "
                "by Yahoo."
            )

        st.caption(
            "Read-only analysis. "
            "No Yahoo transactions performed."
        )


# CONSOLIDATED READ-ONLY GM REPORT
with tabs[0]:
    from dashboard.gm_action_dashboard import render_gm_action_dashboard

    render_gm_action_dashboard(str(gm_date))

    with st.expander("Detailed GM analytical report"):
        st.subheader("GM Recommendations")
        st.caption("Review here, then make approved changes manually in Yahoo.")
        now = datetime.now(ZoneInfo("America/Toronto"))
        st.caption(
            f"Recommendation date: {gm_date}"
        )
        with st.expander("Advanced refresh options"):
            if st.button("Generate GM recommendations", type="primary"):
                st.session_state.pop("gm_daily", None)
                try:
                    with st.spinner("Checking current roster, schedule and goalie starts..."):
                        result = analyze_lineup(gm_date)
                        feed = enrich_goalies(result["goalies"], gm_date)
                        result["goalies"] = feed["goalies"]
                        result["goalie_feed"] = feed
                        st.session_state["gm_daily"] = result
                except Exception as exc:
                    st.error(f"Analysis failed: {exc}")
            if st.button("Rebuild enhanced roster analysis"):
                try:
                    with st.spinner("Rebuilding projections and roster scenarios..."):
                        refresh_enhanced(str(gm_date))
                    st.success("Enhanced analysis rebuilt.")
                except Exception as exc:
                    st.error(f"Enhanced analysis failed: {exc}")
        gm = st.session_state.get("gm_daily")
        if gm and gm["date"] != str(gm_date):
            gm = None
        report = [f"# GM review: {gm_date}", f"League rank {rank}/{len(standings)}, points {points}, gap {gap}",
                  f"League analysis file timestamp: {updated}", "Read-only; review before acting."]
        st.subheader("1. Lineup instructions")
        if not gm:
            st.info("Generate recommendations for the selected date first.")
        else:
            age = (
                datetime.now(ZoneInfo("America/Toronto"))
                - datetime.fromisoformat(gm["generated_at"])
            ).total_seconds() / 60
            if not 0 <= age <= 30:
                st.warning("Lineup snapshot is over 30 minutes old. Generate again before acting.")
            report.append(f"Lineup generated: {gm['generated_at']}")
            if not gm["changes"]:
                st.info("HOLD — no skater changes identified by screening.")
                report.append("HOLD — no skater changes identified by screening.")
            for p in sorted(gm["changes"], key=lambda p: p["recommended"] != "BN"):
                line = f"{p['name']}: {p['current']} -> {p['recommended']} ({p['reason']})"
                st.checkbox(line, key=f"gm_move_{gm['generated_at']}_{p['player_key']}")
                report.append(line)
            st.caption("Apply swaps together; verify locks, eligibility and remaining games in Yahoo.")
        goalie_plan = None
        st.subheader("2. Goalie instructions")
        if gm:
            if gm.get("goalie_feed", {}).get("error"):
                st.warning("Goalie feed unavailable. Verify starters manually.")
            try:
                if not 0 <= age <= 30 or gm.get("goalie_feed", {}).get("error"):
                    raise ValueError("Refresh lineup and goalie feed first.")
                goalie_plan = optimize_goalies(standings, gm["goalies"])
                st.caption("Combination assessment: " + goalie_plan["decision"])
            except Exception as exc:
                st.warning(f"Goalie combination analysis unavailable: {exc}")
            optimized = {g["name"]: g for g in (goalie_plan or {}).get("recommendations", [])}
            rows = []
            for g in gm["goalies"]:
                item = optimized.get(g["name"], {})
                action = item.get("action", g["action"])
                if not 0 <= age <= 30:
                    action = "REFRESH BEFORE ACTING"
                reason = item.get("reason", g["reason"])
                rows.append({"Player": g["name"], "Action": action, "Reason": reason})
                report.append(f"{g['name']}: {action} — {reason}")
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
            st.caption("Advisory only; verify starters, locks and remaining games in Yahoo.")
        st.subheader("3. Roster decisions")
        st.caption("Season and waiver analysis uses cached data; verify availability before any transaction.")
        current_names = {p["name"] for p in my_skaters}
        available_names = {p["name"] for p in available_skaters if p.get("healthy")}
        candidates = [m for m in moves if m["drop"] in current_names and m["add"] in available_names]
        roster_error = None
        try:
            from reporting.gm_action_loader import validate_report_roster
            validate_report_roster(gm, str(gm_date))
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
            roster_error = str(exc)
            candidates = []
            st.warning(f"Roster reconciliation unavailable: {exc}")
        enhanced = None
        strategy = None
        st.info("HOLD pending review — no automatic add/drop instructions.")
        try:
            from infrastructure.refresh import load_enhanced
            enhanced, strategy = load_enhanced(str(gm_date))
            if roster_error is not None:
                raise ValueError(roster_error)
            st.caption("Schedule-adjusted watchlist; utility is not projected roto points.")
            priority = enhanced["priority_candidates"]
            if not priority:
                st.success("No priority permanent roster upgrades identified.")
            for m in priority:
                st.write(f"REVIEW: Add {m['add']} / Drop {m['drop']}")
                st.caption(f"Net roster starts: {m['starts_gained']:+d} over 14 days. Not projected roto points.")
                with st.expander("Analysis and risks"):
                    st.write(m["reasons"])
                    st.write(m["risks"])
            with st.expander("Protected core players"):
                st.write(", ".join(enhanced["protected_players"]))
        except Exception as exc:
            enhanced = strategy = None
            st.warning(f"Enhanced analysis unavailable: {exc}. Rebuild before reviewing swaps.")
        st.subheader("4. Category strategy")
        for c in sorted(league["category_opportunities"], key=lambda c:c["roto_points"]):
            st.write(f"{c['category']}: {c['roto_points']}/10 — current {c['current_value']}")
        if strategy:
            for name in strategy["priority_order"]:
                item = strategy["categories"][name]
                st.write(f"{name}: {item['strategy']} — priority {item['priority']}")
        try:
            gm_usage = load_json("games_usage.json")
        except (OSError, ValueError):
            gm_usage = {}
        if gm_usage:
            st.caption(f"Manual games snapshot: {gm_usage.get('date')}")
            for pos, cap in {"C":168,"LW":168,"RW":168,"D":336,"G":168}.items():
                v = gm_usage.get("positions", {}).get(pos, {})
                if isinstance(v.get("played"), (int,float)) and isinstance(v.get("projected"), (int,float)):
                    st.write(f"{pos}: {cap-v['played']} remaining; {cap-v['projected']} projected shortfall")
        st.subheader("5. Championship outlook")
        forecast = acquisition = None
        if enhanced is not None:
            try:
                from infrastructure.refresh import load_enhanced, read
                load_enhanced(str(gm_date))
                forecast = read("season_forecast.json")
                acquisition = read("goalie_acquisition.json")
                st.caption(f"Season snapshot: {forecast['snapshot_date']}. Conditional scenarios, not win probabilities.")
                st.dataframe(pd.DataFrame([
                    {"Scenario": v["description"], "Rank": v["projected_rank"], "Roto points": v["projected_points"]}
                    for v in forecast["scenarios"].values()
                ]), hide_index=True, width="stretch")
                sensitivity = forecast["sensitivity"]
                st.dataframe(pd.DataFrame(sensitivity["summaries"]), hide_index=True, width="stretch")
                st.caption("Best tested theoretical extra goalie games: " + str(sensitivity["preferred_tested_target"]["extra_goalie_games"]) + ". Not a guaranteed achievable workload.")
                st.subheader("6. Goalie acquisition review")
                st.write(acquisition["roster_decision"])
                st.caption("Equal-workload replacement scenarios only; future starts are not verified.")
                rows = [{"Add": m["add"], "Drop": m["drop"], "Average roto gain": m["average_normal_roto_gain"], "Worst gain": m["worst_roto_gain"], "Decision": m["decision"]} for m in acquisition["transactions"][:10]]
                if rows:
                    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
                with st.expander("Forecast and acquisition limitations"):
                    st.write(forecast["limitations"] + sensitivity["limitations"] + acquisition["limitations"])
            except Exception as exc:
                forecast = acquisition = None
                st.warning(f"Championship analysis unavailable: {exc}. Rebuild enhanced analysis.")
        else:
            st.info("Rebuild enhanced analysis to view championship scenarios.")
        opportunities = None

        st.subheader("7. Goalie workload and IR opportunities")

        if enhanced is not None and gm:
            try:
                from analysis.skaters.roster_opportunities import (
                    build_roster_opportunities,
                )

                opportunities = build_roster_opportunities(
                    players,
                    load_json("player_intelligence.json"),
                    gm,
                    str(gm_date),
                )

                with st.expander("Goalie workload review"):
                    st.caption(
                        "Estimated workload, not confirmed starts."
                    )

                    workload = opportunities["goalie_workload"]

                    if workload:
                        columns = [
                            "name",
                            "rostered",
                            "starts_last_30",
                            "team_games_next_14",
                            "estimated_starts_next_14",
                            "schedule_complete",
                            "season_gaa",
                            "season_sv",
                        ]

                        st.dataframe(
                            pd.DataFrame(workload)[columns],
                            hide_index=True,
                            width="stretch",
                        )

                    comparisons = [
                        item for item in
                        opportunities["goalie_comparisons"]
                        if item["decision"] == "WORKLOAD REVIEW"
                    ]

                    if comparisons:
                        st.dataframe(
                            pd.DataFrame(comparisons[:10]),
                            hide_index=True,
                            width="stretch",
                        )
                    elif not workload or not all(
                        item["schedule_complete"]
                        for item in workload
                    ):
                        st.warning(
                            "Workload analysis incomplete. "
                            "Refresh player intelligence "
                            "to extend schedule coverage."
                        )

                    elif not opportunities["goalie_comparisons"]:
                        st.warning(
                            "Insufficient workload estimates "
                            "for a replacement comparison."
                        )

                    else:
                        st.info(
                            "No workload upgrade identified "
                            "among evaluated goalies."
                        )

                if not 0 <= age <= 30:
                    st.warning("IR capacity is from an older lineup snapshot; verify in Yahoo.")
                ir = opportunities["injury_stashes"]

                st.write(
                    f"Available IR slots: "
                    f"{ir['available_slots']}"
                )

                if ir["candidates"]:
                    st.warning(
                        "Potential IR stashes identified. "
                        "Review eligibility before adding."
                    )

                    st.dataframe(
                        pd.DataFrame(ir["candidates"])[[
                            "name",
                            "status",
                            "season_games",
                            "recent_games",
                            "decision",
                        ]],
                        hide_index=True,
                        width="stretch",
                    )
                else:
                    st.info("No IR stash candidates identified.")

                with st.expander("Opportunity analysis limitations"):
                    st.write(opportunities["limitations"])

            except Exception as exc:
                opportunities = None
                st.warning(
                    f"Opportunity analysis unavailable: {exc}"
                )
        else:
            st.info(
                "Generate fresh GM recommendations and "
                "rebuild enhanced analysis first."
            )

        st.subheader("8. Review with ChatGPT")
        report.append("Limitations: enhanced scenarios are advisory; season-long forecasting, live lineup caps and transaction eligibility require review.")
        report.append(json.dumps({"standings": standings, "categories": league["category_opportunities"],
            "my_skaters": my_skaters, "my_goalies": my_goalies, "games_usage": gm_usage,
            "daily": gm, "transaction_candidates": candidates[:15],
            "season_forecast": forecast, "goalie_acquisition": acquisition,
            "roster_opportunities": opportunities,
            "enhanced_transactions": enhanced, "dynamic_strategy": strategy, "goalie_optimization": goalie_plan,
            "available_skaters": sorted(available_skaters,key=lambda p:p["score"],reverse=True)[:25],
            "available_goalies": sorted([p for p in players["goalies"] if p.get("available")],key=lambda p:p.get("wins") or 0,reverse=True)[:20]}, indent=2, default=str))
        text_report = "\n\n".join(report)
        st.text_area("Copy this report into ChatGPT", value=text_report, height=240)
        st.download_button("Download review report", text_report, file_name=f"gm-review-{gm_date}.txt")
        st.link_button("Open my Yahoo team", "https://hockey.fantasysports.yahoo.com/hockey/149425/10")


# SUSTAINABLE TRADE INTELLIGENCE
with tabs[8]:
    from dashboard.trade_dashboard import render_trade_dashboard

    render_trade_dashboard()


# SUSTAINABLE ROSTER INTELLIGENCE
with tabs[9]:
    from dashboard.waiver_dashboard import render_waiver_dashboard

    render_waiver_dashboard()


# IR STASH INTELLIGENCE
with tabs[10]:
    from dashboard.ir_dashboard import render_ir_dashboard

    render_ir_dashboard(str(gm_date))
