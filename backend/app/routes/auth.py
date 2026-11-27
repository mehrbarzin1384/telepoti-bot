import html
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.config import Settings, get_settings
from app.db import Database
from app.security import create_oauth_state, resolve_telegram_user, verify_oauth_state, verify_telegram_init_data
from app.spotify import SpotifyClient

router = APIRouter(tags=["auth"])


def _get_db(request: Request) -> Database:
    return request.app.state.db


def _get_spotify(request: Request) -> SpotifyClient:
    return request.app.state.spotify


@router.get("/auth/login")
async def spotify_login(
    request: Request,
    init_data: str | None = Query(default=None),
    telegram_user_id: int | None = Query(default=None),
    settings: Settings = Depends(get_settings),
    spotify: SpotifyClient = Depends(_get_spotify),
) -> RedirectResponse:
    """Start Spotify OAuth 2.0 authorization linked to the Telegram user ID."""
    resolved_user_id: int | None = None
    if init_data:
        resolved_user_id = verify_telegram_init_data(init_data, settings.telegram_bot_token)
    elif telegram_user_id and (settings.allow_dev_user or not settings.telegram_bot_token):
        resolved_user_id = telegram_user_id

    if not resolved_user_id:
        raise HTTPException(
            status_code=401,
            detail="Missing valid Telegram user session for Spotify login.",
        )

    state = create_oauth_state(resolved_user_id, settings)
    authorize_url = spotify.build_authorize_url(state)
    return RedirectResponse(url=authorize_url, status_code=302)


@router.get("/auth/callback")
async def spotify_callback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    settings: Settings = Depends(get_settings),
    spotify: SpotifyClient = Depends(_get_spotify),
) -> HTMLResponse:
    """Handle Spotify OAuth callback, persist tokens, and return user to the Mini App."""
    if error:
        safe_error = html.escape(error)
        return HTMLResponse(
            content=(
                "<!doctype html><html><body style='background:#0a0a0c;color:#fff;font-family:sans-serif;"
                "display:flex;min-height:100vh;align-items:center;justify-content:center;padding:24px;'>"
                f"<div style='max-width:420px;text-align:center;'><h2>Spotify login cancelled</h2>"
                f"<p style='color:#b3b3bc;'>Reason: {safe_error}</p>"
                f"<a href='{html.escape(settings.webapp_url)}' style='color:#1ed760;'>Return to Mini App</a>"
                "</div></body></html>"
            ),
            status_code=400,
        )

    if not code or not state:
        raise HTTPException(status_code=400, detail="Missing authorization code or state.")

    telegram_user_id = verify_oauth_state(state, settings)
    profile = await spotify.exchange_code(code, telegram_user_id)
    display_name = html.escape(profile.get("display_name") or profile.get("id") or "Spotify User")
    webapp_url = html.escape(settings.webapp_url)

    return HTMLResponse(
        content=f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Spotify Connected</title>
  <style>
    body {{
      margin: 0;
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
      background: #0a0a0c;
      color: #ffffff;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      padding: 24px;
    }}
    .card {{
      max-width: 380px;
      width: 100%;
      background: #141418;
      border: 1px solid #26262e;
      border-radius: 16px;
      padding: 24px;
      text-align: center;
    }}
    .btn {{
      display: inline-block;
      margin-top: 16px;
      background: #1db954;
      color: #05210f;
      font-weight: 700;
      text-decoration: none;
      padding: 12px 20px;
      border-radius: 999px;
    }}
  </style>
</head>
<body>
  <div class="card">
    <h1 style="font-size:20px;margin:0 0 8px;">Connected as {display_name}</h1>
    <p style="color:#b3b3bc;font-size:14px;margin:0;">
      Your Spotify account is now linked. You can return to Telegram or wait for redirect.
    </p>
    <a class="btn" href="{webapp_url}">Back to Player</a>
  </div>
  <script>
    setTimeout(function () {{
      if (window.opener) {{
        window.close();
      }} else {{
        window.location.replace({webapp_url!r});
      }}
    }}, 900);
  </script>
</body>
</html>"""
    )


@router.get("/api/auth/status")
async def auth_status(
    telegram_user_id: int = Depends(resolve_telegram_user),
    settings: Settings = Depends(get_settings),
    db: Database = Depends(_get_db),
) -> dict:
    """Return Mini App auth mode (oauth vs no_dashboard) and optional Spotify account status."""
    record = await db.get_tokens(telegram_user_id)
    oauth_configured = settings.oauth_configured
    if not record:
        return {
            "connected": False,
            "oauth_configured": oauth_configured,
            "mode": "oauth" if oauth_configured else "no_dashboard",
            "telegram_user_id": telegram_user_id,
            "spotify_user_id": "",
            "display_name": "",
            "avatar_url": "",
        }
    return {
        "connected": True,
        "oauth_configured": oauth_configured,
        "mode": "oauth",
        "telegram_user_id": telegram_user_id,
        "spotify_user_id": record.get("spotify_user_id", ""),
        "display_name": record.get("display_name", ""),
        "avatar_url": record.get("avatar_url", ""),
    }


@router.post("/api/auth/logout")
async def auth_logout(
    telegram_user_id: int = Depends(resolve_telegram_user),
    db: Database = Depends(_get_db),
) -> dict:
    """Disconnect the user's stored Spotify tokens."""
    await db.delete_tokens(telegram_user_id)
    return {"connected": False}
