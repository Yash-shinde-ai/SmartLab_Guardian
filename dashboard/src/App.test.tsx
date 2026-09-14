import { render, screen, waitFor } from '@testing-library/react';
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
});
