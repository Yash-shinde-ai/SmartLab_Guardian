import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import LabAssistantPage from './LabAssistantPage';
import { ApiClient } from '../services/api';
import type { ActivityReportResponse, AlertsListResponse, LabSchedule } from '../types/models';

vi.mock('../services/api', () => ({
  ApiClient: {
    getCurrentRole: vi.fn(),
    getLabs: vi.fn(),
    getDevices: vi.fn(),
    getSchedules: vi.fn(),
    getActivityReports: vi.fn(),
    getAlerts: vi.fn(),
    getApplications: vi.fn(),
    getWebActivity: vi.fn(),
    getFileActivity: vi.fn(),
    acknowledgeAlert: vi.fn(),
    resolveAlert: vi.fn(),
  },
}));

const getCurrentRoleMock = vi.mocked(ApiClient.getCurrentRole);
const getLabsMock = vi.mocked(ApiClient.getLabs);
const getDevicesMock = vi.mocked(ApiClient.getDevices);
const getSchedulesMock = vi.mocked(ApiClient.getSchedules);
const getActivityReportsMock = vi.mocked(ApiClient.getActivityReports);
const getAlertsMock = vi.mocked(ApiClient.getAlerts);
const getApplicationsMock = vi.mocked(ApiClient.getApplications);
const getWebActivityMock = vi.mocked(ApiClient.getWebActivity);
const getFileActivityMock = vi.mocked(ApiClient.getFileActivity);
const acknowledgeAlertMock = vi.mocked(ApiClient.acknowledgeAlert);
const resolveAlertMock = vi.mocked(ApiClient.resolveAlert);

function formatClock(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${pad(date.getHours())}:${pad(date.getMinutes())}:00`;
}

function buildLiveSchedule(): LabSchedule {
  const now = new Date();
  const start = new Date(now.getTime() - 30 * 60_000);
  const end = new Date(now.getTime() + 45 * 60_000);
  const wrapsMidnight = start.getDate() !== now.getDate() || end.getDate() !== now.getDate();
  const pad = (n: number) => String(n).padStart(2, '0');
  const todayStr = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;

  return {
    schedule_id: 'sched-live-1',
    lab_id: 'lab-01',
    schedule_name: 'Operating Systems Lab',
    description: 'Practical Session 1',
    weekday: null,
    schedule_date: todayStr,
    start_time: wrapsMidnight ? '00:00:00' : formatClock(start),
    end_time: wrapsMidnight ? '23:59:00' : formatClock(end),
    enabled: true,
    subject_ref: 'CS-301',
    subject_name: 'Operating Systems',
    batch_ref: 'CSE-B1',
    batch_name: 'CSE Batch 1',
  };
}

function renderPage() {
  return render(
    <MemoryRouter>
      <LabAssistantPage />
    </MemoryRouter>,
  );
}

describe('LabAssistantPage component', () => {
  let nowIso = new Date().toISOString();

  beforeEach(() => {
    vi.clearAllMocks();
    nowIso = new Date().toISOString();
    getCurrentRoleMock.mockReturnValue('LAB_ADMIN');
    getLabsMock.mockResolvedValue([
      { lab_id: 'lab-01', name: 'Systems Lab', description: null, total_devices: 10, online_devices: 7 },
    ]);
    getDevicesMock.mockResolvedValue([
      {
        device_id: 'dev-01',
        pc_number: 'PC-01',
        device_name: 'SysPC-01',
        lab_id: 'lab-01',
        lab_name: 'Systems Lab',
        last_seen_at: nowIso,
        state: 'ACTIVE',
        telemetry: {
          event_id: 'tel-1',
          collected_at: nowIso,
          cpu_percent: 32,
          memory_percent: 48,
          disk_percent: 60,
          bytes_sent: 100,
          bytes_received: 200,
          uptime_seconds: 1200,
          is_stale: false,
        },
        activity: { event_id: 'act-1', recorded_at: nowIso, idle_seconds: 10 },
      },
    ]);
    getSchedulesMock.mockResolvedValue([buildLiveSchedule()]);
    const reportList: ActivityReportResponse = {
      items: [
        {
          event_id: 'ev-1',
          source_type: 'SECURITY_EVENT',
          device_id: 'dev-01',
          lab_id: 'lab-01',
          event_type: 'APP_VIOLATION',
          severity: 'HIGH',
          subject_username: 'student_user01',
          occurred_at: nowIso,
          received_at: nowIso,
          attribution_status: 'SCHEDULED',
          schedule_id: 'sched-live-1',
          schedule_name: 'Operating Systems Lab',
          subject_name: 'Operating Systems',
          subject_ref: 'CS-301',
          batch_name: 'CSE Batch 1',
          batch_ref: 'CSE-B1',
          teacher_admin_id: 'teacher-1',
          alert_id: 'alt-1',
          alert_title: 'Restricted application detected',
          alert_severity: 'HIGH',
          details: { process_name: 'steam.exe', policy_id: 'ra-1' },
        },
        {
          event_id: 'ev-2',
          source_type: 'APPLICATION_SESSION',
          device_id: 'dev-01',
          lab_id: 'lab-01',
          event_type: 'APPLICATION_SESSION',
          severity: null,
          subject_username: null,
          occurred_at: nowIso,
          received_at: nowIso,
          attribution_status: 'UNSCHEDULED_LAB_ACTIVITY',
          schedule_id: null,
          schedule_name: null,
          subject_name: null,
          subject_ref: null,
          batch_name: null,
          batch_ref: null,
          teacher_admin_id: null,
          alert_id: null,
          alert_title: null,
          alert_severity: null,
          details: { process_name: 'discord.exe' },
        },
      ],
      total: 2,
      limit: 100,
      offset: 0,
    };
    getActivityReportsMock.mockResolvedValue(reportList);

    const alertList: AlertsListResponse = {
      alerts: [
        {
          alert_id: 'alt-1',
          device_id: 'dev-01',
          pc_number: 'PC-01',
          lab_id: 'lab-01',
          lab_name: 'Systems Lab',
          title: 'Restricted application detected',
          description: 'Detected steam.exe on workstation PC-01.',
          severity: 'HIGH',
          category: 'Security',
          status: 'OPEN',
          source: 'Workstation Agent',
          system_decision: 'APP_VIOLATION',
          created_at: nowIso,
        },
        {
          alert_id: 'alt-2',
          device_id: 'dev-01',
          pc_number: 'PC-01',
          lab_id: 'lab-01',
          lab_name: 'Systems Lab',
          title: 'Unauthorized Access Attempt',
          description:
            "Unauthorized administrator login attempt with username 'secret_login' on workstation PC-01.",
          severity: 'CRITICAL',
          category: 'Security',
          status: 'OPEN',
          source: 'Security Agent',
          system_decision: 'ACCESS BLOCKED',
          created_at: nowIso,
        },
      ],
      summary: {
        critical_count: 1,
        warning_count: 1,
        info_count: 0,
        unresolved_count: 2,
        total_count: 2,
      },
      filtered_count: 2,
      limit: 100,
      offset: 0,
    };
    getAlertsMock.mockResolvedValue(alertList);
    getApplicationsMock.mockResolvedValue([
      {
        event_id: 'app-1',
        device_id: 'dev-01',
        device_session_id: 'sess-1',
        process_name: 'code.exe',
        started_at: nowIso,
        ended_at: undefined,
        duration_seconds: 600,
      },
    ]);
    getWebActivityMock.mockResolvedValue([
      {
        event_id: 'web-1',
        device_id: 'dev-01',
        device_session_id: 'sess-1',
        browser: 'Chrome',
        domain: 'docs.python.org',
        url_path: '/3/',
        timestamp: nowIso,
      },
    ]);
    getFileActivityMock.mockResolvedValue([]);
  });

  it('denies STUDENT and SUBJECT_TEACHER roles cleanly without hitting backend APIs', () => {
    getCurrentRoleMock.mockReturnValue('STUDENT');
    const { unmount } = renderPage();

    expect(screen.getByRole('alert')).toHaveTextContent('Lab Assistant Access Restricted');
    expect(getLabsMock).not.toHaveBeenCalled();
    expect(getActivityReportsMock).not.toHaveBeenCalled();
    unmount();

    getCurrentRoleMock.mockReturnValue('SUBJECT_TEACHER');
    renderPage();
    expect(screen.getByRole('alert')).toHaveTextContent('Lab Assistant Access Restricted');
    expect(getActivityReportsMock).not.toHaveBeenCalled();
  });

  it('shows live practical, today schedules, scheduled vs unscheduled reports, telemetry, and alert triage for LAB_ADMIN', async () => {
    const user = userEvent.setup();
    acknowledgeAlertMock.mockResolvedValue({
      alert_id: 'alt-1',
      device_id: 'dev-01',
      pc_number: 'PC-01',
      lab_id: 'lab-01',
      lab_name: 'Systems Lab',
      title: 'Restricted application detected',
      description: 'Detected steam.exe on workstation PC-01.',
      severity: 'HIGH',
      category: 'Security',
      status: 'ACKNOWLEDGED',
      source: 'Workstation Agent',
      system_decision: 'APP_VIOLATION',
      created_at: nowIso,
    });
    resolveAlertMock.mockResolvedValue({
      alert_id: 'alt-1',
      device_id: 'dev-01',
      pc_number: 'PC-01',
      lab_id: 'lab-01',
      lab_name: 'Systems Lab',
      title: 'Restricted application detected',
      description: 'Detected steam.exe on workstation PC-01.',
      severity: 'HIGH',
      category: 'Security',
      status: 'RESOLVED',
      source: 'Workstation Agent',
      system_decision: 'APP_VIOLATION',
      created_at: nowIso,
    });

    renderPage();

    expect(await screen.findByText('student_user01', {}, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.getAllByText('Operating Systems Lab').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Live Now').length).toBeGreaterThan(0);
    expect(screen.getByText('Unscheduled Activity')).toBeInTheDocument();
    expect(await screen.findByText('code.exe', {}, { timeout: 4000 })).toBeInTheDocument();

    expect(screen.queryByText('secret_login')).not.toBeInTheDocument();
    expect(
      screen.getByText('Unauthorized administrator login attempt on workstation PC-01.'),
    ).toBeInTheDocument();

    // Filter by Subject passes subject_ref directly to getActivityReports
    await user.selectOptions(screen.getByLabelText('Filter lab assistant view by subject'), 'CS-301');
    await waitFor(() => {
      expect(getActivityReportsMock).toHaveBeenLastCalledWith(
        expect.objectContaining({ subject_ref: 'CS-301' }),
      );
    });

    // Inspect Web Activity tab
    await user.click(screen.getByRole('button', { name: /Web Activity/i }));
    expect(await screen.findByText('docs.python.org')).toBeInTheDocument();

    // Acknowledge and Resolve first open alert
    const ackButtons = screen.getAllByRole('button', { name: /Acknowledge/i });
    await user.click(ackButtons[0]);
    await waitFor(() => expect(acknowledgeAlertMock).toHaveBeenCalledWith('alt-1'));
    expect(await screen.findByRole('status')).toHaveTextContent(/ACKNOWLEDGED/);

    const resolveButtons = screen.getAllByRole('button', { name: /Resolve/i });
    await user.click(resolveButtons[0]);
    await waitFor(() => expect(resolveAlertMock).toHaveBeenCalledWith('alt-1'));
    expect(await screen.findByRole('status')).toHaveTextContent(/RESOLVED/);
  });

  it('supports LAB_ASSISTANT via /activity/reports without calling admin-only /labs, /devices, /schedules, or /alerts endpoints', async () => {
    getCurrentRoleMock.mockReturnValue('LAB_ASSISTANT');
    getActivityReportsMock.mockResolvedValue({
      items: [
        {
          event_id: 'ev-assistant-1',
          source_type: 'SECURITY_EVENT',
          device_id: 'dev-01',
          lab_id: 'lab-01',
          event_type: 'APP_VIOLATION',
          severity: 'HIGH',
          subject_username: 'leaked_should_hide',
          occurred_at: nowIso,
          received_at: nowIso,
          attribution_status: 'SCHEDULED',
          schedule_id: 'sched-live-1',
          schedule_name: 'Operating Systems Lab',
          subject_name: 'Operating Systems',
          subject_ref: 'CS-301',
          batch_name: 'CSE Batch 1',
          batch_ref: 'CSE-B1',
          teacher_admin_id: 'teacher-1',
          alert_id: 'alt-1',
          alert_title: 'Restricted application detected',
          alert_severity: 'HIGH',
          details: { process_name: 'steam.exe' },
        },
      ],
      total: 1,
      limit: 100,
      offset: 0,
    });

    renderPage();

    expect(await screen.findByText('steam.exe')).toBeInTheDocument();
    expect(screen.getByText('Username hidden for your role')).toBeInTheDocument();
    expect(screen.queryByText('leaked_should_hide')).not.toBeInTheDocument();
    expect(screen.getAllByText('Restricted application detected').length).toBeGreaterThanOrEqual(1);

    expect(getLabsMock).not.toHaveBeenCalled();
    expect(getDevicesMock).not.toHaveBeenCalled();
    expect(getSchedulesMock).not.toHaveBeenCalled();
    expect(getAlertsMock).not.toHaveBeenCalled();
  });

  it('hides usernames and suppresses alert mutations for FACULTY and disables empty subject/batch filters', async () => {
    getCurrentRoleMock.mockReturnValue('FACULTY');
    getSchedulesMock.mockResolvedValue([
      {
        ...buildLiveSchedule(),
        subject_name: null,
        subject_ref: null,
        batch_name: null,
        batch_ref: null,
      },
    ]);
    getActivityReportsMock.mockResolvedValue({
      items: [
        {
          event_id: 'ev-fac-1',
          source_type: 'APPLICATION_SESSION',
          device_id: 'dev-01',
          lab_id: 'lab-01',
          event_type: 'APPLICATION_SESSION',
          severity: null,
          subject_username: 'faculty_should_hide',
          occurred_at: nowIso,
          received_at: nowIso,
          attribution_status: 'UNSCHEDULED_LAB_ACTIVITY',
          schedule_id: null,
          schedule_name: null,
          subject_name: null,
          subject_ref: null,
          batch_name: null,
          batch_ref: null,
          teacher_admin_id: null,
          alert_id: null,
          alert_title: null,
          alert_severity: null,
          details: { process_name: 'python.exe' },
        },
      ],
      total: 1,
      limit: 100,
      offset: 0,
    });

    renderPage();

    expect(await screen.findByText('Username hidden for your role')).toBeInTheDocument();
    expect(screen.queryByText('faculty_should_hide')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Acknowledge/i })).not.toBeInTheDocument();

    const subjectSelect = screen.getByLabelText('Filter lab assistant view by subject');
    const batchSelect = screen.getByLabelText('Filter lab assistant view by batch');
    expect(subjectSelect).toBeDisabled();
    expect(batchSelect).toBeDisabled();
    expect(within(subjectSelect).getByText(/None configured yet/i)).toBeInTheDocument();
  });
});
