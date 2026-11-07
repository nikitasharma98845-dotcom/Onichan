import { useCallback, useEffect, useRef, useState } from 'react';
import { useToast } from '@/hooks/use-toast';
import type { Listener, RoomState, Viewer } from '@/lib/room';
import { getRoomReference } from '@/lib/telegram';

export type Phase = 'connecting' | 'open' | 'reconnecting' | 'closed' | 'fatal';

const FATAL = [4401, 4403, 4404];

export function useRoomSocket(initData: string, wsPath: string) {
  const roomId = getRoomReference();
  const [phase, setPhase] = useState<Phase>('connecting');
  const [room, setRoom] = useState<RoomState | null>(null);
  const [viewer, setViewer] = useState<Viewer | null>(null);
  const [listeners, setListeners] = useState<Listener[]>([]);
  const [fatal, setFatal] = useState<{ code: number; message: string } | null>(null);
  const [lastError, setLastError] = useState<{ code: string; message: string } | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [nonce, setNonce] = useState(0);
  const [rtt, setRtt] = useState<number | null>(null);

  const wsRef = useRef<WebSocket | null>(null);
  const offsetRef = useRef(0);
  const bestRtt = useRef(Infinity);
  const { toast } = useToast();
  const toastRef = useRef(toast);
  toastRef.current = toast;

  useEffect(() => {
    setRoom(null);
    setViewer(null);
    setListeners([]);
    setFatal(null);
    setLastError(null);
    setPhase('connecting');
    let stopped = false;
    let retries = 0;
    let reconnectTimer: ReturnType<typeof setTimeout> | undefined;
    let pingTimer: ReturnType<typeof setInterval> | undefined;
    let firstPing: ReturnType<typeof setTimeout> | undefined;
    const clearPings = () => {
      clearInterval(pingTimer);
      clearTimeout(firstPing);
    };

    const handle = (msg: Record<string, unknown>) => {
      switch (msg.type) {
        case 'state': {
          const s = msg as unknown as RoomState;
          if (bestRtt.current === Infinity && typeof s.server_now === 'number') {
            offsetRef.current = s.server_now - Date.now();
          }
          retries = 0;
          setAttempt(0);
          if (s.viewer) setViewer(s.viewer);
          setRoom(s);
          setLastError(null);
          break;
        }
        case 'listeners':
          setListeners((msg.listeners as Listener[]) ?? []);
          break;
        case 'pong': {
          const now = Date.now();
          const t0 = Number(msg.t0);
          const r = now - t0;
          if (Number.isFinite(r) && r >= 0) {
            setRtt(Math.round(r));
            if (r <= bestRtt.current * 1.5 || bestRtt.current === Infinity) {
              bestRtt.current = Math.min(bestRtt.current, r);
              offsetRef.current = Number(msg.server_now) + r / 2 - now;
            }
          }
          break;
        }
        case 'toast':
          toastRef.current({ description: String(msg.text ?? '') });
          break;
        case 'error': {
          const e = { code: String(msg.code ?? 'error'), message: String(msg.message ?? 'Something went wrong') };
          setLastError(e);
          toastRef.current({ title: 'Not quite', description: e.message, variant: 'destructive' });
          break;
        }
        case 'closed':
          stopped = true;
          setPhase('closed');
          setRoom(null);
          wsRef.current?.close(1000);
          break;
      }
    };

    const connect = () => {
      const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      bestRtt.current = Infinity;
      setRtt(null);
      const ws = new WebSocket(`${proto}//${window.location.host}${wsPath}`);
      wsRef.current = ws;
      const ping = () => {
        if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: 'ping', t0: Date.now() }));
      };
      ws.onopen = () => {
        if (stopped || wsRef.current !== ws) return;
        ws.send(JSON.stringify({ type: 'join', initData, roomId }));
        setPhase('open');
        ping();
        firstPing = setTimeout(ping, 1200);
        pingTimer = setInterval(ping, 12000);
      };
      ws.onmessage = (ev) => {
        if (stopped || wsRef.current !== ws) return;
        try {
          handle(JSON.parse(ev.data));
        } catch {
          /* ignore malformed */
        }
      };
      ws.onclose = (ev) => {
        clearPings();
        if (wsRef.current === ws) wsRef.current = null;
        if (stopped) return;
        if (FATAL.includes(ev.code)) {
          stopped = true;
          setFatal({ code: ev.code, message: ev.reason });
          setPhase('fatal');
          return;
        }
        retries += 1;
        setAttempt(retries);
        setPhase('reconnecting');
        const delay = Math.min(15000, 800 * 2 ** (retries - 1)) + Math.random() * 400;
        reconnectTimer = setTimeout(connect, delay);
      };
    };

    connect();
    return () => {
      stopped = true;
      clearTimeout(reconnectTimer);
      clearPings();
      wsRef.current?.close(1000);
      wsRef.current = null;
    };
  }, [initData, wsPath, roomId, nonce]);

  const send = useCallback((payload: Record<string, unknown>) => {
    const ws = wsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) return false;
    ws.send(JSON.stringify(payload));
    return true;
  }, []);

  const retry = useCallback(() => {
    setFatal(null);
    setLastError(null);
    setRoom(null);
    setPhase('connecting');
    setNonce((n) => n + 1);
  }, []);

  const serverNow = useCallback(() => Date.now() + offsetRef.current, []);

  return { phase, room, viewer, listeners, fatal, lastError, attempt, rtt, send, retry, serverNow };
}
