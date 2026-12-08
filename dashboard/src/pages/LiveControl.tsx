import { useCallback, useState } from 'react';
import { DataTable, Notice, Page, Panel, Paginator, StatusPill, timestamp, useResource } from '../components/LiveUi';
import { ApiClient } from '../services/api';
import { useOverview } from '../services/live';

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

function SeverityBadge({ severity }: { severity: string }) {
  return <StatusPill status={severity} />;
}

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
  const change = (key: keyof typeof filters, value: string) => {
    setFilters(current => ({ ...current, [key]: value }));
    setOffset(0);
  };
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
