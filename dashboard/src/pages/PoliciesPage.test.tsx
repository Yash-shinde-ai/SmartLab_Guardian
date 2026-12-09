import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import PoliciesPage from './PoliciesPage';
import { ApiClient } from '../services/api';
import type {
  AuditLogItem,
  DashboardDevice,
  Lab,
  MonitoringPolicy,
} from '../types/models';

vi.mock('../services/api', () => ({
  ApiClient: {
    getCurrentRole: vi.fn(),
    getPolicies: vi.fn(),
    getLabs: vi.fn(),
    getDevices: vi.fn(),
    getDeviceOverrides: vi.fn(),
    getLabEffectivePolicy: vi.fn(),
    getAuditLogs: vi.fn(),
    createPolicy: vi.fn(),
    updatePolicy: vi.fn(),
    updatePolicyStatus: vi.fn(),
    archivePolicy: vi.fn(),
  },
}));

const getCurrentRoleMock = vi.mocked(ApiClient.getCurrentRole);
const getPoliciesMock = vi.mocked(ApiClient.getPolicies);
const getLabsMock = vi.mocked(ApiClient.getLabs);
const getDevicesMock = vi.mocked(ApiClient.getDevices);
const getDeviceOverridesMock = vi.mocked(ApiClient.getDeviceOverrides);
const getLabEffectivePolicyMock = vi.mocked(ApiClient.getLabEffectivePolicy);
const getAuditLogsMock = vi.mocked(ApiClient.getAuditLogs);
const createPolicyMock = vi.mocked(ApiClient.createPolicy);
const updatePolicyMock = vi.mocked(ApiClient.updatePolicy);
const updatePolicyStatusMock = vi.mocked(ApiClient.updatePolicyStatus);
const archivePolicyMock = vi.mocked(ApiClient.archivePolicy);

const LAB_A: Lab = {
  lab_id: 'LAB-01',
  name: 'AI/ML Laboratory',
  description: null,
  total_devices: 2,
  online_devices: 2,
};

const LAB_B: Lab = {
  lab_id: 'LAB-02',
  name: 'Data Science Lab',
  description: null,
  total_devices: 1,
  online_devices: 1,
};

const POLICY_A_V1: MonitoringPolicy = {
  policy_id: 'pol-a-1',
  lab_id: 'LAB-01',
  policy_name: 'AI Evening Guard',
  version: 1,
  effective_from: '2026-12-01T08:00:00Z',
  effective_until: '2026-12-05T08:00:00Z',
  idle_threshold_seconds: 1200,
  minimum_confidence: 0.7,
  warning_duration_seconds: 60,
  allowed_shutdown_start: '20:00:00',
  allowed_shutdown_end: '06:00:00',
  protected_workloads: 'python.exe',
  presence_required: true,
  enabled: true,
  created_by: 'adm-1',
};

const POLICY_A_V2: MonitoringPolicy = {
  policy_id: 'pol-a-2',
  lab_id: 'LAB-01',
  policy_name: 'AI Evening Guard',
  version: 2,
  effective_from: '2026-12-05T08:00:00Z',
  effective_until: null,
  idle_threshold_seconds: 1800,
  minimum_confidence: 0.8,
  warning_duration_seconds: 120,
  allowed_shutdown_start: '20:00:00',
  allowed_shutdown_end: '07:00:00',
  protected_workloads: 'python.exe,matlab.exe',
  presence_required: true,
  enabled: true,
  created_by: 'adm-1',
};

const POLICY_B_DISABLED: MonitoringPolicy = {
  policy_id: 'pol-b-1',
  lab_id: 'LAB-02',
  policy_name: 'Data Lab Maintenance',
  version: 1,
  effective_from: '2026-12-04T09:00:00Z',
  effective_until: null,
  idle_threshold_seconds: 2400,
  minimum_confidence: null,
  warning_duration_seconds: 90,
  allowed_shutdown_start: null,
  allowed_shutdown_end: null,
  protected_workloads: '',
  presence_required: false,
  enabled: false,
  created_by: 'adm-1',
};

const DEVICES: DashboardDevice[] = [
  {
    device_id: 'PC-01',
    pc_number: 'PC-01',
    device_name: 'AI PC 01',
    lab_id: 'LAB-01',
    lab_name: 'AI/ML Laboratory',
    last_seen_at: '2026-12-06T06:00:00Z',
    state: 'ACTIVE',
    telemetry: null,
    activity: null,
    intelligence: {
      state: 'ACTIVE',
      decision: 'KEEP_ON',
      reason: 'RECENT_USER_INPUT',
      explanation: 'User active',
      policy_id: 'pol-a-2',
      policy_version: 2,
    },
  },
];

const AUDIT_ITEMS: AuditLogItem[] = [
  {
    event_id: 'aud-1',
    admin_id: 'adm-1',
    admin_username: 'labadmin1',
    resource_type: 'POLICY',
    resource_id: 'pol-a-2',
    resource_lab_id: 'LAB-01',
    result: 'ALLOWED',
    recorded_at: '2026-12-05T08:00:00Z',
  },
  {
    event_id: 'aud-2',
    admin_id: 'adm-2',
    admin_username: 'otheradmin',
    resource_type: 'POLICY_DISABLE',
    resource_id: 'pol-b-1',
    resource_lab_id: 'LAB-02',
    result: 'DENIED',
    recorded_at: '2026-12-05T09:00:00Z',
  },
];

describe('PoliciesPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    getCurrentRoleMock.mockReturnValue('SUPER_ADMIN');
    getLabsMock.mockResolvedValue([LAB_A, LAB_B]);
    getPoliciesMock.mockResolvedValue([POLICY_A_V2, POLICY_A_V1, POLICY_B_DISABLED]);
    getDevicesMock.mockResolvedValue(DEVICES);
    getDeviceOverridesMock.mockResolvedValue([]);
    getLabEffectivePolicyMock.mockImplementation(async (labId: string) =>
      labId === 'LAB-01' ? POLICY_A_V2 : null,
    );
    getAuditLogsMock.mockImplementation(async (params?: { resource_type?: string }) =>
      AUDIT_ITEMS.filter((item) => !params?.resource_type || item.resource_type === params.resource_type),
    );
    createPolicyMock.mockResolvedValue({ policy_id: 'pol-created', version: 1 });
    updatePolicyMock.mockResolvedValue({ policy_id: 'pol-a-3', version: 3 });
    updatePolicyStatusMock.mockResolvedValue({ policy_id: 'pol-a-3', version: 3, enabled: false });
    archivePolicyMock.mockResolvedValue({ status: 'archived', policy_id: 'pol-a-2', version: 2 });
  });

  it('loads real policies, effective lab coverage, governed workstations, and audit events', async () => {
    render(<PoliciesPage />);

    expect(await screen.findByRole('heading', { name: /monitoring & power policies/i })).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getAllByText('AI Evening Guard').length).toBeGreaterThan(0);
    });
    expect(screen.getByText('Data Lab Maintenance')).toBeInTheDocument();
    expect(screen.getByText('Active for Lab')).toBeInTheDocument();
    expect(screen.getByText(/1 governed/i)).toBeInTheDocument();
    expect(screen.getByText(/Policy Saved/i)).toBeInTheDocument();
    expect(screen.getByText(/Access Denied/i)).toBeInTheDocument();
    expect(screen.queryByText(/DEMO DATA/i)).toBeNull();
  });

  it('validates and creates a new monitoring policy through the editor modal', async () => {
    render(<PoliciesPage />);
    await screen.findByRole('button', { name: /create policy/i });

    fireEvent.click(screen.getByRole('button', { name: /create policy/i }));
    const dialog = await screen.findByRole('dialog');

    // Clear name -> inline client validation error
    fireEvent.change(within(dialog).getByLabelText(/policy name/i), { target: { value: '   ' } });
    fireEvent.click(within(dialog).getByRole('button', { name: /save policy/i }));
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(/policy name is required/i);
    expect(createPolicyMock).not.toHaveBeenCalled();

    // Valid configuration including shutdown window and confidence
    fireEvent.change(within(dialog).getByLabelText(/policy name/i), { target: { value: 'Night Saver Policy' } });
    fireEvent.change(within(dialog).getByLabelText(/idle threshold/i), { target: { value: '900' } });
    fireEvent.change(within(dialog).getByLabelText(/warning countdown/i), { target: { value: '60' } });
    fireEvent.click(within(dialog).getByLabelText(/require physical absence confirmation/i));
    fireEvent.click(within(dialog).getByLabelText(/restrict shutdown candidates/i));
    fireEvent.change(within(dialog).getByLabelText(/allowed shutdown start/i), { target: { value: '21:00' } });
    fireEvent.change(within(dialog).getByLabelText(/allowed shutdown end/i), { target: { value: '06:00' } });
    fireEvent.click(within(dialog).getByRole('button', { name: /save policy/i }));

    await waitFor(() => expect(createPolicyMock).toHaveBeenCalledTimes(1));
    const [payload] = createPolicyMock.mock.calls[0];
    expect(payload).toMatchObject({
      lab_id: 'LAB-01',
      policy_name: 'Night Saver Policy',
      idle_threshold_seconds: 900,
      warning_duration_seconds: 60,
      presence_required: false,
      allowed_shutdown_start: '21:00:00',
      allowed_shutdown_end: '06:00:00',
      enabled: true,
    });
    expect(await screen.findByText(/Policy "Night Saver Policy" created \(v1\)/i)).toBeInTheDocument();
  });

  it('revises an existing policy, toggles enable/disable status, and archives with confirmation', async () => {
    render(<PoliciesPage />);
    await screen.findByRole('button', { name: /edit ai evening guard/i });

    // 1. Revise existing policy
    fireEvent.click(screen.getByRole('button', { name: /edit ai evening guard/i }));
    const editDialog = await screen.findByRole('dialog');
    expect(within(editDialog).getByLabelText(/policy laboratory/i)).toBeDisabled();
    expect(within(editDialog).getByLabelText(/policy name/i)).toBeDisabled();

    fireEvent.change(within(editDialog).getByLabelText(/idle threshold/i), { target: { value: '2400' } });
    fireEvent.click(within(editDialog).getByRole('button', { name: /save revision v3/i }));

    await waitFor(() => expect(updatePolicyMock).toHaveBeenCalledTimes(1));
    expect(updatePolicyMock.mock.calls[0][0]).toBe('pol-a-2');
    expect(updatePolicyMock.mock.calls[0][1].idle_threshold_seconds).toBe(2400);

    // 2. Disable policy via confirmation modal
    fireEvent.click(screen.getByRole('button', { name: /disable ai evening guard/i }));
    const disableDialog = await screen.findByRole('dialog');
    fireEvent.click(within(disableDialog).getByRole('button', { name: /confirm disable/i }));
    await waitFor(() => expect(updatePolicyStatusMock).toHaveBeenCalledWith('pol-a-2', false));

    // 3. Archive policy via confirmation modal
    fireEvent.click(screen.getByRole('button', { name: /archive ai evening guard/i }));
    const archiveDialog = await screen.findByRole('dialog');
    fireEvent.click(within(archiveDialog).getByRole('button', { name: /archive policy/i }));
    await waitFor(() => expect(archivePolicyMock).toHaveBeenCalledWith('pol-a-2'));
  });

  it('opens policy detail drawer showing version lineage and governed workstations', async () => {
    render(<PoliciesPage />);
    await screen.findByRole('button', { name: /inspect ai evening guard/i });

    fireEvent.click(screen.getByRole('button', { name: /inspect ai evening guard/i }));
    const drawer = await screen.findByRole('dialog', { name: /policy details for ai evening guard/i });
    expect(within(drawer).getByText(/Version Lineage \(2\)/i)).toBeInTheDocument();
    expect(within(drawer).getByText(/PC-01 \(ACTIVE\)/i)).toBeInTheDocument();
    expect(within(drawer).getByText(/v1 · Enabled/i)).toBeInTheDocument();
    expect(within(drawer).getByText(/v2 · Enabled/i)).toBeInTheDocument();
  });

  it('filters policies by search, lab, and status cleanly', async () => {
    render(<PoliciesPage />);
    await screen.findByText('Data Lab Maintenance');

    fireEvent.change(screen.getByLabelText(/filter policies by status/i), { target: { value: 'DISABLED' } });
    expect(screen.queryByRole('button', { name: /inspect ai evening guard/i })).toBeNull();
    expect(screen.getByText('Data Lab Maintenance')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /reset filters/i }));
    expect(screen.getByRole('button', { name: /inspect ai evening guard/i })).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/search policies/i), { target: { value: 'matlab.exe' } });
    expect(screen.getByRole('button', { name: /inspect ai evening guard/i })).toBeInTheDocument();
    expect(screen.queryByText('Data Lab Maintenance')).toBeNull();
  });

  it('enforces FACULTY read-only access by hiding create, edit, disable, and archive controls', async () => {
    getCurrentRoleMock.mockReturnValue('FACULTY');
    render(<PoliciesPage />);

    expect(await screen.findByText(/Read-only Access \(FACULTY\)/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /create policy/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /edit ai evening guard/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /disable ai evening guard/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /archive ai evening guard/i })).toBeNull();
    expect(screen.getByRole('button', { name: /inspect ai evening guard/i })).toBeInTheDocument();
  });

  it('displays fatal backend failure with Retry and recovers on retry', async () => {
    getPoliciesMock.mockRejectedValueOnce(new Error('Policies service down'));
    getLabsMock.mockRejectedValueOnce(new Error('Labs service down'));

    render(<PoliciesPage />);
    expect(await screen.findByRole('alert')).toHaveTextContent(/Policies service down/i);

    getPoliciesMock.mockResolvedValueOnce([POLICY_A_V2]);
    getLabsMock.mockResolvedValueOnce([LAB_A]);
    fireEvent.click(screen.getByRole('button', { name: /retry/i }));

    expect((await screen.findAllByText('AI Evening Guard')).length).toBeGreaterThan(0);
  });

  it('preserves scheduled future effective_from when revising a SCHEDULED policy without changing its start time', async () => {
    const futureStartIso = new Date(Date.now() + 3 * 86_400_000).toISOString();
    const scheduledPolicy: MonitoringPolicy = {
      ...POLICY_A_V2,
      policy_id: 'pol-sched-1',
      policy_name: 'Scheduled Weekend Guard',
      version: 1,
      effective_from: futureStartIso,
      effective_until: null,
      idle_threshold_seconds: 1200,
      enabled: true,
    };
    getPoliciesMock.mockResolvedValueOnce([scheduledPolicy, POLICY_A_V2]);
    updatePolicyMock.mockResolvedValueOnce({ policy_id: 'pol-sched-2', version: 2 });

    render(<PoliciesPage />);
    await screen.findByRole('button', { name: /edit scheduled weekend guard/i });

    fireEvent.click(screen.getByRole('button', { name: /edit scheduled weekend guard/i }));
    const dialog = await screen.findByRole('dialog');

    const scheduleCheckbox = within(dialog).getByLabelText(/schedule future effective start/i);
    expect(scheduleCheckbox).toBeChecked();
    expect(within(dialog).getByLabelText(/effective from/i)).toBeInTheDocument();

    fireEvent.change(within(dialog).getByLabelText(/idle threshold/i), { target: { value: '1500' } });
    fireEvent.click(within(dialog).getByRole('button', { name: /save revision v2/i }));

    await waitFor(() => expect(updatePolicyMock).toHaveBeenCalledTimes(1));
    expect(updatePolicyMock).toHaveBeenCalledWith(
      'pol-sched-1',
      expect.objectContaining({
        policy_name: 'Scheduled Weekend Guard',
        effective_from: futureStartIso,
        idle_threshold_seconds: 1500,
      }),
    );
  });

  it('distinguishes configured, assigned, unconfirmed enforcement, and active override exceptions without inventing enforcement', async () => {
    const restrictedUnobserved: MonitoringPolicy = {
      ...POLICY_A_V2,
      policy_id: 'pol-enforce-req',
      policy_name: 'Strict Lab Guard',
      lab_id: 'LAB-02',
      enforce_restrictions: true,
      restricted_applications: 'discord.exe',
    };
    getPoliciesMock.mockResolvedValueOnce([POLICY_A_V2, restrictedUnobserved]);
    getLabEffectivePolicyMock.mockImplementation(async (labId: string) =>
      labId === 'LAB-01' ? POLICY_A_V2 : restrictedUnobserved,
    );
    getDeviceOverridesMock.mockResolvedValue([
      {
        override_id: 'ovr-1',
        device_id: 'PC-01',
        admin_session_id: 'adm-1',
        reason: 'Special session',
        started_at: '2026-12-09T09:00:00Z',
        expires_at: new Date(Date.now() + 3_600_000).toISOString(),
        status: 'ACTIVE',
      },
    ]);

    render(<PoliciesPage />);
    expect((await screen.findAllByText('Strict Lab Guard')).length).toBeGreaterThan(0);
    // Unobserved enforce_restrictions=true must NOT claim Enforced
    expect(screen.getByText(/Configured \(Unconfirmed\)/i)).toBeInTheDocument();
    expect(screen.getByText(/Assigned \(Pending Telemetry\)/i)).toBeInTheDocument();
    expect(screen.getByText(/1 Approved Exception/i)).toBeInTheDocument();
  });
});
