// Generated real-source copy. Run music-room/scripts/sync-player-fixture.mjs to refresh.
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Check, CornerDownLeft, Loader2, Plus, RotateCw, Search, X } from 'lucide-react';
import { useSearchMusicTracks, type MusicRoomTrack } from './_api';
import { fmtTime } from './_room';
import { getRoomReference, haptic } from './_telegram';
import { Skeleton } from '@/components/ui/skeleton';
import { ackError, type RoomRequest } from './_transport';

type Props = { initData: string; request: RoomRequest; online: boolean };
type AddState = { id: string; status: 'pending' | 'confirmed' | 'failed'; message?: string };

function errText(e: unknown): string {
  const err = e as { status?: number; data?: { detail?: string; message?: string } | null; message?: string };
  if (err?.status === 401 || err?.status === 403) return 'Telegram could not confirm who you are. Reopen the room from the chat.';
  if (err?.status === 429) return 'Searching a bit too fast. Give it a few seconds.';
  const d = err?.data;
  if (d && typeof d === 'object' && (d.detail || d.message)) return String(d.detail ?? d.message);
  return 'Search did not go through. Try again.';
}

const newId = () => (typeof crypto !== 'undefined' && 'randomUUID' in crypto ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`);

export function SearchPanel({ initData, request, online }: Props) {
  const [q, setQ] = useState('');
  const [results, setResults] = useState<MusicRoomTrack[] | null>(null);
  const [lastQuery, setLastQuery] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [adds, setAdds] = useState<Record<string, AddState>>({});
  const addsRef = useRef<Record<string, AddState>>({});
  const search = useSearchMusicTracks();
  const searchGen = useRef(0);
  const addGen = useRef(0);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; searchGen.current++; addGen.current++; };
  }, []);

  const run = async (e?: FormEvent) => {
    e?.preventDefault();
    const query = q.trim();
    if (!query) return;
    const gen = ++searchGen.current;
    addGen.current++;
    setLastQuery(query);
    setAdds({});
    addsRef.current = {};
    setError(null);
    setLoading(true);
    try {
      const res = await search.mutateAsync({ data: { initData, query, roomId: getRoomReference() } });
      if (gen !== searchGen.current || !mounted.current) return;
      setResults(res.tracks);
    } catch (err) {
      if (gen !== searchGen.current || !mounted.current) return;
      setResults(null);
      setError(err);
    } finally {
      if (gen === searchGen.current && mounted.current) setLoading(false);
    }
  };

  const clear = () => {
    searchGen.current++;
    addGen.current++;
    setQ('');
    setResults(null);
    setError(null);
    setLoading(false);
    setAdds({});
    addsRef.current = {};
  };

  const doAdd = async (key: string, payload: Record<string, unknown>, onOk?: () => void) => {
    const prev = addsRef.current[key];
    if (prev && prev.status !== 'failed') return;
    const id = prev?.id ?? newId();
    const gen = addGen.current;
    addsRef.current[key] = { id, status: 'pending' };
    setAdds((a) => ({ ...a, [key]: { id, status: 'pending' } }));
    try {
      await request({ type: 'add', ...payload }, id);
      if (gen !== addGen.current || !mounted.current) return;
      haptic('success');
      addsRef.current[key] = { id, status: 'confirmed' };
      setAdds((a) => ({ ...a, [key]: { id, status: 'confirmed' } }));
      onOk?.();
    } catch (e) {
      if (gen !== addGen.current || !mounted.current) return;
      haptic('error');
      addsRef.current[key] = { id, status: 'failed', message: ackError(e) };
      setAdds((a) => ({ ...a, [key]: { id, status: 'failed', message: ackError(e, 'Not queued. Tap to retry.') } }));
    }
  };

  const typed = q.trim();
  const typedKey = `q:${typed}`;
  const typedState = adds[typedKey];

  return (
    <section className="rounded-[1.5rem] border-2 border-foreground bg-card p-4 sm:p-5" data-testid="section-search">
      <div className="mb-3 flex items-baseline justify-between">
        <h2 className="font-display text-2xl font-extrabold">Request a song</h2>
        <span className="font-mono text-[11px] uppercase tracking-widest text-muted-foreground">YouTube</span>
      </div>
      <form onSubmit={run} className="flex gap-2">
        <label className="flex min-w-0 flex-1 items-center gap-2 rounded-xl border-2 border-foreground bg-background px-3 transition-shadow focus-within:shadow-[3px_3px_0_0_hsl(var(--primary))]">
          <Search className="h-4 w-4 shrink-0 text-muted-foreground" />
          <input
            value={q}
            onChange={(e) => {
              searchGen.current++;
              addGen.current++;
              addsRef.current = {};
              setAdds({});
              setResults(null);
              setError(null);
              setLoading(false);
              setQ(e.target.value);
            }}
            maxLength={200}
            placeholder="Artist, song, or a YouTube link"
            aria-label="Search YouTube"
            className="h-11 w-full min-w-0 bg-transparent text-base outline-none placeholder:text-muted-foreground"
            data-testid="input-search"
          />
          {q && (
            <button type="button" onClick={clear} aria-label="Clear search" data-testid="button-clear-search">
              <X className="h-4 w-4 text-muted-foreground" />
            </button>
          )}
        </label>
        <button type="submit" disabled={!typed || loading} className="btn-candy candy-teal rounded-xl px-4 font-semibold" data-testid="button-search">
          {loading ? <Loader2 className="h-4 w-4 animate-spin" aria-label="Searching" /> : 'Find'}
        </button>
      </form>

      {typed && (
        <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
          <button
            onClick={() => doAdd(typedKey, { query: typed }, clear)}
            disabled={!online || typedState?.status === 'pending' || typedState?.status === 'confirmed'}
            className="inline-flex items-center gap-1.5 text-muted-foreground underline-offset-4 hover:text-foreground hover:underline disabled:opacity-40"
            data-testid="button-add-typed"
          >
            {typedState?.status === 'pending' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <CornerDownLeft className="h-3.5 w-3.5" />}
            {typedState?.status === 'failed' ? 'Retry queueing' : 'Just queue the top match for'} "{typed}"
          </button>
          {typedState?.status === 'failed' && <span role="alert" className="text-destructive">{typedState.message}</span>}
        </div>
      )}

      <div className="mt-4" aria-live="polite">
        {loading && (
          <div className="space-y-2">
            {[0, 1, 2].map((i) => (
              <div key={i} className="flex items-center gap-3">
                <Skeleton className="h-12 w-20 rounded-lg" />
                <div className="flex-1 space-y-1.5"><Skeleton className="h-3.5 w-4/5" /><Skeleton className="h-3 w-1/4" /></div>
              </div>
            ))}
          </div>
        )}
        {error != null && !loading && (
          <div className="flex items-center justify-between gap-3 rounded-xl border-2 border-dashed border-destructive/60 p-3 text-sm text-destructive" data-testid="text-search-error">
            <span>{errText(error)}</span>
            <button onClick={() => run()} className="shrink-0 font-semibold underline" data-testid="button-retry-search">Retry</button>
          </div>
        )}
        {results && !loading && results.length === 0 && (
          <p className="rounded-xl bg-muted p-4 text-sm text-muted-foreground" data-testid="text-search-empty">
            Nothing came back for "{lastQuery}". Try fewer words, or the artist name first.
          </p>
        )}
        {results && !loading && results.length > 0 && (
          <ul className="max-h-[360px] space-y-1 overflow-y-auto pr-1">
            {results.map((t, i) => {
              const st = adds[`v:${t.id}`];
              const locked = st?.status === 'pending' || st?.status === 'confirmed';
              return (
                <li key={t.id} className="rise" style={{ animationDelay: `${i * 40}ms` }}>
                  <button
                    onClick={() => doAdd(`v:${t.id}`, { video_id: t.id })}
                    disabled={!online || locked}
                    aria-label={`${st?.status === 'failed' ? 'Retry queueing' : 'Queue'} ${t.title}`}
                    className="group flex w-full items-center gap-3 rounded-xl p-2 text-left transition-colors hover:bg-muted disabled:cursor-default"
                    data-testid={`button-add-result-${t.id}`}
                  >
                    <div className="relative h-12 w-20 shrink-0 overflow-hidden rounded-lg border border-foreground/20 bg-muted">
                      {t.thumbnail && <img src={t.thumbnail} alt="" className="h-full w-full object-cover" loading="lazy" />}
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="line-clamp-2 text-sm font-medium leading-snug">{t.title}</p>
                      <p className={`font-mono text-[11px] ${st?.status === 'failed' ? 'text-destructive' : 'text-muted-foreground'}`}>
                        {st?.status === 'failed' ? st.message : t.duration_sec > 0 ? fmtTime(t.duration_sec) : 'live'}
                      </p>
                    </div>
                    <span className={`flex h-8 shrink-0 items-center gap-1 rounded-full border-2 border-foreground px-2.5 text-xs font-semibold transition-colors ${
                      st?.status === 'confirmed' ? 'bg-foreground text-background' : st?.status === 'failed' ? 'bg-destructive text-destructive-foreground' : 'bg-accent group-hover:bg-primary group-hover:text-primary-foreground'}`}>
                      {st?.status === 'pending' ? <><Loader2 className="h-3.5 w-3.5 animate-spin" /> Sending</>
                        : st?.status === 'confirmed' ? <span className="pop-in inline-flex items-center gap-1"><Check className="h-3.5 w-3.5" /> Queued</span>
                        : st?.status === 'failed' ? <><RotateCw className="h-3.5 w-3.5" /> Retry</>
                        : <><Plus className="h-3.5 w-3.5" /> Queue</>}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </section>
  );
}
