import { AuthStatus } from "../types";
import { LogOutIcon, MusicNoteIcon } from "./Icons";

interface HeaderProps {
  auth: AuthStatus | null;
  onLogout: () => void;
  loggingOut: boolean;
}

export function Header({ auth, onLogout, loggingOut }: HeaderProps) {
  return (
    <header className="sticky top-0 z-20 border-b border-[#2A2A34] bg-[#0A0A0C]/95 px-4 py-3 backdrop-blur-md">
      <div className="mx-auto flex max-w-2xl items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-[#1DB954] text-[#05210F]">
            <MusicNoteIcon className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-base font-bold tracking-tight text-white">Telepoti</h1>
            <p className="text-xs text-[#B3B3BC]">Full-track player and MP3 bot</p>
          </div>
        </div>

        {auth?.connected && (
          <div className="flex items-center gap-2">
            <div className="flex items-center gap-2 rounded-full border border-[#2A2A34] bg-[#121216] py-1 pl-1.5 pr-3">
              {auth.avatar_url ? (
                <img
                  src={auth.avatar_url}
                  alt={auth.display_name || "Spotify avatar"}
                  width={26}
                  height={26}
                  className="h-[26px] w-[26px] rounded-full object-cover"
                />
              ) : (
                <span className="flex h-[26px] w-[26px] items-center justify-center rounded-full bg-[#1DB954] text-xs font-bold text-[#05210F]">
                  {(auth.display_name || "S").slice(0, 1).toUpperCase()}
                </span>
              )}
              <span className="max-w-[110px] truncate text-xs font-medium text-white">
                {auth.display_name || auth.spotify_user_id || "Connected"}
              </span>
            </div>

            <button
              type="button"
              onClick={onLogout}
              disabled={loggingOut}
              aria-label="Disconnect Spotify account"
              className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-lg border border-[#2A2A34] bg-[#121216] text-[#B3B3BC] transition-colors hover:border-[#3E3E4D] hover:bg-[#1A1A20] hover:text-white disabled:opacity-60"
            >
              <LogOutIcon className="h-4 w-4" />
            </button>
          </div>
        )}
      </div>
    </header>
  );
}
