import asyncio
import json
import re
from typing import Any
from urllib.parse import urlparse
import httpx
from fastapi import HTTPException

SPOTIFY_URL_RE = re.compile(
    r"https?://(?:open\.spotify\.com/(?:intl-[a-z-]+/)?(track|album|playlist)/([A-Za-z0-9]+)|spotify\.link/[A-Za-z0-9]+)",
    re.IGNORECASE,
)
NEXT_DATA_RE = re.compile(r'<script[^>]+id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.DOTALL)


def _extract_cover(entity: dict[str, Any]) -> str:
    cover_sources = (entity.get("coverArt") or {}).get("sources") or []
    for src in cover_sources:
        if src.get("url"):
            return str(src["url"])
    visual_images = (entity.get("visualIdentity") or {}).get("image") or []
    # Prefer largest image if multiple sizes exist.
    sorted_imgs = sorted(
        (img for img in visual_images if img.get("url")),
        key=lambda img: int(img.get("maxWidth") or 0),
        reverse=True,
    )
    if sorted_imgs:
        return str(sorted_imgs[0]["url"])
    return ""


def _spotify_uri_to_id(uri: str) -> str:
    if not uri:
        return ""
    return uri.rsplit(":", 1)[-1]


def _clean_artist_text(raw: str) -> str:
    return re.sub(r"\s+", " ", raw.replace("\xa0", " ")).strip()


_BASE62_ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"


def _track_id_to_gid(track_id: str) -> str:
    num = 0
    for ch in track_id:
        idx = _BASE62_ALPHABET.find(ch)
        if idx < 0:
            return ""
        num = num * 62 + idx
    return format(num, "032x")


class SpotifyPublicClient:
    """Fetches public Spotify playlist, album, and track metadata from Spotify embed HTML without API keys."""

    def __init__(self) -> None:
        self._http = httpx.AsyncClient(
            timeout=20.0,
            follow_redirects=True,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
                )
            },
        )

    async def close(self) -> None:
        await self._http.aclose()

    async def resolve_spotify_url(self, raw_url: str) -> tuple[str, str]:
        """Resolve an open.spotify.com or spotify.link URL into (kind, spotify_id)."""
        cleaned = raw_url.strip()
        if cleaned.startswith("spotify:"):
            parts = cleaned.split(":")
            if len(parts) == 3 and parts[1] in ("track", "album", "playlist"):
                return parts[1], parts[2]

        match = SPOTIFY_URL_RE.search(cleaned)
        if not match:
            raise HTTPException(
                status_code=400,
                detail="Please enter a valid Spotify playlist, album, or track URL (open.spotify.com/...).",
            )

        target_url = match.group(0)
        if "spotify.link" in target_url.lower():
            resp = await self._http.get(target_url)
            target_url = str(resp.url)
            match = SPOTIFY_URL_RE.search(target_url)
            if not match or not match.group(1):
                raise HTTPException(status_code=400, detail="Could not resolve shortened Spotify link.")

        kind = match.group(1).lower()
        spotify_id = match.group(2)
        return kind, spotify_id

    async def fetch_public_entity(self, raw_url: str) -> dict[str, Any]:
        """Parse public Spotify embed HTML and return normalized playlist/album metadata and track list."""
        kind, spotify_id = await self.resolve_spotify_url(raw_url)
        embed_url = f"https://open.spotify.com/embed/{kind}/{spotify_id}"
        resp = await self._http.get(embed_url)
        if resp.status_code == 404:
            raise HTTPException(
                status_code=404,
                detail="Spotify item not found or is set to Private. Make sure the playlist is Public.",
            )
        if resp.status_code >= 400:
            raise HTTPException(
                status_code=502,
                detail=f"Failed to read Spotify page (HTTP {resp.status_code}).",
            )

        data = self.parse_embed_html(resp.text, kind, spotify_id)
        if kind == "playlist" and data.get("playlist"):
            session_token = self._extract_session_token(resp.text)
            if session_token:
                if len(data.get("tracks") or []) >= 100:
                    extra_tracks = await self._fetch_remaining_playlist_tracks(
                        spotify_id=spotify_id,
                        session_token=session_token,
                        already_loaded=data["tracks"],
                        fallback_cover=data["playlist"].get("cover_url", ""),
                    )
                    if extra_tracks:
                        data["tracks"].extend(extra_tracks)
                        data["playlist"]["track_count"] = len(data["tracks"])
                await self._enrich_tracks_metadata(
                    tracks=data["tracks"],
                    session_token=session_token,
                    fallback_cover=data["playlist"].get("cover_url", ""),
                )
        return data

    @staticmethod
    def _extract_session_token(html_text: str) -> str:
        match = NEXT_DATA_RE.search(html_text)
        if not match:
            return ""
        try:
            payload = json.loads(match.group(1))
            return str(
                payload.get("props", {})
                .get("pageProps", {})
                .get("state", {})
                .get("settings", {})
                .get("session", {})
                .get("accessToken")
                or ""
            )
        except Exception:
            return ""

    async def _fetch_remaining_playlist_tracks(
        self,
        spotify_id: str,
        session_token: str,
        already_loaded: list[dict[str, Any]],
        fallback_cover: str,
        max_extra: int = 400,
    ) -> list[dict[str, Any]]:
        """Fetch tracks beyond the 100-item embed cap using Spotify's spclient playlist + track metadata endpoints."""
        headers = {"Authorization": f"Bearer {session_token}", "Accept": "application/json"}
        existing_ids = {t["id"] for t in already_loaded}
        extra_uris: list[str] = []

        offset = len(already_loaded)
        while len(extra_uris) < max_extra:
            try:
                resp = await self._http.get(
                    f"https://spclient.wg.spotify.com/playlist/v2/playlist/{spotify_id}",
                    params={"from": offset, "length": 100},
                    headers=headers,
                    timeout=12.0,
                )
                if resp.status_code != 200:
                    break
                body = resp.json()
                contents = body.get("contents") or {}
                items = contents.get("items") or []
                if not items:
                    break
                for item in items:
                    uri = str(item.get("uri") or "")
                    if uri.startswith("spotify:track:"):
                        tid = _spotify_uri_to_id(uri)
                        if tid and tid not in existing_ids:
                            existing_ids.add(tid)
                            extra_uris.append(tid)
                if not contents.get("truncated") or len(items) < 100:
                    break
                offset += len(items)
            except Exception:
                break

        if not extra_uris:
            return []

        sem = asyncio.Semaphore(15)

        async def fetch_meta(tid: str) -> dict[str, Any] | None:
            gid = _track_id_to_gid(tid)
            if not gid:
                return None
            async with sem:
                try:
                    r = await self._http.get(
                        f"https://spclient.wg.spotify.com/metadata/4/track/{gid}",
                        headers=headers,
                        timeout=10.0,
                    )
                    if r.status_code != 200:
                        return None
                    meta = r.json()
                    artists = [a.get("name", "") for a in meta.get("artist", []) if a.get("name")]
                    album_obj = meta.get("album") or {}
                    cover_id = ""
                    images = (album_obj.get("cover_group") or {}).get("image") or []
                    if images:
                        cover_id = str(images[0].get("file_id") or "")
                    cover_url = f"https://i.scdn.co/image/{cover_id}" if cover_id else fallback_cover
                    return {
                        "id": tid,
                        "title": meta.get("name") or "Unknown Track",
                        "artist": ", ".join(artists) or "Unknown Artist",
                        "artists": artists or ["Unknown Artist"],
                        "album": album_obj.get("name") or "",
                        "cover_url": cover_url,
                        "duration_ms": int(meta.get("duration") or 0),
                        "spotify_url": f"https://open.spotify.com/track/{tid}",
                    }
                except Exception:
                    return None

        results = await asyncio.gather(*(fetch_meta(tid) for tid in extra_uris))
        return [track for track in results if track is not None]

    async def _enrich_tracks_metadata(
        self,
        tracks: list[dict[str, Any]],
        session_token: str,
        fallback_cover: str,
    ) -> None:
        """Populate per-track cover art and album name for tracks that only have the playlist cover."""
        targets = [
            t for t in tracks
            if t.get("id") and (not t.get("cover_url") or t.get("cover_url") == fallback_cover)
        ]
        if not targets:
            return

        headers = {"Authorization": f"Bearer {session_token}", "Accept": "application/json"}
        sem = asyncio.Semaphore(20)

        async def enrich_one(track: dict[str, Any]) -> None:
            gid = _track_id_to_gid(str(track["id"]))
            if not gid:
                return
            async with sem:
                try:
                    r = await self._http.get(
                        f"https://spclient.wg.spotify.com/metadata/4/track/{gid}",
                        headers=headers,
                        timeout=8.0,
                    )
                    if r.status_code != 200:
                        return
                    meta = r.json()
                    album_obj = meta.get("album") or {}
                    if not track.get("album") and album_obj.get("name"):
                        track["album"] = album_obj["name"]
                    images = (album_obj.get("cover_group") or {}).get("image") or []
                    if images and images[0].get("file_id"):
                        track["cover_url"] = f"https://i.scdn.co/image/{images[0]['file_id']}"
                except Exception:
                    return

        await asyncio.gather(*(enrich_one(t) for t in targets))

    @staticmethod
    def parse_embed_html(html_text: str, kind: str, spotify_id: str) -> dict[str, Any]:
        """Extract normalized playlist/album and track list from Spotify embed __NEXT_DATA__ HTML."""
        match = NEXT_DATA_RE.search(html_text)
        if not match:
            raise HTTPException(
                status_code=502,
                detail="Could not parse Spotify embed data. The playlist may be private or unavailable.",
            )

        try:
            payload = json.loads(match.group(1))
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=502, detail="Invalid JSON inside Spotify embed page.") from exc

        entity = (
            payload.get("props", {})
            .get("pageProps", {})
            .get("state", {})
            .get("data", {})
            .get("entity", {})
        )
        if not entity:
            raise HTTPException(status_code=404, detail="Spotify item is empty or private.")

        cover_url = _extract_cover(entity)
        title = entity.get("name") or entity.get("title") or "Spotify Import"
        subtitle = _clean_artist_text(entity.get("subtitle") or "")
        canonical_url = f"https://open.spotify.com/{kind}/{spotify_id}"

        tracks: list[dict[str, Any]] = []
        if kind == "track":
            artists = [a.get("name", "") for a in entity.get("artists", []) if a.get("name")]
            artist_str = ", ".join(artists) or subtitle or "Unknown Artist"
            tracks.append(
                {
                    "id": spotify_id,
                    "title": title,
                    "artist": artist_str,
                    "artists": artists or [artist_str],
                    "album": "",
                    "cover_url": cover_url,
                    "duration_ms": int(entity.get("duration") or 0),
                    "spotify_url": canonical_url,
                }
            )
            return {
                "kind": "track",
                "playlist": None,
                "tracks": tracks,
            }

        raw_tracks = entity.get("trackList") or []
        for idx, item in enumerate(raw_tracks):
            track_id = _spotify_uri_to_id(item.get("uri") or "") or f"{spotify_id}-{idx}"
            track_title = item.get("title") or "Unknown Track"
            artist_text = _clean_artist_text(item.get("subtitle") or "Unknown Artist")
            artists_list = [part.strip() for part in artist_text.split(",") if part.strip()]
            tracks.append(
                {
                    "id": track_id,
                    "title": track_title,
                    "artist": artist_text,
                    "artists": artists_list or [artist_text],
                    "album": title if kind == "album" else "",
                    "cover_url": cover_url,
                    "duration_ms": int(item.get("duration") or 0),
                    "spotify_url": f"https://open.spotify.com/track/{track_id}"
                    if _spotify_uri_to_id(item.get("uri") or "")
                    else canonical_url,
                }
            )

        playlist_obj = {
            "id": spotify_id,
            "name": title,
            "description": "",
            "cover_url": cover_url,
            "track_count": len(tracks),
            "owner": subtitle or "Spotify Public",
            "spotify_url": canonical_url,
        }
        return {
            "kind": kind,
            "playlist": playlist_obj,
            "tracks": tracks,
        }

    async def fetch_track_cover_oembed(self, spotify_url: str) -> str:
        """Fetch official individual track cover art via Spotify's public oEmbed endpoint."""
        if not spotify_url or "open.spotify.com/track/" not in spotify_url:
            return ""
        try:
            parsed = urlparse(spotify_url)
            clean_url = f"https://open.spotify.com{parsed.path}"
            resp = await self._http.get(
                "https://open.spotify.com/oembed",
                params={"url": clean_url},
                timeout=8.0,
            )
            if resp.status_code == 200:
                return str(resp.json().get("thumbnail_url") or "")
        except Exception:
            pass
        return ""
