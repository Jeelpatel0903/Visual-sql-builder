"""Shared, production-safe SQLite connection helpers.

Every application-owned store uses the same WAL, timeout, foreign-key and
rollback behaviour.  Keeping this in one module prevents one feature from
silently weakening another feature's durability guarantees.
"""
from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from typing import Callable, Iterator, TypeVar

from config import get_settings

T = TypeVar("T")
_LOCK_RETRY_DELAYS = (0.05, 0.15, 0.35)


def connect() -> sqlite3.Connection:
    connection = sqlite3.connect(get_settings().sqlite_path, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA busy_timeout = 30000")
    connection.execute("PRAGMA synchronous = NORMAL")
    return connection


@contextmanager
def transaction() -> Iterator[sqlite3.Connection]:
    connection = connect()
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def retry_locked(operation: Callable[[], T]) -> T:
    """Retry the small class of transient WAL lock errors with a hard bound."""
    for attempt, delay in enumerate((*_LOCK_RETRY_DELAYS, 0.0)):
        try:
            return operation()
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc).casefold() or attempt == len(_LOCK_RETRY_DELAYS):
                raise
            time.sleep(delay)
    raise AssertionError("unreachable")
