import { useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Activity, AlertTriangle, Building2, Clock, Cpu, Database, Download, Gauge, Hand, HardDrive, Monitor, MonitorOff,
  Plug, Radio, Search, Server, ShieldAlert, Timer, Wifi, Zap,
} from 'lucide-react';
import {
  DataTable, Meter, OverviewNotice, Page, Paginator, Panel, Pill, StatCard, Stats, StatusPill, percent, relative, timestamp,
} from '../components/LiveUi';
import { useOverview } from '../services/live';
import { useSession } from '../services/session';
import { roleLabels } from '../layouts/DashboardLayout';
import type { LiveDevice } from '../types/live';

function status(device: LiveDevice) {
  if (device.decommissioned_at) return 'Decommissioned';
  return device.online ? 'Online' : 'Offline';
}

function average(devices: LiveDevice[], key: 'cpu_percent' | 'memory_percent' | 'disk_percent') {
  const values = devices.filter(device => device.online && device.latest_telemetry).map(device => device.latest_telemetry![key]);
  return values.length ? values.reduce((total, value) => total + value, 0) / values.length : null;
}

function WorkstationTable({ devices, compact = false }: { devices: LiveDevice[]; compact?: boolean }) {
  return <DataTable
    headers={compact ? ['Workstation', 'Status', 'CPU', 'Memory', 'Last check-in'] : ['Workstation', 'Laboratory', 'Status', 'CPU', 'Memory', 'Disk', 'Last check-in']}
    empty="No workstations match the current view."
    rows={devices.map(device => {
      const name = <div className="sg-cell"><Link to={`/activity?device=${encodeURIComponent(device.device_id)}`}>{device.pc_number}</Link><span>{device.device_name}</span></div>;
      const cells = compact
        ? [name, <StatusPill status={status(device)} />, <Meter value={device.latest_telemetry?.cpu_percent} />, <Meter value={device.latest_telemetry?.memory_percent} />, relative(device.last_seen_at)]
        : [name, device.lab_name, <StatusPill status={status(device)} />, <Meter value={device.latest_telemetry?.cpu_percent} />,
          <Meter value={device.latest_telemetry?.memory_percent} />, <Meter value={device.latest_telemetry?.disk_percent} />, relative(device.last_seen_at)];
      return { key: device.device_id, cells };
    })}
  />;
}

export function DashboardPage() {
  const { snapshot } = useOverview();
  const devices = snapshot?.devices ?? [];
  const alerts = snapshot?.alerts ?? [];
  const busiest = devices.filter(device => device.online && device.latest_telemetry)
    .sort((a, b) => b.latest_telemetry!.cpu_percent - a.latest_telemetry!.cpu_percent).slice(0, 6);
  const cpu = average(devices, 'cpu_percent');
  return (
    <Page section="Monitoring" title="Dashboard" detail="Live status of every workstation in the laboratories you can access."
      actions={<><Link className="sg-btn" to="/reports"><Download size={17} /> Export</Link><Link className="sg-btn primary" to="/computers"><Monitor size={17} /> All workstations</Link></>}>
      <OverviewNotice />
      {snapshot && (
        <>
          <Stats>
            <StatCard icon={Monitor} tone="blue" label="Registered workstations" value={snapshot.counts.registered} hint={`${snapshot.labs.length} laboratories`} />
            <StatCard icon={Wifi} tone="green" label="Online" value={snapshot.counts.online} hint={snapshot.counts.registered ? `${Math.round(snapshot.counts.online / snapshot.counts.registered * 100)}% of fleet` : 'No workstations yet'} />
            <StatCard icon={MonitorOff} tone="amber" label="Offline" value={snapshot.counts.offline} hint="No check-in for 30 seconds" />
            <StatCard icon={ShieldAlert} tone="red" label="Security alerts" value={alerts.length} hint="Last 15 minutes" />
          </Stats>
          <div className="sg-grid-2">
            <Panel title="Heaviest load right now" subtitle={cpu == null ? 'No live samples' : `Fleet average CPU ${cpu.toFixed(1)}%`} flush
              actions={<Link className="sg-btn sm ghost" to="/computers">View all</Link>}>
              <WorkstationTable devices={busiest} compact />
            </Panel>
            <Panel title="Latest security alerts" subtitle="Sign-ins on a second account, restricted apps and websites"
              actions={<Link className="sg-btn sm ghost" to="/alerts">Open</Link>}>
              {alerts.length ? (
                <ul className="sg-list">
                  {alerts.slice(0, 6).map(alert => (
                    <li key={alert.id}><span><strong>{alert.pc_number}</strong> · {alert.detail}</span><span className="sg-muted">{relative(alert.recorded_at)}</span></li>
                  ))}
                </ul>
              ) : <div className="sg-empty"><ShieldAlert size={32} strokeWidth={1.5} /><span>No alerts in the last 15 minutes.</span></div>}
            </Panel>
          </div>
          <Panel title="Recent check-ins" subtitle="The ten workstations that reported most recently" flush>
            <WorkstationTable devices={[...devices].sort((a, b) => (b.last_seen_at ?? '').localeCompare(a.last_seen_at ?? '')).slice(0, 10)} />
          </Panel>
        </>
      )}
    </Page>
  );
}

export function WorkstationsPage() {
  const { snapshot } = useOverview();
  const [search, setSearch] = useState('');
  const [labId, setLabId] = useState('');
  const [state, setState] = useState('');
  const [sort, setSort] = useState('name');
  const [offset, setOffset] = useState(0);
  const [limit, setLimit] = useState(15);
  const query = search.trim().toLowerCase();
  const all = snapshot?.devices ?? [];
  const devices = all.filter(device =>
    (!state || status(device) === state)
    && (!labId || device.lab_id === labId)
    && [device.device_id, device.device_name, device.pc_number, device.lab_name].some(value => value.toLowerCase().includes(query)),
  ).sort((a, b) => {
    const compareName = a.pc_number.localeCompare(b.pc_number, undefined, { numeric: true });
    if (sort === 'recent') return (b.last_seen_at ?? '').localeCompare(a.last_seen_at ?? '') || compareName;
    if (sort === 'cpu') return (b.latest_telemetry?.cpu_percent ?? -1) - (a.latest_telemetry?.cpu_percent ?? -1) || compareName;
    if (sort === 'memory') return (b.latest_telemetry?.memory_percent ?? -1) - (a.latest_telemetry?.memory_percent ?? -1) || compareName;
    return compareName;
  });
  const visibleOffset = Math.min(offset, Math.max(0, Math.floor((devices.length - 1) / limit) * limit));
  return (
    <Page section="Laboratories" title="Workstations" detail="Search, filter and sort every registered PC. Values update live.">
      <OverviewNotice />
      {snapshot && (
        <>
          <Stats>
            <StatCard icon={Monitor} tone="blue" label="Total" value={all.length} />
            <StatCard icon={Wifi} tone="green" label="Online" value={all.filter(device => device.online).length} />
            <StatCard icon={Cpu} tone="violet" label="Average CPU" value={percent(average(all, 'cpu_percent'))} />
            <StatCard icon={HardDrive} tone="amber" label="Average disk used" value={percent(average(all, 'disk_percent'))} />
          </Stats>
          <div className="sg-filters" style={{ marginTop: 18 }}>
            <div className="sg-input-wrap"><Search size={18} /><input type="search" aria-label="Search" placeholder="Search PC number, name or lab…" value={search} onChange={event => { setSearch(event.target.value); setOffset(0); }} /></div>
            <select aria-label="Laboratory" value={labId} onChange={event => { setLabId(event.target.value); setOffset(0); }}>
              <option value="">All laboratories</option>
              {snapshot.labs.map(lab => <option key={lab.lab_id} value={lab.lab_id}>{lab.name}</option>)}
            </select>
            <select aria-label="Status" value={state} onChange={event => { setState(event.target.value); setOffset(0); }}>
              <option value="">All statuses</option><option>Online</option><option>Offline</option>
              {all.some(device => device.decommissioned_at) && <option>Decommissioned</option>}
            </select>
            <select aria-label="Sort by" value={sort} onChange={event => { setSort(event.target.value); setOffset(0); }}>
              <option value="name">Sort: PC number</option><option value="recent">Sort: latest check-in</option>
              <option value="cpu">Sort: highest CPU</option><option value="memory">Sort: highest memory</option>
            </select>
          </div>
          <Panel title="Fleet" subtitle={`${devices.length} matching workstations`} flush>
            <WorkstationTable devices={devices.slice(visibleOffset, visibleOffset + limit)} />
            <Paginator offset={visibleOffset} limit={limit} total={devices.length} onChange={setOffset}
              onLimitChange={size => { setLimit(size); setOffset(0); }} noun="workstations" />
          </Panel>
        </>
      )}
    </Page>
  );
}

export function LabsPage({ workstations = false }: { workstations?: boolean }) {
  const { snapshot } = useOverview();
  const alerted = new Set((snapshot?.alerts ?? []).map(alert => alert.device_id));
  const hands = new Set((snapshot?.help_queue ?? []).map(request => request.device_id));
  return (
    <Page section="Laboratories" title={workstations ? 'Lab View' : 'Laboratories'}
      detail={workstations ? 'A seat map of every lab. Red tiles have a security alert in the last 15 minutes; glowing amber seats have a raised hand.' : 'Laboratories and how many of their workstations are online.'}>
      <OverviewNotice />
      {snapshot && (
        <div className="sg-grid-2">
          {!snapshot.labs.length && <Panel title="No laboratories"><p className="sg-muted">No laboratories are assigned to your account.</p></Panel>}
          {snapshot.labs.map(lab => {
            const devices = snapshot.devices.filter(device => device.lab_id === lab.lab_id)
              .sort((a, b) => a.pc_number.localeCompare(b.pc_number, undefined, { numeric: true }));
            const online = devices.filter(device => device.online).length;
            return (
              <section key={lab.lab_id} className="sg-card sg-lab-card">
                <div className="sg-lab-top">
                  <div className="sg-card-head" style={{ margin: 0 }}><div><h2>{lab.name}</h2><p>{online} online of {devices.length} registered</p></div></div>
                  {lab.exam_mode ? <Pill tone="red" dot>Exam running</Pill> : <StatusPill status={lab.active ? 'Active' : 'Disabled'} />}
                </div>
                <Meter value={devices.length ? online / devices.length * 100 : 0} />
                {workstations && (devices.length ? (
                  <div className="sg-pc-grid">
                    {devices.map(device => (
                      <Link key={device.device_id} to={`/activity?device=${encodeURIComponent(device.device_id)}`}
                        className={`sg-pc${device.online ? ' on' : ''}${alerted.has(device.device_id) ? ' alert' : ''}${hands.has(device.device_id) ? ' hand' : ''}`}
                        title={`${device.device_name} · ${status(device)}${hands.has(device.device_id) ? ' · hand raised' : ''}`}>
                        {hands.has(device.device_id) ? <Hand size={22} /> : <Monitor size={22} />}{device.pc_number}
                        <small>{hands.has(device.device_id) ? 'Needs help' : device.online ? percent(device.latest_telemetry?.cpu_percent) : 'Offline'}</small>
                      </Link>
                    ))}
                  </div>
                ) : <p className="sg-muted">No workstations registered in this lab.</p>)}
              </section>
            );
          })}
        </div>
      )}
    </Page>
  );
}

export function SystemHealthPage() {
  const { snapshot, transport } = useOverview();
  const lastTelemetry = (snapshot?.devices ?? []).map(device => device.latest_telemetry?.collected_at ?? '').sort().pop();
  return (
    <Page section="Insights" title="System Health" detail="Checks reported by the backend itself, refreshed with every live update.">
      <OverviewNotice />
      {snapshot && (
        <>
          <Stats>
            <StatCard icon={Server} tone={snapshot.health.api === 'ok' ? 'green' : 'red'} label="API" value={snapshot.health.api === 'ok' ? 'Healthy' : snapshot.health.api} />
            <StatCard icon={Database} tone={snapshot.health.database === 'ok' ? 'green' : 'red'} label="Database" value={snapshot.health.database === 'ok' ? 'Healthy' : snapshot.health.database} hint={snapshot.health.schema_revision ? `Schema ${snapshot.health.schema_revision}` : undefined} />
            <StatCard icon={Radio} tone={transport === 'live' ? 'green' : transport === 'stale' ? 'amber' : 'blue'} label="Dashboard connection" value={transport === 'live' ? 'Live' : transport === 'polling' ? 'Polling' : transport === 'stale' ? 'Interrupted' : 'Connecting'} />
            <StatCard icon={Gauge} tone="violet" label="Snapshot processing" value={snapshot.health.response_time_ms == null ? '—' : `${snapshot.health.response_time_ms.toFixed(1)} ms`} />
          </Stats>
          <Panel title="Details">
            <dl className="sg-def">
              <div><dt>API process uptime</dt><dd>{snapshot.health.uptime_seconds == null ? 'Unavailable' : `${Math.floor(snapshot.health.uptime_seconds / 3600)} h ${Math.floor(snapshot.health.uptime_seconds % 3600 / 60)} min`}</dd></div>
              <div><dt>Latest server snapshot</dt><dd>{timestamp(snapshot.generated_at)}</dd></div>
              <div><dt>Latest workstation telemetry</dt><dd>{lastTelemetry ? relative(lastTelemetry) : 'None received'}</dd></div>
              <div><dt>Workstations reporting</dt><dd>{snapshot.counts.online} / {snapshot.counts.registered}</dd></div>
            </dl>
          </Panel>
        </>
      )}
    </Page>
  );
}

function csvCell(value: string | number) {
  let cell = String(value);
  if (typeof value === 'string' && /^[\s]*[=+\-@]/.test(cell)) cell = "'" + cell;
  return '"' + cell.replaceAll('"', '""') + '"';
}

function downloadWorkstations(devices: LiveDevice[]) {
  const columns = ['Workstation', 'Name', 'Laboratory', 'Status', 'Last check-in (UTC)', 'CPU %', 'Memory %', 'Disk %'];
  const values = devices.map(({ pc_number, device_name, lab_name, last_seen_at, latest_telemetry, ...device }) => [
    pc_number, device_name, lab_name, device.decommissioned_at ? 'Decommissioned' : device.online ? 'Online' : 'Offline',
    last_seen_at ?? '', latest_telemetry?.cpu_percent ?? '', latest_telemetry?.memory_percent ?? '', latest_telemetry?.disk_percent ?? '',
  ]);
  const csv = [columns, ...values].map(row => row.map(csvCell).join(',')).join('\r\n');
  const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
  const link = document.createElement('a');
  link.download = `smartlab-workstations-${new Date().toISOString().slice(0, 10)}.csv`;
  link.href = url;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

export function ReportsPage() {
  const { snapshot, transport } = useOverview();
  return (
    <Page section="Insights" title="Reports" detail="Download the current workstation snapshot as a spreadsheet-safe CSV file.">
      <OverviewNotice />
      {snapshot && (
        <Panel title="Workstation snapshot" subtitle={`${snapshot.devices.length} workstation records as of ${timestamp(snapshot.generated_at)}`}
          actions={<button type="button" className="sg-btn primary" disabled={!snapshot.devices.length || transport === 'stale'} onClick={() => downloadWorkstations(snapshot.devices)}><Download size={17} /> Download CSV</button>}>
          <p className="sg-muted">Includes PC number, name, laboratory, status, last check-in and latest CPU, memory and disk readings. Cells that start with formula characters are escaped.</p>
        </Panel>
      )}
    </Page>
  );
}

export function EnergyPage() {
  const { snapshot, transport } = useOverview();
  const [idle, setIdle] = useState('40');
  const [load, setLoad] = useState('120');
  const [hours, setHours] = useState('1');
  const [tariff, setTariff] = useState('');
  const freshAfter = snapshot ? Date.parse(snapshot.generated_at) - 120000 : 0;
  const samples = (snapshot?.devices ?? []).filter(device => device.online && device.latest_telemetry
    && Date.parse(device.latest_telemetry.collected_at) >= freshAfter);
  const cpu = samples.reduce((total, device) => total + Math.max(0, Math.min(100, device.latest_telemetry!.cpu_percent)), 0);
  const ready = idle !== '' && load !== '' && hours !== '' && Number(idle) >= 0 && Number(load) >= Number(idle)
    && Number(hours) > 0 && Number(hours) <= 24 && transport !== 'stale';
  const estimate = (samples.length * Number(idle) + (Number(load) - Number(idle)) * cpu / 100) * Number(hours) / 1000;
  const offline = (snapshot?.devices ?? []).filter(device => !device.online).length;
  return (
    <Page section="Insights" title="Energy Analytics" detail="Modeled energy use from live CPU load and your power assumptions. No meter is connected, so these are estimates.">
      <OverviewNotice />
      <Stats>
        <StatCard icon={Plug} tone="green" label="Online and sampled" value={samples.length} hint="Telemetry in the last 2 minutes" />
        <StatCard icon={Zap} tone="amber" label="Modeled energy" value={ready && samples.length ? `${estimate.toFixed(2)} kWh` : '—'} hint={`Over ${hours || '?'} h at current load`} />
        <StatCard icon={Activity} tone="violet" label="Fleet CPU load" value={samples.length ? `${(cpu / samples.length).toFixed(1)}%` : '—'} />
        <StatCard icon={Clock} tone="blue" label="Switched off / offline" value={offline} hint="Not drawing modeled power" />
      </Stats>
      <Panel title="Model assumptions" subtitle="Typical desktop PCs draw about 30–60 W idle and 100–200 W under full load.">
        <div className="sg-form">
          <label>Idle power per PC (W)<input type="number" min="0" value={idle} onChange={event => setIdle(event.target.value)} /></label>
          <label>Full-load power per PC (W)<input type="number" min={idle || '0'} value={load} onChange={event => setLoad(event.target.value)} /></label>
          <label>Duration (hours)<input type="number" min="0.1" max="24" step="0.1" value={hours} onChange={event => setHours(event.target.value)} /></label>
          <label>Tariff per kWh (optional)<input type="number" min="0" step="0.01" value={tariff} onChange={event => setTariff(event.target.value)} /></label>
        </div>
        {ready && samples.length > 0 && tariff && <p style={{ marginTop: 16 }}>Estimated cost: <span className="live-estimate">{(estimate * Number(tariff)).toFixed(2)}</span></p>}
        {!(ready && samples.length) && <p className="sg-notice info" style={{ marginTop: 16 }}><Timer size={18} />An estimate needs recent samples and valid power and duration values.</p>}
      </Panel>
    </Page>
  );
}

export function SettingsPage() {
  const session = useSession();
  return (
    <Page section="Administration" title="Settings" detail="Your browser session and dashboard connection.">
      <Panel title="Your session">
        <dl className="sg-def">
          <div><dt>Username</dt><dd>{session.username}</dd></div>
          <div><dt>Role</dt><dd>{roleLabels[session.role]}</dd></div>
          <div><dt>Session expires</dt><dd>{timestamp(session.expires_at)}</dd></div>
          <div><dt>Dashboard address</dt><dd>{window.location.origin}</dd></div>
        </dl>
      </Panel>
      <Panel title="Keyboard shortcuts">
        <dl className="sg-def">
          <div><dt>Search anything</dt><dd>Ctrl + K</dd></div>
          <div><dt>Open Lab Copilot</dt><dd>Ctrl + J</dd></div>
          <div><dt>Close dialogs</dt><dd>Esc</dd></div>
        </dl>
      </Panel>
      <Panel title="Safety">
        <p className="sg-notice info"><AlertTriangle size={18} />Sessions expire after 30 minutes and are revoked immediately when your role changes or your account is disabled.</p>
        <p className="sg-muted"><Building2 size={14} /> You only ever see laboratories assigned to your account.</p>
      </Panel>
    </Page>
  );
}
