import { useEffect, useRef, useState } from 'react';
import { Check, Copy, Crown, ListMusic, Send, Users } from 'lucide-react';
import type { MusicRoomTrack } from '@workspace/api-client-react';
import { fmtTime, initials, seatColor, type Listener, type Viewer } from '@/lib/room';
import { haptic, openTgLink } from '@/lib/telegram';

export function QueuePanel({ upNext, total }: { upNext: MusicRoomTrack[]; total: number }) {
  const hidden = Math.max(0, total - upNext.length);
  return (
    <section className="rounded-[1.5rem] border-2 border-foreground bg-card p-4 sm:p-5" data-testid="section-queue">
      <div className="mb-3 flex items-center gap-2">
        <ListMusic className="h-5 w-5 text-secondary" />
        <h2 className="font-display text-2xl font-extrabold">Up next</h2>
        <span className="ml-auto rounded-full bg-secondary px-2.5 py-0.5 font-mono text-xs text-secondary-foreground" data-testid="text-queue-count">{total}</span>
      </div>
      {upNext.length === 0 ? (
        <div className="rounded-xl border-2 border-dashed border-foreground/25 p-5 text-center" data-testid="text-queue-empty">
          <p className="font-display text-lg">Nothing lined up.</p>
          <p className="mt-1 text-xs text-muted-foreground">Whoever requests next picks the mood.</p>
        </div>
      ) : (
        <ol className="space-y-1">
          {upNext.map((t, i) => (
            <li key={`${t.id}-${i}`} className="rise flex items-center gap-3 rounded-xl p-1.5" style={{ animationDelay: `${i * 35}ms` }} data-testid={`row-queue-${i}`}>
              <span className="w-5 text-right font-mono text-xs text-muted-foreground">{String(i + 1).padStart(2, '0')}</span>
              <div className="h-10 w-10 shrink-0 overflow-hidden rounded-md border border-foreground/20 bg-muted">
                {t.thumbnail && <img src={t.thumbnail} alt="" className="h-full w-full object-cover" loading="lazy" />}
              </div>
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-medium">{t.title}</p>
                <p className="truncate font-mono text-[11px] text-muted-foreground">
                  {t.duration_sec > 0 ? fmtTime(t.duration_sec) : 'live'}
                  {t.added_by ? ` · from ${t.added_by}` : ''}
                </p>
              </div>
            </li>
          ))}
          {hidden > 0 && <li className="pt-1 text-center font-mono text-xs text-muted-foreground">+ {hidden} more after these</li>}
        </ol>
      )}
    </section>
  );
}

export function ListenersPanel({ listeners, viewer }: { listeners: Listener[]; viewer: Viewer | null }) {
  const sorted = [...listeners].sort((a, b) => Number(b.is_host) - Number(a.is_host) || a.joined_at - b.joined_at);
  return (
    <section className="rounded-[1.5rem] border-2 border-foreground bg-card p-4 sm:p-5" data-testid="section-listeners">
      <div className="mb-3 flex items-center gap-2">
        <Users className="h-5 w-5 text-primary" />
        <h2 className="font-display text-2xl font-extrabold">In the room</h2>
        <span className="ml-auto rounded-full bg-primary px-2.5 py-0.5 font-mono text-xs text-primary-foreground" data-testid="text-listener-count">{listeners.length}</span>
      </div>
      {sorted.length === 0 ? (
        <div className="flex items-center gap-3" data-testid="text-listeners-loading"><span className="h-10 w-10 animate-pulse rounded-full bg-muted" /><span className="h-3 w-28 animate-pulse rounded bg-muted" /></div>
      ) : (
        <ul className="space-y-1.5">
          {sorted.map((l) => (
            <li key={l.id} className="rise flex items-center gap-3" data-testid={`row-listener-${l.id}`}>
              <div className="relative h-10 w-10 shrink-0">
                {l.photo_url ? (
                  <img src={l.photo_url} alt="" className="h-10 w-10 rounded-full border-2 border-foreground object-cover" />
                ) : (
                  <div className="flex h-10 w-10 items-center justify-center rounded-full border-2 border-foreground font-display text-sm font-bold text-background" style={{ background: seatColor(l.id) }}>
                    {initials(l.first_name)}
                  </div>
                )}
                {l.is_host && (
                  <span className="absolute -right-1 -top-1 flex h-5 w-5 items-center justify-center rounded-full border-2 border-foreground bg-accent">
                    <Crown className="h-2.5 w-2.5" />
                  </span>
                )}
              </div>
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-semibold">
                  {l.first_name}
                  {viewer?.id === l.id && <span className="ml-1.5 rounded bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">you</span>}
                  {l.is_host && <span className="ml-1.5 text-[10px] font-medium uppercase tracking-wider text-primary">host</span>}
                </p>
                <p className="truncate font-mono text-[11px] text-muted-foreground">
                  {l.username ? `@${l.username}` : 'no username'} · id {l.id}
                </p>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export function SharePanel({ shareUrl, title }: { shareUrl: string; title: string }) {
  const [copied, setCopied] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(shareUrl);
      haptic('success');
      setCopied(true);
      clearTimeout(timer.current);
      timer.current = setTimeout(() => setCopied(false), 1800);
    } catch {
      window.prompt('Copy this link', shareUrl);
    }
  };
  const share = () => openTgLink(`https://t.me/share/url?url=${encodeURIComponent(shareUrl)}&text=${encodeURIComponent(`Come listen with us in ${title}`)}`);
  return (
    <section className="rounded-[1.5rem] border-2 border-foreground bg-secondary p-4 text-secondary-foreground sm:p-5" data-testid="section-share">
      <h2 className="font-display text-2xl font-extrabold">Pull up a chair</h2>
      <p className="mt-1 text-sm opacity-80">Anyone in the group can join with this link.</p>
      <div className="mt-3 truncate rounded-lg bg-black/20 px-3 py-2 font-mono text-xs" data-testid="text-share-url">{shareUrl}</div>
      <div className="mt-3 flex gap-2">
        <button onClick={copy} className="btn-candy candy-paper flex flex-1 items-center justify-center gap-2 rounded-xl py-2.5 text-sm font-semibold" data-testid="button-copy-link">
          {copied ? <Check key="c" className="pop-in h-4 w-4" /> : <Copy className="h-4 w-4" />} {copied ? 'Copied' : 'Copy link'}
        </button>
        <button onClick={share} className="btn-candy candy-lime flex flex-1 items-center justify-center gap-2 rounded-xl py-2.5 text-sm font-semibold" data-testid="button-share-telegram">
          <Send className="h-4 w-4" /> Share
        </button>
      </div>
    </section>
  );
}
