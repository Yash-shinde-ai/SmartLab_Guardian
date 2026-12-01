import { useCallback, useEffect, useMemo, useState } from 'react';
import { Activity, AlertTriangle, ChevronDown, Check, Eye, LayoutGrid, List, MonitorSmartphone, Search, X } from 'lucide-react';
import { ApiClient } from '../services/api';
import { useWebSocket } from '../hooks/useWebSocket';
import { formatIdleSeconds } from '../utils/formatIdleSeconds';
import type { DashboardDevice } from '../types/models';
import type { WSEvent } from '../types/events';

type ResourceFilter = 'Resource: All' | 'High CPU' | 'High Memory' | 'High Disk';
const states = ['All Status', 'ACTIVE', 'IDLE', 'ABSENT', 'OFFLINE', 'PROTECTED'];

function CustomSelect({ value, options, onChange }: { value: string; options: string[]; onChange: (value: string) => void }) {
    const [open, setOpen] = useState(false);
    return (
        <div className="workstation-select">
            <button type="button" className="workstation-select__button" onClick={() => setOpen((current) => !current)}>
                <span>{value}</span><ChevronDown size={14} />
            </button>
            {open && <div className="workstation-select__menu">
                {options.map((option) => <button type="button" key={option} onClick={() => { onChange(option); setOpen(false); }}>{option}{option === value && <Check size={14} />}</button>)}
            </div>}
        </div>
    );
}

function getEffectiveState(device: DashboardDevice): string {
    return (device.state || 'UNKNOWN').toUpperCase();
}

function isTelemetryStale(device: DashboardDevice): boolean {
    if (device.telemetry?.is_stale) return true;
    if (getEffectiveState(device) === 'OFFLINE') return true;
    return false;
}

function ProgressBar({ value }: { value: number | null }) {
    return <div className="resource-bar resource-bar--blue"><span style={{ width: value === null ? '0%' : `${Math.min(100, Math.max(0, value))}%` }} /></div>;
}

function Metric({ label, value, isStale }: { label: string; value: number | null; isStale?: boolean }) {
    const displayValue = value === null ? 'Unavailable' : isStale ? `${value}% (stale)` : `${value}%`;
    return (
        <div className="workstation-metric">
            <div>
                <span>{label}</span>
                <strong style={isStale ? { color: '#94a3b8', fontStyle: 'italic' } : undefined}>{displayValue}</strong>
            </div>
            <ProgressBar value={isStale ? null : value} />
        </div>
    );
}

function DeviceCard({ device, onDetails }: { device: DashboardDevice; onDetails: (device: DashboardDevice) => void }) {
    const telemetry = device.telemetry;
    const activity = device.activity;
    const effectiveState = getEffectiveState(device);
    const isOffline = effectiveState === 'OFFLINE';
    const stale = isTelemetryStale(device);

    return (
        <article className={`workstation-card workstation-${effectiveState.toLowerCase()}`}>
            <div className="workstation-card__header"><div className="workstation-card__identity"><span className="workstation-card__icon"><MonitorSmartphone size={16} /></span><strong>{device.pc_number}</strong></div><button type="button" className="card-more" aria-label={`View ${device.pc_number}`} onClick={() => onDetails(device)}><Eye size={15} /></button></div>
            <div className="workstation-card__state"><span className="state-pulse" />{effectiveState}</div>
            <div className="workstation-card__lab">{device.lab_name || 'Laboratory unavailable'}</div>
            <div className="workstation-metrics">
                <Metric label="CPU" value={telemetry?.cpu_percent ?? null} isStale={stale} />
                <Metric label="RAM" value={telemetry?.memory_percent ?? null} isStale={stale} />
                <Metric label="Disk" value={telemetry?.disk_percent ?? null} isStale={stale} />
            </div>
            {device.intelligence?.explanation && (
                <div style={{ fontSize: '11px', marginTop: '6px', color: '#cbd5e1', lineHeight: '1.3' }} title={device.intelligence.reason}>
                    {device.intelligence.explanation}
                </div>
            )}
            <div className="workstation-card__presence" style={{ display: 'flex', justifyContent: 'space-between', fontSize: '11px' }}>
                <span><Activity size={13} style={{ display: 'inline', marginRight: '3px' }} /> Idle: {isOffline ? 'Unavailable' : formatIdleSeconds(activity?.idle_seconds)}</span>
                <span>Presence: {isOffline ? 'UNKNOWN' : (device.intelligence?.presence || 'UNKNOWN')}</span>
            </div>
            <div className="workstation-card__updated" style={{ display: 'flex', justifyContent: 'space-between', fontSize: '10px' }}>
                <span>Workload: {isOffline ? 'UNKNOWN' : (device.intelligence?.workload_status || 'UNKNOWN')}</span>
                <span>Seen: {device.last_seen_at ? new Date(device.last_seen_at).toLocaleTimeString() : 'Unavailable'}</span>
            </div>
        </article>
    );
}

export default function Computers() {
    const [devices, setDevices] = useState<DashboardDevice[]>([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);
    const [search, setSearch] = useState('');
    const [status, setStatus] = useState('All Status');
    const [resource, setResource] = useState<ResourceFilter>('Resource: All');
    const [viewMode, setViewMode] = useState<'grid' | 'list'>('grid');
    const [selected, setSelected] = useState<DashboardDevice | null>(null);

    const loadDevices = useCallback(async () => {
        setLoading(true);
        setError(null);
        try {
            const all = await ApiClient.getDevices();
            setDevices(all.filter((d) => d.device_id !== 'WEB_DASHBOARD'));
        }
        catch (loadError) { setDevices([]); setError(loadError instanceof Error ? loadError.message : 'Unable to load workstations.'); }
        finally { setLoading(false); }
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

    const filtered = useMemo(() => devices.filter((device) => {
        const effectiveState = getEffectiveState(device);
        const text = `${device.pc_number} ${device.device_name} ${device.lab_name}`.toLowerCase();
        const telemetry = device.telemetry;
        const matchesResource = resource === 'Resource: All'
            || (resource === 'High CPU' && (telemetry?.cpu_percent ?? -1) > 80)
            || (resource === 'High Memory' && (telemetry?.memory_percent ?? -1) > 80)
            || (resource === 'High Disk' && (telemetry?.disk_percent ?? -1) > 80);
        return text.includes(search.toLowerCase()) && (status === 'All Status' || effectiveState === status) && matchesResource;
    }), [devices, resource, search, status]);

    const counts = devices.reduce<Record<string, number>>((result, device) => {
        const effectiveState = getEffectiveState(device);
        result[effectiveState] = (result[effectiveState] || 0) + 1;
        return result;
    }, {});
    const highResource = devices.filter((device) => (device.telemetry?.cpu_percent ?? -1) > 80 || (device.telemetry?.memory_percent ?? -1) > 80 || (device.telemetry?.disk_percent ?? -1) > 80).length;

    return <div className="workstations-page">
        <div className="workstations-page__header"><div><div className="workstations-page__eyebrow"><span className="live-dot" /> Backend device data</div><h1>Workstations</h1><p>Current device and telemetry data from SmartLab Guardian.</p></div></div>
        <div className="workstation-stats">
            {[['Total Workstations', devices.length], ['Active', counts.ACTIVE || 0], ['Idle', counts.IDLE || 0], ['Absent / Offline', (counts.ABSENT || 0) + (counts.OFFLINE || 0)], ['Protected', counts.PROTECTED || 0], ['High Resource Usage', highResource]].map(([label, value]) => <div className="workstation-stat workstation-stat--cyan" key={label as string}><div className="workstation-stat__top"><span>{label}</span><MonitorSmartphone size={18} /></div><strong>{value}</strong><small>Reported by backend</small></div>)}
        </div>
        <section className="fleet-panel"><div className="fleet-panel__header"><div><h2>Workstation Fleet</h2><p>Only registered devices returned by the backend are shown.</p></div><span className="fleet-count">{filtered.length} machines</span></div>
            <div className="workstation-filters"><div className="workstation-search"><Search size={16} /><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search workstation..." /></div><CustomSelect value={status} options={states} onChange={setStatus} /><CustomSelect value={resource} options={['Resource: All', 'High CPU', 'High Memory', 'High Disk']} onChange={(value) => setResource(value as ResourceFilter)} /><div className="view-toggle"><button type="button" className={viewMode === 'grid' ? 'active' : ''} onClick={() => setViewMode('grid')} aria-label="Grid view"><LayoutGrid size={16} /></button><button type="button" className={viewMode === 'list' ? 'active' : ''} onClick={() => setViewMode('list')} aria-label="List view"><List size={16} /></button></div></div>
            {loading && <div className="empty-fleet"><MonitorSmartphone size={42} /><strong>Loading workstations...</strong></div>}
            {!loading && error && <div className="empty-fleet"><AlertTriangle size={42} /><strong>Unable to load workstations</strong><p>{error}</p><button type="button" className="empty-action-btn" onClick={() => void loadDevices()}>Retry</button></div>}
            {!loading && !error && filtered.length === 0 && <div className="empty-fleet"><MonitorSmartphone size={42} /><strong>No matching workstations</strong><p>No backend device data matches the current filters.</p></div>}
            {!loading && !error && filtered.length > 0 && <div className={viewMode === 'grid' ? 'workstation-grid' : 'workstation-list'}>{filtered.map((device) => <DeviceCard key={device.device_id} device={device} onDetails={setSelected} />)}</div>}
        </section>
        {selected && (
            <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4" role="dialog" aria-modal="true">
                <div className="w-full max-w-lg rounded-xl border border-slate-700 bg-slate-900 p-6 text-slate-100 shadow-2xl">
                    <div className="flex items-center justify-between border-b border-slate-800 pb-3">
                        <div className="flex items-center gap-2">
                            <MonitorSmartphone className="text-cyan-400" size={20} />
                            <h2 className="text-lg font-bold text-white">{selected.pc_number} - {selected.device_name}</h2>
                        </div>
                        <button type="button" onClick={() => setSelected(null)} className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-white" aria-label="Close dialog">
                            <X size={18} />
                        </button>
                    </div>

                    <div className="mt-4 space-y-3 text-sm">
                        <div className="grid grid-cols-2 gap-2 rounded-lg bg-slate-800/60 p-3">
                            <div><span className="text-slate-400 text-xs">Device ID:</span> <div className="font-semibold text-slate-200">{selected.device_id}</div></div>
                            <div><span className="text-slate-400 text-xs">Laboratory:</span> <div className="font-semibold text-slate-200">{selected.lab_name}</div></div>
                            <div><span className="text-slate-400 text-xs">Status:</span> <div className="font-semibold text-emerald-400">{getEffectiveState(selected)}</div></div>
                            <div><span className="text-slate-400 text-xs">Last Seen:</span> <div className="font-semibold text-slate-200">{selected.last_seen_at ? new Date(selected.last_seen_at).toLocaleTimeString() : 'Unavailable'}</div></div>
                        </div>

                        {/* Explainable Intelligence & Safety Decision */}
                        <div className="rounded-lg bg-indigo-950/40 border border-indigo-800/40 p-3 space-y-2">
                            <div className="text-xs font-bold uppercase tracking-wider text-indigo-300">Explainable Workstation Intelligence</div>
                            <div className="flex justify-between items-center text-xs">
                                <span className="text-slate-400">Calculated State</span>
                                <strong className="text-cyan-300">{getEffectiveState(selected)}</strong>
                            </div>
                            <div className="flex justify-between items-center text-xs">
                                <span className="text-slate-400">Safety Decision</span>
                                <strong className="text-emerald-300">{selected.intelligence?.decision || 'KEEP_ON'}</strong>
                            </div>
                            <div className="text-xs">
                                <span className="text-slate-400">Reason / Explanation:</span>
                                <div className="text-slate-200 mt-0.5 p-1.5 bg-slate-900/60 rounded border border-slate-800 leading-relaxed">
                                    {selected.intelligence?.explanation || selected.intelligence?.reason || 'Workstation status active.'}
                                </div>
                            </div>
                            <div className="grid grid-cols-2 gap-2 text-xs pt-1 border-t border-slate-800/60">
                                <div>
                                    <span className="text-slate-400">Presence Status:</span>
                                    <div className="font-medium text-slate-300">{getEffectiveState(selected) === 'OFFLINE' ? 'UNKNOWN' : (selected.intelligence?.presence || 'UNKNOWN')}</div>
                                </div>
                                <div>
                                    <span className="text-slate-400">Workload:</span>
                                    <div className="font-medium text-slate-300">{getEffectiveState(selected) === 'OFFLINE' ? 'UNKNOWN' : (selected.intelligence?.workload_status || 'UNKNOWN')}</div>
                                </div>
                                <div>
                                    <span className="text-slate-400">Confidence Score:</span>
                                    <div className="font-medium text-slate-400">Unavailable (not fabricated)</div>
                                </div>
                                <div>
                                    <span className="text-slate-400">Missing / Unverified:</span>
                                    <div className="font-medium text-slate-400">{selected.intelligence?.missing_signals?.length ? selected.intelligence.missing_signals.join(', ') : 'None'}</div>
                                </div>
                            </div>
                        </div>

                        <div className="rounded-lg bg-slate-800/60 p-3 space-y-2">
                            <div className="text-xs font-bold uppercase tracking-wider text-slate-400">Live Hardware Metrics</div>
                            <div className="flex justify-between items-center">
                                <span>CPU Usage</span>
                                <strong className="text-cyan-400">{selected.telemetry?.cpu_percent != null ? (isTelemetryStale(selected) ? `${selected.telemetry.cpu_percent}% (stale)` : `${selected.telemetry.cpu_percent}%`) : 'Unavailable'}</strong>
                            </div>
                            <div className="flex justify-between items-center">
                                <span>RAM Usage</span>
                                <strong className="text-blue-400">{selected.telemetry?.memory_percent != null ? (isTelemetryStale(selected) ? `${selected.telemetry.memory_percent}% (stale)` : `${selected.telemetry.memory_percent}%`) : 'Unavailable'}</strong>
                            </div>
                            <div className="flex justify-between items-center">
                                <span>Disk Usage</span>
                                <strong className="text-indigo-400">{selected.telemetry?.disk_percent != null ? (isTelemetryStale(selected) ? `${selected.telemetry.disk_percent}% (stale)` : `${selected.telemetry.disk_percent}%`) : 'Unavailable'}</strong>
                            </div>
                            <div className="flex justify-between items-center">
                                <span>User Idle Time</span>
                                <strong className="text-amber-400">{getEffectiveState(selected) === 'OFFLINE' ? 'Unavailable' : formatIdleSeconds(selected.activity?.idle_seconds)}</strong>
                            </div>
                            <div className="flex justify-between items-center">
                                <span>System Uptime</span>
                                <strong className="text-slate-200">{selected.telemetry?.uptime_seconds != null ? `${(selected.telemetry.uptime_seconds / 3600).toFixed(1)} hours` : 'Unavailable'}</strong>
                            </div>
                        </div>
                    </div>

                    <button type="button" className="empty-action-btn mt-5 w-full" onClick={() => setSelected(null)}>Close</button>
                </div>
            </div>
        )}
    </div>;
}
