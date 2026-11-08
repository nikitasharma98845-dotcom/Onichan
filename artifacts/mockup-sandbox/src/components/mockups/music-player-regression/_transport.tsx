// Generated real-source copy. Run music-room/scripts/sync-player-fixture.mjs to refresh.
import { useEffect, useRef, useState } from 'react';
import { Headphones, Lock, Pause, Play, Repeat, Repeat1, Shuffle, SkipBack, SkipForward, Volume1, Volume2, VolumeX } from 'lucide-react';
import { expectedPosition, fmtTime, type RoomState, type RoomRequest } from './_room';
import { haptic } from './_telegram';

export type { RoomAck, RoomRequest } from './_room';

export function ackError(e: unknown, fallback = 'The room did not confirm that. Try again.'): string {
  if (e && typeof e === 'object' && 'message' in e && typeof (e as { message: unknown }).message === 'string' && (e as { message: string }).message) return (e as { message: string }).message;
  return fallback;
}

/** True when a keyboard event should be left alone (typing, sliders, buttons). */
export function isInteractiveTarget(t: EventTarget | null): boolean {
  if (!(t instanceof HTMLElement)) return false;
  if (t.isContentEditable || t.closest('[contenteditable="true"]')) return true;
  const tag = t.tagName;
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || tag === 'BUTTON' || tag === 'A' || t.getAttribute('role') === 'slider' || t.getAttribute('role') === 'dialog' || !!t.closest('[role="dialog"],[role="alertdialog"]');
}

type Props = {
  room: RoomState;
  canControl: boolean;
  online: boolean;
  unlocked: boolean;
  onUnlock: () => void;
  volume: number;
  onVolume: (v: number) => void;
  serverNow: () => number;
  request: RoomRequest;
};

const REPEAT_NEXT = { off: 'all', all: 'one', one: 'off' } as const;
const REPEAT_LABEL = { off: 'Repeat off', all: 'Repeat queue', one: 'Repeat this song' } as const;

export function Transport({ room, canControl, online, unlocked, onUnlock, volume, onVolume, serverNow, request }: Props) {
  const [pos, setPos] = useState(() => expectedPosition(room, serverNow()));
  const [scrub, setScrub] = useState<number | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const busyRef = useRef(false);
  const [err, setErr] = useState<string | null>(null);
  const scrubRef = useRef<number | null>(null);
  const scrubPlayback = useRef(room.playback_id);
  scrubRef.current = scrub;
  const [restoredVolume] = useState(() => {
    try {
      const v = Number(localStorage.getItem('music-room-last-volume'));
      return Number.isFinite(v) && v > 0 && v <= 100 ? v : 80;
    } catch { return 80; }
  });
  const lastVol = useRef(volume > 0 ? volume : restoredVolume);
  useEffect(() => { if (volume > 0) lastVol.current = volume; }, [volume]);
  useEffect(() => {
    scrubRef.current = null;
    setScrub(null);
  }, [room.playback_id]);

  useEffect(() => {
    const tick = () => setPos(expectedPosition(room, serverNow()));
    tick();
    const t = setInterval(tick, 500);
    return () => clearInterval(t);
  }, [room, serverNow]);

  const live = online && canControl;
  const hasTrack = !!room.track;
  const dur = room.track?.duration_sec ?? 0;
  const shown = scrub ?? pos;
  const pct = dur > 0 ? Math.min(100, (shown / dur) * 100) : 0;
  const playing = room.status === 'playing';
  const repeat = room.repeat ?? 'off';
  const canPrev = live && (hasTrack || !!room.has_previous);
  const VolIcon = volume === 0 ? VolumeX : volume < 50 ? Volume1 : Volume2;
  const RepeatIcon = repeat === 'one' ? Repeat1 : Repeat;

  const control = async (action: string, extra?: Record<string, unknown>) => {
    if (!online || !canControl || busyRef.current) return;
    busyRef.current = true;
    setBusy(action);
    setErr(null);
    try {
      await request({ type: 'control', action, playback_id: room.playback_id, ...extra });
      haptic('medium');
    } catch (e) {
      haptic('error');
      setErr(ackError(e));
    } finally {
      busyRef.current = false;
      setBusy((b) => (b === action ? null : b));
    }
  };

  const commitSeek = () => {
    const v = scrubRef.current;
    scrubRef.current = null;
    setScrub(null);
    if (v != null && hasTrack && scrubPlayback.current === room.playback_id) void control('seek', { sec: v });
  };

  const actions = useRef({ control, onVolume, volume, playing, pos, dur, hasTrack, live, canPrev, repeat, shuffle: !!room.shuffle });
  actions.current = { control, onVolume, volume, playing, pos, dur, hasTrack, live, canPrev, repeat, shuffle: !!room.shuffle };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.repeat || e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey || isInteractiveTarget(e.target)) return;
      const a = actions.current;
      const k = e.key.toLowerCase();
      if (k === 'm') {
        e.preventDefault();
        a.onVolume(a.volume === 0 ? lastVol.current : 0);
        return;
      }
      if (!a.live) return;
      if ((k === ' ' || k === 'k') && a.hasTrack) { e.preventDefault(); void a.control(a.playing ? 'pause' : 'resume'); }
      else if ((k === 'n' || (e.shiftKey && k === 'arrowright')) && a.hasTrack) { e.preventDefault(); void a.control('skip'); }
      else if ((k === 'p' || (e.shiftKey && k === 'arrowleft')) && a.canPrev) { e.preventDefault(); void a.control('previous'); }
      else if (k === 'arrowright' && a.hasTrack && a.dur > 0) { e.preventDefault(); void a.control('seek', { sec: Math.min(a.dur - 1, Math.floor(a.pos + 10)) }); }
      else if (k === 'arrowleft' && a.hasTrack && a.dur > 0) { e.preventDefault(); void a.control('seek', { sec: Math.max(0, Math.floor(a.pos - 10)) }); }
      else if (k === 's') { e.preventDefault(); void a.control('shuffle', { enabled: !a.shuffle }); }
      else if (k === 'r') { e.preventDefault(); void a.control('repeat', { mode: REPEAT_NEXT[a.repeat] }); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  return (
    <div className="space-y-4">
      {!unlocked && (
        <button
          onClick={() => { haptic('success'); onUnlock(); }}
          className="btn-candy candy-lime candy-stripe group relative flex w-full items-center gap-3 rounded-2xl px-4 py-3 text-left text-accent-foreground"
          data-testid="button-enable-audio"
        >
          <span className="relative flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-foreground text-accent"><span aria-hidden className="pulse-ring absolute inset-0 rounded-full border-2 border-foreground" />
            <Headphones className="h-5 w-5" />
          </span>
          <span className="flex-1">
            <span className="block font-display text-lg font-semibold leading-tight">Tap to hear the room</span>
            <span className="block text-xs opacity-75">Your phone keeps sound off until you say so. This only affects you.</span>
          </span>
        </button>
      )}

      <div>
        <input
          type="range"
          className="range w-full disabled:cursor-not-allowed"
          min={0}
          max={Math.max(1, Math.floor(dur))}
          step={1}
          value={Math.floor(shown)}
          disabled={!live || !hasTrack || dur <= 0 || !!busy}
          style={{ ['--fill' as string]: `${pct}%` }}
          onChange={(e) => {
            const value = Number(e.currentTarget.value);
            scrubPlayback.current = room.playback_id;
            scrubRef.current = value;
            setScrub(value);
          }}
          onPointerUp={commitSeek}
          onPointerCancel={() => { scrubRef.current = null; setScrub(null); }}
          onTouchEnd={commitSeek}
          onBlur={commitSeek}
          onKeyUp={commitSeek}
          aria-label="Seek"
          aria-valuetext={`${fmtTime(shown)} of ${dur > 0 ? fmtTime(dur) : 'live'}`}
          data-testid="input-seek"
        />
        <div className="mt-1 flex justify-between font-mono text-[11px] text-muted-foreground">
          <span data-testid="text-position">{fmtTime(shown)}</span>
          <span data-testid="text-duration">{dur > 0 ? fmtTime(dur) : 'live'}</span>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        {canControl ? (
          <div className="flex items-center gap-2" role="group" aria-label="Room playback">
            <button
              onClick={() => control('shuffle', { enabled: !room.shuffle })}
              disabled={!live || !!busy}
              aria-pressed={!!room.shuffle}
              className={`btn-candy flex h-10 w-10 items-center justify-center rounded-full ${room.shuffle ? 'candy-lime' : 'candy-paper'}`}
              aria-label={room.shuffle ? 'Shuffle on for everyone, turn off' : 'Shuffle off, turn on for everyone'}
              title="Shuffle (S)"
              data-testid="button-shuffle"
            >
              <Shuffle className="h-4 w-4" />
            </button>
            <button
              onClick={() => control('previous')}
              disabled={!canPrev || !!busy}
              className="btn-candy candy-sky flex h-12 w-12 items-center justify-center rounded-full"
              aria-label={pos > 3 && hasTrack ? 'Restart song for everyone' : 'Previous song for everyone'}
              title="Previous or restart (P)"
              data-testid="button-previous"
            >
              <SkipBack className="h-5 w-5" />
            </button>
            <button
              onClick={() => control(playing ? 'pause' : 'resume')}
              disabled={!live || !hasTrack || !!busy}
              className="btn-candy candy-magenta flex h-16 w-16 items-center justify-center rounded-full"
              aria-label={playing ? 'Pause for everyone' : 'Resume for everyone'}
              title="Play or pause (Space)"
              data-testid="button-toggle-play"
            >
              {playing ? <Pause key="pa" className="pop-in h-7 w-7" fill="currentColor" /> : <Play key="pl" className="pop-in ml-0.5 h-7 w-7" fill="currentColor" />}
            </button>
            <button
              onClick={() => control('skip')}
              disabled={!live || !hasTrack || !!busy}
              className="btn-candy candy-tangerine flex h-12 w-12 items-center justify-center rounded-full"
              aria-label="Next song for everyone"
              title="Next (N)"
              data-testid="button-skip"
            >
              <SkipForward className="h-5 w-5" />
            </button>
            <button
              onClick={() => control('repeat', { mode: REPEAT_NEXT[repeat] })}
              disabled={!live || !!busy}
              aria-pressed={repeat !== 'off'}
              className={`btn-candy relative flex h-10 w-10 items-center justify-center rounded-full ${repeat === 'off' ? 'candy-paper' : 'candy-teal'}`}
              aria-label={`${REPEAT_LABEL[repeat]}. Switch to ${REPEAT_LABEL[REPEAT_NEXT[repeat]].toLowerCase()}`}
              title="Repeat (R)"
              data-testid="button-repeat"
            >
              <RepeatIcon key={repeat} className="pop-in h-4 w-4" />
            </button>
          </div>
        ) : (
          <div className="flex items-center gap-2 rounded-full border border-dashed border-foreground/30 px-3 py-2 text-xs text-muted-foreground" data-testid="text-no-control">
            <Lock className="h-3.5 w-3.5" />
            Host and admins run the deck
            {(room.shuffle || repeat !== 'off') && (
              <span className="font-mono text-[10px] uppercase tracking-wider text-secondary">
                {[room.shuffle ? 'shuffle' : '', repeat !== 'off' ? REPEAT_LABEL[repeat].toLowerCase() : ''].filter(Boolean).join(' · ')}
              </span>
            )}
          </div>
        )}

        <div className="ml-auto flex min-w-[150px] flex-1 items-center gap-2 sm:max-w-[220px]">
          <button
            onClick={() => onVolume(volume === 0 ? lastVol.current : 0)}
            className="btn-candy candy-sky flex h-9 w-9 shrink-0 items-center justify-center rounded-full"
            aria-label={volume === 0 ? 'Unmute locally' : 'Mute locally'}
            title="Mute just for me (M)"
            data-testid="button-mute"
          >
            <VolIcon className="h-5 w-5" />
          </button>
          <input
            type="range"
            className="range w-full"
            min={0}
            max={100}
            value={volume}
            style={{ ['--fill' as string]: `${volume}%` }}
            onChange={(e) => onVolume(Number(e.target.value))}
            aria-label="My volume"
            data-testid="input-volume"
          />
        </div>
      </div>

      {err && (
        <p role="alert" className="rounded-xl border-2 border-dashed border-destructive/60 px-3 py-2 text-xs text-destructive" data-testid="text-control-error">{err}</p>
      )}
      <p className="hidden font-mono text-[10px] text-muted-foreground sm:block" data-testid="text-shortcuts">
        {canControl ? 'Space play/pause · N next · P previous · arrows seek 10s · S shuffle · R repeat · ' : ''}M mute for me
      </p>
    </div>
  );
}
