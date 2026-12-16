from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_separate_processes_share_sqlite_cache(tmp_path) -> None:
    script = (
        "import sys\n"
        "from rentroute.infra.cache import SqliteCache\n"
        "path = sys.argv[1]\n"
        "worker = sys.argv[2]\n"
        "cache = SqliteCache(path)\n"
        "for index in range(20):\n"
        "    cache.set('shared', f'{worker}-{index}', {'n': index})\n"
    )
    path = tmp_path / "cache.db"
    processes = [
        subprocess.Popen([sys.executable, "-c", script, str(path), worker], cwd=ROOT)
        for worker in ("a", "b")
    ]
    assert [process.wait(timeout=30) for process in processes] == [0, 0]

    check = (
        "import sys, json\n"
        "from rentroute.infra.cache import SqliteCache\n"
        "cache = SqliteCache(sys.argv[1])\n"
        "values = [\n"
        "    cache.get('shared', f'{worker}-{i}').value\n"
        "    for worker in ('a', 'b') for i in range(20)\n"
        "]\n"
        "print(json.dumps(values))\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", check, str(path)],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    payload = __import__("json").loads(completed.stdout)
    assert all(item is not None for item in payload)
