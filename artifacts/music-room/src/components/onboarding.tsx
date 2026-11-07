import type { MusicRoomConfig } from '@workspace/api-client-react';
import { ArrowUpRight, Check, CircleAlert, Minus, RefreshCw } from 'lucide-react';
import { Shell, Wordmark } from '@/components/brand';
import { openTgLink } from '@/lib/telegram';

const STATUS: Record<string, { label: string; dot: string; note: string }> = {
  online: { label: 'Bot online', dot: 'bg-secondary', note: 'Ready for your group.' },
  starting: { label: 'Bot warming up', dot: 'bg-accent', note: 'Give it a moment, this page refreshes on its own.' },
  unconfigured: { label: 'Not set up', dot: 'bg-muted-foreground', note: 'A few settings are still missing.' },
  error: { label: 'Bot hit an error', dot: 'bg-destructive', note: 'The bot could not start. Check the server logs.' },
  stopped: { label: 'Bot stopped', dot: 'bg-destructive', note: 'The bot is not running right now.' },
};

const FALLBACK_COMMANDS = [
  { command: '/rsong', description: 'start or reuse the group room and get the link' },
];

export function Onboarding({ config, onRefresh, refreshing }: { config: MusicRoomConfig; onRefresh: () => void; refreshing: boolean }) {
  const st = STATUS[config.bot_status] ?? STATUS.unconfigured;
  const botUrl = config.bot_username ? `https://t.me/${config.bot_username}?startgroup=music` : null;
  const commands = config.commands.length ? config.commands : FALLBACK_COMMANDS;
  const direct = config.launch_mode === 'direct';
  const joinText = direct
    ? 'Tap Join Music Room under the bot message. It opens the player directly inside Telegram. Enable Sound to listen together.'
    : 'Tap the room button the bot posts in your group. It opens the player inside Telegram. Enable Sound to listen together.';
  const flags = [
    { on: config.main_app_ready === true, label: 'Main Mini App', id: 'main-app' },
    { on: direct, label: direct ? 'Direct launch' : 'Private launch', id: 'launch-mode' },
    { on: config.premium_emojis === true, label: 'Premium bot styling', id: 'premium' },
  ];

  return (
    <Shell>
      <div className="mx-auto max-w-5xl px-5 pb-16 pt-6 sm:px-8">
        <header className="flex items-center justify-between">
          <Wordmark />
          <button onClick={onRefresh} className="btn-candy candy-paper flex items-center gap-1.5 rounded-full px-3 py-1.5 font-mono text-xs" aria-label="Refresh status" data-testid="button-refresh-status">
            <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? 'animate-spin' : ''}`} /> status
          </button>
        </header>

        <section className="grid items-center gap-10 pt-10 md:grid-cols-[1.2fr_1fr] md:pt-16">
          <div className="rise">
            <p className="font-mono text-xs uppercase tracking-[0.25em] text-primary">For Telegram groups</p>
            <h1 className="mt-3 font-display text-[3.2rem] font-extrabold leading-[0.88] sm:text-7xl">
              One song.<br />Whole group.<br /><span className="text-secondary">Same second.</span>
            </h1>
            <p className="mt-5 max-w-md text-lg text-muted-foreground">
              Music Room plays a YouTube track for everyone in your chat at once. Shared queue, visible seats, the host keeps the deck.
            </p>
            <div className="mt-7 flex flex-wrap items-center gap-3">
              {botUrl && config.configured ? (
                <button onClick={() => openTgLink(botUrl)} className="btn-candy candy-magenta inline-flex items-center gap-2 rounded-full px-5 py-3 font-semibold text-primary-foreground" data-testid="button-add-bot">
                  Add @{config.bot_username} to a group <ArrowUpRight className="h-4 w-4" />
                </button>
              ) : (
                <span className="rounded-full border-2 border-dashed border-foreground/40 px-5 py-3 text-sm text-muted-foreground" data-testid="text-bot-unavailable">Bot link appears once setup is finished</span>
              )}
            </div>
          </div>

          <div className="rise relative mx-auto aspect-square w-full max-w-[340px]" style={{ animationDelay: '120ms' }}>
            <div className="spin-slow absolute inset-0 rounded-full border-2 border-foreground" style={{ background: 'repeating-radial-gradient(circle, hsl(var(--foreground)) 0 2px, hsl(var(--primary) / .55) 2px 4px)' }}>
              <div className="absolute inset-[33%] rounded-full border-2 border-foreground bg-primary">
                <div className="absolute inset-x-0 top-[22%] text-center font-mono text-[9px] uppercase tracking-[0.3em] text-primary-foreground">side a</div>
              </div>
              <div className="absolute inset-[48%] rounded-full bg-background" />
            </div>
            <div className="absolute -right-2 bottom-4 rotate-[-6deg] rounded-xl border-2 border-foreground bg-accent px-3 py-2 ink-shadow-sm" data-testid="text-active-rooms">
              <span className="font-display text-2xl font-extrabold">{config.active_rooms}</span>
              <span className="ml-1.5 text-xs">{config.active_rooms === 1 ? 'room open now' : 'rooms open now'}</span>
            </div>
          </div>
        </section>

        <section className="mt-14 grid gap-5 md:grid-cols-[1fr_1.3fr]">
          <div className="rounded-[1.5rem] border-2 border-foreground bg-card p-5" data-testid="section-status">
            <p className="font-mono text-xs uppercase tracking-[0.2em] text-muted-foreground">Status</p>
            <div className="mt-3 flex items-center gap-2.5">
              <span className={`h-3 w-3 rounded-full ${st.dot}`} />
              <span className="font-display text-2xl font-extrabold" data-testid="text-bot-status">{st.label}</span>
            </div>
            <p className="mt-2 text-sm text-muted-foreground">{config.message || st.note}</p>
            {config.missing_settings.length > 0 && (
              <div className="mt-4 rounded-xl bg-muted p-3" data-testid="list-missing-settings">
                <p className="flex items-center gap-1.5 text-xs font-semibold"><CircleAlert className="h-3.5 w-3.5 text-primary" /> Still needed by the server</p>
                <ul className="mt-2 flex flex-wrap gap-1.5">
                  {config.missing_settings.map((m) => (
                    <li key={m} className="rounded-md border border-foreground/30 bg-card px-2 py-0.5 font-mono text-[11px]">{m}</li>
                  ))}
                </ul>
              </div>
            )}
            <ul className="mt-4 flex flex-wrap gap-1.5" data-testid="list-app-flags">
              {flags.map((fl) => (
                <li key={fl.id} className={`inline-flex items-center gap-1.5 rounded-full border-2 border-foreground px-2.5 py-1 text-xs font-semibold ${fl.on ? 'bg-accent' : 'bg-muted text-muted-foreground'}`} data-testid={`flag-${fl.id}`}>
                  {fl.on ? <Check className="h-3 w-3" /> : <Minus className="h-3 w-3" />} {fl.label}
                </li>
              ))}
            </ul>
            {config.public_app_url && (
              <p className="mt-3 truncate font-mono text-[11px] text-muted-foreground" data-testid="text-public-app-url">{config.public_app_url}</p>
            )}
            <div className="mt-5 border-t border-dashed border-foreground/25 pt-4 text-sm">
              <p className="font-semibold">Opened this in a browser?</p>
              <p className="mt-1 text-muted-foreground">{direct ? 'Rooms open inside Telegram so we know who is listening. In your group, tap Join Music Room and the player opens directly.' : 'Rooms open inside Telegram so we know who is listening. Tap the room button the bot posts in your group.'}</p>
            </div>
          </div>

          <div className="rounded-[1.5rem] border-2 border-foreground bg-foreground p-5 text-background" data-testid="section-commands">
            <p className="font-mono text-xs uppercase tracking-[0.2em] opacity-60">In the group chat</p>
            <ol className="mt-4 space-y-3">
              {commands.map((c, i) => (
                <li key={c.command} className="flex gap-3" data-testid={`row-command-${c.command.replace('/', '')}`}>
                  <span className="mt-0.5 font-mono text-[11px] opacity-40">{String(i + 1).padStart(2, '0')}</span>
                  <div>
                    <code className="font-mono text-base font-bold text-accent">/{c.command.replace(/^\//, '')}{['rsong', 'rplay'].includes(c.command.replace(/^\//, '')) ? ' song' : ''}</code>
                    <p className="text-sm opacity-75">{c.description}</p>
                  </div>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section className="mt-5 grid gap-5 sm:grid-cols-3">
          {[
            ['Start', 'Someone in the group sends /rsong with a song name. The bot opens a room and posts the link.'],
            ['Join', joinText],
            ['Pass the aux', 'Anyone can queue songs. The host and group admins pause, skip and seek for all.'],
          ].map(([t, d], i) => (
            <div key={t} style={{ animationDelay: `${i * 80}ms` }} className={`rise rounded-[1.5rem] border-2 border-foreground p-5 ink-shadow-sm ${['bg-accent', 'bg-primary text-primary-foreground', 'bg-secondary text-secondary-foreground'][i]}`}>
              <p className="font-display text-xl font-extrabold">{t}</p>
              <p className="mt-1 text-sm opacity-80">{d}</p>
            </div>
          ))}
        </section>
      </div>
    </Shell>
  );
}
