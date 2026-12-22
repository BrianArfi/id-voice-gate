# python-ok: public skill, runs on strangers' machines with no build step; plugin directories reject binaries
"""Verdict cache in one SQLite file, <data_dir>/cache.db. A broken or locked database only
means the judge is asked again: the cache never raises."""
import json
import os
import time


def path(data_dir):
    return os.path.join(data_dir, "cache.db")


def _connect(data_dir):
    import sqlite3
    db = sqlite3.connect(path(data_dir), timeout=10)
    db.execute("CREATE TABLE IF NOT EXISTS verdicts (key TEXT PRIMARY KEY, verdict TEXT, ts REAL)")
    return db


def _query(data_dir, work, default):
    import sqlite3
    try:
        db = _connect(data_dir)
        try:
            with db:
                return work(db)
        finally:
            db.close()
    except (sqlite3.Error, OSError, ValueError):
        return default


def get(data_dir, key):
    if not os.path.exists(path(data_dir)):
        return None

    def work(db):
        row = db.execute("SELECT verdict FROM verdicts WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else None
    return _query(data_dir, work, None)


def put(data_dir, key, verdict):
    _query(data_dir, lambda db: db.execute(
        "INSERT OR REPLACE INTO verdicts VALUES (?,?,?)",
        (key, json.dumps(verdict, ensure_ascii=False), time.time())), None)


def stats(data_dir):
    """-> {"path", "entries", "bytes"}."""
    p = path(data_dir)
    if not os.path.exists(p):
        return {"path": p, "entries": 0, "bytes": 0}
    n = _query(data_dir, lambda db: db.execute("SELECT COUNT(*) FROM verdicts").fetchone()[0], 0)
    return {"path": p, "entries": n, "bytes": os.path.getsize(p)}


def clear(data_dir):
    """Drop every verdict. -> how many were there."""
    n = stats(data_dir)["entries"]
    if n:
        _query(data_dir, lambda db: db.execute("DELETE FROM verdicts"), None)
    return n
