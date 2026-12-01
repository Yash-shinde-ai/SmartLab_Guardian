import type { ConnectionState, WSEvent } from '../types/events';

export type EventCallback = (event: WSEvent) => void;
export type StatusCallback = (status: ConnectionState) => void;

export interface WebSocketServiceOptions {
  url?: string;
  token?: string | null;
  useQueryFallback?: boolean;
  onEvent?: EventCallback;
  onStatusChange?: StatusCallback;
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
  private customUrl?: string;
  private token?: string | null;
  private useQueryFallback = false;

  constructor(options: WebSocketServiceOptions = {}) {
    this.customUrl = options.url;
    this.token = options.token;
    this.useQueryFallback = options.useQueryFallback ?? false;
    this.onEvent = options.onEvent;
    this.onStatusChange = options.onStatusChange;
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

  private getUrl(token: string | null): string {
    if (this.customUrl) {
      return this.customUrl;
    }
    const configuredUrl = import.meta.env.VITE_WS_BASE_URL;
    if (configuredUrl) {
      if (this.useQueryFallback && token) {
        return `${configuredUrl}?token=${encodeURIComponent(token)}`;
      }
      return configuredUrl;
    }
    const isHttps = typeof window !== 'undefined' && window.location.protocol === 'https:';
    const host = typeof window !== 'undefined' && window.location.host ? window.location.host : 'localhost:8000';
    const protocol = isHttps ? 'wss:' : 'ws:';
    const base = `${protocol}//${host}/api/v1/ws`;

    const baseWithSnapshot = base.includes('?') ? `${base}&snapshot=true` : `${base}?snapshot=true`;
    if (this.useQueryFallback && token) {
      return `${baseWithSnapshot}&token=${encodeURIComponent(token)}`;
    }
    return baseWithSnapshot;
  }

  public connect(): void {
    this.isExplicitlyClosed = false;
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }

    const token = this.token ?? (typeof localStorage !== 'undefined' ? localStorage.getItem('access_token') : null);
    if (!token && !this.customUrl) {
      this.setStatus('OFFLINE');
      return;
    }

    this.setStatus(this.status === 'OFFLINE' ? 'CONNECTING' : 'RECONNECTING');

    try {
      const url = this.getUrl(token);
      // Prefer Sec-WebSocket-Protocol for credential transmission
      if (!this.customUrl && !this.useQueryFallback && token) {
        this.ws = new WebSocket(url, [token]);
      } else {
        this.ws = new WebSocket(url);
      }

      this.ws.onopen = () => {
        this.backoffMs = 1000;
        this.setStatus('LIVE');
        this.send('snapshot');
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

      this.ws.onclose = () => {
        this.ws = null;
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
