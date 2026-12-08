import { Link } from 'react-router-dom';
import { AlertTriangle, Building2, Database, Gauge, Hand, Monitor, Radio, Server } from 'lucide-react';
import {
  Meter, OverviewNotice, Page, Panel, Pill, StatCard, Stats, StatusPill, percent, relative, timestamp,
} from '../components/LiveUi';
import { useOverview } from '../services/live';
import { useSession } from '../services/session';
import { roleLabels } from '../layouts/DashboardLayout';
import type { LiveDevice } from '../types/live';

function status(device: LiveDevice) {
  if (device.decommissioned_at) return 'Decommissioned';
  return device.online ? 'Online' : 'Offline';
}

export function LabsPage({ workstations = false }: { workstations?: boolean }) {
  const { snapshot } = useOverview();
  const alerted = new Set((snapshot?.alerts ?? []).map(alert => alert.device_id));
  const hands = new Set((snapshot?.help_queue ?? []).map(request => request.device_id));
  return (
    <Page section="Laboratories" title={workstations ? 'Labs & Seat Map' : 'Laboratories'}
      detail={workstations ? 'Live laboratory seat map. Red tiles have a security alert in the last 15 minutes; glowing amber seats have a raised hand.' : 'Laboratories and how many of their workstations are online.'}>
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
      <Panel title="Safety & Privacy">
        <p className="sg-notice info"><AlertTriangle size={18} />Sessions expire after 30 minutes and are revoked immediately when your role changes or your account is disabled.</p>
        <p className="sg-muted"><Building2 size={14} /> You only ever see laboratories assigned to your account. Student OS usernames remain restricted to LAB_ADMIN and SUPER_ADMIN roles.</p>
      </Panel>
    </Page>
  );
}
