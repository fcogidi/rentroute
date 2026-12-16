from __future__ import annotations

import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Any

from ..api.models import CacheMode
from ..api.protocols import CacheEntry, Clock
from .clock import SystemClock

_SCHEMA_VERSION = 1


class SqliteCache:
    """SQLite-backed normalized cache shared by local processes."""

    def __init__(
        self,
        path: str | Path,
        *,
        mode: CacheMode = CacheMode.NORMAL,
        clock: Clock | None = None,
    ) -> None:
        self.path = Path(path)
        self.mode = CacheMode(mode)
        self.clock = clock or SystemClock()

    def get(self, namespace: str, key: str, *, version: int = 1) -> CacheEntry:
        if self.mode is CacheMode.DISABLED or not self.path.exists():
            return CacheEntry.miss()
        try:
            with closing(self._connect(readonly=True)) as connection:
                row = connection.execute(
                    "SELECT payload, payload_version, expires_at FROM cache_entries "
                    "WHERE namespace = ? AND key = ?",
                    (namespace, key),
                ).fetchone()
                if row is None:
                    return CacheEntry.miss()
                payload, payload_version, expires_at = row
                if payload_version != version:
                    return CacheEntry.miss()
                now = self.clock.now().timestamp()
                if expires_at is not None and expires_at <= now:
                    return CacheEntry.miss()
                return CacheEntry(True, json.loads(payload))
        except (OSError, sqlite3.Error, ValueError, TypeError):
            return CacheEntry.miss()

    def set(
        self,
        namespace: str,
        key: str,
        value: Any,
        *,
        ttl: float | None = None,
        version: int = 1,
    ) -> None:
        if self.mode is not CacheMode.NORMAL:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            payload = json.dumps(value, ensure_ascii=False, sort_keys=True)
            now = self.clock.now().timestamp()
            expires_at = now + ttl if ttl is not None else None
        except (OSError, TypeError, ValueError):
            return
        for attempt in range(4):
            try:
                with closing(self._connect()) as connection:
                    self._ensure_schema(connection)
                    connection.execute(
                        "INSERT INTO cache_entries "
                        "(namespace, key, payload, payload_version, created_at, expires_at) "
                        "VALUES (?, ?, ?, ?, ?, ?) "
                        "ON CONFLICT(namespace, key) DO UPDATE SET "
                        "payload = excluded.payload, payload_version = excluded.payload_version, "
                        "created_at = excluded.created_at, expires_at = excluded.expires_at",
                        (namespace, key, payload, version, now, expires_at),
                    )
                    connection.execute(
                        "DELETE FROM cache_entries "
                        "WHERE expires_at IS NOT NULL AND expires_at <= ?",
                        (now,),
                    )
                    connection.commit()
                return
            except sqlite3.OperationalError as exc:
                if attempt < 3 and any(marker in str(exc).lower() for marker in ("locked", "busy")):
                    time.sleep(0.05 * (attempt + 1))
                    continue
                return
            except sqlite3.DatabaseError:
                # A corrupt database file is discarded and recreated.
                try:
                    self.path.unlink(missing_ok=True)
                except OSError:
                    return
                continue
            except OSError:
                return

    def clear(self) -> None:
        if not self.path.exists():
            return
        try:
            with closing(self._connect()) as connection:
                connection.execute("DELETE FROM cache_entries")
                connection.commit()
            return
        except (OSError, sqlite3.Error):
            self.path.unlink(missing_ok=True)

    def _connect(self, *, readonly: bool = False) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=5.0, check_same_thread=False)
        connection.execute("PRAGMA busy_timeout = 5000")
        return connection

    def _ensure_schema(self, connection: sqlite3.Connection) -> None:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version == _SCHEMA_VERSION:
            return
        if version != 0:
            raise sqlite3.DatabaseError(f"unsupported cache schema version {version}")
        try:
            connection.execute("PRAGMA journal_mode = WAL")
        except sqlite3.OperationalError:
            # Another process may be creating the schema; busy_timeout still
            # serializes writes under the default journal mode.
            pass
        connection.execute(
            "CREATE TABLE IF NOT EXISTS cache_entries ("
            "namespace TEXT NOT NULL, "
            "key TEXT NOT NULL, "
            "payload TEXT NOT NULL, "
            "payload_version INTEGER NOT NULL, "
            "created_at REAL NOT NULL, "
            "expires_at REAL, "
            "PRIMARY KEY (namespace, key)"
            ")"
        )
        connection.execute("PRAGMA user_version = 1")
