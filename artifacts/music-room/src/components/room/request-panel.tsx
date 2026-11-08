import { useEffect, useRef, useState, type KeyboardEvent } from 'react';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { AudioLines, Check, Clapperboard, Loader2, RotateCw, Send } from 'lucide-react';
import { useValidateRoomAudioLink } from '@workspace/api-client-react';
import { Form, FormControl, FormField, FormItem, FormLabel, FormMessage } from '@/components/ui/form';
import { getRoomReference, haptic } from '@/lib/telegram';
import { fmtTime } from '@/lib/room';
import { SearchPanel } from '@/components/room/search-panel';
import { ackError, type RoomRequest } from '@/components/room/transport';

type Mode = 'audio' | 'video' | null;
type Props = { initData: string; request: RoomRequest; online: boolean; fallbackRoomId: string };

const YT = /(^|\.)(youtube\.com|youtu\.be|youtube-nocookie\.com)$/i;
const schema = z.object({
  url: z.string().trim().min(1, 'Paste a direct audio link.').max(1400, 'Links are limited to 1400 characters.').superRefine((v, ctx) => {
    let u: URL;
    try { u = new URL(v); } catch { ctx.addIssue({ code: 'custom', message: 'That is not a full link.' }); return; }
    if (YT.test(u.hostname)) { ctx.addIssue({ code: 'custom', message: 'YouTube links cannot become audio-only. Use Video instead.' }); return; }
    if (u.protocol !== 'https:') { ctx.addIssue({ code: 'custom', message: 'Only public https:// links work.' }); return; }
    if (!/\.(mp3|m4a|aac|ogg|opus|wav)$/i.test(u.pathname)) ctx.addIssue({ code: 'custom', message: 'Link must point at an MP3, M4A, AAC, OGG, OPUS or WAV file.' });
  }),
  title: z.string().trim().min(1, 'Give it a title for the queue.').max(200, 'Titles are limited to 200 characters.'),
  consent: z.boolean().refine((v) => v, 'Confirm you can share this before it goes in the queue.'),
});
type Values = z.infer<typeof schema>;
type Phase = 'idle' | 'validating' | 'probing' | 'sending' | 'done' | 'error';

const newId = () => (typeof crypto !== 'undefined' && 'randomUUID' in crypto ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`);

function validateErr(e: unknown): string {
  const err = e as { status?: number; data?: { detail?: string; message?: string } | null };
  if (err?.status === 401 || err?.status === 403) return 'Telegram could not confirm who you are. Reopen the room from the chat.';
  if (err?.status === 429) return 'Too many links at once. Wait a few seconds.';
  const d = err?.data;
  if (d && typeof d === 'object' && (d.detail || d.message)) return String(d.detail ?? d.message);
  return 'The link check did not go through. Try again.';
}

/** Loads only metadata with a throwaway audio element. Never autoplays. */
function probeDuration(url: string): { promise: Promise<number>; cancel: () => void } {
  const el = document.createElement('audio');
  el.preload = 'metadata';
  el.autoplay = false;
  el.muted = true;
  let done = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let rejectFn: (e: Error) => void = () => {};
  const cleanup = () => {
    done = true;
    clearTimeout(timer);
    el.onloadedmetadata = null;
    el.onerror = null;
    try { el.removeAttribute('src'); el.load(); } catch { /* ignore */ }
  };
  const promise = new Promise<number>((resolve, reject) => {
    rejectFn = reject;
    timer = setTimeout(() => { if (done) return; cleanup(); reject(new Error('The audio host did not answer within 15 seconds.')); }, 15000);
    el.onloadedmetadata = () => {
      if (done) return;
      const d = el.duration;
      cleanup();
      if (!Number.isFinite(d) || d <= 0) reject(new Error('That looks like a live stream or has no length. Only finished files work.'));
      else if (d > 14400) reject(new Error('Audio files are limited to 4 hours.'));
      else resolve(d);
    };
    el.onerror = () => { if (done) return; cleanup(); reject(new Error('This device could not read that file. Check the link opens as audio.')); };
    el.src = url;
  });
  return { promise, cancel: () => { if (!done) { cleanup(); rejectFn(new Error('cancelled')); } } };
}

function AudioRequestForm({ initData, request, online, fallbackRoomId }: Props) {
  const validate = useValidateRoomAudioLink();
  const validateRef = useRef(validate.mutateAsync);
  validateRef.current = validate.mutateAsync;
  const form = useForm<Values>({ resolver: zodResolver(schema), defaultValues: { url: '', title: '', consent: false } });
  const [phase, setPhase] = useState<Phase>('idle');
  const [error, setError] = useState<string | null>(null);
  const [queued, setQueued] = useState<{ title: string; dur: number } | null>(null);
  const lock = useRef(false);
  const gen = useRef(0);
  const probeCancel = useRef<(() => void) | null>(null);
  const attempt = useRef<{ key: string; id: string; payload?: Record<string, unknown> } | null>(null);

  useEffect(() => {
    const sub = form.watch(() => {
      // Any edit invalidates in-flight work so a late result cannot land.
      gen.current++;
      probeCancel.current?.();
      probeCancel.current = null;
      lock.current = false;
      setPhase((p) => (p === 'idle' ? p : 'idle'));
      setError(null);
    });
    return () => { sub.unsubscribe(); gen.current++; probeCancel.current?.(); };
  }, [form]);

  const submit = async (v: Values) => {
    if (lock.current || !online) return;
    lock.current = true;
    const g = ++gen.current;
    const url = v.url.trim();
    const title = v.title.trim();
    const key = `${url}\n${title}`;
    if (attempt.current?.key !== key) attempt.current = { key, id: newId() };
    const id = attempt.current.id;
    setError(null);
    setQueued(null);
    try {
      let payload = attempt.current.payload;
      if (!payload) {
        setPhase('validating');
        const res = await validateRef.current({ data: { initData, roomId: getRoomReference() ?? fallbackRoomId, url, can_share: true } });
        if (g !== gen.current) return;
        setPhase('probing');
        const probe = probeDuration(res.url);
        probeCancel.current = probe.cancel;
        const duration = await probe.promise;
        if (g !== gen.current) return;
        probeCancel.current = null;
        payload = { type: 'add_audio', url: res.url, title, duration_sec: Math.ceil(duration), can_share: true };
        // Retry exactly what was sent, including measured duration. Re-probing
        // a changed remote file must not reuse an ID with a different payload.
        attempt.current.payload = payload;
      }
      setPhase('sending');
      await request(payload, id);
      if (g !== gen.current) return;
      haptic('success');
      attempt.current = null;
      setQueued({ title, dur: Number(payload.duration_sec) });
      gen.current++;
      form.reset({ url: '', title: '', consent: false });
      setPhase('done');
    } catch (e) {
      if (g !== gen.current) return;
      haptic('error');
      const msg = (e as { status?: number })?.status != null ? validateErr(e) : ackError(e, 'The room did not confirm that. Try again.');
      setError(msg);
      setPhase('error');
    } finally {
      if (g === gen.current) {
        lock.current = false;
        probeCancel.current = null;
      }
    }
  };

  const busy = phase === 'validating' || phase === 'probing' || phase === 'sending';
  const label = phase === 'validating' ? 'Checking link' : phase === 'probing' ? 'Reading length' : phase === 'sending' ? 'Waiting for room' : phase === 'error' ? 'Try again' : 'Queue audio';
  const field = 'h-11 w-full rounded-xl border-2 border-foreground bg-background px-3 text-base outline-none transition-shadow placeholder:text-muted-foreground focus:shadow-[3px_3px_0_0_hsl(var(--primary))]';

  return (
    <Form {...form}>
      <form onSubmit={form.handleSubmit(submit)} className="space-y-3" noValidate data-testid="form-audio-request">
        <FormField control={form.control} name="url" render={({ field: f }) => (
          <FormItem>
            <FormLabel className="font-mono text-[11px] uppercase tracking-widest">Direct audio link</FormLabel>
            <FormControl><input {...f} inputMode="url" autoComplete="off" maxLength={1400} placeholder="https://example.org/track.mp3" className={field} data-testid="input-audio-url" /></FormControl>
            <FormMessage data-testid="text-audio-url-error" />
          </FormItem>
        )} />
        <FormField control={form.control} name="title" render={({ field: f }) => (
          <FormItem>
            <FormLabel className="font-mono text-[11px] uppercase tracking-widest">Title in the queue</FormLabel>
            <FormControl><input {...f} maxLength={200} placeholder="Artist - Song" className={field} data-testid="input-audio-title" /></FormControl>
            <FormMessage data-testid="text-audio-title-error" />
          </FormItem>
        )} />
        <FormField control={form.control} name="consent" render={({ field: f }) => (
          <FormItem>
            <label className="flex cursor-pointer items-start gap-3 rounded-xl border-2 border-dashed border-foreground/40 p-3 text-sm has-[:checked]:border-solid has-[:checked]:border-foreground has-[:checked]:bg-accent/40">
              <FormControl>
                <input type="checkbox" checked={f.value} onChange={(e) => f.onChange(e.target.checked)} onBlur={f.onBlur} ref={f.ref} name={f.name} className="mt-0.5 h-5 w-5 shrink-0 accent-[hsl(var(--primary))]" data-testid="checkbox-audio-consent" />
              </FormControl>
              <span>I have permission to share this audio, and I understand everyone in the room will load it directly from its external host.</span>
            </label>
            <FormMessage data-testid="text-audio-consent-error" />
          </FormItem>
        )} />
        <ul className="space-y-1 font-mono text-[11px] leading-relaxed text-muted-foreground" data-testid="text-audio-notes">
          <li>YouTube links cannot be turned into audio-only. Pick Video for those.</li>
          <li>Telegram or your phone may pause playback when the app is in the background.</li>
        </ul>
        <div className="flex flex-wrap items-center gap-3">
          <button type="submit" disabled={busy || !online} aria-busy={busy} className="btn-candy candy-magenta inline-flex items-center gap-2 rounded-xl px-4 py-2.5 font-semibold" data-testid="button-queue-audio">
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : phase === 'error' ? <RotateCw className="h-4 w-4" /> : <Send className="h-4 w-4" />} {label}
          </button>
          {!online && <span className="text-xs text-muted-foreground" data-testid="text-audio-offline">Reconnect to queue.</span>}
        </div>
        <div aria-live="polite">
          {error && <p role="alert" className="rounded-xl border-2 border-dashed border-destructive/60 px-3 py-2 text-xs text-destructive" data-testid="text-audio-request-error">{error}</p>}
          {queued && phase === 'done' && (
            <p className="pop-in inline-flex items-center gap-2 rounded-full border-2 border-foreground bg-accent px-3 py-1.5 text-xs font-semibold" data-testid="text-audio-queued">
              <Check className="h-3.5 w-3.5" /> Queued "{queued.title}" · {fmtTime(queued.dur)}
            </p>
          )}
        </div>
      </form>
    </Form>
  );
}

const OPTIONS = [
  { value: 'video' as const, label: 'Video', hint: 'Search YouTube. Plays in the visible embed.', Icon: Clapperboard },
  { value: 'audio' as const, label: 'Audio', hint: 'Paste a direct link to an audio file.', Icon: AudioLines },
];

export function RequestPanel(props: Props) {
  const [mode, setMode] = useState<Mode>(null);
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  const onKey = (e: KeyboardEvent, i: number) => {
    if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(e.key)) return;
    e.preventDefault();
    const n = (i + (e.key === 'ArrowLeft' || e.key === 'ArrowUp' ? -1 : 1) + OPTIONS.length) % OPTIONS.length;
    setMode(OPTIONS[n].value);
    refs.current[n]?.focus();
  };
  return (
    <div className="space-y-3" data-testid="section-request">
      <div className="rounded-[1.5rem] border-2 border-foreground bg-card p-4 sm:p-5">
        <div className="mb-3 flex items-baseline justify-between gap-2">
          <h2 className="font-display text-2xl font-extrabold">Add to the queue</h2>
          {mode && <button onClick={() => setMode(null)} className="font-mono text-[11px] uppercase tracking-widest text-muted-foreground underline-offset-4 hover:underline" data-testid="button-clear-mode">Change</button>}
        </div>
        <p className="mb-3 text-sm text-muted-foreground" data-testid="text-mode-hint">
          {mode ? 'Only affects your next request. Whatever is playing keeps playing.' : 'Pick how your request should play. You can switch any time.'}
        </p>
        <div role="radiogroup" aria-label="Request type" className="grid grid-cols-2 gap-3">
          {OPTIONS.map(({ value, label, hint, Icon }, i) => {
            const on = mode === value;
            return (
              <button key={value} ref={(el) => { refs.current[i] = el; }} type="button" role="radio" aria-checked={on}
                tabIndex={on || (mode === null && i === 0) ? 0 : -1}
                onClick={() => setMode(on ? null : value)} onKeyDown={(e) => onKey(e, i)}
                className={`btn-candy flex flex-col items-start gap-1 rounded-2xl p-3 text-left ${on ? (value === 'audio' ? 'candy-magenta' : 'candy-teal') : 'candy-paper'}`}
                data-testid={`button-mode-${value}`}>
                <span className="flex w-full items-center justify-between"><Icon className="h-5 w-5" />{on && <Check className="pop-in h-4 w-4" />}</span>
                <span className="font-display text-lg font-bold leading-tight">{label}</span>
                <span className="text-xs opacity-80">{hint}</span>
              </button>
            );
          })}
        </div>
        {mode === 'audio' && <div className="rise mt-4 border-t-2 border-dashed border-foreground/30 pt-4"><AudioRequestForm {...props} /></div>}
      </div>
      {mode === 'video' && <div className="rise"><SearchPanel initData={props.initData} request={props.request} online={props.online} /></div>}
    </div>
  );
}
