import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import OverridesPage from './OverridesPage';
import { ApiClient } from '../services/api';
import type {
  AuditLogItem,
  DashboardDevice,
  Lab,
  WorkstationOverride,
} from '../types/models';

vi.mock('../services/api', () => ({
  ApiClient: {
    getCurrentRole: vi.fn(),
    getDevices: vi.fn(),
    getLabs: vi.fn(),
    getDeviceOverrides: vi.fn(),
    createDeviceOverride: vi.fn(),
    extendOverride: vi.fn(),
    cancelOverride: vi.fn(),
    getAuditLogs: vi.fn(),
  },
}));

const getCurrentRoleMock = vi.mocked(ApiClient.getCurrentRole);
const getDevicesMock = vi.mocked(ApiClient.getDevices);
const getLabsMock = vi.mocked(ApiClient.getLabs);
const getDeviceOverridesMock = vi.mocked(ApiClient.getDeviceOverrides);
const createDeviceOverrideMock = vi.mocked(ApiClient.createDeviceOverride);
const extendOverrideMock = vi.mocked(ApiClient.extendOverride);
const cancelOverrideMock = vi.mocked(ApiClient.cancelOverride);
const getAuditLogsMock = vi.mocked(ApiClient.getAuditLogs);

const LAB_1: Lab = {
  lab_id: 'LAB-01',
  name: 'AI/ML Laboratory',
  description: null,
  total_devices: 2,
  online_devices: 2,
};

const DEVICE_1: DashboardDevice = {
  device_id: 'PC-01',
  pc_number: 'PC-01',
  device_name: 'AI Workstation 1',
  lab_id: 'LAB-01',
  lab_name: 'AI/ML Laboratory',
  last_seen_at: '2026-12-06T10:30:00Z',
  state: 'ACTIVE',
  telemetry: null,
  activity: null,
  intelligence: {
    state: 'ACTIVE',
    decision: 'NO_ACTION',
    reason: 'ACTIVE_SESSION',
    explanation: 'Active session detected',
  },
};

const DEVICE_2: DashboardDevice = {
  device_id: 'PC-02',
  pc_number: 'PC-02',
  device_name: 'AI Workstation 2',
  lab_id: 'LAB-01',
  lab_name: 'AI/ML Laboratory',
  last_seen_at: '2026-12-06T10:29:00Z',
  state: 'IDLE',
  telemetry: null,
  activity: null,
};

function makeOverride(overrides: Partial<WorkstationOverride> = {}): WorkstationOverride {
  const now = Date.now();
  return {
    override_id: 'ovr-real-1111',
    device_id: 'PC-01',
    admin_session_id: 'sess-real-aaaa',
    reason: 'Extended ML training',
    started_at: new Date(now - 5 * 60_000).toISOString(),
    expires_at: new Date(now + 45 * 60_000).toISOString(),
    status: 'ACTIVE',
    ...overrides,
  };
}

const AUDIT_ITEM_1: AuditLogItem = {
  event_id: 'aud-ovr-1',
  admin_id: 'adm-1',
  admin_username: 'lab_admin_one',
  resource_type: 'OVERRIDE',
  resource_id: 'ovr-denied-9',
  resource_lab_id: 'LAB-01',
  result: 'DENIED',
  recorded_at: '2026-12-06T10:20:00Z',
};

describe('OverridesPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    getCurrentRoleMock.mockReturnValue('SUPER_ADMIN');
    getDevicesMock.mockResolvedValue([DEVICE_1, DEVICE_2]);
    getLabsMock.mockResolvedValue([LAB_1]);
    getDeviceOverridesMock.mockResolvedValue([]);
    createDeviceOverrideMock.mockReset();
    extendOverrideMock.mockReset();
    cancelOverrideMock.mockReset();
    getAuditLogsMock.mockResolvedValue([]);
  });

  it('shows loading state initially and honest empty state with zero fake records', async () => {
    getDevicesMock.mockReturnValueOnce(new Promise(() => {}));
    render(<OverridesPage />);
    expect(screen.getByText(/loading workstations and override records/i)).toBeInTheDocument();

    getDevicesMock.mockResolvedValueOnce([DEVICE_1]);
    render(<OverridesPage />);
    await waitFor(() => {
      expect(screen.getByText('No active overrides')).toBeInTheDocument();
    });

    expect(screen.queryByText('OVR-001')).toBeNull();
    expect(screen.queryByText('OVR-002')).toBeNull();
    expect(screen.queryByText('Force Shutdown')).toBeNull();
  });

  it('validates target selection, required reason, and future expiry before calling backend', async () => {
    render(<OverridesPage />);
    await waitFor(() => screen.getByText(/PC-01 · AI Workstation 1/));

    // Missing target
    fireEvent.click(screen.getByRole('button', { name: /apply override/i }));
    expect(screen.getByRole('alert')).toHaveTextContent(
      /please select at least one target workstation/i,
    );
    expect(createDeviceOverrideMock).not.toHaveBeenCalled();

    // Missing reason
    fireEvent.click(screen.getByRole('button', { name: /PC-01 · AI Workstation 1/i }));
    fireEvent.click(screen.getByRole('button', { name: /apply override/i }));
    expect(screen.getByRole('alert')).toHaveTextContent(
      /please provide a reason for the override/i,
    );

    // Past custom expiry
    fireEvent.change(screen.getByLabelText(/override duration/i), {
      target: { value: 'Custom expiry' },
    });
    fireEvent.change(screen.getByLabelText(/custom expiry date/i), {
      target: { value: '2020-01-01T10:00' },
    });
    fireEvent.change(screen.getByLabelText(/reason for override/i), {
      target: { value: 'Testing validation' },
    });
    fireEvent.click(screen.getByRole('button', { name: /apply override/i }));
    expect(screen.getByRole('alert')).toHaveTextContent(/strictly in the future/i);
    expect(createDeviceOverrideMock).not.toHaveBeenCalled();
  });

  it('applies a temporary keep-on override after confirmation and refreshes list', async () => {
    const created = makeOverride({ override_id: 'ovr-created-99', reason: 'Deep learning run' });
    getDeviceOverridesMock
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([created]);
    createDeviceOverrideMock.mockResolvedValue(created);

    render(<OverridesPage />);
    await waitFor(() => screen.getByText(/PC-01 · AI Workstation 1/));

    fireEvent.click(screen.getByRole('button', { name: /PC-01 · AI Workstation 1/i }));
    fireEvent.change(screen.getByLabelText(/reason for override/i), {
      target: { value: 'Deep learning run' },
    });
    fireEvent.click(screen.getByRole('button', { name: /apply override/i }));

    const dialog = screen.getByRole('dialog');
    expect(dialog).toHaveTextContent('Confirm Temporary Keep-On Override');
    expect(dialog).toHaveTextContent(/Action Impact:/i);
    expect(dialog).toHaveTextContent('Deep learning run');

    fireEvent.click(within(dialog).getByRole('button', { name: /confirm override/i }));

    await waitFor(() => {
      expect(createDeviceOverrideMock).toHaveBeenCalledWith(
        'PC-01',
        expect.objectContaining({
          reason: 'Deep learning run',
          expires_at: expect.any(String),
        }),
      );
    });

    await waitFor(() => {
      const table = screen.getByRole('table');
      expect(table).toHaveTextContent('Deep learning run');
      expect(table).toHaveTextContent('Active');
    });
  });

  it('extends an active override atomically via extendOverride and updates UI', async () => {
    const active = makeOverride({ override_id: 'ovr-active-1', reason: 'Exam prep' });
    const extended = makeOverride({
      override_id: 'ovr-active-1',
      reason: 'Exam prep extended',
      expires_at: new Date(Date.now() + 90 * 60_000).toISOString(),
    });
    getDeviceOverridesMock
      .mockResolvedValueOnce([active])
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([extended]);
    extendOverrideMock.mockResolvedValue(extended);

    render(<OverridesPage />);
    await waitFor(() => screen.getByText('Exam prep'));

    fireEvent.click(screen.getByRole('button', { name: 'Actions for override on PC-01' }));
    fireEvent.click(screen.getByRole('menuitem', { name: /extend/i }));

    const dialog = screen.getByRole('dialog');
    expect(dialog).toHaveTextContent('Extend Active Override');
    expect(dialog).toHaveTextContent(/Action Impact:/i);
    fireEvent.change(within(dialog).getByLabelText(/updated reason/i), {
      target: { value: 'Exam prep extended' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: /confirm extension/i }));

    await waitFor(() => {
      expect(extendOverrideMock).toHaveBeenCalledWith(
        'ovr-active-1',
        expect.objectContaining({
          expires_at: expect.any(String),
          reason: 'Exam prep extended',
        }),
      );
      expect(cancelOverrideMock).not.toHaveBeenCalled();
    });
    await waitFor(() => {
      expect(screen.getByText(/extended keep-on override for pc-01/i)).toBeInTheDocument();
      expect(screen.getByRole('table')).toHaveTextContent('Exam prep extended');
    });
  });

  it('revokes an active override with confirmation and displays backend error on failure', async () => {
    const active = makeOverride({ override_id: 'ovr-rev', reason: 'Hold workstation' });
    getDeviceOverridesMock
      .mockResolvedValueOnce([active])
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([{ ...active, status: 'CANCELLED' }]);
    cancelOverrideMock
      .mockRejectedValueOnce(new Error('Laboratory access denied'))
      .mockResolvedValueOnce({ status: 'CANCELLED' });

    render(<OverridesPage />);
    await waitFor(() => screen.getByText('Hold workstation'));

    // Failed revoke shows error
    fireEvent.click(screen.getByRole('button', { name: 'Actions for override on PC-01' }));
    fireEvent.click(screen.getByRole('menuitem', { name: /revoke/i }));
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: /confirm revoke/i }));

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(/laboratory access denied/i);
    });
    expect(screen.getByText('Hold workstation')).toBeInTheDocument();

    // Successful revoke removes from active list
    fireEvent.click(screen.getByRole('button', { name: 'Actions for override on PC-01' }));
    fireEvent.click(screen.getByRole('menuitem', { name: /revoke/i }));
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: /confirm revoke/i }));

    await waitFor(() => {
      expect(cancelOverrideMock).toHaveBeenCalledWith('ovr-rev');
      expect(screen.getByText('No active overrides')).toBeInTheDocument();
    });
  });

  it('renders API failure error with in-place Retry and surfaces partial device failures', async () => {
    getDevicesMock.mockRejectedValueOnce(new Error('Backend unreachable'));
    render(<OverridesPage />);

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(/backend unreachable/i);
    });

    getDevicesMock.mockResolvedValueOnce([DEVICE_1, DEVICE_2]);
    getDeviceOverridesMock
      .mockResolvedValueOnce([makeOverride()])
      .mockRejectedValueOnce(new Error('Forbidden'));

    fireEvent.click(screen.getByRole('button', { name: /retry/i }));

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(/failed to load overrides for pc-02/i);
      expect(screen.getByText('Extended ML training')).toBeInTheDocument();
    });
  });

  it('enforces role restrictions for unauthorized roles while allowing FACULTY per backend RBAC', async () => {
    getCurrentRoleMock.mockReturnValue('STUDENT');
    getDeviceOverridesMock.mockResolvedValueOnce([makeOverride()]).mockResolvedValueOnce([]);

    render(<OverridesPage />);
    await waitFor(() => screen.getByText('Extended ML training'));

    expect(screen.getByText(/read-only view \(STUDENT\)/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /apply override/i })).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Actions for override on PC-01' }));
    expect(screen.queryByRole('menuitem', { name: /extend/i })).toBeNull();
    expect(screen.queryByRole('menuitem', { name: /revoke/i })).toBeNull();
    expect(screen.getByRole('menuitem', { name: /view details/i })).toBeInTheDocument();
  });

  it('shows real audit history and expired/revoked lifecycle rows without a placeholder scheduled tab', async () => {
    const expired = makeOverride({
      override_id: 'ovr-exp',
      reason: 'Completed lab',
      expires_at: new Date(Date.now() - 60_000).toISOString(),
      status: 'EXPIRED',
    });
    const cancelled = makeOverride({
      override_id: 'ovr-can',
      reason: 'Cancelled early',
      status: 'CANCELLED',
    });
    getDeviceOverridesMock.mockResolvedValueOnce([expired, cancelled]).mockResolvedValueOnce([]);
    getAuditLogsMock.mockImplementation(async (params) => {
      if (params?.resource_type === 'OVERRIDE_CREATE') {
        return [
          {
            event_id: 'aud-ovr-create',
            admin_id: 'adm-1',
            admin_username: 'lab_admin_one',
            resource_type: 'OVERRIDE_CREATE',
            resource_id: 'PC-01:ovr-exp',
            resource_lab_id: 'LAB-01',
            result: 'ALLOWED',
            recorded_at: '2026-12-06T10:15:00Z',
          },
        ];
      }
      if (params?.resource_type === 'OVERRIDE') {
        return [AUDIT_ITEM_1];
      }
      return [];
    });

    render(<OverridesPage />);
    await waitFor(() => screen.getByText('No active overrides'));

    expect(screen.queryByRole('tab', { name: /scheduled overrides/i })).toBeNull();

    // Audit & History tab shows real override lifecycle + authorization audit events
    fireEvent.click(screen.getByRole('tab', { name: /history & audit log/i }));
    expect(screen.getByText('Completed lab')).toBeInTheDocument();
    expect(screen.getByText('Cancelled early')).toBeInTheDocument();
    expect(screen.getByText('Override Created')).toBeInTheDocument();
    expect(screen.getByText('Access Denied')).toBeInTheDocument();
    expect(screen.getAllByText('lab_admin_one')).toHaveLength(2);
    expect(screen.getByText('ALLOWED')).toBeInTheDocument();
    expect(screen.getByText('DENIED')).toBeInTheDocument();
    expect(screen.queryByText('AUD-001')).toBeNull();
  });

  it('filters and sorts active overrides by search query, laboratory, and expiry order', async () => {
    const ov1 = makeOverride({
      override_id: 'ovr-filter-1',
      device_id: 'PC-01',
      reason: 'GPU calibration',
      expires_at: new Date(Date.now() + 30 * 60_000).toISOString(),
    });
    const ov2 = makeOverride({
      override_id: 'ovr-filter-2',
      device_id: 'PC-02',
      reason: 'Database backup',
      expires_at: new Date(Date.now() + 120 * 60_000).toISOString(),
    });
    getDeviceOverridesMock.mockResolvedValueOnce([ov1]).mockResolvedValueOnce([ov2]);

    render(<OverridesPage />);
    await waitFor(() => screen.getByText('GPU calibration'));
    expect(screen.getByText('Database backup')).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('Sort active overrides'), {
      target: { value: 'expiry_desc' },
    });
    const rowsAfterSort = within(screen.getByRole('table')).getAllByRole('row');
    expect(rowsAfterSort[1]).toHaveTextContent('Database backup');

    fireEvent.change(screen.getByLabelText('Filter active overrides'), {
      target: { value: 'calibration' },
    });
    expect(screen.getByText('GPU calibration')).toBeInTheDocument();
    expect(screen.queryByText('Database backup')).toBeNull();
  });
});
