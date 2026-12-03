"""Read-only consolidated Fantasy Hockey GM decisions."""

import json
import math

from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo


DATA = Path(__file__).resolve().parents[1] / "data"
EASTERN = ZoneInfo("America/Toronto")

PRIORITIES = {
    "BLOCKED": 0,
    "VERIFY NOW": 1,
    "LINEUP REVIEW": 2,
    "ROSTER REVIEW": 3,
    "TRADE REVIEW": 4,
    "RESEARCH": 5,
    "MONITOR": 6,
    "HOLD": 7,
}


def read_json(filename):
    return json.loads(
        (DATA / filename).read_text()
    )


def recommendation(
    source,
    classification,
    title,
    reason,
    players=None,
    evidence=None,
    verification=None,
    transaction=False,
):
    return {
        "source": source,
        "priority": PRIORITIES[classification],
        "classification": classification,
        "title": title,
        "reason": reason,
        "player_keys": sorted(set(players or [])),
        "evidence": evidence or {},
        "verification": verification or [],
        "transaction": transaction,
        "alternatives": [],
        "manual_review_required": True,
        "transaction_authorized": False,
    }


def blocked(source, reason):
    return recommendation(
        source,
        "BLOCKED",
        f"{source} unavailable",
        reason,
    )


def snapshot_age_hours(daily, now):
    generated = datetime.fromisoformat(
        daily["generated_at"]
    )

    if generated.tzinfo is None:
        raise ValueError(
            "Daily snapshot timezone missing."
        )

    age = (
        now - generated
    ).total_seconds() / 3600

    if age < 0:
        raise ValueError(
            "Daily snapshot is in the future."
        )

    return age


def daily_actions(daily, target_date, now):
    if daily["date"] != target_date:
        raise ValueError(
            "Daily snapshot date mismatch."
        )

    age = snapshot_age_hours(daily, now)
    quality = daily["refresh_quality"]

    if quality not in ("COMPLETE", "PARTIAL"):
        raise ValueError(
            "Unrecognized daily refresh quality."
        )

    actions = []

    if age > 6 or quality != "COMPLETE":
        actions.append(recommendation(
            "Daily lineup",
            "VERIFY NOW",
            "Verify today's lineup intelligence",
            "Daily snapshot is stale or incomplete.",
            evidence={
                "age_hours": round(age, 2),
                "refresh_quality": quality,
            },
            verification=[
                "Verify current roster in Yahoo.",
                "Verify game locks and starter status.",
            ],
        ))

    if daily["changes"]:
        actions.append(recommendation(
            "Daily lineup",
            "LINEUP REVIEW",
            "Review proposed skater changes together",
            "Existing optimizer identified lineup changes.",
            evidence={
                "changes": daily["changes"],
            },
            verification=[
                "Verify position eligibility.",
                "Verify remaining games.",
                "Verify all affected lineup locks.",
            ],
        ))

    else:
        actions.append(recommendation(
            "Daily lineup",
            "HOLD",
            "No skater changes identified",
            "Existing daily screening returned no swaps.",
            verification=[
                "Confirm current lineup and game locks.",
            ],
        ))

    for goalie in daily["goalies"]:
        name = goalie["name"]
        key = goalie["player_key"]

        evidence = {
            field: goalie.get(field)
            for field in (
                "current",
                "status",
                "action",
                "starter_status",
                "start_probability",
                "projected_sv",
                "opponent",
                "start_time",
                "externally_confirmed",
                "locked",
            )
        }

        if goalie.get("unavailable") or (
            goalie.get("status") in ("IR", "IR-LT")
        ):
            classification = "MONITOR"
            title = f"{name}: monitor availability"

        elif goalie.get("locked"):
            classification = "HOLD"
            title = f"{name}: lineup locked"

        elif not goalie.get("has_game"):
            classification = "HOLD"
            title = f"{name}: no scheduled game"

        elif (
            goalie.get("externally_confirmed")
            and goalie.get("projected_sv") is not None
            and not goalie.get("stale")
        ):
            classification = "VERIFY NOW"
            title = f"{name}: verify confirmed starter"

        else:
            classification = "MONITOR"
            title = f"{name}: monitor starter status"

        actions.append(recommendation(
            "Daily goalies",
            classification,
            title,
            goalie.get("reason") or
            "Review cached goalie intelligence.",
            players=[key],
            evidence=evidence,
            verification=[
                "Verify live starter confirmation.",
                "Verify lineup lock and games limit.",
            ],
        ))

    return actions


def waiver_actions(payload):
    if not payload["caps_enforced"]:
        raise ValueError(
            "Waiver season caps not enforced."
        )

    actions = []

    protected = {
        row["player_key"]
        for row in payload["protected_players"]
    }

    for row in payload["priority_candidates"]:
        add_key = row["add_key"]
        drop_key = row["drop_key"]

        if drop_key in protected:
            actions.append(blocked(
                "Sustainable waivers",
                f"Protected drop rejected: {row['drop']}",
            ))
            continue

        actions.append(recommendation(
            "Sustainable waivers",
            "ROSTER REVIEW",
            f"Review adding {row['add']} "
            f"for {row['drop']}",
            "Sustainable waiver engine identified "
            "a priority candidate.",
            players=[add_key, drop_key],
            evidence={
                "add": row["add"],
                "drop": row["drop"],
                "add_key": add_key,
                "drop_key": drop_key,
                "models_passed":
                    row.get("models_passed"),
                "utility_gain":
                    row.get("utility_gain"),
                "decision": row["decision"],
            },
            verification=[
                "Verify current player ownership.",
                "Verify eligibility and roster capacity.",
                "Review historical valuation safeguards.",
            ],
            transaction=True,
        ))

    if not actions:
        if payload["roster_decision"] != "HOLD":
            raise ValueError(
                "Unrecognized waiver decision."
            )

        actions.append(recommendation(
            "Sustainable waivers",
            "HOLD",
            "Retain existing skater roster",
            "No priority sustainable waiver upgrade "
            "identified.",
            evidence={
                "candidates_evaluated":
                    payload["candidates_evaluated"],
                "protected_players": len(protected),
                "decision_counts":
                    payload["decision_counts"],
            },
        ))

    return actions


def trade_actions(payload):
    actions = []

    candidates = sorted(
        payload["results"],
        key=lambda row: (
            row["worst_adverse_margin_change"],
            row["worst_normal_roto_gain"],
            row["average_neutral_margin_change"],
        ),
        reverse=True,
    )

    for row in candidates:
        if row["decision"] not in (
            "CAUTION - MANUAL REVIEW",
            "PRIORITY MANUAL REVIEW",
            "PRIORITY REVIEW",
        ):
            continue

        actions.append(recommendation(
            "Trade intelligence",
            "TRADE REVIEW",
            f"Review {row['offer']} "
            f"for {row['request']}",
            "Conditional championship trade opportunity.",
            players=[
                row["offer_key"],
                row["request_key"],
            ],
            evidence={
                "offer": row["offer"],
                "request": row["request"],
                "offer_key": row["offer_key"],
                "request_key": row["request_key"],
                "partner": row["partner"],
                "decision": row["decision"],
                "models_passed": row["models_passed"],
                "average_neutral_roto_gain":
                    row["average_neutral_roto_gain"],
                "average_neutral_margin_change":
                    row["average_neutral_margin_change"],
                "worst_adverse_margin_change":
                    row["worst_adverse_margin_change"],
                "reasons": row["reasons"],
            },
            verification=[
                "Verify ownership and injuries.",
                "Review partner benefit.",
                "Review historical valuation disagreement.",
                "Do not submit without manual approval.",
            ],
            transaction=True,
        ))

    if not actions:
        if payload["decision"] == "HOLD":
            actions.append(recommendation(
                "Trade intelligence",
                "HOLD",
                "No trade recommended",
                "No trade passed review criteria.",
            ))
        else:
            actions.append(blocked(
                "Trade intelligence",
                "No recognized review candidates.",
            ))

    return actions


def ir_actions(payload):
    occupancy = payload["occupancy"]
    rankings = payload["sustainable_rankings"]

    actions = []

    if occupancy["available_slots"] <= 0:
        return [recommendation(
            "IR intelligence",
            "HOLD",
            "No vacant IR position",
            "Current IR capacity is occupied.",
            evidence=occupancy,
        )]

    if rankings:
        row = rankings[0]

        actions.append(recommendation(
            "IR intelligence",
            "RESEARCH",
            f"Research IR stash: {row['name']}",
            "Highest-ranked sustainable IR candidate. "
            "Recovery and acquisition eligibility "
            "require verification.",
            players=[row["player_key"]],
            evidence={
                "candidate": row["name"],
                "status": row["status"],
                "occupancy": occupancy,
                "activation_plan":
                    payload["activation_plan"],
                "recovery_verified":
                    row["recovery_verified"],
            },
            verification=[
                "Verify current injury and recovery.",
                "Verify Yahoo direct-to-IR rules.",
                "Do not drop an active player "
                "merely to create a stash.",
                "Review eventual activation capacity.",
            ],
        ))

    else:
        actions.append(recommendation(
            "IR intelligence",
            "MONITOR",
            "Monitor vacant IR position",
            "No sustainable IR candidate ranked.",
            evidence=occupancy,
        ))

    return actions


def goalie_actions(payload):
    stress = payload["stress"]
    season = payload["season"]

    if not payload["workload"]["complete"]:
        raise ValueError(
            "Goalie workload evidence incomplete."
        )

    positive = sum(
        row["positive_scenarios"]
        for row in stress["transactions"]
    )

    actions = []

    if stress["scenario_count"] <= 0:
        actions.append(blocked(
            "Championship goalies",
            "No complete acquisition scenarios.",
        ))

    elif positive == 0:
        actions.append(recommendation(
            "Championship goalies",
            "HOLD",
            "Retain existing goalie rotation",
            "No tested acquisition improves "
            "championship margin.",
            evidence={
                "scenario_count":
                    stress["scenario_count"],
                "candidates":
                    len(stress["transactions"]),
                "positive_scenarios": positive,
                "projected_unused_games": max(
                    0,
                    season["limit"]
                    - season["projected_games"],
                ),
                "expected_usable_starts":
                    payload["workload"][
                        "expected_usable_starts"
                    ],
            },
        ))

    else:
        actions.append(recommendation(
            "Championship goalies",
            "RESEARCH",
            "Review goalie acquisition scenarios",
            "Some conditional scenarios improve "
            "championship margin. Review downside.",
            evidence={
                "positive_scenarios": positive,
                "scenario_count":
                    stress["scenario_count"],
            },
        ))

    recovery = payload["recovery"]

    if recovery["status"] == "AVAILABLE":
        row = recovery["analysis"]

        actions.append(recommendation(
            "Goalie recovery",
            "MONITOR",
            f"Monitor {row['incoming']} recovery",
            f"Retain {row['outgoing']} until "
            "recovery and activation are verified.",
            evidence={
                "incoming": row["incoming"],
                "outgoing": row["outgoing"],
                "scenario_count":
                    row["scenario_count"],
                "activation": row["activation"],
            },
            verification=[
                "Verify actual injury recovery.",
                "Verify expected starting workload.",
                "Verify active roster vacancy.",
            ],
        ))

    elif recovery["status"] == "UNAVAILABLE":
        actions.append(blocked(
            "Goalie recovery",
            recovery.get(
                "reason",
                "Recovery evidence unavailable.",
            ),
        ))

    return actions


def category_priorities(strategy):
    rows = []

    for name in strategy["priority_order"]:
        row = strategy["categories"][name]

        rows.append({
            "category": name,
            "current": row["current"],
            "roto_points": row["roto_points"],
            "maximum_points": row["maximum_points"],
            "priority": row["priority"],
            "strategy": row["strategy"],
        })

    return rows


def resolve_conflicts(actions):
    """Mark overlapping transactions as alternatives.

    Do not automatically choose or authorize one.
    """

    transactions = [
        row for row in actions
        if row["transaction"]
    ]

    for index, first in enumerate(transactions):
        first_keys = set(first["player_keys"])

        for second in transactions[index + 1:]:
            overlap = (
                first_keys
                & set(second["player_keys"])
            )

            if not overlap:
                continue

            first["alternatives"].append({
                "title": second["title"],
                "shared_player_keys":
                    sorted(overlap),
            })

            second["alternatives"].append({
                "title": first["title"],
                "shared_player_keys":
                    sorted(overlap),
            })

    return actions


def build_action_center(
    target_date,
    daily=None,
    strategy=None,
    waivers=None,
    trades=None,
    ir=None,
    goalies=None,
    forecast=None,
    source_errors=None,
    now=None,
):
    target_date = date.fromisoformat(
        target_date
    ).isoformat()

    now = now or datetime.now(EASTERN)
    source_errors = source_errors or {}

    actions = []

    sources = (
        ("Daily lineup", daily, daily_actions),
        ("Sustainable waivers", waivers, waiver_actions),
        ("Trade intelligence", trades, trade_actions),
        ("IR intelligence", ir, ir_actions),
        ("Championship goalies", goalies, goalie_actions),
    )

    for name, payload, builder in sources:
        if payload is None:
            actions.append(blocked(
                name,
                source_errors.get(
                    name,
                    "Validated source unavailable.",
                ),
            ))
            continue

        try:
            if name == "Daily lineup":
                generated = builder(
                    payload, target_date, now
                )
            else:
                if payload.get(
                    "automatic_transactions", False
                ) is not False:
                    raise ValueError(
                        "Unexpected transaction policy."
                    )

                if (
                    "date" in payload
                    and payload["date"] != target_date
                ):
                    raise ValueError(
                        "Analysis date mismatch."
                    )

                generated = builder(payload)

            actions.extend(generated)

        except (
            KeyError, TypeError, ValueError
        ) as exc:
            actions.append(blocked(name, str(exc)))

    priorities = []

    if strategy is not None:
        try:
            priorities = category_priorities(strategy)
        except (KeyError, TypeError, ValueError) as exc:
            actions.append(blocked(
                "Category strategy", str(exc)
            ))
    else:
        actions.append(blocked(
            "Category strategy",
            "Validated strategy unavailable.",
        ))

    outlook = {}

    if forecast is not None:
        try:
            outlook = {
                "current_rank":
                    forecast["current_rank"],
                "current_points":
                    forecast["current_points"],
                "snapshot_date":
                    forecast["snapshot_date"],
                "scenarios": {
                    name: {
                        "rank": row["projected_rank"],
                        "points": row["projected_points"],
                    }
                    for name, row in
                    forecast["scenarios"].items()
                },
            }
        except (KeyError, TypeError, ValueError) as exc:
            actions.append(blocked(
                "Championship forecast", str(exc)
            ))
    else:
        actions.append(blocked(
            "Championship forecast",
            "Validated forecast unavailable.",
        ))

    actions = resolve_conflicts(actions)

    actions.sort(
        key=lambda row: row["priority"]
    )

    counts = {
        name: sum(
            row["classification"] == name
            for row in actions
        )
        for name in PRIORITIES
    }

    return {
        "date": target_date,
        "generated_at": now.isoformat(),
        "actions": actions,
        "action_counts": counts,
        "category_priorities": priorities,
        "championship_outlook": outlook,
        "evidence_status": (
            "PARTIAL"
            if counts["BLOCKED"]
            or daily is None
            or daily.get("refresh_quality") != "COMPLETE"
            else "AVAILABLE"
        ),
        "roster_decision": "HOLD PENDING MANUAL REVIEW",
        "automatic_transactions": False,
    }


def print_report(result):
    print("=" * 75)
    print("FANTASY HOCKEY GM - ACTION CENTER")
    print("=" * 75)

    print("Date:", result["date"])
    print("Evidence:", result["evidence_status"])

    print("\nACTION SUMMARY")

    for name, count in result["action_counts"].items():
        if count:
            print(f"{name:20} {count}")

    for row in result["actions"]:
        print("\n" + "-" * 65)

        print(
            f"P{row['priority']} | "
            f"{row['classification']}"
        )

        print(row["title"])
        print(row["reason"])

        if row["evidence"]:
            print(json.dumps(
                row["evidence"],
                indent=2,
                default=str,
            ))

        if row["alternatives"]:
            print("MUTUALLY EXCLUSIVE ALTERNATIVES:")

            for alternative in row["alternatives"]:
                print(" -", alternative["title"])

        for requirement in row["verification"]:
            print(" VERIFY:", requirement)

    print("\nCHAMPIONSHIP CATEGORY PRIORITIES")

    for row in result["category_priorities"]:
        print(
            row["category"],
            "|", row["roto_points"],
            "/", row["maximum_points"],
            "|", row["strategy"],
        )

    print("\nDAILY LEAGUE STANDINGS")
    print(json.dumps(result.get("daily_standings"), indent=2))
    print("\nCHAMPIONSHIP OUTLOOK (validated forecast baseline, not live standings)")

    print(json.dumps(
        result["championship_outlook"],
        indent=2,
    ))

    if result.get("historical_forecast"):
        print("\nHISTORICAL FORECAST ONLY")
        print(json.dumps(result["historical_forecast"], indent=2))
    print("\nFINAL ROSTER DECISION")
    print(result["roster_decision"])

    print("No Yahoo transactions performed.")
