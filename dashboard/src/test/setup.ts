import '@testing-library/jest-dom/vitest';

if (typeof globalThis.WebSocket === 'undefined') {
  class MockWebSocket {
    static readonly CONNECTING = 0;
    static readonly OPEN = 1;
    static readonly CLOSING = 2;
    static readonly CLOSED = 3;

    readonly CONNECTING = 0;
    readonly OPEN = 1;
    readonly CLOSING = 2;
    readonly CLOSED = 3;

    readyState = 1;
    url: string;
    onopen: (() => void) | null = null;
    onclose: (() => void) | null = null;
    onmessage: ((event: any) => void) | null = null;
    onerror: ((event: any) => void) | null = null;

    constructor(url: string) {
      this.url = url;
      setTimeout(() => {
        if (this.readyState === 1 && this.onopen) {
          this.onopen();
        }
      }, 0);
    }

    send(_data: any) {}
    close() {
      this.readyState = 3;
      if (this.onclose) {
        this.onclose();
      }
    }
  }

  // @ts-ignore
  globalThis.WebSocket = MockWebSocket;
}
