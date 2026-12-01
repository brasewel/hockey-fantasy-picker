"""Read-only daily goalie recommendation integration."""

from goalie_optimizer import optimize_goalies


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
        "best_combination": result["best_combination"],
        "unresolved_goalies": result["unresolved_goalies"],
        "combinations": result["combinations"],
        "limitations": result["limitations"],
        "manual_verification_required": True,
        "automatic_transactions": False,
    }
