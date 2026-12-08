import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import {
  AlertTriangle,
  Building2,
  Calendar,
  CalendarClock,
  Check,
  ChevronDown,
  ChevronRight,
  Clock3,
  Download,
  Edit3,
  Loader2,
  MoreHorizontal,
  Pause,
  Play,
  Plus,
  Power,
  RefreshCw,
  Search,
  Send,
  ShieldCheck,
  SlidersHorizontal,
  Trash2,
  X,
  Zap,
} from 'lucide-react';
import { ApiClient } from '../services/api';
import {
  canListLabsAndDevices,
  canListSchedules,
  canManageSchedules,
} from '../utils/roles';
import {
  getScheduleBatchLabel,
  getScheduleSubjectLabel,
  getScheduleWorkstationIds,
  isScheduleForDate,
  isScheduleLiveAt,
} from '../utils/scheduleAttribution';
import type {
  AuditLogItem,
  DashboardDevice,
  Lab,
  LabSchedule,
  LabScheduleCreate,
  MonitoringPolicy,
  MonitoringPolicyCreate,
} from '../types/models';

// ---------------------------------------------------------------------------
// Types and constants
// ---------------------------------------------------------------------------

type ScheduleStatus = 'ACTIVE' | 'INACTIVE';
type RepeatMode = 'daily' | 'weekly' | 'date';

const WEEKDAY_LABELS: Record<number, string> = {
  0: 'Mon',
  1: 'Tue',
  2: 'Wed',
  3: 'Thu',
  4: 'Fri',
  5: 'Sat',
  6: 'Sun',
};

const WEEKDAY_FULL_OPTIONS = [
  { value: '0', label: 'Monday' },
  { value: '1', label: 'Tuesday' },
  { value: '2', label: 'Wednesday' },
  { value: '3', label: 'Thursday' },
  { value: '4', label: 'Friday' },
  { value: '5', label: 'Saturday' },
  { value: '6', label: 'Sunday' },
] as const;

const ALL_LABS = 'All Laboratories';
const ALL_STATUS = 'All Status';
const ALL_WINDOWS = 'All Windows';
const STATUS_OPTIONS = [ALL_STATUS, 'ACTIVE', 'INACTIVE'] as const;
const WINDOW_OPTIONS = [ALL_WINDOWS, 'Today', 'Live Now'] as const;

// ---------------------------------------------------------------------------
// Utility functions
// ---------------------------------------------------------------------------

function scheduleStatus(schedule: LabSchedule): ScheduleStatus {
  return schedule.enabled ? 'ACTIVE' : 'INACTIVE';
}

function formatTime(raw: string | null | undefined): string {
  if (!raw) return '--:--';
  return raw.length >= 5 ? raw.slice(0, 5) : raw;
}

function toApiTime(raw: string): string {
  return raw.length === 5 ? `${raw}:00` : raw;
}

function weekdayLabel(schedule: LabSchedule): string {
  if (schedule.schedule_date) return `On ${schedule.schedule_date}`;
  if (schedule.weekday !== null && schedule.weekday !== undefined) {
    return WEEKDAY_LABELS[schedule.weekday] ?? 'Custom';
  }
  return 'Daily';
}

function formatTimestamp(raw: string): string {
  const parsed = new Date(raw);
  if (Number.isNaN(parsed.getTime())) return raw;
  return parsed.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function selectPreferredLabPolicy(
  policies: MonitoringPolicy[],
): Record<string, MonitoringPolicy> {
  const bestByLab: Record<string, MonitoringPolicy> = {};
  for (const policy of policies) {
    if (!policy.lab_id) continue;
    const current = bestByLab[policy.lab_id];
    if (!current) {
      bestByLab[policy.lab_id] = policy;
      continue;
    }
    const candidateActive = policy.enabled && !policy.effective_until;
    const currentActive = current.enabled && !current.effective_until;
    if (candidateActive && !currentActive) {
      bestByLab[policy.lab_id] = policy;
    } else if (candidateActive === currentActive && policy.version > current.version) {
      bestByLab[policy.lab_id] = policy;
    }
  }
  return bestByLab;
}

function escapeCsvCell(value: unknown): string {
  const str = String(value ?? '');
  const neutralized = /^[=+\-@]/.test(str) ? `'${str}` : str;
  if (/[",\n\r]/.test(neutralized)) {
    return `"${neutralized.replace(/"/g, '""')}"`;
  }
  return neutralized;
}

function exportSchedulesCsv(
  schedules: LabSchedule[],
  labById: Record<string, Lab>,
  policyByLab: Record<string, MonitoringPolicy>,
): void {
  const header = [
    'Schedule ID',
    'Schedule Name',
    'Laboratory',
    'Subject',
    'Batch',
    'Teacher ID',
    'Workstations Covered',
    'Schedule Scope',
    'Cadence',
    'Start Time',
    'End Time',
    'Status',
    'Lab Policy',
    'Description',
  ];
  const rows = schedules.map((schedule) => {
    const lab = labById[schedule.lab_id];
    const policy = policyByLab[schedule.lab_id];
    const wsIds = getScheduleWorkstationIds(schedule);
    return [
      schedule.schedule_id,
      schedule.schedule_name,
      lab?.name ?? schedule.lab_id,
      getScheduleSubjectLabel(schedule) ?? '',
      getScheduleBatchLabel(schedule) ?? '',
      schedule.teacher_admin_id ?? '',
      wsIds.length > 0 ? wsIds.length : (lab?.total_devices ?? 0),
      wsIds.length > 0 ? `Selected (${wsIds.join('; ')})` : 'Laboratory-wide',
      weekdayLabel(schedule),
      formatTime(schedule.start_time),
      formatTime(schedule.end_time),
      scheduleStatus(schedule),
      policy ? `${policy.policy_name} (v${policy.version})` : 'None',
      schedule.description ?? '',
    ].map(escapeCsvCell).join(',');
  });
  const csv = [header.map(escapeCsvCell).join(','), ...rows].join('\n');
  if (typeof URL === 'undefined' || typeof URL.createObjectURL !== 'function') return;
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = 'smartlab-schedules.csv';
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  URL.revokeObjectURL(url);
}

// ---------------------------------------------------------------------------
// Sub-components
// ---------------------------------------------------------------------------

function SelectControl({
  id,
  ariaLabel,
  value,
  options,
  disabled,
  onChange,
}: {
  id?: string;
  ariaLabel?: string;
  value: string;
  options: Array<string | { value: string; label: string }>;
  disabled?: boolean;
  onChange: (value: string) => void;
}) {
  return (
    <div className="schedule-select">
      <select
        id={id}
        aria-label={ariaLabel}
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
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
      <ChevronDown size={14} />
    </div>
  );
}

function StatusBadge({ status }: { status: ScheduleStatus }) {
  const tone = status === 'ACTIVE' ? 'active' : 'paused';
  return (
    <span className={`schedule-status schedule-status--${tone}`}>
      <i /> {status}
    </span>
  );
}

function ErrorBanner({
  message,
  onRetry,
  onDismiss,
}: {
  message: string;
  onRetry?: () => void;
  onDismiss: () => void;
}) {
  return (
    <div className="schedule-error-banner" role="alert">
      <AlertTriangle size={16} />
      <span>{message}</span>
      {onRetry && (
        <button type="button" className="schedule-error-retry" onClick={onRetry}>
          <RefreshCw size={12} /> Retry
        </button>
      )}
      <button type="button" onClick={onDismiss} aria-label="Dismiss error">
        <X size={14} />
      </button>
    </div>
  );
}

function ScheduleStats({
  schedules,
  policyByLab,
}: {
  schedules: LabSchedule[];
  policyByLab: Record<string, MonitoringPolicy>;
}) {
  const activeCount = schedules.filter((s) => s.enabled).length;
  const labsWithShutdownWindow = Object.values(policyByLab).filter(
    (policy) => policy.enabled && policy.allowed_shutdown_start && policy.allowed_shutdown_end,
  ).length;
  const items = [
    {
      label: 'Active Schedules',
      value: activeCount,
      detail: 'Currently enforced (lab-wide)',
      icon: <CalendarClock size={18} />,
      tone: 'green',
    },
    {
      label: 'Total Schedules',
      value: schedules.length,
      detail: 'Across configured laboratories',
      icon: <Calendar size={18} />,
      tone: 'blue',
    },
    {
      label: 'Inactive Schedules',
      value: schedules.length - activeCount,
      detail: 'Paused or disabled',
      icon: <Clock3 size={18} />,
      tone: 'cyan',
    },
    {
      label: 'Shutdown Policies',
      value: labsWithShutdownWindow,
      detail: 'Labs with active shutdown windows',
      icon: <Power size={18} />,
      tone: 'amber',
    },
  ];
  return (
    <div className="schedule-stats">
      {items.map((item) => (
        <div className={`schedule-stat schedule-stat--${item.tone}`} key={item.label}>
          <div>
            <span>{item.label}</span>
            <i>{item.icon}</i>
          </div>
          <strong>{item.value}</strong>
          <small>{item.detail}</small>
        </div>
      ))}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Schedule Form (create / edit)
// ---------------------------------------------------------------------------

interface ScheduleFormProps {
  labs: Lab[];
  devices: DashboardDevice[];
  existingSchedules: LabSchedule[];
  initial?: LabSchedule;
  onSave: (payload: LabScheduleCreate, scheduleId?: string) => Promise<void>;
  onClose: () => void;
}

function ScheduleForm({
  labs,
  devices,
  existingSchedules,
  initial,
  onSave,
  onClose,
}: ScheduleFormProps) {
  const initialRepeatMode: RepeatMode = initial?.schedule_date
    ? 'date'
    : initial?.weekday !== null && initial?.weekday !== undefined
      ? 'weekly'
      : 'daily';

  const [name, setName] = useState(initial?.schedule_name ?? '');
  const [labId, setLabId] = useState(initial?.lab_id ?? (labs[0]?.lab_id ?? ''));
  const [description, setDescription] = useState(initial?.description ?? '');
  const [subjectName, setSubjectName] = useState(initial?.subject_name ?? '');
  const [subjectRef, setSubjectRef] = useState(initial?.subject_ref ?? '');
  const [batchName, setBatchName] = useState(initial?.batch_name ?? '');
  const [batchRef, setBatchRef] = useState(initial?.batch_ref ?? '');
  const [teacherAdminId, setTeacherAdminId] = useState(initial?.teacher_admin_id ?? '');
  const [workstationIds, setWorkstationIds] = useState<string[]>(
    initial ? getScheduleWorkstationIds(initial) : [],
  );
  const [repeatMode, setRepeatMode] = useState<RepeatMode>(initialRepeatMode);
  const [weekday, setWeekday] = useState<string>(
    initial?.weekday !== null && initial?.weekday !== undefined ? String(initial.weekday) : '0',
  );
  const [scheduleDate, setScheduleDate] = useState<string>(initial?.schedule_date ?? '');
  const [startTime, setStartTime] = useState(
    initial?.start_time ? formatTime(initial.start_time) : '09:00',
  );
  const [endTime, setEndTime] = useState(
    initial?.end_time ? formatTime(initial.end_time) : '17:00',
  );
  const [enabled, setEnabled] = useState(initial?.enabled ?? true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !saving) onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onClose, saving]);

  const selectedLab = labs.find((l) => l.lab_id === labId);
  const labDevices = useMemo(
    () => devices.filter((d) => d.lab_id === labId || d.lab_name === selectedLab?.name),
    [devices, labId, selectedLab?.name],
  );

  const knownSubjects = useMemo(() => {
    const seen = new Map<string, { ref: string; name: string }>();
    existingSchedules.forEach((s) => {
      if (s.subject_name || s.subject_ref) {
        const key = `${s.subject_ref ?? ''}::${s.subject_name ?? ''}`;
        seen.set(key, { ref: s.subject_ref ?? '', name: s.subject_name ?? '' });
      }
    });
    return Array.from(seen.values());
  }, [existingSchedules]);

  const knownBatches = useMemo(() => {
    const seen = new Map<string, { ref: string; name: string }>();
    existingSchedules.forEach((s) => {
      if (s.batch_name || s.batch_ref) {
        const key = `${s.batch_ref ?? ''}::${s.batch_name ?? ''}`;
        seen.set(key, { ref: s.batch_ref ?? '', name: s.batch_name ?? '' });
      }
    });
    return Array.from(seen.values());
  }, [existingSchedules]);

  const handleLabChange = (nextLabId: string) => {
    setLabId(nextLabId);
    const validIds = new Set(devices.filter((d) => d.lab_id === nextLabId).map((d) => d.device_id));
    setWorkstationIds((prev) => prev.filter((id) => validIds.has(id)));
  };

  const toggleWorkstation = (deviceId: string) => {
    setWorkstationIds((prev) =>
      prev.includes(deviceId) ? prev.filter((id) => id !== deviceId) : [...prev, deviceId],
    );
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    if (!name.trim()) {
      setError('Schedule name is required.');
      return;
    }
    if (!labId) {
      setError('Please select a laboratory.');
      return;
    }
    if (repeatMode === 'date' && !scheduleDate) {
      setError('Please select a specific schedule date.');
      return;
    }
    if (!startTime || !endTime || endTime <= startTime) {
      setError('End time must be strictly after start time.');
      return;
    }

    const payload: LabScheduleCreate = {
      lab_id: labId,
      schedule_name: name.trim(),
      description: description.trim() || null,
      weekday: repeatMode === 'weekly' ? Number(weekday) : null,
      schedule_date: repeatMode === 'date' ? scheduleDate : null,
      start_time: toApiTime(startTime),
      end_time: toApiTime(endTime),
      enabled,
    };

    const trimmedSubjectName = subjectName.trim();
    const trimmedSubjectRef = subjectRef.trim();
    const trimmedBatchName = batchName.trim();
    const trimmedBatchRef = batchRef.trim();
    const trimmedTeacher = teacherAdminId.trim();

    if (trimmedSubjectName || initial?.subject_name) {
      payload.subject_name = trimmedSubjectName || null;
    }
    if (trimmedSubjectRef || initial?.subject_ref) {
      payload.subject_ref = trimmedSubjectRef || null;
    }
    if (trimmedBatchName || initial?.batch_name) {
      payload.batch_name = trimmedBatchName || null;
    }
    if (trimmedBatchRef || initial?.batch_ref) {
      payload.batch_ref = trimmedBatchRef || null;
    }
    if (trimmedTeacher || initial?.teacher_admin_id) {
      payload.teacher_admin_id = trimmedTeacher || null;
    }
    if (workstationIds.length > 0 || (initial && getScheduleWorkstationIds(initial).length > 0)) {
      payload.workstation_ids = [...workstationIds].sort();
    }

    setSaving(true);
    try {
      await onSave(payload, initial?.schedule_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save schedule.');
      setSaving(false);
    }
  };

  return (
    <div className="schedule-modal-backdrop" onClick={() => !saving && onClose()}>
      <form
        className="schedule-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="schedule-modal-title"
        onSubmit={submit}
        onClick={(e) => e.stopPropagation()}
      >
        <button
          type="button"
          className="schedule-modal-close"
          aria-label="Close schedule modal"
          onClick={onClose}
          disabled={saving}
        >
          <X size={18} />
        </button>
        <div className="schedule-kicker">Schedule Builder</div>
        <h2 id="schedule-modal-title">{initial ? 'Edit Schedule' : 'Create Schedule'}</h2>
        <p>
          Configure laboratory practical schedule hours, optional Subject/Batch/Teacher links, and
          workstation scope.
        </p>

        <div className="schedule-form-grid">
          <div className="schedule-field">
            <label htmlFor="schedule-name">Schedule Name</label>
            <input
              id="schedule-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. Morning Practical"
              disabled={saving}
            />
          </div>

          <div className="schedule-field">
            <label htmlFor="schedule-lab">Laboratory (Lab-Wide Scope)</label>
            <SelectControl
              id="schedule-lab"
              ariaLabel="Laboratory"
              value={labId}
              options={labs.map((lab) => ({ value: lab.lab_id, label: lab.name }))}
              disabled={saving || !!initial}
              onChange={handleLabChange}
            />
            {selectedLab && (
              <span className="schedule-field-hint">
                {workstationIds.length > 0
                  ? `Scoped to ${workstationIds.length} selected workstation${workstationIds.length === 1 ? '' : 's'} in ${selectedLab.name}.`
                  : `Applies to all ${selectedLab.total_devices} workstation${selectedLab.total_devices === 1 ? '' : 's'} in ${selectedLab.name}.`}
              </span>
            )}
          </div>

          <div className="schedule-field">
            <label htmlFor="schedule-subject-name">Subject Name (Optional)</label>
            <input
              id="schedule-subject-name"
              value={subjectName}
              onChange={(e) => setSubjectName(e.target.value)}
              placeholder="e.g. Operating Systems"
              disabled={saving}
            />
          </div>

          <div className="schedule-field">
            <label htmlFor="schedule-subject-ref">Subject Code / Ref (Optional)</label>
            <input
              id="schedule-subject-ref"
              value={subjectRef}
              onChange={(e) => setSubjectRef(e.target.value)}
              placeholder="e.g. CS-301"
              disabled={saving}
            />
            {knownSubjects.length > 0 && (
              <div className="policy-presets-row" style={{ marginTop: 4 }}>
                {knownSubjects.slice(0, 4).map((subj) => (
                  <button
                    key={`${subj.ref}-${subj.name}`}
                    type="button"
                    className="policy-preset-btn"
                    onClick={() => {
                      if (subj.name) setSubjectName(subj.name);
                      if (subj.ref) setSubjectRef(subj.ref);
                    }}
                  >
                    {subj.ref || subj.name}
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="schedule-field">
            <label htmlFor="schedule-batch-name">Batch Name (Optional)</label>
            <input
              id="schedule-batch-name"
              value={batchName}
              onChange={(e) => setBatchName(e.target.value)}
              placeholder="e.g. CSE Batch A"
              disabled={saving}
            />
          </div>

          <div className="schedule-field">
            <label htmlFor="schedule-batch-ref">Batch Code / Ref (Optional)</label>
            <input
              id="schedule-batch-ref"
              value={batchRef}
              onChange={(e) => setBatchRef(e.target.value)}
              placeholder="e.g. BATCH-A"
              disabled={saving}
            />
            {knownBatches.length > 0 && (
              <div className="policy-presets-row" style={{ marginTop: 4 }}>
                {knownBatches.slice(0, 4).map((batch) => (
                  <button
                    key={`${batch.ref}-${batch.name}`}
                    type="button"
                    className="policy-preset-btn"
                    onClick={() => {
                      if (batch.name) setBatchName(batch.name);
                      if (batch.ref) setBatchRef(batch.ref);
                    }}
                  >
                    {batch.ref || batch.name}
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="schedule-field">
            <label htmlFor="schedule-teacher-id">Teacher Admin ID (Optional)</label>
            <input
              id="schedule-teacher-id"
              value={teacherAdminId}
              onChange={(e) => setTeacherAdminId(e.target.value)}
              placeholder="SUBJECT_TEACHER admin ID"
              disabled={saving}
            />
            <span className="schedule-field-hint">
              Backend requires an enabled Subject Teacher assigned to this lab.
            </span>
          </div>

          <div className="schedule-field">
            <label htmlFor="schedule-cadence">Cadence</label>
            <SelectControl
              id="schedule-cadence"
              ariaLabel="Schedule Cadence"
              value={repeatMode}
              options={[
                { value: 'daily', label: 'Daily' },
                { value: 'weekly', label: 'Weekly Day' },
                { value: 'date', label: 'Specific Date' },
              ]}
              disabled={saving}
              onChange={(val) => setRepeatMode(val as RepeatMode)}
            />
          </div>

          {repeatMode === 'weekly' && (
            <div className="schedule-field">
              <label htmlFor="schedule-weekday">Day of Week</label>
              <SelectControl
                id="schedule-weekday"
                ariaLabel="Day of Week"
                value={weekday}
                options={[...WEEKDAY_FULL_OPTIONS]}
                disabled={saving}
                onChange={setWeekday}
              />
            </div>
          )}

          {repeatMode === 'date' && (
            <div className="schedule-field">
              <label htmlFor="schedule-date">Specific Date</label>
              <input
                id="schedule-date"
                type="date"
                value={scheduleDate}
                onChange={(e) => setScheduleDate(e.target.value)}
                disabled={saving}
              />
            </div>
          )}

          {repeatMode === 'daily' && (
            <div className="schedule-field">
              <label>Schedule Applicability</label>
              <div className="schedule-inline-note">Runs every day across this laboratory</div>
            </div>
          )}

          <div className="schedule-field">
            <label htmlFor="schedule-start-time">Start Time</label>
            <input
              id="schedule-start-time"
              type="time"
              value={startTime}
              onChange={(e) => setStartTime(e.target.value)}
              disabled={saving}
            />
          </div>

          <div className="schedule-field">
            <label htmlFor="schedule-end-time">End Time</label>
            <input
              id="schedule-end-time"
              type="time"
              value={endTime}
              onChange={(e) => setEndTime(e.target.value)}
              disabled={saving}
            />
          </div>

          <div className="schedule-field schedule-field--full">
            <label htmlFor="schedule-description">Description</label>
            <input
              id="schedule-description"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Optional description"
              disabled={saving}
            />
          </div>

          {labDevices.length > 0 && (
            <div className="schedule-field schedule-field--full">
              <label>Optional Workstation Scope ({workstationIds.length === 0 ? 'All workstations in lab' : `${workstationIds.length} selected`})</label>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginTop: 4 }}>
                <button
                  type="button"
                  className={`policy-preset-btn${workstationIds.length === 0 ? ' is-active' : ''}`}
                  onClick={() => setWorkstationIds([])}
                  disabled={saving}
                >
                  All Workstations (Lab-wide)
                </button>
                {labDevices.map((dev) => {
                  const selected = workstationIds.includes(dev.device_id);
                  return (
                    <button
                      key={dev.device_id}
                      type="button"
                      className={`policy-preset-btn${selected ? ' is-active' : ''}`}
                      onClick={() => toggleWorkstation(dev.device_id)}
                      disabled={saving}
                    >
                      {dev.pc_number}
                    </button>
                  );
                })}
              </div>
            </div>
          )}
        </div>

        <div className="schedule-form-safety">
          <span>
            <ShieldCheck size={15} /> Enable Schedule
            <button
              type="button"
              role="switch"
              aria-checked={enabled}
              aria-label="Enable schedule"
              className={enabled ? 'toggle-on' : 'toggle-off'}
              onClick={() => setEnabled((v) => !v)}
              disabled={saving}
            >
              <i />
            </button>
          </span>
          <small>Persisted to the backend database and evaluated by agents in this laboratory.</small>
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
            {saving ? 'Saving…' : initial ? 'Save Changes' : 'Create Schedule'}
          </button>
        </div>
      </form>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Monitoring Policy Form (create / revise)
// ---------------------------------------------------------------------------

interface PolicyFormProps {
  labs: Lab[];
  initialLabId: string;
  existingPolicy?: MonitoringPolicy;
  onSave: (payload: MonitoringPolicyCreate, existingPolicyId?: string) => Promise<void>;
  onClose: () => void;
}

function PolicyForm({
  labs,
  initialLabId,
  existingPolicy,
  onSave,
  onClose,
}: PolicyFormProps) {
  const [labId, setLabId] = useState(existingPolicy?.lab_id ?? initialLabId);
  const [policyName, setPolicyName] = useState(
    existingPolicy?.policy_name ?? `${labs.find((l) => l.lab_id === initialLabId)?.name ?? initialLabId} Policy`,
  );
  const [idleSeconds, setIdleSeconds] = useState(
    String(existingPolicy?.idle_threshold_seconds ?? 1800),
  );
  const [warningSeconds, setWarningSeconds] = useState(
    String(existingPolicy?.warning_duration_seconds ?? 120),
  );
  const [restrictWindow, setRestrictWindow] = useState(
    Boolean(existingPolicy?.allowed_shutdown_start && existingPolicy?.allowed_shutdown_end),
  );
  const [shutdownStart, setShutdownStart] = useState(
    existingPolicy?.allowed_shutdown_start
      ? formatTime(existingPolicy.allowed_shutdown_start)
      : '20:00',
  );
  const [shutdownEnd, setShutdownEnd] = useState(
    existingPolicy?.allowed_shutdown_end
      ? formatTime(existingPolicy.allowed_shutdown_end)
      : '06:00',
  );
  const [workloads, setWorkloads] = useState(existingPolicy?.protected_workloads ?? '');
  const [presenceRequired, setPresenceRequired] = useState(
    existingPolicy?.presence_required ?? true,
  );
  const [enabled, setEnabled] = useState(existingPolicy?.enabled ?? true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !saving) onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onClose, saving]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    if (!labId) {
      setError('Please select a laboratory.');
      return;
    }
    if (!policyName.trim()) {
      setError('Policy name is required.');
      return;
    }
    const parsedIdle = Number(idleSeconds);
    if (!Number.isInteger(parsedIdle) || parsedIdle < 1) {
      setError('Idle threshold must be a positive whole number of seconds.');
      return;
    }
    const parsedWarning = Number(warningSeconds);
    if (!Number.isInteger(parsedWarning) || parsedWarning < 0) {
      setError('Warning duration must be 0 or greater.');
      return;
    }
    if (restrictWindow && (!shutdownStart || !shutdownEnd)) {
      setError('Both allowed shutdown start and end times are required when enabled.');
      return;
    }

    const workloadList = workloads
      .split(',')
      .map((item) => item.trim())
      .filter(Boolean);

    const payload: MonitoringPolicyCreate = {
      lab_id: labId,
      policy_name: policyName.trim(),
      effective_from: new Date().toISOString(),
      idle_threshold_seconds: parsedIdle,
      warning_duration_seconds: parsedWarning,
      allowed_shutdown_start: restrictWindow ? toApiTime(shutdownStart) : null,
      allowed_shutdown_end: restrictWindow ? toApiTime(shutdownEnd) : null,
      protected_workloads: workloadList,
      presence_required: presenceRequired,
      enabled,
    };

    setSaving(true);
    try {
      await onSave(payload, existingPolicy?.policy_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save monitoring policy.');
      setSaving(false);
    }
  };

  return (
    <div className="schedule-modal-backdrop" onClick={() => !saving && onClose()}>
      <form
        className="schedule-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="policy-modal-title"
        onSubmit={submit}
        onClick={(e) => e.stopPropagation()}
      >
        <button
          type="button"
          className="schedule-modal-close"
          aria-label="Close policy modal"
          onClick={onClose}
          disabled={saving}
        >
          <X size={18} />
        </button>
        <div className="schedule-kicker">Monitoring & Shutdown Policy</div>
        <h2 id="policy-modal-title">
          {existingPolicy
            ? `Revise Policy (v${existingPolicy.version + 1})`
            : 'Configure Lab Policy'}
        </h2>
        <p>
          Create a new versioned laboratory monitoring policy. Revising preserves prior policy
          history in the backend.
        </p>

        <div className="schedule-form-grid">
          <div className="schedule-field">
            <label htmlFor="policy-lab">Laboratory</label>
            <SelectControl
              id="policy-lab"
              ariaLabel="Policy Laboratory"
              value={labId}
              options={labs.map((lab) => ({ value: lab.lab_id, label: lab.name }))}
              disabled={saving || !!existingPolicy}
              onChange={setLabId}
            />
          </div>

          <div className="schedule-field">
            <label htmlFor="policy-name">Policy Name</label>
            <input
              id="policy-name"
              value={policyName}
              onChange={(e) => setPolicyName(e.target.value)}
              disabled={saving || !!existingPolicy}
              placeholder="e.g. Lab 01 Policy"
            />
          </div>

          <div className="schedule-field">
            <label htmlFor="policy-idle-seconds">Idle Threshold (seconds)</label>
            <input
              id="policy-idle-seconds"
              type="number"
              min={1}
              value={idleSeconds}
              onChange={(e) => setIdleSeconds(e.target.value)}
              disabled={saving}
            />
          </div>

          <div className="schedule-field">
            <label htmlFor="policy-warning-seconds">Warning Duration (seconds)</label>
            <input
              id="policy-warning-seconds"
              type="number"
              min={0}
              value={warningSeconds}
              onChange={(e) => setWarningSeconds(e.target.value)}
              disabled={saving}
            />
          </div>

          <div className="schedule-field schedule-field--full">
            <label htmlFor="policy-workloads">Protected Workloads (comma-separated)</label>
            <input
              id="policy-workloads"
              value={workloads}
              onChange={(e) => setWorkloads(e.target.value)}
              placeholder="e.g. python.exe, matlab.exe"
              disabled={saving}
            />
          </div>
        </div>

        <label className="schedule-checkbox-row">
          <input
            type="checkbox"
            checked={restrictWindow}
            onChange={(e) => setRestrictWindow(e.target.checked)}
            disabled={saving}
          />
          Configure allowed shutdown window
        </label>

        {restrictWindow && (
          <div className="schedule-form-grid" style={{ marginTop: 12 }}>
            <div className="schedule-field">
              <label htmlFor="policy-shutdown-start">Allowed Shutdown Start</label>
              <input
                id="policy-shutdown-start"
                type="time"
                value={shutdownStart}
                onChange={(e) => setShutdownStart(e.target.value)}
                disabled={saving}
              />
            </div>
            <div className="schedule-field">
              <label htmlFor="policy-shutdown-end">Allowed Shutdown End</label>
              <input
                id="policy-shutdown-end"
                type="time"
                value={shutdownEnd}
                onChange={(e) => setShutdownEnd(e.target.value)}
                disabled={saving}
              />
            </div>
          </div>
        )}

        <label className="schedule-checkbox-row">
          <input
            type="checkbox"
            checked={presenceRequired}
            onChange={(e) => setPresenceRequired(e.target.checked)}
            disabled={saving}
          />
          Require absence verification before flagging idle workstations
        </label>

        <div className="schedule-form-safety">
          <span>
            <ShieldCheck size={15} /> Enable Policy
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
            Policy defines post-schedule decision criteria; workstation shutdown execution remains
            subject to agent safety execution flags.
          </small>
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
            {saving ? 'Saving…' : existingPolicy ? 'Save Revision' : 'Save Policy'}
          </button>
        </div>
      </form>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Action Menu
// ---------------------------------------------------------------------------

function ActionMenu({
  schedule,
  openUp,
  onEdit,
  onToggle,
  onDelete,
}: {
  schedule: LabSchedule;
  openUp: boolean;
  onEdit: () => void;
  onToggle: () => Promise<void>;
  onDelete: () => void;
}) {
  return (
    <div
      className={`schedule-action-menu${openUp ? ' schedule-action-menu--up' : ''}`}
      role="menu"
    >
      <button type="button" role="menuitem" onClick={onEdit}>
        <Edit3 size={14} /> Edit
      </button>
      <button type="button" role="menuitem" onClick={onToggle}>
        {schedule.enabled ? <Pause size={14} /> : <Play size={14} />}
        {schedule.enabled ? 'Disable' : 'Enable'}
      </button>
      <button type="button" role="menuitem" className="danger" onClick={onDelete}>
        <Trash2 size={14} /> Delete
      </button>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Schedule Row
// ---------------------------------------------------------------------------

function ScheduleRow({
  schedule,
  lab,
  policy,
  nowDate,
  canManage,
  openUp,
  onEdit,
  onToggle,
  onDelete,
}: {
  schedule: LabSchedule;
  lab?: Lab;
  policy?: MonitoringPolicy;
  nowDate: Date;
  canManage: boolean;
  openUp: boolean;
  onEdit: () => void;
  onToggle: () => Promise<void>;
  onDelete: () => void;
}) {
  const [open, setOpen] = useState(false);
  const cellRef = useRef<HTMLTableCellElement>(null);
  const status = scheduleStatus(schedule);
  const labName = lab?.name ?? schedule.lab_id;
  const liveNow = isScheduleLiveAt(schedule, nowDate);
  const scheduledToday = isScheduleForDate(schedule, nowDate);
  const practicalMeta = [
    getScheduleSubjectLabel(schedule),
    getScheduleBatchLabel(schedule),
    schedule.teacher_name ?? (schedule.teacher_admin_id ? `Teacher ${schedule.teacher_admin_id}` : null),
  ]
    .filter(Boolean)
    .join(' · ');
  const scopedWorkstations = getScheduleWorkstationIds(schedule);
  const deviceScopeLabel =
    scopedWorkstations.length > 0
      ? `${scopedWorkstations.length} assigned workstation${scopedWorkstations.length === 1 ? '' : 's'} (${scopedWorkstations.join(', ')})`
      : lab
        ? `Lab-wide (${lab.total_devices} workstation${lab.total_devices === 1 ? '' : 's'})`
        : 'Lab-wide scope';

  useEffect(() => {
    if (!open) return;
    const handleOutside = (event: MouseEvent) => {
      if (cellRef.current && !cellRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', handleOutside);
    window.addEventListener('keydown', handleKey);
    return () => {
      document.removeEventListener('mousedown', handleOutside);
      window.removeEventListener('keydown', handleKey);
    };
  }, [open]);

  const policySummary = policy
    ? policy.allowed_shutdown_start && policy.allowed_shutdown_end
      ? `Shutdown ${formatTime(policy.allowed_shutdown_start)}–${formatTime(policy.allowed_shutdown_end)}`
      : `${policy.idle_threshold_seconds}s idle threshold`
    : 'No lab policy configured';

  return (
    <tr>
      <td>
        <strong>{schedule.schedule_name}</strong>
        <small>
          {schedule.schedule_id.slice(0, 8)}&hellip;
          {practicalMeta ? ` · ${practicalMeta}` : ''}
        </small>
      </td>
      <td>
        <span className="schedule-lab">{labName}</span>
        <small>
          {deviceScopeLabel}
          {schedule.description ? ` · ${schedule.description}` : ''}
        </small>
      </td>
      <td>
        <span className="schedule-action">
          <i>
            <SlidersHorizontal size={13} />
          </i>
          {policy ? `${policy.policy_name} (v${policy.version})` : 'Unconfigured'}
        </span>
        <small style={{ display: 'block' }}>{policySummary}</small>
      </td>
      <td>
        {formatTime(schedule.start_time)}
        <small>to {formatTime(schedule.end_time)}</small>
      </td>
      <td>{weekdayLabel(schedule)}</td>
      <td>
        <StatusBadge status={status} />
        {liveNow ? (
          <small style={{ display: 'block', color: '#4ade80', marginTop: 4 }}>Live Now</small>
        ) : scheduledToday && schedule.enabled ? (
          <small style={{ display: 'block', color: '#7dd3fc', marginTop: 4 }}>Today</small>
        ) : null}
      </td>
      <td className="schedule-actions-cell" ref={cellRef}>
        {canManage && (
          <>
            <button
              type="button"
              className="schedule-more"
              aria-label={`Actions for ${schedule.schedule_name}`}
              aria-haspopup="menu"
              aria-expanded={open}
              onClick={() => setOpen((v) => !v)}
            >
              <MoreHorizontal size={17} />
            </button>
            {open && (
              <ActionMenu
                schedule={schedule}
                openUp={openUp}
                onEdit={() => {
                  setOpen(false);
                  onEdit();
                }}
                onToggle={async () => {
                  setOpen(false);
                  await onToggle();
                }}
                onDelete={() => {
                  setOpen(false);
                  onDelete();
                }}
              />
            )}
          </>
        )}
      </td>
    </tr>
  );
}

// ---------------------------------------------------------------------------
// Main page
// ---------------------------------------------------------------------------

export default function SchedulesPage() {
  const role = typeof ApiClient.getCurrentRole === 'function' ? ApiClient.getCurrentRole() : null;
  const canView = canListSchedules(role);
  const canManage = canManageSchedules(role);
  const canFetchLabs = canListLabsAndDevices(role);

  const [labs, setLabs] = useState<Lab[]>([]);
  const [devices, setDevices] = useState<DashboardDevice[]>([]);
  const [schedules, setSchedules] = useState<LabSchedule[]>([]);
  const [policies, setPolicies] = useState<MonitoringPolicy[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLogItem[]>([]);
  const [loading, setLoading] = useState(canView);
  const [pageError, setPageError] = useState<string | null>(null);
  const [opError, setOpError] = useState<string | null>(null);
  const [auditError, setAuditError] = useState<string | null>(null);

  const [search, setSearch] = useState('');
  const [labFilter, setLabFilter] = useState(ALL_LABS);
  const [statusFilter, setStatusFilter] = useState(ALL_STATUS);
  const [windowFilter, setWindowFilter] = useState(ALL_WINDOWS);
  const [manualLabQuery, setManualLabQuery] = useState('');
  const [modal, setModal] = useState(false);
  const [editing, setEditing] = useState<LabSchedule | undefined>();
  const [policyModalTarget, setPolicyModalTarget] = useState<{
    labId: string;
    existing?: MonitoringPolicy;
  } | null>(null);
  const [confirming, setConfirming] = useState<LabSchedule | undefined>();
  const [deleting, setDeleting] = useState(false);

  const loadData = useCallback(async () => {
    if (!canView) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setPageError(null);
    setOpError(null);
    setAuditError(null);

    try {
      let labList: Lab[] = [];
      let labIdsToQuery: string[] = [];

      if (canFetchLabs) {
        labList = await ApiClient.getLabs();
        labIdsToQuery = labList.map((lab) => lab.lab_id);
      } else if (typeof ApiClient.getActivityReports === 'function') {
        const reports = await ApiClient.getActivityReports({ limit: 500 });
        const reportItems = Array.isArray(reports?.items) ? reports.items : [];
        const uniqueLabIds = Array.from(
          new Set(
            reportItems
              .map((item) => item.lab_id)
              .filter((id): id is string => Boolean(id)),
          ),
        );
        if (manualLabQuery.trim() && !uniqueLabIds.includes(manualLabQuery.trim())) {
          uniqueLabIds.push(manualLabQuery.trim());
        }
        labIdsToQuery = uniqueLabIds;
        labList = uniqueLabIds.map((id) => ({
          lab_id: id,
          name: id,
          description: null,
          total_devices: 0,
          online_devices: 0,
        }));
      }
      setLabs(labList);

      const scheduleResults = await Promise.allSettled(
        labIdsToQuery.map((id) => ApiClient.getSchedules(id)),
      );
      const mergedSchedules: LabSchedule[] = [];
      const failedScheduleLabs: string[] = [];

      scheduleResults.forEach((result, idx) => {
        if (result.status === 'fulfilled') {
          mergedSchedules.push(...result.value);
        } else {
          failedScheduleLabs.push(labList[idx]?.name ?? labIdsToQuery[idx] ?? 'Unknown lab');
        }
      });
      setSchedules(mergedSchedules);

      const partialIssues: string[] = [];
      if (failedScheduleLabs.length > 0) {
        partialIssues.push(`schedules for ${failedScheduleLabs.join(', ')}`);
      }

      if (canFetchLabs && typeof ApiClient.getDevices === 'function') {
        try {
          const devList = await ApiClient.getDevices();
          setDevices(devList.filter((d) => d.device_id !== 'WEB_DASHBOARD'));
        } catch {
          setDevices([]);
        }
      }

      if (canFetchLabs && typeof ApiClient.getPolicies === 'function') {
        try {
          const policyList = await ApiClient.getPolicies();
          setPolicies(policyList);
        } catch (err) {
          partialIssues.push(
            `monitoring policies (${err instanceof Error ? err.message : 'request failed'})`,
          );
        }
      }

      if (canFetchLabs && typeof ApiClient.getAuditLogs === 'function') {
        try {
          const logs = await ApiClient.getAuditLogs({ limit: 8, resource_type: 'SCHEDULE' });
          setAuditLogs(logs);
        } catch (err) {
          setAuditError(err instanceof Error ? err.message : 'Unable to load recent schedule audit logs.');
        }
      }

      if (partialIssues.length > 0) {
        setOpError(`Failed to load ${partialIssues.join('; ')}.`);
      }
      setLoading(false);
    } catch (err) {
      setPageError(
        err instanceof Error ? err.message : 'Unable to load schedules. Please check your connection.',
      );
      setLoading(false);
    }
  }, [canFetchLabs, canView, manualLabQuery]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  useEffect(() => {
    if (!confirming) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !deleting) setConfirming(undefined);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [confirming, deleting]);

  const refreshAuditLogs = useCallback(async () => {
    if (typeof ApiClient.getAuditLogs !== 'function') return;
    try {
      const logs = await ApiClient.getAuditLogs({ limit: 8, resource_type: 'SCHEDULE' });
      setAuditLogs(logs);
      setAuditError(null);
    } catch (err) {
      setAuditError(err instanceof Error ? err.message : 'Unable to refresh schedule audit logs.');
    }
  }, []);

  // ---- derived data --------------------------------------------------------

  const labById = useMemo(() => {
    const map: Record<string, Lab> = {};
    labs.forEach((lab) => {
      map[lab.lab_id] = lab;
    });
    return map;
  }, [labs]);

  const labMap = useMemo(() => {
    const map: Record<string, string> = {};
    labs.forEach((l) => {
      map[l.lab_id] = l.name;
    });
    return map;
  }, [labs]);

  const policyByLab = useMemo(() => selectPreferredLabPolicy(policies), [policies]);
  const labOptions = useMemo(() => [ALL_LABS, ...labs.map((l) => l.name)], [labs]);

  const nowDate = useMemo(() => new Date(), [schedules, windowFilter]);

  const filtered = useMemo(
    () =>
      schedules.filter((s) => {
        const labName = labMap[s.lab_id] ?? s.lab_id;
        const matchSearch =
          `${s.schedule_name} ${s.description ?? ''} ${s.subject_name ?? ''} ${s.subject_ref ?? ''} ${s.batch_name ?? ''} ${s.batch_ref ?? ''} ${s.teacher_name ?? ''} ${s.teacher_admin_id ?? ''} ${labName}`
            .toLowerCase()
            .includes(search.toLowerCase());
        const matchLab = labFilter === ALL_LABS || labName === labFilter;
        const matchStatus =
          statusFilter === ALL_STATUS || (statusFilter === 'ACTIVE' ? s.enabled : !s.enabled);
        const matchWindow =
          windowFilter === ALL_WINDOWS ||
          (windowFilter === 'Today' && isScheduleForDate(s, nowDate)) ||
          (windowFilter === 'Live Now' && isScheduleLiveAt(s, nowDate));
        return matchSearch && matchLab && matchStatus && matchWindow;
      }),
    [schedules, search, labFilter, statusFilter, windowFilter, nowDate, labMap],
  );

  const hasActiveFilters =
    search !== '' ||
    labFilter !== ALL_LABS ||
    statusFilter !== ALL_STATUS ||
    windowFilter !== ALL_WINDOWS;

  // ---- CRUD handlers -------------------------------------------------------

  const handleSaveSchedule = async (payload: LabScheduleCreate, scheduleId?: string) => {
    setOpError(null);
    if (scheduleId) {
      const updated = await ApiClient.updateSchedule(scheduleId, payload);
      setSchedules((prev) => prev.map((s) => (s.schedule_id === scheduleId ? updated : s)));
    } else {
      const created = await ApiClient.createSchedule(payload.lab_id, payload);
      setSchedules((prev) => [created, ...prev]);
    }
    setModal(false);
    setEditing(undefined);
    await refreshAuditLogs();
  };

  const handleToggleSchedule = async (schedule: LabSchedule) => {
    setOpError(null);
    const payload: LabScheduleCreate = {
      lab_id: schedule.lab_id,
      schedule_name: schedule.schedule_name,
      description: schedule.description,
      weekday: schedule.weekday,
      schedule_date: schedule.schedule_date,
      start_time: schedule.start_time,
      end_time: schedule.end_time,
      enabled: !schedule.enabled,
      ...(schedule.subject_name != null ? { subject_name: schedule.subject_name } : {}),
      ...(schedule.subject_ref != null ? { subject_ref: schedule.subject_ref } : {}),
      ...(schedule.batch_name != null ? { batch_name: schedule.batch_name } : {}),
      ...(schedule.batch_ref != null ? { batch_ref: schedule.batch_ref } : {}),
      ...(schedule.teacher_admin_id != null ? { teacher_admin_id: schedule.teacher_admin_id } : {}),
      ...(getScheduleWorkstationIds(schedule).length > 0
        ? { workstation_ids: getScheduleWorkstationIds(schedule) }
        : {}),
    };
    try {
      const updated = await ApiClient.updateSchedule(schedule.schedule_id, payload);
      setSchedules((prev) =>
        prev.map((s) => (s.schedule_id === schedule.schedule_id ? updated : s)),
      );
      await refreshAuditLogs();
    } catch (err) {
      setOpError(err instanceof Error ? err.message : 'Unable to update schedule.');
    }
  };

  const handleDeleteSchedule = async () => {
    if (!confirming) return;
    setDeleting(true);
    setOpError(null);
    try {
      await ApiClient.deleteSchedule(confirming.schedule_id);
      setSchedules((prev) => prev.filter((s) => s.schedule_id !== confirming.schedule_id));
      setConfirming(undefined);
      await refreshAuditLogs();
    } catch (err) {
      setOpError(err instanceof Error ? err.message : 'Unable to delete schedule.');
      setConfirming(undefined);
    } finally {
      setDeleting(false);
    }
  };

  const handleSavePolicy = async (
    payload: MonitoringPolicyCreate,
    existingPolicyId?: string,
  ) => {
    setOpError(null);
    if (existingPolicyId) {
      await ApiClient.updatePolicy(existingPolicyId, payload);
    } else {
      await ApiClient.createPolicy(payload);
    }
    if (typeof ApiClient.getPolicies === 'function') {
      const updatedPolicies = await ApiClient.getPolicies();
      setPolicies(updatedPolicies);
    }
    setPolicyModalTarget(null);
  };

  // ---- render --------------------------------------------------------------

  if (!canView) {
    return (
      <div className="schedules-page">
        <div className="schedules-header">
          <div>
            <div className="schedule-kicker">
              <span /> Automated laboratory operations
            </div>
            <h1>Schedules</h1>
            <p>Review configured practical timetables across accessible laboratories.</p>
          </div>
        </div>
        <div className="schedule-error-banner schedule-error-page" role="alert">
          <ShieldCheck size={22} />
          <strong>Schedules Access Restricted</strong>
          <p>
            Signed-in role <b>{role ?? 'unknown'}</b> does not have permission to inspect or
            manage schedule definitions on this page. Use the Lab Assistant console to review
            today&apos;s live timetable in assigned labs.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="schedules-page">
      <div className="schedules-header">
        <div>
          <div className="schedule-kicker">
            <span /> Automated laboratory operations
          </div>
          <h1>Schedules</h1>
          <p>
            Manage laboratory-level operating hours and monitoring policies across enrolled
            workstations.
          </p>
        </div>
        <div className="schedules-header-actions">
          <span>
            <i /> {role ? `${role.replace('_', ' ')}` : 'Read-Only'}
          </span>
          {canManage && (
            <button
              type="button"
              onClick={() => {
                setOpError(null);
                setEditing(undefined);
                setModal(true);
              }}
              disabled={labs.length === 0}
            >
              <Plus size={15} /> Create Schedule
            </button>
          )}
          <button
            type="button"
            onClick={() => exportSchedulesCsv(filtered, labById, policyByLab)}
            disabled={filtered.length === 0}
          >
            <Download size={14} /> Export CSV
          </button>
        </div>
      </div>

      {!canManage && !pageError && !loading && (
        <div className="schedule-readonly-banner" role="status">
          <ShieldCheck size={16} />
          <span>
            Read-only view ({role ?? 'unprivileged role'}):{' '}
            {role === 'SUBJECT_TEACHER'
              ? 'showing your assigned practical schedules. '
              : ''}
            creating, editing, enabling/disabling, deleting schedules, and modifying monitoring
            policies require LAB_ADMIN or SUPER_ADMIN.
          </span>
        </div>
      )}

      {!canFetchLabs && canView && !loading && (
        <div className="schedule-toolbar" style={{ marginBottom: 14 }}>
          <div className="schedule-search">
            <Search size={15} />
            <input
              aria-label="Lookup schedules by laboratory ID"
              value={manualLabQuery}
              onChange={(e) => setManualLabQuery(e.target.value)}
              placeholder="Optional lab ID (if no activity events yet)…"
            />
          </div>
          <button
            type="button"
            className="schedule-toolbar-reset"
            onClick={() => void loadData()}
          >
            Load Lab Schedules
          </button>
        </div>
      )}

      {pageError ? (
        <div className="schedule-error-banner schedule-error-page" role="alert">
          <strong>Unable to load schedules</strong>
          <span>{pageError}</span>
          <button type="button" onClick={() => void loadData()}>
            Retry
          </button>
        </div>
      ) : loading ? (
        <div className="schedule-loading">
          <Loader2 size={28} className="spin" />
          <span>Loading schedules from database…</span>
        </div>
      ) : (
        <>
          <ScheduleStats schedules={schedules} policyByLab={policyByLab} />

          {opError && (
            <ErrorBanner
              message={opError}
              onRetry={() => void loadData()}
              onDismiss={() => setOpError(null)}
            />
          )}

          <section className="schedule-panel schedule-list-panel">
            <div className="schedule-panel-heading">
              <div>
                <h2>Schedule Operations</h2>
                <p>Review and manage lab-wide schedules across all assigned laboratories</p>
              </div>
              <span className="schedule-count">
                {filtered.length} {filtered.length === 1 ? 'schedule' : 'schedules'}
              </span>
            </div>

            <div className="schedule-scope-banner">
              <Building2 size={15} />
              <span>
                Schedules apply at laboratory level or to specific assigned workstations, with
                optional subject, batch, and Subject Teacher context.
              </span>
            </div>

            <div className="schedule-toolbar">
              <div className="schedule-search">
                <Search size={15} />
                <input
                  aria-label="Search schedules"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Search schedules…"
                />
              </div>
              <SelectControl
                ariaLabel="Filter by laboratory"
                value={labFilter}
                options={labOptions}
                onChange={setLabFilter}
              />
              <SelectControl
                ariaLabel="Filter by status"
                value={statusFilter}
                options={[...STATUS_OPTIONS]}
                onChange={setStatusFilter}
              />
              <SelectControl
                ariaLabel="Filter by schedule window"
                value={windowFilter}
                options={[...WINDOW_OPTIONS]}
                onChange={setWindowFilter}
              />
              {hasActiveFilters && (
                <button
                  type="button"
                  className="schedule-toolbar-reset"
                  onClick={() => {
                    setSearch('');
                    setLabFilter(ALL_LABS);
                    setStatusFilter(ALL_STATUS);
                    setWindowFilter(ALL_WINDOWS);
                  }}
                >
                  <X size={13} /> Clear Filters
                </button>
              )}
            </div>

            <div className="schedule-table-wrap">
              <table className="schedule-table">
                <thead>
                  <tr>
                    <th>Schedule Name</th>
                    <th>Lab &amp; Coverage</th>
                    <th>Monitoring Policy</th>
                    <th>Start / End Time</th>
                    <th>Days / Date</th>
                    <th>Status</th>
                    <th aria-label="Actions" />
                  </tr>
                </thead>
                <tbody>
                  {filtered.map((schedule, index) => (
                    <ScheduleRow
                      key={schedule.schedule_id}
                      schedule={schedule}
                      lab={labById[schedule.lab_id]}
                      policy={policyByLab[schedule.lab_id]}
                      nowDate={nowDate}
                      canManage={canManage}
                      openUp={index === filtered.length - 1 && filtered.length > 1}
                      onEdit={() => {
                        setOpError(null);
                        setEditing(schedule);
                        setModal(true);
                      }}
                      onToggle={() => handleToggleSchedule(schedule)}
                      onDelete={() => setConfirming(schedule)}
                    />
                  ))}
                </tbody>
              </table>
            </div>

            {filtered.length === 0 && !loading && (
              <div className="schedule-empty">
                <Calendar size={38} />
                <strong>
                  {schedules.length === 0 ? 'No schedules yet' : 'No schedules match your filters'}
                </strong>
                <span>
                  {schedules.length === 0
                    ? canManage
                      ? 'Create your first schedule using the button above.'
                      : 'No schedules are configured for your accessible laboratories.'
                    : 'Try a different laboratory, status, or search term.'}
                </span>
              </div>
            )}
          </section>

          <section className="schedule-panel schedule-policy-panel">
            <div className="schedule-panel-heading">
              <div>
                <h2>Lab Monitoring &amp; Shutdown Policies</h2>
                <p>
                  Versioned policy rules controlling idle thresholds, protected workloads, and
                  allowed shutdown windows per laboratory
                </p>
              </div>
              <SlidersHorizontal size={17} />
            </div>

            <div className="schedule-policy-grid">
              {labs.map((lab) => {
                const policy = policyByLab[lab.lab_id];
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
                      {policy ? (
                        <span
                          className={`schedule-policy-badge${
                            policy.enabled ? '' : ' schedule-policy-badge--off'
                          }`}
                        >
                          {policy.enabled ? `v${policy.version} active` : `v${policy.version} disabled`}
                        </span>
                      ) : (
                        <span className="schedule-policy-badge schedule-policy-badge--none">
                          Not configured
                        </span>
                      )}
                    </div>

                    {policy ? (
                      <div className="schedule-policy-meta">
                        <span>
                          Policy: <strong>{policy.policy_name}</strong>
                        </span>
                        <span>
                          Idle threshold: <strong>{policy.idle_threshold_seconds}s</strong> ·
                          Warning: <strong>{policy.warning_duration_seconds}s</strong>
                        </span>
                        <span>
                          Shutdown window:{' '}
                          <strong>
                            {policy.allowed_shutdown_start && policy.allowed_shutdown_end
                              ? `${formatTime(policy.allowed_shutdown_start)} – ${formatTime(policy.allowed_shutdown_end)}`
                              : 'Unrestricted / monitoring only'}
                          </strong>
                        </span>
                        <span>
                          Protected workloads:{' '}
                          <strong>{policy.protected_workloads || 'None'}</strong>
                        </span>
                      </div>
                    ) : (
                      <div className="schedule-policy-meta">
                        <span>No monitoring policy created for this laboratory yet.</span>
                      </div>
                    )}

                    {canManage && (
                      <div className="schedule-policy-actions">
                        <button
                          type="button"
                          className="schedule-policy-btn"
                          onClick={() => {
                            setOpError(null);
                            setPolicyModalTarget({ labId: lab.lab_id, existing: policy });
                          }}
                        >
                          <SlidersHorizontal size={13} />
                          {policy ? `Revise Policy (${lab.name})` : `Configure Policy (${lab.name})`}
                        </button>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </section>

          <div className="schedule-lower-grid">
            <section className="schedule-panel workflow-panel">
              <div className="schedule-panel-heading">
                <div>
                  <h2>Schedule Evaluation Flow</h2>
                  <p>How laboratory schedules and policies guide agent decisions</p>
                </div>
                <Zap size={17} />
              </div>
              <div className="workflow-line">
                <div>
                  <span>1</span>
                  <strong>Schedule Window</strong>
                  <small>Daily, weekday, or date</small>
                </div>
                <ChevronRight size={17} />
                <div>
                  <span>2</span>
                  <strong>Policy &amp; Overrides</strong>
                  <small>Workloads &amp; presence checks</small>
                </div>
                <ChevronRight size={17} />
                <div>
                  <span>3</span>
                  <strong>Audit &amp; Safety</strong>
                  <small>Advisory / gated action</small>
                </div>
              </div>
              <div className="workflow-note">
                <ShieldCheck size={15} /> Schedule changes and access checks are logged in backend
                Audit Logs.
              </div>
            </section>

            <section className="schedule-panel activity-panel">
              <div className="schedule-panel-heading">
                <div>
                  <h2>Recent Schedule Activity</h2>
                  <p>Backend authorization audit log entries for schedules</p>
                </div>
                <CalendarClock size={17} />
              </div>

              {auditError ? (
                <div className="schedule-activity-placeholder" role="alert">
                  <AlertTriangle size={20} />
                  <span>{auditError}</span>
                </div>
              ) : auditLogs.length === 0 ? (
                <div className="schedule-activity-placeholder">
                  <Send size={20} />
                  <span>No recent schedule audit events recorded yet.</span>
                </div>
              ) : (
                <div className="schedule-audit-list">
                  {auditLogs.map((entry) => (
                    <div className="schedule-activity-row" key={entry.event_id}>
                      <time>{formatTimestamp(entry.recorded_at)}</time>
                      <i />
                      <div>
                        <strong>
                          {labMap[entry.resource_lab_id] ?? entry.resource_lab_id} ·{' '}
                          {entry.resource_id.slice(0, 8)}&hellip;
                          <span
                            className={`schedule-audit-result schedule-audit-result--${
                              entry.result === 'ALLOWED' ? 'allowed' : 'denied'
                            }`}
                          >
                            {entry.result}
                          </span>
                        </strong>
                        <span>Actor: {entry.admin_username ?? entry.admin_id}</span>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>
        </>
      )}

      {modal && canManage && (
        <ScheduleForm
          labs={labs}
          devices={devices}
          existingSchedules={schedules}
          initial={editing}
          onSave={handleSaveSchedule}
          onClose={() => {
            setModal(false);
            setEditing(undefined);
          }}
        />
      )}

      {policyModalTarget && canManage && (
        <PolicyForm
          labs={labs}
          initialLabId={policyModalTarget.labId}
          existingPolicy={policyModalTarget.existing}
          onSave={handleSavePolicy}
          onClose={() => setPolicyModalTarget(null)}
        />
      )}

      {confirming && canManage && (
        <div
          className="schedule-confirm-backdrop"
          onClick={() => !deleting && setConfirming(undefined)}
        >
          <div
            className="schedule-confirm"
            role="dialog"
            aria-modal="true"
            aria-labelledby="delete-confirm-title"
            onClick={(e) => e.stopPropagation()}
          >
            <Trash2 size={21} />
            <h2 id="delete-confirm-title">Delete schedule?</h2>
            <p>
              This will permanently delete <strong>{confirming.schedule_name}</strong> from the
              database. This action cannot be undone.
            </p>
            <div>
              <button
                type="button"
                onClick={() => setConfirming(undefined)}
                disabled={deleting}
              >
                Cancel
              </button>
              <button
                type="button"
                className="danger"
                onClick={handleDeleteSchedule}
                disabled={deleting}
              >
                {deleting ? <Loader2 size={14} className="spin" /> : <Trash2 size={14} />}
                {deleting ? 'Deleting…' : 'Delete Schedule'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export type { ScheduleStatus };
