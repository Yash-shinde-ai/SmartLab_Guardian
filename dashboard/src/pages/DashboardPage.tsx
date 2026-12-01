import { useCallback, useEffect, useMemo, useState } from 'react';
import { Activity, AlertTriangle, Bell, Clock3, MonitorSmartphone, Sparkles, TriangleAlert, Zap } from 'lucide-react';
import { Link } from 'react-router-dom';
import { ApiClient } from '../services/api';
import { useWebSocket } from '../hooks/useWebSocket';
import { formatIdleSeconds } from '../utils/formatIdleSeconds';
import type { DashboardDevice } from '../types/models';
import type { WSEvent } from '../types/events';

const stateColors: Record<string, string> = { ACTIVE: '#4ade80', IDLE: '#fbbf24', ABSENT: '#f87171', OFFLINE: '#94a3b8', PROTECTED: '#60a5fa', UNKNOWN: '#94a3b8' };
const getStateClass = (state: string) => `pc-card-${state.toLowerCase()}`;

function getEffectiveState(device: DashboardDevice): string {
    return (device.state || 'UNKNOWN').toUpperCase();
}

export default function DashboardPage() {
    const [devices, setDevices] = useState<DashboardDevice[]>([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);

    const loadDevices = useCallback(async () => {
        try {
            const all = await ApiClient.getDevices();
            setDevices(all.filter((d) => d.device_id !== 'WEB_DASHBOARD'));
            setError(null);
        } catch (loadError) {
            setDevices([]);
            setError(loadError instanceof Error ? loadError.message : 'Unable to reach the backend.');
        } finally {
            setLoading(false);
        }
    }, []);

    useEffect(() => {
        void loadDevices();
        const interval = setInterval(() => {
            void loadDevices();
        }, 10000);
        return () => clearInterval(interval);
    }, [loadDevices]);

    const handleWSEvent = useCallback((event: WSEvent) => {
        const targetDeviceId = event.device_id || event.data?.device_id;
        if (!targetDeviceId) return;
        setDevices((current) => {
            if (event.type === 'device.offline') return current.map((device) => device.device_id === targetDeviceId ? { ...device, state: 'OFFLINE' } : device);
            if (event.type === 'status.snapshot') return current.map((device) => device.device_id === targetDeviceId ? {
                ...device,
                state: event.data?.state || device.state,
                intelligence: event.data?.intelligence ?? device.intelligence,
                last_seen_at: event.data?.last_seen_at ?? device.last_seen_at
            } : device);
            if (event.type === 'device.online') return current.map((device) => device.device_id === targetDeviceId ? {
                ...device,
                state: event.data?.state || (device.state === 'OFFLINE' ? 'ACTIVE' : device.state),
                intelligence: event.data?.intelligence ?? device.intelligence,
                last_seen_at: event.data?.last_seen_at ?? device.last_seen_at
            } : device);
            return current.map((device) => {
                if (device.device_id !== targetDeviceId) return device;
                if (event.type === 'telemetry.updated' && event.data?.telemetry) {
                    return {
                        ...device,
                        state: device.state === 'OFFLINE' ? 'ACTIVE' : device.state,
                        telemetry: event.data.telemetry,
                        last_seen_at: event.data.last_seen_at ?? device.last_seen_at
                    };
                }
                if (event.type === 'activity.updated' && event.data?.activity) {
                    return {
                        ...device,
                        state: device.state === 'OFFLINE' ? 'ACTIVE' : device.state,
                        activity: event.data.activity,
                        last_seen_at: event.data.last_seen_at ?? device.last_seen_at
                    };
                }
                if (event.type === 'state.changed' && event.data?.state) {
                    return {
                        ...device,
                        state: event.data.state,
                        intelligence: event.data.intelligence ?? (device.intelligence ? { ...device.intelligence, state: event.data.state, explanation: event.data.explanation ?? event.data.reason } : null)
                    };
                }
                return device;
            });
        });
    }, []);

    const { connectionStatus } = useWebSocket(handleWSEvent);
    const counts = useMemo(() => devices.reduce<Record<string, number>>((result, device) => {
        const state = getEffectiveState(device);
        result[state] = (result[state] || 0) + 1;
        return result;
    }, {}), [devices]);
    const distribution = Object.entries(counts).map(([name, value]) => ({ name, value, color: stateColors[name] || stateColors.UNKNOWN }));
    const resourceUsage = devices.flatMap((device) => device.telemetry ? [
        { name: device.pc_number, lab: device.lab_name, metric: 'CPU', value: device.telemetry.cpu_percent },
        { name: device.pc_number, lab: device.lab_name, metric: 'RAM', value: device.telemetry.memory_percent },
        { name: device.pc_number, lab: device.lab_name, metric: 'Disk', value: device.telemetry.disk_percent },
    ] : []).sort((a, b) => b.value - a.value).slice(0, 5);

    return <div className="dashboard-page">
        <div className="page-header-row"><div className="page-heading"><div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}><h1>Dashboard</h1><div className="ws-status-badge" title={`Real-time Status: ${connectionStatus}`}><span className={`ws-status-dot ws-status-${connectionStatus.toLowerCase()}`} /><span className="ws-status-text">{connectionStatus}</span></div></div><div className="page-subtitle">Real-time overview from registered backend devices.</div></div></div>
        <div className="assistant-dashboard-cta">
            <div>
                <div className="assistant-dashboard-cta__eyebrow">Need technical assistance?</div>
                <div className="assistant-dashboard-cta__title">Ask SmartLab Intelligence</div>
            </div>
            <Link to="/assistant" className="assistant-dashboard-cta__button">Open Assistant →</Link>
        </div>
        <div className="kpi-row">{[
            ['TOTAL WORKSTATIONS', devices.length, 'cyan', <MonitorSmartphone key="total" size={17} />],
            ['ACTIVE', counts.ACTIVE || 0, 'green', <Activity key="active" size={17} />],
            ['IDLE', counts.IDLE || 0, 'amber', <Clock3 key="idle" size={17} />],
            ['ABSENT / OFF', (counts.ABSENT || 0) + (counts.OFFLINE || 0) + (counts.LIKELY_UNUSED || 0), 'red', <AlertTriangle key="absent" size={17} />],
            ['ENERGY SAVED TODAY', 'Unavailable', 'cyan', <Zap key="energy" size={17} />],
            ['CO₂ REDUCED', 'Unavailable', 'green', <Sparkles key="carbon" size={17} />],
        ].map(([label, value, tone, icon]) => <div key={label as string} className={`kpi-card tone-${tone}`}><div className="kpi-topline"><span>{label}</span><span className="kpi-icon">{icon}</span></div><div className="kpi-value">{value}</div></div>)}</div>

        <section className="panel-surface lab-panel"><div className="panel-header"><div className="panel-header__left"><span className="eyebrow">Lab View</span><span className="heading-dash">—</span><h2>Registered Workstations</h2></div></div><div className="workstation-grid">
            {loading && <div className="empty-state"><MonitorSmartphone size={28} /><h3>Loading workstations</h3><p>Requesting current device data from the backend.</p></div>}
            {!loading && error && <div className="empty-state"><TriangleAlert size={28} /><h3>Backend unavailable</h3><p>{error}</p><button className="empty-action-btn" onClick={() => { setLoading(true); void loadDevices(); }}>Retry</button></div>}
            {!loading && !error && devices.length === 0 && <div className="empty-state"><MonitorSmartphone size={28} /><h3>No workstations registered</h3><p>No registered device data is available.</p></div>}
            {!loading && !error && devices.map((device) => {
                const effectiveState = getEffectiveState(device);
                const isOffline = effectiveState === 'OFFLINE';
                const isStale = isOffline || Boolean(device.telemetry?.is_stale);
                return (
                    <div key={device.device_id} className={`pc-card ${getStateClass(effectiveState)}`}>
                        <div className="pc-card__top">
                            <div className="pc-name">{device.pc_number}</div>
                            <div className="pc-monitor"><MonitorSmartphone size={12} /></div>
                        </div>
                        <div className="pc-state-row" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                            <div className="pc-state">{effectiveState}</div>
                            <div style={{ fontSize: '10px', color: '#94a3b8' }}>Presence: {isOffline ? 'UNKNOWN' : (device.intelligence?.presence || 'UNKNOWN')}</div>
                        </div>
                        <div className="pc-metrics">
                            <div><span>CPU</span><strong style={isStale ? { color: '#94a3b8', fontStyle: 'italic' } : undefined}>{device.telemetry?.cpu_percent != null ? (isStale ? `${device.telemetry.cpu_percent}% (stale)` : `${device.telemetry.cpu_percent}%`) : 'Unavailable'}</strong></div>
                            <div><span>RAM</span><strong style={isStale ? { color: '#94a3b8', fontStyle: 'italic' } : undefined}>{device.telemetry?.memory_percent != null ? (isStale ? `${device.telemetry.memory_percent}% (stale)` : `${device.telemetry.memory_percent}%`) : 'Unavailable'}</strong></div>
                            <div><span>Disk</span><strong style={isStale ? { color: '#94a3b8', fontStyle: 'italic' } : undefined}>{device.telemetry?.disk_percent != null ? (isStale ? `${device.telemetry.disk_percent}% (stale)` : `${device.telemetry.disk_percent}%`) : 'Unavailable'}</strong></div>
                        </div>
                        {device.intelligence?.explanation && (
                            <div style={{ fontSize: '11px', marginTop: '6px', color: '#cbd5e1', lineHeight: '1.3' }} title={device.intelligence.reason}>
                                {device.intelligence.explanation}
                            </div>
                        )}
                        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '10px', marginTop: '6px', color: 'rgba(148, 163, 184, 0.8)' }}>
                            <span>Idle: {isOffline ? 'Unavailable' : formatIdleSeconds(device.activity?.idle_seconds)}</span>
                            <span>Workload: {isOffline ? 'UNKNOWN' : (device.intelligence?.workload_status || 'UNKNOWN')}</span>
                            <span>Seen: {device.last_seen_at ? new Date(device.last_seen_at).toLocaleTimeString() : 'N/A'}</span>
                        </div>
                    </div>
                );
            })}
        </div></section>

        <div className="bottom-grid"><div className="panel-surface distribution-panel"><div className="panel-mini-header"><span className="eyebrow">WORKSTATION STATUS DISTRIBUTION</span></div><div className="distribution-legend">{distribution.length === 0 && <span className="text-slate-500">Unavailable</span>}{distribution.map((item) => <div key={item.name} className="distribution-item"><div className="distribution-label"><span className="legend-dot" style={{ background: item.color }} /><span>{item.name}</span></div><strong>{item.value}</strong></div>)}</div></div>
            <div className="panel-surface usage-panel"><div className="panel-mini-header"><span className="eyebrow">TOP RESOURCE USAGE</span></div><div className="usage-list">{resourceUsage.length === 0 && <span className="text-slate-500">Telemetry unavailable</span>}{resourceUsage.map((item) => <div key={`${item.name}-${item.metric}`} className="usage-row"><div className="usage-header"><span>{item.name} {item.metric}</span><strong>{item.value}%</strong></div><div className="usage-bar-wrap"><div className="usage-bar" style={{ width: `${item.value}%` }} /></div></div>)}</div></div>
            <div className="panel-surface alert-panel"><div className="panel-mini-header"><span className="eyebrow">RECENT ALERTS</span></div><div className="alert-list"><div className="alert-item"><div className="alert-icon info"><Bell size={13} /></div><div className="alert-copy"><div className="alert-text">No alert API is available for this dashboard.</div></div></div></div></div>
            <div className="panel-surface health-panel"><div className="panel-mini-header"><span className="eyebrow">SYSTEM HEALTH</span></div><div className="health-list"><div className="health-row"><span>Backend API</span><span className="health-check">{error || connectionStatus !== 'LIVE' ? 'Unavailable' : 'Reachable'}</span></div><div className="health-row"><span>Realtime connection</span><span className="health-check">{connectionStatus}</span></div><div className="health-row"><span>Database / agents</span><span className="health-check">Not reported</span></div></div></div>
        </div>
    </div>;
}
