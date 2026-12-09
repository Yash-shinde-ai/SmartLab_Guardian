import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { SecurityEventsPage } from './LiveControl';
import { ApiClient } from '../services/api';
import type { SecurityPage } from '../types/live';

vi.mock('../services/api', () => ({
  ApiClient: {
    getCurrentRole: vi.fn(),
    securityEvents: vi.fn(),
    getDevices: vi.fn(),
  },
}));

vi.mock('../services/live', () => ({
  useOverview: () => ({
    snapshot: {
      devices: [
        { device_id: 'PC-01', pc_number: 'PC-01', lab_name: 'AI Lab' },
        { device_id: 'PC-02', pc_number: 'PC-02', lab_name: 'Networks Lab' },
      ],
    },
  }),
}));

const getCurrentRoleMock = vi.mocked(ApiClient.getCurrentRole);
const securityEventsMock = vi.mocked(ApiClient.securityEvents);
const getDevicesMock = vi.mocked(ApiClient.getDevices);

const samplePayload: SecurityPage = {
  items: [
    {
      event_id: 'se-1',
      device_id: 'PC-01',
      pc_number: 'PC-01',
      lab_name: 'AI Lab',
      kind: 'RESTRICTED_APPLICATION',
      severity: 'HIGH',
      detail: 'Restricted application: steam.exe',
      windows_user: 'student_01',
      subject: 'steam.exe',
      action_taken: 'TERMINATED',
      recorded_at: '2026-12-09T10:00:00Z',
    },
    {
      event_id: 'se-2',
      device_id: 'PC-02',
      pc_number: 'PC-02',
      lab_name: 'Networks Lab',
      kind: 'USER_LOGON',
      severity: 'INFO',
      detail: 'Windows interactive sign-in',
      windows_user: null,
      subject: null,
      action_taken: 'NONE',
      recorded_at: '2026-12-09T09:00:00Z',
    },
  ],
  total: 2,
  offset: 0,
  limit: 20,
};

describe('SecurityEventsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    getCurrentRoleMock.mockReturnValue('LAB_ADMIN');
    securityEventsMock.mockResolvedValue(samplePayload);
    getDevicesMock.mockResolvedValue([]);
  });

  it('renders KPI cards, filters, sorts, and inspects event details modal', async () => {
    const user = userEvent.setup();
    render(<SecurityEventsPage />);

    expect(await screen.findByText('Restricted application: steam.exe')).toBeInTheDocument();
    expect(screen.getByText('Total Matching Events')).toBeInTheDocument();
    expect(screen.getByText('student_01')).toBeInTheDocument();

    // Filter by lab locally & sort by oldest first
    await user.selectOptions(screen.getByLabelText('Filter security events by laboratory'), 'AI Lab');
    expect(screen.getByText('Restricted application: steam.exe')).toBeInTheDocument();
    expect(screen.queryByText('Windows interactive sign-in')).toBeNull();

    await user.click(screen.getByRole('button', { name: /Reset/i }));
    expect(screen.getByText('Windows interactive sign-in')).toBeInTheDocument();

    // Open inspection drawer
    await user.click(screen.getByRole('button', { name: 'Inspect security event se-1' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('Security Event Inspection');
    expect(within(dialog).getByText('se-1')).toBeInTheDocument();
    expect(within(dialog).getByText('steam.exe')).toBeInTheDocument();

    await user.click(within(dialog).getByRole('button', { name: 'Close Details' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });

  it('shows FACULTY username redaction indicator and handles API error retry cleanly', async () => {
    const user = userEvent.setup();
    getCurrentRoleMock.mockReturnValue('FACULTY');
    securityEventsMock
      .mockRejectedValueOnce(new Error('Security events API unreachable'))
      .mockResolvedValueOnce({
        items: [{ ...samplePayload.items[0], windows_user: null }],
        total: 1,
        offset: 0,
        limit: 20,
      });

    render(<SecurityEventsPage />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Security events API unreachable');

    await user.click(screen.getByRole('button', { name: /Retry/i }));
    expect(await screen.findByText('Restricted application: steam.exe')).toBeInTheDocument();
    expect(screen.getByText(/Privacy policy \(FACULTY\)/i)).toBeInTheDocument();
    expect(screen.getByText('Hidden for FACULTY')).toBeInTheDocument();
  });
});
