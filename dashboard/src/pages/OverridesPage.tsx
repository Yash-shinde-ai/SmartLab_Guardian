import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Clock,
  Clock3,
  Eye,
  FileText,
  KeyRound,
  Loader2,
  MonitorSmartphone,
  MoreHorizontal,
  PowerOff,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  Trash2,
  X,
  XCircle,
  Zap,
} from 'lucide-react';
import { ApiClient } from '../services/api';
import type {
  AuditLogItem,
  DashboardDevice,
  Lab,
  ShutdownEvent,
  WorkstationOverride,
} from '../types/models';
import './PowerControl.css';

type DerivedOverrideStatus = 'ACTIVE' | 'EXPIRING_SOON' | 'EXPIRED' | 'REVOKED' | 'SCHEDULED';

interface EnrichedOverride extends WorkstationOverride {
  pcNumber: string;
  deviceName: string;
  labName: string;
  creatorUsername?: string;
  derivedStatus: DerivedOverrideStatus;
}

const ALL_LABS = 'All Laboratories';

const DURATION_PRESETS: Array<{ label: string; minutes: number | null }> = [
  { label: '15 minutes', minutes: 15 },
  { label: '30 minutes', minutes: 30 },
  { label: '1 hour', minutes: 60 },
  { label: '2 hours', minutes: 120 },
  { label: '4 hours', minutes: 240 },
  { label: 'Custom expiry', minutes: null },
];

const EXTEND_PRESETS: Array<{ label: string; minutes: number }> = [
  { label: '15 minutes', minutes: 15 },
  { label: '30 minutes', minutes: 30 },
  { label: '1 hour', minutes: 60 },
  { label: '2 hours', minutes: 120 },
];

const HISTORY_FILTERS = ['ALL', 'ACTIVE', 'EXPIRING_SOON', 'EXPIRED', 'REVOKED'] as const;
type HistoryFilter = (typeof HISTORY_FILTERS)[number];

function canManageOverridesRole(role: string | null): boolean {
  return role === 'SUPER_ADMIN' || role === 'LAB_ADMIN' || role === 'FACULTY';
}

function defaultCustomExpiryLocal(): string {
  const target = new Date(Date.now() + 60 * 60_000);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${target.getFullYear()}-${pad(target.getMonth() + 1)}-${pad(target.getDate())}T${pad(target.getHours())}:${pad(target.getMinutes())}`;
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
  });
}

function formatRemaining(expiresAt: string, derivedStatus: DerivedOverrideStatus, nowMs: number): string {
  if (derivedStatus === 'REVOKED') return 'Revoked';
  if (derivedStatus === 'EXPIRED') return 'Expired';
  if (derivedStatus === 'SCHEDULED') return 'Scheduled';
  const diffMs = Date.parse(expiresAt) - nowMs;
  if (!Number.isFinite(diffMs) || diffMs <= 0) return 'Expired';
  const totalMinutes = Math.ceil(diffMs / 60_000);
  if (totalMinutes <= 1) return '< 1m';
  if (totalMinutes < 60) return `${totalMinutes}m`;
  const hours = Math.floor(totalMinutes / 60);
  const mins = totalMinutes % 60;
  return mins > 0 ? `${hours}h ${mins}m` : `${hours}h`;
}

function formatDurationBetween(startedAt: string, expiresAt: string): string {
  const startMs = Date.parse(startedAt);
  const endMs = Date.parse(expiresAt);
  if (!Number.isFinite(startMs) || !Number.isFinite(endMs) || endMs <= startMs) return '—';
  const mins = Math.round((endMs - startMs) / 60_000);
  if (mins < 60) return `${mins} min`;
  const hours = Math.floor(mins / 60);
  const rem = mins % 60;
  return rem > 0 ? `${hours}h ${rem}m` : `${hours}h`;
}

function resolveDerivedStatus(override: WorkstationOverride, nowMs: number): DerivedOverrideStatus {
  const rawStatus = (override.status || '').toUpperCase();
  if (rawStatus === 'CANCELLED' || rawStatus === 'REVOKED') return 'REVOKED';
  if (rawStatus === 'SCHEDULED') return 'SCHEDULED';
  const expiresMs = Date.parse(override.expires_at);
  if (rawStatus === 'EXPIRED' || !Number.isFinite(expiresMs) || expiresMs <= nowMs) {
    return 'EXPIRED';
  }
  if (expiresMs - nowMs <= 15 * 60_000) {
    return 'EXPIRING_SOON';
  }
  return 'ACTIVE';
}

const OVERRIDE_AUDIT_RESOURCE_TYPES = [
  'OVERRIDE_CREATE',
  'OVERRIDE_EXTEND',
  'OVERRIDE_CANCEL',
  'OVERRIDE',
] as const;

function formatAuditActionLabel(resourceType: string, result: string): string {
  switch (resourceType) {
    case 'OVERRIDE_CREATE':
      return 'Override Created';
    case 'OVERRIDE_EXTEND':
      return 'Override Extended';
    case 'OVERRIDE_CANCEL':
      return 'Override Revoked';
    case 'OVERRIDE':
      return result === 'DENIED' ? 'Access Denied' : 'Override Check';
    default:
      return resourceType;
  }
}

function parseAuditResourceTarget(resourceId: string): { deviceId: string | null; overrideRef: string } {
  const sep = resourceId.indexOf(':');
  if (sep > 0 && sep < resourceId.length - 1) {
    return {
      deviceId: resourceId.slice(0, sep),
      overrideRef: resourceId.slice(sep + 1),
    };
  }
  return { deviceId: null, overrideRef: resourceId };
}

async function fetchAllOverrideAuditEvents(): Promise<AuditLogItem[]> {
  if (typeof ApiClient.getAuditLogs !== 'function') return [];
  const results = await Promise.allSettled(
    OVERRIDE_AUDIT_RESOURCE_TYPES.map((resourceType) =>
      ApiClient.getAuditLogs({ limit: 50, resource_type: resourceType }),
    ),
  );
  const byEventId = new Map<string, AuditLogItem>();
  let anySucceeded = false;
  let firstError: unknown = null;

  results.forEach((res) => {
    if (res.status === 'fulfilled') {
      anySucceeded = true;
      res.value.forEach((item) => {
        if (
          item.resource_type === 'OVERRIDE' ||
          item.resource_type.startsWith('OVERRIDE_')
        ) {
          byEventId.set(item.event_id, item);
        }
      });
    } else if (firstError === null) {
      firstError = res.reason;
    }
  });

  if (!anySucceeded && firstError !== null) {
    throw firstError;
  }

  return Array.from(byEventId.values()).sort((a, b) => {
    const dt = (Date.parse(b.recorded_at) || 0) - (Date.parse(a.recorded_at) || 0);
    return dt !== 0 ? dt : b.event_id.localeCompare(a.event_id);
  });
}

function escapeCsvCell(value: unknown): string {
  const str = String(value ?? '');
  const neutralized = /^[=+\-@]/.test(str) ? `'${str}` : str;
  if (/[",\n\r]/.test(neutralized)) {
    return `"${neutralized.replace(/"/g, '""')}"`;
  }
  return neutralized;
}

function exportOverridesCsv(overrides: EnrichedOverride[]): void {
  const header = [
    'Override ID',
    'Device ID',
    'PC Number',
    'Laboratory',
    'Status',
    'Admin Session ID',
    'Started At',
    'Expires At',
    'Duration',
    'Reason',
  ];
  const rows = overrides.map((o) =>
    [
      o.override_id,
      o.device_id,
      o.pcNumber,
      o.labName,
      o.derivedStatus,
      o.admin_session_id,
      o.started_at,
      o.expires_at,
      formatDurationBetween(o.started_at, o.expires_at),
      o.reason,
    ]
      .map(escapeCsvCell)
      .join(','),
  );
  const csv = [header.map(escapeCsvCell).join(','), ...rows].join('\n');
  if (typeof URL === 'undefined' || typeof URL.createObjectURL !== 'function') return;
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = 'smartlab-overrides-history.csv';
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  URL.revokeObjectURL(url);
}

function SelectControl({
  id,
  ariaLabel,
  value,
  options,
  disabled,
  onChange,
}: {
  id?: string;
  ariaLabel: string;
  value: string;
  options: Array<string | { value: string; label: string }>;
  disabled?: boolean;
  onChange: (value: string) => void;
}) {
  return (
    <div className="schedule-select" style={{ width: '100%' }}>
      <select
        id={id}
        aria-label={ariaLabel}
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
        style={{ width: '100%' }}
      >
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
    </div>
  );
}

function StatusBadge({ status }: { status: DerivedOverrideStatus }) {
  const config: Record<DerivedOverrideStatus, { color: string; label: string }> = {
    ACTIVE: { color: '#16A34A', label: 'Active' },
    SCHEDULED: { color: '#4338E8', label: 'Scheduled' },
    EXPIRING_SOON: { color: '#D97706', label: 'Expiring Soon' },
    EXPIRED: { color: '#64748B', label: 'Expired' },
    REVOKED: { color: '#DC2626', label: 'Revoked' },
  };
  const { color, label } = config[status];
  return (
    <span className="override-status-badge" style={{ color, borderColor: color }}>
      <span className="status-dot" style={{ background: color }} />
      {label}
    </span>
  );
}

function StatCard({
  label,
  value,
  detail,
  icon,
  tone,
}: {
  label: string;
  value: string;
  detail: string;
  icon: React.ReactNode;
  tone: string;
}) {
  const toneColors: Record<string, string> = {
    blue: '#4338E8',
    green: '#16A34A',
    amber: '#D97706',
    red: '#DC2626',
    cyan: '#0D9488',
  };
  return (
    <div className="override-stat-card">
      <div className="override-stat-top">
        <span>{label}</span>
        <span
          className="override-stat-icon"
          style={{ color: toneColors[tone], borderColor: toneColors[tone] }}
        >
          {icon}
        </span>
      </div>
      <div className="override-stat-value">{value}</div>
      <small style={{ display: 'block', marginTop: 6, color: '#64748B', fontSize: 10 }}>
        {detail}
      </small>
    </div>
  );
}

function WorkstationSelector({
  devices,
  labs,
  selectedIds,
  canManage,
  onToggleDevice,
  onSelectVisible,
  onClear,
}: {
  devices: DashboardDevice[];
  labs: Lab[];
  selectedIds: string[];
  canManage: boolean;
  onToggleDevice: (device: DashboardDevice) => void;
  onSelectVisible: (visible: DashboardDevice[]) => void;
  onClear: () => void;
}) {
  const [search, setSearch] = useState('');
  const [labFilter, setLabFilter] = useState(ALL_LABS);

  const labOptions = useMemo(() => {
    const list: Array<{ value: string; label: string }> = [
      { value: ALL_LABS, label: ALL_LABS },
    ];
    const seen = new Set<string>([ALL_LABS]);
    labs.forEach((lab) => {
      if (!seen.has(lab.lab_id)) {
        seen.add(lab.lab_id);
        list.push({ value: lab.lab_id, label: lab.name });
      }
    });
    devices.forEach((dev) => {
      const idOrName = dev.lab_id || dev.lab_name;
      if (idOrName && !seen.has(idOrName)) {
        seen.add(idOrName);
        list.push({ value: idOrName, label: dev.lab_name || idOrName });
      }
    });
    return list;
  }, [labs, devices]);

  const filtered = useMemo(
    () =>
      devices.filter((dev) => {
        const matchesSearch =
          !search.trim() ||
          `${dev.device_id} ${dev.pc_number} ${dev.device_name} ${dev.lab_name}`
            .toLowerCase()
            .includes(search.toLowerCase());
        const matchesLab =
          labFilter === ALL_LABS || dev.lab_id === labFilter || dev.lab_name === labFilter;
        return matchesSearch && matchesLab;
      }),
    [devices, search, labFilter],
  );

  return (
    <div className="workstation-selector">
      <div className="selector-header">
        <h3>Select Target Workstations</h3>
        <div className="selector-actions" style={{ display: 'flex', gap: 6 }}>
          <button
            type="button"
            onClick={() => onSelectVisible(filtered)}
            disabled={!canManage || filtered.length === 0}
          >
            Select Visible ({filtered.length})
          </button>
          <button
            type="button"
            onClick={onClear}
            disabled={!canManage || selectedIds.length === 0}
          >
            Clear ({selectedIds.length})
          </button>
        </div>
      </div>

      <div className="selector-filters">
        <div className="selector-search">
          <Search size={14} aria-hidden="true" />
          <input
            aria-label="Search target workstations"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search by PC number, device ID, or lab..."
          />
        </div>
        <div className="selector-lab-filter">
          <SelectControl
            ariaLabel="Filter workstations by laboratory"
            value={labFilter}
            options={labOptions}
            onChange={setLabFilter}
          />
        </div>
      </div>

      {filtered.length === 0 ? (
        <div className="override-empty" style={{ minHeight: 140 }}>
          <MonitorSmartphone size={28} />
          <strong>
            {devices.length === 0
              ? 'No enrolled workstations available'
              : 'No workstations match your filter'}
          </strong>
          <span style={{ fontSize: 11 }}>
            {devices.length === 0
              ? 'Enroll or register workstations in your accessible labs before applying overrides.'
              : 'Try clearing the search query or choosing another laboratory.'}
          </span>
        </div>
      ) : (
        <div className="workstation-list">
          {filtered.map((dev) => {
            const isSelected = selectedIds.includes(dev.device_id);
            return (
              <button
                key={dev.device_id}
                type="button"
                aria-pressed={isSelected}
                disabled={!canManage}
                className={`workstation-item ${isSelected ? 'selected' : ''}`}
                onClick={() => onToggleDevice(dev)}
              >
                <div className="workstation-item-main">
                  <div className="workstation-item-header">
                    <span className="workstation-id">
                      {dev.pc_number} · {dev.device_name}
                    </span>
                    <MonitorSmartphone size={14} aria-hidden="true" />
                  </div>
                  <div className="workstation-lab">
                    {dev.lab_name} ({dev.device_id})
                  </div>
                </div>
                <div className="workstation-item-details">
                  <div className="workstation-detail" style={{ display: 'flex', gap: 6, fontSize: 11 }}>
                    <span>State:</span>
                    <strong>{dev.state}</strong>
                  </div>
                  {dev.intelligence && (
                    <div className="workstation-detail" style={{ display: 'flex', gap: 6, fontSize: 11 }}>
                      <span>Decision:</span>
                      <strong>
                        {dev.intelligence.decision} ({dev.intelligence.reason})
                      </strong>
                    </div>
                  )}
                  <div className="workstation-detail" style={{ display: 'flex', gap: 6, fontSize: 11 }}>
                    <Clock size={12} aria-hidden="true" />
                    <span>
                      Last seen:{' '}
                      {dev.last_seen_at ? formatDateTime(dev.last_seen_at) : 'Never'}
                    </span>
                  </div>
                </div>
                {isSelected && <Check size={16} className="selection-check" aria-hidden="true" />}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}

function ConfirmationModal({
  isOpen,
  submitting,
  targets,
  durationLabel,
  expiresAtIso,
  reason,
  onClose,
  onConfirm,
}: {
  isOpen: boolean;
  submitting: boolean;
  targets: DashboardDevice[];
  durationLabel: string;
  expiresAtIso: string;
  reason: string;
  onClose: () => void;
  onConfirm: () => void;
}) {
  useEffect(() => {
    if (!isOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !submitting) onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isOpen, submitting, onClose]);

  if (!isOpen) return null;

  const targetSummary =
    targets.length === 1
      ? `${targets[0].pc_number} (${targets[0].lab_name})`
      : `${targets.length} workstations (${targets.map((t) => t.pc_number).join(', ')})`;

  return (
    <div className="override-modal-backdrop" onClick={() => !submitting && onClose()}>
      <div
        className="override-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="confirm-override-title"
        onClick={(e) => e.stopPropagation()}
      >
        <button
          type="button"
          className="override-modal-close"
          aria-label="Close confirmation modal"
          onClick={onClose}
          disabled={submitting}
        >
          <X size={18} />
        </button>

        <div className="modal-icon">
          <ShieldCheck size={32} />
        </div>

        <h2 id="confirm-override-title">Confirm Temporary Keep-On Override</h2>
        <p className="modal-subtitle">
          Authorize selected workstation(s) to remain powered on until expiry:
        </p>

        <div className="modal-details">
          <div className="modal-detail-row">
            <span>Action:</span>
            <strong>Prevent Shutdown (Keep-On)</strong>
          </div>
          <div className="modal-detail-row">
            <span>Target(s):</span>
            <strong>{targetSummary}</strong>
          </div>
          <div className="modal-detail-row">
            <span>Duration:</span>
            <strong>{durationLabel}</strong>
          </div>
          <div className="modal-detail-row">
            <span>Expires At:</span>
            <strong>{formatDateTime(expiresAtIso)}</strong>
          </div>
          <div className="modal-detail-row">
            <span>Reason:</span>
            <strong>{reason}</strong>
          </div>
        </div>

        <div className="pwr-impact-box" style={{ marginTop: 14, marginBottom: 0 }}>
          <strong>Action Impact:</strong> Exempts the selected workstation(s) from automated idle and post-schedule shutdown triggers until{' '}
          <strong>{formatDateTime(expiresAtIso)}</strong>. Every grant is recorded in authorization audit logs and expires automatically.
        </div>

        <div className="modal-actions">
          <button type="button" onClick={onClose} disabled={submitting}>
            Cancel
          </button>
          <button
            type="button"
            className="confirm-button"
            onClick={onConfirm}
            disabled={submitting}
          >
            {submitting ? <Loader2 size={14} className="spinner" /> : <Check size={14} />}
            {submitting ? 'Applying…' : 'Confirm Override'}
          </button>
        </div>
      </div>
    </div>
  );
}

function ExtendOverrideModal({
  override,
  submitting,
  onClose,
  onConfirm,
}: {
  override: EnrichedOverride | null;
  submitting: boolean;
  onClose: () => void;
  onConfirm: (override: EnrichedOverride, addMinutes: number, reason: string) => void;
}) {
  const [addMinutes, setAddMinutes] = useState(30);
  const [reason, setReason] = useState('');
  const [localError, setLocalError] = useState('');

  useEffect(() => {
    if (override) {
      setAddMinutes(30);
      setReason(override.reason);
      setLocalError('');
    }
  }, [override]);

  useEffect(() => {
    if (!override) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !submitting) onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [override, submitting, onClose]);

  if (!override) return null;

  const baseMs = Math.max(Date.parse(override.expires_at) || Date.now(), Date.now());
  const nextExpiresIso = new Date(baseMs + addMinutes * 60_000).toISOString();

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = reason.trim();
    if (!cleaned) {
      setLocalError('Please provide a reason for the extended override.');
      return;
    }
    setLocalError('');
    onConfirm(override, addMinutes, cleaned);
  };

  return (
    <div className="override-modal-backdrop" onClick={() => !submitting && onClose()}>
      <form
        className="override-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="extend-override-title"
        onSubmit={handleSubmit}
        onClick={(e) => e.stopPropagation()}
      >
        <button
          type="button"
          className="override-modal-close"
          aria-label="Close extend modal"
          onClick={onClose}
          disabled={submitting}
        >
          <X size={18} />
        </button>

        <div className="modal-icon">
          <Clock3 size={28} />
        </div>
        <h2 id="extend-override-title">Extend Active Override</h2>
        <p className="modal-subtitle">
          Atomically extends this active override in place and records an ALLOWED audit event via POST
          /api/v1/overrides/{override.override_id.slice(0, 8)}…/extend.
        </p>

        <div className="modal-details" style={{ marginBottom: 14 }}>
          <div className="modal-detail-row">
            <span>Workstation:</span>
            <strong>
              {override.pcNumber} ({override.labName})
            </strong>
          </div>
          <div className="modal-detail-row">
            <span>Current Expiry:</span>
            <strong>{formatDateTime(override.expires_at)}</strong>
          </div>
          <div className="modal-detail-row">
            <span>New Expiry:</span>
            <strong>{formatDateTime(nextExpiresIso)}</strong>
          </div>
        </div>

        <div className="pwr-impact-box" style={{ marginBottom: 14 }}>
          <strong>Action Impact:</strong> Extends active keep-on protection in place until{' '}
          <strong>{formatDateTime(nextExpiresIso)}</strong> without interrupting workstation state.
        </div>

        <div className="config-field">
          <label htmlFor="extend-duration">Extension Duration</label>
          <SelectControl
            id="extend-duration"
            ariaLabel="Extension Duration"
            value={String(addMinutes)}
            options={EXTEND_PRESETS.map((p) => ({
              value: String(p.minutes),
              label: `+ ${p.label}`,
            }))}
            disabled={submitting}
            onChange={(val) => setAddMinutes(Number(val))}
          />
        </div>

        <div className="config-field">
          <label htmlFor="extend-reason">
            Updated Reason <span className="required">*</span>
          </label>
          <input
            id="extend-reason"
            className="config-input"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            disabled={submitting}
          />
        </div>

        {localError && (
          <div className="override-error" role="alert">
            <AlertCircle size={15} /> {localError}
          </div>
        )}

        <div className="modal-actions">
          <button type="button" onClick={onClose} disabled={submitting}>
            Cancel
          </button>
          <button type="submit" className="confirm-button" disabled={submitting}>
            {submitting ? <Loader2 size={14} className="spinner" /> : <Check size={14} />}
            {submitting ? 'Extending…' : 'Confirm Extension'}
          </button>
        </div>
      </form>
    </div>
  );
}

function RevokeOverrideModal({
  override,
  submitting,
  onClose,
  onConfirm,
}: {
  override: EnrichedOverride | null;
  submitting: boolean;
  onClose: () => void;
  onConfirm: (override: EnrichedOverride) => void;
}) {
  useEffect(() => {
    if (!override) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !submitting) onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [override, submitting, onClose]);

  if (!override) return null;

  return (
    <div className="override-modal-backdrop" onClick={() => !submitting && onClose()}>
      <div
        className="override-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="revoke-override-title"
        onClick={(e) => e.stopPropagation()}
      >
        <button
          type="button"
          className="override-modal-close"
          aria-label="Close revoke modal"
          onClick={onClose}
          disabled={submitting}
        >
          <X size={18} />
        </button>

        <div className="modal-icon" style={{ color: '#DC2626', background: '#FEE2E2' }}>
          <Trash2 size={28} />
        </div>
        <h2 id="revoke-override-title">Revoke Active Override?</h2>
        <p className="modal-subtitle">
          Cancels this temporary keep-on authorization via DELETE /overrides/{override.override_id.slice(0, 8)}….
        </p>

        <div className="modal-details">
          <div className="modal-detail-row">
            <span>Workstation:</span>
            <strong>
              {override.pcNumber} ({override.labName})
            </strong>
          </div>
          <div className="modal-detail-row">
            <span>Expires At:</span>
            <strong>{formatDateTime(override.expires_at)}</strong>
          </div>
          <div className="modal-detail-row">
            <span>Reason:</span>
            <strong>{override.reason}</strong>
          </div>
        </div>

        <div className="modal-warning">
          <AlertTriangle size={16} />
          <span>
            Revoking ends temporary keep-on protection early. Scheduled lab policy evaluation resumes
            while automatic agent shutdown execution remains disabled.
          </span>
        </div>

        <div className="modal-actions">
          <button type="button" onClick={onClose} disabled={submitting}>
            Keep Override
          </button>
          <button
            type="button"
            className="danger-button"
            onClick={() => onConfirm(override)}
            disabled={submitting}
          >
            {submitting ? <Loader2 size={14} className="spinner" /> : <Trash2 size={14} />}
            {submitting ? 'Revoking…' : 'Confirm Revoke'}
          </button>
        </div>
      </div>
    </div>
  );
}

function OverrideDetailsModal({
  override,
  nowMs,
  canManage,
  onClose,
  onExtend,
  onRevoke,
}: {
  override: EnrichedOverride | null;
  nowMs: number;
  canManage: boolean;
  onClose: () => void;
  onExtend: (override: EnrichedOverride) => void;
  onRevoke: (override: EnrichedOverride) => void;
}) {
  useEffect(() => {
    if (!override) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [override, onClose]);

  if (!override) return null;

  const isLive =
    override.derivedStatus === 'ACTIVE' || override.derivedStatus === 'EXPIRING_SOON';

  return (
    <div className="override-modal-backdrop" onClick={onClose}>
      <div
        className="override-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="override-details-title"
        onClick={(e) => e.stopPropagation()}
      >
        <button
          type="button"
          className="override-modal-close"
          aria-label="Close details modal"
          onClick={onClose}
        >
          <X size={18} />
        </button>

        <div className="modal-icon">
          <ShieldCheck size={28} />
        </div>
        <h2 id="override-details-title">Override Details</h2>
        <p className="modal-subtitle">
          Persisted workstation override record ({override.override_id})
        </p>

        <div className="modal-details">
          <div className="modal-detail-row">
            <span>Status:</span>
            <StatusBadge status={override.derivedStatus} />
          </div>
          <div className="modal-detail-row">
            <span>Workstation:</span>
            <strong>
              {override.pcNumber} ({override.device_id})
            </strong>
          </div>
          <div className="modal-detail-row">
            <span>Laboratory:</span>
            <strong>{override.labName}</strong>
          </div>
          <div className="modal-detail-row">
            <span>Started At:</span>
            <strong>{formatDateTime(override.started_at)}</strong>
          </div>
          <div className="modal-detail-row">
            <span>Expires At:</span>
            <strong>{formatDateTime(override.expires_at)}</strong>
          </div>
          <div className="modal-detail-row">
            <span>Remaining:</span>
            <strong>{formatRemaining(override.expires_at, override.derivedStatus, nowMs)}</strong>
          </div>
          <div className="modal-detail-row">
            <span>Created By / Session:</span>
            <strong>{override.creatorUsername ? `${override.creatorUsername} (${override.admin_session_id.slice(0, 8)}…)` : override.admin_session_id}</strong>
          </div>
          <div className="modal-detail-row">
            <span>Reason:</span>
            <strong>{override.reason}</strong>
          </div>
        </div>

        <div className="modal-actions">
          <button type="button" onClick={onClose}>
            Close
          </button>
          {canManage && isLive && (
            <>
              <button
                type="button"
                className="confirm-button"
                onClick={() => {
                  onClose();
                  onExtend(override);
                }}
              >
                <Clock3 size={14} /> Extend
              </button>
              <button
                type="button"
                className="danger-button"
                onClick={() => {
                  onClose();
                  onRevoke(override);
                }}
              >
                <Trash2 size={14} /> Revoke
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

function ActiveOverrideRow({
  override,
  nowMs,
  canManage,
  openUp,
  onMenuOpenChange,
  onViewDetails,
  onExtend,
  onRevoke,
}: {
  override: EnrichedOverride;
  nowMs: number;
  canManage: boolean;
  openUp: boolean;
  onMenuOpenChange?: (overrideId: string, open: boolean) => void;
  onViewDetails: (override: EnrichedOverride) => void;
  onExtend: (override: EnrichedOverride) => void;
  onRevoke: (override: EnrichedOverride) => void;
}) {
  const [menuOpen, setMenuOpen] = useState(false);
  const cellRef = useRef<HTMLTableCellElement>(null);

  useEffect(() => {
    onMenuOpenChange?.(override.override_id, menuOpen);
  }, [menuOpen, onMenuOpenChange, override.override_id]);

  useEffect(() => {
    if (!menuOpen) return;
    const handleOutside = (e: MouseEvent) => {
      if (cellRef.current && !cellRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    };
    const handleEscape = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setMenuOpen(false);
    };
    document.addEventListener('mousedown', handleOutside);
    window.addEventListener('keydown', handleEscape);
    return () => {
      document.removeEventListener('mousedown', handleOutside);
      window.removeEventListener('keydown', handleEscape);
    };
  }, [menuOpen]);

  useEffect(() => {
    return () => {
      onMenuOpenChange?.(override.override_id, false);
    };
  }, [onMenuOpenChange, override.override_id]);

  return (
    <tr>
      <td>
        <strong>{override.pcNumber}</strong>
        <small>{override.deviceName}</small>
      </td>
      <td>{override.labName}</td>
      <td>
        <span className="override-type-cell">
          <ShieldCheck size={14} aria-hidden="true" />
          Prevent Shutdown
        </span>
      </td>
      <td>{formatDateTime(override.started_at)}</td>
      <td>{formatDateTime(override.expires_at)}</td>
      <td>
        <strong>{formatRemaining(override.expires_at, override.derivedStatus, nowMs)}</strong>
      </td>
      <td>
        <strong>{override.creatorUsername ?? `${override.admin_session_id.slice(0, 8)}…`}</strong>
        {override.creatorUsername && <small>{override.admin_session_id.slice(0, 8)}&hellip;</small>}
      </td>
      <td>{override.reason}</td>
      <td>
        <StatusBadge status={override.derivedStatus} />
      </td>
      <td className="actions-cell" ref={cellRef}>
        <button
          type="button"
          className="table-more-button"
          aria-label={`Actions for override on ${override.pcNumber}`}
          aria-haspopup="menu"
          aria-expanded={menuOpen}
          onClick={() => setMenuOpen((v) => !v)}
        >
          <MoreHorizontal size={16} />
        </button>
        {menuOpen && (
          <div
            className={`action-menu${openUp ? ' action-menu--up' : ''}`}
            role="menu"
          >
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                setMenuOpen(false);
                onViewDetails(override);
              }}
            >
              <Eye size={14} /> View Details
            </button>
            {canManage && (
              <>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setMenuOpen(false);
                    onExtend(override);
                  }}
                >
                  <Clock3 size={14} /> Extend
                </button>
                <button
                  type="button"
                  role="menuitem"
                  className="danger"
                  onClick={() => {
                    setMenuOpen(false);
                    onRevoke(override);
                  }}
                >
                  <Trash2 size={14} /> Revoke
                </button>
              </>
            )}
          </div>
        )}
      </td>
    </tr>
  );
}

export default function OverridesPage() {
  const role = typeof ApiClient.getCurrentRole === 'function' ? ApiClient.getCurrentRole() : null;
  const canManage = canManageOverridesRole(role);

  const [devices, setDevices] = useState<DashboardDevice[]>([]);
  const [labs, setLabs] = useState<Lab[]>([]);
  const [rawOverrides, setRawOverrides] = useState<WorkstationOverride[]>([]);
  const [auditEvents, setAuditEvents] = useState<AuditLogItem[]>([]);
  const [shutdownEvents, setShutdownEvents] = useState<ShutdownEvent[]>([]);
  const [nowMs, setNowMs] = useState(() => Date.now());

  const [loading, setLoading] = useState(true);
  const [pageError, setPageError] = useState<string | null>(null);
  const [opError, setOpError] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);

  // Quick Override Form State
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [durationLabel, setDurationLabel] = useState('30 minutes');
  const [customExpiry, setCustomExpiry] = useState(() => defaultCustomExpiryLocal());
  const [reason, setReason] = useState('');
  const [formError, setFormError] = useState('');
  const [pendingExpiryIso, setPendingExpiryIso] = useState('');
  const [showConfirm, setShowConfirm] = useState(false);
  const [submittingCreate, setSubmittingCreate] = useState(false);

  // Tabs, Filters, Pagination & Modals
  const [activeTab, setActiveTab] = useState<'active' | 'audit'>('active');
  const [activeSearch, setActiveSearch] = useState('');
  const [activeLabFilter, setActiveLabFilter] = useState(ALL_LABS);
  const [activeSort, setActiveSort] = useState<'expiry_asc' | 'expiry_desc' | 'workstation'>('expiry_asc');
  const [openMenuId, setOpenMenuId] = useState<string | null>(null);
  const [historyFilter, setHistoryFilter] = useState<HistoryFilter>('ALL');
  const [historyLabFilter, setHistoryLabFilter] = useState(ALL_LABS);
  const [historySearch, setHistorySearch] = useState('');
  const [historyPage, setHistoryPage] = useState(0);
  const [detailsTarget, setDetailsTarget] = useState<EnrichedOverride | null>(null);
  const [extendTarget, setExtendTarget] = useState<EnrichedOverride | null>(null);
  const [revokeTarget, setRevokeTarget] = useState<EnrichedOverride | null>(null);
  const [mutatingRow, setMutatingRow] = useState(false);

  const handleRowMenuChange = useCallback((overrideId: string, isOpen: boolean) => {
    setOpenMenuId((prev) => {
      if (isOpen) return overrideId;
      return prev === overrideId ? null : prev;
    });
  }, []);

  const requestSeqRef = useRef(0);

  useEffect(() => {
    const timer = window.setInterval(() => setNowMs(Date.now()), 30_000);
    return () => window.clearInterval(timer);
  }, []);

  const loadData = useCallback(async () => {
    const seq = ++requestSeqRef.current;
    setLoading(true);
    setPageError(null);
    setOpError(null);

    try {
      const deviceList = (await ApiClient.getDevices()).filter(
        (d) => d.device_id !== 'WEB_DASHBOARD',
      );
      if (seq !== requestSeqRef.current) return;
      setDevices(deviceList);

      const partialIssues: string[] = [];

      const sdController = new AbortController();
      const [labsRes, auditRes, shutdownRes] = await Promise.allSettled([
        ApiClient.getLabs(),
        fetchAllOverrideAuditEvents(),
        typeof ApiClient.shutdownEvents === 'function'
          ? ApiClient.shutdownEvents(sdController.signal)
          : Promise.resolve([] as ShutdownEvent[]),
      ]);

      if (seq !== requestSeqRef.current) return;

      if (labsRes.status === 'fulfilled') {
        setLabs(labsRes.value);
      } else {
        partialIssues.push('laboratory metadata');
      }

      if (auditRes.status === 'fulfilled') {
        setAuditEvents(auditRes.value);
      } else {
        partialIssues.push('authorization audit logs');
      }

      if (shutdownRes.status === 'fulfilled') {
        setShutdownEvents(shutdownRes.value);
      }

      const overrideResults = await Promise.allSettled(
        deviceList.map((dev) => ApiClient.getDeviceOverrides(dev.device_id)),
      );
      if (seq !== requestSeqRef.current) return;

      const mergedOverrides: WorkstationOverride[] = [];
      const failedDevices: string[] = [];
      overrideResults.forEach((result, idx) => {
        if (result.status === 'fulfilled') {
          mergedOverrides.push(...result.value);
        } else {
          failedDevices.push(deviceList[idx]?.pc_number || deviceList[idx]?.device_id || 'Unknown');
        }
      });

      setRawOverrides(mergedOverrides);
      if (failedDevices.length > 0) {
        partialIssues.push(`overrides for ${failedDevices.join(', ')}`);
      }
      if (partialIssues.length > 0) {
        setOpError(`Failed to load ${partialIssues.join('; ')}.`);
      }
      setLoading(false);
    } catch (err) {
      if (seq !== requestSeqRef.current) return;
      setPageError(
        err instanceof Error
          ? err.message
          : 'Unable to load workstation override data from server.',
      );
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const refreshSingleDeviceOverrides = useCallback(async (deviceIds: string[]) => {
    const uniqueIds = Array.from(new Set(deviceIds));
    const results = await Promise.allSettled(
      uniqueIds.map((id) => ApiClient.getDeviceOverrides(id)),
    );
    const updatedMap = new Map<string, WorkstationOverride[]>();
    const failedIds: string[] = [];

    results.forEach((res, idx) => {
      if (res.status === 'fulfilled') {
        updatedMap.set(uniqueIds[idx], res.value);
      } else {
        failedIds.push(uniqueIds[idx]);
      }
    });

    if (updatedMap.size > 0) {
      setRawOverrides((prev) => {
        const untouched = prev.filter((item) => !updatedMap.has(item.device_id));
        const replaced = Array.from(updatedMap.values()).flat();
        return [...replaced, ...untouched];
      });
    }

    if (typeof ApiClient.getAuditLogs === 'function') {
      try {
        const logs = await fetchAllOverrideAuditEvents();
        setAuditEvents(logs);
      } catch {
        // Keep previously loaded audit records cleanly
      }
    }

    if (failedIds.length > 0) {
      setOpError(`Updated overrides, but failed to refresh: ${failedIds.join(', ')}.`);
    }
  }, []);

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

  const creatorByOverrideId = useMemo(() => {
    const map: Record<string, string> = {};
    for (const ev of auditEvents) {
      if (ev.resource_type === 'OVERRIDE_CREATE' && ev.admin_username) {
        const parsed = parseAuditResourceTarget(ev.resource_id);
        map[parsed.overrideRef] = ev.admin_username;
      }
    }
    return map;
  }, [auditEvents]);

  const enrichedOverrides = useMemo<EnrichedOverride[]>(() => {
    return rawOverrides
      .map((o) => {
        const dev = deviceById[o.device_id];
        const resolvedLabName =
          (dev?.lab_id && labNameById[dev.lab_id]) || dev?.lab_name || 'Unknown Lab';
        return {
          ...o,
          pcNumber: dev?.pc_number || o.device_id,
          deviceName: dev?.device_name || o.device_id,
          labName: resolvedLabName,
          creatorUsername: creatorByOverrideId[o.override_id],
          derivedStatus: resolveDerivedStatus(o, nowMs),
        };
      })
      .sort((a, b) => Date.parse(b.started_at) - Date.parse(a.started_at));
  }, [rawOverrides, deviceById, labNameById, creatorByOverrideId, nowMs]);

  const activeLabOptions = useMemo(() => {
    const names = new Set<string>([ALL_LABS]);
    labs.forEach((l) => {
      if (l.name) names.add(l.name);
    });
    enrichedOverrides.forEach((o) => {
      if (o.labName) names.add(o.labName);
    });
    return Array.from(names);
  }, [labs, enrichedOverrides]);

  const activeOverrides = useMemo(
    () =>
      enrichedOverrides
        .filter((o) => o.derivedStatus === 'ACTIVE' || o.derivedStatus === 'EXPIRING_SOON')
        .sort((a, b) => Date.parse(a.expires_at) - Date.parse(b.expires_at)),
    [enrichedOverrides],
  );

  const visibleActiveOverrides = useMemo(() => {
    const q = activeSearch.trim().toLowerCase();
    const list = activeOverrides.filter((o) => {
      if (activeLabFilter !== ALL_LABS && o.labName !== activeLabFilter) return false;
      if (!q) return true;
      return `${o.pcNumber} ${o.device_id} ${o.deviceName} ${o.labName} ${o.reason} ${o.creatorUsername ?? ''}`
        .toLowerCase()
        .includes(q);
    });
    if (activeSort === 'expiry_desc') {
      return [...list].sort((a, b) => Date.parse(b.expires_at) - Date.parse(a.expires_at));
    }
    if (activeSort === 'workstation') {
      return [...list].sort((a, b) => a.pcNumber.localeCompare(b.pcNumber));
    }
    return list;
  }, [activeOverrides, activeLabFilter, activeSearch, activeSort]);

  const filteredHistoryOverrides = useMemo(() => {
    const q = historySearch.trim().toLowerCase();
    return enrichedOverrides.filter((o) => {
      if (historyFilter !== 'ALL' && o.derivedStatus !== historyFilter) return false;
      if (historyLabFilter !== ALL_LABS && o.labName !== historyLabFilter) return false;
      if (!q) return true;
      return `${o.pcNumber} ${o.device_id} ${o.deviceName} ${o.labName} ${o.reason} ${o.creatorUsername ?? ''} ${o.derivedStatus}`
        .toLowerCase()
        .includes(q);
    });
  }, [enrichedOverrides, historyFilter, historyLabFilter, historySearch]);

  useEffect(() => {
    setHistoryPage(0);
  }, [historyFilter, historyLabFilter, historySearch]);

  const pagedHistoryOverrides = useMemo(
    () => filteredHistoryOverrides.slice(historyPage * 10, (historyPage + 1) * 10),
    [filteredHistoryOverrides, historyPage],
  );

  const stats = useMemo(() => {
    const protectedDevices = new Set(activeOverrides.map((o) => o.device_id)).size;
    let pendingShutdowns = 0;
    let countdownShutdowns = 0;
    let cancelledShutdowns = 0;
    let completedShutdowns = 0;
    for (const ev of shutdownEvents) {
      const st = ev.status.toUpperCase();
      if (st === 'CANDIDATE' || st === 'WARNING') pendingShutdowns += 1;
      else if (st === 'COUNTDOWN') countdownShutdowns += 1;
      else if (st === 'CANCELLED') cancelledShutdowns += 1;
      else if (st === 'COMPLETED' || st === 'EXECUTED') completedShutdowns += 1;
    }
    return {
      active: activeOverrides.length,
      protectedDevices,
      expiringSoon: activeOverrides.filter((o) => o.derivedStatus === 'EXPIRING_SOON').length,
      ended: enrichedOverrides.filter(
        (o) => o.derivedStatus === 'EXPIRED' || o.derivedStatus === 'REVOKED',
      ).length,
      pendingShutdowns,
      countdownShutdowns,
      cancelledShutdowns,
      completedShutdowns,
    };
  }, [activeOverrides, enrichedOverrides, shutdownEvents]);

  const selectedDevices = useMemo(
    () => devices.filter((d) => selectedIds.includes(d.device_id)),
    [devices, selectedIds],
  );

  const handleToggleDevice = (device: DashboardDevice) => {
    setFormError('');
    setSelectedIds((prev) =>
      prev.includes(device.device_id)
        ? prev.filter((id) => id !== device.device_id)
        : [...prev, device.device_id],
    );
  };

  const handleSelectVisible = (visible: DashboardDevice[]) => {
    setFormError('');
    setSelectedIds((prev) => {
      const set = new Set(prev);
      visible.forEach((d) => set.add(d.device_id));
      return Array.from(set);
    });
  };

  const handleApplyOverride = () => {
    setFormError('');
    setSuccessMessage(null);
    setOpError(null);

    if (!canManage) {
      setFormError('Your current role does not have permission to create workstation overrides.');
      return;
    }
    if (selectedDevices.length === 0) {
      setFormError('Please select at least one target workstation.');
      return;
    }
    const cleanedReason = reason.trim();
    if (!cleanedReason) {
      setFormError('Please provide a reason for the override.');
      return;
    }
    if (cleanedReason.length > 1000) {
      setFormError('Override reason must be 1000 characters or fewer.');
      return;
    }

    const preset = DURATION_PRESETS.find((p) => p.label === durationLabel);
    let expiresDate: Date;
    if (preset && preset.minutes !== null) {
      expiresDate = new Date(Date.now() + preset.minutes * 60_000);
    } else {
      const parsed = new Date(customExpiry);
      if (Number.isNaN(parsed.getTime()) || parsed.getTime() <= Date.now()) {
        setFormError('Custom expiry date/time must be strictly in the future.');
        return;
      }
      expiresDate = parsed;
    }

    setPendingExpiryIso(expiresDate.toISOString());
    setShowConfirm(true);
  };

  const handleConfirmCreate = async () => {
    if (selectedDevices.length === 0) return;
    setSubmittingCreate(true);
    setFormError('');
    setOpError(null);

    const payload = {
      reason: reason.trim(),
      expires_at: pendingExpiryIso,
    };

    const results = await Promise.allSettled(
      selectedDevices.map((dev) => ApiClient.createDeviceOverride(dev.device_id, payload)),
    );

    const succeededDevices: string[] = [];
    const failures: string[] = [];

    results.forEach((res, idx) => {
      const dev = selectedDevices[idx];
      if (res.status === 'fulfilled') {
        succeededDevices.push(dev.device_id);
      } else {
        const msg = res.reason instanceof Error ? res.reason.message : 'Request failed';
        failures.push(`${dev.pc_number}: ${msg}`);
      }
    });

    if (succeededDevices.length > 0) {
      await refreshSingleDeviceOverrides(succeededDevices);
      setSuccessMessage(
        `Applied keep-on override to ${succeededDevices.length} workstation${succeededDevices.length === 1 ? '' : 's'}.`,
      );
    }

    if (failures.length > 0) {
      setSelectedIds((prev) => prev.filter((id) => !succeededDevices.includes(id)));
      setOpError(`Failed to apply override: ${failures.join('; ')}`);
    } else {
      setSelectedIds([]);
      setReason('');
    }

    setSubmittingCreate(false);
    setShowConfirm(false);
  };

  const handleConfirmExtend = async (
    target: EnrichedOverride,
    addMinutes: number,
    updatedReason: string,
  ) => {
    setMutatingRow(true);
    setOpError(null);
    setSuccessMessage(null);

    const baseMs = Math.max(Date.parse(target.expires_at) || Date.now(), Date.now());
    const nextExpiryIso = new Date(baseMs + addMinutes * 60_000).toISOString();

    try {
      await ApiClient.extendOverride(target.override_id, {
        expires_at: nextExpiryIso,
        reason: updatedReason,
      });
      await refreshSingleDeviceOverrides([target.device_id]);
      setSuccessMessage(
        `Extended keep-on override for ${target.pcNumber} until ${formatDateTime(nextExpiryIso)}.`,
      );
      setExtendTarget(null);
    } catch (err) {
      setOpError(
        err instanceof Error
          ? `Unable to extend override: ${err.message}`
          : 'Unable to extend override.',
      );
      setExtendTarget(null);
    } finally {
      setMutatingRow(false);
    }
  };

  const handleConfirmRevoke = async (target: EnrichedOverride) => {
    setMutatingRow(true);
    setOpError(null);
    setSuccessMessage(null);

    try {
      await ApiClient.cancelOverride(target.override_id);
      await refreshSingleDeviceOverrides([target.device_id]);
      setSuccessMessage(`Revoked active override on ${target.pcNumber}.`);
      setRevokeTarget(null);
    } catch (err) {
      setOpError(
        err instanceof Error
          ? `Unable to revoke override: ${err.message}`
          : 'Unable to revoke override.',
      );
      setRevokeTarget(null);
    } finally {
      setMutatingRow(false);
    }
  };

  return (
    <div className="overrides-page">
      <div className="overrides-header">
        <div>
          <div className="overrides-eyebrow">
            <span />
            Administrator Override Access
          </div>
          <h1>Override Center</h1>
          <p>
            Temporarily authorize laboratory workstations to stay powered on during monitoring or
            after scheduled sessions.
          </p>
        </div>
        <div className="overrides-header-actions">
          <span className="system-online">
            <i />
            {role ? role.replace('_', ' ') : 'Read-Only'}
          </span>
          <button
            type="button"
            className="refresh-button"
            onClick={() => void loadData()}
            disabled={loading}
          >
            <RefreshCw size={14} className={loading ? 'spinner' : ''} />
            Refresh
          </button>
        </div>
      </div>

      <div className="security-banner">
        <div className="security-banner-content">
          <ShieldAlert size={20} />
          <div>
            <strong>Temporary Keep-On Override Controls (Audit-Tracked)</strong>
            <span>
              Keep-on overrides prevent automated idle/post-schedule shutdown recommendations while
              active. Automatic shutdown execution remains disabled by system safety policy.
            </span>
          </div>
        </div>
        <div className="security-badge">
          <KeyRound size={14} />
          Lab-Scoped RBAC
        </div>
      </div>

      {!canManage && !loading && !pageError && (
        <div className="override-readonly-banner" role="status">
          <ShieldCheck size={16} />
          <span>
            Read-only view ({role ?? 'unprivileged role'}): creating, extending, or revoking
            overrides requires FACULTY, LAB_ADMIN, or SUPER_ADMIN permissions.
          </span>
        </div>
      )}

      {pageError ? (
        <div className="override-error" role="alert" style={{ justifyContent: 'space-between', padding: 18 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <AlertCircle size={18} />
            <div>
              <strong style={{ display: 'block', marginBottom: 4 }}>Unable to load overrides</strong>
              <span>{pageError}</span>
            </div>
          </div>
          <button
            type="button"
            className="override-retry-button"
            onClick={() => void loadData()}
          >
            <RefreshCw size={13} /> Retry
          </button>
        </div>
      ) : loading ? (
        <div className="override-loading" role="status">
          <Loader2 size={28} className="spinner" />
          <span>Loading workstations and override records…</span>
        </div>
      ) : (
        <>
          {opError && (
            <div className="override-error" role="alert">
              <AlertCircle size={16} />
              <span>{opError}</span>
              <button
                type="button"
                className="override-retry-button"
                onClick={() => void loadData()}
              >
                <RefreshCw size={12} /> Retry
              </button>
              <button
                type="button"
                className="override-banner-dismiss"
                aria-label="Dismiss error"
                onClick={() => setOpError(null)}
              >
                <X size={14} />
              </button>
            </div>
          )}

          {successMessage && (
            <div className="override-success-banner" role="status">
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <Check size={16} />
                <span>{successMessage}</span>
              </div>
              <button
                type="button"
                className="override-banner-dismiss"
                aria-label="Dismiss notice"
                onClick={() => setSuccessMessage(null)}
              >
                <X size={14} />
              </button>
            </div>
          )}

          <div className="pwr-kpis" style={{ marginBottom: 20 }}>
            <StatCard
              label="Active Overrides"
              value={String(stats.active)}
              detail="Currently keeping workstations on"
              icon={<Activity size={18} />}
              tone="blue"
            />
            <StatCard
              label="Protected Workstations"
              value={String(stats.protectedDevices)}
              detail="Unique workstations under override"
              icon={<ShieldCheck size={18} />}
              tone="cyan"
            />
            <StatCard
              label="Expiring Soon"
              value={String(stats.expiringSoon)}
              detail="Within 15 minutes of expiry"
              icon={<Clock size={18} />}
              tone="amber"
            />
            <StatCard
              label="Expired / Revoked"
              value={String(stats.ended)}
              detail="Completed or cancelled authorizations"
              icon={<Zap size={18} />}
              tone="green"
            />
            {typeof ApiClient.shutdownEvents === 'function' && (
              <>
                <StatCard
                  label="Pending / Countdown"
                  value={String(stats.pendingShutdowns + stats.countdownShutdowns)}
                  detail={`${stats.pendingShutdowns} pending · ${stats.countdownShutdowns} countdown`}
                  icon={<PowerOff size={18} />}
                  tone="red"
                />
                <StatCard
                  label="Cancelled / Completed"
                  value={String(stats.cancelledShutdowns + stats.completedShutdowns)}
                  detail={`${stats.cancelledShutdowns} cancelled · ${stats.completedShutdowns} completed`}
                  icon={<XCircle size={18} />}
                  tone="green"
                />
              </>
            )}
          </div>

          <section className="quick-override-section">
            <div className="section-header">
              <h2>Apply Temporary Keep-On Override</h2>
              <p>
                Select one or more authorized workstations and authorize temporary keep-on
                protection using the backend override API
              </p>
            </div>

            <div className="quick-override-grid">
              <WorkstationSelector
                devices={devices}
                labs={labs}
                selectedIds={selectedIds}
                canManage={canManage}
                onToggleDevice={handleToggleDevice}
                onSelectVisible={handleSelectVisible}
                onClear={() => setSelectedIds([])}
              />

              <div className="override-config">
                <h3>Override Configuration</h3>

                <div className="config-field">
                  <label>Backend Override Action</label>
                  <div className="override-scope-badge">
                    <ShieldCheck size={18} />
                    <div>
                      <strong>Prevent Shutdown (Keep Workstation On)</strong>
                      <small>
                        Submits POST /api/v1/devices/&#123;device_id&#125;/overrides. Automatic
                        shutdown execution remains disabled.
                      </small>
                    </div>
                  </div>
                </div>

                {selectedDevices.length > 0 && (
                  <div className="override-target-chips" aria-label="Selected target workstations">
                    {selectedDevices.map((d) => (
                      <span className="override-target-chip" key={d.device_id}>
                        {d.pc_number} ({d.lab_name})
                      </span>
                    ))}
                  </div>
                )}

                <div className="config-field">
                  <label htmlFor="override-duration">Duration / Expiry</label>
                  <SelectControl
                    id="override-duration"
                    ariaLabel="Override duration"
                    value={durationLabel}
                    options={DURATION_PRESETS.map((p) => p.label)}
                    disabled={!canManage}
                    onChange={(val) => {
                      setFormError('');
                      setDurationLabel(val);
                    }}
                  />
                </div>

                {durationLabel === 'Custom expiry' && (
                  <div className="config-field">
                    <label htmlFor="override-custom-expiry">
                      Custom Expiry Date &amp; Time <span className="required">*</span>
                    </label>
                    <input
                      id="override-custom-expiry"
                      type="datetime-local"
                      className="config-input"
                      value={customExpiry}
                      disabled={!canManage}
                      onChange={(e) => {
                        setFormError('');
                        setCustomExpiry(e.target.value);
                      }}
                    />
                  </div>
                )}

                <div className="config-field">
                  <label htmlFor="override-reason">
                    Reason for Override <span className="required">*</span>
                  </label>
                  <textarea
                    id="override-reason"
                    value={reason}
                    disabled={!canManage}
                    onChange={(e) => {
                      setFormError('');
                      setReason(e.target.value);
                    }}
                    placeholder="e.g., Faculty requested additional practical session time"
                    className="config-textarea"
                    rows={3}
                  />
                </div>
              </div>
            </div>

            {formError && (
              <div className="override-error" role="alert">
                <AlertCircle size={16} />
                <span>{formError}</span>
              </div>
            )}

            {canManage && (
              <div className="quick-override-actions">
                <button
                  type="button"
                  className="apply-override-button"
                  onClick={handleApplyOverride}
                  disabled={submittingCreate}
                >
                  {submittingCreate ? (
                    <>
                      <Loader2 size={16} className="spinner" />
                      Applying…
                    </>
                  ) : (
                    <>
                      <ShieldCheck size={16} />
                      Apply Override
                      <ArrowRight size={16} />
                    </>
                  )}
                </button>
              </div>
            )}
          </section>

          <div className="override-tabs" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'active'}
              className={`override-tab ${activeTab === 'active' ? 'active' : ''}`}
              onClick={() => setActiveTab('active')}
            >
              <Activity size={14} />
              Active Overrides ({activeOverrides.length})
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'audit'}
              className={`override-tab ${activeTab === 'audit' ? 'active' : ''}`}
              onClick={() => setActiveTab('audit')}
            >
              <FileText size={14} />
              History &amp; Audit Log ({enrichedOverrides.length})
            </button>
          </div>

          {activeTab === 'active' && (
            <div className="overrides-table-section">
              <div className="overrides-table-header" style={{ flexWrap: 'wrap' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                  <h2>Active Overrides</h2>
                  <span className="overrides-count">{visibleActiveOverrides.length} active</span>
                </div>
                {activeOverrides.length > 0 && (
                  <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                    <div className="pwr-input-wrap" style={{ minWidth: 190 }}>
                      <Search size={14} />
                      <input
                        type="search"
                        aria-label="Filter active overrides"
                        value={activeSearch}
                        onChange={(e) => setActiveSearch(e.target.value)}
                        placeholder="Filter active overrides..."
                      />
                    </div>
                    <div style={{ minWidth: 160 }}>
                      <SelectControl
                        ariaLabel="Filter active overrides by laboratory"
                        value={activeLabFilter}
                        options={activeLabOptions}
                        onChange={setActiveLabFilter}
                      />
                    </div>
                    <div style={{ minWidth: 165 }}>
                      <SelectControl
                        ariaLabel="Sort active overrides"
                        value={activeSort}
                        options={[
                          { value: 'expiry_asc', label: 'Expiring Soonest' },
                          { value: 'expiry_desc', label: 'Expiring Latest' },
                          { value: 'workstation', label: 'Workstation (A–Z)' },
                        ]}
                        onChange={(v) => setActiveSort(v as 'expiry_asc' | 'expiry_desc' | 'workstation')}
                      />
                    </div>
                  </div>
                )}
              </div>

              {visibleActiveOverrides.length === 0 ? (
                <div className="override-empty">
                  <ShieldCheck size={32} />
                  <strong>{activeOverrides.length === 0 ? 'No active overrides' : 'No matching active overrides'}</strong>
                  <span>
                    {activeOverrides.length === 0
                      ? 'All workstations are following standard laboratory schedules and monitoring policies.'
                      : 'Adjust or clear your active override search or laboratory filter.'}
                  </span>
                </div>
              ) : (
                <div
                  className={`overrides-table-wrap${openMenuId ? ' overrides-table-wrap--menu-open' : ''}`}
                >
                  <table className="overrides-table">
                    <thead>
                      <tr>
                        <th>Target</th>
                        <th>Lab</th>
                        <th>Override</th>
                        <th>Started</th>
                        <th>Expires</th>
                        <th>Remaining</th>
                        <th>Created By</th>
                        <th>Reason</th>
                        <th>Status</th>
                        <th aria-label="Actions" />
                      </tr>
                    </thead>
                    <tbody>
                      {visibleActiveOverrides.map((override, index) => (
                        <ActiveOverrideRow
                          key={override.override_id}
                          override={override}
                          nowMs={nowMs}
                          canManage={canManage}
                          openUp={
                            index === visibleActiveOverrides.length - 1 && visibleActiveOverrides.length > 1
                          }
                          onMenuOpenChange={handleRowMenuChange}
                          onViewDetails={setDetailsTarget}
                          onExtend={setExtendTarget}
                          onRevoke={setRevokeTarget}
                        />
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}

          {activeTab === 'audit' && (
            <div className="override-audit-grid">
              <div className="audit-log-section">
                <div className="audit-log-header">
                  <div>
                    <h2>Override Lifecycle History</h2>
                    <small style={{ color: '#64748B', fontSize: 11 }}>
                      Real active, expired, and cancelled overrides loaded from GET
                      /api/v1/devices/&#123;device_id&#125;/overrides
                    </small>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                    <div className="pwr-input-wrap" style={{ flex: '1 1 180px', minWidth: 160 }}>
                      <Search size={14} />
                      <input
                        type="search"
                        aria-label="Search override history"
                        value={historySearch}
                        onChange={(e) => setHistorySearch(e.target.value)}
                        placeholder="Search workstation, reason..."
                      />
                    </div>
                    <div style={{ minWidth: 155 }}>
                      <SelectControl
                        ariaLabel="Filter override history by laboratory"
                        value={historyLabFilter}
                        options={activeLabOptions}
                        onChange={setHistoryLabFilter}
                      />
                    </div>
                    <div style={{ minWidth: 155 }}>
                      <SelectControl
                        ariaLabel="Filter override history by status"
                        value={historyFilter}
                        options={HISTORY_FILTERS.map((f) => ({
                          value: f,
                          label: f === 'ALL' ? 'All Statuses' : f,
                        }))}
                        onChange={(val) => setHistoryFilter(val as HistoryFilter)}
                      />
                    </div>
                    <button
                      type="button"
                      className="export-button"
                      disabled={filteredHistoryOverrides.length === 0}
                      onClick={() => exportOverridesCsv(filteredHistoryOverrides)}
                    >
                      <FileText size={14} /> Export CSV
                    </button>
                  </div>
                </div>

                {filteredHistoryOverrides.length === 0 ? (
                  <div className="override-empty" style={{ minHeight: 140 }}>
                    <FileText size={28} />
                    <strong>No override history records found</strong>
                    <span>Overrides created, expired, or cancelled across your labs appear here.</span>
                  </div>
                ) : (
                  <>
                    <div className="audit-log-table-wrap">
                      <table className="audit-log-table">
                        <thead>
                          <tr>
                            <th>Started</th>
                            <th>Expires</th>
                            <th>Workstation</th>
                            <th>Lab</th>
                            <th>Created By</th>
                            <th>Duration</th>
                            <th>Reason</th>
                            <th>Status</th>
                          </tr>
                        </thead>
                        <tbody>
                          {pagedHistoryOverrides.map((entry) => {
                            const isEnded =
                              entry.derivedStatus === 'EXPIRED' || entry.derivedStatus === 'REVOKED';
                            return (
                              <tr
                                key={entry.override_id}
                                className={isEnded ? 'pwr-row--ended' : undefined}
                              >
                                <td>{formatDateTime(entry.started_at)}</td>
                                <td>{formatDateTime(entry.expires_at)}</td>
                                <td>
                                  <strong>{entry.pcNumber}</strong>
                                </td>
                                <td>{entry.labName}</td>
                                <td>
                                  {entry.creatorUsername
                                    ? `${entry.creatorUsername} · ${entry.admin_session_id.slice(0, 8)}…`
                                    : `${entry.admin_session_id.slice(0, 8)}…`}
                                </td>
                                <td>{formatDurationBetween(entry.started_at, entry.expires_at)}</td>
                                <td>{entry.reason}</td>
                                <td>
                                  <StatusBadge status={entry.derivedStatus} />
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                    {filteredHistoryOverrides.length > 10 && (
                      <div className="pwr-pagination">
                        <span>
                          Showing {historyPage * 10 + 1}–{Math.min((historyPage + 1) * 10, filteredHistoryOverrides.length)} of{' '}
                          {filteredHistoryOverrides.length}
                        </span>
                        <div style={{ display: 'flex', gap: 8 }}>
                          <button
                            type="button"
                            className="pwr-btn pwr-btn--sm"
                            disabled={historyPage === 0}
                            onClick={() => setHistoryPage((p) => Math.max(0, p - 1))}
                          >
                            <ChevronLeft size={14} /> Previous
                          </button>
                          <button
                            type="button"
                            className="pwr-btn pwr-btn--sm"
                            disabled={(historyPage + 1) * 10 >= filteredHistoryOverrides.length}
                            onClick={() => setHistoryPage((p) => p + 1)}
                          >
                            Next <ChevronRight size={14} />
                          </button>
                        </div>
                      </div>
                    )}
                  </>
                )}
              </div>

              <div className="audit-log-section">
                <div className="audit-log-header">
                  <div>
                    <h2>Authorization Audit Events (Overrides)</h2>
                    <small style={{ color: '#64748B', fontSize: 11 }}>
                      Backend authorization audit records (ALLOWED create/extend/cancel and DENIED
                      attempts) from /api/v1/audit-logs
                    </small>
                  </div>
                  <span className="overrides-count">{auditEvents.length} events</span>
                </div>

                {auditEvents.length === 0 ? (
                  <div className="override-empty" style={{ minHeight: 120 }}>
                    <ShieldCheck size={28} />
                    <strong>No override authorization audit events logged</strong>
                    <span>
                      Override create, extend, cancel, and denied authorization events appear here
                      when recorded by the backend.
                    </span>
                  </div>
                ) : (
                  <div className="audit-log-table-wrap">
                    <table className="audit-log-table">
                      <thead>
                        <tr>
                          <th>Timestamp</th>
                          <th>Administrator</th>
                          <th>Action</th>
                          <th>Workstation</th>
                          <th>Resource / Override ID</th>
                          <th>Laboratory</th>
                          <th>Result</th>
                        </tr>
                      </thead>
                      <tbody>
                        {auditEvents.map((ev) => {
                          const parsed = parseAuditResourceTarget(ev.resource_id);
                          const dev = parsed.deviceId ? deviceById[parsed.deviceId] : undefined;
                          return (
                            <tr key={ev.event_id}>
                              <td>{formatDateTime(ev.recorded_at)}</td>
                              <td>{ev.admin_username ?? ev.admin_id}</td>
                              <td>
                                <span className="audit-action">
                                  {formatAuditActionLabel(ev.resource_type, ev.result)}
                                </span>
                              </td>
                              <td>{dev ? dev.pc_number : parsed.deviceId ?? '—'}</td>
                              <td>{parsed.overrideRef}</td>
                              <td>{labNameById[ev.resource_lab_id] ?? ev.resource_lab_id}</td>
                              <td>
                                <span
                                  className={`audit-result ${ev.result === 'ALLOWED' ? 'success' : 'failed'
                                    }`}
                                >
                                  {ev.result === 'ALLOWED' ? (
                                    <Check size={12} />
                                  ) : (
                                    <AlertCircle size={12} />
                                  )}
                                  {ev.result}
                                </span>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </div>
          )}
        </>
      )}

      <ConfirmationModal
        isOpen={showConfirm}
        submitting={submittingCreate}
        targets={selectedDevices}
        durationLabel={durationLabel}
        expiresAtIso={pendingExpiryIso}
        reason={reason.trim()}
        onClose={() => setShowConfirm(false)}
        onConfirm={() => void handleConfirmCreate()}
      />

      <ExtendOverrideModal
        override={extendTarget}
        submitting={mutatingRow}
        onClose={() => setExtendTarget(null)}
        onConfirm={(ov, mins, updatedReason) => void handleConfirmExtend(ov, mins, updatedReason)}
      />

      <RevokeOverrideModal
        override={revokeTarget}
        submitting={mutatingRow}
        onClose={() => setRevokeTarget(null)}
        onConfirm={(ov) => void handleConfirmRevoke(ov)}
      />

      <OverrideDetailsModal
        override={detailsTarget}
        nowMs={nowMs}
        canManage={canManage}
        onClose={() => setDetailsTarget(null)}
        onExtend={setExtendTarget}
        onRevoke={setRevokeTarget}
      />
    </div>
  );
}
