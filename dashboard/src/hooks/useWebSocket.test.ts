import { renderHook, act } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { ADMIN_SESSION_EXPIRED_EVENT } from '../services/api';
import { useWebSocket } from './useWebSocket';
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

  constructor(url: string, protocols?: string | string[]) {
    this.url = url;
    this.protocols = protocols;
    MockWebSocket.instances.push(this);
  }

  close() {
    this.readyState = WebSocket.CLOSED;
    this.onclose?.();
  }

  send(_data: string) {
    // mock send implementation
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

describe('useWebSocket hook', () => {
  let originalWebSocket: any;

  beforeEach(() => {
    MockWebSocket.instances = [];
    originalWebSocket = globalThis.WebSocket;
    globalThis.WebSocket = MockWebSocket as any;
    localStorage.setItem('access_token', 'test-hook-token');
  });

  afterEach(() => {
    globalThis.WebSocket = originalWebSocket;
    localStorage.clear();
    vi.clearAllTimers();
  });

  it('initializes connection and transitions to LIVE on open', () => {
    const onEvent = vi.fn();
    const { result } = renderHook(() => useWebSocket(onEvent));

    expect(result.current.connectionStatus).toBe('CONNECTING');
    expect(MockWebSocket.instances.length).toBe(1);

    act(() => {
      MockWebSocket.instances[0].simulateOpen();
    });

    expect(result.current.connectionStatus).toBe('LIVE');
  });

  it('forwards received events to the onEvent callback', () => {
    const onEvent = vi.fn();
    renderHook(() => useWebSocket(onEvent));

    act(() => {
      MockWebSocket.instances[0].simulateOpen();
    });

    const event: WSEvent = {
      type: 'telemetry.updated',
      timestamp: new Date().toISOString(),
      device_id: 'PC-10',
      data: { telemetry: { cpu_percent: 55 } as any },
    };

    act(() => {
      MockWebSocket.instances[0].simulateMessage(event);
    });

    expect(onEvent).toHaveBeenCalledWith(event);
  });

  it('disconnects and cleans up socket on unmount', () => {
    const onEvent = vi.fn();
    const { unmount } = renderHook(() => useWebSocket(onEvent));

    expect(MockWebSocket.instances.length).toBe(1);
    const mockWs = MockWebSocket.instances[0];

    act(() => {
      mockWs.simulateOpen();
    });

    const closeSpy = vi.spyOn(mockWs, 'close');
    unmount();

    expect(closeSpy).toHaveBeenCalled();
  });

  it('forwards onAuthError and dispatches session expiry event on policy close 1008', () => {
    const onEvent = vi.fn();
    const onAuthError = vi.fn();
    const expiredListener = vi.fn();
    window.addEventListener(ADMIN_SESSION_EXPIRED_EVENT, expiredListener);

    try {
      const { result } = renderHook(() => useWebSocket(onEvent, onAuthError));
      const mockWs = MockWebSocket.instances[0];
      act(() => {
        mockWs.simulateOpen();
      });
      expect(result.current.connectionStatus).toBe('LIVE');

      act(() => {
        mockWs.readyState = WebSocket.CLOSED;
        (mockWs.onclose as any)?.({ code: 1008 });
      });

      expect(result.current.connectionStatus).toBe('OFFLINE');
      expect(localStorage.getItem('access_token')).toBeNull();
      expect(onAuthError).toHaveBeenCalledTimes(1);
      expect(expiredListener).toHaveBeenCalledTimes(1);
    } finally {
      window.removeEventListener(ADMIN_SESSION_EXPIRED_EVENT, expiredListener);
    }
  });

  it('invokes onAuthError cleanly when stored expires_at has elapsed on mount', () => {
    localStorage.setItem('expires_at', new Date(Date.now() - 60_000).toISOString());
    const onEvent = vi.fn();
    const onAuthError = vi.fn();
    const expiredListener = vi.fn();
    window.addEventListener(ADMIN_SESSION_EXPIRED_EVENT, expiredListener);

    try {
      const { result } = renderHook(() => useWebSocket(onEvent, onAuthError));
      expect(MockWebSocket.instances).toHaveLength(0);
      expect(result.current.connectionStatus).toBe('OFFLINE');
      expect(localStorage.getItem('access_token')).toBeNull();
      expect(onAuthError).toHaveBeenCalledTimes(1);
      expect(expiredListener).toHaveBeenCalledTimes(1);
    } finally {
      window.removeEventListener(ADMIN_SESSION_EXPIRED_EVENT, expiredListener);
    }
  });
});
