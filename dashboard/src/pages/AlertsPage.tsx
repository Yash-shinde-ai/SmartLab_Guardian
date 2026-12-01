import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import {
  AlertTriangle,
  Bell,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Clock,
  Eye,
  Gauge,
  Info,
  MemoryStick,
  MonitorSmartphone,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  UserRound,
  X,
  Zap,
} from 'lucide-react';
import { ApiClient } from '../services/api';
import { useWebSocket } from '../hooks/useWebSocket';
import type { Alert, AlertCategory, AlertSeverity, AlertStatus, AlertSummary, Lab } from '../types/models';
import type { WSEvent } from '../types/events';

const categoryIcons: Record<string, ReactNode> = {
  Security: <ShieldAlert size={14} aria-hidden="true" />,
  Workstation: <MonitorSmartphone size={14} aria-hidden="true" />,
  'Resource Usage': <Gauge size={14} aria-hidden="true" />,
  Energy: <Zap size={14} aria-hidden="true" />,
  Presence: <UserRound size={14} aria-hidden="true" />,
  Policy: <ShieldCheck size={14} aria-hidden="true" />,
  System: <SlidersHorizontal size={14} aria-hidden="true" />,
  Schedule: <Clock size={14} aria-hidden="true" />,
};

const severityIcons: Record<string, ReactNode> = {
  CRITICAL: <ShieldAlert size={18} aria-hidden="true" />,
  HIGH: <AlertTriangle size={18} aria-hidden="true" />,
  WARNING: <AlertTriangle size={18} aria-hidden="true" />,
  MEDIUM: <MemoryStick size={18} aria-hidden="true" />,
  LOW: <Info size={18} aria-hidden="true" />,
  INFO: <Info size={18} aria-hidden="true" />,
};

function formatAlertTime(dateString: string): string {
  try {
    const d = new Date(dateString);
    if (isNaN(d.getTime())) return dateString;
    return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  } catch {
    return dateString;
  }
}

function formatAlertDate(dateString: string): string {
  try {
    const d = new Date(dateString);
    if (isNaN(d.getTime())) return dateString;
    return d.toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
  } catch {
    return dateString;
  }
}

function Badge({ children, className = '' }: { children: ReactNode; className?: string }) {
  return <span className={`alerts-badge ${className}`}>{children}</span>;
}

function SelectControl({
  value,
  options,
  onChange,
  ariaLabel,
}: {
  value: string;
  options: string[];
  onChange: (value: string) => void;
  ariaLabel: string;
}) {
  return (
    <label className="alerts-control-select">
      <select value={value} onChange={(e) => onChange(e.target.value)} aria-label={ariaLabel}>
        {options.map((opt) => (
          <option key={opt} value={opt}>
            {opt}
          </option>
        ))}
      </select>
      <ChevronDown size={14} aria-hidden="true" />
    </label>
  );
}

interface AlertRowProps {
  alert: Alert;
  onSelect: (alert: Alert) => void;
  onAcknowledge: (alert: Alert) => void;
  onResolve: (alert: Alert) => void;
  actionInProgress: string | null;
}

function AlertRow({ alert, onSelect, onAcknowledge, onResolve, actionInProgress }: AlertRowProps) {
  const isPending = actionInProgress === alert.alert_id;
  const severityClass = alert.severity.toLowerCase();
  const icon = severityIcons[alert.severity.toUpperCase()] || <Info size={18} aria-hidden="true" />;
  const catIcon = categoryIcons[alert.category] || <SlidersHorizontal size={14} aria-hidden="true" />;

  return (
    <article className={`alert-command-row alert-command-row--${severityClass}`} data-testid={`alert-row-${alert.alert_id}`}>
      <div className="alert-command-icon">{icon}</div>
      <div className="alert-command-body">
        <div className="alert-command-title">
          <div>
            <strong>{alert.title}</strong>
            <span className="alert-category">
              {catIcon} {alert.category}
            </span>
          </div>
          <time dateTime={alert.created_at}>{formatAlertTime(alert.created_at)}</time>
        </div>
        <div className="alert-context">
          <span>{alert.pc_number || alert.device_id || 'System Wide'}</span>
          <i />
          <span>{alert.lab_name || alert.lab_id || 'General'}</span>
        </div>
        <p>{alert.description}</p>
        <div className="alert-command-footer">
          <Badge className={`severity-${severityClass}`}>
            {icon}
            <span className="sr-only">Severity: </span>
            {alert.severity}
          </Badge>
          <Badge className={`status-${alert.status.toLowerCase()}`}>
            <i />
            <span className="sr-only">Status: </span>
            {alert.status}
          </Badge>
          <button
            type="button"
            onClick={() => onSelect(alert)}
            className="alert-action-view"
            aria-label={`View details for ${alert.title}`}
          >
            <Eye size={13} aria-hidden="true" /> View Details
          </button>
          {alert.status === 'OPEN' && (
            <button
              type="button"
              onClick={() => onAcknowledge(alert)}
              disabled={isPending}
              className="alert-action-ack"
              aria-label={`Acknowledge ${alert.title}`}
            >
              <Clock size={13} aria-hidden="true" />
              {isPending ? 'Updating...' : 'Acknowledge'}
            </button>
          )}
          {alert.status !== 'RESOLVED' && (
            <button
              type="button"
              onClick={() => onResolve(alert)}
              disabled={isPending}
              className="alert-action-resolve"
              aria-label={`Resolve ${alert.title}`}
            >
              <CheckCircle2 size={13} aria-hidden="true" />
              {isPending ? 'Resolving...' : 'Resolve'}
            </button>
          )}
        </div>
      </div>
    </article>
  );
}

interface AlertDrawerProps {
  alert: Alert;
  onClose: () => void;
  onAcknowledge: (alert: Alert) => void;
  onResolve: (alert: Alert) => void;
  actionInProgress: string | null;
}

function AlertDrawer({ alert, onClose, onAcknowledge, onResolve, actionInProgress }: AlertDrawerProps) {
  const isPending = actionInProgress === alert.alert_id;
  const severityClass = alert.severity.toLowerCase();

  return (
    <div className="alert-drawer-backdrop" onClick={onClose} role="dialog" aria-modal="true" aria-label="Alert Details">
      <aside className="alert-drawer" onClick={(e) => e.stopPropagation()}>
        <button type="button" className="alert-drawer-close" onClick={onClose} aria-label="Close details">
          <X size={18} aria-hidden="true" />
        </button>
        <div className="policy-eyebrow">Alert Investigation</div>
        <h2>{alert.title}</h2>
        <p className="alert-drawer-description">{alert.description}</p>
        <div className="drawer-badge-row">
          <Badge className={`severity-${severityClass}`}>{alert.severity}</Badge>
          <Badge className={`status-${alert.status.toLowerCase()}`}>
            <i />
            {alert.status}
          </Badge>
        </div>
        <div className="alert-detail-grid">
          <div>
            <span>Alert ID</span>
            <b>{alert.alert_id}</b>
          </div>
          <div>
            <span>Workstation</span>
            <b>{alert.pc_number || alert.device_id || 'System'}</b>
          </div>
          <div>
            <span>Laboratory</span>
            <b>{alert.lab_name || alert.lab_id || 'All'}</b>
          </div>
          <div>
            <span>Detected At</span>
            <b>{formatAlertDate(alert.created_at)}</b>
          </div>
          <div>
            <span>Category</span>
            <b>{alert.category}</b>
          </div>
          <div>
            <span>Detection Source</span>
            <b>{alert.source}</b>
          </div>
          {alert.acknowledged_by && (
            <div>
              <span>Acknowledged By</span>
              <b>
                {alert.acknowledged_by} ({alert.acknowledged_at ? formatAlertDate(alert.acknowledged_at) : ''})
              </b>
            </div>
          )}
          {alert.resolved_by && (
            <div>
              <span>Resolved By</span>
              <b>
                {alert.resolved_by} ({alert.resolved_at ? formatAlertDate(alert.resolved_at) : ''})
              </b>
            </div>
          )}
        </div>
        {(alert.ai_assessment || alert.aiAssessment) && (
          <div className="alert-assessment">
            <span>AI Assessment</span>
            <p>{alert.ai_assessment || alert.aiAssessment}</p>
            {(alert.system_decision || alert.systemDecision) && (
              <>
                <span>System Decision</span>
                <b>{alert.system_decision || alert.systemDecision}</b>
              </>
            )}
            <small>Authority: Security & Workstation Policy Engine</small>
          </div>
        )}
        <div className="alert-drawer-actions">
          {alert.status === 'OPEN' && (
            <button
              type="button"
              onClick={() => onAcknowledge(alert)}
              disabled={isPending}
              className="drawer-btn-ack"
            >
              <Clock size={14} aria-hidden="true" />
              {isPending ? 'Updating...' : 'Acknowledge Alert'}
            </button>
          )}
          {alert.status !== 'RESOLVED' && (
            <button
              type="button"
              onClick={() => onResolve(alert)}
              disabled={isPending}
              className="drawer-btn-resolve"
            >
              <CheckCircle2 size={14} aria-hidden="true" />
              {isPending ? 'Updating...' : 'Mark Resolved'}
            </button>
          )}
          <button type="button" onClick={onClose} className="drawer-btn-close">
            Dismiss Details
          </button>
        </div>
      </aside>
    </div>
  );
}

export default function AlertsPage() {
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [summary, setSummary] = useState<AlertSummary>({
    critical_count: 0,
    warning_count: 0,
    info_count: 0,
    unresolved_count: 0,
    total_count: 0,
  });
  const [labs, setLabs] = useState<Lab[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionInProgress, setActionInProgress] = useState<string | null>(null);
  const [lastSync, setLastSync] = useState<Date | null>(null);

  // Filters
  const [selectedLab, setSelectedLab] = useState('All Laboratories');
  const [selectedSeverity, setSelectedSeverity] = useState('All Severity');
  const [selectedStatus, setSelectedStatus] = useState('All Status');
  const [search, setSearch] = useState('');
  const [activeTab, setActiveTab] = useState('All');
  const [selectedAlert, setSelectedAlert] = useState<Alert | null>(null);

  // Pagination
  const [currentPage, setCurrentPage] = useState(1);
  const pageSize = 15;

  const loadAlerts = useCallback(async (isBackground = false) => {
    if (!isBackground) setLoading(true);
    setError(null);
    try {
      const [alertsRes, labsRes] = await Promise.all([
        ApiClient.getAlerts(),
        ApiClient.getLabs().catch(() => [] as Lab[]),
      ]);
      setAlerts(alertsRes.alerts);
      setSummary(alertsRes.summary);
      if (labsRes.length > 0) {
        setLabs(labsRes);
      }
      setLastSync(new Date());
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load laboratory alerts from server.');
    } finally {
      if (!isBackground) setLoading(false);
    }
  }, []);

  // Handle incoming real-time events
  const handleWSEvent = useCallback((event: WSEvent) => {
    if (event.type === 'alert.created' && event.data) {
      const newAlert = event.data as Alert;
      setAlerts((current) => {
        // Prevent duplicate events
        if (current.some((a) => a.alert_id === newAlert.alert_id)) {
          return current;
        }
        return [newAlert, ...current];
      });
      setSummary((prev) => {
        const isCritical = newAlert.severity.toUpperCase() === 'CRITICAL';
        const isWarning = ['WARNING', 'HIGH'].includes(newAlert.severity.toUpperCase());
        const isInfo = ['INFO', 'LOW'].includes(newAlert.severity.toUpperCase());
        return {
          ...prev,
          critical_count: isCritical ? prev.critical_count + 1 : prev.critical_count,
          warning_count: isWarning ? prev.warning_count + 1 : prev.warning_count,
          info_count: isInfo ? prev.info_count + 1 : prev.info_count,
          unresolved_count: prev.unresolved_count + 1,
          total_count: prev.total_count + 1,
        };
      });
      setLastSync(new Date());
    } else if (event.type === 'alert.updated' && event.data) {
      const updatedAlert = event.data as Alert;
      setAlerts((current) =>
        current.map((a) => (a.alert_id === updatedAlert.alert_id ? updatedAlert : a))
      );
      setSelectedAlert((current) =>
        current && current.alert_id === updatedAlert.alert_id ? updatedAlert : current
      );
      // Recalculate summary totals accurately
      setAlerts((freshAlerts) => {
        const openOrAck = freshAlerts.filter((a) => ['OPEN', 'ACKNOWLEDGED'].includes(a.status.toUpperCase()));
        setSummary({
          critical_count: openOrAck.filter((a) => a.severity.toUpperCase() === 'CRITICAL').length,
          warning_count: openOrAck.filter((a) => ['WARNING', 'HIGH'].includes(a.severity.toUpperCase())).length,
          info_count: openOrAck.filter((a) => ['INFO', 'LOW'].includes(a.severity.toUpperCase())).length,
          unresolved_count: openOrAck.length,
          total_count: freshAlerts.length,
        });
        return freshAlerts;
      });
      setLastSync(new Date());
    }
  }, []);

  const { connectionStatus } = useWebSocket(handleWSEvent);
  const prevConnectionStatus = useRef(connectionStatus);

  // Re-synchronize snapshot upon reconnect
  useEffect(() => {
    if (prevConnectionStatus.current !== 'LIVE' && connectionStatus === 'LIVE') {
      void loadAlerts(true);
    }
    prevConnectionStatus.current = connectionStatus;
  }, [connectionStatus, loadAlerts]);

  // Initial load
  useEffect(() => {
    void loadAlerts();
  }, [loadAlerts]);

  // Acknowledge handler
  const handleAcknowledge = async (alert: Alert) => {
    setActionError(null);
    setActionInProgress(alert.alert_id);
    try {
      const updated = await ApiClient.acknowledgeAlert(alert.alert_id);
      setAlerts((prev) => prev.map((a) => (a.alert_id === updated.alert_id ? updated : a)));
      if (selectedAlert?.alert_id === alert.alert_id) {
        setSelectedAlert(updated);
      }
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Failed to acknowledge alert.');
    } finally {
      setActionInProgress(null);
    }
  };

  // Resolve handler
  const handleResolve = async (alert: Alert) => {
    setActionError(null);
    setActionInProgress(alert.alert_id);
    try {
      const updated = await ApiClient.resolveAlert(alert.alert_id);
      setAlerts((prev) => prev.map((a) => (a.alert_id === updated.alert_id ? updated : a)));
      if (selectedAlert?.alert_id === alert.alert_id) {
        setSelectedAlert(updated);
      }
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Failed to resolve alert.');
    } finally {
      setActionInProgress(null);
    }
  };

  // Lab options for dropdown
  const labOptions = useMemo(() => {
    const list = ['All Laboratories'];
    labs.forEach((l) => {
      if (!list.includes(l.name)) list.push(l.name);
    });
    // Also include any lab names found in current alerts
    alerts.forEach((a) => {
      if (a.lab_name && !list.includes(a.lab_name)) list.push(a.lab_name);
    });
    return list;
  }, [labs, alerts]);

  // Filtered alerts
  const filteredAlerts = useMemo(() => {
    return alerts.filter((alert) => {
      const matchesSearch =
        !search ||
        `${alert.title} ${alert.description} ${alert.pc_number || ''} ${alert.device_id || ''} ${alert.lab_name || ''} ${alert.category}`
          .toLowerCase()
          .includes(search.toLowerCase());

      const matchesLab =
        selectedLab === 'All Laboratories' ||
        alert.lab_name === selectedLab ||
        alert.lab_id === selectedLab;

      const matchesSeverity =
        selectedSeverity === 'All Severity' ||
        alert.severity.toUpperCase() === selectedSeverity.toUpperCase();

      const matchesStatus =
        selectedStatus === 'All Status' ||
        alert.status.toUpperCase() === selectedStatus.toUpperCase();

      let matchesTab = true;
      if (activeTab === 'Critical') {
        matchesTab = alert.severity.toUpperCase() === 'CRITICAL';
      } else if (activeTab === 'Warning') {
        matchesTab = ['WARNING', 'HIGH'].includes(alert.severity.toUpperCase());
      } else if (activeTab === 'Info') {
        matchesTab = ['INFO', 'LOW'].includes(alert.severity.toUpperCase());
      } else if (activeTab === 'Resolved') {
        matchesTab = alert.status.toUpperCase() === 'RESOLVED';
      }

      return matchesSearch && matchesLab && matchesSeverity && matchesStatus && matchesTab;
    });
  }, [alerts, search, selectedLab, selectedSeverity, selectedStatus, activeTab]);

  // Paginated alerts
  const totalPages = Math.max(1, Math.ceil(filteredAlerts.length / pageSize));
  const paginatedAlerts = useMemo(() => {
    const start = (currentPage - 1) * pageSize;
    return filteredAlerts.slice(start, start + pageSize);
  }, [filteredAlerts, currentPage, pageSize]);

  return (
    <div className="alerts-command-page">
      {/* Header */}
      <div className="alerts-command-header">
        <div>
          <div className="policy-eyebrow">
            <span /> Real-Time Laboratory Alert Center
          </div>
          <h1>System Alerts</h1>
          <p>Real-time security incidents, workstation thresholds, and system health alerts.</p>
        </div>
        <div className="alerts-command-actions">
          {connectionStatus === 'LIVE' ? (
            <span className="alerts-live-state" aria-live="polite">
              <i aria-hidden="true" /> Live
            </span>
          ) : connectionStatus === 'CONNECTING' || connectionStatus === 'RECONNECTING' ? (
            <span className="alerts-live-state alerts-live-state--reconnecting" aria-live="polite">
              <i aria-hidden="true" /> Reconnecting...
            </span>
          ) : (
            <span className="alerts-live-state alerts-live-state--offline" aria-live="polite">
              <i aria-hidden="true" /> Disconnected
            </span>
          )}

          <button
            type="button"
            onClick={() => void loadAlerts()}
            disabled={loading}
            aria-label="Refresh alerts data"
          >
            <RefreshCw size={14} className={loading ? 'animate-spin' : ''} aria-hidden="true" />
            Refresh
          </button>
        </div>
      </div>

      {/* Disconnection / Stale Data Banner */}
      {connectionStatus !== 'LIVE' && (
        <div
          role="status"
          style={{
            margin: '14px 0',
            padding: '10px 16px',
            borderRadius: '8px',
            background: 'rgba(239, 68, 68, 0.15)',
            border: '1px solid rgba(239, 68, 68, 0.35)',
            color: '#fca5a5',
            fontSize: '12px',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            <AlertTriangle size={16} aria-hidden="true" />
            <span>
              Real-time WebSocket stream is {connectionStatus.toLowerCase()}. Showing snapshot from{' '}
              {lastSync ? formatAlertTime(lastSync.toISOString()) : 'cache'}.
            </span>
          </div>
          <button
            type="button"
            onClick={() => void loadAlerts()}
            style={{
              background: 'transparent',
              border: '1px solid #fca5a5',
              borderRadius: '4px',
              color: '#fca5a5',
              padding: '2px 8px',
              fontSize: '10px',
              cursor: 'pointer',
            }}
          >
            Retry Now
          </button>
        </div>
      )}

      {/* Operation error banner */}
      {actionError && (
        <div
          role="alert"
          style={{
            margin: '10px 0',
            padding: '10px 16px',
            borderRadius: '8px',
            background: 'rgba(220, 38, 38, 0.2)',
            border: '1px solid #ef4444',
            color: '#fecaca',
            fontSize: '12px',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
          }}
        >
          <span>{actionError}</span>
          <button
            type="button"
            onClick={() => setActionError(null)}
            style={{ background: 'transparent', border: 0, color: '#fecaca', cursor: 'pointer' }}
          >
            <X size={14} />
          </button>
        </div>
      )}

      {/* Filter Bar */}
      <div className="alerts-filter-bar">
        <SelectControl
          value={selectedLab}
          options={labOptions}
          onChange={(val) => {
            setSelectedLab(val);
            setCurrentPage(1);
          }}
          ariaLabel="Filter by laboratory"
        />
        <SelectControl
          value={selectedSeverity}
          options={['All Severity', 'CRITICAL', 'HIGH', 'MEDIUM', 'LOW']}
          onChange={(val) => {
            setSelectedSeverity(val);
            setCurrentPage(1);
          }}
          ariaLabel="Filter by severity"
        />
        <SelectControl
          value={selectedStatus}
          options={['All Status', 'OPEN', 'ACKNOWLEDGED', 'RESOLVED']}
          onChange={(val) => {
            setSelectedStatus(val);
            setCurrentPage(1);
          }}
          ariaLabel="Filter by status"
        />
        <div className="alerts-search-field">
          <Search size={15} aria-hidden="true" />
          <input
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setCurrentPage(1);
            }}
            placeholder="Search alerts by workstation, title, or lab..."
            aria-label="Search alerts"
          />
        </div>
      </div>

      {/* Summary Stat Grid */}
      <div className="alerts-stat-grid">
        <div className="alerts-stat-card alerts-stat-card--critical">
          <div>
            <span>Critical</span>
            <i aria-hidden="true">
              <ShieldAlert size={18} />
            </i>
          </div>
          <strong>{summary.critical_count}</strong>
          <small>Requires immediate attention</small>
        </div>
        <div className="alerts-stat-card alerts-stat-card--high">
          <div>
            <span>Warning</span>
            <i aria-hidden="true">
              <AlertTriangle size={18} />
            </i>
          </div>
          <strong>{summary.warning_count}</strong>
          <small>Monitoring required</small>
        </div>
        <div className="alerts-stat-card alerts-stat-card--low">
          <div>
            <span>Informational</span>
            <i aria-hidden="true">
              <Info size={18} />
            </i>
          </div>
          <strong>{summary.info_count}</strong>
          <small>Standard telemetry notices</small>
        </div>
        <div className="alerts-stat-card alerts-stat-card--medium">
          <div>
            <span>Unresolved</span>
            <i aria-hidden="true">
              <Bell size={18} />
            </i>
          </div>
          <strong>{summary.unresolved_count}</strong>
          <small>Open or investigating</small>
        </div>
        <div className="alerts-stat-card alerts-stat-card--resolved">
          <div>
            <span>Total Logged</span>
            <i aria-hidden="true">
              <CheckCircle2 size={18} />
            </i>
          </div>
          <strong>{summary.total_count}</strong>
          <small>
            {lastSync ? `Updated ${formatAlertTime(lastSync.toISOString())}` : 'Synchronizing...'}
          </small>
        </div>
      </div>

      {/* Content Area */}
      {loading ? (
        <div
          style={{
            padding: '60px 20px',
            textAlign: 'center',
            color: '#94a3b8',
            fontSize: '14px',
          }}
          role="status"
        >
          <RefreshCw size={24} className="animate-spin" style={{ margin: '0 auto 12px' }} />
          <p>Loading real-time laboratory alerts...</p>
        </div>
      ) : error ? (
        <div
          role="alert"
          style={{
            padding: '40px 20px',
            textAlign: 'center',
            background: 'rgba(239, 68, 68, 0.1)',
            border: '1px solid rgba(239, 68, 68, 0.25)',
            borderRadius: '12px',
            margin: '20px 0',
          }}
        >
          <AlertTriangle size={28} color="#f87171" style={{ margin: '0 auto 12px' }} />
          <h3 style={{ color: '#f87171', margin: '0 0 6px' }}>Failed to Load Alerts</h3>
          <p style={{ color: '#cbd5e1', fontSize: '13px', margin: '0 0 16px' }}>{error}</p>
          <button
            type="button"
            onClick={() => void loadAlerts()}
            style={{
              padding: '8px 16px',
              borderRadius: '6px',
              background: '#2563eb',
              color: '#fff',
              border: 0,
              fontSize: '12px',
              fontWeight: 700,
              cursor: 'pointer',
            }}
          >
            Retry Connection
          </button>
        </div>
      ) : (
        <section className="alerts-panel recent-alerts-panel" style={{ width: '100%' }}>
          <div className="alerts-panel-heading">
            <div>
              <h2>Active Alerts Feed</h2>
              <p>Real-time laboratory monitoring events</p>
            </div>
            <span>{filteredAlerts.length} events matching filter</span>
          </div>

          {/* Filter Tabs */}
          <div className="alert-tabs" role="tablist">
            {['All', 'Critical', 'Warning', 'Info', 'Resolved'].map((item) => (
              <button
                type="button"
                role="tab"
                aria-selected={activeTab === item}
                className={activeTab === item ? 'active' : ''}
                key={item}
                onClick={() => {
                  setActiveTab(item);
                  setCurrentPage(1);
                }}
              >
                {item}
              </button>
            ))}
          </div>

          {/* Alerts List */}
          {filteredAlerts.length === 0 ? (
            <div
              style={{
                padding: '48px 20px',
                textAlign: 'center',
                color: '#64748b',
                fontSize: '13px',
              }}
            >
              <CheckCircle2 size={32} style={{ margin: '0 auto 12px', opacity: 0.6 }} />
              <strong style={{ display: 'block', color: '#94a3b8', fontSize: '14px', marginBottom: '4px' }}>
                No alerts match the selected criteria.
              </strong>
              <span>Adjust your filters or search terms to inspect other laboratory events.</span>
            </div>
          ) : (
            <div className="alert-command-list">
              {paginatedAlerts.map((alert) => (
                <AlertRow
                  key={alert.alert_id}
                  alert={alert}
                  onSelect={setSelectedAlert}
                  onAcknowledge={handleAcknowledge}
                  onResolve={handleResolve}
                  actionInProgress={actionInProgress}
                />
              ))}
            </div>
          )}

          {/* Pagination */}
          {totalPages > 1 && (
            <div className="alerts-pagination">
              <span>
                Showing <b>{paginatedAlerts.length}</b> of <b>{filteredAlerts.length}</b> alerts
              </span>
              <div>
                <button
                  type="button"
                  onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
                  disabled={currentPage === 1}
                  aria-label="Previous page"
                >
                  <ChevronLeft size={15} />
                </button>
                {Array.from({ length: totalPages }, (_, i) => i + 1).map((page) => (
                  <button
                    type="button"
                    key={page}
                    className={page === currentPage ? 'active' : ''}
                    onClick={() => setCurrentPage(page)}
                  >
                    {page}
                  </button>
                ))}
                <button
                  type="button"
                  onClick={() => setCurrentPage((p) => Math.min(totalPages, p + 1))}
                  disabled={currentPage === totalPages}
                  aria-label="Next page"
                >
                  <ChevronRight size={15} />
                </button>
              </div>
            </div>
          )}
        </section>
      )}

      {/* Selected Alert Investigation Drawer */}
      {selectedAlert && (
        <AlertDrawer
          alert={selectedAlert}
          onClose={() => setSelectedAlert(null)}
          onAcknowledge={handleAcknowledge}
          onResolve={handleResolve}
          actionInProgress={actionInProgress}
        />
      )}
    </div>
  );
}
