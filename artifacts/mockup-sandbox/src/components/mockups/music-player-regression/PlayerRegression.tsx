import { useCallback, useEffect, useRef, useState } from 'react';
import { Transport } from './_transport';
import { SearchPanel } from './_search';
import { QueuePanel } from './_queue';
import { SpotifyPanel } from './_spotify';
import { YtPlayer } from './_yt';
import { calls, fixtureTrack, resetProvider } from './_api';
import type { RoomAck, RoomRequest, RoomState } from './_room';
import './_group.css';

// The actual UI is copied by sync-player-fixture.mjs; only dependencies below
// are simulated. This fixture cannot authenticate to or mutate the real bot.
type Events = { onReady?: () => void; onStateChange?: (e: { data: number }) => void; onError?: (e: { data: number }) => void; onAutoplayBlocked?: () => void };
const players: FixturePlayer[] = [];
class FixturePlayer {
  state = -1; pos = 0; videoId = ''; node: HTMLElement; dead = false; events: Events;
  constructor(el: HTMLElement, opts: { events?: Events }) {
    this.node = el; this.events = opts.events ?? {};
    el.textContent = 'Simulated YouTube SDK — no real audio or provider calls';
    el.className = 'flex h-full items-center justify-center p-6 text-center font-mono text-xs text-white';
    players.push(this);
    window.dispatchEvent(new Event('fixture-diagnostics'));
    setTimeout(() => { if (!this.dead) this.events.onReady?.(); }, 10);
  }
  playVideo = () => { this.state = 1; this.events.onStateChange?.({ data: 1 }); };
  pauseVideo = () => { this.state = 2; };
  stopVideo = () => { this.state = -1; };
  seekTo = (sec: number) => { this.pos = sec; };
  loadVideoById = (o: { videoId: string; startSeconds?: number }) => { this.videoId = o.videoId; this.pos = o.startSeconds ?? 0; this.playVideo(); };
  cueVideoById = (o: { videoId: string; startSeconds?: number }) => { this.videoId = o.videoId; this.pos = o.startSeconds ?? 0; this.state = 2; };
  getCurrentTime = () => this.pos;
  getPlayerState = () => this.state;
  getVideoData = () => ({ video_id: this.videoId });
  mute = () => {};
  unMute = () => {};
  setVolume = (_v: number) => {};
  destroy = () => { this.dead = true; this.node.remove(); };
}

const initial = (): RoomState => ({
  type: 'state', room_id: 'isolated-regression-room', chat_title: 'Isolated player regression fixture',
  host_id: 7, share_url: '', version: 1, playback_id: 'playback-1', has_previous: true,
  shuffle: false, repeat: 'off', status: 'playing', started_at: Date.now() - 42000,
  position: 42, server_now: Date.now(), track: { ...fixtureTrack(), entry_id: 'current' },
  up_next: Array.from({ length: 13 }, (_, i) => ({ ...fixtureTrack(i % 2 ? 'bbbbbbbbbbb' : 'aaaaaaaaaaa', `Upcoming fixture ${i + 1}`), entry_id: `queue-${i}` })),
  queue_count: 13,
});

export function PlayerRegression() {
  const [ready, setReady] = useState(false);
  const [room, setRoom] = useState(initial);
  const [host, setHost] = useState(true);
  const [online, setOnline] = useState(true);
  const [unlocked, setUnlocked] = useState(false);
  const [volume, setVolume] = useState(80);
  const [providerKey, setProviderKey] = useState(0);
  const [diagnostics, setDiagnostics] = useState('');
  const [actions, setActions] = useState<Record<string, unknown>[]>([]);
  const rejects = useRef(new Set<string>());
  const receipts = useRef(new Map<string, RoomAck>());
  const stateRef = useRef(room); stateRef.current = room;
  useEffect(() => {
    const previous = window.YT;
    window.YT = { Player: FixturePlayer } as unknown as NonNullable<Window['YT']>;
    resetProvider(true);
    setReady(true);
    const update = () => setDiagnostics(JSON.stringify({ providerCalls: calls, playerInstances: players.length, activePlayers: players.filter((p) => !p.dead).length }));
    window.addEventListener('fixture-diagnostics', update);
    return () => { window.YT = previous; window.removeEventListener('fixture-diagnostics', update); };
  }, []);
  const serverNow = useCallback(() => Date.now(), []);
  const request: RoomRequest = async (payload, requestId = crypto.randomUUID()) => {
    if (!online) throw new Error('Fixture offline — reconnect first.');
    if (payload.type !== 'add' && !host) throw new Error('Fixture guest cannot control the room.');
    if (receipts.current.has(requestId)) return receipts.current.get(requestId)!;
    setActions((a) => [...a, { ...payload, request_id: requestId }]);
    await new Promise((r) => setTimeout(r, 220));
    if (payload.type === 'add' && !rejects.current.has(String(payload.video_id ?? payload.query))) {
      rejects.current.add(String(payload.video_id ?? payload.query));
      throw new Error('Fixture rejection. Retry this same request; nothing was queued.');
    }
    const r = { ...stateRef.current, version: stateRef.current.version + 1 };
    if (payload.type === 'control') {
      if (payload.action === 'pause') r.status = 'paused';
      if (payload.action === 'resume') { r.status = 'playing'; r.started_at = Date.now() - r.position * 1000; }
      if (payload.action === 'seek') { r.position = Number(payload.sec); r.started_at = Date.now() - r.position * 1000; }
      if (payload.action === 'repeat') r.repeat = payload.mode as RoomState['repeat'];
      if (payload.action === 'shuffle') r.shuffle = Boolean(payload.enabled);
      if (payload.action === 'previous') { r.position = 0; r.started_at = Date.now(); }
      if (payload.action === 'skip') {
        r.track = r.up_next[0] ?? null; r.up_next = r.up_next.slice(1); r.position = 0; r.started_at = Date.now();
      }
      if (['previous', 'skip', 'seek'].includes(String(payload.action))) r.playback_id = `playback-${r.version}`;
    } else if (payload.type === 'queue') {
      const index = r.up_next.findIndex((t) => t.entry_id === payload.entry_id);
      if (payload.action === 'clear') {
        if (payload.confirm !== true) throw new Error('Fixture missing clear confirmation');
        r.up_next = [];
      } else if (index >= 0) {
        const pending = [...r.up_next]; const [entry] = pending.splice(index, 1);
        if (payload.action === 'next' || payload.action === 'move') pending.splice(payload.action === 'next' ? 0 : Number(payload.position), 0, entry);
        if (payload.action === 'play') { r.track = entry; r.status = 'playing'; r.playback_id = `playback-${r.version}`; }
        r.up_next = pending;
      }
    } else {
      r.up_next = [...r.up_next, { ...fixtureTrack(String(payload.video_id ?? 'aaaaaaaaaaa')), entry_id: `added-${requestId}` }];
    }
    r.queue_count = r.up_next.length;
    stateRef.current = r;
    setRoom(r);
    const ack = { request_id: requestId, ok: true, message: 'Confirmed by isolated fixture', entry_id: `added-${requestId}` };
    receipts.current.set(requestId, ack);
    return ack;
  };
  const send = (payload: Record<string, unknown>) => { setActions((a) => [...a, payload]); return true; };
  const currentPlayer = () => players.at(-1);
  if (!ready) return <div>Loading isolated fixture…</div>;
  return (
    <main className="min-h-screen bg-background p-4 text-foreground">
      <div className="mx-auto max-w-6xl space-y-5">
        <header className="space-y-2 rounded-xl border-2 border-foreground bg-accent p-3 text-xs">
          <h1 className="font-display text-xl font-extrabold">Isolated Music Room regression fixture</h1>
          <p>Synthetic identities, API responses and YouTube SDK only. No Telegram sign-in, real Spotify account, audio or production changes.</p>
          <div className="flex flex-wrap gap-2">
            <button className="btn-candy candy-paper rounded-lg p-2" onClick={() => setHost((v) => !v)}>{host ? 'Switch to listener' : 'Switch to host'}</button>
            <button className="btn-candy candy-paper rounded-lg p-2" onClick={() => setOnline((v) => !v)}>{online ? 'Go offline' : 'Reconnect'}</button>
            <button className="btn-candy candy-teal rounded-lg p-2" onClick={() => { resetProvider(false); setProviderKey((v) => v + 1); }}>Use connected Spotify fixture</button>
            <button className="btn-candy candy-paper rounded-lg p-2" onClick={() => { resetProvider(true); setProviderKey((v) => v + 1); }}>Show Spotify setup</button>
            <button className="btn-candy candy-paper rounded-lg p-2" onClick={() => currentPlayer()?.events.onAutoplayBlocked?.()}>Simulate autoplay block</button>
            <button className="btn-candy candy-paper rounded-lg p-2" onClick={() => currentPlayer()?.events.onError?.({ data: 153 })}>Simulate player failure</button>
            <button className="btn-candy candy-paper rounded-lg p-2" onClick={() => players.at(-2)?.events.onStateChange?.({ data: 0 })}>Emit stale ended event</button>
          </div>
          <p data-testid="fixture-state">Role: {host ? 'host' : 'listener'} · {online ? 'online' : 'offline'} · volume {volume} · {room.status} · repeat {room.repeat} · shuffle {String(room.shuffle)}</p>
        </header>
        <div className="grid min-w-0 gap-5 lg:grid-cols-[1.5fr_1fr]">
          <div className="min-w-0 space-y-5">
            <YtPlayer room={room} online={online} canControl={host} unlocked={unlocked} volume={volume} serverNow={serverNow} send={send} onUnlock={() => setUnlocked(true)} />
            <section className="rounded-2xl border-2 border-foreground bg-card p-4">
              <h2 className="mb-4 font-display text-xl">{room.track?.title ?? 'Idle'}</h2>
              <Transport room={room} online={online} canControl={host} unlocked={unlocked} onUnlock={() => setUnlocked(true)} volume={volume} onVolume={setVolume} serverNow={serverNow} request={request} />
            </section>
            <SearchPanel initData="isolated-fixture-not-authentication" online={online} request={request} />
            <SpotifyPanel key={providerKey} initData="isolated-fixture-not-authentication" fallbackRoomId="isolated-regression-room" online={online} />
          </div>
          <QueuePanel upNext={room.up_next} total={room.queue_count} canControl={host} online={online} version={room.version} request={request} />
        </div>
        <details><summary>Fixture diagnostics</summary><output className="block break-all font-mono text-[10px]" data-testid="fixture-actions">{JSON.stringify(actions)}</output><output className="block break-all font-mono text-[10px]" data-testid="fixture-api">{diagnostics}</output></details>
      </div>
    </main>
  );
}
