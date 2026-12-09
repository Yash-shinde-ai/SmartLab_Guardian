import { type FormEvent, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Clock,
  Eye,
  Filter,
  Monitor,
  PowerOff,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  X,
  XCircle,
} from 'lucide-react';
import { ApiClient } from '../services/api';
import { useSession } from '../services/session';
import type { DashboardDevice, Lab, ShutdownEvent } from '../types/models';
import './PowerControl.css';

interface ShutdownStatusSnapshot {
  device_id: string;
  status: string;
  remaining_seconds?: number | null;
  reason?: string | null;
  warning_started_at?: string | null;
  countdown_started_at?: string | null;
}

const ACTIVE_QUEUE_STATUSES = new Set(['CANDIDATE', 'WARNING', 'COUNTDOWN']);
const COMPLETED_STATUSES = new Set(['COMPLETED', 'EXECUTED']);
const PAGE_SIZE = 12;

type SortMode = 'newest' | 'active_first' | 'workstation';

function formatDateTime(raw?: string | null): string {
  if (!raw) return '—';
  const dt = new Date(raw);
  return Number.isNaN(dt.getTime()) ? raw : dt.toLocaleString();
}

function formatSeconds(secs: number | null | undefined): string {
  if (secs == null || !Number.isFinite(secs)) return '—';
  const rounded = Math.max(0, Math.round(secs));
  if (rounded < 60) return `${rounded}s`;
  const mins = Math.floor(rounded / 60);
  const rem = rounded % 60;
  return rem > 0 ? `${mins}m ${rem}s` : `${mins}m`;
}

function shutdownBadgeClass(status: string): string {
  switch (status.toUpperCase()) {
    case 'COMPLETED':
    case 'EXECUTED':
      return 'pwr-badge pwr-badge--success';
    case 'CANDIDATE':
    case 'WARNING':
      return 'pwr-badge pwr-badge--warning';
    case 'COUNTDOWN':
    case 'EXECUTING':
    case 'FAILED':
      return 'pwr-badge pwr-badge--danger';
    case 'CANCELLED':
      return 'pwr-badge pwr-badge--indigo';
    default:
      return 'pwr-badge pwr-badge--neutral';
  }
}

export function ShutdownPage() {
  const session = useSession();
  const canCancel = session.role === 'SUPER_ADMIN' || session.role === 'LAB_ADMIN';

  const [events, setEvents] = useState<ShutdownEvent[]>([]);
  const [devices, setDevices] = useState<DashboardDevice[]>([]);
  const [labs, setLabs] = useState<Lab[]>([]);
  const [statusByDevice, setStatusByDevice] = useState<Record<string, ShutdownStatusSnapshot>>({});
  const [protectedDeviceIds, setProtectedDeviceIds] = useState<Set<string>>(new Set());

  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  // Filters, sorting, pagination
  const [search, setSearch] = useState('');
  const [selectedLabId, setSelectedLabId] = useState('');
  const [selectedDeviceId, setSelectedDeviceId] = useState('');
  const [statusFilter, setStatusFilter] = useState('ALL');
  const [sortMode, setSortMode] = useState<SortMode>('newest');
  const [pageOffset, setPageOffset] = useState(0);

  // Modals
  const [detailEvent, setDetailEvent] = useState<ShutdownEvent | null>(null);
  const [cancelTarget, setCancelTarget] = useState<ShutdownEvent | null>(null);
  const [cancelReason, setCancelReason] = useState('');
  const [cancelBusy, setCancelBusy] = useState(false);
  const [cancelError, setCancelError] = useState<string | null>(null);

  const requestSeqRef = useRef(0);

  const loadData = useCallback(async (isInitial = false) => {
    const seq = ++requestSeqRef.current;
    if (isInitial) setLoading(true);
    else setRefreshing(true);
    setError(null);

    const controller = new AbortController();
    try {
      const eventList = await ApiClient.shutdownEvents(controller.signal);
      if (seq !== requestSeqRef.current) return;
      setEvents(eventList);

      const [devRes, labRes] = await Promise.allSettled([
        typeof ApiClient.getDevices === 'function' ? ApiClient.getDevices() : Promise.resolve([] as DashboardDevice[]),
        typeof ApiClient.getLabs === 'function' ? ApiClient.getLabs() : Promise.resolve([] as Lab[]),
      ]);
      if (seq !== requestSeqRef.current) return;

      const deviceList =
        devRes.status === 'fulfilled'
          ? devRes.value.filter((d) => d.device_id !== 'WEB_DASHBOARD')
          : [];
      setDevices(deviceList);
      if (labRes.status === 'fulfilled') {
        setLabs(labRes.value);
      }

      // Query live countdown status ONLY for devices with an active candidate/warning/countdown event
      const activeIds = Array.from(
        new Set(
          eventList
            .filter((ev) => ACTIVE_QUEUE_STATUSES.has(ev.status.toUpperCase()))
            .map((ev) => ev.device_id),
        ),
      );
      if (activeIds.length > 0 && typeof ApiClient.getShutdownStatus === 'function') {
        const statusResults = await Promise.allSettled(
          activeIds.map((id) => ApiClient.getShutdownStatus(id)),
        );
        if (seq === requestSeqRef.current) {
          const nextStatuses: Record<string, ShutdownStatusSnapshot> = {};
          statusResults.forEach((res, idx) => {
            if (res.status === 'fulfilled' && res.value) {
              nextStatuses[activeIds[idx]] = res.value;
            }
          });
          setStatusByDevice(nextStatuses);
        }
      } else {
        setStatusByDevice({});
      }

      // Check override protection across known devices (capped smoothly cleanly when mocked/small)
      const overrideCandidates = Array.from(
        new Set([
          ...deviceList.slice(0, 40).map((d) => d.device_id),
          ...activeIds,
        ]),
      );
      if (overrideCandidates.length > 0 && typeof ApiClient.getDeviceOverrides === 'function') {
        const ovResults = await Promise.allSettled(
          overrideCandidates.map((id) => ApiClient.getDeviceOverrides(id)),
        );
        if (seq === requestSeqRef.current) {
          const nowMs = Date.now();
          const protectedSet = new Set<string>();
          ovResults.forEach((res, idx) => {
            if (res.status === 'fulfilled' && Array.isArray(res.value)) {
              const hasActive = res.value.some((ov) => {
                const status = (ov.status || '').toUpperCase();
                const expMs = Date.parse(ov.expires_at);
                return status === 'ACTIVE' && Number.isFinite(expMs) && expMs > nowMs;
              });
              if (hasActive) protectedSet.add(overrideCandidates[idx]);
            }
          });
          setProtectedDeviceIds(protectedSet);
        }
      }
    } catch (err) {
      if (seq !== requestSeqRef.current) return;
      setError(err instanceof Error ? err.message : 'Unable to load workstation shutdown events.');
    } finally {
      if (seq === requestSeqRef.current) {
        setLoading(false);
        setRefreshing(false);
      }
    }
  }, []);

  useEffect(() => {
    void loadData(true);
    const interval = window.setInterval(() => {
      void loadData(false);
    }, 10_000);
    return () => window.clearInterval(interval);
  }, [loadData]);

  // Smooth local 1s tick on active countdown remaining_seconds
  useEffect(() => {
    const hasCountdown = Object.values(statusByDevice).some(
      (s) => s.remaining_seconds != null && s.remaining_seconds > 0,
    );
    if (!hasCountdown) return;
    const timer = window.setInterval(() => {
      setStatusByDevice((prev) => {
        const next: Record<string, ShutdownStatusSnapshot> = {};
        let changed = false;
        for (const [key, val] of Object.entries(prev)) {
          if (val.remaining_seconds != null && val.remaining_seconds > 0) {
            next[key] = { ...val, remaining_seconds: val.remaining_seconds - 1 };
            changed = true;
          } else {
            next[key] = val;
          }
        }
        return changed ? next : prev;
      });
    }, 1000);
    return () => window.clearInterval(timer);
  }, [statusByDevice]);

  const deviceById = useMemo(() => {
    const map: Record<string, DashboardDevice> = {};
    devices.forEach((d) => {
      map[d.device_id] = d;
    });
    return map;
  }, [devices]);

  const labNameById = useMemo(() => {
    const map: Record<string, string> = {};
    labs.forEach((l) => {
      map[l.lab_id] = l.name;
    });
    return map;
  }, [labs]);

  // Identify latest event_id per workstation since /shutdown/cancel cancels the latest active event
  const latestEventIdByDevice = useMemo(() => {
    const sorted = [...events].sort(
      (a, b) => Date.parse(b.created_at) - Date.parse(a.created_at),
    );
    const map = new Map<string, string>();
    for (const ev of sorted) {
      if (!map.has(ev.device_id)) {
        map.set(ev.device_id, ev.event_id);
      }
    }
    return map;
  }, [events]);

  const stats = useMemo(() => {
    let pendingRequests = 0;
    let scheduledCountdowns = 0;
    let cancelled = 0;
    let completed = 0;
    let failed = 0;

    for (const ev of events) {
      const st = ev.status.toUpperCase();
      if (st === 'CANDIDATE' || st === 'WARNING') pendingRequests += 1;
      else if (st === 'COUNTDOWN') scheduledCountdowns += 1;
      else if (st === 'CANCELLED') cancelled += 1;
      else if (COMPLETED_STATUSES.has(st)) completed += 1;
      else if (st === 'FAILED') failed += 1;
    }

    return {
      total: events.length,
      pendingRequests,
      scheduledCountdowns,
      cancelled,
      completed,
      failed,
      overrideProtected: protectedDeviceIds.size,
    };
  }, [events, protectedDeviceIds]);

  const filteredEvents = useMemo(() => {
    const needle = search.trim().toLowerCase();
    const list = events.filter((ev) => {
      const dev = deviceById[ev.device_id];
      const labRef = dev?.lab_id || dev?.lab_name || '';
      if (selectedLabId && dev?.lab_id !== selectedLabId && dev?.lab_name !== selectedLabId) {
        return false;
      }
      if (selectedDeviceId && ev.device_id !== selectedDeviceId) {
        return false;
      }
      const st = ev.status.toUpperCase();
      if (statusFilter === 'ACTIVE_QUEUE' && !ACTIVE_QUEUE_STATUSES.has(st)) return false;
      if (statusFilter !== 'ALL' && statusFilter !== 'ACTIVE_QUEUE' && st !== statusFilter) return false;

      if (!needle) return true;
      const hay = [
        ev.device_id,
        dev?.pc_number ?? '',
        dev?.device_name ?? '',
        labNameById[labRef] ?? labRef,
        ev.status,
        ev.reason,
        ev.cancellation_reason ?? '',
        ev.policy_id ?? '',
      ]
        .join(' ')
        .toLowerCase();
      return hay.includes(needle);
    });

    const sorted = [...list];
    sorted.sort((a, b) => {
      if (sortMode === 'workstation') {
        return a.device_id.localeCompare(b.device_id);
      }
      if (sortMode === 'active_first') {
        const aAct = ACTIVE_QUEUE_STATUSES.has(a.status.toUpperCase()) ? 0 : 1;
        const bAct = ACTIVE_QUEUE_STATUSES.has(b.status.toUpperCase()) ? 0 : 1;
        if (aAct !== bAct) return aAct - bAct;
      }
      return Date.parse(b.created_at) - Date.parse(a.created_at);
    });
    return sorted;
  }, [events, deviceById, labNameById, selectedLabId, selectedDeviceId, statusFilter, search, sortMode]);

  useEffect(() => {
    setPageOffset(0);
  }, [search, selectedLabId, selectedDeviceId, statusFilter, sortMode]);

  const pagedEvents = useMemo(
    () => filteredEvents.slice(pageOffset, pageOffset + PAGE_SIZE),
    [filteredEvents, pageOffset],
  );

  const deviceOptions = useMemo(() => {
    if (!selectedLabId) return devices;
    return devices.filter((d) => d.lab_id === selectedLabId || d.lab_name === selectedLabId);
  }, [devices, selectedLabId]);

  const handleConfirmCancel = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!cancelTarget || !cancelReason.trim()) return;
    setCancelBusy(true);
    setCancelError(null);
    setActionError(null);
    setFeedback(null);

    try {
      await ApiClient.cancelShutdown(cancelTarget.device_id, cancelReason.trim());
      const devLabel = deviceById[cancelTarget.device_id]?.pc_number || cancelTarget.device_id;
      setFeedback(`Cancelled active shutdown workflow for workstation ${devLabel}.`);
      setCancelTarget(null);
      setCancelReason('');
      await loadData(false);
    } catch (err) {
      setCancelError(err instanceof Error ? err.message : 'Unable to cancel workstation shutdown.');
    } finally {
      setCancelBusy(false);
    }
  };

  return (
    <div className="pwr-page">
      <header className="pwr-header">
        <div>
          <div className="pwr-eyebrow">
            <PowerOff size={14} /> Automated Power &amp; Countdown Control
          </div>
          <h1>Shutdown</h1>
          <p className="pwr-subtitle">
            Monitor active shutdown candidates, countdown warnings, historical execution outcomes, and override-protected workstations.
          </p>
        </div>
        <div className="pwr-actions">
          <button
            type="button"
            className="pwr-btn"
            onClick={() => void loadData(false)}
            disabled={loading || refreshing}
          >
            <RefreshCw size={14} className={refreshing ? 'pwr-spin' : ''} />
            Refresh
          </button>
        </div>
      </header>

      <div className="pwr-banner pwr-banner--info" role="region" aria-label="Shutdown safety policy">
        <span className="pwr-banner__body">
          <ShieldCheck size={16} />
          <span>
            Shutdown events reflect real Decision Engine &amp; Agent Controller state transitions. Cancelling an active warning or countdown halts pending power-off immediately.
          </span>
        </span>
      </div>

      {!canCancel && (
        <div className="pwr-banner pwr-banner--info" role="status">
          <span className="pwr-banner__body">
            <ShieldAlert size={16} />
            Read-only view ({session.role ?? 'limited role'}): cancelling pending workstation shutdowns requires LAB_ADMIN or SUPER_ADMIN permissions.
          </span>
        </div>
      )}

      {feedback && (
        <div role="status" className="pwr-banner pwr-banner--success">
          <span className="pwr-banner__body">
            <CheckCircle2 size={16} />
            {feedback}
          </span>
          <button type="button" className="pwr-btn pwr-btn--sm" onClick={() => setFeedback(null)} aria-label="Dismiss notice">
            <X size={14} />
          </button>
        </div>
      )}

      {(error || actionError) && (
        <div role="alert" className="pwr-banner pwr-banner--error">
          <span className="pwr-banner__body">
            <AlertTriangle size={16} />
            {error || actionError}
          </span>
          <button type="button" className="pwr-btn pwr-btn--sm" onClick={() => void loadData(true)}>
            Retry
          </button>
        </div>
      )}

      <section className="pwr-kpis" aria-label="Shutdown summary">
        <article className="pwr-kpi">
          <div className="pwr-kpi__top">
            <span>Pending Shutdowns</span>
            <Clock size={15} color="#D97706" />
          </div>
          <strong className="pwr-kpi__value" style={{ color: '#D97706' }}>{stats.pendingRequests}</strong>
          <span className="pwr-kpi__sub">Candidate &amp; warning alerts</span>
        </article>
        <article className="pwr-kpi">
          <div className="pwr-kpi__top">
            <span>Scheduled Countdown</span>
            <PowerOff size={15} color="#DC2626" />
          </div>
          <strong className="pwr-kpi__value" style={{ color: '#DC2626' }}>{stats.scheduledCountdowns}</strong>
          <span className="pwr-kpi__sub">Active terminal countdowns</span>
        </article>
        <article className="pwr-kpi">
          <div className="pwr-kpi__top">
            <span>Protected by Override</span>
            <ShieldCheck size={15} color="#0D9488" />
          </div>
          <strong className="pwr-kpi__value" style={{ color: '#0D9488' }}>{stats.overrideProtected}</strong>
          <span className="pwr-kpi__sub">Workstations kept powered on</span>
        </article>
        <article className="pwr-kpi">
          <div className="pwr-kpi__top">
            <span>Cancelled Shutdowns</span>
            <XCircle size={15} color="#4338E8" />
          </div>
          <strong className="pwr-kpi__value" style={{ color: '#4338E8' }}>{stats.cancelled}</strong>
          <span className="pwr-kpi__sub">Halted by admin or user activity</span>
        </article>
        <article className="pwr-kpi">
          <div className="pwr-kpi__top">
            <span>Completed Shutdowns</span>
            <CheckCircle2 size={15} color="#16A34A" />
          </div>
          <strong className="pwr-kpi__value" style={{ color: '#16A34A' }}>{stats.completed}</strong>
          <span className="pwr-kpi__sub">
            {stats.failed > 0 ? `${stats.failed} failed attempts` : `${stats.total} total events recorded`}
          </span>
        </article>
      </section>

      <section className="pwr-filters" aria-label="Shutdown filters">
        <div className="pwr-filter-field pwr-filter-field--wide">
          <label htmlFor="sd-search">Search</label>
          <div className="pwr-input-wrap">
            <Search size={14} />
            <input
              id="sd-search"
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search workstation, reason, cancellation note, policy..."
            />
          </div>
        </div>
        <div className="pwr-filter-field">
          <label htmlFor="sd-lab-filter">Laboratory</label>
          <select
            id="sd-lab-filter"
            className="pwr-select"
            value={selectedLabId}
            onChange={(e) => {
              setSelectedLabId(e.target.value);
              setSelectedDeviceId('');
            }}
          >
            <option value="">All Laboratories</option>
            {labs.map((lab) => (
              <option key={lab.lab_id} value={lab.lab_id}>{lab.name}</option>
            ))}
          </select>
        </div>
        <div className="pwr-filter-field">
          <label htmlFor="sd-device-filter">Workstation</label>
          <select
            id="sd-device-filter"
            className="pwr-select"
            value={selectedDeviceId}
            onChange={(e) => setSelectedDeviceId(e.target.value)}
          >
            <option value="">All Workstations</option>
            {deviceOptions.map((dev) => (
              <option key={dev.device_id} value={dev.device_id}>{dev.pc_number} · {dev.device_name}</option>
            ))}
          </select>
        </div>
        <div className="pwr-filter-field">
          <label htmlFor="sd-status-filter">Status</label>
          <select
            id="sd-status-filter"
            className="pwr-select"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
          >
            <option value="ALL">All Statuses</option>
            <option value="ACTIVE_QUEUE">Active Queue Only</option>
            <option value="CANDIDATE">CANDIDATE</option>
            <option value="WARNING">WARNING</option>
            <option value="COUNTDOWN">COUNTDOWN</option>
            <option value="CANCELLED">CANCELLED</option>
            <option value="COMPLETED">COMPLETED</option>
            <option value="EXECUTED">EXECUTED</option>
            <option value="FAILED">FAILED</option>
          </select>
        </div>
        <div className="pwr-filter-field">
          <label htmlFor="sd-sort">Sort</label>
          <select
            id="sd-sort"
            className="pwr-select"
            value={sortMode}
            onChange={(e) => setSortMode(e.target.value as SortMode)}
          >
            <option value="newest">Most Recent Event</option>
            <option value="active_first">Active Queue First</option>
            <option value="workstation">Workstation (A–Z)</option>
          </select>
        </div>
        <div style={{ display: 'flex', alignItems: 'flex-end' }}>
          <button
            type="button"
            className="pwr-btn"
            onClick={() => {
              setSearch('');
              setSelectedLabId('');
              setSelectedDeviceId('');
              setStatusFilter('ALL');
              setSortMode('newest');
            }}
          >
            <Filter size={14} /> Clear
          </button>
        </div>
      </section>

      <section className="pwr-panel">
        <div className="pwr-panel__header">
          <h2>Shutdown History &amp; Queue ({filteredEvents.length})</h2>
          <span className="pwr-panel__meta">
            Showing {pagedEvents.length} of {filteredEvents.length} recorded shutdown transitions
          </span>
        </div>

        {loading ? (
          <div className="pwr-empty" role="status">
            <Activity size={20} style={{ display: 'inline', marginRight: 8 }} />
            Loading workstation shutdown queue…
          </div>
        ) : filteredEvents.length === 0 ? (
          <div className="pwr-empty">No shutdown events have been recorded.</div>
        ) : (
          <>
            <div className="pwr-table-wrap">
              <table className="pwr-table">
                <thead>
                  <tr>
                    <th>Workstation</th>
                    <th>Laboratory</th>
                    <th>State</th>
                    <th>Scheduled / Triggered</th>
                    <th>Warning / Countdown</th>
                    <th>Reason &amp; Cancellation</th>
                    <th>Outcome &amp; Policy</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {pagedEvents.map((ev) => {
                    const dev = deviceById[ev.device_id];
                    const labRef = dev?.lab_id || dev?.lab_name || '';
                    const labLabel = (labRef && labNameById[labRef]) || labRef || '—';
                    const isLatestForDevice = latestEventIdByDevice.get(ev.device_id) === ev.event_id;
                    const isCancellable = isLatestForDevice && ACTIVE_QUEUE_STATUSES.has(ev.status.toUpperCase());
                    const liveStatus = statusByDevice[ev.device_id];
                    const hasOverride = protectedDeviceIds.has(ev.device_id);

                    return (
                      <tr key={ev.event_id}>
                        <td>
                          <strong style={{ display: 'block', color: '#172033' }}>
                            <Monitor size={13} style={{ display: 'inline', marginRight: 5, color: '#4338E8' }} />
                            {dev ? `${dev.pc_number} (${ev.device_id})` : ev.device_id}
                          </strong>
                          {dev?.device_name && <small style={{ color: '#64748B' }}>{dev.device_name}</small>}
                          {hasOverride && (
                            <div style={{ marginTop: 4 }}>
                              <span className="pwr-badge pwr-badge--success">Keep-On Override Active</span>
                            </div>
                          )}
                        </td>
                        <td>{labLabel}</td>
                        <td>
                          <span className={shutdownBadgeClass(ev.status)}>{ev.status}</span>
                        </td>
                        <td>
                          <div>{formatDateTime(ev.countdown_started_at || ev.warning_started_at || ev.candidate_at || ev.created_at)}</div>
                          <small style={{ color: '#64748B' }}>Recorded: {formatDateTime(ev.created_at)}</small>
                        </td>
                        <td>
                          {ACTIVE_QUEUE_STATUSES.has(ev.status.toUpperCase()) && liveStatus?.remaining_seconds != null ? (
                            <strong style={{ color: '#DC2626' }}>
                              {formatSeconds(liveStatus.remaining_seconds)} remaining
                            </strong>
                          ) : ev.countdown_started_at ? (
                            <span>Countdown started {formatDateTime(ev.countdown_started_at)}</span>
                          ) : ev.warning_started_at ? (
                            <span>Warning started {formatDateTime(ev.warning_started_at)}</span>
                          ) : (
                            <span style={{ color: '#64748B' }}>—</span>
                          )}
                        </td>
                        <td style={{ maxWidth: 260 }}>
                          <div style={{ color: '#172033', fontWeight: 500 }}>{ev.reason}</div>
                          {ev.cancellation_reason && (
                            <small style={{ color: '#3730A3', display: 'block', marginTop: 3 }}>
                              Cancelled: {ev.cancellation_reason}
                            </small>
                          )}
                        </td>
                        <td>
                          {ev.completed_at ? (
                            <span>Completed {formatDateTime(ev.completed_at)}</span>
                          ) : ev.cancelled_at ? (
                            <span>Cancelled {formatDateTime(ev.cancelled_at)}</span>
                          ) : ev.executed_at ? (
                            <span>Executed {formatDateTime(ev.executed_at)}</span>
                          ) : (
                            <span style={{ color: '#64748B' }}>Pending evaluation</span>
                          )}
                          {ev.policy_version != null && (
                            <small style={{ display: 'block', color: '#64748B' }}>
                              Policy v{ev.policy_version}
                            </small>
                          )}
                        </td>
                        <td>
                          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                            <button
                              type="button"
                              className="pwr-btn pwr-btn--sm"
                              onClick={() => setDetailEvent(ev)}
                            >
                              <Eye size={13} /> Details
                            </button>
                            {canCancel && isCancellable && (
                              <button
                                type="button"
                                className="pwr-btn pwr-btn--sm pwr-btn--danger"
                                onClick={() => {
                                  setDetailEvent(null);
                                  setCancelTarget(ev);
                                  setCancelReason('');
                                  setCancelError(null);
                                }}
                              >
                                <XCircle size={13} /> Cancel shutdown
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            {filteredEvents.length > PAGE_SIZE && (
              <div className="pwr-pagination">
                <span>
                  Showing {pageOffset + 1}–{Math.min(pageOffset + PAGE_SIZE, filteredEvents.length)} of{' '}
                  {filteredEvents.length}
                </span>
                <div style={{ display: 'flex', gap: 8 }}>
                  <button
                    type="button"
                    className="pwr-btn pwr-btn--sm"
                    disabled={pageOffset === 0}
                    onClick={() => setPageOffset((p) => Math.max(0, p - PAGE_SIZE))}
                  >
                    <ChevronLeft size={14} /> Previous
                  </button>
                  <button
                    type="button"
                    className="pwr-btn pwr-btn--sm"
                    disabled={pageOffset + PAGE_SIZE >= filteredEvents.length}
                    onClick={() => setPageOffset((p) => p + PAGE_SIZE)}
                  >
                    Next <ChevronRight size={14} />
                  </button>
                </div>
              </div>
            )}
          </>
        )}
      </section>

      {detailEvent && (
        <div
          className="pwr-modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-labelledby="sd-detail-title"
          onClick={() => setDetailEvent(null)}
        >
          <section className="pwr-modal" onClick={(e) => e.stopPropagation()}>
            <header className="pwr-modal__header">
              <div>
                <div className="pwr-eyebrow">Shutdown Workflow Inspection</div>
                <h2 id="sd-detail-title">
                  {deviceById[detailEvent.device_id]?.pc_number || detailEvent.device_id} · {detailEvent.status}
                </h2>
              </div>
              <button
                type="button"
                className="pwr-btn pwr-btn--sm"
                aria-label="Close shutdown details"
                onClick={() => setDetailEvent(null)}
              >
                <X size={15} />
              </button>
            </header>

            <div className="pwr-detail-grid">
              <div className="pwr-detail-box">
                <span>Event ID</span>
                <strong>{detailEvent.event_id}</strong>
              </div>
              <div className="pwr-detail-box">
                <span>Workstation &amp; Session</span>
                <strong>
                  {detailEvent.device_id} {detailEvent.device_session_id ? `(${detailEvent.device_session_id.slice(0, 8)})` : ''}
                </strong>
              </div>
              <div className="pwr-detail-box">
                <span>Candidate Detected</span>
                <strong>{formatDateTime(detailEvent.candidate_at)}</strong>
              </div>
              <div className="pwr-detail-box">
                <span>Warning Started</span>
                <strong>{formatDateTime(detailEvent.warning_started_at)}</strong>
              </div>
              <div className="pwr-detail-box">
                <span>Countdown Started</span>
                <strong>{formatDateTime(detailEvent.countdown_started_at)}</strong>
              </div>
              <div className="pwr-detail-box">
                <span>Outcome Timestamp</span>
                <strong>
                  {formatDateTime(detailEvent.cancelled_at || detailEvent.completed_at || detailEvent.executed_at)}
                </strong>
              </div>
              <div className="pwr-detail-box">
                <span>Policy Reference</span>
                <strong>
                  {detailEvent.policy_id ? `${detailEvent.policy_id.slice(0, 8)} (v${detailEvent.policy_version ?? '?'})` : '—'}
                </strong>
              </div>
              <div className="pwr-detail-box">
                <span>Keep-On Override Status</span>
                <strong>{protectedDeviceIds.has(detailEvent.device_id) ? 'Active Keep-On Override' : 'No active override'}</strong>
              </div>
            </div>

            <div className="pwr-detail-box" style={{ marginBottom: 10 }}>
              <span>Shutdown Trigger Reason</span>
              <strong>{detailEvent.reason}</strong>
            </div>
            {detailEvent.cancellation_reason && (
              <div className="pwr-detail-box" style={{ marginBottom: 14 }}>
                <span>Cancellation Reason</span>
                <strong>{detailEvent.cancellation_reason}</strong>
              </div>
            )}

            <div className="pwr-modal__footer">
              {canCancel &&
                latestEventIdByDevice.get(detailEvent.device_id) === detailEvent.event_id &&
                ACTIVE_QUEUE_STATUSES.has(detailEvent.status.toUpperCase()) && (
                  <button
                    type="button"
                    className="pwr-btn pwr-btn--danger"
                    onClick={() => {
                      setCancelTarget(detailEvent);
                      setCancelReason('');
                      setCancelError(null);
                      setDetailEvent(null);
                    }}
                  >
                    <XCircle size={14} /> Cancel Shutdown
                  </button>
                )}
              <button type="button" className="pwr-btn" onClick={() => setDetailEvent(null)}>
                Close
              </button>
            </div>
          </section>
        </div>
      )}

      {cancelTarget && (
        <div
          className="pwr-modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-labelledby="sd-cancel-title"
          onClick={() => !cancelBusy && setCancelTarget(null)}
        >
          <section className="pwr-modal" onClick={(e) => e.stopPropagation()}>
            <header className="pwr-modal__header">
              <div>
                <div className="pwr-eyebrow" style={{ color: '#DC2626' }}>Shutdown Cancellation Confirmation</div>
                <h2 id="sd-cancel-title">
                  Cancel Shutdown for {deviceById[cancelTarget.device_id]?.pc_number || cancelTarget.device_id}
                </h2>
              </div>
              <button
                type="button"
                className="pwr-btn pwr-btn--sm"
                disabled={cancelBusy}
                aria-label="Close cancellation modal"
                onClick={() => setCancelTarget(null)}
              >
                <X size={15} />
              </button>
            </header>

            <div className="pwr-impact-box">
              <strong>Action Impact:</strong> Confirming this action posts a cancellation command (`POST /api/v1/devices/{cancelTarget.device_id}/shutdown/cancel`), aborts the pending {cancelTarget.status} workflow immediately, and leaves the workstation powered on until the next Decision Engine evaluation cycle.
            </div>

            {cancelError && (
              <div role="alert" className="pwr-banner pwr-banner--error" style={{ marginBottom: 12 }}>
                {cancelError}
              </div>
            )}

            <form onSubmit={(e) => void handleConfirmCancel(e)} style={{ display: 'grid', gap: 12 }}>
              <label className="pwr-field">
                Reason for cancelling {cancelTarget.device_id}
                <input
                  required
                  maxLength={100}
                  disabled={cancelBusy}
                  value={cancelReason}
                  onChange={(e) => setCancelReason(e.target.value)}
                  placeholder="e.g., Lab practical extended by faculty"
                />
              </label>

              <div className="pwr-modal__footer">
                <button
                  type="button"
                  className="pwr-btn"
                  disabled={cancelBusy}
                  onClick={() => setCancelTarget(null)}
                >
                  Keep event
                </button>
                <button
                  type="submit"
                  className="pwr-btn pwr-btn--danger"
                  disabled={cancelBusy || !cancelReason.trim()}
                >
                  {cancelBusy ? 'Cancelling…' : 'Confirm cancellation'}
                </button>
              </div>
            </form>
          </section>
        </div>
      )}
    </div>
  );
}

export default ShutdownPage;
