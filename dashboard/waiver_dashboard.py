"""Read-only Streamlit dashboard for sustainable waiver intelligence."""

import json
from pathlib import Path

import streamlit as st

from analysis.waivers.sustainable_waivers import (
    fingerprints as waiver_fingerprints,
)

from analysis.waivers.waiver_watchlist import (
    fingerprints as watchlist_fingerprints,
)

from infrastructure.trade_refresh import load_valid_trade_analysis


DATA_DIR = Path(__file__).resolve().parents[1] / "data"


def read_json(filename):
    return json.loads(
        (DATA_DIR / filename).read_text()
    )


def load_waiver_dashboard():
    from infrastructure.waiver_refresh import load_valid_waiver_analysis

    return load_valid_waiver_analysis()


def render_discovery(watchlist):
    st.subheader("Waiver Discovery")

    st.caption(
        "Current projected production and schedule "
        "opportunities. This is not transaction approval."
    )

    rows = []

    for index, player in enumerate(
        watchlist["watchlist"], 1
    ):
        rows.append({
            "Rank": index,
            "Player": player["name"],
            "Positions": ", ".join(
                player["positions"]
            ),
            "Season GP": player["season_games"],
            "Utility": round(
                player["projected_per_game_utility"], 3
            ),
            "Next 7 days":
                player["games_next_7_days"],
            "Next 14 days":
                player["games_next_14_days"],
            "Historical evidence":
                player["historical_confidence"],
        })

    if rows:
        st.dataframe(
            rows,
            width="stretch",
            hide_index=True,
        )
    else:
        st.info("No eligible discovery candidates.")


def render_sustainable(watchlist):
    st.subheader("Sustainable Waiver Rankings")

    st.caption(
        "Ranked by minimum category utility across "
        "three historical valuation models."
    )

    rows = []

    for index, player in enumerate(
        watchlist["sustainable_rankings"], 1
    ):
        profile = player["sustainable_profile"]

        rows.append({
            "Rank": index,
            "Player": player["name"],
            "Balanced utility":
                profile["balanced_utility"],
            "Minimum utility":
                profile["minimum_utility"],
            "Maximum utility":
                profile["maximum_utility"],
            "Model spread":
                profile["model_spread"],
            "Historical evidence":
                profile["confidence"],
        })

    if rows:
        st.dataframe(
            rows,
            width="stretch",
            hide_index=True,
        )
    else:
        st.info(
            "No candidates with sufficient "
            "historical evidence."
        )

    st.caption(
        "Negative utility is relative to the "
        "comparison baseline. Discovery and sustainable "
        "utility scores use different scales."
    )

    for player in watchlist["sustainable_rankings"]:
        with st.expander(
            f"{player['name']} - valuation details"
        ):
            models = player[
                "sustainable_profile"
            ]["models"]

            st.dataframe(
                [
                    {
                        "Model": name,
                        "Category utility":
                            model["category_utility"],
                        "General value":
                            model["general_value"],
                        **model["rates"],
                    }
                    for name, model in models.items()
                ],
                width="stretch",
                hide_index=True,
            )


def render_protection(waivers):
    st.subheader("Roster Protection")

    st.dataframe(
        [
            {
                "Player": player["name"],
                "Protection": "; ".join(
                    player["reasons"]
                ),
            }
            for player in waivers["protected_players"]
        ],
        width="stretch",
        hide_index=True,
    )

    st.caption(
        "Players outside this list are not "
        "automatically considered droppable."
    )

    with st.expander("Sustainable roster valuations"):
        st.dataframe(
            waivers["roster_values"],
            width="stretch",
            hide_index=True,
        )


def render_transactions(waivers):
    st.subheader("Permanent Upgrade Review")

    candidates = waivers["priority_candidates"]

    if not candidates:
        st.info(
            "No permanent roster upgrades passed "
            "all existing safeguards."
        )

    for candidate in candidates:
        st.markdown(
            f"**ADD {candidate['add']} / "
            f"DROP {candidate['drop']}**"
        )

        st.warning(
            "Manual review required. "
            "Verify live Yahoo eligibility."
        )

        first, second, third = st.columns(3)

        first.metric(
            "Models passed",
            candidate["models_passed"],
        )

        second.metric(
            "Minimum value ratio",
            f"{candidate['minimum_value_ratio']:.3f}",
        )

        third.metric(
            "Minimum utility gain",
            f"{candidate['minimum_category_gain']:+.3f}",
        )

    with st.expander("Transaction decision summary"):
        st.dataframe(
            [
                {
                    "Decision": decision,
                    "Count": count,
                }
                for decision, count
                in waivers["decision_counts"].items()
            ],
            width="stretch",
            hide_index=True,
        )

    with st.expander("All evaluated transactions"):
        st.dataframe(
            [
                {
                    "Add": row["add"],
                    "Drop": row["drop"],
                    "Decision": row["decision"],
                    "Original decision":
                        row["original_decision"],
                    "Reasons": "; ".join(
                        row["historical_reasons"]
                    ),
                }
                for row in waivers["all_candidates"]
            ],
            width="stretch",
            hide_index=True,
        )


def render_history(watchlist):
    st.subheader("Historical Data Coverage")

    history = read_json(
        "historical_intelligence.json"
    )

    st.metric(
        "Cached historical players",
        len(history["players"]),
    )

    targets = watchlist[
        "historical_collection_targets"
    ]

    if targets:
        st.dataframe(
            targets,
            width="stretch",
            hide_index=True,
        )

        st.caption(
            "Optional research targets. Additional "
            "historical collection is not required "
            "for daily analysis."
        )
    else:
        st.write(
            "No additional collection targets."
        )

    st.caption(
        "Historical collection is explicitly triggered "
        "and never performed by Quick Refresh."
    )


def render_waiver_dashboard():
    st.header("Sustainable Roster Intelligence")

    st.caption(
        "Historical valuation, waiver discovery "
        "and permanent roster safeguards."
    )

    try:
        waivers, watchlist = load_waiver_dashboard()

    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        RuntimeError,
    ) as exc:
        st.warning(
            f"Waiver intelligence unavailable: {exc}"
        )

        st.write(
            "Keep your current roster until "
            "analysis has been rebuilt."
        )

        st.info(
            "Use Analyze Cached Data in the sidebar "
            "to rebuild sustainable roster intelligence."
        )

        return

    first, second, third, fourth = st.columns(4)

    first.metric(
        "Protected skaters",
        f"{len(waivers['protected_players'])}/"
        f"{len(waivers['roster_values'])}",
    )

    second.metric(
        "Transactions evaluated",
        waivers["candidates_evaluated"],
    )

    third.metric(
        "Waiver candidates",
        watchlist["eligible_candidates"],
    )

    fourth.metric(
        "Upgrade reviews",
        waivers["decision_counts"].get(
            "PERMANENT UPGRADE REVIEW", 0
        ),
    )

    st.info(
        f"ROSTER DECISION: {waivers['roster_decision']}"
    )

    st.caption(
        f"Analysis date: {waivers['date']} | "
        f"Season caps enforced: "
        f"{waivers['caps_enforced']}"
    )

    st.warning(
        "Cached player availability must be verified "
        "before considering any Yahoo transaction."
    )

    tabs = st.tabs([
        "Sustainable Rankings",
        "Player Discovery",
        "Roster Protection",
        "Transaction Review",
        "Historical Coverage",
    ])

    with tabs[0]:
        render_sustainable(watchlist)

    with tabs[1]:
        render_discovery(watchlist)

    with tabs[2]:
        render_protection(waivers)

    with tabs[3]:
        render_transactions(waivers)

    with tabs[4]:
        render_history(watchlist)

    with st.expander("Model limitations"):
        for limitation in dict.fromkeys(
            waivers.get("limitations", [])
            + watchlist.get("limitations", [])
        ):
            st.write(f"- {limitation}")

    st.caption(
        "Read-only analysis. "
        "No automatic Yahoo transactions."
    )


if __name__ == "__main__":
    st.set_page_config(
        page_title="Sustainable Roster Intelligence",
        layout="wide",
    )

    render_waiver_dashboard()
