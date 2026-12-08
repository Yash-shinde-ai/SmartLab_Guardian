import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import SecurityActivityPage from './SecurityActivityPage';
import { ApiClient } from '../services/api';
import type { ActivityReportResponse, AlertsListResponse, LabSchedule } from '../types/models';

vi.mock('../services/api', () => ({
  ApiClient: {
    getCurrentRole: vi.fn(),
    getActivityReports: vi.fn(),
    getLabs: vi.fn(),
    getDevices: vi.fn(),
    getAlerts: vi.fn(),
    getSchedules: vi.fn(),
  },
}));

const getCurrentRoleMock = vi.mocked(ApiClient.getCurrentRole);
const getActivityReportsMock = vi.mocked(ApiClient.getActivityReports);
const getLabsMock = vi.mocked(ApiClient.getLabs);
const getDevicesMock = vi.mocked(ApiClient.getDevices);
const getAlertsMock = vi.mocked(ApiClient.getAlerts);
const getSchedulesMock = vi.mocked(ApiClient.getSchedules);

const scheduledOccurredAt = new Date(2026, 11, 7, 10, 30, 0).toISOString();
const unscheduledOccurredAt = new Date(2026, 11, 7, 14, 45, 0).toISOString();

const activeSchedule: LabSchedule = {
  schedule_id: 'sched-cs101',
  lab_id: 'lab-01',
  schedule_name: 'OS Practical Batch A',
  description: 'Morning lab session',
  weekday: null,
  schedule_date: '2026-12-07',
  start_time: '10:00:00',
  end_time: '12:00:00',
  enabled: true,
  subject_ref: 'CS-301',
  subject_name: 'Operating Systems',
  batch_ref: 'BATCH-A',
  batch_name: 'CSE Batch A',
  teacher_admin_id: 'teacher-1',
  workstation_ids: ['dev-01'],
};

const sampleReport: ActivityReportResponse = {
  items: [
    {
      event_id: 'sec-1',
      source_type: 'SECURITY_EVENT',
      device_id: 'dev-01',
      lab_id: 'lab-01',
      event_type: 'APP_VIOLATION',
      severity: 'HIGH',
      subject_username: 'student01',
      occurred_at: scheduledOccurredAt,
      received_at: new Date(Date.parse(scheduledOccurredAt) + 4000).toISOString(),
      attribution_status: 'SCHEDULED',
      schedule_id: 'sched-cs101',
      schedule_name: 'OS Practical Batch A',
      subject_name: 'Operating Systems',
      subject_ref: 'CS-301',
      batch_name: 'CSE Batch A',
      batch_ref: 'BATCH-A',
      teacher_admin_id: 'teacher-1',
      alert_id: 'alt-sec-1',
      alert_title: 'Restricted application detected',
      alert_severity: 'HIGH',
      details: { process_name: 'steam.exe', application_name: 'Steam', policy_id: 'ra-1' },
    },
    {
      event_id: 'app-2',
      source_type: 'APPLICATION_SESSION',
      device_id: 'dev-02',
      lab_id: 'lab-01',
      event_type: 'APPLICATION_SESSION',
      severity: null,
      subject_username: null,
      occurred_at: unscheduledOccurredAt,
      received_at: new Date(Date.parse(unscheduledOccurredAt) + 4000).toISOString(),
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
      details: { process_name: 'discord.exe', attribution_issue: 'AMBIGUOUS_SCHEDULE' },
    },
  ],
  total: 2,
  limit: 25,
  offset: 0,
};

const sampleAlerts: AlertsListResponse = {
  alerts: [
    {
      alert_id: 'alt-sec-1',
      device_id: 'dev-01',
      pc_number: 'PC-01',
      lab_id: 'lab-01',
      lab_name: 'AI Laboratory',
      title: 'Restricted application detected',
      description: 'Detected steam.exe while policy is enabled.',
      severity: 'HIGH',
      category: 'Security',
      status: 'ACKNOWLEDGED',
      source: 'Workstation Agent',
      system_decision: 'APP_VIOLATION',
      created_at: new Date(Date.parse(scheduledOccurredAt) + 3000).toISOString(),
    },
  ],
  summary: {
    critical_count: 0,
    warning_count: 1,
    info_count: 0,
    unresolved_count: 1,
    total_count: 1,
  },
  filtered_count: 1,
  limit: 100,
  offset: 0,
};

function renderPage(initialEntry = '/security-activity') {
  return render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <SecurityActivityPage />
    </MemoryRouter>,
  );
}

describe('SecurityActivityPage component', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    getCurrentRoleMock.mockReturnValue('LAB_ADMIN');
    getActivityReportsMock.mockResolvedValue(sampleReport);
    getLabsMock.mockResolvedValue([
      { lab_id: 'lab-01', name: 'AI Laboratory', description: null, total_devices: 10, online_devices: 8 },
    ]);
    getDevicesMock.mockResolvedValue([
      {
        device_id: 'dev-01',
        pc_number: 'PC-01',
        device_name: 'LabPC-01',
        lab_id: 'lab-01',
        lab_name: 'AI Laboratory',
        last_seen_at: scheduledOccurredAt,
        state: 'ACTIVE',
        telemetry: null,
        activity: null,
      },
      {
        device_id: 'dev-02',
        pc_number: 'PC-02',
        device_name: 'LabPC-02',
        lab_id: 'lab-01',
        lab_name: 'AI Laboratory',
        last_seen_at: unscheduledOccurredAt,
        state: 'ACTIVE',
        telemetry: null,
        activity: null,
      },
    ]);
    getAlertsMock.mockResolvedValue(sampleAlerts);
    getSchedulesMock.mockResolvedValue([activeSchedule]);
  });

  it('denies STUDENT role without issuing activity or metadata requests', () => {
    getCurrentRoleMock.mockReturnValue('STUDENT');
    renderPage();

    expect(screen.getByRole('alert')).toHaveTextContent('Access Restricted');
    expect(getActivityReportsMock).not.toHaveBeenCalled();
    expect(getLabsMock).not.toHaveBeenCalled();
  });

  it('renders loading state initially while querying activity reports', () => {
    getActivityReportsMock.mockReturnValue(new Promise(() => {}));
    renderPage();
    expect(screen.getByText('Loading Security & Activity Reports…')).toBeInTheDocument();
  });

  it('renders authoritative SCHEDULED and UNSCHEDULED_LAB_ACTIVITY rows with schedule context and linked alerts', async () => {
    renderPage();

    expect(await screen.findByText('student01')).toBeInTheDocument();
    const table = screen.getByRole('table');
    expect(within(table).getByText('steam.exe')).toBeInTheDocument();
    expect(within(table).getByText('PC-01')).toBeInTheDocument();
    expect(within(table).getByText('Scheduled Practical')).toBeInTheDocument();
    expect(within(table).getByText('OS Practical Batch A')).toBeInTheDocument();
    expect(within(table).getByText(/CS-301 — Operating Systems/)).toBeInTheDocument();
    expect(within(table).getByText(/BATCH-A — CSE Batch A/)).toBeInTheDocument();

    expect(within(table).getByText('discord.exe')).toBeInTheDocument();
    expect(within(table).getByText('Unscheduled Activity')).toBeInTheDocument();
    expect(within(table).getByText('Ambiguous schedule overlap — recorded unscheduled')).toBeInTheDocument();
    expect(within(table).getAllByText('Student: Unmapped')).toHaveLength(2);

    expect(within(table).getByText('Acknowledged')).toBeInTheDocument();
    expect(within(table).getByRole('link', { name: /^Open Alert$/i })).toHaveAttribute(
      'href',
      '/alerts?category=Security&device_id=dev-01&lab_id=lab-01&alert_id=alt-sec-1',
    );
  });

  it('redacts Windows usernames for SUBJECT_TEACHER and avoids 403-restricted /labs, /devices, /alerts calls', async () => {
    getCurrentRoleMock.mockReturnValue('SUBJECT_TEACHER');
    getActivityReportsMock.mockResolvedValue({
      items: [
        {
          ...sampleReport.items[0],
          subject_username: 'should-never-render',
        },
      ],
      total: 1,
      limit: 25,
      offset: 0,
    });

    renderPage();

    expect(await screen.findByText('Username hidden for your role')).toBeInTheDocument();
    expect(screen.queryByText('should-never-render')).not.toBeInTheDocument();
    expect(screen.getByText('Hidden')).toBeInTheDocument();
    expect(getLabsMock).not.toHaveBeenCalled();
    expect(getDevicesMock).not.toHaveBeenCalled();
    expect(getAlertsMock).not.toHaveBeenCalled();
    expect(getSchedulesMock).toHaveBeenCalledWith('lab-01');
  });

  it('forwards server filters (lab, device, monitoring mode, batch, subject, event type) and pagination to getActivityReports', async () => {
    const user = userEvent.setup();
    renderPage('/security-activity?subject_ref=CS-301');

    await waitFor(() => {
      expect(getActivityReportsMock).toHaveBeenCalledWith(
        expect.objectContaining({ subject_ref: 'CS-301', limit: 25, offset: 0 }),
      );
    });
    expect(await screen.findByText('steam.exe')).toBeInTheDocument();

    getActivityReportsMock.mockResolvedValue({
      items: [sampleReport.items[0]],
      total: 40,
      limit: 25,
      offset: 0,
    });

    await user.selectOptions(screen.getByLabelText('Filter security events by laboratory'), 'lab-01');
    await waitFor(() => {
      expect(getActivityReportsMock).toHaveBeenLastCalledWith(
        expect.objectContaining({ lab_id: 'lab-01', limit: 25, offset: 0 }),
      );
    });

    await user.selectOptions(screen.getByLabelText('Filter by monitoring mode'), 'SCHEDULED');
    await waitFor(() => {
      expect(getActivityReportsMock).toHaveBeenLastCalledWith(
        expect.objectContaining({ lab_id: 'lab-01', scheduled: true, offset: 0 }),
      );
    });

    await user.selectOptions(screen.getByLabelText('Filter security events by batch'), 'BATCH-A');
    await waitFor(() => {
      expect(getActivityReportsMock).toHaveBeenLastCalledWith(
        expect.objectContaining({ batch_ref: 'BATCH-A', offset: 0 }),
      );
    });

    await user.selectOptions(screen.getByLabelText('Filter security events by type'), 'APP_VIOLATION');
    await waitFor(() => {
      expect(getActivityReportsMock).toHaveBeenLastCalledWith(
        expect.objectContaining({ event_type: 'APP_VIOLATION', offset: 0 }),
      );
    });

    await user.click(screen.getByRole('button', { name: 'Next security events page' }));
    await waitFor(() => {
      expect(getActivityReportsMock).toHaveBeenLastCalledWith(
        expect.objectContaining({ limit: 25, offset: 25 }),
      );
    });
  });

  it('renders empty and retryable error states cleanly', async () => {
    const user = userEvent.setup();
    getActivityReportsMock
      .mockRejectedValueOnce(new Error('Activity reports unavailable'))
      .mockResolvedValueOnce({ items: [], total: 0, limit: 25, offset: 0 });
    getAlertsMock.mockRejectedValue(new Error('Alerts unavailable'));
    getSchedulesMock.mockRejectedValue(new Error('Schedules unavailable'));

    renderPage();

    expect(await screen.findByText('Unable to load security activity')).toBeInTheDocument();
    expect(screen.getByText('Activity reports unavailable')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Retry/i }));
    expect(await screen.findByText('No activity or security events recorded')).toBeInTheDocument();
  });
});
