import asyncio
import contextlib
import hashlib
import hmac
import logging
from pathlib import Path
import httpx
from aiogram.types import Update
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.bot import TelegramBotService
from app.config import get_settings
from app.db import Database
from app.routes import auth, media, spotify
from app.spotify import SpotifyClient
from app.spotify_public import SpotifyPublicClient
from app.youtube import YouTubeAudioService

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def _webhook_secret(bot_token: str) -> str:
    return hashlib.sha256(f"telepoti-webhook:{bot_token}".encode()).hexdigest()[:32]


async def _keepalive_loop(health_url: str, interval_seconds: int = 300) -> None:
    """Ping the public /api/health endpoint every 5 minutes so free hosting stays awake."""
    async with httpx.AsyncClient(timeout=10.0) as client:
        while True:
            await asyncio.sleep(interval_seconds)
            try:
                resp = await client.get(health_url)
                logger.debug("Keepalive ping %s -> %s", health_url, resp.status_code)
            except Exception as exc:
                logger.debug("Keepalive ping failed: %s", exc)


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    db = Database(settings.db_file)
    await db.init()

    spotify_client = SpotifyClient(settings, db)
    spotify_public = SpotifyPublicClient()
    youtube_service = YouTubeAudioService(settings)
    bot_service = TelegramBotService(settings, db)

    app.state.db = db
    app.state.spotify = spotify_client
    app.state.spotify_public = spotify_public
    app.state.youtube = youtube_service
    app.state.bot_service = bot_service
    app.state.webhook_secret = _webhook_secret(settings.telegram_bot_token) if settings.telegram_bot_token else ""

    polling_task: asyncio.Task | None = None
    keepalive_task: asyncio.Task | None = None
    webapp_base = settings.webapp_url.rstrip("/")
    if webapp_base.startswith("https://"):
        keepalive_task = asyncio.create_task(
            _keepalive_loop(f"{webapp_base}/api/health", interval_seconds=300)
        )
        logger.info("5-minute self-keepalive task started for %s", webapp_base)

    if bot_service.bot:
        use_webhook = webapp_base.startswith("https://")
        if use_webhook:
            webhook_url = f"{webapp_base}/telegram/webhook"
            try:
                await bot_service.bot.set_webhook(
                    url=webhook_url,
                    secret_token=app.state.webhook_secret,
                    drop_pending_updates=False,
                )
                logger.info("Telegram webhook registered at %s", webhook_url)
            except Exception as exc:
                logger.warning("Failed to set webhook (%s); falling back to polling.", exc)
                use_webhook = False

        if not use_webhook:
            await bot_service.bot.delete_webhook(drop_pending_updates=False)
            polling_task = asyncio.create_task(
                bot_service.dp.start_polling(bot_service.bot, handle_signals=False)
            )
            logger.info("Telegram bot polling started.")
    else:
        logger.warning("TELEGRAM_BOT_TOKEN not set; Telegram bot disabled.")

    try:
        yield
    finally:
        for task in (keepalive_task, polling_task):
            if task:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        await bot_service.close()
        await spotify_client.close()
        await spotify_public.close()
        await youtube_service.close()


settings = get_settings()
app = FastAPI(title="Telepoti API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(spotify.router)
app.include_router(media.router)


@app.post("/telegram/webhook")
async def telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
) -> dict:
    expected = getattr(request.app.state, "webhook_secret", "")
    if not expected or not x_telegram_bot_api_secret_token or not hmac.compare_digest(
        x_telegram_bot_api_secret_token, expected
    ):
        raise HTTPException(status_code=403, detail="Invalid webhook secret.")

    bot_service: TelegramBotService = request.app.state.bot_service
    if not bot_service.bot:
        raise HTTPException(status_code=503, detail="Bot is not configured.")

    payload = await request.json()
    update = Update.model_validate(payload)
    await bot_service.dp.feed_update(bot_service.bot, update)
    return {"ok": True}


@app.get("/api/health")
async def health_check() -> dict:
    return {"status": "ok"}


# Serve built frontend bundle when available (enables single-tunnel deployment via ngrok/cloudflared).
frontend_dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if frontend_dist.exists():
    app.mount("/", StaticFiles(directory=frontend_dist, html=True), name="frontend")
