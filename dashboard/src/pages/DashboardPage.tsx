import { Activity, AlertTriangle, Bell, Check, Clock3, MonitorSmartphone, Sparkles, TriangleAlert, Zap } from 'lucide-react';
import { Area, AreaChart, CartesianGrid, Cell, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { useCallback, useEffect, useState } from 'react';
import { ApiClient } from '../services/api';
import { useWebSocket } from '../hooks/useWebSocket';
import type { DashboardDevice } from '../types/models';
import type { WSEvent } from '../types/events';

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
            return 'pc-card-offline';
    }
};

export default function DashboardPage() {
    const [devices, setDevices] = useState<DashboardDevice[]>([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);

    const loadDevices = useCallback(async () => {
        try {
            setDevices(await ApiClient.getDevices());
        } catch (loadError) {
            setDevices([]);
            setError(loadError instanceof Error ? loadError.message : 'Unable to reach the backend.');
        } finally {
            setLoading(false);
        }
    }, []);

    useEffect(() => {
        void loadDevices();
    }, [loadDevices]);

    const handleWSEvent = useCallback((event: WSEvent) => {
        const targetDeviceId = event.device_id || event.data?.device_id;
        if (!targetDeviceId) return;

        setDevices((prevDevices) => {
            if (event.type === 'telemetry.updated' && event.data?.telemetry) {
                return prevDevices.map((d) =>
                    d.device_id === targetDeviceId
                        ? {
                              ...d,
                              telemetry: event.data.telemetry,
                              last_seen_at: event.data.last_seen_at ?? d.last_seen_at,
                          }
                        : d
                );
            }
            if (event.type === 'state.changed' && event.data?.state) {
                return prevDevices.map((d) =>
                    d.device_id === targetDeviceId
                        ? {
                              ...d,
                              state: event.data.state,
                          }
                        : d
                );
            }
            if (event.type === 'activity.updated' && event.data?.activity) {
                return prevDevices.map((d) =>
                    d.device_id === targetDeviceId
                        ? {
                              ...d,
                              activity: event.data.activity,
                              last_seen_at: event.data.last_seen_at ?? d.last_seen_at,
                          }
                        : d
                );
            }
            if (event.type === 'device.offline') {
                return prevDevices.map((d) =>
                    d.device_id === targetDeviceId
                        ? {
                              ...d,
                              state: 'OFFLINE',
                          }
                        : d
                );
            }
            if (event.type === 'device.online') {
                const existing = prevDevices.find((d) => d.device_id === targetDeviceId);
                if (existing) {
                    return prevDevices.map((d) =>
                        d.device_id === targetDeviceId
                            ? {
                                  ...d,
                                  last_seen_at: event.data.last_seen_at ?? d.last_seen_at,
                              }
                            : d
                    );
                }
                const newDevice: DashboardDevice = {
                    device_id: event.data.device_id,
                    pc_number: event.data.pc_number || event.data.device_id,
                    device_name: event.data.device_name || event.data.device_id,
                    lab_name: event.data.lab_name || '',
                    lab_id: event.data.lab_id || null,
                    last_seen_at: event.data.last_seen_at || null,
                    state: 'ACTIVE',
                    telemetry: null,
                    activity: null,
                };
                return [...prevDevices, newDevice];
            }
            return prevDevices;
        });
    }, []);

    const { connectionStatus } = useWebSocket(handleWSEvent);

    const retryLoadDevices = () => {
        setLoading(true);
        setError(null);
        void loadDevices();
    };

    const countByState = (state: string) => devices.filter((device) => device.state === state).length;
    const kpiCards = [
        { label: 'TOTAL WORKSTATIONS', value: String(devices.length), tone: 'cyan', icon: <MonitorSmartphone size={17} /> },
        { label: 'ACTIVE', value: String(countByState('ACTIVE')), tone: 'green', icon: <Activity size={17} /> },
        { label: 'IDLE', value: String(countByState('IDLE')), tone: 'amber', icon: <Clock3 size={17} /> },
        { label: 'ABSENT / OFF', value: String(countByState('ABSENT') + countByState('OFFLINE')), tone: 'red', icon: <AlertTriangle size={17} /> },
        { label: 'ENERGY SAVED TODAY', value: 'N/A', tone: 'cyan', icon: <Zap size={17} /> },
        { label: 'CO₂ REDUCED', value: 'N/A', tone: 'green', icon: <Sparkles size={17} /> },
    ];

    return (
        <div className="dashboard-page">
            <div className="page-header-row">
                <div className="page-heading">
                    <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
                        <h1>Dashboard</h1>
                        <div className="ws-status-badge" title={`Real-time Status: ${connectionStatus}`}>
                            <span className={`ws-status-dot ws-status-${connectionStatus.toLowerCase()}`} />
                            <span className="ws-status-text">{connectionStatus}</span>
                        </div>
                    </div>
                    <div className="page-subtitle">Real-time overview of all laboratories and systems</div>
                </div>
                <button className="export-button">Export Report</button>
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
                        {loading && <div className="empty-state"><MonitorSmartphone size={28} /><h3>Loading workstations</h3><p>Requesting current device data from the backend.</p></div>}
                        {!loading && error && <div className="empty-state"><TriangleAlert size={28} /><h3>Backend unavailable</h3><p>{error}</p><button className="empty-action-btn" onClick={retryLoadDevices}>Retry</button></div>}
                        {!loading && !error && devices.length === 0 && <div className="empty-state"><MonitorSmartphone size={28} /><h3>No workstations registered</h3><p>Register a workstation and start the agent to see live telemetry here.</p></div>}
                        {!loading && !error && devices.map((device) => (
                            <button key={device.device_id} className={`pc-card ${getStateClass(device.state)}`}>
                                <div className="pc-card__top">
                                    <div className="pc-name">{device.pc_number}</div>
                                    <div className="pc-monitor"><MonitorSmartphone size={12} /></div>
                                </div>
                                <div className="pc-state">{device.state}</div>
                                <div className="pc-metrics">
                                    <div><span>CPU</span><strong>{device.telemetry ? `${device.telemetry.cpu_percent}%` : 'N/A'}</strong></div>
                                    <div><span>RAM</span><strong>{device.telemetry ? `${device.telemetry.memory_percent}%` : 'N/A'}</strong></div>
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
