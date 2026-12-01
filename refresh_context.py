"""Refresh correlation context for API telemetry."""

import os

from contextlib import contextmanager


ENV_KEY = "FANTASY_GM_REFRESH_ID"


def current_refresh_id():
    return os.environ.get(ENV_KEY)


@contextmanager
def refresh_context(refresh_id):
    if (
        not isinstance(refresh_id, str)
        or not refresh_id
        or len(refresh_id) > 100
        or not all(
            char.isalnum() or char in "-_"
            for char in refresh_id
        )
    ):
        raise ValueError("Invalid refresh correlation ID.")

    previous = os.environ.get(ENV_KEY)

    os.environ[ENV_KEY] = refresh_id

    try:
        yield refresh_id

    finally:
        if previous is None:
            os.environ.pop(ENV_KEY, None)
        else:
            os.environ[ENV_KEY] = previous
