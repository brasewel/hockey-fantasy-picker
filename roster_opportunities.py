"""Read-only goalie workload and injury stash intelligence."""

from datetime import date, timedelta


def goalie_workload(players, intelligence, target_date):
    target = date.fromisoformat(str(target_date))
    end = target + timedelta(days=13)

    records = intelligence.get("players", {})
    rows = []

    for player in players["goalies"]:
        if not (
            player.get("my_player")
            or player.get("available")
        ):
            continue

        record = records.get(player["player_key"])

        if not record:
            continue

        recent = record.get(
            "recent_form", {}
        ).get("30", {})

        starts = recent.get("starts")
        appearances = recent.get("games")

        dates = sorted({
            game["date"]
            for game in record.get("upcoming_games", [])
            if target.isoformat()
            <= game["date"]
            <= end.isoformat()
        })

        schedule = intelligence.get("schedule", {})
        collected_dates = schedule.get("dates", {})

        failed_dates = set(
            schedule.get("failed_dates", [])
        )

        required_dates = [
            (target + timedelta(days=i)).isoformat()
            for i in range(14)
        ]

        missing_dates = [
            day for day in required_dates
            if day not in collected_dates
            or collected_dates[day] is None
            or day in failed_dates
        ]

        complete = (
            not missing_dates
            and record.get("schedule_complete") is True
        )

        # A simple calendar-based workload estimate.
        # This is not a confirmed starting probability.
        estimated = None

        if (
            complete
            and recent.get("complete")
            and starts is not None
            and player.get("healthy")
        ):
            estimated = round(
                min(len(dates), starts * 14 / 30),
                2,
            )

        rows.append({
            "player_key": player["player_key"],
            "name": player["name"],
            "team": player.get("nhl_team"),
            "rostered": player.get("my_player", False),
            "status": player.get("status") or "Unflagged",
            "starts_last_30": starts,
            "appearances_last_30": appearances,
            "team_games_next_14": len(dates),
            "estimated_starts_next_14": estimated,
            "schedule_complete": complete,
            "missing_schedule_dates": missing_dates,
            "season_gaa": player.get("gaa"),
            "season_sv": player.get("save_percentage"),
            "recent_gaa": recent.get("gaa"),
            "recent_sv": recent.get("save_percentage"),
            "game_dates": dates,
        })

    return rows


def compare_goalie_workload(rows):
    roster = [
        p for p in rows if p["rostered"]
    ]

    candidates = [
        p for p in rows
        if not p["rostered"]
        and p["estimated_starts_next_14"] is not None
    ]

    protected = {
        "Jake Oettinger",
        "Daniil Tarasov",
        "Igor Shesterkin",
    }

    results = []

    for outgoing in roster:
        if outgoing["name"] in protected:
            continue

        current = outgoing["estimated_starts_next_14"]

        if current is None:
            continue

        for incoming in candidates:
            projected = incoming[
                "estimated_starts_next_14"
            ]

            difference = projected - current

            other_dates = {
                day
                for goalie in roster
                if goalie["player_key"]
                != outgoing["player_key"]
                and goalie["status"] == "Unflagged"
                for day in goalie["game_dates"]
            }

            incoming_dates = set(
                incoming["game_dates"]
            )

            results.append({
                "add": incoming["name"],
                "drop": outgoing["name"],
                "estimated_start_difference":
                    round(difference, 2),
                "non_overlap_team_dates": len(
                    incoming_dates - other_dates
                ),
                "incoming_gaa":
                    incoming["season_gaa"],
                "incoming_sv":
                    incoming["season_sv"],
                "decision": (
                    "WORKLOAD REVIEW"
                    if difference >= 1
                    else "HOLD"
                ),
            })

    return sorted(
        results,
        key=lambda p: (
            p["estimated_start_difference"],
            p["non_overlap_team_dates"],
        ),
        reverse=True,
    )


def injury_stashes(players, intelligence, daily):
    if not daily:
        return {
            "decision": "REFRESH LINEUP",
            "available_slots": None,
            "candidates": [],
        }

    roster = (
        daily.get("skaters", [])
        + daily.get("goalies", [])
    )

    occupied = sum(
        p.get("current") in ("IR", "IR+")
        for p in roster
    )

    available_slots = max(0, 2 - occupied)

    candidates = []

    if available_slots:
        for player in (
            players["skaters"] + players["goalies"]
        ):
            if not player.get("available"):
                continue

            if player.get("status") not in (
                "IR", "IR-LT"
            ):
                continue

            if "IR" not in player.get("positions", []):
                continue

            record = intelligence.get(
                "players", {}
            ).get(player["player_key"], {})

            recent = record.get(
                "recent_form", {}
            ).get("30", {})

            candidates.append({
                "name": player["name"],
                "player_key": player["player_key"],
                "positions": player["positions"],
                "status": player["status"],
                "season_games": player.get("games"),
                "season_score": player.get("score"),
                "recent_games": recent.get("games"),
                "decision": "IR REVIEW",
                "recovery_timeline": "Not verified",
                "reason": (
                    "Potential injury stash. Verify "
                    "Yahoo eligibility, recovery timeline "
                    "and acquisition roster requirements."
                ),
            })

    candidates.sort(
        key=lambda p: p["season_score"]
        if p["season_score"] is not None
        else float("-inf"),
        reverse=True,
    )

    return {
        "decision": (
            "IR REVIEW" if candidates else "HOLD"
        ),
        "available_slots": available_slots,
        "candidates": candidates,
    }


def build_roster_opportunities(
    players,
    intelligence,
    daily,
    target_date,
):
    workload = goalie_workload(
        players, intelligence, target_date
    )

    return {
        "date": str(target_date),
        "goalie_workload": workload,
        "goalie_comparisons":
            compare_goalie_workload(workload),
        "injury_stashes":
            injury_stashes(players, intelligence, daily),
        "limitations": [
            "Goalie workload estimates extrapolate "
            "recent starts per calendar day.",
            "Team schedule dates are not confirmed starts.",
            "Schedule overlap is advisory, not a "
            "two-slot goalie simulation.",
            "Missing or incomplete schedules suppress "
            "workload estimates.",
            "IR recovery timelines are not verified.",
            "IR eligibility and acquisition rules "
            "must be confirmed in Yahoo.",
            "No automatic transactions.",
        ],
    }