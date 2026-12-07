import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import DashboardOverview from './DashboardOverview';

const { getDashboardStats } = vi.hoisted(() => ({
    getDashboardStats: vi.fn(),
}));

vi.mock('../services/api', async (importOriginal) => {
    const actual = await importOriginal<typeof import('../services/api')>();
    class MockApiClient extends actual.ApiClient {
        static getDashboardStats = getDashboardStats;
    }
    return {
        ...actual,
        ApiClient: MockApiClient,
    };
});

// Mock recharts ResponsiveContainer to avoid size measurement issues in JSDOM
vi.mock('recharts', async () => {
    const original = await vi.importActual<any>('recharts');
    return {
        ...original,
        ResponsiveContainer: ({ children }: any) => <div data-testid="responsive-container">{children}</div>,
    };
});

describe('DashboardOverview', () => {
    beforeEach(() => {
        getDashboardStats.mockReset();
    });

    it('displays loading state while statistics are being fetched', () => {
        getDashboardStats.mockReturnValue(new Promise(() => {})); // Never resolves
        render(<DashboardOverview />);

        expect(screen.getByTestId('dashboard-loading')).toBeInTheDocument();
        expect(screen.getByText('Loading statistics')).toBeInTheDocument();
    });

    it('renders real statistics on successful response', async () => {
        getDashboardStats.mockResolvedValue({
            total_labs: 4,
            total_workstations: 40,
            online_workstations: 35,
            offline_workstations: 5,
            active_workstations: 25,
            idle_workstations: 10,
            energy_savings_kwh: null,
            carbon_savings_kg: null,
        });

        render(<DashboardOverview />);

        await waitFor(() => expect(screen.queryByTestId('dashboard-loading')).not.toBeInTheDocument());

        expect(screen.getByText('Total Labs')).toBeInTheDocument();
        expect(screen.getByText('4')).toBeInTheDocument();
        expect(screen.getByText('Total PCs')).toBeInTheDocument();
        expect(screen.getByText('40')).toBeInTheDocument();
        expect(screen.getByText('Online')).toBeInTheDocument();
        expect(screen.getAllByText('35').length).toBeGreaterThanOrEqual(1);
        expect(screen.getAllByText('Idle').length).toBeGreaterThanOrEqual(1);
        expect(screen.getAllByText('10').length).toBeGreaterThanOrEqual(1);
        expect(screen.getAllByText('Unavailable').length).toBeGreaterThanOrEqual(2);
    });

    it('displays empty state cleanly when there are zero devices', async () => {
        getDashboardStats.mockResolvedValue({
            total_labs: 0,
            total_workstations: 0,
            online_workstations: 0,
            offline_workstations: 0,
            active_workstations: 0,
            idle_workstations: 0,
            energy_savings_kwh: null,
            carbon_savings_kg: null,
        });

        render(<DashboardOverview />);

        await waitFor(() => expect(screen.queryByTestId('dashboard-loading')).not.toBeInTheDocument());

        expect(screen.getByTestId('empty-states')).toBeInTheDocument();
        expect(screen.getByText('No workstations registered')).toBeInTheDocument();
        expect(screen.getByText(/No devices enrolled/i)).toBeInTheDocument();
    });

    it('displays error state and retries successfully', async () => {
        getDashboardStats.mockRejectedValueOnce(new Error('Network error connecting to API'));

        render(<DashboardOverview />);

        await waitFor(() => expect(screen.getByTestId('dashboard-error')).toBeInTheDocument());
        expect(screen.getByText('Network error connecting to API')).toBeInTheDocument();

        // Setup success for retry
        getDashboardStats.mockResolvedValueOnce({
            total_labs: 1,
            total_workstations: 5,
            online_workstations: 5,
            offline_workstations: 0,
            active_workstations: 3,
            idle_workstations: 2,
            energy_savings_kwh: null,
            carbon_savings_kg: null,
        });

        const retryButton = screen.getByRole('button', { name: /retry/i });
        await userEvent.click(retryButton);

        await waitFor(() => expect(screen.queryByTestId('dashboard-error')).not.toBeInTheDocument());
        expect(screen.getAllByText('5').length).toBeGreaterThanOrEqual(1);
    });
});
