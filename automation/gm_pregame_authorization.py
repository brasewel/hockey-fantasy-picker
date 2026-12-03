"""Execution-time authorization for pre-game refreshes."""

from datetime import datetime
from zoneinfo import ZoneInfo

import automation.goalie_refresh_history as history

from infrastructure.api_emergency_guard import ensure_available
from automation.gm_pregame import inspect_locked


EASTERN = ZoneInfo("America/Toronto")


class PreGameSkipped(RuntimeError):
    """A scheduled refresh is no longer necessary."""


class PreGameBlocked(RuntimeError):
    """Required execution evidence is unavailable."""


class PreGameAuthorization:

    def __init__(self, target_date):
        self.target_date = target_date
        self.candidates = []
        self.reservation = None

    def eligible_candidates(self):
        now = datetime.now(EASTERN)

        if now.date().isoformat() != self.target_date:
            raise PreGameSkipped("DATE_CHANGED")

        ensure_available()

        inspection = inspect_locked(now)

        if inspection["decision"] == "BLOCK":
            raise PreGameBlocked(
                inspection["reason"]
            )

        if inspection["decision"] != "REFRESH":
            raise PreGameSkipped(
                inspection["reason"]
            )

        candidates = []

        for row in inspection["candidates"]:
            if row.get(
                "authoritative_game_time"
            ) is not True:
                continue

            if row.get("nhl_game_id") is None:
                continue

            identity = history.verification_identity(row)

            if identity.startswith("nhl:"):
                candidates.append(row)

        if not candidates:
            raise PreGameBlocked(
                "AUTHORITATIVE_GAME_EVIDENCE_REQUIRED"
            )

        return candidates

    def preflight(self):
        self.candidates = self.eligible_candidates()

    def authorize(self):
        # Recheck again after cooldown reservation.
        self.candidates = self.eligible_candidates()

        reservation = history.reserve(
            self.target_date,
            self.candidates,
            now=datetime.now(EASTERN),
        )

        if not reservation["allowed"]:
            raise PreGameSkipped(
                reservation["reason"]
            )

        self.reservation = reservation

    @property
    def attempt_id(self):
        if self.reservation is None:
            return None

        return self.reservation["attempt_id"]