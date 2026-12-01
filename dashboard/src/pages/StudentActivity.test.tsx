import { render, screen, waitFor } from '@testing-library/react';
import StudentActivity from './StudentActivity';

const { getDevices, getApplications } = vi.hoisted(() => ({ getDevices: vi.fn(), getApplications: vi.fn() }));

vi.mock('../services/api', () => ({ ApiClient: { getDevices, getApplications, getWebActivity: vi.fn(), getFileActivity: vi.fn() } }));

describe('StudentActivity', () => {
    beforeEach(() => {
        getDevices.mockReset();
        getApplications.mockReset();
    });

    it('loads real application activity for the selected device', async () => {
        getDevices.mockResolvedValue([{ device_id: 'device-1', pc_number: 'PC-01', device_name: 'Lab PC 01', lab_name: 'Lab A', lab_id: 'LAB-A', last_seen_at: null, state: 'ACTIVE', telemetry: null, activity: null }]);
        getApplications.mockResolvedValue([{ event_id: 'app-1', device_id: 'device-1', device_session_id: 'session-1', process_name: 'python.exe', started_at: '2026-09-15T10:00:00Z', ended_at: null, duration_seconds: 60 }]);
        render(<StudentActivity />);
        await waitFor(() => expect(screen.getByText('python.exe')).toBeInTheDocument());
        expect(screen.queryByText('Visual Studio Code')).not.toBeInTheDocument();
    });

    it('shows an honest empty state when no activity is reported', async () => {
        getDevices.mockResolvedValue([{ device_id: 'device-1', pc_number: 'PC-01', device_name: 'Lab PC 01', lab_name: 'Lab A', lab_id: 'LAB-A', last_seen_at: null, state: 'ACTIVE', telemetry: null, activity: null }]);
        getApplications.mockResolvedValue([]);
        render(<StudentActivity />);
        await waitFor(() => expect(screen.getByText(/No applications reported/)).toBeInTheDocument());
    });
});
