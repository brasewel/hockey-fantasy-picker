"""Read-only daily goalie recommendation integration."""

from analysis.goalies.goalie_optimizer import optimize_goalies


def build_daily_goalie_review(daily, standings, target_date):
    if daily["date"] != target_date:
        raise ValueError("Daily goalie snapshot date mismatch.")

    goalies = daily["goalies"]

    if not goalies:
        raise ValueError("Daily goalie roster unavailable.")

    names = [row["name"] for row in goalies]

    if len(names) != len(set(names)):
        raise ValueError("Duplicate goalie identity.")

    result = optimize_goalies(standings, goalies)

    recommendations = result["recommendations"]

    if any(
        row["name"] not in names
        for row in recommendations
    ):
        raise ValueError("Unknown goalie recommendation.")

    return {
        "date": target_date,
        "snapshot_generated_at": daily["generated_at"],
        "refresh_quality": daily["refresh_quality"],
        "decision": result["decision"],
        "remaining_games": result["remaining_games"],
        "projected_shortfall": result["projected_shortfall"],
        "snapshot_stale": result["snapshot_stale"],
        "recommendations": recommendations,
        "best_combination": result.get("best_combination"),
        "unresolved_goalies": result.get("unresolved_goalies", names),
        "combinations": result["combinations"],
        "limitations": result.get("limitations", ["Verify current Yahoo games limits."]),
        "manual_verification_required": True,
        "automatic_transactions": False,
    }
