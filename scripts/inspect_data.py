
import json
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[1] / "data"


def inspect_structure(node, path="root", depth=0):
    if depth > 12:
        return

    if isinstance(node, dict):
        for key, value in node.items():
            if key in (
                "team_key",
                "player_key",
                "league_key",
                "name",
                "count",
            ):
                if isinstance(value, (str, int, float)):
                    print(f"{path}.{key}: {value}")

            if isinstance(value, (dict, list)):
                inspect_structure(
                    value,
                    f"{path}.{key}",
                    depth + 1,
                )

    elif isinstance(node, list):
        for index, item in enumerate(node):
            inspect_structure(
                item,
                f"{path}[{index}]",
                depth + 1,
            )


files = [
    "teams.json",
    "standings.json",
    "my_roster.json",
    "available_page_0000.json",
    "league_settings.json",
]

for filename in files:
    print("\n" + "=" * 65)
    print(filename)
    print("=" * 65)

    path = DATA_DIR / filename

    if not path.exists():
        print("File not found")
        continue

    with path.open() as file:
        data = json.load(file)

    inspect_structure(data)
