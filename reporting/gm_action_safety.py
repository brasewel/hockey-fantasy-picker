"""Cross-engine safeguards for consolidated GM recommendations."""

from copy import deepcopy
from datetime import datetime

from reporting.gm_action_center import (
    PRIORITIES,
    snapshot_age_hours,
)


def validate_ownership(payload, team_key):
    if payload["status"] != "PASSED":
        raise ValueError("Ownership validation failed.")

    if payload["errors"] or payload["ownership_conflicts"]:
        raise ValueError("Ownership conflicts detected.")

    ownership = payload["ownership"]

    if len(ownership) != payload["owned_player_count"]:
        raise ValueError("Ownership count mismatch.")

    if team_key not in payload["teams"]:
        raise ValueError("Your team is missing.")

    expected = set(
        payload["teams"][team_key]["player_keys"]
    )

    actual = {
        key for key, row in ownership.items()
        if row["team_key"] == team_key
    }

    if expected != actual:
        raise ValueError("Your roster ownership differs.")

    if len(actual) != payload["my_player_count"]:
        raise ValueError("Your roster count differs.")

    for key, row in ownership.items():
        if row["player_key"] != key:
            raise ValueError("Player identity mismatch.")

        if row["my_player"] != (
            row["team_key"] == team_key
        ):
            raise ValueError("Player ownership flag differs.")

    return ownership


def reconcile_daily_roster(daily, ownership, team_key):
    rows = daily["skaters"] + daily["goalies"]

    keys = [
        row["player_key"]
        for row in rows
    ]

    if not keys:
        raise ValueError("Daily roster is empty.")

    if len(keys) != len(set(keys)):
        raise ValueError("Duplicate daily roster player.")

    expected = {
        key for key, row in ownership.items()
        if row["team_key"] == team_key
    }

    actual = set(keys)

    return {
        "consistent": actual == expected,
        "missing_from_daily": sorted(
            expected - actual
        ),
        "unexpected_in_daily": sorted(
            actual - expected
        ),
        "daily_count": len(actual),
        "ownership_count": len(expected),
    }


def validate_trade(action, ownership, screening, team_key):
    evidence = action["evidence"]

    offer_key = evidence["offer_key"]
    request_key = evidence["request_key"]

    if offer_key == request_key:
        raise ValueError("Identical trade players.")

    outgoing = ownership.get(offer_key)
    incoming = ownership.get(request_key)

    if not outgoing or outgoing["team_key"] != team_key:
        raise ValueError(
            "Outgoing player is not owned by your team."
        )

    if not incoming or incoming["team_key"] == team_key:
        raise ValueError(
            "Incoming player has invalid ownership."
        )

    matches = [
        row for row in screening["trades"]
        if row["offer_key"] == offer_key
        and row["request_key"] == request_key
    ]

    if len(matches) != 1:
        raise ValueError(
            "Trade screening identity cannot be verified."
        )

    original = matches[0]

    if incoming["team_key"] != original["partner_key"]:
        raise ValueError("Trade partner ownership changed.")

    if evidence["partner"] != original["partner"]:
        raise ValueError("Trade partner name differs.")

    if outgoing["name"] != evidence["offer"]:
        raise ValueError("Outgoing player name differs.")

    if incoming["name"] != evidence["request"]:
        raise ValueError("Incoming player name differs.")

    if evidence["offer"] in screening["franchise_players"]:
        raise ValueError("Franchise player trade blocked.")

    return {
        "ownership_verified": True,
        "partner_key": original["partner_key"],
        "live_ownership_verified": False,
    }


def validate_waiver(
    action,
    ownership,
    protected_keys,
    team_key,
    available_keys=None,
):
    evidence = action["evidence"]

    add_key = evidence["add_key"]
    drop_key = evidence["drop_key"]

    if add_key == drop_key:
        raise ValueError("Identical waiver players.")

    outgoing = ownership.get(drop_key)

    if not outgoing or outgoing["team_key"] != team_key:
        raise ValueError(
            "Outgoing player is not owned by your team."
        )

    if drop_key in protected_keys:
        raise ValueError("Protected player drop blocked.")

    if add_key in ownership:
        raise ValueError(
            "Incoming waiver player is already owned."
        )

    if available_keys is None:
        raise ValueError(
            "Explicit waiver availability evidence missing."
        )

    if add_key not in available_keys:
        raise ValueError(
            "Incoming player not in available pool."
        )

    return {
        "ownership_verified": True,
        "cached_availability_verified": True,
        "live_availability_verified": False,
    }


def block_action(action, reason):
    action["original_classification"] = (
        action["classification"]
    )

    action["classification"] = "BLOCKED"
    action["priority"] = PRIORITIES["BLOCKED"]
    action["blocked_reason"] = reason
    action["transaction_authorized"] = False

    return action


def apply_safeguards(
    result,
    ownership_payload,
    daily,
    screening,
    waivers,
    team_key,
    now,
    available_keys=None,
):
    result = deepcopy(result)

    ownership = None
    roster_check = None
    ownership_error = None
    daily_error = None
    daily_fresh = False
    age = None

    try:
        ownership = validate_ownership(
            ownership_payload,
            team_key,
        )

    except (KeyError, TypeError, ValueError) as exc:
        ownership_error = str(exc)

    try:
        if daily is None:
            raise ValueError("Daily snapshot unavailable.")

        if daily["date"] != result["date"]:
            raise ValueError("Daily snapshot date differs.")

        age = snapshot_age_hours(daily, now)

        daily_fresh = (
            age <= 6
            and daily["refresh_quality"] == "COMPLETE"
        )

        if ownership is not None:
            roster_check = reconcile_daily_roster(
                daily,
                ownership,
                team_key,
            )

    except (KeyError, TypeError, ValueError) as exc:
        daily_error = str(exc)

    protected = None

    if waivers is not None:
        try:
            protected = {
                row["player_key"]
                for row in waivers["protected_players"]
            }
        except (KeyError, TypeError):
            protected = None

    for action in result["actions"]:
        action["transaction_authorized"] = False

        if action["classification"] == "BLOCKED":
            continue

        if action["transaction"]:
            try:
                if ownership is None:
                    raise ValueError(
                        ownership_error
                        or "Ownership evidence unavailable."
                    )

                if roster_check is None:
                    raise ValueError(
                        "Daily roster reconciliation unavailable."
                    )

                if not roster_check["consistent"]:
                    raise ValueError(
                        "Daily and ownership rosters differ."
                    )

                if action["source"] == "Trade intelligence":
                    if screening is None:
                        raise ValueError(
                            "Trade screening unavailable."
                        )

                    verified = validate_trade(
                        action,
                        ownership,
                        screening,
                        team_key,
                    )

                elif action["source"] == "Sustainable waivers":
                    if protected is None:
                        raise ValueError(
                            "Roster protection evidence missing."
                        )

                    verified = validate_waiver(
                        action,
                        ownership,
                        protected,
                        team_key,
                        available_keys,
                    )

                else:
                    raise ValueError(
                        "Unknown transaction source."
                    )

                action["safety"] = verified

            except (KeyError, TypeError, ValueError) as exc:
                block_action(action, str(exc))

        if action["classification"] == "LINEUP REVIEW":
            if (
                not daily_fresh
                or not roster_check
                or not roster_check["consistent"]
            ):
                block_action(
                    action,
                    "Lineup freshness or roster "
                    "reconciliation requirements not met.",
                )

        if action["transaction"]:
            action["live_verification_required"] = True

    result["actions"].sort(
        key=lambda row: row["priority"]
    )

    result["action_counts"] = {
        name: sum(
            row["classification"] == name
            for row in result["actions"]
        )
        for name in PRIORITIES
    }

    result["safety"] = {
        "ownership_valid": ownership is not None,
        "ownership_error": ownership_error,
        "daily_error": daily_error,
        "daily_age_hours": (
            round(age, 2) if age is not None else None
        ),
        "daily_fresh": daily_fresh,
        "roster_reconciliation": roster_check,
        "automatic_transactions": False,
    }

    if (
        not daily_fresh
        or ownership is None
        or not roster_check
        or not roster_check["consistent"]
        or result["action_counts"]["BLOCKED"]
    ):
        result["evidence_status"] = "PARTIAL"

    result["automatic_transactions"] = False
    result["roster_decision"] = (
        "HOLD PENDING MANUAL REVIEW"
    )

    return result
