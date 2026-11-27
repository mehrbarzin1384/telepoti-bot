import hashlib
import hmac
import json
import secrets
import time
from urllib.parse import parse_qsl
from fastapi import Header, HTTPException, Query, status

from app.config import Settings, get_settings


def _derive_signing_key(bot_token: str) -> bytes:
    """Derive a deterministic HMAC key from the bot token (or ephemeral fallback)."""
    secret_material = bot_token or "telepoti-dev-fallback-secret"
    return hashlib.sha256(f"telepoti-oauth-state:{secret_material}".encode()).digest()


def create_oauth_state(telegram_user_id: int, settings: Settings) -> str:
    """Create a short-lived HMAC-signed OAuth state token bound to telegram_user_id."""
    payload = f"{telegram_user_id}:{int(time.time())}:{secrets.token_hex(8)}"
    sig = hmac.new(
        _derive_signing_key(settings.telegram_bot_token),
        payload.encode(),
        hashlib.sha256,
    ).hexdigest()
    return f"{payload}:{sig}"


def verify_oauth_state(state: str, settings: Settings, max_age_seconds: int = 900) -> int:
    """Verify OAuth state signature and expiry, returning the bound telegram_user_id."""
    parts = state.split(":")
    if len(parts) != 4:
        raise HTTPException(status_code=400, detail="Invalid OAuth state format.")

    user_id_str, issued_str, nonce, sig = parts
    payload = f"{user_id_str}:{issued_str}:{nonce}"
    expected = hmac.new(
        _derive_signing_key(settings.telegram_bot_token),
        payload.encode(),
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(sig, expected):
        raise HTTPException(status_code=400, detail="OAuth state signature mismatch.")

    try:
        user_id = int(user_id_str)
        issued_at = int(issued_str)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Malformed OAuth state payload.") from exc

    if time.time() - issued_at > max_age_seconds:
        raise HTTPException(status_code=400, detail="OAuth session expired. Please try again.")

    return user_id


def verify_telegram_init_data(init_data: str, bot_token: str, max_age_seconds: int = 86400) -> int:
    """Validate Telegram Mini App initData signature per Telegram WebApp specification."""
    if not bot_token:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="TELEGRAM_BOT_TOKEN is not configured on the server.",
        )

    parsed = dict(parse_qsl(init_data, keep_blank_values=True))
    received_hash = parsed.pop("hash", None)
    if not received_hash:
        raise HTTPException(status_code=401, detail="Missing Telegram initData hash.")

    auth_date_str = parsed.get("auth_date")
    if auth_date_str:
        try:
            auth_date = int(auth_date_str)
            if time.time() - auth_date > max_age_seconds:
                raise HTTPException(status_code=401, detail="Telegram session expired. Reopen the Mini App.")
        except ValueError as exc:
            raise HTTPException(status_code=401, detail="Invalid Telegram auth_date.") from exc

    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(parsed.items()))
    secret_key = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    computed_hash = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()

    if not hmac.compare_digest(computed_hash, received_hash):
        raise HTTPException(status_code=401, detail="Invalid Telegram initData signature.")

    user_raw = parsed.get("user")
    if not user_raw:
        raise HTTPException(status_code=401, detail="Telegram user data missing from initData.")

    try:
        user_obj = json.loads(user_raw)
        return int(user_obj["id"])
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=401, detail="Unable to parse Telegram user ID.") from exc


def resolve_telegram_user(
    x_telegram_init_data: str | None = Header(default=None),
    telegram_user_id: int | None = Query(default=None),
) -> int:
    """
    Resolve the authenticated Telegram user ID from signed initData header,
    or allow a dev user ID when ALLOW_DEV_USER=true.
    """
    settings = get_settings()
    if x_telegram_init_data:
        return verify_telegram_init_data(x_telegram_init_data, settings.telegram_bot_token)

    if settings.allow_dev_user and telegram_user_id:
        return telegram_user_id

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Open this app inside Telegram, or enable ALLOW_DEV_USER=true for local browser testing.",
    )
