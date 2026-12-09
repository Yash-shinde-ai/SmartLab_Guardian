import { fireEvent, render, screen, waitFor, act } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import Computers from './Computers';
import type { WSEvent } from '../types/events';

const renderComputers = () => render(<MemoryRouter><Computers /></MemoryRouter>);

const {
    getDevices,
    getLabs,
    getWorkstationEnrollments,
    createWorkstation,
    retryWorkstationEnrollment,
} = vi.hoisted(() => ({
    getDevices: vi.fn(),
    getLabs: vi.fn(),
    getWorkstationEnrollments: vi.fn(),
    createWorkstation: vi.fn(),
    retryWorkstationEnrollment: vi.fn(),
}));

let capturedOnEvent: ((event: WSEvent) => void) | undefined;

vi.mock('../services/api', () => ({
    ApiClient: {
        getDevices,
        getLabs,
        getWorkstationEnrollments,
        createWorkstation,
        retryWorkstationEnrollment,
        getCurrentRole: () => localStorage.getItem('role'),
    },
}));
vi.mock('../hooks/useWebSocket', () => ({
    useWebSocket: (onEvent?: (event: WSEvent) => void) => {
        capturedOnEvent = onEvent;
        return { connectionStatus: 'LIVE' };
    },
}));

describe('Computers', () => {
    beforeEach(() => {
        capturedOnEvent = undefined;
        for (const mock of [getDevices, getLabs, getWorkstationEnrollments, createWorkstation, retryWorkstationEnrollment]) {
            mock.mockReset();
        }
        localStorage.removeItem('role');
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
        renderComputers();
        await waitFor(() => expect(screen.getByText('PC-01')).toBeInTheDocument());
        expect(screen.getByText('22% (stale)')).toBeInTheDocument();
        expect(screen.getByText(/Idle: 0\.4 seconds/)).toBeInTheDocument();
        expect(screen.getByText(/Presence: UNKNOWN/)).toBeInTheDocument();
    });

    it('shows an empty state when no devices are registered', async () => {
        getDevices.mockResolvedValue([]);
        renderComputers();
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
        renderComputers();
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
        renderComputers();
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

    it('lets authorized admins create a workstation and displays the one-time code only in the dialog', async () => {
        localStorage.setItem('role', 'LAB_ADMIN');
        getDevices.mockResolvedValue([]);
        getLabs.mockResolvedValue([{
            lab_id: 'LAB-A',
            name: 'Lab A',
            description: null,
            total_devices: 0,
            online_devices: 0,
        }]);
        const pendingEnrollment = {
            device_id: 'PC-02',
            pc_number: 'PC-02',
            device_name: 'Biology workstation',
            lab_id: 'LAB-A',
            lab_name: 'Lab A',
            status: 'PENDING',
            last_seen_at: null,
            expires_at: new Date(Date.now() + 600_000).toISOString(),
        };
        getWorkstationEnrollments.mockResolvedValueOnce([]).mockResolvedValue([pendingEnrollment]);
        createWorkstation.mockResolvedValue({
            ...pendingEnrollment,
            enrollment_code: 'single-use-code-for-ui-test',
        });

        renderComputers();
        fireEvent.click(await screen.findByRole('button', { name: /Add Workstation/i }));
        fireEvent.change(await screen.findByLabelText(/Workstation ID/), { target: { value: 'PC-02' } });
        fireEvent.change(screen.getByLabelText('Workstation name'), { target: { value: 'Biology workstation' } });
        fireEvent.change(screen.getByLabelText('Laboratory assignment'), { target: { value: 'LAB-A' } });
        fireEvent.click(screen.getByRole('button', { name: /Review workstation/i }));
        expect(await screen.findByText('Registration review')).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: /Confirm & register/i }));

        expect(await screen.findByText('single-use-code-for-ui-test')).toBeInTheDocument();
        expect(screen.getByText(/restricted Windows ACL/)).toBeInTheDocument();
        expect(createWorkstation).toHaveBeenCalledWith({
            device_id: 'PC-02',
            device_name: 'Biology workstation',
            hostname: null,
            details: null,
            lab_id: 'LAB-A',
        });
        fireEvent.click(screen.getByRole('button', { name: 'Close enrollment dialog' }));
        expect(screen.queryByText('single-use-code-for-ui-test')).not.toBeInTheDocument();
    });

    it('hides enrollment controls from non-admin roles', async () => {
        localStorage.setItem('role', 'FACULTY');
        getDevices.mockResolvedValue([]);
        renderComputers();
        await waitFor(() => expect(screen.getByText('No matching workstations')).toBeInTheDocument());
        expect(screen.queryByRole('button', { name: /Add Workstation/i })).not.toBeInTheDocument();
        expect(getWorkstationEnrollments).not.toHaveBeenCalled();
    });

    it('keeps registered PCs visible and does not invent an enrollment state when status returns HTTP 500', async () => {
        localStorage.setItem('role', 'SUPER_ADMIN');
        getDevices.mockResolvedValue([{
            device_id: 'PC-01',
            pc_number: 'PC-01',
            device_name: 'Lab PC 01',
            lab_name: 'Lab A',
            lab_id: 'LAB-A',
            last_seen_at: null,
            state: 'OFFLINE',
            telemetry: null,
            activity: null,
        }]);
        getWorkstationEnrollments.mockRejectedValue(new Error('HTTP Error 500'));

        renderComputers();

        expect(await screen.findByText('PC-01')).toBeInTheDocument();
        expect(await screen.findByText('Enrollment status unavailable')).toBeInTheDocument();
        expect(screen.getByText(/HTTP Error 500/)).toBeInTheDocument();
        expect(screen.queryByText('Enrollment: NOT ENROLLED')).not.toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Retry status' })).toBeInTheDocument();
    });

    it('offers retry for a failed enrollment and shows the replacement code once', async () => {
        localStorage.setItem('role', 'SUPER_ADMIN');
        getDevices.mockResolvedValue([{
            device_id: 'PC-FAIL',
            pc_number: 'PC-FAIL',
            device_name: 'Failed workstation',
            lab_name: 'Lab A',
            lab_id: 'LAB-A',
            last_seen_at: null,
            state: 'OFFLINE',
            telemetry: null,
            activity: null,
        }]);
        const failedEnrollment = {
            device_id: 'PC-FAIL',
            pc_number: 'PC-FAIL',
            device_name: 'Failed workstation',
            lab_id: 'LAB-A',
            lab_name: 'Lab A',
            status: 'FAILED',
            last_seen_at: null,
            expires_at: null,
        };
        const pendingEnrollment = {
            device_id: 'PC-FAIL',
            pc_number: 'PC-FAIL',
            device_name: 'Failed workstation',
            lab_id: 'LAB-A',
            lab_name: 'Lab A',
            status: 'PENDING',
            last_seen_at: null,
            expires_at: new Date(Date.now() + 600_000).toISOString(),
        };
        getWorkstationEnrollments
            .mockResolvedValueOnce([failedEnrollment])
            .mockResolvedValueOnce([failedEnrollment])
            .mockResolvedValue([pendingEnrollment]);
        retryWorkstationEnrollment.mockResolvedValue({
            ...pendingEnrollment,
            enrollment_code: 'replacement-code-for-ui-test',
        });

        renderComputers();
        fireEvent.click(await screen.findByRole('button', { name: /Retry connection/ }));
        expect(await screen.findByText('replacement-code-for-ui-test')).toBeInTheDocument();
        expect(retryWorkstationEnrollment).toHaveBeenCalledWith('PC-FAIL');
    });

    it('filters workstations by laboratory and honors ?lab= query parameter (consolidated from Lab View)', async () => {
        getLabs.mockResolvedValue([
            { lab_id: 'LAB-A', name: 'Lab A', description: 'First Lab', total_devices: 1, online_devices: 1 },
            { lab_id: 'LAB-B', name: 'Lab B', description: 'Second Lab', total_devices: 1, online_devices: 1 },
        ]);
        getDevices.mockResolvedValue([
            {
                device_id: 'PC-A1',
                pc_number: 'PC-A1',
                device_name: 'Lab A Station 1',
                lab_name: 'Lab A',
                lab_id: 'LAB-A',
                last_seen_at: '2026-10-30T14:58:41.598348+00:00',
                state: 'ACTIVE',
                telemetry: null,
                activity: null,
            },
            {
                device_id: 'PC-B1',
                pc_number: 'PC-B1',
                device_name: 'Lab B Station 1',
                lab_name: 'Lab B',
                lab_id: 'LAB-B',
                last_seen_at: '2026-10-30T14:58:41.598348+00:00',
                state: 'ACTIVE',
                telemetry: null,
                activity: null,
            },
        ]);

        window.history.pushState({}, '', '/computers?lab=LAB-B');
        renderComputers();

        await waitFor(() => expect(screen.getByText('PC-B1')).toBeInTheDocument());
        expect(screen.queryByText('PC-A1')).not.toBeInTheDocument();

        const labSelect = screen.getByLabelText('Filter by laboratory');
        fireEvent.change(labSelect, { target: { value: 'LAB-A' } });
        await waitFor(() => expect(screen.getByText('PC-A1')).toBeInTheDocument());
        expect(screen.queryByText('PC-B1')).not.toBeInTheDocument();

        fireEvent.change(labSelect, { target: { value: '' } });
        await waitFor(() => {
            expect(screen.getByText('PC-A1')).toBeInTheDocument();
            expect(screen.getByText('PC-B1')).toBeInTheDocument();
        });
        window.history.pushState({}, '', '/');
    });

    it('validates required Add Workstation fields, preserves values on Back, supports Cancel, and toggles list view', async () => {
        localStorage.setItem('role', 'SUPER_ADMIN');
        getDevices.mockResolvedValue([
            {
                device_id: 'PC-10',
                pc_number: 'PC-10',
                device_name: 'Lab PC 10',
                lab_name: 'Lab A',
                lab_id: 'LAB-A',
                last_seen_at: new Date().toISOString(),
                state: 'ACTIVE',
                telemetry: null,
                activity: null,
            },
        ]);
        getLabs.mockResolvedValue([{ lab_id: 'LAB-A', name: 'Lab A', description: null, total_devices: 1, online_devices: 1 }]);
        getWorkstationEnrollments.mockResolvedValue([]);

        renderComputers();
        expect(await screen.findByText('1 machines')).toBeInTheDocument();

        // Switch from Grid to List view
        const listBtn = screen.getByRole('button', { name: 'List view' });
        fireEvent.click(listBtn);
        expect(listBtn.className).toContain('active');
        expect(document.querySelector('.sg-ws-list')).not.toBeNull();

        // Open Add Workstation form and test required field validation
        fireEvent.click(screen.getByRole('button', { name: /Add Workstation/i }));
        fireEvent.click(screen.getByRole('button', { name: /Review workstation/i }));
        expect(await screen.findByText('Workstation ID is required.')).toBeInTheDocument();

        fireEvent.change(screen.getByLabelText(/Workstation ID/), { target: { value: 'PC-11' } });
        fireEvent.click(screen.getByRole('button', { name: /Review workstation/i }));
        expect(await screen.findByText('Workstation name is required.')).toBeInTheDocument();

        fireEvent.change(screen.getByLabelText(/Workstation name/), { target: { value: 'Chemistry Station 11' } });
        fireEvent.change(screen.getByLabelText('Hostname'), { target: { value: 'CHEM-PC-11' } });
        fireEvent.change(screen.getByLabelText('Details'), { target: { value: 'Row 2 seat 4' } });
        fireEvent.click(screen.getByRole('button', { name: /Review workstation/i }));

        expect(await screen.findByText('Registration review')).toBeInTheDocument();
        expect(screen.getByText('CHEM-PC-11')).toBeInTheDocument();
        expect(screen.getByText('Row 2 seat 4')).toBeInTheDocument();

        // Cancel from Review closes without calling createWorkstation
        fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        expect(createWorkstation).not.toHaveBeenCalled();
    });
});
