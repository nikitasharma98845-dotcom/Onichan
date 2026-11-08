/** ISOLATED FIXTURE: synthetic data only. No fetch, credentials or provider calls. */
import type { MusicRoomTrack, RoomSpotifyItem, RoomSpotifyJob, RoomSpotifyPreview, RoomSpotifyStatus } from './_api-types';
export type * from './_api-types';

const delay = (ms: number) => new Promise((r) => setTimeout(r, ms));
export let setupMissing = true;
export let connected = true;
export const calls: { path: string; data: unknown }[] = [];
let currentJob: RoomSpotifyJob | null = null;
let polls = 0;
let attempt = 0;

export const fixtureTrack = (id = 'aaaaaaaaaaa', title = 'Fixture Artist — Fixture Song'): MusicRoomTrack => ({
  id, title, duration_sec: 200, thumbnail: null, added_by: 'Fixture member',
  entry_id: null, source_name: null, source_url: null,
});
const source = (n: number): RoomSpotifyItem => ({
  item_id: `${n}:1234567890123456789012`, title: n === 2 ? 'Unavailable fixture item' : `Playlist Song ${n + 1}`,
  artists: 'Fixture Artist', duration_sec: 200,
  source_url: 'https://open.spotify.com/track/1234567890123456789012',
  supported: n !== 2, reason: n === 2 ? 'Local files cannot be transferred.' : null,
});
export function resetProvider(missing: boolean) {
  setupMissing = missing; connected = true; currentJob = null; polls = 0; attempt = 0;
}

async function simulate(path: string, data: unknown): Promise<unknown> {
  calls.push({ path, data });
  window.dispatchEvent(new Event('fixture-diagnostics'));
  const d = data as Record<string, unknown>;
  if (!d.initData || d.roomId !== 'isolated-regression-room') throw new Error('Fixture identity shape mismatch');
  if (path === 'search') {
    await delay(String(d.query).includes('slow') ? 1400 : 180);
    return { tracks: [fixtureTrack(), fixtureTrack('bbbbbbbbbbb', 'Second fixture recording')] };
  }
  await delay(120);
  if (path === 'status' || path === 'disconnect') {
    if (path === 'disconnect') { connected = false; currentJob = null; }
    const status: RoomSpotifyStatus = {
      configured: !setupMissing, connected: !setupMissing && connected,
      expires_at: connected ? Date.now() + 3600000 : null,
      callback_url: 'https://example.invalid/api/music-room/spotify/callback',
      message: setupMissing ? 'Fixture setup required: set SPOTIFY_CLIENT_ID.' : connected ? 'Synthetic connected session; no real OAuth.' : 'Connect your own Spotify.',
      quota_mode: 'unverified', active_job_id: currentJob?.job_id ?? null,
    };
    return status;
  }
  if (path === 'connect') {
    connected = true;
    return { authorize_url: 'https://example.invalid/no-real-oauth-in-fixture' };
  }
  if (path === 'preview' || path === 'page') {
    if (path === 'preview' && d.consent !== true) throw new Error('Missing preview consent');
    const offset = path === 'page' ? Number(d.offset) : 0;
    const p: RoomSpotifyPreview = {
      preview_id: 'fixture-preview', name: 'Synthetic 51-song playlist', source_url: 'https://open.spotify.com/playlist/AbCdEfGhIjKlMnOpQrStUv',
      total: 51, items: Array.from({ length: offset ? 1 : 50 }, (_, i) => source(offset + i)),
      offset, next_offset: offset ? null : 50, expires_at: Date.now() + 1800000,
    };
    return p;
  }
  if (path === 'resolve') {
    polls = 0;
    currentJob = {
      job_id: 'fixture-job', kind: 'resolve', status: 'resolving', processed: 0,
      queued: 0, total: (d.item_ids as string[]).length, retry_after: 0,
      message: 'Synthetic matching — no provider request.', expires_at: Date.now() + 3600000,
      items: (d.item_ids as string[]).map((id, n) => ({
        source: source(Number(id.split(':')[0])), candidates: [fixtureTrack(n ? 'bbbbbbbbbbb' : 'aaaaaaaaaaa', n ? 'Uncertain fixture recording — choose explicitly' : 'Fixture Artist Playlist Song 1')],
        suggested_id: n ? null : 'aaaaaaaaaaa', status: 'pending', message: 'Waiting for a fixture match.', entry_id: null,
      })),
    };
    return structuredClone(currentJob);
  }
  if (!currentJob || d.job_id !== currentJob.job_id) throw new Error('Fixture job input mismatch');
  if (path === 'cancel') {
    currentJob.status = 'cancelled'; currentJob.message = 'Stopped; committed fixture entries remain.';
  }
  if (path === 'import') {
    if (d.consent !== true) throw new Error('Missing sharing consent');
    attempt++; polls = 0;
    currentJob.kind = 'import'; currentJob.status = 'waiting'; currentJob.retry_after = 5;
    currentJob.message = 'Fixture waiting, intentionally unchanged for multiple polls.';
  }
  if (path === 'job') {
    polls++;
    if (currentJob.kind === 'resolve' && polls >= 2) {
      currentJob.status = 'ready'; currentJob.processed = currentJob.total;
      currentJob.items.forEach((i) => { i.status = 'ready'; i.message = i.suggested_id ? 'Suggested — review it.' : 'No certain match. Choose explicitly.'; });
    } else if (currentJob.kind === 'import' && currentJob.status === 'waiting' && polls >= 3) {
      currentJob.items.forEach((i, n) => {
        if (attempt > 1 || n === 0) { i.status = 'queued'; i.entry_id = `import-${n}`; i.message = 'Confirmed in fixture queue.'; }
        else { i.status = 'failed'; i.message = 'Fixture queue was full. Retry after space is available.'; }
      });
      currentJob.queued = currentJob.items.filter((i) => i.status === 'queued').length;
      currentJob.status = attempt > 1 ? 'completed' : 'partial';
      currentJob.retry_after = 0; currentJob.message = attempt > 1 ? 'Synthetic import completed without duplicate entries.' : 'Partial fixture failure: retry unqueued.';
    }
  }
  return structuredClone(currentJob);
}
const mutation = <T,>(path: string) => () => ({
  mutateAsync: ({ data }: { data: unknown }): Promise<T> => simulate(path, data) as Promise<T>,
});
export const useSearchMusicTracks = mutation<{ tracks: MusicRoomTrack[] }>('search');
export const useGetRoomSpotifyStatus = mutation<RoomSpotifyStatus>('status');
export const useConnectRoomSpotify = mutation<{ authorize_url: string }>('connect');
export const useDisconnectRoomSpotify = mutation<RoomSpotifyStatus>('disconnect');
export const usePreviewRoomSpotifyPlaylist = mutation<RoomSpotifyPreview>('preview');
export const useGetRoomSpotifyPage = mutation<RoomSpotifyPreview>('page');
export const useResolveRoomSpotifyTracks = mutation<RoomSpotifyJob>('resolve');
export const useGetRoomSpotifyJob = mutation<RoomSpotifyJob>('job');
export const useCancelRoomSpotifyJob = mutation<RoomSpotifyJob>('cancel');
export const useImportRoomSpotifyTracks = mutation<RoomSpotifyJob>('import');
