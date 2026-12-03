import type { ConnectionState, WSEvent } from '../types/events';

export type EventCallback = (event: WSEvent) => void;
export type StatusCallback = (status: ConnectionState) => void;

function clearStoredSession(): void {
  if (typeof localStorage === 'undefined') return;
  localStorage.removeItem('access_token');
  localStorage.removeItem('role');
  localStorage.removeItem('admin_id');
  localStorage.removeItem('expires_at');
}

function readStoredToken(): { token: string | null; expired: boolean } {
  if (typeof localStorage === 'undefined') {
    return { token: null, expired: false };
  }
  const token = localStorage.getItem('access_token');
  if (!token) {
    return { token: null, expired: false };
  }
  const expiresAt = localStorage.getItem('expires_at');
  if (expiresAt) {
    const expiresMs = Date.parse(expiresAt);
    if (!Number.isFinite(expiresMs) || expiresMs <= Date.now()) {
      clearStoredSession();
      return { token: null, expired: true };
    }
  }
  return { token, expired: false };
}

export interface WebSocketServiceOptions {
  url?: string;
  token?: string | null;
  onEvent?: EventCallback;
  onStatusChange?: StatusCallback;
  onAuthError?: () => void;
  initialBackoffMs?: number;
  maxBackoffMs?: number;
}

export class WebSocketService {
  private ws: WebSocket | null = null;
  private status: ConnectionState = 'OFFLINE';
  private backoffMs = 1000;
  private maxBackoffMs = 30000;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private isExplicitlyClosed = false;
  private onEvent?: EventCallback;
  private onStatusChange?: StatusCallback;
  private onAuthError?: () => void;
  private customUrl?: string;
  private token?: string | null;

  constructor(options: WebSocketServiceOptions = {}) {
    this.customUrl = options.url;
    this.token = options.token;
    this.onEvent = options.onEvent;
    this.onStatusChange = options.onStatusChange;
    this.onAuthError = options.onAuthError;
    this.backoffMs = options.initialBackoffMs ?? 1000;
    this.maxBackoffMs = options.maxBackoffMs ?? 30000;
  }

  public getStatus(): ConnectionState {
    return this.status;
  }

  private setStatus(newStatus: ConnectionState) {
    if (this.status !== newStatus) {
      this.status = newStatus;
      this.onStatusChange?.(newStatus);
    }
  }

  private getUrl(): string {
    if (this.customUrl) {
      return this.customUrl;
    }
    const configuredUrl = import.meta.env.VITE_WS_BASE_URL;
    if (configuredUrl) {
      return configuredUrl.includes('snapshot=')
        ? configuredUrl
        : `${configuredUrl}${configuredUrl.includes('?') ? '&' : '?'}snapshot=true`;
    }
    const isHttps = typeof window !== 'undefined' && window.location.protocol === 'https:';
    const host = typeof window !== 'undefined' && window.location.host ? window.location.host : 'localhost:8000';
    const protocol = isHttps ? 'wss:' : 'ws:';
    return `${protocol}//${host}/api/v1/ws?snapshot=true`;
  }

  public connect(): void {
    this.isExplicitlyClosed = false;
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }

    let token: string | null;
    let expired = false;
    if (this.token !== undefined) {
      token = this.token;
    } else {
      const stored = readStoredToken();
      token = stored.token;
      expired = stored.expired;
    }

    if (!token && !this.customUrl) {
      if (expired) {
        this.onAuthError?.();
        if (typeof window !== 'undefined' && window.location && window.location.pathname !== '/login') {
          window.location.href = '/login';
        }
      }
      this.setStatus('OFFLINE');
      return;
    }

    this.setStatus(this.status === 'OFFLINE' ? 'CONNECTING' : 'RECONNECTING');

    try {
      const url = this.getUrl();
      // Always transmit credentials via Sec-WebSocket-Protocol (never URL query parameters)
      if (!this.customUrl && token) {
        this.ws = new WebSocket(url, [`bearer.${token}`]);
      } else {
        this.ws = new WebSocket(url);
      }

      this.ws.onopen = () => {
        this.backoffMs = 1000;
        this.setStatus('LIVE');
      };

      this.ws.onmessage = (event) => {
        try {
          const parsed = JSON.parse(event.data);
          this.onEvent?.(parsed);
        } catch {
          // Non-JSON frames (e.g. heartbeat responses)
        }
      };

      this.ws.onerror = () => {
        // Handled via onclose
      };

      this.ws.onclose = (event?: { code?: number }) => {
        this.ws = null;
        if (event?.code === 1008) {
          this.isExplicitlyClosed = true;
          this.setStatus('OFFLINE');
          clearStoredSession();
          this.onAuthError?.();
          if (typeof window !== 'undefined' && window.location && window.location.pathname !== '/login') {
            window.location.href = '/login';
          }
          return;
        }
        if (!this.isExplicitlyClosed) {
          this.setStatus('RECONNECTING');
          this.scheduleReconnect();
        } else {
          this.setStatus('OFFLINE');
        }
      };
    } catch {
      this.scheduleReconnect();
    }
  }

  private scheduleReconnect(): void {
    if (this.isExplicitlyClosed) return;
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer);

    this.reconnectTimer = setTimeout(() => {
      this.backoffMs = Math.min(this.backoffMs * 2, this.maxBackoffMs);
      this.connect();
    }, this.backoffMs);
  }

  public disconnect(): void {
    this.isExplicitlyClosed = true;
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    if (this.ws) {
      this.ws.close();
      this.ws = null;
    }
    this.setStatus('OFFLINE');
  }

  public send(data: string | object): void {
    if (this.ws && typeof this.ws.send === 'function' && this.ws.readyState === WebSocket.OPEN) {
      const payload = typeof data === 'string' ? data : JSON.stringify(data);
      this.ws.send(payload);
    }
  }
}
