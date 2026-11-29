import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ConnectScreen } from "./components/ConnectScreen";
import { Header } from "./components/Header";
import { ArrowLeftIcon, RefreshIcon, SpinnerIcon, TrashIcon } from "./components/Icons";
import { LibraryTabs } from "./components/LibraryTabs";
import { MiniPlayer } from "./components/MiniPlayer";
import { PlaylistGrid } from "./components/PlaylistGrid";
import { SearchBar } from "./components/SearchBar";
import { SpotifyImportBox } from "./components/SpotifyImportBox";
import { TrackList } from "./components/TrackList";
import {
  ApiError,
  deletePublicPlaylist,
  getAuthStatus,
  getDownloadStatus,
  getFavorites,
  getLikedSongs,
  getPlaylistTracks,
  getPlaylists,
  getPublicPlaylistTracks,
  getPublicPlaylists,
  getSpotifyLoginUrl,
  getStreamInfo,
  importSpotifyUrl,
  logoutSpotify,
  queueDownload,
  removeFavorite,
  resolveProxyAudioUrl,
  saveFavorite,
  searchTracks,
} from "./lib/api";
import { initTelegramApp, openExternalOrSameWindow } from "./lib/telegram";
import { AuthStatus, LibraryTab, Playlist, Track, TrackDownloadState } from "./types";

export function App() {
  const tg = useMemo(() => initTelegramApp(), []);

  const [auth, setAuth] = useState<AuthStatus | null>(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [authError, setAuthError] = useState("");
  const [loggingOut, setLoggingOut] = useState(false);

  const [activeTab, setActiveTab] = useState<LibraryTab>("playlists");

  // Saved / Liked songs state
  const [likedTracks, setLikedTracks] = useState<Track[]>([]);
  const [likedLoading, setLikedLoading] = useState(false);
  const [likedLoadingMore, setLikedLoadingMore] = useState(false);
  const [likedHasMore, setLikedHasMore] = useState(false);
  const [likedError, setLikedError] = useState("");

  // Playlists state
  const [playlists, setPlaylists] = useState<Playlist[]>([]);
  const [playlistsLoading, setPlaylistsLoading] = useState(false);
  const [playlistsError, setPlaylistsError] = useState("");
  const [selectedPlaylist, setSelectedPlaylist] = useState<Playlist | null>(null);
  const [playlistTracks, setPlaylistTracks] = useState<Track[]>([]);
  const [playlistTracksLoading, setPlaylistTracksLoading] = useState(false);
  const [playlistTracksLoadingMore, setPlaylistTracksLoadingMore] = useState(false);
  const [playlistTracksHasMore, setPlaylistTracksHasMore] = useState(false);
  const [playlistTracksError, setPlaylistTracksError] = useState("");

  // Public Spotify URL import state
  const [importLoading, setImportLoading] = useState(false);
  const [importError, setImportError] = useState("");
  const [importedSingleTracks, setImportedSingleTracks] = useState<Track[]>([]);

  // Search state
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<Track[]>([]);
  const [searchLoading, setSearchLoading] = useState(false);
  const [searchError, setSearchError] = useState("");

  // Player state
  const [queue, setQueue] = useState<Track[]>([]);
  const [currentTrack, setCurrentTrack] = useState<Track | null>(null);
  const [audioSrc, setAudioSrc] = useState("");
  const [isPlaying, setIsPlaying] = useState(false);
  const [streamLoadingTrackId, setStreamLoadingTrackId] = useState<string | null>(null);
  const [streamError, setStreamError] = useState("");

  // Downloads state
  const [downloads, setDownloads] = useState<Record<string, TrackDownloadState>>({});
  const pollTimersRef = useRef<Record<string, number>>({});

  const isOAuthConnected = Boolean(auth?.connected);
  const needsOAuthLogin = Boolean(auth && auth.oauth_configured && !auth.connected);
  const isReady = Boolean(auth && (!auth.oauth_configured || auth.connected));

  const savedIds = useMemo(() => new Set(likedTracks.map((t) => t.id)), [likedTracks]);
  const restoredFromLocalRef = useRef(false);
  const storageKeyPlaylists = `telepoti_playlists_${tg.userId || "anon"}`;
  const storageKeyFavorites = `telepoti_favorites_${tg.userId || "anon"}`;

  const persistPlaylistsLocally = useCallback(
    (items: Playlist[]) => {
      try {
        const urls = items.map((p) => p.spotify_url).filter((u): u is string => Boolean(u));
        window.localStorage.setItem(storageKeyPlaylists, JSON.stringify(urls));
      } catch {
        // Ignore storage quota errors.
      }
    },
    [storageKeyPlaylists],
  );

  const persistFavoritesLocally = useCallback(
    (items: Track[]) => {
      try {
        window.localStorage.setItem(storageKeyFavorites, JSON.stringify(items));
      } catch {
        // Ignore storage quota errors.
      }
    },
    [storageKeyFavorites],
  );

  const checkAuth = useCallback(async () => {
    setAuthLoading(true);
    setAuthError("");
    try {
      const status = await getAuthStatus(tg);
      setAuth(status);
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : "Failed to verify Telegram session.");
    } finally {
      setAuthLoading(false);
    }
  }, [tg]);

  useEffect(() => {
    checkAuth();
  }, [checkAuth]);

  useEffect(() => {
    const handleVisibility = () => {
      if (document.visibilityState === "visible" && needsOAuthLogin) {
        checkAuth();
      }
    };
    window.addEventListener("focus", handleVisibility);
    document.addEventListener("visibilitychange", handleVisibility);
    return () => {
      window.removeEventListener("focus", handleVisibility);
      document.removeEventListener("visibilitychange", handleVisibility);
    };
  }, [needsOAuthLogin, checkAuth]);

  useEffect(() => {
    return () => {
      Object.values(pollTimersRef.current).forEach((timerId) => window.clearInterval(timerId));
    };
  }, []);

  const loadLikedOrFavorites = useCallback(
    async (offset = 0, append = false) => {
      if (append) {
        setLikedLoadingMore(true);
      } else {
        setLikedLoading(true);
        setLikedError("");
      }
      try {
        const res = isOAuthConnected
          ? await getLikedSongs(tg, offset, 50)
          : await getFavorites(tg);
        setLikedTracks((prev) => (append ? [...prev, ...res.items] : res.items));
        setLikedHasMore(res.has_more);
      } catch (err) {
        if (err instanceof ApiError && err.status === 401 && isOAuthConnected) {
          setAuth((prev) => (prev ? { ...prev, connected: false } : prev));
        }
        setLikedError(err instanceof Error ? err.message : "Failed to load saved tracks.");
      } finally {
        setLikedLoading(false);
        setLikedLoadingMore(false);
      }
    },
    [isOAuthConnected, tg],
  );

  const loadPlaylists = useCallback(async () => {
    setPlaylistsLoading(true);
    setPlaylistsError("");
    try {
      const res = isOAuthConnected ? await getPlaylists(tg, 0, 50) : await getPublicPlaylists(tg);
      setPlaylists(res.items);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401 && isOAuthConnected) {
        setAuth((prev) => (prev ? { ...prev, connected: false } : prev));
      }
      setPlaylistsError(err instanceof Error ? err.message : "Failed to load playlists.");
    } finally {
      setPlaylistsLoading(false);
    }
  }, [isOAuthConnected, tg]);

  const loadPlaylistTracks = useCallback(
    async (playlist: Playlist, offset = 0, append = false, refresh = false) => {
      if (append) {
        setPlaylistTracksLoadingMore(true);
      } else {
        setPlaylistTracksLoading(true);
        setPlaylistTracksError("");
      }
      try {
        const res = isOAuthConnected
          ? await getPlaylistTracks(tg, playlist.id, offset, 50)
          : await getPublicPlaylistTracks(tg, playlist.id, refresh);
        setPlaylistTracks((prev) => (append ? [...prev, ...res.items] : res.items));
        setPlaylistTracksHasMore(res.has_more);
      } catch (err) {
        setPlaylistTracksError(
          err instanceof Error ? err.message : "Failed to load playlist tracks.",
        );
      } finally {
        setPlaylistTracksLoading(false);
        setPlaylistTracksLoadingMore(false);
      }
    },
    [isOAuthConnected, tg],
  );

  useEffect(() => {
    if (!isReady) return;
    loadLikedOrFavorites(0, false);
    loadPlaylists();
  }, [isReady, loadLikedOrFavorites, loadPlaylists]);

  // Restore saved playlists & favorites from localStorage if server ephemeral disk was reset.
  useEffect(() => {
    if (!isReady || isOAuthConnected || restoredFromLocalRef.current) return;
    if (playlistsLoading || likedLoading) return;
    restoredFromLocalRef.current = true;

    const restore = async () => {
      try {
        if (playlists.length === 0) {
          const rawUrls = window.localStorage.getItem(storageKeyPlaylists);
          const urls: string[] = rawUrls ? JSON.parse(rawUrls) : [];
          if (urls.length > 0) {
            await Promise.allSettled(urls.map((u) => importSpotifyUrl(tg, u)));
            await loadPlaylists();
          }
        } else {
          persistPlaylistsLocally(playlists);
        }

        if (likedTracks.length === 0) {
          const rawFavs = window.localStorage.getItem(storageKeyFavorites);
          const favs: Track[] = rawFavs ? JSON.parse(rawFavs) : [];
          if (favs.length > 0) {
            await Promise.allSettled(favs.map((t) => saveFavorite(tg, t)));
            await loadLikedOrFavorites(0, false);
          }
        } else {
          persistFavoritesLocally(likedTracks);
        }
      } catch {
        // Ignore localStorage parse errors.
      }
    };
    restore();
  }, [
    isReady,
    isOAuthConnected,
    playlistsLoading,
    likedLoading,
    playlists,
    likedTracks,
    storageKeyPlaylists,
    storageKeyFavorites,
    persistPlaylistsLocally,
    persistFavoritesLocally,
    loadPlaylists,
    loadLikedOrFavorites,
    tg,
  ]);

  // Debounced search against Spotify API (if OAuth) or YouTube (No-Dashboard mode)
  useEffect(() => {
    if (!isReady || activeTab !== "search") return;
    const trimmed = searchQuery.trim();
    if (!trimmed) {
      setSearchResults([]);
      setSearchError("");
      setSearchLoading(false);
      return;
    }

    setSearchLoading(true);
    setSearchError("");
    const timer = window.setTimeout(async () => {
      try {
        const res = await searchTracks(tg, trimmed, 20);
        setSearchResults(res.items);
      } catch (err) {
        setSearchError(err instanceof Error ? err.message : "Search failed.");
      } finally {
        setSearchLoading(false);
      }
    }, 350);

    return () => window.clearTimeout(timer);
  }, [isReady, activeTab, searchQuery, tg]);

  const handleConnect = () => {
    const loginUrl = getSpotifyLoginUrl(tg);
    openExternalOrSameWindow(loginUrl);
  };

  const handleLogout = async () => {
    setLoggingOut(true);
    try {
      await logoutSpotify(tg);
      setAuth((prev) => (prev ? { ...prev, connected: false } : null));
      setLikedTracks([]);
      setPlaylists([]);
      setSelectedPlaylist(null);
      setSearchResults([]);
      setCurrentTrack(null);
      setAudioSrc("");
      setIsPlaying(false);
    } finally {
      setLoggingOut(false);
    }
  };

  const handleImportSpotify = async (url: string): Promise<boolean> => {
    setImportLoading(true);
    setImportError("");
    try {
      const result = await importSpotifyUrl(tg, url);
      if (result.playlist) {
        const updated = await getPublicPlaylists(tg);
        setPlaylists(updated.items);
        persistPlaylistsLocally(updated.items);
        setSelectedPlaylist(result.playlist);
        setPlaylistTracks(result.tracks);
        setPlaylistTracksHasMore(false);
      } else if (result.tracks.length > 0) {
        setImportedSingleTracks((prev) => {
          const existingIds = new Set(prev.map((item) => item.id));
          const merged = [...result.tracks.filter((t) => !existingIds.has(t.id)), ...prev];
          return merged;
        });
      }
      return true;
    } catch (err) {
      setImportError(err instanceof Error ? err.message : "Could not load Spotify link.");
      return false;
    } finally {
      setImportLoading(false);
    }
  };

  const handleDeletePlaylist = async (playlistId: string) => {
    await deletePublicPlaylist(tg, playlistId);
    setSelectedPlaylist(null);
    setPlaylistTracks([]);
    const updated = await getPublicPlaylists(tg);
    setPlaylists(updated.items);
    persistPlaylistsLocally(updated.items);
  };

  const handleToggleSave = async (track: Track) => {
    const alreadySaved = savedIds.has(track.id);
    if (alreadySaved) {
      setLikedTracks((prev) => {
        const next = prev.filter((item) => item.id !== track.id);
        persistFavoritesLocally(next);
        return next;
      });
      try {
        await removeFavorite(tg, track.id);
      } catch {
        await loadLikedOrFavorites(0, false);
      }
    } else {
      setLikedTracks((prev) => {
        const next = [track, ...prev];
        persistFavoritesLocally(next);
        return next;
      });
      try {
        await saveFavorite(tg, track);
      } catch {
        await loadLikedOrFavorites(0, false);
      }
    }
  };

  const handlePlayTrack = useCallback(
    async (track: Track, list: Track[]) => {
      setQueue(list);
      if (currentTrack?.id === track.id && audioSrc) {
        setIsPlaying((prev) => !prev);
        return;
      }

      setCurrentTrack(track);
      setStreamError("");
      setStreamLoadingTrackId(track.id);
      setIsPlaying(false);

      try {
        const query = `${track.artist} - ${track.title}`;
        const stream = await getStreamInfo(tg, query, track.duration_ms);
        setAudioSrc(resolveProxyAudioUrl(stream.proxy_url));
        setIsPlaying(true);
      } catch (err) {
        setStreamError(err instanceof Error ? err.message : "Failed to load track audio.");
        setAudioSrc("");
        setIsPlaying(false);
      } finally {
        setStreamLoadingTrackId(null);
      }
    },
    [audioSrc, currentTrack?.id, tg],
  );

  const currentIndex = currentTrack ? queue.findIndex((item) => item.id === currentTrack.id) : -1;
  const hasPrev = currentIndex > 0;
  const hasNext = currentIndex >= 0 && currentIndex < queue.length - 1;

  const handlePrev = () => {
    if (hasPrev) {
      handlePlayTrack(queue[currentIndex - 1], queue);
    }
  };

  const handleNext = () => {
    if (hasNext) {
      handlePlayTrack(queue[currentIndex + 1], queue);
    }
  };

  const handleDownloadTrack = async (track: Track) => {
    setDownloads((prev) => ({
      ...prev,
      [track.id]: { jobId: "", stage: "queued" },
    }));

    try {
      const queued = await queueDownload(tg, track);
      setDownloads((prev) => ({
        ...prev,
        [track.id]: { jobId: queued.job_id, stage: "queued" },
      }));

      if (pollTimersRef.current[track.id]) {
        window.clearInterval(pollTimersRef.current[track.id]);
      }

      pollTimersRef.current[track.id] = window.setInterval(async () => {
        try {
          const status = await getDownloadStatus(tg, queued.job_id);
          setDownloads((prev) => ({
            ...prev,
            [track.id]: {
              jobId: queued.job_id,
              stage: status.status,
              error: status.error_message,
            },
          }));

          if (status.status === "completed" || status.status === "failed") {
            window.clearInterval(pollTimersRef.current[track.id]);
            delete pollTimersRef.current[track.id];
          }
        } catch {
          window.clearInterval(pollTimersRef.current[track.id]);
          delete pollTimersRef.current[track.id];
        }
      }, 1500);
    } catch (err) {
      setDownloads((prev) => ({
        ...prev,
        [track.id]: {
          jobId: "",
          stage: "failed",
          error: err instanceof Error ? err.message : "Failed to queue download.",
        },
      }));
    }
  };

  return (
    <div className="min-h-screen bg-[#0A0A0C] text-white">
      <Header auth={auth} onLogout={handleLogout} loggingOut={loggingOut} />

      <main className={`mx-auto max-w-2xl px-4 pt-4 ${currentTrack ? "pb-36" : "pb-10"}`}>
        {authLoading && !auth ? (
          <div className="mt-10 flex items-center justify-center gap-2.5 rounded-xl border border-[#2A2A34] bg-[#121216] p-8 text-sm text-[#B3B3BC]">
            <SpinnerIcon className="h-5 w-5 text-[#1ED760]" />
            <span>Initializing Telegram Mini App...</span>
          </div>
        ) : authError ? (
          <div className="mt-6 rounded-xl border border-[#5A262D] bg-[#1A1214] p-5 text-sm">
            <p className="font-semibold text-[#FFB4BC]">Session check failed</p>
            <p className="mt-1 text-[#E5B8BE]">{authError}</p>
            <button
              type="button"
              onClick={checkAuth}
              className="mt-3 min-h-[44px] rounded-lg border border-[#3E3E4D] bg-[#1A1A20] px-4 text-xs font-semibold text-white hover:bg-[#24242C]"
            >
              Retry
            </button>
          </div>
        ) : needsOAuthLogin ? (
          <ConnectScreen
            onConnect={handleConnect}
            onRefreshStatus={checkAuth}
            checking={authLoading}
            isTelegramWebApp={tg.isTelegramWebApp}
            devUserId={tg.userId}
          />
        ) : (
          <div className="space-y-4">
            <LibraryTabs
              activeTab={activeTab}
              isOAuthConnected={isOAuthConnected}
              onChange={(tab) => {
                setActiveTab(tab);
                if (tab !== "playlists") {
                  setSelectedPlaylist(null);
                }
              }}
            />

            {activeTab === "search" && (
              <section aria-label="Search music" className="space-y-3">
                <SearchBar value={searchQuery} onChange={setSearchQuery} />
                {!searchQuery.trim() ? (
                  <div className="rounded-xl border border-[#2A2A34] bg-[#121216] p-8 text-center">
                    <p className="text-sm font-medium text-white">
                      {isOAuthConnected
                        ? "Search the Spotify catalog"
                        : "Search any song or artist"}
                    </p>
                    <p className="mt-1 text-xs text-[#B3B3BC]">
                      Play full tracks instantly or tap Download to receive the tagged MP3 in Telegram.
                    </p>
                  </div>
                ) : (
                  <TrackList
                    tracks={searchResults}
                    loading={searchLoading}
                    error={searchError}
                    emptyTitle={`No results for "${searchQuery.trim()}"`}
                    emptyDescription="Try another track title or artist name."
                    activeTrackId={currentTrack?.id || null}
                    isPlaying={isPlaying}
                    streamLoadingTrackId={streamLoadingTrackId}
                    downloads={downloads}
                    savedIds={!isOAuthConnected ? savedIds : undefined}
                    onToggleSave={!isOAuthConnected ? handleToggleSave : undefined}
                    onPlayTrack={handlePlayTrack}
                    onDownloadTrack={handleDownloadTrack}
                  />
                )}
              </section>
            )}

            {activeTab === "playlists" && (
              <section aria-label="Playlists" className="space-y-3">
                {!isOAuthConnected && !selectedPlaylist && (
                  <SpotifyImportBox
                    loading={importLoading}
                    error={importError}
                    onImport={handleImportSpotify}
                  />
                )}

                {!isOAuthConnected && !selectedPlaylist && importedSingleTracks.length > 0 && (
                  <div className="space-y-2">
                    <h2 className="text-sm font-bold text-white">Loaded Spotify Tracks</h2>
                    <TrackList
                      tracks={importedSingleTracks}
                      loading={false}
                      error=""
                      emptyTitle=""
                      emptyDescription=""
                      activeTrackId={currentTrack?.id || null}
                      isPlaying={isPlaying}
                      streamLoadingTrackId={streamLoadingTrackId}
                      downloads={downloads}
                      savedIds={savedIds}
                      onToggleSave={handleToggleSave}
                      onPlayTrack={handlePlayTrack}
                      onDownloadTrack={handleDownloadTrack}
                    />
                  </div>
                )}

                {!selectedPlaylist ? (
                  <div className="space-y-2.5">
                    <h2 className="text-base font-bold text-white">
                      {isOAuthConnected ? "Your Playlists" : "Imported Spotify Playlists"}
                    </h2>
                    <PlaylistGrid
                      playlists={playlists}
                      loading={playlistsLoading}
                      error={playlistsError}
                      onRetry={loadPlaylists}
                      onSelectPlaylist={(pl) => {
                        setSelectedPlaylist(pl);
                        loadPlaylistTracks(pl, 0, false);
                      }}
                    />
                  </div>
                ) : (
                  <>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => {
                          setSelectedPlaylist(null);
                          setPlaylistTracks([]);
                        }}
                        aria-label="Back to playlists"
                        className="inline-flex min-h-[44px] items-center gap-1.5 rounded-lg border border-[#2A2A34] bg-[#121216] px-3 text-xs font-semibold text-white hover:bg-[#1A1A20]"
                      >
                        <ArrowLeftIcon className="h-4 w-4" />
                        <span>Back</span>
                      </button>

                      <h2 className="min-w-0 flex-1 truncate text-base font-bold text-white">
                        {selectedPlaylist.name}
                      </h2>

                      {!isOAuthConnected && (
                        <>
                          <button
                            type="button"
                            onClick={() => loadPlaylistTracks(selectedPlaylist, 0, false, true)}
                            disabled={playlistTracksLoading}
                            aria-label="Refresh playlist from Spotify"
                            className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-lg border border-[#2A2A34] bg-[#121216] text-[#B3B3BC] hover:bg-[#1A1A20] hover:text-white disabled:opacity-50"
                          >
                            <RefreshIcon className="h-4 w-4" />
                          </button>
                          <button
                            type="button"
                            onClick={() => handleDeletePlaylist(selectedPlaylist.id)}
                            aria-label="Remove imported playlist"
                            className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-lg border border-[#2A2A34] bg-[#121216] text-[#FFB4BC] hover:bg-[#2A171B]"
                          >
                            <TrashIcon className="h-4 w-4" />
                          </button>
                        </>
                      )}
                    </div>

                    <TrackList
                      tracks={playlistTracks}
                      loading={playlistTracksLoading}
                      loadingMore={playlistTracksLoadingMore}
                      hasMore={playlistTracksHasMore}
                      error={playlistTracksError}
                      emptyTitle="This playlist has no playable tracks"
                      emptyDescription="Make sure the Spotify playlist is public and contains tracks."
                      activeTrackId={currentTrack?.id || null}
                      isPlaying={isPlaying}
                      streamLoadingTrackId={streamLoadingTrackId}
                      downloads={downloads}
                      savedIds={!isOAuthConnected ? savedIds : undefined}
                      onToggleSave={!isOAuthConnected ? handleToggleSave : undefined}
                      onPlayTrack={handlePlayTrack}
                      onDownloadTrack={handleDownloadTrack}
                      onLoadMore={() =>
                        loadPlaylistTracks(selectedPlaylist, playlistTracks.length, true)
                      }
                      onRetry={() => loadPlaylistTracks(selectedPlaylist, 0, false)}
                    />
                  </>
                )}
              </section>
            )}

            {activeTab === "liked" && (
              <section aria-label={isOAuthConnected ? "Liked Songs" : "Saved Tracks"} className="space-y-3">
                <div className="flex items-center justify-between">
                  <h2 className="text-base font-bold text-white">
                    {isOAuthConnected ? "Liked Songs" : "Saved Tracks"}
                  </h2>
                  {likedTracks.length > 0 && (
                    <span className="text-xs text-[#B3B3BC]">{likedTracks.length} tracks</span>
                  )}
                </div>
                <TrackList
                  tracks={likedTracks}
                  loading={likedLoading}
                  loadingMore={likedLoadingMore}
                  hasMore={likedHasMore}
                  error={likedError}
                  emptyTitle={isOAuthConnected ? "No liked songs yet" : "No saved tracks yet"}
                  emptyDescription={
                    isOAuthConnected
                      ? "Save songs on Spotify and they will appear here."
                      : "Tap the heart button on any track from Search or Spotify Links to save it here."
                  }
                  activeTrackId={currentTrack?.id || null}
                  isPlaying={isPlaying}
                  streamLoadingTrackId={streamLoadingTrackId}
                  downloads={downloads}
                  savedIds={!isOAuthConnected ? savedIds : undefined}
                  onToggleSave={!isOAuthConnected ? handleToggleSave : undefined}
                  onPlayTrack={handlePlayTrack}
                  onDownloadTrack={handleDownloadTrack}
                  onLoadMore={() => loadLikedOrFavorites(likedTracks.length, true)}
                  onRetry={() => loadLikedOrFavorites(0, false)}
                />
              </section>
            )}
          </div>
        )}
      </main>

      <MiniPlayer
        track={currentTrack}
        audioSrc={audioSrc}
        isPlaying={isPlaying}
        streamLoading={streamLoadingTrackId !== null}
        streamError={streamError}
        hasPrev={hasPrev}
        hasNext={hasNext}
        downloadState={currentTrack ? downloads[currentTrack.id] : undefined}
        onPlayStateChange={setIsPlaying}
        onPrev={handlePrev}
        onNext={handleNext}
        onDownload={handleDownloadTrack}
      />
    </div>
  );
}

export default App;
