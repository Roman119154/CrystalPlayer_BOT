from __future__ import annotations

import asyncio
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from bot.config import config


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso_now() -> str:
    return _utc_now().isoformat()


class Database:
    def __init__(self, db_path: Path = config.db_path) -> None:
        self.db_path = db_path
        self._lock = asyncio.Lock()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_sync(self) -> None:
        with self._connect() as conn:
            users_exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='users';"
            ).fetchone()
            if users_exists:
                user_cols = {
                    row["name"] for row in conn.execute("PRAGMA table_info(users);").fetchall()
                }
                if "user_id" not in user_cols:
                    conn.execute("DROP TABLE IF EXISTS history;")
                    conn.execute("DROP TABLE users;")

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id INTEGER PRIMARY KEY,
                    lang TEXT NOT NULL DEFAULT 'uk',
                    is_premium INTEGER NOT NULL DEFAULT 0,
                    premium_until TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )
            user_cols = {
                row["name"] for row in conn.execute("PRAGMA table_info(users);").fetchall()
            }
            if "lang" not in user_cols:
                conn.execute("ALTER TABLE users ADD COLUMN lang TEXT NOT NULL DEFAULT 'uk';")
            if "is_premium" not in user_cols:
                conn.execute("ALTER TABLE users ADD COLUMN is_premium INTEGER NOT NULL DEFAULT 0;")
            if "premium_until" not in user_cols:
                conn.execute("ALTER TABLE users ADD COLUMN premium_until TEXT;")
            if "created_at" not in user_cols:
                conn.execute("ALTER TABLE users ADD COLUMN created_at TEXT NOT NULL DEFAULT '';")
            if "updated_at" not in user_cols:
                conn.execute("ALTER TABLE users ADD COLUMN updated_at TEXT NOT NULL DEFAULT '';")

            tracks_exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='tracks';"
            ).fetchone()
            if tracks_exists:
                track_cols = {
                    row["name"] for row in conn.execute("PRAGMA table_info(tracks);").fetchall()
                }
                if "source_id" not in track_cols:
                    conn.execute("DROP TABLE tracks;")

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tracks (
                    source_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    artist TEXT NOT NULL,
                    duration INTEGER NOT NULL DEFAULT 0,
                    webpage_url TEXT NOT NULL,
                    file_id TEXT,
                    updated_at TEXT NOT NULL
                );
                """
            )

            history_exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='history';"
            ).fetchone()
            if history_exists:
                hist_cols = {
                    row["name"] for row in conn.execute("PRAGMA table_info(history);").fetchall()
                }
                if (
                    "user_id" not in hist_cols
                    or "track_title" not in hist_cols
                    or "created_at" not in hist_cols
                ):
                    conn.execute("DROP TABLE history;")

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    track_title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users (user_id) ON DELETE CASCADE
                );
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_history_user_id ON history (user_id, id DESC);"
            )
            conn.commit()

    async def init(self) -> None:
        async with self._lock:
            await asyncio.to_thread(self._init_sync)

    def _ensure_user_sync(self, user_id: int) -> dict[str, Any]:
        now = _iso_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO users (user_id, lang, is_premium, premium_until, created_at, updated_at)
                VALUES (?, 'uk', 0, NULL, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET updated_at = excluded.updated_at;
                """,
                (user_id, now, now),
            )
            row = conn.execute("SELECT * FROM users WHERE user_id = ?;", (user_id,)).fetchone()
            conn.commit()
            return dict(row) if row else {
                "user_id": user_id,
                "lang": "uk",
                "is_premium": 0,
                "premium_until": None,
            }

    async def ensure_user(self, user_id: int) -> dict[str, Any]:
        async with self._lock:
            return await asyncio.to_thread(self._ensure_user_sync, user_id)

    def _get_user_lang_sync(self, user_id: int) -> str:
        with self._connect() as conn:
            row = conn.execute("SELECT lang FROM users WHERE user_id = ?;", (user_id,)).fetchone()
            if row and row["lang"] in ("uk", "en", "de"):
                return str(row["lang"])
            return "uk"

    async def get_user_lang(self, user_id: int) -> str:
        async with self._lock:
            return await asyncio.to_thread(self._get_user_lang_sync, user_id)

    def _set_user_lang_sync(self, user_id: int, lang: str) -> str:
        valid_lang = lang if lang in ("uk", "en", "de") else "uk"
        now = _iso_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO users (user_id, lang, is_premium, premium_until, created_at, updated_at)
                VALUES (?, ?, 0, NULL, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    lang = excluded.lang,
                    updated_at = excluded.updated_at;
                """,
                (user_id, valid_lang, now, now),
            )
            conn.commit()
            return valid_lang

    async def set_user_lang(self, user_id: int, lang: str) -> str:
        async with self._lock:
            return await asyncio.to_thread(self._set_user_lang_sync, user_id, lang)

    def _has_active_premium_sync(self, user_id: int) -> bool:
        now_dt = _utc_now()
        now_iso = now_dt.isoformat()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT is_premium, premium_until FROM users WHERE user_id = ?;",
                (user_id,),
            ).fetchone()
            if not row or not row["is_premium"]:
                return False

            until_raw = row["premium_until"]
            if not until_raw:
                return True

            try:
                until_dt = datetime.fromisoformat(str(until_raw))
                if until_dt.tzinfo is None:
                    until_dt = until_dt.replace(tzinfo=timezone.utc)
                if until_dt > now_dt:
                    return True
            except ValueError:
                return False

            conn.execute(
                "UPDATE users SET is_premium = 0, updated_at = ? WHERE user_id = ?;",
                (now_iso, user_id),
            )
            conn.commit()
            return False

    async def has_active_premium(self, user_id: int) -> bool:
        async with self._lock:
            return await asyncio.to_thread(self._has_active_premium_sync, user_id)

    def _grant_premium_days_sync(self, user_id: int, days: int) -> str:
        now_dt = _utc_now()
        base_dt = now_dt
        with self._connect() as conn:
            row = conn.execute(
                "SELECT is_premium, premium_until FROM users WHERE user_id = ?;",
                (user_id,),
            ).fetchone()
            if row and row["is_premium"] and row["premium_until"]:
                try:
                    current_until = datetime.fromisoformat(str(row["premium_until"]))
                    if current_until.tzinfo is None:
                        current_until = current_until.replace(tzinfo=timezone.utc)
                    if current_until > now_dt:
                        base_dt = current_until
                except ValueError:
                    pass

            new_until = base_dt + timedelta(days=max(1, days))
            new_until_iso = new_until.isoformat()
            conn.execute(
                """
                INSERT INTO users (user_id, lang, is_premium, premium_until, created_at, updated_at)
                VALUES (?, 'uk', 1, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    is_premium = 1,
                    premium_until = excluded.premium_until,
                    updated_at = excluded.updated_at;
                """,
                (user_id, new_until_iso, now_dt.isoformat(), now_dt.isoformat()),
            )
            conn.commit()
            return new_until_iso

    async def grant_premium_days(self, user_id: int, days: int) -> str:
        async with self._lock:
            return await asyncio.to_thread(self._grant_premium_days_sync, user_id, days)

    def _upsert_track_sync(
        self,
        source_id: str,
        title: str,
        artist: str,
        duration: int,
        webpage_url: str,
    ) -> None:
        now = _iso_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO tracks (source_id, title, artist, duration, webpage_url, file_id, updated_at)
                VALUES (?, ?, ?, ?, ?, NULL, ?)
                ON CONFLICT(source_id) DO UPDATE SET
                    title = excluded.title,
                    artist = excluded.artist,
                    duration = CASE WHEN excluded.duration > 0 THEN excluded.duration ELSE tracks.duration END,
                    webpage_url = excluded.webpage_url,
                    updated_at = excluded.updated_at;
                """,
                (source_id, title, artist, max(0, int(duration)), webpage_url, now),
            )
            conn.commit()

    async def upsert_track(
        self,
        source_id: str,
        title: str,
        artist: str,
        duration: int,
        webpage_url: str,
    ) -> None:
        async with self._lock:
            await asyncio.to_thread(
                self._upsert_track_sync,
                source_id,
                title,
                artist,
                duration,
                webpage_url,
            )

    def _get_cached_file_id_sync(self, source_id: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT file_id FROM tracks WHERE source_id = ?;",
                (source_id,),
            ).fetchone()
            if row and row["file_id"]:
                return str(row["file_id"])
            return None

    async def get_cached_file_id(self, source_id: str) -> str | None:
        async with self._lock:
            return await asyncio.to_thread(self._get_cached_file_id_sync, source_id)

    def _save_cached_file_id_sync(
        self,
        source_id: str,
        title: str,
        artist: str,
        duration: int,
        webpage_url: str,
        file_id: str,
    ) -> None:
        now = _iso_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO tracks (source_id, title, artist, duration, webpage_url, file_id, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_id) DO UPDATE SET
                    title = excluded.title,
                    artist = excluded.artist,
                    duration = CASE WHEN excluded.duration > 0 THEN excluded.duration ELSE tracks.duration END,
                    webpage_url = excluded.webpage_url,
                    file_id = excluded.file_id,
                    updated_at = excluded.updated_at;
                """,
                (source_id, title, artist, max(0, int(duration)), webpage_url, file_id, now),
            )
            conn.commit()

    async def save_cached_file_id(
        self,
        source_id: str,
        title: str,
        artist: str,
        duration: int,
        webpage_url: str,
        file_id: str,
    ) -> None:
        async with self._lock:
            await asyncio.to_thread(
                self._save_cached_file_id_sync,
                source_id,
                title,
                artist,
                duration,
                webpage_url,
                file_id,
            )

    def _add_history_sync(self, user_id: int, track_title: str) -> None:
        now = _iso_now()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO history (user_id, track_title, created_at) VALUES (?, ?, ?);",
                (user_id, track_title, now),
            )
            conn.commit()

    async def add_history(self, user_id: int, track_title: str) -> None:
        async with self._lock:
            await asyncio.to_thread(self._add_history_sync, user_id, track_title)


db = Database()