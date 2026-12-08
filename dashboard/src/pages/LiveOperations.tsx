import { useCallback, useState } from 'react';
import type { FormEvent } from 'react';
import { Navigate, useSearchParams } from 'react-router-dom';
import { DataTable, Notice, OverviewNotice, Page, Panel, Paginator, Pill, StatusPill, timestamp, useAction, useResource } from '../components/LiveUi';
import { roleLabels } from '../layouts/DashboardLayout';
import { ApiClient } from '../services/api';
import { useOverview } from '../services/live';
import { useSession } from '../services/session';
import type { AccountRole } from '../types/live';

const roles: AccountRole[] = ['SUPER_ADMIN', 'LAB_ADMIN', 'FACULTY', 'STUDENT'];
const cancellable = new Set(['CANDIDATE', 'WARNING', 'COUNTDOWN']);

export function NotificationsPage({ security = false }: { security?: boolean }) {
  const { snapshot } = useOverview();
  const feed = useResource(ApiClient.notifications, 10000);
  const action = useAction(feed.refresh);
  const records = (feed.data ?? []).filter(item => !security || /security|login|access|content|violation|deni/i.test(item.kind));
  const labs = new Map(snapshot?.labs.map(lab => [lab.lab_id, lab.name]));
  return (
    <Page section="Security" title={security ? 'Security Events' : 'Notifications'} detail="Backend events for your assigned laboratories. Refreshes automatically.">
      <Panel title={security ? 'Login and content events' : 'Event feed'}>
        <Notice error={feed.error} waiting={!feed.data} />
        <Notice error={action.error} />
        {feed.data && <DataTable
          headers={['Event', 'Laboratory', 'Recorded', 'Acknowledgement']}
          empty={security ? 'No login or content events recorded for your laboratories.' : 'No notifications recorded for your laboratories.'}
          rows={records.map(item => ({
            key: item.id,
            cells: [
              <div className="live-cell-detail"><strong>{item.title}</strong><span>{item.description}</span></div>,
              item.lab_id ? (labs.get(item.lab_id) ?? item.lab_id) : '—', timestamp(item.recorded_at),
              item.acknowledged ? <StatusPill status="Acknowledged" /> : <button type="button" disabled={action.busy} onClick={() => void action.submit(() => ApiClient.acknowledgeNotification(item.id))}>Acknowledge</button>,
            ],
          }))}
        />}
      </Panel>
    </Page>
  );
}

export function AuditPage() {
  const [draft, setDraft] = useState('');
  const [query, setQuery] = useState('');
  const [offset, setOffset] = useState(0);
  const limit = 15;
  const load = useCallback((signal: AbortSignal) => ApiClient.auditEvents(query, offset, limit, signal), [query, offset]);
  const feed = useResource(load, 10000);
  return (
    <Page section="Security" title="Audit Logs" detail="Search recorded authorization events by actor, resource, or result.">
      <Panel title="Authorization records">
        <form className="live-toolbar" onSubmit={event => { event.preventDefault(); setQuery(draft.trim()); setOffset(0); }}>
          <label>Search audit records<input type="search" value={draft} onChange={event => setDraft(event.target.value)} /></label>
          <button>Search</button>
        </form>
        <Notice error={feed.error} waiting={!feed.data} />
        {feed.data && (
          <>
            <DataTable
              headers={['Actor', 'Resource', 'Laboratory', 'Result', 'Recorded']}
              empty="No audit records match your search."
              rows={feed.data.items.map(item => ({
                key: item.event_id,
                cells: [<strong>{item.actor}</strong>, `${item.resource_type}: ${item.resource_id}`, item.lab_id ?? '—', <StatusPill status={item.result} />, timestamp(item.recorded_at)],
              }))}
            />
            <Paginator offset={feed.data.offset} limit={feed.data.limit} total={feed.data.total} onChange={setOffset} />
          </>
        )}
      </Panel>
    </Page>
  );
}

export function ShutdownPage() {
  const session = useSession();
  const feed = useResource(ApiClient.shutdownEvents, 5000);
  const action = useAction(feed.refresh);
  const [pending, setPending] = useState('');
  const [reason, setReason] = useState('');
  const canCancel = session.role === 'SUPER_ADMIN' || session.role === 'LAB_ADMIN';
  const latest = new Set<string>();
  return (
    <Page section="Control" title="Shutdown" detail="Review recorded shutdown events and cancel pending warnings for your laboratories.">
      <Panel title="Shutdown history">
        <Notice error={feed.error} waiting={!feed.data} />
        <Notice error={action.error} />
        {pending && (
          <form className="live-toolbar" onSubmit={async event => {
            event.preventDefault();
            if (!reason.trim()) return;
            if (await action.submit(() => ApiClient.cancelShutdown(pending, reason.trim()))) {
              setPending('');
              setReason('');
            }
          }}>
            <label>Reason for cancelling {pending}<input required value={reason} maxLength={200} onChange={event => setReason(event.target.value)} /></label>
            <button type="submit" disabled={action.busy || !reason.trim()}>Confirm cancellation</button>
            <button type="button" onClick={() => setPending('')}>Keep event</button>
          </form>
        )}
        {feed.data && <DataTable
          headers={['Workstation', 'Status', 'Reason', 'Recorded', 'Action']}
          empty="No shutdown events have been recorded."
          rows={feed.data.map(event => {
            const active = !latest.has(event.device_id) && cancellable.has(event.status);
            latest.add(event.device_id);
            return {
              key: event.event_id,
              cells: [
                <strong>{event.device_id}</strong>, <StatusPill status={event.status} />, event.cancellation_reason || event.reason, timestamp(event.created_at),
                canCancel && active
                  ? <button type="button" disabled={action.busy} onClick={() => { setPending(event.device_id); setReason(''); }}>Cancel shutdown</button>
                  : '—',
              ],
            };
          })}
        />}
      </Panel>
    </Page>
  );
}

export function StudentActivityPage() {
  const { snapshot } = useOverview();
  const [params, setParams] = useSearchParams();
  const selected = params.get('device');
  const device = snapshot?.devices.find(item => item.device_id === selected) ?? snapshot?.devices[0];
  const deviceId = device?.device_id;
  const load = useCallback(async (signal: AbortSignal) => {
    if (!deviceId) return null;
    const [apps, browsers, decisions] = await Promise.all([
      ApiClient.applications(deviceId, signal), ApiClient.webActivity(deviceId, signal), ApiClient.decisions(deviceId, signal),
    ]);
    return { apps: apps.slice(0, 20), browsers: browsers.slice(0, 20), decisions: decisions.slice(0, 20) };
  }, [deviceId]);
  const activity = useResource(load, 10000);
  return (
    <Page section="Monitoring" title="Student Activity" detail="Recent workstation application sessions, browser detections, and decisions.">
      <OverviewNotice />
      {snapshot && (
        <Panel title="Workstation">
          <label className="live-toolbar">Select workstation<select value={deviceId ?? ''} disabled={!snapshot.devices.length} onChange={event => setParams({ device: event.target.value })}>
            {!snapshot.devices.length && <option value="">No workstations are registered.</option>}
            {snapshot.devices.map(item => <option key={item.device_id} value={item.device_id}>{item.pc_number} · {item.lab_name}</option>)}
          </select></label>
          {device?.latest_activity?.idle_seconds != null && <p>Last reported idle time: {Math.floor(device.latest_activity.idle_seconds)} seconds.</p>}
          <Notice error={activity.error} waiting={Boolean(deviceId && !activity.data)} />
        </Panel>
      )}
      {activity.data && (
        <>
          <Panel title="Completed application sessions">
            <DataTable headers={['Application', 'Started', 'Duration']} empty="No completed sessions recorded." rows={activity.data.apps.filter(item => item.ended_at).map(item => ({
              key: item.event_id, cells: [item.process_name, timestamp(item.started_at), item.duration_seconds == null ? '—' : `${Math.round(item.duration_seconds)} seconds`],
            }))} />
          </Panel>
          <Panel title="Browser detections">
            <DataTable headers={['Browser', 'Recorded']} empty="No browser detections recorded." rows={activity.data.browsers.map(item => ({
              key: item.event_id, cells: [item.browser, timestamp(item.timestamp)],
            }))} />
          </Panel>
          <Panel title="Workstation decisions">
            <DataTable headers={['State', 'Decision', 'Reason', 'Recorded']} empty="No workstation decisions recorded." rows={activity.data.decisions.map(item => ({
              key: item.event_id, cells: [<StatusPill status={item.state} />, <StatusPill status={item.decision} />, item.reason, timestamp(item.recorded_at)],
            }))} />
          </Panel>
        </>
      )}
    </Page>
  );
}

export function UsersPage() {
  const session = useSession();
  if (session.role !== 'SUPER_ADMIN') return <Navigate to="/dashboard" replace />;
  return <UserManagement currentId={session.admin_id} />;
}

function UserManagement({ currentId }: { currentId: string }) {
  const { snapshot } = useOverview();
  const users = useResource(ApiClient.users);
  const action = useAction(users.refresh);
  const [selected, setSelected] = useState('');
  const account = users.data?.find(value => value.admin_id === selected);

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const result = await action.submit(() => ApiClient.createUser({
      username: String(data.get('username')).trim(),
      password: String(data.get('password')),
      role: data.get('role') as AccountRole,
    }));
    if (result) form.reset();
  }

  return (
    <Page section="Administration" title="Users" detail="Manage administrator accounts, roles, and laboratory assignments.">
      <Panel title="Create account">
        <form className="live-toolbar" onSubmit={create}>
          <label>Username<input name="username" required maxLength={150} /></label>
          <label>Temporary password<input name="password" type="password" autoComplete="new-password" minLength={12} required /></label>
          <label>Role<select name="role" defaultValue="LAB_ADMIN">{roles.map(role => <option key={role} value={role}>{roleLabels[role]}</option>)}</select></label>
          <button type="submit" disabled={action.busy}>Create account</button>
        </form>
      </Panel>
      <Panel title="Accounts">
        <Notice error={users.error} waiting={!users.data} />
        <Notice error={action.error} />
        {users.data && <DataTable
          headers={['User', 'Role', 'Status', 'Assigned labs', 'Manage']}
          empty="No accounts were returned."
          rows={users.data.map(user => ({
            key: user.admin_id,
            cells: [
              <div className="sg-cell"><strong>{user.username}</strong><span>{user.admin_id === currentId ? 'You' : ''}</span></div>, <Pill tone="violet">{roleLabels[user.role]}</Pill>, <StatusPill status={user.enabled ? 'Enabled' : 'Disabled'} />,
              user.lab_ids.map(id => snapshot?.labs.find(lab => lab.lab_id === id)?.name ?? id).join(', ') || '—',
              <button type="button" className="sg-btn sm" aria-label={`Manage ${user.username}`} onClick={() => setSelected(user.admin_id)}>Manage</button>,
            ],
          }))}
        />}
      </Panel>
      {account && (
        <Panel title={`Manage ${account.username}`}>
          <div className="live-toolbar">
            <label>Account role<select value={account.role} disabled={action.busy || account.admin_id === currentId} onChange={event => {
              const role = event.target.value as AccountRole;
              void action.submit(() => ApiClient.updateUser(account.admin_id, { role }));
            }}>{roles.map(role => <option key={role} value={role}>{roleLabels[role]}</option>)}</select></label>
            <button type="button" disabled={action.busy || account.admin_id === currentId} onClick={() => void action.submit(() => ApiClient.updateUser(account.admin_id, { enabled: !account.enabled }))}>{account.enabled ? 'Disable account' : 'Enable account'}</button>
          </div>
          {account.role === 'LAB_ADMIN' || account.role === 'FACULTY' ? (
            <fieldset className="live-assignment">
              <legend>Laboratory access</legend>
              {snapshot?.labs.length ? snapshot.labs.map(lab => (
                <label key={lab.lab_id}><input type="checkbox" checked={account.lab_ids.includes(lab.lab_id)} disabled={action.busy} onChange={event => {
                  const assigned = event.target.checked;
                  void action.submit(() => ApiClient.setLabAssignment(account.admin_id, lab.lab_id, assigned));
                }} /> {lab.name}</label>
              )) : <p>No laboratories available for assignment.</p>}
            </fieldset>
          ) : null}
        </Panel>
      )}
    </Page>
  );
}
