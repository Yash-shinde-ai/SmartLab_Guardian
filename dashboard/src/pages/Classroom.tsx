import { useCallback, useEffect, useMemo, useState } from 'react';
import type { FormEvent } from 'react';
import {
  Ban, Camera, CameraOff, Check, ClipboardCheck, Clock, Copy, Download, GraduationCap, Hand, KeyRound, Lock, Megaphone,
  Monitor, RefreshCw, Send, ShieldCheck, Timer, UserCheck, UserPlus, Users, UserX,
} from 'lucide-react';
import {
  DataTable, Notice, OverviewNotice, Page, Panel, Pill, StatCard, Stats, StatusPill, relative, timestamp, useAction,
  useResource,
} from '../components/LiveUi';
import { ApiClient } from '../services/api';
import { useOverview } from '../services/live';
import { useSession } from '../services/session';
import { hasOperationalAccess } from '../utils/roles';
import type { AttendanceReport, CommandKind, HelpRequest, IssuedCredential, LiveDevice, LiveLab, RosterEntry, Schedule, VisionSignal } from '../types/live';

function canManage(role: string) {
  return role === 'SUPER_ADMIN' || role === 'LAB_ADMIN';
}

function splitList(value: string) {
  return value.split(/[\n,]/).map(item => item.trim()).filter(Boolean);
}

function bySeat(a: { pc_number: string }, b: { pc_number: string }) {
  return a.pc_number.localeCompare(b.pc_number, undefined, { numeric: true });
}

function waited(seconds: number) {
  if (seconds < 60) return `${Math.max(0, seconds)}s`;
  const minutes = Math.floor(seconds / 60);
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

function today() {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}

/** Lab picker shared by the classroom pages; defaults to the first lab the account can see. */
function useLabChoice() {
  const session = useSession();
  const operational = hasOperationalAccess(session.role);
  const { snapshot } = useOverview(operational);
  const [choice, setChoice] = useState('');
  const [fallbackLabs, setFallbackLabs] = useState<LiveLab[]>([]);

  useEffect(() => {
    if (operational || typeof ApiClient.getLabs !== 'function') return;
    let mounted = true;
    void ApiClient.getLabs()
      .then((list) => {
        if (mounted) {
          setFallbackLabs(list.map((item) => ({ lab_id: item.lab_id, name: item.name, active: true })));
        }
      })
      .catch(() => {});
    return () => {
      mounted = false;
    };
  }, [operational]);

  const labs = operational ? (snapshot?.labs ?? []) : fallbackLabs;
  const lab = labs.some(item => item.lab_id === choice) ? choice : labs[0]?.lab_id ?? '';
  return { labs, lab, setLab: setChoice };
}

/* ------------------------------------------------------------------ */
/* Command Center + Exam Mode                                         */
/* ------------------------------------------------------------------ */

const presets = [
  'Please save your work - the class ends in 5 minutes.',
  'Eyes on the projector, please.',
  'Close all applications not needed for this lab.',
  'The exam starts now. Good luck!',
];

function SeatPicker({ devices, selected, onToggle }: { devices: LiveDevice[]; selected: Set<string>; onToggle: (id: string) => void }) {
  if (!devices.length) return <p className="sg-muted">No workstations are registered in this lab.</p>;
  return (
    <div className="sg-pc-grid" role="group" aria-label="Workstations">
      {devices.map(device => (
        <button key={device.device_id} type="button" aria-pressed={selected.has(device.device_id)}
          className={`sg-pc${device.online ? ' on' : ''}${selected.has(device.device_id) ? ' selected' : ''}`}
          onClick={() => onToggle(device.device_id)} title={device.device_name}>
          <Monitor size={22} />{device.pc_number}<small>{device.online ? 'Online' : 'Offline'}</small>
        </button>
      ))}
    </div>
  );
}

export function CommandCenterPage() {
  const { snapshot } = useOverview();
  const session = useSession();
  const { labs, lab, setLab } = useLabChoice();
  const batches = useResource(ApiClient.commandBatches, 4000);
  const exams = useResource(ApiClient.examStates, 10000);
  const send = useAction(batches.refresh);
  const examAction = useAction(exams.refresh);
  const [whole, setWhole] = useState(true);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [message, setMessage] = useState('');
  const [ttl, setTtl] = useState(10);
  const [sent, setSent] = useState('');
  const [examDraft, setExamDraft] = useState<{ lab: string; apps: string; sites: string } | null>(null);
  const devices = useMemo(() => (snapshot?.devices ?? []).filter(device => device.lab_id === lab).sort(bySeat), [snapshot, lab]);
  const manage = canManage(session.role);
  const examCount = (exams.data ?? []).filter(item => item.exam_mode).length;

  function toggle(id: string) {
    setSelected(current => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id); else next.add(id);
      return next;
    });
  }

  async function dispatch(kind: CommandKind) {
    setSent('');
    const target = whole ? { lab_id: lab } : { device_ids: [...selected] };
    if (!whole && !selected.size) {
      await send.submit(() => Promise.reject(new Error('Select at least one workstation, or send to the whole lab.')));
      return;
    }
    const count = whole ? devices.length : selected.size;
    if (kind === 'LOCK_SCREEN' && !window.confirm(`Lock the screen on ${count} workstation${count === 1 ? '' : 's'}? Students keep their work and sign in again.`)) return;
    let result: { targets: number } | undefined;
    const ok = await send.submit(async () => {
      result = await ApiClient.sendCommand({ kind, ...target, message: kind === 'MESSAGE' ? message.trim() : undefined, ttl_minutes: ttl });
    });
    if (ok && result) {
      setSent(`${kind === 'MESSAGE' ? 'Message' : 'Screen lock'} sent to ${result.targets} workstation${result.targets === 1 ? '' : 's'}.`);
      if (kind === 'MESSAGE') setMessage('');
    }
  }

  async function saveExam(event: FormEvent) {
    event.preventDefault();
    if (!examDraft) return;
    const ok = await examAction.submit(() => ApiClient.setExamMode(examDraft.lab, {
      enabled: true, restricted_applications: splitList(examDraft.apps), restricted_domains: splitList(examDraft.sites),
    }));
    if (ok) setExamDraft(null);
  }

  return (
    <Page section="Classroom" title="Command Center"
      detail="Reach every seat at once: send a message, lock screens, or put a lab into Exam Mode. Each PC confirms delivery.">
      <OverviewNotice />
      <Stats>
        <StatCard icon={Monitor} tone="green" label="Online in this lab" value={`${devices.filter(d => d.online).length} / ${devices.length}`} />
        <StatCard icon={GraduationCap} tone={examCount ? 'red' : 'violet'} label="Labs in exam mode" value={examCount} hint={examCount ? 'Shutdown blocked, restrictions enforced' : 'No exam running'} />
        <StatCard icon={Send} tone="blue" label="Commands sent (recent)" value={batches.data?.length ?? '—'} />
        <StatCard icon={Hand} tone="amber" label="Hands raised" value={snapshot?.help_queue?.length ?? 0} />
      </Stats>

      <div className="sg-grid-2">
        <Panel title="Send to workstations" subtitle="Delivered on each PC's next check-in, usually within 5 seconds.">
          <div className="sg-form">
            <label>Laboratory<select value={lab} onChange={event => { setLab(event.target.value); setSelected(new Set()); }}>
              {!labs.length && <option value="">No laboratories</option>}
              {labs.map(item => <option key={item.lab_id} value={item.lab_id}>{item.name}{item.exam_mode ? ' · exam' : ''}</option>)}
            </select></label>
            <label>Expires after<select value={ttl} onChange={event => setTtl(Number(event.target.value))}>
              {[2, 5, 10, 30, 60].map(minutes => <option key={minutes} value={minutes}>{minutes} minutes</option>)}
            </select></label>
            <fieldset className="sg-fieldset">
              <legend>Send to</legend>
              <label><input type="radio" checked={whole} onChange={() => setWhole(true)} /> Whole lab ({devices.length})</label>
              <label><input type="radio" checked={!whole} onChange={() => setWhole(false)} /> Selected seats ({selected.size})</label>
            </fieldset>
          </div>
          {!whole && <div style={{ marginTop: 14 }}><SeatPicker devices={devices} selected={selected} onToggle={toggle} /></div>}
          <form className="sg-form" style={{ marginTop: 16 }} onSubmit={event => { event.preventDefault(); void dispatch('MESSAGE'); }}>
            <label className="wide">Message<textarea rows={3} maxLength={500} value={message} placeholder="Shown in a pop-up on the student's screen"
              onChange={event => setMessage(event.target.value)} /></label>
            <div className="sg-chips wide">
              {presets.map(text => <button key={text} type="button" className="sg-chip" onClick={() => setMessage(text)}>{text}</button>)}
            </div>
            <div className="sg-form-actions">
              <button type="submit" className="sg-btn primary" disabled={send.busy || !lab || !message.trim()}><Megaphone size={16} />Send message</button>
              <button type="button" className="sg-btn danger" disabled={send.busy || !lab} onClick={() => void dispatch('LOCK_SCREEN')}><Lock size={16} />Lock screens</button>
            </div>
          </form>
          <Notice error={send.error} />
          {sent && <p className="sg-notice ok" role="status"><Check size={18} />{sent}</p>}
        </Panel>

        <Panel title="Exam Mode" subtitle="Blocks shutdown, enforces exam restrictions and raises every violation as a high alert.">
          <Notice error={exams.error || examAction.error} waiting={!exams.data} />
          <ul className="sg-list">
            {(exams.data ?? []).map(state => (
              <li key={state.lab_id} className={state.exam_mode ? 'sg-exam-live' : undefined}>
                <div className="live-cell-detail">
                  <strong>{state.lab_name}</strong>
                  <span>{state.exam_mode
                    ? `Started ${relative(state.started_at)}${state.started_by ? ` by ${state.started_by}` : ''} · ${state.restricted_applications.length} apps, ${state.restricted_domains.length} sites blocked`
                    : 'Normal teaching mode'}</span>
                </div>
                <span className="live-toolbar">
                  {state.exam_mode ? <Pill tone="red" dot>Exam running</Pill> : <Pill tone="slate">Off</Pill>}
                  {manage && (state.exam_mode
                    ? <button type="button" className="sg-btn sm" disabled={examAction.busy}
                        onClick={() => { if (window.confirm(`End the exam in ${state.lab_name}?`)) void examAction.submit(() => ApiClient.setExamMode(state.lab_id, { enabled: false })); }}>End exam</button>
                    : <button type="button" className="sg-btn sm primary" onClick={() => setExamDraft({ lab: state.lab_id, apps: '', sites: '' })}>Start exam</button>)}
                </span>
              </li>
            ))}
          </ul>
          {!manage && <p className="sg-muted">Only lab administrators can start or end an exam.</p>}
          {examDraft && (
            <form className="sg-form" style={{ marginTop: 16 }} onSubmit={saveExam}>
              <label className="wide">Block these applications (process names)<textarea rows={2} value={examDraft.apps} placeholder="chrome.exe, discord.exe, whatsapp.exe"
                onChange={event => setExamDraft({ ...examDraft, apps: event.target.value })} /></label>
              <label className="wide">Block these websites<textarea rows={2} value={examDraft.sites} placeholder="chat.openai.com, gemini.google.com, web.whatsapp.com"
                onChange={event => setExamDraft({ ...examDraft, sites: event.target.value })} /></label>
              <p className="sg-muted wide">Added on top of the lab policy. PCs close blocked apps only where local enforcement is switched on; the browser extension blocks sites.</p>
              <div className="sg-form-actions">
                <button type="submit" className="sg-btn primary" disabled={examAction.busy}><GraduationCap size={16} />Start exam</button>
                <button type="button" className="sg-btn" onClick={() => setExamDraft(null)}>Cancel</button>
              </div>
            </form>
          )}
        </Panel>
      </div>

      <Panel title="Recent commands" subtitle="Live delivery status, refreshed every 4 seconds.">
        <Notice error={batches.error} waiting={!batches.data} />
        {batches.data && <DataTable
          headers={['Command', 'Delivery', 'Seats', 'Sent by', 'Sent']}
          empty="No commands have been sent yet."
          rows={batches.data.map(batch => {
            const done = batch.counts.COMPLETED ?? 0;
            const failed = (batch.counts.FAILED ?? 0) + (batch.counts.EXPIRED ?? 0);
            const waiting = (batch.counts.PENDING ?? 0) + (batch.counts.DELIVERED ?? 0);
            return {
              key: batch.batch_id,
              cells: [
                <div className="live-cell-detail"><strong>{batch.kind === 'MESSAGE' ? 'Message' : 'Screen lock'}</strong><span>{batch.message ?? 'Locks the Windows session'}</span></div>,
                <span className="live-toolbar">
                  <Pill tone="green">{done} done</Pill>
                  {waiting > 0 && <Pill tone="blue">{waiting} waiting</Pill>}
                  {failed > 0 && <Pill tone="red">{failed} failed</Pill>}
                </span>,
                <span title={batch.devices.map(d => `${d.pc_number}: ${d.status}`).join('\n')}>{batch.total}</span>,
                batch.issued_by,
                relative(batch.issued_at),
              ],
            };
          })}
        />}
      </Panel>
    </Page>
  );
}

/* ------------------------------------------------------------------ */
/* Raise Hand help queue                                              */
/* ------------------------------------------------------------------ */

function HelpCard({ item, busy, onStep }: { item: HelpRequest; busy: boolean; onStep: (step: 'acknowledge' | 'resolve') => void }) {
  const [, tick] = useState(0);
  useEffect(() => {
    const timer = window.setInterval(() => tick(value => value + 1), 1000);
    return () => window.clearInterval(timer);
  }, []);
  const seconds = Math.round((Date.now() - new Date(item.created_at).getTime()) / 1000);
  const urgent = item.status === 'OPEN' && seconds > 300;
  return (
    <article className={`sg-help-card${item.status === 'ACKNOWLEDGED' ? ' ack' : ''}${urgent ? ' urgent' : ''}`}>
      <div className="sg-help-seat"><Hand size={22} /><strong>{item.pc_number}</strong><small>{item.lab_name}</small></div>
      <div className="sg-help-body">
        <strong>{item.windows_user ?? 'Student'}</strong>
        <p>{item.message ?? 'Asked for help.'}</p>
        <span className="sg-muted"><Timer size={14} /> Waiting {waited(seconds)}{item.acknowledged_by ? ` · ${item.acknowledged_by} is on the way` : ''}</span>
      </div>
      <div className="sg-help-actions">
        {item.status === 'OPEN' && <button type="button" className="sg-btn sm primary" disabled={busy} onClick={() => onStep('acknowledge')}>On my way</button>}
        <button type="button" className="sg-btn sm" disabled={busy} onClick={() => onStep('resolve')}><Check size={15} />Resolved</button>
      </div>
    </article>
  );
}

export function HelpQueuePage() {
  const session = useSession();
  const operational = hasOperationalAccess(session.role);
  const { snapshot } = useOverview(operational);
  const loadOpen = useCallback(
    (signal: AbortSignal) => operational ? Promise.resolve(null as HelpRequest[] | null) : ApiClient.helpRequests('open', signal),
    [operational],
  );
  const loadHistory = useCallback((signal: AbortSignal) => ApiClient.helpRequests('all', signal), []);
  const openFeed = useResource(loadOpen, 5000);
  const history = useResource(loadHistory, 15000);
  const action = useAction(() => { openFeed.refresh(); history.refresh(); });
  const queue = operational ? (snapshot?.help_queue ?? []) : (openFeed.data ?? []);
  const waitingNow = queue.filter(item => item.status === 'OPEN');
  const resolved = (history.data ?? []).filter(item => item.status === 'RESOLVED' && item.acknowledged_at);
  const average = resolved.length
    ? Math.round(resolved.reduce((sum, item) => sum + (new Date(item.acknowledged_at!).getTime() - new Date(item.created_at).getTime()) / 1000, 0) / resolved.length)
    : null;
  return (
    <Page section="Classroom" title="Help Queue"
      detail="Students press Raise hand on their PC. Requests appear here live, oldest first, and the seat glows on the Lab View.">
      <OverviewNotice />
      <Stats>
        <StatCard icon={Hand} tone="amber" label="Waiting" value={waitingNow.length} />
        <StatCard icon={UserCheck} tone="green" label="Being helped" value={queue.length - waitingNow.length} />
        <StatCard icon={Clock} tone="blue" label="Avg. response" value={average === null ? '—' : waited(average)} hint="From raised hand to acknowledgement" />
        <StatCard icon={ClipboardCheck} tone="violet" label="Resolved (recent)" value={resolved.length} />
      </Stats>
      <Panel title="Live queue">
        <Notice error={(!operational ? openFeed.error : '') || action.error} waiting={!operational && !openFeed.data} />
        {queue.length
          ? <div className="sg-help-list">{queue.map(item => (
              <HelpCard key={item.request_id} item={item} busy={action.busy}
                onStep={step => void action.submit(() => ApiClient.updateHelpRequest(item.request_id, step))} />
            ))}</div>
          : <div className="sg-empty"><Hand size={34} strokeWidth={1.5} /><span>No hands raised. Everyone is on track.</span></div>}
      </Panel>
      <Panel title="History">
        <Notice error={history.error} waiting={!history.data} />
        {history.data && <DataTable
          headers={['Seat', 'Student', 'Request', 'Status', 'Raised', 'Handled by']}
          empty="No help requests yet."
          rows={history.data.slice(0, 50).map(item => ({
            key: item.request_id,
            cells: [`${item.pc_number} · ${item.lab_name}`, item.windows_user ?? '—', item.message ?? '—',
              <StatusPill status={item.status} />, timestamp(item.created_at), item.acknowledged_by ?? '—'],
          }))}
        />}
      </Panel>
    </Page>
  );
}

/* ------------------------------------------------------------------ */
/* Smart Attendance                                                   */
/* ------------------------------------------------------------------ */

function rosterText(entries: RosterEntry[]) {
  return entries.map(entry => entry.display_name ? `${entry.windows_user}, ${entry.display_name}` : entry.windows_user).join('\n');
}

function parseRoster(text: string): RosterEntry[] {
  return text.split(/\r?\n/).map(line => line.trim()).filter(Boolean)
    .filter(line => !/^windows[_ ]?user\b/i.test(line))
    .map(line => {
      const [user, ...name] = line.split(/[,;\t]/);
      return { windows_user: user.trim(), display_name: name.join(' ').trim() || null };
    });
}

const attendanceTone = { PRESENT: 'green', LATE: 'amber', ABSENT: 'red', UNEXPECTED: 'violet', NOT_STARTED: 'slate' } as const;

export function AttendancePage() {
  const session = useSession();
  const canEditRoster =
    session.role === 'SUPER_ADMIN'
    || session.role === 'LAB_ADMIN'
    || session.role === 'FACULTY'
    || session.role === 'SUBJECT_TEACHER';
  const { labs, lab, setLab } = useLabChoice();
  const [scheduleChoice, setScheduleChoice] = useState('');
  const [date, setDate] = useState(today());
  const [editing, setEditing] = useState<string | null>(null);
  const loadSchedules = useCallback((signal: AbortSignal) => lab ? ApiClient.schedules(lab, signal) : Promise.resolve([] as Schedule[]), [lab]);
  const schedules = useResource(loadSchedules, 60000);
  const weekday = (new Date(date + 'T00:00').getDay() + 6) % 7;
  const classes = (schedules.data ?? []).filter(item => item.schedule_date ? item.schedule_date === date : item.weekday === weekday)
    .sort((a, b) => a.start_time.localeCompare(b.start_time));
  const schedule = classes.some(item => item.schedule_id === scheduleChoice) ? scheduleChoice : classes[0]?.schedule_id ?? '';
  const loadReport = useCallback((signal: AbortSignal) => schedule
    ? ApiClient.attendance(schedule, date, signal) : Promise.resolve(null as AttendanceReport | null), [schedule, date]);
  const report = useResource(loadReport, 15000);
  const loadRoster = useCallback((signal: AbortSignal) => schedule ? ApiClient.roster(schedule, signal) : Promise.resolve([] as RosterEntry[]), [schedule]);
  const roster = useResource(loadRoster);
  const action = useAction(() => { roster.refresh(); report.refresh(); });
  const data = report.data;

  async function saveRoster(event: FormEvent) {
    event.preventDefault();
    if (editing === null) return;
    if (await action.submit(() => ApiClient.saveRoster(schedule, parseRoster(editing)))) setEditing(null);
  }

  return (
    <Page section="Classroom" title="Attendance"
      detail="Upload the class list once. Attendance is taken automatically from real Windows sign-ins on this lab's PCs."
      actions={schedule && <button type="button" className="sg-btn" disabled={action.busy}
        onClick={() => void action.submit(() => ApiClient.downloadAttendance(schedule, date))}><Download size={16} />Export CSV</button>}>
      <Panel title="Class">
        <div className="sg-form">
          <label>Laboratory<select value={lab} onChange={event => { setLab(event.target.value); setEditing(null); }}>
            {!labs.length && <option value="">No laboratories</option>}
            {labs.map(item => <option key={item.lab_id} value={item.lab_id}>{item.name}</option>)}
          </select></label>
          <label>Date<input type="date" value={date} max={today()} onChange={event => { setDate(event.target.value || today()); setEditing(null); }} /></label>
          <label>Class<select value={schedule} onChange={event => { setScheduleChoice(event.target.value); setEditing(null); }}>
            {!classes.length && <option value="">No classes on this day</option>}
            {classes.map(item => <option key={item.schedule_id} value={item.schedule_id}>{item.start_time.slice(0, 5)}–{item.end_time.slice(0, 5)} · {item.schedule_name}</option>)}
          </select></label>
        </div>
        <Notice error={schedules.error} />
        {!classes.length && schedules.data && <p className="sg-muted" style={{ marginTop: 12 }}>Add classes on the Schedules page; attendance follows the timetable.</p>}
      </Panel>

      {data && (
        <Stats>
          <StatCard icon={UserCheck} tone="green" label="Present" value={data.counts.PRESENT} hint={`On time within ${data.grace_minutes} min`} />
          <StatCard icon={Clock} tone="amber" label="Late" value={data.counts.LATE} />
          <StatCard icon={UserX} tone="red" label="Absent" value={data.counts.ABSENT} hint={`${data.roster_size} on the class list`} />
          <StatCard icon={Users} tone="violet" label="Not on the list" value={data.counts.UNEXPECTED} />
        </Stats>
      )}

      {schedule && (
        <div className="sg-grid-2">
          <Panel title={data ? `${data.schedule_name} · ${new Date(data.date + 'T00:00').toLocaleDateString()}` : 'Register'}
            subtitle={data ? (data.in_progress ? 'Class in progress - updates every 15 seconds' : `${timestamp(data.starts_at)} – ${timestamp(data.ends_at)}`) : undefined}>
            <Notice error={report.error || action.error} waiting={!data} />
            {data && <DataTable
              headers={['Student', 'Status', 'Signed in', 'Seat']}
              empty="Upload a class list, or wait for students to sign in."
              rows={data.students.map(student => ({
                key: student.windows_user,
                cells: [
                  <div className="live-cell-detail"><strong>{student.display_name ?? student.windows_user}</strong><span>{student.display_name ? student.windows_user : student.on_roster ? '' : 'Not on the class list'}</span></div>,
                  <Pill tone={attendanceTone[student.status]} dot>{student.status === 'NOT_STARTED' ? 'Not started' : student.status.charAt(0) + student.status.slice(1).toLowerCase()}</Pill>,
                  student.first_seen ? new Date(student.first_seen).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '—',
                  student.seats.length > 1 ? `${student.seat} (+${student.seats.length - 1})` : student.seat ?? '—',
                ],
              }))}
            />}
          </Panel>
          <Panel title="Class list" subtitle="One student per line: Windows user name, then the display name."
            actions={canEditRoster && editing === null ? <button type="button" className="sg-btn sm" onClick={() => setEditing(rosterText(roster.data ?? []))}>Edit list</button> : undefined}>
            <Notice error={roster.error} waiting={!roster.data} />
            {editing !== null ? (
              <form className="sg-form" onSubmit={saveRoster}>
                <label className="wide">Students<textarea rows={12} value={editing} placeholder={'21cs001, Asha Patel\n21cs002, Ravi Kumar'} onChange={event => setEditing(event.target.value)} /></label>
                <p className="sg-muted wide">Paste straight from a spreadsheet. {parseRoster(editing).length} students.</p>
                <div className="sg-form-actions">
                  <button type="submit" className="sg-btn primary" disabled={action.busy}>Save class list</button>
                  <button type="button" className="sg-btn" onClick={() => setEditing(null)}>Cancel</button>
                </div>
              </form>
            ) : roster.data && (roster.data.length
              ? <ul className="sg-list">{roster.data.slice(0, 12).map(entry => <li key={entry.windows_user}><span>{entry.display_name ?? '—'}</span><span className="sg-muted">{entry.windows_user}</span></li>)}
                  {roster.data.length > 12 && <li><span className="sg-muted">and {roster.data.length - 12} more</span></li>}</ul>
              : <p className="sg-muted">No class list yet. Without one, everyone who signs in is listed as present.</p>)}
          </Panel>
        </div>
      )}
    </Page>
  );
}

/* ------------------------------------------------------------------ */
/* Webcam vision                                                      */
/* ------------------------------------------------------------------ */

function seatState(signal: VisionSignal | null) {
  if (!signal) return { label: 'No signal', tone: '', icon: CameraOff };
  if (signal.camera_status === 'BLOCKED') return { label: 'Camera covered', tone: ' alert', icon: CameraOff };
  if (signal.camera_status !== 'ACTIVE') return { label: signal.camera_status === 'STALE' ? 'Stale' : 'No camera', tone: '', icon: CameraOff };
  if ((signal.people_count ?? 0) > 1) return { label: `${signal.people_count} people`, tone: ' alert', icon: Users };
  return signal.person_present
    ? { label: 'Occupied', tone: ' on', icon: UserCheck }
    : { label: 'Empty', tone: ' empty', icon: UserX };
}

export function VisionPage() {
  const session = useSession();
  const vision = useResource(ApiClient.vision, 5000);
  const action = useAction(vision.refresh);
  const manage = canManage(session.role);
  const data = vision.data;
  const signals = (data?.devices ?? []).map(device => device.vision).filter((signal): signal is VisionSignal => Boolean(signal?.fresh));
  return (
    <Page section="Classroom" title="Webcam Vision"
      detail="Seat presence from each PC's webcam, analysed on the PC itself. No images or video ever leave the workstation.">
      <p className="sg-notice info" role="note"><ShieldCheck size={18} />
        Privacy by design: cameras are off unless both this page and the PC's own configuration allow them. Only numbers are sent
        (seat occupied, people count, camera covered), and students see a "camera active" notice while it runs.
      </p>
      <Stats>
        <StatCard icon={Camera} tone="blue" label="Cameras reporting" value={signals.length} />
        <StatCard icon={UserCheck} tone="green" label="Seats occupied" value={signals.filter(s => s.person_present).length} />
        <StatCard icon={Users} tone="red" label="Crowded seats" value={signals.filter(s => (s.people_count ?? 0) > 1).length} />
        <StatCard icon={CameraOff} tone="amber" label="Cameras covered" value={signals.filter(s => s.camera_status === 'BLOCKED').length} />
      </Stats>
      <Notice error={vision.error || action.error} waiting={!data} />
      {data && <div className="sg-grid-2">
        {data.labs.map(lab => {
          const seats = data.devices.filter(device => device.lab_id === lab.lab_id).sort(bySeat);
          return (
            <section key={lab.lab_id} className="sg-card sg-lab-card">
              <div className="sg-lab-top">
                <div className="sg-card-head" style={{ margin: 0 }}><div><h2>{lab.name}</h2>
                  <p>{lab.vision_enabled ? (lab.exam_mode ? 'Exam checks active: crowded or empty seats raise alerts' : 'Presence improves shutdown decisions') : 'Webcam vision is off'}</p></div></div>
                {manage
                  ? <button type="button" className={`sg-btn sm${lab.vision_enabled ? '' : ' primary'}`} disabled={action.busy}
                      onClick={() => {
                        if (lab.vision_enabled || window.confirm(`Switch on webcam vision in ${lab.name}? Make sure students have been informed.`)) {
                          void action.submit(() => ApiClient.setVision(lab.lab_id, !lab.vision_enabled));
                        }
                      }}>{lab.vision_enabled ? <><CameraOff size={15} />Turn off</> : <><Camera size={15} />Turn on</>}</button>
                  : <StatusPill status={lab.vision_enabled ? 'Enabled' : 'Disabled'} />}
              </div>
              {lab.vision_enabled && (seats.length ? (
                <div className="sg-pc-grid">
                  {seats.map(seat => {
                    const state = seatState(seat.vision?.fresh ? seat.vision : null);
                    const Icon = state.icon;
                    return (
                      <div key={seat.device_id} className={`sg-pc${state.tone}`}
                        title={seat.vision ? `${seat.vision.model ?? 'model'} · ${seat.vision.confidence != null ? Math.round(seat.vision.confidence * 100) + '% confident' : ''} · ${relative(seat.vision.observed_at)}` : 'No camera signal yet'}>
                        <Icon size={22} />{seat.pc_number}<small>{state.label}</small>
                      </div>
                    );
                  })}
                </div>
              ) : <p className="sg-muted">No workstations registered in this lab.</p>)}
            </section>
          );
        })}
      </div>}
      <Panel title="Connect a deep-learning model">
        <div className="sg-prose">
          <p>Each PC runs a detector on its own camera frames. The built-in detector is OpenCV face detection, a baseline.
            To use your own model, install it on the PC and set <code>SMARTLAB_VISION_DETECTOR=package.module:ClassName</code>.
            The class receives a frame and returns whether a person is present, how many people, and a confidence.</p>
          <p className="sg-muted">Empty seats during an exam alert after {data ? Math.round(data.absence_limit_seconds / 60 * 10) / 10 : 2} minutes. See docs/VISION.md for the model interface.</p>
        </div>
      </Panel>
    </Page>
  );
}

/* ------------------------------------------------------------------ */
/* Workstation enrollment                                             */
/* ------------------------------------------------------------------ */

function CredentialPanel({ issued, onClose }: { issued: IssuedCredential; onClose: () => void }) {
  const [copied, setCopied] = useState('');
  const env = Object.entries(issued.agent_config).map(([key, value]) => `${key}=${value}`).join('\n');
  async function copy(label: string, text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(label);
    } catch {
      setCopied('');
    }
  }
  return (
    <Panel title={`Credential for ${issued.device.pc_number} · ${issued.device.lab_name}`} subtitle={issued.notice}
      actions={<button type="button" className="sg-btn sm" onClick={onClose}>Done</button>}>
      <p className="sg-notice warn" role="alert"><KeyRound size={18} />This is the only time the credential is shown. Copy it into the PC's agent configuration now.</p>
      <pre className="sg-code">{env}</pre>
      <div className="sg-form-actions">
        <button type="button" className="sg-btn primary" onClick={() => void copy('config', env)}><Copy size={15} />{copied === 'config' ? 'Copied' : 'Copy agent config'}</button>
        <button type="button" className="sg-btn" onClick={() => void copy('token', issued.token)}><Copy size={15} />{copied === 'token' ? 'Copied' : 'Copy token only'}</button>
      </div>
      <p className="sg-muted" style={{ marginTop: 12 }}>On the PC, run as Administrator: <code>scripts\install-agent.ps1 -ConfigFile agent.env</code> with this config saved as agent.env.</p>
    </Panel>
  );
}

export function EnrollmentPage() {
  const { labs, lab, setLab } = useLabChoice();
  const devices = useResource(ApiClient.managedDevices, 10000);
  const action = useAction(devices.refresh);
  const [form, setForm] = useState({ device_id: '', pc_number: '', device_name: '' });
  const [issued, setIssued] = useState<IssuedCredential | null>(null);
  const [filter, setFilter] = useState('');

  async function enroll(event: FormEvent) {
    event.preventDefault();
    let result: IssuedCredential | undefined;
    const ok = await action.submit(async () => { result = await ApiClient.enrollDevice({ ...form, lab_id: lab }); });
    if (ok && result) {
      setIssued(result);
      setForm({ device_id: '', pc_number: '', device_name: '' });
    }
  }

  const rows = (devices.data ?? []).filter(device => !filter || device.lab_id === filter);
  const enrolled = (devices.data ?? []).filter(device => device.enrolled && !device.decommissioned_at).length;
  const legacy = (devices.data ?? []).filter(device => !device.enrolled && !device.decommissioned_at).length;
  return (
    <Page section="Administration" title="Enroll Workstations"
      detail="Add PCs to a lab with their own credential. Only a hash is stored; rotate or decommission a PC at any time.">
      <Stats>
        <StatCard icon={ShieldCheck} tone="green" label="Enrolled PCs" value={enrolled} />
        <StatCard icon={KeyRound} tone="amber" label="Using shared config tokens" value={legacy} hint="Enroll them to give each PC its own credential" />
        <StatCard icon={Monitor} tone="blue" label="Online now" value={(devices.data ?? []).filter(d => d.online).length} />
        <StatCard icon={Ban} tone="cyan" label="Decommissioned" value={(devices.data ?? []).filter(d => d.decommissioned_at).length} />
      </Stats>
      {issued && <CredentialPanel issued={issued} onClose={() => setIssued(null)} />}
      <Panel title="Enroll a PC">
        <form className="sg-form" onSubmit={enroll}>
          <label>Laboratory<select value={lab} onChange={event => setLab(event.target.value)}>
            {labs.map(item => <option key={item.lab_id} value={item.lab_id}>{item.name}</option>)}
          </select></label>
          <label>Device ID<input required maxLength={100} pattern="[A-Za-z0-9][A-Za-z0-9._\-]*" placeholder="LAB1-PC07" value={form.device_id}
            onChange={event => setForm({ ...form, device_id: event.target.value })} /></label>
          <label>Seat number<input required maxLength={100} placeholder="07" value={form.pc_number}
            onChange={event => setForm({ ...form, pc_number: event.target.value })} /></label>
          <label>Computer name<input required maxLength={255} placeholder="LAB1-PC07 (Windows name)" value={form.device_name}
            onChange={event => setForm({ ...form, device_name: event.target.value })} /></label>
          <div className="sg-form-actions"><button type="submit" className="sg-btn primary" disabled={action.busy || !lab}><UserPlus size={16} />Enroll and issue credential</button></div>
        </form>
        <Notice error={action.error} />
      </Panel>
      <Panel title="Workstations" actions={
        <select className="sg-select" value={filter} onChange={event => setFilter(event.target.value)} aria-label="Filter by laboratory">
          <option value="">All laboratories</option>
          {labs.map(item => <option key={item.lab_id} value={item.lab_id}>{item.name}</option>)}
        </select>}>
        <Notice error={devices.error} waiting={!devices.data} />
        {devices.data && <DataTable
          headers={['Workstation', 'Credential', 'Agent', 'Last seen', 'Manage']}
          empty="No workstations yet. Enroll the first PC above."
          rows={rows.map(device => ({
            key: device.device_id,
            cells: [
              <div className="live-cell-detail"><strong>{device.pc_number} · {device.lab_name}</strong><span>{device.device_id} · {device.device_name}</span></div>,
              device.decommissioned_at ? <StatusPill status="Decommissioned" />
                : device.enrolled ? <Pill tone="green" dot>Enrolled {device.enrolled_at ? relative(device.enrolled_at) : ''}</Pill>
                : <Pill tone="amber" dot>Shared token</Pill>,
              device.agent_version ? `v${device.agent_version}` : '—',
              device.online ? <Pill tone="green" dot>Online</Pill> : relative(device.last_seen_at),
              device.decommissioned_at ? '—' : <span className="live-toolbar">
                <button type="button" className="sg-btn sm" disabled={action.busy} onClick={() => {
                  if (window.confirm(`Issue a new credential for ${device.pc_number}? The old one stops working immediately.`)) {
                    void action.submit(async () => setIssued(await ApiClient.rotateCredential(device.device_id)));
                  }
                }}><RefreshCw size={14} />{device.enrolled ? 'Rotate' : 'Issue credential'}</button>
                <button type="button" className="sg-btn sm danger" disabled={action.busy} onClick={() => {
                  if (window.confirm(`Decommission ${device.pc_number}? It will be refused permanently.`)) {
                    void action.submit(() => ApiClient.decommission(device.device_id));
                  }
                }}><Ban size={14} />Decommission</button>
              </span>,
            ],
          }))}
        />}
      </Panel>
    </Page>
  );
}

