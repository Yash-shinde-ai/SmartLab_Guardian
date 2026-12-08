import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import AppRouter from './router';
import { ApiClient } from './services/api';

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

    it('renders the premium laboratory command-center dashboard for authenticated users', async () => {
        window.localStorage.setItem('access_token', 'demo-token');

        render(<AppRouter />);

        expect(screen.getAllByText('Dashboard').length).toBeGreaterThan(0);
        expect(screen.getByText('SmartLab Guardian')).toBeInTheDocument();
        await waitFor(() => expect(fetchMock).toHaveBeenCalledWith('/api/v1/devices', expect.anything()));
        await waitFor(() => expect(screen.getByText('No workstations registered')).toBeInTheDocument());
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
            screen.getByRole('link', { name: 'Labs' }),
        );
        expect(screen.getByRole('link', { name: 'Activity' })).toHaveAttribute('href', '/activity');
        expect(screen.getByRole('link', { name: 'Intelligence' })).toHaveAttribute('href', '/intelligence');
        expect(screen.getByRole('link', { name: 'Audit Logs' })).toHaveAttribute('href', '/audit-logs');
        expect(screen.queryByRole('link', { name: 'Users' })).not.toBeInTheDocument();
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
        const alert = vi.spyOn(window, 'alert').mockImplementation(() => {});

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
        const alert = vi.spyOn(window, 'alert').mockImplementation(() => {});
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
        const alert = vi.spyOn(window, 'alert').mockImplementation(() => {});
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
        const alert = vi.spyOn(window, 'alert').mockImplementation(() => {});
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
        const alert = vi.spyOn(window, 'alert').mockImplementation(() => {});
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
        expect(fetchMock).toHaveBeenCalledWith('/api/v1/devices', expect.anything());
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
            send(_data: string) {}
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
            send(_data: string) {}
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

    it('gates Restricted Applications sidebar link to SUPER_ADMIN/LAB_ADMIN while keeping Security & Activity visible to FACULTY', async () => {
        window.localStorage.setItem('access_token', 'session-token');
        window.localStorage.setItem('role', 'FACULTY');

        const { unmount } = render(<AppRouter />);
        await screen.findByRole('button', { name: 'Sign out' });
        expect(screen.getByRole('link', { name: 'Security & Activity' })).toHaveAttribute('href', '/security-activity');
        expect(screen.queryByRole('link', { name: 'Restricted Applications' })).not.toBeInTheDocument();
        unmount();

        window.localStorage.setItem('role', 'SUPER_ADMIN');
        render(<AppRouter />);
        await screen.findByRole('button', { name: 'Sign out' });
        expect(screen.getByRole('link', { name: 'Security & Activity' })).toHaveAttribute('href', '/security-activity');
        expect(screen.getByRole('link', { name: 'Lab Assistant' })).toHaveAttribute('href', '/lab-assistant');
        expect(screen.getByRole('link', { name: 'Restricted Applications' })).toHaveAttribute('href', '/restricted-applications');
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
        window.history.pushState({}, '', '/dashboard');
        render(<AppRouter />);
        await screen.findByRole('button', { name: 'Sign out' });
        expect(screen.getByRole('link', { name: 'Restricted Applications' })).toHaveAttribute('href', '/restricted-applications');
        expect(screen.getByRole('link', { name: 'Subjects & Batches' })).toHaveAttribute('href', '/subjects-batches');
    });

    it('restricts LAB_ASSISTANT and SUBJECT_TEACHER navigation and avoids alert polling 403s', async () => {
        window.localStorage.setItem('access_token', 'assistant-token');
        window.localStorage.setItem('role', 'LAB_ASSISTANT');
        window.history.pushState({}, '', '/lab-assistant');

        const { unmount } = render(<AppRouter />);
        await screen.findByRole('button', { name: 'Sign out' });
        const labAssistantNav = screen.getByRole('navigation', { name: 'Sidebar navigation' });
        expect(within(labAssistantNav).getByRole('link', { name: 'Lab Assistant' })).toHaveAttribute('href', '/lab-assistant');
        expect(within(labAssistantNav).getByRole('link', { name: 'Security & Activity' })).toHaveAttribute('href', '/security-activity');
        expect(within(labAssistantNav).queryByRole('link', { name: 'Schedules' })).not.toBeInTheDocument();
        expect(within(labAssistantNav).queryByRole('link', { name: 'Restricted Applications' })).not.toBeInTheDocument();
        expect(document.querySelector('.notification-button')).not.toBeInTheDocument();
        expect(fetchMock).not.toHaveBeenCalledWith(expect.stringContaining('/api/v1/alerts'), expect.anything());
        unmount();

        fetchMock.mockClear();
        window.localStorage.setItem('role', 'SUBJECT_TEACHER');
        window.history.pushState({}, '', '/subjects-batches');

        render(<AppRouter />);
        await screen.findByRole('button', { name: 'Sign out' });
        const teacherNav = screen.getByRole('navigation', { name: 'Sidebar navigation' });
        expect(within(teacherNav).getByRole('link', { name: 'Security & Activity' })).toHaveAttribute('href', '/security-activity');
        expect(within(teacherNav).getByRole('link', { name: 'Schedules' })).toHaveAttribute('href', '/schedules');
        expect(within(teacherNav).getByRole('link', { name: 'Subjects & Batches' })).toHaveAttribute('href', '/subjects-batches');
        expect(within(teacherNav).queryByRole('link', { name: 'Lab Assistant' })).not.toBeInTheDocument();
        expect(document.querySelector('.notification-button')).not.toBeInTheDocument();
        expect(fetchMock).not.toHaveBeenCalledWith(expect.stringContaining('/api/v1/alerts'), expect.anything());
    });
});
