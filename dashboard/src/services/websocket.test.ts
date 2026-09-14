import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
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

  it('starts in OFFLINE status and transitions to LIVE using Sec-WebSocket-Protocol credential', () => {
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
    expect(mockWs.protocols).toEqual(['mock_token_abc']);

    mockWs.simulateOpen();
    expect(service.getStatus()).toBe('LIVE');
    expect(statusChanges).toContain('LIVE');
  });

  it('supports documented query parameter token fallback when enabled', () => {
    const service = new WebSocketService({
      useQueryFallback: true,
    });

    service.connect();
    const mockWs = MockWebSocket.instances[0];
    expect(mockWs).toBeDefined();
    expect(mockWs.url).toContain('token=mock_token_abc');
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
});
