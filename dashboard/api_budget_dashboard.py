"""Read-only provider budget dashboard."""

import streamlit as st

from infrastructure.api_budget import summary
from infrastructure.api_protection import enabled


LABELS = {
    "yahoo": "Yahoo Fantasy",
    "yahoo_auth": "Yahoo OAuth",
    "nhl": "NHL",
    "goalie": "Goalie MCP",
}


def render_api_budgets():
    st.subheader("API Request Budgets")

    try:
        active = enabled()
        result = summary()

    except Exception as exc:
        st.error(
            "API budget information unavailable: "
            + type(exc).__name__
        )
        return

    if active:
        st.success("Logical request protection enabled.")
    else:
        st.warning(
            "API protection is disabled. "
            "Limits are displayed for planning only."
        )

    st.caption(
        f"Budget date: {result['date']} "
        "| America/Toronto"
    )

    for row in result["providers"]:
        name = LABELS.get(
            row["provider"], row["provider"]
        )

        limit = row["limit"]
        reserved = row["reserved"]

        st.markdown(f"**{name}**")

        fraction = (
            min(1.0, reserved / limit)
            if limit > 0 else 1.0
        )

        st.progress(
            fraction,
            text=f"{reserved} / {limit} reserved",
        )

        st.caption(
            f"{row['remaining']} reservations remaining"
        )

        if row["cooldown_active"]:
            st.warning(
                "Provider cooldown active until "
                + row["cooldown_until"]
            )

        elif row["remaining"] == 0:
            st.warning("Daily request budget exhausted.")

        else:
            st.caption("No active provider cooldown.")

    st.caption(
        "Budgets count logical reservations after "
        "enforcement is enabled. Historical requests "
        "and internal HTTP retries are not included."
    )

    st.caption(
        "Application safety limits, not official "
        "provider quotas."
    )
