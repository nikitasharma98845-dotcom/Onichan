import type { ReactNode } from 'react';

export function Wordmark() {
  return (
    <div className="flex items-center gap-2" data-testid="brand">
      <span className="relative flex h-9 w-9 rotate-[-8deg] items-center justify-center rounded-xl border-2 border-foreground bg-primary ink-shadow-sm">
        <span className="h-3.5 w-3.5 rounded-full border-2 border-foreground bg-accent" />
      </span>
      <span className="font-display text-xl font-extrabold leading-none">Music Room<span className="block font-mono text-[9px] font-medium uppercase tracking-[0.3em] text-primary">by onichan</span></span>
    </div>
  );
}

export function Eq({ playing = true, className = '' }: { playing?: boolean; className?: string }) {
  return (
    <span className={`inline-flex h-4 items-end gap-[3px] ${className}`} aria-hidden>
      {[0, 0.2, 0.45, 0.1].map((d, i) => (
        <span
          key={i}
          className={`w-[3px] rounded-full bg-current ${playing ? 'eq-bar' : ''}`}
          style={{ height: playing ? '100%' : '30%', animationDelay: `${d}s` }}
        />
      ))}
    </span>
  );
}

export function Shell({ children }: { children: ReactNode }) {
  return <div className="relative min-h-[100dvh] w-full overflow-x-hidden"><div aria-hidden className="blob-bg pointer-events-none fixed inset-0 -z-10" />{children}</div>;
}

export function StateScreen({
  tone = 'neutral',
  kicker,
  title,
  body,
  children,
  testId,
}: {
  tone?: 'neutral' | 'warn' | 'error';
  kicker: string;
  title: string;
  body: ReactNode;
  children?: ReactNode;
  testId: string;
}) {
  const disc = tone === 'error' ? 'bg-destructive' : tone === 'warn' ? 'bg-accent' : 'bg-primary';
  return (
    <Shell>
      <div className="mx-auto flex min-h-[100dvh] max-w-md flex-col px-5 py-6" data-testid={testId}>
        <Wordmark />
        <div className="flex flex-1 flex-col justify-center py-10">
          <div className="wobble relative mb-8 h-36 w-36">
            <div className="absolute inset-0 rounded-full border-2 border-foreground bg-foreground" style={{ background: 'repeating-radial-gradient(circle, hsl(var(--foreground)) 0 3px, hsl(var(--primary) / .55) 3px 5px)' }} />
            <div className={`absolute inset-[34%] rounded-full border-2 border-foreground ${disc}`} />
            <div className="absolute inset-[47%] rounded-full bg-background" />
          </div>
          <p className="font-mono text-xs uppercase tracking-[0.2em] text-muted-foreground">{kicker}</p>
          <h1 className="mt-2 font-display text-4xl font-extrabold leading-[0.95] sm:text-5xl">{title}</h1>
          <div className="mt-4 text-base text-muted-foreground">{body}</div>
          {children && <div className="mt-8 space-y-3">{children}</div>}
        </div>
      </div>
    </Shell>
  );
}
