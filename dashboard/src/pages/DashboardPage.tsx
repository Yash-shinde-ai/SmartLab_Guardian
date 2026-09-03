import { Activity, AlertTriangle, Bell, Check, Clock3, MonitorSmartphone, Sparkles, TriangleAlert, Zap } from 'lucide-react';
import { Area, AreaChart, CartesianGrid, Cell, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';

const workstationData = [
    { id: 'PC-01', state: 'ACTIVE', cpu: 65, ram: 62 },
    { id: 'PC-02', state: 'ACTIVE', cpu: 72, ram: 62 },
    { id: 'PC-03', state: 'IDLE', cpu: 18, ram: 71 },
    { id: 'PC-04', state: 'ACTIVE', cpu: 55, ram: 58 },
    { id: 'PC-05', state: 'ABSENT', cpu: 0, ram: 0 },
    { id: 'PC-06', state: 'IDLE', cpu: 25, ram: 34 },
    { id: 'PC-07', state: 'ACTIVE', cpu: 68, ram: 64 },
    { id: 'PC-08', state: 'OFFLINE', cpu: 0, ram: 0 },
    { id: 'PC-09', state: 'IDLE', cpu: 31, ram: 45 },
    { id: 'PC-10', state: 'ACTIVE', cpu: 45, ram: 50 },
    { id: 'PC-11', state: 'ABSENT', cpu: 0, ram: 0 },
    { id: 'PC-12', state: 'PROTECTED', cpu: 42, ram: 51 },
    { id: 'PC-13', state: 'ACTIVE', cpu: 63, ram: 60 },
    { id: 'PC-14', state: 'IDLE', cpu: 20, ram: 27 },
    { id: 'PC-15', state: 'ACTIVE', cpu: 56, ram: 54 },
    { id: 'PC-16', state: 'ACTIVE', cpu: 58, ram: 61 },
    { id: 'PC-17', state: 'IDLE', cpu: 15, ram: 24 },
    { id: 'PC-18', state: 'ABSENT', cpu: 0, ram: 0 },
    { id: 'PC-19', state: 'IDLE', cpu: 27, ram: 31 },
    { id: 'PC-20', state: 'ACTIVE', cpu: 71, ram: 58 },
    { id: 'PC-21', state: 'ACTIVE', cpu: 67, ram: 68 },
    { id: 'PC-22', state: 'OFFLINE', cpu: 0, ram: 0 },
    { id: 'PC-23', state: 'IDLE', cpu: 18, ram: 23 },
    { id: 'PC-24', state: 'ABSENT', cpu: 0, ram: 0 },
];

const kpiCards = [
    { label: 'TOTAL WORKSTATIONS', value: '48', tone: 'cyan', icon: <MonitorSmartphone size={17} /> },
    { label: 'ACTIVE', value: '16', tone: 'green', icon: <Activity size={17} /> },
    { label: 'IDLE', value: '18', tone: 'amber', icon: <Clock3 size={17} /> },
    { label: 'ABSENT / OFF', value: '10', tone: 'red', icon: <AlertTriangle size={17} /> },
    { label: 'ENERGY SAVED TODAY', value: '12.45 kWh', tone: 'cyan', icon: <Zap size={17} /> },
    { label: 'CO₂ REDUCED', value: '9.32 kg', tone: 'green', icon: <Sparkles size={17} /> },
];

const energyTrend = [
    { time: '12A', value: 4 },
    { time: '4A', value: 8 },
    { time: '8A', value: 11 },
    { time: '12P', value: 15 },
    { time: '4P', value: 18 },
    { time: '8P', value: 12 },
];

const distributionData = [
    { name: 'Active', value: 16, color: '#4ade80' },
    { name: 'Idle', value: 18, color: '#fbbf24' },
    { name: 'Absent/Off', value: 10, color: '#f87171' },
    { name: 'Offline', value: 4, color: '#94a3b8' },
];

const resourceUsage = [
    { name: 'PC-02', value: 72 },
    { name: 'PC-19', value: 71 },
    { name: 'PC-07', value: 68 },
    { name: 'PC-21', value: 67 },
];

const alerts = [
    { id: 'PC-05', text: 'Absent for more than 45 minutes', type: 'warning' },
    { id: 'PC-02', text: 'High CPU usage detected on PC-02', type: 'critical' },
    { id: 'Schedule', text: 'Schedule "Practical Session 3" starting soon', type: 'info' },
];

const systemHealth = ['Backend Server', 'Database', 'IoT Gateway', 'PC Agents'];

const legendItems = [
    { label: 'Active', color: '#4ade80' },
    { label: 'Idle', color: '#fbbf24' },
    { label: 'Absent/Off', color: '#f87171' },
    { label: 'Offline', color: '#94a3b8' },
    { label: 'Protected', color: '#60a5fa' },
];

const getStateClass = (state: string) => {
    switch (state) {
        case 'ACTIVE':
            return 'pc-card-active';
        case 'IDLE':
            return 'pc-card-idle';
        case 'ABSENT':
            return 'pc-card-absent';
        case 'OFFLINE':
            return 'pc-card-offline';
        case 'PROTECTED':
            return 'pc-card-protected';
        default:
            return 'pc-card-active';
    }
};

export default function DashboardPage() {
    return (
        <div className="dashboard-page">
            <div className="page-header-row">
                <div className="page-heading">
                    <h1>Dashboard</h1>
                    <div className="page-subtitle">Real-time overview of all laboratories and systems</div>
                </div>
                <button className="export-button">Export Report</button>
            </div>

            <div className="demo-pill">
                <span className="demo-pill__dot" />
                DEMO ENVIRONMENT
            </div>

            <div className="kpi-row">
                {kpiCards.map((card) => (
                    <div key={card.label} className={`kpi-card tone-${card.tone}`}>
                        <div className="kpi-topline">
                            <span>{card.label}</span>
                            <span className="kpi-icon">{card.icon}</span>
                        </div>
                        <div className="kpi-value">{card.value}</div>
                    </div>
                ))}
            </div>

            <div className="main-layout">
                <section className="panel-surface lab-panel">
                    <div className="panel-header">
                        <div className="panel-header__left">
                            <span className="eyebrow">Lab View</span>
                            <span className="heading-dash">—</span>
                            <h2>Computer Laboratory 1</h2>
                        </div>
                        <div className="panel-actions">
                            <div className="dropdown-chip">
                                <span>Computer Laboratory 1</span>
                                <span className="dropdown-caret">▾</span>
                            </div>
                            <button className="filter-button">Filter</button>
                        </div>
                    </div>

                    <div className="legend-row">
                        {legendItems.map((item) => (
                            <div key={item.label} className="legend-item">
                                <span className="legend-dot" style={{ background: item.color }} />
                                <span>{item.label}</span>
                            </div>
                        ))}
                    </div>

                    <div className="workstation-grid">
                        {workstationData.map((pc) => (
                            <button key={pc.id} className={`pc-card ${getStateClass(pc.state)}`}>
                                <div className="pc-card__top">
                                    <div className="pc-name">{pc.id}</div>
                                    <div className="pc-monitor"><MonitorSmartphone size={12} /></div>
                                </div>
                                <div className="pc-state">{pc.state}</div>
                                <div className="pc-metrics">
                                    <div><span>CPU</span><strong>{pc.cpu}%</strong></div>
                                    <div><span>RAM</span><strong>{pc.ram}%</strong></div>
                                </div>
                            </button>
                        ))}
                    </div>
                </section>

                <aside className="right-column">
                    <div className="panel-surface energy-panel">
                        <div className="panel-mini-header">
                            <span className="eyebrow">ENERGY CONSUMPTION</span>
                            <div className="dropdown-chip small">Today</div>
                        </div>
                        <div className="energy-total">12.45 <span>kWh</span></div>
                        <div className="energy-subtitle">Total Energy Saved</div>
                        <div className="energy-variance">+18.6% vs yesterday</div>
                        <div className="chart-wrap">
                            <ResponsiveContainer width="100%" height="100%">
                                <AreaChart data={energyTrend} margin={{ top: 10, right: 8, left: 0, bottom: 0 }}>
                                    <defs>
                                        <linearGradient id="energyFill" x1="0" y1="0" x2="0" y2="1">
                                            <stop offset="0%" stopColor="#60a5fa" stopOpacity={0.52} />
                                            <stop offset="100%" stopColor="#60a5fa" stopOpacity={0.04} />
                                        </linearGradient>
                                    </defs>
                                    <CartesianGrid stroke="#1f2a38" strokeDasharray="3 3" vertical={false} />
                                    <XAxis dataKey="time" tick={{ fill: '#8aa0ba', fontSize: 9 }} axisLine={false} tickLine={false} />
                                    <YAxis hide domain={[0, 20]} />
                                    <Tooltip
                                        contentStyle={{
                                            backgroundColor: '#091b2b',
                                            border: '1px solid rgba(148,163,184,0.25)',
                                            borderRadius: '10px',
                                            color: '#e5edf8',
                                        }}
                                    />
                                    <Area type="monotone" dataKey="value" stroke="#60a5fa" strokeWidth={2.2} fill="url(#energyFill)" />
                                </AreaChart>
                            </ResponsiveContainer>
                        </div>
                    </div>

                    <div className="panel-surface alert-panel">
                        <div className="panel-mini-header with-link">
                            <span className="eyebrow">RECENT ALERTS</span>
                            <button className="link-button">View All</button>
                        </div>
                        <div className="alert-list">
                            {alerts.map((alert) => (
                                <div key={alert.text} className="alert-item">
                                    <div className={`alert-icon ${alert.type}`}>
                                        {alert.type === 'warning' ? <TriangleAlert size={13} /> : alert.type === 'critical' ? <AlertTriangle size={13} /> : <Bell size={13} />}
                                    </div>
                                    <div className="alert-copy">
                                        <div className="alert-text">{alert.id}: {alert.text}</div>
                                    </div>
                                </div>
                            ))}
                        </div>
                    </div>

                    <div className="panel-surface health-panel">
                        <div className="panel-mini-header">
                            <span className="eyebrow">SYSTEM HEALTH</span>
                        </div>
                        <div className="health-list">
                            {systemHealth.map((system) => (
                                <div key={system} className="health-row">
                                    <span>{system}</span>
                                    <span className="health-check"><Check size={12} /> Healthy</span>
                                </div>
                            ))}
                        </div>
                    </div>
                </aside>
            </div>

            <div className="bottom-grid">
                <div className="panel-surface distribution-panel">
                    <div className="panel-mini-header with-link">
                        <span className="eyebrow">WORKSTATION STATUS DISTRIBUTION</span>
                        <button className="link-button">View All</button>
                    </div>

                    <div className="distribution-body">
                        <div className="donut-wrap">
                            <ResponsiveContainer width="100%" height="100%">
                                <PieChart>
                                    <Pie data={distributionData} cx="50%" cy="50%" innerRadius={30} outerRadius={52} paddingAngle={3} dataKey="value" stroke="none">
                                        {distributionData.map((entry) => (
                                            <Cell key={entry.name} fill={entry.color} />
                                        ))}
                                    </Pie>
                                </PieChart>
                            </ResponsiveContainer>
                        </div>

                        <div className="distribution-legend">
                            {distributionData.map((item) => (
                                <div key={item.name} className="distribution-item">
                                    <div className="distribution-label">
                                        <span className="legend-dot" style={{ background: item.color }} />
                                        <span>{item.name}</span>
                                    </div>
                                    <strong>{item.value}</strong>
                                </div>
                            ))}
                        </div>
                    </div>
                </div>

                <div className="panel-surface usage-panel">
                    <div className="panel-mini-header with-link">
                        <span className="eyebrow">TOP RESOURCE USAGE</span>
                        <button className="link-button">View All</button>
                    </div>

                    <div className="usage-list">
                        {resourceUsage.map((item) => (
                            <div key={item.name} className="usage-row">
                                <div className="usage-header">
                                    <span>{item.name}</span>
                                    <strong>{item.value}%</strong>
                                </div>
                                <div className="usage-bar-wrap">
                                    <div className="usage-bar" style={{ width: `${item.value}%` }} />
                                </div>
                            </div>
                        ))}
                    </div>
                </div>
            </div>
        </div>
    );
}
