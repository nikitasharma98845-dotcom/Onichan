import { useEffect, useRef, useState } from 'react';
import { AudioLines, Loader2, RefreshCw, Volume2 } from 'lucide-react';
import { expectedPosition, type RoomRequest, type RoomState } from '@/lib/room';

type Props = {
  room: RoomState;
  canControl: boolean;
  online: boolean;
  unlocked: boolean;
  onUnlock?: () => void;
  volume: number;
  serverNow: () => number;
  send: (p: Record<string, unknown>) => boolean;
  request: RoomRequest;
};

const DRIFT_LIMIT = 1.6;

/** Direct-audio player. One HTML audio element per playback epoch and entry. */
export function AudioPlayer(props: Props) {
  const { room, online } = props;
  const latest = useRef(props);
  latest.current = props;
  const elRef = useRef<HTMLAudioElement | null>(null);
  const applyRef = useRef<() => void>(() => {});
  const startRef = useRef<() => void>(() => {});
  const [retryKey, setRetryKey] = useState(0);
  const [blocked, setBlocked] = useState(false);
  const [buffering, setBuffering] = useState(false);
  const [deviceError, setDeviceError] = useState<string | null>(null);
  const [resumed, setResumed] = useState(false);
  const [localPaused, setLocalPaused] = useState(false);

  const src = room.track?.audio_url ?? null;
  const entryId = room.track?.entry_id;

  useEffect(() => {
    const playbackId = latest.current.room.playback_id;
    let cancelled = false;
    let reportedEnded = false;
    let blockedLocal = false;
    let lastStarted = -1;
    let playInFlight = false;
    let gestureUnlocked = false;
    let locallyPaused = false;
    let failedLocal = false;
    let controlling = false;
    let loadTimeout: ReturnType<typeof setTimeout> | undefined;
    let bufferTimeout: ReturnType<typeof setTimeout> | undefined;
    const ms = typeof navigator !== 'undefined' && 'mediaSession' in navigator ? navigator.mediaSession : null;
    const mediaState = (state: MediaSessionPlaybackState) => {
      try { if (ms) ms.playbackState = state; } catch { /* partial support */ }
    };
    setBlocked(false);
    setBuffering(false);
    setDeviceError(null);
    setResumed(false);
    setLocalPaused(false);
    if (!src) {
      setDeviceError('This track has no direct audio source.');
      return;
    }

    const el = new Audio();
    el.preload = 'auto';
    el.autoplay = false;
    el.setAttribute('playsinline', '');
    el.src = src;
    elRef.current = el;

    const current = () => !cancelled && latest.current.room.playback_id === playbackId && latest.current.room.track?.entry_id === entryId;
    const levels = () => {
      const c = latest.current;
      el.volume = Math.min(1, Math.max(0, c.volume / 100));
      el.muted = (!c.unlocked && !gestureUnlocked) || c.volume === 0;
    };

    const apply = () => {
      if (!current()) return;
      const c = latest.current;
      levels();
      // Offline, idle or paused rooms never leak sound from this device.
      if (!c.online || c.room.status !== 'playing' || locallyPaused || failedLocal) {
        if (!el.paused) el.pause();
        mediaState('paused');
        if (c.online && c.room.status === 'paused' && el.readyState >= 1) {
          const t = expectedPosition(c.room, c.serverNow());
          if (Math.abs(el.currentTime - t) > DRIFT_LIMIT) el.currentTime = t;
        }
        return;
      }
      const target = expectedPosition(c.room, c.serverNow());
      const clockChanged = lastStarted !== c.room.started_at;
      if (el.readyState >= 1 && !el.ended && (clockChanged || Math.abs(el.currentTime - target) > DRIFT_LIMIT)) {
        try { el.currentTime = target; } catch { /* not seekable yet */ }
      }
      if (el.readyState >= 1) lastStarted = c.room.started_at;
      if ((!c.unlocked && !gestureUnlocked) || blockedLocal || !el.paused || el.ended || playInFlight) return;
      playInFlight = true;
      el.play().then(() => {
        playInFlight = false;
        if (!current()) { el.pause(); return; }
        const c = latest.current;
        if (!c.online || c.room.status !== 'playing' || locallyPaused || failedLocal) {
          el.pause();
          mediaState('paused');
          return;
        }
        setBlocked(false);
        setDeviceError(null);
        mediaState('playing');
      }).catch((err: unknown) => {
        playInFlight = false;
        if (!current()) return;
        const name = (err as { name?: string })?.name;
        if (name === 'AbortError') return;
        if (name === 'NotAllowedError') { blockedLocal = true; setBlocked(true); }
        else { failedLocal = true; setDeviceError('This device could not start the audio file.'); }
      });
    };
    applyRef.current = apply;
    startRef.current = () => {
      if (!current() || !latest.current.online) return;
      gestureUnlocked = true;
      locallyPaused = false;
      blockedLocal = false;
      setLocalPaused(false);
      setBlocked(false);
      apply();
    };

    const onMeta = () => { clearTimeout(loadTimeout); apply(); };
    const onWaiting = () => {
      if (!current()) return;
      setBuffering(true);
      clearTimeout(bufferTimeout);
      bufferTimeout = setTimeout(() => {
        if (current()) setDeviceError('Buffering is taking longer than usual. Check your connection or retry locally.');
      }, 20000);
    };
    const onPlaying = () => {
      if (current()) {
        clearTimeout(loadTimeout);
        clearTimeout(bufferTimeout);
        setBuffering(false);
        setBlocked(false);
        setDeviceError(null);
        blockedLocal = false;
        mediaState('playing');
      }
    };
    const onCanPlay = () => {
      if (current()) { clearTimeout(bufferTimeout); setBuffering(false); }
    };
    const onError = () => {
      if (!current()) return;
      failedLocal = true;
      clearTimeout(loadTimeout);
      clearTimeout(bufferTimeout);
      setBuffering(false);
      // Local failure only: never skips the room for everyone.
      setDeviceError('This audio link would not play on your device. The host may have removed it or blocks this player.');
    };
    const onEnded = () => {
      const c = latest.current;
      if (!current() || reportedEnded || !c.online || c.room.status !== 'playing') return;
      const dur = c.room.track?.duration_sec ?? 0;
      const near = dur > 0 && el.currentTime >= dur - 1 && expectedPosition(c.room, c.serverNow()) >= dur - 1;
      if (!near) return;
      reportedEnded = true;
      c.send({ type: 'ended', playback_id: playbackId, entry_id: entryId });
    };
    const onVisible = () => {
      if (document.visibilityState !== 'visible' || !current()) return;
      setResumed(true);
      apply();
    };
    el.addEventListener('loadedmetadata', onMeta);
    el.addEventListener('waiting', onWaiting);
    el.addEventListener('playing', onPlaying);
    el.addEventListener('canplay', onCanPlay);
    el.addEventListener('error', onError);
    el.addEventListener('ended', onEnded);
    document.addEventListener('visibilitychange', onVisible);
    window.addEventListener('pageshow', onVisible);
    window.addEventListener('focus', onVisible);
    const timer = setInterval(apply, 2500);

    if (ms) {
      try {
        if (typeof MediaMetadata !== 'undefined')
          ms.metadata = new MediaMetadata({ title: latest.current.room.track?.title ?? 'Music Room', artist: latest.current.room.chat_title, album: 'Onichan Music Room' });
        const control = async (action: 'pause' | 'resume') => {
          const c = latest.current;
          if (!current() || !c.canControl || !c.online || controlling) return;
          controlling = true;
          try {
            await c.request({ type: 'control', action, playback_id: playbackId });
          } catch {
            if (current()) setDeviceError('The room did not confirm that playback control. Reconnect and try again.');
          } finally {
            controlling = false;
          }
        };
        ms.setActionHandler('play', () => {
          if (latest.current.canControl) void control('resume');
          else { latest.current.onUnlock?.(); startRef.current(); }
        });
        ms.setActionHandler('pause', () => {
          if (!current()) return;
          if (latest.current.canControl) void control('pause');
          else {
            locallyPaused = true;
            setLocalPaused(true);
            el.pause();
            mediaState('paused');
          }
        });
      } catch { /* partial MediaSession support */ }
    }
    loadTimeout = setTimeout(() => {
      if (current() && el.readyState < 1) {
        failedLocal = true;
        setDeviceError('The audio host did not load within 15 seconds. Retry locally or choose another file.');
      }
    }, 15000);
    apply();

    return () => {
      cancelled = true;
      clearInterval(timer);
      clearTimeout(loadTimeout);
      clearTimeout(bufferTimeout);
      applyRef.current = () => {};
      startRef.current = () => {};
      el.removeEventListener('loadedmetadata', onMeta);
      el.removeEventListener('waiting', onWaiting);
      el.removeEventListener('playing', onPlaying);
      el.removeEventListener('canplay', onCanPlay);
      el.removeEventListener('error', onError);
      el.removeEventListener('ended', onEnded);
      document.removeEventListener('visibilitychange', onVisible);
      window.removeEventListener('pageshow', onVisible);
      window.removeEventListener('focus', onVisible);
      if (ms) {
        try { ms.setActionHandler('play', null); ms.setActionHandler('pause', null); ms.metadata = null; ms.playbackState = 'none'; } catch { /* ignore */ }
      }
      try { el.pause(); el.removeAttribute('src'); el.load(); } catch { /* disposed */ }
      if (elRef.current === el) elRef.current = null;
    };
  }, [room.playback_id, entryId, src, retryKey]);

  useEffect(() => { applyRef.current(); }, [room, online, props.unlocked, props.volume]);

  const startLocally = () => {
    props.onUnlock?.();
    // Keep the actual play() call inside this gesture, not a later effect.
    startRef.current();
  };

  return (
    <div className="space-y-2">
      <div className="relative flex aspect-video min-h-[200px] w-full flex-col items-center justify-center gap-3 overflow-hidden rounded-[1.25rem] border-2 border-foreground bg-foreground px-6 text-center text-background ink-shadow candy-stripe" data-testid="player-audio">
        <span className={`flex h-20 w-20 items-center justify-center rounded-full border-2 border-background bg-primary text-primary-foreground ${room.status === 'playing' && online ? 'spin-slow' : ''}`}>
          <AudioLines className="h-9 w-9" />
        </span>
        <p className="line-clamp-2 max-w-md font-display text-xl" data-testid="text-audio-title">{room.track?.title}</p>
        <p className="font-mono text-[11px] uppercase tracking-[0.2em] opacity-60" data-testid="text-audio-mode">Direct audio · {online ? room.status : 'offline'}</p>
      </div>
      {(deviceError || blocked || buffering || resumed || localPaused) && (
        <div className="flex flex-wrap items-center gap-2 rounded-xl border-2 border-foreground bg-card p-3 text-xs" aria-live="polite" data-testid="status-audio-player">
          <p className="min-w-0 flex-1" data-testid="text-audio-device-status">
            {deviceError ? `${deviceError} A local retry will not restart the room for others.`
              : blocked ? 'Your browser blocked autoplay. Start audio on this device.'
              : localPaused ? 'Audio is paused on this device. The room keeps playing for others.'
              : buffering ? 'Loading audio from its host...'
              : 'Back in sync. Telegram or your phone may pause audio while the app is in the background.'}
          </p>
          {buffering && !deviceError && <Loader2 className="h-4 w-4 animate-spin" aria-label="Buffering" />}
          {(blocked || localPaused) && <button onClick={startLocally} disabled={!online} className="btn-candy candy-lime inline-flex items-center gap-1 rounded-lg px-3 py-2 font-semibold" data-testid="button-start-local-audio"><Volume2 className="h-4 w-4" /> {localPaused ? 'Resume audio' : 'Start audio'}</button>}
          {deviceError && <button onClick={() => setRetryKey((n) => n + 1)} className="btn-candy candy-sky inline-flex items-center gap-1 rounded-lg px-3 py-2 font-semibold" data-testid="button-retry-audio-player"><RefreshCw className="h-4 w-4" /> Retry player</button>}
          {resumed && !deviceError && !blocked && <button onClick={() => setResumed(false)} className="font-semibold underline" data-testid="button-dismiss-audio-status">OK</button>}
        </div>
      )}
    </div>
  );
}
