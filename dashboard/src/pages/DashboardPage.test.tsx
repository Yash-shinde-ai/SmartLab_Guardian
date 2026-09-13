import { render, screen, waitFor } from '@testing-library/react';
import DashboardPage from './DashboardPage';

const { getDevices } = vi.hoisted(() => ({ getDevices: vi.fn() }));

vi.mock('../services/api', () => ({
    ApiClient: { getDevices },
}));

describe('DashboardPage', () => {
    afterEach(() => {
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

        await waitFor(() => expect(getDevices).toHaveBeenCalled());
        await waitFor(() => expect(screen.getByText('PC-01')).toBeInTheDocument());
        expect(screen.getByText('18%')).toBeInTheDocument();
        expect(screen.getByText('61%')).toBeInTheDocument();
        expect(screen.queryByText('DEMO ENVIRONMENT')).not.toBeInTheDocument();
    });

    it('shows an explicit error state when the backend is unavailable', async () => {
        getDevices.mockRejectedValue(new Error('Backend unavailable'));

        render(<DashboardPage />);

        await waitFor(() => expect(getDevices).toHaveBeenCalled());
        await waitFor(() => expect(screen.getByRole('heading', { name: 'Backend unavailable' })).toBeInTheDocument());
        expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument();
    });
});