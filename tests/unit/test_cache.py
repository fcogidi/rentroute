from __future__ import annotations

import sqlite3

from rentroute.api.models import CacheMode
from rentroute.infra.cache import SqliteCache
from tests.helpers import FakeClock


def test_roundtrip_ttl_version_and_clear(tmp_path) -> None:
    clock = FakeClock()
    cache = SqliteCache(tmp_path / "cache.db", clock=clock)
    cache.set("ns", "key", {"value": 1}, ttl=10)
    assert cache.get("ns", "key").hit
    assert cache.get("ns", "key").value == {"value": 1}
    assert not cache.get("ns", "other").hit
    assert not cache.get("ns", "key", version=2).hit
    clock.advance(11)
    assert not cache.get("ns", "key").hit
    cache.set("ns", "keep", "v")
    cache.clear()
    assert not cache.get("ns", "keep").hit


def test_corrupt_or_malformed_entries_become_misses(tmp_path) -> None:
    path = tmp_path / "cache.db"
    path.write_text("not a database", encoding="utf-8")
    cache = SqliteCache(path)
    assert not cache.get("ns", "key").hit
    cache.set("ns", "key", "value")
    assert cache.get("ns", "key").value == "value"

    database = sqlite3.connect(path)
    database.execute(
        "UPDATE cache_entries SET payload = ? WHERE namespace = ? AND key = ?",
        ("{bad json", "ns", "key"),
    )
    database.commit()
    database.close()
    assert not cache.get("ns", "key").hit


def test_disabled_and_cache_only_modes_do_not_write(tmp_path) -> None:
    clock = FakeClock()
    normal = SqliteCache(tmp_path / "cache.db", clock=clock)
    normal.set("ns", "key", "value")

    disabled = SqliteCache(tmp_path / "cache.db", mode=CacheMode.DISABLED, clock=clock)
    assert not disabled.get("ns", "key").hit
    disabled.set("ns", "new", "value")
    assert not normal.get("ns", "new").hit

    cache_only = SqliteCache(tmp_path / "cache.db", mode=CacheMode.CACHE_ONLY, clock=clock)
    assert cache_only.get("ns", "key").value == "value"
    cache_only.set("ns", "another", "value")
    assert not normal.get("ns", "another").hit
    assert not SqliteCache(tmp_path / "missing.db", mode=CacheMode.CACHE_ONLY).get("ns", "x").hit


def test_migrates_empty_database_to_v1(tmp_path) -> None:
    path = tmp_path / "cache.db"
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA user_version = 0")
    connection.close()
    cache = SqliteCache(path)
    cache.set("ns", "key", "value")
    connection = sqlite3.connect(path)
    assert connection.execute("PRAGMA user_version").fetchone()[0] == 1
    connection.close()
    assert cache.get("ns", "key").value == "value"
