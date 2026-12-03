"""Offline hypothetical goalie recovery analysis."""

import json

from copy import deepcopy
from datetime import date, timedelta
from itertools import product
from pathlib import Path

import analysis.goalies.goalie_championship as gc
import analysis.goalies.goalie_stress as gs

from analysis.skaters.roster_opportunities import (
    goalie_workload,
    load_roster_capacity,
    assess_ir_capacity,
)

from analysis.championship.games_limits import remaining_games


DATA = Path(__file__).resolve().parents[2] / "data"

RECOVERY_OFFSETS = (0, 4, 9)
START_PROBABILITIES = (0.4, 0.6, 0.8)


def read_json(filename):
    return json.loads(
        (DATA / filename).read_text()
    )


def find_player(rows, name):
    matches = [
        row for row in rows
        if row["name"] == name
    ]

    if len(matches) != 1:
        raise ValueError(
            f"Unable to identify player: {name}"
        )

    return matches[0]


def recovery_schedule(
    row,
    intelligence,
    target_date,
    offset,
    probability,
):
    """Construct a hypothetical post-recovery schedule."""

    if type(offset) is not int or not 0 <= offset < 14:
        raise ValueError("Invalid recovery offset.")

    if not 0 <= probability <= 1:
        raise ValueError("Invalid starter probability.")

    if not intelligence.get("schedule_complete"):
        raise ValueError(
            "Recovery schedule evidence incomplete."
        )

    start = date.fromisoformat(target_date)
    recovery = start + timedelta(days=offset)
    end = start + timedelta(days=13)

    dates = sorted({
        game["date"]
        for game in intelligence["upcoming_games"]
        if recovery <= date.fromisoformat(
            game["date"]
        ) <= end
    })

    result = deepcopy(row)

    result.update({
        "status": "Unflagged",
        "schedule_complete": True,
        "game_dates": dates,
        "estimated_starts_next_14":
            len(dates) * probability,
    })

    return result


def restrict_before_recovery(
    row,
    target_date,
    offset,
):
    """Keep outgoing goalie until hypothetical activation."""

    result = deepcopy(row)

    if not row.get("schedule_complete"):
        raise ValueError(
            "Outgoing goalie schedule incomplete."
        )

    start = date.fromisoformat(target_date)
    recovery = start + timedelta(days=offset)
    end = start + timedelta(days=13)

    original_dates = sorted({
        day for day in row["game_dates"]
        if start <= date.fromisoformat(day) <= end
    })

    retained_dates = [
        day for day in original_dates
        if date.fromisoformat(day) < recovery
    ]

    estimated = row["estimated_starts_next_14"]

    if estimated is None:
        raise ValueError(
            "Outgoing workload unavailable."
        )

    if not 0 <= estimated <= len(original_dates):
        raise ValueError(
            "Invalid outgoing workload."
        )

    probability = (
        estimated / len(original_dates)
        if original_dates else 0
    )

    result["game_dates"] = retained_dates

    result["estimated_starts_next_14"] = (
        probability * len(retained_dates)
    )

    return result


def activation_requirements(
    occupancy,
    outgoing_protected,
):
    """Determine headcount implications, not authorization."""

    vacancies = occupancy["active_vacancies"]

    return {
        "active_vacancies": vacancies,
        "vacancies_needed_without_replacement":
            max(0, 1 - vacancies),
        "replacement_review_required":
            vacancies == 0,
        "protected_replacement_blocked":
            bool(outgoing_protected),
        "activation_authorized": False,
        "drop_authorized": False,
        "recovery_verified": False,
    }


def build_analysis(
    rows,
    acquisition,
    intelligence,
    forecast,
    occupancy,
    target_date,
    remaining,
    slots,
    goalie_limit,
):
    roster = [
        row for row in rows
        if row["rostered"]
    ]

    incoming = find_player(
        roster, "Igor Shesterkin"
    )

    outgoing = find_player(
        roster, "Dylan Garand"
    )

    incoming_key = incoming["player_key"]
    outgoing_key = outgoing["player_key"]

    profiles = {
        row["player_key"]: row
        for row in acquisition["roster"]
    }

    if incoming.get("status") not in (
        "IR", "IR-LT"
    ):
        raise ValueError(
            "Recovery scenario no longer applicable."
        )

    if outgoing.get("status") not in (
        "", "Unflagged"
    ):
        raise ValueError(
            "Outgoing goalie is not healthy."
        )

    if profiles[outgoing_key].get("protected"):
        raise ValueError(
            "Protected goalie replacement blocked."
        )

    recovery_evidence = intelligence["players"][
        incoming_key
    ]

    competitors = gs.competitor_baselines(
        forecast
    )

    baselines = {}

    for policy in gs.POLICIES:
        _, totals = gc.evaluate_rotation(
            roster,
            profiles,
            target_date,
            remaining,
            slots,
            policy,
        )

        baselines[policy] = totals

    scenarios = []

    for offset, probability, policy, production in product(
        RECOVERY_OFFSETS,
        START_PROBABILITIES,
        gs.POLICIES,
        gs.PRODUCTION_SCENARIOS,
    ):
        recovered = recovery_schedule(
            incoming,
            recovery_evidence,
            target_date,
            offset,
            probability,
        )

        retained = restrict_before_recovery(
            outgoing,
            target_date,
            offset,
        )

        replacement = [
            row for row in roster
            if row["player_key"] not in (
                incoming_key, outgoing_key
            )
        ] + [retained, recovered]

        scenario_profiles = {
            **profiles,
            incoming_key: gs.stress_profile(
                profiles[incoming_key],
                production,
            ),
        }

        allocation, totals = gc.evaluate_rotation(
            replacement,
            scenario_profiles,
            target_date,
            remaining,
            slots,
            policy,
        )

        delta = gc.production_difference(
            baselines[policy],
            totals,
        )

        for competitor, standings in (
            competitors.items()
        ):
            impact = gs.evaluate_delta(
                standings,
                delta,
                goalie_limit,
            )

            scenarios.append({
                "recovery_day": offset + 1,
                "starter_probability": probability,
                "policy": policy,
                "production": production,
                "competitors": competitor,
                "usable_start_gain": delta["games"],
                "expected_win_gain": delta["wins"],
                "shesterkin_starts":
                    allocation["player_starts"][
                        incoming_key
                    ],
                "garand_starts_before_activation":
                    allocation["player_starts"][
                        outgoing_key
                    ],
                **impact,
            })

    summary = []

    for offset, probability in product(
        RECOVERY_OFFSETS,
        START_PROBABILITIES,
    ):
        group = [
            row for row in scenarios
            if row["recovery_day"] == offset + 1
            and row["starter_probability"]
                == probability
        ]

        neutral = [
            row for row in group
            if row["production"] == "neutral"
        ]

        summary.append({
            "recovery_day": offset + 1,
            "starter_probability": probability,
            "scenario_count": len(group),
            "average_neutral_start_gain": (
                sum(
                    row["usable_start_gain"]
                    for row in neutral
                ) / len(neutral)
            ),
            "average_neutral_win_gain": (
                sum(
                    row["expected_win_gain"]
                    for row in neutral
                ) / len(neutral)
            ),
            "average_neutral_margin_change": (
                sum(
                    row["margin_change"]
                    for row in neutral
                ) / len(neutral)
            ),
            "worst_margin_change": min(
                row["margin_change"]
                for row in group
            ),
            "best_margin_change": max(
                row["margin_change"]
                for row in group
            ),
            "worst_ratio_point_loss": max(
                row["ratio_point_loss"]
                for row in group
            ),
        })

    return {
        "date": target_date,
        "horizon_days": 14,
        "incoming": incoming["name"],
        "outgoing": outgoing["name"],
        "activation": activation_requirements(
            occupancy,
            profiles[outgoing_key].get("protected"),
        ),
        "scenario_count": len(scenarios),
        "positive_scenarios": sum(
            row["margin_change"] > 0
            for row in scenarios
        ),
        "negative_scenarios": sum(
            row["margin_change"] < 0
            for row in scenarios
        ),
        "summary": summary,
        "scenarios": scenarios,
        "four_goalie_rotation": (
            "REQUIRES SEPARATE SKATER IMPACT REVIEW"
        ),
        "decision": "HOLD - RECOVERY UNVERIFIED",
        "automatic_transactions": False,
        "limitations": [
            "Recovery dates are hypothetical.",
            "Starter probabilities are assumptions.",
            "Garand remains until hypothetical activation.",
            "Fourteen-day incremental impact only.",
            "No live injury information verified.",
            "No automatic Yahoo transactions.",
        ],
    }


def main():
    analysis = read_json("player_analysis.json")
    intelligence = read_json("player_intelligence.json")
    acquisition = read_json("goalie_acquisition.json")
    forecast = read_json("season_forecast.json")
    guarded = read_json("guarded_transactions.json")
    usage = read_json("games_usage.json")

    target_date = guarded["date"]

    if not (
        usage["date"]
        == forecast["snapshot_date"]
        == acquisition["snapshot_date"]
    ):
        raise ValueError(
            "Goalie source snapshot dates differ."
        )

    daily = read_json(
        f"gm_daily_{target_date}.json"
    )

    if daily.get("date") != target_date:
        raise ValueError(
            "Daily roster date mismatch."
        )

    capacity = load_roster_capacity()

    occupancy = assess_ir_capacity(
        daily, capacity
    )

    remaining = remaining_games(
        require_fresh=True
    )["G"]

    limit = (
        int(usage["positions"]["G"]["played"])
        + remaining
    )

    rows = goalie_workload(
        analysis,
        intelligence,
        target_date,
    )

    result = build_analysis(
        rows,
        acquisition,
        intelligence,
        forecast,
        occupancy,
        target_date,
        remaining,
        capacity["G"],
        limit,
    )

    print("=" * 75)
    print("HYPOTHETICAL GOALIE RECOVERY ANALYSIS")
    print("=" * 75)

    print("Analysis date:", target_date)
    print("Incoming:", result["incoming"])
    print("Outgoing:", result["outgoing"])

    print("\nACTIVATION REQUIREMENTS")
    print(json.dumps(
        result["activation"], indent=2
    ))

    print("\nRECOVERY SCENARIOS")

    for row in result["summary"]:
        print(
            f"\nRecovery day: {row['recovery_day']}"
            f" | Starter probability: "
            f"{row['starter_probability']:.0%}"
        )

        for key, value in row.items():
            if key not in (
                "recovery_day",
                "starter_probability",
            ):
                if isinstance(value, float):
                    value = round(value, 4)

                print(" ", key, ":", value)

    print("\nTOTAL SCENARIOS:", result["scenario_count"])

    print(
        "Positive scenarios:",
        result["positive_scenarios"],
    )

    print(
        "Negative scenarios:",
        result["negative_scenarios"],
    )

    print(
        "Four-goalie rotation:",
        result["four_goalie_rotation"],
    )

    print("\nFINAL DECISION")
    print(result["decision"])

    print("\nNo project data files modified.")
    print("No external API requests performed.")
    print("No Yahoo transactions performed.")


if __name__ == "__main__":
    main()
