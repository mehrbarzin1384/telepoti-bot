import { FormEvent, useState } from "react";
import { LinkIcon, SpinnerIcon } from "./Icons";

interface SpotifyImportBoxProps {
  loading: boolean;
  error: string;
  onImport: (url: string) => Promise<boolean>;
}

export function SpotifyImportBox({ loading, error, onImport }: SpotifyImportBoxProps) {
  const [url, setUrl] = useState("");

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const trimmed = url.trim();
    if (!trimmed || loading) return;
    const ok = await onImport(trimmed);
    if (ok) {
      setUrl("");
    }
  };

  return (
    <form
      onSubmit={handleSubmit}
      className="rounded-xl border border-[#2A2A34] bg-[#121216] p-3.5 space-y-2.5"
    >
      <div>
        <h2 className="text-sm font-bold text-white">Load Public Spotify Link</h2>
        <p className="mt-0.5 text-xs text-[#B3B3BC]">
          Paste any public Spotify playlist, album, or track URL to load its tracks directly.
        </p>
      </div>

      <div className="flex flex-col gap-2 sm:flex-row">
        <div className="relative flex-1">
          <label htmlFor="spotify-url-input" className="sr-only">
            Spotify playlist, album, or track URL
          </label>
          <LinkIcon className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-[#9E9EA9]" />
          <input
            id="spotify-url-input"
            type="url"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder="https://open.spotify.com/playlist/..."
            required
            className="min-h-[44px] w-full rounded-xl border border-[#2A2A34] bg-[#0A0A0C] pl-10 pr-3 text-sm text-white placeholder-[#9E9EA9] transition-colors focus:border-[#1ED760]"
          />
        </div>

        <button
          type="submit"
          disabled={loading || !url.trim()}
          className="inline-flex min-h-[44px] shrink-0 items-center justify-center gap-2 rounded-xl bg-[#1DB954] px-4 text-sm font-bold text-[#05210F] transition-colors hover:bg-[#1ED760] disabled:opacity-50"
        >
          {loading && <SpinnerIcon className="h-4 w-4" />}
          <span>{loading ? "Loading..." : "Load Tracks"}</span>
        </button>
      </div>

      {error && (
        <p role="alert" className="text-xs text-[#FFB4BC]">
          {error}
        </p>
      )}
    </form>
  );
}
