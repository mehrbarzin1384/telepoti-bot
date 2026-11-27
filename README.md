# Telepoti

Full-stack Telegram Bot and Telegram Mini App (WebApp) integrating with Spotify for library browsing, instant full-track playback via YouTube (no 30-second preview limit), and one-click tagged MP3 delivery to your Telegram chat.

## Project Structure

```text
.
├── .env.example
├── README.md
├── backend/
│   ├── requirements.txt
│   ├── tests/
│   │   └── test_core.py
│   └── app/
│       ├── main.py          # FastAPI app, aiogram v3 bot polling, static frontend serving
│       ├── config.py        # Environment settings
│       ├── db.py            # SQLite token & download job persistence
│       ├── security.py      # Telegram initData HMAC verification & signed OAuth state
│       ├── spotify.py       # Async Spotify OAuth & Web API client with token refresh
│       ├── youtube.py       # yt-dlp stream extractor/cache, ffmpeg MP3 + mutagen ID3 tagging
│       ├── bot.py           # aiogram v3 handlers (/start, /help, /status) & send_audio
│       └── routes/
│           ├── auth.py      # /auth/login, /auth/callback, /api/auth/status, /api/auth/logout
│           ├── spotify.py   # /api/spotify/liked, /playlists, /playlists/{id}/tracks, /search
│           └── media.py     # /api/stream, /api/stream/proxy, /api/download, /api/download/{id}
└── frontend/
    ├── index.html
    ├── package.json
    ├── vite.config.ts
    └── src/
        ├── App.tsx
        ├── lib/
        │   ├── api.ts
        │   └── telegram.ts
        └── components/
            ├── Header.tsx
            ├── ConnectScreen.tsx
            ├── LibraryTabs.tsx
            ├── SearchBar.tsx
            ├── PlaylistGrid.tsx
            ├── TrackList.tsx
            └── MiniPlayer.tsx
```

## Prerequisites

- **Python 3.11+**
- **Node.js 20+** and **npm**
- **ffmpeg** installed and available on your system `PATH` (required by `yt-dlp` to convert downloaded audio to MP3):
  - **Windows:** `winget install Gyan.FFmpeg` (or `choco install ffmpeg`)
  - **macOS:** `brew install ffmpeg`
  - **Ubuntu / Debian:** `sudo apt update && sudo apt install -y ffmpeg`
  - Verify with `ffmpeg -version`.
- A **Telegram Bot Token** from [@BotFather](https://t.me/BotFather).
- *(Optional)* A **Spotify Developer App** from the [Spotify Developer Dashboard](https://developer.spotify.com/dashboard) — only required if you want OAuth login for private Liked Songs. Leave `SPOTIFY_CLIENT_ID` and `SPOTIFY_CLIENT_SECRET` blank to run in **No-Dashboard Mode** (public Spotify playlist/album/track URL parsing via Spotify embed HTML + YouTube search).

## Environment Setup

1. Copy `.env.example` to `.env` in the repository root:

   ```bash
   cp .env.example .env
   ```

2. Fill in your credentials in `.env`:
   - `TELEGRAM_BOT_TOKEN`: Token from `@BotFather`.
   - `WEBAPP_URL`: Public HTTPS URL where the Mini App is served (for example `https://your-subdomain.ngrok-free.app`).
   - *(Optional)* `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`, `SPOTIFY_REDIRECT_URI`: Only needed if enabling Spotify OAuth mode.

## Local Setup & Running

### 1. Install Backend Dependencies

```bash
cd backend
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
```

### 2. Install & Build Frontend

```bash
cd frontend
npm install
npm run build
```

When `frontend/dist` exists, FastAPI automatically serves the compiled Mini App at `/`, so a single HTTPS tunnel exposes both the frontend and backend on the same origin.

### 3. Expose HTTPS for Telegram Mini App (ngrok or cloudflared)

Telegram Mini Apps require a public `https://` URL. Start a tunnel pointing to port `8000`:

**Using ngrok:**
```bash
ngrok http 8000
```

**Or using Cloudflare Quick Tunnel (cloudflared):**
```bash
cloudflared tunnel --url http://localhost:8000
```

Copy the generated `https://...` URL and update `.env`:
```env
SPOTIFY_REDIRECT_URI=https://<your-tunnel-domain>/auth/callback
WEBAPP_URL=https://<your-tunnel-domain>
```
Add `https://<your-tunnel-domain>/auth/callback` to **Redirect URIs** in your Spotify Developer Dashboard.

### 4. Start the Backend + Telegram Bot

From `backend/` (with the virtual environment activated):

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Open your bot in Telegram and send `/start`, then tap **Open Music Player** to launch the Mini App.

### Development Mode (Hot Reload)

For frontend hot-reloading during UI work:
1. Start the backend on port `8000`: `uvicorn app.main:app --reload --port 8000`
2. Start Vite dev server on port `5173`: `cd frontend && npm run dev`
3. Vite proxies `/api/*` and `/auth/*` to `http://127.0.0.1:8000`.
4. If testing directly in a desktop browser outside Telegram, set `ALLOW_DEV_USER=true` in `.env` (keep `false` in production).
