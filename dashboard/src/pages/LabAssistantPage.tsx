import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Activity,
  AlertTriangle,
  Bell,
  CalendarClock,
  Check,
  CheckCircle2,
  ChevronDown,
  Clock,
  ExternalLink,
  FileText,
  Globe,
  Info,
  Loader2,
  Monitor,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import { ApiClient } from '../services/api';
import { sanitizeAlertDescription } from '../utils/alertSanitizer';
import { formatIdleSeconds } from '../utils/formatIdleSeconds';
import {
  LAB_ASSISTANT_ROLES,
  canAccessAlertsFeed,
  canListLabsAndDevices,
  canListSchedules,
  canManageAlerts,
  canViewWindowsUsernames,
  hasRole,
} from '../utils/roles';
import {
  buildActivityAlertLink,
  formatScheduleCadence,
  formatScheduleTime,
  getScheduleBatchLabel,
  getScheduleSubjectLabel,
  isScheduleForDate,
  isScheduleLiveAt,
  isTimestampWithinWindow,
  localHms,
  normalizeTimeToHms,
  resolveTimeWindow,
  type TimeRangePreset,
} from '../utils/scheduleAttribution';
import type {
  ActivityApplication,
  ActivityReportItem,
  Alert,
  DashboardDevice,
  FileActivity,
  Lab,
  LabSchedule,
  WebActivity,
} from '../types/models';

const ALL_VALUE = 'ALL';
type ActivityModeFilter = 'ALL' | 'SCHEDULED' | 'UNSCHEDULED';
type TelemetryTab = 'Applications' | 'Web Activity' | 'File Activity';

const TIME_OPTIONS: Array<{ value: TimeRangePreset; label: string }> = [
  { value: 'TODAY', label: 'Today' },
  { value: '24H', label: 'Last 24 Hours' },
  { value: '7D', label: 'Last 7 Days' },
  { value: 'CUSTOM', label: 'Custom Date & Time' },
  { value: 'ALL', label: 'All Recorded (30d retention)' },
];

function formatDateTime(raw: string | null | undefined): string {
  if (!raw) return 'Not reported';
  const parsed = new Date(raw);
  if (Number.isNaN(parsed.getTime())) return raw;
  return parsed.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function scheduleTimingState(
  schedule: LabSchedule,
  nowDate: Date,
): { label: string; badgeClass: string } {
  if (!schedule.enabled) {
    return { label: 'Paused', badgeClass: 'policy-badge policy-badge--scheduled' };
  }
  if (isScheduleLiveAt(schedule, nowDate)) {
    return { label: 'Live Now', badgeClass: 'policy-badge policy-badge--active' };
  }
  const nowHms = localHms(nowDate);
  const startHms = normalizeTimeToHms(schedule.start_time);
  if (nowHms < startHms) {
    return { label: 'Upcoming', badgeClass: 'policy-badge policy-badge--authoritative' };
  }
  return { label: 'Completed', badgeClass: 'policy-badge policy-badge--disabled' };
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

function alertSeverityBadgeClass(severity: string | null | undefined): string {
  const upper = (severity || 'INFO').toUpperCase();
  if (upper === 'CRITICAL' || upper === 'HIGH') {
    return 'policy-badge policy-badge--archived';
  }
  if (upper === 'WARNING' || upper === 'MEDIUM') {
    return 'policy-badge policy-badge--scheduled';
  }
  return 'policy-badge policy-badge--authoritative';
}

export default function LabAssistantPage() {
  const role = typeof ApiClient.getCurrentRole === 'function' ? ApiClient.getCurrentRole() : null;
  const canView = hasRole(role, LAB_ASSISTANT_ROLES);
  const canFetchLabsDevices = canListLabsAndDevices(role);
  const canFetchSchedules = canListSchedules(role);
  const canFetchAlerts = canAccessAlertsFeed(role);
  const canTriageAlerts = canManageAlerts(role);
  const canSeeUsernames = canViewWindowsUsernames(role);

  const [labs, setLabs] = useState<Lab[]>([]);
  const [devices, setDevices] = useState<DashboardDevice[]>([]);
  const [schedules, setSchedules] = useState<LabSchedule[]>([]);
  const [schedulesLoaded, setSchedulesLoaded] = useState(false);
  const [activityItems, setActivityItems] = useState<ActivityReportItem[]>([]);
  const [activityTotal, setActivityTotal] = useState(0);
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [alertsLoaded, setAlertsLoaded] = useState(false);

  const [loading, setLoading] = useState(canView);
  const [refreshing, setRefreshing] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [partialWarnings, setPartialWarnings] = useState<string[]>([]);
  const [actionNotice, setActionNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyAlertId, setBusyAlertId] = useState<string | null>(null);

  // Filters
  const [selectedLab, setSelectedLab] = useState<string>(ALL_VALUE);
  const [selectedDevice, setSelectedDevice] = useState<string>(ALL_VALUE);
  const [selectedSubjectRef, setSelectedSubjectRef] = useState<string>(ALL_VALUE);
  const [selectedBatchRef, setSelectedBatchRef] = useState<string>(ALL_VALUE);
  const [timeRange, setTimeRange] = useState<TimeRangePreset>('TODAY');
  const [customStartLocal, setCustomStartLocal] = useState('');
  const [customEndLocal, setCustomEndLocal] = useState('');
  const [filterValidationError, setFilterValidationError] = useState<string | null>(null);
  const [activityModeFilter, setActivityModeFilter] = useState<ActivityModeFilter>('ALL');

  // Workstation detailed activity inspector (for roles permitted to query /devices/{id}/*)
  const [inspectDeviceId, setInspectDeviceId] = useState<string>('');
  const [telemetryTab, setTelemetryTab] = useState<TelemetryTab>('Applications');
  const [apps, setApps] = useState<ActivityApplication[]>([]);
  const [webEvents, setWebEvents] = useState<WebActivity[]>([]);
  const [fileEvents, setFileEvents] = useState<FileActivity[]>([]);
  const [telemetryLoading, setTelemetryLoading] = useState(false);
  const [telemetryError, setTelemetryError] = useState<string | null>(null);
  const [refreshTick, setRefreshTick] = useState(0);
  const [activityDisplayLimit, setActivityDisplayLimit] = useState(25);
  const [telemetryDisplayLimit, setTelemetryDisplayLimit] = useState(10);
  const [alertsDisplayLimit, setAlertsDisplayLimit] = useState(12);

  const requestSeqRef = useRef(0);
  const telemetrySeqRef = useRef(0);

  const activeTimeWindow = useMemo(
    () => resolveTimeWindow(timeRange, customStartLocal, customEndLocal),
    [customEndLocal, customStartLocal, timeRange],
  );

  const loadData = useCallback(
    async (isBackground = false) => {
      if (!canView) {
        setLoading(false);
        return;
      }

      if (activeTimeWindow.error) {
        setFilterValidationError(activeTimeWindow.error);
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
      setRefreshTick((t) => t + 1);

      try {
        const labParam = selectedLab !== ALL_VALUE ? selectedLab : undefined;
        const deviceParam = selectedDevice !== ALL_VALUE ? selectedDevice : undefined;
        const subjectParam = selectedSubjectRef !== ALL_VALUE ? selectedSubjectRef : undefined;
        const batchParam = selectedBatchRef !== ALL_VALUE ? selectedBatchRef : undefined;
        const scheduledParam =
          activityModeFilter === 'ALL' ? undefined : activityModeFilter === 'SCHEDULED';

        const [reportsRes, labsRes, devicesRes, alertsRes] = await Promise.allSettled([
          ApiClient.getActivityReports({
            lab_id: labParam,
            device_id: deviceParam,
            subject_ref: subjectParam,
            batch_ref: batchParam,
            scheduled: scheduledParam,
            start_time: activeTimeWindow.start_time,
            end_time: activeTimeWindow.end_time,
            limit: 200,
            offset: 0,
          }),
          canFetchLabsDevices && typeof ApiClient.getLabs === 'function'
            ? ApiClient.getLabs()
            : Promise.resolve([] as Lab[]),
          canFetchLabsDevices && typeof ApiClient.getDevices === 'function'
            ? ApiClient.getDevices()
            : Promise.resolve([] as DashboardDevice[]),
          canFetchAlerts && typeof ApiClient.getAlerts === 'function'
            ? ApiClient.getAlerts({
                category: 'Security',
                lab_id: labParam,
                device_id: deviceParam,
                limit: 100,
                offset: 0,
              })
            : Promise.resolve(null),
        ]);

        if (seq !== requestSeqRef.current) return;

        if (reportsRes.status === 'rejected') {
          throw reportsRes.reason instanceof Error
            ? reportsRes.reason
            : new Error('Unable to load laboratory activity reports.');
        }

        const warnings: string[] = [];
        const reportItems = Array.isArray(reportsRes.value?.items) ? reportsRes.value.items : [];
        const reportTotal =
          typeof reportsRes.value?.total === 'number' ? reportsRes.value.total : reportItems.length;
        setActivityItems(reportItems);
        setActivityTotal(reportTotal);

        const loadedLabs =
          labsRes.status === 'fulfilled' && Array.isArray(labsRes.value) ? labsRes.value : [];
        if (canFetchLabsDevices && labsRes.status === 'rejected') {
          warnings.push('laboratory list unavailable');
        }
        setLabs(loadedLabs);

        const loadedDevices =
          devicesRes.status === 'fulfilled' && Array.isArray(devicesRes.value)
            ? devicesRes.value.filter((d) => d.device_id !== 'WEB_DASHBOARD')
            : [];
        if (canFetchLabsDevices && devicesRes.status === 'rejected') {
          warnings.push('live workstation inventory unavailable');
        }
        setDevices(loadedDevices);

        if (alertsRes.status === 'fulfilled' && alertsRes.value && Array.isArray(alertsRes.value.alerts)) {
          setAlerts(alertsRes.value.alerts);
          setAlertsLoaded(true);
        } else {
          setAlerts([]);
          setAlertsLoaded(false);
          if (canFetchAlerts && alertsRes.status === 'rejected') {
            warnings.push('security alerts feed unavailable');
          }
        }

        if (canFetchSchedules && typeof ApiClient.getSchedules === 'function' && loadedLabs.length > 0) {
          const targetLabs = labParam
            ? loadedLabs.filter((lab) => lab.lab_id === labParam)
            : loadedLabs;
          const scheduleResults = await Promise.allSettled(
            targetLabs.map((lab) => ApiClient.getSchedules(lab.lab_id)),
          );
          if (seq !== requestSeqRef.current) return;

          const collected: LabSchedule[] = [];
          let failedLabs = 0;
          scheduleResults.forEach((result) => {
            if (result.status === 'fulfilled') {
              collected.push(...result.value);
            } else {
              failedLabs += 1;
            }
          });
          setSchedules(collected);
          setSchedulesLoaded(failedLabs < targetLabs.length || targetLabs.length === 0);
          if (failedLabs > 0) {
            warnings.push('practical schedules partially unavailable');
          }
        } else {
          setSchedules([]);
          setSchedulesLoaded(false);
        }

        setPartialWarnings(warnings);
      } catch (err) {
        if (seq !== requestSeqRef.current) return;
        setLoadError(
          err instanceof Error ? err.message : 'Unable to load Lab Assistant operations view.',
        );
      } finally {
        if (seq === requestSeqRef.current) {
          setLoading(false);
          setRefreshing(false);
        }
      }
    },
    [
      activeTimeWindow.end_time,
      activeTimeWindow.error,
      activeTimeWindow.start_time,
      activityModeFilter,
      canFetchAlerts,
      canFetchLabsDevices,
      canFetchSchedules,
      canView,
      selectedBatchRef,
      selectedDevice,
      selectedLab,
      selectedSubjectRef,
    ],
  );

  useEffect(() => {
    void loadData(false);
  }, [loadData]);

  const filteredDevices = useMemo(() => {
    const byLab =
      selectedLab === ALL_VALUE
        ? devices
        : devices.filter((d) => d.lab_id === selectedLab);
    if (selectedDevice !== ALL_VALUE) {
      return byLab.filter((d) => d.device_id === selectedDevice);
    }
    return [...byLab].sort((a, b) =>
      (a.pc_number || a.device_name || a.device_id).localeCompare(
        b.pc_number || b.device_name || b.device_id,
      ),
    );
  }, [devices, selectedDevice, selectedLab]);

  useEffect(() => {
    if (!canFetchLabsDevices) {
      setInspectDeviceId('');
      return;
    }
    if (selectedDevice !== ALL_VALUE) {
      setInspectDeviceId(selectedDevice);
      return;
    }
    if (filteredDevices.length === 0) {
      setInspectDeviceId('');
      return;
    }
    if (!filteredDevices.some((d) => d.device_id === inspectDeviceId)) {
      setInspectDeviceId(filteredDevices[0].device_id);
    }
  }, [canFetchLabsDevices, filteredDevices, inspectDeviceId, selectedDevice]);

  useEffect(() => {
    if (!canView || !canFetchLabsDevices || !inspectDeviceId) {
      setApps([]);
      setWebEvents([]);
      setFileEvents([]);
      return;
    }

    const seq = ++telemetrySeqRef.current;
    setTelemetryLoading(true);
    setTelemetryError(null);

    const request =
      telemetryTab === 'Applications'
        ? ApiClient.getApplications(inspectDeviceId).then((res) => {
            if (seq === telemetrySeqRef.current) setApps(res);
          })
        : telemetryTab === 'Web Activity'
          ? ApiClient.getWebActivity(inspectDeviceId).then((res) => {
              if (seq === telemetrySeqRef.current) setWebEvents(res);
            })
          : ApiClient.getFileActivity(inspectDeviceId).then((res) => {
              if (seq === telemetrySeqRef.current) setFileEvents(res);
            });

    void request
      .catch((err) => {
        if (seq === telemetrySeqRef.current) {
          setTelemetryError(
            err instanceof Error ? err.message : 'Unable to load workstation telemetry.',
          );
        }
      })
      .finally(() => {
        if (seq === telemetrySeqRef.current) {
          setTelemetryLoading(false);
        }
      });
  }, [canFetchLabsDevices, canView, inspectDeviceId, refreshTick, telemetryTab]);

  const nowDate = useMemo(() => new Date(), [schedules, activityItems]);

  const labMap = useMemo(() => {
    const map: Record<string, Lab> = {};
    labs.forEach((lab) => {
      map[lab.lab_id] = lab;
    });
    return map;
  }, [labs]);

  const deviceMap = useMemo(() => {
    const map: Record<string, DashboardDevice> = {};
    devices.forEach((d) => {
      map[d.device_id] = d;
    });
    return map;
  }, [devices]);

  const labOptions = useMemo(() => {
    const byId = new Map<string, string>();
    labs.forEach((l) => byId.set(l.lab_id, l.name));
    activityItems.forEach((item) => {
      if (item.lab_id && !byId.has(item.lab_id)) {
        byId.set(item.lab_id, item.lab_id);
      }
    });
    if (selectedLab !== ALL_VALUE && !byId.has(selectedLab)) {
      byId.set(selectedLab, selectedLab);
    }
    return Array.from(byId.entries())
      .map(([value, label]) => ({ value, label }))
      .sort((a, b) => a.label.localeCompare(b.label));
  }, [activityItems, labs, selectedLab]);

  const workstationOptions = useMemo(() => {
    const byId = new Map<string, string>();
    devices
      .filter((d) => selectedLab === ALL_VALUE || d.lab_id === selectedLab)
      .forEach((d) => byId.set(d.device_id, `${d.pc_number} — ${d.device_name}`));
    activityItems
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
  }, [activityItems, devices, selectedDevice, selectedLab]);

  const subjectOptions = useMemo(() => {
    const byRef = new Map<string, string>();
    schedules.forEach((s) => {
      if (s.subject_ref) {
        byRef.set(s.subject_ref, s.subject_name ? `${s.subject_ref} — ${s.subject_name}` : s.subject_ref);
      }
    });
    activityItems.forEach((i) => {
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
  }, [activityItems, schedules, selectedSubjectRef]);

  const batchOptions = useMemo(() => {
    const byRef = new Map<string, string>();
    schedules.forEach((s) => {
      if (s.batch_ref) {
        byRef.set(s.batch_ref, s.batch_name ? `${s.batch_ref} — ${s.batch_name}` : s.batch_ref);
      }
    });
    activityItems.forEach((i) => {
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
  }, [activityItems, schedules, selectedBatchRef]);

  const todaysSchedules = useMemo(() => {
    return schedules
      .filter((s) => {
        if (!isScheduleForDate(s, nowDate)) return false;
        if (selectedSubjectRef !== ALL_VALUE && s.subject_ref !== selectedSubjectRef) return false;
        if (selectedBatchRef !== ALL_VALUE && s.batch_ref !== selectedBatchRef) return false;
        return true;
      })
      .sort((a, b) => a.start_time.localeCompare(b.start_time));
  }, [nowDate, schedules, selectedBatchRef, selectedSubjectRef]);

  const currentPracticalSchedules = useMemo(
    () => todaysSchedules.filter((s) => isScheduleLiveAt(s, nowDate)),
    [nowDate, todaysSchedules],
  );

  // For roles without GET /labs/{id}/schedules (e.g. LAB_ASSISTANT), summarize active practicals observed in report items
  const observedPracticalsFromReports = useMemo(() => {
    const byId = new Map<
      string,
      {
        scheduleId: string;
        scheduleName: string;
        labId: string | null;
        subjectLabel: string | null;
        batchLabel: string | null;
        eventCount: number;
      }
    >();
    activityItems.forEach((item) => {
      if (item.attribution_status !== 'SCHEDULED' || !item.schedule_id) return;
      const existing = byId.get(item.schedule_id);
      if (existing) {
        existing.eventCount += 1;
      } else {
        byId.set(item.schedule_id, {
          scheduleId: item.schedule_id,
          scheduleName: item.schedule_name ?? item.schedule_id,
          labId: item.lab_id,
          subjectLabel: item.subject_name ?? item.subject_ref,
          batchLabel: item.batch_name ?? item.batch_ref,
          eventCount: 1,
        });
      }
    });
    return Array.from(byId.values());
  }, [activityItems]);

  const scheduledEventCount = useMemo(
    () => activityItems.filter((item) => item.attribution_status === 'SCHEDULED').length,
    [activityItems],
  );

  const unscheduledEventCount = useMemo(
    () => activityItems.filter((item) => item.attribution_status !== 'SCHEDULED').length,
    [activityItems],
  );

  const reportAlertItems = useMemo(() => {
    const seen = new Map<string, ActivityReportItem>();
    activityItems.forEach((item) => {
      if (item.alert_id && !seen.has(item.alert_id)) {
        seen.set(item.alert_id, item);
      }
    });
    return Array.from(seen.values());
  }, [activityItems]);

  const filteredAlerts = useMemo(() => {
    return alerts.filter((alert) =>
      isTimestampWithinWindow(
        alert.created_at,
        activeTimeWindow.start_time,
        activeTimeWindow.end_time,
      ),
    );
  }, [activeTimeWindow.end_time, activeTimeWindow.start_time, alerts]);

  const openAlertCount = useMemo(
    () =>
      alertsLoaded
        ? filteredAlerts.filter((a) => a.status.toUpperCase() === 'OPEN').length
        : reportAlertItems.length,
    [alertsLoaded, filteredAlerts, reportAlertItems.length],
  );

  const onlineWorkstationCount = useMemo(
    () => filteredDevices.filter((d) => (d.state || '').toUpperCase() !== 'OFFLINE').length,
    [filteredDevices],
  );

  const filteredApps = useMemo(
    () =>
      apps
        .filter((item) =>
          isTimestampWithinWindow(
            item.started_at,
            activeTimeWindow.start_time,
            activeTimeWindow.end_time,
          ),
        )
        .sort((a, b) => Date.parse(b.started_at) - Date.parse(a.started_at)),
    [activeTimeWindow.end_time, activeTimeWindow.start_time, apps],
  );

  const filteredWeb = useMemo(
    () =>
      webEvents
        .filter((item) =>
          isTimestampWithinWindow(
            item.timestamp,
            activeTimeWindow.start_time,
            activeTimeWindow.end_time,
          ),
        )
        .sort((a, b) => Date.parse(b.timestamp) - Date.parse(a.timestamp)),
    [activeTimeWindow.end_time, activeTimeWindow.start_time, webEvents],
  );

  const filteredFiles = useMemo(
    () =>
      fileEvents
        .filter((item) =>
          isTimestampWithinWindow(
            item.timestamp,
            activeTimeWindow.start_time,
            activeTimeWindow.end_time,
          ),
        )
        .sort((a, b) => Date.parse(b.timestamp) - Date.parse(a.timestamp)),
    [activeTimeWindow.end_time, activeTimeWindow.start_time, fileEvents],
  );

  const handleAlertTransition = async (alert: Alert, action: 'acknowledge' | 'resolve') => {
    if (!canTriageAlerts) return;
    setActionError(null);
    setActionNotice(null);
    setBusyAlertId(alert.alert_id);
    try {
      const updated =
        action === 'acknowledge'
          ? await ApiClient.acknowledgeAlert(alert.alert_id)
          : await ApiClient.resolveAlert(alert.alert_id);
      setAlerts((prev) =>
        prev.map((item) => (item.alert_id === alert.alert_id ? updated : item)),
      );
      setActionNotice(
        `Security alert "${updated.title}" marked as ${updated.status}.`,
      );
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : `Unable to ${action} alert.`,
      );
    } finally {
      setBusyAlertId(null);
    }
  };

  const hasFilters =
    selectedLab !== ALL_VALUE ||
    selectedDevice !== ALL_VALUE ||
    selectedSubjectRef !== ALL_VALUE ||
    selectedBatchRef !== ALL_VALUE ||
    timeRange !== 'TODAY' ||
    activityModeFilter !== 'ALL';

  const resetFilters = () => {
    setSelectedLab(ALL_VALUE);
    setSelectedDevice(ALL_VALUE);
    setSelectedSubjectRef(ALL_VALUE);
    setSelectedBatchRef(ALL_VALUE);
    setTimeRange('TODAY');
    setCustomStartLocal('');
    setCustomEndLocal('');
    setFilterValidationError(null);
    setActivityModeFilter('ALL');
  };

  if (!canView) {
    return (
      <div className="policies-page">
        <div className="policies-header">
          <div>
            <div className="policy-eyebrow">
              <span /> Live Laboratory Supervision
            </div>
            <h1>Lab Assistant</h1>
            <p>Monitor today&apos;s practical sessions, laboratory activity, and security alerts.</p>
          </div>
        </div>

        <div className="schedule-error-banner schedule-error-page" role="alert">
          <ShieldAlert size={22} />
          <strong>Lab Assistant Access Restricted</strong>
          <p>
            Signed-in role <b>{role ?? 'unknown'}</b> does not have permission to view laboratory
            supervision workflows.
          </p>
        </div>
      </div>
    );
  }

  const inspectedDevice = inspectDeviceId ? deviceMap[inspectDeviceId] : undefined;

  return (
    <div className="policies-page">
      <div className="policies-header">
        <div>
          <div className="policy-eyebrow">
            <span /> Live Laboratory Supervision
          </div>
          <h1>Lab Assistant</h1>
          <p>
            Track attributed practical sessions, scheduled vs. general Student Mode activity, and
            correlated security alerts across assigned laboratories.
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
          <Link
            to="/security-activity"
            className="policy-btn-secondary"
            style={{ textDecoration: 'none' }}
          >
            <ExternalLink size={14} /> Security &amp; Activity
          </Link>
        </div>
      </div>

      {/* Role capability and backend scope honesty banner */}
      <div className="schedule-readonly-banner" role="note">
        <Info size={16} aria-hidden="true" />
        <span>
          <strong>Session capabilities ({role}):</strong>{' '}
          {canTriageAlerts
            ? 'Full operational view: backend-attributed activity, today timetable, live workstation feed, Windows usernames, and alert triage enabled.'
            : role === 'LAB_ASSISTANT'
              ? 'Lab Assistant activity & help triage view via /api/v1/activity/reports with student Windows usernames redacted.'
              : 'Read-only supervision mode: Windows usernames and alert acknowledge/resolve actions are restricted to LAB_ADMIN and SUPER_ADMIN.'}
        </span>
      </div>

      {actionNotice && (
        <div className="policy-success-banner" role="status">
          <CheckCircle2 size={16} aria-hidden="true" />
          <span>{actionNotice}</span>
          <button type="button" onClick={() => setActionNotice(null)}>
            Dismiss
          </button>
        </div>
      )}

      {(actionError || partialWarnings.length > 0 || filterValidationError) && (
        <div className="schedule-error-banner" role="alert">
          <AlertTriangle size={16} aria-hidden="true" />
          <span>
            {actionError ||
              filterValidationError ||
              `Partial data loaded: ${partialWarnings.join('; ')}.`}
          </span>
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
            Loading Lab Assistant Console…
          </div>
          <p style={{ color: '#64748B', fontSize: 12, marginTop: 6 }}>
            Querying backend activity attributions, schedule context, and alerts.
          </p>
        </section>
      )}

      {!loading && loadError && (
        <div className="schedule-error-banner schedule-error-page" role="alert">
          <AlertTriangle size={22} />
          <strong>Unable to load lab assistant view</strong>
          <p>{loadError}</p>
          <button type="button" className="policy-btn-primary" onClick={() => void loadData(false)}>
            <RefreshCw size={14} /> Retry
          </button>
        </div>
      )}

      {!loading && !loadError && (
        <>
          <div className="policy-stats policy-stats--four">
            <div className="policy-stat policy-stat--green">
              <div>
                <span>Active Practical Now</span>
                <i>
                  <CalendarClock size={15} />
                </i>
              </div>
              <strong>
                {canFetchSchedules
                  ? schedulesLoaded
                    ? currentPracticalSchedules.length
                    : '—'
                  : observedPracticalsFromReports.length}
              </strong>
              <small>
                {currentPracticalSchedules[0]
                  ? getScheduleBatchLabel(currentPracticalSchedules[0]) ||
                    currentPracticalSchedules[0].schedule_name
                  : observedPracticalsFromReports[0]
                    ? observedPracticalsFromReports[0].scheduleName
                    : 'No live or attributed practical window'}
              </small>
            </div>

            <div className="policy-stat">
              <div>
                <span>{canFetchSchedules ? "Today's Schedules" : 'Attributed Events'}</span>
                <i style={{ color: '#4338E8' }}>
                  <Clock size={15} />
                </i>
              </div>
              <strong>
                {canFetchSchedules
                  ? schedulesLoaded
                    ? todaysSchedules.length
                    : '—'
                  : activityTotal}
              </strong>
              <small>
                {canFetchSchedules
                  ? 'Matching date, weekday, or daily cadence'
                  : 'Total returned by activity report API'}
              </small>
            </div>

            <div className="policy-stat policy-stat--purple">
              <div>
                <span>
                  {canFetchLabsDevices ? 'Online Workstations' : 'Active Devices Seen'}
                </span>
                <i>
                  <Monitor size={15} />
                </i>
              </div>
              <strong>
                {canFetchLabsDevices
                  ? `${onlineWorkstationCount} / ${filteredDevices.length}`
                  : workstationOptions.length}
              </strong>
              <small>
                {canFetchLabsDevices
                  ? 'Real-time device heartbeat scope'
                  : 'Distinct workstations in activity reports'}
              </small>
            </div>

            <div className="policy-stat policy-stat--red">
              <div>
                <span>{alertsLoaded ? 'Open Security Alerts' : 'Linked Security Alerts'}</span>
                <i>
                  <Bell size={15} />
                </i>
              </div>
              <strong>{openAlertCount}</strong>
              <small>
                {alertsLoaded
                  ? `${filteredAlerts.length} total in selected window`
                  : `${reportAlertItems.length} correlated in activity reports`}
              </small>
            </div>
          </div>

          {/* Filter Bar */}
          <div className="policies-controls" style={{ flexWrap: 'wrap', gap: 10 }}>
            <div style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
              <div className="policy-select">
                <select
                  aria-label="Filter lab assistant view by laboratory"
                  value={selectedLab}
                  onChange={(e) => {
                    setSelectedLab(e.target.value);
                    setSelectedDevice(ALL_VALUE);
                  }}
                >
                  <option value={ALL_VALUE}>All Laboratories</option>
                  {labOptions.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
                <ChevronDown size={14} />
              </div>

              <div className="policy-select">
                <select
                  aria-label="Filter lab assistant view by workstation"
                  value={selectedDevice}
                  onChange={(e) => setSelectedDevice(e.target.value)}
                >
                  <option value={ALL_VALUE}>All Workstations</option>
                  {workstationOptions.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
                <ChevronDown size={14} />
              </div>

              <div className="policy-select">
                <select
                  aria-label="Filter lab assistant view by subject"
                  value={selectedSubjectRef}
                  disabled={subjectOptions.length === 0}
                  onChange={(e) => setSelectedSubjectRef(e.target.value)}
                >
                  <option value={ALL_VALUE}>
                    {subjectOptions.length === 0
                      ? 'All Subjects (None configured yet)'
                      : 'All Subjects'}
                  </option>
                  {subjectOptions.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
                <ChevronDown size={14} />
              </div>

              <div className="policy-select">
                <select
                  aria-label="Filter lab assistant view by batch"
                  value={selectedBatchRef}
                  disabled={batchOptions.length === 0}
                  onChange={(e) => setSelectedBatchRef(e.target.value)}
                >
                  <option value={ALL_VALUE}>
                    {batchOptions.length === 0
                      ? 'All Batches (None configured yet)'
                      : 'All Batches'}
                  </option>
                  {batchOptions.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
                <ChevronDown size={14} />
              </div>

              <div className="policy-select">
                <select
                  aria-label="Filter lab assistant view by time range"
                  value={timeRange}
                  onChange={(e) => setTimeRange(e.target.value as TimeRangePreset)}
                >
                  {TIME_OPTIONS.map((opt) => (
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
                  display: 'flex',
                  alignItems: 'flex-end',
                  flexWrap: 'wrap',
                  gap: 10,
                }}
              >
                <div className="schedule-field flex-1 min-w-[min(220px,100%)]">
                  <label htmlFor="la-start-time">Start Date &amp; Time</label>
                  <input
                    id="la-start-time"
                    type="datetime-local"
                    value={customStartLocal}
                    onChange={(e) => setCustomStartLocal(e.target.value)}
                  />
                </div>
                <div className="schedule-field flex-1 min-w-[min(220px,100%)]">
                  <label htmlFor="la-end-time">End Date &amp; Time</label>
                  <input
                    id="la-end-time"
                    type="datetime-local"
                    value={customEndLocal}
                    onChange={(e) => setCustomEndLocal(e.target.value)}
                  />
                </div>
              </div>
            )}
          </div>

          {/* Current Practical & Today's Schedule */}
          <div className="schedule-lower-grid" style={{ marginTop: 0, marginBottom: 18 }}>
            <section className="policy-panel">
              <div className="policy-panel-title">
                <div>
                  <h2>Current Practical &amp; Batch</h2>
                  <p>
                    {canFetchSchedules
                      ? 'Active schedule window right now across filtered labs'
                      : 'Practical sessions and batches attributed in current window'}
                  </p>
                </div>
                <CalendarClock size={17} style={{ color: '#16A34A' }} />
              </div>

              {canFetchSchedules ? (
                currentPracticalSchedules.length === 0 ? (
                  <div className="policy-empty-state">
                    <strong>No active practical session right now</strong>
                    <p>
                      Workstation activity observed now is recorded as{' '}
                      <code>UNSCHEDULED_LAB_ACTIVITY</code> unless an active lab schedule matches.
                    </p>
                  </div>
                ) : (
                  <div style={{ display: 'grid', gap: 10 }}>
                    {currentPracticalSchedules.map((schedule) => {
                      const lab = labMap[schedule.lab_id];
                      const meta = [
                        getScheduleSubjectLabel(schedule),
                        getScheduleBatchLabel(schedule),
                        schedule.teacher_admin_id ? `Teacher ${schedule.teacher_admin_id}` : null,
                      ]
                        .filter(Boolean)
                        .join(' · ');
                      return (
                        <div
                          key={schedule.schedule_id}
                          style={{
                            padding: 12,
                            borderRadius: 10,
                            border: '1px solid rgba(22, 163, 74, 0.28)',
                            background: '#DCFCE7',
                            display: 'flex',
                            justifyContent: 'space-between',
                            alignItems: 'center',
                            gap: 12,
                          }}
                        >
                          <div>
                            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                              <span className="policy-badge policy-badge--active">Live Now</span>
                              <strong style={{ color: '#172033', fontSize: 13 }}>
                                {schedule.schedule_name}
                              </strong>
                            </div>
                            <div style={{ color: '#64748B', fontSize: 11, marginTop: 4 }}>
                              {lab?.name ?? schedule.lab_id} ·{' '}
                              {formatScheduleTime(schedule.start_time)}–
                              {formatScheduleTime(schedule.end_time)}
                            </div>
                            <div style={{ color: '#0D9488', fontSize: 11, marginTop: 2 }}>
                              {meta || 'Lab-wide schedule (no subject/batch metadata attached)'}
                            </div>
                          </div>
                          {lab && (
                            <span className="policy-chip">
                              {lab.online_devices}/{lab.total_devices} online
                            </span>
                          )}
                        </div>
                      );
                    })}
                    {filteredAlerts.length > alertsDisplayLimit && (
                      <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 4 }}>
                        <button
                          type="button"
                          className="policy-action-btn"
                          onClick={() => setAlertsDisplayLimit((prev) => prev + 12)}
                        >
                          Show more alerts ({filteredAlerts.length - alertsDisplayLimit} remaining)
                        </button>
                      </div>
                    )}
                  </div>
                )
              ) : observedPracticalsFromReports.length === 0 ? (
                <div className="policy-empty-state">
                  <strong>No scheduled practical activity observed yet</strong>
                  <p>
                    Scheduled practicals attributed to your assigned laboratories will appear here
                    as events arrive.
                  </p>
                </div>
              ) : (
                <div style={{ display: 'grid', gap: 10 }}>
                  {observedPracticalsFromReports.map((item) => (
                    <div
                      key={item.scheduleId}
                      style={{
                        padding: 12,
                        borderRadius: 10,
                        border: '1px solid rgba(74, 222, 128, 0.25)',
                        background: 'rgba(20, 83, 45, 0.16)',
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                        gap: 12,
                      }}
                    >
                      <div>
                        <strong style={{ color: '#172033', fontSize: 13 }}>{item.scheduleName}</strong>
                        <div style={{ color: '#64748B', fontSize: 11, marginTop: 3 }}>
                          Lab {item.labId ?? 'Unmapped'} ·{' '}
                          {[item.subjectLabel, item.batchLabel].filter(Boolean).join(' · ') ||
                            'No subject/batch tag'}
                        </div>
                      </div>
                      <span className="policy-chip">{item.eventCount} events</span>
                    </div>
                  ))}
                </div>
              )}
            </section>

            <section className="policy-panel">
              <div className="policy-panel-title">
                <div>
                  <h2>Today&apos;s Practical Schedule</h2>
                  <p>Chronological timetable for today across accessible laboratories</p>
                </div>
                <Clock size={17} style={{ color: '#0D9488' }} />
              </div>

              {!canFetchSchedules ? (
                <div className="policy-empty-state">
                  <strong>Timetable list requires Faculty or Admin role</strong>
                  <p>
                    <code>GET /api/v1/labs/{'{lab_id}'}/schedules</code> is not currently granted to{' '}
                    <code>LAB_ASSISTANT</code>; use Attributed Sessions on the left or Activity
                    Log below.
                  </p>
                </div>
              ) : todaysSchedules.length === 0 ? (
                <div className="policy-empty-state">
                  <strong>No practicals scheduled today</strong>
                  <p>No daily, weekday-matched, or dated schedules apply for today&apos;s filters.</p>
                </div>
              ) : (
                <div className="policy-table-wrap">
                  <table className="policy-table">
                    <thead>
                      <tr>
                        <th>Session</th>
                        <th>Laboratory</th>
                        <th>Time Window</th>
                        <th>Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {todaysSchedules.map((schedule) => {
                        const timing = scheduleTimingState(schedule, nowDate);
                        const meta = [
                          getScheduleSubjectLabel(schedule),
                          getScheduleBatchLabel(schedule),
                        ]
                          .filter(Boolean)
                          .join(' · ');
                        return (
                          <tr key={schedule.schedule_id}>
                            <td>
                              <strong>{schedule.schedule_name}</strong>
                              <small>{meta || formatScheduleCadence(schedule)}</small>
                            </td>
                            <td>{labMap[schedule.lab_id]?.name ?? schedule.lab_id}</td>
                            <td>
                              {formatScheduleTime(schedule.start_time)}–
                              {formatScheduleTime(schedule.end_time)}
                            </td>
                            <td>
                              <span className={timing.badgeClass}>{timing.label}</span>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          </div>

          {/* Scheduled vs Unscheduled Activity (from /api/v1/activity/reports) */}
          <section className="policy-panel" style={{ marginBottom: 18 }}>
            <div className="policy-panel-title">
              <div>
                <h2>Scheduled vs. Unscheduled Activity</h2>
                <p>
                  {activityItems.length} events shown ({activityTotal} total in backend report ·{' '}
                  {scheduledEventCount} scheduled · {unscheduledEventCount} unscheduled / general
                  Student Mode)
                </p>
              </div>
              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                {(['ALL', 'SCHEDULED', 'UNSCHEDULED'] as ActivityModeFilter[]).map((mode) => (
                  <button
                    key={mode}
                    type="button"
                    className={`policy-preset-btn${activityModeFilter === mode ? ' is-active' : ''}`}
                    onClick={() => setActivityModeFilter(mode)}
                  >
                    {mode === 'ALL'
                      ? 'All'
                      : mode === 'SCHEDULED'
                        ? 'Scheduled Only'
                        : 'Unscheduled Only'}
                  </button>
                ))}
              </div>
            </div>

            {activityItems.length === 0 ? (
              <div className="policy-empty-state">
                <CheckCircle2 size={24} style={{ color: '#16A34A', margin: '0 auto 8px' }} />
                <strong>No activity recorded in this filter</strong>
                <p>Adjust your lab, workstation, subject, batch, mode, or time window filters.</p>
              </div>
            ) : (
              <div className="policy-table-wrap">
                <table className="policy-table">
                  <thead>
                    <tr>
                      <th>Time</th>
                      <th>Workstation</th>
                      <th>Attribution &amp; Batch</th>
                      <th>Process / Event</th>
                      <th>User / Identity</th>
                      <th>Related Alert</th>
                    </tr>
                  </thead>
                  <tbody>
                    {activityItems.slice(0, activityDisplayLimit).map((item) => {
                      const dev = deviceMap[item.device_id];
                      const processName =
                        typeof item.details?.process_name === 'string'
                          ? item.details.process_name
                          : null;
                      const isScheduled = item.attribution_status === 'SCHEDULED';
                      const subBatch = [
                        item.subject_name || item.subject_ref,
                        item.batch_name || item.batch_ref,
                      ]
                        .filter(Boolean)
                        .join(' · ');

                      return (
                        <tr key={item.event_id}>
                          <td>{formatDateTime(item.occurred_at)}</td>
                          <td>
                            <strong>{dev?.pc_number ?? item.device_id}</strong>
                            <small>
                              {item.lab_id
                                ? (labMap[item.lab_id]?.name ?? dev?.lab_name ?? item.lab_id)
                                : 'All Labs'}
                            </small>
                          </td>
                          <td>
                            {isScheduled ? (
                              <>
                                <span className="policy-badge policy-badge--active">
                                  Scheduled Practical
                                </span>
                                <small>{item.schedule_name ?? item.schedule_id}</small>
                                {subBatch && <small>{subBatch}</small>}
                              </>
                            ) : (
                              <>
                                <span className="policy-badge policy-badge--disabled">
                                  Unscheduled Activity
                                </span>
                                <small>Backend-attributed General Mode</small>
                              </>
                            )}
                          </td>
                          <td>
                            <strong>{processName ?? item.event_type}</strong>
                            <small>
                              {item.event_type}
                              {item.severity ? ` · ${item.severity}` : ''}
                            </small>
                          </td>
                          <td>
                            {canSeeUsernames ? (
                              <strong>{item.subject_username || 'Not reported'}</strong>
                            ) : (
                              <span style={{ color: '#64748B', fontStyle: 'italic' }}>
                                Username hidden for your role
                              </span>
                            )}
                            <small>Student: Unmapped</small>
                          </td>
                          <td>
                            {item.alert_id ? (
                              canFetchAlerts ? (
                                <Link
                                  to={buildActivityAlertLink(item)}
                                  className="policy-action-btn"
                                  style={{ textDecoration: 'none' }}
                                >
                                  Open Alert <ExternalLink size={12} />
                                </Link>
                              ) : (
                                <span className={alertSeverityBadgeClass(item.alert_severity)}>
                                  {item.alert_title || 'Linked Alert'}
                                </span>
                              )
                            ) : (
                              <span style={{ color: '#64748B', fontSize: 11 }}>No alert</span>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
                {activityItems.length > activityDisplayLimit && (
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 10 }}>
                    <span style={{ fontSize: 12, color: '#64748B' }}>
                      Showing {Math.min(activityDisplayLimit, activityItems.length)} of {activityItems.length} loaded events
                    </span>
                    <button
                      type="button"
                      className="policy-action-btn"
                      onClick={() => setActivityDisplayLimit((prev) => prev + 25)}
                    >
                      Show more activity
                    </button>
                  </div>
                )}
              </div>
            )}
          </section>

          {/* Live Lab Activity & Security Alerts */}
          <div className="schedule-lower-grid" style={{ marginTop: 0 }}>
            <section className="policy-panel">
              <div className="policy-panel-title">
                <div>
                  <h2>Lab Activity &amp; Workstation Feed</h2>
                  <p>
                    {canFetchLabsDevices
                      ? inspectedDevice
                        ? `Inspecting ${inspectedDevice.pc_number} (${inspectedDevice.lab_name})`
                        : 'Select a workstation to view applications, web domains, and file activity'
                      : 'Per-workstation live inspection requires Faculty or Lab Admin endpoint permission'}
                  </p>
                </div>
                <Activity size={17} style={{ color: '#4338E8' }} />
              </div>

              {!canFetchLabsDevices ? (
                <div className="policy-empty-state">
                  <strong>Application usage feed shown above</strong>
                  <p>
                    Live workstation heartbeats (<code>/api/v1/devices</code>) and per-device raw
                    browser/file logs are restricted to <code>FACULTY</code>,{' '}
                    <code>LAB_ADMIN</code>, and <code>SUPER_ADMIN</code> on the backend.
                  </p>
                </div>
              ) : filteredDevices.length === 0 ? (
                <div className="policy-empty-state">
                  <strong>No workstations in scope</strong>
                  <p>Enroll or assign workstations to this laboratory filter.</p>
                </div>
              ) : (
                <>
                  <div className="policy-chip-row" style={{ marginBottom: 12 }}>
                    {filteredDevices.map((dev) => (
                      <button
                        key={dev.device_id}
                        type="button"
                        className={`policy-preset-btn${inspectDeviceId === dev.device_id ? ' is-active' : ''}`}
                        onClick={() => setInspectDeviceId(dev.device_id)}
                      >
                        {dev.pc_number} · {dev.state}
                      </button>
                    ))}
                  </div>

                  {inspectedDevice && (
                    <div
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        flexWrap: 'wrap',
                        gap: 8,
                        marginBottom: 12,
                        fontSize: 11,
                        color: '#64748B',
                      }}
                    >
                      <span>
                        State: <strong style={{ color: '#172033' }}>{inspectedDevice.state}</strong>
                      </span>
                      <span>Idle: {formatIdleSeconds(inspectedDevice.activity?.idle_seconds)}</span>
                      <span>
                        CPU:{' '}
                        {inspectedDevice.telemetry?.cpu_percent != null
                          ? `${Math.round(inspectedDevice.telemetry.cpu_percent)}%`
                          : 'N/A'}
                      </span>
                    </div>
                  )}

                  <div style={{ display: 'flex', gap: 6, marginBottom: 12 }}>
                    {(['Applications', 'Web Activity', 'File Activity'] as TelemetryTab[]).map(
                      (tab) => (
                        <button
                          key={tab}
                          type="button"
                          className={`policy-preset-btn${telemetryTab === tab ? ' is-active' : ''}`}
                          onClick={() => setTelemetryTab(tab)}
                        >
                          {tab === 'Applications' && <Monitor size={12} />}
                          {tab === 'Web Activity' && <Globe size={12} />}
                          {tab === 'File Activity' && <FileText size={12} />} {tab}
                        </button>
                      ),
                    )}
                  </div>

                  {telemetryLoading ? (
                    <div style={{ padding: 18, color: '#64748B', fontSize: 12 }}>
                      Loading {telemetryTab.toLowerCase()}…
                    </div>
                  ) : telemetryError ? (
                    <div className="schedule-error-banner" role="alert">
                      <AlertTriangle size={15} />
                      <span>{telemetryError}</span>
                    </div>
                  ) : telemetryTab === 'Applications' ? (
                    filteredApps.length === 0 ? (
                      <div className="policy-empty-state">
                        <strong>No application usage in selected window</strong>
                      </div>
                    ) : (
                      <div className="policy-table-wrap">
                        <table className="policy-table">
                          <thead>
                            <tr>
                              <th>Process</th>
                              <th>Started</th>
                              <th>Duration</th>
                            </tr>
                          </thead>
                          <tbody>
                            {filteredApps.slice(0, telemetryDisplayLimit).map((item) => (
                              <tr key={item.event_id}>
                                <td>
                                  <code>{item.process_name}</code>
                                </td>
                                <td>{formatDateTime(item.started_at)}</td>
                                <td>
                                  {item.duration_seconds == null
                                    ? 'Active / N/A'
                                    : `${Math.max(1, Math.round(item.duration_seconds / 60))}m`}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )
                  ) : telemetryTab === 'Web Activity' ? (
                    filteredWeb.length === 0 ? (
                      <div className="policy-empty-state">
                        <strong>No web activity in selected window</strong>
                      </div>
                    ) : (
                      <div className="policy-table-wrap">
                        <table className="policy-table">
                          <thead>
                            <tr>
                              <th>Browser</th>
                              <th>Domain</th>
                              <th>Timestamp</th>
                            </tr>
                          </thead>
                          <tbody>
                            {filteredWeb.slice(0, telemetryDisplayLimit).map((item) => (
                              <tr key={item.event_id}>
                                <td>{item.browser}</td>
                                <td>{item.domain || 'Not reported'}</td>
                                <td>{formatDateTime(item.timestamp)}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )
                  ) : filteredFiles.length === 0 ? (
                    <div className="policy-empty-state">
                      <strong>No file activity in selected window</strong>
                    </div>
                  ) : (
                    <div className="policy-table-wrap">
                      <table className="policy-table">
                        <thead>
                          <tr>
                            <th>Operation</th>
                            <th>Process</th>
                            <th>Timestamp</th>
                          </tr>
                        </thead>
                        <tbody>
                          {filteredFiles.slice(0, telemetryDisplayLimit).map((item) => (
                            <tr key={item.event_id}>
                              <td>{item.operation}</td>
                              <td>{item.process_name || 'Not reported'}</td>
                              <td>{formatDateTime(item.timestamp)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                  {((telemetryTab === 'Applications' && filteredApps.length > telemetryDisplayLimit) ||
                    (telemetryTab === 'Web Activity' && filteredWeb.length > telemetryDisplayLimit) ||
                    (telemetryTab === 'File Activity' && filteredFiles.length > telemetryDisplayLimit)) && (
                    <div style={{ marginTop: 10, display: 'flex', justifyContent: 'flex-end' }}>
                      <button
                        type="button"
                        className="policy-action-btn"
                        onClick={() => setTelemetryDisplayLimit((prev) => prev + 15)}
                      >
                        Show more telemetry rows
                      </button>
                    </div>
                  )}
                </>
              )}
            </section>

            <section className="policy-panel">
              <div className="policy-panel-title">
                <div>
                  <h2>Security Alerts</h2>
                  <p>
                    {alertsLoaded
                      ? 'Live security alerts with acknowledgement & resolution actions'
                      : 'Security alerts correlated from backend activity report items'}
                  </p>
                </div>
                <ShieldCheck size={17} style={{ color: '#D97706' }} />
              </div>

              {alertsLoaded ? (
                filteredAlerts.length === 0 ? (
                  <div className="policy-empty-state">
                    <CheckCircle2 size={24} style={{ color: '#16A34A', margin: '0 auto 8px' }} />
                    <strong>No security alerts in this filter</strong>
                    <p>All clear across the selected laboratory and time window.</p>
                  </div>
                ) : (
                  <div style={{ display: 'grid', gap: 10 }}>
                    {filteredAlerts.slice(0, alertsDisplayLimit).map((alert) => {
                      const statusUpper = alert.status.toUpperCase();
                      const isBusy = busyAlertId === alert.alert_id;
                      const safeDescription = sanitizeAlertDescription(alert);
                      return (
                        <div
                          key={alert.alert_id}
                          style={{
                            padding: 12,
                            borderRadius: 10,
                            border: '1px solid #E2E8F0',
                            background: '#F8FAFC',
                          }}
                        >
                          <div
                            style={{
                              display: 'flex',
                              justifyContent: 'space-between',
                              alignItems: 'center',
                              gap: 8,
                              flexWrap: 'wrap',
                            }}
                          >
                            <strong style={{ color: '#172033', fontSize: 13 }}>{alert.title}</strong>
                            <div style={{ display: 'flex', gap: 6 }}>
                              <span className={alertSeverityBadgeClass(alert.severity)}>
                                {alert.severity}
                              </span>
                              <span className={alertStatusBadgeClass(alert.status)}>
                                {alert.status}
                              </span>
                            </div>
                          </div>
                          <p style={{ color: '#334155', fontSize: 12, margin: '6px 0' }}>
                            {safeDescription}
                          </p>
                          <div
                            style={{
                              display: 'flex',
                              justifyContent: 'space-between',
                              alignItems: 'center',
                              flexWrap: 'wrap',
                              gap: 8,
                              fontSize: 11,
                              color: '#64748B',
                            }}
                          >
                            <span>
                              {alert.pc_number || alert.device_id || 'System'} ·{' '}
                              {alert.lab_name || alert.lab_id || 'All Labs'} ·{' '}
                              {formatDateTime(alert.created_at)}
                            </span>
                            <div style={{ display: 'flex', gap: 6 }}>
                              {canTriageAlerts && statusUpper === 'OPEN' && (
                                <button
                                  type="button"
                                  className="policy-action-btn"
                                  disabled={isBusy}
                                  onClick={() => void handleAlertTransition(alert, 'acknowledge')}
                                >
                                  <Check size={12} /> Acknowledge
                                </button>
                              )}
                              {canTriageAlerts &&
                                (statusUpper === 'OPEN' || statusUpper === 'ACKNOWLEDGED') && (
                                  <button
                                    type="button"
                                    className="policy-action-btn"
                                    disabled={isBusy}
                                    onClick={() => void handleAlertTransition(alert, 'resolve')}
                                  >
                                    <ShieldCheck size={12} /> Resolve
                                  </button>
                                )}
                              <Link
                                to={`/alerts?category=Security&alert_id=${encodeURIComponent(alert.alert_id)}`}
                                className="policy-action-btn"
                                style={{ textDecoration: 'none' }}
                              >
                                Details <ExternalLink size={12} />
                              </Link>
                            </div>
                          </div>
                        </div>
                      );
                    })}
                    {filteredAlerts.length > alertsDisplayLimit && (
                      <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 4 }}>
                        <button
                          type="button"
                          className="policy-action-btn"
                          onClick={() => setAlertsDisplayLimit((prev) => prev + 12)}
                        >
                          Show more alerts ({filteredAlerts.length - alertsDisplayLimit} remaining)
                        </button>
                      </div>
                    )}
                  </div>
                )
              ) : reportAlertItems.length === 0 ? (
                <div className="policy-empty-state">
                  <CheckCircle2 size={24} style={{ color: '#16A34A', margin: '0 auto 8px' }} />
                  <strong>No linked security alerts in selected report window</strong>
                </div>
              ) : (
                <div style={{ display: 'grid', gap: 10 }}>
                  {reportAlertItems.map((item) => (
                    <div
                      key={item.alert_id ?? item.event_id}
                      style={{
                        padding: 12,
                        borderRadius: 10,
                        border: '1px solid #E2E8F0',
                        background: '#F8FAFC',
                      }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
                        <strong style={{ color: '#172033', fontSize: 13 }}>
                          {item.alert_title || 'Restricted application detected'}
                        </strong>
                        <span className={alertSeverityBadgeClass(item.alert_severity)}>
                          {item.alert_severity || item.severity || 'WARNING'}
                        </span>
                      </div>
                      <div style={{ color: '#64748B', fontSize: 11, marginTop: 4 }}>
                        Workstation {item.device_id} · Lab {item.lab_id ?? 'Unmapped'} ·{' '}
                        {formatDateTime(item.occurred_at)}
                      </div>
                      <div style={{ color: '#64748B', fontSize: 11, marginTop: 4 }}>
                        Alert triage actions require LAB_ADMIN or SUPER_ADMIN on backend alerts API.
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>
        </>
      )}
    </div>
  );
}
