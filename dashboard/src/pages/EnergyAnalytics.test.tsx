import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import EnergyAnalytics, { formatCurrency } from './EnergyAnalytics';
import type { EnergyAnalyticsResponse } from '../types/models';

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

const makeEnergyResponse = (
    overrides: Partial<EnergyAnalyticsResponse> = {},
): EnergyAnalyticsResponse => {
    const response: EnergyAnalyticsResponse = {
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
        total_labs: 0,
        total_workstations: 0,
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
        active_devices: 0,
        average_consumption_kwh_per_device: 0,
    };

    return {
        ...response,
        ...overrides,
        assumptions: { ...response.assumptions, ...overrides.assumptions },
    };
};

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
        expect(screen.getByText('Loading energy analytics')).toBeInTheDocument();
    });

    it('sends custom reporting dates to the analytics API', async () => {
        getEnergyAnalytics.mockReturnValue(new Promise(() => {}));
        render(<EnergyAnalytics />);

        await userEvent.click(screen.getByRole('button', { name: 'Custom' }));
        await userEvent.type(screen.getByLabelText('Custom start date'), '2026-10-01');
        await userEvent.type(screen.getByLabelText('Custom end date'), '2026-10-05');

        await waitFor(() => {
            expect(getEnergyAnalytics).toHaveBeenLastCalledWith(expect.objectContaining({
                time_range: 'all',
                start_time: new Date('2026-10-01T00:00:00').toISOString(),
                end_time: new Date('2026-10-05T23:59:59.999').toISOString(),
            }));
        });
    });

    it('combines the reporting period, lab, and workstation filters in the analytics request', async () => {
        getEnergyAnalytics.mockReturnValue(new Promise(() => {}));
        render(<EnergyAnalytics />);

        await userEvent.click(screen.getByRole('button', { name: 'This Week' }));
        await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Filter by Laboratory' }), 'LAB-01');
        await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Filter by Workstation' }), 'PC-02');

        await waitFor(() => {
            expect(getEnergyAnalytics).toHaveBeenLastCalledWith(expect.objectContaining({
                time_range: 'week',
                lab_id: 'LAB-01',
                device_id: 'PC-02',
                granularity: 'daily',
            }));
        });
    });

    it('does not allow a slower response for old filters to replace the current result', async () => {
        let resolveInitial!: (response: EnergyAnalyticsResponse) => void;
        let resolveCurrent!: (response: EnergyAnalyticsResponse) => void;
        getEnergyAnalytics
            .mockImplementationOnce(() => new Promise((resolve) => { resolveInitial = resolve; }))
            .mockImplementationOnce(() => new Promise((resolve) => { resolveCurrent = resolve; }));

        render(<EnergyAnalytics />);
        await waitFor(() => expect(getEnergyAnalytics).toHaveBeenCalledTimes(1));
        await userEvent.click(screen.getByRole('button', { name: 'This Week' }));
        await waitFor(() => expect(getEnergyAnalytics).toHaveBeenCalledTimes(2));

        resolveCurrent(makeEnergyResponse({ total_workstations: 9 }));
        await waitFor(() => expect(screen.getByText('9', { selector: 'strong' })).toBeInTheDocument());
        resolveInitial(makeEnergyResponse({ total_workstations: 1 }));

        expect(screen.getByText('9', { selector: 'strong' })).toBeInTheDocument();
        expect(screen.queryByText('1', { selector: 'strong' })).not.toBeInTheDocument();
    });

    it('does not retain an exportable previous response when a new filter request fails', async () => {
        getEnergyAnalytics
            .mockResolvedValueOnce(makeEnergyResponse({ total_workstations: 4 }))
            .mockRejectedValueOnce(new Error('Analytics service unavailable'));

        render(<EnergyAnalytics />);
        await waitFor(() => expect(screen.getByRole('button', { name: 'Export energy analytics CSV' })).toBeInTheDocument());
        await userEvent.click(screen.getByRole('button', { name: 'This Week' }));

        expect(await screen.findByTestId('energy-error')).toHaveTextContent('Analytics service unavailable');
        expect(screen.queryByRole('button', { name: 'Export energy analytics CSV' })).not.toBeInTheDocument();
    });

    it('exports the selected filters and actual response values, including unavailable costs', async () => {
        getEnergyAnalytics.mockResolvedValue(makeEnergyResponse({
            reporting_period: 'this-week',
            total_energy_consumed_kwh: 1.25,
            estimated_cost: null,
            devices: [{
                device_id: 'PC-02',
                pc_number: 'PC-02',
                device_name: 'Workstation 02',
                lab_id: 'LAB-01',
                lab_name: 'AI/ML Lab',
                start_time: null,
                end_time: null,
                energy_consumed_kwh: 1.25,
                estimated_cost: null,
                active_duration_seconds: 900,
                idle_duration_seconds: 3600,
                background_work_duration_seconds: 0,
                measurement_type: 'ESTIMATED',
            }],
            series: [{
                bucket_start: '2026-10-31T00:00:00Z',
                bucket_end: '2026-11-01T00:00:00Z',
                label: 'Oct 31',
                energy_consumed_kwh: 1.25,
                estimated_cost: null,
                active_duration_seconds: 900,
                idle_duration_seconds: 3600,
                background_work_duration_seconds: 0,
            }],
        }));

        const createObjectURLDescriptor = Object.getOwnPropertyDescriptor(URL, 'createObjectURL');
        const revokeObjectURLDescriptor = Object.getOwnPropertyDescriptor(URL, 'revokeObjectURL');
        const createObjectURL = vi.fn().mockReturnValue('blob:energy-analytics');
        const revokeObjectURL = vi.fn();
        Object.defineProperty(URL, 'createObjectURL', { configurable: true, value: createObjectURL });
        Object.defineProperty(URL, 'revokeObjectURL', { configurable: true, value: revokeObjectURL });
        const anchorClick = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});

        try {
            render(<EnergyAnalytics />);
            await waitFor(() => expect(screen.queryByTestId('energy-loading')).not.toBeInTheDocument());
            await userEvent.click(screen.getByRole('button', { name: 'This Week' }));
            await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Filter by Laboratory' }), 'LAB-01');
            await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Filter by Workstation' }), 'PC-02');
            await waitFor(() => expect(getEnergyAnalytics).toHaveBeenLastCalledWith(expect.objectContaining({
                time_range: 'week',
                lab_id: 'LAB-01',
                device_id: 'PC-02',
            })));

            await userEvent.click(screen.getByRole('button', { name: 'Export energy analytics CSV' }));
            const blob = createObjectURL.mock.calls[0][0] as Blob;
            const csv = await new Promise<string>((resolve) => {
                const reader = new FileReader();
                reader.onload = () => resolve(String(reader.result));
                reader.readAsText(blob);
            });

            expect(csv).toContain('"selected_range","week"');
            expect(csv).toContain('"selected_lab_id","LAB-01"');
            expect(csv).toContain('"selected_device_id","PC-02"');
            expect(csv).toContain('"modeled_energy_consumed","1.25","kWh"');
            expect(csv).toContain('"estimated_consumption_cost","Unavailable","INR"');
            expect(csv).toContain('"PC-02","AI/ML Lab","1.25"');
            expect(csv).toContain('"ESTIMATED"');
            expect(createObjectURL).toHaveBeenCalledOnce();
            expect(revokeObjectURL).toHaveBeenCalledWith('blob:energy-analytics');
            expect(anchorClick).toHaveBeenCalledOnce();
        } finally {
            anchorClick.mockRestore();
            if (createObjectURLDescriptor) {
                Object.defineProperty(URL, 'createObjectURL', createObjectURLDescriptor);
            } else {
                Reflect.deleteProperty(URL, 'createObjectURL');
            }
            if (revokeObjectURLDescriptor) {
                Object.defineProperty(URL, 'revokeObjectURL', revokeObjectURLDescriptor);
            } else {
                Reflect.deleteProperty(URL, 'revokeObjectURL');
            }
        }
    });

    it('reports and retries failures loading authorized filter metadata', async () => {
        getLabs.mockRejectedValueOnce(new Error('Lab access unavailable'));
        getEnergyAnalytics.mockReturnValue(new Promise(() => {}));
        render(<EnergyAnalytics />);

        expect(await screen.findByTestId('energy-metadata-error')).toHaveTextContent('Lab access unavailable');
        await userEvent.click(screen.getByRole('button', { name: 'Retry' }));

        await waitFor(() => expect(screen.queryByTestId('energy-metadata-error')).not.toBeInTheDocument());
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

        expect(screen.getByText('ESTIMATED ENERGY · NON-METERED')).toBeInTheDocument();
        expect(screen.getByText('POWER-OFF NOT VERIFIED')).toBeInTheDocument();
        expect(screen.getByText('Potential Estimated Energy Avoided')).toBeInTheDocument();
        expect(screen.getAllByText('0.76 kWh').length).toBeGreaterThanOrEqual(1);
        expect(screen.getAllByText('USD 0.15').length).toBeGreaterThanOrEqual(1);
        expect(screen.getByTestId('modeled-consumption-cost')).toHaveTextContent('Unavailable');
        expect(screen.getAllByText('12.0 hrs').length).toBeGreaterThanOrEqual(1);
        expect(screen.getByText('Avoided power (ΔP)')).toBeInTheDocument();
        expect(screen.getByText('63 W')).toBeInTheDocument();
        expect(screen.getAllByText('AI/ML Lab').length).toBeGreaterThanOrEqual(1);
        expect(screen.getAllByText('PC-01').length).toBeGreaterThanOrEqual(1);
        expect(screen.getByText('Physical Meter Readings and Shutdown Verification: Unavailable')).toBeInTheDocument();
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
        expect(screen.getByText('Electricity tariff')).toBeInTheDocument();
        expect(screen.getByText('₹9.50/kWh')).toBeInTheDocument();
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
        expect(screen.getByText('ESTIMATED ENERGY · NON-METERED')).toBeInTheDocument();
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
        expect(screen.getAllByTestId('energy-chart-empty')).toHaveLength(4);
    });

    it('does not present omitted consumption aggregates as zero', async () => {
        getEnergyAnalytics.mockResolvedValue(makeEnergyResponse({
            total_energy_consumed_kwh: undefined,
            average_consumption_kwh_per_device: undefined,
        }));

        render(<EnergyAnalytics />);

        await waitFor(() => expect(screen.queryByTestId('energy-loading')).not.toBeInTheDocument());

        expect(screen.getByText('Energy Consumed')).toBeInTheDocument();
        expect(screen.getByText('Modeled Average / Workstation')).toBeInTheDocument();
        expect(screen.getAllByText('Unavailable').length).toBeGreaterThanOrEqual(2);
    });

    it('labels consumption as measured only when the API confirms meter evidence', async () => {
        getEnergyAnalytics.mockResolvedValue(makeEnergyResponse({
            is_energy_measured: true,
            total_energy_consumed_kwh: 1.25,
            average_consumption_kwh_per_device: 0.625,
        }));

        render(<EnergyAnalytics />);

        await waitFor(() => expect(screen.queryByTestId('energy-loading')).not.toBeInTheDocument());

        expect(screen.getByText('MEASURED CONSUMPTION · METER EVIDENCE')).toBeInTheDocument();
        expect(screen.getByText('Measured Energy Consumed')).toBeInTheDocument();
        expect(screen.getByText('Potential Estimated Energy Avoided')).toBeInTheDocument();
        expect(screen.getByText(/Shutdown savings remain modeled estimates/)).toBeInTheDocument();
    });

    it('shows authorization failures without substituting analytics data', async () => {
        getEnergyAnalytics.mockRejectedValueOnce(new Error('Laboratory access denied'));

        render(<EnergyAnalytics />);

        expect(await screen.findByTestId('energy-error')).toHaveTextContent('Laboratory access denied');
        expect(screen.queryByTestId('lab-breakdown-table')).not.toBeInTheDocument();
        expect(screen.queryByTestId('energy-empty')).not.toBeInTheDocument();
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
        expect(screen.getByTestId('estimation-measurement-provenance')).toHaveTextContent('ESTIMATED ENERGY · NON-METERED');

        await userEvent.selectOptions(screen.getByTestId('estimator-device-select'), 'PC-02');
        expect(screen.queryByTestId('estimator-results')).not.toBeInTheDocument();
    });

    it('labels estimator consumption as measured only when the API provides meter evidence', async () => {
        getEnergyAnalytics.mockResolvedValue(makeEnergyResponse());
        estimateEnergy.mockResolvedValueOnce({
            device_id: 'PC-01',
            consumption: {
                duration_seconds: 3600,
                power_watts: 92.5,
                energy_kwh: 0.0925,
                cost: null,
                currency: null,
                measurement_type: 'MEASURED',
                power_method: 'TRUSTED_METER',
                is_calibrated: true,
                is_energy_measured: true,
            },
            potential_savings: null,
            is_calibrated: true,
            physically_verified_power_off: false,
            verification_note: 'Physical power-off not verified',
            profile_note: 'Trusted meter reading',
            read_only: true,
        });

        render(<EnergyAnalytics />);
        await waitFor(() => expect(screen.queryByTestId('energy-loading')).not.toBeInTheDocument());
        await userEvent.click(screen.getByTestId('estimator-submit-button'));

        expect(await screen.findByTestId('estimator-results')).toBeInTheDocument();
        expect(screen.getByText('MEASURED ENERGY')).toBeInTheDocument();
        expect(screen.getByText('Measured Consumption')).toBeInTheDocument();
        expect(screen.getByText('Estimated Potential Energy Avoided')).toBeInTheDocument();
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
            device_id: 'PC-01',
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
        expect(estimateEnergy).toHaveBeenCalledWith(expect.objectContaining({
            device_id: 'PC-01',
            power_watts: 150,
        }));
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
