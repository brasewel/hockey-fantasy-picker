
import subprocess
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

PIPELINE = [
    ("Collect league data", "fetch_league.py"),
    ("Collect competitor rosters", "complete_collection.py"),
    ("Collect season statistics", "fetch_season_stats.py"),
    ("Analyze league standings", "league_analyzer.py"),
    ("Evaluate players", "player_analyzer.py"),
    ("Evaluate transactions", "transaction_simulator.py"),
    ("Collect player intelligence", "player_intelligence.py"),
]


def refresh_data(on_progress=None):
    total = len(PIPELINE)

    for index, (description, script) in enumerate(
        PIPELINE, start=1
    ):
        message = f"[{index}/{total}] {description}"

        print(message, flush=True)

        if on_progress:
            on_progress(index, total, description)

        subprocess.run(
            [sys.executable, str(BASE_DIR / script)],
            cwd=BASE_DIR,
            check=True,
        )

    print("Refresh pipeline finished.", flush=True)


if __name__ == "__main__":
    refresh_data()
