import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import AppRouter from './router';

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

    it('redirects expired local sessions to the login view cleanly', async () => {
        window.localStorage.setItem('access_token', 'expired-token');
        window.localStorage.setItem('expires_at', new Date(Date.now() - 60_000).toISOString());

        render(<AppRouter />);

        await waitFor(() => expect(screen.getByText('Welcome Back!')).toBeInTheDocument());
        expect(window.localStorage.getItem('access_token')).toBeNull();
    });

    it('invokes server-side logout when clicking Sign Out in DashboardLayout', async () => {
        window.localStorage.setItem('access_token', 'active-token');
        window.localStorage.setItem('role', 'SUPER_ADMIN');
        window.localStorage.setItem('expires_at', new Date(Date.now() + 600_000).toISOString());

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
        await waitFor(() => expect(window.localStorage.getItem('access_token')).toBeNull());
    });
});
