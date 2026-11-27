export interface Track {
  id: string;
  title: string;
  artist: string;
  artists: string[];
  album: string;
  cover_url: string;
  duration_ms: number;
  spotify_url: string;
}

export interface Playlist {
  id: string;
  name: string;
  description: string;
  cover_url: string;
  track_count: number;
  owner: string;
  spotify_url?: string;
}

export interface AuthStatus {
  connected: boolean;
  oauth_configured: boolean;
  mode: "oauth" | "no_dashboard";
  telegram_user_id: number;
  spotify_user_id: string;
  display_name: string;
  avatar_url: string;
}

export interface StreamInfo {
  query: string;
  stream_url: string;
  proxy_url: string;
  title: string;
  duration: number;
  ext: string;
  cached: boolean;
}

export type DownloadStage = "queued" | "downloading" | "sending" | "completed" | "failed";

export interface TrackDownloadState {
  jobId: string;
  stage: DownloadStage;
  error?: string;
}

export type LibraryTab = "search" | "playlists" | "liked";
