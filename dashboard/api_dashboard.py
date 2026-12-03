"""Local API usage and provider health dashboard."""

import streamlit as st

from infrastructure.api_monitor import (
    usage_summary,
    recent_requests,
    daily_history,
)


def render_api_health():
    st.subheader("API Usage & Provider Health")

    try:
        summary = usage_summary()
        recent = recent_requests(25)
        history = daily_history(7)

    except Exception as exc:
        st.warning(
            "Local API telemetry unavailable: "
            + type(exc).__name__
        )
        return

    st.caption(
        f"Usage date: {summary['date']} "
        "| America/Toronto"
    )

    first, second, third, fourth = st.columns(4)

    first.metric(
        "Logical API calls",
        summary["total_calls"],
    )

    second.metric(
        "Successful",
        summary["successful_calls"],
    )

    third.metric(
        "Failed",
        summary["failed_calls"],
    )

    fourth.metric(
        "HTTP 429",
        summary["rate_limited_calls"],
    )

    if not summary["monitoring_initialized"]:
        st.info(
            "API monitoring is ready. "
            "No monitored requests have been recorded."
        )
        return

    if summary["rate_limited_calls"]:
        st.warning(
            "Rate limiting detected. "
            "Avoid unnecessary repeated refreshes."
        )

    if summary["unknown_outcomes"]:
        st.warning(
            f"{summary['unknown_outcomes']} calls "
            "have unknown outcomes."
        )

    if summary["providers"]:
        st.markdown("**Provider usage today**")

        st.dataframe(
            summary["providers"],
            hide_index=True,
            width="stretch",
        )

    if history:
        st.markdown("**Seven-day request history**")

        import pandas as pd

        frame = pd.DataFrame(history)

        chart = frame.pivot_table(
            index="local_date",
            columns="provider",
            values="calls",
            aggfunc="sum",
            fill_value=0,
        )

        st.bar_chart(chart)

    with st.expander("Recent monitored requests"):
        if recent:
            st.dataframe(
                recent,
                hide_index=True,
                width="stretch",
            )
        else:
            st.info("No recorded requests.")

    st.caption(
        "Counts represent logical client calls, "
        "not necessarily individual HTTP retry attempts. "
        "Provider coverage is still being expanded."
    )

    st.caption(
        "Request URLs, headers, credentials and "
        "response bodies are not recorded."
    )
