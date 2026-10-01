"""SQLite integrity checks and verified rotating backups."""
from __future__ import annotations

import os
import shutil
import sqlite3
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from config import get_settings

logger = logging.getLogger("vsb.maintenance")

def _database_path() -> Path:
    return Path(get_settings().sqlite_path).resolve()


def _backup_root() -> Path:
    configured = get_settings().backup_directory.strip()
    root = Path(configured).resolve() if configured else _database_path().parent / "backups"
    root.mkdir(parents=True, exist_ok=True)
    return root


def integrity_check(full: bool = False, path: Optional[Path] = None) -> tuple[bool, str]:
    target = path or _database_path()
    if not target.exists():
        return True, "new"
    connection = sqlite3.connect(str(target), timeout=5)
    try:
        pragma = "integrity_check" if full else "quick_check"
        rows = connection.execute(f"PRAGMA {pragma}").fetchall()
        messages = [str(row[0]) for row in rows]
        return messages == ["ok"], "; ".join(messages[:10])
    except sqlite3.DatabaseError as exc:
        return False, str(exc)
    finally:
        connection.close()


def create_backup(reason: str = "daily") -> Optional[Path]:
    source = _database_path()
    if not source.exists():
        return None
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    safe_reason = "".join(char for char in reason if char.isalnum() or char in "-_")[:32] or "manual"
    destination = _backup_root() / f"app-{safe_reason}-{timestamp}.db"
    source_connection = sqlite3.connect(str(source), timeout=30)
    destination_connection = sqlite3.connect(str(destination), timeout=30)
    try:
        source_connection.backup(destination_connection)
    finally:
        destination_connection.close()
        source_connection.close()
    healthy, message = integrity_check(full=False, path=destination)
    if not healthy:
        try:
            destination.unlink()
        except OSError:
            pass
        raise RuntimeError(f"SQLite backup verification failed: {message}")
    rotate_backups()
    return destination


def rotate_backups() -> None:
    files = sorted(
        _backup_root().glob("app-*.db"),
        key=lambda item: item.stat().st_mtime,
        reverse=True,
    )
    retained: set[Path] = set()
    daily_dates: set[str] = set()
    weekly_dates: set[str] = set()
    special = 0
    for file in files:
        stamp = datetime.fromtimestamp(file.stat().st_mtime, timezone.utc)
        name = file.name
        is_special = "-pre-update-" in name or "-pre-migration-" in name
        if is_special and special < 3:
            retained.add(file)
            special += 1
            continue
        day = stamp.date().isoformat()
        if day not in daily_dates and len(daily_dates) < 7:
            retained.add(file)
            daily_dates.add(day)
            continue
        week = f"{stamp.isocalendar().year}-{stamp.isocalendar().week}"
        if week not in weekly_dates and len(weekly_dates) < 4:
            retained.add(file)
            weekly_dates.add(week)
    for file in files:
        if file not in retained:
            try:
                file.unlink()
            except OSError:
                pass


def recover_if_needed() -> dict[str, str | bool]:
    database = _database_path()
    healthy, message = integrity_check(full=False)
    if healthy:
        return {"healthy": True, "recovered": False, "message": message}
    backups = sorted(
        _backup_root().glob("app-*.db"),
        key=lambda item: item.stat().st_mtime,
        reverse=True,
    )
    verified = next((item for item in backups if integrity_check(path=item)[0]), None)
    if verified is None:
        return {"healthy": False, "recovered": False, "message": message}
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    quarantine = database.with_name(f"{database.name}.corrupt-{timestamp}")
    if database.exists():
        os.replace(database, quarantine)
    for suffix in ("-wal", "-shm"):
        sidecar = Path(f"{database}{suffix}")
        if sidecar.exists():
            os.replace(sidecar, Path(f"{quarantine}{suffix}"))
    shutil.copy2(verified, database)
    restored, restored_message = integrity_check(full=True)
    return {
        "healthy": restored,
        "recovered": restored,
        "message": restored_message,
        "backup": str(verified),
        "quarantine": str(quarantine),
    }


def run_scheduled() -> dict[str, str | bool]:
    """Run bounded daily/weekly maintenance without exposing application data."""
    from database import runtime_store

    now = datetime.now(timezone.utc)
    result: dict[str, str | bool] = {"backup": False, "full_check": False}
    last_backup = runtime_store.get_maintenance_value("last_daily_backup")
    if last_backup != now.date().isoformat():
        backup = create_backup("daily")
        runtime_store.set_maintenance_value("last_daily_backup", now.date().isoformat())
        result["backup"] = backup is not None
    last_full = runtime_store.get_maintenance_value("last_full_integrity_check")
    should_check = True
    if last_full:
        try:
            should_check = datetime.fromisoformat(last_full) <= now - timedelta(days=7)
        except ValueError:
            should_check = True
    if should_check:
        healthy, message = integrity_check(full=True)
        runtime_store.set_maintenance_value("last_full_integrity_check", now.isoformat())
        runtime_store.set_maintenance_value("last_full_integrity_result", message[:500])
        result["full_check"] = True
        result["healthy"] = healthy
        if not healthy:
            logger.error("weekly_integrity_check_failed message=%s", message[:500])
    runtime_store.cleanup()
    return result
