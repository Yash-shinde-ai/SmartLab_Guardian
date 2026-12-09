import { type FormEvent, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Eye,
  Filter,
  Loader2,
  Monitor,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  UserCheck,
  X,
} from 'lucide-react';
import { ApiClient } from '../services/api';
import { useOverview } from '../services/live';
import type { SecurityEvent, SecurityPage } from '../types/live';
import type { DashboardDevice } from '../types/models';

const PAGE_SIZE = 20;

type SortMode = 'newest' | 'oldest' | 'severity' | 'workstation';

const securityKinds: Record<string, string> = {
  USER_LOGON: 'Windows sign-in',
  USER_LOGOFF: 'Windows sign-out',
  SESSION_LOCK: 'Session locked',
  SESSION_UNLOCK: 'Session unlocked',
  CONCURRENT_LOGON: 'Second user signed in',
  RESTRICTED_APPLICATION: 'Restricted application',
  RESTRICTED_WEBSITE: 'Restricted website',
  AGENT_TAMPER: 'Agent tampering',
};

function severityRank(severity: string): number {
  switch (severity.toUpperCase()) {
    case 'CRITICAL':
      return 4;
    case 'HIGH':
      return 3;
    case 'WARNING':
    case 'MEDIUM':
      return 2;
    default:
      return 1;
  }
}

function severityBadgeClass(severity: string): string {
  switch (severity.toUpperCase()) {
    case 'CRITICAL':
    case 'HIGH':
    case 'ERROR':
      return 'policy-badge policy-badge--archived';
    case 'WARNING':
    case 'MEDIUM':
      return 'policy-badge policy-badge--scheduled';
    default:
      return 'policy-badge policy-badge--authoritative';
  }
}

function formatActionLabel(actionTaken: string | null | undefined): string {
  if (!actionTaken || actionTaken.toUpperCase() === 'NONE') return 'Reported';
  return actionTaken.replace(/_/g, ' ').toLowerCase();
}

function formatDateTime(raw: string): string {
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

export function SecurityEventsPage() {
  const { snapshot } = useOverview();
  const role = typeof ApiClient.getCurrentRole === 'function' ? ApiClient.getCurrentRole() : null;
  const redactUsernames = role === 'FACULTY';

  const [filters, setFilters] = useState({ kind: '', severity: '', device_id: '', q: '' });
  const [draft, setDraft] = useState('');
  const [labFilter, setLabFilter] = useState('');
  const [sortMode, setSortMode] = useState<SortMode>('newest');
  const [offset, setOffset] = useState(0);

  const [data, setData] = useState<SecurityPage | null>(null);
  const [fetchedDevices, setFetchedDevices] = useState<DashboardDevice[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selectedEvent, setSelectedEvent] = useState<SecurityEvent | null>(null);

  const seqRef = useRef(0);

  const loadEvents = useCallback(
    async (isBackground = false) => {
      const seq = ++seqRef.current;
      if (isBackground && data) setRefreshing(true);
      else if (!data) setLoading(true);
      setError(null);

      const controller = new AbortController();
      try {
        const res = await ApiClient.securityEvents(filters, offset, PAGE_SIZE, controller.signal);
        if (seq !== seqRef.current) return;
        setData(res);
      } catch (err) {
        if (seq !== seqRef.current) return;
        setError(err instanceof Error ? err.message : 'Unable to load workstation security events.');
      } finally {
        if (seq === seqRef.current) {
          setLoading(false);
          setRefreshing(false);
        }
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [filters, offset],
  );

  useEffect(() => {
    void loadEvents(false);
    const timer = window.setInterval(() => void loadEvents(true), 10_000);
    return () => window.clearInterval(timer);
  }, [loadEvents]);

  useEffect(() => {
    if (typeof ApiClient.getDevices !== 'function') return;
    let active = true;
    void ApiClient.getDevices()
      .then((list) => {
        if (active && Array.isArray(list)) {
          setFetchedDevices(list.filter((d) => d.device_id !== 'WEB_DASHBOARD'));
        }
      })
      .catch(() => {
        // Fallback to overview snapshot devices cleanly
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!selectedEvent) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setSelectedEvent(null);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [selectedEvent]);

  const changeFilter = (key: keyof typeof filters, value: string) => {
    setFilters((current) => ({ ...current, [key]: value }));
    setOffset(0);
  };

  const handleSearchSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    changeFilter('q', draft.trim());
  };

  const resetAllFilters = () => {
    setDraft('');
    setLabFilter('');
    setSortMode('newest');
    setFilters({ kind: '', severity: '', device_id: '', q: '' });
    setOffset(0);
  };

  const deviceOptions = useMemo(() => {
    const byId = new Map<string, { device_id: string; pc_number: string; lab_name: string }>();
    (snapshot?.devices ?? []).forEach((d) => {
      byId.set(d.device_id, {
        device_id: d.device_id,
        pc_number: d.pc_number,
        lab_name: d.lab_name,
      });
    });
    fetchedDevices.forEach((d) => {
      if (!byId.has(d.device_id)) {
        byId.set(d.device_id, {
          device_id: d.device_id,
          pc_number: d.pc_number,
          lab_name: d.lab_name,
        });
      }
    });
    return Array.from(byId.values()).sort((a, b) => a.pc_number.localeCompare(b.pc_number));
  }, [snapshot?.devices, fetchedDevices]);

  const labOptions = useMemo(() => {
    const set = new Set<string>();
    deviceOptions.forEach((d) => {
      if (d.lab_name) set.add(d.lab_name);
    });
    (data?.items ?? []).forEach((item) => {
      if (item.lab_name) set.add(item.lab_name);
    });
    return Array.from(set).sort();
  }, [deviceOptions, data?.items]);

  const visibleItems = useMemo(() => {
    const raw = data?.items ?? [];
    const labFiltered = labFilter ? raw.filter((item) => item.lab_name === labFilter) : raw;
    const sorted = [...labFiltered];
    sorted.sort((a, b) => {
      switch (sortMode) {
        case 'oldest':
          return Date.parse(a.recorded_at) - Date.parse(b.recorded_at);
        case 'severity': {
          const diff = severityRank(b.severity) - severityRank(a.severity);
          return diff !== 0 ? diff : Date.parse(b.recorded_at) - Date.parse(a.recorded_at);
        }
        case 'workstation':
          return (a.pc_number || a.device_id).localeCompare(b.pc_number || b.device_id);
        case 'newest':
        default:
          return Date.parse(b.recorded_at) - Date.parse(a.recorded_at);
      }
    });
    return sorted;
  }, [data?.items, labFilter, sortMode]);

  const stats = useMemo(() => {
    const items = visibleItems;
    let criticalHigh = 0;
    let policyViolations = 0;
    let sessionAndTamper = 0;
    for (const item of items) {
      const sev = item.severity.toUpperCase();
      if (sev === 'CRITICAL' || sev === 'HIGH' || sev === 'ERROR') criticalHigh += 1;
      if (item.kind === 'RESTRICTED_APPLICATION' || item.kind === 'RESTRICTED_WEBSITE') {
        policyViolations += 1;
      }
      if (
        item.kind === 'CONCURRENT_LOGON' ||
        item.kind === 'AGENT_TAMPER' ||
        item.kind === 'USER_LOGON'
      ) {
        sessionAndTamper += 1;
      }
    }
    return {
      total: data?.total ?? items.length,
      criticalHigh,
      policyViolations,
      sessionAndTamper,
    };
  }, [data?.total, visibleItems]);

  const hasFilters = Boolean(
    filters.kind || filters.severity || filters.device_id || filters.q || labFilter,
  );
  const totalCount = data?.total ?? 0;
  const pageCount = Math.max(1, Math.ceil(totalCount / PAGE_SIZE));
  const currentPage = Math.floor(offset / PAGE_SIZE) + 1;

  return (
    <div className="policies-page">
      <header className="policies-header">
        <div>
          <div className="policy-eyebrow">
            <span /> Endpoint Telemetry &amp; Access Audit
          </div>
          <h1>Security Events</h1>
          <p>
            Windows sign-ins, concurrent logins, tamper alerts, and restricted application or website
            events reported by enrolled workstation agents.
          </p>
        </div>

        <div className="policies-header-actions">
          <button
            type="button"
            className="policy-btn-secondary"
            onClick={() => void loadEvents(true)}
            disabled={loading || refreshing}
          >
            <RefreshCw size={14} className={refreshing ? 'spin' : ''} aria-hidden="true" />
            {refreshing ? 'Refreshing…' : 'Refresh'}
          </button>
        </div>
      </header>

      {redactUsernames && (
        <div className="schedule-readonly-banner" role="note" style={{ marginTop: 14 }}>
          <ShieldCheck size={16} aria-hidden="true" />
          <span>
            <strong>Privacy policy ({role}):</strong> Windows usernames on raw workstation security
            events are redacted by backend policy; contact a Lab or Super Administrator for user-level
            forensics.
          </span>
        </div>
      )}

      {loading && (
        <section className="policy-panel" style={{ padding: '44px 20px', textAlign: 'center', marginTop: 16 }}>
          <Loader2 size={28} className="spin" style={{ color: '#4338E8', margin: '0 auto 10px' }} />
          <div style={{ color: '#172033', fontSize: 14, fontWeight: 700 }} role="status">
            Loading Security Events…
          </div>
        </section>
      )}

      {!loading && error && (
        <div className="schedule-error-banner schedule-error-page" role="alert" style={{ marginTop: 16 }}>
          <AlertTriangle size={22} />
          <strong>Unable to load security events</strong>
          <p>{error}</p>
          <button type="button" className="policy-btn-primary" onClick={() => void loadEvents(false)}>
            <RefreshCw size={14} /> Retry
          </button>
        </div>
      )}

      {!loading && !error && data && (
        <>
          <div className="policy-stats policy-stats--four" style={{ marginTop: 16 }}>
            <div className="policy-stat">
              <div>
                <span>Total Matching Events</span>
                <i style={{ color: '#4338E8' }}>
                  <ShieldAlert size={15} />
                </i>
              </div>
              <strong>{stats.total}</strong>
              <small>Within your authorized lab scope</small>
            </div>
            <div className="policy-stat policy-stat--red">
              <div>
                <span>Critical &amp; High (Page)</span>
                <i>
                  <AlertTriangle size={15} />
                </i>
              </div>
              <strong>{stats.criticalHigh}</strong>
              <small>Elevated severity detections</small>
            </div>
            <div className="policy-stat policy-stat--amber">
              <div>
                <span>Policy Violations (Page)</span>
                <i>
                  <ShieldCheck size={15} />
                </i>
              </div>
              <strong>{stats.policyViolations}</strong>
              <small>Restricted app &amp; domain triggers</small>
            </div>
            <div className="policy-stat policy-stat--purple">
              <div>
                <span>Session &amp; Tamper (Page)</span>
                <i>
                  <UserCheck size={15} />
                </i>
              </div>
              <strong>{stats.sessionAndTamper}</strong>
              <small>Logons, concurrent access &amp; tamper</small>
            </div>
          </div>

          <form className="policies-controls" onSubmit={handleSearchSubmit} style={{ flexWrap: 'wrap' }}>
            <div className="policy-select">
              <select
                aria-label="Event type"
                value={filters.kind}
                onChange={(e) => changeFilter('kind', e.target.value)}
              >
                <option value="">All event types</option>
                {Object.entries(securityKinds).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
              <ChevronDown size={14} aria-hidden="true" />
            </div>

            <div className="policy-select">
              <select
                aria-label="Severity"
                value={filters.severity}
                onChange={(e) => changeFilter('severity', e.target.value)}
              >
                <option value="">Any severity</option>
                <option value="CRITICAL">CRITICAL</option>
                <option value="HIGH">HIGH</option>
                <option value="WARNING">WARNING</option>
                <option value="INFO">INFO</option>
                <option value="ERROR">ERROR</option>
              </select>
              <ChevronDown size={14} aria-hidden="true" />
            </div>

            {labOptions.length > 0 && (
              <div className="policy-select">
                <select
                  aria-label="Filter security events by laboratory"
                  value={labFilter}
                  onChange={(e) => setLabFilter(e.target.value)}
                >
                  <option value="">All laboratories</option>
                  {labOptions.map((lab) => (
                    <option key={lab} value={lab}>
                      {lab}
                    </option>
                  ))}
                </select>
                <ChevronDown size={14} aria-hidden="true" />
              </div>
            )}

            <div className="policy-select">
              <select
                aria-label="Workstation"
                value={filters.device_id}
                onChange={(e) => changeFilter('device_id', e.target.value)}
              >
                <option value="">All workstations</option>
                {deviceOptions.map((d) => (
                  <option key={d.device_id} value={d.device_id}>
                    {d.pc_number} · {d.lab_name}
                  </option>
                ))}
              </select>
              <ChevronDown size={14} aria-hidden="true" />
            </div>

            <div className="policy-select">
              <select
                aria-label="Sort security events"
                value={sortMode}
                onChange={(e) => setSortMode(e.target.value as SortMode)}
              >
                <option value="newest">Newest First</option>
                <option value="oldest">Oldest First</option>
                <option value="severity">Highest Severity</option>
                <option value="workstation">Workstation (A–Z)</option>
              </select>
              <ChevronDown size={14} aria-hidden="true" />
            </div>

            <div className="policy-search">
              <Search size={14} aria-hidden="true" />
              <input
                type="search"
                aria-label="Search security events"
                value={draft}
                placeholder="Search user, app, domain, or detail…"
                onChange={(e) => setDraft(e.target.value)}
              />
            </div>

            <button type="submit" className="policy-btn-primary">
              Search
            </button>

            {hasFilters && (
              <button type="button" className="policy-btn-secondary" onClick={resetAllFilters}>
                <Filter size={13} aria-hidden="true" /> Reset
              </button>
            )}
          </form>

          <section className="policy-panel">
            <div className="policy-panel-title">
              <div>
                <h2>Event History ({visibleItems.length})</h2>
                <p>
                  Showing {visibleItems.length} events of {totalCount} backend matches (auto-refreshed
                  every 10 seconds)
                </p>
              </div>
            </div>

            {visibleItems.length === 0 ? (
              <div className="policy-empty-state">
                <CheckCircle2 size={28} style={{ color: '#16A34A', margin: '0 auto 10px' }} />
                <strong>No security events match these filters.</strong>
                <p>
                  {hasFilters
                    ? 'Adjust your event type, severity, laboratory, workstation, or search filters.'
                    : 'No workstation logon, tamper, or restricted usage events have been recorded.'}
                </p>
                {hasFilters && (
                  <button
                    type="button"
                    className="policy-btn-secondary"
                    style={{ marginTop: 12 }}
                    onClick={resetAllFilters}
                  >
                    Reset Filters
                  </button>
                )}
              </div>
            ) : (
              <>
                <div className="policy-table-wrap">
                  <table className="policy-table">
                    <thead>
                      <tr>
                        <th>Severity</th>
                        <th>Event &amp; Detail</th>
                        <th>Workstation</th>
                        <th>Windows User</th>
                        <th>Action Taken</th>
                        <th>Recorded</th>
                        <th style={{ textAlign: 'right' }}>Inspect</th>
                      </tr>
                    </thead>
                    <tbody>
                      {visibleItems.map((item) => (
                        <tr key={item.event_id} onClick={() => setSelectedEvent(item)}>
                          <td>
                            <span className={severityBadgeClass(item.severity)}>{item.severity}</span>
                          </td>
                          <td>
                            <strong>{securityKinds[item.kind] ?? item.kind}</strong>
                            <small style={{ color: '#475569' }}>{item.detail}</small>
                            {item.subject && (
                              <small style={{ marginTop: 2 }}>
                                Target: <code>{item.subject}</code>
                              </small>
                            )}
                          </td>
                          <td>
                            <strong>
                              <Monitor
                                size={12}
                                style={{ display: 'inline', marginRight: 5, color: '#4338E8' }}
                              />
                              {item.pc_number}
                            </strong>
                            <small>{item.lab_name}</small>
                          </td>
                          <td>
                            {item.windows_user ? (
                              <strong>{item.windows_user}</strong>
                            ) : redactUsernames ? (
                              <span style={{ color: '#64748B', fontStyle: 'italic' }}>
                                Hidden for {role}
                              </span>
                            ) : (
                              <span style={{ color: '#64748B' }}>—</span>
                            )}
                          </td>
                          <td>
                            <span className="policy-chip">{formatActionLabel(item.action_taken)}</span>
                          </td>
                          <td>{formatDateTime(item.recorded_at)}</td>
                          <td onClick={(e) => e.stopPropagation()} style={{ textAlign: 'right' }}>
                            <button
                              type="button"
                              className="policy-action-btn"
                              aria-label={`Inspect security event ${item.event_id}`}
                              onClick={() => setSelectedEvent(item)}
                            >
                              <Eye size={12} aria-hidden="true" /> Details
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                {pageCount > 1 && (
                  <div className="alerts-pagination" style={{ marginTop: 16 }}>
                    <span>
                      Showing <b>{offset + 1}</b>–<b>{Math.min(offset + PAGE_SIZE, totalCount)}</b> of{' '}
                      <b>{totalCount}</b> events (page <b>{currentPage}</b> of <b>{pageCount}</b>)
                    </span>
                    <div>
                      <button
                        type="button"
                        aria-label="Previous security events page"
                        disabled={offset === 0}
                        onClick={() => setOffset((p) => Math.max(0, p - PAGE_SIZE))}
                      >
                        <ChevronLeft size={15} />
                      </button>
                      <button
                        type="button"
                        aria-label="Next security events page"
                        disabled={offset + PAGE_SIZE >= totalCount}
                        onClick={() => setOffset((p) => p + PAGE_SIZE)}
                      >
                        <ChevronRight size={15} />
                      </button>
                    </div>
                  </div>
                )}
              </>
            )}
          </section>
        </>
      )}

      {selectedEvent && (
        <div className="alert-drawer-backdrop" onClick={() => setSelectedEvent(null)}>
          <aside
            className="alert-drawer"
            role="dialog"
            aria-modal="true"
            aria-labelledby="se-detail-title"
            onClick={(e) => e.stopPropagation()}
          >
            <button
              type="button"
              className="alert-drawer-close"
              aria-label="Close security event details"
              onClick={() => setSelectedEvent(null)}
            >
              <X size={18} />
            </button>
            <div className="policy-eyebrow">Security Event Inspection</div>
            <h2 id="se-detail-title">{securityKinds[selectedEvent.kind] ?? selectedEvent.kind}</h2>
            <p className="alert-drawer-description">{selectedEvent.detail}</p>

            <div className="drawer-badge-row">
              <span className={severityBadgeClass(selectedEvent.severity)}>
                {selectedEvent.severity}
              </span>
              <span className="policy-badge policy-badge--disabled">
                {formatActionLabel(selectedEvent.action_taken)}
              </span>
            </div>

            <div className="alert-detail-grid">
              <div>
                <span>Event ID</span>
                <b>{selectedEvent.event_id}</b>
              </div>
              <div>
                <span>Kind</span>
                <b>{selectedEvent.kind}</b>
              </div>
              <div>
                <span>Workstation</span>
                <b>
                  {selectedEvent.pc_number} ({selectedEvent.device_id})
                </b>
              </div>
              <div>
                <span>Laboratory</span>
                <b>{selectedEvent.lab_name}</b>
              </div>
              <div>
                <span>Windows User</span>
                <b>
                  {selectedEvent.windows_user ??
                    (redactUsernames ? `Redacted for ${role}` : 'Not reported')}
                </b>
              </div>
              <div>
                <span>Target / Subject</span>
                <b>{selectedEvent.subject ?? '—'}</b>
              </div>
              <div>
                <span>Recorded At</span>
                <b>{formatDateTime(selectedEvent.recorded_at)}</b>
              </div>
            </div>

            <div className="alert-drawer-actions">
              <button
                type="button"
                className="drawer-btn-close"
                style={{ gridColumn: '1 / -1' }}
                onClick={() => setSelectedEvent(null)}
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
