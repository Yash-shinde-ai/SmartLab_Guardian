import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';
import type { WSEvent } from '../types/events';
import Computers from './Computers';

const renderComputers = () => render(<MemoryRouter><Computers /></MemoryRouter>);

const {
  getDevices,
  getLabs,
  getWorkstationEnrollments,
  createWorkstation,
  retryWorkstationEnrollment,
  revokeWorkstationToken,
  updateWorkstation,
  decommissionWorkstation,
  getCurrentRole,
  wsCallbacks,
} = vi.hoisted(() => ({
  getDevices: vi.fn(),
  getLabs: vi.fn(),
  getWorkstationEnrollments: vi.fn(),
  createWorkstation: vi.fn(),
  retryWorkstationEnrollment: vi.fn(),
  revokeWorkstationToken: vi.fn(),
  updateWorkstation: vi.fn(),
  decommissionWorkstation: vi.fn(),
  getCurrentRole: vi.fn(() => 'SUPER_ADMIN'),
  wsCallbacks: [] as Array<(event: WSEvent) => void>,
}));

vi.mock('../services/api', () => ({
  ApiClient: {
    getCurrentRole,
    getDevices,
    getLabs,
    getWorkstationEnrollments,
    createWorkstation,
    retryWorkstationEnrollment,
    revokeWorkstationToken,
    updateWorkstation,
    decommissionWorkstation,
  },
}));

vi.mock('../hooks/useWebSocket', () => ({
  useWebSocket: (onEvent?: (event: WSEvent) => void) => {
    if (onEvent && !wsCallbacks.includes(onEvent)) {
      wsCallbacks.push(onEvent);
    }
    return { connectionStatus: 'LIVE' as const };
  },
}));

describe('Workstations enrollment UX', () => {
  beforeEach(() => {
    localStorage.clear();
    wsCallbacks.length = 0;
    getCurrentRole.mockReturnValue('SUPER_ADMIN');
    getLabs.mockResolvedValue([{ lab_id: 'LAB-01', name: 'Main Lab' }]);
    for (const fn of [
      getDevices,
      getWorkstationEnrollments,
      createWorkstation,
      retryWorkstationEnrollment,
      revokeWorkstationToken,
      updateWorkstation,
      decommissionWorkstation,
    ]) {
      fn.mockReset();
    }
  });

  it('activates a NOT_ENROLLED device in one action and advances progress without retaining the code', async () => {
    getDevices.mockResolvedValue([
      {
        device_id: 'PC-01',
        pc_number: 'PC-01',
        device_name: 'Lab PC 01',
        lab_name: 'Main Lab',
        lab_id: 'LAB-01',
        last_seen_at: null,
        state: 'OFFLINE',
        telemetry: null,
        activity: null,
      },
    ]);
    const notEnrolled = {
        device_id: 'PC-01',
        pc_number: 'PC-01',
        device_name: 'Lab PC 01',
        lab_id: 'LAB-01',
        lab_name: 'Main Lab',
        status: 'NOT_ENROLLED',
        last_seen_at: null,
        expires_at: null,
      };
    const pending = {
      device_id: 'PC-01',
      pc_number: 'PC-01',
      device_name: 'Lab PC 01',
      lab_id: 'LAB-01',
      lab_name: 'Main Lab',
      status: 'PENDING',
      last_seen_at: null,
      expires_at: new Date(Date.now() + 600_000).toISOString(),
    };
    getWorkstationEnrollments
      .mockResolvedValueOnce([notEnrolled])
      .mockResolvedValueOnce([notEnrolled])
      .mockResolvedValue([pending]);
    retryWorkstationEnrollment.mockResolvedValue({
      ...pending,
      enrollment_code: 'one-time-enroll-code-pc01-secret',
    });

    renderComputers();

    expect(await screen.findByText('Enrollment: NOT ENROLLED')).toBeInTheDocument();
    const enrollBtn = screen.getByRole('button', { name: 'Activate / Connect' });
    expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument();

    fireEvent.click(enrollBtn);

    const dialog = await screen.findByRole('dialog');
    expect(await within(dialog).findByText('one-time-enroll-code-pc01-secret')).toBeInTheDocument();
    expect(retryWorkstationEnrollment).toHaveBeenCalledOnce();
    expect(within(dialog).getByLabelText('Enrollment progress')).toHaveTextContent('Registered');
    expect(within(dialog).getByLabelText('Enrollment progress')).toHaveTextContent('Code Issued');
    expect(within(dialog).getByLabelText('Enrollment progress')).toHaveTextContent('Credential Exchanged');
    expect(within(dialog).getByLabelText('Enrollment progress')).toHaveTextContent('Verified Active');

    act(() => {
      for (const cb of wsCallbacks) {
        cb({
          type: 'workstation.enrollment_updated',
          timestamp: '2026-12-05T17:00:00.001Z',
          device_id: 'PC-01',
          lab_id: 'LAB-01',
          data: {
            device_id: 'PC-01',
            pc_number: 'PC-01',
            device_name: 'Lab PC 01',
            lab_id: 'LAB-01',
            lab_name: 'Main Lab',
            status: 'ENROLLING',
            last_seen_at: null,
            expires_at: null,
          },
        });

      }
    });

    expect(await within(dialog).findByText(/Awaiting final confirmation/i)).toBeInTheDocument();
    expect(within(dialog).queryByText('one-time-enroll-code-pc01-secret')).not.toBeInTheDocument();

    act(() => {
      for (const cb of wsCallbacks) {
        cb({
          type: 'workstation.enrollment_updated',
          timestamp: '2026-12-05T17:00:00.002Z',
          device_id: 'PC-01',
          lab_id: 'LAB-01',
          data: {
            device_id: 'PC-01',
            pc_number: 'PC-01',
            device_name: 'Lab PC 01',
            lab_id: 'LAB-01',
            lab_name: 'Main Lab',
            status: 'ACTIVE',
            last_seen_at: new Date().toISOString(),
            expires_at: null,
          },
        });
      }
    });

    expect(await within(dialog).findByText(/Workstation is now enrolled and verified active/i)).toBeInTheDocument();
    expect(localStorage.getItem('enrollment_code')).toBeNull();

    act(() => {
      for (const cb of wsCallbacks) {
        cb({
          type: 'workstation.enrollment_updated',
          timestamp: '2026-12-05T17:00:00.001Z',
          device_id: 'PC-01',
          lab_id: 'LAB-01',
          data: {
            device_id: 'PC-01',
            pc_number: 'PC-01',
            device_name: 'Lab PC 01',
            lab_id: 'LAB-01',
            lab_name: 'Main Lab',
            status: 'ENROLLING',
            last_seen_at: null,
            expires_at: null,
          },
        });
      }
    });
    expect(within(dialog).getByText(/Workstation is now enrolled and verified active/i)).toBeInTheDocument();
  });

  it('does not issue a replacement code when a valid enrollment is already pending', async () => {
    const pending = {
      device_id: 'PC-PENDING',
      pc_number: 'PC-PENDING',
      device_name: 'Pending workstation',
      lab_id: 'LAB-01',
      lab_name: 'Main Lab',
      status: 'PENDING' as const,
      last_seen_at: null,
      expires_at: new Date(Date.now() + 600_000).toISOString(),
    };
    getDevices.mockResolvedValue([{
      device_id: pending.device_id,
      pc_number: pending.pc_number,
      device_name: pending.device_name,
      lab_name: pending.lab_name,
      lab_id: pending.lab_id,
      last_seen_at: null,
      state: 'OFFLINE',
      telemetry: null,
      activity: null,
    }]);
    getWorkstationEnrollments.mockResolvedValue([pending]);

    renderComputers();
    fireEvent.click(await screen.findByRole('button', { name: 'Check progress' }));

    expect(await screen.findByText(/A valid one-time code has already been issued/i)).toBeInTheDocument();
    expect(retryWorkstationEnrollment).not.toHaveBeenCalled();
  });

  it('supports Revoke on ACTIVE workstations and reflects REVOKED + Retry state cleanly', async () => {
    const activeEnrollment = {
      device_id: 'PC-02',
      pc_number: 'PC-02',
      device_name: 'Lab PC 02',
      lab_id: 'LAB-01',
      lab_name: 'Main Lab',
      status: 'ACTIVE' as const,
      last_seen_at: new Date().toISOString(),
      expires_at: null,
    };
    const revokedEnrollment = { ...activeEnrollment, status: 'REVOKED' as const };

    getDevices.mockResolvedValue([
      {
        device_id: 'PC-02',
        pc_number: 'PC-02',
        device_name: 'Lab PC 02',
        lab_name: 'Main Lab',
        lab_id: 'LAB-01',
        last_seen_at: new Date().toISOString(),
        state: 'ACTIVE',
        telemetry: null,
        activity: null,
      },
    ]);
    getWorkstationEnrollments
      .mockResolvedValueOnce([activeEnrollment])
      .mockResolvedValue([revokedEnrollment]);
    revokeWorkstationToken.mockResolvedValue({
      device_id: 'PC-02',
      status: 'REVOKED',
      enrolled: false,
      device_token: null,
      device_token_created_at: null,
    });

    renderComputers();

    expect(await screen.findByText('Enrollment: ACTIVE')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Actions for PC-02' }));
    fireEvent.click(screen.getByRole('menuitem', { name: 'Disconnect / revoke' }));
    expect(revokeWorkstationToken).not.toHaveBeenCalled();
    fireEvent.click(await screen.findByRole('button', { name: 'Revoke credential' }));

    await waitFor(() => {
      expect(revokeWorkstationToken).toHaveBeenCalledWith('PC-02');
    });
    expect(await screen.findByText('Enrollment: REVOKED')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Retry connection/ })).toBeInTheDocument();
  });

  it('shows enrollment progress inside workstation details modal for admins and hides from non-admins', async () => {
    getCurrentRole.mockReturnValue('FACULTY');
    getDevices.mockResolvedValue([
      {
        device_id: 'PC-03',
        pc_number: 'PC-03',
        device_name: 'Lab PC 03',
        lab_name: 'Main Lab',
        lab_id: 'LAB-01',
        last_seen_at: new Date().toISOString(),
        state: 'ACTIVE',
        telemetry: null,
        activity: null,
      },
    ]);

    const { unmount } = renderComputers();
    expect(await screen.findByText('PC-03')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Enroll' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Revoke' })).not.toBeInTheDocument();
    unmount();

    getCurrentRole.mockReturnValue('LAB_ADMIN');
    getWorkstationEnrollments.mockResolvedValue([
      {
        device_id: 'PC-03',
        pc_number: 'PC-03',
        device_name: 'Lab PC 03',
        lab_id: 'LAB-01',
        lab_name: 'Main Lab',
        status: 'ACTIVE',
        last_seen_at: new Date().toISOString(),
        expires_at: null,
      },
    ]);

    renderComputers();
    fireEvent.click(await screen.findByRole('button', { name: 'View PC-03' }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByLabelText('Enrollment progress')).toHaveTextContent('Verified Active');
    expect(within(dialog).getByRole('button', { name: 'Revoke' })).toBeInTheDocument();
  });

  it('clears an expired code and requires an explicit retry confirmation', async () => {
    getDevices.mockResolvedValue([
      {
        device_id: 'PC-04',
        pc_number: 'PC-04',
        device_name: 'Lab PC 04',
        lab_name: 'Main Lab',
        lab_id: 'LAB-01',
        last_seen_at: null,
        state: 'OFFLINE',
        telemetry: null,
        activity: null,
      },
    ]);
    const expiredEnrollment = {
        device_id: 'PC-04',
        pc_number: 'PC-04',
        device_name: 'Lab PC 04',
        lab_id: 'LAB-01',
        lab_name: 'Main Lab',
        status: 'PENDING',
        last_seen_at: null,
        expires_at: new Date(Date.now() - 60_000).toISOString(),
      };
    const renewedEnrollment = {
      ...expiredEnrollment,
      expires_at: new Date(Date.now() + 600_000).toISOString(),
    };
    getWorkstationEnrollments
      .mockResolvedValueOnce([expiredEnrollment])
      .mockResolvedValueOnce([expiredEnrollment])
      .mockResolvedValue([renewedEnrollment]);
    retryWorkstationEnrollment.mockResolvedValue({
      ...renewedEnrollment,
      enrollment_code: 'fresh-enrollment-code',
    });

    renderComputers();
    fireEvent.click(await screen.findByRole('button', { name: /Retry connection/ }));
    expect(await screen.findByText('fresh-enrollment-code')).toBeInTheDocument();
  });

  it('edits workstation name and lab from its action menu', async () => {
    const original = {
      device_id: 'PC-05',
      pc_number: 'PC-05',
      device_name: 'Lab PC 05',
      lab_name: 'Main Lab',
      lab_id: 'LAB-01',
      last_seen_at: null,
      state: 'OFFLINE',
      telemetry: null,
      activity: null,
    };
    const updated = {
      ...original,
      device_name: 'Updated PC-05',
      hostname: 'PC-05-HOST',
      details: 'Newly assigned workstation',
      lab_id: 'LAB-02',
      lab_name: 'Annex Lab',
    };
    getDevices.mockResolvedValueOnce([original]).mockResolvedValue([updated]);
    getWorkstationEnrollments.mockResolvedValue([]);
    getLabs.mockResolvedValue([
      { lab_id: 'LAB-01', name: 'Main Lab' },
      { lab_id: 'LAB-02', name: 'Annex Lab' },
    ]);
    updateWorkstation.mockResolvedValue(updated);

    renderComputers();
    await screen.findByText('PC-05');
    fireEvent.click(screen.getByRole('button', { name: 'Actions for PC-05' }));
    fireEvent.click(screen.getByRole('menuitem', { name: 'Edit workstation' }));

    const dialog = await screen.findByRole('dialog', { name: 'Edit workstation' });
    fireEvent.change(within(dialog).getByLabelText('Workstation name'), { target: { value: 'Updated PC-05' } });
    fireEvent.change(within(dialog).getByLabelText(/Hostname/), { target: { value: 'PC-05-HOST' } });
    fireEvent.change(within(dialog).getByLabelText('Details'), { target: { value: 'Newly assigned workstation' } });
    fireEvent.change(within(dialog).getByLabelText('Laboratory assignment'), { target: { value: 'LAB-02' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save changes' }));

    await waitFor(() => {
      expect(updateWorkstation).toHaveBeenCalledWith('PC-05', {
        device_name: 'Updated PC-05',
        hostname: 'PC-05-HOST',
        details: 'Newly assigned workstation',
        lab_id: 'LAB-02',
      });
    });
    fireEvent.click(screen.getByRole('button', { name: 'View PC-05' }));
    expect(await screen.findByRole('heading', { name: 'PC-05 - Updated PC-05' })).toBeInTheDocument();
  });

  it('requires confirmation and removes a decommissioned workstation from the active fleet', async () => {
    const device = {
      device_id: 'PC-06',
      pc_number: 'PC-06',
      device_name: 'Lab PC 06',
      lab_name: 'Main Lab',
      lab_id: 'LAB-01',
      last_seen_at: null,
      state: 'OFFLINE',
      telemetry: null,
      activity: null,
    };
    getDevices.mockResolvedValue([device]);
    getWorkstationEnrollments.mockResolvedValue([]);
    decommissionWorkstation.mockResolvedValue({
      device_id: 'PC-06',
      status: 'DECOMMISSIONED',
      decommissioned_at: new Date().toISOString(),
    });

    renderComputers();
    await screen.findByText('PC-06');
    fireEvent.click(screen.getByRole('button', { name: 'Actions for PC-06' }));
    fireEvent.click(screen.getByRole('menuitem', { name: 'Delete / decommission' }));

    const dialog = await screen.findByRole('dialog', { name: 'Delete / decommission workstation?' });
    expect(decommissionWorkstation).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Confirm decommission' }));

    await waitFor(() => expect(decommissionWorkstation).toHaveBeenCalledWith('PC-06'));
    expect(screen.queryByText('PC-06')).not.toBeInTheDocument();
  });
});
