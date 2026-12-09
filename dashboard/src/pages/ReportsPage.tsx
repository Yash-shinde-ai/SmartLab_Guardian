import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  BarChart3,
  Clock,
  Download,
  Eye,
  FileSpreadsheet,
  FileText,
  Info,
  Lock,
  Monitor,
  Plus,
  RefreshCw,
  ShieldCheck,
  Trash2,
  X,
  Zap,
} from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { ApiClient } from '../services/api';
import type {
  DashboardDevice,
  Lab,
  ReportCategory,
  ReportGranularity,
  ReportResponse,
  ReportTimeRange,
} from '../types/models';
import { triggerReportDownload } from '../utils/reportExport';
import './ReportsPage.css';

interface GeneratedReportSnapshot {
  id: string;
  name: string;
  category: ReportCategory;
  labLabel: string;
  dateRangeLabel: string;
  generatedAt: string;
  timezone: string;
  exportType: 'SNAPSHOT' | 'CSV' | 'PDF';
  snapshot: ReportResponse;
}

interface CategoryOption {
  category: ReportCategory;
  label: string;
  shortLabel: string;
  description: string;
  requiresAdmin?: boolean;
}

const REPORT_CATEGORIES: CategoryOption[] = [
  {
    category: 'WORKSTATION_ACTIVITY',
    label: 'Workstation Activity Report',
    shortLabel: 'Workstation Activity',
    description: 'Live state, freshness, telemetry health, and active/idle workstation durations.',
  },
  {
    category: 'ENERGY_USAGE',
    label: 'Energy Usage Report',
    shortLabel: 'Energy Usage',
    description: 'Estimated kWh consumption, avoided energy from completed shutdowns, and cost assumptions.',
  },
  {
    category: 'IDLE_UTILIZATION',
    label: 'Idle & Utilization Report',
    shortLabel: 'Idle & Utilization',
    description: 'Active vs. idle hours, likely-unused hosts, shutdown counts, and override coverage.',
  },
  {
    category: 'ALERTS_INCIDENTS',
    label: 'Alerts & Incidents Report',
    shortLabel: 'Alerts & Incidents',
    description: 'Lab-scoped alerts by severity, status, response time, and incident resolution.',
  },
  {
    category: 'ADMINISTRATIVE_AUDIT',
    label: 'Administrative Audit Report',
    shortLabel: 'Admin Audit',
    description: 'Authorization audit events and administrative policy/override/schedule actions.',
    requiresAdmin: true,
  },
];

const TIME_RANGE_OPTIONS: Array<{ value: ReportTimeRange; label: string }> = [
  { value: 'today', label: 'Today' },
  { value: 'week', label: 'Last 7 Days' },
  { value: 'month', label: 'Last 30 Days' },
  { value: 'all', label: 'All Time' },
  { value: 'custom', label: 'Custom Range' },
];

const GRANULARITY_OPTIONS: Array<{ value: ReportGranularity; label: string }> = [
  { value: 'daily', label: 'Daily' },
  { value: 'weekly', label: 'Weekly' },
  { value: 'monthly', label: 'Monthly' },
];

const BREAKDOWN_COLORS: Record<string, string> = {
  green: '#16A34A',
  amber: '#D97706',
  cyan: '#0D9488',
  red: '#DC2626',
  purple: '#4338E8',
  slate: '#64748B',
  blue: '#2563EB',
};

function canAccessReportsRole(role: string | null): boolean {
  return role === 'SUPER_ADMIN' || role === 'LAB_ADMIN' || role === 'FACULTY';
}

function canViewAdminAuditRole(role: string | null): boolean {
  return role === 'SUPER_ADMIN' || role === 'LAB_ADMIN';
}

function formatDateTime(raw: string | null | undefined): string {
  if (!raw) return 'Not available';
  const parsed = new Date(raw);
  if (Number.isNaN(parsed.getTime())) return raw;
  return parsed.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function formatHoursFromSeconds(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) return '0.0h';
  const hours = seconds / 3600;
  return hours < 0.1 ? `${Math.round(seconds / 60)}m` : `${hours.toFixed(1)}h`;
}

function formatMetricOrUnavailable(value: number | null | undefined, suffix = ''): string {
  if (value == null || !Number.isFinite(value)) return 'Unavailable';
  return `${value}${suffix}`;
}

function formatCurrencyAmount(amount: number | null | undefined, currency = 'INR'): string {
  if (amount == null || !Number.isFinite(amount)) return 'Unavailable';
  const prefix = currency === 'INR' ? '₹' : `${currency} `;
  return `${prefix}${amount.toFixed(2)}`;
}

function categoryIcon(category: ReportCategory) {
  switch (category) {
    case 'OVERVIEW':
      return <FileText size={18} />;
    case 'WORKSTATION_ACTIVITY':
      return <Monitor size={18} />;
    case 'ENERGY_USAGE':
      return <Zap size={18} />;
    case 'IDLE_UTILIZATION':
      return <Clock size={18} />;
    case 'ALERTS_INCIDENTS':
      return <AlertTriangle size={18} />;
    case 'ADMINISTRATIVE_AUDIT':
      return <ShieldCheck size={18} />;
  }
}

function statusOptionsForCategory(category: ReportCategory): Array<{ value: string; label: string }> {
  switch (category) {
    case 'OVERVIEW':
    case 'WORKSTATION_ACTIVITY':
    case 'IDLE_UTILIZATION':
      return [
        { value: 'ALL', label: 'All Workstation States' },
        { value: 'ACTIVE', label: 'Active' },
        { value: 'IDLE', label: 'Idle' },
        { value: 'BACKGROUND_WORK', label: 'Background Work' },
        { value: 'LIKELY_UNUSED', label: 'Likely Unused' },
        { value: 'UNKNOWN', label: 'Unknown' },
        { value: 'OFFLINE', label: 'Offline' },
      ];
    case 'ENERGY_USAGE':
      return [
        { value: 'ALL', label: 'All Workstations' },
        { value: 'WITH_SHUTDOWNS', label: 'With Dispatched Shutdowns' },
        { value: 'WITH_SIMULATED', label: 'With Simulated Events' },
        { value: 'NO_SHUTDOWNS', label: 'No Dispatched Shutdowns' },
      ];
    case 'ALERTS_INCIDENTS':
      return [
        { value: 'ALL', label: 'All Alert Statuses' },
        { value: 'OPEN', label: 'Open' },
        { value: 'ACKNOWLEDGED', label: 'Acknowledged' },
        { value: 'RESOLVED', label: 'Resolved' },
      ];
    case 'ADMINISTRATIVE_AUDIT':
      return [
        { value: 'ALL', label: 'All Audit Results' },
        { value: 'ALLOWED', label: 'Allowed' },
        { value: 'DENIED', label: 'Denied' },
      ];
  }
}

function coverageBadgeClass(status: string): string {
  switch (status) {
    case 'GOOD':
      return 'reports-meta-pill reports-meta-pill--fresh';
    case 'PARTIAL':
      return 'reports-meta-pill reports-meta-pill--partial';
    default:
      return 'reports-meta-pill reports-meta-pill--stale';
  }
}

function stateBadgeClass(state: string): string {
  if (state === 'ACTIVE' || state === 'RESOLVED' || state === 'ALLOWED' || state === 'MEASURED_TELEMETRY') {
    return 'reports-pill reports-pill--ok';
  }
  if (state === 'BACKGROUND_WORK' || state === 'ACKNOWLEDGED' || state === 'INFO') {
    return 'reports-pill reports-pill--info';
  }
  if (state === 'IDLE' || state === 'WARNING' || state === 'STALE' || state === 'HIGH') {
    return 'reports-pill reports-pill--warn';
  }
  if (state === 'LIKELY_UNUSED' || state === 'CRITICAL' || state === 'OPEN' || state === 'DENIED') {
    return 'reports-pill reports-pill--danger';
  }
  return 'reports-pill';
}

function SnapshotPreviewModal({
  snapshot,
  onClose,
  onExport,
}: {
  snapshot: GeneratedReportSnapshot | null;
  onClose: () => void;
  onExport: (report: ReportResponse, format: 'CSV' | 'PDF', name?: string) => void;
}) {
  if (!snapshot) return null;
  const r = snapshot.snapshot;
  return (
    <div className="reports-modal-backdrop" onClick={onClose} role="dialog" aria-modal="true" aria-label={snapshot.name}>
      <div className="reports-modal reports-modal-large" onClick={(e) => e.stopPropagation()}>
        <button type="button" className="reports-modal-close" onClick={onClose} aria-label="Close preview">
          <X size={18} />
        </button>

        <div className="report-preview-header">
          <div>
            <h2>{snapshot.name}</h2>
            <p className="report-preview-meta">
              {snapshot.category.replaceAll('_', ' ')} • {snapshot.labLabel} • {snapshot.dateRangeLabel}
            </p>
          </div>
          <div className="report-preview-actions">
            <button type="button" className="download-button" onClick={() => onExport(r, 'CSV', snapshot.name)}>
              <FileSpreadsheet size={14} />
              CSV
            </button>
            <button type="button" className="download-button" onClick={() => onExport(r, 'PDF', snapshot.name)}>
              <Download size={14} />
              PDF
            </button>
          </div>
        </div>

        <div className="report-preview-info">
          <div className="report-info-item">
            <span>Snapshot Captured</span>
            <strong>{formatDateTime(snapshot.generatedAt)}</strong>
          </div>
          <div className="report-info-item">
            <span>Timezones (Viewer / Server)</span>
            <strong>{snapshot.timezone} / {r.timezone}</strong>
          </div>
          <div className="report-info-item">
            <span>Coverage & Basis</span>
            <strong>
              {r.coverage.coverage_status} ({formatMetricOrUnavailable(r.coverage.data_coverage_percent, '%')}) • {r.summary.measurement_type}
            </strong>
          </div>
        </div>

        <div className="report-executive-summary">
          <h3>Captured Summary Metrics</h3>
          <div className="summary-metrics">
            <div className="summary-metric">
              <span>Workstations</span>
              <strong>{r.summary.total_workstations}</strong>
            </div>
            <div className="summary-metric">
              <span>Utilization</span>
              <strong>{formatMetricOrUnavailable(r.summary.average_utilization_percent, '%')}</strong>
            </div>
            <div className="summary-metric">
              <span>Modeled Energy</span>
              <strong>{formatMetricOrUnavailable(r.summary.total_energy_consumed_kwh, ' kWh')}</strong>
            </div>
            <div className="summary-metric">
              <span>Alerts</span>
              <strong>{r.summary.total_alerts}</strong>
            </div>
            <div className="summary-metric">
              <span>Shutdowns</span>
              <strong>{r.summary.completed_shutdown_events}</strong>
            </div>
          </div>
        </div>

        {r.coverage.data_notes.length > 0 && (
          <div className="reports-notes-box">
            <strong>Data Coverage & Integrity Notes</strong>
            <ul>
              {r.coverage.data_notes.map((note) => (
                <li key={note}>{note}</li>
              ))}
            </ul>
          </div>
        )}

        <div className="modal-actions">
          <button type="button" onClick={onClose}>Close</button>
        </div>
      </div>
    </div>
  );
}

export default function ReportsPage() {
  const role = typeof ApiClient.getCurrentRole === 'function' ? ApiClient.getCurrentRole() : null;
  const reportsAllowed = canAccessReportsRole(role);
  const canViewAudit = canViewAdminAuditRole(role);

  const clientTimezone = useMemo(() => {
    try {
      return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
    } catch {
      return 'UTC';
    }
  }, []);

  const [category, setCategory] = useState<ReportCategory>('WORKSTATION_ACTIVITY');
  const [timeRange, setTimeRange] = useState<ReportTimeRange>('today');
  const [customStartDate, setCustomStartDate] = useState('');
  const [customEndDate, setCustomEndDate] = useState('');
  const [selectedLabId, setSelectedLabId] = useState('ALL');
  const [selectedDeviceId, setSelectedDeviceId] = useState('ALL');
  const [granularity, setGranularity] = useState<ReportGranularity>('daily');
  const [statusFilter, setStatusFilter] = useState('ALL');
  const [severityFilter, setSeverityFilter] = useState('ALL');
  const [searchText, setSearchText] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');

  const [labs, setLabs] = useState<Lab[]>([]);
  const [devices, setDevices] = useState<DashboardDevice[]>([]);
  const [report, setReport] = useState<ReportResponse | null>(null);
  const [loading, setLoading] = useState(reportsAllowed);
  const [error, setError] = useState<string | null>(null);
  const [metadataWarning, setMetadataWarning] = useState<string | null>(null);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<'details' | 'history'>('details');

  const [generatedReports, setGeneratedReports] = useState<GeneratedReportSnapshot[]>([]);
  const [previewSnapshot, setPreviewSnapshot] = useState<GeneratedReportSnapshot | null>(null);
  const requestSeq = useRef(0);

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedSearch(searchText), 150);
    return () => window.clearTimeout(timer);
  }, [searchText]);

  const loadMetadata = useCallback(async () => {
    if (!reportsAllowed) return;
    try {
      const [labsResult, devicesResult] = await Promise.allSettled([
        ApiClient.getLabs(),
        ApiClient.getDevices(),
      ]);
      if (labsResult.status === 'fulfilled') {
        setLabs(Array.isArray(labsResult.value) ? labsResult.value : []);
      }
      if (devicesResult.status === 'fulfilled') {
        setDevices(Array.isArray(devicesResult.value) ? devicesResult.value : []);
      }
      if (labsResult.status === 'rejected' || devicesResult.status === 'rejected') {
        setMetadataWarning('Unable to load full lab or workstation filter lists; report data remains scoped by backend.');
      } else {
        setMetadataWarning(null);
      }
    } catch {
      setMetadataWarning('Unable to load laboratory metadata.');
    }
  }, [reportsAllowed]);

  useEffect(() => {
    void loadMetadata();
  }, [loadMetadata]);

  const availableDevicesForLab = useMemo(() => {
    if (selectedLabId === 'ALL') return devices;
    return devices.filter(
      (device) => device.lab_id === selectedLabId || device.lab_name === selectedLabId,
    );
  }, [devices, selectedLabId]);

  const loadReport = useCallback(async () => {
    if (!reportsAllowed) return;
    if (category === 'ADMINISTRATIVE_AUDIT' && !canViewAudit) {
      setValidationError('Administrative Audit reports require SUPER_ADMIN or LAB_ADMIN access.');
      setLoading(false);
      return;
    }

    if (timeRange === 'custom') {
      if (!customStartDate || !customEndDate) {
        setValidationError('Choose both a start date and an end date for a custom reporting range.');
        setLoading(false);
        return;
      }
      const startParsed = new Date(`${customStartDate}T00:00:00`);
      const endParsed = new Date(`${customEndDate}T23:59:59.999`);
      if (
        !Number.isFinite(startParsed.getTime()) ||
        !Number.isFinite(endParsed.getTime()) ||
        startParsed > endParsed
      ) {
        setValidationError('Invalid custom reporting period: end date must not precede start date.');
        setLoading(false);
        return;
      }
      if (startParsed.getTime() > Date.now()) {
        setValidationError('Invalid custom reporting period: start date cannot be in the future.');
        setLoading(false);
        return;
      }
    }

    setValidationError(null);
    const seq = ++requestSeq.current;
    setLoading(true);
    setError(null);

    try {
      const response = await ApiClient.getReports({
        category,
        time_range: timeRange,
        start_time:
          timeRange === 'custom'
            ? new Date(`${customStartDate}T00:00:00`).toISOString()
            : undefined,
        end_time:
          timeRange === 'custom'
            ? new Date(Math.min(Date.now(), new Date(`${customEndDate}T23:59:59.999`).getTime())).toISOString()
            : undefined,
        lab_id: selectedLabId !== 'ALL' ? selectedLabId : undefined,
        device_id: selectedDeviceId !== 'ALL' ? selectedDeviceId : undefined,
        granularity,
        status_filter: statusFilter !== 'ALL' ? statusFilter : undefined,
        severity_filter:
          category === 'ALERTS_INCIDENTS' && severityFilter !== 'ALL'
            ? severityFilter
            : undefined,
        search: debouncedSearch.trim() || undefined,
      });
      if (seq !== requestSeq.current) return;
      setReport(response);
      setError(null);
    } catch (err) {
      if (seq !== requestSeq.current) return;
      setReport(null);
      setError(err instanceof Error ? err.message : 'Unable to load report data from backend.');
    } finally {
      if (seq === requestSeq.current) setLoading(false);
    }
  }, [
    reportsAllowed,
    canViewAudit,
    category,
    timeRange,
    customStartDate,
    customEndDate,
    selectedLabId,
    selectedDeviceId,
    granularity,
    statusFilter,
    severityFilter,
    debouncedSearch,
  ]);

  useEffect(() => {
    void loadReport();
    return () => {
      requestSeq.current += 1;
    };
  }, [loadReport]);

  const handleSelectCategory = (nextCategory: ReportCategory) => {
    if (nextCategory === 'ADMINISTRATIVE_AUDIT' && !canViewAudit) return;
    setCategory(nextCategory);
    setStatusFilter('ALL');
    setSeverityFilter('ALL');
  };

  const handleLabChange = (nextLab: string) => {
    setSelectedLabId(nextLab);
    if (nextLab !== 'ALL' && selectedDeviceId !== 'ALL') {
      const stillInLab = devices.some(
        (d) => d.device_id === selectedDeviceId && (d.lab_id === nextLab || d.lab_name === nextLab),
      );
      if (!stillInLab) {
        setSelectedDeviceId('ALL');
      }
    }
  };

  const recordGeneratedSnapshot = (
    targetReport: ReportResponse,
    exportType: 'SNAPSHOT' | 'CSV' | 'PDF',
    customTitle?: string,
  ) => {
    setGeneratedReports((prev) => {
      const nextIndex = prev.length + 1;
      const categoryLabel =
        REPORT_CATEGORIES.find((c) => c.category === targetReport.category)?.shortLabel ||
        targetReport.category;
      const labLabel = targetReport.applied_filters.lab_name || 'All Authorized Labs';
      const entry: GeneratedReportSnapshot = {
        id: `RPT-${String(nextIndex).padStart(3, '0')}`,
        name: customTitle || `${categoryLabel} (${targetReport.reporting_period})`,
        category: (targetReport.category as ReportCategory) || category,
        labLabel,
        dateRangeLabel: targetReport.start_time
          ? `${formatDateTime(targetReport.start_time)} – ${formatDateTime(targetReport.end_time)}`
          : `All History – ${formatDateTime(targetReport.end_time)}`,
        generatedAt: new Date().toISOString(),
        timezone: clientTimezone,
        exportType,
        snapshot: targetReport,
      };
      return [entry, ...prev];
    });
  };

  const handleExport = (
    targetReport: ReportResponse,
    format: 'CSV' | 'PDF',
    snapshotName?: string,
  ) => {
    const nextTotal = generatedReports.length + (snapshotName ? 0 : 1);
    triggerReportDownload(targetReport, format, {
      generatedReportsCount: nextTotal,
      clientTimezone,
      exportedAtIso: new Date().toISOString(),
    });
    if (!snapshotName) {
      recordGeneratedSnapshot(targetReport, format);
    }
  };

  const handleGenerateSnapshot = () => {
    if (!report) return;
    recordGeneratedSnapshot(report, 'SNAPSHOT');
    setActiveTab('history');
  };

  const handleDeleteSnapshot = (id: string) => {
    setGeneratedReports((prev) => prev.filter((item) => item.id !== id));
    if (previewSnapshot?.id === id) {
      setPreviewSnapshot(null);
    }
  };

  if (!reportsAllowed) {
    return (
      <div className="reports-page">
        <div className="reports-error-state" data-testid="reports-unauthorized" role="alert">
          <Lock size={40} />
          <strong>Reports Access Restricted</strong>
          <p>
            Operational monitoring reports and administrative audit logs are not available in {role || 'Student/User'} mode.
          </p>
        </div>
      </div>
    );
  }

  const activeCategoryMeta = REPORT_CATEGORIES.find((c) => c.category === category) || REPORT_CATEGORIES[0];
  const hasTrendData = Boolean(report && (report.trend_series ?? []).length > 0);
  const breakdownTotal = report ? (report.breakdown_series ?? []).reduce((sum, item) => sum + item.value, 0) : 0;

  return (
    <div className="reports-page">
      <div className="reports-header">
        <div>
          <div className="reports-eyebrow">
            <span className="live-dot" />
            Lab Operations, Telemetry & Audit Intelligence
          </div>
          <h1>Reports</h1>
          <p>Auditable operational reports generated strictly from verified SmartLab Guardian data.</p>
          <div className="reports-subtitle-meta">
            <span className="reports-meta-pill">
              <Clock size={12} /> Viewer TZ: {clientTimezone}
            </span>
            {report && (
              <>
                <span className={coverageBadgeClass(report.coverage.coverage_status)}>
                  <Activity size={12} /> Coverage: {report.coverage.coverage_status} (
                  {formatMetricOrUnavailable(report.coverage.data_coverage_percent, '%')})
                </span>
                <span className="reports-meta-pill reports-meta-pill--estimate">
                  <Zap size={12} /> {report.summary.is_energy_measured ? 'METERED ENERGY' : 'ESTIMATED ENERGY · NON-METERED'}
                </span>
              </>
            )}
          </div>
        </div>

        <div className="reports-header-actions">
          <button
            type="button"
            className="reports-btn-secondary"
            onClick={() => void loadReport()}
            disabled={loading}
          >
            <RefreshCw size={14} className={loading ? 'spinner' : ''} />
            Refresh
          </button>
          <button
            type="button"
            className="reports-btn-secondary"
            onClick={() => report && handleExport(report, 'CSV')}
            disabled={loading || !report}
            data-testid="export-csv-btn"
          >
            <FileSpreadsheet size={14} />
            Export CSV
          </button>
          <button
            type="button"
            className="reports-btn-secondary"
            onClick={() => report && handleExport(report, 'PDF')}
            disabled={loading || !report}
            data-testid="export-pdf-btn"
          >
            <Download size={14} />
            Export PDF
          </button>
          <button
            type="button"
            onClick={handleGenerateSnapshot}
            disabled={loading || !report}
            data-testid="generate-snapshot-btn"
          >
            <Plus size={14} />
            Generate Snapshot
          </button>
        </div>
      </div>

      {/* Overview KPI Cards */}
      {report && (
        <div className="reports-overview-grid" data-testid="reports-overview-grid">
          <div className="reports-stat-card">
            <div className="reports-stat-top">
              <span>Total Generated Reports</span>
              <span className="reports-stat-icon" style={{ color: '#4338E8', borderColor: '#4338E8' }}>
                <FileText size={16} />
              </span>
            </div>
            <div className="reports-stat-value" data-testid="kpi-generated-reports">
              {generatedReports.length}
            </div>
            <div className="reports-stat-sub">
              Snapshots & exports captured in this session ({activeTab === 'history' ? 'viewing history' : 'click History tab'})
            </div>
          </div>

          <div className="reports-stat-card">
            <div className="reports-stat-top">
              <span>Workstation Utilization</span>
              <span className="reports-stat-icon" style={{ color: '#16A34A', borderColor: '#16A34A' }}>
                <Monitor size={16} />
              </span>
            </div>
            <div className="reports-stat-value" data-testid="kpi-utilization">
              {formatMetricOrUnavailable(report.summary.average_utilization_percent, '%')}
            </div>
            <div className="reports-stat-sub">
              {report.summary.online_workstations} / {report.summary.total_workstations} online •{' '}
              {formatHoursFromSeconds(report.summary.active_duration_seconds + report.summary.background_work_duration_seconds)} active/bg
            </div>
          </div>

          <div className="reports-stat-card">
            <div className="reports-stat-top">
              <span>Energy Summary (Estimated)</span>
              <span className="reports-stat-icon" style={{ color: '#D97706', borderColor: '#D97706' }}>
                <Zap size={16} />
              </span>
            </div>
            <div className="reports-stat-value" data-testid="kpi-energy">
              {formatMetricOrUnavailable(report.summary.total_energy_consumed_kwh, ' kWh')}
            </div>
            <div className="reports-stat-sub">
              Avoided: {formatMetricOrUnavailable(report.summary.total_potential_energy_avoided_kwh, ' kWh')} • Cost:{' '}
              {formatCurrencyAmount(report.summary.estimated_consumption_cost, report.summary.currency)}
            </div>
          </div>

          <div className="reports-stat-card">
            <div className="reports-stat-top">
              <span>Idle & Unused Workstations</span>
              <span className="reports-stat-icon" style={{ color: '#0D9488', borderColor: '#0D9488' }}>
                <Clock size={16} />
              </span>
            </div>
            <div className="reports-stat-value" data-testid="kpi-idle">
              {report.summary.idle_workstations} idle / {report.summary.likely_unused_workstations} unused
            </div>
            <div className="reports-stat-sub">
              Idle time in period: {formatHoursFromSeconds(report.summary.idle_duration_seconds)} • {report.summary.offline_workstations} offline
            </div>
          </div>

          <div className="reports-stat-card">
            <div className="reports-stat-top">
              <span>Alerts & Shutdown Events</span>
              <span className="reports-stat-icon" style={{ color: '#DC2626', borderColor: '#DC2626' }}>
                <AlertTriangle size={16} />
              </span>
            </div>
            <div className="reports-stat-value" data-testid="kpi-alerts">
              {report.summary.total_alerts} alerts
            </div>
            <div className="reports-stat-sub">
              {report.summary.critical_alerts} critical • {report.summary.open_alerts} open • {report.summary.completed_shutdown_events} shutdowns completed
            </div>
          </div>

          <div className="reports-stat-card">
            <div className="reports-stat-top">
              <span>Data Coverage & Freshness</span>
              <span className="reports-stat-icon" style={{ color: '#2563EB', borderColor: '#2563EB' }}>
                <BarChart3 size={16} />
              </span>
            </div>
            <div className="reports-stat-value" data-testid="kpi-coverage">
              {formatMetricOrUnavailable(report.coverage.data_coverage_percent, '%')}
            </div>
            <div className="reports-stat-sub">
              Fresh telemetry: {report.coverage.fresh_telemetry_devices}/{report.coverage.total_devices_in_scope} • Fresh activity:{' '}
              {report.coverage.fresh_activity_devices}/{report.coverage.total_devices_in_scope}
            </div>
          </div>
        </div>
      )}

      {/* Report Categories */}
      <div className="reports-categories-grid" role="tablist" aria-label="Report Categories">
        {REPORT_CATEGORIES.map((item) => {
          const locked = Boolean(item.requiresAdmin && !canViewAudit);
          const isSelected = category === item.category;
          return (
            <button
              key={item.category}
              type="button"
              role="tab"
              aria-selected={isSelected}
              disabled={locked}
              title={locked ? 'Restricted to SUPER_ADMIN and LAB_ADMIN roles' : item.description}
              className={`report-category-card ${isSelected ? 'report-category-card--active' : ''}`}
              onClick={() => handleSelectCategory(item.category)}
              data-testid={`category-${item.category}`}
            >
              <div className="report-category-card__top">
                <span className="report-category-card__title">{item.shortLabel}</span>
                {locked ? <Lock size={15} color="#D97706" /> : categoryIcon(item.category)}
              </div>
              <p className="report-category-card__desc">{item.description}</p>
              {locked && (
                <span className="report-category-card__lock">
                  <Lock size={11} /> Admin Only
                </span>
              )}
            </button>
          );
        })}
      </div>

      {/* Filters */}
      <div className="reports-filter-bar" data-testid="reports-filters">
        <div className="reports-filter-field">
          <label htmlFor="report-time-range">Reporting Period</label>
          <select
            id="report-time-range"
            value={timeRange}
            onChange={(e) => setTimeRange(e.target.value as ReportTimeRange)}
          >
            {TIME_RANGE_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>{opt.label}</option>
            ))}
          </select>
        </div>

        {timeRange === 'custom' && (
          <>
            <div className="reports-filter-field">
              <label htmlFor="report-start-date">Start Date</label>
              <input
                id="report-start-date"
                type="date"
                value={customStartDate}
                onChange={(e) => setCustomStartDate(e.target.value)}
              />
            </div>
            <div className="reports-filter-field">
              <label htmlFor="report-end-date">End Date</label>
              <input
                id="report-end-date"
                type="date"
                value={customEndDate}
                onChange={(e) => setCustomEndDate(e.target.value)}
              />
            </div>
          </>
        )}

        <div className="reports-filter-field">
          <label htmlFor="report-lab-filter">Laboratory</label>
          <select
            id="report-lab-filter"
            value={selectedLabId}
            onChange={(e) => handleLabChange(e.target.value)}
          >
            <option value="ALL">All Laboratories</option>
            {labs.map((lab) => (
              <option key={lab.lab_id} value={lab.lab_id}>{lab.name}</option>
            ))}
          </select>
        </div>

        <div className="reports-filter-field">
          <label htmlFor="report-device-filter">Workstation</label>
          <select
            id="report-device-filter"
            value={selectedDeviceId}
            onChange={(e) => setSelectedDeviceId(e.target.value)}
          >
            <option value="ALL">All Workstations</option>
            {availableDevicesForLab.map((device) => (
              <option key={device.device_id} value={device.device_id}>
                {device.pc_number} — {device.device_name}
              </option>
            ))}
          </select>
        </div>

        <div className="reports-filter-field">
          <label htmlFor="report-status-filter">Status Filter</label>
          <select
            id="report-status-filter"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
          >
            {statusOptionsForCategory(category).map((opt) => (
              <option key={opt.value} value={opt.value}>{opt.label}</option>
            ))}
          </select>
        </div>

        {category === 'ALERTS_INCIDENTS' && (
          <div className="reports-filter-field">
            <label htmlFor="report-severity-filter">Severity</label>
            <select
              id="report-severity-filter"
              value={severityFilter}
              onChange={(e) => setSeverityFilter(e.target.value)}
            >
              <option value="ALL">All Severities</option>
              <option value="CRITICAL">Critical</option>
              <option value="HIGH">High</option>
              <option value="WARNING">Warning</option>
              <option value="INFO">Info</option>
            </select>
          </div>
        )}

        <div className="reports-filter-field">
          <label htmlFor="report-granularity">Trend Granularity</label>
          <select
            id="report-granularity"
            value={granularity}
            onChange={(e) => setGranularity(e.target.value as ReportGranularity)}
          >
            {GRANULARITY_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>{opt.label}</option>
            ))}
          </select>
        </div>

        <div className="reports-filter-field">
          <label htmlFor="report-search-input">Search</label>
          <input
            id="report-search-input"
            type="search"
            placeholder="Filter displayed rows..."
            value={searchText}
            onChange={(e) => setSearchText(e.target.value)}
          />
        </div>
      </div>

      {metadataWarning && (
        <div className="reports-notes-box" role="status">
          <strong>Metadata Notice:</strong> {metadataWarning}
        </div>
      )}

      {validationError && (
        <div className="reports-notes-box" data-testid="reports-validation-error" role="alert">
          <strong>Filter Validation:</strong> {validationError}
        </div>
      )}

      {/* Tabs: Live Report View vs Workspace Snapshot History */}
      <div className="reports-tabs">
        <button
          type="button"
          className={`reports-tab ${activeTab === 'details' ? 'active' : ''}`}
          onClick={() => setActiveTab('details')}
        >
          <BarChart3 size={14} />
          {activeCategoryMeta.label}
        </button>
        <button
          type="button"
          className={`reports-tab ${activeTab === 'history' ? 'active' : ''}`}
          onClick={() => setActiveTab('history')}
        >
          <FileText size={14} />
          Generated Snapshots ({generatedReports.length})
        </button>
      </div>

      {activeTab === 'details' && (
        <>
          {loading && (
            <div className="reports-loading-skeleton" data-testid="reports-loading" aria-busy="true">
              <div className="skeleton-row" />
              <div className="skeleton-row" />
              <div className="skeleton-row" />
              <div className="skeleton-row" />
            </div>
          )}

          {!loading && error && (
            <div className="reports-error-state" data-testid="reports-error" role="alert">
              <AlertTriangle size={38} />
              <strong>Unable to load report data</strong>
              <p>{error}</p>
              <button type="button" onClick={() => void loadReport()}>
                <RefreshCw size={14} /> Retry
              </button>
            </div>
          )}

          {!loading && !error && report && (
            <>
              {/* Reporting Period, Timezone & Freshness Metadata */}
              <div className="reports-metadata-banner" data-testid="report-metadata-bar">
                <div>
                  <strong>Reporting Window:</strong>{' '}
                  {report.start_time ? formatDateTime(report.start_time) : 'All Available History'} –{' '}
                  {formatDateTime(report.end_time)}
                </div>
                <div>
                  <strong>Generated:</strong> {formatDateTime(report.generated_at)} ({clientTimezone}; Server{' '}
                  {report.timezone})
                </div>
                <div>
                  <strong>Scope:</strong> {report.applied_filters.lab_name ?? 'All Authorized Labs'}
                  {report.applied_filters.device_label ? ` • ${report.applied_filters.device_label}` : ''}
                </div>
              </div>

              {report.coverage.data_notes.length > 0 && (
                <div className="reports-notes-box" data-testid="report-data-notes">
                  <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                    <Info size={14} />
                    <strong>Data Freshness & Measurement Transparency</strong>
                  </div>
                  <ul>
                    {report.coverage.data_notes.map((note) => (
                      <li key={note}>{note}</li>
                    ))}
                  </ul>
                </div>
              )}

              {/* Charts */}
              <div className="reports-charts-grid">
                <div className="reports-chart-panel">
                  <h3>
                    {category === 'ENERGY_USAGE'
                      ? 'Estimated Energy Consumption Trend (kWh)'
                      : category === 'ALERTS_INCIDENTS'
                        ? 'Alerts & Incident Trend'
                        : category === 'ADMINISTRATIVE_AUDIT'
                          ? 'Audit Events Trend'
                          : 'Active vs. Idle Duration Trend (Hours)'}
                  </h3>
                  {!hasTrendData ? (
                    <div className="reports-chart-empty" data-testid="trend-chart-empty">
                      No time-series intervals recorded in this reporting window.
                    </div>
                  ) : category === 'ALERTS_INCIDENTS' || category === 'ADMINISTRATIVE_AUDIT' ? (
                    <div style={{ width: '100%', height: 220 }}>
                      <ResponsiveContainer width="100%" height={220}>
                        <BarChart data={report.trend_series}>
                          <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
                          <XAxis dataKey="label" tick={{ fill: '#64748B', fontSize: 11 }} />
                          <YAxis tick={{ fill: '#64748B', fontSize: 11 }} allowDecimals={false} />
                          <Tooltip contentStyle={{ background: '#FFFFFF', border: '1px solid #E2E8F0', borderRadius: 12, color: '#172033' }} />
                          <Bar
                            dataKey="primary_value"
                            name={category === 'ALERTS_INCIDENTS' ? 'Total Alerts' : 'Allowed Events'}
                            fill="#4338E8"
                            radius={[4, 4, 0, 0]}
                          />
                          <Bar
                            dataKey="secondary_value"
                            name={category === 'ALERTS_INCIDENTS' ? 'Critical Alerts' : 'Denied Events'}
                            fill="#DC2626"
                            radius={[4, 4, 0, 0]}
                          />
                        </BarChart>
                      </ResponsiveContainer>
                    </div>
                  ) : (
                    <div style={{ width: '100%', height: 220 }}>
                      <ResponsiveContainer width="100%" height={220}>
                        <LineChart data={report.trend_series}>
                          <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
                          <XAxis dataKey="label" tick={{ fill: '#64748B', fontSize: 11 }} />
                          <YAxis tick={{ fill: '#64748B', fontSize: 11 }} />
                          <Tooltip contentStyle={{ background: '#FFFFFF', border: '1px solid #E2E8F0', borderRadius: 12, color: '#172033' }} />
                          <Line
                            type="monotone"
                            dataKey="primary_value"
                            name={category === 'ENERGY_USAGE' ? 'Estimated kWh' : 'Active Hours'}
                            stroke="#0D9488"
                            strokeWidth={2}
                          />
                          {category !== 'ENERGY_USAGE' && (
                            <Line
                              type="monotone"
                              dataKey="secondary_value"
                              name="Idle Hours"
                              stroke="#D97706"
                              strokeWidth={2}
                            />
                          )}
                        </LineChart>
                      </ResponsiveContainer>
                    </div>
                  )}
                </div>

                <div className="reports-chart-panel">
                  <h3>Distribution Breakdown</h3>
                  {breakdownTotal === 0 ? (
                    <div className="reports-chart-empty" data-testid="breakdown-chart-empty">
                      No distribution items in current scope.
                    </div>
                  ) : (
                    <>
                      <div style={{ width: '100%', height: 185 }}>
                        <ResponsiveContainer width="100%" height={185}>
                          <PieChart>
                            <Pie
                              data={report.breakdown_series.filter((entry) => entry.value > 0)}
                              dataKey="value"
                              nameKey="name"
                              cx="50%"
                              cy="50%"
                              innerRadius={42}
                              outerRadius={70}
                              paddingAngle={2}
                              stroke="none"
                            >
                              {report.breakdown_series
                                .filter((entry) => entry.value > 0)
                                .map((entry) => (
                                  <Cell
                                    key={entry.name}
                                    fill={BREAKDOWN_COLORS[entry.tone] || '#4338E8'}
                                  />
                                ))}
                            </Pie>
                            <Tooltip contentStyle={{ background: '#FFFFFF', border: '1px solid #E2E8F0', borderRadius: 12, color: '#172033' }} />
                          </PieChart>
                        </ResponsiveContainer>
                      </div>
                      <div className="reports-breakdown-legend">
                        {report.breakdown_series.map((entry) => (
                          <span key={entry.name}>
                            <span
                              className="reports-breakdown-dot"
                              style={{ backgroundColor: BREAKDOWN_COLORS[entry.tone] || '#4338E8' }}
                            />
                            {entry.name}: <strong>{entry.value}</strong>
                          </span>
                        ))}
                      </div>
                    </>
                  )}
                </div>
              </div>

              {/* Detailed Table by Category */}
              <div className="reports-table-section" data-testid="reports-detail-section">
                <div className="reports-table-header">
                  <h2>{activeCategoryMeta.label} Details</h2>
                  <span className="reports-count">
                    {category === 'ENERGY_USAGE'
                      ? `${report.energy_rows.length} workstations`
                      : category === 'ALERTS_INCIDENTS'
                        ? `${report.alert_rows.length} alerts`
                        : category === 'ADMINISTRATIVE_AUDIT'
                          ? `${report.audit_rows.length} events`
                          : `${report.workstation_rows.length} workstations`}
                  </span>
                </div>

                {category === 'WORKSTATION_ACTIVITY' || category === 'IDLE_UTILIZATION' ? (
                  report.workstation_rows.length === 0 ? (
                    <div className="reports-empty-state" data-testid="reports-empty-table">
                      <Monitor size={40} />
                      <strong>No workstation records found</strong>
                      <p>Adjust your laboratory, workstation, status, or reporting period filters.</p>
                    </div>
                  ) : (
                    <div className="reports-table-wrap">
                      <table className="reports-table">
                        <thead>
                          <tr>
                            <th>Workstation</th>
                            <th>Lab</th>
                            <th>State</th>
                            <th>Decision</th>
                            <th>Utilization</th>
                            <th>Active / Idle</th>
                            <th>CPU / RAM / Disk</th>
                            <th>Freshness</th>
                            <th>Last Seen</th>
                          </tr>
                        </thead>
                        <tbody>
                          {report.workstation_rows.map((row) => (
                            <tr key={row.device_id}>
                              <td>
                                <strong>{row.pc_number}</strong>
                                <small>{row.device_name} ({row.device_id})</small>
                              </td>
                              <td>{row.lab_name}</td>
                              <td>
                                <span className={stateBadgeClass(row.current_state)}>
                                  {row.current_state}
                                </span>
                              </td>
                              <td>
                                <strong>{row.decision}</strong>
                                <small>{row.reason}</small>
                              </td>
                              <td>{formatMetricOrUnavailable(row.utilization_percent, '%')}</td>
                              <td>
                                {formatHoursFromSeconds(row.active_duration_seconds)} active
                                <small>{formatHoursFromSeconds(row.idle_duration_seconds)} idle</small>
                              </td>
                              <td>
                                {row.telemetry_fresh
                                  ? `${row.cpu_percent ?? 'N/A'}% / ${row.memory_percent ?? 'N/A'}% / ${row.disk_percent ?? 'N/A'}%`
                                  : 'Unavailable (Stale)'}
                              </td>
                              <td>
                                <span className={stateBadgeClass(row.data_status)}>{row.data_status}</span>
                              </td>
                              <td>{formatDateTime(row.last_seen_at)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )
                ) : null}

                {category === 'ENERGY_USAGE' ? (
                  report.energy_rows.length === 0 ? (
                    <div className="reports-empty-state" data-testid="reports-empty-table">
                      <Zap size={40} />
                      <strong>No energy usage records found</strong>
                      <p>No workstation telemetry or shutdown energy estimates match the selected filters.</p>
                    </div>
                  ) : (
                    <div className="reports-table-wrap">
                      <table className="reports-table">
                        <thead>
                          <tr>
                            <th>Workstation</th>
                            <th>Lab</th>
                            <th>Modeled Consumption</th>
                            <th>Estimated Cost</th>
                            <th>Potential Avoided</th>
                            <th>Shutdown Hours Saved</th>
                            <th>CO2 Avoided</th>
                            <th>Dispatched Shutdowns</th>
                            <th>Basis</th>
                          </tr>
                        </thead>
                        <tbody>
                          {report.energy_rows.map((row) => (
                            <tr key={row.device_id}>
                              <td>
                                <strong>{row.pc_number}</strong>
                                <small>{row.device_name}</small>
                              </td>
                              <td>{row.lab_name}</td>
                              <td>{row.energy_consumed_kwh.toFixed(3)} kWh</td>
                              <td>{formatCurrencyAmount(row.estimated_cost, report.summary.currency)}</td>
                              <td>{row.potential_energy_avoided_kwh.toFixed(3)} kWh</td>
                              <td>{row.saved_hours.toFixed(2)}h</td>
                              <td>{formatMetricOrUnavailable(row.co2_avoided_kg, ' kg')}</td>
                              <td>
                                {row.shutdown_commands_dispatched_count}
                                {row.simulated_events_count > 0 && (
                                  <small>{row.simulated_events_count} simulated excluded</small>
                                )}
                              </td>
                              <td>
                                <span className="reports-pill reports-pill--warn">{row.measurement_type}</span>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )
                ) : null}

                {category === 'ALERTS_INCIDENTS' ? (
                  report.alert_rows.length === 0 ? (
                    <div className="reports-empty-state" data-testid="reports-empty-table">
                      <AlertTriangle size={40} />
                      <strong>No alerts in this window</strong>
                      <p>No alerts or incidents matched your date range, lab, severity, or status filter.</p>
                    </div>
                  ) : (
                    <div className="reports-table-wrap">
                      <table className="reports-table">
                        <thead>
                          <tr>
                            <th>Title</th>
                            <th>Severity</th>
                            <th>Status</th>
                            <th>Category</th>
                            <th>Lab / Workstation</th>
                            <th>Source</th>
                            <th>Created</th>
                            <th>Resolved</th>
                          </tr>
                        </thead>
                        <tbody>
                          {report.alert_rows.map((row) => (
                            <tr key={row.alert_id}>
                              <td>
                                <strong>{row.title}</strong>
                                <small>{row.alert_id}</small>
                              </td>
                              <td>
                                <span className={stateBadgeClass(row.severity)}>{row.severity}</span>
                              </td>
                              <td>
                                <span className={stateBadgeClass(row.status)}>{row.status}</span>
                              </td>
                              <td>{row.category}</td>
                              <td>
                                {row.lab_name || 'Unscoped'}
                                <small>{row.pc_number || row.device_id || 'Lab-wide'}</small>
                              </td>
                              <td>{row.source}</td>
                              <td>{formatDateTime(row.created_at)}</td>
                              <td>{row.resolved_at ? formatDateTime(row.resolved_at) : 'Unresolved'}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )
                ) : null}

                {category === 'ADMINISTRATIVE_AUDIT' ? (
                  report.audit_rows.length === 0 ? (
                    <div className="reports-empty-state" data-testid="reports-empty-table">
                      <ShieldCheck size={40} />
                      <strong>No administrative audit records found</strong>
                      <p>No policy, schedule, override, or authorization events matched your filters.</p>
                    </div>
                  ) : (
                    <div className="reports-table-wrap">
                      <table className="reports-table">
                        <thead>
                          <tr>
                            <th>Timestamp</th>
                            <th>Administrator</th>
                            <th>Resource Type</th>
                            <th>Resource ID</th>
                            <th>Laboratory</th>
                            <th>Result</th>
                          </tr>
                        </thead>
                        <tbody>
                          {report.audit_rows.map((row) => (
                            <tr key={row.event_id}>
                              <td>{formatDateTime(row.recorded_at)}</td>
                              <td>
                                <strong>{row.admin_username || row.admin_id}</strong>
                                <small>{row.admin_role || 'Admin'}</small>
                              </td>
                              <td>{row.resource_type}</td>
                              <td>{row.resource_id}</td>
                              <td>{row.lab_name || row.resource_lab_id}</td>
                              <td>
                                <span className={stateBadgeClass(row.result)}>{row.result}</span>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )
                ) : null}
              </div>
            </>
          )}
        </>
      )}

      {activeTab === 'history' && (
        <div className="reports-table-section" data-testid="reports-history-section">
          <div className="reports-table-header">
            <h2>Generated Report Snapshots</h2>
            <span className="reports-count">{generatedReports.length} snapshots</span>
          </div>

          {generatedReports.length === 0 ? (
            <div className="reports-empty-state" data-testid="reports-empty-history">
              <FileText size={42} />
              <strong>No reports generated in this session yet</strong>
              <p>
                Generate a report snapshot or export CSV/PDF from the live report view to inspect and re-download exact point-in-time records.
              </p>
              <button type="button" onClick={() => setActiveTab('details')}>
                Back to Live Reports
              </button>
            </div>
          ) : (
            <div className="reports-table-wrap">
              <table className="reports-table">
                <thead>
                  <tr>
                    <th>Snapshot Name</th>
                    <th>Category</th>
                    <th>Laboratory Scope</th>
                    <th>Reporting Window</th>
                    <th>Captured At</th>
                    <th>Mode</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {generatedReports.map((entry) => (
                    <tr key={entry.id}>
                      <td>
                        <strong>{entry.name}</strong>
                        <small>{entry.id}</small>
                      </td>
                      <td>{entry.category.replaceAll('_', ' ')}</td>
                      <td>{entry.labLabel}</td>
                      <td>{entry.dateRangeLabel}</td>
                      <td>{formatDateTime(entry.generatedAt)}</td>
                      <td>{entry.exportType}</td>
                      <td>
                        <div className="reports-inline-actions">
                          <button
                            type="button"
                            className="reports-mini-btn"
                            onClick={() => setPreviewSnapshot(entry)}
                          >
                            <Eye size={12} /> View
                          </button>
                          <button
                            type="button"
                            className="reports-mini-btn"
                            onClick={() => handleExport(entry.snapshot, 'CSV', entry.name)}
                          >
                            <FileSpreadsheet size={12} /> CSV
                          </button>
                          <button
                            type="button"
                            className="reports-mini-btn"
                            onClick={() => handleExport(entry.snapshot, 'PDF', entry.name)}
                          >
                            <Download size={12} /> PDF
                          </button>
                          <button
                            type="button"
                            className="reports-mini-btn reports-mini-btn--danger"
                            onClick={() => handleDeleteSnapshot(entry.id)}
                            aria-label={`Delete ${entry.id}`}
                          >
                            <Trash2 size={12} />
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      <SnapshotPreviewModal
        snapshot={previewSnapshot}
        onClose={() => setPreviewSnapshot(null)}
        onExport={(r, fmt, name) => handleExport(r, fmt, name)}
      />
    </div>
  );
}
