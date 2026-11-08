import { useCallback, useEffect, useState } from 'react';
import { RefreshCw, WifiOff } from 'lucide-react';
import { useRoomSocket } from '@/hooks/use-room-socket';
import { Eq, Shell, StateScreen, Wordmark } from '@/components/brand';
import { YtPlayer } from '@/components/room/yt-player';
import { Transport } from '@/components/room/transport';
import { RequestPanel } from '@/components/room/request-panel';
import { AudioPlayer } from '@/components/room/audio-player';
import { ListenersPanel, QueuePanel, SharePanel } from '@/components/room/side-panels';
import { SpotifyPanel } from '@/components/room/spotify-panel';
import { Skeleton } from '@/components/ui/skeleton';

const VOL_KEY = 'music-room-volume';
const LAST_VOL_KEY = 'music-room-last-volume';
const clampVol = (v: number) => (Number.isFinite(v) ? Math.min(100, Math.max(0, Math.round(v))) : 80);

function RetryButton({ onClick, label = 'Try again' }: { onClick: () => void; label?: string }) {
  return (
    <button onClick={onClick} className="btn-candy candy-magenta inline-flex items-center gap-2 rounded-full px-5 py-3 font-semibold text-primary-foreground" data-testid="button-retry">
      <RefreshCw className="h-4 w-4" /> {label}
    </button>
  );
}

function RoomSkeleton() {
  return (
    <Shell>
      <div className="mx-auto max-w-6xl px-4 py-5 sm:px-6" data-testid="status-connecting">
        <Wordmark />
        <div className="mt-6 grid gap-5 lg:grid-cols-[1.6fr_1fr]">
          <div className="space-y-4">
            <Skeleton className="h-6 w-1/3" />
            <Skeleton className="aspect-video w-full rounded-[1.25rem]" />
            <Skeleton className="h-8 w-3/4" />
            <Skeleton className="h-28 w-full rounded-[1.5rem]" />
          </div>
          <div className="space-y-4">
            <Skeleton className="h-48 w-full rounded-[1.5rem]" />
            <Skeleton className="h-40 w-full rounded-[1.5rem]" />
          </div>
        </div>
        <p className="mt-6 text-center font-mono text-xs text-muted-foreground">Finding your seat...</p>
      </div>
    </Shell>
  );
}

export function LiveRoom({ initData, wsPath }: { initData: string; wsPath: string }) {
  const { phase, room, viewer, listeners, fatal, lastError, attempt, rtt, send, request, retry, serverNow } = useRoomSocket(initData, wsPath);
  const [unlocked, setUnlocked] = useState(false);
  const [volume, setVolumeState] = useState(() => {
    try {
      const raw = window.localStorage.getItem(VOL_KEY);
      const v = Number(raw);
      return raw != null && Number.isFinite(v) ? clampVol(v) : 80;
    } catch {
      return 80;
    }
  });
  const setVolume = useCallback((v: number) => {
    const c = clampVol(v);
    setVolumeState(c);
    try {
      window.localStorage.setItem(VOL_KEY, String(c));
      if (c > 0) window.localStorage.setItem(LAST_VOL_KEY, String(c));
    } catch {
      /* storage unavailable in this webview */
    }
  }, []);

  useEffect(() => {
    if (room?.chat_title) document.title = `${room.chat_title} · Music Room`;
  }, [room?.chat_title]);

  if (phase === 'fatal' && fatal) {
    if (fatal.code === 4401)
      return (
        <StateScreen testId="state-unauthenticated" tone="warn" kicker="Who is this?" title="We could not check your ticket." body={fatal.message || 'Telegram sign-in data was missing or expired. Close this window and open the room again from the group chat.'} />
      );
    if (fatal.code === 4403)
      return (
        <StateScreen testId="state-forbidden" tone="warn" kicker="Members only" title="This room is for another group." body={fatal.message || 'You need to be a member of the chat that started this room. Ask someone there to send you in.'} />
      );
    return (
      <StateScreen testId="state-expired" kicker="Room ended" title="The record stopped spinning." body={fatal.message || 'This room has expired or was closed. Send /rsong in the group to start a fresh one.'}>
        <RetryButton onClick={retry} label="Check again" />
      </StateScreen>
    );
  }

  if (phase === 'closed')
    return (
      <StateScreen testId="state-closed" kicker="That's the set" title="The host closed the room." body="Thanks for listening. Anyone in the group can start a new session with /rsong." >
        <RetryButton onClick={retry} label="Rejoin if reopened" />
      </StateScreen>
    );

  if (!room) {
    if (lastError)
      return (
        <StateScreen testId="state-error" tone="error" kicker={lastError.code} title="Could not open the room." body={lastError.message}>
          <RetryButton onClick={retry} />
        </StateScreen>
      );
    if (phase === 'reconnecting' && attempt >= 3)
      return (
        <StateScreen testId="state-offline" tone="error" kicker="No signal" title="Cannot reach the room." body={`Still trying in the background (attempt ${attempt}). Check your connection.`}>
          <RetryButton onClick={retry} label="Retry now" />
        </StateScreen>
      );
    return <RoomSkeleton />;
  }

  const canControl = !!viewer?.can_control;
  const playing = room.status === 'playing';
  const online = phase === 'open';

  return (
    <Shell>
      {phase === 'reconnecting' && (
        <div className="sticky top-0 z-40 flex items-center justify-center gap-2 border-b-2 border-foreground bg-accent px-4 py-2 text-sm font-medium text-accent-foreground" data-testid="banner-reconnecting">
          <WifiOff className="h-4 w-4" /> Lost the room for a sec, reconnecting{attempt > 1 ? ` (try ${attempt})` : ''}...
        </div>
      )}
      <div className="mx-auto max-w-6xl px-4 pb-14 pt-5 sm:px-6">
        <header className="flex items-center justify-between gap-3">
          <Wordmark />
          <div className="flex items-center gap-2 font-mono text-[11px] text-muted-foreground" data-testid="text-sync-status">
            <span className={`h-2 w-2 rounded-full ${online ? 'bg-secondary' : 'bg-destructive'} ${online ? 'pop-in' : 'animate-pulse'}`} />
            {online ? (rtt != null ? `synced · ${rtt}ms` : 'synced') : 'offline'}
          </div>
        </header>

        <div className="mt-5 grid gap-5 lg:grid-cols-[1.6fr_1fr]">
          <main className="min-w-0 space-y-5">
            <div className="rise">
              <p className="flex items-center gap-2 font-mono text-xs uppercase tracking-[0.2em] text-primary">
                <Eq playing={playing} /> {playing ? 'Playing in' : room.status === 'paused' ? 'Paused in' : 'Quiet in'}
              </p>
              <h1 className="mt-1 truncate font-display text-3xl font-extrabold sm:text-4xl" data-testid="text-chat-title">{room.chat_title}</h1>
            </div>

            {room.track?.media_type === 'audio' ? (
              <AudioPlayer room={room} canControl={canControl} online={online} unlocked={unlocked} onUnlock={() => setUnlocked(true)} volume={volume} serverNow={serverNow} send={send} request={request} />
            ) : (
              <YtPlayer room={room} canControl={canControl} online={online} unlocked={unlocked} onUnlock={() => setUnlocked(true)} volume={volume} serverNow={serverNow} send={send} />
            )}

            <div className="rounded-[1.5rem] border-2 border-foreground bg-card p-4 ink-shadow sm:p-5" data-testid="section-now-playing">
              {room.track ? (
                <div className="mb-4">
                  <p className="font-display text-xl font-bold leading-tight sm:text-2xl" data-testid="text-track-title">{room.track.title}</p>
                  {room.track.added_by && <p className="mt-1 text-sm text-muted-foreground" data-testid="text-track-added-by">requested by {room.track.added_by}</p>}
                </div>
              ) : (
                <p className="mb-4 font-display text-xl font-bold text-muted-foreground" data-testid="text-no-track">Nothing playing yet</p>
              )}
              <Transport room={room} canControl={canControl} online={online} unlocked={unlocked} onUnlock={() => setUnlocked(true)} volume={volume} onVolume={setVolume} serverNow={serverNow} request={request} />
            </div>

            <RequestPanel initData={initData} request={request} online={online} fallbackRoomId={String(room.room_id)} />
            <SpotifyPanel initData={initData} fallbackRoomId={String(room.room_id)} online={online} />
          </main>

          <aside className="min-w-0 space-y-5">
            <ListenersPanel listeners={listeners} viewer={viewer} />
            <QueuePanel upNext={room.up_next} total={room.queue_count} canControl={canControl} online={online} version={room.version} request={request} />
            {room.share_url && <SharePanel shareUrl={room.share_url} title={room.chat_title} />}
          </aside>
        </div>
      </div>
    </Shell>
  );
}
