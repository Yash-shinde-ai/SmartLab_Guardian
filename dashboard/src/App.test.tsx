import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import AppRouter from './router';

describe('SmartLab Guardian dashboard', () => {
    beforeEach(() => {
        window.localStorage.clear();
        window.history.pushState({}, '', '/dashboard');
    });

    afterEach(() => {
        vi.unstubAllGlobals();
    });

    it('renders the premium laboratory command-center dashboard for authenticated users', () => {
        window.localStorage.setItem('access_token', 'demo-token');

        render(<AppRouter />);

        expect(screen.getAllByText('Dashboard').length).toBeGreaterThan(0);
        expect(screen.getByText('SmartLab Guardian')).toBeInTheDocument();
    });

    it('opens Smart Lab Intelligence directly below Dashboard and renders the backend summary', async () => {
        window.localStorage.setItem('access_token', 'test-token');
        const fetchSummary = vi.fn(async (url: string) => ({
            ok: true,
            json: async () => url.endsWith('/scheduled-activity') ? {
                sessions: [{ schedule_id: 's-1', lab: 'Lab 1', batch: 'Batch A' }],
                pages: [{ schedule_id: 's-1', lab: 'Lab 1', batch: 'Batch A', url: 'https://example.org/lesson', workstations: 1 }],
            } : {
                summary: 'Check disk usage.',
                model: 'test-model',
                sampled_workstations: 2,
                applications: [{ name: 'notepad.exe', workstations: 1 }],
                browsers: [{ name: 'Edge', workstations: 2 }],
            },
        }));
        vi.stubGlobal('fetch', fetchSummary);
        render(<AppRouter />);

        const navigation = screen.getByRole('navigation', { name: 'Sidebar navigation' });
        const [dashboard, intelligence] = within(navigation).getAllByRole('link');
        expect(dashboard).toHaveTextContent('Dashboard');
        expect(intelligence).toHaveTextContent('Smart Lab Intelligence');
        await userEvent.click(intelligence);
        expect(await screen.findByText('https://example.org/lesson')).toBeInTheDocument();
        await userEvent.click(screen.getByRole('button', { name: 'Generate summary' }));

        expect(await screen.findByText('Check disk usage.')).toBeInTheDocument();
        expect(screen.getByText('notepad.exe · 1 workstation')).toBeInTheDocument();
        expect(screen.getByText('Edge · 2 workstations')).toBeInTheDocument();
        expect(fetchSummary).toHaveBeenCalledWith('/api/v1/intelligence/summary', expect.objectContaining({ method: 'POST' }));
    });
});
