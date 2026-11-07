type TgWebApp = {
  initData: string;
  initDataUnsafe?: { start_param?: string };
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
  // The fragment remains signed Telegram data, not a substitute identity.
  // The server verifies its signature even when the SDK is slow to initialize.
  return getWebApp()?.initData ||
    new URLSearchParams(window.location.hash.slice(1)).get('tgWebAppData') || '';
}

export function getRoomReference(): string | undefined {
  const url = new URL(window.location.href);
  const hash = new URLSearchParams(url.hash.slice(1));
  const signed = new URLSearchParams(getInitData());
  const explicitRoom = url.searchParams.get('room');
  const parameter = getWebApp()?.initDataUnsafe?.start_param ||
    url.searchParams.get('tgWebAppStartParam') ||
    hash.get('tgWebAppStartParam') || signed.get('start_param');
  const value = explicitRoom || (parameter?.startsWith('music_') ? parameter.slice(6) : parameter);
  // This is only a room selection. Signed identity + membership are mandatory.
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
