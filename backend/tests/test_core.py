import asyncio
import hashlib
import hmac
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.db import Database
from app.main import app
from app.security import create_oauth_state, verify_oauth_state, verify_telegram_init_data
from app.spotify import normalize_track
from app.spotify_public import SpotifyPublicClient, _track_id_to_gid
from app.youtube import CachedStream, YouTubeAudioService


def build_signed_init_data(user_id: int, bot_token: str) -> str:
    auth_date = str(int(time.time()))
    user_json = json.dumps({"id": user_id, "first_name": "Tester"}, separators=(",", ":"))
    fields = {"auth_date": auth_date, "user": user_json}
    data_check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret_key = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    sig = hmac.new(secret_key, data_check.encode(), hashlib.sha256).hexdigest()
    fields["hash"] = sig
    return urlencode(fields)


class CoreTests(unittest.TestCase):
    def test_oauth_state_roundtrip(self) -> None:
        settings = Settings(telegram_bot_token="12345:test-token")
        state = create_oauth_state(424242, settings)
        self.assertEqual(verify_oauth_state(state, settings), 424242)

    def test_telegram_init_data_verification(self) -> None:
        token = "99999:secret-bot-token"
        init_data = build_signed_init_data(777888, token)
        self.assertEqual(verify_telegram_init_data(init_data, token), 777888)

    def test_normalize_track(self) -> None:
        raw = {
            "id": "abc123",
            "name": "Track Name",
            "artists": [{"name": "Artist One"}, {"name": "Artist Two"}],
            "album": {"name": "Album Title", "images": [{"url": "https://img.example/cover.jpg"}]},
            "duration_ms": 215000,
            "external_urls": {"spotify": "https://open.spotify.com/track/abc123"},
            "is_local": False,
        }
        normalized = normalize_track(raw)
        self.assertIsNotNone(normalized)
        assert normalized is not None
        self.assertEqual(normalized["artist"], "Artist One, Artist Two")
        self.assertEqual(normalized["cover_url"], "https://img.example/cover.jpg")
        self.assertEqual(normalized["duration_ms"], 215000)

    def test_database_tokens_and_jobs(self) -> None:
        async def run() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                db = Database(Path(tmp) / "test.db")
                await db.init()
                await db.upsert_tokens(
                    telegram_user_id=101,
                    access_token="acc-1",
                    refresh_token="ref-1",
                    expires_at=time.time() + 3600,
                    display_name="Alice",
                )
                row = await db.get_tokens(101)
                self.assertIsNotNone(row)
                assert row is not None
                self.assertEqual(row["access_token"], "acc-1")
                self.assertEqual(row["display_name"], "Alice")

                await db.create_download_job("job-1", 101, "Song", "Artist")
                await db.update_download_job("job-1", "completed")
                job = await db.get_download_job("job-1")
                self.assertIsNotNone(job)
                assert job is not None
                self.assertEqual(job["status"], "completed")

                await db.delete_tokens(101)
                self.assertIsNone(await db.get_tokens(101))

        asyncio.run(run())

    def test_stream_cache_hit(self) -> None:
        async def run() -> None:
            service = YouTubeAudioService(Settings())
            try:
                service._cache["daft punk - get lucky"] = CachedStream(
                    query="Daft Punk - Get Lucky",
                    stream_url="https://audio.example/stream.m4a",
                    title="Daft Punk - Get Lucky",
                    duration=369,
                    ext="m4a",
                    protocol="https",
                    http_headers={},
                    expires_at=time.time() + 600,
                )
                entry, cached = await service.get_stream("Daft Punk - Get Lucky")
                self.assertTrue(cached)
                self.assertEqual(entry.stream_url, "https://audio.example/stream.m4a")
            finally:
                await service.close()

        asyncio.run(run())

    def test_candidate_ranking_rejects_30s_preview_and_prefers_matching_duration(self) -> None:
        candidates = [
            {"id": "1", "title": "Can't Let Go", "uploader": "Kingdom Come", "duration": 390.0},
            {"id": "2", "title": "Can't Let Go (Remastered)", "uploader": "Kingdom Come", "duration": 30.0},
            {"id": "3", "title": "Can't Let Go (Director's Cut)", "uploader": "Kingdom Come", "duration": 159.0},
        ]
        ranked = YouTubeAudioService._rank_candidates(
            candidates,
            "Kingdom Come - Can't Let Go - Director's Cut",
            expected_duration_ms=159000,
        )
        ids = [c["id"] for c in ranked]
        self.assertNotIn("2", ids)
        self.assertEqual(ids[0], "3")

    def test_fastapi_endpoints_smoke(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_file = Path(tmp) / "smoke.db"
            get_settings.cache_clear()
            import os

            old_env = {
                k: os.environ.get(k)
                for k in (
                    "DATABASE_PATH",
                    "TELEGRAM_BOT_TOKEN",
                    "SPOTIFY_CLIENT_ID",
                    "SPOTIFY_CLIENT_SECRET",
                )
            }
            os.environ["DATABASE_PATH"] = str(db_file)
            os.environ["TELEGRAM_BOT_TOKEN"] = ""
            os.environ["SPOTIFY_CLIENT_ID"] = "smoke-client-id"
            os.environ["SPOTIFY_CLIENT_SECRET"] = "smoke-client-secret"
            os.environ["ALLOW_DEV_USER"] = "true"
            get_settings.cache_clear()

            try:
                with TestClient(app) as client:
                    health = client.get("/api/health")
                    self.assertEqual(health.status_code, 200)
                    self.assertEqual(health.json(), {"status": "ok"})

                    auth_status = client.get("/api/auth/status?telegram_user_id=12345")
                    self.assertEqual(auth_status.status_code, 200)
                    self.assertFalse(auth_status.json()["connected"])
                    self.assertEqual(auth_status.json()["mode"], "oauth")

                    login = client.get(
                        "/auth/login?telegram_user_id=12345",
                        follow_redirects=False,
                    )
                    self.assertEqual(login.status_code, 302)
                    self.assertIn("accounts.spotify.com/authorize", login.headers["location"])
            finally:
                for k, v in old_env.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v
                os.environ.pop("ALLOW_DEV_USER", None)
                get_settings.cache_clear()

    def test_public_spotify_embed_parser_and_storage(self) -> None:
        sample_next_data = {
            "props": {
                "pageProps": {
                    "state": {
                        "data": {
                            "entity": {
                                "name": "Test Public Playlist",
                                "subtitle": "Curator",
                                "coverArt": {"sources": [{"url": "https://img.example/pl.jpg"}]},
                                "trackList": [
                                    {
                                        "uri": "spotify:track:111aaa",
                                        "title": "Midnight City",
                                        "subtitle": "M83,\xa0Anthony Gonzalez",
                                        "duration": 243000,
                                    }
                                ],
                            }
                        }
                    }
                }
            }
        }
        fake_html = (
            f'<html><body><script id="__NEXT_DATA__" type="application/json">'
            f"{json.dumps(sample_next_data)}</script></body></html>"
        )
        parsed = SpotifyPublicClient.parse_embed_html(fake_html, "playlist", "pl123")
        self.assertEqual(parsed["kind"], "playlist")
        self.assertEqual(parsed["playlist"]["name"], "Test Public Playlist")
        self.assertEqual(len(parsed["tracks"]), 1)
        self.assertEqual(parsed["tracks"][0]["artist"], "M83, Anthony Gonzalez")

        async def check_db() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                db = Database(Path(tmp) / "pub.db")
                await db.init()
                pl = parsed["playlist"]
                await db.save_public_playlist(
                    99,
                    pl["id"],
                    pl["name"],
                    pl["owner"],
                    pl["cover_url"],
                    pl["spotify_url"],
                    parsed["tracks"],
                )
                playlists = await db.list_public_playlists(99)
                self.assertEqual(len(playlists), 1)
                self.assertEqual(playlists[0]["track_count"], 1)

                await db.save_favorite_track(99, parsed["tracks"][0])
                favs = await db.list_favorite_tracks(99)
                self.assertEqual(len(favs), 1)
                self.assertEqual(favs[0]["title"], "Midnight City")

        asyncio.run(check_db())

    def test_no_dashboard_auth_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            import os

            old_env = {
                k: os.environ.get(k)
                for k in (
                    "DATABASE_PATH",
                    "TELEGRAM_BOT_TOKEN",
                    "SPOTIFY_CLIENT_ID",
                    "SPOTIFY_CLIENT_SECRET",
                    "ALLOW_DEV_USER",
                )
            }
            os.environ["DATABASE_PATH"] = str(Path(tmp) / "nodash.db")
            os.environ["TELEGRAM_BOT_TOKEN"] = ""
            os.environ["SPOTIFY_CLIENT_ID"] = ""
            os.environ["SPOTIFY_CLIENT_SECRET"] = ""
            os.environ["ALLOW_DEV_USER"] = "true"
            get_settings.cache_clear()
            try:
                with TestClient(app) as client:
                    res = client.get("/api/auth/status?telegram_user_id=555")
                    self.assertEqual(res.status_code, 200)
                    data = res.json()
                    self.assertFalse(data["oauth_configured"])
                    self.assertEqual(data["mode"], "no_dashboard")

                    wh = client.post("/telegram/webhook", json={"update_id": 1})
                    self.assertEqual(wh.status_code, 403)
            finally:
                for k, v in old_env.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v
                get_settings.cache_clear()

    def test_telegram_file_id_cache_and_gid_helper(self) -> None:
        self.assertEqual(len(_track_id_to_gid("0SkQIOuG3Bx0RZNCoTPZKB")), 32)

        async def check_cache() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                db = Database(Path(tmp) / "cache.db")
                await db.init()
                await db.save_cached_audio(
                    "artist::song",
                    "CQACAgIAAxkBAAIBZ2",
                    "Song",
                    "Artist",
                    210,
                )
                row = await db.get_cached_audio("artist::song")
                self.assertIsNotNone(row)
                assert row is not None
                self.assertEqual(row["file_id"], "CQACAgIAAxkBAAIBZ2")
                self.assertEqual(row["duration"], 210)

        asyncio.run(check_cache())


if __name__ == "__main__":
    unittest.main()
