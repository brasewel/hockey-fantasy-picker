"""Configurable API protection for monitored provider calls."""

import os
import sqlite3
import sys

from infrastructure.api_budget import reserve, observe_response

from infrastructure.api_emergency_guard import (
    ensure_available,
    activate,
)


ENV_KEY = "FANTASY_GM_API_PROTECTION"


def enabled():
    value = os.environ.get(
        ENV_KEY, "0"
    ).strip().lower()

    if value in ("1", "true", "yes"):
        return True

    if value in ("0", "false", "no"):
        return False

    raise ValueError(
        "Invalid API protection configuration."
    )


def before_request(provider):
    if not enabled():
        return None

    ensure_available()

    return reserve(provider)


def after_response(provider, response):
    if not enabled():
        return None

    if response is None:
        return None

    try:
        return observe_response(
            provider,
            response,
        )

    except (
        OSError,
        sqlite3.Error,
        ValueError,
        OverflowError,
    ):
        if getattr(response, "status_code", None) == 429:
            try:
                activate(provider)

            except OSError:
                print(
                    "CRITICAL: Emergency API stop "
                    "could not be persisted.",
                    file=sys.stderr,
                )

        # Preserve the original protection failure.
        raise
