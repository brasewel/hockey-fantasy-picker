"""Consolidated read-only GM Action Center dashboard."""

import json

import streamlit as st

from reporting.gm_action_loader import load_action_center


def build_review_report(result):
    lines = [
        f"# GM Action Center: {result['date']}",
        "",
        f"Generated: {result['generated_at']}",
        f"Evidence: {result['evidence_status']}",
        f"Roster decision: {result['roster_decision']}",
        "",
        "All recommendations require manual review.",
        "No automatic Yahoo transactions.",
        "",
    ]

    for action in result["actions"]:
        lines.extend([
            f"## P{action['priority']} - "
            f"{action['classification']}",
            action["title"],
            action["reason"],
        ])

        if action.get("blocked_reason"):
            lines.append(
                "Blocked: " + action["blocked_reason"]
            )

        for alternative in action["alternatives"]:
            lines.append(
                "Mutually exclusive alternative: "
                + alternative["title"]
            )

        for requirement in action["verification"]:
            lines.append("Verify: " + requirement)

        lines.append("")

    lines.extend([
        "## Complete supporting evidence",
        "",
        json.dumps(
            result,
            indent=2,
            default=str,
            allow_nan=False,
        ),
    ])

    return "\n".join(lines)


def render_action(action):
    title = (
        f"P{action['priority']} | "
        f"{action['classification']} | "
        f"{action['title']}"
    )

    with st.container(border=True):
        st.markdown(f"**{title}**")
        st.write(action["reason"])

        if action.get("blocked_reason"):
            st.warning(action["blocked_reason"])

        if action["alternatives"]:
            st.caption("Mutually exclusive alternatives")

            for alternative in action["alternatives"]:
                st.write("- " + alternative["title"])

        if action["verification"]:
            with st.expander("Verification requirements"):
                for requirement in action["verification"]:
                    st.write("- " + requirement)

        if action["evidence"]:
            with st.expander("Supporting evidence"):
                st.json(action["evidence"])

        if action["transaction"]:
            st.caption(
                "Research only. Verify live ownership "
                "and eligibility before considering "
                "a manual Yahoo transaction."
            )


def render_championship(result):
    st.subheader("Championship Strategy")

    outlook = result["championship_outlook"]

    scoreboard = result.get("daily_standings")
    if scoreboard:
        st.caption(f"League standings: {scoreboard['generated_at']} (verify date)")
        first, second = st.columns(2)
        first.metric("League rank", scoreboard["rank"])
        second.metric("Roto points", scoreboard["points"])
    if outlook:
        st.caption(f"Forecast baseline: {outlook['snapshot_date']}; not live standings.")
        first, second = st.columns(2)

        first.metric(
            "Forecast baseline rank",
            outlook["current_rank"],
        )

        second.metric(
            "Forecast baseline points",
            outlook["current_points"],
        )

        labels = {
            "current_pace": "Current pace",
            "improved_goalies": "Improved goalies",
            "full_utilization": "Full utilization",
        }

        rows = [
            {
                "Scenario": labels.get(name, name),
                "Projected rank": row["rank"],
                "Projected points": row["points"],
            }
            for name, row in outlook["scenarios"].items()
        ]

        st.dataframe(
            rows,
            hide_index=True,
            width="stretch",
        )

        st.caption(
            "Conditional forecasts, "
            "not championship probabilities."
        )

    if not outlook and result.get("historical_forecast"):
        historical = result["historical_forecast"]
        st.caption(f"Historical forecast only: {historical['snapshot_date']}. Not validated for current decisions.")
        st.dataframe([{"Scenario": name, "Projected rank": row["projected_rank"], "Projected points": row["projected_points"]} for name, row in historical["scenarios"].items()], hide_index=True, width="stretch")

    if result["category_priorities"]:
        st.dataframe(
            result["category_priorities"],
            hide_index=True,
            width="stretch",
        )


def render_health(result):
    st.subheader("Data Freshness and Safety")

    rows = [
        {
            "Source": name,
            "Status": health["status"],
            "Reason": health.get("reason"),
        }
        for name, health in result["source_health"].items()
    ]

    st.dataframe(
        rows,
        hide_index=True,
        width="stretch",
    )

    snapshot = result.get("daily_snapshot")

    if snapshot:
        st.caption(
            "Daily snapshot: "
            + snapshot["generated_at"]
        )

        st.caption(
            "Snapshot quality: "
            + snapshot["refresh_quality"]
        )

    safety = result.get("safety")

    if safety:
        first, second = st.columns(2)

        first.metric(
            "Cached ownership",
            "VALID"
            if safety["ownership_valid"]
            else "UNAVAILABLE",
        )

        roster = safety.get("roster_reconciliation")

        second.metric(
            "Roster reconciliation",
            (
                "MATCHED"
                if roster["consistent"]
                else "MISMATCH"
            )
            if roster else "UNAVAILABLE",
        )

        st.json(safety)

    st.caption(
        "Cached validation does not establish "
        "live Yahoo ownership or availability."
    )


def render_daily_goalies(result):
    st.subheader("Daily Goalie Combination")

    review = result.get("daily_goalie_review")

    if not review:
        health = result["source_health"].get(
            "Daily goalie optimization", {}
        )

        st.warning(
            health.get("reason")
            or "Category-aware goalie review unavailable."
        )
        return

    st.write("Assessment:", review["decision"])

    st.caption(
        "Daily snapshot: "
        + review["snapshot_generated_at"]
    )

    if not review["daily_fresh"]:
        st.warning(
            "Cached goalie analysis is stale or incomplete. "
            "Verify live starters and game locks before acting."
        )

    best = review.get("best_combination")

    if best:
        first, second, third, fourth = st.columns(4)

        first.metric(
            "Expected roto gain",
            f"{best['expected_roto_gain']:+.3f}",
        )

        second.metric(
            "Expected wins",
            f"{best['expected_wins']:.3f}",
        )

        third.metric(
            "Expected team GAA",
            f"{best['expected_team_gaa']:.4f}",
        )

        fourth.metric(
            "Expected team SV%",
            f"{best['expected_team_sv']:.4f}",
        )

        st.write(
            "Preferred modeled combination:",
            ", ".join(best["goalies"]) or "No starts",
        )

    st.dataframe(
        review["recommendations"],
        hide_index=True,
        width="stretch",
    )

    if review["unresolved_goalies"]:
        st.warning(
            "Unresolved goalies: "
            + ", ".join(review["unresolved_goalies"])
        )

    st.caption(
        f"Remaining goalie games: {review['remaining_games']} | "
        f"Projected shortfall: {review['projected_shortfall']}"
    )

    st.caption(
        "Advisory only. Verify current starters, "
        "lineup locks and remaining games in Yahoo."
    )

    with st.expander("Detailed combination analysis"):
        st.json(review["best_combination"])
        st.dataframe(
            review["combinations"],
            hide_index=True,
            width="stretch",
        )

    with st.expander("Daily goalie model limitations"):
        for limitation in review["limitations"]:
            st.write("- " + limitation)


def render_gm_action_dashboard(target_date):
    st.header("GM Action Center")

    st.caption(
        "Consolidated daily decisions, roster strategy "
        "and championship intelligence."
    )

    try:
        result = load_action_center(str(target_date))

    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        RuntimeError,
    ) as exc:
        st.error(f"Action Center unavailable: {exc}")
        return

    counts = result["action_counts"]

    first, second, third, fourth = st.columns(4)

    first.metric(
        "Verify now",
        counts["VERIFY NOW"],
    )

    second.metric(
        "Lineup reviews",
        counts["LINEUP REVIEW"],
    )

    third.metric(
        "Roster / trade reviews",
        counts["ROSTER REVIEW"] + counts["TRADE REVIEW"],
    )

    fourth.metric(
        "Blocked",
        counts["BLOCKED"],
    )

    st.info(
        "ROSTER DECISION: " + result["roster_decision"]
    )

    if result["evidence_status"] != "AVAILABLE":
        st.warning(
            "Some evidence is stale, incomplete or "
            "unavailable. Verify before acting."
        )

    tabs = st.tabs([
        "Today's Actions",
        "Roster & Trade Strategy",
        "Championship Outlook",
        "Data Health",
        "Review with ChatGPT",
    ])

    actions = result["actions"]

    with tabs[0]:
        urgent = [
            row for row in actions
            if row["priority"] <= 2
        ]

        if urgent:
            for action in urgent:
                render_action(action)
        else:
            st.info(
                "No urgent action identified "
                "by available evidence."
            )

        render_daily_goalies(result)

        with st.expander("Monitoring and hold decisions"):
            for action in actions:
                if action["classification"] in (
                    "MONITOR", "HOLD"
                ):
                    render_action(action)

    with tabs[1]:
        reviews = [
            row for row in actions
            if row["classification"] in (
                "ROSTER REVIEW",
                "TRADE REVIEW",
                "RESEARCH",
            )
        ]

        if not reviews:
            st.info("No review opportunities identified.")

        for action in reviews:
            render_action(action)

        with st.expander("Roster hold decisions"):
            for action in actions:
                if (
                    row_is_roster_source(action)
                    and action["classification"] == "HOLD"
                ):
                    render_action(action)

    with tabs[2]:
        render_championship(result)

    with tabs[3]:
        render_health(result)

        from dashboard.api_dashboard import render_api_health

        st.divider()
        render_api_health()

        from dashboard.api_budget_dashboard import render_api_budgets

        st.divider()
        render_api_budgets()


    with tabs[4]:
        report = build_review_report(result)

        st.text_area(
            "Copy consolidated report into ChatGPT",
            value=report,
            height=350,
            key=f"gm_review_{target_date}",
            disabled=True,
        )

        st.download_button(
            "Download consolidated review",
            data=report,
            file_name=f"gm_review_{target_date}.md",
            mime="text/markdown",
        )

    st.caption(
        "Read-only analysis. "
        "All Yahoo changes remain manual."
    )


def row_is_roster_source(action):
    return action["source"] in (
        "Sustainable waivers",
        "Trade intelligence",
        "IR intelligence",
        "Championship goalies",
        "Goalie recovery",
    )


if __name__ == "__main__":
    from datetime import datetime
    from zoneinfo import ZoneInfo

    st.set_page_config(
        page_title="GM Action Center",
        layout="wide",
    )

    target_date = st.date_input(
        "Recommendation date",
        value=datetime.now(
            ZoneInfo("America/Toronto")
        ).date(),
    )

    render_gm_action_dashboard(str(target_date))
