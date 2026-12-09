import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ShutdownPage } from './ShutdownPage';
import { ApiClient } from '../services/api';

const { mockUseSession } = vi.hoisted(() => ({
  mockUseSession: vi.fn(),
}));

vi.mock('../services/session', () => ({
  useSession: mockUseSession,
}));

const sampleLabs = [
  { lab_id: 'LAB-01', name: 'Systems Lab', description: null, total_devices: 2, online_devices: 2 },
];

const sampleDevices = [
  {
    device_id: 'PC-01',
    pc_number: 'PC-01',
    device_name: 'Station 01',
    lab_id: 'LAB-01',
    lab_name: 'Systems Lab',
    last_seen_at: '2026-12-09T10:00:00Z',
    state: 'IDLE',
    telemetry: null,
    activity: null,
  },
  {
    device_id: 'PC-02',
    pc_number: 'PC-02',
    device_name: 'Station 02',
    lab_id: 'LAB-01',
    lab_name: 'Systems Lab',
    last_seen_at: '2026-12-09T10:00:00Z',
    state: 'ACTIVE',
    telemetry: null,
    activity: null,
  },
];

const sampleShutdownEvents = [
  {
    event_id: 'sd-1',
    device_id: 'PC-01',
    device_session_id: 'sess-1111',
    candidate_at: '2026-12-09T09:50:00Z',
    warning_started_at: '2026-12-09T09:52:00Z',
    countdown_started_at: '2026-12-09T09:53:00Z',
    cancelled_at: null,
    executed_at: null,
    completed_at: null,
    status: 'COUNTDOWN',
    reason: 'IDLE_THRESHOLD_EXCEEDED',
    policy_id: 'pol-1',
    policy_version: 2,
    cancellation_reason: null,
    created_at: '2026-12-09T09:53:00Z',
  },
  {
    event_id: 'sd-2',
    device_id: 'PC-02',
    device_session_id: 'sess-2222',
    candidate_at: '2026-12-09T08:00:00Z',
    warning_started_at: null,
    countdown_started_at: null,
    cancelled_at: '2026-12-09T08:05:00Z',
    executed_at: null,
    completed_at: null,
    status: 'CANCELLED',
    reason: 'IDLE_THRESHOLD_EXCEEDED',
    policy_id: 'pol-1',
    policy_version: 2,
    cancellation_reason: 'Faculty resumed class',
    created_at: '2026-12-09T08:00:00Z',
  },
];

describe('ShutdownPage', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    mockUseSession.mockReturnValue({ admin_id: 'adm-1', username: 'admin', role: 'LAB_ADMIN' });
    vi.spyOn(ApiClient, 'shutdownEvents').mockResolvedValue(sampleShutdownEvents);
    vi.spyOn(ApiClient, 'getDevices').mockResolvedValue(sampleDevices);
    vi.spyOn(ApiClient, 'getLabs').mockResolvedValue(sampleLabs);
    vi.spyOn(ApiClient, 'getShutdownStatus').mockResolvedValue({
      device_id: 'PC-01',
      status: 'COUNTDOWN',
      remaining_seconds: 45,
    });
    vi.spyOn(ApiClient, 'getDeviceOverrides').mockImplementation(async (devId: string) =>
      devId === 'PC-02'
        ? [
            {
              override_id: 'ovr-1',
              device_id: 'PC-02',
              admin_session_id: 'adm-sess',
              reason: 'Ongoing batch',
              started_at: new Date(Date.now() - 60_000).toISOString(),
              expires_at: new Date(Date.now() + 3_600_000).toISOString(),
              status: 'ACTIVE',
            },
          ]
        : [],
    );
  });

  it('renders shutdown KPIs, countdown status, override badge, and event detail inspection', async () => {
    const user = userEvent.setup();
    render(<ShutdownPage />);

    expect(await screen.findByRole('heading', { level: 1, name: 'Shutdown' })).toBeInTheDocument();
    expect(await screen.findByText(/45s remaining/)).toBeInTheDocument();
    expect(screen.getByText('Keep-On Override Active')).toBeInTheDocument();
    expect(screen.getByText('Scheduled Countdown')).toBeInTheDocument();
    expect(screen.getByText('Protected by Override')).toBeInTheDocument();
    expect(screen.getByText('Cancelled Shutdowns')).toBeInTheDocument();

    const detailBtns = screen.getAllByRole('button', { name: /Details/i });
    await user.click(detailBtns[0]);
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('Shutdown Workflow Inspection');
    expect(dialog).toHaveTextContent('IDLE_THRESHOLD_EXCEEDED');
  });

  it('requires impact confirmation and cancellation reason to cancel active shutdown and surfaces backend errors', async () => {
    const user = userEvent.setup();
    const cancelSpy = vi
      .spyOn(ApiClient, 'cancelShutdown')
      .mockRejectedValueOnce(new Error('Shutdown no longer active'))
      .mockResolvedValueOnce({ status: 'CANCELLED' });

    render(<ShutdownPage />);
    const cancelBtn = await screen.findByRole('button', { name: /Cancel shutdown/i });
    await user.click(cancelBtn);

    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent(/Action Impact:/i);
    await user.type(within(dialog).getByLabelText(/Reason for cancelling PC-01/i), 'Student still coding');
    await user.click(within(dialog).getByRole('button', { name: /Confirm cancellation/i }));

    expect(await within(dialog).findByRole('alert')).toHaveTextContent('Shutdown no longer active');
    expect(cancelSpy).toHaveBeenCalledWith('PC-01', 'Student still coding');

    await user.click(within(dialog).getByRole('button', { name: /Confirm cancellation/i }));
    await waitFor(() => {
      expect(screen.getByRole('status')).toHaveTextContent(/Cancelled active shutdown workflow for workstation PC-01/i);
    });
  });

  it('enforces read-only mode for FACULTY role without rendering Cancel Shutdown controls', async () => {
    mockUseSession.mockReturnValue({ admin_id: 'fac-1', username: 'faculty', role: 'FACULTY' });
    render(<ShutdownPage />);

    expect(await screen.findByText(/Read-only view \(FACULTY\)/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Cancel shutdown/i })).toBeNull();
  });
});
