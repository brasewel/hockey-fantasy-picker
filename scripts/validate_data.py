
import json
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[1] / "data"


def load_json(filename):
    with (DATA_DIR / filename).open() as f:
        return json.load(f)


print("=" * 60)
print("FANTASY HOCKEY DATA VALIDATION")
print("=" * 60)

summary = load_json("collection_summary.json")

print("\nCOLLECTION SUMMARY")
print(json.dumps(summary, indent=2))

rosters = load_json("all_team_rosters.json")
available = load_json("available_players_normalized.json")
my_roster = load_json("my_roster_normalized.json")

print("\nLEAGUE ROSTERS")

for team in rosters:
    print(
        f"{team['team_name']:30} "
        f"{len(team['players'])} players"
    )

print("\nDATA COUNTS")
print("Fantasy teams:", len(rosters))
print("My roster:", len(my_roster))
print("Available players:", len(available))

settings = load_json("league_settings.json")
league = settings["fantasy_content"]["league"]
rules = league[1]["settings"][0]

print("\nSTAT CATEGORY MAPPING")

for entry in rules["stat_categories"]["stats"]:
    stat = entry["stat"]

    print(
        f"ID: {stat.get('stat_id')} | "
        f"{stat.get('name')} | "
        f"Enabled: {stat.get('enabled')} | "
        f"Sort: {stat.get('sort_order')} | "
        f"Display only: {stat.get('is_only_display_stat')}"
    )

print("\nSAMPLE PLAYER STATISTICS")

for player in my_roster:
    name = player.get("name", {}).get("full", "")

    if name in ("Connor McDavid", "Jake Oettinger"):
        print(f"\n{name}")
        print(json.dumps(
            player.get("player_stats"),
            separators=(",", ":")
        ))

print("\nVALIDATION COMPLETE")
