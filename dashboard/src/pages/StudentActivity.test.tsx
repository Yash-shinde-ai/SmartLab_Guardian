import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import StudentActivity from './StudentActivity';

const {
  getDevices,
  getLabs,
  getApplications,
  getMonitoringWebActivity,
  getMonitoringFileActivity,
  getMonitoringAnalytics,
} = vi.hoisted(() => ({
  getDevices: vi.fn(),
  getLabs: vi.fn(),
  getApplications: vi.fn(),
  getMonitoringWebActivity: vi.fn(),
  getMonitoringFileActivity: vi.fn(),
  getMonitoringAnalytics: vi.fn(),
}));

vi.mock('../services/api', () => ({
  ApiClient: {
    getDevices,
    getLabs,
    getApplications,
    getWebActivity: vi.fn(),
    getFileActivity: vi.fn(),
    getMonitoringWebActivity,
    getMonitoringFileActivity,
    getMonitoringAnalytics,
  },
}));

const sampleDevice = {
  device_id: 'device-1',
  pc_number: 'PC-01',
  device_name: 'Lab PC 01',
  lab_name: 'Lab A',
  lab_id: 'LAB-A',
  last_seen_at: '2026-12-09T10:00:00Z',
  state: 'ACTIVE',
  telemetry: null,
  activity: null,
};

const sampleAnalytics = {
  total_browsing_seconds: 185,
  academic_seconds: 125,
  productivity_seconds: 30,
  non_academic_seconds: 20,
  restricted_seconds: 10,
  neutral_seconds: 0,
  idle_seconds: 45,
  total_visits: 2,
  most_visited_websites: [
    { domain: 'docs.python.org', visits: 4, active_duration_seconds: 125, total_duration_seconds: 150, classification: 'ACADEMIC' },
  ],
  top_websites_by_active_duration: [
    { domain: 'docs.python.org', visits: 4, active_duration_seconds: 125, total_duration_seconds: 150, classification: 'ACADEMIC' },
  ],
  classification_breakdown: [
    { classification: 'ACADEMIC', visits: 4, active_duration_seconds: 125 },
  ],
  file_activity_summary: {
    total_events: 3,
    creates: 1,
    modifies: 1,
    renames: 1,
    deletes: 0,
    top_extensions: [{ extension: '.py', count: 2 }],
    top_workstations: [{ device_id: 'device-1', count: 3 }],
  },
  daily_trends: [
    {
      bucket: '2026-12-09',
      academic_seconds: 125,
      non_academic_seconds: 20,
      other_seconds: 40,
      total_active_seconds: 185,
      visits: 2,
      file_events: 3,
    },
  ],
  weekly_trends: [
    {
      bucket: '2026-W50',
      academic_seconds: 125,
      non_academic_seconds: 20,
      other_seconds: 40,
      total_active_seconds: 185,
      visits: 2,
      file_events: 3,
    },
  ],
  policy_disclosure: {
    monitoring_active: true,
    capture_full_url: true,
    privacy_excluded_domains: ['accounts.google.com'],
    incognito_excluded: true,
    screenshots_disabled: true,
    keylogging_disabled: true,
    retention_days: { web: 30, file: 30, security: 30 },
    restricted_domains_count: 1,
  },
};

describe('StudentActivity', () => {
  beforeEach(() => {
    getDevices.mockReset();
    getLabs.mockReset();
    getApplications.mockReset();
    getMonitoringWebActivity.mockReset();
    getMonitoringFileActivity.mockReset();
    getMonitoringAnalytics.mockReset();

    getLabs.mockResolvedValue([{ lab_id: 'LAB-A', name: 'Lab A', description: null, total_devices: 1, online_devices: 1 }]);
    getMonitoringAnalytics.mockResolvedValue(sampleAnalytics);
    getMonitoringWebActivity.mockResolvedValue({ items: [], total: 0, limit: 25, offset: 0 });
    getMonitoringFileActivity.mockResolvedValue({ items: [], total: 0, limit: 25, offset: 0 });
  });

  it('loads real application activity for the selected device', async () => {
    getDevices.mockResolvedValue([sampleDevice]);
    getApplications.mockResolvedValue([
      {
        event_id: 'app-1',
        device_id: 'device-1',
        device_session_id: 'session-1',
        process_name: 'python.exe',
        started_at: '2026-09-15T10:00:00Z',
        ended_at: null,
        duration_seconds: 60,
      },
    ]);
    render(
      <MemoryRouter>
        <StudentActivity />
      </MemoryRouter>,
    );
    await waitFor(() => expect(screen.getByText('python.exe')).toBeInTheDocument());
    expect(screen.queryByText('Visual Studio Code')).not.toBeInTheDocument();
  });

  it('shows an honest empty state when no activity is reported', async () => {
    getDevices.mockResolvedValue([sampleDevice]);
    getApplications.mockResolvedValue([]);
    render(
      <MemoryRouter>
        <StudentActivity />
      </MemoryRouter>,
    );
    await waitFor(() => expect(screen.getByText(/No applications reported/)).toBeInTheDocument());
    expect(screen.getByRole('tab', { name: 'Applications' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'Web Activity' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'File Activity' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Sessions' })).not.toBeInTheDocument();
  });

  it('renders rich web browsing URLs, active durations, privacy policy banner, and domain drilldown drawer', async () => {
    getDevices.mockResolvedValue([sampleDevice]);
    getApplications.mockResolvedValue([]);
    getMonitoringWebActivity.mockResolvedValue({
      items: [
        {
          event_id: 'web-1',
          visit_id: 'visit-1',
          device_id: 'device-1',
          lab_id: 'LAB-A',
          lab_name: 'Lab A',
          device_session_id: 'session-1',
          browser: 'Chrome',
          domain: 'docs.python.org',
          url_path: '/3/library/os.html',
          full_url: 'https://docs.python.org/3/library/os.html',
          page_title: 'os — Miscellaneous operating system interfaces',
          event_type: 'TAB_CLOSED',
          visit_started_at: '2026-12-09T09:55:00Z',
          last_activity_at: '2026-12-09T09:57:05Z',
          ended_at: '2026-12-09T09:57:05Z',
          active_duration_seconds: 125,
          inactive_duration_seconds: 30,
          idle_duration_seconds: 45,
          total_duration_seconds: 200,
          classification: 'ACADEMIC',
          status: 'COMPLETED',
          subject_username: 'student_alice',
          collector: 'browser_extension',
          timestamp: '2026-12-09T09:57:05Z',
        },
        {
          event_id: 'web-2',
          visit_id: 'visit-2',
          device_id: 'device-1',
          lab_id: 'LAB-A',
          lab_name: 'Lab A',
          device_session_id: 'session-1',
          browser: 'Edge',
          domain: 'accounts.google.com',
          url_path: null,
          full_url: null,
          page_title: null,
          event_type: 'PAGE_VISIT',
          visit_started_at: '2026-12-09T09:58:00Z',
          last_activity_at: '2026-12-09T09:58:15Z',
          active_duration_seconds: 15,
          inactive_duration_seconds: 0,
          idle_duration_seconds: 0,
          total_duration_seconds: 15,
          classification: 'NEUTRAL',
          status: 'COMPLETED',
          subject_username: null,
          collector: 'browser_extension',
          timestamp: '2026-12-09T09:58:15Z',
        },
      ],
      total: 2,
      limit: 25,
      offset: 0,
    });

    render(
      <MemoryRouter>
        <StudentActivity />
      </MemoryRouter>,
    );

    expect(await screen.findByText('Institutional Managed-Device Policy Active')).toBeInTheDocument();
    expect(screen.getByText('Incognito excluded')).toBeInTheDocument();
    expect(screen.getByText('No screenshots')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('tab', { name: 'Web Activity' }));

    expect(await screen.findByText('https://docs.python.org/3/library/os.html')).toBeInTheDocument();
    expect(screen.getByText('os — Miscellaneous operating system interfaces')).toBeInTheDocument();
    expect(screen.getByText('student_alice')).toBeInTheDocument();
    expect(screen.getByText('Protected (Role Scope)')).toBeInTheDocument();
    expect(screen.getByText('Omitted (Privacy policy)')).toBeInTheDocument();
    const table = screen.getByRole('table');
    expect(within(table).getByText('2m 5s')).toBeInTheDocument();

    // Open domain drilldown drawer from table
    await userEvent.click(within(table).getByRole('button', { name: 'docs.python.org' }));
    const dialog = await screen.findByRole('dialog', { name: /Website details for docs.python.org/ });
    expect(dialog).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('button', { name: /Filter Web Activity to docs.python.org/ }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('renders rich file activity events including rename transitions and supports operation filter', async () => {
    getDevices.mockResolvedValue([sampleDevice]);
    getApplications.mockResolvedValue([]);
    getMonitoringFileActivity.mockResolvedValue({
      items: [
        {
          event_id: 'file-1',
          device_id: 'device-1',
          lab_id: 'LAB-A',
          lab_name: 'Lab A',
          device_session_id: 'session-1',
          operation: 'FILE_RENAME',
          file_name: 'final_lab.py',
          file_extension: '.py',
          directory: 'C:\\Users\\[redacted]\\Documents',
          previous_file_name: 'draft_lab.py',
          previous_directory: 'C:\\Users\\[redacted]\\Documents',
          process_name: 'code.exe',
          subject_username: null,
          source_mechanism: 'watchdog_rdcw',
          timestamp: '2026-12-09T10:02:00Z',
        },
      ],
      total: 1,
      limit: 25,
      offset: 0,
    });

    render(
      <MemoryRouter>
        <StudentActivity />
      </MemoryRouter>,
    );

    await userEvent.click(screen.getByRole('tab', { name: 'File Activity' }));
    expect(await screen.findByText('draft_lab.py → final_lab.py')).toBeInTheDocument();
    expect(screen.getByText('C:\\Users\\[redacted]\\Documents')).toBeInTheDocument();
    expect(screen.getByText('code.exe')).toBeInTheDocument();

    await userEvent.selectOptions(screen.getByLabelText('Filter by file operation'), 'FILE_RENAME');
    await waitFor(() =>
      expect(getMonitoringFileActivity).toHaveBeenLastCalledWith(
        expect.objectContaining({ operation: 'FILE_RENAME', device_id: 'device-1' }),
      ),
    );
  });
});
