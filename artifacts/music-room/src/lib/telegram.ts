type TgWebApp = {
  initData: string;
  ready: () => void;
  expand: () => void;
  openTelegramLink?: (url: string) => void;
  openLink?: (url: string) => void;
  HapticFeedback?: { impactOccurred: (s: 'light' | 'medium' | 'heavy') => void; notificationOccurred: (t: 'success' | 'error' | 'warning') => void };
};

declare global {
  interface Window {
    Telegram?: { WebApp?: TgWebApp };
  }
}

export function getWebApp(): TgWebApp | null {
  return window.Telegram?.WebApp ?? null;
}

export function getInitData(): string {
  return getWebApp()?.initData ?? '';
}

export function getRoomReference(): string | undefined {
  const value = new URL(window.location.href).searchParams.get('room');
  return value && /^[A-Za-z0-9_-]{1,64}$/.test(value) ? value : undefined;
}

export function initTelegram() {
  const app = getWebApp();
  if (!app) return;
  try {
    app.ready();
    app.expand();
  } catch {
    /* not inside Telegram */
  }
}

export function haptic(kind: 'light' | 'medium' | 'success' | 'error' = 'light') {
  const h = getWebApp()?.HapticFeedback;
  if (!h) return;
  try {
    if (kind === 'success' || kind === 'error') h.notificationOccurred(kind);
    else h.impactOccurred(kind);
  } catch {
    /* ignore */
  }
}

export function openTgLink(url: string) {
  const app = getWebApp();
  if (app?.initData && app.openTelegramLink && url.startsWith('https://t.me/')) {
    app.openTelegramLink(url);
  } else {
    window.open(url, '_blank', 'noopener');
  }
}
