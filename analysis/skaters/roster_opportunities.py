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



def load_roster_capacity():
    """Read verified Yahoo roster position capacities."""

    import json
    from pathlib import Path

    path = (
        Path(__file__).resolve().parents[2]
        / "data"
        / "league_settings.json"
    )

    settings = json.loads(path.read_text())

    positions = (
        settings["fantasy_content"]
        ["league"][1]
        ["settings"][0]
        ["roster_positions"]
    )

    capacity = {}

    for entry in positions:
        row = entry["roster_position"]
        position = row["position"]
        count = int(row["count"])

        if count < 0 or position in capacity:
            raise ValueError(
                "Invalid roster position configuration."
            )

        capacity[position] = count

    if not capacity:
        raise ValueError("Roster capacity unavailable.")

    return capacity


def assess_ir_capacity(daily, capacity):
    """Assess cached IR and active roster occupancy."""

    roster = (
        daily.get("skaters", [])
        + daily.get("goalies", [])
    )

    ir_positions = {"IR", "IR+"}

    ir_capacity = sum(
        capacity.get(position, 0)
        for position in ir_positions
    )

    active_capacity = sum(
        count
        for position, count in capacity.items()
        if position not in ir_positions
    )

    counts = {}

    for player in roster:
        position = player.get("current")

        if position not in capacity:
            raise ValueError(
                f"Unknown roster assignment: {position}"
            )

        counts[position] = counts.get(position, 0) + 1

    # Yahoo allows unused starting slots to remain empty while
    # their players are benched. Enforce total non-IR capacity
    # rather than the nominal bench count, but retain all other limits.
    if any(
        count > capacity[position]
        for position, count in counts.items()
        if position != "BN"
    ):
        raise ValueError(
            "Roster assignments exceed league capacity."
        )

    occupied_ir = sum(
        counts.get(position, 0)
        for position in ir_positions
    )

    occupied_active = len(roster) - occupied_ir

    if occupied_active > active_capacity:
        raise ValueError(
            "Roster assignments exceed league capacity."
        )

    return {
        "ir_capacity": ir_capacity,
        "ir_occupied": occupied_ir,
        "available_slots": ir_capacity - occupied_ir,
        "active_capacity": active_capacity,
        "active_occupied": occupied_active,
        "active_vacancies":
            active_capacity - occupied_active,
        "direct_to_ir_verified": False,
        "acquisition_requires_review": True,
    }


def injury_stashes(players, intelligence, daily):
    if not daily:
        return {
            "decision": "REFRESH LINEUP",
            "available_slots": None,
            "candidates": [],
        }

    try:
        capacity = load_roster_capacity()
        occupancy = assess_ir_capacity(daily, capacity)

    except (OSError, ValueError, KeyError, TypeError) as exc:
        return {
            "decision": "VERIFY ROSTER SETTINGS",
            "available_slots": None,
            "candidates": [],
            "reason": str(exc),
        }

    available_slots = occupancy["available_slots"]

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
        **occupancy,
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