from pathlib import Path
from aiogram import Bot, Dispatcher
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    WebAppInfo,
)

from app.config import Settings
from app.db import Database


class TelegramBotService:
    """Manages the aiogram v3 Bot, Dispatcher, and audio delivery to users."""

    def __init__(self, settings: Settings, db: Database) -> None:
        self.settings = settings
        self.db = db
        self.bot: Bot | None = None
        self.dp = Dispatcher()
        self._register_handlers()

        if settings.telegram_bot_token:
            self.bot = Bot(token=settings.telegram_bot_token)

    def _register_handlers(self) -> None:
        @self.dp.message(CommandStart())
        async def handle_start(message: Message) -> None:
            webapp_url = self.settings.webapp_url
            if webapp_url.startswith("https://"):
                keyboard = InlineKeyboardMarkup(
                    inline_keyboard=[
                        [
                            InlineKeyboardButton(
                                text="Open Music Player",
                                web_app=WebAppInfo(url=webapp_url),
                            )
                        ]
                    ]
                )
                await message.answer(
                    "Welcome to Telepoti.\n\n"
                    "Open the Mini App to search any song, paste public Spotify playlist or track links, "
                    "stream full tracks, and download tagged MP3 files directly to this chat.",
                    reply_markup=keyboard,
                )
            else:
                await message.answer(
                    "Telepoti bot is running.\n\n"
                    f"Set WEBAPP_URL to an HTTPS URL in .env to enable the Mini App button "
                    f"(current: {webapp_url})."
                )

        @self.dp.message(Command("help"))
        async def handle_help(message: Message) -> None:
            await message.answer(
                "Commands:\n"
                "/start - Open the Spotify Mini App\n"
                "/status - Check your linked Spotify account\n"
                "/help - Show this help message\n\n"
                "Inside the Mini App, tap any track to stream it in full or tap Download "
                "to receive the tagged MP3 directly in this chat."
            )

        @self.dp.message(Command("status"))
        async def handle_status(message: Message) -> None:
            if not message.from_user:
                return
            record = await self.db.get_tokens(message.from_user.id)
            if not record:
                await message.answer(
                    "No Spotify account is linked yet. Open the Mini App with /start to sign in."
                )
                return
            name = record.get("display_name") or record.get("spotify_user_id") or "Spotify User"
            await message.answer(f"Connected to Spotify as: {name}")

    async def send_audio_to_user(
        self,
        telegram_user_id: int,
        mp3_path: Path,
        title: str,
        performer: str,
        duration: int = 0,
        thumb_path: Path | None = None,
    ) -> str | None:
        if not self.bot:
            raise RuntimeError("TELEGRAM_BOT_TOKEN is not configured.")

        audio_file = FSInputFile(mp3_path, filename=mp3_path.name)
        thumb_file = FSInputFile(thumb_path) if thumb_path and thumb_path.exists() else None

        sent = await self.bot.send_audio(
            chat_id=telegram_user_id,
            audio=audio_file,
            title=title or None,
            performer=performer or None,
            duration=duration if duration > 0 else None,
            thumbnail=thumb_file,
        )
        return sent.audio.file_id if sent.audio else None

    async def send_cached_audio_to_user(
        self,
        telegram_user_id: int,
        file_id: str,
    ) -> None:
        if not self.bot:
            raise RuntimeError("TELEGRAM_BOT_TOKEN is not configured.")
        await self.bot.send_audio(chat_id=telegram_user_id, audio=file_id)

    async def close(self) -> None:
        if self.bot:
            await self.bot.session.close()
