import { useState } from 'react';
import type { ComponentType } from 'react';
import { Link, NavLink } from 'react-router-dom';
import {
  Building2, CalendarDays, ClipboardCheck, Cpu, GraduationCap, Hand, MemoryStick, Monitor, MonitorOff,
  RadioTower, ShieldAlert, ShieldCheck, Wifi,
} from 'lucide-react';
import LabHero from '../components/LabHero';
import { OverviewNotice, relative } from '../components/LiveUi';
import { useOverview } from '../services/live';
import { useSession } from '../services/session';
import type { LiveDevice } from '../types/live';

type Axis = { key: string; label: string; value: number | null; unit: string };

function mean(values: number[]) {
  return values.length ? values.reduce((sum, value) => sum + value, 0) / values.length : null;
}

/** Smooth closed curve through the radar points (Catmull-Rom converted to cubic Béziers). */
function smoothPath(points: [number, number][]) {
  const n = points.length;
  let d = `M${points[0][0].toFixed(1)},${points[0][1].toFixed(1)}`;
  for (let i = 0; i < n; i++) {
    const [p0, p1, p2, p3] = [points[(i - 1 + n) % n], points[i], points[(i + 1) % n], points[(i + 2) % n]];
    const c1 = [p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6];
    const c2 = [p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6];
    d += ` C${c1[0].toFixed(1)},${c1[1].toFixed(1)} ${c2[0].toFixed(1)},${c2[1].toFixed(1)} ${p2[0].toFixed(1)},${p2[1].toFixed(1)}`;
  }
  return `${d} Z`;
}

function Radar({ axes, center }: { axes: Axis[]; center: number }) {
  const size = 360;
  const mid = size / 2;
  const radius = 128;
  const angle = (index: number) => (Math.PI * 2 * index) / axes.length - Math.PI / 2;
  const at = (index: number, scale: number): [number, number] => [mid + Math.cos(angle(index)) * radius * scale, mid + Math.sin(angle(index)) * radius * scale];
  // Points alternate with inner "valleys" so the outline reads like the reference's star shape.
  const outline: [number, number][] = [];
  axes.forEach((axis, index) => {
    outline.push(at(index, 0.32 + 0.68 * Math.max(0.06, Math.min(1, (axis.value ?? 0) / 100))));
    const valley = angle(index) + Math.PI / axes.length;
    outline.push([mid + Math.cos(valley) * radius * 0.42, mid + Math.sin(valley) * radius * 0.42]);
  });
  return (
    <svg className="sg-radar" viewBox={`0 0 ${size} ${size}`} role="img" aria-label="Lab health radar">
      {[0.35, 0.65, 1].map(ring => <circle key={ring} cx={mid} cy={mid} r={radius * ring} className="ring" />)}
      <text x={mid} y={mid + 34} textAnchor="middle" className="big">{center}</text>
      <path d={smoothPath(outline)} className="shape" />
      {axes.map((axis, index) => {
        const [x, y] = at(index, 1.24);
        return (
          <g key={axis.key} className="axis">
            <text x={x} y={y - 6} textAnchor="middle" className="label">{axis.label}</text>
            <text x={x} y={y + 12} textAnchor="middle" className="value">{axis.value == null ? '—' : `${axis.value.toFixed(1)}${axis.unit}`}</text>
          </g>
        );
      })}
    </svg>
  );
}

function Tile({ icon: Icon, label, value, tone = 'glass' }: {
  icon?: ComponentType<{ size?: number; strokeWidth?: number }>; label: string; value: string | number; tone?: 'glass' | 'coral' | 'white';
}) {
  return (
    <div className={`sg-tile ${tone}`}>
      {Icon && <Icon size={24} strokeWidth={1.7} />}
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

const pills = [
  { to: '/computers', icon: Monitor, label: 'Workstations' },
  { to: '/labs', icon: Building2, label: 'Labs & Seat Map' },
  { to: '/labs?tab=command', icon: RadioTower, label: 'Command Center' },
  { to: '/attendance', icon: ClipboardCheck, label: 'Attendance' },
  { to: '/schedules', icon: CalendarDays, label: 'Schedules' },
];

type FeedTab = 'alerts' | 'help' | 'offline';

function deviceState(device: LiveDevice) {
  if (!device.online) return 'Offline';
  const idle = device.latest_activity?.idle_seconds;
  return idle != null && idle < 60 ? 'In use' : 'Idle';
}

export function DashboardStage() {
  const { snapshot } = useOverview();
  const account = useSession();
  const [labFilter, setLabFilter] = useState('');
  const [sort, setSort] = useState<'load' | 'seat' | 'recent'>('load');
  const [tab, setTab] = useState<FeedTab>('alerts');

  const labs = snapshot?.labs ?? [];
  const lab = labs.find(item => item.lab_id === labFilter);
  const devices = (snapshot?.devices ?? []).filter(device => !labFilter || device.lab_id === labFilter);
  const online = devices.filter(device => device.online);
  const live = online.map(device => device.latest_telemetry).filter((sample): sample is NonNullable<typeof sample> => Boolean(sample));
  const inUse = online.filter(device => deviceState(device) === 'In use').length;
  const alerts = (snapshot?.alerts ?? []).filter(alert => !labFilter || alert.lab_id === labFilter);
  const hands = (snapshot?.help_queue ?? []).filter(item => !labFilter || item.lab_id === labFilter);
  const cpu = mean(live.map(sample => sample.cpu_percent));
  const memory = mean(live.map(sample => sample.memory_percent));
  const disk = mean(live.map(sample => sample.disk_percent));
  const onlinePct = devices.length ? (online.length / devices.length) * 100 : null;
  const health = devices.length ? Math.max(0, 100 - alerts.filter(a => a.severity === 'HIGH').length * 15 - alerts.length * 3) : null;
  const exams = labs.filter(item => item.exam_mode && (!labFilter || item.lab_id === labFilter));

  const axes: Axis[] = [
    { key: 'online', label: 'ONLINE', value: onlinePct, unit: '%' },
    { key: 'cpu', label: 'CPU', value: cpu, unit: '%' },
    { key: 'mem', label: 'MEMORY', value: memory, unit: '%' },
    { key: 'disk', label: 'DISK', value: disk, unit: '%' },
    { key: 'use', label: 'IN USE', value: online.length ? (inUse / online.length) * 100 : null, unit: '%' },
    { key: 'health', label: 'HEALTH', value: health, unit: '' },
  ];

  const rows = [...devices].sort((a, b) => {
    const seat = a.pc_number.localeCompare(b.pc_number, undefined, { numeric: true });
    if (sort === 'seat') return seat;
    if (sort === 'recent') return (b.last_seen_at ?? '').localeCompare(a.last_seen_at ?? '') || seat;
    return (b.latest_telemetry?.cpu_percent ?? -1) - (a.latest_telemetry?.cpu_percent ?? -1) || seat;
  });

  return (
    <div className="sg-route sg-stage-route">
      <OverviewNotice />
      {snapshot && <section className="sg-stage" aria-label="Lab overview">
        <header className="sg-stage-top">
          <div className="sg-stage-logo" aria-hidden="true"><ShieldCheck size={26} strokeWidth={2.2} /></div>
          <nav className="sg-stage-pills" aria-label="Quick navigation">
            {pills.map(({ to, icon: Icon, label }) => (
              <NavLink key={to} to={to} title={label} aria-label={label} className={({ isActive }) => isActive ? 'is-active' : undefined}><Icon size={18} /></NavLink>
            ))}
          </nav>
          <label className="sg-stage-lab">
            <span className="sr-only">Laboratory</span>
            <select value={labFilter} onChange={event => setLabFilter(event.target.value)} aria-label="Laboratory">
              <option value="">All laboratories</option>
              {labs.map(item => <option key={item.lab_id} value={item.lab_id}>{item.name}</option>)}
            </select>
          </label>
          <div className="sg-stage-avatar" title={account.username}>{account.username.slice(0, 1).toUpperCase()}{alerts.length > 0 && <i />}</div>
        </header>

        <div className="sg-stage-hero">
          <div className="sg-stage-art"><LabHero online={online.length} total={devices.length} /></div>
          <div className="sg-stage-radar"><Radar axes={axes} center={online.length} /></div>
          <div className="sg-stage-side">
            <h1>{lab ? lab.name : 'SmartLab Guardian'}</h1>
            <p className="sg-stage-sub"><Building2 size={18} /> {lab ? 'Laboratory' : `${labs.length} laborator${labs.length === 1 ? 'y' : 'ies'}`} · Registered workstations {devices.length}</p>
            <div className="sg-tiles three">
              <Tile icon={Wifi} label="Online" value={online.length} tone="coral" />
              <Tile icon={MonitorOff} label="Offline" value={devices.length - online.length} />
              <Tile icon={ShieldCheck} label="Health" value={health == null ? '—' : `${health.toFixed(0)}%`} tone="white" />
            </div>
            <div className="sg-tiles two">
              <Tile icon={Cpu} label="Average CPU" value={cpu == null ? '—' : `${cpu.toFixed(1)}%`} />
              <Tile icon={MemoryStick} label="Average memory" value={memory == null ? '—' : `${memory.toFixed(1)}%`} />
              <Tile icon={Hand} label="Hands raised" value={hands.length} />
              <Tile icon={GraduationCap} label="Exam mode" value={exams.length ? `${exams.length} lab${exams.length > 1 ? 's' : ''}` : 'Off'} />
            </div>
          </div>
        </div>

        <div className="sg-stage-bottom">
          <div className="sg-glass-table">
            <div className="sg-glass-head">
              <h2>Workstation Stats</h2>
              <select value={sort} onChange={event => setSort(event.target.value as typeof sort)} aria-label="Sort workstations">
                <option value="load">By load</option><option value="seat">By seat</option><option value="recent">Most recent</option>
              </select>
            </div>
            <div className="sg-glass-scroll">
              <table>
                <thead><tr><th>Seat</th><th>Lab</th><th>Status</th><th>CPU</th><th>MEM</th><th>DISK</th><th>Last seen</th></tr></thead>
                <tbody>
                  {rows.slice(0, 40).map(device => (
                    <tr key={device.device_id}>
                      <td><Link to={`/activity?device=${encodeURIComponent(device.device_id)}`}><Monitor size={15} />{device.pc_number}</Link></td>
                      <td>{device.lab_name}</td>
                      <td><span className={`sg-dot-label ${deviceState(device).replace(' ', '-').toLowerCase()}`}>{deviceState(device)}</span></td>
                      <td>{device.latest_telemetry && device.online ? `${device.latest_telemetry.cpu_percent.toFixed(1)}%` : '—'}</td>
                      <td>{device.latest_telemetry && device.online ? `${device.latest_telemetry.memory_percent.toFixed(0)}%` : '—'}</td>
                      <td>{device.latest_telemetry && device.online ? `${device.latest_telemetry.disk_percent.toFixed(0)}%` : '—'}</td>
                      <td>{relative(device.last_seen_at)}</td>
                    </tr>
                  ))}
                  {!rows.length && <tr><td colSpan={7} className="sg-glass-empty">No workstations have registered yet. Install the agent on a lab PC to see it here.</td></tr>}
                </tbody>
              </table>
            </div>
          </div>

          <aside className="sg-feed" aria-label="Live feed">
            <div className="sg-feed-tabs" role="tablist">
              <span className="sg-feed-live">Live<i /></span>
              {([['alerts', `Alerts ${alerts.length}`], ['help', `Help ${hands.length}`], ['offline', `Offline ${devices.length - online.length}`]] as [FeedTab, string][]).map(([key, label]) => (
                <button key={key} type="button" role="tab" aria-selected={tab === key} className={tab === key ? 'sg-feed-tab is-active' : 'sg-feed-tab'} onClick={() => setTab(key)}>{label}</button>
              ))}
            </div>
            <div className="sg-feed-list">
              {tab === 'alerts' && (alerts.length ? alerts.slice(0, 8).map(alert => (
                <Link key={alert.id} to="/alerts" className={`sg-feed-card ${alert.severity === 'HIGH' ? 'high' : ''}`}>
                  <div className="sg-feed-icon"><ShieldAlert size={22} /></div>
                  <div><small>{relative(alert.recorded_at)}</small><strong>{alert.pc_number}</strong><span>{alert.detail}</span></div>
                  <em>{alert.severity === 'HIGH' ? 'HIGH' : 'WARN'}</em>
                </Link>
              )) : <p className="sg-feed-empty">No security alerts in the last 15 minutes.</p>)}
              {tab === 'help' && (hands.length ? hands.map(item => (
                <Link key={item.request_id} to="/help-queue" className="sg-feed-card help">
                  <div className="sg-feed-icon"><Hand size={22} /></div>
                  <div><small>Waiting {relative(item.created_at).replace(' ago', '')}</small><strong>{item.pc_number} · {item.windows_user ?? 'Student'}</strong><span>{item.message ?? 'Asked for help'}</span></div>
                  <em>{item.status === 'OPEN' ? 'NEW' : 'ON IT'}</em>
                </Link>
              )) : <p className="sg-feed-empty">No hands raised right now.</p>)}
              {tab === 'offline' && (devices.some(d => !d.online) ? devices.filter(d => !d.online).slice(0, 10).map(device => (
                <Link key={device.device_id} to={`/computers?lab=${encodeURIComponent(device.lab_id || device.lab_name)}`} className="sg-feed-card off">
                  <div className="sg-feed-icon"><MonitorOff size={22} /></div>
                  <div><small>Last seen {relative(device.last_seen_at)}</small><strong>{device.pc_number}</strong><span>{device.lab_name}</span></div>
                  <em>OFF</em>
                </Link>
              )) : <p className="sg-feed-empty">Every workstation is online.</p>)}
            </div>
          </aside>
        </div>
      </section>}
    </div>
  );
}
