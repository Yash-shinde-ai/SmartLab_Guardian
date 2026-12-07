import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { ADMIN_SESSION_EXPIRED_EVENT } from './api';
import { WebSocketService } from './websocket';
import type { WSEvent } from '../types/events';

// Mock WebSocket class
class MockWebSocket {
  static instances: MockWebSocket[] = [];
  url: string;
  protocols?: string | string[];
  readyState: number = WebSocket.CONNECTING;
  onopen: (() => void) | null = null;
  onclose: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  sentData: string[] = [];

  constructor(url: string, protocols?: string | string[]) {
    this.url = url;
    this.protocols = protocols;
    MockWebSocket.instances.push(this);
  }

  send(data: string) {
    this.sentData.push(data);
  }

  close() {
    this.readyState = WebSocket.CLOSED;
    this.onclose?.();
  }

  simulateOpen() {
    this.readyState = WebSocket.OPEN;
    this.onopen?.();
  }

  simulateMessage(data: any) {
    const payload = typeof data === 'string' ? data : JSON.stringify(data);
    this.onmessage?.({ data: payload });
  }
}

describe('WebSocketService', () => {
  let originalWebSocket: any;

  beforeEach(() => {
    MockWebSocket.instances = [];
    originalWebSocket = globalThis.WebSocket;
    globalThis.WebSocket = MockWebSocket as any;
    localStorage.setItem('access_token', 'mock_token_abc');
  });

  afterEach(() => {
    globalThis.WebSocket = originalWebSocket;
    localStorage.clear();
    vi.clearAllTimers();
  });

  it('starts in OFFLINE status and transitions to LIVE using Sec-WebSocket-Protocol bearer subprotocol', () => {
    const statusChanges: string[] = [];
    const service = new WebSocketService({
      onStatusChange: (status) => statusChanges.push(status),
    });

    expect(service.getStatus()).toBe('OFFLINE');

    service.connect();
    expect(statusChanges).toContain('CONNECTING');

    const mockWs = MockWebSocket.instances[0];
    expect(mockWs).toBeDefined();
    expect(mockWs.url).not.toContain('token=');
    expect(mockWs.url).toContain('snapshot=true');
    expect(mockWs.protocols).toEqual(['bearer.mock_token_abc']);

    mockWs.simulateOpen();
    expect(service.getStatus()).toBe('LIVE');
    expect(statusChanges).toContain('LIVE');
    expect(mockWs.sentData).toEqual([]);
  });

  it('never places authentication tokens in query parameters and handles policy close 1008', () => {
    localStorage.setItem('role', 'SUPER_ADMIN');
    localStorage.setItem('admin_id', 'admin-1');
    localStorage.setItem('expires_at', new Date(Date.now() + 60_000).toISOString());
    const onAuthError = vi.fn();
    const expiredListener = vi.fn();
    window.addEventListener(ADMIN_SESSION_EXPIRED_EVENT, expiredListener);
    const service = new WebSocketService({
      onAuthError,
    });

    try {
      service.connect();
      const mockWs = MockWebSocket.instances[0];
      expect(mockWs).toBeDefined();
      expect(mockWs.url).not.toContain('token=');
      mockWs.simulateOpen();

      // Server terminates socket for expired/revoked session (code 1008)
      mockWs.readyState = WebSocket.CLOSED;
      (mockWs.onclose as any)?.({ code: 1008 });

      expect(service.getStatus()).toBe('OFFLINE');
      expect(localStorage.getItem('access_token')).toBeNull();
      expect(localStorage.getItem('role')).toBeNull();
      expect(localStorage.getItem('admin_id')).toBeNull();
      expect(localStorage.getItem('expires_at')).toBeNull();
      expect(onAuthError).toHaveBeenCalledTimes(1);
      expect(expiredListener).toHaveBeenCalledTimes(1);
    } finally {
      window.removeEventListener(ADMIN_SESSION_EXPIRED_EVENT, expiredListener);
    }
  });

  it('refuses to connect and clears storage when local session expires_at has elapsed', () => {
    localStorage.setItem('role', 'LAB_ADMIN');
    localStorage.setItem('expires_at', new Date(Date.now() - 60_000).toISOString());
    const onAuthError = vi.fn();
    const expiredListener = vi.fn();
    window.addEventListener(ADMIN_SESSION_EXPIRED_EVENT, expiredListener);
    const service = new WebSocketService({ onAuthError });

    try {
      service.connect();

      expect(MockWebSocket.instances.length).toBe(0);
      expect(service.getStatus()).toBe('OFFLINE');
      expect(localStorage.getItem('access_token')).toBeNull();
      expect(localStorage.getItem('role')).toBeNull();
      expect(onAuthError).toHaveBeenCalledTimes(1);
      expect(expiredListener).toHaveBeenCalledTimes(1);
    } finally {
      window.removeEventListener(ADMIN_SESSION_EXPIRED_EVENT, expiredListener);
    }
  });

  it('stays OFFLINE without triggering auth expiry callbacks when no token is stored', () => {
    localStorage.clear();
    const onAuthError = vi.fn();
    const expiredListener = vi.fn();
    window.addEventListener(ADMIN_SESSION_EXPIRED_EVENT, expiredListener);
    const service = new WebSocketService({ onAuthError });

    try {
      service.connect();
      expect(MockWebSocket.instances.length).toBe(0);
      expect(service.getStatus()).toBe('OFFLINE');
      expect(onAuthError).not.toHaveBeenCalled();
      expect(expiredListener).not.toHaveBeenCalled();
    } finally {
      window.removeEventListener(ADMIN_SESSION_EXPIRED_EVENT, expiredListener);
    }
  });

  it('dispatches parsed JSON events to onEvent callback', () => {
    const receivedEvents: WSEvent[] = [];
    const service = new WebSocketService({
      onEvent: (event) => receivedEvents.push(event),
    });

    service.connect();
    const mockWs = MockWebSocket.instances[0];
    mockWs.simulateOpen();

    const testEvent: WSEvent = {
      type: 'telemetry.updated',
      timestamp: new Date().toISOString(),
      device_id: 'PC-01',
      data: { telemetry: { cpu_percent: 45 } as any },
    };

    mockWs.simulateMessage(testEvent);

    expect(receivedEvents.length).toBe(1);
    expect(receivedEvents[0].type).toBe('telemetry.updated');
    expect(receivedEvents[0].device_id).toBe('PC-01');
    expect(receivedEvents[0].data.telemetry.cpu_percent).toBe(45);
  });

  it('gracefully ignores non-JSON frames', () => {
    const receivedEvents: WSEvent[] = [];
    const service = new WebSocketService({
      onEvent: (event) => receivedEvents.push(event),
    });

    service.connect();
    const mockWs = MockWebSocket.instances[0];
    mockWs.simulateOpen();

    mockWs.simulateMessage('pong');
    expect(receivedEvents.length).toBe(0);
  });

  it('cleans up and enters OFFLINE status on disconnect', () => {
    const service = new WebSocketService();
    service.connect();
    const mockWs = MockWebSocket.instances[0];
    mockWs.simulateOpen();

    service.disconnect();
    expect(service.getStatus()).toBe('OFFLINE');
  });

  it('reconnects with bearer.<token> after transient disconnect and stops if session expires during backoff', () => {
    vi.useFakeTimers();
    try {
      const expiresMs = Date.now() + 2_500;
      localStorage.setItem('expires_at', new Date(expiresMs).toISOString());
      const onAuthError = vi.fn();
      const service = new WebSocketService({
        initialBackoffMs: 1000,
        maxBackoffMs: 5000,
        onAuthError,
      });

      service.connect();
      expect(MockWebSocket.instances.length).toBe(1);
      const firstWs = MockWebSocket.instances[0];
      firstWs.simulateOpen();
      expect(service.getStatus()).toBe('LIVE');

      // Transient network close (non-1008) enters RECONNECTING and retries with bearer.<token>
      firstWs.readyState = WebSocket.CLOSED;
      (firstWs.onclose as any)?.({ code: 1006 });
      expect(service.getStatus()).toBe('RECONNECTING');

      vi.advanceTimersByTime(1000);
      expect(MockWebSocket.instances.length).toBe(2);
      const secondWs = MockWebSocket.instances[1];
      expect(secondWs.url).not.toContain('token=');
      expect(secondWs.protocols).toEqual(['bearer.mock_token_abc']);

      // Session expires during next 2000ms backoff window -> reconnect attempt aborts cleanly
      secondWs.readyState = WebSocket.CLOSED;
      (secondWs.onclose as any)?.({ code: 1006 });
      expect(service.getStatus()).toBe('RECONNECTING');

      vi.advanceTimersByTime(2000);
      expect(MockWebSocket.instances.length).toBe(2);
      expect(service.getStatus()).toBe('OFFLINE');
      expect(localStorage.getItem('access_token')).toBeNull();
      expect(onAuthError).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
    }
  });
});
