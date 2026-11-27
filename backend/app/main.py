import asyncio
import contextlib
import logging
from pathlib import Path
from fastapi import FastAPI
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

    polling_task: asyncio.Task | None = None
    if bot_service.bot:
        await bot_service.bot.delete_webhook(drop_pending_updates=False)
        polling_task = asyncio.create_task(
            bot_service.dp.start_polling(bot_service.bot, handle_signals=False)
        )
        logger.info("Telegram bot polling started.")
    else:
        logger.warning("TELEGRAM_BOT_TOKEN not set; Telegram bot polling disabled.")

    try:
        yield
    finally:
        if polling_task:
            polling_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await polling_task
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


@app.get("/api/health")
async def health_check() -> dict:
    return {"status": "ok"}


# Serve built frontend bundle when available (enables single-tunnel deployment via ngrok/cloudflared).
frontend_dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if frontend_dist.exists():
    app.mount("/", StaticFiles(directory=frontend_dist, html=True), name="frontend")
