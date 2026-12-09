import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertTriangle,
  BookOpen,
  Check,
  ChevronDown,
  Edit3,
  ExternalLink,
  Info,
  Layers,
  Loader2,
  Plus,
  RefreshCw,
  ShieldAlert,
  Trash2,
  X,
} from 'lucide-react';
import { ApiClient } from '../services/api';
import {
  canListSchedules,
  canManageSchedules,
  canSelectLabsAndWorkstations,
} from '../utils/roles';
import { formatScheduleTime, getScheduleWorkstationIds } from '../utils/scheduleAttribution';
import type {
  ActivityReportItem,
  DashboardDevice,
  Lab,
  LabSchedule,
  LabScheduleCreate,
  ScheduleTeacher,
} from '../types/models';

type DirectoryTab = 'SUBJECTS' | 'BATCHES';
type RepeatMode = 'daily' | 'weekly' | 'date';

const WEEKDAY_OPTIONS = [
  { value: '0', label: 'Monday' },
  { value: '1', label: 'Tuesday' },
  { value: '2', label: 'Wednesday' },
  { value: '3', label: 'Thursday' },
  { value: '4', label: 'Friday' },
  { value: '5', label: 'Saturday' },
  { value: '6', label: 'Sunday' },
] as const;

interface CatalogSummary {
  key: string;
  ref: string;
  name: string;
  schedules: LabSchedule[];
  labs: string[];
  activityCount: number;
}

function toApiTime(raw: string): string {
  return raw.length === 5 ? `${raw}:00` : raw;
}

function formatTime(raw: string): string {
  return raw.length >= 5 ? raw.slice(0, 5) : raw;
}

function AssignmentModal({
  labs,
  devices,
  initial,
  defaultMode,
  onSave,
  onClose,
}: {
  labs: Lab[];
  devices: DashboardDevice[];
  initial?: LabSchedule;
  defaultMode: DirectoryTab;
  onSave: (payload: LabScheduleCreate, scheduleId?: string) => Promise<void>;
  onClose: () => void;
}) {
  const role = typeof ApiClient.getCurrentRole === 'function' ? ApiClient.getCurrentRole() : null;
  const isTeacherRole = role === 'SUBJECT_TEACHER';
  const currentAdminId = typeof ApiClient.getAdminId === 'function' ? ApiClient.getAdminId() : null;
  const initialRepeatMode: RepeatMode = initial?.schedule_date
    ? 'date'
    : initial?.weekday !== null && initial?.weekday !== undefined
      ? 'weekly'
      : 'daily';

  const [labId, setLabId] = useState(initial?.lab_id ?? (labs[0]?.lab_id ?? ''));
  const [scheduleName, setScheduleName] = useState(initial?.schedule_name ?? '');
  const [subjectRef, setSubjectRef] = useState(initial?.subject_ref ?? '');
  const [subjectName, setSubjectName] = useState(initial?.subject_name ?? '');
  const [batchRef, setBatchRef] = useState(initial?.batch_ref ?? '');
  const [batchName, setBatchName] = useState(initial?.batch_name ?? '');
  const [teacherAdminId, setTeacherAdminId] = useState(
    initial?.teacher_admin_id ?? (isTeacherRole && currentAdminId ? currentAdminId : ''),
  );
  const [teachers, setTeachers] = useState<ScheduleTeacher[]>([]);
  const [workstationIds, setWorkstationIds] = useState<string[]>(
    initial ? getScheduleWorkstationIds(initial) : [],
  );
  const [repeatMode, setRepeatMode] = useState<RepeatMode>(initialRepeatMode);
  const [weekday, setWeekday] = useState(
    initial?.weekday !== null && initial?.weekday !== undefined ? String(initial.weekday) : '0',
  );
  const [scheduleDate, setScheduleDate] = useState(initial?.schedule_date ?? '');
  const [startTime, setStartTime] = useState(
    initial ? formatTime(initial.start_time) : '09:00',
  );
  const [endTime, setEndTime] = useState(initial ? formatTime(initial.end_time) : '11:00');
  const [enabled, setEnabled] = useState(initial?.enabled ?? true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!labId || typeof ApiClient.getScheduleTeachers !== 'function') {
      setTeachers([]);
      return;
    }
    let active = true;
    void ApiClient.getScheduleTeachers(labId)
      .then((list) => {
        if (!active) return;
        const next = Array.isArray(list) ? list : [];
        setTeachers(next);
        if (isTeacherRole && !initial?.teacher_admin_id) {
          const fallbackId = currentAdminId || next[0]?.admin_id || '';
          if (fallbackId) setTeacherAdminId(fallbackId);
        }
      })
      .catch(() => {
        if (active) setTeachers([]);
      });
    return () => {
      active = false;
    };
  }, [labId, isTeacherRole, currentAdminId, initial?.teacher_admin_id]);

  const labDevices = useMemo(
    () => devices.filter((d) => d.lab_id === labId),
    [devices, labId],
  );

  const toggleWorkstation = (deviceId: string) => {
    setWorkstationIds((prev) =>
      prev.includes(deviceId) ? prev.filter((id) => id !== deviceId) : [...prev, deviceId],
    );
  };

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);

    if (!labId) {
      setError('Laboratory is required.');
      return;
    }
    if (!scheduleName.trim()) {
      setError('Practical session name is required.');
      return;
    }
    if (!subjectRef.trim() && !subjectName.trim()) {
      setError('Enter a Subject code or name.');
      return;
    }
    if (!batchRef.trim() && !batchName.trim()) {
      setError('Enter a Batch code or name.');
      return;
    }
    if (repeatMode === 'date' && !scheduleDate) {
      setError('Select a specific date for this practical.');
      return;
    }
    if (!startTime || !endTime || endTime <= startTime) {
      setError('End time must be strictly after start time.');
      return;
    }

    const payload: LabScheduleCreate = {
      lab_id: labId,
      schedule_name: scheduleName.trim(),
      description: initial?.description ?? null,
      weekday: repeatMode === 'weekly' ? Number(weekday) : null,
      schedule_date: repeatMode === 'date' ? scheduleDate : null,
      start_time: toApiTime(startTime),
      end_time: toApiTime(endTime),
      enabled,
      subject_ref: subjectRef.trim() || null,
      subject_name: subjectName.trim() || null,
      batch_ref: batchRef.trim() || null,
      batch_name: batchName.trim() || null,
      teacher_admin_id: teacherAdminId.trim() || null,
      workstation_ids: [...workstationIds].sort(),
    };

    setSaving(true);
    try {
      await onSave(payload, initial?.schedule_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to save Subject & Batch schedule.');
      setSaving(false);
    }
  };

  return (
    <div className="policy-modal-backdrop" onClick={() => !saving && onClose()}>
      <div
        className="policy-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="sb-modal-title"
        onClick={(e) => e.stopPropagation()}
      >
        <button
          type="button"
          className="policy-modal-close"
          aria-label="Close subject batch modal"
          onClick={onClose}
          disabled={saving}
        >
          <X size={16} />
        </button>

        <h2 id="sb-modal-title">
          {initial
            ? 'Edit Subject & Batch Practical'
            : `Assign Practical (${defaultMode === 'SUBJECTS' ? 'Subject' : 'Batch'})`}
        </h2>
        <p className="modal-subtitle">
          Persists Subject, Batch, Subject Teacher, and Workstation Scope directly in backend{' '}
          <code>LabScheduleContext</code>.
        </p>

        <form onSubmit={(e) => void handleSubmit(e)}>
          <div className="policy-form-section">
            <div className="policy-form-section-title">Subject &amp; Batch Assignment</div>

            <div className="schedule-form-grid">
              <div className="schedule-field">
                <label htmlFor="sb-schedule-name">Practical Session Name</label>
                <input
                  id="sb-schedule-name"
                  value={scheduleName}
                  onChange={(e) => setScheduleName(e.target.value)}
                  placeholder="e.g. OS Lab Batch A"
                  disabled={saving}
                />
              </div>

              <div className="schedule-field">
                <label htmlFor="sb-lab">Laboratory</label>
                <div className="policy-select" style={{ width: '100%' }}>
                  <select
                    id="sb-lab"
                    value={labId}
                    onChange={(e) => {
                      setLabId(e.target.value);
                      setWorkstationIds([]);
                    }}
                    disabled={saving || Boolean(initial)}
                  >
                    {labs.map((lab) => (
                      <option key={lab.lab_id} value={lab.lab_id}>
                        {lab.name}
                      </option>
                    ))}
                  </select>
                  <ChevronDown size={14} />
                </div>
              </div>

              <div className="schedule-field">
                <label htmlFor="sb-subject-ref">Subject Code / Ref</label>
                <input
                  id="sb-subject-ref"
                  value={subjectRef}
                  onChange={(e) => setSubjectRef(e.target.value)}
                  placeholder="e.g. CS-301"
                  disabled={saving}
                />
              </div>

              <div className="schedule-field">
                <label htmlFor="sb-subject-name">Subject Name</label>
                <input
                  id="sb-subject-name"
                  value={subjectName}
                  onChange={(e) => setSubjectName(e.target.value)}
                  placeholder="e.g. Operating Systems"
                  disabled={saving}
                />
              </div>

              <div className="schedule-field">
                <label htmlFor="sb-batch-ref">Batch Code / Ref</label>
                <input
                  id="sb-batch-ref"
                  value={batchRef}
                  onChange={(e) => setBatchRef(e.target.value)}
                  placeholder="e.g. BATCH-A"
                  disabled={saving}
                />
              </div>

              <div className="schedule-field">
                <label htmlFor="sb-batch-name">Batch Name</label>
                <input
                  id="sb-batch-name"
                  value={batchName}
                  onChange={(e) => setBatchName(e.target.value)}
                  placeholder="e.g. CSE Semester 5 Batch A"
                  disabled={saving}
                />
              </div>

              <div className="schedule-field">
                <label htmlFor="sb-start">Start Time</label>
                <input
                  id="sb-start"
                  type="time"
                  value={startTime}
                  onChange={(e) => setStartTime(e.target.value)}
                  disabled={saving}
                />
              </div>

              <div className="schedule-field">
                <label htmlFor="sb-end">End Time</label>
                <input
                  id="sb-end"
                  type="time"
                  value={endTime}
                  onChange={(e) => setEndTime(e.target.value)}
                  disabled={saving}
                />
              </div>

              <div className="schedule-field">
                <label htmlFor="sb-cadence">Cadence</label>
                <div className="policy-select" style={{ width: '100%' }}>
                  <select
                    id="sb-cadence"
                    value={repeatMode}
                    onChange={(e) => setRepeatMode(e.target.value as RepeatMode)}
                    disabled={saving}
                  >
                    <option value="daily">Daily</option>
                    <option value="weekly">Weekly Day</option>
                    <option value="date">Specific Date</option>
                  </select>
                  <ChevronDown size={14} />
                </div>
              </div>

              {repeatMode === 'weekly' && (
                <div className="schedule-field">
                  <label htmlFor="sb-weekday">Day of Week</label>
                  <div className="policy-select" style={{ width: '100%' }}>
                    <select
                      id="sb-weekday"
                      value={weekday}
                      onChange={(e) => setWeekday(e.target.value)}
                      disabled={saving}
                    >
                      {WEEKDAY_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                    <ChevronDown size={14} />
                  </div>
                </div>
              )}

              {repeatMode === 'date' && (
                <div className="schedule-field">
                  <label htmlFor="sb-schedule-date">Specific Date</label>
                  <input
                    id="sb-schedule-date"
                    type="date"
                    value={scheduleDate}
                    onChange={(e) => setScheduleDate(e.target.value)}
                    disabled={saving}
                  />
                </div>
              )}

              <div className="schedule-field schedule-field--full">
                <label htmlFor="sb-teacher-select">Subject Teacher</label>
                <div className="policy-select" style={{ width: '100%', marginBottom: 6 }}>
                  <select
                    id="sb-teacher-select"
                    aria-label="Select Subject Teacher"
                    value={teacherAdminId}
                    onChange={(e) => setTeacherAdminId(e.target.value)}
                    disabled={saving || isTeacherRole}
                  >
                    {!isTeacherRole && <option value="">Unassigned / Enter ID below</option>}
                    {teachers.map((teacher) => (
                      <option key={teacher.admin_id} value={teacher.admin_id}>
                        {teacher.username} ({teacher.admin_id.slice(0, 8)}…)
                      </option>
                    ))}
                    {teacherAdminId && !teachers.some((t) => t.admin_id === teacherAdminId) && (
                      <option value={teacherAdminId}>Assigned ({teacherAdminId})</option>
                    )}
                  </select>
                  <ChevronDown size={14} />
                </div>
                <label htmlFor="sb-teacher-id">Subject Teacher Admin ID (Optional)</label>
                <input
                  id="sb-teacher-id"
                  value={teacherAdminId}
                  onChange={(e) => setTeacherAdminId(e.target.value)}
                  placeholder="UUID of enabled SUBJECT_TEACHER assigned to this lab"
                  disabled={saving}
                  readOnly={isTeacherRole}
                />
              </div>

              {labDevices.length > 0 && (
                <div className="schedule-field schedule-field--full">
                  <label>
                    Workstation Scope ({workstationIds.length === 0 ? 'All in Lab' : `${workstationIds.length} selected`})
                  </label>
                  <div className="policy-presets-row" style={{ marginTop: 4 }}>
                    <button
                      type="button"
                      className={`policy-preset-btn${workstationIds.length === 0 ? ' is-active' : ''}`}
                      onClick={() => setWorkstationIds([])}
                      disabled={saving}
                    >
                      All Workstations
                    </button>
                    {labDevices.map((dev) => (
                      <button
                        key={dev.device_id}
                        type="button"
                        className={`policy-preset-btn${workstationIds.includes(dev.device_id) ? ' is-active' : ''}`}
                        onClick={() => toggleWorkstation(dev.device_id)}
                        disabled={saving}
                      >
                        {dev.pc_number}
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>

            <label className="policy-checkbox-label" style={{ marginTop: 10 }}>
              <input
                type="checkbox"
                checked={enabled}
                onChange={(e) => setEnabled(e.target.checked)}
                disabled={saving}
              />
              Enable practical schedule for activity attribution
            </label>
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
              {saving ? 'Saving…' : initial ? 'Save Changes' : 'Create Practical'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

export default function SubjectsBatchesPage() {
  const role = typeof ApiClient.getCurrentRole === 'function' ? ApiClient.getCurrentRole() : null;
  const canView = canListSchedules(role);
  const canManage = canManageSchedules(role);
  const canFetchLabs = canSelectLabsAndWorkstations(role);

  const [tab, setTab] = useState<DirectoryTab>('SUBJECTS');
  const [labs, setLabs] = useState<Lab[]>([]);
  const [devices, setDevices] = useState<DashboardDevice[]>([]);
  const [schedules, setSchedules] = useState<LabSchedule[]>([]);
  const [reports, setReports] = useState<ActivityReportItem[]>([]);
  const [loading, setLoading] = useState(canView);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [modalTarget, setModalTarget] = useState<{ schedule?: LabSchedule } | null>(null);

  const loadData = useCallback(
    async (isRefresh = false) => {
      if (!canView) {
        setLoading(false);
        return;
      }
      if (isRefresh) {
        setRefreshing(true);
      } else {
        setLoading(true);
      }
      setError(null);

      try {
        let loadedLabs: Lab[] = [];
        let labIds: string[] = [];

        if (canFetchLabs) {
          const fetchedLabs = await ApiClient.getLabs();
          loadedLabs = Array.isArray(fetchedLabs) ? fetchedLabs : [];
          labIds = loadedLabs.map((l) => l.lab_id);
        } else if (typeof ApiClient.getActivityReports === 'function') {
          const rep = await ApiClient.getActivityReports({ limit: 500 });
          const repItems = Array.isArray(rep?.items) ? rep.items : [];
          setReports(repItems);
          labIds = Array.from(
            new Set(repItems.map((r) => r.lab_id).filter((id): id is string => Boolean(id))),
          );
          loadedLabs = labIds.map((id) => ({
            lab_id: id,
            name: id,
            description: null,
            total_devices: 0,
            online_devices: 0,
          }));
        }

        const [scheduleRes, deviceRes, reportRes] = await Promise.allSettled([
          Promise.allSettled(labIds.map((id) => ApiClient.getSchedules(id))),
          canFetchLabs && typeof ApiClient.getDevices === 'function'
            ? ApiClient.getDevices()
            : Promise.resolve([] as DashboardDevice[]),
          canFetchLabs && typeof ApiClient.getActivityReports === 'function'
            ? ApiClient.getActivityReports({ limit: 500 })
            : Promise.resolve(null),
        ]);

        setLabs(loadedLabs);
        if (deviceRes.status === 'fulfilled' && Array.isArray(deviceRes.value)) {
          setDevices(deviceRes.value.filter((d) => d.device_id !== 'WEB_DASHBOARD'));
        }
        if (reportRes.status === 'fulfilled' && reportRes.value && Array.isArray(reportRes.value.items)) {
          setReports(reportRes.value.items);
        }
        if (scheduleRes.status === 'fulfilled') {
          const merged: LabSchedule[] = [];
          scheduleRes.value.forEach((res) => {
            if (res.status === 'fulfilled' && Array.isArray(res.value)) merged.push(...res.value);
          });
          setSchedules(merged);
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Unable to load subjects and batches.');
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [canFetchLabs, canView],
  );

  useEffect(() => {
    void loadData(false);
  }, [loadData]);

  const labMap = useMemo(() => {
    const map: Record<string, string> = {};
    labs.forEach((l) => {
      map[l.lab_id] = l.name;
    });
    return map;
  }, [labs]);

  const subjectSummaries = useMemo<CatalogSummary[]>(() => {
    const byKey = new Map<string, CatalogSummary>();
    schedules.forEach((s) => {
      const ref = s.subject_ref ?? s.subject_code ?? '';
      const name = s.subject_name ?? '';
      if (!ref && !name) return;
      const key = ref || name;
      const entry = byKey.get(key) ?? {
        key,
        ref: ref || 'Unreferenced',
        name: name || ref,
        schedules: [],
        labs: [],
        activityCount: 0,
      };
      entry.schedules.push(s);
      if (!entry.labs.includes(s.lab_id)) entry.labs.push(s.lab_id);
      byKey.set(key, entry);
    });
    reports.forEach((r) => {
      const key = r.subject_ref || r.subject_name || '';
      if (!key) return;
      const existing = byKey.get(key);
      if (existing) {
        existing.activityCount += 1;
      } else {
        byKey.set(key, {
          key,
          ref: r.subject_ref || 'Unreferenced',
          name: r.subject_name || r.subject_ref || key,
          schedules: [],
          labs: r.lab_id ? [r.lab_id] : [],
          activityCount: 1,
        });
      }
    });
    return Array.from(byKey.values()).sort((a, b) => a.name.localeCompare(b.name));
  }, [reports, schedules]);

  const batchSummaries = useMemo<CatalogSummary[]>(() => {
    const byKey = new Map<string, CatalogSummary>();
    schedules.forEach((s) => {
      const ref = s.batch_ref ?? s.batch_id ?? '';
      const name = s.batch_name ?? '';
      if (!ref && !name) return;
      const key = ref || name;
      const entry = byKey.get(key) ?? {
        key,
        ref: ref || 'Unreferenced',
        name: name || ref,
        schedules: [],
        labs: [],
        activityCount: 0,
      };
      entry.schedules.push(s);
      if (!entry.labs.includes(s.lab_id)) entry.labs.push(s.lab_id);
      byKey.set(key, entry);
    });
    reports.forEach((r) => {
      const key = r.batch_ref || r.batch_name || '';
      if (!key) return;
      const existing = byKey.get(key);
      if (existing) {
        existing.activityCount += 1;
      } else {
        byKey.set(key, {
          key,
          ref: r.batch_ref || 'Unreferenced',
          name: r.batch_name || r.batch_ref || key,
          schedules: [],
          labs: r.lab_id ? [r.lab_id] : [],
          activityCount: 1,
        });
      }
    });
    return Array.from(byKey.values()).sort((a, b) => a.name.localeCompare(b.name));
  }, [reports, schedules]);

  const activeRows = tab === 'SUBJECTS' ? subjectSummaries : batchSummaries;

  const handleSavePractical = async (payload: LabScheduleCreate, scheduleId?: string) => {
    if (scheduleId) {
      await ApiClient.updateSchedule(scheduleId, payload);
      setNotice(`Updated practical schedule "${payload.schedule_name}".`);
    } else {
      await ApiClient.createSchedule(payload.lab_id, payload);
      setNotice(`Assigned practical schedule "${payload.schedule_name}".`);
    }
    setModalTarget(null);
    await loadData(true);
  };

  const handleDeletePractical = async (schedule: LabSchedule) => {
    if (!window.confirm(`Delete practical schedule "${schedule.schedule_name}"?`)) {
      return;
    }
    setError(null);
    try {
      await ApiClient.deleteSchedule(schedule.schedule_id);
      setNotice(`Deleted practical schedule "${schedule.schedule_name}".`);
      await loadData(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to delete practical schedule.');
    }
  };

  if (!canView) {
    return (
      <div className="policies-page">
        <div className="policies-header">
          <div>
            <div className="policy-eyebrow">
              <span /> Academic Practical Assignments
            </div>
            <h1>Subjects &amp; Batches</h1>
            <p>Manage subject and batch links for scheduled laboratory practical sessions.</p>
          </div>
        </div>
        <div className="schedule-error-banner schedule-error-page" role="alert">
          <ShieldAlert size={22} />
          <strong>Access Restricted</strong>
          <p>
            Signed-in role <b>{role ?? 'unknown'}</b> does not have permission to view subject and
            batch schedule assignments.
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
            <span /> Academic Practical Assignments
          </div>
          <h1>Subjects &amp; Batches</h1>
          <p>
            Inspect and configure Subject and Batch practical assignments persisted in laboratory
            schedules and activity attributions.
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
          {canManage && (
            <button
              type="button"
              className="policy-btn-primary"
              disabled={labs.length === 0}
              onClick={() => setModalTarget({})}
            >
              <Plus size={15} /> Assign Practical
            </button>
          )}
        </div>
      </div>

      <div className="schedule-readonly-banner" role="note">
        <Info size={16} aria-hidden="true" />
        <span>
          <strong>Backend schedule-context storage:</strong> Subjects (<code>subject_ref</code>,{' '}
          <code>subject_name</code>), Batches (<code>batch_ref</code>,{' '}
          <code>batch_name</code>), and enabled laboratory Subject Teachers (via{' '}
          <code>GET /api/v1/schedules/teachers</code>) are persisted on backend practical schedules (
          <code>LabScheduleContext</code>) and attributed onto{' '}
          <code>GET /api/v1/activity/reports</code>.{' '}
          {role === 'SUBJECT_TEACHER'
            ? 'You can create, edit, and delete your own practical schedules inside your assigned labs.'
            : 'Administrators and assigned Subject Teachers can manage practical schedules within lab scope.'}
        </span>
      </div>

      {notice && (
        <div className="policy-success-banner" role="status">
          <span>{notice}</span>
          <button type="button" onClick={() => setNotice(null)}>
            Dismiss
          </button>
        </div>
      )}

      {loading && (
        <section className="policy-panel" style={{ padding: '40px 24px', textAlign: 'center' }}>
          <Loader2
            size={28}
            className="spin"
            style={{ color: '#4338E8', margin: '0 auto 12px' }}
          />
          <div style={{ color: '#172033', fontSize: 14, fontWeight: 700 }}>
            Loading Subjects &amp; Batches…
          </div>
        </section>
      )}

      {!loading && error && (
        <div className="schedule-error-banner schedule-error-page" role="alert">
          <AlertTriangle size={22} />
          <strong>Unable to load subject and batch assignments</strong>
          <p>{error}</p>
          <button type="button" className="policy-btn-primary" onClick={() => void loadData(false)}>
            Retry
          </button>
        </div>
      )}

      {!loading && !error && (
        <>
          <div className="policy-stats policy-stats--three">
            <div className="policy-stat">
              <div>
                <span>Configured Subjects</span>
                <i>
                  <BookOpen size={15} />
                </i>
              </div>
              <strong>{subjectSummaries.length}</strong>
              <small>Distinct subject references in schedules &amp; reports</small>
            </div>
            <div className="policy-stat policy-stat--green">
              <div>
                <span>Configured Batches</span>
                <i>
                  <Layers size={15} />
                </i>
              </div>
              <strong>{batchSummaries.length}</strong>
              <small>Distinct batch references in schedules &amp; reports</small>
            </div>
            <div className="policy-stat policy-stat--purple">
              <div>
                <span>Practical Schedules</span>
                <i>
                  <BookOpen size={15} />
                </i>
              </div>
              <strong>{schedules.length}</strong>
              <small>Schedules loaded in your accessible scope</small>
            </div>
          </div>

          <div className="policies-controls" style={{ justifyContent: 'space-between', flexWrap: 'wrap' }}>
            <div style={{ display: 'flex', gap: 8 }}>
              <button
                type="button"
                className={`policy-preset-btn${tab === 'SUBJECTS' ? ' is-active' : ''}`}
                onClick={() => setTab('SUBJECTS')}
              >
                <BookOpen size={13} /> Subjects ({subjectSummaries.length})
              </button>
              <button
                type="button"
                className={`policy-preset-btn${tab === 'BATCHES' ? ' is-active' : ''}`}
                onClick={() => setTab('BATCHES')}
              >
                <Layers size={13} /> Batches ({batchSummaries.length})
              </button>
            </div>
            <Link to="/schedules?tab=timetable" className="policy-btn-secondary" style={{ textDecoration: 'none' }}>
              Open Full Schedule Builder <ExternalLink size={13} />
            </Link>
          </div>

          <section className="policy-panel">
            <div className="policy-panel-title">
              <div>
                <h2>{tab === 'SUBJECTS' ? 'Subject Assignments' : 'Batch Assignments'}</h2>
                <p>
                  Click an item&apos;s activity link to inspect authoritative records, or edit its
                  schedule mapping.
                </p>
              </div>
            </div>

            {activeRows.length === 0 ? (
              <div className="policy-empty-state">
                <strong>
                  No {tab === 'SUBJECTS' ? 'subjects' : 'batches'} assigned to schedules yet
                </strong>
                <p>
                  {canManage
                    ? 'Use "Assign Practical" above to create a scheduled session with Subject & Batch references.'
                    : 'No schedules with Subject or Batch metadata exist in your current lab scope.'}
                </p>
              </div>
            ) : (
              <div className="policy-table-wrap">
                <table className="policy-table">
                  <thead>
                    <tr>
                      <th>{tab === 'SUBJECTS' ? 'Subject' : 'Batch'}</th>
                      <th>Reference Code</th>
                      <th>Laboratories</th>
                      <th>Practical Schedules</th>
                      <th>Attributed Events</th>
                      <th style={{ textAlign: 'right' }}>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {activeRows.map((row) => {
                      const queryKey = tab === 'SUBJECTS' ? 'subject_ref' : 'batch_ref';
                      const primarySchedule = row.schedules[0];
                      return (
                        <tr key={row.key}>
                          <td>
                            <strong>{row.name}</strong>
                          </td>
                          <td>
                            <code>{row.ref}</code>
                          </td>
                          <td>
                            {row.labs.map((id) => labMap[id] ?? id).join(', ') || 'Unmapped'}
                          </td>
                          <td>
                            {row.schedules.length === 0 ? (
                              <span style={{ color: '#64748B' }}>Historical report only</span>
                            ) : (
                              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                                {row.schedules.map((s) => (
                                  <div key={s.schedule_id} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, fontSize: 11 }}>
                                    <span>
                                      <strong>{s.schedule_name}</strong> ({formatScheduleTime(s.start_time)}–
                                      {formatScheduleTime(s.end_time)})
                                    </span>
                                    {canManage && (
                                      <span style={{ display: 'inline-flex', gap: 4 }}>
                                        <button
                                          type="button"
                                          className="policy-action-btn"
                                          aria-label={`Edit ${s.schedule_name}`}
                                          onClick={() => setModalTarget({ schedule: s })}
                                        >
                                          <Edit3 size={11} />
                                        </button>
                                        <button
                                          type="button"
                                          className="policy-action-btn"
                                          aria-label={`Delete ${s.schedule_name}`}
                                          onClick={() => void handleDeletePractical(s)}
                                        >
                                          <Trash2 size={11} />
                                        </button>
                                      </span>
                                    )}
                                  </div>
                                ))}
                              </div>
                            )}
                          </td>
                          <td>{row.activityCount}</td>
                          <td style={{ textAlign: 'right' }}>
                            <div className="policy-row-actions">
                              {row.ref !== 'Unreferenced' && (
                                <Link
                                  to={`/security-activity?${queryKey}=${encodeURIComponent(row.ref)}`}
                                  className="policy-action-btn"
                                  style={{ textDecoration: 'none' }}
                                >
                                  View Activity <ExternalLink size={12} />
                                </Link>
                              )}
                              {canManage && primarySchedule && (
                                <>
                                  <button
                                    type="button"
                                    className="policy-action-btn"
                                    onClick={() => setModalTarget({ schedule: primarySchedule })}
                                  >
                                    <Edit3 size={12} /> Edit Schedule
                                  </button>
                                  <button
                                    type="button"
                                    className="policy-action-btn"
                                    onClick={() => void handleDeletePractical(primarySchedule)}
                                  >
                                    <Trash2 size={12} /> Delete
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
        </>
      )}

      {modalTarget && canManage && (
        <AssignmentModal
          labs={labs}
          devices={devices}
          initial={modalTarget.schedule}
          defaultMode={tab}
          onSave={handleSavePractical}
          onClose={() => setModalTarget(null)}
        />
      )}
    </div>
  );
}
