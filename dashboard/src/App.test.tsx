import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import AppRouter from './router';

const future = () => new Date(Date.now() + 30 * 60000).toISOString();
const now = () => new Date().toISOString();

function overview(alerts: unknown[] = []) {
  return {
    generated_at: now(), labs: [{ lab_id: 'LAB-1', name: 'Lab 1', active: true }],
    counts: { registered: 1, online: 1, offline: 0 },
    health: { api: 'ok', database: 'ok', schema_revision: '009_content_policy', response_time_ms: 2, uptime_seconds: 120 },
    devices: [{
      device_id: 'PC-01', pc_number: 'PC-01', device_name: 'PC-01', lab_id: 'LAB-1', lab_name: 'Lab 1',
      last_seen_at: now(), online: true,
      latest_telemetry: { collected_at: now(), cpu_percent: 12.5, memory_percent: 40, disk_percent: 60, bytes_sent: 1, bytes_received: 1, uptime_seconds: 10 },
    }],
    alerts,
  };
}

type Routes = Record<string, unknown>;

function mockServer(routes: Routes, role = 'SUPER_ADMIN') {
  const all: Routes = {
    '/api/v1/auth/admin/session': { admin_id: 'a1', username: 'ada', role, expires_at: future() },
    '/api/v1/admin/overview': overview(),
    ...routes,
  };
  const fetchMock = vi.fn(async (input: string, _init?: RequestInit) => {
    const path = input.split('?')[0];
    const match = Object.keys(all).find(key => path === key);
    if (!match) return { ok: false, status: 404, json: async () => ({ detail: 'not found' }) };
    return { ok: true, status: 200, json: async () => all[match] };
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

class SilentSocket {
  onopen: (() => void) | null = null;
  onmessage: (() => void) | null = null;
  onclose: (() => void) | null = null;
  send() {}
  close() {}
}

describe('SmartLab Guardian dashboard', () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.history.pushState({}, '', '/dashboard');
    vi.stubGlobal('WebSocket', SilentSocket);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('sends visitors without a session to the login page', async () => {
    mockServer({});
    render(<AppRouter />);
    expect(await screen.findByRole('button', { name: /sign in/i })).toBeInTheDocument();
  });

  it('verifies the session and shows live workstation data', async () => {
    window.localStorage.setItem('access_token', 'token');
    mockServer({});
    render(<AppRouter />);
    expect(await screen.findByText('Workstation Stats')).toBeInTheDocument();
    expect((await screen.findAllByText('PC-01')).length).toBeGreaterThan(0);
    expect(screen.getAllByText('12.5%').length).toBeGreaterThan(0);
    expect(screen.getByRole('region', { name: 'Lab overview' })).toBeInTheDocument();
  });

  it('expires the browser session when the server rejects the token', async () => {
    window.localStorage.setItem('access_token', 'stale');
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, status: 401, json: async () => ({ detail: 'Authentication required' }) })));
    render(<AppRouter />);
    expect(await screen.findByRole('button', { name: /sign in/i })).toBeInTheDocument();
    expect(window.localStorage.getItem('access_token')).toBeNull();
  });

  it('shows a live security alert banner and hides Users from non super admins', async () => {
    window.localStorage.setItem('access_token', 'token');
    mockServer({
      '/api/v1/admin/overview': overview([{ id: 'security:1', device_id: 'PC-01', pc_number: 'PC-01', lab_id: 'LAB-1', kind: 'CONCURRENT_LOGON', severity: 'HIGH', detail: 'A different Windows account signed in', recorded_at: now() }]),
    }, 'LAB_ADMIN');
    render(<AppRouter />);
    const banner = await screen.findByRole('alert');
    expect(banner).toHaveTextContent('1 security alert');
    const navigation = screen.getByRole('navigation', { name: 'Sidebar navigation' });
    expect(within(navigation).queryByText('Users')).toBeNull();
  });

  it('opens Smart Lab Intelligence directly below Dashboard and renders the backend summary', async () => {
    window.localStorage.setItem('access_token', 'token');
    const fetchMock = mockServer({
      '/api/v1/intelligence/scheduled-activity': {
        sessions: [{ schedule_id: 's-1', lab: 'Lab 1', batch: 'Batch A' }],
        pages: [{ schedule_id: 's-1', lab: 'Lab 1', batch: 'Batch A', url: 'https://example.org/lesson', workstations: 1 }],
      },
      '/api/v1/intelligence/summary': {
        summary: 'Check disk usage.', model: 'test-model', sampled_workstations: 2,
        applications: [{ name: 'notepad.exe', workstations: 1 }], browsers: [{ name: 'Edge', workstations: 2 }],
      },
    });
    render(<AppRouter />);
    const navigation = await screen.findByRole('navigation', { name: 'Sidebar navigation' });
    const [dashboard, intelligence] = within(navigation).getAllByRole('link');
    expect(dashboard).toHaveTextContent('Dashboard');
    expect(intelligence).toHaveTextContent('Smart Lab Intelligence');
    await userEvent.click(intelligence);
    expect(await screen.findByText('https://example.org/lesson')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Generate summary' }));
    expect(await screen.findByText('Check disk usage.')).toBeInTheDocument();
    expect(screen.getByText('notepad.exe · 1 workstation')).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/intelligence/summary', expect.objectContaining({ method: 'POST' }));
  });

  it('lists security events from the backend', async () => {
    window.localStorage.setItem('access_token', 'token');
    window.history.pushState({}, '', '/alerts');
    mockServer({
      '/api/v1/admin/security-events': {
        items: [{ event_id: 'e1', device_id: 'PC-01', pc_number: 'PC-01', lab_name: 'Lab 1', kind: 'RESTRICTED_APPLICATION', severity: 'WARNING', detail: 'Restricted application: steam.exe (terminated)', windows_user: 'student1', subject: 'steam.exe', action_taken: 'TERMINATED', recorded_at: now() }],
        total: 1, offset: 0, limit: 20,
      },
    });
    render(<AppRouter />);
    expect(await screen.findByText('Restricted application: steam.exe (terminated)')).toBeInTheDocument();
    expect(screen.getByText('student1')).toBeInTheDocument();
    expect(screen.getByText('terminated')).toBeInTheDocument();
  });

  it('opens the command palette with Ctrl+K and jumps to a page', async () => {
    window.localStorage.setItem('access_token', 'token');
    mockServer({ '/api/v1/admin/notifications': [] });
    render(<AppRouter />);
    await screen.findByText('Workstation Stats');
    await userEvent.keyboard('{Control>}k{/Control}');
    const search = await screen.findByRole('textbox', { name: 'Search' });
    await userEvent.type(search, 'policies{Enter}');
    expect(await screen.findByRole('heading', { level: 1, name: 'Policies' })).toBeInTheDocument();
  });

  it('asks Lab Copilot and runs a confirmed navigation action', async () => {
    window.localStorage.setItem('access_token', 'token');
    const fetchMock = mockServer({
      '/api/v1/admin/notifications': [],
      '/api/v1/assistant/chat': { reply: '1 of 1 workstations are online.', source: 'built-in', actions: [{ type: 'navigate', label: 'Open Security Events', path: '/alerts' }] },
      '/api/v1/admin/security-events': { items: [], total: 0, offset: 0, limit: 20 },
    });
    render(<AppRouter />);
    await userEvent.click(await screen.findByRole('button', { name: 'Open AI Lab Copilot' }));
    await userEvent.type(screen.getByRole('textbox', { name: 'Message Lab Copilot' }), 'any alerts?{Enter}');
    expect(await screen.findByText('1 of 1 workstations are online.')).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/assistant/chat', expect.objectContaining({ method: 'POST' }));
    await userEvent.click(screen.getByRole('button', { name: /Open Security Events/ }));
    expect(await screen.findByRole('heading', { level: 1, name: 'Security Events' })).toBeInTheDocument();
  });
  it('shows raised hands live, glows the seat and acknowledges a request', async () => {
    window.localStorage.setItem('access_token', 'token');
    window.history.pushState({}, '', '/help-queue');
    const hand = {
      request_id: 'h1', device_id: 'PC-01', pc_number: 'PC-01', device_name: 'PC-01', lab_id: 'LAB-1', lab_name: 'Lab 1',
      windows_user: 'student7', message: 'Compiler error on line 4', status: 'OPEN', created_at: now(),
      acknowledged_at: null, acknowledged_by: null, resolved_at: null, waiting_seconds: 30,
    };
    const fetchMock = mockServer({
      '/api/v1/admin/overview': { ...overview(), help_queue: [hand] },
      '/api/v1/admin/help-requests': [hand],
      '/api/v1/admin/help-requests/h1/acknowledge': { ...hand, status: 'ACKNOWLEDGED' },
    }, 'FACULTY');
    render(<AppRouter />);
    expect((await screen.findAllByText('Compiler error on line 4')).length).toBe(2);
    const navigation = screen.getByRole('navigation', { name: 'Sidebar navigation' });
    expect(within(navigation).getByText('Help Queue').parentElement).toHaveTextContent('1');
    expect(within(navigation).queryByText('Enroll Workstations')).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'On my way' }));
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/admin/help-requests/h1/acknowledge', expect.objectContaining({ method: 'POST' }));
  });

  it('sends a message to a whole lab from the Command Center', async () => {
    window.localStorage.setItem('access_token', 'token');
    window.history.pushState({}, '', '/command-center');
    const fetchMock = mockServer({
      '/api/v1/admin/commands': [],
      '/api/v1/admin/exam-mode': [{ lab_id: 'LAB-1', lab_name: 'Lab 1', exam_mode: false, started_at: null, started_by: null, restricted_applications: [], restricted_domains: [] }],
    }, 'LAB_ADMIN');
    render(<AppRouter />);
    await userEvent.type(await screen.findByLabelText('Message'), 'Save your work');
    fetchMock.mockImplementationOnce(async () => ({ ok: true, status: 200, json: async () => ({ batch_id: 'b1', targets: 1 }) }));
    await userEvent.click(screen.getByRole('button', { name: /send message/i }));
    expect(await screen.findByText('Message sent to 1 workstation.')).toBeInTheDocument();
    const sent = fetchMock.mock.calls.find(([url, init]) => url === '/api/v1/admin/commands' && init?.method === 'POST');
    expect(JSON.parse(sent?.[1]?.body as string)).toMatchObject({ kind: 'MESSAGE', lab_id: 'LAB-1', message: 'Save your work' });
    expect(screen.getByRole('button', { name: 'Start exam' })).toBeInTheDocument();
  });

  it('builds attendance from the timetable and class list', async () => {
    window.localStorage.setItem('access_token', 'token');
    window.history.pushState({}, '', '/attendance');
    const weekday = (new Date().getDay() + 6) % 7;
    mockServer({
      '/api/v1/labs/LAB-1/schedules': [{ schedule_id: 's1', lab_id: 'LAB-1', schedule_name: 'Data Structures', description: null, weekday, schedule_date: null, start_time: '09:00:00', end_time: '11:00:00', enabled: true }],
      '/api/v1/schedules/s1/roster': [{ windows_user: '21cs001', display_name: 'Asha Patel' }],
      '/api/v1/attendance': {
        schedule_id: 's1', schedule_name: 'Data Structures', lab_id: 'LAB-1', date: '2026-12-08', starts_at: now(), ends_at: future(),
        in_progress: true, grace_minutes: 10, roster_size: 2, counts: { PRESENT: 1, LATE: 0, ABSENT: 1, UNEXPECTED: 0 },
        students: [
          { windows_user: '21cs001', display_name: 'Asha Patel', status: 'PRESENT', on_roster: true, first_seen: now(), seat: 'PC-01', device_id: 'PC-01', seats: ['PC-01'] },
          { windows_user: '21cs002', display_name: null, status: 'ABSENT', on_roster: true, first_seen: null, seat: null, device_id: null, seats: [] },
        ],
      },
    });
    render(<AppRouter />);
    expect((await screen.findAllByText('Asha Patel')).length).toBeGreaterThan(0);
    expect(screen.getByText('Absent', { selector: '.sg-pill' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /export csv/i })).toBeInTheDocument();
  });
});
