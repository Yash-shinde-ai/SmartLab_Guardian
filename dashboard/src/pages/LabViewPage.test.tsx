import { render, screen, waitFor } from '@testing-library/react';
import LabViewPage from './LabViewPage';

const { getDevices, getLabs } = vi.hoisted(() => ({
    getDevices: vi.fn(),
    getLabs: vi.fn(),
}));

vi.mock('../services/api', () => ({
    ApiClient: { getDevices, getLabs },
}));

vi.mock('../hooks/useWebSocket', () => ({
    useWebSocket: () => ({ connectionStatus: 'LIVE' }),
}));

describe('LabViewPage', () => {
    beforeEach(() => {
        getDevices.mockReset();
        getLabs.mockReset();
    });

    it('renders real backend workstation metrics for PC-01', async () => {
        getDevices.mockResolvedValue([
            {
                device_id: 'PC-01',
                pc_number: 'PC-01',
                device_name: 'DESKTOP-LPBA96T',
                lab_name: 'LAB-01',
                lab_id: 'LAB-01',
                last_seen_at: '2026-10-30T14:58:41.598348+00:00',
                state: 'ACTIVE',
                telemetry: {
                    event_id: 'telem-1',
                    collected_at: '2026-10-30T14:58:41.598348+00:00',
                    cpu_percent: 24,
                    memory_percent: 49,
                    disk_percent: 36,
                    bytes_sent: 1000,
                    bytes_received: 2000,
                    uptime_seconds: 94000,
                },
                activity: {
                    event_id: 'act-1',
                    recorded_at: '2026-10-30T14:58:41.598348+00:00',
                    idle_seconds: 12.345,
                },
            },
        ]);
        getLabs.mockResolvedValue([
            {
                lab_id: 'LAB-01',
                name: 'LAB-01',
                description: 'Main Computer Lab',
                total_devices: 1,
                online_devices: 1,
            },
        ]);

        render(<LabViewPage />);

        await waitFor(() => expect(screen.getByText('PC-01')).toBeInTheDocument());
        expect(screen.getByText('24%')).toBeInTheDocument();
        expect(screen.getByText('49%')).toBeInTheDocument();
        expect(screen.getByText('36%')).toBeInTheDocument();
        expect(screen.getAllByText('LAB-01').length).toBeGreaterThan(0);
        expect(screen.getByText(/Idle 12\.345 seconds/)).toBeInTheDocument();
        // Energy saved must honestly remain Unavailable
        expect(screen.getByText('Energy Saved Today')).toBeInTheDocument();
        expect(screen.getByText('Calculation engine unavailable')).toBeInTheDocument();
    });

    it('shows honest empty state when no workstations exist', async () => {
        getDevices.mockResolvedValue([]);
        getLabs.mockResolvedValue([]);

        render(<LabViewPage />);

        await waitFor(() => expect(screen.getByText('No workstations registered')).toBeInTheDocument());
    });

    it('shows error state when backend request fails', async () => {
        getDevices.mockRejectedValue(new Error('Network error'));
        getLabs.mockResolvedValue([]);

        render(<LabViewPage />);

        await waitFor(() => expect(screen.getByText('Unable to load workstations')).toBeInTheDocument());
    });
});
