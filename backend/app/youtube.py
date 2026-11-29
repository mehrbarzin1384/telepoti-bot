import asyncio
import re
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse
import httpx
import yt_dlp
from mutagen.id3 import APIC, ID3, TALB, TIT2, TPE1, ID3NoHeaderError
from mutagen.mp3 import MP3
try:
    from yt_dlp.networking.impersonate import ImpersonateTarget
except Exception:
    ImpersonateTarget = None  # type: ignore[assignment,misc]

from app.config import Settings


@dataclass
class CachedStream:
    query: str
    stream_url: str
    title: str
    duration: int
    ext: str
    protocol: str
    http_headers: dict[str, str]
    expires_at: float


class YouTubeAudioService:
    """Handles yt-dlp audio stream extraction (with TTL cache) and MP3 download/tagging."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._cache: dict[str, CachedStream] = {}
        self._inflight: dict[str, asyncio.Future[CachedStream]] = {}
        self._http = httpx.AsyncClient(timeout=30.0, follow_redirects=True)
        self._cookie_file_path: Path | None = self._prepare_cookie_file()

    def _prepare_cookie_file(self) -> Path | None:
        if self.settings.yt_cookies_file:
            candidate = Path(self.settings.yt_cookies_file)
            if candidate.exists():
                # Copy into writable temp_dir because yt-dlp writes updated cookies back to cookiefile.
                self.settings.temp_dir.mkdir(parents=True, exist_ok=True)
                writable_path = self.settings.temp_dir / "yt_cookies.txt"
                shutil.copyfile(candidate, writable_path)
                return writable_path
        if self.settings.yt_cookies.strip():
            self.settings.temp_dir.mkdir(parents=True, exist_ok=True)
            cookie_path = self.settings.temp_dir / "yt_cookies.txt"
            cookie_path.write_text(self.settings.yt_cookies.strip() + "\n", encoding="utf-8")
            return cookie_path
        return None

    def _base_ytdlp_opts(self) -> dict[str, Any]:
        opts: dict[str, Any] = {
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "js_runtimes": {"node": {}},
            "remote_components": {"ejs:github"},
        }
        if self._cookie_file_path and self._cookie_file_path.exists():
            opts["cookiefile"] = str(self._cookie_file_path)
        else:
            # On cloud datacenter IPs without cookies, android_vr / mweb often bypasses web bot checks.
            opts["extractor_args"] = {"youtube": {"player_client": ["android_vr", "mweb", "web"]}}
        return opts

    async def close(self) -> None:
        await self._http.aclose()

    @staticmethod
    def _normalize_key(query: str, expected_duration_ms: int = 0) -> str:
        base = re.sub(r"\s+", " ", query.strip().lower())
        if expected_duration_ms > 0:
            return f"{base}::{expected_duration_ms // 1000}"
        return base

    @staticmethod
    def _tokenize(text: str) -> set[str]:
        stopwords = {"the", "a", "an", "of", "in", "on", "at", "to", "and", "feat", "ft"}
        return {tok for tok in re.findall(r"[a-z0-9]+", text.lower()) if tok not in stopwords and len(tok) > 1}

    @classmethod
    def _score_candidate(
        cls, entry: dict[str, Any], query: str, expected_duration_sec: float
    ) -> float | None:
        """
        Score a search result candidate by title/artist match and duration closeness.
        Returns None for 30s Go+ previews, mismatched durations, or unrelated tracks.
        """
        dur = float(entry.get("duration") or 0)
        if expected_duration_sec > 50 and 0 < dur <= 35:
            return None
        if expected_duration_sec > 0 and dur > 0 and abs(dur - expected_duration_sec) > 45:
            return None
        if expected_duration_sec <= 0 and 28.0 <= dur <= 32.0:
            return -100.0

        title_text = str(entry.get("title") or "")
        uploader_text = str(entry.get("uploader") or entry.get("channel") or "")
        candidate_tokens = cls._tokenize(f"{title_text} {uploader_text}")
        query_tokens = cls._tokenize(query)

        overlap = len(query_tokens & candidate_tokens)
        coverage = overlap / max(len(query_tokens), 1)
        if query_tokens and coverage < 0.45:
            return None

        score = coverage * 60.0

        # Penalize common unwanted variants unless requested in the query.
        query_lower = query.lower()
        cand_lower = title_text.lower()
        for bad_word in ("slowed", "reverb", "nightcore", "karaoke", "instrumental", "sped up", "8d", "remix"):
            if bad_word in cand_lower and bad_word not in query_lower:
                score -= 35.0

        if expected_duration_sec > 0 and dur > 0:
            diff = abs(dur - expected_duration_sec)
            if diff <= 8:
                score += 50.0
            elif diff <= 20:
                score += 25.0
            elif diff <= 40:
                score += 5.0
            else:
                score -= min(50.0, diff * 0.4)

        return score

    @classmethod
    def _rank_candidates(
        cls, entries: list[dict[str, Any]], query: str, expected_duration_ms: int
    ) -> list[dict[str, Any]]:
        expected_sec = expected_duration_ms / 1000.0 if expected_duration_ms > 0 else 0.0
        scored: list[tuple[float, dict[str, Any]]] = []
        for entry in entries:
            if not entry or not (entry.get("url") or entry.get("webpage_url") or entry.get("id")):
                continue
            s = cls._score_candidate(entry, query, expected_sec)
            if s is not None:
                scored.append((s, entry))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [pair[1] for pair in scored]

    @staticmethod
    def _sanitize_filename(value: str) -> str:
        cleaned = re.sub(r'[\\/:*?"<>|]+', "_", value).strip()
        return cleaned[:100] or "track"

    def _compute_expiry(self, stream_url: str) -> float:
        default_expiry = time.time() + self.settings.stream_cache_ttl_seconds
        try:
            parsed = urlparse(stream_url)
            expire_vals = parse_qs(parsed.query).get("expire")
            if expire_vals:
                yt_expire = float(expire_vals[0]) - 120
                if yt_expire > time.time():
                    return min(default_expiry, yt_expire)
        except Exception:
            pass
        return default_expiry

    async def get_stream(
        self, query: str, expected_duration_ms: int = 0
    ) -> tuple[CachedStream, bool]:
        """Return (CachedStream, from_cache) for a track query."""
        key = self._normalize_key(query, expected_duration_ms)
        now = time.time()

        cached = self._cache.get(key)
        if cached and cached.expires_at > now:
            return cached, True

        if key in self._inflight:
            result = await self._inflight[key]
            return result, True

        loop = asyncio.get_running_loop()
        future: asyncio.Future[CachedStream] = loop.create_future()
        self._inflight[key] = future

        try:
            info = await asyncio.to_thread(
                self._extract_stream_sync, query, expected_duration_ms
            )
            stream_url = info["url"]
            entry = CachedStream(
                query=query,
                stream_url=stream_url,
                title=info.get("title") or query,
                duration=int(info.get("duration") or 0),
                ext=info.get("ext") or "m4a",
                protocol=info.get("protocol") or "",
                http_headers=dict(info.get("http_headers") or {}),
                expires_at=self._compute_expiry(stream_url),
            )
            self._cache[key] = entry
            future.set_result(entry)
            return entry, False
        except Exception as exc:
            if not future.done():
                future.set_exception(exc)
            raise
        finally:
            self._inflight.pop(key, None)

    def _search_candidates_sync(
        self, prefix: str, query: str, count: int, use_cookies: bool
    ) -> list[dict[str, Any]]:
        opts: dict[str, Any] = {
            **self._base_ytdlp_opts(),
            "extract_flat": True,
            "skip_download": True,
        }
        if not use_cookies:
            opts.pop("cookiefile", None)
            opts.pop("extractor_args", None)
            if prefix.startswith("sc") and ImpersonateTarget is not None:
                opts["impersonate"] = ImpersonateTarget("chrome")
        with yt_dlp.YoutubeDL(opts) as ydl:
            res = ydl.extract_info(f"{prefix}:{query}", download=False)
            return list((res or {}).get("entries") or [])

    @staticmethod
    def _candidate_target_url(entry: dict[str, Any], prefix: str) -> str:
        url = entry.get("webpage_url") or entry.get("url") or ""
        if url and str(url).startswith("http"):
            return str(url)
        if prefix.startswith("yt") and entry.get("id"):
            return f"https://www.youtube.com/watch?v={entry['id']}"
        return str(url)

    def _extract_stream_sync(self, query: str, expected_duration_ms: int = 0) -> dict[str, Any]:
        # Clean commas from multi-artist Spotify strings (e.g. "Artist1, Artist2 - Track") for cleaner search matching.
        clean_query = re.sub(r"\s*,\s*", " ", query).strip()
        # Waterfall across multiple providers so a 403/bot-block on one never stops playback.
        base_opts = self._base_ytdlp_opts()
        last_error: Exception | None = None

        plans: list[tuple[str, str, bool, bool]] = []
        if self._cookie_file_path and self._cookie_file_path.exists():
            plans.append(("ytsearch5", "bestaudio[ext=m4a][protocol^=http]/bestaudio[protocol^=http]/bestaudio[ext=m4a]/bestaudio/best", True, True))
        plans.extend(
            [
                ("ytsearch5", "bestaudio[ext=m4a][protocol^=http]/bestaudio[protocol^=http]/bestaudio[ext=m4a]/bestaudio/best", True, False),
                ("scsearch8", "bestaudio[protocol^=http]/bestaudio[ext=m4a]/bestaudio[ext=mp3]/bestaudio/best", False, False),
            ]
        )

        for prefix, fmt, is_yt, use_cookies in plans:
            try:
                raw_entries = self._search_candidates_sync(prefix, clean_query, 8, use_cookies=use_cookies)
                ranked = self._rank_candidates(raw_entries, clean_query, expected_duration_ms)
                for cand in ranked[:3]:
                    target_url = self._candidate_target_url(cand, prefix)
                    if not target_url:
                        continue
                    ydl_opts = {
                        **base_opts,
                        "format": fmt,
                        "skip_download": True,
                    }
                    if not use_cookies:
                        ydl_opts.pop("cookiefile", None)
                    if not is_yt:
                        ydl_opts.pop("extractor_args", None)
                        if prefix.startswith("sc") and ImpersonateTarget is not None:
                            ydl_opts["impersonate"] = ImpersonateTarget("chrome")
                    try:
                        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                            info = ydl.extract_info(target_url, download=False)
                            dur = float((info or {}).get("duration") or 0)
                            if expected_duration_ms > 50000 and 0 < dur <= 35:
                                continue
                            if info and info.get("url"):
                                return info
                    except Exception as exc:
                        last_error = exc
                        if is_yt and "Sign in to confirm" in str(exc):
                            break
            except Exception as exc:
                last_error = exc

        audius_info = self._try_audius_stream_sync(clean_query, expected_duration_ms)
        if audius_info:
            return audius_info

        piped_info = self._try_piped_stream_sync(clean_query, expected_duration_ms)
        if piped_info:
            return piped_info

        raise RuntimeError(f"No playable audio stream found for: {query} ({last_error})")

    def _try_audius_stream_sync(
        self, query: str, expected_duration_ms: int = 0
    ) -> dict[str, Any] | None:
        """Fallback to Audius public catalog API when YouTube/SoundCloud block cloud IPs."""
        try:
            resp = httpx.get(
                "https://discoveryprovider.audius.co/v1/tracks/search",
                params={"query": query},
                timeout=6.0,
                follow_redirects=True,
            )
            if resp.status_code != 200:
                return None
            tracks = resp.json().get("data") or []
            mapped = [
                {
                    "id": str(t.get("id") or ""),
                    "title": str(t.get("title") or "").replace("_", " "),
                    "uploader": str((t.get("user") or {}).get("name") or ""),
                    "duration": float(t.get("duration") or 0),
                    "url": f"https://discoveryprovider.audius.co/v1/tracks/{t.get('id')}/stream",
                }
                for t in tracks
                if t.get("id") and t.get("is_streamable", True)
            ]
            ranked = self._rank_candidates(mapped, query, expected_duration_ms)
            if not ranked:
                return None
            best = ranked[0]
            q_tokens = self._tokenize(query)
            c_tokens = self._tokenize(f"{best['title']} {best['uploader']}")
            if q_tokens and (len(q_tokens & c_tokens) / len(q_tokens)) < 0.6:
                return None
            return {
                "url": best["url"],
                "title": best["title"] or query,
                "duration": int(best["duration"]),
                "ext": "mp3",
                "protocol": "https",
                "http_headers": {},
            }
        except Exception:
            return None

    def _try_piped_stream_sync(
        self, query: str, expected_duration_ms: int = 0
    ) -> dict[str, Any] | None:
        """Fallback to public Piped API instances if both YouTube and SoundCloud block the cloud IP."""
        instances = (
            "https://api.piped.private.coffee",
            "https://pipedapi.kavin.rocks",
        )
        for base in instances:
            try:
                search_resp = httpx.get(
                    f"{base}/search",
                    params={"q": query, "filter": "music_songs"},
                    timeout=4.0,
                    follow_redirects=True,
                )
                if search_resp.status_code != 200:
                    continue
                items = search_resp.json().get("items") or []
                mapped = [
                    {
                        "id": str(it.get("url") or "").split("v=")[-1],
                        "title": it.get("title") or "",
                        "uploader": it.get("uploaderName") or "",
                        "duration": float(it.get("duration") or 0),
                        "url": it.get("url") or "",
                    }
                    for it in items
                    if it.get("url")
                ]
                ranked = self._rank_candidates(mapped, query, expected_duration_ms)
                for cand in ranked[:3]:
                    vid = cand.get("id")
                    if not vid:
                        continue
                    s_resp = httpx.get(f"{base}/streams/{vid}", timeout=8.0, follow_redirects=True)
                    if s_resp.status_code != 200:
                        continue
                    s_data = s_resp.json()
                    audio_streams = s_data.get("audioStreams") or []
                    # Prefer m4a/mp4a progressive audio, then highest bitrate.
                    m4a = [a for a in audio_streams if "mp4" in str(a.get("mimeType") or "") and a.get("url")]
                    chosen = sorted(m4a or [a for a in audio_streams if a.get("url")], key=lambda x: int(x.get("bitrate") or 0), reverse=True)
                    if chosen:
                        return {
                            "url": chosen[0]["url"],
                            "title": s_data.get("title") or cand.get("title") or query,
                            "duration": int(s_data.get("duration") or cand.get("duration") or 0),
                            "ext": "m4a" if "mp4" in str(chosen[0].get("mimeType") or "") else "webm",
                            "protocol": "https",
                            "http_headers": {},
                        }
            except Exception:
                continue
        return None

    async def search_tracks(self, query: str, limit: int = 15) -> list[dict[str, Any]]:
        """Search YouTube via yt-dlp flat extraction and return normalized track objects."""
        return await asyncio.to_thread(self._search_tracks_sync, query, min(max(limit, 1), 25))

    def _search_tracks_sync(self, query: str, limit: int) -> list[dict[str, Any]]:
        ydl_opts = {
            "extract_flat": True,
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            result = ydl.extract_info(f"ytsearch{limit}:{query}", download=False)
            entries = (result or {}).get("entries") or []

        tracks: list[dict[str, Any]] = []
        for entry in entries:
            if not entry or not entry.get("id"):
                continue
            video_id = str(entry["id"])
            raw_title = str(entry.get("title") or "Unknown Track").strip()
            uploader = str(entry.get("uploader") or entry.get("channel") or "YouTube").strip()
            artist = uploader
            title = raw_title
            if " - " in raw_title:
                left, right = raw_title.split(" - ", 1)
                if left.strip() and right.strip():
                    artist = left.strip()
                    title = right.strip()

            thumbs = entry.get("thumbnails") or []
            cover_url = ""
            if thumbs and isinstance(thumbs, list):
                cover_url = str(thumbs[-1].get("url") or "")
            if not cover_url:
                cover_url = f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"

            duration_sec = float(entry.get("duration") or 0)
            tracks.append(
                {
                    "id": f"yt:{video_id}",
                    "title": title,
                    "artist": artist,
                    "artists": [artist],
                    "album": "YouTube Audio",
                    "cover_url": cover_url,
                    "duration_ms": int(duration_sec * 1000),
                    "spotify_url": f"https://www.youtube.com/watch?v={video_id}",
                }
            )
        return tracks

    async def download_tagged_mp3(
        self,
        job_id: str,
        title: str,
        artist: str,
        album: str,
        cover_url: str,
        expected_duration_ms: int = 0,
    ) -> tuple[Path, Path | None, int, Path]:
        """
        Download audio from YouTube (with SoundCloud fallback), convert to MP3 via ffmpeg,
        embed Spotify ID3 tags and cover art via mutagen, and return (mp3_path, thumb_path, duration_sec, work_dir).
        """
        work_dir = self.settings.temp_dir / job_id
        work_dir.mkdir(parents=True, exist_ok=True)

        safe_name = self._sanitize_filename(f"{artist} - {title}")
        output_template = str(work_dir / f"{safe_name}.%(ext)s")
        query = f"{artist} - {title}".strip(" -")

        duration_sec = await asyncio.to_thread(
            self._download_mp3_sync,
            query,
            output_template,
            self.settings.mp3_bitrate,
            expected_duration_ms,
        )

        mp3_candidates = list(work_dir.glob("*.mp3"))
        if not mp3_candidates:
            raise RuntimeError("MP3 conversion failed. Ensure ffmpeg is installed and on PATH.")
        mp3_path = mp3_candidates[0]

        cover_bytes: bytes | None = None
        cover_mime = "image/jpeg"
        thumb_path: Path | None = None
        if cover_url:
            cover_bytes, cover_mime = await self._fetch_cover(cover_url)
            if cover_bytes:
                thumb_path = work_dir / "thumb.jpg"
                thumb_path.write_bytes(cover_bytes)

        await asyncio.to_thread(
            self._embed_id3_tags_sync,
            mp3_path,
            title,
            artist,
            album,
            cover_bytes,
            cover_mime,
        )

        if duration_sec <= 0:
            try:
                audio = MP3(mp3_path)
                duration_sec = int(audio.info.length)
            except Exception:
                duration_sec = 0

        return mp3_path, thumb_path, duration_sec, work_dir

    def _download_mp3_sync(
        self,
        query: str,
        output_template: str,
        bitrate: str,
        expected_duration_ms: int = 0,
    ) -> int:
        clean_query = re.sub(r"\s*,\s*", " ", query).strip()
        base_opts = self._base_ytdlp_opts()
        last_error: Exception | None = None

        plans: list[tuple[str, str, bool, bool]] = []
        if self._cookie_file_path and self._cookie_file_path.exists():
            plans.append(("ytsearch5", "bestaudio/best[acodec!=none]/best", True, True))
        plans.extend(
            [
                ("ytsearch5", "bestaudio/best[acodec!=none]/best", True, False),
                ("scsearch8", "bestaudio/best", False, False),
            ]
        )

        for prefix, fmt, is_yt, use_cookies in plans:
            try:
                raw_entries = self._search_candidates_sync(prefix, clean_query, 8, use_cookies=use_cookies)
                ranked = self._rank_candidates(raw_entries, clean_query, expected_duration_ms)
                for cand in ranked[:3]:
                    target_url = self._candidate_target_url(cand, prefix)
                    if not target_url:
                        continue
                    ydl_opts = {
                        **base_opts,
                        "format": fmt,
                        "outtmpl": output_template,
                        "postprocessors": [
                            {
                                "key": "FFmpegExtractAudio",
                                "preferredcodec": "mp3",
                                "preferredquality": bitrate,
                            }
                        ],
                    }
                    if not use_cookies:
                        ydl_opts.pop("cookiefile", None)
                    if not is_yt:
                        ydl_opts.pop("extractor_args", None)
                        if prefix.startswith("sc") and ImpersonateTarget is not None:
                            ydl_opts["impersonate"] = ImpersonateTarget("chrome")
                    try:
                        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                            info = ydl.extract_info(target_url, download=True)
                            return int((info or {}).get("duration") or 0)
                    except Exception as exc:
                        last_error = exc
                        if is_yt and "Sign in to confirm" in str(exc):
                            break
            except Exception as exc:
                last_error = exc

        for fallback in (
            self._try_audius_stream_sync(clean_query, expected_duration_ms),
            self._try_piped_stream_sync(clean_query, expected_duration_ms),
        ):
            if fallback and fallback.get("url"):
                ydl_opts = {
                    "quiet": True,
                    "no_warnings": True,
                    "outtmpl": output_template,
                    "postprocessors": [
                        {
                            "key": "FFmpegExtractAudio",
                            "preferredcodec": "mp3",
                            "preferredquality": bitrate,
                        }
                    ],
                }
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    ydl.download([fallback["url"]])
                return int(fallback.get("duration") or 0)

        raise RuntimeError(f"Audio download failed for {query}: {last_error}")

    async def _fetch_cover(self, cover_url: str) -> tuple[bytes | None, str]:
        try:
            resp = await self._http.get(cover_url)
            if resp.status_code == 200 and resp.content:
                mime = resp.headers.get("content-type", "image/jpeg").split(";")[0].strip()
                return resp.content, mime
        except Exception:
            pass
        return None, "image/jpeg"

    @staticmethod
    def _embed_id3_tags_sync(
        mp3_path: Path,
        title: str,
        artist: str,
        album: str,
        cover_bytes: bytes | None,
        cover_mime: str,
    ) -> None:
        try:
            tags = ID3(mp3_path)
        except ID3NoHeaderError:
            tags = ID3()

        tags.delall("TIT2")
        tags.delall("TPE1")
        tags.delall("TALB")
        tags.delall("APIC")

        if title:
            tags.add(TIT2(encoding=3, text=title))
        if artist:
            tags.add(TPE1(encoding=3, text=artist))
        if album:
            tags.add(TALB(encoding=3, text=album))
        if cover_bytes:
            tags.add(
                APIC(
                    encoding=3,
                    mime=cover_mime,
                    type=3,
                    desc="Cover",
                    data=cover_bytes,
                )
            )
        tags.save(mp3_path, v2_version=3)

    @staticmethod
    def cleanup_work_dir(work_dir: Path | None) -> None:
        if work_dir and work_dir.exists():
            shutil.rmtree(work_dir, ignore_errors=True)
