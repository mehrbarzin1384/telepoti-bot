import { CloseIcon, SearchIcon } from "./Icons";

interface SearchBarProps {
  value: string;
  onChange: (next: string) => void;
}

export function SearchBar({ value, onChange }: SearchBarProps) {
  return (
    <div className="relative">
      <label htmlFor="spotify-search-input" className="sr-only">
        Search Spotify tracks
      </label>
      <SearchIcon className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-[#9E9EA9]" />
      <input
        id="spotify-search-input"
        type="search"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder="Search tracks, artists, or albums..."
        autoComplete="off"
        className="min-h-[46px] w-full rounded-xl border border-[#2A2A34] bg-[#121216] pl-10 pr-11 text-sm text-white placeholder-[#9E9EA9] transition-colors focus:border-[#1ED760]"
      />
      {value && (
        <button
          type="button"
          onClick={() => onChange("")}
          aria-label="Clear search query"
          className="absolute right-1 top-1/2 flex h-[40px] w-[40px] -translate-y-1/2 items-center justify-center rounded-lg text-[#B3B3BC] hover:bg-[#1A1A20] hover:text-white"
        >
          <CloseIcon className="h-4 w-4" />
        </button>
      )}
    </div>
  );
}
