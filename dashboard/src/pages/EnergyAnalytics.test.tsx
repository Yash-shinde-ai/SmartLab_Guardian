import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import EnergyAnalytics, { formatCurrency } from './EnergyAnalytics';

const { getEnergyAnalytics, getLabs, getDevices, estimateEnergy } = vi.hoisted(() => ({
    getEnergyAnalytics: vi.fn(),
    getLabs: vi.fn(),
    getDevices: vi.fn(),
    estimateEnergy: vi.fn(),
}));

vi.mock('../services/api', () => ({
    ApiClient: {
        getEnergyAnalytics,
        getLabs,
        getDevices,
        estimateEnergy,
    },
}));

describe('formatCurrency helper', () => {
    it('formats INR amounts to 2 decimal places with rupee symbol and eliminates floating-point noise', () => {
        expect(formatCurrency(0.9500000000000001, 'INR')).toBe('₹0.95');
        expect(formatCurrency(12.3, 'INR')).toBe('₹12.30');
        expect(formatCurrency(0, 'INR')).toBe('₹0.00');
    });

    it('formats non-INR currencies with code prefix', () => {
        expect(formatCurrency(0.15, 'USD')).toBe('USD 0.15');
        expect(formatCurrency(100.5, 'EUR')).toBe('EUR 100.50');
    });

    it('returns "Unavailable" when amount is null, undefined, or NaN', () => {
        expect(formatCurrency(null, 'INR')).toBe('Unavailable');
        expect(formatCurrency(undefined, 'INR')).toBe('Unavailable');
        expect(formatCurrency(NaN, 'INR')).toBe('Unavailable');
    });
});

describe('EnergyAnalytics page component', () => {
    beforeEach(() => {
        getEnergyAnalytics.mockReset();
        getLabs.mockReset();
        getDevices.mockReset();
        estimateEnergy.mockReset();

        getLabs.mockResolvedValue([
            { lab_id: 'LAB-01', name: 'AI/ML Lab', total_devices: 10, online_devices: 8 },
        ]);

        getDevices.mockResolvedValue([
            {
                device_id: 'PC-01',
                pc_number: 'PC-01',
                device_name: 'Workstation 01',
                lab_name: 'AI/ML Lab',
                lab_id: 'LAB-01',
                state: 'ACTIVE',
                telemetry: {
                    cpu_percent: 25.0,
                    memory_percent: 40.0,
                    disk_percent: 50.0,
                    uptime_seconds: 3600,
                    is_stale: false,
                    collected_at: '2026-11-01T15:00:00Z',
                },
            },
            {
                device_id: 'PC-02',
                pc_number: 'PC-02',
                device_name: 'Workstation 02',
                lab_name: 'AI/ML Lab',
                lab_id: 'LAB-01',
                state: 'OFFLINE',
                telemetry: {
                    cpu_percent: 0,
                    memory_percent: 0,
                    disk_percent: 0,
                    uptime_seconds: 0,
                    is_stale: true,
                    collected_at: '2026-11-01T10:00:00Z',
                },
            },
        ]);
    });

    it('displays loading state while analytics are being computed', () => {
        getEnergyAnalytics.mockReturnValue(new Promise(() => {}));
        render(<EnergyAnalytics />);

        expect(screen.getByTestId('energy-loading')).toBeInTheDocument();
        expect(screen.getByText('Calculating energy analytics')).toBeInTheDocument();
    });

    it('renders real analytics and assumptions upon success (USD mock)', async () => {
        getEnergyAnalytics.mockResolvedValue({
            reporting_period: 'today',
            start_time: '2026-10-31T00:00:00Z',
            end_time: '2026-10-31T20:00:00Z',
            is_estimated: true,
            measurement_type: 'ESTIMATED',
            calculation_method: 'Interval-merged shutdown off-duration',
            assumptions: {
                idle_wattage: 65,
                standby_wattage: 2,
                delta_wattage: 63,
                tariff_per_kwh: 0.20,
                currency: 'USD',
                co2_factor_kg_per_kwh: 0.82,
            },
            total_labs: 1,
            total_workstations: 5,
            total_shutdown_events: 3,
            total_saved_hours: 12.0,
            total_energy_saved_kwh: 0.756,
            total_cost_saved: 0.15,
            co2_avoided_kg: 0.62,
            labs: [
                {
                    lab_id: 'LAB-01',
                    lab_name: 'AI/ML Lab',
                    total_devices: 5,
                    shutdown_events_count: 3,
                    saved_hours: 12.0,
                    energy_saved_kwh: 0.756,
                    cost_saved: 0.15,
                    co2_avoided_kg: 0.62,
                    workstations: [
                        {
                            device_id: 'PC-01',
                            pc_number: 'PC-01',
                            device_name: 'Workstation 01',
                            lab_id: 'LAB-01',
                            lab_name: 'AI/ML Lab',
                            shutdown_events_count: 3,
                            saved_hours: 12.0,
                            energy_saved_kwh: 0.756,
                            cost_saved: 0.15,
                            co2_avoided_kg: 0.62,
                            measurement_type: 'ESTIMATED',
                        },
                    ],
                },
            ],
        });

        render(<EnergyAnalytics />);

        await waitFor(() => expect(screen.queryByTestId('energy-loading')).not.toBeInTheDocument());

        expect(screen.getByText('ESTIMATED MODEL (NON-METERED)')).toBeInTheDocument();
        expect(screen.getByText('UNMEASURED HARDWARE')).toBeInTheDocument();
        expect(screen.getByText('Estimated Energy Avoided')).toBeInTheDocument();
        expect(screen.getAllByText('0.76 kWh').length).toBeGreaterThanOrEqual(1);
        expect(screen.getAllByText('USD 0.15').length).toBeGreaterThanOrEqual(1);
        expect(screen.getAllByText('12.0 hrs').length).toBeGreaterThanOrEqual(1);
        expect(screen.getByText('Avoided Power (ΔP): 63 W')).toBeInTheDocument();
        expect(screen.getAllByText('AI/ML Lab').length).toBeGreaterThanOrEqual(1);
        expect(screen.getByText('PC-01')).toBeInTheDocument();
        expect(screen.getByText('Baseline Physical Power Consumption: Unavailable (Non-Metered)')).toBeInTheDocument();
    });

    it('renders INR currency formatting correctly with ₹ symbol avoiding floating-point noise', async () => {
        getEnergyAnalytics.mockResolvedValue({
            reporting_period: 'today',
            start_time: '2026-10-31T00:00:00Z',
            end_time: '2026-10-31T20:00:00Z',
            is_estimated: true,
            measurement_type: 'ESTIMATED',
            calculation_method: 'Interval-merged shutdown off-duration',
            assumptions: {
                idle_wattage: 65,
                standby_wattage: 2,
                delta_wattage: 63,
                tariff_per_kwh: 9.50,
                currency: 'INR',
                co2_factor_kg_per_kwh: 0.82,
            },
            total_labs: 1,
            total_workstations: 5,
            total_shutdown_events: 2,
            total_saved_hours: 4.0,
            total_energy_saved_kwh: 0.252,
            total_cost_saved: 2.3940000000000001, // floating-point noise from backend
            co2_avoided_kg: 0.21,
            labs: [
                {
                    lab_id: 'LAB-01',
                    lab_name: 'AI/ML Lab',
                    total_devices: 5,
                    shutdown_events_count: 2,
                    saved_hours: 4.0,
                    energy_saved_kwh: 0.252,
                    cost_saved: 2.3940000000000001,
                    co2_avoided_kg: 0.21,
                    workstations: [],
                },
            ],
        });

        render(<EnergyAnalytics />);

        await waitFor(() => expect(screen.queryByTestId('energy-loading')).not.toBeInTheDocument());

        // 2.394 rounds to 2.39 formatted with ₹
        expect(screen.getAllByText('₹2.39').length).toBeGreaterThanOrEqual(1);
        expect(screen.getByText('Tariff: ₹9.50/kWh')).toBeInTheDocument();
    });

    it('displays simulated demonstration warning badge when simulations are detected', async () => {
        getEnergyAnalytics.mockResolvedValue({
            reporting_period: 'today',
            start_time: '2026-10-31T00:00:00Z',
            end_time: '2026-10-31T20:00:00Z',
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
            total_workstations: 5,
            total_shutdown_events: 0,
            simulated_events_count: 3,
            total_saved_hours: 0.0,
            total_energy_saved_kwh: 0.0,
            total_cost_saved: null,
            co2_avoided_kg: null,
            labs: [],
        });

        render(<EnergyAnalytics />);

        await waitFor(() => expect(screen.queryByTestId('energy-loading')).not.toBeInTheDocument());

        expect(screen.getByText('3 Simulated Events Excluded')).toBeInTheDocument();
        expect(screen.getByText('ESTIMATED MODEL (NON-METERED)')).toBeInTheDocument();
    });

    it('displays empty state cleanly when zero shutdowns occurred', async () => {
        getEnergyAnalytics.mockResolvedValue({
            reporting_period: 'today',
            start_time: '2026-10-31T00:00:00Z',
            end_time: '2026-10-31T20:00:00Z',
            is_estimated: true,
            measurement_type: 'ESTIMATED',
            calculation_method: 'Interval-merged shutdown off-duration',
            assumptions: {
                idle_wattage: 65,
                standby_wattage: 2,
                delta_wattage: 63,
                tariff_per_kwh: null,
                currency: 'USD',
                co2_factor_kg_per_kwh: 0.82,
            },
            total_labs: 1,
            total_workstations: 5,
            total_shutdown_events: 0,
            total_saved_hours: 0.0,
            total_energy_saved_kwh: 0.0,
            total_cost_saved: null,
            co2_avoided_kg: null,
            labs: [],
        });

        render(<EnergyAnalytics />);

        await waitFor(() => expect(screen.queryByTestId('energy-loading')).not.toBeInTheDocument());

        expect(screen.getByTestId('energy-empty')).toBeInTheDocument();
        expect(screen.getByText('No Automated Shutdowns in Period')).toBeInTheDocument();
        expect(screen.getAllByText('Unavailable').length).toBeGreaterThanOrEqual(1);
    });

    it('displays error state and retries successfully', async () => {
        getEnergyAnalytics.mockRejectedValueOnce(new Error('Backend connection failed'));

        render(<EnergyAnalytics />);

        await waitFor(() => expect(screen.getByTestId('energy-error')).toBeInTheDocument());
        expect(screen.getByText('Backend connection failed')).toBeInTheDocument();

        getEnergyAnalytics.mockResolvedValueOnce({
            reporting_period: 'today',
            start_time: '2026-10-31T00:00:00Z',
            end_time: '2026-10-31T20:00:00Z',
            is_estimated: true,
            measurement_type: 'ESTIMATED',
            calculation_method: 'Interval-merged shutdown off-duration',
            assumptions: {
                idle_wattage: 65,
                standby_wattage: 2,
                delta_wattage: 63,
                tariff_per_kwh: null,
                currency: 'USD',
                co2_factor_kg_per_kwh: 0.82,
            },
            total_labs: 0,
            total_workstations: 0,
            total_shutdown_events: 0,
            total_saved_hours: 0.0,
            total_energy_saved_kwh: 0.0,
            total_cost_saved: null,
            co2_avoided_kg: null,
            labs: [],
        });

        const retryBtn = screen.getByTestId('energy-retry');
        await userEvent.click(retryBtn);

        await waitFor(() => expect(screen.queryByTestId('energy-error')).not.toBeInTheDocument());
        expect(screen.getByTestId('energy-empty')).toBeInTheDocument();
    });

    it('executes interactive workstation energy estimation via Phase E2 API', async () => {
        getEnergyAnalytics.mockResolvedValue({
            reporting_period: 'today',
            start_time: '2026-10-31T00:00:00Z',
            end_time: '2026-10-31T20:00:00Z',
            is_estimated: true,
            measurement_type: 'ESTIMATED',
            calculation_method: 'Interval-merged shutdown off-duration',
            assumptions: {
                idle_wattage: 65,
                standby_wattage: 2,
                delta_wattage: 63,
                tariff_per_kwh: 10.0,
                currency: 'INR',
                co2_factor_kg_per_kwh: 0.82,
            },
            total_labs: 1,
            total_workstations: 1,
            total_shutdown_events: 0,
            total_saved_hours: 0.0,
            total_energy_saved_kwh: 0.0,
            total_cost_saved: null,
            co2_avoided_kg: null,
            labs: [],
        });

        estimateEnergy.mockResolvedValueOnce({
            device_id: 'PC-01',
            consumption: {
                duration_seconds: 3600.0,
                power_watts: 92.5,
                energy_kwh: 0.0925,
                cost: 0.925,
                currency: 'INR',
                measurement_type: 'ESTIMATED',
                power_method: 'TELEMETRY_LOAD_MODEL',
                is_calibrated: false,
                is_energy_measured: false,
            },
            potential_savings: {
                eligible_duration_seconds: 3600.0,
                current_power_watts: 92.5,
                target_power_watts: 2.0,
                delta_power_watts: 90.5,
                potential_savings_kwh: 0.0905,
                potential_cost_savings: 0.905,
                currency: 'INR',
                current_method: 'TELEMETRY_LOAD_MODEL',
                target_method: 'PROFILE_SLEEP',
                is_calibrated: false,
                assumptions_note: 'Hypothetical avoided power transitioning from 92.5W to 2.0W.',
            },
            is_calibrated: false,
            profile_note: 'Telemetry load model interpolation between idle and active wattage. Uncalibrated.',
            read_only: true,
        });

        render(<EnergyAnalytics />);

        await waitFor(() => expect(screen.queryByTestId('energy-loading')).not.toBeInTheDocument());

        expect(screen.getByTestId('workstation-estimator-panel')).toBeInTheDocument();

        const submitBtn = screen.getByTestId('estimator-submit-button');
        await userEvent.click(submitBtn);

        await waitFor(() => expect(screen.getByTestId('estimator-results')).toBeInTheDocument());

        expect(screen.getByText('0.0925 kWh')).toBeInTheDocument();
        // 0.925 rounds to 0.93 or 0.92 formatted with ₹
        expect(screen.getByText('₹0.93')).toBeInTheDocument();
        expect(screen.getByText('0.0905 kWh')).toBeInTheDocument();
        expect(screen.getByText('₹0.91')).toBeInTheDocument();
        expect(screen.getByText('Method: TELEMETRY_LOAD_MODEL')).toBeInTheDocument();
        expect(screen.getByText('ESTIMATED (UNMETERED ASSUMPTION)')).toBeInTheDocument();
    });

    it('shows demonstration warning badge when user enters custom wattage', async () => {
        getEnergyAnalytics.mockResolvedValue({
            reporting_period: 'today',
            start_time: '2026-10-31T00:00:00Z',
            end_time: '2026-10-31T20:00:00Z',
            is_estimated: true,
            measurement_type: 'ESTIMATED',
            calculation_method: 'Interval-merged shutdown off-duration',
            assumptions: {
                idle_wattage: 65,
                standby_wattage: 2,
                delta_wattage: 63,
                tariff_per_kwh: 10.0,
                currency: 'INR',
                co2_factor_kg_per_kwh: 0.82,
            },
            total_labs: 1,
            total_workstations: 1,
            total_shutdown_events: 0,
            total_saved_hours: 0.0,
            total_energy_saved_kwh: 0.0,
            total_cost_saved: null,
            co2_avoided_kg: null,
            labs: [],
        });

        estimateEnergy.mockResolvedValueOnce({
            device_id: null,
            consumption: {
                duration_seconds: 3600.0,
                power_watts: 150.0,
                energy_kwh: 0.15,
                cost: 1.5,
                currency: 'INR',
                measurement_type: 'ESTIMATED',
                power_method: 'PROFILE_CUSTOM',
                is_calibrated: false,
                is_energy_measured: false,
            },
            potential_savings: null,
            is_calibrated: false,
            profile_note: 'User-supplied power wattage. Uncalibrated estimate.',
            read_only: true,
        });

        render(<EnergyAnalytics />);

        await waitFor(() => expect(screen.queryByTestId('energy-loading')).not.toBeInTheDocument());

        const customWattsInput = screen.getByTestId('estimator-custom-watts-input');
        await userEvent.type(customWattsInput, '150');

        const submitBtn = screen.getByTestId('estimator-submit-button');
        await userEvent.click(submitBtn);

        await waitFor(() => {
            expect(screen.getByText('DEMONSTRATION CALCULATION - UNCALIBRATED ASSUMPTION')).toBeInTheDocument();
        });
        expect(screen.getByText('0.1500 kWh')).toBeInTheDocument();
        expect(screen.getByText('₹1.50')).toBeInTheDocument();
    });

    it('shows stale telemetry indicator for offline devices', async () => {
        getEnergyAnalytics.mockResolvedValue({
            reporting_period: 'today',
            start_time: '2026-10-31T00:00:00Z',
            end_time: '2026-10-31T20:00:00Z',
            is_estimated: true,
            measurement_type: 'ESTIMATED',
            calculation_method: 'Interval-merged shutdown off-duration',
            assumptions: {
                idle_wattage: 65,
                standby_wattage: 2,
                delta_wattage: 63,
                tariff_per_kwh: 10.0,
                currency: 'INR',
                co2_factor_kg_per_kwh: 0.82,
            },
            total_labs: 1,
            total_workstations: 2,
            total_shutdown_events: 0,
            total_saved_hours: 0.0,
            total_energy_saved_kwh: 0.0,
            total_cost_saved: null,
            co2_avoided_kg: null,
            labs: [],
        });

        render(<EnergyAnalytics />);

        await waitFor(() => expect(screen.queryByTestId('energy-loading')).not.toBeInTheDocument());

        const select = screen.getByTestId('estimator-device-select');
        await userEvent.selectOptions(select, 'PC-02');

        expect(screen.getByText('Stale/Offline')).toBeInTheDocument();
    });
});
