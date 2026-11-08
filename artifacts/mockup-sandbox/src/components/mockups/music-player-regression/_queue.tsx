// Generated real-source copy. Run music-room/scripts/sync-player-fixture.mjs to refresh.
import { useRef, useState } from 'react';
import { ArrowDown, ArrowUp, ExternalLink, ListEnd, ListMusic, Loader2, Play, Trash2, X } from 'lucide-react';
import type { MusicRoomTrack } from './_api';
import { fmtTime } from './_room';
import { haptic } from './_telegram';
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { ackError, type RoomRequest } from './_transport';

type Props = { upNext: MusicRoomTrack[]; total: number; canControl: boolean; online: boolean; version: number; request: RoomRequest };

export function QueuePanel({ upNext, total, canControl, online, version, request }: Props) {
  const [busy, setBusy] = useState<string | null>(null);
  const busyRef = useRef(false);
  const [err, setErr] = useState<string | null>(null);
  const [confirmClear, setConfirmClear] = useState(false);
  const live = canControl && online;

  const act = async (key: string, payload: Record<string, unknown>) => {
    if (!live || busyRef.current) return;
    busyRef.current = true;
    setBusy(key);
    setErr(null);
    try {
      await request({ type: 'queue', version, ...payload });
      haptic('success');
    } catch (e) {
      haptic('error');
      setErr(ackError(e, 'The queue changed or the room did not answer. Try again.'));
    } finally {
      busyRef.current = false;
      setBusy(null);
    }
  };

  const iconBtn = 'btn-candy flex h-8 w-8 shrink-0 items-center justify-center rounded-full';

  return (
    <section className="rounded-[1.5rem] border-2 border-foreground bg-card p-4 sm:p-5" data-testid="section-queue">
      <div className="mb-3 flex items-center gap-2">
        <ListMusic className="h-5 w-5 text-secondary" />
        <h2 className="font-display text-2xl font-extrabold">Up next</h2>
        <span className="ml-auto rounded-full bg-secondary px-2.5 py-0.5 font-mono text-xs text-secondary-foreground" data-testid="text-queue-count">{total}</span>
        {canControl && upNext.length > 0 && (
          <button
            onClick={() => setConfirmClear(true)}
            disabled={!live || !!busy}
            className="btn-candy candy-paper flex h-8 items-center gap-1 rounded-full px-2.5 text-xs font-semibold"
            data-testid="button-clear-queue"
          >
            <X className="h-3.5 w-3.5" /> Clear
          </button>
        )}
      </div>

      {err && <p role="alert" className="mb-2 rounded-xl border-2 border-dashed border-destructive/60 px-3 py-2 text-xs text-destructive" data-testid="text-queue-error">{err}</p>}

      {upNext.length === 0 ? (
        <div className="rounded-xl border-2 border-dashed border-foreground/25 p-5 text-center" data-testid="text-queue-empty">
          <p className="font-display text-lg">Nothing lined up.</p>
          <p className="mt-1 text-xs text-muted-foreground">Whoever requests next picks the mood.</p>
        </div>
      ) : (
        <ol className="max-h-[520px] space-y-1 overflow-y-auto pr-1" aria-label="Upcoming songs">
          {upNext.map((t, i) => {
            const eid = t.entry_id ?? `${t.id}-${i}`;
            const rowBusy = busy?.endsWith(eid);
            return (
              <li key={eid} className="rise rounded-xl p-1.5 transition-colors hover:bg-muted/60" style={{ animationDelay: `${Math.min(i, 12) * 30}ms` }} data-testid={`row-queue-${i}`}>
                <div className="flex items-center gap-3">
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
                    {t.source_url && (
                      <a href={t.source_url} target="_blank" rel="noopener noreferrer" className="mt-0.5 inline-flex max-w-full items-center gap-1 truncate text-[11px] font-semibold text-secondary underline-offset-2 hover:underline" data-testid={`link-queue-source-${i}`}>
                        <span className="rounded bg-secondary px-1 font-mono text-[9px] uppercase tracking-wider text-secondary-foreground">Spotify</span>
                        <span className="truncate">{t.source_name || 'Original song'}</span>
                        <ExternalLink className="h-3 w-3 shrink-0" />
                      </a>
                    )}
                  </div>
                  {rowBusy && <Loader2 className="h-4 w-4 animate-spin text-primary" aria-label="Updating" />}
                </div>
                {canControl && t.entry_id && (
                  <div className="mt-1.5 flex flex-wrap items-center gap-1.5 pl-8" role="group" aria-label={`Actions for ${t.title}`}>
                    <button onClick={() => act(`play:${eid}`, { action: 'play', entry_id: t.entry_id })} disabled={!live || !!busy} className={`${iconBtn} candy-magenta`} aria-label={`Play ${t.title} now`} data-testid={`button-queue-play-${i}`}><Play className="h-3.5 w-3.5" fill="currentColor" /></button>
                    <button onClick={() => act(`next:${eid}`, { action: 'next', entry_id: t.entry_id })} disabled={!live || !!busy || i === 0} className={`${iconBtn} candy-lime`} aria-label={`Play ${t.title} next`} data-testid={`button-queue-next-${i}`}><ListEnd className="h-3.5 w-3.5" /></button>
                    <button onClick={() => act(`up:${eid}`, { action: 'move', entry_id: t.entry_id, position: i - 1 })} disabled={!live || !!busy || i === 0} className={`${iconBtn} candy-sky`} aria-label={`Move ${t.title} up`} data-testid={`button-queue-up-${i}`}><ArrowUp className="h-3.5 w-3.5" /></button>
                    <button onClick={() => act(`down:${eid}`, { action: 'move', entry_id: t.entry_id, position: i + 1 })} disabled={!live || !!busy || i === upNext.length - 1} className={`${iconBtn} candy-sky`} aria-label={`Move ${t.title} down`} data-testid={`button-queue-down-${i}`}><ArrowDown className="h-3.5 w-3.5" /></button>
                    <button onClick={() => act(`rm:${eid}`, { action: 'remove', entry_id: t.entry_id })} disabled={!live || !!busy} className={`${iconBtn} candy-tangerine ml-auto`} aria-label={`Remove ${t.title} from queue`} data-testid={`button-queue-remove-${i}`}><Trash2 className="h-3.5 w-3.5" /></button>
                  </div>
                )}
              </li>
            );
          })}
        </ol>
      )}
      {total > upNext.length && (
        <p className="pt-2 text-center font-mono text-xs text-muted-foreground" data-testid="text-queue-more">Showing {upNext.length} of {total} upcoming songs.</p>
      )}

      <AlertDialog open={confirmClear} onOpenChange={setConfirmClear}>
        <AlertDialogContent className="rounded-[1.5rem] border-2 border-foreground bg-card">
          <AlertDialogHeader>
            <AlertDialogTitle className="font-display text-2xl font-extrabold">Clear everything upcoming?</AlertDialogTitle>
            <AlertDialogDescription>
              This removes all {upNext.length} songs waiting in line for everyone. The song playing now keeps going.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel className="rounded-full border-2 border-foreground" data-testid="button-cancel-clear">Keep them</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => { void act('clear', { action: 'clear', confirm: true }); }}
              className="btn-candy candy-tangerine rounded-full"
              data-testid="button-confirm-clear"
            >
              Clear upcoming
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </section>
  );
}
