// Generated real-source copy. Run music-room/scripts/sync-player-fixture.mjs to refresh.
import type { MusicRoomTrack } from './_api';

export type Viewer = {
  id: number;
  first_name: string;
  username: string | null;
  can_control: boolean;
};

export type RoomState = {
  type: 'state';
  room_id: string | number;
  chat_title: string;
  host_id: number | null;
  share_url: string;
  version: number;
  playback_id: string;
  has_previous: boolean;
  shuffle: boolean;
  repeat: 'off' | 'one' | 'all';
  status: 'idle' | 'playing' | 'paused';
  track: MusicRoomTrack | null;
  started_at: number;
  position: number;
  server_now: number;
  up_next: MusicRoomTrack[];
  queue_count: number;
  viewer?: Viewer;
};

export type RoomAck = { request_id: string; ok: boolean; message: string; entry_id?: string };
export type RoomRequest = (payload: Record<string, unknown>, requestId?: string) => Promise<RoomAck>;

export type Listener = {
  id: number;
  first_name: string;
  username: string | null;
  photo_url: string | null;
  is_host: boolean;
  joined_at: number;
};

export function expectedPosition(r: RoomState, serverNow: number): number {
  if (!r.track) return 0;
  let pos = r.position || 0;
  if (r.status === 'playing') {
    if (r.started_at > 0) pos = (serverNow - r.started_at) / 1000;
    else pos = r.position + (serverNow - r.server_now) / 1000;
  }
  const dur = r.track.duration_sec;
  return Math.max(0, dur > 0 ? Math.min(pos, dur) : pos);
}

export function fmtTime(sec: number): string {
  if (!Number.isFinite(sec) || sec < 0) sec = 0;
  const s = Math.floor(sec);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = String(s % 60).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${r}` : `${m}:${r}`;
}

const SEAT_COLORS = [
  'hsl(12 90% 54%)',
  'hsl(232 72% 50%)',
  'hsl(46 96% 58%)',
  'hsl(168 55% 38%)',
  'hsl(320 60% 52%)',
  'hsl(26 80% 40%)',
];

export function seatColor(id: number | string): string {
  const n = Math.abs(Number(String(id).split('').reduce((a, c) => a * 31 + c.charCodeAt(0), 7)) % SEAT_COLORS.length);
  return SEAT_COLORS[n];
}

export function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  return ((parts[0]?.[0] ?? '?') + (parts[1]?.[0] ?? '')).toUpperCase();
}
