import React, { useState, useEffect, useCallback } from 'react';
import {
  AlertTriangle,
  Battery,
  Calculator,
  ChevronDown,
  ChevronUp,
  Clock,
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
import { ApiClient } from '../services/api';
import type {
  DashboardDevice,
  EnergyAnalyticsResponse,
  EnergyEstimationResponse,
  Lab,
} from '../types/models';

const rangeOptions = [
  { label: 'Today', value: 'today' },
  { label: 'This Week', value: 'week' },
  { label: 'This Month', value: 'month' },
  { label: 'All Time', value: 'all' },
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
  const [data, setData] = useState<EnergyAnalyticsResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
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

  // Load available labs and devices for selection
  useEffect(() => {
    async function fetchMetadata() {
      try {
        const labList = await ApiClient.getLabs();
        setLabs(labList);
      } catch {
        // Fallback gracefully if labs list fails
      }

      try {
        const deviceList = await ApiClient.getDevices();
        setDevices(deviceList);
        if (deviceList.length > 0) {
          setSelectedDeviceId(deviceList[0].device_id);
        }
      } catch {
        // Fallback gracefully if devices list fails
      }
    }
    void fetchMetadata();
  }, []);

  const loadAnalytics = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const response = await ApiClient.getEnergyAnalytics({
        time_range: selectedRange,
        lab_id: selectedLabId === 'ALL' ? undefined : selectedLabId,
      });
      setData(response);
      setLastUpdated(new Date());
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to retrieve energy analytics.');
    } finally {
      setLoading(false);
    }
  }, [selectedRange, selectedLabId]);

  useEffect(() => {
    void loadAnalytics();
  }, [loadAnalytics]);

  // Handle Workstation Energy Estimation (Phase E2 Backend API)
  const handleRunEstimation = async () => {
    setEstimationLoading(true);
    setEstimationError(null);
    try {
      const durationSeconds = estimationDurationHours * 3600;
      const targetDevice = devices.find((d) => d.device_id === selectedDeviceId);
      const isCustomWatt = customWattage.trim() !== '';

      let payload;
      if (isCustomWatt) {
        const parsedWatts = parseFloat(customWattage);
        if (isNaN(parsedWatts) || parsedWatts < 0) {
          throw new Error('Custom power wattage must be a valid non-negative number.');
        }
        payload = {
          duration_seconds: durationSeconds,
          power_watts: parsedWatts,
          target_power_watts: 2.0, // sleep target
          tariff_per_kwh: data?.assumptions.tariff_per_kwh ?? undefined,
          currency: data?.assumptions.currency ?? 'INR',
        };
        setIsDemoCalculation(true);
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
        setIsDemoCalculation(false);
      }

      const res = await ApiClient.estimateEnergy(payload);
      setEstimationResult(res);
    } catch (err) {
      setEstimationError(err instanceof Error ? err.message : 'Energy estimation calculation failed.');
      setEstimationResult(null);
    } finally {
      setEstimationLoading(false);
    }
  };

  const selectedDevice = devices.find((d) => d.device_id === selectedDeviceId);
  const isSelectedDeviceStale = selectedDevice?.telemetry?.is_stale || selectedDevice?.state === 'OFFLINE';

  return (
    <div className="space-y-6 text-slate-100">
      {/* 1. Page Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 p-5 rounded-2xl bg-[#0b1220]/90 border border-slate-800 shadow-xl backdrop-blur-md">
        <div>
          <div className="flex flex-wrap items-center gap-2.5 mb-1.5">
            <span className="px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-[0.22em] rounded-full bg-cyan-950/80 text-cyan-300 border border-cyan-500/40 shadow-xs">
              ESTIMATED · NON-METERED
            </span>
            <span className="px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-[0.22em] rounded-full bg-slate-900 text-slate-300 border border-slate-700/70">
              ESTIMATED MODEL (NON-METERED)
            </span>
            <span className="px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-[0.22em] rounded-full bg-slate-900/90 text-slate-400 border border-slate-800">
              UNMEASURED HARDWARE
            </span>
            {data && data.simulated_events_count > 0 && (
              <span className="px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-[0.22em] rounded-full bg-amber-950/70 text-amber-300 border border-amber-500/40">
                {data.simulated_events_count} Simulated Events Excluded
              </span>
            )}
          </div>
          <h1 className="text-2xl sm:text-3xl font-black tracking-tight text-white flex items-center gap-2.5">
            Energy-Savings Analytics
          </h1>
          <p className="text-xs sm:text-sm text-slate-400 mt-1 max-w-3xl leading-relaxed">
            Estimated energy, cost, and carbon avoidance from eligible workstation shutdown events.
          </p>
        </div>

        <div className="flex items-center gap-3 self-start sm:self-auto">
          {lastUpdated && (
            <div className="text-right hidden md:block">
              <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">Last Synchronized</div>
              <div className="text-xs font-mono text-slate-300">{lastUpdated.toLocaleTimeString()}</div>
            </div>
          )}
          <button
            onClick={() => void loadAnalytics()}
            disabled={loading}
            aria-label="Refresh energy analytics"
            className="flex items-center gap-2 px-3.5 py-2 text-xs font-semibold text-slate-200 bg-slate-900/90 hover:bg-slate-800 border border-slate-700/80 rounded-xl transition-all shadow-sm disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
            title="Refresh analytics data"
          >
            <RefreshCw className={`w-3.5 h-3.5 text-cyan-400 ${loading ? 'animate-spin' : ''}`} />
            <span>Refresh</span>
          </button>
        </div>
      </div>

      {/* 2. Filters & Reporting Period Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-4 p-4 rounded-2xl bg-[#0d1527]/90 border border-slate-800 shadow-md">
        <div className="flex flex-wrap items-center gap-4">
          {/* Lab Filter */}
          <div className="relative">
            <select
              value={selectedLabId}
              onChange={(e) => setSelectedLabId(e.target.value)}
              className="appearance-none bg-[#070c18] border border-slate-700/80 text-slate-200 text-xs font-medium rounded-xl pl-3 pr-8 py-2 focus:outline-none focus:ring-2 focus:ring-cyan-500/50 shadow-inner"
              aria-label="Filter by Laboratory"
            >
              <option value="ALL">All Authorized Labs</option>
              {labs.map((l) => (
                <option key={l.lab_id} value={l.lab_id}>
                  {l.name}
                </option>
              ))}
            </select>
            <ChevronDown size={14} className="absolute right-2.5 top-2.5 text-slate-400 pointer-events-none" />
          </div>

          {/* Time Range Filter Buttons */}
          <div className="flex bg-[#070c18] p-1 rounded-xl border border-slate-800 text-xs font-medium">
            {rangeOptions.map((opt) => (
              <button
                key={opt.value}
                type="button"
                onClick={() => setSelectedRange(opt.value)}
                className={`px-3 py-1.5 rounded-lg transition-all ${
                  selectedRange === opt.value
                    ? 'bg-cyan-500/20 text-cyan-300 border border-cyan-500/40 shadow-xs font-bold'
                    : 'text-slate-400 hover:text-slate-200 hover:bg-slate-800/50'
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>

        {data && (
          <div className="text-xs text-slate-400 flex items-center gap-2 bg-[#070c18]/60 px-3 py-1.5 rounded-xl border border-slate-800/80">
            <MonitorSmartphone size={14} className="text-cyan-400" />
            <span>
              <strong className="text-slate-200">{data.total_workstations}</strong> workstations monitored across{' '}
              <strong className="text-slate-200">{data.total_labs}</strong> {data.total_labs === 1 ? 'lab' : 'labs'}
            </span>
          </div>
        )}
      </div>

      {/* 3. Loading State */}
      {loading && (
        <div className="p-12 text-center rounded-2xl bg-[#0d1527]/90 border border-slate-800 shadow-md" data-testid="energy-loading">
          <div className="inline-block animate-spin text-cyan-400 mb-3">
            <RefreshCw size={32} />
          </div>
          <h3 className="text-base font-bold text-white">Calculating energy analytics</h3>
          <p className="text-xs text-slate-400 mt-1 max-w-sm mx-auto">
            Processing verified shutdown intervals, operating hours, and calibrated baseline assumptions...
          </p>
        </div>
      )}

      {/* 4. Error State */}
      {!loading && error && (
        <div className="p-6 rounded-2xl bg-rose-950/40 border border-rose-800/80 flex flex-col items-center justify-center text-center shadow-lg" data-testid="energy-error">
          <AlertTriangle className="text-rose-400 mb-2.5" size={32} />
          <h3 className="text-base font-bold text-rose-200">Unable to load energy analytics</h3>
          <p className="text-xs text-rose-300 mt-1 max-w-md">{error}</p>
          <button
            onClick={() => void loadAnalytics()}
            className="mt-4 px-4 py-2 bg-rose-600 hover:bg-rose-500 text-white rounded-xl text-xs font-bold transition-all shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400"
            data-testid="energy-retry"
          >
            Retry Connection
          </button>
        </div>
      )}

      {/* 5. Success State */}
      {!loading && !error && data && (
        <>
          {/* KPI Summary Cards Grid */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 sm:gap-5">
            <KPICard
              title="Estimated Energy Avoided"
              value={`${data.total_energy_saved_kwh.toFixed(2)} kWh`}
              subtitle={data.total_energy_saved_kwh > 0 ? 'Model-estimated avoidance from verified shutdowns' : '0.00 kWh (No dispatches)'}
              icon={<Zap size={20} className="text-emerald-400" />}
              badge="Avoided"
              accentClass="text-emerald-400"
              bgClass="bg-emerald-500/10 border-emerald-500/20"
            />
            <KPICard
              title="Estimated Cost Avoided"
              value={formatCurrency(data.total_cost_saved, data.assumptions.currency)}
              subtitle={data.total_cost_saved != null ? 'Based on configured electricity tariff' : 'Tariff price not configured'}
              icon={<Battery size={20} className="text-cyan-400" />}
              badge="Financial"
              accentClass="text-cyan-400"
              bgClass="bg-cyan-500/10 border-cyan-500/20"
            />
            <KPICard
              title="Avoided CO₂ Emissions"
              value={data.co2_avoided_kg != null ? `${data.co2_avoided_kg.toFixed(2)} kg` : 'Unavailable'}
              subtitle={data.assumptions.co2_includes_renewables === false ? `${data.assumptions.co2_database_version || 'CEA Baseline'} (excl. RES)` : 'CEA grid baseline'}
              icon={<Leaf size={20} className="text-teal-400" />}
              badge="Carbon Impact"
              accentClass="text-teal-400"
              bgClass="bg-teal-500/10 border-teal-500/20"
            />
            <KPICard
              title="Potential Off-Hours"
              value={`${data.total_saved_hours.toFixed(1)} hrs`}
              subtitle={`${data.total_shutdown_commands_dispatched ?? data.total_shutdown_events} confirmed commands dispatched`}
              icon={<Clock size={20} className="text-indigo-400" />}
              badge="Uptime Reduced"
              accentClass="text-indigo-400"
              bgClass="bg-indigo-500/10 border-indigo-500/20"
            />
          </div>

          {/* Baseline Consumption Availability Disclosure Notice */}
          <div className="p-4 rounded-2xl bg-amber-950/30 border border-amber-600/30 flex items-start gap-3.5 text-xs text-amber-200/90 shadow-sm">
            <Gauge className="text-amber-400 shrink-0 mt-0.5" size={18} />
            <div>
              <span className="font-bold text-amber-300">Baseline Physical Power Consumption: Unavailable (Non-Metered)</span>
              <p className="mt-0.5 text-amber-200/80 leading-relaxed">
                Workstations in SmartLab Guardian do not have independent hardware power meters, smart PDUs, or current sensors installed.
                Actual electricity consumption and physical power-off are not measured. Values displayed represent transparent mathematical model estimates calculated strictly from operating system confirmed shutdown intervals.
              </p>
            </div>
          </div>

          {/* 6. Shutdown Activity Summary */}
          <div className="p-5 rounded-2xl bg-[#0d1527]/90 border border-slate-800 shadow-md space-y-4">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 border-b border-slate-800 pb-3">
              <div>
                <h2 className="text-sm font-bold uppercase tracking-wider text-slate-200 flex items-center gap-2">
                  <ShieldCheck size={16} className="text-cyan-400" />
                  Shutdown Command Audit & Verification Activity
                </h2>
                <p className="text-xs text-slate-400 mt-0.5">
                  Categorized command dispatch activity across the monitored laboratory infrastructure.
                </p>
              </div>
              <span className="text-[11px] px-2.5 py-1 rounded-full bg-slate-900 border border-slate-700 text-slate-400 self-start sm:self-auto">
                Reporting Period: <strong className="text-slate-200 uppercase">{selectedRange}</strong>
              </span>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3.5">
              <div className="p-3.5 rounded-xl bg-[#070c18] border border-slate-800/80">
                <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Confirmed Dispatched</div>
                <div className="text-xl font-black text-white mt-1">
                  {data.total_shutdown_commands_dispatched ?? data.total_shutdown_events}
                </div>
                <div className="text-[10px] text-emerald-400 mt-0.5">Eligible for realized savings</div>
              </div>

              <div className="p-3.5 rounded-xl bg-[#070c18] border border-slate-800/80">
                <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Simulated / Mock</div>
                <div className="text-xl font-black text-amber-300 mt-1">
                  {data.simulated_events_count}
                </div>
                <div className="text-[10px] text-slate-500 mt-0.5">Strictly excluded from savings</div>
              </div>

              <div className="p-3.5 rounded-xl bg-[#070c18] border border-slate-800/80">
                <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Failed / Incomplete</div>
                <div className="text-xl font-black text-slate-300 mt-1">
                  {data.incomplete_or_failed_events_count ?? 0}
                </div>
                <div className="text-[10px] text-slate-500 mt-0.5">Excluded from calculations</div>
              </div>

              <div className="p-3.5 rounded-xl bg-[#070c18] border border-slate-800/80">
                <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Execution Mode</div>
                <div className="text-xs font-bold text-slate-300 mt-1.5 flex items-center gap-1.5">
                  <span className="w-2 h-2 rounded-full bg-slate-500" />
                  <span>Dry-Run / Simulated</span>
                </div>
                <div className="text-[10px] font-mono text-slate-500 mt-0.5">EXECUTION_ENABLED=false</div>
              </div>
            </div>

            {/* Zero Events Clean Empty State */}
            {data.total_shutdown_events === 0 && (
              <div className="p-6 text-center rounded-xl bg-[#070c18] border border-slate-800/90 space-y-2 mt-2" data-testid="energy-empty">
                <Zap className="mx-auto text-slate-500 mb-2" size={28} />
                <h3 className="text-sm font-bold text-slate-200">
                  No confirmed shutdown events in this reporting period.
                </h3>
                <div className="text-xs font-semibold text-cyan-400">
                  Realized energy savings: 0.00 kWh.
                </div>
                <p className="text-[11px] text-slate-400 max-w-lg mx-auto">
                  The value remains zero because no eligible events were recorded, rather than suggesting that electricity consumption was measured. Workstations lack hardware meters, and automated shutdown execution is disabled in development mode (<code>SMARTLAB_SHUTDOWN_EXECUTION_ENABLED=false</code>).
                </p>
                <div className="text-[10px] text-slate-500 pt-1">
                  No Automated Shutdowns in Period
                </div>
              </div>
            )}
          </div>

          {/* 7. Calculation Methodology & Assumptions Expandable Panel */}
          <div className="rounded-2xl bg-[#0d1527]/90 border border-slate-800 shadow-md overflow-hidden">
            <button
              type="button"
              onClick={() => setMethodologyExpanded(!methodologyExpanded)}
              aria-expanded={methodologyExpanded}
              className="w-full flex items-center justify-between p-4.5 bg-[#0d1527] hover:bg-slate-800/40 transition-colors text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-500"
            >
              <div className="flex items-center gap-2.5">
                <Info size={17} className="text-cyan-400 shrink-0" />
                <div>
                  <h3 className="text-sm font-bold text-white tracking-wide">
                    Calculation Methodology & Assumptions
                  </h3>
                  <p className="text-xs text-slate-400 mt-0.5">
                    Defensible mathematical modeling, baseline emissions factors, and physical metering limitations.
                  </p>
                </div>
              </div>
              <div className="flex items-center gap-2 text-xs font-semibold text-slate-400">
                <span>{methodologyExpanded ? 'Hide Details' : 'View Details'}</span>
                {methodologyExpanded ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
              </div>
            </button>

            {methodologyExpanded && (
              <div className="p-5 bg-[#080e1b] border-t border-slate-800 text-xs text-slate-300 space-y-4">
                <p className="leading-relaxed">
                  <strong>Verification Status:</strong> Energy avoidance figures are mathematical model estimates based on operating system shutdown commands accepted by the OS.
                  <strong> Physical power-off and actual electricity consumption are NOT measured</strong> because workstations lack independent hardware meters, current sensors, or smart PDUs.
                  Simulated demonstration events, incomplete attempts, failed dispatches, cancelled countdowns, and telemetry silence are strictly excluded from energy avoidance figures.
                </p>

                {/* Parameters Bar */}
                <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3 p-3.5 rounded-xl bg-[#050912] border border-slate-800 font-mono text-xs">
                  <div>
                    <span className="text-slate-500 block text-[10px] uppercase font-semibold">Idle Draw</span>
                    <strong className="text-slate-200">{data.assumptions.idle_wattage} W</strong>
                  </div>
                  <div>
                    <span className="text-slate-500 block text-[10px] uppercase font-semibold">Standby Draw</span>
                    <strong className="text-slate-200">{data.assumptions.standby_wattage} W</strong>
                  </div>
                  <div>
                    <span className="text-slate-500 block text-[10px] uppercase font-semibold">Avoided Power (ΔP)</span>
                    <strong className="text-emerald-400">Avoided Power (ΔP): {data.assumptions.delta_wattage} W</strong>
                  </div>
                  <div>
                    <span className="text-slate-500 block text-[10px] uppercase font-semibold">Electricity Tariff</span>
                    <strong className="text-cyan-300">
                      Tariff: {data.assumptions.tariff_per_kwh != null ? `${formatCurrency(data.assumptions.tariff_per_kwh, data.assumptions.currency)}/kWh` : 'Unavailable (Not configured)'}
                    </strong>
                  </div>
                  <div>
                    <span className="text-slate-500 block text-[10px] uppercase font-semibold">CO₂ Factor</span>
                    <strong className="text-teal-300">
                      {data.assumptions.co2_factor_kg_per_kwh != null ? `${data.assumptions.co2_factor_kg_per_kwh} kg/kWh` : 'Not configured'}
                    </strong>
                  </div>
                </div>

                {/* Formula and Limitations */}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-1">
                  <div className="p-3.5 rounded-xl bg-[#050912] border border-slate-800 space-y-1.5">
                    <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Formulas & Computation</div>
                    <ul className="list-disc list-inside space-y-1 text-slate-400 text-[11px]">
                      <li><strong className="text-slate-200">Energy Avoided:</strong> <code>ΔE (kWh) = (Idle W - Standby W) × Off-Hours / 1000</code></li>
                      <li><strong className="text-slate-200">Cost Avoided:</strong> <code>Cost = ΔE (kWh) × Tariff per kWh</code></li>
                      <li><strong className="text-slate-200">Interval Merging:</strong> Non-overlapping intervals merged to prevent double-counting.</li>
                    </ul>
                  </div>

                  <div className="p-3.5 rounded-xl bg-[#050912] border border-slate-800 space-y-1.5">
                    <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">CO₂ Baseline Reference</div>
                    <p className="text-slate-400 text-[11px] leading-relaxed">
                      Calculated using Central Electricity Authority (CEA) CO₂ Baseline Database Version 19.0 (FY 2022-23, User Guide Table 1). The 0.82 kg CO₂/kWh factor represents the national weighted-average grid generation excluding renewable sources (0.823 tCO₂/MWh ≈ 0.82 kg CO₂/kWh).
                    </p>
                    {data.assumptions.co2_official_url && (
                      <a
                        href={data.assumptions.co2_official_url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-[11px] text-cyan-400 hover:text-cyan-300 underline font-medium pt-0.5"
                      >
                        <span>[CEA Guide v19.0 Documentation]</span>
                        <ExternalLink size={11} />
                      </a>
                    )}
                  </div>
                </div>
              </div>
            )}
          </div>

          {/* 8. Laboratory Savings Breakdown Table */}
          {data.labs.length > 0 && (
            <div className="rounded-2xl bg-[#0d1527]/90 border border-slate-800 shadow-md overflow-hidden" data-testid="lab-breakdown-table">
              <div className="px-5 py-4 border-b border-slate-800 flex items-center justify-between">
                <div>
                  <h2 className="text-sm font-bold uppercase tracking-wider text-slate-200">Laboratory Energy Savings Breakdown</h2>
                  <p className="text-xs text-slate-400 mt-0.5">Aggregated avoidance per authorized laboratory facility</p>
                </div>
                <span className="text-xs font-semibold px-2.5 py-1 rounded-full bg-[#070c18] text-slate-300 border border-slate-700">
                  {data.labs.length} {data.labs.length === 1 ? 'Laboratory' : 'Laboratories'}
                </span>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs whitespace-nowrap">
                  <thead className="bg-[#080e1b] text-slate-400 font-semibold border-b border-slate-800">
                    <tr>
                      <th className="px-5 py-3">Laboratory</th>
                      <th className="px-5 py-3">Total PCs</th>
                      <th className="px-5 py-3">Dispatched Commands</th>
                      <th className="px-5 py-3">Saved Hours</th>
                      <th className="px-5 py-3">Est. Energy Saved</th>
                      <th className="px-5 py-3">Est. Cost Saved</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/80">
                    {data.labs.map((lab) => (
                      <tr key={lab.lab_id} className="hover:bg-slate-800/40 transition-colors">
                        <td className="px-5 py-3.5 font-bold text-white flex items-center gap-2">
                          <Server size={15} className="text-cyan-400 shrink-0" />
                          <span>{lab.lab_name}</span>
                        </td>
                        <td className="px-5 py-3.5 text-slate-300">{lab.total_devices}</td>
                        <td className="px-5 py-3.5 text-slate-300">{lab.shutdown_events_count}</td>
                        <td className="px-5 py-3.5 text-slate-300 font-mono">{lab.saved_hours.toFixed(1)} hrs</td>
                        <td className="px-5 py-3.5 font-bold text-emerald-400 font-mono">
                          {lab.energy_saved_kwh.toFixed(2)} kWh
                        </td>
                        <td className="px-5 py-3.5 text-cyan-300 font-semibold font-mono">
                          {formatCurrency(lab.cost_saved, data.assumptions.currency)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* 9. Workstation Details Table */}
          {data.labs.some((l) => l.workstations.length > 0) && (
            <div className="rounded-2xl bg-[#0d1527]/90 border border-slate-800 shadow-md overflow-hidden" data-testid="workstation-breakdown-table">
              <div className="px-5 py-4 border-b border-slate-800">
                <h2 className="text-sm font-bold uppercase tracking-wider text-slate-200">Workstation Details</h2>
                <p className="text-xs text-slate-400 mt-0.5">Individual device contribution to avoided energy waste</p>
              </div>

              <div className="overflow-x-auto max-h-96">
                <table className="w-full text-left text-xs whitespace-nowrap">
                  <thead className="bg-[#080e1b] text-slate-400 font-semibold border-b border-slate-800 sticky top-0 z-10 backdrop-blur-sm">
                    <tr>
                      <th className="px-5 py-3">Workstation</th>
                      <th className="px-5 py-3">Laboratory</th>
                      <th className="px-5 py-3">Shutdowns</th>
                      <th className="px-5 py-3">Saved Hours</th>
                      <th className="px-5 py-3">Est. Energy Saved</th>
                      <th className="px-5 py-3">Est. Cost Saved</th>
                      <th className="px-5 py-3">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/80">
                    {data.labs.flatMap((l) => l.workstations).map((ws) => (
                      <tr key={ws.device_id} className="hover:bg-slate-800/40 transition-colors">
                        <td className="px-5 py-3.5 font-bold text-white">{ws.pc_number}</td>
                        <td className="px-5 py-3.5 text-slate-300">{ws.lab_name}</td>
                        <td className="px-5 py-3.5 text-slate-300">{ws.shutdown_events_count}</td>
                        <td className="px-5 py-3.5 text-slate-300 font-mono">{ws.saved_hours.toFixed(1)} hrs</td>
                        <td className="px-5 py-3.5 font-bold text-emerald-400 font-mono">{ws.energy_saved_kwh.toFixed(2)} kWh</td>
                        <td className="px-5 py-3.5 text-cyan-300 font-mono">{formatCurrency(ws.cost_saved, data.assumptions.currency)}</td>
                        <td className="px-5 py-3.5">
                          <span className="px-2 py-0.5 text-[10px] font-bold rounded-full bg-cyan-950/60 text-cyan-300 border border-cyan-500/30">
                            {ws.measurement_type}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* 10. Workstation Energy Estimator (Phase E2 API Integration) */}
          <div className="rounded-2xl bg-[#0d1527]/90 border border-slate-800 p-5 space-y-4 shadow-md" data-testid="workstation-estimator-panel">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 border-b border-slate-800 pb-3">
              <div>
                <div className="flex items-center gap-2">
                  <Calculator className="text-cyan-400" size={18} />
                  <h2 className="text-sm font-bold uppercase tracking-wider text-slate-200">
                    Workstation Energy Estimator (Real-Time Modeling)
                  </h2>
                </div>
                <p className="text-xs text-slate-400 mt-0.5">
                  Evaluate interval energy consumption and hypothetical savings using the Phase E2 calculation engine (<code>/api/v1/analytics/energy/estimate</code>).
                </p>
              </div>
              <span className="text-[10px] font-bold uppercase tracking-wider px-2.5 py-1 rounded-full bg-[#070c18] text-cyan-300 border border-cyan-500/30 self-start sm:self-auto">
                Phase E2 Calculation Engine
              </span>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              {/* Workstation Selection */}
              <div>
                <label className="block text-[11px] font-bold uppercase tracking-wider text-slate-400 mb-1.5">
                  Select Workstation
                </label>
                <select
                  value={selectedDeviceId}
                  onChange={(e) => {
                    setSelectedDeviceId(e.target.value);
                    setCustomWattage('');
                  }}
                  className="w-full bg-[#070c18] border border-slate-700/80 text-slate-200 text-xs rounded-xl px-3 py-2 focus:outline-none focus:ring-2 focus:ring-cyan-500/50"
                  data-testid="estimator-device-select"
                >
                  <option value="">-- Choose Workstation --</option>
                  {devices.map((d) => (
                    <option key={d.device_id} value={d.device_id}>
                      {d.pc_number} ({d.lab_name || d.device_name}) [{d.state}]
                    </option>
                  ))}
                </select>
                {selectedDevice && (
                  <div className="mt-1.5 flex items-center gap-2 text-[11px]">
                    <span className={`inline-block w-2 h-2 rounded-full ${isSelectedDeviceStale ? 'bg-amber-400' : 'bg-emerald-400'}`} />
                    <span className="text-slate-400">
                      State: <strong className="text-slate-200">{selectedDevice.state}</strong> | Telemetry:{' '}
                      {isSelectedDeviceStale ? (
                        <span className="text-amber-400 font-semibold">Stale/Offline</span>
                      ) : (
                        <span className="text-emerald-400 font-semibold">Fresh (Load Model)</span>
                      )}
                    </span>
                  </div>
                )}
              </div>

              {/* Observation Interval */}
              <div>
                <label className="block text-[11px] font-bold uppercase tracking-wider text-slate-400 mb-1.5">
                  Observation Interval
                </label>
                <select
                  value={estimationDurationHours}
                  onChange={(e) => setEstimationDurationHours(Number(e.target.value))}
                  className="w-full bg-[#070c18] border border-slate-700/80 text-slate-200 text-xs rounded-xl px-3 py-2 focus:outline-none focus:ring-2 focus:ring-cyan-500/50"
                  data-testid="estimator-duration-select"
                >
                  <option value={1}>1 Hour (3,600 s)</option>
                  <option value={4}>4 Hours (14,400 s)</option>
                  <option value={8}>8 Hours (28,800 s)</option>
                  <option value={24}>24 Hours (86,400 s)</option>
                </select>
                <span className="text-[10px] text-slate-500 mt-1 block">
                  Eligible operational interval for energy calculation
                </span>
              </div>

              {/* Custom Wattage (Optional Demo) */}
              <div>
                <label className="block text-[11px] font-bold uppercase tracking-wider text-slate-400 mb-1.5">
                  Custom Wattage (Demo / Simulation)
                </label>
                <input
                  type="number"
                  placeholder="e.g. 120 (leave blank for PC telemetry)"
                  value={customWattage}
                  onChange={(e) => setCustomWattage(e.target.value)}
                  min="0"
                  step="1"
                  className="w-full bg-[#070c18] border border-slate-700/80 text-slate-200 text-xs rounded-xl px-3 py-2 focus:outline-none focus:ring-2 focus:ring-cyan-500/50 placeholder:text-slate-600"
                  data-testid="estimator-custom-watts-input"
                />
                <span className="text-[10px] text-slate-500 mt-1 block">
                  Optional: Override with hypothetical demonstration power
                </span>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 pt-2">
              <button
                type="button"
                onClick={() => void handleRunEstimation()}
                disabled={estimationLoading || (!selectedDeviceId && !customWattage)}
                className="px-4 py-2 bg-cyan-600 hover:bg-cyan-500 text-white rounded-xl text-xs font-bold transition-all shadow-md flex items-center gap-2 disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                data-testid="estimator-submit-button"
              >
                {estimationLoading ? <RefreshCw className="animate-spin" size={15} /> : <Zap size={15} />}
                <span>Calculate Workstation Energy</span>
              </button>

              {isDemoCalculation && (
                <span className="text-[11px] text-amber-300 font-bold bg-amber-950/70 px-3 py-1 rounded-lg border border-amber-500/40">
                  DEMONSTRATION CALCULATION - UNCALIBRATED ASSUMPTION
                </span>
              )}
            </div>

            {/* Error Notification */}
            {estimationError && (
              <div className="p-3.5 bg-rose-950/40 border border-rose-800/80 rounded-xl text-xs text-rose-300" data-testid="estimator-error">
                <strong>Calculation Error:</strong> {estimationError}
              </div>
            )}

            {/* Estimation Calculation Results */}
            {estimationResult && (
              <div className="p-4 rounded-xl bg-[#080e1b] border border-slate-800 space-y-3.5 mt-3" data-testid="estimator-results">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-2.5">
                  <div className="flex items-center gap-2.5">
                    <span className="font-bold text-xs text-white">
                      Estimation Results for {selectedDevice?.pc_number || 'Custom Demonstration Input'}
                    </span>
                    <span
                      className={`text-[10px] px-2.5 py-0.5 rounded-full font-bold uppercase tracking-wider ${
                        estimationResult.is_calibrated
                          ? 'bg-emerald-950/80 text-emerald-300 border border-emerald-500/40'
                          : 'bg-cyan-950/80 text-cyan-300 border border-cyan-500/40'
                      }`}
                    >
                      {estimationResult.consumption.measurement_type} ({estimationResult.is_calibrated ? 'CALIBRATED' : 'UNMETERED ASSUMPTION'})
                    </span>
                  </div>
                  <span className="text-[11px] text-slate-400 font-mono">
                    Method: {estimationResult.consumption.power_method}
                  </span>
                </div>

                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                  <div className="bg-[#050912] p-3 rounded-xl border border-slate-800">
                    <div className="text-[10px] text-slate-400 uppercase font-semibold">Estimated Consumption</div>
                    <div className="text-base font-black text-white mt-1 font-mono">
                      {estimationResult.consumption.energy_kwh.toFixed(4)} kWh
                    </div>
                    <div className="text-[10px] text-slate-500 mt-0.5 font-mono">
                      Power: {estimationResult.consumption.power_watts.toFixed(1)} W
                    </div>
                  </div>

                  <div className="bg-[#050912] p-3 rounded-xl border border-slate-800">
                    <div className="text-[10px] text-slate-400 uppercase font-semibold">Estimated Cost</div>
                    <div className="text-base font-black text-cyan-300 mt-1 font-mono">
                      {formatCurrency(estimationResult.consumption.cost, estimationResult.consumption.currency || data?.assumptions.currency || 'INR')}
                    </div>
                    <div className="text-[10px] text-slate-500 mt-0.5">Active electricity tariff</div>
                  </div>

                  <div className="bg-[#050912] p-3 rounded-xl border border-slate-800">
                    <div className="text-[10px] text-slate-400 uppercase font-semibold">Potential Savings</div>
                    <div className="text-base font-black text-emerald-400 mt-1 font-mono">
                      {estimationResult.potential_savings ? `${estimationResult.potential_savings.potential_savings_kwh.toFixed(4)} kWh` : 'N/A'}
                    </div>
                    <div className="text-[10px] text-slate-500 mt-0.5 font-mono">
                      Avoidable: {estimationResult.potential_savings ? `${estimationResult.potential_savings.delta_power_watts.toFixed(1)} W` : '0 W'}
                    </div>
                  </div>

                  <div className="bg-[#050912] p-3 rounded-xl border border-slate-800">
                    <div className="text-[10px] text-slate-400 uppercase font-semibold">Potential Cost Savings</div>
                    <div className="text-base font-black text-emerald-400 mt-1 font-mono">
                      {estimationResult.potential_savings
                        ? formatCurrency(estimationResult.potential_savings.potential_cost_savings, estimationResult.potential_savings.currency || data?.assumptions.currency || 'INR')
                        : 'N/A'}
                    </div>
                    <div className="text-[10px] text-slate-500 mt-0.5">Hypothetical sleep transition</div>
                  </div>
                </div>

                <div className="text-xs text-slate-400 bg-[#050912] p-3 rounded-xl border border-slate-800">
                  <strong className="text-slate-300">Provenance & Transparency:</strong> {estimationResult.profile_note}
                </div>
              </div>
            )}
          </div>
        </>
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
  accentClass = 'text-white',
  bgClass = 'bg-slate-800 border-slate-700',
}: {
  title: string;
  value: string;
  subtitle: string;
  icon: React.ReactNode;
  badge?: string;
  accentClass?: string;
  bgClass?: string;
}) {
  return (
    <div className="rounded-2xl bg-gradient-to-br from-[#0d162a] to-[#09101f] border border-slate-800/90 p-5 shadow-lg flex flex-col justify-between hover:border-slate-700/80 transition-all">
      <div className="flex items-start justify-between mb-3.5">
        <div className={`p-2.5 rounded-xl border ${bgClass}`}>
          {icon}
        </div>
        {badge && (
          <span className="text-[9px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-full bg-slate-900/80 text-slate-400 border border-slate-800">
            {badge}
          </span>
        )}
      </div>
      <div>
        <div className={`text-2xl font-black tracking-tight ${accentClass} font-mono`}>{value}</div>
        <div className="text-[11px] font-bold uppercase tracking-wider text-slate-400 mt-1">{title}</div>
        <div className="text-[11px] text-slate-500 mt-0.5 leading-snug">{subtitle}</div>
      </div>
    </div>
  );
}
