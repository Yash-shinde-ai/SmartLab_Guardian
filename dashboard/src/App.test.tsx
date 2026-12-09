import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import AppRouter from './router';
import { ApiClient } from './services/api';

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
    send() { }
    close() { }
}

describe('SmartLab Guardian dashboard', () => {
    let fetchMock: ReturnType<typeof vi.fn<typeof fetch>>;

    beforeEach(() => {
        window.localStorage.clear();
        window.history.pushState({}, '', '/dashboard');
        fetchMock = vi.fn<typeof fetch>().mockImplementation(() =>
            Promise.resolve(
                new Response(JSON.stringify([]), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                })
            )
        );
        vi.spyOn(globalThis, 'fetch').mockImplementation(fetchMock);
    });

    afterEach(() => {
        vi.restoreAllMocks();
        vi.unstubAllGlobals();
    });

    it('renders the unified live dashboard stage for authenticated users', async () => {
        window.localStorage.setItem('access_token', 'demo-token');
        fetchMock.mockImplementation((input) => {
            if (String(input).startsWith('/api/v1/admin/overview')) {
                return Promise.resolve(new Response(JSON.stringify(overview()), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                }));
            }
            return Promise.resolve(new Response(JSON.stringify([]), {
                status: 200,
                headers: { 'Content-Type': 'application/json' },
            }));
        });

        render(<AppRouter />);

        expect(screen.getAllByText('Dashboard').length).toBeGreaterThan(0);
        expect(screen.getByText('SmartLab Guardian')).toBeInTheDocument();
        expect(await screen.findByText('Workstation Stats')).toBeInTheDocument();
        await waitFor(() => expect(fetchMock).toHaveBeenCalledWith('/api/v1/admin/overview', expect.anything()));
    });

    it('shows session identity, links every available route, and counts real open alerts', async () => {
        window.localStorage.setItem('access_token', 'session-token');
        window.localStorage.setItem('role', 'SUPER_ADMIN');
        window.localStorage.setItem('admin_id', 'admin-1');
        fetchMock.mockImplementation((input) => {
            if (String(input).startsWith('/api/v1/alerts?')) {
                return Promise.resolve(new Response(JSON.stringify({
                    alerts: [],
                    summary: {
                        critical_count: 0,
                        warning_count: 0,
                        info_count: 0,
                        unresolved_count: 4,
                        total_count: 4,
                    },
                    filtered_count: 4,
                    limit: 1,
                    offset: 0,
                }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
            }
            return Promise.resolve(new Response(JSON.stringify([]), {
                status: 200,
                headers: { 'Content-Type': 'application/json' },
            }));
        });

        render(<AppRouter />);

        expect(await screen.findByRole('link', { name: 'Alerts, 4 unacknowledged' })).toBeInTheDocument();
        expect(screen.getAllByText('Admin admin-1')).toHaveLength(2);
        expect(screen.getAllByText('Super Admin')).toHaveLength(2);
        expect(screen.getByRole('navigation', { name: 'Sidebar navigation' })).toContainElement(
            screen.getByRole('link', { name: 'Labs & Command Center' }),
        );
        expect(screen.getByRole('link', { name: 'Monitoring & Activity' })).toHaveAttribute('href', '/activity');
        expect(screen.getByRole('link', { name: 'Policies & App Control' })).toHaveAttribute('href', '/policies');
        expect(screen.getByRole('link', { name: 'Audit Logs' })).toHaveAttribute('href', '/audit-logs');
        expect(screen.getByRole('link', { name: 'Users' })).toHaveAttribute('href', '/users');
        expect(document.querySelector('.sidebar-admin-block')?.textContent).not.toContain('Online');
    });

    it('hides the alert count if the alerts API does not provide a real count', async () => {
        window.localStorage.setItem('access_token', 'session-token');
        fetchMock.mockResolvedValue(new Response(JSON.stringify([]), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
        }));

        render(<AppRouter />);

        await screen.findByRole('button', { name: 'Sign out' });
        await waitFor(() => expect(document.querySelector('.notification-button')).toHaveAttribute('aria-label', 'Alerts'));
        expect(document.querySelector('.notification-button .notification-badge')).not.toBeInTheDocument();
    });

    it('redirects expired local sessions to the login view cleanly', async () => {
        window.localStorage.setItem('access_token', 'expired-token');
        window.localStorage.setItem('expires_at', new Date(Date.now() - 60_000).toISOString());

        render(<AppRouter />);

        await waitFor(() => expect(screen.getByText('Welcome Back!')).toBeInTheDocument());
        expect(window.localStorage.getItem('access_token')).toBeNull();
    });

    it('does not present fabricated workstation or uptime metrics on the login screen', async () => {
        render(<AppRouter />);

        expect(await screen.findByText('Welcome Back!')).toBeInTheDocument();
        expect(screen.getByText('Not connected to live system data')).toBeInTheDocument();
        expect(screen.getByText('Not available')).toBeInTheDocument();
        expect(screen.queryByText(/24 Workstations Online|99\.2%|99\.9% system uptime/)).not.toBeInTheDocument();
    });

    it('clears the session and redirects when a protected API request returns 401', async () => {
        window.localStorage.setItem('access_token', 'revoked-token');

        render(<AppRouter />);
        await screen.findByRole('button', { name: 'Sign out' });
        fetchMock.mockResolvedValue(new Response(
            JSON.stringify({ detail: 'Authentication required' }),
            { status: 401 },
        ));

        await act(async () => {
            await expect(ApiClient.getDevices()).rejects.toThrow('Authentication required');
        });

        await waitFor(() => expect(window.location.pathname).toBe('/login'));
        await screen.findByText('Welcome Back!', {}, { timeout: 5000 });
        expect(window.localStorage.getItem('access_token')).toBeNull();
    });

    it('invokes server-side logout when clicking Sign Out in DashboardLayout', async () => {
        window.localStorage.setItem('access_token', 'active-token');
        window.localStorage.setItem('role', 'SUPER_ADMIN');
        window.localStorage.setItem('expires_at', new Date(Date.now() + 600_000).toISOString());
        const alert = vi.spyOn(window, 'alert').mockImplementation(() => { });

        render(<AppRouter />);

        const signOutBtn = await screen.findByRole('button', { name: 'Sign out' });
        fireEvent.click(signOutBtn);

        await waitFor(() =>
            expect(fetchMock).toHaveBeenCalledWith(
                '/api/v1/auth/admin/logout',
                expect.objectContaining({
                    method: 'POST',
                    headers: expect.objectContaining({
                        Authorization: 'Bearer active-token',
                    }),
                }),
            ),
        );
        const logoutCall = fetchMock.mock.calls.find(
            ([input]) => String(input) === '/api/v1/auth/admin/logout',
        );
        expect(logoutCall?.[1]?.body).toBeUndefined();
        await waitFor(() => expect(alert).toHaveBeenCalledWith('Signed out successfully.'));
        await waitFor(() => expect(window.location.pathname).toBe('/login'));
        await screen.findByText('Welcome Back!', {}, { timeout: 5000 });
        expect(window.localStorage.getItem('access_token')).toBeNull();
        expect(window.location.pathname).toBe('/login');
    });

    it.each([401, 403])('shows an already-expired notice after logout returns %s', async (status) => {
        window.localStorage.setItem('access_token', 'expired-server-token');
        const alert = vi.spyOn(window, 'alert').mockImplementation(() => { });
        fetchMock.mockImplementation((input) => {
            if (String(input).endsWith('/auth/admin/logout')) {
                return Promise.resolve(new Response(null, { status }));
            }
            return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
        });

        render(<AppRouter />);
        fireEvent.click(await screen.findByRole('button', { name: 'Sign out' }));

        await waitFor(() => expect(alert).toHaveBeenCalledWith('Your session had already expired.'));
        await waitFor(() => expect(window.location.pathname).toBe('/login'));
        await screen.findByText('Welcome Back!', {}, { timeout: 5000 });
        expect(window.localStorage.getItem('access_token')).toBeNull();
    });

    it('keeps the session and offers retry or local clearing after a network failure', async () => {
        window.localStorage.setItem('access_token', 'active-token');
        const alert = vi.spyOn(window, 'alert').mockImplementation(() => { });
        let logoutAttempts = 0;
        fetchMock.mockImplementation((input) => {
            if (String(input).endsWith('/auth/admin/logout')) {
                logoutAttempts += 1;
                if (logoutAttempts === 1) return Promise.reject(new TypeError('network detail'));
                return Promise.resolve(new Response(null, { status: 200 }));
            }
            return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
        });

        render(<AppRouter />);
        fireEvent.click(await screen.findByRole('button', { name: 'Sign out' }));

        expect(await screen.findByRole('alert')).toHaveTextContent(
            'The server session may remain valid until it expires.',
        );
        expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Clear this browser session anyway' })).toBeInTheDocument();
        expect(window.localStorage.getItem('access_token')).toBe('active-token');

        fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
        await waitFor(() => expect(alert).toHaveBeenCalledWith('Signed out successfully.'));
        await waitFor(() => expect(window.location.pathname).toBe('/login'));
        await screen.findByText('Welcome Back!', {}, { timeout: 5000 });
        expect(window.localStorage.getItem('access_token')).toBeNull();
        expect(logoutAttempts).toBe(2);
    });

    it('can clear only the browser session after logout cannot be confirmed', async () => {
        window.localStorage.setItem('access_token', 'active-token');
        const alert = vi.spyOn(window, 'alert').mockImplementation(() => { });
        fetchMock.mockImplementation((input) => {
            if (String(input).endsWith('/auth/admin/logout')) {
                return Promise.reject(new TypeError('network detail'));
            }
            return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
        });

        render(<AppRouter />);
        fireEvent.click(await screen.findByRole('button', { name: 'Sign out' }));
        await screen.findByRole('alert');
        fireEvent.click(screen.getByRole('button', { name: 'Clear this browser session anyway' }));

        expect(alert).toHaveBeenCalledWith(
            'This browser session was cleared. The server session may remain valid until it expires.',
        );
        await waitFor(() => expect(window.location.pathname).toBe('/login'));
        await screen.findByText('Welcome Back!', {}, { timeout: 5000 });
        expect(window.localStorage.getItem('access_token')).toBeNull();
        expect(alert).not.toHaveBeenCalledWith('Signed out successfully.');
    });

    it('does not send concurrent logout requests after repeated clicks', async () => {
        window.localStorage.setItem('access_token', 'active-token');
        const alert = vi.spyOn(window, 'alert').mockImplementation(() => { });
        let resolveLogout: (response: Response) => void = () => {
            throw new Error('Logout response was not initialized.');
        };
        fetchMock.mockImplementation((input) => {
            if (String(input).endsWith('/auth/admin/logout')) {
                return new Promise<Response>((resolve) => {
                    resolveLogout = resolve;
                });
            }
            return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
        });

        render(<AppRouter />);
        const signOutButton = await screen.findByRole('button', { name: 'Sign out' });
        fireEvent.click(signOutButton);
        fireEvent.click(signOutButton);

        await waitFor(() => expect(
            fetchMock.mock.calls.filter(([input]) => String(input).endsWith('/auth/admin/logout')),
        ).toHaveLength(1));
        resolveLogout(new Response(null, { status: 204 }));
        await waitFor(() => expect(alert).toHaveBeenCalledWith('Signed out successfully.'));
    });

    it('retains session and offers retry or local clear after a 5xx logout failure', async () => {
        window.localStorage.setItem('access_token', 'active-token');
        window.localStorage.setItem('role', 'SUPER_ADMIN');
        window.localStorage.setItem('admin_id', 'admin-1');
        fetchMock.mockImplementation((input) => {
            if (String(input).endsWith('/auth/admin/logout')) {
                return Promise.resolve(new Response(null, { status: 503 }));
            }
            return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
        });

        render(<AppRouter />);
        fireEvent.click(await screen.findByRole('button', { name: 'Sign out' }));

        expect(await screen.findByRole('alert')).toHaveTextContent('HTTP 503');
        expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Clear this browser session anyway' })).toBeInTheDocument();
        expect(window.localStorage.getItem('access_token')).toBe('active-token');
        expect(window.localStorage.getItem('role')).toBe('SUPER_ADMIN');
        expect(window.localStorage.getItem('admin_id')).toBe('admin-1');
        expect(window.location.pathname).toBe('/dashboard');
    });

    it('redirects unauthenticated dashboard access to /login and allows login to access protected dashboard', async () => {
        fetchMock.mockImplementation((input) => {
            const url = String(input);
            if (url === '/api/v1/admin/access-attempt') {
                return Promise.resolve(new Response(JSON.stringify({ status: 'PENDING' }), { status: 200 }));
            }
            if (url === '/api/v1/auth/admin/login') {
                return Promise.resolve(new Response(JSON.stringify({
                    access_token: 'fresh-login-token',
                    role: 'SUPER_ADMIN',
                    admin_id: 'admin-1',
                    expires_at: new Date(Date.now() + 600_000).toISOString(),
                }), { status: 200 }));
            }
            return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
        });

        render(<AppRouter />);
        await screen.findByText('Welcome Back!', {}, { timeout: 5000 });
        expect(window.location.pathname).toBe('/login');

        fireEvent.change(screen.getByLabelText('Username'), { target: { value: 'superadmin' } });
        fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'AdminPass123!' } });
        fireEvent.click(screen.getByRole('button', { name: 'Sign In' }));

        await waitFor(() => expect(window.location.pathname).toBe('/dashboard'), { timeout: 5000 });
        await screen.findByRole('button', { name: 'Sign out' }, { timeout: 5000 });
        expect(window.localStorage.getItem('access_token')).toBe('fresh-login-token');
        expect(window.localStorage.getItem('role')).toBe('SUPER_ADMIN');
        await waitFor(() => expect(fetchMock).toHaveBeenCalledWith('/api/v1/admin/overview', expect.anything()));
    });

    it('clears the session and redirects via React Router when WebSocket closes with policy code 1008', async () => {
        class TrackingWebSocket {
            static instances: TrackingWebSocket[] = [];
            static readonly CONNECTING = 0;
            static readonly OPEN = 1;
            static readonly CLOSING = 2;
            static readonly CLOSED = 3;
            readonly CONNECTING = 0;
            readonly OPEN = 1;
            readonly CLOSING = 2;
            readonly CLOSED = 3;
            readyState = 1;
            onopen: (() => void) | null = null;
            onclose: ((event?: { code?: number }) => void) | null = null;
            onmessage: ((event: any) => void) | null = null;
            onerror: (() => void) | null = null;
            constructor(_url: string, _protocols?: string | string[]) {
                TrackingWebSocket.instances.push(this);
            }
            send(_data: string) { }
            close() {
                this.readyState = 3;
                this.onclose?.();
            }
        }
        const originalWebSocket = globalThis.WebSocket;
        globalThis.WebSocket = TrackingWebSocket as any;
        window.localStorage.setItem('access_token', 'active-ws-token');
        window.localStorage.setItem('role', 'SUPER_ADMIN');
        window.localStorage.setItem('expires_at', new Date(Date.now() + 600_000).toISOString());

        try {
            render(<AppRouter />);
            await screen.findByRole('button', { name: 'Sign out' });
            await waitFor(() => expect(TrackingWebSocket.instances.length).toBeGreaterThanOrEqual(1));

            const ws = TrackingWebSocket.instances[0];
            await act(async () => {
                ws.onopen?.();
                ws.readyState = 3;
                ws.onclose?.({ code: 1008 });
            });

            await waitFor(() => expect(window.location.pathname).toBe('/login'));
            await screen.findByText('Welcome Back!', {}, { timeout: 5000 });
            expect(window.localStorage.getItem('access_token')).toBeNull();
            expect(window.localStorage.getItem('role')).toBeNull();
        } finally {
            globalThis.WebSocket = originalWebSocket;
        }
    });

    it('clears session and redirects via React Router when local session expires before WebSocket reconnect', async () => {
        class TrackingWebSocket {
            static instances: TrackingWebSocket[] = [];
            static readonly CONNECTING = 0;
            static readonly OPEN = 1;
            static readonly CLOSING = 2;
            static readonly CLOSED = 3;
            readonly CONNECTING = 0;
            readonly OPEN = 1;
            readonly CLOSING = 2;
            readonly CLOSED = 3;
            readyState = 1;
            onopen: (() => void) | null = null;
            onclose: ((event?: { code?: number }) => void) | null = null;
            onmessage: ((event: any) => void) | null = null;
            onerror: (() => void) | null = null;
            constructor(_url: string, _protocols?: string | string[]) {
                TrackingWebSocket.instances.push(this);
            }
            send(_data: string) { }
            close() {
                this.readyState = 3;
                this.onclose?.();
            }
        }
        const originalWebSocket = globalThis.WebSocket;
        globalThis.WebSocket = TrackingWebSocket as any;
        window.localStorage.setItem('access_token', 'expiring-ws-token');
        window.localStorage.setItem('role', 'SUPER_ADMIN');
        window.localStorage.setItem('expires_at', new Date(Date.now() + 600_000).toISOString());

        try {
            render(<AppRouter />);
            await screen.findByRole('button', { name: 'Sign out' });
            await waitFor(() => expect(TrackingWebSocket.instances.length).toBeGreaterThanOrEqual(1));

            const ws = TrackingWebSocket.instances[0];
            await act(async () => {
                ws.onopen?.();
                // Simulate local token expiry before transient disconnect reconnect fires
                window.localStorage.setItem('expires_at', new Date(Date.now() - 1000).toISOString());
                ws.readyState = 3;
                ws.onclose?.({ code: 1006 });
            });

            await waitFor(() => expect(window.location.pathname).toBe('/login'), { timeout: 5000 });
            await screen.findByText('Welcome Back!', {}, { timeout: 5000 });
            expect(window.localStorage.getItem('access_token')).toBeNull();
            expect(window.localStorage.getItem('role')).toBeNull();
            expect(TrackingWebSocket.instances).toHaveLength(1);
        } finally {
            globalThis.WebSocket = originalWebSocket;
        }
    });

    it('gates Restricted Applications tab to SUPER_ADMIN/LAB_ADMIN while keeping Security & Alerts unified for FACULTY', async () => {
        window.localStorage.setItem('access_token', 'session-token');
        window.localStorage.setItem('role', 'FACULTY');

        const { unmount } = render(<AppRouter />);
        await screen.findByRole('button', { name: 'Sign out' });
        expect(screen.getByRole('link', { name: 'Security & Alerts' })).toHaveAttribute('href', '/alerts');
        expect(screen.queryByRole('link', { name: 'Restricted Applications' })).not.toBeInTheDocument();
        expect(screen.queryByRole('link', { name: 'Security & Activity' })).not.toBeInTheDocument();
        unmount();

        window.localStorage.setItem('role', 'SUPER_ADMIN');
        window.history.pushState({}, '', '/policies');
        render(<AppRouter />);
        await screen.findByRole('button', { name: 'Sign out' });
        expect(screen.getByRole('link', { name: 'Security & Alerts' })).toHaveAttribute('href', '/alerts');
        expect(screen.getByRole('link', { name: 'Help Queue' })).toHaveAttribute('href', '/help-queue');
        expect(screen.getByRole('link', { name: 'Policies & App Control' })).toHaveAttribute('href', '/policies');
        expect(screen.getByRole('tab', { name: 'Restricted Applications' })).toBeInTheDocument();
    });

    it('hides all monitoring and admin navigation links and blocks dashboard outlet for STUDENT role', async () => {
        window.localStorage.setItem('access_token', 'student-token');
        window.localStorage.setItem('role', 'STUDENT');

        render(<AppRouter />);

        await screen.findByRole('button', { name: 'Sign out' });
        expect(screen.getByRole('alert')).toHaveTextContent('Student Role Has No Dashboard Access');
        const sidebarNav = screen.getByRole('navigation', { name: 'Sidebar navigation' });
        expect(sidebarNav.querySelectorAll('a')).toHaveLength(0);
        expect(document.querySelector('.notification-button')).not.toBeInTheDocument();
        expect(fetchMock).not.toHaveBeenCalledWith(expect.stringContaining('/api/v1/alerts'), expect.anything());
        expect(fetchMock).not.toHaveBeenCalledWith('/api/v1/devices', expect.anything());
    });

    it('enforces access-denied screen when FACULTY navigates directly to /restricted-applications and permits LAB_ADMIN', async () => {
        window.localStorage.setItem('access_token', 'faculty-token');
        window.localStorage.setItem('role', 'FACULTY');
        window.history.pushState({}, '', '/restricted-applications');

        const { unmount } = render(<AppRouter />);
        expect(await screen.findByRole('alert')).toHaveTextContent('Administrator Access Required');
        expect(fetchMock).not.toHaveBeenCalledWith(
            expect.stringContaining('/security/restricted-applications'),
            expect.anything(),
        );
        unmount();

        window.localStorage.setItem('role', 'LAB_ADMIN');
        window.history.pushState({}, '', '/policies?tab=restricted-apps');
        render(<AppRouter />);
        await screen.findByRole('button', { name: 'Sign out' });
        expect(screen.getByRole('link', { name: 'Policies & App Control' })).toHaveAttribute('href', '/policies');
        expect(screen.getByRole('link', { name: 'Schedules & Subjects' })).toHaveAttribute('href', '/schedules');
        expect(await screen.findByRole('tab', { name: 'Restricted Applications' })).toHaveAttribute('aria-selected', 'true');
    });

    it('restricts LAB_ASSISTANT and SUBJECT_TEACHER navigation and avoids alert polling 403s', async () => {
        window.localStorage.setItem('access_token', 'assistant-token');
        window.localStorage.setItem('role', 'LAB_ASSISTANT');
        window.history.pushState({}, '', '/lab-assistant');

        const { unmount } = render(<AppRouter />);
        await screen.findByRole('button', { name: 'Sign out' });
        expect(window.location.pathname).toBe('/help-queue');
        expect(window.location.search).toContain('tab=classroom');
        const labAssistantNav = screen.getByRole('navigation', { name: 'Sidebar navigation' });
        expect(within(labAssistantNav).getByRole('link', { name: 'Help Queue' })).toHaveAttribute('href', '/help-queue');
        expect(within(labAssistantNav).getByRole('link', { name: 'Security & Activity' })).toHaveAttribute('href', '/security-activity');
        expect(within(labAssistantNav).queryByRole('link', { name: 'Schedules & Subjects' })).not.toBeInTheDocument();
        expect(within(labAssistantNav).queryByRole('link', { name: 'Policies & App Control' })).not.toBeInTheDocument();
        expect(within(labAssistantNav).queryByRole('link', { name: 'Copilot' })).not.toBeInTheDocument();
        expect(screen.queryByRole('button', { name: 'Open AI Lab Copilot' })).not.toBeInTheDocument();
        expect(document.querySelector('.notification-button')).not.toBeInTheDocument();
        expect(fetchMock).not.toHaveBeenCalledWith(expect.stringContaining('/api/v1/alerts'), expect.anything());
        expect(fetchMock).not.toHaveBeenCalledWith(expect.stringContaining('/api/v1/admin/overview'), expect.anything());
        unmount();

        fetchMock.mockClear();
        window.localStorage.setItem('role', 'SUBJECT_TEACHER');
        window.history.pushState({}, '', '/subjects-batches');

        render(<AppRouter />);
        await screen.findByRole('button', { name: 'Sign out' });
        expect(window.location.pathname).toBe('/schedules');
        expect(window.location.search).toContain('tab=subjects-batches');
        const teacherNav = screen.getByRole('navigation', { name: 'Sidebar navigation' });
        expect(within(teacherNav).getByRole('link', { name: 'Security & Activity' })).toHaveAttribute('href', '/security-activity');
        expect(within(teacherNav).getByRole('link', { name: 'Schedules & Subjects' })).toHaveAttribute('href', '/schedules');
        expect(within(teacherNav).getByRole('link', { name: 'Attendance' })).toHaveAttribute('href', '/attendance');
        expect(within(teacherNav).queryByRole('link', { name: 'Help Queue' })).not.toBeInTheDocument();
        expect(within(teacherNav).queryByRole('link', { name: 'Copilot' })).not.toBeInTheDocument();
        expect(screen.queryByRole('button', { name: 'Open AI Lab Copilot' })).not.toBeInTheDocument();
        expect(document.querySelector('.notification-button')).not.toBeInTheDocument();
        expect(fetchMock).not.toHaveBeenCalledWith(expect.stringContaining('/api/v1/alerts'), expect.anything());
        expect(fetchMock).not.toHaveBeenCalledWith(expect.stringContaining('/api/v1/admin/overview'), expect.anything());
    });
});

describe('SmartLab Guardian classroom deployment', () => {
    beforeEach(() => {
        window.localStorage.clear();
        window.history.pushState({}, '', '/live-overview');
        vi.stubGlobal('WebSocket', SilentSocket);
    });

    afterEach(() => {
        vi.unstubAllGlobals();
    });

    it('sends visitors without a session to the login page', async () => {
        mockServer({});
        render(<AppRouter />);
        expect(await screen.findByRole('button', { name: 'Sign In' })).toBeInTheDocument();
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
        expect(await screen.findByRole('button', { name: 'Sign In' })).toBeInTheDocument();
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

    it('opens Monitoring & Activity on real workstation activity without AI summary panels', async () => {
        window.localStorage.setItem('access_token', 'token');
        const fetchMock = mockServer({
            '/api/v1/devices': [{
                device_id: 'PC-01', pc_number: 'PC-01', device_name: 'PC-01',
                lab_id: 'LAB-1', lab_name: 'Lab 1', last_seen_at: now(),
                state: 'ACTIVE', telemetry: null, activity: null,
            }],
            '/api/v1/devices/PC-01/applications': [{
                event_id: 'app-1', device_id: 'PC-01', device_session_id: 'session-1',
                process_name: 'notepad.exe', started_at: now(), ended_at: null, duration_seconds: 120,
            }],
        });
        render(<AppRouter />);
        await screen.findByText('Workstation Stats');
        const navigation = screen.getByRole('navigation', { name: 'Sidebar navigation' });
        const monitoring = within(navigation).getByRole('link', { name: 'Monitoring & Activity' });
        await userEvent.click(monitoring);
        expect(await screen.findByText('notepad.exe')).toBeInTheDocument();
        expect(screen.queryByText(/AI Decision|AI Summary|Generate summary/i)).not.toBeInTheDocument();
        expect(fetchMock).toHaveBeenCalledWith('/api/v1/devices/PC-01/applications', expect.anything());
    });

    it('lists security events from the backend', async () => {
        window.localStorage.setItem('access_token', 'token');
        window.history.pushState({}, '', '/security-events');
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
        expect(await screen.findByRole('heading', { level: 1, name: 'Monitoring & Power Policies' })).toBeInTheDocument();
    });

    it('asks SmartLab Copilot on /copilot and runs a confirmed navigation action', async () => {
        window.localStorage.setItem('access_token', 'token');
        const fetchMock = mockServer({
            '/api/v1/admin/notifications': [],
            '/api/v1/assistant/status': { enabled: true, ready: true, documents_indexed: 5, chunks_indexed: 20, embedding_provider_configured: false, llm_provider_configured: false, provider_status: 'available', vector_store: 'SimpleVectorStore' },
            '/api/v1/assistant/conversations': [],
            '/api/v1/assistant/chat': {
                conversation_id: 'conv-1',
                conversation_title: 'any alerts?',
                reply: '1 of 1 workstations are online.',
                answer: '1 of 1 workstations are online.',
                source: 'built-in',
                actions: [{ type: 'navigate', label: 'Open Security Events', path: '/security-events' }],
                sources: [],
            },
            '/api/v1/admin/security-events': { items: [], total: 0, offset: 0, limit: 20 },
        });
        render(<AppRouter />);
        const nav = await screen.findByRole('navigation', { name: 'Sidebar navigation' });
        await userEvent.click(within(nav).getByRole('link', { name: 'Copilot' }));
        expect(window.location.pathname).toBe('/copilot');
        await userEvent.type(await screen.findByRole('textbox', { name: 'Message Lab Copilot' }), 'any alerts?{Enter}');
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
        expect(await screen.findByRole('button', { name: 'Start exam' })).toBeInTheDocument();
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
        expect((await screen.findAllByText('Asha Patel', {}, { timeout: 4000 })).length).toBeGreaterThan(0);
        expect(screen.getByText('Absent', { selector: '.sg-pill' })).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /export csv/i })).toBeInTheDocument();
    });

    it('lets LAB_ASSISTANT operate Help Queue without opening overview sockets and blocks admin routes directly', async () => {
        window.localStorage.setItem('access_token', 'assistant-token');
        window.localStorage.setItem('role', 'LAB_ASSISTANT');
        window.history.pushState({}, '', '/help-queue');
        const hand = {
            request_id: 'h-la-1', device_id: 'PC-01', pc_number: 'PC-01', device_name: 'PC-01', lab_id: 'LAB-1', lab_name: 'Lab 1',
            windows_user: null, message: 'Monitor cable loose', status: 'OPEN', created_at: now(),
            acknowledged_at: null, acknowledged_by: null, resolved_at: null, waiting_seconds: 12,
        };
        const fetchMock = mockServer({
            '/api/v1/admin/help-requests': [hand],
            '/api/v1/admin/help-requests/h-la-1/acknowledge': { ...hand, status: 'ACKNOWLEDGED' },
        }, 'LAB_ASSISTANT');
        const { unmount } = render(<AppRouter />);
        expect((await screen.findAllByText('Monitor cable loose')).length).toBe(2);
        expect(fetchMock).not.toHaveBeenCalledWith('/api/v1/admin/overview', expect.anything());
        await userEvent.click(screen.getByRole('button', { name: 'On my way' }));
        expect(fetchMock).toHaveBeenCalledWith('/api/v1/admin/help-requests/h-la-1/acknowledge', expect.objectContaining({ method: 'POST' }));
        unmount();

        window.history.pushState({}, '', '/security-events');
        const deniedMock = mockServer({}, 'LAB_ASSISTANT');
        render(<AppRouter />);
        expect(await screen.findByRole('alert')).toHaveTextContent('Access Restricted');
        expect(deniedMock).not.toHaveBeenCalledWith(expect.stringContaining('/api/v1/admin/security-events'), expect.anything());
    });

    it('lets SUBJECT_TEACHER view Attendance using assigned labs without overview polling and renders Users with all roles', async () => {
        window.localStorage.setItem('access_token', 'teacher-token');
        window.localStorage.setItem('role', 'SUBJECT_TEACHER');
        window.history.pushState({}, '', '/attendance');
        const weekday = (new Date().getDay() + 6) % 7;
        const teacherMock = mockServer({
            '/api/v1/labs': [{ lab_id: 'LAB-1', name: 'Lab 1', description: null, total_devices: 1, online_devices: 1 }],
            '/api/v1/labs/LAB-1/schedules': [{ schedule_id: 's1', lab_id: 'LAB-1', schedule_name: 'Operating Systems', description: null, weekday, schedule_date: null, start_time: '09:00:00', end_time: '11:00:00', enabled: true }],
            '/api/v1/schedules/s1/roster': [{ windows_user: '21cs001', display_name: 'Asha Patel' }],
            '/api/v1/attendance': {
                schedule_id: 's1', schedule_name: 'Operating Systems', lab_id: 'LAB-1', date: '2026-12-08', starts_at: now(), ends_at: future(),
                in_progress: true, grace_minutes: 10, roster_size: 1, counts: { PRESENT: 1, LATE: 0, ABSENT: 0, UNEXPECTED: 0 },
                students: [{ windows_user: '21cs001', display_name: 'Asha Patel', status: 'PRESENT', on_roster: true, first_seen: now(), seat: 'PC-01', device_id: 'PC-01', seats: ['PC-01'] }],
            },
        }, 'SUBJECT_TEACHER');
        const { unmount } = render(<AppRouter />);
        expect((await screen.findAllByText('Asha Patel', {}, { timeout: 4000 })).length).toBeGreaterThan(0);
        expect(teacherMock).not.toHaveBeenCalledWith('/api/v1/admin/overview', expect.anything());
        unmount();

        window.localStorage.setItem('role', 'SUPER_ADMIN');
        window.history.pushState({}, '', '/users');
        mockServer({
            '/api/v1/admin/users': [{ admin_id: 'u1', username: 'assistant1', role: 'LAB_ASSISTANT', enabled: true, lab_ids: ['LAB-1'] }],
        }, 'SUPER_ADMIN');
        render(<AppRouter />);
        expect(await screen.findByText('assistant1')).toBeInTheDocument();
        await userEvent.click(screen.getByRole('button', { name: 'Manage assistant1' }));
        expect(screen.getByRole('group', { name: 'Laboratory access' })).toBeInTheDocument();
        expect(screen.getAllByRole('option', { name: 'Lab Assistant' })).toHaveLength(2);
        expect(screen.getAllByRole('option', { name: 'Subject Teacher' })).toHaveLength(2);
    });

    it('redirects obsolete /lab-view, /notifications, and retired workspace routes without duplicate sidebar links', async () => {
        window.localStorage.setItem('access_token', 'token');
        window.history.pushState({}, '', '/lab-view');
        mockServer({}, 'LAB_ADMIN');

        const { unmount } = render(<AppRouter />);
        expect(await screen.findByRole('heading', { level: 1, name: 'Workstations' })).toBeInTheDocument();
        expect(window.location.pathname).toBe('/computers');
        const navigation = screen.getByRole('navigation', { name: 'Sidebar navigation' });
        expect(within(navigation).queryByRole('link', { name: 'Lab View' })).not.toBeInTheDocument();
        expect(within(navigation).getByRole('link', { name: 'Workstations' })).toHaveAttribute('href', '/computers');
        expect(within(navigation).getByRole('link', { name: 'Labs & Command Center' })).toHaveAttribute('href', '/labs');
        unmount();

        window.history.pushState({}, '', '/notifications');
        mockServer({
            '/api/v1/alerts': {
                alerts: [],
                summary: { critical_count: 0, warning_count: 0, info_count: 0, unresolved_count: 0, total_count: 0 },
                filtered_count: 0,
                limit: 15,
                offset: 0,
            },
        }, 'LAB_ADMIN');
        const { unmount: unmountAlerts } = render(<AppRouter />);
        expect(await screen.findByRole('heading', { level: 1, name: /Alerts/i })).toBeInTheDocument();
        expect(window.location.pathname).toBe('/alerts');
        unmountAlerts();

        window.history.pushState({}, '', '/shutdown');
        mockServer({ '/api/v1/admin/shutdown-events': [] }, 'LAB_ADMIN');
        render(<AppRouter />);
        expect(await screen.findByRole('heading', { level: 1, name: 'Shutdown' })).toBeInTheDocument();
        expect(window.location.pathname).toBe('/overrides');
        expect(window.location.search).toContain('tab=shutdown');
    });

    it('redirects obsolete /enrollment route to /computers without duplicate sidebar link', async () => {
        window.localStorage.setItem('access_token', 'token');
        window.localStorage.setItem('role', 'LAB_ADMIN');
        window.history.pushState({}, '', '/enrollment');
        mockServer({}, 'LAB_ADMIN');

        render(<AppRouter />);
        expect(await screen.findByRole('heading', { level: 1, name: 'Workstations' })).toBeInTheDocument();
        expect(window.location.pathname).toBe('/computers');
        const navigation = screen.getByRole('navigation', { name: 'Sidebar navigation' });
        expect(within(navigation).queryByRole('link', { name: 'Enroll Workstations' })).not.toBeInTheDocument();
    });
});
