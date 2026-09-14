import { render, screen, waitFor, act } from '@testing-library/react';
import DashboardPage from './DashboardPage';
import type { WSEvent } from '../types/events';

const { getDevices } = vi.hoisted(() => ({ getDevices: vi.fn() }));

let capturedOnEvent: ((event: WSEvent) => void) | undefined;
let currentConnectionStatus = 'LIVE';

vi.mock('../services/api', () => ({
    ApiClient: { getDevices },
}));

vi.mock('../hooks/useWebSocket', () => ({
    useWebSocket: (onEvent?: (event: WSEvent) => void) => {
        capturedOnEvent = onEvent;
        return { connectionStatus: currentConnectionStatus };
    },
}));

describe('DashboardPage', () => {
    beforeEach(() => {
        currentConnectionStatus = 'LIVE';
        capturedOnEvent = undefined;
        getDevices.mockReset();
    });

    it('renders workstation data returned by the backend', async () => {
        getDevices.mockResolvedValue([
            {
                device_id: 'PC-01',
                pc_number: 'PC-01',
                device_name: 'Lab PC 01',
                lab_name: 'Lab A',
                lab_id: 'LAB-A',
                last_seen_at: null,
                state: 'ACTIVE',
                telemetry: {
                    event_id: 'telemetry-1',
                    collected_at: '2026-09-13T00:00:00Z',
                    cpu_percent: 18,
                    memory_percent: 61,
                    disk_percent: 40,
                    bytes_sent: 1,
                    bytes_received: 2,
                    uptime_seconds: 3,
                },
                activity: null,
            },
        ]);

        render(<DashboardPage />);

        await waitFor(() => expect(screen.getByText('PC-01')).toBeInTheDocument());
        expect(screen.getByText('18%')).toBeInTheDocument();
        expect(screen.getByText('61%')).toBeInTheDocument();
        expect(screen.getByText('LIVE')).toBeInTheDocument();
    });

    it('updates device telemetry in real-time when WebSocket event is received', async () => {
        getDevices.mockResolvedValue([
            {
                device_id: 'PC-01',
                pc_number: 'PC-01',
                device_name: 'Lab PC 01',
                lab_name: 'Lab A',
                lab_id: 'LAB-A',
                last_seen_at: null,
                state: 'ACTIVE',
                telemetry: {
                    event_id: 'telemetry-1',
                    collected_at: '2026-09-13T00:00:00Z',
                    cpu_percent: 18,
                    memory_percent: 61,
                    disk_percent: 40,
                    bytes_sent: 1,
                    bytes_received: 2,
                    uptime_seconds: 3,
                },
                activity: null,
            },
            {
                device_id: 'PC-02',
                pc_number: 'PC-02',
                device_name: 'Lab PC 02',
                lab_name: 'Lab A',
                lab_id: 'LAB-A',
                last_seen_at: null,
                state: 'ACTIVE',
                telemetry: {
                    event_id: 'telemetry-2',
                    collected_at: '2026-09-13T00:00:00Z',
                    cpu_percent: 10,
                    memory_percent: 20,
                    disk_percent: 30,
                    bytes_sent: 1,
                    bytes_received: 2,
                    uptime_seconds: 3,
                },
                activity: null,
            },
        ]);

        render(<DashboardPage />);

        await waitFor(() => expect(screen.getByText('PC-01')).toBeInTheDocument());
        expect(screen.getByText('18%')).toBeInTheDocument();
        expect(screen.getByText('10%')).toBeInTheDocument();

        // Simulate WebSocket event for PC-01 only
        act(() => {
            capturedOnEvent?.({
                type: 'telemetry.updated',
                timestamp: new Date().toISOString(),
                device_id: 'PC-01',
                data: {
                    telemetry: {
                        event_id: 'telemetry-updated',
                        collected_at: new Date().toISOString(),
                        cpu_percent: 92,
                        memory_percent: 85,
                        disk_percent: 40,
                        bytes_sent: 100,
                        bytes_received: 200,
                        uptime_seconds: 1000,
                    },
                },
            });
        });

        // PC-01 values should have updated
        expect(screen.getByText('92%')).toBeInTheDocument();
        expect(screen.getByText('85%')).toBeInTheDocument();
        // PC-02 remains unchanged
        expect(screen.getByText('10%')).toBeInTheDocument();
        expect(screen.getByText('20%')).toBeInTheDocument();
    });

    it('shows an explicit error state when the backend is unavailable', async () => {
        getDevices.mockRejectedValue(new Error('Backend unavailable'));

        render(<DashboardPage />);

        await waitFor(() => expect(screen.getByRole('heading', { name: 'Backend unavailable' })).toBeInTheDocument());
        expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument();
    });
});