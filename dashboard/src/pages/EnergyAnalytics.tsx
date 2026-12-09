import React, { useState, useEffect, useCallback, useRef } from 'react';
import {
  AlertTriangle,
  Battery,
  Calculator,
  ChevronDown,
  ChevronUp,
  Clock,
  Download,
  ExternalLink,
  Gauge,
  Info,
  Leaf,
  MonitorSmartphone,
  RefreshCw,
  Server,
  ShieldCheck,
  Zap,
} from 'lucide-react';
import './EnergyAnalytics.css';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { ApiClient } from '../services/api';
import type {
  DashboardDevice,
  EnergyAnalyticsResponse,
  EnergyEstimationRequest,
  EnergyEstimationResponse,
  Lab,
} from '../types/models';

const rangeOptions = [
  { label: 'Today', value: 'today' },
  { label: 'This Week', value: 'week' },
  { label: 'This Month', value: 'month' },
  { label: 'All Time', value: 'all' },
  { label: 'Custom', value: 'custom' },
];

/**
 * Formats currency values to 2 decimal places avoiding floating-point noise.
 * Displays ₹ for INR and currency code prefix for others (e.g. USD 0.15).
 */
export function formatCurrency(amount: number | null | undefined, currency = 'INR'): string {
  if (amount == null || isNaN(amount)) return 'Unavailable';
  const rounded = Math.round(amount * 100) / 100;
  const prefix = currency === 'INR' ? '₹' : `${currency} `;
  return `${prefix}${rounded.toFixed(2)}`;
}

export default function EnergyAnalytics() {
  const [labs, setLabs] = useState<Lab[]>([]);
  const [devices, setDevices] = useState<DashboardDevice[]>([]);
  const [selectedLabId, setSelectedLabId] = useState<string>('ALL');
  const [selectedRange, setSelectedRange] = useState<string>('today');
  const [customStartDate, setCustomStartDate] = useState<string>('');
  const [customEndDate, setCustomEndDate] = useState<string>('');
  const [selectedGranularity, setSelectedGranularity] = useState<string>('daily');
  const [selectedAnalyticsDeviceId, setSelectedAnalyticsDeviceId] = useState<string>('ALL');
  const [data, setData] = useState<EnergyAnalyticsResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [metadataLoading, setMetadataLoading] = useState<boolean>(true);
  const [metadataError, setMetadataError] = useState<string | null>(null);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);

  // Accordion state for Methodology & Assumptions
  const [methodologyExpanded, setMethodologyExpanded] = useState<boolean>(true);

  // Single-Workstation / Demonstration Estimator State (Phase E2 integration)
  const [selectedDeviceId, setSelectedDeviceId] = useState<string>('');
  const [customWattage, setCustomWattage] = useState<string>('');
  const [estimationDurationHours, setEstimationDurationHours] = useState<number>(1);
  const [estimationResult, setEstimationResult] = useState<EnergyEstimationResponse | null>(null);
  const [estimationLoading, setEstimationLoading] = useState<boolean>(false);
  const [estimationError, setEstimationError] = useState<string | null>(null);
  const [isDemoCalculation, setIsDemoCalculation] = useState<boolean>(false);
  const analyticsRequestId = useRef(0);

  const loadMetadata = useCallback(async () => {
    setMetadataLoading(true);
    setMetadataError(null);
    try {
      const [labList, deviceList] = await Promise.all([
        ApiClient.getLabs(),
        ApiClient.getDevices(),
      ]);
      setLabs(labList);
      setDevices(deviceList);
      setSelectedDeviceId((current) => (
        deviceList.some((device) => device.device_id === current)
          ? current
          : deviceList[0]?.device_id ?? ''
      ));
    } catch (err) {
      setMetadataError(err instanceof Error ? err.message : 'Failed to load authorized labs and workstations.');
    } finally {
      setMetadataLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadMetadata();
  }, [loadMetadata]);

  const loadAnalytics = useCallback(async () => {
    const requestId = ++analyticsRequestId.current;
    setLoading(true);
    setError(null);
    let customEndIso: string | undefined;
    if (selectedRange === 'custom') {
      if (!customStartDate || !customEndDate) {
        setData(null);
        setError('Choose both a start date and an end date for the custom reporting period.');
        setLoading(false);
        return;
      }
      const start = new Date(`${customStartDate}T00:00:00`);
      const rawEnd = new Date(`${customEndDate}T23:59:59.999`);
      if (!Number.isFinite(start.getTime()) || !Number.isFinite(rawEnd.getTime()) || start > rawEnd) {
        setData(null);
        setError('The custom reporting period is invalid. The end date must not precede the start date.');
        setLoading(false);
        return;
      }
      if (start.getTime() > Date.now()) {
        setData(null);
        setError('The custom reporting start date cannot be in the future.');
        setLoading(false);
        return;
      }
      customEndIso = new Date(Math.min(Date.now(), rawEnd.getTime())).toISOString();
    }
    try {
      const response = await ApiClient.getEnergyAnalytics({
        time_range: selectedRange === 'custom' ? 'all' : selectedRange,
        start_time: selectedRange === 'custom'
          ? new Date(`${customStartDate}T00:00:00`).toISOString()
          : undefined,
        end_time: customEndIso,
        lab_id: selectedLabId === 'ALL' ? undefined : selectedLabId,
        device_id: selectedAnalyticsDeviceId === 'ALL' ? undefined : selectedAnalyticsDeviceId,
        granularity: selectedGranularity,
      });
      if (requestId !== analyticsRequestId.current) return;
      setData(response);
      setLastUpdated(new Date());
    } catch (err) {
      if (requestId === analyticsRequestId.current) {
        setData(null);
        setError(err instanceof Error ? err.message : 'Failed to retrieve energy analytics.');
      }
    } finally {
      if (requestId === analyticsRequestId.current) setLoading(false);
    }
  }, [
    selectedRange,
    customStartDate,
    customEndDate,
    selectedLabId,
    selectedAnalyticsDeviceId,
    selectedGranularity,
  ]);

  useEffect(() => {
    void loadAnalytics();
    return () => {
      analyticsRequestId.current += 1;
    };
  }, [loadAnalytics]);

  const exportCsv = () => {
    if (!data) return;
    const rows: Array<Array<string | number | boolean>> = [
      ['reporting_period', data.reporting_period],
      ['selected_range', selectedRange],
      ['start_time', data.start_time ?? 'Unavailable'],
      ['end_time', data.end_time ?? 'Unavailable'],
      ['selected_lab_id', selectedLabId],
      ['selected_device_id', selectedAnalyticsDeviceId],
      ['granularity', selectedGranularity],
      ['tariff_per_kwh', data.assumptions.tariff_per_kwh ?? 'Unavailable'],
      ['currency', data.assumptions.currency],
      ['energy_measured', data.is_energy_measured ?? false],
      ['physical_power_off_verified', data.physically_verified_power_off ?? false],
      [],
      ['summary_metric', 'value', 'unit'],
      [isConsumptionMeasured ? 'measured_energy_consumed' : 'modeled_energy_consumed', data.total_energy_consumed_kwh ?? 'Unavailable', 'kWh'],
      ['estimated_consumption_cost', data.estimated_cost ?? 'Unavailable', data.assumptions.currency],
      ['potential_estimated_energy_avoided', data.total_energy_saved_kwh, 'kWh'],
      ['potential_estimated_cost_avoided', data.total_cost_saved ?? 'Unavailable', data.assumptions.currency],
      [],
      ['device_id', 'lab_name', 'energy_consumed_kwh', 'active_seconds', 'idle_seconds', 'background_seconds', 'estimated_cost', 'measurement_type'],
      ...(data.devices ?? []).map((device) => [
        device.device_id,
        device.lab_name,
        device.energy_consumed_kwh,
        device.active_duration_seconds,
        device.idle_duration_seconds,
        device.background_work_duration_seconds,
        device.estimated_cost ?? '',
        device.measurement_type,
      ]),
      [],
      ['bucket_start', 'bucket_end', 'label', 'energy_consumed_kwh', 'estimated_cost', 'active_seconds', 'idle_seconds', 'background_seconds'],
      ...(data.series ?? []).map((point) => [
        point.bucket_start,
        point.bucket_end,
        point.label,
        point.energy_consumed_kwh,
        point.estimated_cost ?? '',
        point.active_duration_seconds,
        point.idle_duration_seconds,
        point.background_work_duration_seconds,
      ]),
    ];
    const csv = rows
      .map((row) => row.map((value) => {
        const cell = String(value);
        const safeCell = typeof value === 'string' && /^[\t\r ]*[=+\-@]/.test(cell) ? `'${cell}` : cell;
        return `"${safeCell.replaceAll('"', '""')}"`;
      }).join(','))
      .join('\n');
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = `energy-analytics-${selectedRange}-${selectedGranularity}.csv`;
    anchor.click();
    URL.revokeObjectURL(url);
  };

  // Handle Workstation Energy Estimation (Phase E2 Backend API)
  const handleRunEstimation = async () => {
    setEstimationLoading(true);
    setEstimationError(null);
    setEstimationResult(null);
    setIsDemoCalculation(false);
    let usedCustomWattage = false;
    try {
      const durationSeconds = estimationDurationHours * 3600;
      const targetDevice = devices.find((d) => d.device_id === selectedDeviceId);
      const isCustomWatt = customWattage.trim() !== '';

      let payload: EnergyEstimationRequest;
      if (isCustomWatt) {
        const parsedWatts = Number(customWattage);
        if (!Number.isFinite(parsedWatts) || parsedWatts < 0) {
          throw new Error('Custom power wattage must be a valid non-negative number.');
        }
        usedCustomWattage = true;
        payload = {
          device_id: selectedDeviceId || undefined,
          duration_seconds: durationSeconds,
          power_watts: parsedWatts,
          target_power_watts: 2.0, // sleep target
          tariff_per_kwh: data?.assumptions.tariff_per_kwh ?? undefined,
          currency: data?.assumptions.currency ?? 'INR',
        };
      } else {
        if (!selectedDeviceId) {
          throw new Error('Please select a registered workstation.');
        }
        const isDeviceStale = targetDevice?.telemetry?.is_stale || targetDevice?.state === 'OFFLINE';

        payload = {
          device_id: selectedDeviceId,
          duration_seconds: durationSeconds,
          use_telemetry: !isDeviceStale,
          state: isDeviceStale ? targetDevice?.state || 'IDLE' : undefined,
          target_state: 'SLEEP',
          tariff_per_kwh: data?.assumptions.tariff_per_kwh ?? undefined,
          currency: data?.assumptions.currency ?? 'INR',
        };
      }

      const res = await ApiClient.estimateEnergy(payload);
      setEstimationResult(res);
      setIsDemoCalculation(usedCustomWattage);
    } catch (err) {
      setEstimationError(err instanceof Error ? err.message : 'Energy estimation calculation failed.');
      setEstimationResult(null);
    } finally {
      setEstimationLoading(false);
    }
  };

  const selectedDevice = devices.find((d) => d.device_id === selectedDeviceId);
  const isSelectedDeviceStale = selectedDevice?.telemetry?.is_stale || selectedDevice?.state === 'OFFLINE';
  const isConsumptionMeasured = data?.is_energy_measured === true;
  const consumptionProvenanceLabel = isConsumptionMeasured ? 'Measured consumption' : 'Modeled consumption';

  return (
    <div className="energy-dashboard">
      {/* 1. Page Header */}
      <header className="energy-dashboard__header">
        <div className="energy-dashboard__intro">
          <div className="energy-dashboard__badges">
            <span className="energy-dashboard__badge energy-dashboard__badge--estimate">
              {isConsumptionMeasured ? 'MEASURED CONSUMPTION · METER EVIDENCE' : 'ESTIMATED ENERGY · NON-METERED'}
            </span>
            <span className="energy-dashboard__badge energy-dashboard__badge--verification">
              {data?.physically_verified_power_off ? 'POWER-OFF VERIFIED' : 'POWER-OFF NOT VERIFIED'}
            </span>
            {data && data.simulated_events_count > 0 && (
              <span className="energy-dashboard__badge energy-dashboard__badge--warning">
                {data.simulated_events_count} Simulated Events Excluded
              </span>
            )}
          </div>
          <h1 className="energy-dashboard__title">
            <Zap aria-hidden="true" size={26} />
            Energy Analytics
          </h1>
          <p className="energy-dashboard__subtitle">
            {isConsumptionMeasured
              ? 'Meter-backed consumption and modeled potential shutdown savings. Physical shutdown is not implied.'
              : 'Modeled workstation consumption and potential shutdown savings. No physical meter readings are available.'}
          </p>
        </div>

        <div className="energy-dashboard__header-actions">
          <div className={`energy-dashboard__sync ${loading ? 'energy-dashboard__sync--loading' : ''}`} role="status" aria-live="polite">
            <span aria-hidden="true" />
            <span>
              {loading ? 'Syncing data' : lastUpdated ? `Synced ${lastUpdated.toLocaleTimeString()}` : 'Not synchronized'}
            </span>
          </div>
          <button
            type="button"
            onClick={() => void loadAnalytics()}
            disabled={loading}
            aria-label="Refresh energy analytics"
            className="energy-dashboard__button energy-dashboard__button--secondary"
            title="Refresh analytics data"
          >
            <RefreshCw className={loading ? 'energy-dashboard__spin' : ''} size={16} />
            Refresh
          </button>
          {data && (
            <button
              type="button"
              onClick={exportCsv}
              disabled={loading}
              aria-label="Export energy analytics CSV"
              className="energy-dashboard__button energy-dashboard__button--primary"
            >
              <Download size={16} />
              Export CSV
            </button>
          )}
        </div>
      </header>

      {/* 2. Filters & Reporting Period Toolbar */}
      <section className="energy-dashboard__filters" aria-label="Energy analytics filters">
        <div className="energy-dashboard__filters-heading">
          <div>
            <h2>Reporting filters</h2>
            <p>Choose the authorized lab, workstation and reporting window.</p>
          </div>
          {data && (
            <div className="energy-dashboard__scope">
              <MonitorSmartphone size={16} aria-hidden="true" />
              <span><strong>{data.total_workstations}</strong> workstations</span>
              <span className="energy-dashboard__scope-divider" />
              <span><strong>{data.total_labs}</strong> {data.total_labs === 1 ? 'lab' : 'labs'}</span>
            </div>
          )}
        </div>

        <div className="energy-dashboard__filter-controls">
          {/* Lab Filter */}
          <label className="energy-dashboard__filter-field">
            <span>Laboratory</span>
            <div className="energy-dashboard__select-wrap">
              <select
                value={selectedLabId}
                onChange={(e) => {
                  const nextLabId = e.target.value;
                  setSelectedLabId(nextLabId);
                  setSelectedAnalyticsDeviceId('ALL');
                  const labDevices = devices.filter(
                    (device) => nextLabId === 'ALL' || device.lab_id === nextLabId,
                  );
                  const nextSelectedDeviceId = (
                    labDevices.some((device) => device.device_id === selectedDeviceId)
                      ? selectedDeviceId
                      : labDevices[0]?.device_id ?? ''
                  );
                  setSelectedDeviceId(nextSelectedDeviceId);
                  if (nextSelectedDeviceId !== selectedDeviceId) {
                    setEstimationResult(null);
                    setEstimationError(null);
                    setIsDemoCalculation(false);
                  }
                }}
                className="energy-dashboard__select"
                aria-label="Filter by Laboratory"
              >
                <option value="ALL">All Authorized Labs</option>
                {labs.map((l) => (
                  <option key={l.lab_id} value={l.lab_id}>
                    {l.name}
                  </option>
                ))}
              </select>
              <ChevronDown size={15} aria-hidden="true" />
            </div>
          </label>

          <label className="energy-dashboard__filter-field">
            <span>Workstation</span>
            <div className="energy-dashboard__select-wrap">
              <select
                value={selectedAnalyticsDeviceId}
                onChange={(e) => setSelectedAnalyticsDeviceId(e.target.value)}
                className="energy-dashboard__select"
                aria-label="Filter by Workstation"
              >
                <option value="ALL">All Workstations</option>
                {devices
                  .filter((device) => selectedLabId === 'ALL' || device.lab_id === selectedLabId)
                  .map((device) => (
                    <option key={device.device_id} value={device.device_id}>
                      {device.device_id}
                    </option>
                  ))}
              </select>
              <ChevronDown size={15} aria-hidden="true" />
            </div>
          </label>

          <label className="energy-dashboard__filter-field">
            <span>Granularity</span>
            <div className="energy-dashboard__select-wrap">
              <select
                value={selectedGranularity}
                onChange={(e) => setSelectedGranularity(e.target.value)}
                className="energy-dashboard__select"
                aria-label="Consumption granularity"
              >
                <option value="daily">Daily</option>
                <option value="weekly">Weekly</option>
                <option value="monthly">Monthly</option>
              </select>
              <ChevronDown size={15} aria-hidden="true" />
            </div>
          </label>

          {/* Time Range Filter Buttons */}
          <div className="energy-dashboard__period-field">
            <span>Period</span>
            <div className="energy-dashboard__period-options">
              {rangeOptions.map((opt) => (
                <button
                  key={opt.value}
                  type="button"
                  onClick={() => setSelectedRange(opt.value)}
                  className={`energy-dashboard__period-option ${selectedRange === opt.value ? 'is-selected' : ''}`}
                  aria-pressed={selectedRange === opt.value}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>
        </div>

        {selectedRange === 'custom' && (
          <div className="energy-dashboard__custom-dates" data-testid="custom-reporting-period">
            <label>
              Start date
              <input
                type="date"
                aria-label="Custom start date"
                value={customStartDate}
                onChange={(event) => setCustomStartDate(event.target.value)}
                className="energy-dashboard__date-input"
              />
            </label>
            <label>
              End date
              <input
                type="date"
                aria-label="Custom end date"
                value={customEndDate}
                onChange={(event) => setCustomEndDate(event.target.value)}
                className="energy-dashboard__date-input"
              />
            </label>
          </div>
        )}
      </section>

      {metadataError && (
        <div
          className="energy-dashboard__notice energy-dashboard__notice--error"
          data-testid="energy-metadata-error"
        >
          <span>
            Unable to load authorized lab and workstation filters: {metadataError}
          </span>
          <button
            type="button"
            onClick={() => void loadMetadata()}
            disabled={metadataLoading}
            className="energy-dashboard__button energy-dashboard__button--secondary"
          >
            Retry
          </button>
        </div>
      )}

      {/* 3. Loading State */}
      {loading && (
        <div className="energy-dashboard__state-card" data-testid="energy-loading">
          <div className="energy-dashboard__state-icon energy-dashboard__state-icon--loading">
            <RefreshCw size={32} />
          </div>
          <h3>Loading energy analytics</h3>
          <p>
            Processing reporting-period activity and modeled power assumptions. Physical consumption is not metered.
          </p>
        </div>
      )}

      {/* 4. Error State */}
      {!loading && error && (
        <div className="energy-dashboard__state-card energy-dashboard__state-card--error" data-testid="energy-error">
          <AlertTriangle className="text-[#DC2626] mb-2.5" size={32} />
          <h3>Unable to load energy analytics</h3>
          <p>{error}</p>
          <button
            type="button"
            onClick={() => void loadAnalytics()}
            className="energy-dashboard__button energy-dashboard__button--primary"
            data-testid="energy-retry"
          >
            Retry Connection
          </button>
        </div>
      )}

      {/* 5. Success State */}
      {!loading && !error && data && (
        <div className="energy-dashboard__content">
          <section className="energy-dashboard__kpis" aria-label="Key energy metrics">
            <KPICard
              title={isConsumptionMeasured ? 'Measured Energy Consumed' : 'Energy Consumed'}
              value={data.total_energy_consumed_kwh == null ? 'Unavailable' : `${data.total_energy_consumed_kwh.toFixed(3)} kWh`}
              subtitle={isConsumptionMeasured ? 'Supported by trusted meter evidence' : 'Modeled from active, idle and background use'}
              icon={<Gauge size={20} />}
              badge={isConsumptionMeasured ? 'Measured' : 'Estimated'}
              tone="blue"
            />
            <KPICard
              title="Estimated Cost"
              value={formatCurrency(data.estimated_cost, data.assumptions.currency)}
              subtitle={data.estimated_cost == null ? 'Unavailable — no configured tariff' : 'Modeled using configured tariff'}
              testId="modeled-consumption-cost"
              icon={<Battery size={20} />}
              badge="Tariff"
              tone="cyan"
            />
            <KPICard
              title="Potential Estimated Energy Avoided"
              value={`${(data.total_energy_saved_kwh ?? 0).toFixed(2)} kWh`}
              subtitle={(data.total_energy_saved_kwh ?? 0) > 0 ? 'Model estimate from OS-accepted shutdown commands; power-off is unverified' : '0.00 kWh (No eligible shutdown intervals)'}
              icon={<Zap size={20} />}
              badge="Estimated"
              tone="green"
            />
            <KPICard
              title="Workstations Monitored"
              value={`${data.total_workstations}`}
              subtitle={data.active_devices == null ? 'In the selected authorized scope' : `${data.active_devices} with activity evidence in this period`}
              icon={<MonitorSmartphone size={20} />}
              badge="Scope"
              tone="violet"
            />
          </section>

          <section className="energy-dashboard__kpis energy-dashboard__kpis--secondary" aria-label="Additional energy metrics">
            <KPICard
              title="Potential Estimated Cost Avoided"
              value={formatCurrency(data.total_cost_saved, data.assumptions.currency)}
              subtitle={data.total_cost_saved != null ? 'Modeled amount; not realized financial savings' : 'Unavailable — no configured tariff'}
              icon={<Battery size={19} />}
              badge="Estimated"
              tone="cyan"
            />
            <KPICard
              title="Estimated CO₂ Avoided"
              value={data.co2_avoided_kg != null ? `${data.co2_avoided_kg.toFixed(2)} kg` : 'Unavailable'}
              subtitle={data.assumptions.co2_includes_renewables === false ? `${data.assumptions.co2_database_version || 'CEA Baseline'} (excl. RES)` : 'CEA grid baseline'}
              icon={<Leaf size={19} />}
              badge="Estimate"
              tone="green"
            />
            <KPICard
              title="Estimated Off-Hours"
              value={`${data.total_saved_hours.toFixed(1)} hrs`}
              subtitle={`${data.total_shutdown_commands_dispatched ?? data.total_shutdown_events} OS-accepted shutdown commands`}
              icon={<Clock size={19} />}
              badge="Estimate"
              tone="violet"
            />
            <KPICard
              title={`${isConsumptionMeasured ? 'Measured' : 'Modeled'} Average / Workstation`}
              value={data.average_consumption_kwh_per_device == null ? 'Unavailable' : `${data.average_consumption_kwh_per_device.toFixed(3)} kWh`}
              subtitle="Average across the authorized reporting scope"
              icon={<Server size={19} />}
              badge={isConsumptionMeasured ? 'Measured' : 'Estimated'}
              tone="amber"
            />
          </section>

          <div className="energy-dashboard__chart-grid">
            <section className="energy-dashboard__panel energy-dashboard__chart-card">
              <h2 className="energy-dashboard__panel-title">
                {(data.granularity ?? 'daily').toString()[0].toUpperCase()}
                {(data.granularity ?? 'daily').toString().slice(1)} Consumption Trend
              </h2>
              <div className="energy-dashboard__chart">
                {data.series?.length ? (
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={data.series}>
                      <CartesianGrid stroke="#E2E8F0" strokeDasharray="4 4" />
                      <XAxis dataKey="label" stroke="#64748B" tick={{ fontSize: 11 }} />
                      <YAxis stroke="#64748B" tick={{ fontSize: 11 }} />
                      <Tooltip
                        contentStyle={{ background: '#FFFFFF', border: '1px solid #E2E8F0', borderRadius: 12, color: '#172033' }}
                        formatter={(value) => [`${Number(value).toFixed(3)} kWh`, consumptionProvenanceLabel]}
                      />
                      <Line type="monotone" dataKey="energy_consumed_kwh" stroke="#0D9488" strokeWidth={2} dot={false} />
                    </LineChart>
                  </ResponsiveContainer>
                ) : (
                  <ChartEmptyState message="No consumption trend data was returned for this reporting period." />
                )}
              </div>
            </section>

            <section className="energy-dashboard__panel energy-dashboard__chart-card">
              <h2 className="energy-dashboard__panel-title">Estimated Energy Avoided by Laboratory</h2>
              <div className="energy-dashboard__chart">
                {data.labs.length ? (
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={data.labs}>
                      <CartesianGrid stroke="#E2E8F0" strokeDasharray="4 4" />
                      <XAxis dataKey="lab_name" stroke="#64748B" tick={{ fontSize: 11 }} />
                      <YAxis stroke="#64748B" tick={{ fontSize: 11 }} />
                      <Tooltip
                        contentStyle={{ background: '#FFFFFF', border: '1px solid #E2E8F0', borderRadius: 12, color: '#172033' }}
                        formatter={(value) => [`${Number(value).toFixed(3)} kWh`, 'Estimated energy avoided']}
                      />
                      <Bar dataKey="energy_saved_kwh" fill="#16A34A" radius={[6, 6, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                ) : (
                  <ChartEmptyState message="No laboratory shutdown-savings data was returned for this period." />
                )}
              </div>
            </section>
          </div>

          <div className="energy-dashboard__chart-grid">
            <section className="energy-dashboard__panel energy-dashboard__chart-card">
              <h2 className="energy-dashboard__panel-title">Workstation Consumption</h2>
              <div className="energy-dashboard__chart">
                {data.devices?.length ? (
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={data.devices}>
                      <CartesianGrid stroke="#E2E8F0" strokeDasharray="4 4" />
                      <XAxis dataKey="device_id" stroke="#64748B" tick={{ fontSize: 11 }} />
                      <YAxis stroke="#64748B" tick={{ fontSize: 11 }} />
                      <Tooltip
                        contentStyle={{ background: '#FFFFFF', border: '1px solid #E2E8F0', borderRadius: 12, color: '#172033' }}
                        formatter={(value) => [`${Number(value).toFixed(3)} kWh`, consumptionProvenanceLabel]}
                      />
                      <Bar dataKey="energy_consumed_kwh" fill="#4338E8" radius={[5, 5, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                ) : (
                  <ChartEmptyState message="No workstation consumption data was returned for this reporting period." />
                )}
              </div>
            </section>

            <section className="energy-dashboard__panel energy-dashboard__chart-card">
              <h2 className="energy-dashboard__panel-title">Laboratory Consumption</h2>
              <div className="energy-dashboard__chart">
                {data.labs.length ? (
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={data.labs}>
                      <CartesianGrid stroke="#E2E8F0" strokeDasharray="4 4" />
                      <XAxis dataKey="lab_name" stroke="#64748B" tick={{ fontSize: 11 }} />
                      <YAxis stroke="#64748B" tick={{ fontSize: 11 }} />
                      <Tooltip
                        contentStyle={{ background: '#FFFFFF', border: '1px solid #E2E8F0', borderRadius: 12, color: '#172033' }}
                        formatter={(value) => [`${Number(value).toFixed(3)} kWh`, consumptionProvenanceLabel]}
                      />
                      <Bar dataKey="energy_consumed_kwh" fill="#2563EB" radius={[5, 5, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                ) : (
                  <ChartEmptyState message="No laboratory consumption data was returned for this reporting period." />
                )}
              </div>
            </section>
          </div>

          <section className="energy-dashboard__panel energy-dashboard__duration-panel">
            <h2 className="energy-dashboard__panel-title">Usage Duration Breakdown</h2>
            <div className="energy-dashboard__duration-grid">
              {[
                ['Active', data.active_duration_seconds ?? 0, 'active'],
                ['Idle', data.idle_duration_seconds ?? 0, 'idle'],
                ['Background', data.background_work_duration_seconds ?? 0, 'background'],
              ].map(([label, seconds, tone]) => (
                <div key={String(label)} className="energy-dashboard__duration-item">
                  <div className="energy-dashboard__duration-label">{label}</div>
                  <div className={`energy-dashboard__duration-value energy-dashboard__duration-value--${tone}`}>
                    {((Number(seconds) / 3600)).toFixed(1)} hrs
                  </div>
                </div>
              ))}
            </div>
            <p className="energy-dashboard__helper-text">
              Active, background, and idle intervals are clipped to this reporting period and reconciled as disjoint
              sets. Active takes precedence, then background work; only remaining evidenced time is modeled as idle.
            </p>
          </section>

          {/* Baseline Consumption Availability Disclosure Notice */}
          <div className="energy-dashboard__notice energy-dashboard__notice--caution">
            <Gauge size={19} aria-hidden="true" />
            <div>
              <span className="font-bold text-[#B45309]">
                {isConsumptionMeasured ? 'Shutdown Verification: Unavailable' : 'Physical Meter Readings and Shutdown Verification: Unavailable'}
              </span>
              <p className="mt-0.5 text-[#92400E] leading-relaxed">
                {isConsumptionMeasured
                  ? 'Consumption is supported by trusted meter evidence. Shutdown savings remain modeled estimates, not realized financial savings. OS-accepted shutdown commands do not independently confirm physical power-off.'
                  : 'Workstations in SmartLab Guardian do not have independent hardware power meters, smart PDUs, or current sensors installed. Consumption and savings are model estimates, not measured energy or realized financial savings. OS-accepted shutdown commands do not independently confirm physical power-off.'}
              </p>
            </div>
          </div>

          {/* 6. Shutdown Activity Summary */}
          <section className="energy-dashboard__panel energy-dashboard__shutdown">
            <div className="energy-dashboard__panel-heading">
              <div>
                <h2 className="energy-dashboard__panel-title">
                  <ShieldCheck size={18} aria-hidden="true" />
                  Shutdown Command Activity (Physical State Unverified)
                </h2>
                <p className="energy-dashboard__panel-description">
                  OS-accepted commands may contribute to estimated savings; they do not prove physical power-off.
                </p>
              </div>
              <span className="energy-dashboard__period-chip">
                Reporting period <strong>{selectedRange}</strong>
              </span>
            </div>

            <div className="energy-dashboard__stat-grid">
              <div className="energy-dashboard__stat">
                <div className="energy-dashboard__stat-label">OS-accepted commands</div>
                <div className="energy-dashboard__stat-value">
                  {data.total_shutdown_commands_dispatched ?? data.total_shutdown_events}
                </div>
                <div className="energy-dashboard__stat-note">Eligible for modeled savings only</div>
              </div>

              <div className="energy-dashboard__stat">
                <div className="energy-dashboard__stat-label">Simulated / mock</div>
                <div className="energy-dashboard__stat-value energy-dashboard__stat-value--warning">
                  {data.simulated_events_count}
                </div>
                <div className="energy-dashboard__stat-note">Strictly excluded from savings</div>
              </div>

              <div className="energy-dashboard__stat">
                <div className="energy-dashboard__stat-label">Failed / incomplete</div>
                <div className="energy-dashboard__stat-value">
                  {data.incomplete_or_failed_events_count ?? 0}
                </div>
                <div className="energy-dashboard__stat-note">Excluded from calculations</div>
              </div>

              <div className="energy-dashboard__stat">
                <div className="energy-dashboard__stat-label">Physical power-off</div>
                <div className="energy-dashboard__verification">
                  <span />
                  <span>{data.physically_verified_power_off ? 'Independently verified' : 'Not independently verified'}</span>
                </div>
                <div className="energy-dashboard__stat-note">Meter or independent confirmation required</div>
              </div>
            </div>

            {/* Zero Events Clean Empty State */}
            {data.total_shutdown_events === 0 && (
              <div className="energy-dashboard__empty" data-testid="energy-empty">
                <Zap size={28} aria-hidden="true" />
                <h3>
                  No eligible shutdown events in this reporting period.
                </h3>
                <div className="energy-dashboard__empty-value">
                  Estimated potential energy avoided: 0.00 kWh.
                </div>
                <p>
                  This estimate remains zero because no eligible event was recorded. It is not a measurement of electricity consumption or proof of physical power-off.
                </p>
                <div className="energy-dashboard__empty-caption">
                  No Automated Shutdowns in Period
                </div>
              </div>
            )}
          </section>

          {/* 7. Calculation Methodology & Assumptions Expandable Panel */}
          <section className="energy-dashboard__panel energy-dashboard__methodology">
            <button
              type="button"
              onClick={() => setMethodologyExpanded(!methodologyExpanded)}
              aria-expanded={methodologyExpanded}
              className="energy-dashboard__accordion-trigger"
            >
              <div className="energy-dashboard__accordion-title">
                <Info size={19} aria-hidden="true" />
                <div>
                  <h3>
                    Calculation Methodology & Assumptions
                  </h3>
                  <p>
                    Defensible mathematical modeling, baseline emissions factors, and physical metering limitations.
                  </p>
                </div>
              </div>
              <div className="energy-dashboard__accordion-action">
                <span>{methodologyExpanded ? 'Hide Details' : 'View Details'}</span>
                {methodologyExpanded ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
              </div>
            </button>

            {methodologyExpanded && (
              <div className="energy-dashboard__methodology-content">
                <p>
                  <strong>Verification Status:</strong> Energy avoidance figures are mathematical model estimates based on operating system shutdown commands accepted by the OS.
                  <strong> Physical power-off and actual electricity consumption are NOT measured</strong> because workstations lack independent hardware meters, current sensors, or smart PDUs.
                  Simulated demonstration events, incomplete attempts, failed dispatches, cancelled countdowns, and telemetry silence are strictly excluded from energy avoidance figures.
                </p>

                {/* Parameters Bar */}
                <div className="energy-dashboard__assumptions-grid">
                  <div>
                    <span>Active / background draw</span>
                    <strong>{data.assumptions.active_wattage ?? '—'} W</strong>
                  </div>
                  <div>
                    <span>Idle draw</span>
                    <strong>{data.assumptions.idle_wattage} W</strong>
                  </div>
                  <div>
                    <span>Standby draw</span>
                    <strong>{data.assumptions.standby_wattage} W</strong>
                  </div>
                  <div>
                    <span>Avoided power (ΔP)</span>
                    <strong>{data.assumptions.delta_wattage} W</strong>
                  </div>
                  <div>
                    <span>Electricity tariff</span>
                    <strong className={data.assumptions.tariff_per_kwh == null ? 'is-unavailable' : ''}>
                      {data.assumptions.tariff_per_kwh != null ? `${formatCurrency(data.assumptions.tariff_per_kwh, data.assumptions.currency)}/kWh` : 'Unavailable — not configured'}
                    </strong>
                  </div>
                  <div>
                    <span>CO₂ factor</span>
                    <strong>
                      {data.assumptions.co2_factor_kg_per_kwh != null ? `${data.assumptions.co2_factor_kg_per_kwh} kg/kWh` : 'Not configured'}
                    </strong>
                  </div>
                </div>

                {/* Formula and Limitations */}
                <div className="energy-dashboard__methodology-grid">
                  <div className="energy-dashboard__methodology-card">
                    <div className="energy-dashboard__methodology-card-title">Formulas & Computation</div>
                    <ul>
                      <li><strong className="text-[#172033]">Estimated Energy Avoided:</strong> <code>ΔE (kWh) = (Idle W - Standby W) × Eligible Seconds / 3,600,000</code></li>
                      <li><strong className="text-[#172033]">Potential Cost Avoided:</strong> <code>Estimate = ΔE (kWh) × Tariff per kWh</code></li>
                      <li><strong className="text-[#172033]">Interval Merging:</strong> Non-overlapping intervals merged to prevent double-counting.</li>
                    </ul>
                  </div>

                  <div className="energy-dashboard__methodology-card">
                    <div className="energy-dashboard__methodology-card-title">CO₂ Baseline Reference</div>
                    <p>
                      Calculated using Central Electricity Authority (CEA) CO₂ Baseline Database Version 19.0 (FY 2022-23, User Guide Table 1). The 0.82 kg CO₂/kWh factor represents the national weighted-average grid generation excluding renewable sources (0.823 tCO₂/MWh ≈ 0.82 kg CO₂/kWh).
                    </p>
                    {data.assumptions.co2_official_url && (
                      <a
                        href={data.assumptions.co2_official_url}
                        target="_blank"
                        rel="noreferrer"
                        className="energy-dashboard__external-link"
                      >
                        <span>[CEA Guide v19.0 Documentation]</span>
                        <ExternalLink size={11} />
                      </a>
                    )}
                  </div>
                </div>
              </div>
            )}
          </section>

          {/* 8. Laboratory Savings Breakdown Table */}
          {data.labs.length > 0 && (
            <section className="energy-dashboard__panel energy-dashboard__table-panel" data-testid="lab-breakdown-table">
              <div className="energy-dashboard__panel-heading">
                <div>
                  <h2 className="energy-dashboard__panel-title">Potential Energy Avoidance by Laboratory</h2>
                  <p className="energy-dashboard__panel-description">Estimated values for authorized laboratories; not meter readings</p>
                </div>
                <span className="energy-dashboard__count-chip">
                  {data.labs.length} {data.labs.length === 1 ? 'Laboratory' : 'Laboratories'}
                </span>
              </div>

              <div className="energy-dashboard__table-scroll">
                <table className="energy-dashboard__table">
                  <thead>
                    <tr>
                      <th className="px-5 py-3">Laboratory</th>
                      <th className="px-5 py-3">Total PCs</th>
                      <th className="px-5 py-3">Dispatched Commands</th>
                      <th className="px-5 py-3">Saved Hours</th>
                      <th className="px-5 py-3">Est. Energy Saved</th>
                      <th className="px-5 py-3">Potential Est. Cost Avoided</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.labs.map((lab) => (
                      <tr key={lab.lab_id}>
                        <td>
                          <Server size={15} aria-hidden="true" />
                          <span>{lab.lab_name}</span>
                        </td>
                        <td>{lab.total_devices}</td>
                        <td>{lab.shutdown_events_count}</td>
                        <td>{lab.saved_hours.toFixed(1)} hrs</td>
                        <td className="energy-dashboard__positive">
                          {lab.energy_saved_kwh.toFixed(2)} kWh
                        </td>
                        <td>
                          {formatCurrency(lab.cost_saved, data.assumptions.currency)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          {/* 9. Workstation Details Table */}
          {data.labs.some((l) => l.workstations.length > 0) && (
            <section className="energy-dashboard__panel energy-dashboard__table-panel" data-testid="workstation-breakdown-table">
              <div className="energy-dashboard__panel-heading">
                <div>
                  <h2 className="energy-dashboard__panel-title">Workstation Details</h2>
                  <p className="energy-dashboard__panel-description">Per-device modeled avoidance; physical power-off is unverified</p>
                </div>
              </div>

              <div className="energy-dashboard__table-scroll energy-dashboard__table-scroll--bounded">
                <table className="energy-dashboard__table">
                  <thead>
                    <tr>
                      <th className="px-5 py-3">Workstation</th>
                      <th className="px-5 py-3">Laboratory</th>
                      <th className="px-5 py-3">Shutdowns</th>
                      <th className="px-5 py-3">Saved Hours</th>
                      <th className="px-5 py-3">Est. Energy Saved</th>
                      <th className="px-5 py-3">Potential Est. Cost Avoided</th>
                      <th className="px-5 py-3">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.labs.flatMap((l) => l.workstations).map((ws) => (
                      <tr key={ws.device_id}>
                        <td>{ws.pc_number}</td>
                        <td>{ws.lab_name}</td>
                        <td>{ws.shutdown_events_count}</td>
                        <td>{ws.saved_hours.toFixed(1)} hrs</td>
                        <td className="energy-dashboard__positive">{ws.energy_saved_kwh.toFixed(2)} kWh</td>
                        <td>{formatCurrency(ws.cost_saved, data.assumptions.currency)}</td>
                        <td>
                          <span className="energy-dashboard__status-chip">
                            {ws.measurement_type}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          {/* 10. Workstation Energy Estimator (Phase E2 API Integration) */}
          <section className="energy-dashboard__panel energy-dashboard__estimator" data-testid="workstation-estimator-panel">
            <div className="energy-dashboard__panel-heading">
              <div>
                <div className="energy-dashboard__estimator-heading">
                  <Calculator size={19} aria-hidden="true" />
                  <h2 className="energy-dashboard__panel-title">
                    Workstation Energy Estimator
                  </h2>
                </div>
                <p className="energy-dashboard__panel-description">
                  Admin-authorized estimates use the reporting API (<code>/api/v1/analytics/energy/admin-estimate</code>). These estimates do not dispatch shutdown commands.
                </p>
              </div>
              <span className="energy-dashboard__badge energy-dashboard__badge--estimate">
                Read-only model
              </span>
            </div>

            <div className="energy-dashboard__estimator-controls">
              {/* Workstation Selection */}
              <div>
                <label className="energy-dashboard__estimator-label">
                  Select Workstation
                </label>
                <select
                  value={selectedDeviceId}
                  onChange={(e) => {
                    setSelectedDeviceId(e.target.value);
                    setCustomWattage('');
                    setEstimationResult(null);
                    setEstimationError(null);
                    setIsDemoCalculation(false);
                  }}
                  className="energy-dashboard__form-control"
                  data-testid="estimator-device-select"
                >
                  <option value="">-- Choose Workstation --</option>
                  {devices
                    .filter((device) => selectedLabId === 'ALL' || device.lab_id === selectedLabId)
                    .map((d) => (
                      <option key={d.device_id} value={d.device_id}>
                        {d.pc_number} ({d.lab_name || d.device_name}) [{d.state}]
                      </option>
                    ))}
                </select>
                {selectedDevice && (
                  <div className={`energy-dashboard__telemetry ${isSelectedDeviceStale ? 'is-stale' : 'is-fresh'}`}>
                    <span />
                    <span>
                      State: <strong className="text-[#172033]">{selectedDevice.state}</strong> | Telemetry:{' '}
                      {isSelectedDeviceStale ? (
                        <span className="text-[#D97706] font-semibold">Stale/Offline</span>
                      ) : (
                        <span className="text-[#16A34A] font-semibold">Fresh (Load Model)</span>
                      )}
                    </span>
                  </div>
                )}
              </div>

              {/* Observation Interval */}
              <div>
                <label className="energy-dashboard__estimator-label">
                  Observation Interval
                </label>
                <select
                  value={estimationDurationHours}
                  onChange={(e) => {
                    setEstimationDurationHours(Number(e.target.value));
                    setEstimationResult(null);
                    setEstimationError(null);
                    setIsDemoCalculation(false);
                  }}
                  className="energy-dashboard__form-control"
                  data-testid="estimator-duration-select"
                >
                  <option value={1}>1 Hour (3,600 s)</option>
                  <option value={4}>4 Hours (14,400 s)</option>
                  <option value={8}>8 Hours (28,800 s)</option>
                  <option value={24}>24 Hours (86,400 s)</option>
                </select>
                <span className="energy-dashboard__field-help">
                  Eligible operational interval for energy calculation
                </span>
              </div>

              {/* Custom Wattage (Optional Demo) */}
              <div>
                <label className="energy-dashboard__estimator-label">
                  Custom Wattage (Demo / Simulation)
                </label>
                <input
                  type="number"
                  placeholder="e.g. 120 (leave blank for device telemetry)"
                  value={customWattage}
                  onChange={(e) => {
                    setCustomWattage(e.target.value);
                    setEstimationResult(null);
                    setEstimationError(null);
                    setIsDemoCalculation(false);
                  }}
                  min="0"
                  step="1"
                  className="energy-dashboard__form-control"
                  data-testid="estimator-custom-watts-input"
                />
                <span className="energy-dashboard__field-help">
                  Optional: Use an unverified modeled power value
                </span>
              </div>
            </div>

            <div className="energy-dashboard__estimator-actions">
              <button
                type="button"
                onClick={() => void handleRunEstimation()}
                disabled={estimationLoading || (!selectedDeviceId && customWattage.trim() === '')}
                className="energy-dashboard__button energy-dashboard__button--primary"
                data-testid="estimator-submit-button"
              >
                {estimationLoading ? <RefreshCw className="energy-dashboard__spin" size={16} /> : <Zap size={16} />}
                Calculate estimate
              </button>

              {isDemoCalculation && (
                <span className="energy-dashboard__badge energy-dashboard__badge--warning">
                  DEMONSTRATION CALCULATION - UNCALIBRATED ASSUMPTION
                </span>
              )}
            </div>

            {/* Error Notification */}
            {estimationError && (
              <div className="energy-dashboard__notice energy-dashboard__notice--error" data-testid="estimator-error">
                <strong>Calculation Error:</strong> {estimationError}
              </div>
            )}

            {/* Estimation Calculation Results */}
            {estimationResult && (
              <div className="energy-dashboard__estimator-results" data-testid="estimator-results">
                <div className="energy-dashboard__panel-heading">
                  <div className="energy-dashboard__estimator-result-title">
                    <span>
                      Estimation Results for {selectedDevice?.pc_number || 'Custom Demonstration Input'}
                    </span>
                    <span
                      data-testid="estimation-measurement-provenance"
                      className={`energy-dashboard__badge ${estimationResult.consumption.is_energy_measured
                        ? 'bg-[#DCFCE7] text-[#16A34A] border border-[#16A34A]/30'
                        : 'bg-[#E8EAFE] text-[#3730A3] border border-[#4338E8]/25'
                        }`}
                    >
                      {estimationResult.consumption.is_energy_measured
                        ? 'MEASURED ENERGY'
                        : 'ESTIMATED ENERGY · NON-METERED'}
                    </span>
                  </div>
                  <span className="energy-dashboard__method">
                    Method: {estimationResult.consumption.power_method}
                  </span>
                </div>

                <div className="energy-dashboard__estimator-metrics">
                  <div className="energy-dashboard__estimator-metric">
                    <div className="energy-dashboard__estimator-metric-label">
                      {estimationResult.consumption.is_energy_measured ? 'Measured Consumption' : 'Estimated Consumption'}
                    </div>
                    <div className="energy-dashboard__estimator-metric-value">
                      {estimationResult.consumption.energy_kwh.toFixed(4)} kWh
                    </div>
                    <div className="energy-dashboard__estimator-metric-note">
                      Power: {estimationResult.consumption.power_watts.toFixed(1)} W
                    </div>
                  </div>

                  <div className="energy-dashboard__estimator-metric">
                    <div className="energy-dashboard__estimator-metric-label">Estimated Cost</div>
                    <div className="energy-dashboard__estimator-metric-value energy-dashboard__estimator-metric-value--cyan">
                      {formatCurrency(estimationResult.consumption.cost, estimationResult.consumption.currency || data?.assumptions.currency || 'INR')}
                    </div>
                    <div className="energy-dashboard__estimator-metric-note">
                      {estimationResult.consumption.cost == null ? 'Unavailable — no valid tariff configured' : 'Modeled using configured tariff'}
                    </div>
                  </div>

                  <div className="energy-dashboard__estimator-metric">
                    <div className="energy-dashboard__estimator-metric-label">Estimated Potential Energy Avoided</div>
                    <div className="energy-dashboard__estimator-metric-value energy-dashboard__estimator-metric-value--green">
                      {estimationResult.potential_savings ? `${estimationResult.potential_savings.potential_savings_kwh.toFixed(4)} kWh` : 'N/A'}
                    </div>
                    <div className="energy-dashboard__estimator-metric-note">
                      Avoidable: {estimationResult.potential_savings ? `${estimationResult.potential_savings.delta_power_watts.toFixed(1)} W` : '0 W'}
                    </div>
                  </div>

                  <div className="energy-dashboard__estimator-metric">
                    <div className="energy-dashboard__estimator-metric-label">Potential Cost Avoided (Estimate)</div>
                    <div className="energy-dashboard__estimator-metric-value energy-dashboard__estimator-metric-value--green">
                      {estimationResult.potential_savings
                        ? formatCurrency(estimationResult.potential_savings.potential_cost_savings, estimationResult.potential_savings.currency || data?.assumptions.currency || 'INR')
                        : 'N/A'}
                    </div>
                    <div className="energy-dashboard__estimator-metric-note">Not realized financial savings</div>
                  </div>
                </div>

                <div className="energy-dashboard__provenance">
                  <strong>Provenance & Transparency:</strong>{' '}
                  {estimationResult.profile_note} Physical power-off is not independently verified.
                  {estimationResult.consumption.is_calibrated && ' The power profile is configured as calibrated; this remains an estimate, not a meter reading.'}
                </div>
              </div>
            )}
          </section>
        </div>
      )}
    </div>
  );
}

function KPICard({
  title,
  value,
  subtitle,
  icon,
  badge,
  tone,
  testId,
}: {
  title: string;
  value: string;
  subtitle: string;
  icon: React.ReactNode;
  badge?: string;
  tone: 'blue' | 'cyan' | 'green' | 'violet' | 'amber';
  testId?: string;
}) {
  return (
    <article data-testid={testId} className={`energy-dashboard__kpi energy-dashboard__kpi--${tone}`}>
      <div className="energy-dashboard__kpi-top">
        <div className="energy-dashboard__kpi-icon">
          {icon}
        </div>
        {badge && (
          <span className="energy-dashboard__kpi-badge">
            {badge}
          </span>
        )}
      </div>
      <div className="energy-dashboard__kpi-content">
        <div className="energy-dashboard__kpi-value">{value}</div>
        <h3 className="energy-dashboard__kpi-title">{title}</h3>
        <p className="energy-dashboard__kpi-subtitle">{subtitle}</p>
      </div>
    </article>
  );
}

function ChartEmptyState({ message }: { message: string }) {
  return (
    <div
      data-testid="energy-chart-empty"
      className="energy-dashboard__chart-empty"
    >
      <Gauge size={22} aria-hidden="true" />
      <p>{message}</p>
      <span>No substitute or demo data is shown.</span>
    </div>
  );
}
