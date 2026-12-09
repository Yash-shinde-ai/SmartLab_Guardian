import { useCallback, useEffect, useMemo, useState } from 'react';
import type { FormEvent } from 'react';
import { Navigate } from 'react-router-dom';
import { CheckCircle2, Eye, History, RefreshCw, ShieldAlert, ShieldCheck, Users, X } from 'lucide-react';
import { DataTable, Notice, Page, Panel, Paginator, Pill, StatCard, Stats, StatusPill, timestamp, useAction, useResource } from '../components/LiveUi';
import { roleLabels } from '../layouts/DashboardLayout';
import { ApiClient } from '../services/api';
import { useOverview } from '../services/live';
import { useSession } from '../services/session';
import type { AccountRole, AuditEvent, LiveLab } from '../types/live';

const roles: AccountRole[] = ['SUPER_ADMIN', 'LAB_ADMIN', 'LAB_ASSISTANT', 'SUBJECT_TEACHER', 'FACULTY', 'STUDENT'];

export function AuditPage() {
  const [draft, setDraft] = useState('');
  const [query, setQuery] = useState('');
  const [resultFilter, setResultFilter] = useState<'ALL' | 'ALLOWED' | 'DENIED'>('ALL');
  const [resourceFilter, setResourceFilter] = useState('');
  const [actorFilter, setActorFilter] = useState('');
  const [startDate, setStartDate] = useState('');
  const [endDate, setEndDate] = useState('');
  const [offset, setOffset] = useState(0);
  const [selectedEntry, setSelectedEntry] = useState<AuditEvent | null>(null);
  const limit = 15;
  const load = useCallback((signal: AbortSignal) => ApiClient.auditEvents(query, offset, limit, signal), [query, offset]);
  const feed = useResource(load, 10000);

  useEffect(() => {
    if (!selectedEntry) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setSelectedEntry(null);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [selectedEntry]);

  const items = feed.data?.items ?? [];
  const resourceTypes = useMemo(() => {
    const set = new Set<string>();
    items.forEach((item) => {
      if (item.resource_type) set.add(item.resource_type);
    });
    return Array.from(set).sort();
  }, [items]);

  const filteredItems = useMemo(() => {
    const actorNeedle = actorFilter.trim().toLowerCase();
    return items.filter((item) => {
      if (resultFilter !== 'ALL' && item.result.toUpperCase() !== resultFilter) return false;
      if (resourceFilter && item.resource_type !== resourceFilter) return false;
      if (actorNeedle && !item.actor.toLowerCase().includes(actorNeedle)) return false;
      if (startDate) {
        const startMs = Date.parse(`${startDate}T00:00:00Z`);
        const recMs = Date.parse(item.recorded_at);
        if (Number.isFinite(startMs) && Number.isFinite(recMs) && recMs < startMs) return false;
      }
      if (endDate) {
        const endMs = Date.parse(`${endDate}T23:59:59.999Z`);
        const recMs = Date.parse(item.recorded_at);
        if (Number.isFinite(endMs) && Number.isFinite(recMs) && recMs > endMs) return false;
      }
      return true;
    });
  }, [items, resultFilter, resourceFilter, actorFilter, startDate, endDate]);

  const summary = useMemo(() => {
    let allowed = 0;
    let denied = 0;
    const distinctActors = new Set<string>();
    filteredItems.forEach((item) => {
      distinctActors.add(item.actor);
      if (item.result.toUpperCase() === 'DENIED') denied += 1;
      else allowed += 1;
    });
    return {
      total: feed.data?.total ?? filteredItems.length,
      allowed,
      denied,
      actors: distinctActors.size,
    };
  }, [feed.data?.total, filteredItems]);

  const hasLocalFilters = Boolean(resultFilter !== 'ALL' || resourceFilter || actorFilter || startDate || endDate || query);

  const resetFilters = () => {
    setDraft('');
    setQuery('');
    setResultFilter('ALL');
    setResourceFilter('');
    setActorFilter('');
    setStartDate('');
    setEndDate('');
    setOffset(0);
  };

  return (
    <Page
      section="Security"
      title="Audit Logs"
      detail="Read-only authorization audit trail recorded by backend RBAC and resource guards."
      actions={(
        <button type="button" onClick={() => feed.refresh()} aria-label="Refresh audit logs">
          <RefreshCw size={14} aria-hidden="true" /> Refresh
        </button>
      )}
    >
      <div className="schedule-readonly-banner" role="note" style={{ marginBottom: 16 }}>
        <ShieldCheck size={16} aria-hidden="true" />
        <span>
          <strong>Read-only audit evidence:</strong> Entries are append-only authorization checks recorded on the server. Audit logs cannot be modified or deleted from the dashboard.
        </span>
      </div>

      {feed.data && (
        <Stats>
          <StatCard icon={History} label="Total Audit Records" value={summary.total} hint="Authorized lab scope" tone="blue" />
          <StatCard icon={CheckCircle2} label="Allowed (Page)" value={summary.allowed} hint="Permitted operations" tone="green" />
          <StatCard icon={ShieldAlert} label="Denied (Page)" value={summary.denied} hint="Blocked unauthorized requests" tone="red" />
          <StatCard icon={Users} label="Actors (Page)" value={summary.actors} hint="Distinct administrators" tone="violet" />
        </Stats>
      )}

      <Panel title="Authorization records" subtitle={feed.data ? `Showing ${filteredItems.length} of ${feed.data.total} recorded authorization events` : undefined}>
        <form className="live-toolbar" onSubmit={event => { event.preventDefault(); setQuery(draft.trim()); setOffset(0); }}>
          <label>Search audit records<input type="search" value={draft} placeholder="actor, resource, lab, or result" onChange={event => setDraft(event.target.value)} /></label>
          <label>
            Result
            <select aria-label="Filter by result" value={resultFilter} onChange={event => setResultFilter(event.target.value as 'ALL' | 'ALLOWED' | 'DENIED')}>
              <option value="ALL">All Results</option>
              <option value="ALLOWED">ALLOWED</option>
              <option value="DENIED">DENIED</option>
            </select>
          </label>
          <label>
            Resource type
            <select aria-label="Filter by resource type" value={resourceFilter} onChange={event => setResourceFilter(event.target.value)}>
              <option value="">All Resource Types</option>
              {resourceTypes.map(type => <option key={type} value={type}>{type}</option>)}
            </select>
          </label>
          <label>
            Actor
            <input
              type="search"
              aria-label="Filter by actor"
              value={actorFilter}
              placeholder="Filter actor..."
              onChange={event => setActorFilter(event.target.value)}
            />
          </label>
          <label>From date<input type="date" aria-label="From date" value={startDate} onChange={event => setStartDate(event.target.value)} /></label>
          <label>To date<input type="date" aria-label="To date" value={endDate} onChange={event => setEndDate(event.target.value)} /></label>
          <button type="submit">Search</button>
          {hasLocalFilters && (
            <button type="button" onClick={resetFilters}>Reset</button>
          )}
        </form>
        <Notice error={feed.error} waiting={!feed.data} />
        {feed.data && (
          <>
            <DataTable
              headers={['Actor', 'Resource', 'Laboratory', 'Result', 'Recorded', 'Inspect']}
              empty="No audit records match your search."
              rows={filteredItems.map(item => ({
                key: item.event_id,
                cells: [
                  <strong>{item.actor}</strong>,
                  `${item.resource_type}: ${item.resource_id}`,
                  item.lab_id ?? '—',
                  <StatusPill status={item.result} />,
                  timestamp(item.recorded_at),
                  <button
                    type="button"
                    aria-label={`Inspect audit record ${item.event_id}`}
                    onClick={() => setSelectedEntry(item)}
                  >
                    <Eye size={13} aria-hidden="true" /> Details
                  </button>,
                ],
              }))}
            />
            <Paginator offset={feed.data.offset} limit={feed.data.limit} total={feed.data.total} onChange={setOffset} />
          </>
        )}
      </Panel>

      {selectedEntry && (
        <div className="alert-drawer-backdrop" onClick={() => setSelectedEntry(null)}>
          <aside
            className="alert-drawer"
            role="dialog"
            aria-modal="true"
            aria-labelledby="audit-detail-title"
            onClick={(event) => event.stopPropagation()}
          >
            <button
              type="button"
              className="alert-drawer-close"
              aria-label="Close audit details"
              onClick={() => setSelectedEntry(null)}
            >
              <X size={18} />
            </button>
            <div className="policy-eyebrow">Authorization Audit Record</div>
            <h2 id="audit-detail-title">{selectedEntry.resource_type}</h2>
            <p className="alert-drawer-description">
              Read-only server-recorded authorization decision for resource <strong>{selectedEntry.resource_id}</strong>.
            </p>
            <div className="drawer-badge-row">
              <StatusPill status={selectedEntry.result} />
            </div>
            <div className="alert-detail-grid">
              <div><span>Event ID</span><b>{selectedEntry.event_id}</b></div>
              <div><span>Actor</span><b>{selectedEntry.actor}</b></div>
              <div><span>Action / Resource Type</span><b>{selectedEntry.resource_type}</b></div>
              <div><span>Target Resource</span><b>{selectedEntry.resource_id}</b></div>
              <div><span>Laboratory Scope</span><b>{selectedEntry.lab_id ?? 'Global / System'}</b></div>
              <div><span>Result</span><b>{selectedEntry.result}</b></div>
              <div><span>Recorded Timestamp</span><b>{timestamp(selectedEntry.recorded_at)}</b></div>
              <div><span>Raw UTC Timestamp</span><b>{selectedEntry.recorded_at}</b></div>
            </div>
            <div className="alert-drawer-actions">
              <button
                type="button"
                className="drawer-btn-close"
                style={{ gridColumn: '1 / -1' }}
                onClick={() => setSelectedEntry(null)}
              >
                Close Details
              </button>
            </div>
          </aside>
        </div>
      )}
    </Page>
  );
}

export { ShutdownPage } from './ShutdownPage';

export function UsersPage() {
  const session = useSession();
  if (session.role !== 'SUPER_ADMIN') return <Navigate to="/dashboard" replace />;
  return <UserManagement currentId={session.admin_id} />;
}

function UserManagement({ currentId }: { currentId: string }) {
  const { snapshot } = useOverview();
  const [fallbackLabs, setFallbackLabs] = useState<LiveLab[]>([]);
  const users = useResource(ApiClient.users);
  const action = useAction(users.refresh);
  const [selected, setSelected] = useState('');
  const account = users.data?.find(value => value.admin_id === selected);
  const assignableLabs: Array<{ lab_id: string; name: string }> = snapshot?.labs?.length ? snapshot.labs : fallbackLabs;

  useEffect(() => {
    if (snapshot?.labs?.length || typeof ApiClient.getLabs !== 'function') return;
    let mounted = true;
    void ApiClient.getLabs()
      .then((list) => {
        if (mounted) {
          setFallbackLabs(list.map((lab) => ({ lab_id: lab.lab_id, name: lab.name, active: true })));
        }
      })
      .catch(() => {});
    return () => { mounted = false; };
  }, [snapshot?.labs]);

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
              user.lab_ids.map(id => assignableLabs.find(lab => lab.lab_id === id)?.name ?? id).join(', ') || '—',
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
          {account.role !== 'SUPER_ADMIN' && account.role !== 'STUDENT' ? (
            <fieldset className="live-assignment">
              <legend>Laboratory access</legend>
              {assignableLabs.length ? assignableLabs.map(lab => (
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
