import { MusicNoteIcon, SpinnerIcon } from "./Icons";

interface ConnectScreenProps {
  onConnect: () => void;
  onRefreshStatus: () => void;
  checking: boolean;
  isTelegramWebApp: boolean;
  devUserId: number | null;
}

export function ConnectScreen({
  onConnect,
  onRefreshStatus,
  checking,
  isTelegramWebApp,
  devUserId,
}: ConnectScreenProps) {
  return (
    <section className="mx-auto mt-6 max-w-md rounded-2xl border border-[#2A2A34] bg-[#121216] p-6">
      <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-[#1DB954]/15 text-[#1ED760]">
        <MusicNoteIcon className="h-6 w-6" />
      </div>

      <h2 className="mt-4 text-xl font-bold text-white">Connect your Spotify account</h2>
      <p className="mt-2 text-sm leading-relaxed text-[#B3B3BC]">
        Sign in with Spotify to browse your Liked Songs, private playlists, and search any track.
        Tracks play in full length inside the Mini App and download as tagged MP3 files to your
        Telegram chat.
      </p>

      <div className="mt-6 flex flex-col gap-3">
        <button
          type="button"
          onClick={onConnect}
          className="inline-flex min-h-[46px] w-full items-center justify-center rounded-full bg-[#1DB954] px-5 text-sm font-bold text-[#05210F] transition-colors hover:bg-[#1ED760] active:scale-[0.99]"
        >
          Connect Spotify
        </button>

        <button
          type="button"
          onClick={onRefreshStatus}
          disabled={checking}
          className="inline-flex min-h-[44px] w-full items-center justify-center gap-2 rounded-full border border-[#2A2A34] bg-[#1A1A20] px-5 text-sm font-medium text-white transition-colors hover:border-[#3F3F4E] hover:bg-[#23232B] disabled:opacity-60"
        >
          {checking && <SpinnerIcon className="h-4 w-4 text-[#1ED760]" />}
          <span>{checking ? "Checking connection..." : "I already signed in, refresh"}</span>
        </button>
      </div>

      {!isTelegramWebApp && (
        <p className="mt-4 rounded-lg border border-[#2A2A34] bg-[#0A0A0C] px-3 py-2 text-xs text-[#B3B3BC]">
          Browser dev mode active (Telegram user ID: <span className="font-mono text-white">{devUserId}</span>).
          Requires <code className="text-[#1ED760]">ALLOW_DEV_USER=true</code> in backend .env.
        </p>
      )}
    </section>
  );
}
