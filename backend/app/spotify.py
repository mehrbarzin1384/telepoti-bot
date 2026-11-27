import asyncio
import time
from typing import Any
from urllib.parse import urlencode
import httpx
from fastapi import HTTPException

from app.config import Settings
from app.db import Database

SPOTIFY_AUTH_URL = "https://accounts.spotify.com/authorize"
SPOTIFY_TOKEN_URL = "https://accounts.spotify.com/api/token"
SPOTIFY_API_BASE = "https://api.spotify.com/v1"
SPOTIFY_SCOPES = "user-library-read playlist-read-private playlist-read-collaborative"


def normalize_track(raw: dict[str, Any] | None) -> dict[str, Any] | None:
    """Convert a raw Spotify track object into a consistent shape for the Mini App."""
    if not raw or not raw.get("id") or raw.get("is_local"):
        return None

    artists_list = [a.get("name", "") for a in raw.get("artists", []) if a.get("name")]
    album_obj = raw.get("album") or {}
    images = album_obj.get("images") or []
    cover_url = images[0]["url"] if images else ""

    return {
        "id": raw["id"],
        "title": raw.get("name") or "Unknown Track",
        "artist": ", ".join(artists_list) or "Unknown Artist",
        "artists": artists_list,
        "album": album_obj.get("name") or "",
        "cover_url": cover_url,
        "duration_ms": int(raw.get("duration_ms") or 0),
        "spotify_url": (raw.get("external_urls") or {}).get("spotify", ""),
    }


class SpotifyClient:
    """Async Spotify OAuth and Web API wrapper with automatic token refresh."""

    def __init__(self, settings: Settings, db: Database) -> None:
        self.settings = settings
        self.db = db
        self._http = httpx.AsyncClient(timeout=20.0)
        self._refresh_locks: dict[int, asyncio.Lock] = {}

    async def close(self) -> None:
        await self._http.aclose()

    def build_authorize_url(self, state: str) -> str:
        if not self.settings.spotify_client_id:
            raise HTTPException(status_code=500, detail="SPOTIFY_CLIENT_ID is not configured.")
        params = {
            "client_id": self.settings.spotify_client_id,
            "response_type": "code",
            "redirect_uri": self.settings.spotify_redirect_uri,
            "scope": SPOTIFY_SCOPES,
            "state": state,
            "show_dialog": "false",
        }
        return f"{SPOTIFY_AUTH_URL}?{urlencode(params)}"

    async def exchange_code(self, code: str, telegram_user_id: int) -> dict[str, Any]:
        """Exchange authorization code for tokens and persist the user's Spotify profile."""
        resp = await self._http.post(
            SPOTIFY_TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self.settings.spotify_redirect_uri,
            },
            auth=(self.settings.spotify_client_id, self.settings.spotify_client_secret),
        )
        if resp.status_code != 200:
            raise HTTPException(
                status_code=400,
                detail=f"Spotify token exchange failed: {resp.text}",
            )

        token_data = resp.json()
        access_token = token_data["access_token"]
        refresh_token = token_data.get("refresh_token", "")
        expires_at = time.time() + int(token_data.get("expires_in", 3600))
        scope = token_data.get("scope", SPOTIFY_SCOPES)

        profile = await self._fetch_profile_with_token(access_token)
        images = profile.get("images") or []
        avatar_url = images[0]["url"] if images else ""

        await self.db.upsert_tokens(
            telegram_user_id=telegram_user_id,
            access_token=access_token,
            refresh_token=refresh_token,
            expires_at=expires_at,
            scope=scope,
            spotify_user_id=profile.get("id", ""),
            display_name=profile.get("display_name") or profile.get("id", ""),
            avatar_url=avatar_url,
        )
        return profile

    async def _fetch_profile_with_token(self, access_token: str) -> dict[str, Any]:
        resp = await self._http.get(
            f"{SPOTIFY_API_BASE}/me",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if resp.status_code != 200:
            return {}
        return resp.json()

    async def get_valid_access_token(self, telegram_user_id: int) -> str:
        record = await self.db.get_tokens(telegram_user_id)
        if not record:
            raise HTTPException(status_code=401, detail="Spotify account not connected.")

        if time.time() < float(record["expires_at"]) - 60:
            return str(record["access_token"])

        lock = self._refresh_locks.setdefault(telegram_user_id, asyncio.Lock())
        async with lock:
            # Re-read inside lock in case another coroutine already refreshed it.
            latest = await self.db.get_tokens(telegram_user_id)
            if not latest:
                raise HTTPException(status_code=401, detail="Spotify account not connected.")
            if time.time() < float(latest["expires_at"]) - 60:
                return str(latest["access_token"])

            return await self._refresh_token(telegram_user_id, str(latest["refresh_token"]))

    async def _refresh_token(self, telegram_user_id: int, refresh_token: str) -> str:
        if not refresh_token:
            await self.db.delete_tokens(telegram_user_id)
            raise HTTPException(status_code=401, detail="Spotify session expired. Please reconnect.")

        resp = await self._http.post(
            SPOTIFY_TOKEN_URL,
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
            },
            auth=(self.settings.spotify_client_id, self.settings.spotify_client_secret),
        )
        if resp.status_code != 200:
            if resp.status_code in (400, 401):
                await self.db.delete_tokens(telegram_user_id)
            raise HTTPException(status_code=401, detail="Failed to refresh Spotify token. Please reconnect.")

        payload = resp.json()
        new_access = payload["access_token"]
        new_refresh = payload.get("refresh_token", "")
        expires_at = time.time() + int(payload.get("expires_in", 3600))
        await self.db.upsert_tokens(
            telegram_user_id=telegram_user_id,
            access_token=new_access,
            refresh_token=new_refresh,
            expires_at=expires_at,
            scope=payload.get("scope", ""),
        )
        return new_access

    async def api_get(
        self, telegram_user_id: int, path: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Make an authenticated GET call to Spotify Web API, retrying once on 401."""
        token = await self.get_valid_access_token(telegram_user_id)
        resp = await self._http.get(
            f"{SPOTIFY_API_BASE}{path}",
            params=params,
            headers={"Authorization": f"Bearer {token}"},
        )
        if resp.status_code == 401:
            record = await self.db.get_tokens(telegram_user_id)
            if not record:
                raise HTTPException(status_code=401, detail="Spotify account not connected.")
            token = await self._refresh_token(telegram_user_id, str(record["refresh_token"]))
            resp = await self._http.get(
                f"{SPOTIFY_API_BASE}{path}",
                params=params,
                headers={"Authorization": f"Bearer {token}"},
            )

        if resp.status_code == 429:
            retry_after = resp.headers.get("Retry-After", "5")
            raise HTTPException(
                status_code=429,
                detail=f"Spotify rate limit reached. Retry after {retry_after}s.",
            )
        if resp.status_code >= 400:
            raise HTTPException(
                status_code=resp.status_code,
                detail=f"Spotify API error: {resp.text}",
            )
        return resp.json()

    async def get_liked_songs(
        self, telegram_user_id: int, offset: int = 0, limit: int = 50
    ) -> dict[str, Any]:
        data = await self.api_get(
            telegram_user_id,
            "/me/tracks",
            params={"offset": offset, "limit": min(max(limit, 1), 50)},
        )
        items = []
        for entry in data.get("items", []):
            track = normalize_track(entry.get("track"))
            if track:
                items.append(track)
        return {
            "items": items,
            "total": data.get("total", len(items)),
            "offset": data.get("offset", offset),
            "limit": data.get("limit", limit),
            "has_more": data.get("next") is not None,
        }

    async def get_playlists(
        self, telegram_user_id: int, offset: int = 0, limit: int = 50
    ) -> dict[str, Any]:
        data = await self.api_get(
            telegram_user_id,
            "/me/playlists",
            params={"offset": offset, "limit": min(max(limit, 1), 50)},
        )
        playlists = []
        for pl in data.get("items", []):
            if not pl:
                continue
            images = pl.get("images") or []
            playlists.append(
                {
                    "id": pl["id"],
                    "name": pl.get("name") or "Untitled Playlist",
                    "description": pl.get("description") or "",
                    "cover_url": images[0]["url"] if images else "",
                    "track_count": (pl.get("tracks") or {}).get("total", 0),
                    "owner": (pl.get("owner") or {}).get("display_name") or "",
                }
            )
        return {
            "items": playlists,
            "total": data.get("total", len(playlists)),
            "has_more": data.get("next") is not None,
        }

    async def get_playlist_tracks(
        self, telegram_user_id: int, playlist_id: str, offset: int = 0, limit: int = 50
    ) -> dict[str, Any]:
        data = await self.api_get(
            telegram_user_id,
            f"/playlists/{playlist_id}/tracks",
            params={"offset": offset, "limit": min(max(limit, 1), 50)},
        )
        items = []
        for entry in data.get("items", []):
            track = normalize_track(entry.get("track"))
            if track:
                items.append(track)
        return {
            "items": items,
            "total": data.get("total", len(items)),
            "offset": data.get("offset", offset),
            "limit": data.get("limit", limit),
            "has_more": data.get("next") is not None,
        }

    async def search_tracks(
        self, telegram_user_id: int, query: str, limit: int = 25
    ) -> dict[str, Any]:
        data = await self.api_get(
            telegram_user_id,
            "/search",
            params={"q": query, "type": "track", "limit": min(max(limit, 1), 50)},
        )
        tracks_page = data.get("tracks") or {}
        items = []
        for raw in tracks_page.get("items", []):
            track = normalize_track(raw)
            if track:
                items.append(track)
        return {
            "items": items,
            "total": tracks_page.get("total", len(items)),
        }
