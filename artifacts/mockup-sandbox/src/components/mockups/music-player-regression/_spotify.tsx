// Generated real-source copy. Run music-room/scripts/sync-player-fixture.mjs to refresh.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AlertTriangle, Check, ExternalLink, Link2, Loader2, LogOut, RefreshCw, RotateCw, Square, Unplug } from 'lucide-react';
import {
  useCancelRoomSpotifyJob, useConnectRoomSpotify, useDisconnectRoomSpotify, useGetRoomSpotifyJob, useGetRoomSpotifyPage, useGetRoomSpotifyStatus,
  useImportRoomSpotifyTracks, usePreviewRoomSpotifyPlaylist, useResolveRoomSpotifyTracks,
  type RoomSpotifyItem, type RoomSpotifyJob, type RoomSpotifyPreview, type RoomSpotifySelection, type RoomSpotifyStatus,
} from './_api';
import { fmtTime } from './_room';
import { getRoomReference, getWebApp, haptic } from './_telegram';
import { Skeleton } from '@/components/ui/skeleton';

const MAX_BATCH = 50;
const ACTIVE = new Set(['resolving', 'importing', 'waiting']);

function spotifyErr(e: unknown): string {
  const err = e as { status?: number; data?: { detail?: string; message?: string } | null };
  const d = err?.data;
  const detail = d && typeof d === 'object' ? d.detail ?? d.message : undefined;
  if (err?.status === 429) return detail ? `Spotify or the room is rate limiting: ${detail}` : 'Spotify is rate limiting requests right now. Wait a minute, then retry.';
  if (err?.status === 401) return detail ?? 'Your Spotify authorization expired or Telegram could not confirm you. Reconnect, or reopen the room from the chat.';
  if (err?.status === 403) return detail ?? 'Spotify did not allow access to that playlist. In development mode, accounts must be authorized for the app; use a playlist you own or collaborate on.';
  if (err?.status === 404 || err?.status === 410) return detail ?? 'That preview or job expired. Start again from the playlist link.';
  if (err?.status === 503 || err?.status === 501) return detail ?? 'Spotify transfer is not configured on this server yet.';
  if (detail) return String(detail);
  return 'Spotify request did not go through. Try again.';
}

function openExternal(url: string) {
  const app = getWebApp() as unknown as { openLink?: (u: string) => void } | null;
  if (app?.openLink) app.openLink(url);
  else window.open(url, '_blank', 'noopener,noreferrer');
}

function SpotifyMark() {
  return <span className="rounded-full bg-[hsl(141_73%_42%)] px-2 py-0.5 font-display text-xs font-extrabold tracking-tight text-[hsl(276_52%_14%)]">Spotify</span>;
}

export function SpotifyPanel({ initData, fallbackRoomId, online }: { initData: string; fallbackRoomId: string; online: boolean }) {
  const roomId = getRoomReference() ?? fallbackRoomId;
  const identity = useMemo(() => ({ initData, roomId }), [initData, roomId]);

  const statusM = useGetRoomSpotifyStatus();
  const connectM = useConnectRoomSpotify();
  const disconnectM = useDisconnectRoomSpotify();
  const previewM = usePreviewRoomSpotifyPlaylist();
  const pageM = useGetRoomSpotifyPage();
  const resolveM = useResolveRoomSpotifyTracks();
  const jobM = useGetRoomSpotifyJob();
  const cancelM = useCancelRoomSpotifyJob();
  const importM = useImportRoomSpotifyTracks();
  const api = useRef({ statusM, connectM, disconnectM, previewM, pageM, resolveM, jobM, cancelM, importM });
  api.current = { statusM, connectM, disconnectM, previewM, pageM, resolveM, jobM, cancelM, importM };

  const gen = useRef(0);
  const jobRequestSeq = useRef(0);
  const [status, setStatus] = useState<RoomSpotifyStatus | null>(null);
  const [statusErr, setStatusErr] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);
  const [awaitingAuth, setAwaitingAuth] = useState(false);
  const [authorizeLink, setAuthorizeLink] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const [url, setUrl] = useState('');
  const [readConsent, setReadConsent] = useState(false);
  const [preview, setPreview] = useState<RoomSpotifyPreview | null>(null);
  const [items, setItems] = useState<RoomSpotifyItem[]>([]);
  const [nextOffset, setNextOffset] = useState<number | null>(null);
  const [selected, setSelected] = useState<string[]>([]);

  const [job, setJob] = useState<RoomSpotifyJob | null>(null);
  const [choices, setChoices] = useState<Record<string, string>>({});
  const [shareConsent, setShareConsent] = useState(false);
  const [lastSelections, setLastSelections] = useState<RoomSpotifySelection[] | null>(null);

  const resetWork = useCallback(() => {
    gen.current++;
    jobRequestSeq.current++;
    setPreview(null); setItems([]); setNextOffset(null); setSelected([]);
    setJob(null); setChoices({}); setShareConsent(false); setLastSelections(null); setReadConsent(false); setErr(null);
    setBusy(null); setChecking(false); setAuthorizeLink(null);
  }, []);

  const loadJob = useCallback(async (jobId: string) => {
    const g = gen.current;
    const sequence = ++jobRequestSeq.current;
    try {
      const j = await api.current.jobM.mutateAsync({ data: { ...identity, job_id: jobId } });
      if (g === gen.current && sequence === jobRequestSeq.current) setJob(j);
    } catch (e) {
      if (g === gen.current && sequence === jobRequestSeq.current) setErr(spotifyErr(e));
    }
  }, [identity]);

  const refreshStatus = useCallback(async (quiet = false) => {
    const g = gen.current;
    if (!quiet) setChecking(true);
    try {
      const s = await api.current.statusM.mutateAsync({ data: identity });
      if (g !== gen.current) return null;
      setStatus(s); setStatusErr(null);
      if (s.connected) { setAwaitingAuth(false); setAuthorizeLink(null); }
      return s;
    } catch (e) {
      if (g === gen.current) setStatusErr(spotifyErr(e));
      return null;
    } finally {
      if (g === gen.current && !quiet) setChecking(false);
    }
  }, [identity]);

  // Mount / identity change: reset everything, fetch status, resume own active job.
  useEffect(() => {
    gen.current++;
    resetWork(); setStatus(null); setAwaitingAuth(false);
    let alive = true;
    void (async () => {
      const s = await refreshStatus();
      if (alive && s?.connected && s.active_job_id) void loadJob(s.active_job_id);
    })();
    return () => { alive = false; gen.current++; };
  }, [identity, refreshStatus, loadJob, resetWork]);

  // OAuth polling while waiting for the user to finish in the browser.
  useEffect(() => {
    if (!awaitingAuth) return;
    let n = 0;
    const t = setInterval(() => { n++; if (n > 60) { setAwaitingAuth(false); return; } void refreshStatus(true); }, 3000);
    const onVis = () => { if (document.visibilityState === 'visible') void refreshStatus(true); };
    document.addEventListener('visibilitychange', onVis);
    window.addEventListener('focus', onVis);
    return () => { clearInterval(t); document.removeEventListener('visibilitychange', onVis); window.removeEventListener('focus', onVis); };
  }, [awaitingAuth, refreshStatus]);

  // Job polling every 2s while active.
  const jobId = job?.job_id;
  const jobStatus = job?.status;
  const jobActive = !!jobStatus && ACTIVE.has(jobStatus);
  useEffect(() => {
    if (!jobId || !jobActive) return;
    let alive = true;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      await loadJob(jobId);
      if (alive) timer = setTimeout(() => void poll(), 2000);
    };
    timer = setTimeout(() => void poll(), 2000);
    return () => { alive = false; clearTimeout(timer); };
  }, [jobId, jobActive, loadJob]);

  useEffect(() => {
    if (!status?.connected || !online) return;
    const t = setInterval(() => void refreshStatus(true), 30000);
    return () => clearInterval(t);
  }, [status?.connected, online, refreshStatus]);

  // Preselect only the server's suggested recording when it is actually among candidates.
  useEffect(() => {
    if (!job) return;
    setChoices((c) => {
      let changed = false;
      const next = { ...c };
      for (const it of job.items) {
        const id = it.source.item_id;
        if (next[id] || it.status !== 'ready' || !it.suggested_id) continue;
        if (it.candidates.some((cand) => cand.id === it.suggested_id)) { next[id] = it.suggested_id; changed = true; }
      }
      return changed ? next : c;
    });
  }, [job]);

  const run = async <T,>(key: string, fn: () => Promise<T>, ok: (v: T) => void) => {
    const g = gen.current;
    if (['resolve', 'import', 'cancel'].includes(key)) jobRequestSeq.current++;
    setBusy(key); setErr(null);
    try {
      const v = await fn();
      if (g === gen.current) { ok(v); haptic('success'); }
    } catch (e) {
      if (g === gen.current) { setErr(spotifyErr(e)); haptic('error'); }
    } finally {
      if (g === gen.current) setBusy(null);
    }
  };

  const connect = () => run('connect', () => api.current.connectM.mutateAsync({ data: identity }), (r) => {
    setAwaitingAuth(true);
    setAuthorizeLink(r.authorize_url);
    openExternal(r.authorize_url);
  });

  const disconnect = () => {
    resetWork(); setAwaitingAuth(false);
    const g = gen.current;
    setBusy('disconnect'); setErr(null);
    api.current.disconnectM.mutateAsync({ data: identity })
      .then((s) => { if (g === gen.current) { setStatus(s); haptic('success'); } })
      .catch((e) => { if (g === gen.current) setErr(spotifyErr(e)); })
      .finally(() => { if (g === gen.current) setBusy(null); });
  };

  const loadPreview = () => run('preview', () => api.current.previewM.mutateAsync({ data: { ...identity, playlist_url: url.trim(), consent: true } }), (p) => {
    setPreview(p); setItems(p.items); setNextOffset(p.next_offset); setSelected([]); setJob(null); setChoices({}); setLastSelections(null);
  });

  const loadMore = () => {
    if (!preview || nextOffset == null) return;
    void run('page', () => api.current.pageM.mutateAsync({ data: { ...identity, preview_id: preview.preview_id, offset: nextOffset } }), (p) => {
      setItems((cur) => {
        const seen = new Set(cur.map((i) => i.item_id));
        return [...cur, ...p.items.filter((i) => !seen.has(i.item_id))];
      });
      setNextOffset(p.next_offset);
    });
  };

  const toggle = (id: string) => setSelected((s) => (s.includes(id) ? s.filter((x) => x !== id) : s.length >= MAX_BATCH ? s : [...s, id]));
  const supported = items.filter((i) => i.supported);
  const selectBatch = () => setSelected(supported.filter((i) => !selected.includes(i.item_id)).slice(0, Math.max(0, MAX_BATCH - selected.length)).map((i) => i.item_id).concat(selected));

  const resolve = () => preview && run('resolve', () => api.current.resolveM.mutateAsync({ data: { ...identity, preview_id: preview.preview_id, item_ids: selected } }), (j) => {
    setJob(j); setChoices({}); setShareConsent(false); setLastSelections(null);
  });

  const importable: RoomSpotifySelection[] = job
    ? job.items.filter((it) => it.status === 'ready' || it.status === 'failed').flatMap((it) => {
        const v = choices[it.source.item_id];
        return v && it.candidates.some((c) => c.id === v) ? [{ item_id: it.source.item_id, video_id: v }] : [];
      })
    : [];

  const doImport = (sel: RoomSpotifySelection[]) => {
    if (!job || !shareConsent || sel.length === 0) return;
    const queuedIds = new Set(job.items.filter((i) => i.status === 'queued').map((i) => i.source.item_id));
    const safe = sel.filter((s) => !queuedIds.has(s.item_id)).slice(0, MAX_BATCH);
    if (!safe.length) return;
    setLastSelections(safe);
    void run('import', () => api.current.importM.mutateAsync({ data: { ...identity, job_id: job.job_id, selections: safe, consent: true } }), setJob);
  };

  const cancel = () => job && run('cancel', () => api.current.cancelM.mutateAsync({ data: { ...identity, job_id: job.job_id } }), setJob);

  const canRetry = !!job && !!lastSelections && ['partial', 'error', 'cancelled'].includes(job.status)
    && lastSelections.some((s) => job.items.find((i) => i.source.item_id === s.item_id)?.status !== 'queued');

  const card = 'rounded-[1.5rem] border-2 border-foreground bg-card p-4 sm:p-5';

  return (
    <section className={card} data-testid="section-spotify">
      <div className="mb-1 flex flex-wrap items-center gap-2">
        <h2 className="font-display text-2xl font-extrabold">Bring a playlist</h2>
        <span className="ml-auto flex items-center gap-1.5 font-mono text-[11px] uppercase tracking-widest text-muted-foreground"><SpotifyMark /> to YouTube</span>
      </div>
      <p className="text-xs text-muted-foreground" data-testid="text-spotify-explainer">
        Reads song titles and artists from a playlist you choose, then finds matching YouTube recordings for the room. Nothing streams from Spotify, and your liked songs library is never read.
      </p>

      <div className="mt-4 space-y-3" aria-live="polite">
        {!status && !statusErr && (
          <div className="space-y-2" data-testid="status-spotify-loading"><Skeleton className="h-4 w-2/3" /><Skeleton className="h-10 w-full rounded-xl" /></div>
        )}

        {statusErr && !status && (
          <div className="flex items-center justify-between gap-3 rounded-xl border-2 border-dashed border-destructive/60 p-3 text-sm text-destructive" data-testid="text-spotify-status-error">
            <span>{statusErr}</span>
            <button onClick={() => refreshStatus()} className="shrink-0 font-semibold underline" data-testid="button-retry-spotify-status">Retry</button>
          </div>
        )}

        {status && !status.configured && (
          <div className="space-y-2 rounded-xl border-2 border-dashed border-foreground/40 bg-muted/60 p-3 text-sm" data-testid="state-spotify-setup">
            <p className="flex items-center gap-2 font-semibold"><AlertTriangle className="h-4 w-4 text-primary" /> Spotify transfer needs setup</p>
            <p className="text-xs text-muted-foreground">{status.message}</p>
            <ol className="list-decimal space-y-1 pl-5 text-xs">
              <li>The bot owner creates an app in the Spotify developer dashboard.</li>
              <li>Add this exact redirect address to the app:</li>
            </ol>
            {status.callback_url ? (
              <code className="block break-all rounded-lg bg-foreground px-2 py-1.5 font-mono text-[11px] text-background" data-testid="text-spotify-callback">{status.callback_url}</code>
            ) : (
              <p className="text-xs italic text-muted-foreground">The server has no public address yet, so no redirect address can be shown.</p>
            )}
            <ol start={3} className="list-decimal space-y-1 pl-5 text-xs">
              <li>Set SPOTIFY_CLIENT_ID in the project settings, then publish the updated app. PKCE does not require a client secret.</li>
              <li>New development apps normally allow five authorized users and require the app owner's Spotify Premium. Wider access requires Spotify approval; the current app quota has to be verified by its owner.</li>
            </ol>
            <button onClick={() => refreshStatus()} disabled={checking} className="btn-candy candy-paper mt-1 inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-semibold" data-testid="button-recheck-spotify">
              <RefreshCw className={`h-3.5 w-3.5 ${checking ? 'animate-spin' : ''}`} /> Check again
            </button>
          </div>
        )}

        {status?.configured && !status.connected && (
          <div className="space-y-3" data-testid="state-spotify-disconnected">
            <p className="text-xs text-muted-foreground">{status.message}</p>
            {status.quota_mode && status.quota_mode !== 'extended' && (
              <p className="rounded-lg bg-accent/40 px-2.5 py-1.5 text-[11px]" data-testid="text-spotify-quota">{status.quota_mode === 'development' ? 'Development app: only authorized accounts can connect; the owner needs Premium.' : 'App quota is not verified. New development apps normally allow five authorized users and require the owner’s Premium.'}</p>
            )}
            <div className="flex flex-wrap gap-2">
              <button onClick={connect} disabled={!!busy || !online} className="btn-candy candy-teal inline-flex items-center gap-2 rounded-xl px-4 py-2.5 text-sm font-semibold" data-testid="button-connect-spotify">
                {busy === 'connect' ? <Loader2 className="h-4 w-4 animate-spin" /> : <Link2 className="h-4 w-4" />} Connect my Spotify
              </button>
              {awaitingAuth && (
                <button onClick={() => refreshStatus()} disabled={checking} className="btn-candy candy-lime inline-flex items-center gap-2 rounded-xl px-4 py-2.5 text-sm font-semibold" data-testid="button-authorized-spotify">
                  {checking ? <Loader2 className="h-4 w-4 animate-spin" /> : <Check className="h-4 w-4" />} I authorized it
                </button>
              )}
            </div>
            {awaitingAuth && <p className="flex items-center gap-2 font-mono text-[11px] text-muted-foreground" data-testid="status-awaiting-auth"><Loader2 className="h-3 w-3 animate-spin" /> Waiting for Spotify. Finish in the page that opened, then come back.</p>}
            {awaitingAuth && authorizeLink && <a href={authorizeLink} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-xs font-semibold underline" data-testid="link-spotify-authorize">If no page opened, open Spotify sign-in <ExternalLink className="h-3 w-3" /></a>}
          </div>
        )}

        {status?.connected && (
          <div className="flex flex-wrap items-center gap-2 rounded-xl bg-secondary/10 px-3 py-2 text-xs" data-testid="state-spotify-connected">
            <Check className="h-4 w-4 text-secondary" />
            <span className="font-semibold">Connected for this room only</span>
            <button onClick={() => refreshStatus()} disabled={checking} aria-label="Refresh Spotify connection" className="rounded-full p-1" data-testid="button-refresh-spotify-connection"><RefreshCw className={`h-3.5 w-3.5 ${checking ? 'animate-spin' : ''}`} /></button>
            {status.expires_at && <span className="font-mono text-muted-foreground">until {new Date(status.expires_at * (status.expires_at < 1e12 ? 1000 : 1)).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</span>}
            <button onClick={disconnect} disabled={busy === 'disconnect'} className="ml-auto inline-flex items-center gap-1 font-semibold text-destructive underline-offset-2 hover:underline" data-testid="button-disconnect-spotify">
              {busy === 'disconnect' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Unplug className="h-3.5 w-3.5" />} Disconnect
            </button>
          </div>
        )}

        {err && (
          <div role="alert" className="flex items-start gap-2 rounded-xl border-2 border-dashed border-destructive/60 p-3 text-xs text-destructive" data-testid="text-spotify-error">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" /><span className="flex-1">{err}</span>
            <button onClick={() => setErr(null)} className="font-semibold underline" data-testid="button-dismiss-spotify-error">Dismiss</button>
          </div>
        )}

        {status?.connected && !preview && !job && (
          <form onSubmit={(e) => { e.preventDefault(); if (readConsent && url.trim()) void loadPreview(); }} className="space-y-2" data-testid="form-spotify-preview">
            <label className="block text-xs font-semibold" htmlFor="spotify-url">Playlist link</label>
            <input id="spotify-url" value={url} onChange={(e) => setUrl(e.target.value)} maxLength={500} placeholder="https://open.spotify.com/playlist/..."
              className="h-11 w-full rounded-xl border-2 border-foreground bg-background px-3 text-base outline-none transition-shadow focus:shadow-[3px_3px_0_0_hsl(var(--secondary))]" data-testid="input-spotify-url" />
            <label className="flex items-start gap-2 text-xs">
              <input type="checkbox" checked={readConsent} onChange={(e) => setReadConsent(e.target.checked)} className="mt-0.5 h-4 w-4 accent-[hsl(var(--secondary))]" data-testid="checkbox-read-consent" />
              <span>Let the room server read this playlist's song titles, artists and lengths so I can pick what to transfer.</span>
            </label>
            <button type="submit" disabled={!online || !readConsent || !url.trim() || !!busy} className="btn-candy candy-magenta inline-flex items-center gap-2 rounded-xl px-4 py-2.5 text-sm font-semibold" data-testid="button-preview-spotify">
              {busy === 'preview' && <Loader2 className="h-4 w-4 animate-spin" />} Preview songs
            </button>
          </form>
        )}

        {status?.connected && preview && !job && (
          <div className="space-y-2" data-testid="section-spotify-preview">
            <div className="flex flex-wrap items-baseline gap-2">
              <a href={preview.source_url} target="_blank" rel="noopener noreferrer" className="inline-flex min-w-0 items-center gap-1 font-display text-lg font-bold underline-offset-2 hover:underline" data-testid="link-spotify-playlist">
                <span className="truncate">{preview.name}</span><ExternalLink className="h-3.5 w-3.5 shrink-0" />
              </a>
              <span className="font-mono text-[11px] text-muted-foreground" data-testid="text-spotify-loaded">{items.length} of {preview.total} loaded</span>
              <button onClick={resetWork} className="ml-auto text-xs font-semibold underline" data-testid="button-spotify-start-over">Start over</button>
            </div>
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span className="font-mono" data-testid="text-spotify-selected">{selected.length}/{MAX_BATCH} picked</span>
              <button onClick={selectBatch} disabled={selected.length >= MAX_BATCH || supported.length === selected.length} className="font-semibold text-secondary underline disabled:opacity-40" data-testid="button-spotify-select-batch">Pick up to {MAX_BATCH}</button>
              {selected.length > 0 && <button onClick={() => setSelected([])} className="font-semibold underline" data-testid="button-spotify-select-none">None</button>}
            </div>
            <ul className="max-h-[340px] space-y-1 overflow-y-auto pr-1">
              {items.map((it) => {
                const on = selected.includes(it.item_id);
                return (
                  <li key={it.item_id}>
                    <label className={`flex items-center gap-3 rounded-xl p-2 text-sm transition-colors ${it.supported ? 'cursor-pointer hover:bg-muted' : 'opacity-60'} ${on ? 'bg-accent/30' : ''}`}>
                      <input type="checkbox" checked={on} disabled={!it.supported || (!on && selected.length >= MAX_BATCH)} onChange={() => toggle(it.item_id)} className="h-4 w-4 accent-[hsl(var(--primary))]" data-testid={`checkbox-spotify-item-${it.item_id}`} />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate font-medium">{it.title}</span>
                        <span className="block truncate text-[11px] text-muted-foreground">{it.artists}{it.duration_sec > 0 ? ` · ${fmtTime(it.duration_sec)}` : ''}</span>
                        {!it.supported && <span className="block text-[11px] text-destructive">{it.reason || 'Not transferable'}</span>}
                      </span>
                    </label>
                  </li>
                );
              })}
            </ul>
            {nextOffset != null && (
              <button onClick={loadMore} disabled={busy === 'page'} className="btn-candy candy-paper inline-flex w-full items-center justify-center gap-2 rounded-xl py-2 text-xs font-semibold" data-testid="button-spotify-load-more">
                {busy === 'page' && <Loader2 className="h-3.5 w-3.5 animate-spin" />} Load more ({preview.total - items.length} not loaded yet)
              </button>
            )}
            <button onClick={() => void resolve()} disabled={selected.length === 0 || !!busy} className="btn-candy candy-teal inline-flex w-full items-center justify-center gap-2 rounded-xl py-2.5 text-sm font-semibold" data-testid="button-spotify-resolve">
              {busy === 'resolve' && <Loader2 className="h-4 w-4 animate-spin" />} Find {selected.length || ''} on YouTube
            </button>
          </div>
        )}

        {status?.connected && job && (
          <div className="space-y-3" data-testid="section-spotify-job">
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded-full border-2 border-foreground bg-accent px-2.5 py-0.5 font-mono text-[11px] uppercase" data-testid="status-spotify-job">{job.status}</span>
              <span className="font-mono text-[11px] text-muted-foreground" data-testid="text-spotify-progress">{job.processed}/{job.total} checked · {job.queued} queued</span>
              {ACTIVE.has(job.status) && <Loader2 className="h-3.5 w-3.5 animate-spin text-primary" />}
              {!ACTIVE.has(job.status) && <button onClick={resetWork} className="ml-auto text-xs font-semibold underline" data-testid="button-spotify-new">New transfer</button>}
            </div>
            <div className="h-2 overflow-hidden rounded-full border-[1.5px] border-foreground bg-muted" role="progressbar" aria-valuemin={0} aria-valuemax={job.total} aria-valuenow={job.kind === 'import' ? job.queued : job.processed}>
              <div className="h-full origin-left bg-primary transition-transform duration-500" style={{ transform: `scaleX(${job.total ? (job.kind === 'import' ? job.queued : job.processed) / job.total : 0})` }} />
            </div>
            {job.message && <p className="text-xs text-muted-foreground" data-testid="text-spotify-job-message">{job.message}</p>}
            {job.status === 'waiting' && job.retry_after > 0 && <p className="font-mono text-[11px] text-primary" data-testid="text-spotify-waiting">{job.kind === 'resolve' ? 'Matching shares the 10 searches/minute member limit.' : 'The room adds up to 3 songs/minute per member.'} Continuing in about {Math.ceil(job.retry_after)}s.</p>}

            <ul className="max-h-[420px] space-y-2 overflow-y-auto pr-1">
              {job.items.map((it) => {
                const id = it.source.item_id;
                const choice = choices[id];
                const locked = it.status === 'queued' || job.status === 'importing' || job.status === 'waiting';
                return (
                  <li key={id} className="rounded-xl border-2 border-foreground/15 p-2.5" data-testid={`row-spotify-job-${id}`}>
                    <div className="flex items-start gap-2">
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm font-semibold">{it.source.title}</p>
                        <p className="truncate text-[11px] text-muted-foreground">{it.source.artists}{it.source.duration_sec > 0 ? ` · ${fmtTime(it.source.duration_sec)}` : ''}</p>
                        {it.source.source_url && <a href={it.source.source_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-[11px] font-semibold text-secondary underline-offset-2 hover:underline">Original on Spotify <ExternalLink className="h-3 w-3" /></a>}
                      </div>
                      <span className={`shrink-0 rounded-full px-2 py-0.5 font-mono text-[10px] uppercase ${it.status === 'queued' ? 'bg-secondary text-secondary-foreground' : it.status === 'failed' || it.status === 'unavailable' ? 'bg-destructive text-destructive-foreground' : 'bg-muted'}`}>{it.status}</span>
                    </div>
                    {it.message && <p className="mt-1 text-[11px] text-muted-foreground">{it.message}</p>}
                    {it.candidates.length > 0 && it.status !== 'unavailable' && (
                      <fieldset className="mt-2 space-y-1" disabled={locked}>
                        <legend className="mb-1 text-[11px] font-semibold">Choose the YouTube recording</legend>
                        {it.candidates.map((c) => (
                          <label key={c.id} className={`flex items-center gap-2 rounded-lg p-1.5 text-xs ${choice === c.id ? 'bg-accent/40' : 'hover:bg-muted'} ${locked ? '' : 'cursor-pointer'}`}>
                            <input type="radio" name={`pick-${id}`} checked={choice === c.id} onChange={() => setChoices((s) => ({ ...s, [id]: c.id }))} className="h-4 w-4 accent-[hsl(var(--primary))]" data-testid={`radio-spotify-${id}-${c.id}`} />
                            {c.thumbnail && <img src={c.thumbnail} alt="" className="h-8 w-12 shrink-0 rounded object-cover" loading="lazy" />}
                            <span className="min-w-0 flex-1">
                              <span className="line-clamp-2">{c.title}{c.id === it.suggested_id && <span className="ml-1 font-mono text-[9px] uppercase text-secondary">suggested</span>}</span>
                              <span className="font-mono text-[10px] text-muted-foreground">{c.duration_sec > 0 ? fmtTime(c.duration_sec) : 'live'}</span>
                            </span>
                            <a href={`https://www.youtube.com/watch?v=${encodeURIComponent(c.id)}`} target="_blank" rel="noopener noreferrer" aria-label={`Open ${c.title} on YouTube`} className="shrink-0 text-muted-foreground hover:text-foreground" onClick={(e) => e.stopPropagation()}><ExternalLink className="h-3.5 w-3.5" /></a>
                          </label>
                        ))}
                      </fieldset>
                    )}
                  </li>
                );
              })}
            </ul>

            {(job.status === 'ready' || job.status === 'partial' || job.status === 'error' || job.status === 'cancelled') && importable.length > 0 && (
              <div className="space-y-2 rounded-xl bg-muted/60 p-3">
                <label className="flex items-start gap-2 text-xs">
                  <input type="checkbox" checked={shareConsent} onChange={(e) => setShareConsent(e.target.checked)} className="mt-0.5 h-4 w-4 accent-[hsl(var(--primary))]" data-testid="checkbox-share-consent" />
                  <span>Share selected song information in this room</span>
                </label>
                <button onClick={() => doImport(importable)} disabled={!shareConsent || !!busy || !online} className="btn-candy candy-magenta inline-flex w-full items-center justify-center gap-2 rounded-xl py-2.5 text-sm font-semibold" data-testid="button-spotify-import">
                  {busy === 'import' && <Loader2 className="h-4 w-4 animate-spin" />} Queue {importable.length} chosen {importable.length === 1 ? 'song' : 'songs'}
                </button>
              </div>
            )}

            <div className="flex flex-wrap gap-2">
              {ACTIVE.has(job.status) && (
                <button onClick={() => void cancel()} disabled={busy === 'cancel'} className="btn-candy candy-tangerine inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-semibold" data-testid="button-spotify-cancel">
                  <Square className="h-3.5 w-3.5" /> Stop
                </button>
              )}
              {canRetry && lastSelections && (
                <button onClick={() => doImport(lastSelections)} disabled={!shareConsent || !!busy} className="btn-candy candy-lime inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-semibold" data-testid="button-spotify-retry">
                  <RotateCw className="h-3.5 w-3.5" /> Retry unqueued
                </button>
              )}
              <button onClick={() => void loadJob(job.job_id)} className="btn-candy candy-paper inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-semibold" data-testid="button-spotify-refresh-job">
                <RefreshCw className="h-3.5 w-3.5" /> Refresh
              </button>
              {job.status === 'completed' && <span className="inline-flex items-center gap-1 text-xs font-semibold text-secondary"><LogOut className="h-3.5 w-3.5 rotate-180" /> {job.queued} added to the room queue</span>}
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
