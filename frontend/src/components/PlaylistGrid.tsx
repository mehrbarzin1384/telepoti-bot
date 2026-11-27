import { Playlist } from "../types";
import { MusicNoteIcon, SpinnerIcon } from "./Icons";

interface PlaylistGridProps {
  playlists: Playlist[];
  loading: boolean;
  error: string;
  onRetry: () => void;
  onSelectPlaylist: (playlist: Playlist) => void;
}

export function PlaylistGrid({
  playlists,
  loading,
  error,
  onRetry,
  onSelectPlaylist,
}: PlaylistGridProps) {
  if (loading) {
    return (
      <div className="flex items-center justify-center gap-2.5 rounded-xl border border-[#2A2A34] bg-[#121216] p-8 text-sm text-[#B3B3BC]">
        <SpinnerIcon className="h-5 w-5 text-[#1ED760]" />
        <span>Loading your playlists...</span>
      </div>
    );
  }

  if (error) {
    return (
      <div className="rounded-xl border border-[#5A262D] bg-[#1A1214] p-5 text-sm">
        <p className="font-semibold text-[#FFB4BC]">Could not load playlists</p>
        <p className="mt-1 text-[#E5B8BE]">{error}</p>
        <button
          type="button"
          onClick={onRetry}
          className="mt-3 min-h-[44px] rounded-lg border border-[#3E3E4D] bg-[#1A1A20] px-4 text-xs font-semibold text-white hover:bg-[#24242C]"
        >
          Try again
        </button>
      </div>
    );
  }

  if (playlists.length === 0) {
    return (
      <div className="rounded-xl border border-[#2A2A34] bg-[#121216] p-8 text-center">
        <p className="text-sm font-medium text-white">No playlists found</p>
        <p className="mt-1 text-xs text-[#B3B3BC]">
          Create or follow a playlist on Spotify to browse it here.
        </p>
      </div>
    );
  }

  return (
    <ul className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
      {playlists.map((playlist) => (
        <li key={playlist.id}>
          <button
            type="button"
            onClick={() => onSelectPlaylist(playlist)}
            className="flex min-h-[72px] w-full items-center gap-3 rounded-xl border border-[#2A2A34] bg-[#121216] p-2.5 text-left transition-colors hover:border-[#3A3A47] hover:bg-[#1A1A20]"
          >
            {playlist.cover_url ? (
              <img
                src={playlist.cover_url}
                alt={playlist.name}
                width={52}
                height={52}
                loading="lazy"
                className="h-[52px] w-[52px] shrink-0 rounded-lg object-cover"
              />
            ) : (
              <div className="flex h-[52px] w-[52px] shrink-0 items-center justify-center rounded-lg bg-[#1A1A20] text-[#B3B3BC]">
                <MusicNoteIcon className="h-5 w-5" />
              </div>
            )}
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-semibold text-white">{playlist.name}</p>
              <p className="mt-0.5 truncate text-xs text-[#B3B3BC]">
                {playlist.track_count} {playlist.track_count === 1 ? "track" : "tracks"}
                {playlist.owner ? ` · ${playlist.owner}` : ""}
              </p>
            </div>
          </button>
        </li>
      ))}
    </ul>
  );
}
