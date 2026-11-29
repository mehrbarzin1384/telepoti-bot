import asyncio
import logging
import uuid
from urllib.parse import quote
import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.bot import TelegramBotService
from app.config import Settings, get_settings
from app.db import Database
from app.security import resolve_telegram_user, verify_telegram_init_data
from app.spotify_public import SpotifyPublicClient
from app.youtube import YouTubeAudioService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["media"])


class DownloadRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=300)
    artist: str = Field(..., min_length=1, max_length=300)
    album: str = Field(default="", max_length=300)
    cover_url: str = Field(default="", max_length=1000)
    spotify_url: str = Field(default="", max_length=1000)
    duration_ms: int = Field(default=0, ge=0)
    telegram_user_id: int


def _get_youtube(request: Request) -> YouTubeAudioService:
    return request.app.state.youtube


def _get_db(request: Request) -> Database:
    return request.app.state.db


def _get_bot(request: Request) -> TelegramBotService:
    return request.app.state.bot_service


def _get_spotify_public(request: Request) -> SpotifyPublicClient:
    return request.app.state.spotify_public


@router.get("/stream")
async def stream_track(
    query: str = Query(..., min_length=1, max_length=300),
    duration_ms: int = Query(default=0, ge=0),
    youtube: YouTubeAudioService = Depends(_get_youtube),
) -> dict:
    """Resolve and cache a full-length audio stream URL for the given track query."""
    try:
        cached_stream, from_cache = await youtube.get_stream(
            query, expected_duration_ms=duration_ms
        )
    except Exception as exc:
        logger.exception("Failed to resolve audio stream for query=%s", query)
        raise HTTPException(status_code=502, detail=f"Could not resolve audio stream: {exc}") from exc

    proxy_query = f"/api/stream/proxy?query={quote(query)}"
    if duration_ms > 0:
        proxy_query += f"&duration_ms={duration_ms}"

    return {
        "query": query,
        "stream_url": cached_stream.stream_url,
        "proxy_url": proxy_query,
        "title": cached_stream.title,
        "duration": cached_stream.duration,
        "ext": cached_stream.ext,
        "cached": from_cache,
    }


@router.get("/stream/proxy")
async def proxy_audio_stream(
    query: str = Query(..., min_length=1, max_length=300),
    duration_ms: int = Query(default=0, ge=0),
    range_header: str | None = Header(default=None, alias="Range"),
    youtube: YouTubeAudioService = Depends(_get_youtube),
) -> StreamingResponse:
    """
    Proxy the cached audio stream with HTTP Range support (or ffmpeg HLS transcode)
    so mobile WebViews play reliably without IP-lock or CORS errors.
    """
    try:
        cached_stream, _ = await youtube.get_stream(query, expected_duration_ms=duration_ms)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Stream unavailable: {exc}") from exc

    is_hls = (
        cached_stream.protocol.startswith("m3u8")
        or ".m3u8" in cached_stream.stream_url.lower()
    )
    if is_hls:
        header_lines = "".join(f"{k}: {v}\r\n" for k, v in cached_stream.http_headers.items())
        cmd = [
            "ffmpeg",
            "-loglevel",
            "error",
            "-reconnect",
            "1",
            "-reconnect_streamed",
            "1",
            "-reconnect_delay_max",
            "5",
        ]
        if header_lines:
            cmd.extend(["-headers", header_lines])
        cmd.extend(
            [
                "-i",
                cached_stream.stream_url,
                "-fflags",
                "+nobuffer",
                "-flags",
                "low_delay",
                "-vn",
                "-c:a",
                "libmp3lame",
                "-b:a",
                "192k",
                "-q:a",
                "4",
                "-f",
                "mp3",
                "pipe:1",
            ]
        )

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        async def hls_stream():
            try:
                assert proc.stdout is not None
                while True:
                    chunk = await proc.stdout.read(16384)
                    if not chunk:
                        break
                    yield chunk
            finally:
                if proc.returncode is None:
                    proc.kill()
                await proc.wait()

        return StreamingResponse(hls_stream(), media_type="audio/mpeg")

    headers = dict(cached_stream.http_headers)
    if range_header:
        headers["Range"] = range_header

    client = httpx.AsyncClient(timeout=None, follow_redirects=True)
    req = client.build_request("GET", cached_stream.stream_url, headers=headers)
    upstream = await client.send(req, stream=True)

    if upstream.status_code >= 400:
        await upstream.aclose()
        await client.aclose()
        raise HTTPException(status_code=502, detail="Upstream audio stream expired or failed.")

    response_headers: dict[str, str] = {}
    for header_name in ("Content-Length", "Content-Range", "Accept-Ranges"):
        if header_name in upstream.headers:
            response_headers[header_name] = upstream.headers[header_name]
    if "Accept-Ranges" not in response_headers:
        response_headers["Accept-Ranges"] = "bytes"

    media_type = upstream.headers.get("Content-Type") or (
        "audio/mp4" if cached_stream.ext == "m4a" else "audio/mpeg"
    )

    async def body_stream():
        try:
            async for chunk in upstream.aiter_bytes(chunk_size=65536):
                yield chunk
        finally:
            await upstream.aclose()
            await client.aclose()

    return StreamingResponse(
        body_stream(),
        status_code=upstream.status_code,
        media_type=media_type,
        headers=response_headers,
    )


async def _process_download_job(
    job_id: str,
    payload: DownloadRequest,
    db: Database,
    youtube: YouTubeAudioService,
    bot_service: TelegramBotService,
    spotify_public: SpotifyPublicClient,
) -> None:
    work_dir = None
    track_key = f"{payload.artist.strip().lower()}::{payload.title.strip().lower()}"
    try:
        cached_audio = await db.get_cached_audio(track_key)
        if cached_audio and cached_audio.get("file_id"):
            try:
                await db.update_download_job(job_id, "sending")
                await bot_service.send_cached_audio_to_user(
                    telegram_user_id=payload.telegram_user_id,
                    file_id=str(cached_audio["file_id"]),
                )
                await db.update_download_job(job_id, "completed")
                return
            except Exception as cache_exc:
                logger.warning("Cached Telegram file_id failed, re-downloading: %s", cache_exc)

        await db.update_download_job(job_id, "downloading")
        cover_url = payload.cover_url
        if payload.spotify_url and "open.spotify.com/track/" in payload.spotify_url:
            track_cover = await spotify_public.fetch_track_cover_oembed(payload.spotify_url)
            if track_cover:
                cover_url = track_cover

        mp3_path, thumb_path, duration_sec, work_dir = await youtube.download_tagged_mp3(
            job_id=job_id,
            title=payload.title,
            artist=payload.artist,
            album=payload.album,
            cover_url=cover_url,
            expected_duration_ms=payload.duration_ms,
        )
        await db.update_download_job(job_id, "sending")
        file_id = await bot_service.send_audio_to_user(
            telegram_user_id=payload.telegram_user_id,
            mp3_path=mp3_path,
            title=payload.title,
            performer=payload.artist,
            duration=duration_sec,
            thumb_path=thumb_path,
        )
        if file_id:
            await db.save_cached_audio(
                track_key=track_key,
                file_id=file_id,
                title=payload.title,
                performer=payload.artist,
                duration=duration_sec,
            )
        await db.update_download_job(job_id, "completed")
    except Exception as exc:
        logger.exception("Download job %s failed", job_id)
        await db.update_download_job(job_id, "failed", str(exc))
    finally:
        youtube.cleanup_work_dir(work_dir)


@router.post("/download")
async def queue_download(
    payload: DownloadRequest,
    background_tasks: BackgroundTasks,
    x_telegram_init_data: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
    db: Database = Depends(_get_db),
    youtube: YouTubeAudioService = Depends(_get_youtube),
    bot_service: TelegramBotService = Depends(_get_bot),
    spotify_public: SpotifyPublicClient = Depends(_get_spotify_public),
) -> dict:
    """Queue a background job to download, convert to MP3, tag, and send via Telegram bot."""
    target_user_id = payload.telegram_user_id
    if x_telegram_init_data:
        target_user_id = verify_telegram_init_data(x_telegram_init_data, settings.telegram_bot_token)
    elif not settings.allow_dev_user:
        raise HTTPException(
            status_code=401,
            detail="Missing Telegram Mini App authentication header.",
        )

    if not bot_service.bot:
        raise HTTPException(
            status_code=500,
            detail="TELEGRAM_BOT_TOKEN is not configured on the backend.",
        )

    sanitized_payload = payload.model_copy(update={"telegram_user_id": target_user_id})
    job_id = uuid.uuid4().hex
    await db.create_download_job(job_id, target_user_id, payload.title, payload.artist)

    background_tasks.add_task(
        _process_download_job,
        job_id,
        sanitized_payload,
        db,
        youtube,
        bot_service,
        spotify_public,
    )
    return {
        "job_id": job_id,
        "status": "queued",
        "message": "Downloading and sending MP3 to your Telegram chat.",
    }


@router.get("/download/{job_id}")
async def get_download_status(
    job_id: str,
    telegram_user_id: int = Depends(resolve_telegram_user),
    db: Database = Depends(_get_db),
) -> dict:
    job = await db.get_download_job(job_id)
    if not job or int(job["telegram_user_id"]) != telegram_user_id:
        raise HTTPException(status_code=404, detail="Download job not found.")
    return job
