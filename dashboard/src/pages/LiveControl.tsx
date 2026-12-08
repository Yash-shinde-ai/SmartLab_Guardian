import { useCallback, useState } from 'react';
import type { FormEvent } from 'react';
import { DataTable, Notice, OverviewNotice, Page, Panel, Paginator, StatusPill, timestamp, useAction, useResource } from '../components/LiveUi';
import { ApiClient } from '../services/api';
import { useOverview } from '../services/live';
import { useSession } from '../services/session';
import type { Policy, PolicyInput, Schedule, ScheduleInput } from '../types/live';

const weekdays = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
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

function list(value: string | string[] | undefined) {
  if (Array.isArray(value)) return value;
  return (value ?? '').split(',').map(item => item.trim()).filter(Boolean);
}

function canManage(role: string) {
  return role === 'SUPER_ADMIN' || role === 'LAB_ADMIN';
}

function SeverityBadge({ severity }: { severity: string }) {
  return <StatusPill status={severity} />;
}

/* ------------------------------------------------------------------ */
/* Security & activity monitoring                                     */
/* ------------------------------------------------------------------ */

export function SecurityEventsPage() {
  const { snapshot } = useOverview();
  const [filters, setFilters] = useState({ kind: '', severity: '', device_id: '', q: '' });
  const [draft, setDraft] = useState('');
  const [offset, setOffset] = useState(0);
  const limit = 20;
  const load = useCallback(
    (signal: AbortSignal) => ApiClient.securityEvents(filters, offset, limit, signal),
    [filters, offset],
  );
  const feed = useResource(load, 5000);
  const change = (key: keyof typeof filters, value: string) => { setFilters(current => ({ ...current, [key]: value })); setOffset(0); };
  return (
    <Page section="Security" title="Security Events" detail="Windows sign-ins, concurrent logins and restricted app or website use, refreshed every 5 seconds.">
      <Panel title="Filters">
        <form className="live-toolbar" onSubmit={event => { event.preventDefault(); change('q', draft.trim()); }}>
          <label>Event type<select value={filters.kind} onChange={event => change('kind', event.target.value)}>
            <option value="">All events</option>
            {Object.entries(securityKinds).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select></label>
          <label>Severity<select value={filters.severity} onChange={event => change('severity', event.target.value)}>
            <option value="">Any severity</option><option>HIGH</option><option>WARNING</option><option>INFO</option>
          </select></label>
          <label>Workstation<select value={filters.device_id} onChange={event => change('device_id', event.target.value)}>
            <option value="">All workstations</option>
            {snapshot?.devices.map(device => <option key={device.device_id} value={device.device_id}>{device.pc_number} · {device.lab_name}</option>)}
          </select></label>
          <label>Search<input type="search" value={draft} placeholder="user, app or site" onChange={event => setDraft(event.target.value)} /></label>
          <button type="submit">Search</button>
        </form>
      </Panel>
      <Panel title="Event history">
        <Notice error={feed.error} waiting={!feed.data} />
        {feed.data && (
          <>
            <DataTable
              headers={['Severity', 'Event', 'Workstation', 'Windows user', 'Action', 'Recorded']}
              empty="No security events match these filters."
              rows={feed.data.items.map(item => ({
                key: item.event_id,
                cells: [
                  <SeverityBadge severity={item.severity} />,
                  <div className="live-cell-detail"><strong>{securityKinds[item.kind] ?? item.kind}</strong><span>{item.detail}</span></div>,
                  `${item.pc_number} · ${item.lab_name}`,
                  item.windows_user ?? '—',
                  item.action_taken && item.action_taken !== 'NONE' ? item.action_taken.replace('_', ' ').toLowerCase() : 'Reported',
                  timestamp(item.recorded_at),
                ],
              }))}
            />
            <Paginator offset={feed.data.offset} limit={feed.data.limit} total={feed.data.total} onChange={setOffset} />
          </>
        )}
      </Panel>
    </Page>
  );
}

/* ------------------------------------------------------------------ */
/* Schedules                                                          */
/* ------------------------------------------------------------------ */

const emptySchedule = (lab: string): ScheduleInput => ({
  lab_id: lab, schedule_name: '', description: null, weekday: 0, schedule_date: null,
  start_time: '09:00', end_time: '10:00', enabled: true,
});

function hhmm(value: string) {
  return value.slice(0, 5);
}

export function SchedulesPage() {
  const { snapshot } = useOverview();
  const session = useSession();
  const [labChoice, setLabChoice] = useState('');
  const lab = labChoice || snapshot?.labs[0]?.lab_id || '';
  const load = useCallback((signal: AbortSignal) => lab ? ApiClient.schedules(lab, signal) : Promise.resolve([] as Schedule[]), [lab]);
  const schedules = useResource(load, 30000);
  const action = useAction(schedules.refresh);
  const [editing, setEditing] = useState<{ id?: string; data: ScheduleInput } | null>(null);
  const [oneOff, setOneOff] = useState(false);
  const manage = canManage(session.role);

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!editing) return;
    const data = { ...editing.data, lab_id: lab, weekday: oneOff ? null : editing.data.weekday, schedule_date: oneOff ? editing.data.schedule_date : null };
    if (data.end_time <= data.start_time) {
      await action.submit(() => Promise.reject(new Error('The class must end after it starts.')));
      return;
    }
    if (await action.submit(() => ApiClient.saveSchedule(data, editing.id))) setEditing(null);
  }

  const sorted = [...(schedules.data ?? [])].sort((a, b) =>
    (a.schedule_date ?? '').localeCompare(b.schedule_date ?? '') || (a.weekday ?? 9) - (b.weekday ?? 9) || a.start_time.localeCompare(b.start_time));

  return (
    <Page section="Control" title="Schedules" detail="Class timetables. Shutdown is blocked during a scheduled class, and browser pages are linked to the active class.">
      <OverviewNotice />
      {snapshot && (
        <Panel title="Laboratory">
          <div className="live-toolbar">
            <label>Laboratory<select value={lab} onChange={event => { setLabChoice(event.target.value); setEditing(null); }}>
              {!snapshot.labs.length && <option value="">No laboratories available</option>}
              {snapshot.labs.map(item => <option key={item.lab_id} value={item.lab_id}>{item.name}</option>)}
            </select></label>
            {manage && lab && <button type="button" onClick={() => { setOneOff(false); setEditing({ data: emptySchedule(lab) }); }}>Add class</button>}
          </div>
        </Panel>
      )}
      {editing && (
        <Panel title={editing.id ? 'Edit class' : 'New class'}>
          <form className="live-form" onSubmit={save}>
            <label>Class or batch name<input required maxLength={255} value={editing.data.schedule_name} onChange={event => setEditing({ ...editing, data: { ...editing.data, schedule_name: event.target.value } })} /></label>
            <label>Description<input maxLength={1000} value={editing.data.description ?? ''} onChange={event => setEditing({ ...editing, data: { ...editing.data, description: event.target.value || null } })} /></label>
            <fieldset className="live-inline">
              <legend>Repeats</legend>
              <label><input type="radio" checked={!oneOff} onChange={() => setOneOff(false)} /> Every week</label>
              <label><input type="radio" checked={oneOff} onChange={() => setOneOff(true)} /> One date only</label>
            </fieldset>
            {oneOff
              ? <label>Date<input type="date" required value={editing.data.schedule_date ?? ''} onChange={event => setEditing({ ...editing, data: { ...editing.data, schedule_date: event.target.value } })} /></label>
              : <label>Day<select value={editing.data.weekday ?? 0} onChange={event => setEditing({ ...editing, data: { ...editing.data, weekday: Number(event.target.value) } })}>
                  {weekdays.map((day, index) => <option key={day} value={index}>{day}</option>)}
                </select></label>}
            <label>Starts<input type="time" required value={hhmm(editing.data.start_time)} onChange={event => setEditing({ ...editing, data: { ...editing.data, start_time: event.target.value } })} /></label>
            <label>Ends<input type="time" required value={hhmm(editing.data.end_time)} onChange={event => setEditing({ ...editing, data: { ...editing.data, end_time: event.target.value } })} /></label>
            <label className="live-check"><input type="checkbox" checked={editing.data.enabled} onChange={event => setEditing({ ...editing, data: { ...editing.data, enabled: event.target.checked } })} /> Active</label>
            <div className="live-toolbar">
              <button type="submit" disabled={action.busy}>Save class</button>
              <button type="button" onClick={() => setEditing(null)}>Cancel</button>
            </div>
          </form>
        </Panel>
      )}
      <Panel title="Timetable">
        <Notice error={schedules.error} waiting={Boolean(lab) && !schedules.data} />
        <Notice error={action.error} />
        {schedules.data && <DataTable
          headers={['Class', 'When', 'Time', 'Status', 'Manage']}
          empty="No classes are scheduled for this laboratory."
          rows={sorted.map(item => ({
            key: item.schedule_id,
            cells: [
              <div className="live-cell-detail"><strong>{item.schedule_name}</strong><span>{item.description}</span></div>,
              item.schedule_date ? new Date(item.schedule_date + 'T00:00').toLocaleDateString() : `Every ${weekdays[item.weekday ?? 0]}`,
              `${hhmm(item.start_time)}–${hhmm(item.end_time)}`,
              <StatusPill status={item.enabled ? 'Active' : 'Paused'} />,
              manage ? <span className="live-toolbar">
                <button type="button" onClick={() => { setOneOff(Boolean(item.schedule_date)); setEditing({ id: item.schedule_id, data: { ...item } }); }}>Edit</button>
                <button type="button" disabled={action.busy} onClick={() => { if (window.confirm(`Delete ${item.schedule_name}?`)) void action.submit(() => ApiClient.deleteSchedule(item.schedule_id)); }}>Delete</button>
              </span> : '—',
            ],
          }))}
        />}
      </Panel>
    </Page>
  );
}

/* ------------------------------------------------------------------ */
/* Policies                                                           */
/* ------------------------------------------------------------------ */

function blankPolicy(lab: string): PolicyInput {
  return {
    lab_id: lab, policy_name: 'Lab policy', effective_from: new Date().toISOString(),
    idle_threshold_seconds: 900, warning_duration_seconds: 120, minimum_confidence: null,
    allowed_shutdown_start: '18:00', allowed_shutdown_end: '07:00',
    protected_workloads: [], restricted_applications: [], restricted_domains: [],
    enforce_restrictions: false, presence_required: true, enabled: true,
  };
}

function policyInput(policy: Policy): PolicyInput {
  return {
    lab_id: policy.lab_id, policy_name: policy.policy_name, effective_from: new Date().toISOString(),
    idle_threshold_seconds: policy.idle_threshold_seconds, warning_duration_seconds: policy.warning_duration_seconds,
    minimum_confidence: policy.minimum_confidence ?? null,
    allowed_shutdown_start: policy.allowed_shutdown_start ? hhmm(policy.allowed_shutdown_start) : null,
    allowed_shutdown_end: policy.allowed_shutdown_end ? hhmm(policy.allowed_shutdown_end) : null,
    protected_workloads: list(policy.protected_workloads), restricted_applications: list(policy.restricted_applications),
    restricted_domains: list(policy.restricted_domains), enforce_restrictions: Boolean(policy.enforce_restrictions),
    presence_required: policy.presence_required, enabled: policy.enabled,
  };
}

function current(policy: Policy) {
  const now = Date.now();
  return policy.enabled && Date.parse(policy.effective_from) <= now && (!policy.effective_until || Date.parse(policy.effective_until) > now);
}

export function PoliciesPage() {
  const { snapshot } = useOverview();
  const session = useSession();
  const policies = useResource(ApiClient.policies, 30000);
  const action = useAction(policies.refresh);
  const [editing, setEditing] = useState<{ id?: string; data: PolicyInput } | null>(null);
  const [text, setText] = useState({ workloads: '', apps: '', domains: '' });
  const manage = canManage(session.role);
  const labName = (id: string) => snapshot?.labs.find(lab => lab.lab_id === id)?.name ?? id;

  function open(data: PolicyInput, id?: string) {
    setEditing({ id, data });
    setText({ workloads: data.protected_workloads.join(', '), apps: data.restricted_applications.join(', '), domains: data.restricted_domains.join(', ') });
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!editing) return;
    const split = (value: string) => value.split(/[,\n]/).map(item => item.trim()).filter(Boolean);
    const data: PolicyInput = {
      ...editing.data,
      effective_from: new Date().toISOString(),
      protected_workloads: split(text.workloads), restricted_applications: split(text.apps), restricted_domains: split(text.domains),
      allowed_shutdown_start: editing.data.allowed_shutdown_start || null, allowed_shutdown_end: editing.data.allowed_shutdown_end || null,
    };
    const saved = await action.submit(() => editing.id ? ApiClient.revisePolicy(editing.id, data) : ApiClient.createPolicy(data));
    if (saved) setEditing(null);
  }

  const set = (patch: Partial<PolicyInput>) => editing && setEditing({ ...editing, data: { ...editing.data, ...patch } });
  const rows = [...(policies.data ?? [])].sort((a, b) => a.lab_id.localeCompare(b.lab_id) || b.version - a.version);

  return (
    <Page section="Control" title="Policies" detail="Per-lab rules for idle shutdown, protected work and restricted apps and websites. Each save creates a new version.">
      {manage && snapshot && (
        <Panel title="Create">
          <div className="live-toolbar">
            {snapshot.labs.map(lab => <button key={lab.lab_id} type="button" onClick={() => open(blankPolicy(lab.lab_id))}>New policy for {lab.name}</button>)}
          </div>
          <p className="live-muted">Keep only one active policy per laboratory. If two overlap, workstations treat the rules as unknown and never shut down.</p>
        </Panel>
      )}
      {editing && (
        <Panel title={editing.id ? `Revise ${editing.data.policy_name}` : `New policy · ${labName(editing.data.lab_id)}`}>
          <form className="live-form" onSubmit={save}>
            <label>Policy name<input required maxLength={255} value={editing.data.policy_name} onChange={event => set({ policy_name: event.target.value })} /></label>
            <label>Idle time before shutdown is considered (minutes)<input type="number" min={1} max={1440} required value={Math.round(editing.data.idle_threshold_seconds / 60)} onChange={event => set({ idle_threshold_seconds: Math.max(1, Number(event.target.value)) * 60 })} /></label>
            <label>Warning shown before shutdown (seconds)<input type="number" min={30} max={3600} required value={editing.data.warning_duration_seconds} onChange={event => set({ warning_duration_seconds: Number(event.target.value) })} /></label>
            <label>Shutdown allowed from<input type="time" value={editing.data.allowed_shutdown_start ?? ''} onChange={event => set({ allowed_shutdown_start: event.target.value || null })} /></label>
            <label>Shutdown allowed until<input type="time" value={editing.data.allowed_shutdown_end ?? ''} onChange={event => set({ allowed_shutdown_end: event.target.value || null })} /></label>
            <label>Minimum presence-sensor confidence (0–1, blank = not required)<input type="number" min={0} max={1} step={0.05} value={editing.data.minimum_confidence ?? ''} onChange={event => set({ minimum_confidence: event.target.value === '' ? null : Number(event.target.value) })} /></label>
            <label>Protected workloads (never shut down while running)<textarea rows={2} placeholder="matlab.exe, blender.exe, RENDERING" value={text.workloads} onChange={event => setText({ ...text, workloads: event.target.value })} /></label>
            <label>Restricted applications<textarea rows={2} placeholder="steam.exe, epicgameslauncher.exe" value={text.apps} onChange={event => setText({ ...text, apps: event.target.value })} /></label>
            <label>Restricted websites<textarea rows={2} placeholder="facebook.com, instagram.com" value={text.domains} onChange={event => setText({ ...text, domains: event.target.value })} /></label>
            <label className="live-check"><input type="checkbox" checked={editing.data.enforce_restrictions} onChange={event => set({ enforce_restrictions: event.target.checked })} /> Enforce: close restricted apps and block restricted websites (each workstation must also allow enforcement locally)</label>
            <label className="live-check"><input type="checkbox" checked={editing.data.enabled} onChange={event => set({ enabled: event.target.checked })} /> Policy active</label>
            <div className="live-toolbar">
              <button type="submit" disabled={action.busy}>{editing.id ? 'Save new version' : 'Create policy'}</button>
              <button type="button" onClick={() => setEditing(null)}>Cancel</button>
            </div>
          </form>
        </Panel>
      )}
      <Panel title="Policy versions">
        <Notice error={policies.error} waiting={!policies.data} />
        <Notice error={action.error} />
        {policies.data && <DataTable
          headers={['Laboratory', 'Policy', 'Shutdown rules', 'Restrictions', 'Status', 'Manage']}
          empty="No policies exist yet. Without a policy, workstations never shut down automatically."
          rows={rows.map(policy => {
            const apps = list(policy.restricted_applications);
            const sites = list(policy.restricted_domains);
            return {
              key: policy.policy_id,
              cells: [
                labName(policy.lab_id),
                <div className="live-cell-detail"><strong>{policy.policy_name}</strong><span>Version {policy.version}</span></div>,
                <div className="live-cell-detail">
                  <span>Idle {Math.round(policy.idle_threshold_seconds / 60)} min · warning {policy.warning_duration_seconds} s</span>
                  <span>{policy.allowed_shutdown_start ? `Window ${hhmm(policy.allowed_shutdown_start)}–${hhmm(policy.allowed_shutdown_end ?? '')}` : 'No shutdown window (never shuts down)'}</span>
                </div>,
                <div className="live-cell-detail">
                  <span>{apps.length ? `${apps.length} apps` : 'No apps'} · {sites.length ? `${sites.length} websites` : 'no websites'}</span>
                  <span>{policy.enforce_restrictions ? 'Enforced' : 'Report only'}</span>
                </div>,
                <StatusPill status={current(policy) ? 'Active' : policy.effective_until ? 'Superseded' : policy.enabled ? 'Scheduled' : 'Disabled'} />,
                manage && current(policy) ? <button type="button" onClick={() => open(policyInput(policy), policy.policy_id)}>Revise</button> : '—',
              ],
            };
          })}
        />}
      </Panel>
    </Page>
  );
}

/* ------------------------------------------------------------------ */
/* Admin override (keep a workstation on)                             */
/* ------------------------------------------------------------------ */

export function OverridesPage() {
  const { snapshot } = useOverview();
  const [choice, setChoice] = useState('');
  const device = choice || snapshot?.devices[0]?.device_id || '';
  const load = useCallback((signal: AbortSignal) => device ? ApiClient.overrides(device, signal) : Promise.resolve([]), [device]);
  const overrides = useResource(load, 10000);
  const action = useAction(overrides.refresh);
  const [minutes, setMinutes] = useState('60');
  const [reason, setReason] = useState('');

  async function create(event: FormEvent) {
    event.preventDefault();
    const expires = new Date(Date.now() + Number(minutes) * 60000).toISOString();
    if (await action.submit(() => ApiClient.createOverride(device, { reason: reason.trim(), expires_at: expires }))) setReason('');
  }

  const sorted = [...(overrides.data ?? [])].sort((a, b) => b.expires_at.localeCompare(a.expires_at));
  return (
    <Page section="Power" title="Overrides" detail="Keep a workstation switched on, for example during a long render or exam. An active override always blocks automatic shutdown.">
      <OverviewNotice />
      {snapshot && (
        <Panel title="Keep a workstation on">
          <form className="live-toolbar" onSubmit={create}>
            <label>Workstation<select value={device} onChange={event => setChoice(event.target.value)}>
              {!snapshot.devices.length && <option value="">No workstations registered</option>}
              {snapshot.devices.map(item => <option key={item.device_id} value={item.device_id}>{item.pc_number} · {item.lab_name}{item.online ? '' : ' (offline)'}</option>)}
            </select></label>
            <label>Duration<select value={minutes} onChange={event => setMinutes(event.target.value)}>
              <option value="30">30 minutes</option><option value="60">1 hour</option><option value="180">3 hours</option>
              <option value="480">8 hours</option><option value="1440">24 hours</option>
            </select></label>
            <label>Reason<input required maxLength={1000} value={reason} placeholder="Overnight render for final project" onChange={event => setReason(event.target.value)} /></label>
            <button type="submit" disabled={!device || !reason.trim() || action.busy}>Keep on</button>
          </form>
        </Panel>
      )}
      <Panel title="Override history">
        <Notice error={overrides.error} waiting={Boolean(device) && !overrides.data} />
        <Notice error={action.error} />
        {overrides.data && <DataTable
          headers={['Reason', 'Expires', 'Status', 'Manage']}
          empty="No overrides recorded for this workstation."
          rows={sorted.map(item => ({
            key: item.override_id,
            cells: [
              item.reason, timestamp(item.expires_at), <StatusPill status={item.status} />,
              item.status === 'ACTIVE'
                ? <button type="button" disabled={action.busy} onClick={() => void action.submit(() => ApiClient.releaseOverride(item.override_id))}>End override</button>
                : '—',
            ],
          }))}
        />}
      </Panel>
    </Page>
  );
}
