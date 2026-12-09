import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import type { Overview } from '../types/live';
import { hasOperationalAccess } from '../utils/roles';
import { ApiClient } from './api';
import { useToken, useVerifiedSession } from './session';

type OverviewState = {
  snapshot: Overview | null;
  transport: 'connecting' | 'live' | 'polling' | 'stale';
  error: string;
};

type OverviewContextValue = OverviewState & {
  activate: () => void;
  refresh: () => void;
};

const OverviewContext = createContext<OverviewContextValue | null>(null);

export function useOverview(connectOnMount = true) {
  const state = useContext(OverviewContext);
  if (!state) throw new Error('Workstation overview provider is missing.');
  useEffect(() => {
    if (connectOnMount) state.activate();
  }, [connectOnMount, state]);
  return state;
}

function isOverview(value: unknown): value is Overview {
  if (!value || typeof value !== 'object') return false;
  const candidate = value as Partial<Overview>;
  return typeof candidate.generated_at === 'string' && Array.isArray(candidate.devices)
    && Array.isArray(candidate.labs) && Boolean(candidate.counts && candidate.health);
}

export function OverviewProvider({ children }: { children: ReactNode }) {
  const token = useToken();
  const verified = useVerifiedSession();
  const effectiveRole =
    verified?.role ?? (typeof ApiClient.getCurrentRole === 'function' ? ApiClient.getCurrentRole() : null);
  const canUseOverview = effectiveRole === null || hasOperationalAccess(effectiveRole);
  const [active, setActive] = useState(false);
  const [state, setState] = useState<OverviewState>({ snapshot: null, transport: 'connecting', error: '' });
  const activate = useCallback(() => setActive(true), []);
  const pollRef = useRef<(() => Promise<void>) | null>(null);
  const refresh = useCallback(() => {
    void pollRef.current?.();
  }, []);

  useEffect(() => {
    if (!token || !active || !canUseOverview) return;
    const requests = new AbortController();
    let socket: WebSocket | undefined;
    let initialRequest = false;
    let lastSocketMessage = 0;
    let receivedSnapshotAt = 0;
    let retryAt = 0;

    function update(snapshot: Overview, transport: 'live' | 'polling') {
      if (requests.signal.aborted) return;
      receivedSnapshotAt = Date.now();
      setState(current => ({
        snapshot: !current.snapshot || snapshot.generated_at >= current.snapshot.generated_at ? snapshot : current.snapshot,
        transport,
        error: '',
      }));
    }

    async function poll(force = false) {
      if (initialRequest) return;
      initialRequest = true;
      try {
        const snapshot = await ApiClient.overview(requests.signal);
        if (force || !lastSocketMessage) update(snapshot, lastSocketMessage ? 'live' : 'polling');
      } catch (cause) {
        if (!requests.signal.aborted && !lastSocketMessage) {
          setState(current => ({
            ...current, transport: 'stale',
            error: cause instanceof Error ? cause.message : 'Could not load the workstation overview.',
          }));
        }
      } finally {
        initialRequest = false;
      }
    }
    pollRef.current = () => poll(true);

    function connect() {
      if (requests.signal.aborted || socket || !token) return;
      let connection: WebSocket;
      try {
        connection = ApiClient.overviewSocket();
      } catch {
        retryAt = Date.now() + 10000;
        return;
      }
      socket = connection;
      const timer = window.setTimeout(() => connection.close(), 20000);
      connection.onopen = () => connection.send(JSON.stringify({ token }));
      connection.onmessage = (event: MessageEvent<string>) => {
        if (requests.signal.aborted) return;
        try {
          const overview: unknown = JSON.parse(event.data);
          if (!isOverview(overview)) return;
          window.clearTimeout(timer);
          lastSocketMessage = Date.now();
          update(overview, 'live');
        } catch {
          connection.close();
        }
      };
      connection.onclose = (event) => {
        window.clearTimeout(timer);
        socket = undefined;
        lastSocketMessage = 0;
        if (requests.signal.aborted) return;
        if (event.code === 1008 || event.code === 4401) {
          ApiClient.expireToken(token);
          return;
        }
        retryAt = Date.now() + 10000;
        void poll();
      };
    }

    void poll();
    connect();
    const interval = window.setInterval(() => {
      if (lastSocketMessage && Date.now() - lastSocketMessage > 20000) socket?.close();
      if (receivedSnapshotAt && Date.now() - receivedSnapshotAt > 20000) {
        setState(current => current.transport === 'stale' ? current : { ...current, transport: 'stale' });
      }
      if (!lastSocketMessage) void poll();
      if (!socket && Date.now() >= retryAt) connect();
    }, 5000);
    return () => {
      pollRef.current = null;
      requests.abort();
      window.clearInterval(interval);
      socket?.close();
    };
  }, [token, active, canUseOverview]);

  const value = useMemo(() => ({ ...state, activate, refresh }), [state, activate, refresh]);
  return <OverviewContext.Provider value={value}>{children}</OverviewContext.Provider>;
}
