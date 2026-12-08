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
});
