import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import AppRouter from '../router';

const future = () => new Date(Date.now() + 30 * 60000).toISOString();
const now = () => new Date().toISOString();

function overviewPayload() {
  return {
    generated_at: now(),
    labs: [{ lab_id: 'LAB-1', name: 'Lab 1', active: true }],
    counts: { registered: 1, online: 1, offline: 0 },
    health: { api: 'ok', database: 'ok', schema_revision: 'a8d4f1c2e903', response_time_ms: 2, uptime_seconds: 120 },
    devices: [
      {
        device_id: 'PC-01',
        pc_number: 'PC-01',
        device_name: 'PC-01',
        lab_id: 'LAB-1',
        lab_name: 'Lab 1',
        last_seen_at: now(),
        online: true,
        latest_telemetry: {
          collected_at: now(),
          cpu_percent: 18,
          memory_percent: 42,
          disk_percent: 50,
          bytes_sent: 100,
          bytes_received: 200,
          uptime_seconds: 600,
        },
      },
    ],
    alerts: [],
    help_queue: [],
  };
}

class SilentSocket {
  onopen: (() => void) | null = null;
  onmessage: (() => void) | null = null;
  onclose: (() => void) | null = null;
  send() {}
  close() {}
}

function setupMockFetch(routes: Record<string, unknown> = {}, role = 'SUPER_ADMIN') {
  const all: Record<string, unknown> = {
    '/api/v1/auth/admin/session': { admin_id: 'a1', username: 'admin', role, expires_at: future() },
    '/api/v1/admin/overview': overviewPayload(),
    '/api/v1/labs': [{ lab_id: 'LAB-1', name: 'Lab 1', description: null, total_devices: 1, online_devices: 1 }],
    '/api/v1/devices': [
      {
        device_id: 'PC-01',
        pc_number: 'PC-01',
        device_name: 'PC-01',
        lab_id: 'LAB-1',
        lab_name: 'Lab 1',
        state: 'ACTIVE',
        last_seen_at: now(),
        telemetry: { cpu_percent: 18, memory_percent: 42, disk_percent: 50 },
      },
    ],
    '/api/v1/alerts': {
      alerts: [],
      summary: { critical_count: 0, warning_count: 0, info_count: 0, unresolved_count: 0, total_count: 0 },
      filtered_count: 0,
      limit: 15,
      offset: 0,
    },
    '/api/v1/admin/security-events': { items: [], total: 0, offset: 0, limit: 20 },
    '/api/v1/activity/reports': { items: [], total: 0, limit: 50, offset: 0 },
    '/api/v1/intelligence/scheduled-activity': { sessions: [], pages: [] },
    '/api/v1/diagnostics/presence': {
      device_id: 'PC-01',
      monitoring_enabled: false,
      camera_available: false,
      camera_status: 'UNAVAILABLE',
      error_code: 'DISABLED',
      error_message: null,
      person_present: null,
      presence_confidence: null,
      fps: null,
      inference_latency_ms: null,
      people_count: null,
      observed_at: null,
      updated_at: now(),
    },
    '/api/v1/admin/commands': [],
    '/api/v1/admin/exam-mode': [],
    '/api/v1/admin/vision': { labs: [{ lab_id: 'LAB-1', name: 'Lab 1', vision_enabled: false, exam_mode: false }], devices: [] },
    '/api/v1/policies': [],
    '/api/v1/security/restricted-applications': { items: [], total: 0, limit: 50, offset: 0 },
    '/api/v1/analytics/reports': {
      category: 'WORKSTATION_ACTIVITY',
      generated_at: now(),
      timezone: 'UTC',
      reporting_period: 'today',
      start_time: '2026-12-08T00:00:00Z',
      end_time: now(),
      applied_filters: {
        category: 'WORKSTATION_ACTIVITY',
        time_range: 'today',
        start_time: '2026-12-08T00:00:00Z',
        end_time: now(),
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
        total_devices_in_scope: 1,
        online_devices: 1,
        offline_devices: 0,
        fresh_telemetry_devices: 1,
        stale_or_missing_telemetry_devices: 0,
        fresh_activity_devices: 1,
        stale_or_missing_activity_devices: 0,
        devices_with_period_evidence: 1,
        data_coverage_percent: 100,
        latest_telemetry_at: now(),
        latest_activity_at: now(),
        freshness_threshold_seconds: 120,
        offline_threshold_seconds: 30,
        coverage_status: 'FULL',
        data_notes: [],
      },
      summary: {
        total_labs: 1,
        total_workstations: 1,
        online_workstations: 1,
        offline_workstations: 0,
        active_workstations: 1,
        idle_workstations: 0,
        background_workstations: 0,
        likely_unused_workstations: 0,
        unknown_workstations: 0,
        average_utilization_percent: 50,
        active_duration_seconds: 600,
        idle_duration_seconds: 0,
        background_work_duration_seconds: 0,
        unused_idle_share_percent: 0,
        total_energy_consumed_kwh: 0.1,
        idle_energy_consumed_kwh: 0,
        total_potential_energy_avoided_kwh: 0,
        estimated_consumption_cost: null,
        potential_cost_avoided: null,
        co2_avoided_kg: null,
        currency: 'INR',
        is_energy_estimated: true,
        is_energy_measured: false,
        physically_verified_power_off: false,
        measurement_type: 'ESTIMATED',
        energy_verification_note: 'Non-metered model estimate.',
        total_alerts: 0,
        open_alerts: 0,
        acknowledged_alerts: 0,
        resolved_alerts: 0,
        critical_alerts: 0,
        warning_alerts: 0,
        info_alerts: 0,
        mean_alert_resolution_minutes: null,
        total_shutdown_events: 0,
        completed_shutdown_events: 0,
        cancelled_shutdown_events: 0,
        failed_shutdown_events: 0,
        simulated_shutdown_events: 0,
        active_overrides_count: 0,
        enabled_schedules_count: 0,
        active_policies_count: 0,
        audit_events_total: 0,
        audit_events_denied: 0,
      },
      audit_access: { authorized: true, reason: null },
      trend_series: [],
      breakdown_series: [],
      workstation_rows: [],
      energy_rows: [],
      alert_rows: [],
      audit_rows: [],
      assumptions: {},
    },
    '/api/v1/analytics/energy': {
      reporting_period: 'today',
      start_time: '2026-12-08T00:00:00Z',
      end_time: '2026-12-09T00:00:00Z',
      is_estimated: true,
      measurement_type: 'ESTIMATED',
      calculation_method: 'Interval-merged shutdown off-duration',
      assumptions: {
        idle_wattage: 65,
        standby_wattage: 2,
        delta_wattage: 63,
        tariff_per_kwh: null,
        currency: 'INR',
        co2_factor_kg_per_kwh: 0.82,
      },
      total_labs: 1,
      total_workstations: 1,
      total_shutdown_events: 0,
      simulated_events_count: 0,
      total_saved_hours: 0,
      total_energy_saved_kwh: 0,
      total_cost_saved: null,
      co2_avoided_kg: null,
      labs: [],
      series: [],
      devices: [],
      total_energy_consumed_kwh: 0,
      estimated_cost: null,
      active_devices: 1,
      average_consumption_kwh_per_device: 0,
    },
    '/api/v1/overrides': [],
    '/api/v1/admin/shutdown-events': [],
    '/api/v1/labs/LAB-1/schedules': [],
    '/api/v1/schedules/teachers': [],
    '/api/v1/admin/help-requests': [],
    '/api/v1/devices/PC-01/applications': [],
    '/api/v1/devices/PC-01/web-activity': [],
    '/api/v1/devices/PC-01/file-activity': [],
    '/api/v1/devices/PC-01/overrides': [],
    '/api/v1/audit-logs': [],
    '/api/v1/maintenance': [],
    ...routes,
  };

  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const raw = String(input);
    const path = raw.split('?')[0];
    if (Object.prototype.hasOwnProperty.call(all, path)) {
      return new Response(JSON.stringify(all[path]), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    return new Response(JSON.stringify({ detail: 'Not found' }), {
      status: 404,
      headers: { 'Content-Type': 'application/json' },
    });
  });

  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

describe('Consolidated workspace tabs, collapsible navigation & redirects', () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.localStorage.setItem('access_token', 'token');
    window.localStorage.setItem('role', 'SUPER_ADMIN');
    window.localStorage.setItem('admin_id', 'admin-1');
    vi.stubGlobal('WebSocket', SilentSocket);
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('supports desktop sidebar collapse, collapsible section groups, and breadcrumbs', async () => {
    window.history.pushState({}, '', '/dashboard');
    setupMockFetch();

    render(<AppRouter />);
    await screen.findByText('Workstation Stats');

    const breadcrumb = screen.getByRole('navigation', { name: 'Breadcrumb' });
    expect(within(breadcrumb).getByText('Overview')).toBeInTheDocument();
    expect(within(breadcrumb).getByText('Dashboard')).toBeInTheDocument();

    const collapseBtn = screen.getByRole('button', { name: 'Collapse sidebar' });
    await userEvent.click(collapseBtn);
    expect(document.querySelector('.sidebar')).toHaveClass('sidebar-desktop-collapsed');
    expect(window.localStorage.getItem('smartlab.sidebar_collapsed')).toBe('true');

    await userEvent.click(screen.getByRole('button', { name: 'Expand sidebar' }));
    expect(document.querySelector('.sidebar')).not.toHaveClass('sidebar-desktop-collapsed');

    const groupBtn = screen.getByRole('button', { name: 'Overview' });
    await userEvent.click(groupBtn);
    expect(groupBtn).toHaveAttribute('aria-expanded', 'false');
    await userEvent.click(groupBtn);
    expect(groupBtn).toHaveAttribute('aria-expanded', 'true');
  });

  it('switches workspace tabs in Monitoring & Activity and honors ?device deep-link', async () => {
    window.history.pushState({}, '', '/activity?device=PC-01');
    setupMockFetch();

    render(<AppRouter />);
    expect(await screen.findByRole('tab', { name: 'Workstation Activity' })).toHaveAttribute('aria-selected', 'true');
    expect(await screen.findByRole('heading', { level: 1, name: 'Workstation Activity' })).toBeInTheDocument();
    expect(screen.queryByRole('tab', { name: /AI Decision|AI Summary/i })).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('tab', { name: 'Presence Diagnostics' }));
    expect(await screen.findByRole('heading', { level: 1, name: 'Webcam Presence Diagnostics' })).toBeInTheDocument();
    expect(window.location.search).toContain('tab=presence');

    await userEvent.click(screen.getByRole('tab', { name: 'Workstation Activity' }));
    expect(await screen.findByRole('heading', { level: 1, name: 'Workstation Activity' })).toBeInTheDocument();
    expect(window.location.search).toContain('tab=activity');
  });

  it('redirects retired URLs into exact consolidated workspace tabs', async () => {
    const cases: Array<{ retired: string; targetPath: string; expectedTab: string }> = [
      { retired: '/intelligence', targetPath: '/activity', expectedTab: 'tab=activity' },
      { retired: '/presence-diagnostics', targetPath: '/activity', expectedTab: 'tab=presence' },
      { retired: '/command-center', targetPath: '/labs', expectedTab: 'tab=command' },
      { retired: '/vision', targetPath: '/labs', expectedTab: 'tab=vision' },
      { retired: '/subjects-batches', targetPath: '/schedules', expectedTab: 'tab=subjects-batches' },
      { retired: '/security-events', targetPath: '/alerts', expectedTab: 'tab=events' },
      { retired: '/restricted-applications', targetPath: '/policies', expectedTab: 'tab=restricted-apps' },
      { retired: '/energy-analytics', targetPath: '/reports', expectedTab: 'tab=energy' },
      { retired: '/shutdown', targetPath: '/overrides', expectedTab: 'tab=shutdown' },
      { retired: '/lab-assistant', targetPath: '/help-queue', expectedTab: 'tab=classroom' },
    ];

    for (const testCase of cases) {
      setupMockFetch();
      window.history.pushState({}, '', testCase.retired);
      const { unmount } = render(<AppRouter />);
      await waitFor(() => {
        expect(window.location.pathname).toBe(testCase.targetPath);
        expect(window.location.search).toContain(testCase.expectedTab);
      });
      unmount();
    }
  });

  it('switches tabs across consolidated Labs, Schedules, Security, Policies, Reports, and Power hubs', async () => {
    const user = userEvent.setup();
    setupMockFetch();

    window.history.pushState({}, '', '/labs');
    const labsRender = render(<AppRouter />);
    await user.click(await screen.findByRole('tab', { name: 'Command Center & Exam Mode' }));
    expect(await screen.findByRole('heading', { level: 1, name: 'Command Center' })).toBeInTheDocument();
    await user.click(screen.getByRole('tab', { name: 'Webcam Vision' }));
    expect(await screen.findByRole('heading', { level: 1, name: 'Webcam Vision' })).toBeInTheDocument();
    labsRender.unmount();

    window.history.pushState({}, '', '/schedules');
    const schedRender = render(<AppRouter />);
    await user.click(await screen.findByRole('tab', { name: 'Subjects & Batches' }));
    expect(await screen.findByRole('heading', { level: 1, name: 'Subjects & Batches' })).toBeInTheDocument();
    schedRender.unmount();

    window.history.pushState({}, '', '/alerts');
    const secRender = render(<AppRouter />);
    await user.click(await screen.findByRole('tab', { name: 'Security Events Log' }));
    expect(await screen.findByRole('heading', { level: 1, name: 'Security Events' })).toBeInTheDocument();
    await user.click(screen.getByRole('tab', { name: 'Attributed Activity' }));
    expect(await screen.findByRole('heading', { level: 1, name: /Security & Activity/i })).toBeInTheDocument();
    secRender.unmount();

    window.history.pushState({}, '', '/reports');
    const repRender = render(<AppRouter />);
    await user.click(await screen.findByRole('tab', { name: 'Energy Analytics' }));
    expect(await screen.findByRole('heading', { level: 1, name: /Energy Analytics/i })).toBeInTheDocument();
    repRender.unmount();

    window.history.pushState({}, '', '/overrides');
    const pwrRender = render(<AppRouter />);
    await user.click(await screen.findByRole('tab', { name: 'Shutdown Queue & History' }));
    expect(await screen.findByRole('heading', { level: 1, name: 'Shutdown' })).toBeInTheDocument();
    pwrRender.unmount();
  });

  it('keeps Security & Compliance dropdown expanded for active child routes, highlights links, and toggles cleanly', async () => {
    const user = userEvent.setup();
    window.localStorage.setItem('smartlab.nav_collapsed_groups', JSON.stringify({ security: true }));
    setupMockFetch();

    // Even when collapsed in storage, navigating directly to /alerts auto-expands Security & Compliance
    window.history.pushState({}, '', '/alerts');
    const adminRender = render(<AppRouter />);
    const secToggle = await screen.findByRole('button', { name: 'Security & Compliance' });
    expect(secToggle).toHaveAttribute('aria-expanded', 'true');

    const alertsLink = screen.getByRole('link', { name: 'Security & Alerts' });
    const policiesLink = screen.getByRole('link', { name: 'Policies & App Control' });
    expect(alertsLink).toHaveClass('nav-item-active');
    expect(policiesLink).not.toHaveClass('nav-item-active');

    // Manual toggle closes and re-opens Security & Compliance dropdown cleanly
    await user.click(secToggle);
    expect(secToggle).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByRole('link', { name: 'Policies & App Control' })).toBeNull();
    await user.click(secToggle);
    expect(secToggle).toHaveAttribute('aria-expanded', 'true');

    // Navigate to child route /policies and verify active highlight transfers
    await user.click(screen.getByRole('link', { name: 'Policies & App Control' }));
    expect(await screen.findByRole('heading', { level: 1, name: /Monitoring & Power Policies/i })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Policies & App Control' })).toHaveClass('nav-item-active');
    adminRender.unmount();

    // Non-operational role (LAB_ASSISTANT) keeps Security & Compliance open on /security-activity
    window.localStorage.setItem('role', 'LAB_ASSISTANT');
    window.history.pushState({}, '', '/security-activity');
    setupMockFetch({}, 'LAB_ASSISTANT');
    render(<AppRouter />);
    expect(await screen.findByRole('button', { name: 'Security & Compliance' })).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByRole('link', { name: 'Security & Activity' })).toHaveClass('nav-item-active');
  });
});
