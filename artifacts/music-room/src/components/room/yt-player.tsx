import { useEffect, useRef, useState } from 'react';
import { Disc3 } from 'lucide-react';
import { loadYouTubeApi, type YTPlayer } from '@/lib/youtube';
import { expectedPosition, type RoomState } from '@/lib/room';

type Props = {
  room: RoomState;
  canControl: boolean;
  online: boolean;
  unlocked: boolean;
  volume: number;
  serverNow: () => number;
  send: (p: Record<string, unknown>) => boolean;
};

const DRIFT_LIMIT = 1.6;

export function YtPlayer({ room, canControl, online, unlocked, volume, serverNow, send }: Props) {
  const hostRef = useRef<HTMLDivElement>(null);
  const playerRef = useRef<YTPlayer | null>(null);
  const readyRef = useRef(false);
  const loadedId = useRef<string | null>(null);
  const appliedVersion = useRef<number | null>(null);
  const reportedEnded = useRef<number | null>(null);
  const reportedError = useRef<number | null>(null);
  const roomRef = useRef(room);
  roomRef.current = room;
  const onlineRef = useRef(online);
  onlineRef.current = online;
  const ctlRef = useRef(canControl);
  ctlRef.current = canControl;
  const unlockedRef = useRef(unlocked);
  unlockedRef.current = unlocked;
  const volRef = useRef(volume);
  volRef.current = volume;
  const sendRef = useRef(send);
  sendRef.current = send;
  const nowRef = useRef(serverNow);
  nowRef.current = serverNow;
  const [loadError, setLoadError] = useState<string | null>(null);
  const [deviceError, setDeviceError] = useState<{ version: number; text: string } | null>(null);

  const apply = () => {
    const p = playerRef.current;
    const r = roomRef.current;
    if (!p || !readyRef.current) return;
    try {
      if (!onlineRef.current) {
        const st = p.getPlayerState();
        if (st === 1 || st === 3) p.pauseVideo();
        return;
      }
      if (!r.track) {
        if (loadedId.current) p.stopVideo();
        loadedId.current = null;
        return;
      }
      const target = expectedPosition(r, nowRef.current());
      if (loadedId.current !== r.track.id) {
        loadedId.current = r.track.id;
        appliedVersion.current = r.version;
        if (r.status === 'playing') p.loadVideoById({ videoId: r.track.id, startSeconds: target });
        else p.cueVideoById({ videoId: r.track.id, startSeconds: target });
        return;
      }
      const state = p.getPlayerState();
      if (r.status === 'playing') {
        if (state !== 1 && state !== 3 && state !== 0) p.playVideo();
      } else if (state === 1 || state === 3) {
        p.pauseVideo();
      }
      const cur = p.getCurrentTime();
      const versionChanged = appliedVersion.current !== r.version;
      if (versionChanged || Math.abs(cur - target) > DRIFT_LIMIT) {
        if (state !== 0 || versionChanged) p.seekTo(target, true);
      }
      appliedVersion.current = r.version;
    } catch {
      /* player not ready */
    }
  };
  const applyRef = useRef(apply);
  applyRef.current = apply;

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setInterval> | undefined;
    loadYouTubeApi()
      .then((YT) => {
        if (cancelled || !hostRef.current) return;
        const el = document.createElement('div');
        hostRef.current.appendChild(el);
        playerRef.current = new YT.Player(el, {
          width: '100%',
          height: '100%',
          playerVars: { playsinline: 1, controls: 0, disablekb: 1, rel: 0, modestbranding: 1, fs: 0, iv_load_policy: 3, origin: window.location.origin },
          events: {
            onReady: () => {
              readyRef.current = true;
              const p = playerRef.current;
              if (p) {
                if (unlockedRef.current) {
                  p.unMute();
                  p.setVolume(volRef.current);
                } else p.mute();
              }
              applyRef.current();
            },
            onStateChange: (e) => {
              const r = roomRef.current;
              if (e.data === 0 && r.track && reportedEnded.current !== r.version) {
                reportedEnded.current = r.version;
                sendRef.current({ type: 'ended', version: r.version });
              }
            },
            onError: (e) => {
              const r = roomRef.current;
              if (!r.track) return;
              const code = e.data;
              if (code === 100 || code === 101 || code === 150) {
                if (ctlRef.current && reportedError.current !== r.version) {
                  reportedError.current = r.version;
                  sendRef.current({ type: 'embed_error', version: r.version, code });
                }
              } else {
                const text =
                  code === 2
                    ? 'This video id was rejected by the player on this device.'
                    : code === 5
                      ? 'This device cannot play this video in the embedded player.'
                      : 'The YouTube player could not start here. Reopening the room may help.';
                setDeviceError({ version: r.version, text });
              }
            },
          },
        });
        timer = setInterval(() => applyRef.current(), 2500);
      })
      .catch((e: Error) => !cancelled && setLoadError(e.message));
    return () => {
      cancelled = true;
      clearInterval(timer);
      readyRef.current = false;
      try {
        playerRef.current?.destroy();
      } catch {
        /* already gone */
      }
      playerRef.current = null;
      loadedId.current = null;
    };
  }, []);

  useEffect(() => {
    applyRef.current();
  }, [room, online]);

  useEffect(() => {
    const p = playerRef.current;
    if (!p || !readyRef.current) return;
    try {
      if (unlocked) {
        p.unMute();
        p.setVolume(volume);
        if (roomRef.current.status === 'playing') p.playVideo();
        applyRef.current();
      } else p.mute();
    } catch {
      /* ignore */
    }
  }, [unlocked, volume]);

  return (
    <div className="relative aspect-video min-h-[200px] w-full overflow-hidden rounded-[1.25rem] border-2 border-foreground bg-foreground ink-shadow" data-testid="player-youtube">
      <div ref={hostRef} className="absolute inset-0 [&>iframe]:h-full [&>iframe]:w-full" />
      {!room.track && (
        <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 bg-foreground text-background">
          <Disc3 className="h-14 w-14 opacity-60" strokeWidth={1.2} />
          <p className="font-display text-xl">The needle is up.</p>
          <p className="font-mono text-xs opacity-60">Queue something below to drop it.</p>
        </div>
      )}
      {deviceError && deviceError.version === room.version && room.track && !loadError && (
        <div className="absolute inset-x-0 bottom-0 bg-destructive px-4 py-2 text-center text-xs text-destructive-foreground" data-testid="text-device-error">
          {deviceError.text} The room keeps playing for everyone else.
        </div>
      )}
      {loadError && (
        <div className="absolute inset-0 flex items-center justify-center bg-foreground p-6 text-center text-background">
          <p className="font-mono text-sm">{loadError}. Check your connection and reopen the room.</p>
        </div>
      )}
    </div>
  );
}
