import { type FormEvent, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  ClipboardList,
  Clock,
  Eye,
  Filter,
  History,
  Monitor,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  UserCheck,
  Wrench,
  X,
} from 'lucide-react';
import { ApiClient } from '../services/api';
import type {
  DashboardDevice,
  Lab,
  MaintenanceRecord,
  MaintenanceRecordCreate,
  MaintenanceRecordUpdate,
} from '../types/models';
import './MaintenancePage.css';

const RESOLUTION_STATUS_OPTIONS = ['OPEN', 'IN_PROGRESS', 'ESCALATED', 'RESOLVED'] as const;
const PAGE_SIZE = 12;

type SortField = 'reported_desc' | 'reported_asc' | 'updated_desc' | 'workstation' | 'status';
type ModalIntent = 'create' | 'edit' | 'reassign' | 'note' | 'resolve';

function toLocalDateTimeInput(iso?: string | null): string {
  const date = iso ? new Date(iso) : new Date();
  if (Number.isNaN(date.getTime())) return '';
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function toOptionalLocalDateTimeInput(iso?: string | null): string {
  if (!iso) return '';
  return toLocalDateTimeInput(iso);
}

function toUtcIso(localDateTime: string): string {
  const parsed = new Date(localDateTime);
  return Number.isNaN(parsed.getTime()) ? new Date().toISOString() : parsed.toISOString();
}

function formatDateTime(value?: string | null): string {
  if (!value) return 'Not scheduled';
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? value : d.toLocaleString();
}

function isResolvedStatus(status: string): boolean {
  const upper = status.toUpperCase();
  return upper === 'RESOLVED' || upper === 'COMPLETED' || upper === 'CLOSED';
}

function deriveUrgency(record: MaintenanceRecord, nowMs: number): { label: string; className: string; critical: boolean } {
  const upper = record.resolution_status.toUpperCase();
  if (upper === 'ESCALATED') {
    return { label: 'Critical (Escalated)', className: 'maint-badge maint-badge--escalated', critical: true };
  }
  if (!isResolvedStatus(upper) && record.next_maintenance_date) {
    const dueMs = Date.parse(record.next_maintenance_date);
    if (Number.isFinite(dueMs) && dueMs < nowMs) {
      return { label: 'Past Due Follow-Up', className: 'maint-badge maint-badge--escalated', critical: true };
    }
    return { label: 'Follow-Up Scheduled', className: 'maint-badge maint-badge--in_progress', critical: false };
  }
  if (upper === 'IN_PROGRESS') {
    return { label: 'Active Service', className: 'maint-badge maint-badge--in_progress', critical: false };
  }
  return { label: 'Routine', className: 'maint-badge maint-badge--neutral', critical: false };
}

function statusBadgeClass(status: string): string {
  const upper = status.toUpperCase();
  if (upper === 'RESOLVED' || upper === 'COMPLETED' || upper === 'CLOSED') {
    return 'maint-badge maint-badge--resolved';
  }
  if (upper === 'IN_PROGRESS') {
    return 'maint-badge maint-badge--in_progress';
  }
  if (upper === 'ESCALATED') {
    return 'maint-badge maint-badge--escalated';
  }
  return 'maint-badge maint-badge--open';
}

export default function MaintenancePage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const initialDeviceParam = searchParams.get('device') ?? '';

  const [records, setRecords] = useState<MaintenanceRecord[]>([]);
  const [labs, setLabs] = useState<Lab[]>([]);
  const [devices, setDevices] = useState<DashboardDevice[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  // Filters, sorting, pagination
  const [selectedLabId, setSelectedLabId] = useState('');
  const [selectedDeviceId, setSelectedDeviceId] = useState(initialDeviceParam);
  const [statusFilter, setStatusFilter] = useState('ALL');
  const [urgencyFilter, setUrgencyFilter] = useState<'ALL' | 'CRITICAL' | 'FOLLOW_UP'>('ALL');
  const [sortBy, setSortBy] = useState<SortField>('reported_desc');
  const [search, setSearch] = useState('');
  const [pageOffset, setPageOffset] = useState(0);

  // Workstation history sidebar & Record detail modal
  const [historyDeviceId, setHistoryDeviceId] = useState<string | null>(initialDeviceParam || null);
  const [historyRecords, setHistoryRecords] = useState<MaintenanceRecord[]>([]);
  const [latestRecord, setLatestRecord] = useState<MaintenanceRecord | null>(null);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [detailRecord, setDetailRecord] = useState<MaintenanceRecord | null>(null);

  // Create / Update modal state
  const [modalMode, setModalMode] = useState<ModalIntent | null>(null);
  const [editingRecord, setEditingRecord] = useState<MaintenanceRecord | null>(null);
  const [formDeviceId, setFormDeviceId] = useState('');
  const [formIssue, setFormIssue] = useState('');
  const [formAction, setFormAction] = useState('');
  const [formAppendNote, setFormAppendNote] = useState('');
  const [formTechnician, setFormTechnician] = useState('');
  const [formStatus, setFormStatus] = useState('OPEN');
  const [formMaintenanceDate, setFormMaintenanceDate] = useState('');
  const [formNextDate, setFormNextDate] = useState('');
  const [formError, setFormError] = useState<string | null>(null);
  const [formBusy, setFormBusy] = useState(false);

  const requestSeqRef = useRef(0);
  const timelineRef = useRef<HTMLElement>(null);
  const technicianInputRef = useRef<HTMLInputElement>(null);
  const noteInputRef = useRef<HTMLTextAreaElement>(null);

  const loadData = useCallback(
    async (isInitial = false) => {
      const seq = ++requestSeqRef.current;
      if (isInitial) setLoading(true);
      else setRefreshing(true);
      setError(null);
      try {
        const [recordList, labList, deviceList] = await Promise.all([
          ApiClient.getMaintenanceRecords({
            lab_id: selectedLabId || undefined,
            device_id: selectedDeviceId || undefined,
            resolution_status: statusFilter !== 'ALL' ? statusFilter : undefined,
            limit: 500,
            offset: 0,
          }),
          ApiClient.getLabs(),
          ApiClient.getDevices(),
        ]);
        if (seq !== requestSeqRef.current) return;
        setRecords(recordList);
        setLabs(labList);
        setDevices(deviceList.filter((d) => d.device_id !== 'WEB_DASHBOARD'));
      } catch (err) {
        if (seq !== requestSeqRef.current) return;
        setError(err instanceof Error ? err.message : 'Unable to load workstation maintenance records.');
      } finally {
        if (seq === requestSeqRef.current) {
          setLoading(false);
          setRefreshing(false);
        }
      }
    },
    [selectedLabId, selectedDeviceId, statusFilter],
  );

  const loadDeviceHistory = useCallback(async (deviceId: string) => {
    setHistoryDeviceId(deviceId);
    setHistoryLoading(true);
    setHistoryError(null);
    try {
      const [history, latest] = await Promise.all([
        ApiClient.getDeviceMaintenanceHistory(deviceId),
        ApiClient.getLatestMaintenance(deviceId),
      ]);
      setHistoryRecords(history);
      setLatestRecord(latest);
    } catch (err) {
      setHistoryError(err instanceof Error ? err.message : 'Unable to load workstation maintenance history.');
      setHistoryRecords([]);
      setLatestRecord(null);
    } finally {
      setHistoryLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadData(true);
  }, [loadData]);

  useEffect(() => {
    if (initialDeviceParam) {
      void loadDeviceHistory(initialDeviceParam);
    }
  }, [initialDeviceParam, loadDeviceHistory]);

  useEffect(() => {
    if (modalMode === 'reassign') {
      technicianInputRef.current?.focus();
    } else if (modalMode === 'note') {
      noteInputRef.current?.focus();
    }
  }, [modalMode]);

  const stats = useMemo(() => {
    const nowMs = Date.now();
    let openCount = 0;
    let inProgressCount = 0;
    let resolvedCount = 0;
    let criticalCount = 0;
    let scheduledCount = 0;
    for (const r of records) {
      const st = r.resolution_status.toUpperCase();
      if (isResolvedStatus(st)) {
        resolvedCount += 1;
      } else if (st === 'IN_PROGRESS') {
        inProgressCount += 1;
      } else {
        openCount += 1;
      }
      const urgency = deriveUrgency(r, nowMs);
      if (urgency.critical) {
        criticalCount += 1;
      }
      if (r.next_maintenance_date && Number.isFinite(Date.parse(r.next_maintenance_date))) {
        scheduledCount += 1;
      }
    }
    return {
      total: records.length,
      openCount,
      inProgressCount,
      resolvedCount,
      criticalCount,
      scheduledCount,
    };
  }, [records]);

  const filteredAndSortedRecords = useMemo(() => {
    const nowMs = Date.now();
    const needle = search.trim().toLowerCase();
    const filtered = records.filter((rec) => {
      if (urgencyFilter === 'CRITICAL' && !deriveUrgency(rec, nowMs).critical) return false;
      if (urgencyFilter === 'FOLLOW_UP' && !rec.next_maintenance_date) return false;
      if (!needle) return true;
      const hay = [
        rec.device_id,
        rec.pc_number ?? '',
        rec.device_name ?? '',
        rec.lab_name ?? '',
        rec.issue_description,
        rec.action_taken,
        rec.technician_identifier,
        rec.resolution_status,
      ]
        .join(' ')
        .toLowerCase();
      return hay.includes(needle);
    });

    const sorted = [...filtered];
    sorted.sort((a, b) => {
      switch (sortBy) {
        case 'reported_asc':
          return Date.parse(a.maintenance_date) - Date.parse(b.maintenance_date);
        case 'updated_desc':
          return (
            Date.parse(b.updated_at || b.created_at || b.maintenance_date) -
            Date.parse(a.updated_at || a.created_at || a.maintenance_date)
          );
        case 'workstation':
          return (a.pc_number || a.device_id).localeCompare(b.pc_number || b.device_id);
        case 'status':
          return a.resolution_status.localeCompare(b.resolution_status);
        case 'reported_desc':
        default:
          return Date.parse(b.maintenance_date) - Date.parse(a.maintenance_date);
      }
    });
    return sorted;
  }, [records, search, urgencyFilter, sortBy]);

  useEffect(() => {
    setPageOffset(0);
  }, [search, selectedLabId, selectedDeviceId, statusFilter, urgencyFilter, sortBy]);

  const pagedRecords = useMemo(
    () => filteredAndSortedRecords.slice(pageOffset, pageOffset + PAGE_SIZE),
    [filteredAndSortedRecords, pageOffset],
  );

  const openCreateModal = (preselectedDeviceId?: string) => {
    const fallbackDevice = preselectedDeviceId || selectedDeviceId || devices[0]?.device_id || '';
    setModalMode('create');
    setEditingRecord(null);
    setFormDeviceId(fallbackDevice);
    setFormIssue('');
    setFormAction('');
    setFormAppendNote('');
    setFormTechnician('');
    setFormStatus('OPEN');
    setFormMaintenanceDate(toLocalDateTimeInput());
    setFormNextDate('');
    setFormError(null);
  };

  const openEditModal = (record: MaintenanceRecord, intent: Exclude<ModalIntent, 'create'> = 'edit') => {
    setDetailRecord(null);
    setModalMode(intent);
    setEditingRecord(record);
    setFormDeviceId(record.device_id);
    setFormIssue(record.issue_description);
    setFormAction(record.action_taken);
    setFormAppendNote('');
    setFormTechnician(record.technician_identifier);
    setFormStatus(intent === 'resolve' ? 'RESOLVED' : record.resolution_status);
    setFormMaintenanceDate(toLocalDateTimeInput(record.maintenance_date));
    setFormNextDate(toOptionalLocalDateTimeInput(record.next_maintenance_date));
    setFormError(null);
  };

  const closeModal = () => {
    if (formBusy) return;
    setModalMode(null);
    setEditingRecord(null);
    setFormError(null);
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const issue = formIssue.trim();
    const baseAction = formAction.trim();
    const extraNote = formAppendNote.trim();
    const combinedAction =
      modalMode === 'note'
        ? baseAction
          ? `${baseAction}\n[Note ${new Date().toLocaleString()}]: ${extraNote}`
          : extraNote
        : baseAction;
    const technician = formTechnician.trim();
    const statusVal = formStatus.trim();

    if (modalMode === 'note' && !extraNote) {
      setFormError('Enter the maintenance note you want to record.');
      return;
    }

    if (!formDeviceId || !issue || !combinedAction || !technician || !statusVal || !formMaintenanceDate) {
      setFormError('Complete workstation, date, technician, resolution status, issue, and action taken.');
      return;
    }

    setFormBusy(true);
    setFormError(null);
    setFeedback(null);
    try {
      if (modalMode === 'create') {
        const payload: MaintenanceRecordCreate = {
          issue_description: issue,
          maintenance_date: toUtcIso(formMaintenanceDate),
          action_taken: combinedAction,
          technician_identifier: technician,
          resolution_status: statusVal,
          next_maintenance_date: formNextDate ? toUtcIso(formNextDate) : null,
        };
        await ApiClient.createMaintenanceRecord(formDeviceId, payload);
        setFeedback(`Maintenance log created for workstation ${formDeviceId}.`);
      } else if (editingRecord) {
        const patch: MaintenanceRecordUpdate = {
          issue_description: issue,
          maintenance_date: toUtcIso(formMaintenanceDate),
          action_taken: combinedAction.slice(0, 2000),
          technician_identifier: technician,
          resolution_status: statusVal,
          next_maintenance_date: formNextDate ? toUtcIso(formNextDate) : null,
        };
        await ApiClient.updateMaintenanceRecord(editingRecord.record_id, patch);
        setFeedback(`Maintenance record updated (${statusVal}).`);
      }
      setModalMode(null);
      setEditingRecord(null);
      await loadData(false);
      if (historyDeviceId === formDeviceId) {
        await loadDeviceHistory(formDeviceId);
      }
    } catch (err) {
      setFormError(err instanceof Error ? err.message : 'Unable to save maintenance record.');
    } finally {
      setFormBusy(false);
    }
  };

  const handleDeviceFilterChange = (nextDeviceId: string) => {
    setSelectedDeviceId(nextDeviceId);
    if (nextDeviceId) {
      setSearchParams({ device: nextDeviceId }, { replace: true });
      void loadDeviceHistory(nextDeviceId);
    } else {
      setSearchParams({}, { replace: true });
    }
  };

  const clearFilters = () => {
    setSelectedLabId('');
    setSelectedDeviceId('');
    setStatusFilter('ALL');
    setUrgencyFilter('ALL');
    setSortBy('reported_desc');
    setSearch('');
    setPageOffset(0);
    setSearchParams({}, { replace: true });
  };

  const deviceOptions = useMemo(() => {
    if (!selectedLabId) return devices;
    return devices.filter((d) => d.lab_id === selectedLabId || d.lab_name === selectedLabId);
  }, [devices, selectedLabId]);

  const inspectedDevice = devices.find((d) => d.device_id === historyDeviceId);
  const nowMs = Date.now();

  const modalTitle =
    modalMode === 'create'
      ? 'Log workstation maintenance'
      : modalMode === 'reassign'
        ? 'Assign / reassign technician'
        : modalMode === 'note'
          ? 'Add maintenance note'
          : modalMode === 'resolve'
            ? 'Resolve maintenance issue'
            : 'Update maintenance record';

  return (
    <div className="maint-page">
      <header className="maint-header">
        <div>
          <div className="maint-eyebrow">
            <Wrench size={14} /> Hardware &amp; Service Lifecycle
          </div>
          <h1>Workstation Maintenance</h1>
          <p className="maint-subtitle">
            Manage hardware faults, technician assignments, resolution progress, and follow-up schedules per workstation.
          </p>
        </div>
        <div className="maint-header-actions">
          <button
            type="button"
            className="maint-btn"
            disabled={loading || refreshing}
            onClick={() => void loadData(false)}
          >
            <RefreshCw size={15} className={refreshing ? 'maint-spin' : ''} />
            Refresh
          </button>
          <button
            type="button"
            className="maint-btn maint-btn--primary"
            disabled={devices.length === 0}
            onClick={() => openCreateModal()}
          >
            <Plus size={16} />
            Log Maintenance
          </button>
        </div>
      </header>

      {feedback && (
        <div role="status" className="maint-banner maint-banner--success">
          <span className="maint-banner__body">
            <CheckCircle2 size={16} />
            {feedback}
          </span>
          <button type="button" onClick={() => setFeedback(null)} className="maint-btn maint-btn--sm" aria-label="Dismiss notice">
            <X size={14} />
          </button>
        </div>
      )}

      {error && (
        <div role="alert" className="maint-banner maint-banner--error">
          <span className="maint-banner__body">
            <AlertTriangle size={16} />
            {error}
          </span>
          <button type="button" onClick={() => void loadData(true)} className="maint-btn maint-btn--sm">
            Retry
          </button>
        </div>
      )}

      <section className="maint-kpis" aria-label="Maintenance summary">
        <article className="maint-kpi">
          <div className="maint-kpi__top">
            <span>Total Records</span>
            <ClipboardList size={15} color="#0D9488" />
          </div>
          <strong className="maint-kpi__value">{stats.total}</strong>
          <span className="maint-kpi__sub">Across authorized labs</span>
        </article>
        <article className="maint-kpi">
          <div className="maint-kpi__top">
            <span>Open Requests</span>
            <Clock size={15} color="#D97706" />
          </div>
          <strong className="maint-kpi__value" style={{ color: '#D97706' }}>{stats.openCount}</strong>
          <span className="maint-kpi__sub">Awaiting assignment / triage</span>
        </article>
        <article className="maint-kpi">
          <div className="maint-kpi__top">
            <span>In Progress</span>
            <Activity size={15} color="#2563EB" />
          </div>
          <strong className="maint-kpi__value" style={{ color: '#2563EB' }}>{stats.inProgressCount}</strong>
          <span className="maint-kpi__sub">Active technician repairs</span>
        </article>
        <article className="maint-kpi">
          <div className="maint-kpi__top">
            <span>Resolved</span>
            <CheckCircle2 size={15} color="#16A34A" />
          </div>
          <strong className="maint-kpi__value" style={{ color: '#16A34A' }}>{stats.resolvedCount}</strong>
          <span className="maint-kpi__sub">Verified closed service logs</span>
        </article>
        <article className="maint-kpi">
          <div className="maint-kpi__top">
            <span>Escalated / Past Due</span>
            <AlertTriangle size={15} color="#DC2626" />
          </div>
          <strong className="maint-kpi__value" style={{ color: '#DC2626' }}>{stats.criticalCount}</strong>
          <span className="maint-kpi__sub">{stats.scheduledCount} follow-up dates logged</span>
        </article>
      </section>

      <section className="maint-filters" aria-label="Maintenance filters">
        <div className="maint-filter-field maint-filter-field--wide">
          <label htmlFor="maint-search">Search</label>
          <div className="maint-input-wrap">
            <Search size={15} />
            <input
              id="maint-search"
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search issue, action, technician, workstation..."
              aria-label="Search maintenance records"
            />
          </div>
        </div>
        <div className="maint-filter-field">
          <label htmlFor="maint-lab-filter">Laboratory</label>
          <select
            id="maint-lab-filter"
            aria-label="Filter by laboratory"
            value={selectedLabId}
            onChange={(e) => {
              setSelectedLabId(e.target.value);
              handleDeviceFilterChange('');
            }}
            className="maint-select"
          >
            <option value="">All Laboratories</option>
            {labs.map((lab) => (
              <option key={lab.lab_id} value={lab.lab_id}>{lab.name}</option>
            ))}
          </select>
        </div>
        <div className="maint-filter-field">
          <label htmlFor="maint-device-filter">Workstation</label>
          <select
            id="maint-device-filter"
            aria-label="Filter by workstation"
            value={selectedDeviceId}
            onChange={(e) => handleDeviceFilterChange(e.target.value)}
            className="maint-select"
          >
            <option value="">All Workstations</option>
            {deviceOptions.map((d) => (
              <option key={d.device_id} value={d.device_id}>{d.pc_number} · {d.device_name}</option>
            ))}
          </select>
        </div>
        <div className="maint-filter-field">
          <label htmlFor="maint-status-filter">Status</label>
          <select
            id="maint-status-filter"
            aria-label="Filter by resolution status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="maint-select"
          >
            <option value="ALL">All Statuses</option>
            {RESOLUTION_STATUS_OPTIONS.map((st) => (
              <option key={st} value={st}>{st}</option>
            ))}
          </select>
        </div>
        <div className="maint-filter-field">
          <label htmlFor="maint-urgency-filter">Urgency</label>
          <select
            id="maint-urgency-filter"
            aria-label="Filter by urgency"
            value={urgencyFilter}
            onChange={(e) => setUrgencyFilter(e.target.value as 'ALL' | 'CRITICAL' | 'FOLLOW_UP')}
            className="maint-select"
          >
            <option value="ALL">All Priority Levels</option>
            <option value="CRITICAL">Escalated / Past Due</option>
            <option value="FOLLOW_UP">Has Follow-Up Date</option>
          </select>
        </div>
        <div className="maint-filter-field">
          <label htmlFor="maint-sort">Sort By</label>
          <select
            id="maint-sort"
            aria-label="Sort maintenance records"
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value as SortField)}
            className="maint-select"
          >
            <option value="reported_desc">Reported Date (Newest)</option>
            <option value="reported_asc">Reported Date (Oldest)</option>
            <option value="updated_desc">Last Updated (Newest)</option>
            <option value="workstation">Workstation (A–Z)</option>
            <option value="status">Resolution Status</option>
          </select>
        </div>
        <div className="maint-filter-actions">
          <button type="button" onClick={clearFilters} title="Clear filters" className="maint-btn">
            <Filter size={14} />
            Clear Filters
          </button>
        </div>
      </section>

      <div className="maint-layout">
        <section className="maint-panel">
          <div className="maint-panel__header">
            <h2>Maintenance Logs ({filteredAndSortedRecords.length})</h2>
            <span className="maint-panel__meta">
              {loading ? 'Synchronizing records…' : `Showing ${pagedRecords.length} of ${filteredAndSortedRecords.length} matching records`}
            </span>
          </div>

          {loading ? (
            <div className="maint-empty" role="status">Loading workstation maintenance records…</div>
          ) : filteredAndSortedRecords.length === 0 ? (
            <div className="maint-empty">
              <Wrench size={26} style={{ margin: '0 auto 8px', display: 'block' }} />
              <strong style={{ display: 'block', color: '#172033' }}>No maintenance records match the current filters.</strong>
              <span>Log a new service entry or adjust the laboratory, workstation, or status filters.</span>
            </div>
          ) : (
            <>
              <div className="maint-table-wrap">
                <table className="maint-table">
                  <thead>
                    <tr>
                      <th>Workstation</th>
                      <th>Laboratory</th>
                      <th>Issue &amp; Action Notes</th>
                      <th>Priority / Urgency</th>
                      <th>Status</th>
                      <th>Reported Date</th>
                      <th>Technician</th>
                      <th>Last Updated</th>
                      <th>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {pagedRecords.map((rec) => {
                      const urgency = deriveUrgency(rec, nowMs);
                      const resolved = isResolvedStatus(rec.resolution_status);
                      return (
                        <tr
                          key={rec.record_id}
                          className={historyDeviceId === rec.device_id ? 'maint-row--selected' : undefined}
                        >
                          <td>
                            <span className="maint-cell-primary">
                              <Monitor size={13} style={{ display: 'inline', marginRight: 5, color: '#4338E8' }} />
                              {rec.pc_number ? `${rec.pc_number} (${rec.device_id})` : rec.device_id}
                            </span>
                            {rec.device_name && <span className="maint-cell-sub">{rec.device_name}</span>}
                          </td>
                          <td>
                            {rec.lab_name ? (
                              <span className="maint-badge maint-badge--lab">{rec.lab_name}</span>
                            ) : (
                              <span className="maint-cell-sub">{rec.lab_id || 'Unassigned'}</span>
                            )}
                          </td>
                          <td>
                            <div className="maint-issue-summary">{rec.issue_description}</div>
                            <div className="maint-action-preview">
                              <strong>Action:</strong> {rec.action_taken}
                            </div>
                          </td>
                          <td>
                            <span className={urgency.className}>{urgency.label}</span>
                          </td>
                          <td>
                            <span className={statusBadgeClass(rec.resolution_status)}>{rec.resolution_status}</span>
                          </td>
                          <td>
                            <span className="maint-cell-primary">{formatDateTime(rec.maintenance_date)}</span>
                            <span className="maint-cell-sub">
                              Next due: {formatDateTime(rec.next_maintenance_date)}
                            </span>
                          </td>
                          <td>
                            <span className="maint-cell-primary">
                              <UserCheck size={13} style={{ display: 'inline', marginRight: 4, color: '#64748B' }} />
                              Technician: {rec.technician_identifier}
                            </span>
                          </td>
                          <td>
                            <span>{formatDateTime(rec.updated_at || rec.created_at || rec.maintenance_date)}</span>
                          </td>
                          <td>
                            <div className="maint-row-actions">
                              <button
                                type="button"
                                className="maint-btn maint-btn--sm"
                                onClick={() => setDetailRecord(rec)}
                              >
                                <Eye size={13} /> Details
                              </button>
                              <button
                                type="button"
                                className="maint-btn maint-btn--sm"
                                onClick={() => {
                                  void loadDeviceHistory(rec.device_id);
                                  if (typeof timelineRef.current?.scrollIntoView === 'function') {
                                    timelineRef.current.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
                                  }
                                }}
                              >
                                <History size={13} /> History
                              </button>
                              <button
                                type="button"
                                className="maint-btn maint-btn--sm maint-btn--tint"
                                onClick={() => openEditModal(rec, 'edit')}
                              >
                                <Pencil size={13} /> Update
                              </button>
                              {!resolved && (
                                <button
                                  type="button"
                                  className="maint-btn maint-btn--sm maint-btn--success-tint"
                                  onClick={() => openEditModal(rec, 'resolve')}
                                >
                                  <CheckCircle2 size={13} /> Resolve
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

              {filteredAndSortedRecords.length > PAGE_SIZE && (
                <div className="maint-pagination">
                  <span>
                    Showing {pageOffset + 1}–{Math.min(pageOffset + PAGE_SIZE, filteredAndSortedRecords.length)} of{' '}
                    {filteredAndSortedRecords.length}
                  </span>
                  <div className="maint-pagination__btns">
                    <button
                      type="button"
                      className="maint-btn maint-btn--sm"
                      disabled={pageOffset === 0}
                      onClick={() => setPageOffset((prev) => Math.max(0, prev - PAGE_SIZE))}
                    >
                      <ChevronLeft size={14} /> Previous
                    </button>
                    <button
                      type="button"
                      className="maint-btn maint-btn--sm"
                      disabled={pageOffset + PAGE_SIZE >= filteredAndSortedRecords.length}
                      onClick={() => setPageOffset((prev) => prev + PAGE_SIZE)}
                    >
                      Next <ChevronRight size={14} />
                    </button>
                  </div>
                </div>
              )}
            </>
          )}
        </section>

        <aside ref={timelineRef} className="maint-panel" aria-label="Workstation maintenance history">
          <div className="maint-panel__header">
            <div>
              <h2>Workstation Timeline</h2>
              <span className="maint-panel__meta">
                {historyDeviceId
                  ? inspectedDevice
                    ? `${inspectedDevice.pc_number} · ${inspectedDevice.device_name}`
                    : historyDeviceId
                  : 'Select History on any record or pick a workstation'}
              </span>
            </div>
            {historyDeviceId && (
              <button
                type="button"
                onClick={() => openCreateModal(historyDeviceId)}
                className="maint-btn maint-btn--sm maint-btn--tint"
              >
                + Log for PC
              </button>
            )}
          </div>

          <div className="maint-timeline-body">
            {!historyDeviceId ? (
              <div className="maint-empty" style={{ margin: 0 }}>
                Click <strong>History</strong> on any maintenance log or select a workstation filter to review full service history.
              </div>
            ) : historyLoading ? (
              <p className="maint-panel__meta" style={{ textAlign: 'center', padding: '18px 0' }}>
                Loading workstation history…
              </p>
            ) : historyError ? (
              <div role="alert" className="maint-banner maint-banner--error">
                {historyError}
              </div>
            ) : (
              <>
                {latestRecord ? (
                  <div className="maint-latest-card">
                    <div className="maint-latest-card__top">
                      <span>Latest Verified Service</span>
                      <span className={statusBadgeClass(latestRecord.resolution_status)}>
                        {latestRecord.resolution_status}
                      </span>
                    </div>
                    <strong style={{ display: 'block', color: '#172033' }}>{latestRecord.issue_description}</strong>
                    <span className="maint-cell-sub">Technician: {latestRecord.technician_identifier}</span>
                    <span className="maint-cell-sub">Date: {formatDateTime(latestRecord.maintenance_date)}</span>
                  </div>
                ) : (
                  <p className="maint-panel__meta">No service record exists yet for this workstation.</p>
                )}

                <ol className="maint-timeline-list">
                  {historyRecords.map((item) => (
                    <li key={item.record_id} className="maint-timeline-item">
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                        <strong>{formatDateTime(item.maintenance_date)}</strong>
                        <span className={statusBadgeClass(item.resolution_status)}>{item.resolution_status}</span>
                      </div>
                      <p style={{ margin: '6px 0 3px', color: '#172033', fontWeight: 500 }}>{item.issue_description}</p>
                      <p style={{ margin: 0, color: '#64748B' }}>{item.action_taken}</p>
                    </li>
                  ))}
                </ol>
              </>
            )}
          </div>
        </aside>
      </div>

      {detailRecord && (
        <div
          className="maint-modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-labelledby="maint-detail-title"
          onClick={() => setDetailRecord(null)}
        >
          <section className="maint-modal" onClick={(e) => e.stopPropagation()}>
            <header className="maint-modal__header">
              <div>
                <div className="maint-eyebrow">Service Record Details</div>
                <h2 id="maint-detail-title">
                  {detailRecord.pc_number ? `${detailRecord.pc_number} (${detailRecord.device_id})` : detailRecord.device_id}
                </h2>
              </div>
              <button
                type="button"
                className="maint-btn maint-btn--sm"
                aria-label="Close maintenance details"
                onClick={() => setDetailRecord(null)}
              >
                <X size={16} />
              </button>
            </header>

            <div className="maint-detail-grid">
              <div className="maint-detail-box">
                <span>Status &amp; Urgency</span>
                <strong>{detailRecord.resolution_status} · {deriveUrgency(detailRecord, nowMs).label}</strong>
              </div>
              <div className="maint-detail-box">
                <span>Laboratory</span>
                <strong>{detailRecord.lab_name || detailRecord.lab_id || 'Unassigned'}</strong>
              </div>
              <div className="maint-detail-box">
                <span>Assigned Technician</span>
                <strong>{detailRecord.technician_identifier}</strong>
              </div>
              <div className="maint-detail-box">
                <span>Reported / Service Date</span>
                <strong>{formatDateTime(detailRecord.maintenance_date)}</strong>
              </div>
              <div className="maint-detail-box">
                <span>Next Follow-Up Due</span>
                <strong>{formatDateTime(detailRecord.next_maintenance_date)}</strong>
              </div>
              <div className="maint-detail-box">
                <span>Last Updated</span>
                <strong>{formatDateTime(detailRecord.updated_at || detailRecord.created_at)}</strong>
              </div>
            </div>

            <div className="maint-detail-box" style={{ marginBottom: 10 }}>
              <span>Issue Description</span>
              <strong>{detailRecord.issue_description}</strong>
            </div>
            <div className="maint-detail-box" style={{ marginBottom: 16 }}>
              <span>Action Taken &amp; Maintenance Notes</span>
              <strong style={{ whiteSpace: 'pre-wrap' }}>{detailRecord.action_taken}</strong>
            </div>

            <div className="maint-modal__footer">
              <button type="button" className="maint-btn" onClick={() => openEditModal(detailRecord, 'reassign')}>
                Reassign Technician
              </button>
              <button type="button" className="maint-btn" onClick={() => openEditModal(detailRecord, 'note')}>
                Add Note
              </button>
              <button type="button" className="maint-btn maint-btn--tint" onClick={() => openEditModal(detailRecord, 'edit')}>
                Edit Record
              </button>
              {!isResolvedStatus(detailRecord.resolution_status) && (
                <button type="button" className="maint-btn maint-btn--primary" onClick={() => openEditModal(detailRecord, 'resolve')}>
                  Resolve Issue
                </button>
              )}
            </div>
          </section>
        </div>
      )}

      {modalMode && (
        <div
          className="maint-modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-labelledby="maintenance-modal-title"
          onClick={() => !formBusy && closeModal()}
        >
          <section className="maint-modal" onClick={(e) => e.stopPropagation()}>
            <header className="maint-modal__header">
              <h2 id="maintenance-modal-title">{modalTitle}</h2>
              <button
                type="button"
                disabled={formBusy}
                onClick={closeModal}
                className="maint-btn maint-btn--sm"
                aria-label="Close maintenance modal"
              >
                <X size={16} />
              </button>
            </header>

            {formError && (
              <div role="alert" className="maint-banner maint-banner--error" style={{ marginBottom: 14 }}>
                {formError}
              </div>
            )}

            {modalMode === 'resolve' && (
              <div className="maint-impact-note" style={{ marginBottom: 14 }}>
                <strong>Resolution Confirmation:</strong> Saving changes marks this service ticket{' '}
                <strong>{formStatus}</strong> and updates the workstation&apos;s verified maintenance history.
              </div>
            )}

            <form className="maint-form" onSubmit={(e) => void handleSubmit(e)}>
              <label className="maint-field">
                Workstation
                <select
                  required
                  disabled={modalMode !== 'create' || formBusy}
                  value={formDeviceId}
                  onChange={(e) => setFormDeviceId(e.target.value)}
                >
                  <option value="">Select workstation</option>
                  {devices.map((d) => (
                    <option key={d.device_id} value={d.device_id}>
                      {d.pc_number} · {d.device_name} ({d.lab_name})
                    </option>
                  ))}
                </select>
              </label>

              <div className="maint-form-row">
                <label className="maint-field">
                  Technician identifier
                  <input
                    ref={technicianInputRef}
                    required
                    maxLength={255}
                    disabled={formBusy}
                    value={formTechnician}
                    onChange={(e) => setFormTechnician(e.target.value)}
                    placeholder="tech-alice"
                  />
                </label>

                <label className="maint-field">
                  Resolution status
                  <select
                    required
                    disabled={formBusy}
                    value={formStatus}
                    onChange={(e) => setFormStatus(e.target.value)}
                  >
                    {RESOLUTION_STATUS_OPTIONS.map((st) => (
                      <option key={st} value={st}>{st}</option>
                    ))}
                  </select>
                </label>
              </div>

              <div className="maint-form-row">
                <label className="maint-field">
                  Maintenance date &amp; time
                  <input
                    type="datetime-local"
                    required
                    disabled={formBusy}
                    value={formMaintenanceDate}
                    onChange={(e) => setFormMaintenanceDate(e.target.value)}
                  />
                </label>

                <label className="maint-field">
                  Next maintenance due (optional)
                  <input
                    type="datetime-local"
                    disabled={formBusy}
                    value={formNextDate}
                    onChange={(e) => setFormNextDate(e.target.value)}
                  />
                </label>
              </div>

              <label className="maint-field">
                Issue description
                <textarea
                  required
                  maxLength={2000}
                  rows={3}
                  disabled={formBusy}
                  value={formIssue}
                  onChange={(e) => setFormIssue(e.target.value)}
                  placeholder="Describe the hardware fault or scheduled inspection..."
                />
              </label>

              {modalMode === 'note' ? (
                <label className="maint-field">
                  Additional maintenance note
                  <textarea
                    ref={noteInputRef}
                    required
                    maxLength={1500}
                    rows={3}
                    disabled={formBusy}
                    value={formAppendNote}
                    onChange={(e) => setFormAppendNote(e.target.value)}
                    placeholder="Add timestamped progress note or diagnostic observation..."
                  />
                  <span className="maint-field-hint">Appends cleanly to existing action notes in the service log.</span>
                </label>
              ) : (
                <label className="maint-field">
                  Action taken
                  <textarea
                    required
                    maxLength={2000}
                    rows={3}
                    disabled={formBusy}
                    value={formAction}
                    onChange={(e) => setFormAction(e.target.value)}
                    placeholder="Describe diagnostic steps, replacement parts, or pending work..."
                  />
                </label>
              )}

              <div className="maint-modal__footer">
                <button type="button" disabled={formBusy} onClick={closeModal} className="maint-btn">
                  Cancel
                </button>
                <button type="submit" disabled={formBusy} className="maint-btn maint-btn--primary">
                  {formBusy ? 'Saving…' : modalMode === 'create' ? 'Save record' : 'Update record'}
                </button>
              </div>
            </form>
          </section>
        </div>
      )}
    </div>
  );
}
