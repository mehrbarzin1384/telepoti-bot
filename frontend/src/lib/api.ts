import { AuthStatus, Playlist, StreamInfo, Track } from "../types";
import { TelegramContext } from "./telegram";

const API_BASE = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

function buildUrl(path: string, tg: TelegramContext, extraParams?: Record<string, string | number>): string {
  const url = new URL(`${API_BASE}${path}`, window.location.origin);
  if (!tg.initData && tg.userId) {
    url.searchParams.set("telegram_user_id", String(tg.userId));
  }
  if (extraParams) {
    for (const [k, v] of Object.entries(extraParams)) {
      url.searchParams.set(k, String(v));
    }
  }
  return API_BASE ? url.toString() : `${url.pathname}${url.search}`;
}

async function apiFetch<T>(
  path: string,
  tg: TelegramContext,
  options: RequestInit = {},
  extraParams?: Record<string, string | number>,
): Promise<T> {
  const headers = new Headers(options.headers);
  if (tg.initData) {
    headers.set("X-Telegram-Init-Data", tg.initData);
  }
  if (options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const resp = await fetch(buildUrl(path, tg, extraParams), {
    ...options,
    headers,
  });

  if (!resp.ok) {
    let detail = `Request failed (${resp.status})`;
    try {
      const data = await resp.json();
      if (data?.detail) {
        detail = String(data.detail);
      }
    } catch {
      // Keep generic error detail.
    }
    throw new ApiError(detail, resp.status);
  }

  return (await resp.json()) as T;
}

export function getSpotifyLoginUrl(tg: TelegramContext): string {
  const params = new URLSearchParams();
  if (tg.initData) {
    params.set("init_data", tg.initData);
  } else if (tg.userId) {
    params.set("telegram_user_id", String(tg.userId));
  }
  const base = API_BASE || window.location.origin;
  return `${base}/auth/login?${params.toString()}`;
}

export function getAuthStatus(tg: TelegramContext): Promise<AuthStatus> {
  return apiFetch<AuthStatus>("/api/auth/status", tg);
}

export function logoutSpotify(tg: TelegramContext): Promise<{ connected: boolean }> {
  return apiFetch<{ connected: boolean }>("/api/auth/logout", tg, { method: "POST" });
}

export interface PagedTracks {
  items: Track[];
  total: number;
  offset: number;
  limit: number;
  has_more: boolean;
}

export function getLikedSongs(tg: TelegramContext, offset = 0, limit = 50): Promise<PagedTracks> {
  return apiFetch<PagedTracks>("/api/spotify/liked", tg, {}, { offset, limit });
}

export interface PagedPlaylists {
  items: Playlist[];
  total: number;
  has_more: boolean;
}

export function getPlaylists(tg: TelegramContext, offset = 0, limit = 50): Promise<PagedPlaylists> {
  return apiFetch<PagedPlaylists>("/api/spotify/playlists", tg, {}, { offset, limit });
}

export function getPlaylistTracks(
  tg: TelegramContext,
  playlistId: string,
  offset = 0,
  limit = 50,
): Promise<PagedTracks> {
  return apiFetch<PagedTracks>(
    `/api/spotify/playlists/${encodeURIComponent(playlistId)}/tracks`,
    tg,
    {},
    { offset, limit },
  );
}

export function searchTracks(
  tg: TelegramContext,
  query: string,
  limit = 20,
): Promise<{ items: Track[]; total: number; source?: string }> {
  return apiFetch<{ items: Track[]; total: number; source?: string }>(
    "/api/spotify/search",
    tg,
    {},
    { q: query, limit },
  );
}

export interface ImportResult {
  kind: "playlist" | "album" | "track";
  playlist: Playlist | null;
  tracks: Track[];
}

export function importSpotifyUrl(tg: TelegramContext, url: string): Promise<ImportResult> {
  return apiFetch<ImportResult>("/api/spotify/import", tg, {
    method: "POST",
    body: JSON.stringify({ url }),
  });
}

export function getPublicPlaylists(tg: TelegramContext): Promise<PagedPlaylists> {
  return apiFetch<PagedPlaylists>("/api/spotify/public/playlists", tg);
}

export function getPublicPlaylistTracks(
  tg: TelegramContext,
  playlistId: string,
  refresh = false,
): Promise<PagedTracks> {
  return apiFetch<PagedTracks>(
    `/api/spotify/public/playlists/${encodeURIComponent(playlistId)}/tracks`,
    tg,
    {},
    refresh ? { refresh: "true" } : undefined,
  );
}

export function deletePublicPlaylist(tg: TelegramContext, playlistId: string): Promise<{ deleted: boolean }> {
  return apiFetch<{ deleted: boolean }>(
    `/api/spotify/public/playlists/${encodeURIComponent(playlistId)}`,
    tg,
    { method: "DELETE" },
  );
}

export function getFavorites(tg: TelegramContext): Promise<PagedTracks> {
  return apiFetch<PagedTracks>("/api/spotify/public/favorites", tg);
}

export function saveFavorite(tg: TelegramContext, track: Track): Promise<{ saved: boolean }> {
  return apiFetch<{ saved: boolean }>("/api/spotify/public/favorites", tg, {
    method: "POST",
    body: JSON.stringify(track),
  });
}

export function removeFavorite(tg: TelegramContext, trackId: string): Promise<{ deleted: boolean }> {
  return apiFetch<{ deleted: boolean }>(
    `/api/spotify/public/favorites/${encodeURIComponent(trackId)}`,
    tg,
    { method: "DELETE" },
  );
}

export function getStreamInfo(
  tg: TelegramContext,
  query: string,
  durationMs = 0,
): Promise<StreamInfo> {
  const params: Record<string, string | number> = { query };
  if (durationMs > 0) {
    params.duration_ms = durationMs;
  }
  return apiFetch<StreamInfo>("/api/stream", tg, {}, params);
}

export function resolveProxyAudioUrl(proxyPath: string): string {
  if (/^https?:\/\//i.test(proxyPath)) {
    return proxyPath;
  }
  return API_BASE ? `${API_BASE}${proxyPath}` : proxyPath;
}

export function queueDownload(
  tg: TelegramContext,
  track: Track,
): Promise<{ job_id: string; status: string; message: string }> {
  return apiFetch<{ job_id: string; status: string; message: string }>("/api/download", tg, {
    method: "POST",
    body: JSON.stringify({
      title: track.title,
      artist: track.artist,
      album: track.album,
      cover_url: track.cover_url,
      spotify_url: track.spotify_url,
      duration_ms: track.duration_ms,
      telegram_user_id: tg.userId || 0,
    }),
  });
}

export function getDownloadStatus(
  tg: TelegramContext,
  jobId: string,
): Promise<{ job_id: string; status: "queued" | "downloading" | "sending" | "completed" | "failed"; error_message: string }> {
  return apiFetch("/api/download/" + encodeURIComponent(jobId), tg);
}
