
import asyncio
import unicodedata
from datetime import datetime, timezone

from mcp import ClientSession
from mcp.client.streamable_http import (
    streamable_http_client,
)

MCP_URL = "https://nhlfantasydata.com/mcp"

EXPECTED_START_THRESHOLD = 0.75
MAX_DATA_AGE_HOURS = 6


def normalize_name(name):
    name = unicodedata.normalize(
        "NFKD", str(name or "")
    )

    return "".join(
        c.lower()
        for c in name
        if c.isalnum()
    )


def normalize_team(team):
    aliases = {
        "LA": "LAK",
        "NJ": "NJD",
        "SJ": "SJS",
        "TB": "TBL",
        "MON": "MTL",
        "WAS": "WSH",
        "VEG": "VGK",
    }

    team = str(team or "").upper()

    return aliases.get(team, team)


async def _fetch_goalie_data(date):
    async with asyncio.timeout(30):
        async with streamable_http_client(
            MCP_URL
        ) as streams:

            read, write = streams[:2]

            async with ClientSession(
                read, write
            ) as session:

                await session.initialize()

                result = await session.call_tool(
                    "get_starting_goalies",
                    arguments={"date": str(date)},
                )

                response = result.model_dump()

                if response.get("is_error"):
                    raise RuntimeError(
                        "Goalie provider returned an error."
                    )

                payload = response.get(
                    "structured_content"
                )

                if not isinstance(payload, dict):
                    raise RuntimeError(
                        "Missing structured goalie data."
                    )

                if payload.get("error"):
                    error = payload["error"]

                    raise RuntimeError(
                        error.get(
                            "message",
                            "Goalie data unavailable.",
                        )
                    )

                if payload.get("date") != str(date):
                    raise RuntimeError(
                        "Goalie data date mismatch."
                    )

                if not isinstance(
                    payload.get("games"), list
                ):
                    raise RuntimeError(
                        "Invalid goalie game data."
                    )

                return payload


async def fetch_goalie_data(date):
    from infrastructure.api_monitor import monitored_async_call

    return await monitored_async_call(
        "goalie",
        "starting_goalies",
        _fetch_goalie_data,
        date,
    )



def build_goalie_index(payload):
    index = {}

    generated = datetime.fromisoformat(
        payload["generated_at"].replace(
            "Z", "+00:00"
        )
    )

    age_hours = (
        datetime.now(timezone.utc) - generated
    ).total_seconds() / 3600

    stale = (
        age_hours > MAX_DATA_AGE_HOURS
        or age_hours < -0.1
    )

    for game in payload["games"]:
        game_projection = (
            game.get("game_projection") or {}
        )

        for side in ("home", "away"):
            team = normalize_team(
                game.get(f"{side}_team")
            )

            goalie_group = (
                game.get("goalies", {}).get(side)
                or {}
            )

            starter = goalie_group.get("starter")

            alternatives = (
                goalie_group.get("alternatives")
                or []
            )

            projection = (
                goalie_group.get(
                    "starter_projection"
                ) or {}
            )

            entries = []

            if starter:
                entries.append((starter, True))

            entries.extend(
                (goalie, False)
                for goalie in alternatives
            )

            for goalie, selected in entries:
                probability = goalie.get(
                    "start_probability"
                )

                confirmed = (
                    goalie.get(
                        "externally_confirmed"
                    ) is True
                )

                if stale:
                    status = "STALE DATA"

                elif selected and confirmed:
                    status = "CONFIRMED STARTER"

                elif (
                    selected
                    and probability is not None
                    and probability
                    >= EXPECTED_START_THRESHOLD
                ):
                    status = "EXPECTED STARTER"

                elif (
                    not selected
                    and starter
                    and starter.get(
                        "externally_confirmed"
                    ) is True
                    and probability == 0
                    and not confirmed
                ):
                    status = "NOT EXPECTED TO START"

                else:
                    status = "UNCONFIRMED"

                shots = (
                    projection.get(
                        "projected_shots_against"
                    )
                    if selected else None
                )

                saves = (
                    projection.get(
                        "projected_saves"
                    )
                    if selected else None
                )

                projected_sv = None
                projected_ga = None

                if (
                    shots is not None
                    and shots > 0
                    and saves is not None
                    and 0 <= saves <= shots
                ):
                    projected_sv = saves / shots
                    projected_ga = shots - saves

                record = {
                    "name": goalie["name"],
                    "team": team,
                    "starter_status": status,
                    "start_probability": probability,
                    "externally_confirmed": confirmed,
                    "team_win_probability":
                        game_projection.get(
                            f"{side}_win_probability"
                        ),
                    "projected_saves": saves,
                    "projected_shots": shots,
                    "projected_sv": projected_sv,
                    "projected_goals_against":
                        projected_ga,
                    "last_start_date":
                        goalie.get("last_start_date"),
                    "generated_at":
                        payload["generated_at"],
                    "stale": stale,
                }

                key = (
                    normalize_name(goalie["name"]),
                    team,
                )

                index[key] = record

    return index


def get_goalie_intelligence(date):
    payload = asyncio.run(
        fetch_goalie_data(date)
    )

    return {
        "date": str(date),
        "generated_at": payload["generated_at"],
        "goalies": build_goalie_index(payload),
        "warnings": payload.get("warnings", []),
    }


def enrich_goalies(goalies, date):
    try:
        intelligence = get_goalie_intelligence(date)
        index = intelligence["goalies"]

    except Exception as exc:
        for goalie in goalies:
            goalie["starter_status"] = (
                "DATA UNAVAILABLE"
            )
            goalie["start_probability"] = None

        return {
            "goalies": goalies,
            "error": str(exc),
        }

    for goalie in goalies:
        key = (
            normalize_name(goalie["name"]),
            normalize_team(goalie["team"]),
        )

        record = index.get(key)

        if record:
            goalie.update(record)
        else:
            goalie["starter_status"] = "UNCONFIRMED"
            goalie["start_probability"] = None

        status = goalie["starter_status"]

        if goalie["unavailable"]:
            goalie["action"] = "HOLD"
            goalie["reason"] = (
                "Injury or availability flag"
            )

        elif goalie["locked"]:
            goalie["action"] = "KEEP"
            goalie["reason"] = "Game locked"

        elif not goalie["has_game"]:
            goalie["action"] = "NO GAME"
            goalie["reason"] = "No scheduled game"

        elif status == "CONFIRMED STARTER":
            goalie["action"] = (
                "KEEP AT G"
                if goalie["current"] == "G"
                else "REVIEW START"
            )

            goalie["reason"] = (
                "Provider reports external confirmation"
            )

        elif status == "EXPECTED STARTER":
            goalie["action"] = "MONITOR"
            goalie["reason"] = (
                "Expected starter; not confirmed"
            )

        elif status == "NOT EXPECTED TO START":
            goalie["action"] = "REVIEW BENCH"
            goalie["reason"] = (
                "Another goalie is confirmed"
            )

        else:
            goalie["action"] = "CHECK START"
            goalie["reason"] = (
                "Reliable confirmation unavailable"
            )

    return {
        "goalies": goalies,
        "generated_at": intelligence["generated_at"],
        "warnings": intelligence["warnings"],
        "error": None,
    }


if __name__ == "__main__":
    import sys
    from zoneinfo import ZoneInfo

    date = (
        sys.argv[1]
        if len(sys.argv) > 1
        else datetime.now(
            ZoneInfo("America/Toronto")
        ).date().isoformat()
    )

    result = get_goalie_intelligence(date)

    print("=" * 65)
    print("STARTING GOALIE INTELLIGENCE")
    print("=" * 65)

    print("Date:", result["date"])
    print("Generated:", result["generated_at"])

    for goalie in result["goalies"].values():
        probability = goalie["start_probability"]

        probability_text = (
            f"{probability:.1%}"
            if probability is not None
            else "Unknown"
        )

        print(
            f"{goalie['name']:25} "
            f"{goalie['team']:4} "
            f"{probability_text:8} "
            f"{goalie['starter_status']}"
        )

    print("\nProvider warnings:", result["warnings"])
    print("No roster transactions performed.")
