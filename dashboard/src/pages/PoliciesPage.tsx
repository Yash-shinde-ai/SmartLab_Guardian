import { useCallback, useEffect, useMemo, useState, type FormEvent, type ReactNode } from 'react';
import {
  Activity,
  AlertTriangle,
  Archive,
  Check,
  CheckCircle2,
  ChevronDown,
  Clock,
  Download,
  Edit3,
  Eye,
  FileCheck,
  History,
  Info,
  Loader2,
  Monitor,
  Pause,
  Play,
  Plus,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  X,
} from 'lucide-react';
import { ApiClient } from '../services/api';
import type {
  AuditLogItem,
  DashboardDevice,
  Lab,
  MonitoringPolicy,
  MonitoringPolicyCreate,
  WorkstationOverride,
} from '../types/models';

type DerivedPolicyStatus = 'ACTIVE' | 'DISABLED' | 'SCHEDULED' | 'EXPIRED' | 'ARCHIVED';

interface PolicyFamily {
  key: string;
  policyName: string;
  labId: string | null;
  labName: string;
  latest: MonitoringPolicy;
  versions: MonitoringPolicy[];
  derivedStatus: DerivedPolicyStatus;
  isAuthoritativeForLab: boolean;
  governedDevices: DashboardDevice[];
  labDeviceCount: number;
  lastUpdatedAt: string;
  lastUpdatedBy: string;
}

type ConfirmAction =
  | { kind: 'toggle'; family: PolicyFamily; targetEnabled: boolean }
  | { kind: 'archive'; family: PolicyFamily };

const ALL_LABS = 'All Laboratories';
const GLOBAL_SCOPE = '__GLOBAL__';
const STATUS_FILTER_OPTIONS = [
  'Active & Disabled',
  'All Lifecycle States',
  'ACTIVE',
  'DISABLED',
  'SCHEDULED',
  'EXPIRED',
  'ARCHIVED',
] as const;

type StatusFilter = (typeof STATUS_FILTER_OPTIONS)[number];

const IDLE_PRESETS = [
  { label: '5 min (300s)', seconds: 300 },
  { label: '15 min (900s)', seconds: 900 },
  { label: '30 min (1800s)', seconds: 1800 },
  { label: '60 min (3600s)', seconds: 3600 },
] as const;

const WARNING_PRESETS = [
  { label: 'No warning (0s)', seconds: 0 },
  { label: '1 min (60s)', seconds: 60 },
  { label: '2 min (120s)', seconds: 120 },
  { label: '5 min (300s)', seconds: 300 },
] as const;

const WORKLOAD_SUGGESTIONS = [
  'python.exe',
  'matlab.exe',
  'blender.exe',
  'gcc.exe',
  'code.exe',
  'jupyter-lab.exe',
] as const;

const POLICY_AUDIT_RESOURCE_TYPES = [
  'POLICY',
  'POLICY_ENABLE',
  'POLICY_DISABLE',
  'POLICY_ARCHIVE',
] as const;

function getComplianceSummary(
  family: PolicyFamily,
  exceptionsCount: number,
): { label: string; detail: string; badgeClass: string } {
  const p = family.latest;
  if (family.derivedStatus === 'ARCHIVED' || family.derivedStatus === 'EXPIRED') {
    return {
      label: 'Configured (Retired)',
      detail: 'Historical configuration only; not enforced.',
      badgeClass: 'policy-badge policy-badge--archived',
    };
  }
  if (family.derivedStatus === 'DISABLED') {
    return {
      label: 'Configured (Disabled)',
      detail: 'Saved policy disabled; awaiting activation.',
      badgeClass: 'policy-badge policy-badge--disabled',
    };
  }
  if (family.derivedStatus === 'SCHEDULED') {
    return {
      label: 'Pending Window',
      detail: `Configured to start ${formatDateTime(p.effective_from)}; not yet active.`,
      badgeClass: 'policy-badge policy-badge--scheduled',
    };
  }
  const activeTelemetryCount = family.governedDevices.filter(
    (d) => (d.state || '').toUpperCase() !== 'OFFLINE',
  ).length;
  if (p.enforce_restrictions && activeTelemetryCount > 0) {
    return {
      label: `Observed (${activeTelemetryCount} PC${activeTelemetryCount === 1 ? '' : 's'})`,
      detail: `Assigned to lab and observed via telemetry.${exceptionsCount > 0 ? ` ${exceptionsCount} active keep-on exception(s).` : ''}`,
      badgeClass: 'policy-badge policy-badge--active',
    };
  }
  if (family.isAuthoritativeForLab && family.governedDevices.length > 0) {
    return {
      label: `Assigned (${family.governedDevices.length} PC${family.governedDevices.length === 1 ? '' : 's'})`,
      detail: p.enforce_restrictions
        ? 'Restriction enforcement requested; OS-level enforcement proof is not reported separately by backend.'
        : 'Audit & idle rules assigned; enforcement flags off.',
      badgeClass: 'policy-badge policy-badge--authoritative',
    };
  }
  return {
    label: family.isAuthoritativeForLab ? 'Assigned (Pending Telemetry)' : 'Configured Only',
    detail: family.isAuthoritativeForLab
      ? 'Assigned as effective lab policy, awaiting workstation telemetry confirmation.'
      : 'Saved configuration; superseded or not currently assigned as active lab policy.',
    badgeClass: 'policy-badge policy-badge--disabled',
  };
}

function canManagePolicies(role: string | null): boolean {
  return role === 'SUPER_ADMIN' || role === 'LAB_ADMIN';
}

function formatTime(raw: string | null | undefined): string {
  if (!raw) return '—';
  return raw.length >= 5 ? raw.slice(0, 5) : raw;
}

function toApiTime(raw: string): string {
  return raw.length === 5 ? `${raw}:00` : raw;
}

function formatDurationSeconds(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return '0s';
  if (seconds < 60) return `${seconds}s`;
  const mins = Math.floor(seconds / 60);
  const rem = seconds % 60;
  if (mins < 60) return rem > 0 ? `${mins}m ${rem}s (${seconds}s)` : `${mins} min (${seconds}s)`;
  const hours = Math.floor(mins / 60);
  const remMins = mins % 60;
  return remMins > 0 ? `${hours}h ${remMins}m (${seconds}s)` : `${hours}h (${seconds}s)`;
}

function formatDateTime(raw: string | null | undefined): string {
  if (!raw) return '—';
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

function toLocalDateTimeInput(raw: string | null | undefined): string {
  const date = raw ? new Date(raw) : new Date(Date.now() + 3600_000);
  if (Number.isNaN(date.getTime())) return '';
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function parseWorkloadList(raw: string | string[] | null | undefined): string[] {
  if (!raw) return [];
  const items = Array.isArray(raw) ? raw : raw.split(',');
  return Array.from(
    new Set(
      items
        .map((item) => item.trim())
        .filter(Boolean),
    ),
  );
}

function derivePolicyStatus(policy: MonitoringPolicy, nowMs: number): DerivedPolicyStatus {
  const effFrom = Date.parse(policy.effective_from);
  const effUntil = policy.effective_until ? Date.parse(policy.effective_until) : NaN;
  const hasEnded = Number.isFinite(effUntil) && effUntil <= nowMs;

  if (!policy.enabled) {
    return hasEnded ? 'ARCHIVED' : 'DISABLED';
  }
  if (Number.isFinite(effFrom) && effFrom > nowMs) {
    return 'SCHEDULED';
  }
  if (hasEnded) {
    return 'EXPIRED';
  }
  return 'ACTIVE';
}

function isPolicyInWindow(policy: MonitoringPolicy, nowMs: number): boolean {
  const effFrom = Date.parse(policy.effective_from);
  const effUntil = policy.effective_until ? Date.parse(policy.effective_until) : NaN;
  if (Number.isFinite(effFrom) && effFrom > nowMs) return false;
  if (Number.isFinite(effUntil) && effUntil <= nowMs) return false;
  return true;
}

function resolveAuthoritativePolicyForLab(
  labId: string,
  allPolicies: MonitoringPolicy[],
  nowMs: number,
): MonitoringPolicy | null {
  const inWindow = allPolicies.filter(
    (p) => (p.lab_id === labId || p.lab_id === null) && isPolicyInWindow(p, nowMs),
  );
  if (inWindow.length === 0) return null;

  const latestByFamily = new Map<string, MonitoringPolicy>();
  for (const policy of inWindow) {
    const key = `${policy.lab_id ?? GLOBAL_SCOPE}::${policy.policy_name}`;
    const existing = latestByFamily.get(key);
    if (
      !existing ||
      policy.version > existing.version ||
      (policy.version === existing.version &&
        (Date.parse(policy.effective_from) || 0) > (Date.parse(existing.effective_from) || 0))
    ) {
      latestByFamily.set(key, policy);
    }
  }

  const enabledCandidates = Array.from(latestByFamily.values()).filter((p) => p.enabled);
  if (enabledCandidates.length === 0) return null;

  enabledCandidates.sort((a, b) => {
    const scopeDiff = (b.lab_id ? 1 : 0) - (a.lab_id ? 1 : 0);
    if (scopeDiff !== 0) return scopeDiff;
    if (b.version !== a.version) return b.version - a.version;
    return (Date.parse(b.effective_from) || 0) - (Date.parse(a.effective_from) || 0);
  });
  return enabledCandidates[0];
}

function formatAuditActionLabel(resourceType: string, result: string): string {
  if (result === 'DENIED') return 'Access Denied';
  switch (resourceType) {
    case 'POLICY':
      return 'Policy Saved';
    case 'POLICY_ENABLE':
      return 'Policy Enabled';
    case 'POLICY_DISABLE':
      return 'Policy Disabled';
    case 'POLICY_ARCHIVE':
      return 'Policy Archived';
    default:
      return resourceType;
  }
}

async function fetchPolicyAuditEvents(): Promise<AuditLogItem[]> {
  if (typeof ApiClient.getAuditLogs !== 'function') return [];
  const results = await Promise.allSettled(
    POLICY_AUDIT_RESOURCE_TYPES.map((resourceType) =>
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
        if (item.resource_type === 'POLICY' || item.resource_type.startsWith('POLICY_')) {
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

function exportPoliciesCsv(families: PolicyFamily[]): void {
  const header = [
    'Policy ID',
    'Policy Name',
    'Version',
    'Status',
    'Authoritative For Lab',
    'Laboratory',
    'Idle Threshold (s)',
    'Warning Duration (s)',
    'Presence Required',
    'Minimum Confidence',
    'Allowed Shutdown Start (UTC)',
    'Allowed Shutdown End (UTC)',
    'Protected Workloads',
    'Restricted Applications',
    'Restricted Domains',
    'Enforce Restrictions',
    'Governed Workstations',
    'Effective From',
    'Effective Until',
  ];
  const rows = families.map((family) => {
    const p = family.latest;
    return [
      p.policy_id,
      p.policy_name,
      `v${p.version}`,
      family.derivedStatus,
      family.isAuthoritativeForLab ? 'Yes' : 'No',
      family.labName,
      p.idle_threshold_seconds,
      p.warning_duration_seconds,
      p.presence_required ? 'Required' : 'Optional',
      p.minimum_confidence ?? '',
      p.allowed_shutdown_start ?? '',
      p.allowed_shutdown_end ?? '',
      p.protected_workloads || 'Built-in defaults',
      (p.restricted_applications ?? '') || 'None',
      (p.restricted_domains ?? '') || 'None',
      p.enforce_restrictions ? 'Enforced' : 'Monitor Only',
      family.governedDevices.length,
      p.effective_from,
      p.effective_until ?? '',
    ]
      .map(escapeCsvCell)
      .join(',');
  });
  const csv = [header.map(escapeCsvCell).join(','), ...rows].join('\n');
  if (typeof URL === 'undefined' || typeof URL.createObjectURL !== 'function') return;
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = 'smartlab-monitoring-policies.csv';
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
    <div className="policy-select" style={{ width: '100%' }}>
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

function StatusBadge({ status }: { status: DerivedPolicyStatus }) {
  const labels: Record<DerivedPolicyStatus, string> = {
    ACTIVE: 'Active',
    DISABLED: 'Disabled',
    SCHEDULED: 'Scheduled',
    EXPIRED: 'Expired',
    ARCHIVED: 'Archived',
  };
  return (
    <span className={`policy-badge policy-badge--${status.toLowerCase()}`}>
      {labels[status]}
    </span>
  );
}

function PolicyStatCard({
  label,
  value,
  detail,
  icon,
  tone,
}: {
  label: string;
  value: string;
  detail: string;
  icon: ReactNode;
  tone: 'blue' | 'green' | 'amber' | 'purple' | 'red';
}) {
  return (
    <div className={`policy-stat policy-stat--${tone}`}>
      <div>
        <span>{label}</span>
        <i>{icon}</i>
      </div>
      <strong>{value}</strong>
      <small>{detail}</small>
    </div>
  );
}

interface PolicyEditorModalProps {
  labs: Lab[];
  initialLabId: string;
  existing?: MonitoringPolicy;
  onSave: (payload: MonitoringPolicyCreate, existingPolicyId?: string) => Promise<void>;
  onClose: () => void;
}

function PolicyEditorModal({
  labs,
  initialLabId,
  existing,
  onSave,
  onClose,
}: PolicyEditorModalProps) {
  const defaultLab = existing?.lab_id ?? (initialLabId || labs[0]?.lab_id || '');
  const [labId, setLabId] = useState(defaultLab);
  const [policyName, setPolicyName] = useState(
    existing?.policy_name ??
      `${labs.find((l) => l.lab_id === defaultLab)?.name ?? 'Laboratory'} Monitoring Policy`,
  );
  const [idleSeconds, setIdleSeconds] = useState(
    String(existing?.idle_threshold_seconds ?? 1800),
  );
  const [warningSeconds, setWarningSeconds] = useState(
    String(existing?.warning_duration_seconds ?? 120),
  );
  const [useConfidenceGate, setUseConfidenceGate] = useState(
    existing?.minimum_confidence !== null && existing?.minimum_confidence !== undefined,
  );
  const [minConfidence, setMinConfidence] = useState(
    existing?.minimum_confidence != null ? String(existing.minimum_confidence) : '0.75',
  );
  const [presenceRequired, setPresenceRequired] = useState(
    existing?.presence_required ?? true,
  );
  const [workloadsInput, setWorkloadsInput] = useState(
    existing?.protected_workloads ?? 'python.exe,matlab.exe',
  );
  const [restrictedAppsInput, setRestrictedAppsInput] = useState(
    Array.isArray(existing?.restricted_applications)
      ? existing.restricted_applications.join(', ')
      : existing?.restricted_applications ?? '',
  );
  const [restrictedDomainsInput, setRestrictedDomainsInput] = useState(
    Array.isArray(existing?.restricted_domains)
      ? existing.restricted_domains.join(', ')
      : existing?.restricted_domains ?? '',
  );
  const [enforceRestrictions, setEnforceRestrictions] = useState(
    Boolean(existing?.enforce_restrictions),
  );
  const [restrictWindow, setRestrictWindow] = useState(
    Boolean(existing?.allowed_shutdown_start && existing?.allowed_shutdown_end),
  );
  const [shutdownStart, setShutdownStart] = useState(
    existing?.allowed_shutdown_start ? formatTime(existing.allowed_shutdown_start) : '20:00',
  );
  const [shutdownEnd, setShutdownEnd] = useState(
    existing?.allowed_shutdown_end ? formatTime(existing.allowed_shutdown_end) : '07:00',
  );
  const initialScheduleSnapshot = useMemo(() => {
    const isFutureStart = Boolean(
      existing?.effective_from && Date.parse(existing.effective_from) > Date.now(),
    );
    return {
      isFutureStart,
      localValue: isFutureStart
        ? toLocalDateTimeInput(existing?.effective_from)
        : toLocalDateTimeInput(null),
    };
  }, [existing?.policy_id, existing?.effective_from]);
  const [scheduleEffectiveStart, setScheduleEffectiveStart] = useState(
    initialScheduleSnapshot.isFutureStart,
  );
  const [effectiveFromLocal, setEffectiveFromLocal] = useState(
    initialScheduleSnapshot.localValue,
  );
  const [hasEffectiveUntil, setHasEffectiveUntil] = useState(Boolean(existing?.effective_until));
  const [effectiveUntilLocal, setEffectiveUntilLocal] = useState(
    existing?.effective_until
      ? toLocalDateTimeInput(existing.effective_until)
      : toLocalDateTimeInput(new Date(Date.now() + 7 * 86_400_000).toISOString()),
  );
  const [enabled, setEnabled] = useState(existing?.enabled ?? true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !saving) onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onClose, saving]);

  const parsedWorkloadTokens = useMemo(
    () => parseWorkloadList(workloadsInput),
    [workloadsInput],
  );

  const toggleWorkloadSuggestion = (proc: string) => {
    const current = parseWorkloadList(workloadsInput);
    const exists = current.some((item) => item.toLowerCase() === proc.toLowerCase());
    const next = exists
      ? current.filter((item) => item.toLowerCase() !== proc.toLowerCase())
      : [...current, proc];
    setWorkloadsInput(next.join(','));
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);

    if (!labId) {
      setError('Please select a laboratory scope for this policy.');
      return;
    }
    const cleanedName = policyName.trim();
    if (!cleanedName) {
      setError('Policy name is required.');
      return;
    }
    const parsedIdle = Number(idleSeconds);
    if (!Number.isInteger(parsedIdle) || parsedIdle < 1) {
      setError('Idle threshold must be a whole number of at least 1 second.');
      return;
    }
    const parsedWarning = Number(warningSeconds);
    if (!Number.isInteger(parsedWarning) || parsedWarning < 0) {
      setError('Warning countdown must be 0 or greater.');
      return;
    }

    let parsedConfidence: number | null = null;
    if (useConfidenceGate) {
      const val = Number(minConfidence);
      if (!Number.isFinite(val) || val < 0 || val > 1) {
        setError('Minimum confidence threshold must be between 0.0 and 1.0.');
        return;
      }
      parsedConfidence = val;
    }

    if (restrictWindow) {
      if (!shutdownStart || !shutdownEnd) {
        setError('Both allowed shutdown start and end times are required.');
        return;
      }
      if (shutdownStart === shutdownEnd) {
        setError('Allowed shutdown start and end times must differ.');
        return;
      }
    }

    let effectiveFromIso: string;
    if (scheduleEffectiveStart) {
      if (
        initialScheduleSnapshot.isFutureStart &&
        existing?.effective_from &&
        effectiveFromLocal === initialScheduleSnapshot.localValue
      ) {
        effectiveFromIso = existing.effective_from;
      } else {
        if (!effectiveFromLocal || Number.isNaN(Date.parse(effectiveFromLocal))) {
          setError('Please provide a valid effective start date and time.');
          return;
        }
        effectiveFromIso = new Date(effectiveFromLocal).toISOString();
      }
    } else {
      effectiveFromIso = new Date().toISOString();
    }

    let effectiveUntilIso: string | null = null;
    if (hasEffectiveUntil) {
      if (!effectiveUntilLocal || Number.isNaN(Date.parse(effectiveUntilLocal))) {
        setError('Please provide a valid effective expiration date and time.');
        return;
      }
      effectiveUntilIso = new Date(effectiveUntilLocal).toISOString();
      if (Date.parse(effectiveUntilIso) <= Date.parse(effectiveFromIso)) {
        setError('Effective expiration time must be after the effective start time.');
        return;
      }
    }

    if (parsedWorkloadTokens.join(',').length > 2000) {
      setError('Protected workloads list exceeds maximum length of 2000 characters.');
      return;
    }

    const restrictedApps = parseWorkloadList(restrictedAppsInput);
    const restrictedDomains = parseWorkloadList(restrictedDomainsInput);
    const hadContentRestrictions = Boolean(
      existing?.enforce_restrictions
      || (Array.isArray(existing?.restricted_applications)
        ? existing.restricted_applications.length > 0
        : Boolean(existing?.restricted_applications))
      || (Array.isArray(existing?.restricted_domains)
        ? existing.restricted_domains.length > 0
        : Boolean(existing?.restricted_domains)),
    );

    const payload: MonitoringPolicyCreate = {
      lab_id: labId,
      policy_name: cleanedName,
      effective_from: effectiveFromIso,
      effective_until: effectiveUntilIso,
      idle_threshold_seconds: parsedIdle,
      minimum_confidence: parsedConfidence,
      warning_duration_seconds: parsedWarning,
      allowed_shutdown_start: restrictWindow ? toApiTime(shutdownStart) : null,
      allowed_shutdown_end: restrictWindow ? toApiTime(shutdownEnd) : null,
      protected_workloads: parsedWorkloadTokens,
      ...(restrictedApps.length > 0 || restrictedDomains.length > 0 || enforceRestrictions || hadContentRestrictions
        ? {
            restricted_applications: restrictedApps,
            restricted_domains: restrictedDomains,
            enforce_restrictions: enforceRestrictions,
          }
        : {}),
      presence_required: presenceRequired,
      enabled,
    };

    setSaving(true);
    try {
      await onSave(payload, existing?.policy_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save monitoring policy.');
      setSaving(false);
    }
  };

  return (
    <div className="policy-modal-backdrop" onClick={() => !saving && onClose()}>
      <form
        className="policy-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="policy-editor-title"
        onSubmit={handleSubmit}
        onClick={(e) => e.stopPropagation()}
      >
        <button
          type="button"
          className="policy-modal-close"
          aria-label="Close policy editor"
          onClick={onClose}
          disabled={saving}
        >
          <X size={18} />
        </button>

        <div className="policy-drawer-kicker" style={{ marginTop: 0 }}>
          Monitoring &amp; Power Policy Configuration
        </div>
        <h2 id="policy-editor-title">
          {existing ? `Revise Policy (v${existing.version + 1})` : 'Create Monitoring Policy'}
        </h2>
        <p className="modal-subtitle">
          {existing
            ? `Creates immutable version v${existing.version + 1} for ${existing.policy_name} while preserving v${existing.version} in audit history.`
            : 'Configure deterministic thresholds, protected processes, and shutdown windows enforced by the workstation intelligence engine.'}
        </p>

        {/* Section 1: Identity & Scope */}
        <div className="policy-form-section">
          <div className="policy-form-section-title">1. Identity &amp; Laboratory Scope</div>
          <div className="schedule-form-grid">
            <div className="schedule-field">
              <label htmlFor="policy-editor-lab">Laboratory</label>
              <SelectControl
                id="policy-editor-lab"
                ariaLabel="Policy Laboratory"
                value={labId}
                options={labs.map((l) => ({ value: l.lab_id, label: l.name }))}
                disabled={saving || Boolean(existing)}
                onChange={setLabId}
              />
              {existing && (
                <small className="schedule-field-hint">
                  Laboratory scope is bound to the policy lineage.
                </small>
              )}
            </div>

            <div className="schedule-field">
              <label htmlFor="policy-editor-name">Policy Name</label>
              <input
                id="policy-editor-name"
                value={policyName}
                onChange={(e) => setPolicyName(e.target.value)}
                disabled={saving || Boolean(existing)}
                placeholder="e.g. Evening Energy Policy"
              />
              {existing && (
                <small className="schedule-field-hint">
                  Name stays fixed across versions v1–v{existing.version + 1}.
                </small>
              )}
            </div>
          </div>
        </div>

        {/* Section 2: Inactivity & Warning Timings */}
        <div className="policy-form-section">
          <div className="policy-form-section-title">2. Inactivity, Grace &amp; Confidence Rules</div>
          <div className="schedule-form-grid">
            <div className="schedule-field">
              <label htmlFor="policy-editor-idle">Idle Threshold (seconds)</label>
              <input
                id="policy-editor-idle"
                type="number"
                min={1}
                value={idleSeconds}
                onChange={(e) => setIdleSeconds(e.target.value)}
                disabled={saving}
              />
              <div className="policy-presets-row">
                {IDLE_PRESETS.map((preset) => (
                  <button
                    key={preset.seconds}
                    type="button"
                    className={`policy-preset-btn${Number(idleSeconds) === preset.seconds ? ' is-active' : ''}`}
                    onClick={() => setIdleSeconds(String(preset.seconds))}
                    disabled={saving}
                  >
                    {preset.label}
                  </button>
                ))}
              </div>
              <small className="schedule-field-hint">
                Controls when inactive workstations transition from IDLE to candidate evaluation.
              </small>
            </div>

            <div className="schedule-field">
              <label htmlFor="policy-editor-warning">Warning Countdown (seconds)</label>
              <input
                id="policy-editor-warning"
                type="number"
                min={0}
                value={warningSeconds}
                onChange={(e) => setWarningSeconds(e.target.value)}
                disabled={saving}
              />
              <div className="policy-presets-row">
                {WARNING_PRESETS.map((preset) => (
                  <button
                    key={preset.seconds}
                    type="button"
                    className={`policy-preset-btn${Number(warningSeconds) === preset.seconds ? ' is-active' : ''}`}
                    onClick={() => setWarningSeconds(String(preset.seconds))}
                    disabled={saving}
                  >
                    {preset.label}
                  </button>
                ))}
              </div>
              <small className="schedule-field-hint">
                Grace countdown reported on active shutdown-pending status checks.
              </small>
            </div>
          </div>

          <label className="policy-checkbox-label">
            <input
              type="checkbox"
              checked={useConfidenceGate}
              onChange={(e) => setUseConfidenceGate(e.target.checked)}
              disabled={saving}
            />
            Configure advisory confidence threshold (0.0 – 1.0)
          </label>

          {useConfidenceGate && (
            <div className="schedule-field" style={{ maxWidth: 240 }}>
              <label htmlFor="policy-editor-confidence">Minimum Confidence</label>
              <input
                id="policy-editor-confidence"
                type="number"
                step="0.05"
                min={0}
                max={1}
                value={minConfidence}
                onChange={(e) => setMinConfidence(e.target.value)}
                disabled={saving}
              />
            </div>
          )}
        </div>

        {/* Section 3: Safety Protections & Shutdown Window */}
        <div className="policy-form-section">
          <div className="policy-form-section-title">
            3. Presence Guard, Protected Workloads &amp; Shutdown Window
          </div>

          <label className="policy-checkbox-label">
            <input
              type="checkbox"
              checked={presenceRequired}
              onChange={(e) => setPresenceRequired(e.target.checked)}
              disabled={saving}
            />
            Require physical absence confirmation (LD2410C sensor) before unused classification
          </label>
          <small className="schedule-field-hint">
            When unchecked, missing sensors do not block classification if extended idle duration,
            low CPU (&lt;20%), and low disk (&lt;20%) all agree. Explicit user presence still blocks shutdown.
          </small>

          <div className="schedule-field">
            <label htmlFor="policy-editor-workloads">Protected Workloads (comma-separated)</label>
            <input
              id="policy-editor-workloads"
              value={workloadsInput}
              onChange={(e) => setWorkloadsInput(e.target.value)}
              placeholder="python.exe, matlab.exe, blender.exe"
              disabled={saving}
            />
            <div className="policy-presets-row">
              {WORKLOAD_SUGGESTIONS.map((proc) => {
                const active = parsedWorkloadTokens.some(
                  (t) => t.toLowerCase() === proc.toLowerCase(),
                );
                return (
                  <button
                    key={proc}
                    type="button"
                    className={`policy-preset-btn${active ? ' is-active' : ''}`}
                    onClick={() => toggleWorkloadSuggestion(proc)}
                    disabled={saving}
                  >
                    {active ? `✓ ${proc}` : `+ ${proc}`}
                  </button>
                );
              })}
            </div>
            <small className="schedule-field-hint">
              Leave empty to fall back to SmartLab Guardian&apos;s built-in computational defaults.
            </small>
          </div>

          <div className="schedule-form-grid">
            <div className="schedule-field">
              <label htmlFor="policy-editor-restricted-apps">Restricted Applications (optional)</label>
              <input
                id="policy-editor-restricted-apps"
                value={restrictedAppsInput}
                onChange={(e) => setRestrictedAppsInput(e.target.value)}
                placeholder="steam.exe, epicgameslauncher.exe"
                disabled={saving}
              />
            </div>
            <div className="schedule-field">
              <label htmlFor="policy-editor-restricted-domains">Restricted Websites (optional)</label>
              <input
                id="policy-editor-restricted-domains"
                value={restrictedDomainsInput}
                onChange={(e) => setRestrictedDomainsInput(e.target.value)}
                placeholder="facebook.com, instagram.com"
                disabled={saving}
              />
            </div>
          </div>

          <label className="policy-checkbox-label">
            <input
              type="checkbox"
              checked={enforceRestrictions}
              onChange={(e) => setEnforceRestrictions(e.target.checked)}
              disabled={saving}
            />
            Enforce restricted applications and websites on workstations (requires agent opt-in)
          </label>

          <label className="policy-checkbox-label">
            <input
              type="checkbox"
              checked={restrictWindow}
              onChange={(e) => setRestrictWindow(e.target.checked)}
              disabled={saving}
            />
            Restrict shutdown candidates to an allowed UTC time window
          </label>

          {restrictWindow && (
            <div className="schedule-form-grid">
              <div className="schedule-field">
                <label htmlFor="policy-editor-start">Allowed Shutdown Start (UTC)</label>
                <input
                  id="policy-editor-start"
                  type="time"
                  value={shutdownStart}
                  onChange={(e) => setShutdownStart(e.target.value)}
                  disabled={saving}
                />
              </div>
              <div className="schedule-field">
                <label htmlFor="policy-editor-end">Allowed Shutdown End (UTC)</label>
                <input
                  id="policy-editor-end"
                  type="time"
                  value={shutdownEnd}
                  onChange={(e) => setShutdownEnd(e.target.value)}
                  disabled={saving}
                />
              </div>
            </div>
          )}
        </div>

        {/* Section 4: Effective Schedule & Status */}
        <div className="policy-form-section">
          <div className="policy-form-section-title">4. Effective Period &amp; Enforcement</div>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 16 }}>
            <label className="policy-checkbox-label">
              <input
                type="checkbox"
                checked={scheduleEffectiveStart}
                onChange={(e) => setScheduleEffectiveStart(e.target.checked)}
                disabled={saving}
              />
              Schedule future effective start
            </label>
            <label className="policy-checkbox-label">
              <input
                type="checkbox"
                checked={hasEffectiveUntil}
                onChange={(e) => setHasEffectiveUntil(e.target.checked)}
                disabled={saving}
              />
              Set automatic expiration date
            </label>
          </div>

          {(scheduleEffectiveStart || hasEffectiveUntil) && (
            <div className="schedule-form-grid">
              {scheduleEffectiveStart && (
                <div className="schedule-field">
                  <label htmlFor="policy-editor-effective-from">Effective From</label>
                  <input
                    id="policy-editor-effective-from"
                    type="datetime-local"
                    value={effectiveFromLocal}
                    onChange={(e) => setEffectiveFromLocal(e.target.value)}
                    disabled={saving}
                  />
                </div>
              )}
              {hasEffectiveUntil && (
                <div className="schedule-field">
                  <label htmlFor="policy-editor-effective-until">Effective Until</label>
                  <input
                    id="policy-editor-effective-until"
                    type="datetime-local"
                    value={effectiveUntilLocal}
                    onChange={(e) => setEffectiveUntilLocal(e.target.value)}
                    disabled={saving}
                  />
                </div>
              )}
            </div>
          )}

          <div className="schedule-form-safety" style={{ margin: '4px 0 0' }}>
            <span>
              <ShieldCheck size={15} /> Enable Policy on Save
              <button
                type="button"
                role="switch"
                aria-checked={enabled}
                aria-label="Enable monitoring policy"
                className={enabled ? 'toggle-on' : 'toggle-off'}
                onClick={() => setEnabled((v) => !v)}
                disabled={saving}
              >
                <i />
              </button>
            </span>
            <small>
              Agent OS shutdown execution stays disabled (`SMARTLAB_SHUTDOWN_ENABLED=false`). Active
              practical schedules and keep-on overrides always keep workstations powered on.
            </small>
          </div>
        </div>

        {error && (
          <div className="schedule-form-error" role="alert">
            {error}
          </div>
        )}

        <div className="schedule-modal-actions">
          <button type="button" onClick={onClose} disabled={saving}>
            Cancel
          </button>
          <button type="submit" disabled={saving}>
            {saving ? <Loader2 size={14} className="spin" /> : <Check size={14} />}
            {saving ? 'Saving…' : existing ? `Save Revision v${existing.version + 1}` : 'Save Policy'}
          </button>
        </div>
      </form>
    </div>
  );
}

function ConfirmPolicyActionModal({
  action,
  busy,
  error,
  onConfirm,
  onClose,
}: {
  action: ConfirmAction;
  busy: boolean;
  error: string | null;
  onConfirm: () => Promise<void>;
  onClose: () => void;
}) {
  const isArchive = action.kind === 'archive';
  const title = isArchive
    ? 'Archive Monitoring Policy'
    : action.targetEnabled
      ? 'Enable Monitoring Policy'
      : 'Disable Monitoring Policy';

  return (
    <div className="policy-modal-backdrop" onClick={() => !busy && onClose()}>
      <div
        className="policy-modal"
        style={{ maxWidth: 480 }}
        role="dialog"
        aria-modal="true"
        aria-labelledby="policy-confirm-title"
        onClick={(e) => e.stopPropagation()}
      >
        <button
          type="button"
          className="policy-modal-close"
          aria-label="Close confirmation dialog"
          onClick={onClose}
          disabled={busy}
        >
          <X size={18} />
        </button>

        <div className="policy-drawer-kicker" style={{ marginTop: 0 }}>
          {isArchive ? 'Retire Policy' : 'Policy Lifecycle Change'}
        </div>
        <h2 id="policy-confirm-title">{title}</h2>
        <p className="modal-subtitle" style={{ marginBottom: 16 }}>
          {isArchive
            ? `Archiving "${action.family.policyName}" (${action.family.labName}) disables enforcement immediately and closes its effective window while keeping historical decision and audit references intact.`
            : action.targetEnabled
              ? `Enabling "${action.family.policyName}" creates version v${action.family.latest.version + 1} (Enabled) for ${action.family.labName} and begins governing decision evaluations immediately.`
              : `Disabling "${action.family.policyName}" creates version v${action.family.latest.version + 1} (Disabled) for ${action.family.labName}. Previous enabled versions will no longer govern workstations.`}
        </p>

        <div className="drawer-policy-details" style={{ marginTop: 0 }}>
          <span>
            Policy <b>{action.family.policyName}</b>
          </span>
          <span>
            Laboratory <b>{action.family.labName}</b>
          </span>
          <span>
            Current Version <b>v{action.family.latest.version}</b>
          </span>
          <span>
            Currently Governed PCs <b>{action.family.governedDevices.length}</b>
          </span>
        </div>

        {error && (
          <div className="schedule-form-error" role="alert">
            {error}
          </div>
        )}

        <div className="schedule-modal-actions">
          <button type="button" onClick={onClose} disabled={busy}>
            Cancel
          </button>
          <button
            type="button"
            onClick={() => void onConfirm()}
            disabled={busy}
            style={
              isArchive
                ? {
                    borderColor: 'rgba(220, 38, 38, 0.3)',
                    background: '#FEE2E2',
                    color: '#DC2626',
                  }
                : undefined
            }
          >
            {busy ? <Loader2 size={14} className="spin" /> : null}
            {busy
              ? 'Applying…'
              : isArchive
                ? 'Archive Policy'
                : action.targetEnabled
                  ? 'Confirm Enable'
                  : 'Confirm Disable'}
          </button>
        </div>
      </div>
    </div>
  );
}

function PolicyDetailDrawer({
  family,
  canManage,
  onRevise,
  onRequestToggle,
  onRequestArchive,
  onClose,
}: {
  family: PolicyFamily;
  canManage: boolean;
  onRevise: (policy: MonitoringPolicy) => void;
  onRequestToggle: (family: PolicyFamily, targetEnabled: boolean) => void;
  onRequestArchive: (family: PolicyFamily) => void;
  onClose: () => void;
}) {
  const policy = family.latest;
  const workloads = parseWorkloadList(policy.protected_workloads);
  const restrictedApps = parseWorkloadList(policy.restricted_applications ?? '');
  const restrictedDomains = parseWorkloadList(policy.restricted_domains ?? '');

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onClose]);

  return (
    <div className="policy-drawer-backdrop" onClick={onClose}>
      <aside
        className="policy-drawer"
        role="dialog"
        aria-modal="true"
        aria-label={`Policy details for ${family.policyName}`}
        onClick={(e) => e.stopPropagation()}
      >
        <button
          type="button"
          className="policy-drawer-close"
          aria-label="Close policy details"
          onClick={onClose}
        >
          <X size={18} />
        </button>

        <div className="policy-drawer-kicker">Policy Specification</div>
        <h2>{family.policyName}</h2>

        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginBottom: 14 }}>
          <StatusBadge status={family.derivedStatus} />
          <span className="policy-badge policy-badge--authoritative">
            v{policy.version}
          </span>
          {family.isAuthoritativeForLab && (
            <span className="policy-badge policy-badge--authoritative">
              Active Lab Authority
            </span>
          )}
        </div>

        <div className="drawer-policy-details">
          <span>
            Policy ID <b>{policy.policy_id}</b>
          </span>
          <span>
            Laboratory <b>{family.labName}</b>
          </span>
          <span>
            Idle Threshold <b>{formatDurationSeconds(policy.idle_threshold_seconds)}</b>
          </span>
          <span>
            Warning Countdown <b>{formatDurationSeconds(policy.warning_duration_seconds)}</b>
          </span>
          <span>
            Presence Sensor{' '}
            <b>{policy.presence_required ? 'Required (LD2410C ABSENT)' : 'Optional (Multi-Signal)'}</b>
          </span>
          <span>
            Shutdown Window{' '}
            <b>
              {policy.allowed_shutdown_start && policy.allowed_shutdown_end
                ? `${formatTime(policy.allowed_shutdown_start)} – ${formatTime(policy.allowed_shutdown_end)} UTC`
                : 'Unrestricted'}
            </b>
          </span>
          <span>
            Confidence Gate{' '}
            <b>
              {policy.minimum_confidence != null
                ? `${Math.round(policy.minimum_confidence * 100)}%`
                : 'Deterministic only'}
            </b>
          </span>
          <span>
            Last Updated <b>{formatDateTime(family.lastUpdatedAt)}</b>
          </span>
          <span>
            Updated By <b>{family.lastUpdatedBy}</b>
          </span>
          <span>
            Effective Until{' '}
            <b>{policy.effective_until ? formatDateTime(policy.effective_until) : 'No expiry'}</b>
          </span>
          <span>
            Restriction Mode{' '}
            <b>
              {policy.enforce_restrictions
                ? family.governedDevices.length > 0
                  ? `Enforcement Requested (${family.governedDevices.length} PC${family.governedDevices.length === 1 ? '' : 's'} reporting policy)`
                  : 'Configured (No Live Enforcement Proof)'
                : 'Audit / Alert Only'}
            </b>
          </span>
        </div>

        <div className="drawer-workflow">
          <strong>Protected Workloads ({workloads.length || 'Built-in defaults'})</strong>
          {workloads.length > 0 ? (
            <div className="policy-chip-row" style={{ marginTop: 0 }}>
              {workloads.map((proc) => (
                <span className="policy-chip" key={proc}>
                  {proc}
                </span>
              ))}
            </div>
          ) : (
            <span style={{ justifyContent: 'flex-start' }}>
              Using backend defaults (python.exe, matlab.exe, blender.exe, gcc.exe, code.exe…)
            </span>
          )}

          <strong>Restricted Applications ({restrictedApps.length || 'None'})</strong>
          {restrictedApps.length > 0 ? (
            <div className="policy-chip-row" style={{ marginTop: 0 }}>
              {restrictedApps.map((appName) => (
                <span className="policy-chip" key={appName}>
                  {appName}
                </span>
              ))}
            </div>
          ) : (
            <span style={{ justifyContent: 'flex-start' }}>No application blocklist on this policy.</span>
          )}

          <strong>Restricted Websites / Domains ({restrictedDomains.length || 'None'})</strong>
          {restrictedDomains.length > 0 ? (
            <div className="policy-chip-row" style={{ marginTop: 0 }}>
              {restrictedDomains.map((dom) => (
                <span className="policy-chip" key={dom}>
                  {dom}
                </span>
              ))}
            </div>
          ) : (
            <span style={{ justifyContent: 'flex-start' }}>No domain restrictions on this policy.</span>
          )}

          <strong>Governed Workstations ({family.governedDevices.length})</strong>
          {family.governedDevices.length > 0 ? (
            <div className="policy-chip-row" style={{ marginTop: 0 }}>
              {family.governedDevices.map((dev) => (
                <span className="policy-chip" key={dev.device_id}>
                  <Monitor size={11} /> {dev.pc_number} ({dev.state})
                </span>
              ))}
            </div>
          ) : (
            <span style={{ justifyContent: 'flex-start' }}>
              {family.derivedStatus === 'ACTIVE'
                ? 'No recent workstation evaluations currently reference this version.'
                : 'Inactive policy version is not governing workstations.'}
            </span>
          )}
        </div>

        <div style={{ marginTop: 18 }}>
          <div className="policy-form-section-title">
            Version Lineage ({family.versions.length})
          </div>
          <div className="policy-version-timeline">
            {family.versions.map((ver) => (
              <div className="policy-version-item" key={ver.policy_id}>
                <div className="policy-version-item-head">
                  <strong>
                    v{ver.version} · {ver.enabled ? 'Enabled' : 'Disabled'}
                  </strong>
                  <small style={{ color: '#64748B' }}>{formatDateTime(ver.effective_from)}</small>
                </div>
                <span style={{ color: '#64748B', fontSize: 10 }}>
                  Idle {ver.idle_threshold_seconds}s · Grace {ver.warning_duration_seconds}s ·{' '}
                  {ver.presence_required ? 'Presence required' : 'Presence optional'}
                  {ver.effective_until ? ` · Ended ${formatDateTime(ver.effective_until)}` : ''}
                </span>
              </div>
            ))}
          </div>
        </div>

        {canManage && family.derivedStatus !== 'ARCHIVED' && (
          <div style={{ display: 'grid', gap: 8, marginTop: 18 }}>
            <button
              type="button"
              className="drawer-primary"
              style={{ marginTop: 0 }}
              onClick={() => onRevise(policy)}
            >
              Revise to v{policy.version + 1}
            </button>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <button
                type="button"
                className="drawer-secondary"
                style={{ marginTop: 0 }}
                onClick={() => onRequestToggle(family, !policy.enabled)}
              >
                {policy.enabled ? 'Disable Policy' : 'Enable Policy'}
              </button>
              <button
                type="button"
                className="drawer-secondary"
                style={{
                  marginTop: 0,
                  borderColor: 'rgba(220, 38, 38, 0.3)',
                  color: '#DC2626',
                }}
                onClick={() => onRequestArchive(family)}
              >
                Archive Policy
              </button>
            </div>
          </div>
        )}
      </aside>
    </div>
  );
}

export default function PoliciesPage() {
  const role = ApiClient.getCurrentRole();
  const canManage = canManagePolicies(role);

  const [policies, setPolicies] = useState<MonitoringPolicy[]>([]);
  const [labs, setLabs] = useState<Lab[]>([]);
  const [devices, setDevices] = useState<DashboardDevice[]>([]);
  const [effectiveByLab, setEffectiveByLab] = useState<Record<string, MonitoringPolicy | null>>({});
  const [auditEvents, setAuditEvents] = useState<AuditLogItem[]>([]);
  const [activeOverrides, setActiveOverrides] = useState<WorkstationOverride[]>([]);

  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [partialWarning, setPartialWarning] = useState<string | null>(null);
  const [opSuccess, setOpSuccess] = useState<string | null>(null);
  const [opError, setOpError] = useState<string | null>(null);

  const [labFilter, setLabFilter] = useState<string>(ALL_LABS);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('Active & Disabled');
  const [sortBy, setSortBy] = useState<'status' | 'name' | 'version' | 'governed'>('status');
  const [search, setSearch] = useState('');

  const [editorTarget, setEditorTarget] = useState<{
    initialLabId: string;
    existing?: MonitoringPolicy;
  } | null>(null);
  const [selectedFamilyKey, setSelectedFamilyKey] = useState<string | null>(null);
  const [confirmAction, setConfirmAction] = useState<ConfirmAction | null>(null);
  const [actionBusy, setActionBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const loadData = useCallback(async (isRefresh = false) => {
    if (isRefresh) {
      setRefreshing(true);
    } else {
      setLoading(true);
    }
    setLoadError(null);
    setPartialWarning(null);

    try {
      const [policiesRes, labsRes, devicesRes, auditsRes] = await Promise.allSettled([
        ApiClient.getPolicies({ limit: 500 }),
        ApiClient.getLabs(),
        typeof ApiClient.getDevices === 'function' ? ApiClient.getDevices() : Promise.resolve([]),
        fetchPolicyAuditEvents(),
      ]);

      if (policiesRes.status === 'rejected' && labsRes.status === 'rejected') {
        throw policiesRes.reason instanceof Error
          ? policiesRes.reason
          : new Error('Unable to load monitoring policies from backend.');
      }

      const loadedPolicies = policiesRes.status === 'fulfilled' ? policiesRes.value : [];
      const loadedLabs = labsRes.status === 'fulfilled' ? labsRes.value : [];
      const loadedDevices = devicesRes.status === 'fulfilled' ? devicesRes.value : [];
      const loadedAudits = auditsRes.status === 'fulfilled' ? auditsRes.value : [];

      const warnings: string[] = [];
      if (policiesRes.status === 'rejected') {
        warnings.push('policies list unavailable');
      }
      if (labsRes.status === 'rejected') {
        warnings.push('laboratory metadata unavailable');
      }
      if (auditsRes.status === 'rejected') {
        warnings.push('policy audit history unavailable');
      }

      // Fetch backend-resolved effective policies per lab when endpoint is present
      const resolvedEffective: Record<string, MonitoringPolicy | null> = {};
      if (typeof ApiClient.getLabEffectivePolicy === 'function' && loadedLabs.length > 0) {
        const effResults = await Promise.allSettled(
          loadedLabs.map(async (lab) => ({
            labId: lab.lab_id,
            policy: await ApiClient.getLabEffectivePolicy(lab.lab_id),
          })),
        );
        effResults.forEach((res) => {
          if (res.status === 'fulfilled') {
            resolvedEffective[res.value.labId] = res.value.policy;
          }
        });
      }

      setPolicies(loadedPolicies);
      setLabs(loadedLabs);
      setDevices(loadedDevices);
      setAuditEvents(loadedAudits);
      setEffectiveByLab(resolvedEffective);

      // Load active workstation keep-on overrides as real approved exceptions (non-blocking)
      if (typeof ApiClient.getDeviceOverrides === 'function' && loadedDevices.length > 0) {
        const candidateDevices = loadedDevices
          .filter((d) => d.device_id !== 'WEB_DASHBOARD')
          .slice(0, 40);
        const ovResults = await Promise.allSettled(
          candidateDevices.map((d) => ApiClient.getDeviceOverrides(d.device_id)),
        );
        const nowMs = Date.now();
        const liveOverrides: WorkstationOverride[] = [];
        ovResults.forEach((res) => {
          if (res.status === 'fulfilled' && Array.isArray(res.value)) {
            res.value.forEach((ov) => {
              const expMs = Date.parse(ov.expires_at);
              if ((ov.status || '').toUpperCase() === 'ACTIVE' && Number.isFinite(expMs) && expMs > nowMs) {
                liveOverrides.push(ov);
              }
            });
          }
        });
        setActiveOverrides(liveOverrides);
      } else {
        setActiveOverrides([]);
      }
      if (warnings.length > 0) {
        setPartialWarning(`Partial data loaded (${warnings.join('; ')}).`);
      }
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : 'Failed to load monitoring policies.');
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    void loadData(false);
  }, [loadData]);

  const labById = useMemo(() => {
    const map: Record<string, Lab> = {};
    labs.forEach((lab) => {
      map[lab.lab_id] = lab;
    });
    return map;
  }, [labs]);

  const authoritativeByLab = useMemo(() => {
    const nowMs = Date.now();
    const map: Record<string, MonitoringPolicy | null> = {};
    labs.forEach((lab) => {
      if (Object.prototype.hasOwnProperty.call(effectiveByLab, lab.lab_id)) {
        map[lab.lab_id] = effectiveByLab[lab.lab_id];
      } else {
        map[lab.lab_id] = resolveAuthoritativePolicyForLab(lab.lab_id, policies, nowMs);
      }
    });
    return map;
  }, [effectiveByLab, labs, policies]);

  const auditActorByPolicyId = useMemo(() => {
    const map: Record<string, { actor: string; recordedAt: string }> = {};
    auditEvents.forEach((ev) => {
      if (ev.result === 'ALLOWED' && ev.resource_id && !map[ev.resource_id]) {
        map[ev.resource_id] = {
          actor: ev.admin_username || ev.admin_id,
          recordedAt: ev.recorded_at,
        };
      }
    });
    return map;
  }, [auditEvents]);

  const policyFamilies = useMemo<PolicyFamily[]>(() => {
    const nowMs = Date.now();
    const grouped = new Map<string, MonitoringPolicy[]>();
    policies.forEach((policy) => {
      const key = `${policy.lab_id ?? GLOBAL_SCOPE}::${policy.policy_name}`;
      const list = grouped.get(key) ?? [];
      list.push(policy);
      grouped.set(key, list);
    });

    const families: PolicyFamily[] = [];
    grouped.forEach((versions, key) => {
      const sorted = [...versions].sort((a, b) => {
        if (b.version !== a.version) return b.version - a.version;
        return (Date.parse(b.effective_from) || 0) - (Date.parse(a.effective_from) || 0);
      });
      const latest = sorted[0];
      const lab = latest.lab_id ? labById[latest.lab_id] : undefined;
      const labName = lab ? lab.name : latest.lab_id ?? 'Global Scope';
      const derivedStatus = derivePolicyStatus(latest, nowMs);
      const isAuthoritativeForLab = Boolean(
        latest.lab_id && authoritativeByLab[latest.lab_id]?.policy_id === latest.policy_id,
      );
      const governedDevices = devices.filter(
        (dev) => dev.intelligence?.policy_id === latest.policy_id,
      );
      const labDeviceCount = lab
        ? lab.total_devices
        : devices.filter((dev) => dev.lab_id === latest.lab_id).length;

      const auditMatch = auditActorByPolicyId[latest.policy_id];
      families.push({
        key,
        policyName: latest.policy_name,
        labId: latest.lab_id,
        labName,
        latest,
        versions: sorted,
        derivedStatus,
        isAuthoritativeForLab,
        governedDevices,
        labDeviceCount,
        lastUpdatedAt: auditMatch?.recordedAt || latest.effective_from,
        lastUpdatedBy: auditMatch?.actor || latest.created_by,
      });
    });

    families.sort((a, b) => {
      const order: Record<DerivedPolicyStatus, number> = {
        ACTIVE: 0,
        SCHEDULED: 1,
        DISABLED: 2,
        EXPIRED: 3,
        ARCHIVED: 4,
      };
      const rankDiff = order[a.derivedStatus] - order[b.derivedStatus];
      if (rankDiff !== 0) return rankDiff;
      return a.policyName.localeCompare(b.policyName);
    });

    return families;
  }, [auditActorByPolicyId, authoritativeByLab, devices, labById, policies]);

  const filteredFamilies = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = policyFamilies.filter((family) => {
      if (labFilter === GLOBAL_SCOPE && family.labId !== null) return false;
      if (labFilter !== ALL_LABS && labFilter !== GLOBAL_SCOPE && family.labId !== labFilter) {
        return false;
      }

      if (statusFilter === 'Active & Disabled') {
        if (family.derivedStatus !== 'ACTIVE' && family.derivedStatus !== 'DISABLED' && family.derivedStatus !== 'SCHEDULED') {
          return false;
        }
      } else if (statusFilter !== 'All Lifecycle States' && family.derivedStatus !== statusFilter) {
        return false;
      }

      if (q) {
        const haystack = [
          family.policyName,
          family.labName,
          family.latest.policy_id,
          family.latest.protected_workloads,
          family.derivedStatus,
        ]
          .join(' ')
          .toLowerCase();
        if (!haystack.includes(q)) return false;
      }

      return true;
    });
    if (sortBy === 'status') return list;
    return [...list].sort((a, b) => {
      if (sortBy === 'name') return a.policyName.localeCompare(b.policyName);
      if (sortBy === 'version') return b.latest.version - a.latest.version;
      return b.governedDevices.length - a.governedDevices.length;
    });
  }, [labFilter, policyFamilies, search, sortBy, statusFilter]);

  const activeExceptionsByLab = useMemo(() => {
    const devLabMap: Record<string, string> = {};
    devices.forEach((d) => {
      if (d.lab_id) devLabMap[d.device_id] = d.lab_id;
    });
    const counts: Record<string, number> = {};
    activeOverrides.forEach((ov) => {
      const lid = devLabMap[ov.device_id];
      if (lid) counts[lid] = (counts[lid] ?? 0) + 1;
    });
    return counts;
  }, [activeOverrides, devices]);

  const selectedFamily = useMemo(
    () => policyFamilies.find((f) => f.key === selectedFamilyKey) ?? null,
    [policyFamilies, selectedFamilyKey],
  );

  const stats = useMemo(() => {
    const active = policyFamilies.filter((f) => f.derivedStatus === 'ACTIVE');
    const disabled = policyFamilies.filter((f) => f.derivedStatus === 'DISABLED');
    const archived = policyFamilies.filter(
      (f) => f.derivedStatus === 'ARCHIVED' || f.derivedStatus === 'EXPIRED',
    );
    const windowed = active.filter(
      (f) => Boolean(f.latest.allowed_shutdown_start && f.latest.allowed_shutdown_end),
    );
    const authoritativeLabCount = Object.values(authoritativeByLab).filter(Boolean).length;
    const governedWorkstations = devices.filter((d) => Boolean(d.intelligence?.policy_id)).length;
    return {
      totalFamilies: policyFamilies.length,
      activeCount: active.length,
      disabledCount: disabled.length,
      archivedCount: archived.length,
      windowedCount: windowed.length,
      authoritativeLabCount,
      governedWorkstations,
    };
  }, [authoritativeByLab, devices, policyFamilies]);

  const handleSavePolicy = async (
    payload: MonitoringPolicyCreate,
    existingPolicyId?: string,
  ) => {
    setOpError(null);
    setOpSuccess(null);
    const result = existingPolicyId
      ? await ApiClient.updatePolicy(existingPolicyId, payload)
      : await ApiClient.createPolicy(payload);
    setEditorTarget(null);
    setOpSuccess(
      existingPolicyId
        ? `Policy "${payload.policy_name}" revised to version v${result.version}.`
        : `Policy "${payload.policy_name}" created (v${result.version}).`,
    );
    await loadData(true);
  };

  const handleConfirmLifecycleAction = async () => {
    if (!confirmAction) return;
    setActionBusy(true);
    setActionError(null);
    setOpError(null);
    setOpSuccess(null);

    try {
      if (confirmAction.kind === 'toggle') {
        const res = await ApiClient.updatePolicyStatus(
          confirmAction.family.latest.policy_id,
          confirmAction.targetEnabled,
        );
        setConfirmAction(null);
        setOpSuccess(
          `Policy "${confirmAction.family.policyName}" ${res.enabled ? 'enabled' : 'disabled'} (v${res.version}).`,
        );
      } else {
        const res = await ApiClient.archivePolicy(confirmAction.family.latest.policy_id);
        setConfirmAction(null);
        if (selectedFamilyKey === confirmAction.family.key) {
          setSelectedFamilyKey(null);
        }
        setOpSuccess(
          `Policy "${confirmAction.family.policyName}" (v${res.version}) archived safely.`,
        );
      }
      await loadData(true);
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : 'Unable to update policy status.',
      );
    } finally {
      setActionBusy(false);
    }
  };

  const labSelectOptions = useMemo(() => {
    const opts: Array<{ value: string; label: string }> = [
      { value: ALL_LABS, label: ALL_LABS },
    ];
    labs.forEach((lab) => {
      opts.push({ value: lab.lab_id, label: lab.name });
    });
    if (policyFamilies.some((f) => f.labId === null)) {
      opts.push({ value: GLOBAL_SCOPE, label: 'Global Fallback Policies' });
    }
    return opts;
  }, [labs, policyFamilies]);

  const policyNameLookup = useMemo(() => {
    const map: Record<string, MonitoringPolicy> = {};
    policies.forEach((p) => {
      map[p.policy_id] = p;
    });
    return map;
  }, [policies]);

  return (
    <div className="policies-page">
      {/* Header */}
      <div className="policies-header">
        <div>
          <div className="policy-eyebrow">
            <span /> Authoritative Decision Policy Engine
          </div>
          <h1>Monitoring &amp; Power Policies</h1>
          <p>
            Configure laboratory-scoped inactivity thresholds, warning countdowns, protected
            computational workloads, and allowed shutdown windows enforced by the decision engine.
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
            {refreshing ? 'Refreshing…' : 'Refresh'}
          </button>
          <button
            type="button"
            className="policy-btn-secondary"
            onClick={() => exportPoliciesCsv(filteredFamilies)}
            disabled={filteredFamilies.length === 0}
          >
            <Download size={14} /> Export CSV
          </button>
          {canManage && (
            <button
              type="button"
              className="policy-btn-primary"
              onClick={() => {
                setOpError(null);
                setEditorTarget({ initialLabId: labs[0]?.lab_id ?? '' });
              }}
              disabled={labs.length === 0}
            >
              <Plus size={15} /> Create Policy
            </button>
          )}
        </div>
      </div>

      {/* Role Notice */}
      {!canManage && role && (
        <div className="schedule-readonly-banner" role="status">
          <Info size={16} aria-hidden="true" />
          <span>
            <strong>Read-only Access ({role}):</strong> You can inspect monitoring policies,
            effective laboratory rules, and audit history. Creating, revising, toggling, or
            archiving policies requires Lab Administrator or Super Administrator access.
          </span>
        </div>
      )}

      {/* Alerts / Feedback */}
      {opSuccess && (
        <div className="policy-success-banner" role="status">
          <CheckCircle2 size={16} aria-hidden="true" />
          <span>{opSuccess}</span>
          <button
            type="button"
            aria-label="Dismiss success message"
            onClick={() => setOpSuccess(null)}
          >
            <X size={14} />
          </button>
        </div>
      )}

      {(opError || partialWarning) && (
        <div className="schedule-error-banner" role="alert">
          <AlertTriangle size={16} aria-hidden="true" />
          <span>{opError || partialWarning}</span>
          <button
            type="button"
            aria-label="Dismiss alert"
            onClick={() => {
              setOpError(null);
              setPartialWarning(null);
            }}
          >
            <X size={14} />
          </button>
        </div>
      )}

      {/* Initial Loading State */}
      {loading && (
        <section className="policy-panel" style={{ padding: '48px 24px', textAlign: 'center' }}>
          <Loader2
            size={28}
            className="spin"
            style={{ color: '#4338E8', margin: '0 auto 12px' }}
          />
          <div style={{ color: '#172033', fontSize: 14, fontWeight: 700 }}>
            Loading Laboratory Monitoring Policies…
          </div>
          <p style={{ color: '#64748B', fontSize: 12, marginTop: 6 }}>
            Synchronizing policy versions, effective lab assignments, and decision audits.
          </p>
        </section>
      )}

      {/* Fatal Load Error */}
      {!loading && loadError && (
        <div className="schedule-error-banner schedule-error-page" role="alert">
          <AlertTriangle size={22} />
          <strong>Unable to load monitoring policies</strong>
          <p>{loadError}</p>
          <button type="button" className="policy-btn-primary" onClick={() => void loadData(false)}>
            <RefreshCw size={14} /> Retry
          </button>
        </div>
      )}

      {!loading && !loadError && (
        <>
          {/* Summary Cards */}
          <div className="policy-stats">
            <PolicyStatCard
              label="Total Policies"
              value={String(stats.totalFamilies)}
              detail={`Across ${labs.length} ${labs.length === 1 ? 'laboratory' : 'laboratories'}`}
              icon={<FileCheck size={17} />}
              tone="blue"
            />
            <PolicyStatCard
              label="Active Policies"
              value={String(stats.activeCount)}
              detail={`${stats.authoritativeLabCount} labs actively governed`}
              icon={<Check size={17} />}
              tone="green"
            />
            <PolicyStatCard
              label="Disabled / Retired"
              value={String(stats.disabledCount + stats.archivedCount)}
              detail={`${stats.disabledCount} disabled · ${stats.archivedCount} archived`}
              icon={<Pause size={17} />}
              tone="amber"
            />
            <PolicyStatCard
              label="Governed PCs"
              value={String(stats.governedWorkstations)}
              detail={`Of ${devices.length} registered workstations`}
              icon={<Activity size={17} />}
              tone="purple"
            />
            <PolicyStatCard
              label="Shutdown Windows"
              value={String(stats.windowedCount)}
              detail="OS execution flags remain disabled"
              icon={<Clock size={17} />}
              tone="red"
            />
          </div>

          {/* Search & Filters */}
          <div className="policies-controls">
            <div style={{ minWidth: 'min(200px, 100%)', flex: '1 1 200px' }}>
              <SelectControl
                ariaLabel="Filter policies by laboratory"
                value={labFilter}
                options={labSelectOptions}
                onChange={setLabFilter}
              />
            </div>

            <div style={{ minWidth: 'min(190px, 100%)', flex: '1 1 190px' }}>
              <SelectControl
                ariaLabel="Filter policies by status"
                value={statusFilter}
                options={[...STATUS_FILTER_OPTIONS]}
                onChange={(val) => setStatusFilter(val as StatusFilter)}
              />
            </div>

            <div style={{ minWidth: 'min(170px, 100%)', flex: '1 1 170px' }}>
              <SelectControl
                ariaLabel="Sort policies"
                value={sortBy}
                options={[
                  { value: 'status', label: 'Sort: Lifecycle Status' },
                  { value: 'name', label: 'Sort: Policy Name' },
                  { value: 'version', label: 'Sort: Highest Version' },
                  { value: 'governed', label: 'Sort: Most Governed PCs' },
                ]}
                onChange={(val) => setSortBy(val as 'status' | 'name' | 'version' | 'governed')}
              />
            </div>

            <div className="policy-search">
              <Search size={15} aria-hidden="true" />
              <input
                aria-label="Search policies"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search by policy name, lab, or protected workload..."
              />
            </div>

            {(labFilter !== ALL_LABS ||
              statusFilter !== 'Active & Disabled' ||
              sortBy !== 'status' ||
              search.trim() !== '') && (
              <button
                type="button"
                className="policy-btn-secondary"
                onClick={() => {
                  setLabFilter(ALL_LABS);
                  setStatusFilter('Active & Disabled');
                  setSortBy('status');
                  setSearch('');
                }}
              >
                Reset Filters
              </button>
            )}
          </div>

          {/* Policies Matrix */}
          <section className="policy-panel policy-matrix">
            <div className="policy-panel-title">
              <div>
                <h2>Configured Monitoring Policies</h2>
                <p>
                  Deterministic versioned rule sets governing workstation state transitions and
                  shutdown eligibility
                </p>
              </div>
              <span className="policy-badge policy-badge--authoritative">
                {filteredFamilies.length} shown
              </span>
            </div>

            {filteredFamilies.length === 0 ? (
              <div className="policy-empty-state">
                <SlidersHorizontal size={26} />
                <strong>
                  {policyFamilies.length === 0
                    ? 'No monitoring policies configured yet'
                    : 'No policies match the current filters'}
                </strong>
                <p>
                  {policyFamilies.length === 0
                    ? 'Create a monitoring policy to override default backend thresholds for a laboratory.'
                    : 'Adjust your laboratory, lifecycle status, or search filter to inspect configured policies.'}
                </p>
                {policyFamilies.length === 0 && canManage && labs.length > 0 && (
                  <button
                    type="button"
                    className="policy-btn-primary"
                    onClick={() => setEditorTarget({ initialLabId: labs[0].lab_id })}
                  >
                    <Plus size={14} /> Create First Policy
                  </button>
                )}
              </div>
            ) : (
              <div className="policy-table-wrap">
                <table className="policy-table">
                  <thead>
                    <tr>
                      <th>Policy &amp; Version</th>
                      <th>Laboratory Scope</th>
                      <th>Thresholds &amp; Grace</th>
                      <th>Shutdown Window</th>
                      <th>Safety Rules</th>
                      <th>Status</th>
                      <th>Last Updated</th>
                      <th style={{ textAlign: 'right' }}>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredFamilies.map((family) => {
                      const p = family.latest;
                      const workloads = parseWorkloadList(p.protected_workloads);
                      const rApps = parseWorkloadList(p.restricted_applications ?? '');
                      const rDomains = parseWorkloadList(p.restricted_domains ?? '');
                      const isArchived = family.derivedStatus === 'ARCHIVED';
                      return (
                        <tr
                          key={family.key}
                          onClick={() => setSelectedFamilyKey(family.key)}
                        >
                          <td>
                            <strong>
                              {family.policyName}{' '}
                              <span style={{ color: '#4338E8', fontWeight: 700 }}>v{p.version}</span>
                            </strong>
                            <small>{p.policy_id.slice(0, 8)}…</small>
                          </td>
                          <td>
                            <strong style={{ color: '#172033' }}>{family.labName}</strong>
                            <small style={{ color: '#64748B' }}>
                              {family.governedDevices.length} governed · {family.labDeviceCount} PCs
                            </small>
                          </td>
                          <td>
                            <div>
                              Idle: <strong style={{ color: '#172033' }}>{formatDurationSeconds(p.idle_threshold_seconds)}</strong>
                            </div>
                            <div style={{ color: '#64748B', marginTop: 3 }}>
                              Warning: {formatDurationSeconds(p.warning_duration_seconds)}
                            </div>
                          </td>
                          <td>
                            {p.allowed_shutdown_start && p.allowed_shutdown_end ? (
                              <span>
                                {formatTime(p.allowed_shutdown_start)} –{' '}
                                {formatTime(p.allowed_shutdown_end)} UTC
                              </span>
                            ) : (
                              <span style={{ color: '#64748B' }}>Unrestricted</span>
                            )}
                          </td>
                          <td>
                            <div>
                              {p.presence_required ? 'Presence Required' : 'Presence Optional'}
                              {p.minimum_confidence != null
                                ? ` · Conf ≥ ${Math.round(p.minimum_confidence * 100)}%`
                                : ''}
                            </div>
                            <div className="policy-chip-row">
                              {workloads.length > 0 ? (
                                workloads.slice(0, 3).map((proc) => (
                                  <span className="policy-chip" key={proc}>
                                    {proc}
                                  </span>
                                ))
                              ) : (
                                <span style={{ color: '#64748B', fontSize: 10 }}>
                                  Built-in defaults
                                </span>
                              )}
                              {workloads.length > 3 && (
                                <span className="policy-chip">+{workloads.length - 3}</span>
                              )}
                            </div>
                            {(rApps.length > 0 || rDomains.length > 0 || p.enforce_restrictions) && (
                              <div style={{ color: '#64748B', fontSize: 11, marginTop: 4 }}>
                                {p.enforce_restrictions
                                  ? family.governedDevices.length > 0
                                    ? 'Configured + Observed Rules'
                                    : 'Configured (Unconfirmed)'
                                  : 'Alert / Audit Only'}
                                : {rApps.length} app{rApps.length === 1 ? '' : 's'} · {rDomains.length} site{rDomains.length === 1 ? '' : 's'}
                              </div>
                            )}
                          </td>
                          <td>
                            {(() => {
                              const labExceptions = family.labId ? (activeExceptionsByLab[family.labId] ?? 0) : 0;
                              const compliance = getComplianceSummary(family, labExceptions);
                              return (
                                <div style={{ display: 'flex', flexDirection: 'column', gap: 5, alignItems: 'flex-start' }}>
                                  <StatusBadge status={family.derivedStatus} />
                                  {family.isAuthoritativeForLab && (
                                    <span className="policy-badge policy-badge--authoritative">
                                      Active for Lab
                                    </span>
                                  )}
                                  <span
                                    className={compliance.badgeClass}
                                    title={compliance.detail}
                                  >
                                    {compliance.label}
                                  </span>
                                  {labExceptions > 0 && (
                                    <span className="policy-badge policy-badge--scheduled">
                                      {labExceptions} Approved Exception{labExceptions === 1 ? '' : 's'}
                                    </span>
                                  )}
                                </div>
                              );
                            })()}
                          </td>
                          <td>
                            <div>{formatDateTime(family.lastUpdatedAt)}</div>
                            <small style={{ color: '#64748B' }}>{family.lastUpdatedBy}</small>
                          </td>
                          <td onClick={(e) => e.stopPropagation()} style={{ textAlign: 'right' }}>
                            <div className="policy-row-actions">
                              <button
                                type="button"
                                className="policy-action-btn"
                                aria-label={`Inspect ${family.policyName}`}
                                onClick={() => setSelectedFamilyKey(family.key)}
                              >
                                <Eye size={12} /> Inspect
                              </button>
                              {canManage && !isArchived && (
                                <>
                                  <button
                                    type="button"
                                    className="policy-action-btn"
                                    aria-label={`Edit ${family.policyName}`}
                                    onClick={() => {
                                      setOpError(null);
                                      setEditorTarget({
                                        initialLabId: p.lab_id ?? '',
                                        existing: p,
                                      });
                                    }}
                                  >
                                    <Edit3 size={12} /> Edit
                                  </button>
                                  <button
                                    type="button"
                                    className="policy-action-btn"
                                    aria-label={`${p.enabled ? 'Disable' : 'Enable'} ${family.policyName}`}
                                    onClick={() => {
                                      setActionError(null);
                                      setConfirmAction({
                                        kind: 'toggle',
                                        family,
                                        targetEnabled: !p.enabled,
                                      });
                                    }}
                                  >
                                    {p.enabled ? <Pause size={12} /> : <Play size={12} />}
                                    {p.enabled ? 'Disable' : 'Enable'}
                                  </button>
                                  <button
                                    type="button"
                                    className="policy-action-btn policy-action-btn--danger"
                                    aria-label={`Archive ${family.policyName}`}
                                    onClick={() => {
                                      setActionError(null);
                                      setConfirmAction({ kind: 'archive', family });
                                    }}
                                  >
                                    <Archive size={12} /> Archive
                                  </button>
                                </>
                              )}
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {/* Effective Policy By Laboratory */}
          <section className="policy-panel" style={{ marginTop: 16 }}>
            <div className="policy-panel-title">
              <div>
                <h2>Effective Policy by Laboratory</h2>
                <p>
                  Live policy resolved by the backend decision engine for each authorized
                  laboratory
                </p>
              </div>
              <ShieldCheck size={18} style={{ color: '#16A34A' }} />
            </div>

            {labs.length === 0 ? (
              <p style={{ color: '#64748B', fontSize: 12, margin: 0 }}>
                No active laboratories assigned to this account.
              </p>
            ) : (
              <div className="schedule-policy-grid">
                {labs.map((lab) => {
                  const active = authoritativeByLab[lab.lab_id];
                  return (
                    <div className="schedule-policy-card" key={lab.lab_id}>
                      <div className="schedule-policy-card-head">
                        <div>
                          <strong>{lab.name}</strong>
                          <small>
                            {lab.total_devices} workstation{lab.total_devices === 1 ? '' : 's'} ·{' '}
                            {lab.online_devices} online
                          </small>
                        </div>
                        {active ? (
                          <span className="policy-badge policy-badge--active">
                            v{active.version} Active
                          </span>
                        ) : (
                          <span className="policy-badge policy-badge--disabled">
                            Default Engine Rules
                          </span>
                        )}
                      </div>

                      {active ? (
                        <div className="schedule-policy-meta">
                          <span>
                            Governing Policy: <strong>{active.policy_name}</strong>
                          </span>
                          <span>
                            Idle: <strong>{active.idle_threshold_seconds}s</strong> · Warning:{' '}
                            <strong>{active.warning_duration_seconds}s</strong>
                          </span>
                          <span>
                            Window:{' '}
                            <strong>
                              {active.allowed_shutdown_start && active.allowed_shutdown_end
                                ? `${formatTime(active.allowed_shutdown_start)}–${formatTime(active.allowed_shutdown_end)} UTC`
                                : 'Unrestricted'}
                            </strong>
                          </span>
                          {(activeExceptionsByLab[lab.lab_id] ?? 0) > 0 && (
                            <span style={{ color: '#3730A3' }}>
                              Approved Exceptions:{' '}
                              <strong>{activeExceptionsByLab[lab.lab_id]} keep-on override(s) active</strong>
                            </span>
                          )}
                        </div>
                      ) : (
                        <div className="schedule-policy-meta">
                          <span>
                            Using built-in engine defaults (1800s idle threshold, LD2410C presence
                            required, default protected workloads).
                          </span>
                        </div>
                      )}

                      {canManage && (
                        <div className="schedule-policy-actions">
                          <button
                            type="button"
                            className="schedule-policy-btn"
                            onClick={() => {
                              setOpError(null);
                              setEditorTarget({
                                initialLabId: lab.lab_id,
                                existing: active ?? undefined,
                              });
                            }}
                          >
                            <SlidersHorizontal size={13} />
                            {active ? `Revise Active (${lab.name})` : `Configure Policy (${lab.name})`}
                          </button>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          {/* Lower Grid: Safety Guardrails & Policy Audit Trail */}
          <div className="policies-two-column" style={{ marginTop: 16 }}>
            <section className="policy-panel guardrails">
              <div className="policy-panel-title">
                <div>
                  <h2>Deterministic Engine Guardrails</h2>
                  <p>Authoritative safety invariants enforced regardless of policy configuration</p>
                </div>
                <ShieldAlert size={18} style={{ color: '#2563EB' }} />
              </div>
              <div>
                <span>
                  <Check size={15} /> Active Keep-On Overrides always override automated shutdown
                  candidates (`ADMIN_OVERRIDE`)
                </span>
                <span>
                  <Check size={15} /> Protected Workloads (`python.exe`, `matlab.exe`, etc.) preserve
                  `BACKGROUND_WORK`
                </span>
                <span>
                  <Check size={15} /> Multiple fresh signals required: low CPU &lt;20%, low disk
                  &lt;20%, and extended idle
                </span>
                <span>
                  <Check size={15} /> Fixed telemetry resource alerts trigger at ≥90% CPU or ≥90%
                  RAM utilization
                </span>
                <span>
                  <Check size={15} /> OS shutdown execution remains disabled
                  (`SMARTLAB_SHUTDOWN_ENABLED=false`)
                </span>
                <span>
                  <Check size={15} /> Every policy creation, revision, status toggle, and archive
                  emits an audit event
                </span>
              </div>
            </section>

            <section className="policy-panel">
              <div className="policy-panel-title">
                <div>
                  <h2>Policy Authorization Audit Events</h2>
                  <p>Real backend audit trail for policy mutations and access checks</p>
                </div>
                <History size={18} style={{ color: '#4338E8' }} />
              </div>

              {auditEvents.length === 0 ? (
                <p style={{ color: '#64748B', fontSize: 12, margin: 0 }}>
                  No policy authorization events recorded yet.
                </p>
              ) : (
                <div style={{ maxHeight: 320, overflowY: 'auto' }}>
                  {auditEvents.slice(0, 20).map((ev) => {
                    const matchedPolicy = policyNameLookup[ev.resource_id];
                    const labName = labById[ev.resource_lab_id]?.name || ev.resource_lab_id;
                    return (
                      <div className="policy-activity-row" key={ev.event_id}>
                        <span className="activity-time">
                          {new Date(ev.recorded_at).toLocaleTimeString([], {
                            hour: '2-digit',
                            minute: '2-digit',
                          })}
                        </span>
                        <span
                          className="activity-marker"
                          style={{
                            background: ev.result === 'DENIED' ? '#DC2626' : '#16A34A',
                          }}
                        />
                        <div style={{ display: 'flex', justifyContent: 'space-between', gap: 10 }}>
                          <div>
                            <strong>
                              {formatAuditActionLabel(ev.resource_type, ev.result)} ·{' '}
                              {matchedPolicy
                                ? `${matchedPolicy.policy_name} (v${matchedPolicy.version})`
                                : ev.resource_id.slice(0, 18)}
                            </strong>
                            <small>
                              {ev.admin_username || ev.admin_id} · {labName} ·{' '}
                              {formatDateTime(ev.recorded_at)}
                            </small>
                          </div>
                          <span
                            className={`policy-badge ${
                              ev.result === 'DENIED'
                                ? 'policy-badge--archived'
                                : 'policy-badge--active'
                            }`}
                            style={{ alignSelf: 'center' }}
                          >
                            {ev.result}
                          </span>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </section>
          </div>
        </>
      )}

      {selectedFamily && (
        <PolicyDetailDrawer
          family={selectedFamily}
          canManage={canManage}
          onRevise={(policy) => {
            setSelectedFamilyKey(null);
            setOpError(null);
            setEditorTarget({ initialLabId: policy.lab_id ?? '', existing: policy });
          }}
          onRequestToggle={(family, targetEnabled) => {
            setActionError(null);
            setConfirmAction({ kind: 'toggle', family, targetEnabled });
          }}
          onRequestArchive={(family) => {
            setActionError(null);
            setConfirmAction({ kind: 'archive', family });
          }}
          onClose={() => setSelectedFamilyKey(null)}
        />
      )}

      {editorTarget && canManage && (
        <PolicyEditorModal
          labs={labs}
          initialLabId={editorTarget.initialLabId}
          existing={editorTarget.existing}
          onSave={handleSavePolicy}
          onClose={() => setEditorTarget(null)}
        />
      )}

      {confirmAction && canManage && (
        <ConfirmPolicyActionModal
          action={confirmAction}
          busy={actionBusy}
          error={actionError}
          onConfirm={handleConfirmLifecycleAction}
          onClose={() => !actionBusy && setConfirmAction(null)}
        />
      )}
    </div>
  );
}
