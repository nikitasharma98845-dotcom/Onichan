// Generated real-source copy. Run music-room/scripts/sync-player-fixture.mjs to refresh.
export type YTPlayer = {
  playVideo: () => void;
  pauseVideo: () => void;
  stopVideo: () => void;
  seekTo: (s: number, allowSeekAhead: boolean) => void;
  loadVideoById: (o: { videoId: string; startSeconds?: number }) => void;
  cueVideoById: (o: { videoId: string; startSeconds?: number }) => void;
  getCurrentTime: () => number;
  getPlayerState: () => number;
  getVideoData: () => { video_id?: string };
  mute: () => void;
  unMute: () => void;
  setVolume: (v: number) => void;
  destroy: () => void;
};

type YTNamespace = {
  Player: new (
    el: HTMLElement,
    opts: {
      width?: string;
      height?: string;
      videoId?: string;
      playerVars?: Record<string, number | string>;
      events?: {
        onReady?: () => void;
        onStateChange?: (e: { data: number }) => void;
        onError?: (e: { data: number }) => void;
        onAutoplayBlocked?: () => void;
      };
    },
  ) => YTPlayer;
};

declare global {
  interface Window {
    YT?: YTNamespace;
    onYouTubeIframeAPIReady?: () => void;
  }
}

let loading: Promise<YTNamespace> | null = null;

export function loadYouTubeApi(): Promise<YTNamespace> {
  if (window.YT?.Player) return Promise.resolve(window.YT);
  if (loading) return loading;
  loading = new Promise((resolve, reject) => {
    const s = document.createElement('script');
    const prev = window.onYouTubeIframeAPIReady;
    const cleanup = () => {
      clearTimeout(timeout);
      if (window.onYouTubeIframeAPIReady === onReady) window.onYouTubeIframeAPIReady = prev;
    };
    const fail = (message: string) => {
      cleanup();
      s.remove();
      loading = null;
      reject(new Error(message));
    };
    const timeout = setTimeout(() => {
      fail('YouTube player took too long to load');
    }, 15000);
    const onReady = () => {
      cleanup();
      try { prev?.(); } catch { /* another embed must not break this player */ }
      if (window.YT?.Player) resolve(window.YT);
      else fail('YouTube player could not initialize');
    };
    window.onYouTubeIframeAPIReady = onReady;
    s.src = 'https://www.youtube.com/iframe_api';
    s.async = true;
    s.onerror = () => {
      fail('YouTube player failed to load');
    };
    document.head.appendChild(s);
  });
  return loading;
}
