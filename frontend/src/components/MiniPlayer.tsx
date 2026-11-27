import { useEffect, useRef, useState } from "react";
import { Track, TrackDownloadState } from "../types";
import {
  CheckIcon,
  DownloadIcon,
  MusicNoteIcon,
  NextIcon,
  PauseIcon,
  PlayIcon,
  PrevIcon,
  SpinnerIcon,
} from "./Icons";

interface MiniPlayerProps {
  track: Track | null;
  audioSrc: string;
  isPlaying: boolean;
  streamLoading: boolean;
  streamError: string;
  hasPrev: boolean;
  hasNext: boolean;
  downloadState?: TrackDownloadState;
  onPlayStateChange: (playing: boolean) => void;
  onPrev: () => void;
  onNext: () => void;
  onDownload: (track: Track) => void;
}

function formatSeconds(sec: number): string {
  if (!Number.isFinite(sec) || sec < 0) return "0:00";
  const whole = Math.floor(sec);
  const mins = Math.floor(whole / 60);
  const rem = whole % 60;
  return `${mins}:${rem.toString().padStart(2, "0")}`;
}

export function MiniPlayer({
  track,
  audioSrc,
  isPlaying,
  streamLoading,
  streamError,
  hasPrev,
  hasNext,
  downloadState,
  onPlayStateChange,
  onPrev,
  onNext,
  onDownload,
}: MiniPlayerProps) {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [playbackError, setPlaybackError] = useState("");

  useEffect(() => {
    setCurrentTime(0);
    setDuration(track ? track.duration_ms / 1000 : 0);
    setPlaybackError("");
  }, [track?.id]);

  useEffect(() => {
    const audio = audioRef.current;
    if (!audio || !audioSrc) return;

    audio.load();
    if (isPlaying) {
      audio.play().catch(() => {
        onPlayStateChange(false);
      });
    }
  }, [audioSrc]);

  useEffect(() => {
    const audio = audioRef.current;
    if (!audio || !audioSrc) return;

    if (isPlaying && audio.paused) {
      audio.play().catch(() => {
        onPlayStateChange(false);
      });
    } else if (!isPlaying && !audio.paused) {
      audio.pause();
    }
  }, [isPlaying, audioSrc]);

  if (!track) {
    return null;
  }

  const togglePlay = () => {
    if (!audioSrc || streamLoading) return;
    onPlayStateChange(!isPlaying);
  };

  const handleSeek = (nextSec: number) => {
    const audio = audioRef.current;
    setCurrentTime(nextSec);
    if (audio && Number.isFinite(nextSec)) {
      audio.currentTime = nextSec;
    }
  };

  const maxDuration = duration > 0 ? duration : Math.max(1, track.duration_ms / 1000);
  const isBusyDl =
    downloadState?.stage === "queued" ||
    downloadState?.stage === "downloading" ||
    downloadState?.stage === "sending";
  const displayError = streamError || playbackError;

  return (
    <aside
      aria-label="Audio mini player"
      className="fixed inset-x-0 bottom-0 z-30 border-t border-[#2A2A34] bg-[#141419]/95 px-4 pb-[calc(0.75rem+env(safe-area-inset-bottom))] pt-3 backdrop-blur-md"
    >
      <audio
        ref={audioRef}
        src={audioSrc || undefined}
        preload="auto"
        onTimeUpdate={(e) => setCurrentTime(e.currentTarget.currentTime)}
        onLoadedMetadata={(e) => {
          const d = e.currentTarget.duration;
          if (Number.isFinite(d) && d > 0) {
            setDuration(d);
          }
        }}
        onPlay={() => {
          setPlaybackError("");
          onPlayStateChange(true);
        }}
        onPause={() => onPlayStateChange(false)}
        onEnded={() => {
          if (hasNext) {
            onNext();
          } else {
            onPlayStateChange(false);
          }
        }}
        onError={() => {
          if (audioSrc) {
            setPlaybackError("Audio playback failed for this source.");
            onPlayStateChange(false);
          }
        }}
      />

      <div className="mx-auto max-w-2xl space-y-2">
        <div className="flex items-center gap-3">
          {track.cover_url ? (
            <img
              src={track.cover_url}
              alt={track.title}
              width={44}
              height={44}
              className="h-[44px] w-[44px] shrink-0 rounded-md object-cover"
            />
          ) : (
            <div className="flex h-[44px] w-[44px] shrink-0 items-center justify-center rounded-md bg-[#1A1A20] text-[#B3B3BC]">
              <MusicNoteIcon className="h-5 w-5" />
            </div>
          )}

          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-semibold text-white">{track.title}</p>
            <p className="truncate text-xs text-[#B3B3BC]">{track.artist}</p>
          </div>

          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={onPrev}
              disabled={!hasPrev}
              aria-label="Previous track"
              className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-full text-[#D2D2DA] hover:bg-[#22222B] hover:text-white disabled:opacity-35"
            >
              <PrevIcon className="h-5 w-5" />
            </button>

            <button
              type="button"
              onClick={togglePlay}
              disabled={streamLoading || !audioSrc}
              aria-label={isPlaying ? "Pause playback" : "Resume playback"}
              className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-full bg-[#1DB954] text-[#05210F] transition-colors hover:bg-[#1ED760] disabled:opacity-60"
            >
              {streamLoading ? (
                <SpinnerIcon className="h-5 w-5" />
              ) : isPlaying ? (
                <PauseIcon className="h-5 w-5" />
              ) : (
                <PlayIcon className="h-5 w-5" />
              )}
            </button>

            <button
              type="button"
              onClick={onNext}
              disabled={!hasNext}
              aria-label="Next track"
              className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-full text-[#D2D2DA] hover:bg-[#22222B] hover:text-white disabled:opacity-35"
            >
              <NextIcon className="h-5 w-5" />
            </button>

            <button
              type="button"
              onClick={() => onDownload(track)}
              disabled={isBusyDl}
              aria-label={`Download ${track.title} MP3 to Telegram`}
              className={`inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-full transition-colors ${
                downloadState?.stage === "completed"
                  ? "text-[#1ED760]"
                  : "text-[#D2D2DA] hover:bg-[#22222B] hover:text-white"
              }`}
            >
              {isBusyDl ? (
                <SpinnerIcon className="h-4 w-4 text-[#1ED760]" />
              ) : downloadState?.stage === "completed" ? (
                <CheckIcon className="h-5 w-5" />
              ) : (
                <DownloadIcon className="h-5 w-5" />
              )}
            </button>
          </div>
        </div>

        <div className="flex items-center gap-2.5">
          <span className="w-10 text-right text-[11px] tabular-nums text-[#B3B3BC]">
            {formatSeconds(currentTime)}
          </span>
          <input
            type="range"
            min={0}
            max={maxDuration}
            step={0.5}
            value={Math.min(currentTime, maxDuration)}
            onChange={(e) => handleSeek(Number(e.target.value))}
            aria-label="Seek audio position"
            className="seek-slider flex-1"
          />
          <span className="w-10 text-[11px] tabular-nums text-[#B3B3BC]">
            {formatSeconds(maxDuration)}
          </span>
        </div>

        {displayError && (
          <p role="alert" className="text-xs text-[#FFB4BC]">
            {displayError}
          </p>
        )}
      </div>
    </aside>
  );
}
