// Generated real-source copy. Run music-room/scripts/sync-player-fixture.mjs to refresh.
import { useEffect, useRef, useState } from 'react';
import { Disc3, Loader2, RefreshCw, Volume2 } from 'lucide-react';
import { loadYouTubeApi, type YTPlayer } from './_youtube';
import { expectedPosition, type RoomState } from './_room';

type Props = {
  room: RoomState;
  canControl: boolean;
  online: boolean;
  unlocked: boolean;
  onUnlock?: () => void;
  volume: number;
  serverNow: () => number;
  send: (p: Record<string, unknown>) => boolean;
};

const DRIFT_LIMIT = 1.6;

export function YtPlayer(props: Props) {
  const { room, online, unlocked, volume } = props;
  const hostRef = useRef<HTMLDivElement>(null);
  const playerRef = useRef<YTPlayer | null>(null);
  const readyRef = useRef(false);
  const blockedRef = useRef(false);
  const latest = useRef(props);
  latest.current = props;
  const applyRef = useRef<() => void>(() => {});
  const [retryKey, setRetryKey] = useState(0);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [deviceError, setDeviceError] = useState<string | null>(null);
  const [blocked, setBlocked] = useState(false);
  const [buffering, setBuffering] = useState(false);
  const [slowBuffer, setSlowBuffer] = useState(false);

  // A new playback instance gets its own event closures AND player. In
  // particular, a delayed ended event from the previous occurrence of the same
  // video can never be stamped with the current room's identity.
  useEffect(() => {
    const playbackId = room.playback_id;
    const entryId = room.track?.entry_id;
    const videoId = room.track?.id;
    let cancelled = false;
    let timer: ReturnType<typeof setInterval> | undefined;
    let readyTimeout: ReturnType<typeof setTimeout> | undefined;
    let reportedEnded = false;
    let reportedError = false;
    let loaded = false;
    let lastStarted = 0;
    readyRef.current = false;
    blockedRef.current = false;
    setBlocked(false);
    setBuffering(false);
    setSlowBuffer(false);
    setLoadError(null);
    setDeviceError(null);

    const currentInstance = () => !cancelled &&
      latest.current.room.playback_id === playbackId &&
      latest.current.room.track?.entry_id === entryId;
    const audio = (p: YTPlayer) => {
      if (latest.current.unlocked) {
        p.setVolume(latest.current.volume);
        if (latest.current.volume > 0) p.unMute();
        else p.mute();
      } else p.mute();
    };
    const apply = () => {
      const p = playerRef.current;
      const ctx = latest.current;
      if (!p || !readyRef.current || !currentInstance() || !videoId) return;
      try {
        if (!ctx.online) {
          p.pauseVideo();
          return;
        }
        const target = expectedPosition(ctx.room, ctx.serverNow());
        if (!loaded) {
          loaded = true;
          lastStarted = ctx.room.started_at;
          audio(p);
          if (ctx.room.status === 'playing') p.loadVideoById({ videoId, startSeconds: target });
          else p.cueVideoById({ videoId, startSeconds: target });
          return;
        }
        const state = p.getPlayerState();
        if (ctx.room.status === 'playing') {
          if (!blockedRef.current && state !== 1 && state !== 3 && state !== 0) p.playVideo();
        } else if (state === 1 || state === 3) p.pauseVideo();
        const clockChanged = lastStarted !== ctx.room.started_at;
        // A queue edit doesn't seek every listener. Paused/resumed clocks and
        // genuine drift still do. Ended state waits for server advancement.
        if ((clockChanged || Math.abs(p.getCurrentTime() - target) > DRIFT_LIMIT) &&
            (state !== 0 || clockChanged)) p.seekTo(target, true);
        lastStarted = ctx.room.started_at;
      } catch {
        if (currentInstance()) setDeviceError('This device lost its connection to the player. Retry locally.');
      }
    };
    applyRef.current = apply;

    if (videoId) {
      loadYouTubeApi().then((YT) => {
        if (!currentInstance() || !hostRef.current) return;
        const element = document.createElement('div');
        hostRef.current.replaceChildren(element);
        const p = new YT.Player(element, {
          width: '100%', height: '100%',
          playerVars: { playsinline: 1, controls: 0, disablekb: 1, rel: 0, fs: 0,
            origin: window.location.origin },
          events: {
            onReady: () => {
              if (!currentInstance()) return;
              clearTimeout(readyTimeout);
              readyRef.current = true;
              if (playerRef.current) audio(playerRef.current);
              apply();
            },
            onAutoplayBlocked: () => {
              if (!currentInstance()) return;
              blockedRef.current = true;
              setBlocked(true);
              setBuffering(false);
            },
            onStateChange: ({ data }) => {
              if (!currentInstance()) return;
              setBuffering(data === 3);
              if (data === 1) {
                blockedRef.current = false;
                setBlocked(false);
                setDeviceError(null);
              }
              const ctx = latest.current;
              const player = playerRef.current;
              if (data === 0 && !reportedEnded && ctx.online &&
                  ctx.room.status === 'playing' && player &&
                  player.getVideoData().video_id === videoId &&
                  player.getCurrentTime() >= (ctx.room.track?.duration_sec ?? Infinity) - 1) {
                reportedEnded = true;
                ctx.send({ type: 'ended', playback_id: playbackId, entry_id: entryId });
              }
            },
            onError: ({ data: code }) => {
              if (!currentInstance()) return;
              setBuffering(false);
              const text = code === 100 ? 'This YouTube video is unavailable.' :
                code === 101 || code === 150 ? 'This recording cannot be embedded by YouTube.' :
                code === 153 ? 'YouTube could not verify this player’s origin. Check the published player address.' :
                code === 5 ? 'This device cannot play this recording in the embedded player.' :
                'YouTube could not start this recording on your device.';
              setDeviceError(text);
              const ctx = latest.current;
              if ([100, 101, 150].includes(code) && ctx.canControl && ctx.online && !reportedError) {
                reportedError = true;
                ctx.send({ type: 'embed_error', playback_id: playbackId, entry_id: entryId, code });
              }
            },
          },
        });
        playerRef.current = p;
        readyTimeout = setTimeout(() => {
          if (currentInstance() && !readyRef.current)
            setLoadError('The embedded player did not become ready. Check your connection and retry.');
        }, 15000);
        timer = setInterval(apply, 2500);
      }).catch(() => {
        if (currentInstance()) setLoadError('YouTube could not load. Check your connection and retry here.');
      });
    }
    return () => {
      cancelled = true;
      clearInterval(timer);
      clearTimeout(readyTimeout);
      readyRef.current = false;
      applyRef.current = () => {};
      try { playerRef.current?.destroy(); } catch { /* already disposed */ }
      playerRef.current = null;
      hostRef.current?.replaceChildren();
    };
  }, [room.playback_id, room.track?.entry_id, room.track?.id, retryKey]);

  useEffect(() => { applyRef.current(); }, [room, online]);
  useEffect(() => {
    const p = playerRef.current;
    if (!p || !readyRef.current) return;
    try {
      if (unlocked) {
        p.setVolume(volume);
        if (volume > 0) p.unMute();
        else p.mute();
        if (latest.current.online && latest.current.room.status === 'playing' && !blockedRef.current)
          p.playVideo();
      } else p.mute();
    } catch { setDeviceError('Local audio could not be updated. Retry the player.'); }
  }, [unlocked, volume]);
  useEffect(() => {
    setSlowBuffer(false);
    if (!buffering) return;
    const t = setTimeout(() => setSlowBuffer(true), 20000);
    return () => clearTimeout(t);
  }, [buffering]);

  const startLocally = () => {
    props.onUnlock?.();
    const p = playerRef.current;
    if (!p || !online) return;
    try {
      blockedRef.current = false;
      setBlocked(false);
      p.setVolume(volume);
      if (volume > 0) p.unMute();
      if (room.status === 'playing') p.playVideo();
      applyRef.current();
    } catch { setDeviceError('Audio is still blocked on this device. Try the player controls or retry.'); }
  };
  const retry = () => setRetryKey((n) => n + 1);
  return (
    <div className="space-y-2">
      <div className="relative aspect-video min-h-[200px] w-full overflow-hidden rounded-[1.25rem] border-2 border-foreground bg-foreground ink-shadow" data-testid="player-youtube">
        <div ref={hostRef} className="absolute inset-0 [&>iframe]:h-full [&>iframe]:w-full" />
        {!room.track && (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 bg-foreground text-background">
            <Disc3 className="h-14 w-14 opacity-60" strokeWidth={1.2} />
            <p className="font-display text-xl">Nothing playing yet</p>
            <p className="font-mono text-xs opacity-60">Request a song to start the room.</p>
          </div>
        )}
      </div>
      {(loadError || deviceError || blocked || buffering) && room.track && (
        <div className="flex flex-wrap items-center gap-2 rounded-xl border-2 border-foreground bg-card p-3 text-xs" aria-live="polite" data-testid="status-player">
          <p className="min-w-0 flex-1" data-testid="text-device-error">
            {loadError || deviceError || (blocked ? 'Your browser blocked autoplay. Start audio on this device.' :
              slowBuffer ? 'Buffering is taking longer than usual. You can retry on this device.' : 'Buffering YouTube…')}
            {(loadError || deviceError) && ' A local retry will not restart the room for others.'}
          </p>
          {buffering && !slowBuffer && <Loader2 className="h-4 w-4 animate-spin" aria-label="Buffering" />}
          {blocked && <button onClick={startLocally} disabled={!online} className="btn-candy candy-lime inline-flex items-center gap-1 rounded-lg px-3 py-2 font-semibold" data-testid="button-start-local-audio"><Volume2 className="h-4 w-4" /> Start audio</button>}
          {(loadError || deviceError || slowBuffer) && <button onClick={retry} className="btn-candy candy-sky inline-flex items-center gap-1 rounded-lg px-3 py-2 font-semibold" data-testid="button-retry-player"><RefreshCw className="h-4 w-4" /> Retry player</button>}
        </div>
      )}
    </div>
  );
}
