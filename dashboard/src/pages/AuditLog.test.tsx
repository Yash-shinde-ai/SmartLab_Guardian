import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { AuditPage } from './LiveOperations';
import { ApiClient } from '../services/api';

vi.mock('../services/api', () => ({
  ApiClient: {
    auditEvents: vi.fn(),
  },
}));

const auditEventsMock = vi.mocked(ApiClient.auditEvents);

describe('AuditPage (LiveOperations)', () => {
  beforeEach(() => {
    auditEventsMock.mockReset();
  });

  it('shows waiting notice while fetching audit events', () => {
    auditEventsMock.mockReturnValue(new Promise(() => {}));
    render(
      <MemoryRouter>
        <AuditPage />
      </MemoryRouter>,
    );

    expect(screen.getByRole('status', { name: 'Loading' })).toBeInTheDocument();
  });

  it('renders authorization audit rows and forwards search queries', async () => {
    const user = userEvent.setup();
    auditEventsMock.mockResolvedValue({
      items: [
        {
          event_id: 'aud-1',
          actor: 'chief_admin',
          resource_type: 'SCHEDULE',
          resource_id: 'SCH-01',
          lab_id: 'LAB-101',
          result: 'ALLOWED',
          recorded_at: '2026-10-31T18:00:00Z',
        },
      ],
      total: 1,
      offset: 0,
      limit: 15,
    });

    render(
      <MemoryRouter>
        <AuditPage />
      </MemoryRouter>,
    );

    expect(await screen.findByText('chief_admin')).toBeInTheDocument();
    expect(screen.getByText('SCHEDULE: SCH-01')).toBeInTheDocument();
    expect(screen.getByText('LAB-101')).toBeInTheDocument();

    await user.type(screen.getByLabelText('Search audit records'), 'SCH-01');
    await user.click(screen.getByRole('button', { name: 'Search' }));

    await waitFor(() =>
      expect(auditEventsMock).toHaveBeenLastCalledWith('SCH-01', 0, 15, expect.anything()),
    );
  });

  it('displays empty and error states cleanly', async () => {
    auditEventsMock.mockResolvedValueOnce({ items: [], total: 0, offset: 0, limit: 15 });
    const { rerender } = render(
      <MemoryRouter>
        <AuditPage />
      </MemoryRouter>,
    );

    expect(await screen.findByText('No audit records match your search.')).toBeInTheDocument();

    auditEventsMock.mockRejectedValueOnce(new Error('Permission denied'));
    rerender(
      <MemoryRouter key="err">
        <AuditPage />
      </MemoryRouter>,
    );

    await userEvent.click(screen.getByRole('button', { name: 'Search' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Permission denied');
  });

  it('supports filtering by result and opening read-only audit record details', async () => {
    const user = userEvent.setup();
    auditEventsMock.mockResolvedValue({
      items: [
        {
          event_id: 'aud-allow',
          actor: 'chief_admin',
          resource_type: 'POLICY',
          resource_id: 'POL-01',
          lab_id: 'LAB-101',
          result: 'ALLOWED',
          recorded_at: '2026-12-09T10:00:00Z',
        },
        {
          event_id: 'aud-deny',
          actor: 'faculty_user',
          resource_type: 'OVERRIDE',
          resource_id: 'OVR-99',
          lab_id: 'LAB-101',
          result: 'DENIED',
          recorded_at: '2026-12-09T10:05:00Z',
        },
      ],
      total: 2,
      offset: 0,
      limit: 15,
    });

    render(
      <MemoryRouter>
        <AuditPage />
      </MemoryRouter>,
    );

    expect(await screen.findByText('POLICY: POL-01')).toBeInTheDocument();
    expect(screen.getByText('OVERRIDE: OVR-99')).toBeInTheDocument();
    expect(screen.getByText(/Read-only audit evidence/i)).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText('Filter by result'), 'DENIED');
    expect(screen.queryByText('POLICY: POL-01')).toBeNull();
    expect(screen.getByText('OVERRIDE: OVR-99')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Inspect audit record aud-deny' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('Authorization Audit Record');
    expect(dialog).toHaveTextContent('aud-deny');
    expect(dialog).toHaveTextContent('faculty_user');
  });
});
