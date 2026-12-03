
from copy import deepcopy

TEAM_KEY = "477.l.149425.t.10"

SKATER_CATEGORIES = {
    "Goals": "1",
    "Assists": "2",
    "Plus/Minus": "4",
    "PPP": "8",
    "Shots": "14",
    "Blocks": "32",
}

SCORING_CATEGORIES = {
    "1": "Goals",
    "2": "Assists",
    "4": "Plus/Minus",
    "8": "Powerplay Points",
    "14": "Shots on Goal",
    "32": "Blocks",
    "19": "Wins",
    "23": "GAA",
    "26": "Save Percentage",
    "27": "Shutouts",
}


def find_my_team(standings):
    return next(
        team for team in standings
        if team["team_key"] == TEAM_KEY
    )


def calculate_roto_points(standings):
    results = {
        team["team_key"]: {}
        for team in standings
    }

    for stat_id in SCORING_CATEGORIES:
        values = []

        for team in standings:
            value = team["stats"].get(stat_id)

            if value is None:
                raise ValueError(
                    f"Missing statistic {stat_id}"
                )

            values.append(
                (team["team_key"], float(value))
            )

        for team_key, value in values:
            if stat_id == "23":
                worse = sum(
                    other > value
                    for _, other in values
                )
            else:
                worse = sum(
                    other < value
                    for _, other in values
                )

            tied = sum(
                other == value
                for _, other in values
            )

            results[team_key][stat_id] = (
                1 + worse + (tied - 1) / 2
            )

    return results


def simulate_category_changes(standings, changes):
    before = calculate_roto_points(standings)

    simulated = deepcopy(standings)
    my_team = find_my_team(simulated)

    for stat_id, change in changes.items():
        my_team["stats"][stat_id] += change

    after = calculate_roto_points(simulated)

    category_impact = {
        SCORING_CATEGORIES[stat_id]: round(
            after[TEAM_KEY][stat_id]
            - before[TEAM_KEY][stat_id],
            2,
        )
        for stat_id in SCORING_CATEGORIES
    }

    leader_key = standings[0]["team_key"]

    my_gain = sum(category_impact.values())

    leader_gain = (
        sum(after[leader_key].values())
        - sum(before[leader_key].values())
    )

    return {
        "roto_gain": round(my_gain, 2),
        "leader_roto_change": round(
            leader_gain, 2
        ),
        "gap_reduction": round(
            my_gain - leader_gain, 2
        ),
        "category_impact": category_impact,
    }


def compare_efficiency(standings):
    mine = find_my_team(standings)
    leader = standings[0]

    results = []

    for stat_id, category in (
        SCORING_CATEGORIES.items()
    ):
        if stat_id in ("23", "26"):
            continue

        gp_id = (
            "30"
            if stat_id in ("19", "27")
            else "29"
        )

        my_gp = mine["stats"].get(gp_id, 0)
        leader_gp = leader["stats"].get(gp_id, 0)

        if not my_gp or not leader_gp:
            continue

        my_rate = mine["stats"][stat_id] / my_gp
        leader_rate = (
            leader["stats"][stat_id] / leader_gp
        )

        results.append({
            "category": category,
            "my_rate": round(my_rate, 4),
            "leader_rate": round(leader_rate, 4),
            "difference": round(
                my_rate - leader_rate, 4
            ),
        })

    return results


def evaluate_transactions(standings, candidates):
    results = []

    for candidate in candidates:
        changes = {
            SKATER_CATEGORIES[name]: value
            for name, value
            in candidate["category_changes"].items()
            if name in SKATER_CATEGORIES
        }

        impact = simulate_category_changes(
            standings, changes
        )

        conservative = simulate_category_changes(
            standings,
            {
                stat_id: (
                    value * 0.5
                    if value > 0 else value
                )
                for stat_id, value in changes.items()
            },
        )

        results.append({
            **candidate,
            **impact,
            "conservative_roto_gain":
                conservative["roto_gain"],
            "conservative_gap_reduction":
                conservative["gap_reduction"],
            "decision": "REVIEW",
            "reason": (
                "Historical rate comparison against "
                "fixed current standings. Verify "
                "future utilization, recent form, "
                "health and availability."
            ),
        })

    return sorted(
        results,
        key=lambda item: (
            item["conservative_gap_reduction"],
            item["gap_reduction"],
            item["roto_gain"],
            item["score_gain"],
        ),
        reverse=True,
    )


def evaluate_goalie(standings, goalie):
    mine = find_my_team(standings)["stats"]

    result = {
        "name": goalie["name"],
        "action": goalie.get("action"),
        "starter_status": goalie.get(
            "starter_status"
        ),
        "start_probability": goalie.get(
            "start_probability"
        ),
        "decision": "MONITOR",
    }

    if goalie.get("unavailable"):
        result["decision"] = "HOLD"
        result["reason"] = "Injury or IR status"
        return result

    if goalie.get("locked"):
        result["decision"] = "KEEP"
        result["reason"] = "Game already locked"
        return result

    if not goalie.get("has_game"):
        result["decision"] = "NO GAME"
        result["reason"] = "No scheduled game"
        return result

    if goalie.get("stale"):
        result["reason"] = "Stale goalie data"
        return result

    shots = goalie.get("projected_shots")
    saves = goalie.get("projected_saves")

    if (
        shots is None
        or saves is None
        or shots <= 0
        or not 0 <= saves <= shots
    ):
        result["reason"] = (
            "Matchup projections unavailable"
        )
        return result

    team_shots = mine.get("24")
    team_saves = mine.get("25")
    team_ga = mine.get("22")
    team_gaa = mine.get("23")

    if (
        team_shots is None
        or team_saves is None
        or team_ga is None
        or not team_gaa
    ):
        result["reason"] = (
            "Missing team goalie totals"
        )
        return result

    projected_sv = (
        (team_saves + saves)
        / (team_shots + shots)
    )

    # Infer historical minutes from rounded GAA.
    # Assume a full 60-minute projected appearance.
    minutes = team_ga * 60 / team_gaa

    projected_gaa = (
        (team_ga + shots - saves) * 60
        / (minutes + 60)
    )

    ratio_changes = {
        "23": projected_gaa - team_gaa,
        "26": projected_sv - mine["26"],
    }

    without_win = simulate_category_changes(
        standings, ratio_changes
    )

    with_win = simulate_category_changes(
        standings,
        {**ratio_changes, "19": 1},
    )

    result.update({
        "current_gaa": team_gaa,
        "projected_gaa": round(
            projected_gaa, 4
        ),
        "current_sv": mine["26"],
        "projected_sv": round(
            projected_sv, 4
        ),
        "roto_change_without_win":
            without_win["roto_gain"],
        "roto_change_with_win":
            with_win["roto_gain"],
        "team_win_probability":
            goalie.get("team_win_probability"),
        "decision": "REVIEW START",
        "reason": (
            "Estimated full-game ratio impact; "
            "opponent totals held constant."
        ),
    })

    if (
        goalie.get("starter_status")
        != "CONFIRMED STARTER"
    ):
        result["decision"] = "MONITOR"

    return result


def find_ir_opportunities(
    available_skaters,
    available_goalies,
    daily,
    ir_capacity=2,
):
    if not daily:
        return []

    roster = (
        daily.get("skaters", [])
        + daily.get("goalies", [])
    )

    occupied = sum(
        p.get("current") in ("IR", "IR+")
        for p in roster
    )

    if occupied >= ir_capacity:
        return []

    candidates = []

    for player in (
        available_skaters + available_goalies
    ):
        if (
            player.get("available")
            and "IR" in player.get("positions", [])
            and player.get("status")
            in ("IR", "IR-LT")
        ):
            candidates.append({
                "name": player["name"],
                "status": player["status"],
                "positions": player["positions"],
                "score": player.get("score"),
                "decision": "REVIEW",
                "reason": (
                    "Potential injury stash. "
                    "Verify recovery timeline and "
                    "Yahoo roster rules before adding."
                ),
            })

    return candidates


def build_decisions(report):
    standings = report["standings"]
    daily = report.get("daily") or {}

    return {
        "efficiency": compare_efficiency(
            standings
        ),
        "transactions": evaluate_transactions(
            standings,
            report.get(
                "transaction_candidates", []
            ),
        ),
        "goalies": [
            evaluate_goalie(standings, goalie)
            for goalie in daily.get("goalies", [])
        ],
        "ir_opportunities": find_ir_opportunities(
            report.get("available_skaters", []),
            report.get("available_goalies", []),
            daily,
        ),
        "roster_decision": "HOLD PENDING REVIEW",
        "limitations": [
            "Competitor totals held constant.",
            "Historical rates are not forecasts.",
            "Goalie minutes are approximated.",
            "No future schedule utilization yet.",
            "No automatic Yahoo transactions.",
        ],
    }


if __name__ == "__main__":
    import json
    import sys
    from pathlib import Path

    if len(sys.argv) != 2:
        raise SystemExit(
            "Usage: python decision_engine.py "
            "<gm-review-file>"
        )

    text = Path(sys.argv[1]).read_text(
        encoding="utf-8"
    )

    # The existing GM report contains a prose
    # summary followed by a JSON data section.
    start = text.index("{")
    report, _ = json.JSONDecoder().raw_decode(
        text[start:]
    )

    decisions = build_decisions(report)

    print("=" * 65)
    print("CATEGORY-AWARE GM DECISION ENGINE")
    print("=" * 65)

    print("\nCOMPETITOR EFFICIENCY")

    for item in decisions["efficiency"]:
        print(
            f"{item['category']:20} "
            f"You: {item['my_rate']:7.4f} "
            f"Leader: {item['leader_rate']:7.4f}"
        )

    print("\nTRANSACTION SCENARIOS")

    for item in decisions["transactions"][:10]:
        print(
            f"\nADD {item['add']} / "
            f"DROP {item['drop']}"
        )
        print(
            "Static roto gain:",
            item["roto_gain"]
        )
        print(
            "Conservative roto gain:",
            item["conservative_roto_gain"]
        )
        print(
            "Gap reduction:",
            item["gap_reduction"]
        )
        print(
            "Category impact:",
            item["category_impact"]
        )

    print("\nGOALIE DECISIONS")

    for goalie in decisions["goalies"]:
        print(json.dumps(goalie, indent=2))

    print("\nIR OPPORTUNITIES")

    for player in decisions["ir_opportunities"]:
        print(player["name"], "-", player["reason"])

    print("\nFINAL ROSTER DECISION")
    print(decisions["roster_decision"])

    print("\nLIMITATIONS")

    for limitation in decisions["limitations"]:
        print("-", limitation)

    print("\nNo Yahoo transactions performed.")
