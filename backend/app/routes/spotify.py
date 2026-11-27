from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.db import Database
from app.security import resolve_telegram_user
from app.spotify import SpotifyClient
from app.spotify_public import SpotifyPublicClient
from app.youtube import YouTubeAudioService

router = APIRouter(prefix="/api/spotify", tags=["spotify"])


class ImportUrlRequest(BaseModel):
    url: str = Field(..., min_length=5, max_length=500)


class FavoriteTrackPayload(BaseModel):
    id: str = Field(..., min_length=1, max_length=200)
    title: str = Field(..., min_length=1, max_length=300)
    artist: str = Field(..., min_length=1, max_length=300)
    album: str = Field(default="", max_length=300)
    cover_url: str = Field(default="", max_length=1000)
    duration_ms: int = Field(default=0, ge=0)
    spotify_url: str = Field(default="", max_length=1000)


def _get_spotify(request: Request) -> SpotifyClient:
    return request.app.state.spotify


def _get_public(request: Request) -> SpotifyPublicClient:
    return request.app.state.spotify_public


def _get_youtube(request: Request) -> YouTubeAudioService:
    return request.app.state.youtube


def _get_db(request: Request) -> Database:
    return request.app.state.db


@router.get("/liked")
async def get_liked_songs(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=50),
    telegram_user_id: int = Depends(resolve_telegram_user),
    spotify: SpotifyClient = Depends(_get_spotify),
) -> dict:
    return await spotify.get_liked_songs(telegram_user_id, offset=offset, limit=limit)


@router.get("/playlists")
async def get_playlists(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=50),
    telegram_user_id: int = Depends(resolve_telegram_user),
    spotify: SpotifyClient = Depends(_get_spotify),
) -> dict:
    return await spotify.get_playlists(telegram_user_id, offset=offset, limit=limit)


@router.get("/playlists/{playlist_id}/tracks")
async def get_playlist_tracks(
    playlist_id: str,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=50),
    telegram_user_id: int = Depends(resolve_telegram_user),
    spotify: SpotifyClient = Depends(_get_spotify),
) -> dict:
    return await spotify.get_playlist_tracks(
        telegram_user_id,
        playlist_id=playlist_id,
        offset=offset,
        limit=limit,
    )


@router.get("/search")
async def search_tracks(
    q: str = Query(..., min_length=1, max_length=200),
    limit: int = Query(default=20, ge=1, le=50),
    telegram_user_id: int = Depends(resolve_telegram_user),
    db: Database = Depends(_get_db),
    spotify: SpotifyClient = Depends(_get_spotify),
    youtube: YouTubeAudioService = Depends(_get_youtube),
) -> dict:
    """
    Search tracks via Spotify Web API when the user is connected with OAuth,
    or directly via YouTube when running in No-Dashboard mode.
    """
    cleaned_query = q.strip()
    token_record = await db.get_tokens(telegram_user_id)
    if token_record:
        return await spotify.search_tracks(telegram_user_id, query=cleaned_query, limit=limit)

    items = await youtube.search_tracks(cleaned_query, limit=min(limit, 20))
    return {"items": items, "total": len(items), "source": "youtube"}


@router.post("/import")
async def import_public_spotify_url(
    payload: ImportUrlRequest,
    telegram_user_id: int = Depends(resolve_telegram_user),
    public_client: SpotifyPublicClient = Depends(_get_public),
    db: Database = Depends(_get_db),
) -> dict:
    """Parse any public Spotify playlist, album, or track URL from embed HTML without API keys."""
    parsed = await public_client.fetch_public_entity(payload.url)
    playlist = parsed.get("playlist")
    tracks = parsed.get("tracks") or []

    if playlist:
        await db.save_public_playlist(
            telegram_user_id=telegram_user_id,
            playlist_id=playlist["id"],
            name=playlist["name"],
            owner=playlist["owner"],
            cover_url=playlist["cover_url"],
            spotify_url=playlist["spotify_url"],
            tracks=tracks,
        )

    return parsed


@router.get("/public/playlists")
async def list_public_playlists(
    telegram_user_id: int = Depends(resolve_telegram_user),
    db: Database = Depends(_get_db),
) -> dict:
    items = await db.list_public_playlists(telegram_user_id)
    return {"items": items, "total": len(items), "has_more": False}


@router.get("/public/playlists/{playlist_id}/tracks")
async def get_public_playlist_tracks(
    playlist_id: str,
    refresh: bool = Query(default=False),
    telegram_user_id: int = Depends(resolve_telegram_user),
    db: Database = Depends(_get_db),
    public_client: SpotifyPublicClient = Depends(_get_public),
) -> dict:
    playlist = await db.get_public_playlist(telegram_user_id, playlist_id)
    if not playlist:
        raise HTTPException(status_code=404, detail="Imported playlist not found.")

    tracks = playlist["tracks"]
    if refresh and playlist.get("spotify_url"):
        refreshed = await public_client.fetch_public_entity(playlist["spotify_url"])
        if refreshed.get("playlist"):
            tracks = refreshed["tracks"]
            pl_meta = refreshed["playlist"]
            await db.save_public_playlist(
                telegram_user_id=telegram_user_id,
                playlist_id=pl_meta["id"],
                name=pl_meta["name"],
                owner=pl_meta["owner"],
                cover_url=pl_meta["cover_url"],
                spotify_url=pl_meta["spotify_url"],
                tracks=tracks,
            )

    return {
        "items": tracks,
        "total": len(tracks),
        "offset": 0,
        "limit": len(tracks),
        "has_more": False,
    }


@router.delete("/public/playlists/{playlist_id}")
async def remove_public_playlist(
    playlist_id: str,
    telegram_user_id: int = Depends(resolve_telegram_user),
    db: Database = Depends(_get_db),
) -> dict:
    await db.delete_public_playlist(telegram_user_id, playlist_id)
    return {"deleted": True}


@router.get("/public/favorites")
async def list_favorites(
    telegram_user_id: int = Depends(resolve_telegram_user),
    db: Database = Depends(_get_db),
) -> dict:
    items = await db.list_favorite_tracks(telegram_user_id)
    return {"items": items, "total": len(items), "offset": 0, "limit": len(items), "has_more": False}


@router.post("/public/favorites")
async def add_favorite(
    track: FavoriteTrackPayload,
    telegram_user_id: int = Depends(resolve_telegram_user),
    db: Database = Depends(_get_db),
) -> dict:
    await db.save_favorite_track(telegram_user_id, track.model_dump())
    return {"saved": True}


@router.delete("/public/favorites/{track_id}")
async def remove_favorite(
    track_id: str,
    telegram_user_id: int = Depends(resolve_telegram_user),
    db: Database = Depends(_get_db),
) -> dict:
    await db.delete_favorite_track(telegram_user_id, track_id)
    return {"deleted": True}
