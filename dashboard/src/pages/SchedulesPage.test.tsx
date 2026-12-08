/**
 * SchedulesPage tests
 *
 * Verifies:
 * - Page loads schedules, monitoring policies, lab coverage, and schedule audit events from API.
 * - Persisted schedule IDs and zero demo fallbacks are used.
 * - Daily, Weekly, and Specific Date schedules work with strict client-side validation.
 * - Edit, enable/disable toggle, and delete call backend APIs and propagate errors clearly.
 * - Partial per-lab failures and page load failures support visible alerts and Retry.
 * - FACULTY sees a read-only view with write actions hidden; LAB_ADMIN / SUPER_ADMIN can manage.
 * - Monitoring policies can be configured and revised per laboratory.
 */
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import SchedulesPage from './SchedulesPage';

const {
  getCurrentRole,
  getLabs,
  getDevices,
  getSchedules,
  getActivityReports,
  createSchedule,
  updateSchedule,
  deleteSchedule,
  getPolicies,
  createPolicy,
  updatePolicy,
  getAuditLogs,
} = vi.hoisted(() => ({
  getCurrentRole: vi.fn(),
  getLabs: vi.fn(),
  getDevices: vi.fn(),
  getSchedules: vi.fn(),
  getActivityReports: vi.fn(),
  createSchedule: vi.fn(),
  updateSchedule: vi.fn(),
  deleteSchedule: vi.fn(),
  getPolicies: vi.fn(),
  createPolicy: vi.fn(),
  updatePolicy: vi.fn(),
  getAuditLogs: vi.fn(),
}));

vi.mock('../services/api', () => ({
  ApiClient: {
    getCurrentRole,
    getLabs,
    getDevices,
    getSchedules,
    getActivityReports,
    createSchedule,
    updateSchedule,
    deleteSchedule,
    getPolicies,
    createPolicy,
    updatePolicy,
    getAuditLogs,
  },
}));

const LAB_A = { lab_id: 'LAB-A', name: 'Alpha Lab', description: null, total_devices: 3, online_devices: 2 };
const LAB_B = { lab_id: 'LAB-B', name: 'Beta Lab', description: null, total_devices: 5, online_devices: 1 };

const SCHEDULE_1 = {
  schedule_id: 'real-uuid-aaaa-bbbb-cccc-ddddeeeeeeee',
  lab_id: 'LAB-A',
  schedule_name: 'Morning Session',
  description: null,
  weekday: 0,
  schedule_date: null,
  start_time: '09:00:00',
  end_time: '12:00:00',
  enabled: true,
};

const SCHEDULE_CREATED = {
  schedule_id: 'real-uuid-1111-2222-3333-444455556666',
  lab_id: 'LAB-A',
  schedule_name: 'New API Schedule',
  description: null,
  weekday: null,
  schedule_date: null,
  start_time: '14:00:00',
  end_time: '16:00:00',
  enabled: true,
};

const POLICY_A = {
  policy_id: 'pol-aaa-111',
  lab_id: 'LAB-A',
  policy_name: 'Alpha Default Policy',
  version: 1,
  effective_from: '2026-10-01T00:00:00Z',
  effective_until: null,
  idle_threshold_seconds: 1800,
  minimum_confidence: 0.75,
  warning_duration_seconds: 120,
  allowed_shutdown_start: '20:00:00',
  allowed_shutdown_end: '06:00:00',
  protected_workloads: 'python.exe',
  presence_required: true,
  enabled: true,
  created_by: 'admin-1',
};

const AUDIT_EVENT_1 = {
  event_id: 'aud-1',
  admin_id: 'admin-1',
  admin_username: 'superadmin',
  resource_type: 'SCHEDULE',
  resource_id: SCHEDULE_1.schedule_id,
  resource_lab_id: 'LAB-A',
  result: 'ALLOWED',
  recorded_at: '2026-10-05T10:15:00Z',
};

describe('SchedulesPage', () => {
  beforeEach(() => {
    getCurrentRole.mockReset().mockReturnValue('SUPER_ADMIN');
    getLabs.mockReset();
    getDevices.mockReset().mockResolvedValue([]);
    getSchedules.mockReset();
    getActivityReports.mockReset().mockResolvedValue({ items: [], total: 0, limit: 500, offset: 0 });
    createSchedule.mockReset();
    updateSchedule.mockReset();
    deleteSchedule.mockReset();
    getPolicies.mockReset().mockResolvedValue([]);
    createPolicy.mockReset();
    updatePolicy.mockReset();
    getAuditLogs.mockReset().mockResolvedValue([]);
  });

  it('loads and displays schedules, lab coverage, policy info, and real audit logs', async () => {
    getLabs.mockResolvedValue([LAB_A]);
    getSchedules.mockResolvedValue([SCHEDULE_1]);
    getPolicies.mockResolvedValue([POLICY_A]);
    getAuditLogs.mockResolvedValue([AUDIT_EVENT_1]);

    render(<SchedulesPage />);

    expect(screen.getByText(/loading schedules from database/i)).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getByText('Morning Session')).toBeInTheDocument();
    });

    expect(getLabs).toHaveBeenCalledTimes(1);
    expect(getSchedules).toHaveBeenCalledWith('LAB-A');
    expect(getPolicies).toHaveBeenCalledTimes(1);
    expect(getAuditLogs).toHaveBeenCalledWith({ limit: 8, resource_type: 'SCHEDULE' });

    expect(screen.getByText(/lab-wide \(3 workstations\)/i)).toBeInTheDocument();
    expect(screen.getByText(/Alpha Default Policy \(v1\)/i)).toBeInTheDocument();
    expect(screen.getByText(/actor: superadmin/i)).toBeInTheDocument();
    expect(screen.getByText(/ALLOWED/)).toBeInTheDocument();
  });

  it('shows the server-persisted schedule ID, not a fake local ID', async () => {
    getLabs.mockResolvedValue([LAB_A]);
    getSchedules.mockResolvedValue([SCHEDULE_1]);

    render(<SchedulesPage />);

    await waitFor(() => screen.getByText('Morning Session'));

    const truncated = SCHEDULE_1.schedule_id.slice(0, 8);
    expect(screen.getAllByText(new RegExp(truncated)).length).toBeGreaterThan(0);
    expect(screen.queryByText(/SCH-\d+/)).toBeNull();
  });

  it('does not fall back to hardcoded demo schedules on empty API response', async () => {
    getLabs.mockResolvedValue([LAB_A]);
    getSchedules.mockResolvedValue([]);

    render(<SchedulesPage />);

    await waitFor(() => screen.getByText(/no schedules yet/i));

    expect(screen.queryByText('Morning Practical')).toBeNull();
    expect(screen.queryByText('End of Day Shutdown')).toBeNull();
    expect(screen.queryByText('Energy Saving Warning')).toBeNull();
    expect(screen.getByText(/no recent schedule audit events recorded yet/i)).toBeInTheDocument();
  });

  it('shows an error message on load failure and retries in place', async () => {
    getLabs.mockRejectedValueOnce(new Error('Unable to load schedules'));
    getLabs.mockResolvedValueOnce([LAB_A]);
    getSchedules.mockResolvedValueOnce([SCHEDULE_1]);

    render(<SchedulesPage />);

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(/unable to load schedules/i);
    });

    fireEvent.click(screen.getByRole('button', { name: /retry/i }));

    await waitFor(() => {
      expect(screen.getByText('Morning Session')).toBeInTheDocument();
    });
    expect(getLabs).toHaveBeenCalledTimes(2);
  });

  it('surfaces partial per-lab schedule loading errors without dropping loaded labs', async () => {
    getLabs.mockResolvedValue([LAB_A, LAB_B]);
    getSchedules.mockImplementation(async (labId: string) => {
      if (labId === 'LAB-B') throw new Error('Forbidden');
      return [SCHEDULE_1];
    });

    render(<SchedulesPage />);

    await waitFor(() => {
      expect(screen.getByText('Morning Session')).toBeInTheDocument();
    });
    expect(screen.getByRole('alert')).toHaveTextContent(/failed to load schedules for beta lab/i);
  });

  it('validates schedule form inputs and supports Specific Date schedule creation', async () => {
    getLabs.mockResolvedValue([LAB_A]);
    getSchedules.mockResolvedValue([]);
    createSchedule.mockResolvedValue({
      ...SCHEDULE_CREATED,
      schedule_name: 'Exam Window',
      schedule_date: '2026-09-15',
      weekday: null,
      start_time: '10:00:00',
      end_time: '12:00:00',
    });

    render(<SchedulesPage />);
    await waitFor(() => screen.getByText(/no schedules yet/i));

    fireEvent.click(screen.getByRole('button', { name: /create schedule/i }));
    const dialog = screen.getByRole('dialog');

    // Empty name validation
    fireEvent.click(within(dialog).getByRole('button', { name: /create schedule/i }));
    expect(within(dialog).getByRole('alert')).toHaveTextContent(/schedule name is required/i);
    expect(createSchedule).not.toHaveBeenCalled();

    // Select Specific Date without date
    fireEvent.change(within(dialog).getByPlaceholderText(/e.g. Morning Practical/i), {
      target: { value: 'Exam Window' },
    });
    fireEvent.change(within(dialog).getByLabelText(/schedule cadence/i), {
      target: { value: 'date' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: /create schedule/i }));
    expect(within(dialog).getByRole('alert')).toHaveTextContent(/select a specific schedule date/i);

    // Invalid time window
    fireEvent.change(within(dialog).getByLabelText(/specific date/i), {
      target: { value: '2026-09-15' },
    });
    fireEvent.change(within(dialog).getByLabelText(/start time/i), { target: { value: '14:00' } });
    fireEvent.change(within(dialog).getByLabelText(/end time/i), { target: { value: '12:00' } });
    fireEvent.click(within(dialog).getByRole('button', { name: /create schedule/i }));
    expect(within(dialog).getByRole('alert')).toHaveTextContent(/end time must be strictly after start time/i);
    expect(createSchedule).not.toHaveBeenCalled();

    // Valid times
    fireEvent.change(within(dialog).getByLabelText(/start time/i), { target: { value: '10:00' } });
    fireEvent.change(within(dialog).getByLabelText(/end time/i), { target: { value: '12:00' } });
    fireEvent.click(within(dialog).getByRole('button', { name: /create schedule/i }));

    await waitFor(() => {
      expect(createSchedule).toHaveBeenCalledWith('LAB-A', {
        lab_id: 'LAB-A',
        schedule_name: 'Exam Window',
        description: null,
        weekday: null,
        schedule_date: '2026-09-15',
        start_time: '10:00:00',
        end_time: '12:00:00',
        enabled: true,
      });
    });

    await waitFor(() => {
      expect(screen.getByText('Exam Window')).toBeInTheDocument();
      expect(screen.getByText('On 2026-09-15')).toBeInTheDocument();
    });
  });

  it('calls updateSchedule API on edit and on enable/disable toggle', async () => {
    const edited = { ...SCHEDULE_1, schedule_name: 'Updated Morning Session' };
    const toggled = { ...edited, enabled: false };
    getLabs.mockResolvedValue([LAB_A]);
    getSchedules.mockResolvedValue([SCHEDULE_1]);
    updateSchedule.mockResolvedValueOnce(edited).mockResolvedValueOnce(toggled);

    render(<SchedulesPage />);
    await waitFor(() => screen.getByText('Morning Session'));

    fireEvent.click(screen.getByRole('button', { name: /actions for morning session/i }));
    fireEvent.click(screen.getByRole('menuitem', { name: /edit/i }));

    const dialog = screen.getByRole('dialog');
    fireEvent.change(within(dialog).getByPlaceholderText(/e.g. Morning Practical/i), {
      target: { value: 'Updated Morning Session' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: /save changes/i }));

    await waitFor(() => {
      expect(screen.getByText('Updated Morning Session')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /actions for updated morning session/i }));
    fireEvent.click(screen.getByRole('menuitem', { name: /disable/i }));

    await waitFor(() => {
      expect(updateSchedule).toHaveBeenLastCalledWith(
        SCHEDULE_1.schedule_id,
        expect.objectContaining({ enabled: false }),
      );
    });
    await waitFor(() => {
      expect(within(screen.getByRole('table')).getByText('INACTIVE')).toBeInTheDocument();
    });
  });

  it('calls deleteSchedule API and preserves row if deletion fails', async () => {
    getLabs.mockResolvedValue([LAB_A]);
    getSchedules.mockResolvedValue([SCHEDULE_1]);
    deleteSchedule
      .mockRejectedValueOnce(new Error('Unable to delete schedule'))
      .mockResolvedValueOnce(undefined);

    render(<SchedulesPage />);
    await waitFor(() => screen.getByText('Morning Session'));

    // Failure case
    fireEvent.click(screen.getByRole('button', { name: /actions for morning session/i }));
    fireEvent.click(screen.getByRole('menuitem', { name: /delete/i }));
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: /delete schedule/i }));

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(/unable to delete schedule/i);
    });
    expect(screen.getByText('Morning Session')).toBeInTheDocument();

    // Success case
    fireEvent.click(screen.getByRole('button', { name: /actions for morning session/i }));
    fireEvent.click(screen.getByRole('menuitem', { name: /delete/i }));
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: /delete schedule/i }));

    await waitFor(() => {
      expect(screen.queryByText('Morning Session')).toBeNull();
    });
  });

  it('enforces FACULTY read-only mode by hiding create, row actions, and policy write buttons', async () => {
    getCurrentRole.mockReturnValue('FACULTY');
    getLabs.mockResolvedValue([LAB_A]);
    getSchedules.mockResolvedValue([SCHEDULE_1]);
    getPolicies.mockResolvedValue([POLICY_A]);

    render(<SchedulesPage />);

    await waitFor(() => {
      expect(screen.getByText('Morning Session')).toBeInTheDocument();
    });

    expect(screen.getByRole('status')).toHaveTextContent(/read-only view \(FACULTY\)/i);
    expect(screen.queryByRole('button', { name: /create schedule/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /actions for/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /revise policy/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /configure policy/i })).toBeNull();
  });

  it('configures and revises laboratory monitoring policies via backend API', async () => {
    const revisedPolicy = { ...POLICY_A, policy_id: 'pol-aaa-222', version: 2, idle_threshold_seconds: 2400 };
    getLabs.mockResolvedValue([LAB_A]);
    getSchedules.mockResolvedValue([SCHEDULE_1]);
    getPolicies
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([POLICY_A])
      .mockResolvedValueOnce([POLICY_A, revisedPolicy]);
    createPolicy.mockResolvedValue({ policy_id: 'pol-aaa-111', version: 1 });
    updatePolicy.mockResolvedValue({ policy_id: 'pol-aaa-222', version: 2 });

    render(<SchedulesPage />);
    await waitFor(() => screen.getByText('Morning Session'));

    // Configure initial policy
    fireEvent.click(screen.getByRole('button', { name: /configure policy \(alpha lab\)/i }));
    const createDialog = screen.getByRole('dialog');
    fireEvent.change(within(createDialog).getByLabelText(/protected workloads/i), {
      target: { value: 'python.exe, matlab.exe' },
    });
    fireEvent.click(within(createDialog).getByLabelText(/configure allowed shutdown window/i));
    fireEvent.click(within(createDialog).getByRole('button', { name: /save policy/i }));

    await waitFor(() => {
      expect(createPolicy).toHaveBeenCalledWith(
        expect.objectContaining({
          lab_id: 'LAB-A',
          policy_name: 'Alpha Lab Policy',
          idle_threshold_seconds: 1800,
          warning_duration_seconds: 120,
          allowed_shutdown_start: '20:00:00',
          allowed_shutdown_end: '06:00:00',
          protected_workloads: ['python.exe', 'matlab.exe'],
          presence_required: true,
          enabled: true,
        }),
      );
    });

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /revise policy \(alpha lab\)/i })).toBeInTheDocument();
    });

    // Revise existing policy
    fireEvent.click(screen.getByRole('button', { name: /revise policy \(alpha lab\)/i }));
    const reviseDialog = screen.getByRole('dialog');
    fireEvent.change(within(reviseDialog).getByLabelText(/idle threshold \(seconds\)/i), {
      target: { value: '2400' },
    });
    fireEvent.click(within(reviseDialog).getByRole('button', { name: /save revision/i }));

    await waitFor(() => {
      expect(updatePolicy).toHaveBeenCalledWith(
        'pol-aaa-111',
        expect.objectContaining({
          lab_id: 'LAB-A',
          idle_threshold_seconds: 2400,
        }),
      );
    });
    await waitFor(() => {
      expect(screen.getByText('v2 active')).toBeInTheDocument();
    });
  });

  it('filters Today and Live Now schedule windows and shows optional backend practical metadata when present', async () => {
    const now = new Date();
    const start = new Date(now.getTime() - 20 * 60_000);
    const end = new Date(now.getTime() + 40 * 60_000);
    const pad = (n: number) => String(n).padStart(2, '0');
    const wrapsMidnight = start.getDate() !== now.getDate() || end.getDate() !== now.getDate();
    const todayStr = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;

    getLabs.mockResolvedValue([LAB_A]);
    getSchedules.mockResolvedValue([
      {
        ...SCHEDULE_1,
        schedule_id: 'sched-live-now',
        schedule_name: 'Live Practical Slot',
        weekday: null,
        schedule_date: todayStr,
        start_time: wrapsMidnight ? '00:00:00' : `${pad(start.getHours())}:${pad(start.getMinutes())}:00`,
        end_time: wrapsMidnight ? '23:59:00' : `${pad(end.getHours())}:${pad(end.getMinutes())}:00`,
        subject_name: 'DBMS',
        subject_ref: 'CS-401',
        batch_name: 'Batch-B',
        batch_ref: 'BATCH-B',
        teacher_name: 'Prof. Rao',
        workstation_ids: ['PC-01', 'PC-02'],
      },
      {
        ...SCHEDULE_CREATED,
        schedule_id: 'sched-other-day',
        schedule_name: 'Past Specific Slot',
        weekday: null,
        schedule_date: '2020-01-01',
      },
    ]);

    render(<SchedulesPage />);
    expect(await screen.findByText('Live Practical Slot')).toBeInTheDocument();
    expect(screen.getByText(/CS-401 — DBMS · BATCH-B — Batch-B · Prof. Rao/)).toBeInTheDocument();
    expect(screen.getByText(/2 assigned workstations/)).toBeInTheDocument();
    expect(within(screen.getByRole('table')).getByText('Live Now')).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('Filter by schedule window'), {
      target: { value: 'Live Now' },
    });

    await waitFor(() => {
      expect(screen.getByText('Live Practical Slot')).toBeInTheDocument();
      expect(screen.queryByText('Past Specific Slot')).not.toBeInTheDocument();
    });
  });

  it('creates a practical schedule with subject, batch, teacher, and workstation scope', async () => {
    getLabs.mockResolvedValue([LAB_A]);
    getDevices.mockResolvedValue([
      {
        device_id: 'dev-01',
        pc_number: 'PC-01',
        device_name: 'LabPC-01',
        lab_id: 'LAB-A',
        lab_name: 'Alpha Lab',
        last_seen_at: '2026-12-07T10:00:00Z',
        state: 'ACTIVE',
        telemetry: null,
        activity: null,
      },
    ]);
    getSchedules.mockResolvedValue([]);
    createSchedule.mockResolvedValue({
      ...SCHEDULE_CREATED,
      schedule_name: 'CN Practical',
      subject_name: 'Computer Networks',
      subject_ref: 'CS-305',
      batch_name: 'Batch A',
      batch_ref: 'CSE-A',
      teacher_admin_id: 'teacher-7',
      workstation_ids: ['dev-01'],
    });

    render(<SchedulesPage />);
    await waitFor(() => expect(screen.getByText('No schedules yet')).toBeInTheDocument());

    fireEvent.click(screen.getByRole('button', { name: /create schedule/i }));
    const dialog = screen.getByRole('dialog');
    fireEvent.change(within(dialog).getByLabelText('Schedule Name'), { target: { value: 'CN Practical' } });
    fireEvent.change(within(dialog).getByLabelText('Subject Name (Optional)'), { target: { value: 'Computer Networks' } });
    fireEvent.change(within(dialog).getByLabelText('Subject Code / Ref (Optional)'), { target: { value: 'CS-305' } });
    fireEvent.change(within(dialog).getByLabelText('Batch Name (Optional)'), { target: { value: 'Batch A' } });
    fireEvent.change(within(dialog).getByLabelText('Batch Code / Ref (Optional)'), { target: { value: 'CSE-A' } });
    fireEvent.change(within(dialog).getByLabelText('Teacher Admin ID (Optional)'), { target: { value: 'teacher-7' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'PC-01' }));
    fireEvent.click(within(dialog).getByRole('button', { name: /^create schedule$/i }));

    await waitFor(() => {
      expect(createSchedule).toHaveBeenCalledWith(
        'LAB-A',
        expect.objectContaining({
          schedule_name: 'CN Practical',
          subject_name: 'Computer Networks',
          subject_ref: 'CS-305',
          batch_name: 'Batch A',
          batch_ref: 'CSE-A',
          teacher_admin_id: 'teacher-7',
          workstation_ids: ['dev-01'],
        }),
      );
    });
  });

  it('allows SUBJECT_TEACHER read-only schedule view via activity-discovered labs without calling /labs', async () => {
    getCurrentRole.mockReturnValue('SUBJECT_TEACHER');
    getActivityReports.mockResolvedValue({
      items: [
        {
          event_id: 'ev-st-1',
          source_type: 'APPLICATION_SESSION',
          device_id: 'dev-01',
          lab_id: 'LAB-A',
          event_type: 'APPLICATION_SESSION',
          severity: null,
          subject_username: null,
          occurred_at: '2026-12-07T10:00:00Z',
          received_at: '2026-12-07T10:00:05Z',
          attribution_status: 'SCHEDULED',
          schedule_id: SCHEDULE_1.schedule_id,
          schedule_name: 'Morning Session',
          subject_name: 'Operating Systems',
          subject_ref: 'CS-301',
          batch_name: 'CSE-A',
          batch_ref: 'BATCH-A',
          teacher_admin_id: 'teacher-1',
          alert_id: null,
          alert_title: null,
          alert_severity: null,
          details: {},
        },
      ],
      total: 1,
      limit: 500,
      offset: 0,
    });
    getSchedules.mockResolvedValue([SCHEDULE_1]);

    render(<SchedulesPage />);

    expect(await screen.findByText('Morning Session')).toBeInTheDocument();
    expect(getLabs).not.toHaveBeenCalled();
    expect(getSchedules).toHaveBeenCalledWith('LAB-A');
    expect(screen.queryByRole('button', { name: /create schedule/i })).not.toBeInTheDocument();
  });
});
