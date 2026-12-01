import { render, screen, waitFor, act } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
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

        render(
            <MemoryRouter>
                <DashboardPage />
            </MemoryRouter>,
        );

        await waitFor(() => expect(screen.getByText('PC-01')).toBeInTheDocument());
        expect(screen.getAllByText('18%').length).toBeGreaterThan(0);
        expect(screen.getAllByText('61%').length).toBeGreaterThan(0);
        expect(screen.getAllByText('LIVE').length).toBeGreaterThan(0);
        expect(screen.getByText('Idle: Not reported')).toBeInTheDocument();
    });

    it('shows fractional idle readings instead of rounding them to zero', async () => {
        getDevices.mockResolvedValue([
            {
                device_id: 'PC-01',
                pc_number: 'PC-01',
                device_name: 'Lab PC 01',
                lab_name: 'Lab A',
                lab_id: 'LAB-A',
                last_seen_at: null,
                state: 'ACTIVE',
                telemetry: null,
                activity: {
                    event_id: 'activity-1',
                    recorded_at: '2026-10-30T00:00:00Z',
                    idle_seconds: 0.4,
                },
                intelligence: {
                    explanation: 'Active user session: keyboard/mouse interaction within the last 0.4s.',
                },
            },
        ]);

        render(
            <MemoryRouter>
                <DashboardPage />
            </MemoryRouter>,
        );

        expect(await screen.findByText('Idle: 0.4 seconds')).toBeInTheDocument();
        expect(screen.getByText(/within the last 0\.4s/)).toBeInTheDocument();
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

        render(
            <MemoryRouter>
                <DashboardPage />
            </MemoryRouter>,
        );

        await waitFor(() => expect(screen.getByText('PC-01')).toBeInTheDocument());
        expect(screen.getAllByText('18%').length).toBeGreaterThan(0);
        expect(screen.getAllByText('10%').length).toBeGreaterThan(0);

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
        expect(screen.getAllByText('92%').length).toBeGreaterThan(0);
        expect(screen.getAllByText('85%').length).toBeGreaterThan(0);
        // PC-02 remains unchanged
        expect(screen.getAllByText('10%').length).toBeGreaterThan(0);
        expect(screen.getAllByText('20%').length).toBeGreaterThan(0);
    });

    it('shows an explicit error state when the backend is unavailable', async () => {
        getDevices.mockRejectedValue(new Error('Backend unavailable'));

        render(
            <MemoryRouter>
                <DashboardPage />
            </MemoryRouter>,
        );

        await waitFor(() => expect(screen.getByRole('heading', { name: 'Backend unavailable' })).toBeInTheDocument());
        expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument();
    });
});