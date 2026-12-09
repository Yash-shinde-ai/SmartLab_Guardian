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
import { sanitizeAlertDescription } from '../utils/alertSanitizer';
import type { Alert, AlertSummary, Lab } from '../types/models';
import type { WSEvent } from '../types/events';

const ALL_LABS = 'All Laboratories';
const ALL_SEVERITY = 'All Severity';
const ALL_STATUS = 'All Status';
const SEVERITY_OPTIONS = [ALL_SEVERITY, 'CRITICAL', 'HIGH', 'WARNING', 'MEDIUM', 'INFO', 'LOW'] as const;
const STATUS_OPTIONS = [ALL_STATUS, 'OPEN', 'ACKNOWLEDGED', 'RESOLVED'] as const;
const TAB_OPTIONS = ['All', 'Critical', 'Warning', 'Info', 'Resolved'] as const;
const PAGE_SIZE = 15;

const EMPTY_SUMMARY: AlertSummary = {
  critical_count: 0,
  warning_count: 0,
  info_count: 0,
  unresolved_count: 0,
  total_count: 0,
};

interface AlertFeedState {
  alerts: Alert[];
  summary: AlertSummary;
  filteredCount: number | null;
}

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
    if (Number.isNaN(d.getTime())) return dateString;
    return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  } catch {
    return dateString;
  }
}

function formatAlertDate(dateString: string): string {
  try {
    const d = new Date(dateString);
    if (Number.isNaN(d.getTime())) return dateString;
    return d.toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
  } catch {
    return dateString;
  }
}

function statusRank(status: string): number {
  switch (status.toUpperCase()) {
    case 'OPEN':
      return 1;
    case 'ACKNOWLEDGED':
    case 'INVESTIGATING':
      return 2;
    case 'RESOLVED':
    case 'DISMISSED':
      return 3;
    default:
      return 0;
  }
}

function isUnresolvedStatus(status: string): boolean {
  const upper = status.toUpperCase();
  return upper === 'OPEN' || upper === 'ACKNOWLEDGED' || upper === 'INVESTIGATING';
}

function severityBucket(severity: string): 'critical_count' | 'warning_count' | 'info_count' {
  const upper = severity.toUpperCase();
  if (upper === 'CRITICAL') return 'critical_count';
  if (upper === 'WARNING' || upper === 'HIGH' || upper === 'MEDIUM') return 'warning_count';
  return 'info_count';
}

function shouldAcceptIncomingAlert(existing: Alert | undefined, incoming: Alert): boolean {
  if (!existing) return true;
  const existingRank = statusRank(existing.status);
  const incomingRank = statusRank(incoming.status);
  if (incomingRank < existingRank) return false;
  if (incomingRank === existingRank) {
    if (existing.resolved_at && !incoming.resolved_at) return false;
    if (existing.acknowledged_at && !incoming.acknowledged_at) return false;
  }
  return true;
}

function compareAlertsDesc(a: Alert, b: Alert): number {
  const ta = Date.parse(a.created_at) || 0;
  const tb = Date.parse(b.created_at) || 0;
  if (tb !== ta) return tb - ta;
  return b.alert_id.localeCompare(a.alert_id);
}

function adjustSummaryForTransition(
  summary: AlertSummary,
  previous: Alert | undefined,
  next: Alert,
): AlertSummary {
  const nextSummary = { ...summary };
  if (!previous) {
    nextSummary.total_count += 1;
    if (isUnresolvedStatus(next.status)) {
      nextSummary.unresolved_count += 1;
      const bucket = severityBucket(next.severity);
      nextSummary[bucket] += 1;
    }
    return nextSummary;
  }

  const prevUnresolved = isUnresolvedStatus(previous.status);
  const nextUnresolved = isUnresolvedStatus(next.status);
  const prevBucket = severityBucket(previous.severity);
  const nextBucket = severityBucket(next.severity);

  if (prevUnresolved) {
    nextSummary.unresolved_count = Math.max(0, nextSummary.unresolved_count - 1);
    nextSummary[prevBucket] = Math.max(0, nextSummary[prevBucket] - 1);
  }
  if (nextUnresolved) {
    nextSummary.unresolved_count += 1;
    nextSummary[nextBucket] += 1;
  }
  return nextSummary;
}

function readInitialAlertQuery(): {
  labId: string;
  category: string | null;
  deviceId: string | null;
  alertId: string | null;
} {
  if (typeof window === 'undefined' || !window.location.search) {
    return { labId: ALL_LABS, category: null, deviceId: null, alertId: null };
  }
  const params = new URLSearchParams(window.location.search);
  return {
    labId: params.get('lab_id')?.trim() || ALL_LABS,
    category: params.get('category')?.trim() || null,
    deviceId: params.get('device_id')?.trim() || null,
    alertId: params.get('alert_id')?.trim() || null,
  };
}

function matchesClientFilters(
  alert: Alert,
  filters: {
    search: string;
    selectedLab: string;
    selectedSeverity: string;
    selectedStatus: string;
    activeTab: string;
    scopedCategory?: string | null;
    scopedDeviceId?: string | null;
  },
): boolean {
  if (filters.scopedCategory && alert.category !== filters.scopedCategory) {
    return false;
  }
  if (filters.scopedDeviceId && alert.device_id !== filters.scopedDeviceId) {
    return false;
  }
  const safeDescription = sanitizeAlertDescription(alert);
  const searchTerm = filters.search.trim().toLowerCase();
  const matchesSearch =
    !searchTerm ||
    `${alert.title} ${safeDescription} ${alert.pc_number || ''} ${alert.device_id || ''} ${alert.lab_name || ''} ${alert.category} ${alert.source}`
      .toLowerCase()
      .includes(searchTerm);

  const matchesLab =
    filters.selectedLab === ALL_LABS ||
    alert.lab_id === filters.selectedLab ||
    alert.lab_name === filters.selectedLab;

  const sevUpper = alert.severity.toUpperCase();
  const matchesSeverity =
    filters.selectedSeverity === ALL_SEVERITY ||
    sevUpper === filters.selectedSeverity.toUpperCase();

  const statusUpper = alert.status.toUpperCase();
  const matchesStatus =
    filters.selectedStatus === ALL_STATUS ||
    statusUpper === filters.selectedStatus.toUpperCase();

  let matchesTab = true;
  if (filters.activeTab === 'Critical') {
    matchesTab = sevUpper === 'CRITICAL';
  } else if (filters.activeTab === 'Warning') {
    matchesTab = sevUpper === 'WARNING' || sevUpper === 'HIGH' || sevUpper === 'MEDIUM';
  } else if (filters.activeTab === 'Info') {
    matchesTab = sevUpper === 'INFO' || sevUpper === 'LOW';
  } else if (filters.activeTab === 'Resolved') {
    matchesTab = statusUpper === 'RESOLVED';
  }

  return matchesSearch && matchesLab && matchesSeverity && matchesStatus && matchesTab;
}

function resolveTabServerSeverity(activeTab: string): string | undefined {
  if (activeTab === 'Critical') return 'CRITICAL';
  if (activeTab === 'Warning') return 'WARNING,HIGH,MEDIUM';
  if (activeTab === 'Info') return 'INFO,LOW';
  return undefined;
}

type SortMode = 'newest' | 'severity' | 'status';

function severityWeight(severity: string): number {
  switch (severity.toUpperCase()) {
    case 'CRITICAL':
      return 5;
    case 'HIGH':
      return 4;
    case 'WARNING':
      return 3;
    case 'MEDIUM':
      return 2;
    default:
      return 1;
  }
}

function getVisiblePageNumbers(current: number, total: number): Array<number | 'ellipsis-left' | 'ellipsis-right'> {
  if (total <= 7) {
    return Array.from({ length: total }, (_, i) => i + 1);
  }
  const pages: Array<number | 'ellipsis-left' | 'ellipsis-right'> = [1];
  const start = Math.max(2, current - 1);
  const end = Math.min(total - 1, current + 1);
  if (start > 2) pages.push('ellipsis-left');
  for (let p = start; p <= end; p += 1) pages.push(p);
  if (end < total - 1) pages.push('ellipsis-right');
  pages.push(total);
  return pages;
}

function canManageAlertsRole(role: string | null): boolean {
  return role === 'SUPER_ADMIN' || role === 'LAB_ADMIN';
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
  options: Array<string | { value: string; label: string }>;
  onChange: (value: string) => void;
  ariaLabel: string;
}) {
  return (
    <label className="alerts-control-select">
      <select value={value} onChange={(e) => onChange(e.target.value)} aria-label={ariaLabel}>
        {options.map((opt) => {
          const val = typeof opt === 'string' ? opt : opt.value;
          const label = typeof opt === 'string' ? opt : opt.label;
          return (
            <option key={val} value={val}>
              {label}
            </option>
          );
        })}
      </select>
      <ChevronDown size={14} aria-hidden="true" />
    </label>
  );
}

interface AlertRowProps {
  alert: Alert;
  canManage: boolean;
  onSelect: (alert: Alert) => void;
  onAcknowledge: (alert: Alert) => void;
  onResolve: (alert: Alert) => void;
  actionInProgress: string | null;
}

function AlertRow({
  alert,
  canManage,
  onSelect,
  onAcknowledge,
  onResolve,
  actionInProgress,
}: AlertRowProps) {
  const isPending = actionInProgress === alert.alert_id;
  const severityClass = alert.severity.toLowerCase();
  const displayDescription = sanitizeAlertDescription(alert);
  const icon = severityIcons[alert.severity.toUpperCase()] || <Info size={18} aria-hidden="true" />;
  const catIcon = categoryIcons[alert.category] || <SlidersHorizontal size={14} aria-hidden="true" />;

  return (
    <article
      className={`alert-command-row alert-command-row--${severityClass}`}
      data-testid={`alert-row-${alert.alert_id}`}
    >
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
          <span>{alert.lab_name || alert.lab_id || 'System Scope'}</span>
        </div>
        <p>{displayDescription}</p>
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
          {canManage && alert.status === 'OPEN' && (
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
          {canManage && alert.status !== 'RESOLVED' && (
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
  canManage: boolean;
  onClose: () => void;
  onAcknowledge: (alert: Alert) => void;
  onResolve: (alert: Alert) => void;
  actionInProgress: string | null;
}

function AlertDrawer({
  alert,
  canManage,
  onClose,
  onAcknowledge,
  onResolve,
  actionInProgress,
}: AlertDrawerProps) {
  const isPending = actionInProgress === alert.alert_id;
  const severityClass = alert.severity.toLowerCase();
  const displayDescription = sanitizeAlertDescription(alert);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onClose]);

  return (
    <div
      className="alert-drawer-backdrop"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-labelledby="alert-drawer-title"
    >
      <aside className="alert-drawer" onClick={(e) => e.stopPropagation()}>
        <button
          type="button"
          className="alert-drawer-close"
          onClick={onClose}
          aria-label="Close details"
        >
          <X size={18} aria-hidden="true" />
        </button>
        <div className="policy-eyebrow">Alert Investigation</div>
        <h2 id="alert-drawer-title">{alert.title}</h2>
        <p className="alert-drawer-description">{displayDescription}</p>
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
            <b>{alert.lab_name || alert.lab_id || 'System Scope'}</b>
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
                {alert.acknowledged_by} (
                {alert.acknowledged_at ? formatAlertDate(alert.acknowledged_at) : ''})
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
            <small>Authority: Security &amp; Workstation Policy Engine</small>
          </div>
        )}
        <div className="alert-drawer-actions">
          {canManage && alert.status === 'OPEN' && (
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
          {canManage && alert.status !== 'RESOLVED' && (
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
  const role = typeof ApiClient.getCurrentRole === 'function' ? ApiClient.getCurrentRole() : null;
  const canManage = canManageAlertsRole(role);
  const [initialQuery] = useState(readInitialAlertQuery);

  const [feed, setFeed] = useState<AlertFeedState>({
    alerts: [],
    summary: EMPTY_SUMMARY,
    filteredCount: null,
  });
  const [labs, setLabs] = useState<Lab[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionInProgress, setActionInProgress] = useState<string | null>(null);
  const [lastSync, setLastSync] = useState<Date | null>(null);

  // Filters
  const [selectedLab, setSelectedLab] = useState(initialQuery.labId);
  const [scopedCategory, setScopedCategory] = useState<string | null>(initialQuery.category);
  const [scopedDeviceId, setScopedDeviceId] = useState<string | null>(initialQuery.deviceId);
  const [selectedSeverity, setSelectedSeverity] = useState(ALL_SEVERITY);
  const [selectedStatus, setSelectedStatus] = useState(ALL_STATUS);
  const [search, setSearch] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [activeTab, setActiveTab] = useState<(typeof TAB_OPTIONS)[number]>('All');
  const [sortBy, setSortBy] = useState<SortMode>('newest');
  const [selectedAlert, setSelectedAlert] = useState<Alert | null>(null);
  const pendingAlertIdRef = useRef<string | null>(initialQuery.alertId);

  // Pagination
  const [currentPage, setCurrentPage] = useState(1);

  const requestSeqRef = useRef(0);
  const feedRef = useRef(feed);
  feedRef.current = feed;

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedSearch(search);
    }, 150);
    return () => window.clearTimeout(timer);
  }, [search]);

  const queryParams = useMemo(() => {
    const serverSeverity =
      selectedSeverity !== ALL_SEVERITY ? selectedSeverity : resolveTabServerSeverity(activeTab);
    const serverStatus =
      selectedStatus !== ALL_STATUS
        ? selectedStatus
        : activeTab === 'Resolved'
          ? 'RESOLVED'
          : undefined;
    return {
      lab_id: selectedLab !== ALL_LABS ? selectedLab : undefined,
      ...(scopedCategory ? { category: scopedCategory } : {}),
      ...(scopedDeviceId ? { device_id: scopedDeviceId } : {}),
      severity: serverSeverity,
      status: serverStatus,
      search: debouncedSearch.trim() || undefined,
      limit: PAGE_SIZE,
      offset: (currentPage - 1) * PAGE_SIZE,
    };
  }, [
    selectedLab,
    scopedCategory,
    scopedDeviceId,
    selectedSeverity,
    selectedStatus,
    activeTab,
    debouncedSearch,
    currentPage,
  ]);

  const loadAlerts = useCallback(
    async (isBackground = false) => {
      const requestSeq = ++requestSeqRef.current;
      if (!isBackground) {
        setLoading(true);
        setError(null);
      }

      try {
        const [alertsResult, labsResult] = await Promise.allSettled([
          ApiClient.getAlerts(queryParams),
          ApiClient.getLabs(),
        ]);

        if (requestSeq !== requestSeqRef.current) return;

        if (alertsResult.status === 'rejected') {
          throw alertsResult.reason;
        }

        const alertsRes = alertsResult.value;
        const sortedAlerts = [...alertsRes.alerts].sort(compareAlertsDesc);
        setFeed({
          alerts: sortedAlerts,
          summary: alertsRes.summary,
          filteredCount:
            typeof alertsRes.filtered_count === 'number' ? alertsRes.filtered_count : null,
        });
        setError(null);
        setLastSync(new Date());
        if (pendingAlertIdRef.current) {
          const targetId = pendingAlertIdRef.current;
          const matchedAlert = sortedAlerts.find((a) => a.alert_id === targetId);
          if (matchedAlert) {
            setSelectedAlert(matchedAlert);
            pendingAlertIdRef.current = null;
          } else {
            pendingAlertIdRef.current = null;
            void ApiClient.getAlerts({ limit: 500, offset: 0 })
              .then((fullRes) => {
                if (requestSeq !== requestSeqRef.current) return;
                const deepMatched = fullRes.alerts.find((a) => a.alert_id === targetId);
                if (deepMatched) setSelectedAlert(deepMatched);
              })
              .catch(() => {});
          }
        }

        if (labsResult.status === 'fulfilled') {
          setLabs(labsResult.value);
        } else {
          setActionError((prev) =>
            prev ?? 'Unable to refresh laboratory filter options. Alerts remain loaded.',
          );
        }
      } catch (err) {
        if (requestSeq !== requestSeqRef.current) return;
        const message =
          err instanceof Error ? err.message : 'Unable to load laboratory alerts from server.';
        if (isBackground && feedRef.current.alerts.length > 0) {
          setActionError(message);
        } else {
          setError(message);
        }
      } finally {
        if (!isBackground && requestSeq === requestSeqRef.current) {
          setLoading(false);
        }
      }
    },
    [queryParams],
  );

  // Sync on initial load and filter/page updates
  useEffect(() => {
    void loadAlerts(false);
  }, [loadAlerts]);

  const filterCriteria = useMemo(
    () => ({
      search,
      selectedLab,
      selectedSeverity,
      selectedStatus,
      activeTab,
      scopedCategory,
      scopedDeviceId,
    }),
    [search, selectedLab, selectedSeverity, selectedStatus, activeTab, scopedCategory, scopedDeviceId],
  );

  // Handle incoming real-time WebSocket alert events cleanly and idempotently
  const handleWSEvent = useCallback(
    (event: WSEvent) => {
      if (event.type === 'alert.created' && event.data) {
        const newAlert = event.data as Alert;

        setFeed((prev) => {
          const existingIdx = prev.alerts.findIndex((a) => a.alert_id === newAlert.alert_id);
          if (existingIdx !== -1) {
            const existing = prev.alerts[existingIdx];
            if (!shouldAcceptIncomingAlert(existing, newAlert)) {
              return prev;
            }
            const nextAlerts = [...prev.alerts];
            nextAlerts[existingIdx] = newAlert;
            nextAlerts.sort(compareAlertsDesc);
            return {
              alerts: nextAlerts,
              summary: adjustSummaryForTransition(prev.summary, existing, newAlert),
              filteredCount: prev.filteredCount,
            };
          }

          const matchedNewAlert = matchesClientFilters(newAlert, filterCriteria);
          const nextSummary = adjustSummaryForTransition(prev.summary, undefined, newAlert);
          const nextFilteredCount =
            prev.filteredCount !== null
              ? prev.filteredCount + (matchedNewAlert ? 1 : 0)
              : null;

          if (!matchedNewAlert || currentPage !== 1) {
            return {
              alerts: prev.alerts,
              summary: nextSummary,
              filteredCount: nextFilteredCount,
            };
          }

          const nextAlerts = [newAlert, ...prev.alerts].sort(compareAlertsDesc);
          return {
            alerts: nextAlerts,
            summary: nextSummary,
            filteredCount: nextFilteredCount,
          };
        });

        setLastSync(new Date());
      } else if (event.type === 'alert.updated' && event.data) {
        const updatedAlert = event.data as Alert;
        const foundInCurrentFeed = feedRef.current.alerts.some(
          (a) => a.alert_id === updatedAlert.alert_id,
        );

        setFeed((prev) => {
          const idx = prev.alerts.findIndex((a) => a.alert_id === updatedAlert.alert_id);
          if (idx === -1) {
            return prev;
          }
          const existing = prev.alerts[idx];
          if (!shouldAcceptIncomingAlert(existing, updatedAlert)) {
            return prev;
          }
          const nextAlerts = [...prev.alerts];
          nextAlerts[idx] = updatedAlert;
          nextAlerts.sort(compareAlertsDesc);
          return {
            alerts: nextAlerts,
            summary: adjustSummaryForTransition(prev.summary, existing, updatedAlert),
            filteredCount: prev.filteredCount,
          };
        });

        setSelectedAlert((current) => {
          if (!current || current.alert_id !== updatedAlert.alert_id) return current;
          return shouldAcceptIncomingAlert(current, updatedAlert) ? updatedAlert : current;
        });

        setLastSync(new Date());
        if (!foundInCurrentFeed) {
          void loadAlerts(true);
        }
      }
    },
    [filterCriteria, currentPage, loadAlerts],
  );

  const { connectionStatus } = useWebSocket(handleWSEvent);
  const prevConnectionStatus = useRef(connectionStatus);

  // Re-synchronize authoritative snapshot upon WebSocket reconnect
  useEffect(() => {
    if (prevConnectionStatus.current !== 'LIVE' && connectionStatus === 'LIVE') {
      void loadAlerts(true);
    }
    prevConnectionStatus.current = connectionStatus;
  }, [connectionStatus, loadAlerts]);

  const applyLocalMutation = useCallback((updated: Alert) => {
    setFeed((prev) => {
      const idx = prev.alerts.findIndex((a) => a.alert_id === updated.alert_id);
      if (idx === -1) return prev;
      const existing = prev.alerts[idx];
      if (!shouldAcceptIncomingAlert(existing, updated)) return prev;
      const nextAlerts = [...prev.alerts];
      nextAlerts[idx] = updated;
      return {
        alerts: nextAlerts,
        summary: adjustSummaryForTransition(prev.summary, existing, updated),
        filteredCount: prev.filteredCount,
      };
    });
    setSelectedAlert((current) =>
      current && current.alert_id === updated.alert_id && shouldAcceptIncomingAlert(current, updated)
        ? updated
        : current,
    );
  }, []);

  const handleAcknowledge = async (alert: Alert) => {
    if (!canManage) return;
    setActionError(null);
    setActionInProgress(alert.alert_id);
    try {
      const updated = await ApiClient.acknowledgeAlert(alert.alert_id);
      applyLocalMutation(updated);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Failed to acknowledge alert.');
      void loadAlerts(true);
    } finally {
      setActionInProgress(null);
    }
  };

  const handleResolve = async (alert: Alert) => {
    if (!canManage) return;
    setActionError(null);
    setActionInProgress(alert.alert_id);
    try {
      const updated = await ApiClient.resolveAlert(alert.alert_id);
      applyLocalMutation(updated);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Failed to resolve alert.');
      void loadAlerts(true);
    } finally {
      setActionInProgress(null);
    }
  };

  // Lab dropdown options (value = canonical lab_id, label = lab.name)
  const labOptions = useMemo(() => {
    const opts: Array<{ value: string; label: string }> = [{ value: ALL_LABS, label: ALL_LABS }];
    const seenValues = new Set<string>([ALL_LABS]);
    labs.forEach((lab) => {
      if (!seenValues.has(lab.lab_id)) {
        seenValues.add(lab.lab_id);
        opts.push({ value: lab.lab_id, label: lab.name });
      }
    });
    feed.alerts.forEach((alert) => {
      const val = alert.lab_id || alert.lab_name;
      const label = alert.lab_name || alert.lab_id;
      if (val && label && !seenValues.has(val)) {
        seenValues.add(val);
        opts.push({ value: val, label });
      }
    });
    return opts;
  }, [labs, feed.alerts]);

  // Client-side refinement handles immediate typing + mock responses
  const filteredAlerts = useMemo(() => {
    const list = feed.alerts.filter((alert) => matchesClientFilters(alert, filterCriteria));
    if (sortBy === 'newest') return list;
    return [...list].sort((a, b) => {
      if (sortBy === 'severity') {
        const diff = severityWeight(b.severity) - severityWeight(a.severity);
        return diff !== 0 ? diff : compareAlertsDesc(a, b);
      }
      const rankDiff = statusRank(a.status) - statusRank(b.status);
      return rankDiff !== 0 ? rankDiff : compareAlertsDesc(a, b);
    });
  }, [feed.alerts, filterCriteria, sortBy]);

  const usingServerPagination =
    feed.filteredCount !== null &&
    filteredAlerts.length === feed.alerts.length &&
    feed.alerts.length <= PAGE_SIZE;

  const totalMatching = usingServerPagination ? (feed.filteredCount ?? 0) : filteredAlerts.length;
  const totalPages = Math.max(1, Math.ceil(totalMatching / PAGE_SIZE));
  const effectivePage = Math.min(currentPage, totalPages);

  const paginatedAlerts = useMemo(() => {
    if (usingServerPagination) return filteredAlerts;
    const start = (effectivePage - 1) * PAGE_SIZE;
    return filteredAlerts.slice(start, start + PAGE_SIZE);
  }, [usingServerPagination, filteredAlerts, effectivePage]);

  const hasActiveFilters =
    selectedLab !== ALL_LABS ||
    scopedCategory !== null ||
    scopedDeviceId !== null ||
    selectedSeverity !== ALL_SEVERITY ||
    selectedStatus !== ALL_STATUS ||
    search.trim() !== '' ||
    activeTab !== 'All';

  const clearFilters = () => {
    setSelectedLab(ALL_LABS);
    setScopedCategory(null);
    setScopedDeviceId(null);
    pendingAlertIdRef.current = null;
    setSelectedSeverity(ALL_SEVERITY);
    setSelectedStatus(ALL_STATUS);
    setSearch('');
    setDebouncedSearch('');
    setActiveTab('All');
    setSortBy('newest');
    setCurrentPage(1);
  };

  return (
    <div className="alerts-command-page">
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
            onClick={() => void loadAlerts(false)}
            disabled={loading}
            aria-label="Refresh alerts data"
          >
            <RefreshCw size={14} className={loading ? 'animate-spin' : ''} aria-hidden="true" />
            Refresh
          </button>
        </div>
      </div>

      {!canManage && !loading && !error && (
        <div className="alerts-readonly-banner" role="status">
          <ShieldCheck size={16} aria-hidden="true" />
          <span>
            Read-only access ({role ?? 'unprivileged role'}): viewing scoped laboratory alerts
            only. Acknowledging or resolving alerts requires LAB_ADMIN or SUPER_ADMIN.
          </span>
        </div>
      )}

      {connectionStatus !== 'LIVE' && (
        <div
          role="status"
          style={{
            margin: '14px 0',
            padding: '10px 16px',
            borderRadius: '8px',
            background: '#FEE2E2',
            border: '1px solid rgba(220, 38, 38, 0.3)',
            color: '#DC2626',
            fontSize: '12px',
            display: 'flex',
            flexWrap: 'wrap',
            gap: '10px',
            alignItems: 'center',
            justifyContent: 'space-between',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            <AlertTriangle size={16} aria-hidden="true" />
            <span>
              Real-time WebSocket stream is {connectionStatus.toLowerCase()}. Showing snapshot from{' '}
              {lastSync ? formatAlertTime(lastSync.toISOString()) : 'initial load'}.
            </span>
          </div>
          <button
            type="button"
            onClick={() => void loadAlerts(false)}
            style={{
              background: '#FFFFFF',
              border: '1px solid rgba(220, 38, 38, 0.35)',
              borderRadius: '4px',
              color: '#DC2626',
              padding: '2px 8px',
              fontSize: '10px',
              cursor: 'pointer',
            }}
          >
            Retry Now
          </button>
        </div>
      )}

      {actionError && (
        <div
          role="alert"
          style={{
            margin: '10px 0',
            padding: '10px 16px',
            borderRadius: '8px',
            background: '#FEE2E2',
            border: '1px solid #DC2626',
            color: '#991B1B',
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
            aria-label="Dismiss error"
            style={{ background: 'transparent', border: 0, color: '#DC2626', cursor: 'pointer' }}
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
          options={[...SEVERITY_OPTIONS]}
          onChange={(val) => {
            setSelectedSeverity(val);
            setCurrentPage(1);
          }}
          ariaLabel="Filter by severity"
        />
        <SelectControl
          value={selectedStatus}
          options={[...STATUS_OPTIONS]}
          onChange={(val) => {
            setSelectedStatus(val);
            setCurrentPage(1);
          }}
          ariaLabel="Filter by status"
        />
        <SelectControl
          value={sortBy}
          options={[
            { value: 'newest', label: 'Sort: Newest' },
            { value: 'severity', label: 'Sort: Severity' },
            { value: 'status', label: 'Sort: Status' },
          ]}
          onChange={(val) => setSortBy(val as SortMode)}
          ariaLabel="Sort alerts"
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
        {hasActiveFilters && (
          <button type="button" className="alerts-clear-filters" onClick={clearFilters}>
            <X size={13} aria-hidden="true" /> Clear Filters
          </button>
        )}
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
          <strong>{feed.summary.critical_count}</strong>
          <small>Requires immediate attention</small>
        </div>
        <div className="alerts-stat-card alerts-stat-card--high">
          <div>
            <span>Warning</span>
            <i aria-hidden="true">
              <AlertTriangle size={18} />
            </i>
          </div>
          <strong>{feed.summary.warning_count}</strong>
          <small>Monitoring required</small>
        </div>
        <div className="alerts-stat-card alerts-stat-card--low">
          <div>
            <span>Informational</span>
            <i aria-hidden="true">
              <Info size={18} />
            </i>
          </div>
          <strong>{feed.summary.info_count}</strong>
          <small>Standard telemetry notices</small>
        </div>
        <div className="alerts-stat-card alerts-stat-card--medium">
          <div>
            <span>Unresolved</span>
            <i aria-hidden="true">
              <Bell size={18} />
            </i>
          </div>
          <strong>{feed.summary.unresolved_count}</strong>
          <small>Open or acknowledged</small>
        </div>
        <div className="alerts-stat-card alerts-stat-card--resolved">
          <div>
            <span>Total Logged</span>
            <i aria-hidden="true">
              <CheckCircle2 size={18} />
            </i>
          </div>
          <strong>{feed.summary.total_count}</strong>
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
            background: '#FEE2E2',
            border: '1px solid rgba(220, 38, 38, 0.28)',
            borderRadius: '12px',
            margin: '20px 0',
          }}
        >
          <AlertTriangle size={28} color="#DC2626" style={{ margin: '0 auto 12px' }} />
          <h3 style={{ color: '#DC2626', margin: '0 0 6px' }}>Failed to Load Alerts</h3>
          <p style={{ color: '#64748B', fontSize: '13px', margin: '0 0 16px' }}>{error}</p>
          <button
            type="button"
            onClick={() => void loadAlerts(false)}
            style={{
              padding: '8px 16px',
              borderRadius: '6px',
              background: '#4338E8',
              color: '#FFFFFF',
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
            <span>{totalMatching} events matching filter</span>
          </div>

          <div className="alert-tabs" role="tablist">
            {TAB_OPTIONS.map((item) => (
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

          {paginatedAlerts.length === 0 ? (
            <div
              style={{
                padding: '48px 20px',
                textAlign: 'center',
                color: '#64748B',
                fontSize: '13px',
              }}
            >
              <CheckCircle2 size={32} style={{ margin: '0 auto 12px', opacity: 0.6 }} />
              <strong
                style={{ display: 'block', color: '#172033', fontSize: '14px', marginBottom: '4px' }}
              >
                {feed.summary.total_count === 0 && !hasActiveFilters
                  ? 'No laboratory alerts recorded.'
                  : 'No alerts match the selected criteria.'}
              </strong>
              <span>
                {feed.summary.total_count === 0 && !hasActiveFilters
                  ? 'All monitored workstations and security checks in your scope are clear.'
                  : 'Adjust your filters or search terms to inspect other laboratory events.'}
              </span>
            </div>
          ) : (
            <div className="alert-command-list">
              {paginatedAlerts.map((alert) => (
                <AlertRow
                  key={alert.alert_id}
                  alert={alert}
                  canManage={canManage}
                  onSelect={setSelectedAlert}
                  onAcknowledge={handleAcknowledge}
                  onResolve={handleResolve}
                  actionInProgress={actionInProgress}
                />
              ))}
            </div>
          )}

          {totalPages > 1 && (
            <div className="alerts-pagination">
              <span>
                Showing <b>{paginatedAlerts.length}</b> of <b>{totalMatching}</b> alerts (page{' '}
                <b>{effectivePage}</b> of <b>{totalPages}</b>)
              </span>
              <div>
                <button
                  type="button"
                  onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
                  disabled={effectivePage === 1}
                  aria-label="Previous page"
                >
                  <ChevronLeft size={15} />
                </button>
                {getVisiblePageNumbers(effectivePage, totalPages).map((entry) =>
                  typeof entry === 'number' ? (
                    <button
                      type="button"
                      key={entry}
                      className={entry === effectivePage ? 'active' : ''}
                      onClick={() => setCurrentPage(entry)}
                    >
                      {entry}
                    </button>
                  ) : (
                    <span key={entry} style={{ padding: '0 4px', alignSelf: 'center' }} aria-hidden="true">
                      …
                    </span>
                  ),
                )}
                <button
                  type="button"
                  onClick={() => setCurrentPage((p) => Math.min(totalPages, p + 1))}
                  disabled={effectivePage === totalPages}
                  aria-label="Next page"
                >
                  <ChevronRight size={15} />
                </button>
              </div>
            </div>
          )}
        </section>
      )}

      {selectedAlert && (
        <AlertDrawer
          alert={selectedAlert}
          canManage={canManage}
          onClose={() => setSelectedAlert(null)}
          onAcknowledge={handleAcknowledge}
          onResolve={handleResolve}
          actionInProgress={actionInProgress}
        />
      )}
    </div>
  );
}
