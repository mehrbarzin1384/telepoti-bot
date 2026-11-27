import { LibraryTab } from "../types";

interface LibraryTabsProps {
  activeTab: LibraryTab;
  isOAuthConnected: boolean;
  onChange: (tab: LibraryTab) => void;
}

export function LibraryTabs({ activeTab, isOAuthConnected, onChange }: LibraryTabsProps) {
  const tabs: { id: LibraryTab; label: string }[] = [
    { id: "search", label: "Search" },
    { id: "playlists", label: isOAuthConnected ? "Playlists" : "Spotify Links" },
    { id: "liked", label: isOAuthConnected ? "Liked Songs" : "Saved" },
  ];

  return (
    <div
      role="tablist"
      aria-label="Music library sections"
      className="grid grid-cols-3 gap-1.5 rounded-xl border border-[#2A2A34] bg-[#121216] p-1"
    >
      {tabs.map((tab) => {
        const selected = activeTab === tab.id;
        return (
          <button
            key={tab.id}
            type="button"
            role="tab"
            aria-selected={selected}
            onClick={() => onChange(tab.id)}
            className={`min-h-[44px] rounded-lg px-2 text-xs font-semibold transition-colors sm:px-3 sm:text-sm ${
              selected
                ? "bg-[#1DB954] text-[#05210F]"
                : "text-[#B3B3BC] hover:bg-[#1A1A20] hover:text-white"
            }`}
          >
            {tab.label}
          </button>
        );
      })}
    </div>
  );
}
