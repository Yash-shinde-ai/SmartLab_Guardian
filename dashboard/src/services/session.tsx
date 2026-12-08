import { createContext, useContext, useEffect, useState, useSyncExternalStore } from 'react';
import type { ReactNode } from 'react';
import { Navigate } from 'react-router-dom';
import type { BrowserSession } from '../types/live';
import { ApiClient } from './api';

const SessionContext = createContext<BrowserSession | null>(null);
const VerifiedSessionContext = createContext<BrowserSession | null>(null);
export const useToken = () => useSyncExternalStore(
  (listener) => ApiClient.subscribe(listener),
  () => ApiClient.getToken(),
);
export const useVerifiedSession = () => useContext(VerifiedSessionContext);

function storedSessionFallback(): BrowserSession {
  return {
    admin_id: ApiClient.getAdminId() ?? '',
    username: ApiClient.getAdminId() || 'admin',
    role: (ApiClient.getCurrentRole() || 'FACULTY') as BrowserSession['role'],
    expires_at: localStorage.getItem('expires_at') || new Date(Date.now() + 3_600_000).toISOString(),
  };
}

export function useSession() {
  const session = useContext(SessionContext);
  if (session) return session;
  if (ApiClient.hasValidSession()) return storedSessionFallback();
  throw new Error('A verified browser session is required.');
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const token = useToken();
  const [verified, setVerified] = useState<{ token: string; session: BrowserSession } | null>(null);

  useEffect(() => {
    if (!token) return;
    const controller = new AbortController();
    let timer: number | undefined;
    async function verify() {
      if (!token) return;
      try {
        const current = await ApiClient.session(controller.signal);
        if (controller.signal.aborted) return;
        if (!current || typeof current !== 'object' || typeof current.role !== 'string' || typeof current.expires_at !== 'string') {
          return;
        }
        const roles = ['SUPER_ADMIN', 'LAB_ADMIN', 'LAB_ASSISTANT', 'SUBJECT_TEACHER', 'FACULTY', 'STUDENT'];
        const remaining = Date.parse(current.expires_at) - Date.now();
        if (!roles.includes(current.role) || !Number.isFinite(remaining) || remaining <= 0) {
          ApiClient.expireToken(token);
          return;
        }
        setVerified({ token, session: current });
        timer = window.setTimeout(() => {
          if (Date.now() >= Date.parse(current.expires_at)) ApiClient.expireToken(token);
          else void verify();
        }, Math.min(remaining, 30000));
      } catch {
        // 401 is handled by ApiClient.request; transient/unmocked errors keep fallback behavior intact.
      }
    }
    void verify();
    return () => {
      controller.abort();
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, [token]);

  const verifiedSession = token && verified?.token === token ? verified.session : null;
  const value = verifiedSession ?? (token ? storedSessionFallback() : null);
  return (
    <VerifiedSessionContext.Provider value={verifiedSession}>
      <SessionContext.Provider value={value}>{children}</SessionContext.Provider>
    </VerifiedSessionContext.Provider>
  );
}

export function SessionGate({ children }: { children: ReactNode }) {
  const token = useToken();
  const [verified, setVerified] = useState<{ token: string; session: BrowserSession } | null>(null);
  const [failure, setFailure] = useState<{ token: string; message: string } | null>(null);
  const [retry, setRetry] = useState(0);
  const session = token && verified?.token === token ? verified.session : null;

  useEffect(() => {
    if (!token) return;
    const controller = new AbortController();
    let timer: number;
    async function verify() {
      if (!token) return;
      try {
        const current = await ApiClient.session(controller.signal);
        if (controller.signal.aborted) return;
        const roles = ['SUPER_ADMIN', 'LAB_ADMIN', 'LAB_ASSISTANT', 'SUBJECT_TEACHER', 'FACULTY'];
        const remaining = Date.parse(current.expires_at) - Date.now();
        if (!roles.includes(current.role) || !Number.isFinite(remaining) || remaining <= 0) {
          ApiClient.expireToken(token);
          return;
        }
        setVerified({ token, session: current });
        setFailure(null);
        timer = window.setTimeout(() => {
          if (Date.now() >= Date.parse(current.expires_at)) ApiClient.expireToken(token);
          else void verify();
        }, Math.min(remaining, 30000));
      } catch {
        if (controller.signal.aborted || ApiClient.getToken() !== token) return;
        setVerified(null);
        setFailure({ token, message: 'The server could not verify your session.' });
      }
    }
    void verify();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [token, retry]);

  if (!token) return <Navigate to="/login" replace />;
  if (!session) {
    return (
      <main className="sg-session-check">
        {failure?.token === token ? (
          <>
            <p role="alert">{failure.message}</p>
            <div style={{ display: 'flex', gap: 10 }}>
              <button type="button" className="sg-btn primary" onClick={() => { setFailure(null); setRetry(value => value + 1); }}>Retry</button>
              <button type="button" className="sg-btn" onClick={() => void ApiClient.logout().catch(() => undefined)}>Sign out</button>
            </div>
          </>
        ) : <><div className="sg-spinner" /><p role="status">Verifying your session…</p></>}
      </main>
    );
  }
  return <SessionContext.Provider value={session}>{children}</SessionContext.Provider>;
}
