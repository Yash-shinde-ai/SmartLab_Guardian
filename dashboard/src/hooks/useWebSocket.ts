import { useEffect, useRef, useState } from 'react';
import type { ConnectionState, WSEvent } from '../types/events';
import { WebSocketService } from '../services/websocket';

export function useWebSocket(onEvent?: (event: WSEvent) => void, onAuthError?: () => void) {
  const [connectionStatus, setConnectionStatus] = useState<ConnectionState>('OFFLINE');
  const onEventRef = useRef(onEvent);
  const onAuthErrorRef = useRef(onAuthError);

  useEffect(() => {
    onEventRef.current = onEvent;
  }, [onEvent]);

  useEffect(() => {
    onAuthErrorRef.current = onAuthError;
  }, [onAuthError]);

  useEffect(() => {
    const wsService = new WebSocketService({
      onStatusChange: (status) => setConnectionStatus(status),
      onEvent: (event) => onEventRef.current?.(event),
      onAuthError: () => onAuthErrorRef.current?.(),
    });

    wsService.connect();

    return () => {
      wsService.disconnect();
    };
  }, []);

  return { connectionStatus };
}
