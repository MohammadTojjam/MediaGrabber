from __future__ import annotations

import sqlite3
import threading
import time

from . import config

_conn: sqlite3.Connection | None = None
_lock = threading.Lock()


def init() -> None:
    global _conn
    _conn = sqlite3.connect(config.DB_PATH, check_same_thread=False)
    _conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_seen INTEGER,
            last_seen INTEGER,
            downloads INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS cache (
            video_id TEXT,
            kind TEXT,
            quality INTEGER,
            file_id TEXT,
            ftype TEXT,
            title TEXT,
            created INTEGER,
            PRIMARY KEY (video_id, kind, quality)
        );
        CREATE TABLE IF NOT EXISTS history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            video_id TEXT NOT NULL,
            title TEXT,
            kind TEXT NOT NULL,
            quality INTEGER NOT NULL,
            source TEXT NOT NULL,
            created_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_history_user_created_at
            ON history(user_id, created_at DESC, id DESC);
        """
    )
    _conn.commit()


def _run(sql: str, params: tuple = ()) -> list:
    assert _conn is not None, "db.init() was not called"
    with _lock:
        cur = _conn.execute(sql, params)
        _conn.commit()
        return cur.fetchall()


def touch_user(user_id: int, username: str | None) -> None:
    now = int(time.time())
    _run(
        """INSERT INTO users (user_id, username, first_seen, last_seen)
           VALUES (?, ?, ?, ?)
           ON CONFLICT(user_id) DO UPDATE SET username=excluded.username, last_seen=excluded.last_seen""",
        (user_id, username, now, now),
    )


def add_download(user_id: int) -> None:
    _run("UPDATE users SET downloads = downloads + 1 WHERE user_id = ?", (user_id,))


def get_cached(video_id: str, kind: str, quality: int) -> tuple[str, str, str] | None:
    rows = _run(
        "SELECT file_id, ftype, title FROM cache WHERE video_id=? AND kind=? AND quality=?",
        (video_id, kind, quality),
    )
    return rows[0] if rows else None


def set_cached(video_id: str, kind: str, quality: int, file_id: str, ftype: str, title: str) -> None:
    _run(
        "INSERT OR REPLACE INTO cache VALUES (?, ?, ?, ?, ?, ?, ?)",
        (video_id, kind, quality, file_id, ftype, title, int(time.time())),
    )


def stats() -> dict:
    users = _run("SELECT COUNT(*) FROM users")[0][0]
    downloads = _run("SELECT COALESCE(SUM(downloads), 0) FROM users")[0][0]
    cached = _run("SELECT COUNT(*) FROM cache")[0][0]
    day_ago = int(time.time()) - 86400
    active = _run("SELECT COUNT(*) FROM users WHERE last_seen > ?", (day_ago,))[0][0]
    return {"users": users, "downloads": downloads, "cached": cached, "active_24h": active}


def add_history(user_id: int, video_id: str, title: str | None, kind: str, quality: int, source: str) -> None:
    _run(
        """INSERT INTO history (user_id, video_id, title, kind, quality, source, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (user_id, video_id, title, kind, quality, source, int(time.time())),
    )


def count_history(user_id: int) -> int:
    rows = _run("SELECT COUNT(*) FROM history WHERE user_id = ?", (user_id,))
    return int(rows[0][0]) if rows else 0


def get_history_page(user_id: int, limit: int, offset: int) -> list[tuple]:
    return _run(
        """SELECT id, video_id, title, kind, quality, source, created_at
           FROM history
           WHERE user_id = ?
           ORDER BY created_at DESC, id DESC
           LIMIT ? OFFSET ?""",
        (user_id, limit, offset),
    )