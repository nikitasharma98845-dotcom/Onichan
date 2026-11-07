import { useEffect, useRef, useState } from 'react';
import { Headphones, Pause, Play, SkipForward, Volume1, Volume2, VolumeX, Lock } from 'lucide-react';
import { expectedPosition, fmtTime, type RoomState } from '@/lib/room';
import { haptic } from '@/lib/telegram';

type Props = {
  room: RoomState;
  canControl: boolean;
  online: boolean;
  unlocked: boolean;
  onUnlock: () => void;
  volume: number;
  onVolume: (v: number) => void;
  serverNow: () => number;
  send: (p: Record<string, unknown>) => boolean;
};

export function Transport({ room, canControl, online, unlocked, onUnlock, volume, onVolume, serverNow, send }: Props) {
  const [pos, setPos] = useState(() => expectedPosition(room, serverNow()));
  const [scrub, setScrub] = useState<number | null>(null);
  const scrubRef = useRef<number | null>(null);
  scrubRef.current = scrub;
  const lastVol = useRef(volume > 0 ? volume : 70);
  useEffect(() => { if (volume > 0) lastVol.current = volume; }, [volume]);
  const commitSeek = () => {
    const v = scrubRef.current;
    scrubRef.current = null;
    setScrub(null);
    if (v != null) control('seek', { sec: v });
  };

  useEffect(() => {
    const tick = () => setPos(expectedPosition(room, serverNow()));
    tick();
    const t = setInterval(tick, 500);
    return () => clearInterval(t);
  }, [room, serverNow]);

  const dur = room.track?.duration_sec ?? 0;
  const shown = scrub ?? pos;
  const pct = dur > 0 ? Math.min(100, (shown / dur) * 100) : 0;
  const control = (action: string, extra?: Record<string, unknown>) => {
    if (!online || !canControl || !room.track) return;
    haptic(send({ type: 'control', action, ...extra }) ? 'medium' : 'error');
  };
  const playing = room.status === 'playing';
  const VolIcon = volume === 0 ? VolumeX : volume < 50 ? Volume1 : Volume2;

  return (
    <div className="space-y-4">
      {!unlocked && (
        <button
          onClick={() => {
            haptic('success');
            onUnlock();
          }}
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
          disabled={!online || !canControl || !room.track || dur <= 0}
          style={{ ['--fill' as string]: `${pct}%` }}
          onChange={(e) => {
            const value = Number(e.currentTarget.value);
            scrubRef.current = value;
            setScrub(value);
          }}
          onPointerUp={commitSeek}
          onPointerCancel={() => { scrubRef.current = null; setScrub(null); }}
          onTouchEnd={commitSeek}
          onBlur={commitSeek}
          onKeyUp={commitSeek}
          aria-label="Seek"
          data-testid="input-seek"
        />
        <div className="mt-1 flex justify-between font-mono text-[11px] text-muted-foreground">
          <span data-testid="text-position">{fmtTime(shown)}</span>
          <span data-testid="text-duration">{dur > 0 ? fmtTime(dur) : 'live'}</span>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        {canControl ? (
          <div className="flex items-center gap-2">
            <button
              onClick={() => control(playing ? 'pause' : 'resume')}
              disabled={!online || !room.track}
              className="btn-candy candy-magenta flex h-16 w-16 items-center justify-center rounded-full"
              aria-label={playing ? 'Pause for everyone' : 'Resume for everyone'}
              data-testid="button-toggle-play"
            >
              {playing ? <Pause key="pa" className="pop-in h-7 w-7" fill="currentColor" /> : <Play key="pl" className="pop-in ml-0.5 h-7 w-7" fill="currentColor" />}
            </button>
            <button
              onClick={() => control('skip')}
              disabled={!online || !room.track}
              className="btn-candy candy-tangerine flex h-12 w-12 items-center justify-center rounded-full"
              aria-label="Skip for everyone"
              data-testid="button-skip"
            >
              <SkipForward className="h-5 w-5" />
            </button>
          </div>
        ) : (
          <div className="flex items-center gap-2 rounded-full border border-dashed border-foreground/30 px-3 py-2 text-xs text-muted-foreground" data-testid="text-no-control">
            <Lock className="h-3.5 w-3.5" />
            Host and admins run the deck
          </div>
        )}

        <div className="ml-auto flex min-w-[150px] flex-1 items-center gap-2 sm:max-w-[220px]">
          <button
            onClick={() => onVolume(volume === 0 ? lastVol.current : 0)}
            className="btn-candy candy-sky flex h-9 w-9 shrink-0 items-center justify-center rounded-full"
            aria-label={volume === 0 ? 'Unmute locally' : 'Mute locally'}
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
    </div>
  );
}
