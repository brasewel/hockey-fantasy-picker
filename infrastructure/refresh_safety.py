"""Local refresh locking, backup and recovery utilities."""

import fcntl
import json
import os
import shutil
import tempfile
import uuid

from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


BASE_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = BASE_DIR / "data"
BACKUP_DIR = BASE_DIR / "backups" / "refresh"
LOCK_FILE = BACKUP_DIR / "refresh.lock"
HISTORY_FILE = BACKUP_DIR / "refresh_history.jsonl"

TIMEZONE = ZoneInfo("America/Toronto")
MAX_BACKUPS = 5


def timestamp():
    return datetime.now(TIMEZONE).isoformat()


def initialize():
    BACKUP_DIR.mkdir(
        parents=True,
        exist_ok=True,
        mode=0o700,
    )


@contextmanager
def refresh_lock():
    """Prevent concurrent cooperating refresh processes."""

    initialize()

    with LOCK_FILE.open("a+") as handle:
        try:
            fcntl.flock(
                handle.fileno(),
                fcntl.LOCK_EX | fcntl.LOCK_NB,
            )

        except BlockingIOError as exc:
            raise RuntimeError(
                "Another refresh is already running. "
                "Wait for it to finish."
            ) from exc

        try:
            yield

        finally:
            fcntl.flock(
                handle.fileno(),
                fcntl.LOCK_UN,
            )


def record_event(event):
    initialize()

    with HISTORY_FILE.open("a") as handle:
        handle.write(
            json.dumps(event, allow_nan=False) + "\n"
        )


def create_snapshot():
    """Preserve the existing data before modification."""

    initialize()

    if not DATA_DIR.is_dir():
        raise RuntimeError(
            "Data directory does not exist."
        )

    stamp = datetime.now(TIMEZONE).strftime(
        "%Y%m%d-%H%M%S"
    )

    snapshot = BACKUP_DIR / (
        f"snapshot-{stamp}-{uuid.uuid4().hex[:8]}"
    )

    temporary = snapshot.with_suffix(".partial")

    try:
        shutil.copytree(DATA_DIR, temporary)
        temporary.rename(snapshot)

    except BaseException:
        shutil.rmtree(
            temporary,
            ignore_errors=True,
        )
        raise

    return snapshot


def restore_snapshot(snapshot):
    """Restore data from a pre-refresh snapshot."""

    snapshot = Path(snapshot).resolve()

    if (
        snapshot.parent != BACKUP_DIR.resolve()
        or not snapshot.name.startswith("snapshot-")
        or not snapshot.is_dir()
    ):
        raise ValueError("Invalid recovery snapshot.")

    staging = Path(
        tempfile.mkdtemp(
            prefix=".restore-",
            dir=BASE_DIR,
        )
    )

    restored = staging / "data"

    displaced = BASE_DIR / (
        ".failed-data-" + uuid.uuid4().hex[:8]
    )

    try:
        shutil.copytree(snapshot, restored)

        if DATA_DIR.exists():
            DATA_DIR.rename(displaced)

        try:
            restored.rename(DATA_DIR)

        except BaseException:
            if displaced.exists():
                displaced.rename(DATA_DIR)
            raise

        if displaced.exists():
            shutil.rmtree(displaced)

    finally:
        shutil.rmtree(
            staging,
            ignore_errors=True,
        )


@contextmanager
def secondary_checkpoint():
    """Rollback secondary writes under the existing outer refresh lock."""
    snapshot = create_snapshot()
    try:
        yield
    except BaseException:
        # A failed restore must propagate beyond the partial-success handler.
        try:
            restore_snapshot(snapshot)
        except BaseException as exc:
            raise SecondaryRestoreFailure("Secondary rollback failed") from exc
        raise
    finally:
        # The outer protected refresh retains its own recovery snapshot.
        shutil.rmtree(snapshot, ignore_errors=True)


class SecondaryRestoreFailure(Exception):
    pass


def validate_json_files():
    """Check JSON readability, not semantic completeness."""

    required = (
        "league_analysis.json",
        "player_analysis.json",
        "transaction_analysis.json",
        "player_intelligence.json",
        "enhanced_manifest.json",
        "season_forecast.json",
        "goalie_acquisition.json",
        "guarded_transactions.json",
        "roster_simulation.json",
    )

    for filename in required:
        path = DATA_DIR / filename

        if not path.is_file():
            raise RuntimeError(
                f"Required output missing: {filename}"
            )

        with path.open() as handle:
            payload = json.load(handle)

        if not payload:
            raise RuntimeError(
                f"Required output empty: {filename}"
            )

    return True


def prune_snapshots():
    snapshots = sorted(
        (
            path for path in
            BACKUP_DIR.glob("snapshot-*")
            if path.is_dir()
            and not path.name.endswith(".partial")
        ),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )

    for snapshot in snapshots[MAX_BACKUPS:]:
        shutil.rmtree(snapshot)


@contextmanager
def protected_refresh(
    mode,
    target_date,
    validator=None,
    *,
    preflight=None,
    authorize=None,
):
    """Lock refresh and roll back on a handled failure."""

    with refresh_lock():
        import infrastructure.refresh_recovery_guard as recovery_guard

        recovery_guard.ensure_clear()

        if preflight is not None:
            preflight()

        from infrastructure.api_protection import enabled
        from infrastructure.refresh_cooldown import reserve_refresh

        if enabled():
            reserve_refresh(mode)

        if authorize is not None:
            authorize()

        started = timestamp()
        snapshot = create_snapshot()

        event = {
            "mode": str(mode),
            "target_date": str(target_date),
            "started_at": started,
            "snapshot": snapshot.name,
        }

        event["refresh_id"] = snapshot.name

        recovery_guard.begin(event)

        try:
            from infrastructure.refresh_context import refresh_context

            with refresh_context(snapshot.name):
                yield

                if validator is not None:
                    validator()

        except BaseException as exc:
            event["status"] = "FAILED"
            event["error_type"] = type(exc).__name__

            try:
                restore_snapshot(snapshot)
                event["rollback"] = "SUCCESS"

            except BaseException as recovery_error:
                event["rollback"] = "FAILED"
                event["finished_at"] = timestamp()
                record_event(event)

                raise RuntimeError(
                    "Refresh and rollback failed. "
                    f"Recovery snapshot: {snapshot}"
                ) from recovery_error

            event["finished_at"] = timestamp()
            record_event(event)

            recovery_guard.finish()

            raise

        else:
            event["status"] = "SUCCESS"
            event["finished_at"] = timestamp()

            event["duration_seconds"] = round(
                (
                    datetime.fromisoformat(
                        event["finished_at"]
                    )
                    - datetime.fromisoformat(
                        event["started_at"]
                    )
                ).total_seconds(),
                3,
            )

            if mode in ("quick", "full"):
                daily_path = DATA_DIR / (
                    f"gm_daily_{target_date}.json"
                )

                try:
                    daily = json.loads(
                        daily_path.read_text()
                    )

                    generated = datetime.fromisoformat(
                        daily["generated_at"]
                    )

                    started_at = datetime.fromisoformat(
                        event["started_at"]
                    )

                    if (
                        daily.get("date") == str(target_date)
                        and generated >= started_at
                    ):
                        event["data_quality"] = daily.get(
                            "refresh_quality", "UNKNOWN"
                        )

                        feed = daily.get("goalie_feed", {})

                        event["provider_warning_count"] = len(
                            feed.get("warnings") or []
                        )

                        event["provider_error"] = bool(
                            feed.get("error")
                        )

                    else:
                        event["data_quality"] = "NOT_UPDATED"

                except (OSError, ValueError, KeyError, TypeError):
                    event["data_quality"] = "UNKNOWN"

            elif mode == "cached":
                event["data_quality"] = "CACHED"

            record_event(event)

            recovery_guard.finish()

            prune_snapshots()


def show_status():
    initialize()

    print("=" * 65)
    print("FANTASY HOCKEY GM - REFRESH SAFETY")
    print("=" * 65)

    snapshots = sorted(
        BACKUP_DIR.glob("snapshot-*")
    )

    print("\nRecovery snapshots:")

    if snapshots:
        for snapshot in snapshots:
            print("-", snapshot.name)
    else:
        print("None created yet.")

    print("\nRecent refresh history:")

    if HISTORY_FILE.exists():
        lines = HISTORY_FILE.read_text().splitlines()

        for line in lines[-10:]:
            print(json.dumps(
                json.loads(line),
                indent=2,
            ))
    else:
        print("No refresh history yet.")

    print("\nNo external API requests performed.")
    print("No Yahoo transactions performed.")


if __name__ == "__main__":
    show_status()
