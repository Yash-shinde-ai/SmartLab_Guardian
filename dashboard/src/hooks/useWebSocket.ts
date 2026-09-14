import { useEffect, useRef, useState } from 'react';
import type { ConnectionState, WSEvent } from '../types/events';
import { WebSocketService } from '../services/websocket';

export function useWebSocket(onEvent?: (event: WSEvent) => void) {
  const [connectionStatus, setConnectionStatus] = useState<ConnectionState>('OFFLINE');
  const onEventRef = useRef(onEvent);

  useEffect(() => {
    onEventRef.current = onEvent;
  }, [onEvent]);

  useEffect(() => {
    const wsService = new WebSocketService({
      onStatusChange: (status) => setConnectionStatus(status),
      onEvent: (event) => onEventRef.current?.(event),
    });

    wsService.connect();

    return () => {
      wsService.disconnect();
    };
  }, []);

  return { connectionStatus };
}
