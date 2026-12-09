import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import {
  AlertTriangle,
  CalendarClock,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Clock,
  ExternalLink,
  Eye,
  Info,
  Loader2,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  UserCheck,
  X,
} from 'lucide-react';
import { ApiClient } from '../services/api';
import {
  canAccessAlertsFeed,
  canListLabsAndDevices,
  canListSchedules,
  canViewWindowsUsernames,
  hasActivityReportAccess,
} from '../utils/roles';
import {
  buildActivityAlertLink,
  formatScheduleCadence,
  formatScheduleTime,
  getScheduleBatchLabel,
  getScheduleSubjectLabel,
  resolveTimeWindow,
  type TimeRangePreset,
} from '../utils/scheduleAttribution';
import type {
  ActivityReportItem,
  ActivityReportQueryParams,
  Alert,
  DashboardDevice,
  Lab,
  LabSchedule,
} from '../types/models';

const PAGE_SIZE = 25;
const ALL_VALUE = 'ALL';

type ScheduleFilterMode = 'ALL' | 'SCHEDULED' | 'UNSCHEDULED';

const EVENT_TYPE_OPTIONS = [
  { value: ALL_VALUE, label: 'All Event Types' },
  { value: 'APP_VIOLATION', label: 'Restricted App (APP_VIOLATION)' },
  { value: 'RESTRICTED_APPLICATION', label: 'Restricted Application (Policy)' },
  { value: 'RESTRICTED_WEBSITE', label: 'Restricted Website Violation' },
  { value: 'CONCURRENT_LOGON', label: 'Concurrent Logon Alert' },
  { value: 'AGENT_TAMPER', label: 'Agent Tamper Alert' },
  { value: 'USER_LOGON', label: 'Windows Logon' },
  { value: 'USER_LOGOFF', label: 'Windows Logoff' },
  { value: 'APPLICATION_SESSION', label: 'Application Session (APPLICATION_SESSION)' },
] as const;

const SCHEDULE_MODE_OPTIONS: Array<{ value: ScheduleFilterMode; label: string }> = [
  { value: 'ALL', label: 'All Activity (Scheduled + General)' },
  { value: 'SCHEDULED', label: 'Scheduled Practical Only' },
  { value: 'UNSCHEDULED', label: 'Unscheduled / General Mode Only' },
];

const TIME_RANGE_OPTIONS: Array<{ value: TimeRangePreset; label: string }> = [
  { value: 'ALL', label: 'All Recorded (30d retention)' },
  { value: 'TODAY', label: 'Today' },
  { value: '24H', label: 'Last 24 Hours' },
  { value: '7D', label: 'Last 7 Days' },
  { value: '30D', label: 'Last 30 Days' },
  { value: 'CUSTOM', label: 'Custom Date & Time' },
];

function readInitialFilters(search: string) {
  if (!search) {
    return {
      labId: ALL_VALUE,
      deviceId: ALL_VALUE,
      scheduleId: ALL_VALUE,
      subjectRef: ALL_VALUE,
      batchRef: ALL_VALUE,
    };
  }
  const params = new URLSearchParams(search);
  return {
    labId: params.get('lab_id')?.trim() || ALL_VALUE,
    deviceId: params.get('device_id')?.trim() || ALL_VALUE,
    scheduleId: params.get('schedule_id')?.trim() || ALL_VALUE,
    subjectRef: params.get('subject_ref')?.trim() || ALL_VALUE,
    batchRef: params.get('batch_ref')?.trim() || ALL_VALUE,
  };
}

function formatDateTime(raw: string | null | undefined): string {
  if (!raw) return '—';
  const parsed = new Date(raw);
  if (Number.isNaN(parsed.getTime())) return raw;
  return parsed.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

function formatEventTypeLabel(eventType: string): string {
  if (eventType === 'APP_VIOLATION') return 'Restricted App';
  if (eventType === 'RESTRICTED_APPLICATION') return 'Restricted Application';
  if (eventType === 'RESTRICTED_WEBSITE') return 'Restricted Website';
  if (eventType === 'CONCURRENT_LOGON') return 'Concurrent Logon';
  if (eventType === 'AGENT_TAMPER') return 'Agent Tamper';
  if (eventType === 'USER_LOGON') return 'Windows Sign-In';
  if (eventType === 'USER_LOGOFF') return 'Windows Sign-Out';
  if (eventType === 'APPLICATION_SESSION') return 'Application Session';
  return eventType;
}

function severityBadgeClass(severity: string | null | undefined): string {
  const upper = (severity || 'INFO').toUpperCase();
  if (upper === 'CRITICAL' || upper === 'HIGH') {
    return 'policy-badge policy-badge--archived';
  }
  if (upper === 'WARNING' || upper === 'MEDIUM') {
    return 'policy-badge policy-badge--scheduled';
  }
  return 'policy-badge policy-badge--authoritative';
}

function alertStatusBadgeClass(status: string): string {
  const upper = status.toUpperCase();
  if (upper === 'RESOLVED' || upper === 'DISMISSED') {
    return 'policy-badge policy-badge--active';
  }
  if (upper === 'ACKNOWLEDGED' || upper === 'INVESTIGATING') {
    return 'policy-badge policy-badge--authoritative';
  }
  return 'policy-badge policy-badge--scheduled';
}

function alertStatusLabel(status: string): string {
  switch (status.toUpperCase()) {
    case 'OPEN':
      return 'Open';
    case 'ACKNOWLEDGED':
      return 'Acknowledged';
    case 'INVESTIGATING':
      return 'Investigating';
    case 'RESOLVED':
      return 'Resolved';
    case 'DISMISSED':
      return 'Dismissed';
    default:
      return status;
  }
}

export default function SecurityActivityPage() {
  const role = typeof ApiClient.getCurrentRole === 'function' ? ApiClient.getCurrentRole() : null;
  const canView = hasActivityReportAccess(role);
  const canViewUsernames = canViewWindowsUsernames(role);
  const canFetchLabs = canListLabsAndDevices(role);
  const canFetchSchedules = canListSchedules(role);
  const canFetchAlerts = canAccessAlertsFeed(role);

  const location = useLocation();
  const initialQuery = useMemo(() => readInitialFilters(location.search), [location.search]);

  const [items, setItems] = useState<ActivityReportItem[]>([]);
  const [backendTotal, setBackendTotal] = useState(0);
  const [labs, setLabs] = useState<Lab[]>([]);
  const [devices, setDevices] = useState<DashboardDevice[]>([]);
  const [schedules, setSchedules] = useState<LabSchedule[]>([]);
  const [securityAlertsById, setSecurityAlertsById] = useState<Record<string, Alert>>({});

  const [loading, setLoading] = useState(canView);
  const [refreshing, setRefreshing] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [partialWarnings, setPartialWarnings] = useState<string[]>([]);

  // Filters
  const [selectedLab, setSelectedLab] = useState<string>(initialQuery.labId);
  const [selectedDevice, setSelectedDevice] = useState<string>(initialQuery.deviceId);
  const [selectedScheduleMode, setSelectedScheduleMode] = useState<ScheduleFilterMode>('ALL');
  const [selectedScheduleId, setSelectedScheduleId] = useState<string>(initialQuery.scheduleId);
  const [selectedBatchRef, setSelectedBatchRef] = useState<string>(initialQuery.batchRef);
  const [selectedSubjectRef, setSelectedSubjectRef] = useState<string>(initialQuery.subjectRef);
  const [selectedEventType, setSelectedEventType] = useState<string>(ALL_VALUE);
  const [timeRange, setTimeRange] = useState<TimeRangePreset>('ALL');
  const [customStartLocal, setCustomStartLocal] = useState('');
  const [customEndLocal, setCustomEndLocal] = useState('');
  const [filterValidationError, setFilterValidationError] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const [selectedActivity, setSelectedActivity] = useState<ActivityReportItem | null>(null);

  const requestSeqRef = useRef(0);

  const loadData = useCallback(
    async (isBackground = false) => {
      if (!canView) {
        setLoading(false);
        return;
      }

      const resolvedTimeWindow = resolveTimeWindow(timeRange, customStartLocal, customEndLocal);
      if (resolvedTimeWindow.error) {
        setFilterValidationError(resolvedTimeWindow.error);
        return;
      }
      setFilterValidationError(null);

      const seq = ++requestSeqRef.current;
      if (isBackground) {
        setRefreshing(true);
      } else {
        setLoading(true);
      }
      setLoadError(null);
      setPartialWarnings([]);

      const queryParams: ActivityReportQueryParams = {
        lab_id: selectedLab !== ALL_VALUE ? selectedLab : undefined,
        device_id: selectedDevice !== ALL_VALUE ? selectedDevice : undefined,
        schedule_id: selectedScheduleId !== ALL_VALUE ? selectedScheduleId : undefined,
        subject_ref: selectedSubjectRef !== ALL_VALUE ? selectedSubjectRef : undefined,
        batch_ref: selectedBatchRef !== ALL_VALUE ? selectedBatchRef : undefined,
        event_type: selectedEventType !== ALL_VALUE ? selectedEventType : undefined,
        scheduled:
          selectedScheduleMode === 'ALL' ? undefined : selectedScheduleMode === 'SCHEDULED',
        start_time: resolvedTimeWindow.start_time,
        end_time: resolvedTimeWindow.end_time,
        limit: PAGE_SIZE,
        offset: (page - 1) * PAGE_SIZE,
      };

      try {
        const [reportsRes, labsRes, devicesRes, alertsRes] = await Promise.allSettled([
          ApiClient.getActivityReports(queryParams),
          canFetchLabs && typeof ApiClient.getLabs === 'function'
            ? ApiClient.getLabs()
            : Promise.resolve([] as Lab[]),
          canFetchLabs && typeof ApiClient.getDevices === 'function'
            ? ApiClient.getDevices()
            : Promise.resolve([] as DashboardDevice[]),
          canFetchAlerts && typeof ApiClient.getAlerts === 'function'
            ? ApiClient.getAlerts({
                category: 'Security',
                lab_id: selectedLab !== ALL_VALUE ? selectedLab : undefined,
                device_id: selectedDevice !== ALL_VALUE ? selectedDevice : undefined,
                limit: 100,
              })
            : Promise.resolve(null),
        ]);

        if (seq !== requestSeqRef.current) return;

        if (reportsRes.status === 'rejected') {
          throw reportsRes.reason;
        }

        const reportItems = Array.isArray(reportsRes.value?.items) ? reportsRes.value.items : [];
        const reportTotal =
          typeof reportsRes.value?.total === 'number' ? reportsRes.value.total : reportItems.length;
        setItems(reportItems);
        setBackendTotal(reportTotal);

        const warnings: string[] = [];
        let resolvedLabs: Lab[] = [];
        if (labsRes.status === 'fulfilled' && Array.isArray(labsRes.value)) {
          resolvedLabs = labsRes.value;
          setLabs(resolvedLabs);
        } else if (canFetchLabs) {
          warnings.push('laboratory names unavailable');
        }

        if (devicesRes.status === 'fulfilled' && Array.isArray(devicesRes.value)) {
          setDevices(devicesRes.value.filter((d) => d.device_id !== 'WEB_DASHBOARD'));
        } else if (canFetchLabs) {
          warnings.push('workstation names unavailable');
        }

        if (alertsRes.status === 'fulfilled' && alertsRes.value && Array.isArray(alertsRes.value.alerts)) {
          const byId: Record<string, Alert> = {};
          alertsRes.value.alerts.forEach((a) => {
            byId[a.alert_id] = a;
          });
          setSecurityAlertsById(byId);
        } else {
          setSecurityAlertsById({});
          if (canFetchAlerts && alertsRes.status === 'rejected') {
            warnings.push('related alert statuses unavailable');
          }
        }

        if (canFetchSchedules && typeof ApiClient.getSchedules === 'function') {
          const targetLabIds =
            selectedLab !== ALL_VALUE
              ? [selectedLab]
              : resolvedLabs.length > 0
                ? resolvedLabs.map((l) => l.lab_id)
                : Array.from(
                    new Set(
                      reportItems
                        .map((i) => i.lab_id)
                        .filter((id): id is string => Boolean(id)),
                    ),
                  );

          if (targetLabIds.length > 0) {
            const scheduleResults = await Promise.allSettled(
              targetLabIds.map((id) => ApiClient.getSchedules(id)),
            );
            if (seq !== requestSeqRef.current) return;
            const collected: LabSchedule[] = [];
            let failedCount = 0;
            scheduleResults.forEach((res) => {
              if (res.status === 'fulfilled') {
                collected.push(...res.value);
              } else {
                failedCount += 1;
              }
            });
            setSchedules(collected);
            if (failedCount > 0) {
              warnings.push('practical schedule metadata partially unavailable');
            }
          } else {
            setSchedules([]);
          }
        } else {
          setSchedules([]);
        }

        setPartialWarnings(warnings);
      } catch (err) {
        if (seq !== requestSeqRef.current) return;
        setLoadError(err instanceof Error ? err.message : 'Unable to load activity reports.');
      } finally {
        if (seq === requestSeqRef.current) {
          setLoading(false);
          setRefreshing(false);
        }
      }
    },
    [
      canFetchAlerts,
      canFetchLabs,
      canFetchSchedules,
      canView,
      customEndLocal,
      customStartLocal,
      page,
      selectedBatchRef,
      selectedDevice,
      selectedEventType,
      selectedLab,
      selectedScheduleId,
      selectedScheduleMode,
      selectedSubjectRef,
      timeRange,
    ],
  );

  useEffect(() => {
    void loadData(false);
  }, [loadData]);

  useEffect(() => {
    if (!selectedActivity) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setSelectedActivity(null);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [selectedActivity]);

  const labMap = useMemo(() => {
    const map: Record<string, string> = {};
    labs.forEach((lab) => {
      map[lab.lab_id] = lab.name;
    });
    return map;
  }, [labs]);

  const deviceMap = useMemo(() => {
    const map: Record<string, DashboardDevice> = {};
    devices.forEach((device) => {
      map[device.device_id] = device;
    });
    return map;
  }, [devices]);

  const schedulesById = useMemo(() => {
    const map: Record<string, LabSchedule> = {};
    schedules.forEach((s) => {
      map[s.schedule_id] = s;
    });
    return map;
  }, [schedules]);

  const labFilterOptions = useMemo(() => {
    const byId = new Map<string, string>();
    labs.forEach((l) => byId.set(l.lab_id, l.name));
    items.forEach((i) => {
      if (i.lab_id && !byId.has(i.lab_id)) {
        byId.set(i.lab_id, i.lab_id);
      }
    });
    if (selectedLab !== ALL_VALUE && !byId.has(selectedLab)) {
      byId.set(selectedLab, selectedLab);
    }
    return Array.from(byId.entries())
      .map(([value, label]) => ({ value, label }))
      .sort((a, b) => a.label.localeCompare(b.label));
  }, [items, labs, selectedLab]);

  const deviceFilterOptions = useMemo(() => {
    const byId = new Map<string, string>();
    devices
      .filter((d) => selectedLab === ALL_VALUE || d.lab_id === selectedLab)
      .forEach((d) => byId.set(d.device_id, `${d.pc_number} — ${d.device_name}`));
    items
      .filter((i) => selectedLab === ALL_VALUE || i.lab_id === selectedLab)
      .forEach((i) => {
        if (!byId.has(i.device_id)) {
          byId.set(i.device_id, i.device_id);
        }
      });
    if (selectedDevice !== ALL_VALUE && !byId.has(selectedDevice)) {
      byId.set(selectedDevice, selectedDevice);
    }
    return Array.from(byId.entries())
      .map(([value, label]) => ({ value, label }))
      .sort((a, b) => a.label.localeCompare(b.label));
  }, [devices, items, selectedDevice, selectedLab]);

  const scheduleFilterOptions = useMemo(() => {
    const byId = new Map<string, string>();
    schedules
      .filter((s) => selectedLab === ALL_VALUE || s.lab_id === selectedLab)
      .forEach((s) =>
        byId.set(
          s.schedule_id,
          `${s.schedule_name} (${formatScheduleCadence(s)} ${formatScheduleTime(s.start_time)}–${formatScheduleTime(s.end_time)})`,
        ),
      );
    items.forEach((i) => {
      if (i.schedule_id && !byId.has(i.schedule_id)) {
        byId.set(i.schedule_id, i.schedule_name ?? i.schedule_id);
      }
    });
    if (selectedScheduleId !== ALL_VALUE && !byId.has(selectedScheduleId)) {
      byId.set(selectedScheduleId, selectedScheduleId);
    }
    return Array.from(byId.entries())
      .map(([value, label]) => ({ value, label }))
      .sort((a, b) => a.label.localeCompare(b.label));
  }, [items, schedules, selectedLab, selectedScheduleId]);

  const subjectFilterOptions = useMemo(() => {
    const byRef = new Map<string, string>();
    schedules.forEach((s) => {
      if (s.subject_ref) {
        byRef.set(s.subject_ref, s.subject_name ? `${s.subject_ref} — ${s.subject_name}` : s.subject_ref);
      }
    });
    items.forEach((i) => {
      if (i.subject_ref) {
        byRef.set(i.subject_ref, i.subject_name ? `${i.subject_ref} — ${i.subject_name}` : i.subject_ref);
      }
    });
    if (selectedSubjectRef !== ALL_VALUE && !byRef.has(selectedSubjectRef)) {
      byRef.set(selectedSubjectRef, selectedSubjectRef);
    }
    return Array.from(byRef.entries())
      .map(([value, label]) => ({ value, label }))
      .sort((a, b) => a.label.localeCompare(b.label));
  }, [items, schedules, selectedSubjectRef]);

  const batchFilterOptions = useMemo(() => {
    const byRef = new Map<string, string>();
    schedules.forEach((s) => {
      if (s.batch_ref) {
        byRef.set(s.batch_ref, s.batch_name ? `${s.batch_ref} — ${s.batch_name}` : s.batch_ref);
      }
    });
    items.forEach((i) => {
      if (i.batch_ref) {
        byRef.set(i.batch_ref, i.batch_name ? `${i.batch_ref} — ${i.batch_name}` : i.batch_ref);
      }
    });
    if (selectedBatchRef !== ALL_VALUE && !byRef.has(selectedBatchRef)) {
      byRef.set(selectedBatchRef, selectedBatchRef);
    }
    return Array.from(byRef.entries())
      .map(([value, label]) => ({ value, label }))
      .sort((a, b) => a.label.localeCompare(b.label));
  }, [items, schedules, selectedBatchRef]);

  const isMultiPage = backendTotal > PAGE_SIZE;
  const pageSuffix = isMultiPage ? ' (this page)' : '';

  const scheduledCount = useMemo(
    () => items.filter((item) => item.attribution_status === 'SCHEDULED').length,
    [items],
  );
  const unscheduledCount = useMemo(
    () => items.filter((item) => item.attribution_status !== 'SCHEDULED').length,
    [items],
  );
  const linkedAlertCount = useMemo(() => {
    const distinctIds = new Set<string>();
    items.forEach((item) => {
      if (item.alert_id) distinctIds.add(item.alert_id);
    });
    return distinctIds.size;
  }, [items]);

  const totalPages = Math.max(1, Math.ceil(backendTotal / PAGE_SIZE));
  const hasFilters =
    selectedLab !== ALL_VALUE ||
    selectedDevice !== ALL_VALUE ||
    selectedScheduleMode !== 'ALL' ||
    selectedScheduleId !== ALL_VALUE ||
    selectedBatchRef !== ALL_VALUE ||
    selectedSubjectRef !== ALL_VALUE ||
    selectedEventType !== ALL_VALUE ||
    timeRange !== 'ALL';

  const resetFilters = () => {
    setSelectedLab(ALL_VALUE);
    setSelectedDevice(ALL_VALUE);
    setSelectedScheduleMode('ALL');
    setSelectedScheduleId(ALL_VALUE);
    setSelectedBatchRef(ALL_VALUE);
    setSelectedSubjectRef(ALL_VALUE);
    setSelectedEventType(ALL_VALUE);
    setTimeRange('ALL');
    setCustomStartLocal('');
    setCustomEndLocal('');
    setFilterValidationError(null);
    setPage(1);
  };

  if (!canView) {
    return (
      <div className="policies-page">
        <div className="policies-header">
          <div>
            <div className="policy-eyebrow">
              <span /> Authoritative Practical Activity Log
            </div>
            <h1>Security &amp; Activity</h1>
            <p>Review attributed laboratory application sessions and restricted app detections.</p>
          </div>
        </div>

        <div className="schedule-error-banner schedule-error-page" role="alert">
          <ShieldAlert size={22} />
          <strong>Access Restricted</strong>
          <p>
            Signed-in role <b>{role ?? 'unknown'}</b> is not authorized to query activity reports.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="policies-page">
      <div className="policies-header">
        <div>
          <div className="policy-eyebrow">
            <span /> Authoritative Practical Activity Log
          </div>
          <h1>Security &amp; Activity</h1>
          <p>
            Track ingestion-attributed practical sessions and general Student Mode activity across
            application usage and restricted-app alerts.
          </p>
        </div>

        <div className="policies-header-actions">
          <button
            type="button"
            className="policy-btn-secondary"
            onClick={() => void loadData(true)}
            disabled={loading || refreshing}
          >
            <RefreshCw size={14} className={refreshing ? 'spin' : ''} />
            Refresh
          </button>
          {canFetchAlerts && (
            <Link to="/alerts" className="policy-btn-secondary" style={{ textDecoration: 'none' }}>
              <ExternalLink size={14} /> Open Alerts
            </Link>
          )}
        </div>
      </div>

      {/* Role privacy & backend-attribution disclosure banner */}
      <div className="schedule-readonly-banner" role="note">
        <Info size={16} aria-hidden="true" />
        <span>
          {canViewUsernames ? (
            <>
              <strong>Backend-attributed scope &amp; privacy:</strong> Events are attributed at
              ingestion from active laboratory schedules (<code>SCHEDULED</code> vs.{' '}
              <code>UNSCHEDULED_LAB_ACTIVITY</code>). Windows usernames are restricted to{' '}
              <code>LAB_ADMIN</code> and <code>SUPER_ADMIN</code>; student identity is omitted when
              unmapped.
            </>
          ) : (
            <>
              <strong>Role scope &amp; privacy ({role}):</strong>{' '}
              {role === 'SUBJECT_TEACHER'
                ? 'Showing activity attributed to your own scheduled practical sessions. '
                : 'Showing assigned laboratory activity reports. '}
              Windows usernames are redacted by backend policy (only <code>LAB_ADMIN</code> and{' '}
              <code>SUPER_ADMIN</code> receive usernames); student identity is never inferred.
            </>
          )}
        </span>
      </div>

      {partialWarnings.length > 0 && (
        <div className="schedule-error-banner" role="alert">
          <AlertTriangle size={16} aria-hidden="true" />
          <span>Partial enrichment: {partialWarnings.join('; ')}.</span>
        </div>
      )}

      {filterValidationError && (
        <div className="schedule-error-banner" role="alert">
          <AlertTriangle size={16} aria-hidden="true" />
          <span>{filterValidationError}</span>
        </div>
      )}

      {loading && (
        <section className="policy-panel" style={{ padding: '48px 24px', textAlign: 'center' }}>
          <Loader2
            size={28}
            className="spin"
            style={{ color: '#4338E8', margin: '0 auto 12px' }}
          />
          <div style={{ color: '#172033', fontSize: 14, fontWeight: 700 }}>
            Loading Security &amp; Activity Reports…
          </div>
          <p style={{ color: '#64748B', fontSize: 12, marginTop: 6 }}>
            Querying backend activity attributions, schedule context, and linked alerts.
          </p>
        </section>
      )}

      {!loading && loadError && (
        <div className="schedule-error-banner schedule-error-page" role="alert">
          <AlertTriangle size={22} />
          <strong>Unable to load security activity</strong>
          <p>{loadError}</p>
          <button type="button" className="policy-btn-primary" onClick={() => void loadData(false)}>
            <RefreshCw size={14} /> Retry
          </button>
        </div>
      )}

      {!loading && !loadError && (
        <>
          <div className="policy-stats policy-stats--four">
            <div className="policy-stat">
              <div>
                <span>Matching Events</span>
                <i style={{ color: '#4338E8' }}>
                  <ShieldAlert size={15} />
                </i>
              </div>
              <strong>{backendTotal}</strong>
              <small>Authoritative backend count</small>
            </div>

            <div className="policy-stat policy-stat--green">
              <div>
                <span>Scheduled Window{pageSuffix}</span>
                <i>
                  <CalendarClock size={15} />
                </i>
              </div>
              <strong>{scheduledCount}</strong>
              <small>Attributed to practical schedules</small>
            </div>

            <div className="policy-stat policy-stat--amber">
              <div>
                <span>Unscheduled Activity{pageSuffix}</span>
                <i>
                  <Clock size={15} />
                </i>
              </div>
              <strong>{unscheduledCount}</strong>
              <small>General Student Mode / unassigned</small>
            </div>

            <div className="policy-stat policy-stat--purple">
              <div>
                <span>
                  {canViewUsernames ? `Linked Alerts${pageSuffix}` : 'Windows Usernames'}
                </span>
                <i>
                  {canViewUsernames ? <ShieldCheck size={15} /> : <UserCheck size={15} />}
                </i>
              </div>
              <strong>{canViewUsernames ? linkedAlertCount : 'Hidden'}</strong>
              <small>
                {canViewUsernames
                  ? 'Distinct security alerts correlated by backend'
                  : `Protected for ${role} role`}
              </small>
            </div>
          </div>

          {/* Filter Toolbar */}
          <div className="policies-controls" style={{ flexWrap: 'wrap', gap: 10 }}>
            <div style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
              <div className="policy-select">
                <select
                  aria-label="Filter security events by laboratory"
                  value={selectedLab}
                  onChange={(e) => {
                    setSelectedLab(e.target.value);
                    setSelectedDevice(ALL_VALUE);
                    setSelectedScheduleId(ALL_VALUE);
                    setPage(1);
                  }}
                >
                  <option value={ALL_VALUE}>All Laboratories</option>
                  {labFilterOptions.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
                <ChevronDown size={14} />
              </div>

              <div className="policy-select">
                <select
                  aria-label="Filter security events by workstation"
                  value={selectedDevice}
                  onChange={(e) => {
                    setSelectedDevice(e.target.value);
                    setPage(1);
                  }}
                >
                  <option value={ALL_VALUE}>All Workstations</option>
                  {deviceFilterOptions.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
                <ChevronDown size={14} />
              </div>

              <div className="policy-select">
                <select
                  aria-label="Filter by monitoring mode"
                  value={selectedScheduleMode}
                  onChange={(e) => {
                    setSelectedScheduleMode(e.target.value as ScheduleFilterMode);
                    setPage(1);
                  }}
                >
                  {SCHEDULE_MODE_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
                <ChevronDown size={14} />
              </div>

              <div className="policy-select">
                <select
                  aria-label="Filter security events by schedule or session"
                  value={selectedScheduleId}
                  onChange={(e) => {
                    setSelectedScheduleId(e.target.value);
                    setPage(1);
                  }}
                >
                  <option value={ALL_VALUE}>All Schedules</option>
                  {scheduleFilterOptions.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
                <ChevronDown size={14} />
              </div>

              <div className="policy-select">
                <select
                  aria-label="Filter security events by batch"
                  value={selectedBatchRef}
                  disabled={batchFilterOptions.length === 0}
                  onChange={(e) => {
                    setSelectedBatchRef(e.target.value);
                    setPage(1);
                  }}
                >
                  <option value={ALL_VALUE}>
                    {batchFilterOptions.length === 0
                      ? 'All Batches (No schedules with batch)'
                      : 'All Batches'}
                  </option>
                  {batchFilterOptions.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
                <ChevronDown size={14} />
              </div>

              <div className="policy-select">
                <select
                  aria-label="Filter security events by subject"
                  value={selectedSubjectRef}
                  disabled={subjectFilterOptions.length === 0}
                  onChange={(e) => {
                    setSelectedSubjectRef(e.target.value);
                    setPage(1);
                  }}
                >
                  <option value={ALL_VALUE}>
                    {subjectFilterOptions.length === 0
                      ? 'All Subjects (No schedules with subject)'
                      : 'All Subjects'}
                  </option>
                  {subjectFilterOptions.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
                <ChevronDown size={14} />
              </div>

              <div className="policy-select">
                <select
                  aria-label="Filter security events by type"
                  value={selectedEventType}
                  onChange={(e) => {
                    setSelectedEventType(e.target.value);
                    setPage(1);
                  }}
                >
                  {EVENT_TYPE_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
                <ChevronDown size={14} />
              </div>

              <div className="policy-select">
                <select
                  aria-label="Filter security events by time range"
                  value={timeRange}
                  onChange={(e) => {
                    setTimeRange(e.target.value as TimeRangePreset);
                    setPage(1);
                  }}
                >
                  {TIME_RANGE_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
                <ChevronDown size={14} />
              </div>

              {hasFilters && (
                <button type="button" className="policy-btn-secondary" onClick={resetFilters}>
                  Reset Filters
                </button>
              )}
            </div>

            {timeRange === 'CUSTOM' && (
              <div
                style={{
                  width: '100%',
                  paddingTop: 4,
                  display: 'flex',
                  alignItems: 'flex-end',
                  flexWrap: 'wrap',
                  gap: 10,
                }}
              >
                <div className="schedule-field flex-1 min-w-[min(220px,100%)]">
                  <label htmlFor="security-start-time">Start Date &amp; Time</label>
                  <input
                    id="security-start-time"
                    type="datetime-local"
                    value={customStartLocal}
                    onChange={(e) => {
                      setCustomStartLocal(e.target.value);
                      setPage(1);
                    }}
                  />
                </div>
                <div className="schedule-field flex-1 min-w-[min(220px,100%)]">
                  <label htmlFor="security-end-time">End Date &amp; Time</label>
                  <input
                    id="security-end-time"
                    type="datetime-local"
                    value={customEndLocal}
                    onChange={(e) => {
                      setCustomEndLocal(e.target.value);
                      setPage(1);
                    }}
                  />
                </div>
              </div>
            )}
          </div>

          <section className="policy-panel">
            <div className="policy-panel-title">
              <div>
                <h2>Authoritative Activity &amp; Security Log</h2>
                <p>
                  Showing {items.length} of {backendTotal} attributed events via{' '}
                  <code>/api/v1/activity/reports</code>
                </p>
              </div>
              <Clock size={17} style={{ color: '#0D9488' }} />
            </div>

            {items.length === 0 ? (
              <div className="policy-empty-state">
                <CheckCircle2 size={28} style={{ color: '#16A34A', margin: '0 auto 10px' }} />
                <strong>
                  {hasFilters
                    ? 'No activity events match your selected filters'
                    : 'No activity or security events recorded'}
                </strong>
                <p>
                  {hasFilters
                    ? 'Adjust your laboratory, workstation, schedule, subject, batch, event type, or date/time filters.'
                    : 'No application sessions or restricted-app detections have been recorded yet in your scope.'}
                </p>
                {hasFilters && (
                  <button
                    type="button"
                    className="policy-btn-secondary"
                    style={{ marginTop: 12 }}
                    onClick={resetFilters}
                  >
                    Clear Filters
                  </button>
                )}
              </div>
            ) : (
              <div className="policy-table-wrap">
                <table className="policy-table">
                  <thead>
                    <tr>
                      <th>Time</th>
                      <th>Workstation &amp; Lab</th>
                      <th>Schedule &amp; Attribution</th>
                      <th>Event &amp; Severity</th>
                      <th>Application / Process</th>
                      <th>Windows User</th>
                      <th>Related Alert</th>
                      <th style={{ textAlign: 'right' }}>Details</th>
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((item) => {
                      const device = deviceMap[item.device_id];
                      const workstationLabel = device?.pc_number ?? item.device_id;
                      const workstationSub =
                        device && device.pc_number !== device.device_name
                          ? device.device_name
                          : item.device_id !== workstationLabel
                            ? item.device_id
                            : null;
                      const labLabel = item.lab_id
                        ? (labMap[item.lab_id] ?? device?.lab_name ?? item.lab_id)
                        : (device?.lab_name ?? 'All Labs');
                      const processName =
                        typeof item.details?.process_name === 'string' &&
                        item.details.process_name.trim()
                          ? item.details.process_name
                          : typeof item.details?.domain === 'string' && item.details.domain.trim()
                            ? item.details.domain
                            : typeof item.details?.subject === 'string' && item.details.subject.trim()
                              ? item.details.subject
                              : null;
                      const appLabel =
                        typeof item.details?.application_name === 'string' &&
                        item.details.application_name.trim()
                          ? item.details.application_name
                          : typeof item.details?.detail === 'string' && item.details.detail.trim()
                            ? item.details.detail
                            : null;
                      const scheduleMeta = item.schedule_id
                        ? schedulesById[item.schedule_id]
                        : undefined;
                      const subjectDisplay = item.subject_ref
                        ? item.subject_name
                          ? `${item.subject_ref} — ${item.subject_name}`
                          : item.subject_ref
                        : item.subject_name ||
                          (scheduleMeta ? getScheduleSubjectLabel(scheduleMeta) : null);
                      const batchDisplay = item.batch_ref
                        ? item.batch_name
                          ? `${item.batch_ref} — ${item.batch_name}`
                          : item.batch_ref
                        : item.batch_name ||
                          (scheduleMeta ? getScheduleBatchLabel(scheduleMeta) : null);
                      const windowsUsername =
                        canViewUsernames && item.subject_username ? item.subject_username : null;
                      const enrichedAlert = item.alert_id
                        ? securityAlertsById[item.alert_id]
                        : undefined;
                      const isScheduled = item.attribution_status === 'SCHEDULED';
                      const isAmbiguous =
                        item.details?.attribution_issue === 'AMBIGUOUS_SCHEDULE';

                      return (
                        <tr key={item.event_id}>
                          <td>
                            <strong>{formatDateTime(item.occurred_at)}</strong>
                            <small>Received {formatDateTime(item.received_at)}</small>
                          </td>
                          <td>
                            <strong>{workstationLabel}</strong>
                            <small>
                              {labLabel}
                              {workstationSub ? ` · ${workstationSub}` : ''}
                            </small>
                          </td>
                          <td>
                            {isScheduled ? (
                              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                                <span className="policy-badge policy-badge--active">
                                  Scheduled Practical
                                </span>
                                <strong>
                                  {item.schedule_name ??
                                    scheduleMeta?.schedule_name ??
                                    item.schedule_id ??
                                    'Attributed Schedule'}
                                </strong>
                                {(subjectDisplay || batchDisplay) && (
                                  <small>
                                    {[subjectDisplay, batchDisplay].filter(Boolean).join(' · ')}
                                  </small>
                                )}
                              </div>
                            ) : (
                              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                                <span className="policy-badge policy-badge--disabled">
                                  Unscheduled Activity
                                </span>
                                <small>
                                  {isAmbiguous
                                    ? 'Ambiguous schedule overlap — recorded unscheduled'
                                    : 'Unscheduled Lab Activity (General Student Mode)'}
                                </small>
                              </div>
                            )}

                            <small style={{ color: '#64748B', marginTop: 2 }}>
                              Student: Unmapped
                            </small>
                          </td>
                          <td>
                            <div
                              style={{
                                display: 'flex',
                                flexDirection: 'column',
                                gap: 5,
                                alignItems: 'flex-start',
                              }}
                            >
                              <span className="policy-type">
                                {formatEventTypeLabel(item.event_type)}
                              </span>
                              {item.severity && (
                                <span className={severityBadgeClass(item.severity)}>
                                  {item.severity}
                                </span>
                              )}
                            </div>
                          </td>
                          <td>
                            {processName ? (
                              <>
                                <code>{processName}</code>
                                {appLabel && appLabel.toLowerCase() !== processName.toLowerCase() && (
                                  <small>{appLabel}</small>
                                )}
                              </>
                            ) : (
                              <span style={{ color: '#64748B' }}>Not reported</span>
                            )}
                          </td>
                          <td>
                            {!canViewUsernames ? (
                              <span style={{ color: '#64748B', fontStyle: 'italic' }}>
                                Username hidden for your role
                              </span>
                            ) : windowsUsername ? (
                              <strong>{windowsUsername}</strong>
                            ) : (
                              <span style={{ color: '#64748B' }}>Not reported</span>
                            )}
                          </td>
                          <td>
                            {item.alert_id ? (
                              <div
                                style={{
                                  display: 'flex',
                                  flexWrap: 'wrap',
                                  alignItems: 'center',
                                  gap: 6,
                                }}
                              >
                                {enrichedAlert ? (
                                  <span className={alertStatusBadgeClass(enrichedAlert.status)}>
                                    {alertStatusLabel(enrichedAlert.status)}
                                  </span>
                                ) : (
                                  <span className={severityBadgeClass(item.alert_severity)}>
                                    {item.alert_severity || 'Linked Alert'}
                                  </span>
                                )}
                                {item.alert_title && (
                                  <small style={{ display: 'block', width: '100%' }}>
                                    {item.alert_title}
                                  </small>
                                )}
                                {canFetchAlerts && (
                                  <Link
                                    to={buildActivityAlertLink(item)}
                                    className="policy-action-btn"
                                    style={{ textDecoration: 'none' }}
                                  >
                                    Open Alert <ExternalLink size={12} />
                                  </Link>
                                )}
                              </div>
                            ) : (
                              <span style={{ color: '#64748B', fontSize: 11 }}>
                                No linked alert
                              </span>
                            )}
                          </td>
                          <td style={{ textAlign: 'right' }}>
                            <button
                              type="button"
                              className="policy-action-btn"
                              aria-label={`Inspect activity event ${item.event_id}`}
                              onClick={() => setSelectedActivity(item)}
                            >
                              <Eye size={12} aria-hidden="true" /> Details
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}

            {totalPages > 1 && (
              <div className="alerts-pagination" style={{ marginTop: 16 }}>
                <span>
                  Showing <b>{(page - 1) * PAGE_SIZE + 1}</b>–
                  <b>{Math.min(page * PAGE_SIZE, backendTotal)}</b> of <b>{backendTotal}</b>{' '}
                  events (page <b>{page}</b> of <b>{totalPages}</b>)
                </span>
                <div>
                  <button
                    type="button"
                    aria-label="Previous security events page"
                    disabled={page <= 1}
                    onClick={() => setPage((p) => Math.max(1, p - 1))}
                  >
                    <ChevronLeft size={15} />
                  </button>
                  <button
                    type="button"
                    aria-label="Next security events page"
                    disabled={page >= totalPages}
                    onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                  >
                    <ChevronRight size={15} />
                  </button>
                </div>
              </div>
            )}
          </section>
        </>
      )}
      {selectedActivity && (
        <div className="alert-drawer-backdrop" onClick={() => setSelectedActivity(null)}>
          <aside
            className="alert-drawer"
            role="dialog"
            aria-modal="true"
            aria-labelledby="activity-detail-title"
            onClick={(e) => e.stopPropagation()}
          >
            <button
              type="button"
              className="alert-drawer-close"
              aria-label="Close activity details"
              onClick={() => setSelectedActivity(null)}
            >
              <X size={18} />
            </button>
            <div className="policy-eyebrow">Activity &amp; Attribution Inspection</div>
            <h2 id="activity-detail-title">{formatEventTypeLabel(selectedActivity.event_type)}</h2>
            <p className="alert-drawer-description">
              Ingestion-attributed laboratory activity record from workstation{' '}
              <strong>{deviceMap[selectedActivity.device_id]?.pc_number ?? selectedActivity.device_id}</strong>.
            </p>

            <div className="alert-detail-grid">
              <div>
                <span>Event ID</span>
                <b>{selectedActivity.event_id}</b>
              </div>
              <div>
                <span>Workstation</span>
                <b>
                  {deviceMap[selectedActivity.device_id]?.pc_number ?? selectedActivity.device_id} (
                  {selectedActivity.device_id})
                </b>
              </div>
              <div>
                <span>Laboratory</span>
                <b>
                  {selectedActivity.lab_id
                    ? (labMap[selectedActivity.lab_id] ?? selectedActivity.lab_id)
                    : 'All Labs'}
                </b>
              </div>
              <div>
                <span>Attribution Status</span>
                <b>{selectedActivity.attribution_status}</b>
              </div>
              <div>
                <span>Schedule</span>
                <b>
                  {selectedActivity.schedule_name ??
                    (selectedActivity.schedule_id ? selectedActivity.schedule_id : 'Unscheduled')}
                </b>
              </div>
              <div>
                <span>Subject / Batch</span>
                <b>
                  {[selectedActivity.subject_name || selectedActivity.subject_ref, selectedActivity.batch_name || selectedActivity.batch_ref]
                    .filter(Boolean)
                    .join(' · ') || '—'}
                </b>
              </div>
              <div>
                <span>Windows User</span>
                <b>
                  {!canViewUsernames
                    ? `Hidden for ${role}`
                    : selectedActivity.subject_username ?? 'Not reported'}
                </b>
              </div>
              <div>
                <span>Occurred At</span>
                <b>{formatDateTime(selectedActivity.occurred_at)}</b>
              </div>
              <div>
                <span>Received At</span>
                <b>{formatDateTime(selectedActivity.received_at)}</b>
              </div>
            </div>

            <div className="alert-drawer-actions">
              {selectedActivity.alert_id && canFetchAlerts && (
                <Link
                  to={buildActivityAlertLink(selectedActivity)}
                  className="drawer-btn-ack"
                  style={{
                    textDecoration: 'none',
                    display: 'inline-flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    gap: 6,
                    padding: 10,
                    borderRadius: 8,
                    fontSize: 10,
                    fontWeight: 800,
                    textTransform: 'uppercase',
                  }}
                >
                  Open Linked Alert <ExternalLink size={12} />
                </Link>
              )}
              <button
                type="button"
                className="drawer-btn-close"
                style={!selectedActivity.alert_id || !canFetchAlerts ? { gridColumn: '1 / -1' } : undefined}
                onClick={() => setSelectedActivity(null)}
              >
                Close Details
              </button>
            </div>
          </aside>
        </div>
      )}
    </div>
  );
}
