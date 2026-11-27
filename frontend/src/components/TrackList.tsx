import { Track, TrackDownloadState } from "../types";
import {
  CheckIcon,
  DownloadIcon,
  HeartIcon,
  MusicNoteIcon,
  PauseIcon,
  PlayIcon,
  SpinnerIcon,
} from "./Icons";

interface TrackListProps {
  tracks: Track[];
  loading: boolean;
  loadingMore?: boolean;
  hasMore?: boolean;
  error: string;
  emptyTitle: string;
  emptyDescription: string;
  activeTrackId: string | null;
  isPlaying: boolean;
  streamLoadingTrackId: string | null;
  downloads: Record<string, TrackDownloadState>;
  savedIds?: Set<string>;
  onToggleSave?: (track: Track) => void;
  onPlayTrack: (track: Track, list: Track[]) => void;
  onDownloadTrack: (track: Track) => void;
  onLoadMore?: () => void;
  onRetry?: () => void;
}

export function formatDuration(ms: number): string {
  const totalSec = Math.max(0, Math.floor(ms / 1000));
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec % 60;
  return `${mins}:${secs.toString().padStart(2, "0")}`;
}

export function TrackList({
  tracks,
  loading,
  loadingMore = false,
  hasMore = false,
  error,
  emptyTitle,
  emptyDescription,
  activeTrackId,
  isPlaying,
  streamLoadingTrackId,
  downloads,
  savedIds,
  onToggleSave,
  onPlayTrack,
  onDownloadTrack,
  onLoadMore,
  onRetry,
}: TrackListProps) {
  if (loading) {
    return (
      <div className="flex items-center justify-center gap-2.5 rounded-xl border border-[#2A2A34] bg-[#121216] p-8 text-sm text-[#B3B3BC]">
        <SpinnerIcon className="h-5 w-5 text-[#1ED760]" />
        <span>Loading tracks...</span>
      </div>
    );
  }

  if (error) {
    return (
      <div className="rounded-xl border border-[#5A262D] bg-[#1A1214] p-5 text-sm">
        <p className="font-semibold text-[#FFB4BC]">Could not load tracks</p>
        <p className="mt-1 text-[#E5B8BE]">{error}</p>
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="mt-3 min-h-[44px] rounded-lg border border-[#3E3E4D] bg-[#1A1A20] px-4 text-xs font-semibold text-white hover:bg-[#24242C]"
          >
            Try again
          </button>
        )}
      </div>
    );
  }

  if (tracks.length === 0) {
    return (
      <div className="rounded-xl border border-[#2A2A34] bg-[#121216] p-8 text-center">
        <p className="text-sm font-medium text-white">{emptyTitle}</p>
        <p className="mt-1 text-xs text-[#B3B3BC]">{emptyDescription}</p>
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <ul className="divide-y divide-[#22222A] overflow-hidden rounded-xl border border-[#2A2A34] bg-[#121216]">
        {tracks.map((track) => {
          const isActive = activeTrackId === track.id;
          const isLoadingStream = streamLoadingTrackId === track.id;
          const isSaved = savedIds?.has(track.id) ?? false;
          const dl = downloads[track.id];
          const isBusyDl =
            dl?.stage === "queued" || dl?.stage === "downloading" || dl?.stage === "sending";

          return (
            <li
              key={track.id}
              className={`flex items-center gap-1.5 px-2.5 py-2 transition-colors ${
                isActive ? "bg-[#1A241E]" : "hover:bg-[#1A1A20]"
              }`}
            >
              <button
                type="button"
                onClick={() => onPlayTrack(track, tracks)}
                aria-label={
                  isActive && isPlaying
                    ? `Pause ${track.title} by ${track.artist}`
                    : `Play ${track.title} by ${track.artist}`
                }
                className="flex min-h-[48px] min-w-0 flex-1 items-center gap-3 rounded-lg px-1 py-1 text-left"
              >
                <div className="relative h-12 w-12 shrink-0 overflow-hidden rounded-md bg-[#1A1A20]">
                  {track.cover_url ? (
                    <img
                      src={track.cover_url}
                      alt={`${track.album || track.title} cover`}
                      width={48}
                      height={48}
                      loading="lazy"
                      className="h-12 w-12 object-cover"
                    />
                  ) : (
                    <div className="flex h-12 w-12 items-center justify-center text-[#B3B3BC]">
                      <MusicNoteIcon className="h-5 w-5" />
                    </div>
                  )}
                  <span
                    className={`absolute inset-0 flex items-center justify-center bg-black/55 text-white transition-opacity ${
                      isActive || isLoadingStream ? "opacity-100" : "opacity-0 hover:opacity-100"
                    }`}
                  >
                    {isLoadingStream ? (
                      <SpinnerIcon className="h-5 w-5 text-[#1ED760]" />
                    ) : isActive && isPlaying ? (
                      <PauseIcon className="h-5 w-5 text-[#1ED760]" />
                    ) : (
                      <PlayIcon className="h-5 w-5" />
                    )}
                  </span>
                </div>

                <div className="min-w-0 flex-1">
                  <p
                    className={`truncate text-sm font-semibold ${
                      isActive ? "text-[#1ED760]" : "text-white"
                    }`}
                  >
                    {track.title}
                  </p>
                  <p className="mt-0.5 truncate text-xs text-[#B3B3BC]">{track.artist}</p>
                  {dl?.stage === "failed" && (
                    <p className="mt-0.5 truncate text-[11px] text-[#FFB4BC]">
                      Download failed: {dl.error || "Check bot configuration"}
                    </p>
                  )}
                </div>

                <span className="shrink-0 text-xs tabular-nums text-[#9E9EA9]">
                  {track.duration_ms > 0 ? formatDuration(track.duration_ms) : "--:--"}
                </span>
              </button>

              {onToggleSave && (
                <button
                  type="button"
                  onClick={() => onToggleSave(track)}
                  aria-label={isSaved ? `Remove ${track.title} from Saved` : `Save ${track.title}`}
                  aria-pressed={isSaved}
                  className={`inline-flex min-h-[44px] min-w-[44px] shrink-0 items-center justify-center rounded-lg transition-colors ${
                    isSaved
                      ? "text-[#1ED760] hover:bg-[#1DB954]/15"
                      : "text-[#9E9EA9] hover:bg-[#22222A] hover:text-white"
                  }`}
                >
                  <HeartIcon className="h-4 w-4" filled={isSaved} />
                </button>
              )}

              <button
                type="button"
                onClick={() => onDownloadTrack(track)}
                disabled={isBusyDl}
                aria-label={`Download ${track.title} MP3 to Telegram`}
                title={
                  dl?.stage === "completed"
                    ? "Sent to Telegram"
                    : isBusyDl
                      ? "Sending to Telegram..."
                      : "Download MP3 to Telegram"
                }
                className={`inline-flex min-h-[44px] min-w-[44px] shrink-0 items-center justify-center rounded-lg border px-2.5 text-xs font-semibold transition-colors ${
                  dl?.stage === "completed"
                    ? "border-[#1DB954]/50 bg-[#1DB954]/15 text-[#1ED760]"
                    : isBusyDl
                      ? "border-[#2A2A34] bg-[#1A1A20] text-[#1ED760]"
                      : "border-[#2A2A34] bg-[#18181E] text-[#D2D2DA] hover:border-[#3E3E4D] hover:bg-[#22222A] hover:text-white"
                }`}
              >
                {isBusyDl ? (
                  <SpinnerIcon className="h-4 w-4" />
                ) : dl?.stage === "completed" ? (
                  <CheckIcon className="h-4 w-4" />
                ) : (
                  <DownloadIcon className="h-4 w-4" />
                )}
              </button>
            </li>
          );
        })}
      </ul>

      {hasMore && onLoadMore && (
        <button
          type="button"
          onClick={onLoadMore}
          disabled={loadingMore}
          className="flex min-h-[44px] w-full items-center justify-center gap-2 rounded-xl border border-[#2A2A34] bg-[#121216] px-4 text-sm font-semibold text-white hover:bg-[#1A1A20] disabled:opacity-60"
        >
          {loadingMore && <SpinnerIcon className="h-4 w-4 text-[#1ED760]" />}
          <span>{loadingMore ? "Loading more..." : "Load more tracks"}</span>
        </button>
      )}
    </div>
  );
}
