import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import ReportsPage from './ReportsPage';
import { ApiClient } from '../services/api';
import type { DashboardDevice, Lab, ReportResponse } from '../types/models';

vi.mock('../services/api', () => ({
  ApiClient: {
    getCurrentRole: vi.fn(),
    getLabs: vi.fn(),
    getDevices: vi.fn(),
    getReports: vi.fn(),
  },
}));

const getCurrentRoleMock = vi.mocked(ApiClient.getCurrentRole);
const getLabsMock = vi.mocked(ApiClient.getLabs);
const getDevicesMock = vi.mocked(ApiClient.getDevices);
const getReportsMock = vi.mocked(ApiClient.getReports);

const MOCK_LABS: Lab[] = [
  {
    lab_id: 'LAB-01',
    name: 'AI/ML Laboratory',
    description: null,
    total_devices: 2,
    online_devices: 2,
  },
  {
    lab_id: 'LAB-02',
    name: 'Systems Lab',
    description: null,
    total_devices: 1,
    online_devices: 0,
  },
];

const MOCK_DEVICES: DashboardDevice[] = [
  {
    device_id: 'DEV-01',
    pc_number: 'PC-01',
    device_name: 'AI Workstation 01',
    lab_id: 'LAB-01',
    lab_name: 'AI/ML Laboratory',
    last_seen_at: '2026-12-06T08:00:00Z',
    state: 'ACTIVE',
    telemetry: null,
    activity: null,
  },
  {
    device_id: 'DEV-02',
    pc_number: 'PC-02',
    device_name: 'AI Workstation 02',
    lab_id: 'LAB-01',
    lab_name: 'AI/ML Laboratory',
    last_seen_at: '2026-12-06T08:00:00Z',
    state: 'UNKNOWN',
    telemetry: null,
    activity: null,
  },
  {
    device_id: 'DEV-03',
    pc_number: 'PC-03',
    device_name: 'Systems Workstation 03',
    lab_id: 'LAB-02',
    lab_name: 'Systems Lab',
    last_seen_at: null,
    state: 'OFFLINE',
    telemetry: null,
    activity: null,
  },
];

function makeReportResponse(overrides: Partial<ReportResponse> = {}): ReportResponse {
  const base: ReportResponse = {
    category: 'WORKSTATION_ACTIVITY',
    generated_at: '2026-12-06T08:30:00Z',
    timezone: 'UTC',
    reporting_period: 'today',
    start_time: '2026-12-06T00:00:00Z',
    end_time: '2026-12-06T08:30:00Z',
    applied_filters: {
      category: 'WORKSTATION_ACTIVITY',
      time_range: 'today',
      start_time: '2026-12-06T00:00:00Z',
      end_time: '2026-12-06T08:30:00Z',
      lab_id: null,
      lab_name: null,
      device_id: null,
      device_label: null,
      granularity: 'daily',
      status_filter: null,
      severity_filter: null,
      search: null,
    },
    coverage: {
      total_devices_in_scope: 2,
      online_devices: 2,
      offline_devices: 0,
      fresh_telemetry_devices: 1,
      stale_or_missing_telemetry_devices: 1,
      fresh_activity_devices: 1,
      stale_or_missing_activity_devices: 1,
      devices_with_period_evidence: 1,
      data_coverage_percent: 50.0,
      latest_telemetry_at: '2026-12-06T08:29:45Z',
      latest_activity_at: '2026-12-06T08:29:45Z',
      freshness_threshold_seconds: 120,
      offline_threshold_seconds: 30,
      coverage_status: 'PARTIAL',
      data_notes: [
        '1 of 2 workstations have stale or missing resource telemetry (> 120s); stale CPU/RAM/disk values are omitted.',
        'Energy figures are model estimates.',
      ],
    },
    summary: {
      total_labs: 2,
      total_workstations: 2,
      online_workstations: 2,
      offline_workstations: 0,
      active_workstations: 1,
      idle_workstations: 0,
      background_workstations: 0,
      likely_unused_workstations: 0,
      unknown_workstations: 1,
      average_utilization_percent: 68.5,
      active_duration_seconds: 7200,
      idle_duration_seconds: 3310,
      background_work_duration_seconds: 0,
      unused_idle_share_percent: 31.5,
      total_energy_consumed_kwh: 0.34,
      idle_energy_consumed_kwh: 0.06,
      total_potential_energy_avoided_kwh: 0.12,
      estimated_consumption_cost: null,
      potential_cost_avoided: null,
      co2_avoided_kg: 0.098,
      currency: 'INR',
      is_energy_estimated: true,
      is_energy_measured: false,
      physically_verified_power_off: false,
      measurement_type: 'ESTIMATED',
      energy_verification_note: 'Non-metered model estimate.',
      total_alerts: 2,
      open_alerts: 1,
      acknowledged_alerts: 0,
      resolved_alerts: 1,
      critical_alerts: 1,
      warning_alerts: 1,
      info_alerts: 0,
      mean_alert_resolution_minutes: 15.0,
      total_shutdown_events: 1,
      completed_shutdown_events: 1,
      cancelled_shutdown_events: 0,
      failed_shutdown_events: 0,
      simulated_shutdown_events: 0,
      active_overrides_count: 0,
      enabled_schedules_count: 1,
      active_policies_count: 1,
      audit_events_total: 3,
      audit_events_denied: 1,
    },
    audit_access: { authorized: true, reason: null },
    trend_series: [
      {
        label: '2026-12-06',
        bucket_start: '2026-12-06T00:00:00Z',
        bucket_end: '2026-12-06T08:30:00Z',
        primary_value: 2.0,
        secondary_value: 0.9,
        tertiary_value: 0.0,
      },
    ],
    breakdown_series: [
      { name: 'Active', value: 1, tone: 'green' },
      { name: 'Unknown', value: 1, tone: 'purple' },
    ],
    workstation_rows: [
      {
        device_id: 'DEV-01',
        pc_number: 'PC-01',
        device_name: 'AI Workstation 01',
        lab_id: 'LAB-01',
        lab_name: 'AI/ML Laboratory',
        current_state: 'ACTIVE',
        decision: 'KEEP_ON',
        reason: 'RECENT_USER_INPUT',
        telemetry_fresh: true,
        activity_fresh: true,
        cpu_percent: 38.0,
        memory_percent: 54.0,
        disk_percent: 42.0,
        idle_seconds: 12.0,
        active_duration_seconds: 7200,
        idle_duration_seconds: 3310,
        background_work_duration_seconds: 0,
        utilization_percent: 68.5,
        energy_consumed_kwh: 0.34,
        potential_energy_avoided_kwh: 0.12,
        estimated_cost: null,
        shutdown_events_count: 1,
        simulated_events_count: 0,
        active_override_count: 0,
        last_seen_at: '2026-12-06T08:29:45Z',
        data_status: 'MEASURED_TELEMETRY',
      },
      {
        device_id: 'DEV-02',
        pc_number: 'PC-02',
        device_name: 'AI Workstation 02',
        lab_id: 'LAB-01',
        lab_name: 'AI/ML Laboratory',
        current_state: 'UNKNOWN',
        decision: 'KEEP_ON',
        reason: 'ACTIVITY_STALE',
        telemetry_fresh: false,
        activity_fresh: false,
        cpu_percent: null,
        memory_percent: null,
        disk_percent: null,
        idle_seconds: null,
        active_duration_seconds: 0,
        idle_duration_seconds: 0,
        background_work_duration_seconds: 0,
        utilization_percent: null,
        energy_consumed_kwh: 0.0,
        potential_energy_avoided_kwh: 0.0,
        estimated_cost: null,
        shutdown_events_count: 0,
        simulated_events_count: 0,
        active_override_count: 0,
        last_seen_at: '2026-12-06T08:29:45Z',
        data_status: 'STALE',
      },
    ],
    energy_rows: [],
    alert_rows: [],
    audit_rows: [],
    assumptions: {},
  };
  return { ...base, ...overrides };
}

describe('ReportsPage component', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    getCurrentRoleMock.mockReturnValue('SUPER_ADMIN');
    getLabsMock.mockResolvedValue(MOCK_LABS);
    getDevicesMock.mockResolvedValue(MOCK_DEVICES);
    getReportsMock.mockResolvedValue(makeReportResponse());
  });

  it('shows loading skeleton while fetching and renders overview metrics, charts, and stale indicators upon load', async () => {
    getReportsMock.mockReturnValueOnce(new Promise(() => {}));
    const { unmount } = render(<ReportsPage />);
    expect(screen.getByTestId('reports-loading')).toBeInTheDocument();
    await waitFor(() => expect(getLabsMock).toHaveBeenCalled());
    unmount();

    getReportsMock.mockResolvedValueOnce(makeReportResponse());
    render(<ReportsPage />);
    await waitFor(() => expect(screen.getByTestId('reports-overview-grid')).toBeInTheDocument());

    expect(screen.getByTestId('kpi-generated-reports')).toHaveTextContent('0');
    expect(screen.getByTestId('kpi-utilization')).toHaveTextContent('68.5%');
    expect(screen.getByTestId('kpi-energy')).toHaveTextContent('0.34 kWh');
    expect(screen.getByTestId('kpi-coverage')).toHaveTextContent('50%');
    expect(screen.getByText(/ESTIMATED ENERGY/i)).toBeInTheDocument();

    const tableSection = screen.getByTestId('reports-detail-section');
    expect(within(tableSection).getByText('PC-01')).toBeInTheDocument();
    expect(within(tableSection).getByText('38% / 54% / 42%')).toBeInTheDocument();
    expect(within(tableSection).getByText('Unavailable (Stale)')).toBeInTheDocument();
  });

  it('blocks STUDENT/USER mode without requesting operational or audit APIs', () => {
    getCurrentRoleMock.mockReturnValue('STUDENT');
    render(<ReportsPage />);
    expect(screen.getByTestId('reports-unauthorized')).toBeInTheDocument();
    expect(getReportsMock).not.toHaveBeenCalled();
    expect(getLabsMock).not.toHaveBeenCalled();
    expect(getDevicesMock).not.toHaveBeenCalled();
  });

  it('restricts Administrative Audit report category for FACULTY while permitting operational reports', async () => {
    getCurrentRoleMock.mockReturnValue('FACULTY');
    getReportsMock.mockResolvedValue(
      makeReportResponse({
        audit_access: { authorized: false, reason: 'Admin role required' },
        audit_rows: [],
      }),
    );

    render(<ReportsPage />);
    await waitFor(() => expect(screen.getByTestId('reports-overview-grid')).toBeInTheDocument());

    const auditTabBtn = screen.getByTestId('category-ADMINISTRATIVE_AUDIT');
    expect(auditTabBtn).toBeDisabled();

    await userEvent.click(screen.getByTestId('category-ALERTS_INCIDENTS'));
    await waitFor(() =>
      expect(getReportsMock).toHaveBeenLastCalledWith(
        expect.objectContaining({ category: 'ALERTS_INCIDENTS' }),
      ),
    );
  });

  it('validates custom date ranges and sends lab, device, and status filters cleanly', async () => {
    const user = userEvent.setup();
    render(<ReportsPage />);
    await waitFor(() => expect(screen.getByTestId('reports-overview-grid')).toBeInTheDocument());
    await waitFor(() => expect(screen.getByRole('option', { name: 'AI/ML Laboratory' })).toBeInTheDocument());

    // Switch to LAB-01 and verify workstation dropdown filters cleanly
    await user.selectOptions(screen.getByLabelText('Laboratory'), 'LAB-01');
    await waitFor(() =>
      expect(getReportsMock).toHaveBeenLastCalledWith(
        expect.objectContaining({ lab_id: 'LAB-01' }),
      ),
    );

    await user.selectOptions(screen.getByLabelText('Workstation'), 'DEV-01');
    await waitFor(() =>
      expect(getReportsMock).toHaveBeenLastCalledWith(
        expect.objectContaining({ lab_id: 'LAB-01', device_id: 'DEV-01' }),
      ),
    );

    // Custom date range missing dates shows validation error without firing invalid request
    await user.selectOptions(screen.getByLabelText('Reporting Period'), 'custom');
    expect(await screen.findByTestId('reports-validation-error')).toHaveTextContent(
      /Choose both a start date and an end date/i,
    );

    fireEvent.change(screen.getByLabelText('Start Date'), { target: { value: '2026-12-05' } });
    fireEvent.change(screen.getByLabelText('End Date'), { target: { value: '2026-12-02' } });
    expect(await screen.findByTestId('reports-validation-error')).toHaveTextContent(
      /end date must not precede start date/i,
    );

    fireEvent.change(screen.getByLabelText('End Date'), { target: { value: '2026-12-06' } });
    await waitFor(() => expect(screen.queryByTestId('reports-validation-error')).not.toBeInTheDocument());
    await waitFor(() =>
      expect(getReportsMock).toHaveBeenLastCalledWith(
        expect.objectContaining({
          time_range: 'custom',
          start_time: expect.any(String),
          end_time: expect.any(String),
        }),
      ),
    );
  }, 15000);

  it('handles empty datasets without fabricating percentages and retries cleanly on API error', async () => {
    getReportsMock.mockRejectedValueOnce(new Error('Report aggregation timed out'));
    render(<ReportsPage />);

    expect(await screen.findByTestId('reports-error')).toHaveTextContent('Report aggregation timed out');
    expect(screen.getByTestId('export-csv-btn')).toBeDisabled();
    expect(screen.getByTestId('export-pdf-btn')).toBeDisabled();

    getReportsMock.mockResolvedValueOnce(
      makeReportResponse({
        coverage: {
          ...makeReportResponse().coverage,
          total_devices_in_scope: 0,
          online_devices: 0,
          fresh_telemetry_devices: 0,
          fresh_activity_devices: 0,
          devices_with_period_evidence: 0,
          data_coverage_percent: null,
          coverage_status: 'NO_DATA',
          data_notes: ['No active authorized workstations match the current laboratory filter.'],
        },
        summary: {
          ...makeReportResponse().summary,
          total_workstations: 0,
          online_workstations: 0,
          active_workstations: 0,
          average_utilization_percent: null,
          total_energy_consumed_kwh: null,
          total_potential_energy_avoided_kwh: null,
        },
        trend_series: [],
        breakdown_series: [],
        workstation_rows: [],
      }),
    );

    await userEvent.click(screen.getByRole('button', { name: /retry/i }));
    await waitFor(() => expect(screen.getByTestId('kpi-utilization')).toHaveTextContent('Unavailable'));
    expect(screen.getByTestId('kpi-energy')).toHaveTextContent('Unavailable');
    expect(screen.getByTestId('trend-chart-empty')).toBeInTheDocument();
    expect(screen.getByTestId('breakdown-chart-empty')).toBeInTheDocument();
    expect(screen.getByTestId('reports-empty-table')).toBeInTheDocument();
  });

  it('exports CSV and valid PDF matching displayed report metrics and records workspace snapshots', async () => {
    const capturedBlobs: Blob[] = [];
    const createObjectURL = vi.fn((blob: Blob) => {
      capturedBlobs.push(blob);
      return `blob:report-${capturedBlobs.length}`;
    });
    const revokeObjectURL = vi.fn();
    vi.stubGlobal('URL', { createObjectURL, revokeObjectURL });
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});

    getReportsMock.mockResolvedValue(
      makeReportResponse({
        category: 'ALERTS_INCIDENTS',
        applied_filters: {
          ...makeReportResponse().applied_filters,
          category: 'ALERTS_INCIDENTS',
          lab_id: 'LAB-01',
          lab_name: 'AI/ML Laboratory',
        },
        alert_rows: [
          {
            alert_id: 'alt-100',
            title: '=CMD|calc',
            severity: 'CRITICAL',
            category: 'Security',
            status: 'OPEN',
            lab_id: 'LAB-01',
            lab_name: 'AI/ML Laboratory',
            device_id: 'DEV-01',
            pc_number: 'PC-01',
            source: 'Security Monitor',
            system_decision: 'BLOCKED',
            created_at: '2026-12-06T08:15:00Z',
            acknowledged_at: null,
            resolved_at: null,
          },
        ],
      }),
    );

    const user = userEvent.setup();
    render(<ReportsPage />);
    await user.click(await screen.findByTestId('category-ALERTS_INCIDENTS'));
    await waitFor(() => expect(screen.getByText('=CMD|calc')).toBeInTheDocument());

    // CSV export
    await user.click(screen.getByTestId('export-csv-btn'));
    expect(createObjectURL).toHaveBeenCalledTimes(1);
    const csvContent = await new Promise<string>((resolve) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result));
      reader.readAsText(capturedBlobs[0]);
    });
    expect(csvContent).toContain('"report_category","ALERTS_INCIDENTS"');
    expect(csvContent).toContain('"average_utilization_percent","68.5","%"');
    expect(csvContent).toContain('"estimated_consumption_cost","Unavailable","INR"');
    expect(csvContent).toContain('"\'=CMD|calc"');
    expect(screen.getByTestId('kpi-generated-reports')).toHaveTextContent('1');

    // PDF export
    await user.click(screen.getByTestId('export-pdf-btn'));
    expect(createObjectURL).toHaveBeenCalledTimes(2);
    expect(capturedBlobs[1].type).toBe('application/pdf');
    const pdfBytes = new Uint8Array(await capturedBlobs[1].arrayBuffer());
    const pdfText = new TextDecoder('ascii').decode(pdfBytes);
    expect(pdfText.startsWith('%PDF-1.4')).toBe(true);
    expect(pdfText.trimEnd().endsWith('%%EOF')).toBe(true);
    expect(pdfText).toContain('SmartLab Guardian - ALERTS INCIDENTS Report');
    expect(pdfText).toContain('Utilization: 68.5%');
    expect(pdfText).toContain('alt-100');
    expect(screen.getByTestId('kpi-generated-reports')).toHaveTextContent('2');

    // Capture workspace snapshot, view modal, and delete snapshot
    await user.click(screen.getByTestId('generate-snapshot-btn'));
    expect(await screen.findByTestId('reports-history-section')).toBeInTheDocument();
    expect(screen.getByTestId('kpi-generated-reports')).toHaveTextContent('3');

    await user.click(screen.getAllByRole('button', { name: /^View$/i })[0]);
    expect(await screen.findByRole('dialog')).toHaveTextContent('Captured Summary Metrics');
    await user.click(screen.getByRole('button', { name: 'Close preview' }));

    await user.click(screen.getByRole('button', { name: 'Delete RPT-003' }));
    expect(screen.getByTestId('kpi-generated-reports')).toHaveTextContent('2');

    clickSpy.mockRestore();
    vi.unstubAllGlobals();
  }, 15000);

  it('renders Energy Usage and Administrative Audit tables cleanly for authorized admins', async () => {
    const user = userEvent.setup();
    render(<ReportsPage />);
    await waitFor(() => expect(screen.getByTestId('reports-overview-grid')).toBeInTheDocument());

    getReportsMock.mockResolvedValueOnce(
      makeReportResponse({
        category: 'ENERGY_USAGE',
        energy_rows: [
          {
            device_id: 'DEV-01',
            pc_number: 'PC-01',
            device_name: 'AI Workstation 01',
            lab_id: 'LAB-01',
            lab_name: 'AI/ML Laboratory',
            energy_consumed_kwh: 0.45,
            estimated_cost: 3.6,
            saved_hours: 1.5,
            potential_energy_avoided_kwh: 0.15,
            potential_cost_avoided: 1.2,
            co2_avoided_kg: 0.123,
            shutdown_commands_dispatched_count: 1,
            simulated_events_count: 2,
            incomplete_or_failed_events_count: 0,
            active_duration_seconds: 3600,
            idle_duration_seconds: 600,
            background_work_duration_seconds: 0,
            measurement_type: 'ESTIMATED',
          },
        ],
      }),
    );

    await user.click(screen.getByTestId('category-ENERGY_USAGE'));
    await waitFor(() => expect(screen.getByText('0.450 kWh')).toBeInTheDocument());
    expect(screen.getByText('2 simulated excluded')).toBeInTheDocument();

    getReportsMock.mockResolvedValueOnce(
      makeReportResponse({
        category: 'ADMINISTRATIVE_AUDIT',
        audit_rows: [
          {
            event_id: 'aud-901',
            recorded_at: '2026-12-06T08:10:00Z',
            admin_id: 'adm-1',
            admin_username: 'chief_admin',
            admin_role: 'SUPER_ADMIN',
            resource_type: 'POLICY',
            resource_id: 'pol-42',
            resource_lab_id: 'LAB-01',
            lab_name: 'AI/ML Laboratory',
            result: 'ALLOWED',
          },
        ],
      }),
    );

    const auditBtn = screen.getByTestId('category-ADMINISTRATIVE_AUDIT');
    expect(auditBtn).not.toBeDisabled();
    await user.click(auditBtn);
    await waitFor(() => expect(screen.getByText('chief_admin')).toBeInTheDocument());
    expect(screen.getByText('pol-42')).toBeInTheDocument();
  }, 15000);
});
