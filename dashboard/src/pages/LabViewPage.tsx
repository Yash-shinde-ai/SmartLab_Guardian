import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Activity, AlertTriangle, Bell, ChevronDown, Filter, Monitor, Search, ShieldCheck, Zap } from 'lucide-react';
import { ApiClient } from '../services/api';
import { useWebSocket } from '../hooks/useWebSocket';
import { formatIdleSeconds } from '../utils/formatIdleSeconds';
import type { DashboardDevice, Lab } from '../types/models';
import type { WSEvent } from '../types/events';

const stateClassMap: Record<string, string> = {
    ACTIVE: 'state-active',
    IDLE: 'state-idle',
    ABSENT: 'state-absent',
    OFFLINE: 'state-offline',
    PROTECTED: 'state-protected',
    UNKNOWN: 'state-idle',
};

const filterStates = ['All Status', 'ACTIVE', 'IDLE', 'ABSENT', 'OFFLINE', 'PROTECTED'];

function KpiCard({ label, value, detail, tone }: { label: string; value: string | number; detail: string; tone: string }) {
    const icons: Record<string, React.ReactNode> = {
        blue: <Monitor size={16} />,
        green: <Activity size={16} />,
        amber: <Bell size={16} />,
        red: <ShieldCheck size={16} />,
        purple: <ShieldCheck size={16} />,
        cyan: <Zap size={16} />,
    };

    return (
        <div className={`kpi-card tone-${tone}`}>
            <div className="kpi-meta">
                <span>{label}</span>
                <span className="kpi-icon">{icons[tone]}</span>
            </div>
            <div className="kpi-value">{value}</div>
            <div className="kpi-detail">{detail}</div>
        </div>
    );
}

function getEffectiveState(device: DashboardDevice): string {
    return (device.state || 'UNKNOWN').toUpperCase();
}

function WorkstationCard({ device }: { device: DashboardDevice }) {
    const telemetry = device.telemetry;
    const activity = device.activity;
    const stateKey = getEffectiveState(device);
    const isOffline = stateKey === 'OFFLINE';
    const isStale = isOffline || Boolean(telemetry?.is_stale);
    const stateClass = stateClassMap[stateKey] || 'state-offline';

    const cpu = telemetry?.cpu_percent != null ? Math.round(telemetry.cpu_percent) : null;
    const ram = telemetry?.memory_percent != null ? Math.round(telemetry.memory_percent) : null;
    const disk = telemetry?.disk_percent != null ? Math.round(telemetry.disk_percent) : null;
    const idleStr = isOffline ? 'Unavailable' : formatIdleSeconds(activity?.idle_seconds);

    return (
        <div className={`workstation-card ${stateClass}`}>
            <div className="card-topline">
                <div className="card-identity">
                    <span className="card-monitor"><Monitor size={12} /></span>
                    <span className="card-id">{device.pc_number}</span>
                </div>
            </div>
            <div className="card-state-dot-row">
                <span className="state-dot" />
                <span className="state-label">{stateKey}</span>
            </div>
            <div className="metric-stack">
                <div className="metric-row">
                    <span>CPU</span>
                    <span style={isStale ? { color: '#94a3b8', fontStyle: 'italic' } : undefined}>{cpu != null ? (isStale ? `${cpu}% (stale)` : `${cpu}%`) : 'Unavailable'}</span>
                </div>
                <div className="bar-track"><span style={{ width: `${!isStale && cpu != null ? Math.max(cpu, 4) : 0}%` }} /></div>
                <div className="metric-row">
                    <span>RAM</span>
                    <span style={isStale ? { color: '#94a3b8', fontStyle: 'italic' } : undefined}>{ram != null ? (isStale ? `${ram}% (stale)` : `${ram}%`) : 'Unavailable'}</span>
                </div>
                <div className="bar-track"><span style={{ width: `${!isStale && ram != null ? Math.max(ram, 4) : 0}%` }} /></div>
                <div className="metric-row">
                    <span>Disk</span>
                    <span style={isStale ? { color: '#94a3b8', fontStyle: 'italic' } : undefined}>{disk != null ? (isStale ? `${disk}% (stale)` : `${disk}%`) : 'Unavailable'}</span>
                </div>
                <div className="bar-track"><span style={{ width: `${!isStale && disk != null ? Math.max(disk, 4) : 0}%` }} /></div>
            </div>
            {device.intelligence?.explanation && (
                <div style={{ fontSize: '11px', marginTop: '6px', color: '#cbd5e1', lineHeight: '1.3' }} title={device.intelligence.reason}>
                    {device.intelligence.explanation}
                </div>
            )}
            <div className="card-footer">
                <span>Idle {idleStr}</span>
                <span>Presence: {isOffline ? 'UNKNOWN' : (device.intelligence?.presence || 'UNKNOWN')}</span>
            </div>
        </div>
    );
}

export default function LabViewPage() {
    const [devices, setDevices] = useState<DashboardDevice[]>([]);
    const [labs, setLabs] = useState<Lab[]>([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);
    const [selectedLabId, setSelectedLabId] = useState<string | null>(null);
    const [search, setSearch] = useState('');
    const [statusFilter, setStatusFilter] = useState('All Status');

    const loadData = useCallback(async () => {
        setLoading(true);
        setError(null);
        try {
            const [deviceList, labList] = await Promise.all([
                ApiClient.getDevices(),
                ApiClient.getLabs().catch(() => [] as Lab[]),
            ]);
            setDevices(deviceList.filter((d) => d.device_id !== 'WEB_DASHBOARD'));
            setLabs(labList);
        } catch (loadError) {
            setDevices([]);
            setError(loadError instanceof Error ? loadError.message : 'Unable to reach the backend.');
        } finally {
            setLoading(false);
        }
    }, []);

    useEffect(() => {
        void loadData();
        const interval = setInterval(() => {
            void loadData();
        }, 10000);
        return () => clearInterval(interval);
    }, [loadData]);

    const handleWSEvent = useCallback((event: WSEvent) => {
        const targetDeviceId = event.device_id || event.data?.device_id;
        if (!targetDeviceId) return;
        setDevices((current) => {
            if (event.type === 'device.offline') {
                return current.map((device) => device.device_id === targetDeviceId ? { ...device, state: 'OFFLINE' } : device);
            }
            if (event.type === 'status.snapshot') {
                return current.map((device) => device.device_id === targetDeviceId ? {
                    ...device,
                    state: event.data?.state || device.state,
                    intelligence: event.data?.intelligence ?? device.intelligence,
                    last_seen_at: event.data?.last_seen_at ?? device.last_seen_at,
                } : device);
            }
            if (event.type === 'device.online') {
                return current.map((device) => device.device_id === targetDeviceId ? {
                    ...device,
                    state: event.data?.state || (device.state === 'OFFLINE' ? 'ACTIVE' : device.state),
                    intelligence: event.data?.intelligence ?? device.intelligence,
                    last_seen_at: event.data?.last_seen_at ?? device.last_seen_at
                } : device);
            }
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

    useWebSocket(handleWSEvent);

    const counts = useMemo(() => {
        return devices.reduce<Record<string, number>>((result, device) => {
            const state = getEffectiveState(device);
            result[state] = (result[state] || 0) + 1;
            return result;
        }, {});
    }, [devices]);

    const filtered = useMemo(() => {
        return devices.filter((device) => {
            const matchesLab = !selectedLabId || device.lab_id === selectedLabId || device.lab_name === selectedLabId;
            const matchesSearch = !search || `${device.pc_number} ${device.device_name}`.toLowerCase().includes(search.toLowerCase());
            const matchesStatus = statusFilter === 'All Status' || getEffectiveState(device) === statusFilter.toUpperCase();
            return matchesLab && matchesSearch && matchesStatus;
        });
    }, [devices, selectedLabId, search, statusFilter]);

    const activeCount = counts.ACTIVE || 0;
    const idleCount = counts.IDLE || 0;
    const absentCount = (counts.ABSENT || 0) + (counts.OFFLINE || 0);
    const protectedCount = counts.PROTECTED || 0;
    const totalCount = devices.length;

    const activePct = totalCount ? Math.round((activeCount / totalCount) * 100) : 0;
    const idlePct = totalCount ? Math.round((idleCount / totalCount) * 100) : 0;
    const absentPct = totalCount ? Math.round((absentCount / totalCount) * 100) : 0;
    const protectedPct = totalCount ? Math.max(0, 100 - activePct - idlePct - absentPct) : 0;

    const donutGradient = totalCount > 0
        ? `conic-gradient(#4ade80 0% ${activePct}%, #fbbf24 ${activePct}% ${activePct + idlePct}%, #f87171 ${activePct + idlePct}% ${activePct + idlePct + absentPct}%, #60a5fa ${activePct + idlePct + absentPct}% 100%)`
        : `conic-gradient(#334155 0% 100%)`;

    const selectedLabName = useMemo(() => {
        if (!selectedLabId) return 'All Laboratories';
        const found = labs.find(l => l.lab_id === selectedLabId);
        return found ? found.name : selectedLabId;
    }, [labs, selectedLabId]);

    const kpis = [
        { label: 'Total Workstations', value: devices.length, detail: `Across ${labs.length || 1} Laboratories`, tone: 'blue' },
        { label: 'Active', value: activeCount, detail: totalCount ? `${activePct}% of total` : '0%', tone: 'green' },
        { label: 'Idle', value: idleCount, detail: totalCount ? `${idlePct}% of total` : '0%', tone: 'amber' },
        { label: 'Absent / Off', value: absentCount, detail: totalCount ? `${absentPct}% of total` : '0%', tone: 'red' },
        { label: 'Protected', value: protectedCount, detail: totalCount ? `${protectedPct}% of total` : '0%', tone: 'purple' },
        { label: 'Energy Saved Today', value: 'Unavailable', detail: 'Calculation engine unavailable', tone: 'cyan' },
    ];

    return (
        <div className="labview-page">
            <div className="labview-heading-row">
                <div>
                    <h1 className="labview-title">Lab View</h1>
                    <div className="labview-subtitle">Monitor laboratories and workstations using real backend telemetry</div>
                </div>
            </div>

            <div className="kpi-row">
                {kpis.map((kpi) => (
                    <KpiCard key={kpi.label} {...kpi} />
                ))}
            </div>

            <div className="labview-main-grid">
                <section className="lab-panel panel-surface">
                    <div className="lab-panel-header">
                        <div className="lab-heading-group">
                            <div className="lab-heading-label">{selectedLabName}</div>
                            <span className="lab-badge">Real Telemetry Data</span>
                        </div>
                        <div className="lab-controls">
                            <div className="select-pill">
                                <select
                                    value={selectedLabId || ''}
                                    onChange={(e) => setSelectedLabId(e.target.value || null)}
                                    aria-label="Filter by Laboratory"
                                    style={{ background: 'transparent', color: 'inherit', border: 'none', outline: 'none', cursor: 'pointer' }}
                                >
                                    <option value="" style={{ background: '#0f172a' }}>All Laboratories</option>
                                    {labs.map((lab) => (
                                        <option key={lab.lab_id} value={lab.lab_id} style={{ background: '#0f172a' }}>{lab.name}</option>
                                    ))}
                                </select>
                                <ChevronDown size={14} />
                            </div>

                            <div className="select-pill">
                                <Filter size={14} />
                                <select
                                    value={statusFilter}
                                    onChange={(e) => setStatusFilter(e.target.value)}
                                    aria-label="Filter by Status"
                                    style={{ background: 'transparent', color: 'inherit', border: 'none', outline: 'none', cursor: 'pointer' }}
                                >
                                    {filterStates.map((s) => (
                                        <option key={s} value={s} style={{ background: '#0f172a' }}>{s}</option>
                                    ))}
                                </select>
                            </div>

                            <div className="search-box">
                                <Search size={14} />
                                <input
                                    value={search}
                                    onChange={(e) => setSearch(e.target.value)}
                                    placeholder="Search workstation..."
                                    style={{ background: 'transparent', border: 'none', color: 'inherit', outline: 'none', width: '100%' }}
                                />
                            </div>
                        </div>
                    </div>

                    <div className="workstation-grid">
                        {loading && (
                            <div className="empty-state" style={{ gridColumn: '1 / -1', padding: '40px 0', textAlign: 'center' }}>
                                <Monitor size={28} style={{ margin: '0 auto 8px', color: '#94a3b8' }} />
                                <h3>Loading workstations</h3>
                                <p style={{ color: '#64748b' }}>Requesting current device data from the backend.</p>
                            </div>
                        )}

                        {!loading && error && (
                            <div className="empty-state" style={{ gridColumn: '1 / -1', padding: '40px 0', textAlign: 'center' }}>
                                <AlertTriangle size={28} style={{ margin: '0 auto 8px', color: '#f59e0b' }} />
                                <h3>Unable to load workstations</h3>
                                <p style={{ color: '#64748b' }}>{error}</p>
                                <button type="button" className="empty-action-btn" onClick={() => void loadData()}>Retry</button>
                            </div>
                        )}

                        {!loading && !error && filtered.length === 0 && (
                            <div className="empty-state" style={{ gridColumn: '1 / -1', padding: '40px 0', textAlign: 'center' }}>
                                <Monitor size={28} style={{ margin: '0 auto 8px', color: '#94a3b8' }} />
                                <h3>{devices.length === 0 ? 'No workstations registered' : 'No matching workstations'}</h3>
                                <p style={{ color: '#64748b' }}>{devices.length === 0 ? 'No registered device data is available.' : 'No backend device data matches the current filter.'}</p>
                            </div>
                        )}

                        {!loading && !error && filtered.map((device) => (
                            <WorkstationCard key={device.device_id} device={device} />
                        ))}
                    </div>
                </section>

                <aside className="lab-sidebar">
                    <div className="panel-surface sidebar-panel labs-panel">
                        <div className="panel-head">
                            <span className="panel-title">Laboratories</span>
                        </div>
                        <div className="lab-list">
                            {labs.length === 0 && (
                                <div style={{ fontSize: '11px', color: '#64748b', padding: '8px 0' }}>No laboratory data available</div>
                            )}
                            {labs.map((lab) => (
                                <div
                                    key={lab.lab_id}
                                    className={`lab-item ${selectedLabId === lab.lab_id ? 'selected' : ''}`}
                                    onClick={() => setSelectedLabId(selectedLabId === lab.lab_id ? null : lab.lab_id)}
                                    style={{ cursor: 'pointer' }}
                                >
                                    <div className="lab-name-block">
                                        <div className="lab-name">{lab.name}</div>
                                        <div className="lab-dept">{lab.description || 'Active Laboratory'}</div>
                                    </div>
                                    <div className="lab-count-badge">● {lab.total_devices}</div>
                                </div>
                            ))}
                        </div>
                    </div>

                    <div className="panel-surface sidebar-panel summary-panel">
                        <div className="panel-head compact-head">
                            <span className="panel-title">Lab Summary</span>
                        </div>
                        <div className="summary-layout">
                            <div className="donut-wrap">
                                <div className="donut-chart" style={{ background: donutGradient }} aria-label="Lab summary donut chart">
                                    <div className="donut-center">
                                        <strong>{totalCount}</strong>
                                        <span>Total PCs</span>
                                    </div>
                                </div>
                            </div>

                            <div className="summary-legend">
                                <div className="legend-row">
                                    <span className="legend-swatch green" /> <span>Active</span> <strong>{activeCount}</strong> <small>({activePct}%)</small>
                                </div>
                                <div className="legend-row">
                                    <span className="legend-swatch amber" /> <span>Idle</span> <strong>{idleCount}</strong> <small>({idlePct}%)</small>
                                </div>
                                <div className="legend-row">
                                    <span className="legend-swatch red" /> <span>Absent/Off</span> <strong>{absentCount}</strong> <small>({absentPct}%)</small>
                                </div>
                                <div className="legend-row">
                                    <span className="legend-swatch blue" /> <span>Protected</span> <strong>{protectedCount}</strong> <small>({protectedPct}%)</small>
                                </div>
                            </div>
                        </div>
                    </div>

                    <div className="panel-surface sidebar-panel actions-panel">
                        <div className="panel-head compact-head">
                            <span className="panel-title">Quick Actions</span>
                        </div>
                        <div className="action-list">
                            <button type="button" onClick={() => void loadData()}>Refresh Devices</button>
                        </div>
                    </div>
                </aside>
            </div>

            <div className="labview-footer">
                <div className="footer-text">Showing {filtered.length} of {devices.length} workstations</div>
            </div>
        </div>
    );
}
