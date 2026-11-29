import asyncio
import contextlib
import json
import sqlite3
import time
from pathlib import Path
from typing import Any


class Database:
    """Thread-safe SQLite wrapper for Spotify OAuth tokens and download jobs."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._lock = asyncio.Lock()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    async def init(self) -> None:
        async with self._lock:
            await asyncio.to_thread(self._init_sync)

    def _init_sync(self) -> None:
        with contextlib.closing(self._connect()) as conn, conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS spotify_tokens (
                    telegram_user_id INTEGER PRIMARY KEY,
                    access_token TEXT NOT NULL,
                    refresh_token TEXT NOT NULL,
                    expires_at REAL NOT NULL,
                    scope TEXT NOT NULL DEFAULT '',
                    spotify_user_id TEXT NOT NULL DEFAULT '',
                    display_name TEXT NOT NULL DEFAULT '',
                    avatar_url TEXT NOT NULL DEFAULT '',
                    updated_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS download_jobs (
                    job_id TEXT PRIMARY KEY,
                    telegram_user_id INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    artist TEXT NOT NULL,
                    status TEXT NOT NULL,
                    error_message TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS saved_playlists (
                    telegram_user_id INTEGER NOT NULL,
                    playlist_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    owner TEXT NOT NULL DEFAULT '',
                    cover_url TEXT NOT NULL DEFAULT '',
                    spotify_url TEXT NOT NULL DEFAULT '',
                    tracks_json TEXT NOT NULL DEFAULT '[]',
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (telegram_user_id, playlist_id)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS saved_tracks (
                    telegram_user_id INTEGER NOT NULL,
                    track_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    artist TEXT NOT NULL,
                    album TEXT NOT NULL DEFAULT '',
                    cover_url TEXT NOT NULL DEFAULT '',
                    duration_ms INTEGER NOT NULL DEFAULT 0,
                    spotify_url TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    PRIMARY KEY (telegram_user_id, track_id)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS cached_telegram_audio (
                    track_key TEXT PRIMARY KEY,
                    file_id TEXT NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    performer TEXT NOT NULL DEFAULT '',
                    duration INTEGER NOT NULL DEFAULT 0,
                    updated_at REAL NOT NULL
                )
                """
            )

    async def upsert_tokens(
        self,
        telegram_user_id: int,
        access_token: str,
        refresh_token: str,
        expires_at: float,
        scope: str = "",
        spotify_user_id: str = "",
        display_name: str = "",
        avatar_url: str = "",
    ) -> None:
        async with self._lock:
            await asyncio.to_thread(
                self._upsert_tokens_sync,
                telegram_user_id,
                access_token,
                refresh_token,
                expires_at,
                scope,
                spotify_user_id,
                display_name,
                avatar_url,
            )

    def _upsert_tokens_sync(
        self,
        telegram_user_id: int,
        access_token: str,
        refresh_token: str,
        expires_at: float,
        scope: str,
        spotify_user_id: str,
        display_name: str,
        avatar_url: str,
    ) -> None:
        now = time.time()
        with contextlib.closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO spotify_tokens (
                    telegram_user_id, access_token, refresh_token, expires_at,
                    scope, spotify_user_id, display_name, avatar_url, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(telegram_user_id) DO UPDATE SET
                    access_token = excluded.access_token,
                    refresh_token = CASE
                        WHEN excluded.refresh_token != '' THEN excluded.refresh_token
                        ELSE spotify_tokens.refresh_token
                    END,
                    expires_at = excluded.expires_at,
                    scope = CASE
                        WHEN excluded.scope != '' THEN excluded.scope
                        ELSE spotify_tokens.scope
                    END,
                    spotify_user_id = CASE
                        WHEN excluded.spotify_user_id != '' THEN excluded.spotify_user_id
                        ELSE spotify_tokens.spotify_user_id
                    END,
                    display_name = CASE
                        WHEN excluded.display_name != '' THEN excluded.display_name
                        ELSE spotify_tokens.display_name
                    END,
                    avatar_url = CASE
                        WHEN excluded.avatar_url != '' THEN excluded.avatar_url
                        ELSE spotify_tokens.avatar_url
                    END,
                    updated_at = excluded.updated_at
                """,
                (
                    telegram_user_id,
                    access_token,
                    refresh_token,
                    expires_at,
                    scope,
                    spotify_user_id,
                    display_name,
                    avatar_url,
                    now,
                ),
            )
            conn.commit()

    async def get_tokens(self, telegram_user_id: int) -> dict[str, Any] | None:
        async with self._lock:
            return await asyncio.to_thread(self._get_tokens_sync, telegram_user_id)

    def _get_tokens_sync(self, telegram_user_id: int) -> dict[str, Any] | None:
        with contextlib.closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM spotify_tokens WHERE telegram_user_id = ?",
                (telegram_user_id,),
            ).fetchone()
            return dict(row) if row else None

    async def delete_tokens(self, telegram_user_id: int) -> None:
        async with self._lock:
            await asyncio.to_thread(self._delete_tokens_sync, telegram_user_id)

    def _delete_tokens_sync(self, telegram_user_id: int) -> None:
        with contextlib.closing(self._connect()) as conn, conn:
            conn.execute(
                "DELETE FROM spotify_tokens WHERE telegram_user_id = ?",
                (telegram_user_id,),
            )

    async def create_download_job(
        self, job_id: str, telegram_user_id: int, title: str, artist: str
    ) -> None:
        async with self._lock:
            await asyncio.to_thread(
                self._create_download_job_sync, job_id, telegram_user_id, title, artist
            )

    def _create_download_job_sync(
        self, job_id: str, telegram_user_id: int, title: str, artist: str
    ) -> None:
        now = time.time()
        with contextlib.closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO download_jobs (
                    job_id, telegram_user_id, title, artist, status, error_message, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, 'queued', '', ?, ?)
                """,
                (job_id, telegram_user_id, title, artist, now, now),
            )
            conn.commit()

    async def update_download_job(
        self, job_id: str, status: str, error_message: str = ""
    ) -> None:
        async with self._lock:
            await asyncio.to_thread(
                self._update_download_job_sync, job_id, status, error_message
            )

    def _update_download_job_sync(
        self, job_id: str, status: str, error_message: str
    ) -> None:
        with contextlib.closing(self._connect()) as conn, conn:
            conn.execute(
                """
                UPDATE download_jobs
                SET status = ?, error_message = ?, updated_at = ?
                WHERE job_id = ?
                """,
                (status, error_message, time.time(), job_id),
            )

    async def get_download_job(self, job_id: str) -> dict[str, Any] | None:
        async with self._lock:
            return await asyncio.to_thread(self._get_download_job_sync, job_id)

    def _get_download_job_sync(self, job_id: str) -> dict[str, Any] | None:
        with contextlib.closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM download_jobs WHERE job_id = ?",
                (job_id,),
            ).fetchone()
            return dict(row) if row else None

    async def save_public_playlist(
        self,
        telegram_user_id: int,
        playlist_id: str,
        name: str,
        owner: str,
        cover_url: str,
        spotify_url: str,
        tracks: list[dict[str, Any]],
    ) -> None:
        async with self._lock:
            await asyncio.to_thread(
                self._save_public_playlist_sync,
                telegram_user_id,
                playlist_id,
                name,
                owner,
                cover_url,
                spotify_url,
                json.dumps(tracks),
            )

    def _save_public_playlist_sync(
        self,
        telegram_user_id: int,
        playlist_id: str,
        name: str,
        owner: str,
        cover_url: str,
        spotify_url: str,
        tracks_json: str,
    ) -> None:
        with contextlib.closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO saved_playlists (
                    telegram_user_id, playlist_id, name, owner, cover_url, spotify_url, tracks_json, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(telegram_user_id, playlist_id) DO UPDATE SET
                    name = excluded.name,
                    owner = excluded.owner,
                    cover_url = excluded.cover_url,
                    spotify_url = excluded.spotify_url,
                    tracks_json = excluded.tracks_json,
                    updated_at = excluded.updated_at
                """,
                (
                    telegram_user_id,
                    playlist_id,
                    name,
                    owner,
                    cover_url,
                    spotify_url,
                    tracks_json,
                    time.time(),
                ),
            )

    async def list_public_playlists(self, telegram_user_id: int) -> list[dict[str, Any]]:
        async with self._lock:
            return await asyncio.to_thread(self._list_public_playlists_sync, telegram_user_id)

    def _list_public_playlists_sync(self, telegram_user_id: int) -> list[dict[str, Any]]:
        with contextlib.closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT playlist_id, name, owner, cover_url, spotify_url, tracks_json, updated_at
                FROM saved_playlists
                WHERE telegram_user_id = ?
                ORDER BY updated_at DESC
                """,
                (telegram_user_id,),
            ).fetchall()
            result = []
            for row in rows:
                tracks = json.loads(row["tracks_json"] or "[]")
                result.append(
                    {
                        "id": row["playlist_id"],
                        "name": row["name"],
                        "description": "",
                        "cover_url": row["cover_url"],
                        "track_count": len(tracks),
                        "owner": row["owner"],
                        "spotify_url": row["spotify_url"],
                    }
                )
            return result

    async def get_public_playlist(
        self, telegram_user_id: int, playlist_id: str
    ) -> dict[str, Any] | None:
        async with self._lock:
            return await asyncio.to_thread(
                self._get_public_playlist_sync, telegram_user_id, playlist_id
            )

    def _get_public_playlist_sync(
        self, telegram_user_id: int, playlist_id: str
    ) -> dict[str, Any] | None:
        with contextlib.closing(self._connect()) as conn:
            row = conn.execute(
                """
                SELECT playlist_id, name, owner, cover_url, spotify_url, tracks_json
                FROM saved_playlists
                WHERE telegram_user_id = ? AND playlist_id = ?
                """,
                (telegram_user_id, playlist_id),
            ).fetchone()
            if not row:
                return None
            return {
                "id": row["playlist_id"],
                "name": row["name"],
                "owner": row["owner"],
                "cover_url": row["cover_url"],
                "spotify_url": row["spotify_url"],
                "tracks": json.loads(row["tracks_json"] or "[]"),
            }

    async def delete_public_playlist(self, telegram_user_id: int, playlist_id: str) -> None:
        async with self._lock:
            await asyncio.to_thread(
                self._delete_public_playlist_sync, telegram_user_id, playlist_id
            )

    def _delete_public_playlist_sync(self, telegram_user_id: int, playlist_id: str) -> None:
        with contextlib.closing(self._connect()) as conn, conn:
            conn.execute(
                "DELETE FROM saved_playlists WHERE telegram_user_id = ? AND playlist_id = ?",
                (telegram_user_id, playlist_id),
            )

    async def save_favorite_track(self, telegram_user_id: int, track: dict[str, Any]) -> None:
        async with self._lock:
            await asyncio.to_thread(self._save_favorite_track_sync, telegram_user_id, track)

    def _save_favorite_track_sync(self, telegram_user_id: int, track: dict[str, Any]) -> None:
        with contextlib.closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO saved_tracks (
                    telegram_user_id, track_id, title, artist, album, cover_url, duration_ms, spotify_url, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(telegram_user_id, track_id) DO UPDATE SET
                    title = excluded.title,
                    artist = excluded.artist,
                    album = excluded.album,
                    cover_url = excluded.cover_url,
                    duration_ms = excluded.duration_ms,
                    spotify_url = excluded.spotify_url
                """,
                (
                    telegram_user_id,
                    track["id"],
                    track["title"],
                    track["artist"],
                    track.get("album", ""),
                    track.get("cover_url", ""),
                    int(track.get("duration_ms") or 0),
                    track.get("spotify_url", ""),
                    time.time(),
                ),
            )

    async def list_favorite_tracks(self, telegram_user_id: int) -> list[dict[str, Any]]:
        async with self._lock:
            return await asyncio.to_thread(self._list_favorite_tracks_sync, telegram_user_id)

    def _list_favorite_tracks_sync(self, telegram_user_id: int) -> list[dict[str, Any]]:
        with contextlib.closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT track_id, title, artist, album, cover_url, duration_ms, spotify_url
                FROM saved_tracks
                WHERE telegram_user_id = ?
                ORDER BY created_at DESC
                """,
                (telegram_user_id,),
            ).fetchall()
            return [
                {
                    "id": row["track_id"],
                    "title": row["title"],
                    "artist": row["artist"],
                    "artists": [a.strip() for a in row["artist"].split(",") if a.strip()],
                    "album": row["album"],
                    "cover_url": row["cover_url"],
                    "duration_ms": int(row["duration_ms"] or 0),
                    "spotify_url": row["spotify_url"],
                }
                for row in rows
            ]

    async def delete_favorite_track(self, telegram_user_id: int, track_id: str) -> None:
        async with self._lock:
            await asyncio.to_thread(self._delete_favorite_track_sync, telegram_user_id, track_id)

    def _delete_favorite_track_sync(self, telegram_user_id: int, track_id: str) -> None:
        with contextlib.closing(self._connect()) as conn, conn:
            conn.execute(
                "DELETE FROM saved_tracks WHERE telegram_user_id = ? AND track_id = ?",
                (telegram_user_id, track_id),
            )

    async def get_cached_audio(self, track_key: str) -> dict[str, Any] | None:
        async with self._lock:
            return await asyncio.to_thread(self._get_cached_audio_sync, track_key)

    def _get_cached_audio_sync(self, track_key: str) -> dict[str, Any] | None:
        with contextlib.closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM cached_telegram_audio WHERE track_key = ?",
                (track_key,),
            ).fetchone()
            return dict(row) if row else None

    async def save_cached_audio(
        self,
        track_key: str,
        file_id: str,
        title: str,
        performer: str,
        duration: int,
    ) -> None:
        async with self._lock:
            await asyncio.to_thread(
                self._save_cached_audio_sync,
                track_key,
                file_id,
                title,
                performer,
                duration,
            )

    def _save_cached_audio_sync(
        self,
        track_key: str,
        file_id: str,
        title: str,
        performer: str,
        duration: int,
    ) -> None:
        with contextlib.closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO cached_telegram_audio (
                    track_key, file_id, title, performer, duration, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(track_key) DO UPDATE SET
                    file_id = excluded.file_id,
                    title = excluded.title,
                    performer = excluded.performer,
                    duration = excluded.duration,
                    updated_at = excluded.updated_at
                """,
                (track_key, file_id, title, performer, duration, time.time()),
            )
