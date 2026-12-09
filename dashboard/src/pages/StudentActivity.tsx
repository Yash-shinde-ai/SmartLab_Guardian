import { useEffect, useMemo, useRef, useState } from 'react';
import { useLocation } from 'react-router-dom';
import {
  Activity,
  ChevronLeft,
  ChevronRight,
  Clock,
  ExternalLink,
  FileText,
  Filter,
  Globe,
  Info,
  MonitorSmartphone,
  RefreshCw,
  Search,
  ShieldCheck,
  X,
} from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { ApiClient } from '../services/api';
import type {
  ActivityApplication,
  DashboardDevice,
  DomainAnalyticsRow,
  FileActivity,
  Lab,
  MonitoringAnalyticsResponse,
  PolicyDisclosureSummary,
  WebActivity,
} from '../types/models';
import './StudentActivity.css';

type ActivityTab = 'Applications' | 'Web Activity' | 'File Activity';
type DrawerState =
  | { kind: 'domain'; domain: string; analyticsRow?: DomainAnalyticsRow | null; sample?: WebActivity | null }
  | { kind: 'workstation'; deviceId: string }
  | null;

const PAGE_SIZE = 25;

function formatDate(value: string | null | undefined): string {
  if (!value) return 'Not reported';
  const timestamp = new Date(value);
  return Number.isNaN(timestamp.getTime()) ? 'Timestamp unavailable' : timestamp.toLocaleString();
}

function formatDuration(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds)) return '0s';
  const rounded = Math.max(0, Math.round(seconds));
  if (rounded < 60) return `${rounded}s`;
  const mins = Math.floor(rounded / 60);
  const remSec = rounded % 60;
  if (mins < 60) return remSec > 0 ? `${mins}m ${remSec}s` : `${mins}m`;
  const hours = Math.floor(mins / 60);
  const remMin = mins % 60;
  return remMin > 0 ? `${hours}h ${remMin}m` : `${hours}h`;
}

function isSafeHttpUrl(url: string | null | undefined): url is string {
  if (!url) return false;
  return url.startsWith('https://') || url.startsWith('http://');
}

function sortNewest<T>(items: T[], timestamp: (item: T) => string | null | undefined): T[] {
  return [...items].sort((a, b) => {
    const aTime = Date.parse(timestamp(a) ?? '');
    const bTime = Date.parse(timestamp(b) ?? '');
    return (Number.isFinite(bTime) ? bTime : 0) - (Number.isFinite(aTime) ? aTime : 0);
  });
}

function stateTone(state: string | undefined): string {
  switch ((state ?? 'UNKNOWN').toUpperCase()) {
    case 'ACTIVE':
    case 'ONLINE':
      return 'activity-status activity-status--success';
    case 'IDLE':
    case 'BACKGROUND_WORK':
      return 'activity-status activity-status--warning';
    case 'OFFLINE':
    case 'ABSENT':
      return 'activity-status activity-status--critical';
    default:
      return 'activity-status activity-status--neutral';
  }
}

function classificationBadgeClass(classification: string | undefined): string {
  switch ((classification ?? 'NEUTRAL').toUpperCase()) {
    case 'ACADEMIC':
      return 'activity-badge activity-badge--academic';
    case 'PRODUCTIVITY':
      return 'activity-badge activity-badge--productivity';
    case 'NON_ACADEMIC':
      return 'activity-badge activity-badge--non_academic';
    case 'RESTRICTED':
      return 'activity-badge activity-badge--restricted';
    default:
      return 'activity-badge activity-badge--neutral';
  }
}

function statusBadgeClass(status: string | undefined): string {
  switch ((status ?? '').toUpperCase()) {
    case 'ACTIVE':
    case 'COMPLETED':
      return 'activity-badge activity-badge--academic';
    case 'BLOCKED':
      return 'activity-badge activity-badge--restricted';
    case 'IDLE':
    case 'PAUSED':
    case 'INTERRUPTED':
      return 'activity-badge activity-badge--non_academic';
    default:
      return 'activity-badge activity-badge--neutral';
  }
}

function operationBadgeClass(op: string | undefined): string {
  switch ((op ?? '').toUpperCase()) {
    case 'FILE_CREATE':
      return 'activity-badge activity-badge--academic';
    case 'FILE_RENAME':
      return 'activity-badge activity-badge--info';
    case 'FILE_DELETE':
      return 'activity-badge activity-badge--restricted';
    case 'FILE_MODIFY':
      return 'activity-badge activity-badge--non_academic';
    default:
      return 'activity-badge activity-badge--neutral';
  }
}

function toIsoStartOfDay(dateStr: string): string | undefined {
  if (!dateStr) return undefined;
  const dt = new Date(`${dateStr}T00:00:00`);
  return Number.isNaN(dt.getTime()) ? undefined : dt.toISOString();
}

function toIsoEndOfDay(dateStr: string): string | undefined {
  if (!dateStr) return undefined;
  const dt = new Date(`${dateStr}T23:59:59.999`);
  return Number.isNaN(dt.getTime()) ? undefined : dt.toISOString();
}

export default function StudentActivity() {
  const location = useLocation();
  const [devices, setDevices] = useState<DashboardDevice[]>([]);
  const [labs, setLabs] = useState<Lab[]>([]);
  const [selectedLabId, setSelectedLabId] = useState('');
  const [deviceId, setDeviceId] = useState('');
  const [activeTab, setActiveTab] = useState<ActivityTab>('Applications');

  const [applications, setApplications] = useState<ActivityApplication[]>([]);
  const [webActivity, setWebActivity] = useState<WebActivity[]>([]);
  const [webTotal, setWebTotal] = useState(0);
  const [fileActivity, setFileActivity] = useState<FileActivity[]>([]);
  const [fileTotal, setFileTotal] = useState(0);
  const [analytics, setAnalytics] = useState<MonitoringAnalyticsResponse | null>(null);
  const [disclosure, setDisclosure] = useState<PolicyDisclosureSummary | null>(null);

  // Filters & controls
  const [search, setSearch] = useState('');
  const [studentFilter, setStudentFilter] = useState('');
  const [browserFilter, setBrowserFilter] = useState('');
  const [domainFilter, setDomainFilter] = useState('');
  const [classificationFilter, setClassificationFilter] = useState('');
  const [operationFilter, setOperationFilter] = useState('');
  const [startDate, setStartDate] = useState('');
  const [endDate, setEndDate] = useState('');
  const [pageOffset, setPageOffset] = useState(0);

  // View toggles
  const [trendMode, setTrendMode] = useState<'daily' | 'weekly'>('daily');
  const [websiteRankMode, setWebsiteRankMode] = useState<'active' | 'visits'>('active');
  const [drawer, setDrawer] = useState<DrawerState>(null);

  const [devicesLoading, setDevicesLoading] = useState(true);
  const [activityLoading, setActivityLoading] = useState(false);
  const [deviceError, setDeviceError] = useState<string | null>(null);
  const [activityError, setActivityError] = useState<string | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const activityRequestSeq = useRef(0);
  const tabs: ActivityTab[] = ['Applications', 'Web Activity', 'File Activity'];

  const supportsUnifiedMonitoring = typeof ApiClient.getMonitoringWebActivity === 'function';

  useEffect(() => {
    let active = true;
    const requestedDevice = new URLSearchParams(location.search || window.location.search).get('device');
    const requestedLab = new URLSearchParams(location.search || window.location.search).get('lab');
    setDevicesLoading(true);
    setDeviceError(null);

    const loadLabs = typeof ApiClient.getLabs === 'function'
      ? ApiClient.getLabs().catch(() => [] as Lab[])
      : Promise.resolve([] as Lab[]);

    void Promise.all([ApiClient.getDevices(), loadLabs])
      .then(([deviceList, labList]) => {
        if (!active) return;
        setDevices(deviceList);
        setLabs(labList);
        if (requestedLab) {
          setSelectedLabId(requestedLab);
        }
        const matched = requestedDevice
          ? deviceList.find((item) => item.device_id === requestedDevice)?.device_id
          : undefined;
        setDeviceId((current) => matched || (current === '__ALL__' ? '__ALL__' : current) || deviceList[0]?.device_id || '');
      })
      .catch((loadError: unknown) => {
        if (!active) return;
        setDeviceError(loadError instanceof Error ? loadError.message : 'Unable to load workstations.');
      })
      .finally(() => {
        if (active) setDevicesLoading(false);
      });
    return () => {
      active = false;
    };
  }, [location.search]);

  useEffect(() => {
    const seq = ++activityRequestSeq.current;
    const effectiveDevice = deviceId === '__ALL__' ? undefined : deviceId || undefined;
    const hasScope = Boolean(effectiveDevice || selectedLabId || deviceId === '__ALL__');
    if (!hasScope && devices.length === 0) {
      setApplications([]);
      setWebActivity([]);
      setFileActivity([]);
      setWebTotal(0);
      setFileTotal(0);
      setActivityLoading(false);
      return;
    }

    setActivityLoading(true);
    setActivityError(null);

    const startIso = toIsoStartOfDay(startDate);
    const endIso = toIsoEndOfDay(endDate);

    const analyticsPromise = typeof ApiClient.getMonitoringAnalytics === 'function'
      ? ApiClient.getMonitoringAnalytics({
          lab_id: selectedLabId || undefined,
          device_id: effectiveDevice,
          browser: browserFilter || undefined,
          classification: classificationFilter || undefined,
          start_time: startIso,
          end_time: endIso,
        })
          .then((res) => {
            if (seq === activityRequestSeq.current) {
              setAnalytics(res);
              setDisclosure(res.policy_disclosure);
            }
          })
          .catch(() => {
            // Non-fatal fallback if analytics unavailable on older server
          })
      : Promise.resolve();

    let tabRequest: Promise<void>;
    if (activeTab === 'Applications') {
      const targetDevice = effectiveDevice || devices[0]?.device_id;
      if (!targetDevice) {
        setApplications([]);
        tabRequest = Promise.resolve();
      } else {
        tabRequest = ApiClient.getApplications(targetDevice).then((rows) => {
          if (seq === activityRequestSeq.current) setApplications(rows);
        });
      }
    } else if (activeTab === 'Web Activity') {
      if (supportsUnifiedMonitoring) {
        tabRequest = ApiClient.getMonitoringWebActivity({
          lab_id: selectedLabId || undefined,
          device_id: effectiveDevice,
          student: studentFilter.trim() || undefined,
          browser: browserFilter || undefined,
          domain: domainFilter.trim() || undefined,
          classification: classificationFilter || undefined,
          start_time: startIso,
          end_time: endIso,
          q: search.trim() || undefined,
          limit: PAGE_SIZE,
          offset: pageOffset,
        }).then((res) => {
          if (seq === activityRequestSeq.current) {
            setWebActivity(res.items);
            setWebTotal(res.total);
          }
        });
      } else if (effectiveDevice) {
        tabRequest = ApiClient.getWebActivity(effectiveDevice).then((rows) => {
          if (seq === activityRequestSeq.current) {
            setWebActivity(rows);
            setWebTotal(rows.length);
          }
        });
      } else {
        setWebActivity([]);
        setWebTotal(0);
        tabRequest = Promise.resolve();
      }
    } else if (typeof ApiClient.getMonitoringFileActivity === 'function') {
      tabRequest = ApiClient.getMonitoringFileActivity({
        lab_id: selectedLabId || undefined,
        device_id: effectiveDevice,
        student: studentFilter.trim() || undefined,
        operation: operationFilter || undefined,
        start_time: startIso,
        end_time: endIso,
        q: search.trim() || undefined,
        limit: PAGE_SIZE,
        offset: pageOffset,
      }).then((res) => {
        if (seq === activityRequestSeq.current) {
          setFileActivity(res.items);
          setFileTotal(res.total);
        }
      });
    } else if (effectiveDevice) {
      tabRequest = ApiClient.getFileActivity(effectiveDevice).then((rows) => {
        if (seq === activityRequestSeq.current) {
          setFileActivity(rows);
          setFileTotal(rows.length);
        }
      });
    } else {
      setFileActivity([]);
      setFileTotal(0);
      tabRequest = Promise.resolve();
    }

    void Promise.all([tabRequest, analyticsPromise])
      .catch((loadError: unknown) => {
        if (seq === activityRequestSeq.current) {
          setActivityError(loadError instanceof Error ? loadError.message : 'Unable to load workstation activity.');
        }
      })
      .finally(() => {
        if (seq === activityRequestSeq.current) setActivityLoading(false);
      });

    return () => {
      activityRequestSeq.current += 1;
    };
  }, [
    activeTab,
    deviceId,
    selectedLabId,
    studentFilter,
    browserFilter,
    domainFilter,
    classificationFilter,
    operationFilter,
    startDate,
    endDate,
    search,
    pageOffset,
    refreshKey,
    devices.length,
    supportsUnifiedMonitoring,
  ]);

  const selectedDevice = devices.find((device) => device.device_id === deviceId);

  const labOptions = useMemo(() => {
    if (labs.length > 0) return labs;
    const seen = new Map<string, Lab>();
    for (const dev of devices) {
      const id = dev.lab_id || dev.lab_name;
      if (id && !seen.has(id)) {
        seen.set(id, {
          lab_id: id,
          name: dev.lab_name || id,
          description: null,
          total_devices: 1,
          online_devices: 0,
        });
      }
    }
    return Array.from(seen.values());
  }, [labs, devices]);

  const visibleDevices = useMemo(() => {
    if (!selectedLabId) return devices;
    return devices.filter((dev) => dev.lab_id === selectedLabId || dev.lab_name === selectedLabId);
  }, [devices, selectedLabId]);

  const filteredApplications = useMemo(
    () =>
      sortNewest(
        applications.filter((item) =>
          `${item.process_name} ${item.device_session_id}`.toLowerCase().includes(search.trim().toLowerCase()),
        ),
        (item) => item.started_at,
      ),
    [applications, search],
  );

  const filteredWebActivity = useMemo(() => {
    if (supportsUnifiedMonitoring) return webActivity;
    const needle = search.trim().toLowerCase();
    return sortNewest(
      webActivity.filter((item) =>
        `${item.browser} ${item.domain ?? ''} ${item.full_url ?? ''} ${item.page_title ?? ''}`
          .toLowerCase()
          .includes(needle),
      ),
      (item) => item.timestamp,
    );
  }, [webActivity, search, supportsUnifiedMonitoring]);

  const filteredFileActivity = useMemo(() => {
    if (typeof ApiClient.getMonitoringFileActivity === 'function') return fileActivity;
    const needle = search.trim().toLowerCase();
    return sortNewest(
      fileActivity.filter((item) =>
        `${item.file_name} ${item.file_extension} ${item.operation} ${item.process_name ?? ''}`
          .toLowerCase()
          .includes(needle),
      ),
      (item) => item.timestamp,
    );
  }, [fileActivity, search]);

  const activeCount =
    activeTab === 'Applications'
      ? filteredApplications.length
      : activeTab === 'Web Activity'
        ? filteredWebActivity.length
        : filteredFileActivity.length;
  const sourceCount =
    activeTab === 'Applications'
      ? applications.length
      : activeTab === 'Web Activity'
        ? webTotal || webActivity.length
        : fileTotal || fileActivity.length;
  const totalForPage = activeTab === 'Web Activity' ? webTotal : activeTab === 'File Activity' ? fileTotal : applications.length;
  const loading = devicesLoading || activityLoading;

  const websiteLeaderboard = useMemo(() => {
    if (!analytics) return [];
    return websiteRankMode === 'active'
      ? analytics.top_websites_by_active_duration
      : analytics.most_visited_websites;
  }, [analytics, websiteRankMode]);

  const maxWebsiteMetric = useMemo(() => {
    if (websiteLeaderboard.length === 0) return 1;
    return Math.max(
      1,
      ...websiteLeaderboard.map((row) =>
        websiteRankMode === 'active' ? row.active_duration_seconds : row.visits,
      ),
    );
  }, [websiteLeaderboard, websiteRankMode]);

  const trendData = useMemo(() => {
    if (!analytics) return [];
    const raw = trendMode === 'daily' ? analytics.daily_trends : analytics.weekly_trends;
    return raw.map((row) => ({
      ...row,
      academic_min: Math.round((row.academic_seconds / 60) * 10) / 10,
      non_academic_min: Math.round((row.non_academic_seconds / 60) * 10) / 10,
      other_min: Math.round((row.other_seconds / 60) * 10) / 10,
    }));
  }, [analytics, trendMode]);

  const hasActiveFilters = Boolean(
    selectedLabId ||
      studentFilter ||
      browserFilter ||
      domainFilter ||
      classificationFilter ||
      operationFilter ||
      startDate ||
      endDate ||
      search,
  );

  function resetFilters() {
    setSelectedLabId('');
    setStudentFilter('');
    setBrowserFilter('');
    setDomainFilter('');
    setClassificationFilter('');
    setOperationFilter('');
    setStartDate('');
    setEndDate('');
    setSearch('');
    setPageOffset(0);
  }

  return (
    <section className="activity-page">
      <header className="activity-header">
        <div>
          <p className="activity-eyebrow">Operational monitoring</p>
          <h1>Workstation Activity</h1>
          <p className="activity-subtitle">
            Event-based web browsing duration, sanitized URLs, and Windows filesystem events from enrolled workstations.
          </p>
        </div>
        <div className="activity-header-actions">
          <label className="activity-device-picker">
            <MonitorSmartphone size={17} aria-hidden="true" />
            <span className="sr-only">Select workstation</span>
            <select
              aria-label="Select workstation"
              value={deviceId}
              onChange={(event) => {
                setDeviceId(event.target.value);
                setPageOffset(0);
              }}
              disabled={devicesLoading || devices.length === 0}
            >
              {supportsUnifiedMonitoring && <option value="__ALL__">All workstations</option>}
              {!supportsUnifiedMonitoring && <option value="">Select workstation</option>}
              {visibleDevices.map((device) => (
                <option key={device.device_id} value={device.device_id}>
                  {device.pc_number} · {device.lab_name}
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            className="activity-button activity-button--secondary"
            onClick={() => setRefreshKey((key) => key + 1)}
            disabled={loading || (!deviceId && !selectedLabId)}
          >
            <RefreshCw size={15} className={loading ? 'activity-spin' : undefined} />
            Refresh
          </button>
        </div>
      </header>

      {disclosure && (
        <section className="activity-privacy-banner" role="region" aria-label="Institutional monitoring policy">
          <div className="activity-privacy-banner__title">
            <ShieldCheck size={16} aria-hidden="true" />
            <span>Institutional Managed-Device Policy Active</span>
          </div>
          <div className="activity-privacy-pills">
            <span className="activity-privacy-pill">
              {disclosure.capture_full_url ? 'Sanitized URLs captured' : 'Domain-only privacy mode'}
            </span>
            {disclosure.incognito_excluded && <span className="activity-privacy-pill">Incognito excluded</span>}
            {disclosure.screenshots_disabled && <span className="activity-privacy-pill">No screenshots</span>}
            {disclosure.keylogging_disabled && <span className="activity-privacy-pill">No keystroke capture</span>}
            <span className="activity-privacy-pill">
              Retention: Web {disclosure.retention_days?.web ?? 30}d · File {disclosure.retention_days?.file ?? 30}d
            </span>
          </div>
        </section>
      )}

      {selectedDevice && (
        <section className="activity-context" aria-label="Workstation status summary">
          <div className="activity-context__identity">
            <MonitorSmartphone size={19} aria-hidden="true" />
            <div>
              <strong>{selectedDevice.pc_number}</strong>
              <span>{selectedDevice.device_name} · {selectedDevice.lab_name}</span>
            </div>
          </div>
          <div className="activity-context__field">
            <span>Current state</span>
            <strong><i className={stateTone(selectedDevice.state)} />{selectedDevice.state || 'UNKNOWN'}</strong>
          </div>
          <div className="activity-context__field">
            <span>Presence</span>
            <strong>{selectedDevice.intelligence?.presence || 'Unavailable'}</strong>
          </div>
          <div className="activity-context__field">
            <span>Workload</span>
            <strong>{selectedDevice.intelligence?.workload_status || 'Unavailable'}</strong>
          </div>
          <div className="activity-context__field">
            <span>Last activity</span>
            <strong>{formatDate(selectedDevice.activity?.recorded_at)}</strong>
          </div>
          <div className="activity-context__field">
            <span>Last contact</span>
            <strong>{formatDate(selectedDevice.last_seen_at)}</strong>
          </div>
          <div className="activity-context__field">
            <span>Telemetry collected</span>
            <strong>{formatDate(selectedDevice.telemetry?.collected_at)}</strong>
          </div>
        </section>
      )}

      {analytics && (
        <>
          <section className="activity-kpis" aria-label="Web and file monitoring summary">
            <article className="activity-kpi-card">
              <span className="activity-kpi-card__label">Total Active Browsing <Clock size={14} /></span>
              <strong className="activity-kpi-card__value">{formatDuration(analytics.total_browsing_seconds)}</strong>
              <span className="activity-kpi-card__sub">{analytics.total_visits} recorded site visits</span>
            </article>
            <article className="activity-kpi-card">
              <span className="activity-kpi-card__label">Academic Browsing</span>
              <strong className="activity-kpi-card__value" style={{ color: 'var(--sg-success, #16A34A)' }}>
                {formatDuration(analytics.academic_seconds)}
              </strong>
              <span className="activity-kpi-card__sub">
                Productivity: {formatDuration(analytics.productivity_seconds)}
              </span>
            </article>
            <article className="activity-kpi-card">
              <span className="activity-kpi-card__label">Non-Academic / Restricted</span>
              <strong className="activity-kpi-card__value" style={{ color: 'var(--sg-warning, #D97706)' }}>
                {formatDuration(analytics.non_academic_seconds + analytics.restricted_seconds)}
              </strong>
              <span className="activity-kpi-card__sub">
                Idle time excluded: {formatDuration(analytics.idle_seconds)}
              </span>
            </article>
            <article className="activity-kpi-card">
              <span className="activity-kpi-card__label">File Events <FileText size={14} /></span>
              <strong className="activity-kpi-card__value">{analytics.file_activity_summary.total_events}</strong>
              <span className="activity-kpi-card__sub">
                +{analytics.file_activity_summary.creates} created · {analytics.file_activity_summary.modifies} modified · {analytics.file_activity_summary.renames} renamed · {analytics.file_activity_summary.deletes} deleted
              </span>
            </article>
          </section>

          <section className="activity-charts-grid" aria-label="Browsing and file analytics">
            <article className="activity-chart-card">
              <div className="activity-chart-card__header">
                <h2>Browsing Trends (Active Minutes)</h2>
                <div className="activity-chart-toggle" role="group" aria-label="Trend granularity">
                  <button
                    type="button"
                    className={trendMode === 'daily' ? 'is-active' : ''}
                    onClick={() => setTrendMode('daily')}
                  >
                    Daily
                  </button>
                  <button
                    type="button"
                    className={trendMode === 'weekly' ? 'is-active' : ''}
                    onClick={() => setTrendMode('weekly')}
                  >
                    Weekly
                  </button>
                </div>
              </div>
              {trendData.length === 0 ? (
                <div className="activity-empty">No time-series browsing trends in selected window.</div>
              ) : (
                <div style={{ width: '100%', height: 220 }}>
                  <ResponsiveContainer width="100%" height={220}>
                    <BarChart data={trendData} margin={{ top: 8, right: 8, left: -12, bottom: 0 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                      <XAxis dataKey="bucket" tick={{ fontSize: 11, fill: '#64748B' }} />
                      <YAxis tick={{ fontSize: 11, fill: '#64748B' }} />
                      <Tooltip />
                      <Legend wrapperStyle={{ fontSize: 11 }} />
                      <Bar dataKey="academic_min" name="Academic (m)" stackId="a" fill="#16A34A" radius={[0, 0, 0, 0]} />
                      <Bar dataKey="other_min" name="Productivity/Other (m)" stackId="a" fill="#4338E8" />
                      <Bar dataKey="non_academic_min" name="Non-Academic (m)" stackId="a" fill="#D97706" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </article>

            <article className="activity-chart-card">
              <div className="activity-chart-card__header">
                <h2>Websites Breakdown</h2>
                <div className="activity-chart-toggle" role="group" aria-label="Website ranking metric">
                  <button
                    type="button"
                    className={websiteRankMode === 'active' ? 'is-active' : ''}
                    onClick={() => setWebsiteRankMode('active')}
                  >
                    By Active Duration
                  </button>
                  <button
                    type="button"
                    className={websiteRankMode === 'visits' ? 'is-active' : ''}
                    onClick={() => setWebsiteRankMode('visits')}
                  >
                    Most Visited
                  </button>
                </div>
              </div>
              {websiteLeaderboard.length === 0 ? (
                <div className="activity-empty">No recorded website visits yet.</div>
              ) : (
                <div className="activity-domain-list">
                  {websiteLeaderboard.slice(0, 6).map((row) => {
                    const metric = websiteRankMode === 'active' ? row.active_duration_seconds : row.visits;
                    const pct = Math.max(6, Math.round((metric / maxWebsiteMetric) * 100));
                    return (
                      <button
                        key={row.domain}
                        type="button"
                        className="activity-domain-row"
                        onClick={() => setDrawer({ kind: 'domain', domain: row.domain, analyticsRow: row })}
                      >
                        <div className="activity-domain-row__top">
                          <span>
                            <strong>{row.domain}</strong>{' '}
                            <span className={classificationBadgeClass(row.classification)}>{row.classification}</span>
                          </span>
                          <span className="activity-duration">
                            {formatDuration(row.active_duration_seconds)} · {row.visits} visits
                          </span>
                        </div>
                        <div className="activity-domain-row__bar">
                          <div className="activity-domain-row__fill" style={{ width: `${pct}%` }} />
                        </div>
                      </button>
                    );
                  })}
                </div>
              )}
            </article>
          </section>
        </>
      )}

      <section className="activity-panel">
        <div className="activity-panel__toolbar">
          <div className="activity-tabs" role="tablist" aria-label="Activity types">
            {tabs.map((tab) => (
              <button
                key={tab}
                type="button"
                role="tab"
                aria-selected={activeTab === tab}
                onClick={() => {
                  setActiveTab(tab);
                  setSearch('');
                  setPageOffset(0);
                }}
                className={activeTab === tab ? 'is-active' : ''}
              >
                {tab}
              </button>
            ))}
          </div>
          <label className="activity-search">
            <Search size={16} aria-hidden="true" />
            <span className="sr-only">Search {activeTab.toLowerCase()}</span>
            <input
              value={search}
              onChange={(event) => {
                setSearch(event.target.value);
                setPageOffset(0);
              }}
              placeholder={`Search ${activeTab.toLowerCase()}...`}
              disabled={!deviceId && !selectedLabId}
            />
          </label>
        </div>

        {supportsUnifiedMonitoring && activeTab !== 'Applications' && (
          <div className="activity-filters-grid" role="group" aria-label="Monitoring filters">
            <label className="activity-filter-field">
              <span>Lab</span>
              <select
                aria-label="Filter by lab"
                value={selectedLabId}
                onChange={(event) => {
                  setSelectedLabId(event.target.value);
                  setPageOffset(0);
                }}
              >
                <option value="">All labs</option>
                {labOptions.map((lab) => (
                  <option key={lab.lab_id} value={lab.lab_id}>{lab.name}</option>
                ))}
              </select>
            </label>
            <label className="activity-filter-field">
              <span>Student / Session</span>
              <input
                aria-label="Filter by student or session"
                value={studentFilter}
                onChange={(event) => {
                  setStudentFilter(event.target.value);
                  setPageOffset(0);
                }}
                placeholder="Username or session..."
              />
            </label>
            {activeTab === 'Web Activity' && (
              <>
                <label className="activity-filter-field">
                  <span>Browser</span>
                  <select
                    aria-label="Filter by browser"
                    value={browserFilter}
                    onChange={(event) => {
                      setBrowserFilter(event.target.value);
                      setPageOffset(0);
                    }}
                  >
                    <option value="">All browsers</option>
                    <option value="Chrome">Chrome</option>
                    <option value="Edge">Edge</option>
                    <option value="Firefox">Firefox</option>
                  </select>
                </label>
                <label className="activity-filter-field">
                  <span>Website / Domain</span>
                  <input
                    aria-label="Filter by domain"
                    value={domainFilter}
                    onChange={(event) => {
                      setDomainFilter(event.target.value);
                      setPageOffset(0);
                    }}
                    placeholder="e.g. docs.python.org"
                  />
                </label>
                <label className="activity-filter-field">
                  <span>Classification</span>
                  <select
                    aria-label="Filter by classification"
                    value={classificationFilter}
                    onChange={(event) => {
                      setClassificationFilter(event.target.value);
                      setPageOffset(0);
                    }}
                  >
                    <option value="">All classes</option>
                    <option value="ACADEMIC">ACADEMIC</option>
                    <option value="PRODUCTIVITY">PRODUCTIVITY</option>
                    <option value="NEUTRAL">NEUTRAL</option>
                    <option value="NON_ACADEMIC">NON_ACADEMIC</option>
                    <option value="RESTRICTED">RESTRICTED</option>
                  </select>
                </label>
              </>
            )}
            {activeTab === 'File Activity' && (
              <label className="activity-filter-field">
                <span>File Operation</span>
                <select
                  aria-label="Filter by file operation"
                  value={operationFilter}
                  onChange={(event) => {
                    setOperationFilter(event.target.value);
                    setPageOffset(0);
                  }}
                >
                  <option value="">All operations</option>
                  <option value="FILE_CREATE">FILE_CREATE</option>
                  <option value="FILE_MODIFY">FILE_MODIFY</option>
                  <option value="FILE_RENAME">FILE_RENAME</option>
                  <option value="FILE_DELETE">FILE_DELETE</option>
                </select>
              </label>
            )}
            <label className="activity-filter-field">
              <span>From Date</span>
              <input
                type="date"
                aria-label="Start date"
                value={startDate}
                onChange={(event) => {
                  setStartDate(event.target.value);
                  setPageOffset(0);
                }}
              />
            </label>
            <label className="activity-filter-field">
              <span>To Date</span>
              <input
                type="date"
                aria-label="End date"
                value={endDate}
                onChange={(event) => {
                  setEndDate(event.target.value);
                  setPageOffset(0);
                }}
              />
            </label>
            {hasActiveFilters && (
              <button type="button" className="activity-button" onClick={resetFilters}>
                <Filter size={14} /> Reset Filters
              </button>
            )}
          </div>
        )}

        {deviceError && (
          <div role="alert" className="activity-message activity-message--error">
            Unable to load workstations: {deviceError}
          </div>
        )}
        {activityError && (
          <div role="alert" className="activity-message activity-message--error">
            Unable to load activity: {activityError}
          </div>
        )}
        {loading && (
          <div className="activity-empty" role="status">
            <Activity size={18} /> Loading reported activity...
          </div>
        )}
        {!loading && !deviceError && !deviceId && !selectedLabId && (
          <div className="activity-empty">
            <MonitorSmartphone size={20} />No registered workstation is available.
          </div>
        )}

        {activeTab === 'Applications' && !loading && !activityError && filteredApplications.length > 0 && (
          <div className="activity-table-wrap">
            <table className="activity-table">
              <thead>
                <tr>
                  <th>Application</th>
                  <th>Workstation</th>
                  <th>Started</th>
                  <th>Ended</th>
                  <th>Duration</th>
                </tr>
              </thead>
              <tbody>
                {filteredApplications.map((item) => (
                  <tr key={item.event_id}>
                    <td>
                      <span className="activity-primary-cell">{item.process_name || 'Not reported'}</span>
                      <small>Session {item.device_session_id}</small>
                    </td>
                    <td>
                      <button
                        type="button"
                        className="activity-link-btn"
                        onClick={() => setDrawer({ kind: 'workstation', deviceId: item.device_id })}
                      >
                        {item.device_id}
                      </button>
                    </td>
                    <td>{formatDate(item.started_at)}</td>
                    <td>{formatDate(item.ended_at)}</td>
                    <td><span className="activity-duration">{formatDuration(item.duration_seconds)}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {activeTab === 'Web Activity' && !loading && !activityError && filteredWebActivity.length > 0 && (
          <div className="activity-table-wrap">
            <table className="activity-table">
              <thead>
                <tr>
                  <th>Student / Session</th>
                  <th>Workstation</th>
                  <th>Browser</th>
                  <th>Website / Domain</th>
                  <th>URL</th>
                  <th>Page Title</th>
                  <th>Visit Start</th>
                  <th>Last Activity</th>
                  <th>Active Duration</th>
                  <th>Classification</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {filteredWebActivity.map((item) => {
                  const displayUrl = item.full_url || item.url_path;
                  return (
                    <tr key={item.event_id}>
                      <td>
                        <span className="activity-primary-cell">
                          {item.subject_username || 'Protected (Role Scope)'}
                        </span>
                        <small>{item.device_session_id ? `Session ${item.device_session_id.slice(0, 8)}` : 'Direct extension'}</small>
                      </td>
                      <td>
                        <button
                          type="button"
                          className="activity-link-btn"
                          onClick={() => setDrawer({ kind: 'workstation', deviceId: item.device_id })}
                        >
                          {item.device_id}
                        </button>
                        {item.lab_name && <small>{item.lab_name}</small>}
                      </td>
                      <td>{item.browser || 'Not reported'}</td>
                      <td>
                        {item.domain ? (
                          <button
                            type="button"
                            className="activity-link-btn"
                            onClick={() =>
                              setDrawer({
                                kind: 'domain',
                                domain: item.domain!,
                                sample: item,
                              })
                            }
                          >
                            <Globe size={13} aria-hidden="true" />
                            {item.domain}
                          </button>
                        ) : (
                          'Not reported'
                        )}
                      </td>
                      <td className="activity-url-cell" title={displayUrl ?? 'Omitted by institutional privacy policy'}>
                        {displayUrl ? (
                          isSafeHttpUrl(displayUrl) ? (
                            <a href={displayUrl} target="_blank" rel="noopener noreferrer" className="activity-link-btn">
                              {displayUrl} <ExternalLink size={11} />
                            </a>
                          ) : (
                            displayUrl
                          )
                        ) : (
                          <small>Omitted (Privacy policy)</small>
                        )}
                      </td>
                      <td className="activity-title-cell" title={item.page_title ?? ''}>
                        {item.page_title || 'Not reported'}
                      </td>
                      <td>{formatDate(item.visit_started_at || item.timestamp)}</td>
                      <td>{formatDate(item.last_activity_at || item.timestamp)}</td>
                      <td>
                        <span className="activity-duration">
                          {formatDuration(item.active_duration_seconds ?? 0)}
                        </span>
                        <small>
                          Idle {formatDuration(item.idle_duration_seconds ?? 0)} · Bg {formatDuration(item.inactive_duration_seconds ?? 0)}
                        </small>
                      </td>
                      <td>
                        <span className={classificationBadgeClass(item.classification)}>
                          {item.classification || 'NEUTRAL'}
                        </span>
                      </td>
                      <td>
                        <span className={statusBadgeClass(item.status)}>
                          {item.status || 'RECORDED'}
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

        {activeTab === 'File Activity' && !loading && !activityError && filteredFileActivity.length > 0 && (
          <>
            <p className="activity-data-note">
              <Info size={15} /> Observed via Windows filesystem events (create, modify, rename, delete). File contents and keystrokes are never read.
            </p>
            <div className="activity-table-wrap">
              <table className="activity-table">
                <thead>
                  <tr>
                    <th>Student / Session</th>
                    <th>Workstation</th>
                    <th>File Name</th>
                    <th>File Type</th>
                    <th>Operation</th>
                    <th>Application</th>
                    <th>Timestamp</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredFileActivity.map((item) => (
                    <tr key={item.event_id}>
                      <td>
                        <span className="activity-primary-cell">
                          {item.subject_username || 'Protected (Role Scope)'}
                        </span>
                        <small>Session {item.device_session_id.slice(0, 8)}</small>
                      </td>
                      <td>
                        <button
                          type="button"
                          className="activity-link-btn"
                          onClick={() => setDrawer({ kind: 'workstation', deviceId: item.device_id })}
                        >
                          {item.device_id}
                        </button>
                        {item.lab_name && <small>{item.lab_name}</small>}
                      </td>
                      <td>
                        <span className="activity-primary-cell">
                          {item.operation === 'FILE_RENAME' && item.previous_file_name
                            ? `${item.previous_file_name} → ${item.file_name}`
                            : item.file_name || 'Not reported'}
                        </span>
                        <small title={item.directory}>{item.directory}</small>
                      </td>
                      <td>{item.file_extension || '(none)'}</td>
                      <td>
                        <span className={operationBadgeClass(item.operation)}>
                          {item.operation || 'Not reported'}
                        </span>
                      </td>
                      <td>{item.process_name || 'OS Filesystem (Watchdog)'}</td>
                      <td>{formatDate(item.timestamp)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}

        {supportsUnifiedMonitoring && activeTab !== 'Applications' && totalForPage > PAGE_SIZE && (
          <div className="activity-pagination">
            <span>
              Showing {pageOffset + 1}–{Math.min(pageOffset + PAGE_SIZE, totalForPage)} of {totalForPage}
            </span>
            <div className="activity-pagination__actions">
              <button
                type="button"
                className="activity-button"
                disabled={pageOffset === 0}
                onClick={() => setPageOffset((prev) => Math.max(0, prev - PAGE_SIZE))}
              >
                <ChevronLeft size={14} /> Previous
              </button>
              <button
                type="button"
                className="activity-button"
                disabled={pageOffset + PAGE_SIZE >= totalForPage}
                onClick={() => setPageOffset((prev) => prev + PAGE_SIZE)}
              >
                Next <ChevronRight size={14} />
              </button>
            </div>
          </div>
        )}

        {!loading && !deviceError && !activityError && (deviceId || selectedLabId) && sourceCount === 0 && !hasActiveFilters && (
          <div className="activity-empty">
            <Activity size={20} />No {activeTab.toLowerCase()} reported for {selectedDevice?.pc_number || 'this scope'}.
          </div>
        )}
        {!loading && !deviceError && !activityError && (sourceCount > 0 || hasActiveFilters) && activeCount === 0 && (
          <div className="activity-empty">
            <Search size={20} />No activity matches the selected filters.
          </div>
        )}
      </section>

      {drawer && (
        <div className="activity-drawer-backdrop" onClick={() => setDrawer(null)}>
          <aside
            className="activity-drawer"
            role="dialog"
            aria-modal="true"
            aria-label={drawer.kind === 'domain' ? `Website details for ${drawer.domain}` : `Workstation details for ${drawer.deviceId}`}
            onClick={(event) => event.stopPropagation()}
          >
            <div className="activity-drawer__header">
              <div>
                <p className="activity-eyebrow">{drawer.kind === 'domain' ? 'Website Investigation' : 'Workstation Activity'}</p>
                <h2>{drawer.kind === 'domain' ? drawer.domain : drawer.deviceId}</h2>
              </div>
              <button
                type="button"
                className="activity-button"
                aria-label="Close details"
                onClick={() => setDrawer(null)}
              >
                <X size={16} />
              </button>
            </div>

            {drawer.kind === 'domain' && (
              <>
                <div className="activity-drawer__grid">
                  <div className="activity-drawer__stat">
                    <span>Classification</span>
                    <strong>
                      {drawer.analyticsRow?.classification || drawer.sample?.classification || 'NEUTRAL'}
                    </strong>
                  </div>
                  <div className="activity-drawer__stat">
                    <span>Active Duration</span>
                    <strong>
                      {formatDuration(
                        drawer.analyticsRow?.active_duration_seconds ??
                          drawer.sample?.active_duration_seconds ??
                          0,
                      )}
                    </strong>
                  </div>
                  <div className="activity-drawer__stat">
                    <span>Recorded Visits</span>
                    <strong>{drawer.analyticsRow?.visits ?? webActivity.filter((w) => w.domain === drawer.domain).length}</strong>
                  </div>
                  <div className="activity-drawer__stat">
                    <span>Idle / Background Excluded</span>
                    <strong>
                      {formatDuration((drawer.sample?.idle_duration_seconds ?? 0) + (drawer.sample?.inactive_duration_seconds ?? 0))}
                    </strong>
                  </div>
                </div>
                {drawer.sample?.full_url && (
                  <div className="activity-drawer__stat">
                    <span>Sanitized URL</span>
                    <strong>{drawer.sample.full_url}</strong>
                  </div>
                )}
                <button
                  type="button"
                  className="activity-button activity-button--primary"
                  onClick={() => {
                    setActiveTab('Web Activity');
                    setDomainFilter(drawer.domain);
                    setPageOffset(0);
                    setDrawer(null);
                  }}
                >
                  Filter Web Activity to {drawer.domain}
                </button>
              </>
            )}

            {drawer.kind === 'workstation' && (
              <>
                {(() => {
                  const dev = devices.find((d) => d.device_id === drawer.deviceId);
                  return (
                    <div className="activity-drawer__grid">
                      <div className="activity-drawer__stat">
                        <span>Workstation</span>
                        <strong>{dev ? `${dev.pc_number} (${dev.device_name})` : drawer.deviceId}</strong>
                      </div>
                      <div className="activity-drawer__stat">
                        <span>Lab & State</span>
                        <strong>{dev ? `${dev.lab_name} · ${dev.state}` : 'Unknown'}</strong>
                      </div>
                      <div className="activity-drawer__stat">
                        <span>Presence</span>
                        <strong>{dev?.intelligence?.presence || 'Unavailable'}</strong>
                      </div>
                      <div className="activity-drawer__stat">
                        <span>Last Seen</span>
                        <strong>{formatDate(dev?.last_seen_at)}</strong>
                      </div>
                    </div>
                  );
                })()}
                <div className="activity-drawer__list">
                  <strong>Recent Activity Snapshot</strong>
                  {webActivity
                    .filter((item) => item.device_id === drawer.deviceId)
                    .slice(0, 4)
                    .map((visit) => (
                      <div key={visit.event_id} className="activity-drawer__list-item">
                        <strong>{visit.domain || visit.browser}</strong> · {formatDuration(visit.active_duration_seconds)} active
                        <div><small>{visit.page_title || visit.full_url || formatDate(visit.timestamp)}</small></div>
                      </div>
                    ))}
                </div>
                <button
                  type="button"
                  className="activity-button activity-button--primary"
                  onClick={() => {
                    setDeviceId(drawer.deviceId);
                    setPageOffset(0);
                    setDrawer(null);
                  }}
                >
                  Focus View on {drawer.deviceId}
                </button>
              </>
            )}
          </aside>
        </div>
      )}
    </section>
  );
}
