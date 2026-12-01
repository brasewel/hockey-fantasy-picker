"""Configurable API protection for monitored provider calls."""

import os

from api_budget import reserve, observe_response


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

    return reserve(provider)


def after_response(provider, response):
    if not enabled():
        return None

    if response is None:
        return None

    return observe_response(provider, response)
