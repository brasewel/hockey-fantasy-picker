"""Read-only Streamlit dashboard for sustainable IR intelligence."""

import json
from pathlib import Path

import streamlit as st

from analysis.injuries.ir_intelligence import fingerprints
from infrastructure.trade_refresh import load_valid_trade_analysis


DATA_DIR = Path(__file__).resolve().parents[1] / "data"


def read_json(filename):
    return json.loads(
        (DATA_DIR / filename).read_text()
    )


def load_ir_dashboard(target_date=None):
    from infrastructure.ir_refresh import load_valid_ir_analysis

    if target_date is None:
        target_date = read_json(
            "guarded_transactions.json"
        )["date"]

    return load_valid_ir_analysis(target_date)


def render_sustainable(result):
    st.subheader("Sustainable IR Rankings")

    st.caption(
        "Historical valuation estimates production "
        "when healthy, not recovery probability."
    )

    rows = []

    for index, player in enumerate(
        result["sustainable_rankings"], 1
    ):
        profile = player["sustainable_profile"]

        rows.append({
            "Rank": index,
            "Player": player["name"],
            "Positions": ", ".join(
                player["positions"]
            ),
            "Balanced utility":
                profile["balanced_utility"],
            "Minimum utility":
                profile["minimum_utility"],
            "Historical evidence":
                profile["confidence"],
            "Decision": player["decision"],
        })

    if rows:
        st.dataframe(
            rows,
            width="stretch",
            hide_index=True,
        )
    else:
        st.info(
            "No historically supported IR candidates."
        )

    for player in result["sustainable_rankings"]:
        with st.expander(
            f"{player['name']} - valuation details"
        ):
            profile = player["sustainable_profile"]

            st.dataframe(
                [
                    {
                        "Model": name,
                        "Utility":
                            model["category_utility"],
                        **model["rates"],
                    }
                    for name, model
                    in profile["models"].items()
                ],
                width="stretch",
                hide_index=True,
            )

            for reason in player["reasons"]:
                st.caption(reason)


def render_research(result):
    st.subheader("Injured Player Research")

    st.caption(
        "Current production adjusted for sample size. "
        "This ranking is not transaction approval."
    )

    st.dataframe(
        [
            {
                "Rank": index,
                "Player": player["name"],
                "Positions": ", ".join(
                    player["positions"]
                ),
                "Status": player["status"],
                "Season GP": player["season_games"],
                "Research score":
                    player["research_score"],
                "Historical confidence":
                    player["sustainable_profile"][
                        "confidence"
                    ],
                "Decision": player["decision"],
            }
            for index, player in enumerate(
                result["research_rankings"], 1
            )
        ],
        width="stretch",
        hide_index=True,
    )


def render_activation(result):
    st.subheader("Acquisition and Activation Planning")

    occupancy = result["occupancy"]
    plan = result["activation_plan"]

    first, second = st.columns(2)

    first.metric(
        "Active roster vacancies",
        occupancy["active_vacancies"],
    )

    second.metric(
        "Available IR slots",
        occupancy["available_slots"],
    )

    if not occupancy["direct_to_ir_verified"]:
        st.warning(
            "Direct-to-IR acquisition has not been "
            "verified. Do not assume an injured player "
            "can be acquired without a roster vacancy."
        )

    if plan is None:
        st.info("No available IR slot.")
        return

    first, second = st.columns(2)

    first.metric(
        "Vacancies needed for stash activation",
        plan["space_needed_for_stash_activation"],
    )

    second.metric(
        "Vacancies needed if all IR players return",
        plan["space_needed_if_all_ir_players_return"],
    )

    if plan[
        "space_needed_if_all_ir_players_return"
    ] > 0:
        st.warning(
            "Future activation creates a roster "
            "capacity conflict."
        )

    st.markdown("**Potential resolution options**")

    st.write(
        "- Use an existing roster vacancy if available.\n"
        "- Review sustainable roster upgrades.\n"
        "- Explore a trade that creates roster space.\n"
        "- Release the speculative stash if necessary."
    )

    st.info(
        "No protected-player drop is authorized."
    )


def render_goalies(result):
    st.subheader("Injured Goalie Opportunities")

    if result["injured_goalies"]:
        st.dataframe(
            result["injured_goalies"],
            width="stretch",
            hide_index=True,
        )
    else:
        st.info("No eligible injured goalie candidates.")

    st.caption(
        "Goalies require separate workload, "
        "win-rate and ratio-category evaluation."
    )


def render_history(result):
    st.subheader("Historical Research Coverage")

    history = read_json(
        "historical_intelligence.json"
    )

    first, second = st.columns(2)

    first.metric(
        "Cached historical players",
        len(history["players"]),
    )

    targets = result[
        "historical_collection_targets"
    ]

    second.metric(
        "Pending IR research targets",
        len(targets),
    )

    if targets:
        st.dataframe(
            targets,
            width="stretch",
            hide_index=True,
        )
    else:
        st.success(
            "Current IR historical research "
            "cohort is complete."
        )

    st.caption(
        "Historical collection is separate from "
        "daily refresh and requires explicit action."
    )


def render_ir_dashboard(target_date=None):
    st.header("IR Stash Intelligence")

    st.caption(
        "Sustainable injured-player valuation, "
        "roster capacity and activation safeguards."
    )

    try:
        result = load_ir_dashboard(target_date)

    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        RuntimeError,
    ) as exc:
        st.warning(
            f"IR intelligence unavailable: {exc}"
        )

        st.info(
            "Keep your current roster until "
            "IR intelligence is validated."
        )

        st.info(
            "Use Analyze Cached Data in the sidebar "
            "to rebuild IR intelligence. If the daily "
            "roster snapshot is missing, use Quick "
            "Refresh & Analyze."
        )

        return

    occupancy = result["occupancy"]

    first, second, third, fourth = st.columns(4)

    first.metric(
        "IR occupancy",
        f"{occupancy['ir_occupied']}/"
        f"{occupancy['ir_capacity']}",
    )

    second.metric(
        "Active roster",
        f"{occupancy['active_occupied']}/"
        f"{occupancy['active_capacity']}",
    )

    third.metric(
        "Candidates evaluated",
        result["candidates_evaluated"],
    )

    fourth.metric(
        "Sustainable candidates",
        len(result["sustainable_rankings"]),
    )

    st.info(
        f"ROSTER DECISION: "
        f"{result['roster_decision']}"
    )

    st.caption(
        f"Analysis date: {result['date']} | "
        f"Generated: {result['generated_at']}"
    )

    st.warning(
        "Recovery timelines, live availability and "
        "direct-to-IR acquisition remain unverified."
    )

    freshness = result["daily_freshness"]

    st.caption(
        f"Daily roster snapshot: "
        f"{freshness['generated_at']} | "
        f"Age: {freshness['age_hours']:.1f} hours | "
        f"Refresh quality: "
        f"{freshness['refresh_quality']}"
    )

    if freshness["age_hours"] > 12:
        st.warning(
            "Daily roster snapshot is over 12 hours old. "
            "Verify current occupancy and availability."
        )

    if freshness["refresh_quality"] != "COMPLETE":
        st.caption(
            "Daily snapshot quality is not COMPLETE. "
            "Review provider warnings before acting."
        )

    rankings = result["sustainable_rankings"]

    if rankings and occupancy["available_slots"] > 0:
        preferred = rankings[0]

        st.markdown(
            "**Preferred research candidate:** "
            f"{preferred['name']}"
        )

        st.caption(
            "Research priority only. "
            "No acquisition is authorized."
        )

    tabs = st.tabs([
        "Sustainable Rankings",
        "Player Research",
        "Activation Planning",
        "Injured Goalies",
        "Historical Coverage",
    ])

    with tabs[0]:
        render_sustainable(result)

    with tabs[1]:
        render_research(result)

    with tabs[2]:
        render_activation(result)

    with tabs[3]:
        render_goalies(result)

    with tabs[4]:
        render_history(result)

    with st.expander("Model limitations"):
        for limitation in result["limitations"]:
            st.write(f"- {limitation}")

    st.caption(
        "Read-only analysis. "
        "No automatic Yahoo transactions."
    )


if __name__ == "__main__":
    st.set_page_config(
        page_title="IR Stash Intelligence",
        layout="wide",
    )

    render_ir_dashboard()
