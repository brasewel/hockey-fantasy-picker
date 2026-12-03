"""Read-only Streamlit dashboard for sustainable trade intelligence."""

import json

from pathlib import Path

import streamlit as st

from analysis.trades.trade_intelligence import validate_ownership_source
from analysis.trades.sustainable_valuation import fingerprints
from analysis.trades.sustainable_trade_impact import impact_fingerprints


BASE_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = BASE_DIR / "data"


def read_json(filename):
    return json.loads(
        (DATA_DIR / filename).read_text()
    )


def load_trade_dashboard():
    from infrastructure.trade_refresh import load_valid_trade_analysis

    return load_valid_trade_analysis()


def signed(value, decimals=2):
    return f"{float(value):+.{decimals}f}"


def render_candidate(trade, index):
    st.subheader(
        f"{index}. {trade['offer']} "
        f"for {trade['request']}"
    )

    st.caption(
        f"Trade partner: {trade['partner']}"
    )

    decision = trade["decision"]

    if decision == "PRIORITY MANUAL REVIEW":
        st.info(decision)

    elif decision == "CAUTION - MANUAL REVIEW":
        st.warning(decision)

    else:
        st.write("HOLD")

    first, second, third = st.columns(3)

    first.metric(
        "Average roto gain",
        signed(trade["average_neutral_roto_gain"]),
    )

    second.metric(
        "Championship margin",
        signed(
            trade["average_neutral_margin_change"]
        ),
    )

    third.metric(
        "Historical models passed",
        f"{trade['models_passed']}/3",
    )

    first, second, third = st.columns(3)

    first.metric(
        "Worst normal gain",
        signed(trade["worst_normal_roto_gain"]),
    )

    second.metric(
        "Worst adverse gain",
        signed(trade["worst_adverse_roto_gain"]),
    )

    third.metric(
        "Protected category loss",
        trade["worst_protected_category_loss"],
    )

    st.write(
        "**Historical evidence:**",
        trade["offer_confidence"],
        "/",
        trade["request_confidence"],
    )

    for reason in trade.get("reasons", []):
        st.caption(f"Risk: {reason}")

    with st.expander(
        f"Review all {trade['scenario_count']} scenarios"
    ):
        rows = []

        for scenario in trade["scenarios"]:
            rows.append({
                "Valuation model":
                    scenario["valuation_model"],
                "Competitors":
                    scenario["competitor_assumption"],
                "Production":
                    scenario["production_assumption"],
                "Effective games":
                    scenario["effective_games"],
                "Projected rank":
                    scenario["projected_rank"],
                "Roto gain":
                    scenario["my_roto_gain"],
                "Partner gain":
                    scenario["partner_roto_gain"],
                "Margin change":
                    scenario["margin_change"],
            })

        st.dataframe(
            rows,
            width="stretch",
            hide_index=True,
        )

    st.markdown("**Manual Yahoo instructions**")

    if decision == "HOLD":
        st.write(
            "Keep your current player. "
            "Do not submit this trade."
        )
    else:
        st.write(
            f"Investigate offering {trade['offer']} "
            f"to {trade['partner']} in exchange for "
            f"{trade['request']}."
        )

        st.caption(
            "Review current ownership, injury status, "
            "deployment and eligibility before "
            "considering an offer. Do not submit "
            "automatically."
        )

    st.divider()


def render_roster_values(valuation):
    rows = []

    for index, player in enumerate(
        valuation["roster_values"], 1
    ):
        rows.append({
            "Rank": index,
            "Player": player["name"],
            "Original value": round(
                player["original_value"], 3
            ),
            "Sustainable value": round(
                player["sustainable_value"], 3
            ),
            "Historical evidence":
                player["confidence"],
        })

    st.dataframe(
        rows,
        width="stretch",
        hide_index=True,
    )

    st.caption(
        "Valuation scores are heuristic. Original and "
        "sustainable scores use different statistical "
        "adjustments and are not directly comparable "
        "as percentage changes in player quality."
    )


def render_historical_models(valuation):
    rows = []

    for trade in valuation["results"]:
        for name, model in trade["models"].items():
            rows.append({
                "Offer": trade["offer"],
                "Request": trade["request"],
                "Model": name,
                "Fairness": model["fair_value_ratio"],
                "Your utility":
                    model["my_utility_gain"],
                "Partner utility":
                    model["partner_utility_gain"],
                "Passed": model["passed"],
            })

    st.dataframe(
        rows,
        width="stretch",
        hide_index=True,
    )


def render_rejected_trades(valuation, impact):
    rejected = []

    for trade in valuation["results"]:
        if trade["decision"] != "HOLD":
            continue

        rejected.append({
            "Offer": trade["offer"],
            "Request": trade["request"],
            "Rejected at": "Historical valuation",
            "Models passed": trade["models_passed"],
            "Reason": "; ".join(
                trade.get("reasons", [])
            ),
        })

    for trade in impact["results"]:
        if trade["decision"] != "HOLD":
            continue

        rejected.append({
            "Offer": trade["offer"],
            "Request": trade["request"],
            "Rejected at": "Championship simulation",
            "Models passed": trade["models_passed"],
            "Reason": "; ".join(
                trade.get("reasons", [])
            ),
        })

    if rejected:
        st.dataframe(
            rejected,
            width="stretch",
            hide_index=True,
        )
    else:
        st.write("No rejected candidates.")


def render_trade_dashboard():
    st.header("Trade Intelligence")

    st.caption(
        "Sustainable player valuation, historical "
        "safeguards and championship impact."
    )

    try:
        screening, valuation, impact = (
            load_trade_dashboard()
        )

    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        RuntimeError,
    ) as exc:
        st.warning(
            f"Trade analysis unavailable: {exc}"
        )

        st.write(
            "Keep your current roster until "
            "trade analysis has been rebuilt."
        )

        st.info(
            "Use Analyze Cached Data in the sidebar "
            "to rebuild trade recommendations."
        )

        st.caption(
            "These commands use cached data. "
            "Historical collection is separate."
        )

        return

    candidates = [
        trade for trade in impact["results"]
        if trade["decision"] != "HOLD"
    ]

    first, second, third, fourth = st.columns(4)

    first.metric(
        "Trades screened",
        screening["trades_evaluated"],
    )

    second.metric(
        "Review candidates",
        len(candidates),
    )

    third.metric(
        "Championship scenarios",
        impact["scenario_count"],
    )

    fourth.metric(
        "Rejected candidates",
        valuation["trades_evaluated"]
        - len(candidates),
    )

    st.info(
        "ROSTER ACTION: HOLD — all proposed trades "
        "require manual review and approval."
    )

    st.caption(
        f"Forecast snapshot: {impact['snapshot_date']}"
        f" | Generated: {impact['generated_at']}"
    )

    st.warning(
        "Analysis uses cached ownership and season "
        "statistics. Current player availability and "
        "games tracker consistency must be verified "
        "before acting."
    )

    if candidates:
        st.subheader("Trade opportunities")

        if len(candidates) > 1:
            st.caption(
                "Candidates involving the same outgoing "
                "player are alternatives, not a sequence "
                "of transactions."
            )

        for index, trade in enumerate(
            candidates, 1
        ):
            render_candidate(trade, index)

    else:
        st.write(
            "No trades passed the sustainable "
            "championship screening."
        )

    with st.expander(
        "Sustainable roster valuations"
    ):
        render_roster_values(valuation)

    with st.expander(
        "Historical valuation models"
    ):
        render_historical_models(valuation)

    with st.expander(
        "Rejected trades and explanations"
    ):
        render_rejected_trades(
            valuation, impact
        )

    with st.expander(
        "Model assumptions and limitations"
    ):
        for limitation in dict.fromkeys(
            valuation.get("limitations", [])
            + impact.get("limitations", [])
        ):
            st.write(f"- {limitation}")

    st.caption(
        "Read-only analysis. "
        "No Yahoo transactions performed."
    )


if __name__ == "__main__":
    st.set_page_config(
        page_title="Fantasy Hockey GM - Trade Intelligence",
        layout="wide",
    )

    render_trade_dashboard()
