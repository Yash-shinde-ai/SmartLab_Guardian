import { render, screen, waitFor, act } from '@testing-library/react';
import Computers from './Computers';
import type { WSEvent } from '../types/events';

const { getDevices } = vi.hoisted(() => ({ getDevices: vi.fn() }));

let capturedOnEvent: ((event: WSEvent) => void) | undefined;

vi.mock('../services/api', () => ({ ApiClient: { getDevices } }));
vi.mock('../hooks/useWebSocket', () => ({
    useWebSocket: (onEvent?: (event: WSEvent) => void) => {
        capturedOnEvent = onEvent;
        return { connectionStatus: 'LIVE' };
    },
}));

describe('Computers', () => {
    beforeEach(() => {
        capturedOnEvent = undefined;
        getDevices.mockReset();
    });

    it('renders devices returned by the backend', async () => {
        getDevices.mockResolvedValue([{
            device_id: 'device-1',
            pc_number: 'PC-01',
            device_name: 'Lab PC 01',
            lab_name: 'Lab A',
            lab_id: 'LAB-A',
            last_seen_at: null,
            state: 'ACTIVE',
            telemetry: {
                event_id: 't1',
                collected_at: '2026-09-15T00:00:00Z',
                cpu_percent: 22,
                memory_percent: 48,
                disk_percent: 60,
                bytes_sent: 1,
                bytes_received: 2,
                uptime_seconds: 3,
            },
            activity: {
                event_id: 'a1',
                recorded_at: '2026-09-15T00:00:00Z',
                idle_seconds: 0.4,
            },
        }]);
        render(<Computers />);
        await waitFor(() => expect(screen.getByText('PC-01')).toBeInTheDocument());
        expect(screen.getByText('22%')).toBeInTheDocument();
        expect(screen.getByText(/Idle: 0\.4 seconds/)).toBeInTheDocument();
        expect(screen.getByText(/Presence: UNKNOWN/)).toBeInTheDocument();
    });

    it('shows an empty state when no devices are registered', async () => {
        getDevices.mockResolvedValue([]);
        render(<Computers />);
        await waitFor(() => expect(screen.getByText('No matching workstations')).toBeInTheDocument());
    });

    it('distinguishes stale metrics and displays UNKNOWN presence when offline', async () => {
        getDevices.mockResolvedValue([{
            device_id: 'device-offline',
            pc_number: 'PC-02',
            device_name: 'Lab PC 02',
            lab_name: 'Lab A',
            lab_id: 'LAB-A',
            last_seen_at: '2026-11-01T10:00:00Z',
            state: 'OFFLINE',
            telemetry: {
                event_id: 't2',
                collected_at: '2026-11-01T10:00:00Z',
                cpu_percent: 40,
                memory_percent: 50,
                disk_percent: 36,
                bytes_sent: 1,
                bytes_received: 2,
                uptime_seconds: 3,
                is_stale: true,
            },
            activity: {
                event_id: 'a2',
                recorded_at: '2026-11-01T10:00:00Z',
                idle_seconds: null,
            },
            intelligence: {
                state: 'OFFLINE',
                decision: 'NO_ACTION',
                reason: 'OFFLINE_TIMEOUT',
                explanation: 'Workstation is offline (no contact for >60s).',
                presence: 'UNKNOWN',
            },
        }]);
        render(<Computers />);
        await waitFor(() => expect(screen.getByText('PC-02')).toBeInTheDocument());
        // Stale CPU/RAM/Disk metrics must be explicitly distinguished
        expect(screen.getByText('40% (stale)')).toBeInTheDocument();
        expect(screen.getByText('50% (stale)')).toBeInTheDocument();
        expect(screen.getByText('36% (stale)')).toBeInTheDocument();
        // Idle time must show as Unavailable when offline
        expect(screen.getByText(/Idle: Unavailable/)).toBeInTheDocument();
        // Presence must report UNKNOWN
        expect(screen.getByText('Presence: UNKNOWN')).toBeInTheDocument();
    });

    it('recovers from OFFLINE to ACTIVE when receiving a fresh heartbeat event', async () => {
        getDevices.mockResolvedValue([{
            device_id: 'device-rec',
            pc_number: 'PC-REC',
            device_name: 'Lab PC Recovery',
            lab_name: 'Lab A',
            lab_id: 'LAB-A',
            last_seen_at: '2026-11-01T10:00:00Z',
            state: 'OFFLINE',
            telemetry: {
                event_id: 't3',
                collected_at: '2026-11-01T10:00:00Z',
                cpu_percent: 40,
                memory_percent: 50,
                disk_percent: 36,
                bytes_sent: 1,
                bytes_received: 2,
                uptime_seconds: 3,
                is_stale: true,
            },
            activity: null,
        }]);
        render(<Computers />);
        await waitFor(() => expect(screen.getByText('PC-REC')).toBeInTheDocument());
        expect(screen.getByText('40% (stale)')).toBeInTheDocument();

        // Simulate incoming fresh telemetry heartbeat via WebSocket
        expect(capturedOnEvent).toBeDefined();
        act(() => {
            capturedOnEvent!({
                type: 'telemetry.updated',
                timestamp: new Date().toISOString(),
                device_id: 'device-rec',
                data: {
                    last_seen_at: new Date().toISOString(),
                    telemetry: {
                        event_id: 't4',
                        collected_at: new Date().toISOString(),
                        cpu_percent: 15,
                        memory_percent: 42,
                        disk_percent: 36,
                        bytes_sent: 10,
                        bytes_received: 20,
                        uptime_seconds: 300,
                        is_stale: false,
                    },
                },
            });
        });

        // Must now be active with fresh 15% metric
        expect(screen.getByText('15%')).toBeInTheDocument();
        expect(screen.queryByText('15% (stale)')).not.toBeInTheDocument();
    });
});
