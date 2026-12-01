import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import { Calendar, CalendarClock, Check, ChevronDown, ChevronRight, Clock3, Download, Edit3, Loader2, MoreHorizontal, Pause, Play, Plus, Power, Search, Send, Settings2, ShieldCheck, Trash2, X, Zap } from 'lucide-react';
import { ApiClient } from '../services/api';
import type { Lab, LabSchedule, LabScheduleCreate } from '../types/models';

// ---------------------------------------------------------------------------
// Types and constants
// ---------------------------------------------------------------------------

type ScheduleStatus = 'ACTIVE' | 'INACTIVE';

const WEEKDAY_LABELS: Record<number, string> = { 0: 'Mon', 1: 'Tue', 2: 'Wed', 3: 'Thu', 4: 'Fri', 5: 'Sat', 6: 'Sun' };
const ALL_LABS = 'All Laboratories';
const ALL_STATUS = 'All Status';
const STATUS_OPTIONS = [ALL_STATUS, 'ACTIVE', 'INACTIVE'] as const;

// ---------------------------------------------------------------------------
// Small utility: derive a human-readable status from enabled flag
// ---------------------------------------------------------------------------
function scheduleStatus(schedule: LabSchedule): ScheduleStatus {
  return schedule.enabled ? 'ACTIVE' : 'INACTIVE';
}

function formatTime(raw: string): string {
  // raw may be "HH:MM:SS" — display as "HH:MM"
  return raw.length >= 5 ? raw.slice(0, 5) : raw;
}

function weekdayLabel(schedule: LabSchedule): string {
  if (schedule.schedule_date) return `On ${schedule.schedule_date}`;
  if (schedule.weekday !== null && schedule.weekday !== undefined) return WEEKDAY_LABELS[schedule.weekday] ?? 'Custom';
  return 'Daily';
}

// ---------------------------------------------------------------------------
// Sub-components
// ---------------------------------------------------------------------------

function SelectControl({ value, options, onChange }: { value: string; options: string[]; onChange: (value: string) => void }) {
  return (
    <label className="schedule-select">
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        {options.map((opt) => <option key={opt}>{opt}</option>)}
      </select>
      <ChevronDown size={14} />
    </label>
  );
}

function StatusBadge({ status }: { status: ScheduleStatus }) {
  const tone = status === 'ACTIVE' ? 'active' : 'paused';
  return <span className={`schedule-status schedule-status--${tone}`}><i /> {status}</span>;
}

function ErrorBanner({ message, onDismiss }: { message: string; onDismiss: () => void }) {
  return (
    <div className="schedule-error-banner" role="alert">
      <span>{message}</span>
      <button type="button" onClick={onDismiss} aria-label="Dismiss error"><X size={14} /></button>
    </div>
  );
}

function ScheduleStats({ schedules }: { schedules: LabSchedule[] }) {
  const activeCount = schedules.filter((s) => s.enabled).length;
  const shutdownCount = 0; // no dedicated "shutdown" concept without additional metadata
  const items = [
    { label: 'Active Schedules', value: activeCount, detail: 'Currently enforced', icon: <CalendarClock size={18} />, tone: 'green' },
    { label: 'Total Schedules', value: schedules.length, detail: 'Across all laboratories', icon: <Calendar size={18} />, tone: 'blue' },
    { label: 'Inactive Schedules', value: schedules.length - activeCount, detail: 'Paused or disabled', icon: <Clock3 size={18} />, tone: 'cyan' },
    { label: 'Scheduled Shutdowns', value: shutdownCount, detail: 'Energy optimization', icon: <Power size={18} />, tone: 'amber' },
  ];
  return (
    <div className="schedule-stats">
      {items.map((item) => (
        <div className={`schedule-stat schedule-stat--${item.tone}`} key={item.label}>
          <div><span>{item.label}</span><i>{item.icon}</i></div>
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
  initial?: LabSchedule;
  onSave: (payload: LabScheduleCreate, scheduleId?: string) => Promise<void>;
  onClose: () => void;
}

function ScheduleForm({ labs, initial, onSave, onClose }: ScheduleFormProps) {
  const [name, setName] = useState(initial?.schedule_name ?? '');
  const [labId, setLabId] = useState(initial?.lab_id ?? (labs[0]?.lab_id ?? ''));
  const [description, setDescription] = useState(initial?.description ?? '');
  const [weekday, setWeekday] = useState<string>(initial?.weekday !== null && initial?.weekday !== undefined ? String(initial.weekday) : 'daily');
  const [startTime, setStartTime] = useState(initial?.start_time ? formatTime(initial.start_time) : '09:00');
  const [endTime, setEndTime] = useState(initial?.end_time ? formatTime(initial.end_time) : '17:00');
  const [enabled, setEnabled] = useState(initial?.enabled ?? true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!name.trim()) { setError('Schedule name is required.'); return; }
    if (!labId) { setError('Please select a laboratory.'); return; }
    const payload: LabScheduleCreate = {
      lab_id: labId,
      schedule_name: name.trim(),
      description: description.trim() || null,
      weekday: weekday === 'daily' ? null : Number(weekday),
      schedule_date: null,
      start_time: startTime.length === 5 ? `${startTime}:00` : startTime,
      end_time: endTime.length === 5 ? `${endTime}:00` : endTime,
      enabled,
    };
    setSaving(true);
    try {
      await onSave(payload, initial?.schedule_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save schedule.');
      setSaving(false);
    }
  };

  return (
    <div className="schedule-modal-backdrop" onClick={onClose}>
      <form className="schedule-modal" onSubmit={submit} onClick={(e) => e.stopPropagation()}>
        <button type="button" className="schedule-modal-close" onClick={onClose} disabled={saving}><X size={18} /></button>
        <div className="schedule-kicker">Schedule Builder</div>
        <h2>{initial ? 'Edit Schedule' : 'Create Schedule'}</h2>
        <p>Configure an automated laboratory operation.</p>
        <div className="schedule-form-grid">
          <label>
            Schedule Name
            <input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Morning Practical" disabled={saving} />
          </label>
          <label>
            Laboratory
            <label className="schedule-select">
              <select value={labId} onChange={(e) => setLabId(e.target.value)} disabled={saving || !!initial}>
                {labs.map((lab) => <option key={lab.lab_id} value={lab.lab_id}>{lab.name}</option>)}
              </select>
              <ChevronDown size={14} />
            </label>
          </label>
          <label>
            Description
            <input value={description} onChange={(e) => setDescription(e.target.value)} placeholder="Optional description" disabled={saving} />
          </label>
          <label>
            Repeat
            <label className="schedule-select">
              <select value={weekday} onChange={(e) => setWeekday(e.target.value)} disabled={saving}>
                <option value="daily">Daily</option>
                <option value="0">Monday</option>
                <option value="1">Tuesday</option>
                <option value="2">Wednesday</option>
                <option value="3">Thursday</option>
                <option value="4">Friday</option>
                <option value="5">Saturday</option>
                <option value="6">Sunday</option>
              </select>
              <ChevronDown size={14} />
            </label>
          </label>
          <label>
            Start Time
            <input type="time" value={startTime} onChange={(e) => setStartTime(e.target.value)} disabled={saving} />
          </label>
          <label>
            End Time
            <input type="time" value={endTime} onChange={(e) => setEndTime(e.target.value)} disabled={saving} />
          </label>
        </div>
        <div className="schedule-form-safety">
          <span>
            <ShieldCheck size={15} /> Enable Schedule
            <button
              type="button"
              className={enabled ? 'toggle-on' : 'toggle-off'}
              onClick={() => setEnabled((v) => !v)}
              disabled={saving}
            >
              <i />
            </button>
          </span>
          <small>Schedule is saved to and loaded from the database.</small>
        </div>
        {error && <div className="schedule-form-error">{error}</div>}
        <div className="schedule-modal-actions">
          <button type="button" onClick={onClose} disabled={saving}>Cancel</button>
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
// Action Menu
// ---------------------------------------------------------------------------

function ActionMenu({ schedule, onEdit, onToggle, onDelete }: {
  schedule: LabSchedule;
  onEdit: () => void;
  onToggle: () => Promise<void>;
  onDelete: () => void;
}) {
  return (
    <div className="schedule-action-menu">
      <button type="button" onClick={onEdit}><Edit3 size={14} /> Edit</button>
      <button type="button" onClick={onToggle}>
        {schedule.enabled ? <Pause size={14} /> : <Play size={14} />}
        {schedule.enabled ? 'Disable' : 'Enable'}
      </button>
      <button type="button" className="danger" onClick={onDelete}><Trash2 size={14} /> Delete</button>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Schedule Row
// ---------------------------------------------------------------------------

function ScheduleRow({ schedule, labName, onEdit, onToggle, onDelete }: {
  schedule: LabSchedule;
  labName: string;
  onEdit: () => void;
  onToggle: () => Promise<void>;
  onDelete: () => void;
}) {
  const [open, setOpen] = useState(false);
  const status = scheduleStatus(schedule);
  return (
    <tr>
      <td>
        <strong>{schedule.schedule_name}</strong>
        <small>{schedule.schedule_id.slice(0, 8)}&hellip;</small>
      </td>
      <td>
        <span className="schedule-lab">{labName}</span>
        {schedule.description && <small>{schedule.description}</small>}
      </td>
      <td>
        <span className="schedule-action"><i><Play size={14} /></i>Monitoring</span>
      </td>
      <td>
        {formatTime(schedule.start_time)}
        <small>to {formatTime(schedule.end_time)}</small>
      </td>
      <td>{weekdayLabel(schedule)}</td>
      <td><StatusBadge status={status} /></td>
      <td className="schedule-actions-cell">
        <button type="button" className="schedule-more" onClick={() => setOpen((v) => !v)}>
          <MoreHorizontal size={17} />
        </button>
        {open && (
          <ActionMenu
            schedule={schedule}
            onEdit={() => { setOpen(false); onEdit(); }}
            onToggle={async () => { setOpen(false); await onToggle(); }}
            onDelete={() => { setOpen(false); onDelete(); }}
          />
        )}
      </td>
    </tr>
  );
}

// ---------------------------------------------------------------------------
// Main page
// ---------------------------------------------------------------------------

export default function SchedulesPage() {
  const [labs, setLabs] = useState<Lab[]>([]);
  const [schedules, setSchedules] = useState<LabSchedule[]>([]);
  const [loading, setLoading] = useState(true);
  const [pageError, setPageError] = useState<string | null>(null);
  const [opError, setOpError] = useState<string | null>(null);

  const [search, setSearch] = useState('');
  const [labFilter, setLabFilter] = useState(ALL_LABS);
  const [statusFilter, setStatusFilter] = useState(ALL_STATUS);
  const [modal, setModal] = useState(false);
  const [editing, setEditing] = useState<LabSchedule | undefined>();
  const [confirming, setConfirming] = useState<LabSchedule | undefined>();
  const [deleting, setDeleting] = useState(false);

  // ---- load labs + schedules -----------------------------------------------

  const loadAllSchedules = useCallback(async (labList: Lab[]) => {
    const results = await Promise.allSettled(labList.map((lab) => ApiClient.getSchedules(lab.lab_id)));
    const merged: LabSchedule[] = [];
    results.forEach((r) => {
      if (r.status === 'fulfilled') merged.push(...r.value);
    });
    return merged;
  }, []);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setPageError(null);

    ApiClient.getLabs()
      .then(async (labList) => {
        if (cancelled) return;
        setLabs(labList);
        const allSchedules = await loadAllSchedules(labList);
        if (!cancelled) {
          setSchedules(allSchedules);
          setLoading(false);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setPageError(err instanceof Error ? err.message : 'Unable to load schedules. Please check your connection.');
          setLoading(false);
        }
      });

    return () => { cancelled = true; };
  }, [loadAllSchedules]);

  // ---- derived data --------------------------------------------------------

  const labMap = useMemo(() => {
    const map: Record<string, string> = {};
    labs.forEach((l) => { map[l.lab_id] = l.name; });
    return map;
  }, [labs]);

  const labOptions = useMemo(() => [ALL_LABS, ...labs.map((l) => l.name)], [labs]);

  const filtered = useMemo(() => schedules.filter((s) => {
    const labName = labMap[s.lab_id] ?? s.lab_id;
    const matchSearch = `${s.schedule_name} ${labName}`.toLowerCase().includes(search.toLowerCase());
    const matchLab = labFilter === ALL_LABS || labName === labFilter;
    const matchStatus = statusFilter === ALL_STATUS || (statusFilter === 'ACTIVE' ? s.enabled : !s.enabled);
    return matchSearch && matchLab && matchStatus;
  }), [schedules, search, labFilter, statusFilter, labMap]);

  // ---- CRUD handlers -------------------------------------------------------

  const handleSave = async (payload: LabScheduleCreate, scheduleId?: string) => {
    if (scheduleId) {
      // UPDATE
      const updated = await ApiClient.updateSchedule(scheduleId, payload);
      setSchedules((prev) => prev.map((s) => s.schedule_id === scheduleId ? updated : s));
    } else {
      // CREATE
      const created = await ApiClient.createSchedule(payload.lab_id, payload);
      setSchedules((prev) => [created, ...prev]);
    }
    setModal(false);
    setEditing(undefined);
  };

  const handleToggle = async (schedule: LabSchedule) => {
    const payload: LabScheduleCreate = {
      lab_id: schedule.lab_id,
      schedule_name: schedule.schedule_name,
      description: schedule.description,
      weekday: schedule.weekday,
      schedule_date: schedule.schedule_date,
      start_time: schedule.start_time,
      end_time: schedule.end_time,
      enabled: !schedule.enabled,
    };
    try {
      const updated = await ApiClient.updateSchedule(schedule.schedule_id, payload);
      setSchedules((prev) => prev.map((s) => s.schedule_id === schedule.schedule_id ? updated : s));
    } catch (err) {
      setOpError(err instanceof Error ? err.message : 'Unable to update schedule.');
    }
  };

  const handleDelete = async () => {
    if (!confirming) return;
    setDeleting(true);
    try {
      await ApiClient.deleteSchedule(confirming.schedule_id);
      setSchedules((prev) => prev.filter((s) => s.schedule_id !== confirming.schedule_id));
      setConfirming(undefined);
    } catch (err) {
      setOpError(err instanceof Error ? err.message : 'Unable to delete schedule.');
      setConfirming(undefined);
    } finally {
      setDeleting(false);
    }
  };

  // ---- render --------------------------------------------------------------

  return (
    <div className="schedules-page">
      <div className="schedules-header">
        <div>
          <div className="schedule-kicker"><span /> Automated laboratory operations</div>
          <h1>Schedules</h1>
          <p>Manage automated lab schedules, operating hours, shutdown policies, and scheduled system actions.</p>
        </div>
        <div className="schedules-header-actions">
          <span><i /> System Online</span>
          <button type="button" onClick={() => { setEditing(undefined); setModal(true); }}>
            <Plus size={15} /> Create Schedule
          </button>
          <button type="button" disabled>
            <Download size={14} /> Export Schedules
          </button>
        </div>
      </div>

      {pageError ? (
        <div className="schedule-error-banner schedule-error-page" role="alert">
          <strong>Unable to load schedules</strong>
          <span>{pageError}</span>
          <button type="button" onClick={() => window.location.reload()}>Retry</button>
        </div>
      ) : loading ? (
        <div className="schedule-loading">
          <Loader2 size={28} className="spin" />
          <span>Loading schedules from database…</span>
        </div>
      ) : (
        <>
          <ScheduleStats schedules={schedules} />

          {opError && (
            <ErrorBanner message={opError} onDismiss={() => setOpError(null)} />
          )}

          <section className="schedule-panel schedule-list-panel">
            <div className="schedule-panel-heading">
              <div>
                <h2>Schedule Operations</h2>
                <p>Review and manage automated actions across all laboratories</p>
              </div>
              <span className="schedule-count">{filtered.length} schedules</span>
            </div>
            <div className="schedule-toolbar">
              <div className="schedule-search">
                <Search size={15} />
                <input
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Search schedules…"
                />
              </div>
              <SelectControl value={labFilter} options={labOptions} onChange={setLabFilter} />
              <SelectControl value={statusFilter} options={[...STATUS_OPTIONS]} onChange={setStatusFilter} />
              <button type="button"><Settings2 size={14} /> Filter</button>
            </div>
            <div className="schedule-table-wrap">
              <table className="schedule-table">
                <thead>
                  <tr>
                    <th>Schedule Name</th>
                    <th>Lab</th>
                    <th>Action</th>
                    <th>Start / End Time</th>
                    <th>Days</th>
                    <th>Status</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {filtered.map((schedule) => (
                    <ScheduleRow
                      key={schedule.schedule_id}
                      schedule={schedule}
                      labName={labMap[schedule.lab_id] ?? schedule.lab_id}
                      onEdit={() => { setEditing(schedule); setModal(true); }}
                      onToggle={() => handleToggle(schedule)}
                      onDelete={() => setConfirming(schedule)}
                    />
                  ))}
                </tbody>
              </table>
            </div>
            {filtered.length === 0 && !loading && (
              <div className="schedule-empty">
                <Calendar size={38} />
                <strong>{schedules.length === 0 ? 'No schedules yet' : 'No schedules match your filters'}</strong>
                <span>
                  {schedules.length === 0
                    ? 'Create your first schedule using the button above.'
                    : 'Try a different laboratory, status, or search term.'}
                </span>
              </div>
            )}
          </section>

          <div className="schedule-lower-grid">
            <section className="schedule-panel workflow-panel">
              <div className="schedule-panel-heading">
                <div>
                  <h2>Schedule Workflow</h2>
                  <p>How an automated action is evaluated</p>
                </div>
                <Zap size={17} />
              </div>
              <div className="workflow-line">
                <div><span>1</span><strong>Trigger</strong><small>Scheduled time reached</small></div>
                <ChevronRight size={17} />
                <div><span>2</span><strong>Validate</strong><small>Lab and policy checks</small></div>
                <ChevronRight size={17} />
                <div><span>3</span><strong>Execute</strong><small>Authorized action</small></div>
              </div>
              <div className="workflow-note">
                <ShieldCheck size={15} /> Every scheduled action is recorded in Audit Logs.
              </div>
            </section>
            <section className="schedule-panel activity-panel">
              <div className="schedule-panel-heading">
                <div>
                  <h2>Recent Schedule Activity</h2>
                  <p>Automated operations appear here as they execute</p>
                </div>
                <CalendarClock size={17} />
              </div>
              <div className="schedule-activity-placeholder">
                <Send size={20} />
                <span>Activity events will be shown here when schedules run.</span>
              </div>
            </section>
          </div>
        </>
      )}

      {modal && (
        <ScheduleForm
          labs={labs}
          initial={editing}
          onSave={handleSave}
          onClose={() => { setModal(false); setEditing(undefined); }}
        />
      )}

      {confirming && (
        <div className="schedule-confirm-backdrop">
          <div className="schedule-confirm">
            <Trash2 size={21} />
            <h2>Delete schedule?</h2>
            <p>
              This will permanently delete <strong>{confirming.schedule_name}</strong> from the database.
              This action cannot be undone.
            </p>
            <div>
              <button type="button" onClick={() => setConfirming(undefined)} disabled={deleting}>Cancel</button>
              <button type="button" className="danger" onClick={handleDelete} disabled={deleting}>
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

// ---------------------------------------------------------------------------
// Unused export kept only to satisfy any stray import references
// ---------------------------------------------------------------------------
export type { ScheduleStatus };
