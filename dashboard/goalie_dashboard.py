"""Read-only Championship Goalie Intelligence dashboard."""

import streamlit as st

from infrastructure.goalie_refresh import load_valid_goalie_analysis


def render_overview(result):
    season = result["season"]
    workload = result["workload"]

    first, second, third, fourth = st.columns(4)

    first.metric(
        "Goalie games used",
        f"{season['played']}/{season['limit']}",
    )

    second.metric(
        "Projected season games",
        f"{season['projected_games']:.0f}",
    )

    third.metric(
        "Projected unused games",
        f"{max(0, season['limit'] - season['projected_games']):.0f}",
    )

    fourth.metric(
        "Expected starts - 14 days",
        f"{workload['expected_usable_starts']:.2f}",
    )

    st.progress(
        min(
            1.0,
            season["played"] / season["limit"],
        )
    )

    st.info(
        f"ROSTER DECISION: "
        f"{result['roster_decision']}"
    )

    st.caption(
        "Unused games represent available capacity, "
        "not an obligation to start weaker goalies."
    )


def render_thresholds(result):
    st.subheader("Championship Category Thresholds")

    labels = {
        "wins": "Wins",
        "gaa": "Goals Against Average",
        "save_percentage": "Save Percentage",
        "shutouts": "Shutouts",
    }

    rows = []

    for category, threshold in (
        result["thresholds"].items()
    ):
        ahead = threshold["next_ahead"]
        behind = threshold["next_behind"]

        rows.append({
            "Category": labels.get(
                category, category
            ),
            "Projected value": round(
                threshold["value"], 6
            ),
            "Roto points": threshold["roto_points"],
            "Next team ahead": (
                ahead["team"] if ahead else None
            ),
            "Improvement threshold": (
                round(ahead["value"], 6)
                if ahead else None
            ),
            "Next team behind": (
                behind["team"] if behind else None
            ),
            "Downside buffer": (
                round(abs(behind["difference"]), 6)
                if behind else None
            ),
            "Tied teams": len(
                threshold["tied_teams"]
            ),
        })

    st.dataframe(
        rows,
        width="stretch",
        hide_index=True,
    )

    gaa = result["thresholds"].get("gaa", {})
    behind = gaa.get("next_behind")

    if gaa.get("tied_teams"):
        st.warning(
            "Projected GAA is tied with another team."
        )

    elif behind:
        buffer = abs(behind["difference"])

        if buffer <= 0.05:
            st.warning(
                f"Narrow GAA protection buffer: "
                f"{buffer:.3f}. "
                f"Closest trailing team: "
                f"{behind['team']}."
            )

    st.caption(
        "Thresholds are conditional season forecasts. "
        "Competitor performance can change."
    )


def render_workload(result):
    st.subheader("Rotation and Schedule Utilization")

    workload = result["workload"]

    first, second, third = st.columns(3)

    first.metric(
        "Available starts",
        f"{workload['expected_available_starts']:.2f}",
    )

    second.metric(
        "Usable starts",
        f"{workload['expected_usable_starts']:.2f}",
    )

    third.metric(
        "Schedule congestion losses",
        f"{workload['expected_daily_slot_losses']:.2f}",
    )

    allocated = result["championship"][
        "baselines"
    ]["balanced"]["allocation"]["player_starts"]

    rows = []

    for goalie in result["rotation"]:
        key = goalie["player_key"]

        rows.append({
            "Goalie": goalie["name"],
            "Status": goalie["status"],
            "Individual starts":
                goalie["estimated_starts_next_14"],
            "Allocated starts": round(
                allocated.get(key, 0), 4
            ),
        })

    st.dataframe(
        rows,
        width="stretch",
        hide_index=True,
    )

    st.markdown("**Daily schedule capacity**")

    st.dataframe(
        workload["daily_results"],
        width="stretch",
        hide_index=True,
    )

    st.caption(
        "Starter probabilities are workload estimates, "
        "not confirmed NHL starting assignments."
    )


def render_acquisitions(result):
    st.subheader("Goalie Acquisition Stress Testing")

    stress = result["stress"]
    candidates = stress["transactions"]

    positive = sum(
        row["positive_scenarios"]
        for row in candidates
    )

    negative = sum(
        row["negative_scenarios"]
        for row in candidates
    )

    neutral = (
        stress["scenario_count"]
        - positive
        - negative
    )

    first, second, third = st.columns(3)

    first.metric(
        "Candidates evaluated",
        len(candidates),
    )

    second.metric(
        "Sensitivity scenarios",
        stress["scenario_count"],
    )

    third.metric(
        "Positive margin scenarios",
        positive,
    )

    st.dataframe(
        [
            {"Outcome": "Positive", "Scenarios": positive},
            {"Outcome": "Neutral", "Scenarios": neutral},
            {"Outcome": "Negative", "Scenarios": negative},
        ],
        width="stretch",
        hide_index=True,
    )

    if not candidates:
        st.info(
            "No complete acquisition scenarios available."
        )

    else:
        st.dataframe(
            [
                {
                    "Add": row["add"],
                    "Drop": row["drop"],
                    "Confidence": row["confidence"],
                    "Neutral roto gain":
                        row["average_neutral_roto_gain"],
                    "Worst margin change":
                        row["worst_margin_change"],
                    "Best margin change":
                        row["best_margin_change"],
                    "Ratio points at risk":
                        row["worst_ratio_point_loss"],
                    "Negative scenarios":
                        row["negative_scenarios"],
                    "Decision": row["decision"],
                }
                for row in candidates
            ],
            width="stretch",
            hide_index=True,
        )

        selected = st.selectbox(
            "Inspect acquisition scenarios",
            options=list(range(len(candidates))),
            format_func=lambda index: (
                f"{candidates[index]['add']} / "
                f"{candidates[index]['drop']}"
            ),
            key="championship_goalie_candidate",
        )

        with st.expander("Detailed sensitivity matrix"):
            st.dataframe(
                candidates[selected]["scenarios"],
                width="stretch",
                hide_index=True,
            )

    if stress["excluded"]:
        with st.expander("Excluded candidates"):
            st.dataframe(
                stress["excluded"],
                width="stretch",
                hide_index=True,
            )

    st.caption(
        "Scenario frequencies are not statistical "
        "probabilities. All acquisitions require "
        "manual review."
    )


def render_recovery(result):
    st.subheader("Goalie Recovery and Activation Planning")

    recovery = result["recovery"]

    if recovery["status"] != "AVAILABLE":
        st.info(
            recovery.get(
                "reason",
                "Recovery analysis unavailable.",
            )
        )
        return

    analysis = recovery["analysis"]
    activation = analysis["activation"]

    st.markdown(
        f"**Hypothetical activation:** "
        f"{analysis['incoming']}"
    )

    st.markdown(
        f"**Potential replacement review:** "
        f"{analysis['outgoing']}"
    )

    first, second, third = st.columns(3)

    first.metric(
        "Recovery scenarios",
        analysis["scenario_count"],
    )

    second.metric(
        "Negative margin scenarios",
        analysis["negative_scenarios"],
    )

    third.metric(
        "Active vacancies needed",
        activation[
            "vacancies_needed_without_replacement"
        ],
    )

    st.warning(
        "Recovery dates and starter probabilities "
        "are hypothetical. Do not drop a player "
        "or activate an injured goalie based solely "
        "on these scenarios."
    )

    st.dataframe(
        [
            {
                "Recovery day": row["recovery_day"],
                "Starter probability": (
                    f"{row['starter_probability']:.0%}"
                ),
                "Expected start gain": round(
                    row["average_neutral_start_gain"], 3
                ),
                "Expected win gain": round(
                    row["average_neutral_win_gain"], 3
                ),
                "Worst margin change":
                    row["worst_margin_change"],
                "Ratio points at risk":
                    row["worst_ratio_point_loss"],
            }
            for row in analysis["summary"]
        ],
        width="stretch",
        hide_index=True,
    )

    st.info(analysis["decision"])

    st.caption(
        "Four-goalie rotation: "
        + analysis["four_goalie_rotation"]
    )

    with st.expander("Detailed recovery scenarios"):
        st.dataframe(
            analysis["scenarios"],
            width="stretch",
            hide_index=True,
        )


def render_freshness(result):
    freshness = result["daily_freshness"]

    st.caption(
        f"Analysis date: {result['date']} | "
        f"Season snapshot: {result['snapshot_date']}"
    )

    st.caption(
        f"Analysis generated: {result['generated_at']}"
    )

    st.caption(
        f"Daily roster snapshot: "
        f"{freshness['generated_at']} | "
        f"Age: {freshness['age_hours']:.1f} hours | "
        f"Quality: {freshness['refresh_quality']}"
    )

    if freshness["age_hours"] > 12:
        st.warning(
            "Daily roster snapshot is over 12 hours old. "
            "Verify current roster and starter status."
        )

    if freshness["refresh_quality"] != "COMPLETE":
        st.warning(
            "Daily snapshot quality is not COMPLETE."
        )


def render_goalie_dashboard(target_date):
    st.header("Championship Goalie Intelligence")

    st.caption(
        "Workload, category protection, sustainable "
        "acquisition analysis and recovery planning."
    )

    try:
        result = load_valid_goalie_analysis(
            str(target_date)
        )

    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        RuntimeError,
    ) as exc:
        st.warning(
            f"Goalie intelligence unavailable: {exc}"
        )

        st.info(
            "Use Analyze Cached Data to rebuild "
            "validated analysis."
        )
        return

    render_overview(result)
    render_freshness(result)

    tabs = st.tabs([
        "Category Protection",
        "Rotation & Workload",
        "Acquisition Stress Tests",
        "Recovery Planning",
    ])

    with tabs[0]:
        render_thresholds(result)

    with tabs[1]:
        render_workload(result)

    with tabs[2]:
        render_acquisitions(result)

    with tabs[3]:
        render_recovery(result)

    with st.expander("Model limitations"):
        limitations = set()

        for section in (
            "workload",
            "championship",
            "stress",
        ):
            limitations.update(
                result[section].get(
                    "limitations", []
                )
            )

        recovery = result["recovery"]

        if recovery["status"] == "AVAILABLE":
            limitations.update(
                recovery["analysis"].get(
                    "limitations", []
                )
            )

        for limitation in sorted(limitations):
            st.write(f"- {limitation}")

    st.caption(
        "Read-only analysis. "
        "No automatic Yahoo transactions."
    )


if __name__ == "__main__":
    from datetime import datetime
    from zoneinfo import ZoneInfo

    st.set_page_config(
        page_title="Championship Goalie Intelligence",
        layout="wide",
    )

    target_date = st.date_input(
        "Recommendation date",
        value=datetime.now(
            ZoneInfo("America/Toronto")
        ).date(),
    )

    render_goalie_dashboard(
        str(target_date)
    )
