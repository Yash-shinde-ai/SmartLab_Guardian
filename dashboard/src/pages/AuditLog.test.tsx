import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AuditLog } from './ConfigPages';

const { getAuditLogs } = vi.hoisted(() => ({
    getAuditLogs: vi.fn(),
}));

vi.mock('../services/api', () => ({
    ApiClient: {
        getAuditLogs,
    },
}));

describe('AuditLog page component', () => {
    beforeEach(() => {
        getAuditLogs.mockReset();
    });

    it('shows loading indicator while fetching logs', () => {
        getAuditLogs.mockReturnValue(new Promise(() => {}));
        render(<AuditLog />);

        expect(screen.getByTestId('table-loading')).toBeInTheDocument();
        expect(screen.getByText(/loading audit logs/i)).toBeInTheDocument();
    });

    it('renders audit log rows upon success', async () => {
        getAuditLogs.mockResolvedValue([
            {
                event_id: 101,
                admin_id: 'admin-uuid',
                admin_username: 'chief_admin',
                action: 'SCHEDULE_CREATED',
                resource_type: 'SCHEDULE',
                resource_id: 'SCH-01',
                lab_id: 'LAB-101',
                result: 'SUCCESS',
                details: {},
                recorded_at: '2026-10-31T18:00:00Z',
            },
        ]);

        render(<AuditLog />);

        await waitFor(() => expect(screen.queryByTestId('table-loading')).not.toBeInTheDocument());

        expect(screen.getByText('chief_admin')).toBeInTheDocument();
        expect(screen.getByText('SCHEDULE_CREATED')).toBeInTheDocument();
        expect(screen.getByText('SCHEDULE (SCH-01)')).toBeInTheDocument();
        expect(screen.getByText('LAB-101')).toBeInTheDocument();
        expect(screen.getByText('SUCCESS')).toBeInTheDocument();
        expect(screen.queryByRole('button', { name: /add new/i })).not.toBeInTheDocument();
    });

    it('displays empty state when audit log table is empty', async () => {
        getAuditLogs.mockResolvedValue([]);

        render(<AuditLog />);

        await waitFor(() => expect(screen.queryByTestId('table-loading')).not.toBeInTheDocument());

        expect(screen.getByTestId('table-empty')).toBeInTheDocument();
        expect(screen.getByText('No audit logs recorded.')).toBeInTheDocument();
    });

    it('shows error state and retries on failure', async () => {
        getAuditLogs.mockRejectedValueOnce(new Error('Permission denied'));

        render(<AuditLog />);

        await waitFor(() => expect(screen.getByTestId('table-error')).toBeInTheDocument());
        expect(screen.getByText('Permission denied')).toBeInTheDocument();

        getAuditLogs.mockResolvedValueOnce([
            {
                event_id: 1,
                admin_id: 'admin-uuid',
                admin_username: 'superadmin',
                action: 'POLICY_UPDATED',
                resource_type: 'POLICY',
                resource_id: 'POL-01',
                lab_id: null,
                result: 'SUCCESS',
                details: {},
                recorded_at: '2026-10-31T19:00:00Z',
            },
        ]);

        const retryBtn = screen.getByRole('button', { name: /retry/i });
        await userEvent.click(retryBtn);

        await waitFor(() => expect(screen.queryByTestId('table-error')).not.toBeInTheDocument());
        expect(screen.getByText('superadmin')).toBeInTheDocument();
        expect(screen.getByText('All Labs')).toBeInTheDocument();
    });
});
