import { useState, type FormEvent } from 'react';
import { CornerDownLeft, Loader2, Plus, Search, X } from 'lucide-react';
import { useSearchMusicTracks, type MusicRoomTrack } from '@workspace/api-client-react';
import { fmtTime } from '@/lib/room';
import { getRoomReference, haptic } from '@/lib/telegram';
import { Skeleton } from '@/components/ui/skeleton';

type Props = { initData: string; send: (p: Record<string, unknown>) => boolean; online: boolean };

function errText(e: unknown): string {
  const err = e as { status?: number; data?: { detail?: string; message?: string } | null; message?: string };
  if (err?.status === 401 || err?.status === 403) return 'Telegram could not confirm who you are. Reopen the room from the chat.';
  if (err?.status === 429) return 'Searching a bit too fast. Give it a few seconds.';
  const d = err?.data;
  if (d && typeof d === 'object' && (d.detail || d.message)) return String(d.detail ?? d.message);
  return 'Search did not go through. Try again.';
}

export function SearchPanel({ initData, send, online }: Props) {
  const [q, setQ] = useState('');
  const [results, setResults] = useState<MusicRoomTrack[] | null>(null);
  const [lastQuery, setLastQuery] = useState('');
  const [added, setAdded] = useState<Record<string, boolean>>({});
  const search = useSearchMusicTracks();

  const run = async (e?: FormEvent) => {
    e?.preventDefault();
    const query = q.trim();
    if (!query) return;
    setLastQuery(query);
    setAdded({});
    try {
      const res = await search.mutateAsync({ data: { initData, query, roomId: getRoomReference() } });
      setResults(res.tracks);
    } catch {
      setResults(null);
    }
  };

  const add = (t: MusicRoomTrack) => {
    if (send({ type: 'add', video_id: t.id })) {
      haptic('success');
      setAdded((a) => ({ ...a, [t.id]: true }));
    } else haptic('error');
  };

  const addTyped = () => {
    const query = q.trim();
    if (query && send({ type: 'add', query })) {
      haptic('success');
      setQ('');
      setResults(null);
    } else if (query) haptic('error');
  };

  return (
    <section className="rounded-[1.5rem] border-2 border-foreground bg-card p-4 sm:p-5" data-testid="section-search">
      <div className="mb-3 flex items-baseline justify-between">
        <h2 className="font-display text-2xl font-extrabold">Request a song</h2>
        <span className="font-mono text-[11px] uppercase tracking-widest text-muted-foreground">YouTube</span>
      </div>
      <form onSubmit={run} className="flex gap-2">
        <label className="flex flex-1 items-center gap-2 rounded-xl border-2 border-foreground bg-background px-3 transition-shadow focus-within:shadow-[3px_3px_0_0_hsl(var(--primary))]">
          <Search className="h-4 w-4 shrink-0 text-muted-foreground" />
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            maxLength={200}
            placeholder="Artist, song, or a YouTube link"
            className="h-11 w-full bg-transparent text-base outline-none placeholder:text-muted-foreground"
            data-testid="input-search"
          />
          {q && (
            <button type="button" onClick={() => { setQ(''); setResults(null); search.reset(); }} aria-label="Clear" data-testid="button-clear-search">
              <X className="h-4 w-4 text-muted-foreground" />
            </button>
          )}
        </label>
        <button
          type="submit"
          disabled={!q.trim() || search.isPending}
          className="btn-candy candy-teal rounded-xl px-4 font-semibold"
          data-testid="button-search"
        >
          {search.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Find'}
        </button>
      </form>

      {q.trim() && (
        <button
          onClick={addTyped}
          disabled={!online}
          className="mt-2 inline-flex items-center gap-1.5 text-xs text-muted-foreground underline-offset-4 hover:text-foreground hover:underline disabled:opacity-40"
          data-testid="button-add-typed"
        >
          <CornerDownLeft className="h-3.5 w-3.5" /> Just queue the top match for "{q.trim()}"
        </button>
      )}

      <div className="mt-4">
        {search.isPending && (
          <div className="space-y-2">
            {[0, 1, 2].map((i) => (
              <div key={i} className="flex items-center gap-3">
                <Skeleton className="h-12 w-20 rounded-lg" />
                <div className="flex-1 space-y-1.5">
                  <Skeleton className="h-3.5 w-4/5" />
                  <Skeleton className="h-3 w-1/4" />
                </div>
              </div>
            ))}
          </div>
        )}
        {search.isError && !search.isPending && (
          <div className="flex items-center justify-between gap-3 rounded-xl border-2 border-dashed border-destructive/60 p-3 text-sm text-destructive" data-testid="text-search-error">
            <span>{errText(search.error)}</span>
            <button onClick={() => run()} className="shrink-0 font-semibold underline" data-testid="button-retry-search">Retry</button>
          </div>
        )}
        {results && !search.isPending && results.length === 0 && (
          <p className="rounded-xl bg-muted p-4 text-sm text-muted-foreground" data-testid="text-search-empty">
            Nothing came back for "{lastQuery}". Try fewer words, or the artist name first.
          </p>
        )}
        {results && !search.isPending && results.length > 0 && (
          <ul className="max-h-[360px] space-y-1 overflow-y-auto pr-1">
            {results.map((t, i) => (
              <li key={t.id} className="rise" style={{ animationDelay: `${i * 40}ms` }}>
                <button
                  onClick={() => add(t)}
                  disabled={!online || added[t.id]}
                  className="group flex w-full items-center gap-3 rounded-xl p-2 text-left transition-colors hover:bg-muted disabled:cursor-default"
                  data-testid={`button-add-result-${t.id}`}
                >
                  <div className="relative h-12 w-20 shrink-0 overflow-hidden rounded-lg border border-foreground/20 bg-muted">
                    {t.thumbnail && <img src={t.thumbnail} alt="" className="h-full w-full object-cover" loading="lazy" />}
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="line-clamp-2 text-sm font-medium leading-snug">{t.title}</p>
                    <p className="font-mono text-[11px] text-muted-foreground">{t.duration_sec > 0 ? fmtTime(t.duration_sec) : 'live'}</p>
                  </div>
                  <span className={`flex h-8 shrink-0 items-center gap-1 rounded-full border-2 border-foreground px-2.5 text-xs font-semibold transition-colors ${added[t.id] ? 'bg-foreground text-background' : 'bg-accent group-hover:bg-primary group-hover:text-primary-foreground'}`}>
                    {added[t.id] ? <span className="pop-in">Sent</span> : (<><Plus className="h-3.5 w-3.5" /> Queue</>)}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
