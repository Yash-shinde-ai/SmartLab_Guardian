import type { ConnectionState, WSEvent } from '../types/events';
import { ApiClient } from './api';

export type EventCallback = (event: WSEvent) => void;
export type StatusCallback = (status: ConnectionState) => void;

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

  private handleAuthFailure(): void {
    this.isExplicitlyClosed = true;
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    this.setStatus('OFFLINE');
    ApiClient.expireSession();
    this.onAuthError?.();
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
    const configuredApi = (import.meta.env.VITE_API_BASE_URL || '').trim();
    if (/^https?:\/\//i.test(configuredApi)) {
      const apiUrl = new URL(configuredApi);
      const protocol = apiUrl.protocol === 'https:' ? 'wss:' : 'ws:';
      return `${protocol}//${apiUrl.host}/api/v1/ws?snapshot=true`;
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

    // Capture raw token presence before ApiClient.getToken(), which clears expired storage.
    const hadStoredToken =
      this.token === undefined &&
      typeof localStorage !== 'undefined' &&
      Boolean(localStorage.getItem('access_token'));
    const token = this.token !== undefined ? this.token : ApiClient.getToken();
    if (!token && !this.customUrl) {
      if (hadStoredToken) {
        this.handleAuthFailure();
        return;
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
          this.handleAuthFailure();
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
