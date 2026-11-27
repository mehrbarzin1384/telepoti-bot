from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env file."""

    telegram_bot_token: str = ""
    spotify_client_id: str = ""
    spotify_client_secret: str = ""
    spotify_redirect_uri: str = "http://localhost:8000/auth/callback"
    webapp_url: str = "http://localhost:5173"

    database_path: str = "./data/telepoti.db"
    download_temp_dir: str = "./data/tmp_downloads"
    mp3_bitrate: str = "320"
    stream_cache_ttl_seconds: int = 3600
    yt_cookies: str = ""
    yt_cookies_file: str = ""
    allow_dev_user: bool = False
    cors_origins: str = ""
    api_host: str = "0.0.0.0"
    api_port: int = 8000

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def oauth_configured(self) -> bool:
        return bool(self.spotify_client_id.strip() and self.spotify_client_secret.strip())

    @property
    def cors_origin_list(self) -> list[str]:
        origins = {
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            self.webapp_url.rstrip("/"),
        }
        if self.cors_origins:
            for item in self.cors_origins.split(","):
                cleaned = item.strip().rstrip("/")
                if cleaned:
                    origins.add(cleaned)
        return sorted(o for o in origins if o)

    @property
    def db_file(self) -> Path:
        return Path(self.database_path)

    @property
    def temp_dir(self) -> Path:
        return Path(self.download_temp_dir)


@lru_cache
def get_settings() -> Settings:
    return Settings()
