import { type FormEvent, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Activity, AlertTriangle, ChevronDown, Check, Clipboard, Clock, Copy, Cpu, Eye, KeyRound, Layers, LayoutGrid, List, MonitorSmartphone, MoreHorizontal, Pencil, Plus, RefreshCw, Search, ShieldCheck, Trash2, WifiOff, X } from 'lucide-react';
import { ApiClient } from '../services/api';
import { useWebSocket } from '../hooks/useWebSocket';
import { formatIdleSeconds } from '../utils/formatIdleSeconds';
import type { DashboardDevice, Lab, MaintenanceRecord, WorkstationEnrollment, WorkstationEnrollmentIssue, WorkstationEnrollmentState } from '../types/models';
import type { IssuedCredential } from '../types/live';
import type { WSEvent } from '../types/events';
import './Computers.css';

type ResourceFilter = 'Resource: All' | 'High CPU' | 'High Memory' | 'High Disk';
type WorkstationSort = 'Sort: Workstation A-Z' | 'Sort: Last contact newest' | 'Sort: State';
type EnrollmentRetryTarget = Pick<DashboardDevice, 'device_id' | 'device_name' | 'pc_number' | 'lab_id' | 'lab_name'>;
type EnrollmentIssueSummary = Omit<WorkstationEnrollmentIssue, 'enrollment_code'>;
const states = ['All Status', 'ACTIVE', 'IDLE', 'BACKGROUND_WORK', 'LIKELY_UNUSED', 'ABSENT', 'OFFLINE', 'WARNING', 'SHUTDOWN_PENDING', 'UNKNOWN'];
const retryableEnrollmentStates: WorkstationEnrollmentState[] = ['NOT_ENROLLED', 'ENROLLING', 'FAILED', 'REVOKED'];
const TELEMETRY_FRESHNESS_MS = 30_000;
const enrollmentStates = new Set<WorkstationEnrollmentState>([
    'NOT_ENROLLED',
    'PENDING',
    'ENROLLING',
    'ACTIVE',
    'FAILED',
    'REVOKED',
]);

function isWorkstationEnrollmentState(value: unknown): value is WorkstationEnrollmentState {
    return typeof value === 'string' && enrollmentStates.has(value as WorkstationEnrollmentState);
}

function getDisplayedEnrollmentStatus(enrollment: WorkstationEnrollment): WorkstationEnrollmentState {
    if (enrollment.status !== 'PENDING') return enrollment.status;
    const expiresAt = enrollment.expires_at ? Date.parse(enrollment.expires_at) : Number.NaN;
    return Number.isFinite(expiresAt) && expiresAt > Date.now() ? 'PENDING' : 'FAILED';
}

function EnrollmentProgressSteps({ status }: { status: WorkstationEnrollmentState }) {
    type ProgressState = 'done' | 'current' | 'error' | 'pending';
    const steps: { key: string; label: string; state: ProgressState }[] = [
        {
            key: 'registered',
            label: 'Registered',
            state: 'done',
        },
        {
            key: 'issued',
            label: 'Code Issued',
            state: status === 'PENDING'
                ? 'current'
                : ['ENROLLING', 'ACTIVE', 'REVOKED'].includes(status)
                    ? 'done'
                    : status === 'FAILED'
                        ? 'error'
                        : 'pending',
        },
        {
            key: 'exchanged',
            label: 'Credential Exchanged',
            state: ['ENROLLING', 'ACTIVE', 'REVOKED'].includes(status) ? 'done' : 'pending',
        },
        {
            key: 'active',
            label: 'Verified Active',
            state: status === 'ACTIVE'
                ? 'done'
                : status === 'ENROLLING'
                    ? 'current'
                    : status === 'REVOKED'
                        ? 'error'
                        : 'pending',
        },
    ] as const;

    const dotClass = {
        done: 'sg-ws-progress-dot--done',
        current: 'sg-ws-progress-dot--current',
        error: 'sg-ws-progress-dot--error',
        pending: 'sg-ws-progress-dot--pending',
    };

    const textStyle = {
        done: { color: '#15803D', fontWeight: 600 },
        current: { color: '#3730A3', fontWeight: 700 },
        error: { color: '#DC2626', fontWeight: 600 },
        pending: { color: '#64748B' },
    } as const;

    return (
        <div className="sg-ws-progress-box" aria-label="Enrollment progress">
            <div className="sg-ws-progress-title">
                Enrollment progress
            </div>
            <ol className="sg-ws-progress-list">
                {steps.map((step, idx) => (
                    <li key={step.key} className="sg-ws-progress-item">
                        <span className={`sg-ws-progress-dot ${dotClass[step.state]}`}>
                            {step.state === 'done' ? '✓' : idx + 1}
                        </span>
                        <span style={textStyle[step.state]}>{step.label}</span>
                    </li>
                ))}
            </ol>
        </div>
    );
}

const enrollmentTone: Record<WorkstationEnrollmentState, string> = {
    NOT_ENROLLED: 'sg-ws-enroll-pill sg-ws-enroll-pill--not_enrolled',
    PENDING: 'sg-ws-enroll-pill sg-ws-enroll-pill--pending',
    ENROLLING: 'sg-ws-enroll-pill sg-ws-enroll-pill--enrolling',
    ACTIVE: 'sg-ws-enroll-pill sg-ws-enroll-pill--active',
    FAILED: 'sg-ws-enroll-pill sg-ws-enroll-pill--failed',
    REVOKED: 'sg-ws-enroll-pill sg-ws-enroll-pill--revoked',
};

function CustomSelect({ value, options, onChange }: { value: string; options: string[]; onChange: (value: string) => void }) {
    const [open, setOpen] = useState(false);
    const containerRef = useRef<HTMLDivElement>(null);

    useEffect(() => {
        if (!open) return;
        const onPointerDown = (event: MouseEvent) => {
            if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
                setOpen(false);
            }
        };
        const onKeyDown = (event: KeyboardEvent) => {
            if (event.key === 'Escape') setOpen(false);
        };
        document.addEventListener('mousedown', onPointerDown);
        window.addEventListener('keydown', onKeyDown);
        return () => {
            document.removeEventListener('mousedown', onPointerDown);
            window.removeEventListener('keydown', onKeyDown);
        };
    }, [open]);

    return (
        <div className="workstation-select" ref={containerRef}>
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
    if (!device.telemetry || device.telemetry.is_stale) return true;
    if (getEffectiveState(device) === 'OFFLINE') return true;
    const collectedAt = Date.parse(device.telemetry.collected_at);
    const age = Date.now() - collectedAt;
    return !Number.isFinite(collectedAt) || age > TELEMETRY_FRESHNESS_MS || age < -TELEMETRY_FRESHNESS_MS;
}

function formatLastContact(value: string | null): string {
    if (!value) return 'No authenticated heartbeat recorded';
    const timestamp = Date.parse(value);
    if (!Number.isFinite(timestamp)) return 'Heartbeat time unavailable';
    const ageSeconds = Math.max(0, Math.floor((Date.now() - timestamp) / 1000));
    if (ageSeconds < 60) return 'Last contact less than a minute ago';
    if (ageSeconds < 3600) return `Last contact ${Math.floor(ageSeconds / 60)} min ago`;
    if (ageSeconds < 86_400) return `Last contact ${Math.floor(ageSeconds / 3600)} hr ago`;
    return `Last contact ${Math.floor(ageSeconds / 86_400)} days ago`;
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
                <strong style={isStale ? { color: 'var(--sg-muted, #64748B)', fontStyle: 'italic' } : undefined}>{displayValue}</strong>
            </div>
            <ProgressBar value={isStale ? null : value} />
        </div>
    );
}

function DeviceCard({
    device,
    enrollmentStatus,
    canManageEnrollment,
    enrollmentUnavailable,
    isActivating,
    isRevoking,
    isDecommissioning,
    onDetails,
    onActivate,
    onRevokeEnrollment,
    onEdit,
    onDecommission,
    onRefresh,
}: {
    device: DashboardDevice;
    enrollmentStatus?: WorkstationEnrollmentState;
    canManageEnrollment: boolean;
    enrollmentUnavailable: boolean;
    isActivating: boolean;
    isRevoking: boolean;
    isDecommissioning: boolean;
    onDetails: (device: DashboardDevice) => void;
    onActivate: (device: DashboardDevice) => void;
    onRevokeEnrollment: (device: DashboardDevice) => void;
    onEdit: (device: DashboardDevice) => void;
    onDecommission: (device: DashboardDevice) => void;
    onRefresh: () => void;
}) {
    const [actionsOpen, setActionsOpen] = useState(false);
    const actionsRef = useRef<HTMLDivElement>(null);

    useEffect(() => {
        if (!actionsOpen) return;
        const onPointerDown = (event: MouseEvent) => {
            if (actionsRef.current && !actionsRef.current.contains(event.target as Node)) {
                setActionsOpen(false);
            }
        };
        const onKeyDown = (event: KeyboardEvent) => {
            if (event.key === 'Escape') setActionsOpen(false);
        };
        document.addEventListener('mousedown', onPointerDown);
        window.addEventListener('keydown', onKeyDown);
        return () => {
            document.removeEventListener('mousedown', onPointerDown);
            window.removeEventListener('keydown', onKeyDown);
        };
    }, [actionsOpen]);

    const telemetry = device.telemetry;
    const activity = device.activity;
    const effectiveState = getEffectiveState(device);
    const isOffline = effectiveState === 'OFFLINE';
    const stale = isTelemetryStale(device);

    return (
        <article className={`sg-ws-card workstation-card workstation-${effectiveState.toLowerCase()}`}>
            <div className="sg-ws-card__header">
                <div className="workstation-card__identity"><span className="workstation-card__icon"><MonitorSmartphone size={16} /></span><strong>{device.pc_number}</strong></div>
                <div className="sg-ws-card__head-actions">
                    <button type="button" className="card-more" aria-label={`View ${device.pc_number}`} onClick={() => onDetails(device)}><Eye size={15} /></button>
                    <div className="sg-ws-popover-wrap" ref={actionsRef}>
                        <button
                            type="button"
                            className="card-more"
                            aria-label={`Actions for ${device.pc_number}`}
                            aria-expanded={actionsOpen}
                            aria-haspopup="menu"
                            onClick={() => setActionsOpen((open) => !open)}
                        >
                            <MoreHorizontal size={17} />
                        </button>
                        {actionsOpen && <div role="menu" className="sg-ws-popover">
                            <button type="button" role="menuitem" className="sg-ws-popover-item" onClick={() => { setActionsOpen(false); onDetails(device); }}>
                                <Eye size={14} /> View details / enrollment status
                            </button>
                            <button type="button" role="menuitem" className="sg-ws-popover-item" onClick={() => { setActionsOpen(false); onRefresh(); }}>
                                <RefreshCw size={14} /> Refresh status
                            </button>
                            {canManageEnrollment && <>
                                <button type="button" role="menuitem" className="sg-ws-popover-item" onClick={() => { setActionsOpen(false); onEdit(device); }}>
                                    <Pencil size={14} /> Edit workstation
                                </button>
                                {enrollmentStatus && (retryableEnrollmentStates.includes(enrollmentStatus) || enrollmentStatus === 'PENDING' || (enrollmentStatus === 'ACTIVE' && isOffline)) && (
                                    <button type="button" role="menuitem" disabled={isActivating} className="sg-ws-popover-item sg-ws-popover-item--accent" onClick={() => { setActionsOpen(false); onActivate(device); }}>
                                        <RefreshCw size={14} /> {enrollmentStatus === 'ACTIVE' ? 'Reconnect / check status' : enrollmentStatus === 'NOT_ENROLLED' ? 'Connect / activate' : enrollmentStatus === 'PENDING' ? 'View enrollment progress' : 'Retry connection'}
                                    </button>
                                )}
                                {enrollmentStatus === 'ACTIVE' && (
                                    <button type="button" role="menuitem" disabled={isRevoking} className="sg-ws-popover-item sg-ws-popover-item--danger" onClick={() => { setActionsOpen(false); onRevokeEnrollment(device); }}>
                                        <X size={14} /> {isRevoking ? 'Disconnecting…' : 'Disconnect / revoke'}
                                    </button>
                                )}
                                <button type="button" role="menuitem" disabled={isDecommissioning} className="sg-ws-popover-item sg-ws-popover-item--danger" onClick={() => { setActionsOpen(false); onDecommission(device); }}>
                                    <Trash2 size={14} /> {isDecommissioning ? 'Decommissioning…' : 'Delete / decommission'}
                                </button>
                            </>}
                        </div>}
                    </div>
                </div>
            </div>
            <div className="sg-ws-card__meta-col">
                <div className="workstation-card__state"><span className="state-pulse" />{effectiveState}</div>
                <div className="workstation-card__lab">{device.lab_name || 'Laboratory unavailable'}</div>
            </div>
            {enrollmentStatus && <div className="sg-ws-enroll-row">
                <span className={enrollmentTone[enrollmentStatus]}>
                    Enrollment: {enrollmentStatus.replace('_', ' ')}
                </span>
                {canManageEnrollment && (retryableEnrollmentStates.includes(enrollmentStatus) || enrollmentStatus === 'PENDING' || (enrollmentStatus === 'ACTIVE' && isOffline)) && (
                    <button
                        type="button"
                        disabled={isActivating}
                        className="sg-ws-link-btn"
                        onClick={() => onActivate(device)}
                    >
                        {isActivating
                            ? 'Checking…'
                            : enrollmentStatus === 'NOT_ENROLLED'
                                ? 'Activate / Connect'
                                : enrollmentStatus === 'PENDING'
                                    ? 'Check progress'
                                    : enrollmentStatus === 'ACTIVE'
                                        ? 'Check connection'
                                        : 'Retry connection'}
                    </button>
                )}
            </div>}
            {!enrollmentStatus && canManageEnrollment && enrollmentUnavailable && (
                <div role="status" className="sg-ws-enroll-warn">
                    Enrollment status unavailable
                </div>
            )}
            <div className="workstation-metrics">
                <Metric label="CPU" value={telemetry?.cpu_percent ?? null} isStale={stale} />
                <Metric label="RAM" value={telemetry?.memory_percent ?? null} isStale={stale} />
                <Metric label="Disk" value={telemetry?.disk_percent ?? null} isStale={stale} />
            </div>
            {device.intelligence?.explanation && (
                <div className="sg-ws-card__explanation" title={device.intelligence.reason}>
                    {device.intelligence.explanation}
                </div>
            )}
            <div className="sg-ws-card__presence">
                <span><Activity size={13} style={{ display: 'inline', marginRight: '3px', verticalAlign: 'text-bottom' }} /> Idle: {isOffline ? 'Unavailable' : formatIdleSeconds(activity?.idle_seconds)}</span>
                <span>Presence: {isOffline ? 'UNKNOWN' : (device.intelligence?.presence || 'UNKNOWN')}</span>
            </div>
            <div className="sg-ws-card__updated">
                <span>Workload: {isOffline ? 'UNKNOWN' : (device.intelligence?.workload_status || 'UNKNOWN')}</span>
                <span title={device.last_seen_at ? new Date(device.last_seen_at).toLocaleString() : undefined}>
                    {formatLastContact(device.last_seen_at)}
                </span>
            </div>
        </article>
    );
}

export default function Computers() {
    const role = ApiClient.getCurrentRole();
    const canManageEnrollment = role === 'SUPER_ADMIN' || role === 'LAB_ADMIN';
    const [devices, setDevices] = useState<DashboardDevice[]>([]);
    const [enrollments, setEnrollments] = useState<WorkstationEnrollment[]>([]);
    const [enrollmentError, setEnrollmentError] = useState<string | null>(null);
    const [loading, setLoading] = useState(true);
    const [refreshing, setRefreshing] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [search, setSearch] = useState('');
    const [selectedLabId, setSelectedLabId] = useState<string>(() => {
        if (typeof window === 'undefined' || !window.location.search) return '';
        const params = new URLSearchParams(window.location.search);
        return params.get('lab')?.trim() || params.get('lab_id')?.trim() || '';
    });
    const [status, setStatus] = useState('All Status');
    const [resource, setResource] = useState<ResourceFilter>('Resource: All');
    const [sort, setSort] = useState<WorkstationSort>('Sort: Workstation A-Z');
    const [viewMode, setViewMode] = useState<'grid' | 'list'>('grid');
    const [selected, setSelected] = useState<DashboardDevice | null>(null);
    const [latestMaintenance, setLatestMaintenance] = useState<MaintenanceRecord | null>(null);
    const [latestMaintenanceLoading, setLatestMaintenanceLoading] = useState(false);
    const [enrollmentDialogOpen, setEnrollmentDialogOpen] = useState(false);
    const [labs, setLabs] = useState<Lab[]>([]);
    const [labsLoaded, setLabsLoaded] = useState(false);
    const [labsLoading, setLabsLoading] = useState(false);
    const [formBusy, setFormBusy] = useState(false);
    const [formError, setFormError] = useState<string | null>(null);
    const [deviceIdInput, setDeviceIdInput] = useState('');
    const [deviceNameInput, setDeviceNameInput] = useState('');
    const [hostnameInput, setHostnameInput] = useState('');
    const [detailsInput, setDetailsInput] = useState('');
    const [labIdInput, setLabIdInput] = useState('');
    const [addStep, setAddStep] = useState<'details' | 'review'>('details');
    const [retryTarget, setRetryTarget] = useState<EnrollmentRetryTarget | null>(null);
    const [activationTarget, setActivationTarget] = useState<EnrollmentRetryTarget | null>(null);
    const [activationMessage, setActivationMessage] = useState<string | null>(null);
    const [enrollmentIssue, setEnrollmentIssue] = useState<EnrollmentIssueSummary | null>(null);
    const [revokingDeviceId, setRevokingDeviceId] = useState<string | null>(null);
    const [decommissioningDeviceId, setDecommissioningDeviceId] = useState<string | null>(null);
    const [copyMessage, setCopyMessage] = useState<string | null>(null);
    const [enrollmentCode, setEnrollmentCode] = useState<string | null>(null);
    const [revokeTarget, setRevokeTarget] = useState<EnrollmentRetryTarget | null>(null);
    const [editTarget, setEditTarget] = useState<DashboardDevice | null>(null);
    const [editNameInput, setEditNameInput] = useState('');
    const [editHostnameInput, setEditHostnameInput] = useState('');
    const [editDetailsInput, setEditDetailsInput] = useState('');
    const [editLabIdInput, setEditLabIdInput] = useState('');
    const [editError, setEditError] = useState<string | null>(null);
    const [editBusy, setEditBusy] = useState(false);
    const [decommissionTarget, setDecommissionTarget] = useState<DashboardDevice | null>(null);
    const [decommissionError, setDecommissionError] = useState<string | null>(null);
    const [directCredential, setDirectCredential] = useState<IssuedCredential | null>(null);
    const [directCredentialBusy, setDirectCredentialBusy] = useState(false);
    const [directCredentialError, setDirectCredentialError] = useState<string | null>(null);
    const [directCredentialCopied, setDirectCredentialCopied] = useState('');
    const enrollmentMutationInFlight = useRef(false);
    const enrollmentRevision = useRef(0);
    const enrollmentFetchSequence = useRef(0);
    const enrollmentEventTimestamps = useRef(new Map<string, number>());
    const enrollmentCodeDeviceId = useRef<string | null>(null);
    const deviceFetchSequence = useRef(0);
    const devicesLoaded = useRef(false);

    const loadDevices = useCallback(async (initialLoad = false) => {
        const requestId = ++deviceFetchSequence.current;
        if (initialLoad && !devicesLoaded.current) setLoading(true);
        setError(null);
        try {
            const all = await ApiClient.getDevices();
            if (requestId !== deviceFetchSequence.current) return;
            devicesLoaded.current = true;
            setDevices(all.filter((d) => d.device_id !== 'WEB_DASHBOARD'));
        }
        catch (loadError) {
            if (requestId !== deviceFetchSequence.current) return;
            setError(loadError instanceof Error ? loadError.message : 'Unable to load workstations.');
        }
        finally {
            if (requestId === deviceFetchSequence.current && initialLoad) setLoading(false);
        }
    }, []);

    const loadEnrollments = useCallback(async () => {
        if (!canManageEnrollment) return;
        const requestId = ++enrollmentFetchSequence.current;
        const revisionAtStart = enrollmentRevision.current;
        try {
            const result = await ApiClient.getWorkstationEnrollments();
            if (requestId !== enrollmentFetchSequence.current || revisionAtStart !== enrollmentRevision.current) return;
            const codeDeviceId = enrollmentCodeDeviceId.current;
            if (codeDeviceId) {
                const codeEnrollment = result.find((item) => item.device_id === codeDeviceId);
                if (!codeEnrollment || getDisplayedEnrollmentStatus(codeEnrollment) !== 'PENDING') {
                    enrollmentCodeDeviceId.current = null;
                    setEnrollmentCode(null);
                    setCopyMessage(null);
                }
            }
            enrollmentRevision.current += 1;
            setEnrollments(result);
            setEnrollmentError(null);
        } catch (loadError) {
            if (requestId !== enrollmentFetchSequence.current || revisionAtStart !== enrollmentRevision.current) return;
            setEnrollmentError(loadError instanceof Error ? loadError.message : 'Enrollment status is unavailable.');
        }
    }, [canManageEnrollment]);

    const upsertEnrollment = useCallback((enrollment: WorkstationEnrollment) => {
        enrollmentRevision.current += 1;
        setEnrollments((current) => {
            const index = current.findIndex((item) => item.device_id === enrollment.device_id);
            if (index < 0) return [...current, enrollment];
            const next = [...current];
            next[index] = enrollment;
            return next;
        });
    }, []);

    useEffect(() => {
        void loadDevices(true);
        const interval = setInterval(() => {
            void loadDevices();
        }, 10000);
        return () => clearInterval(interval);
    }, [loadDevices]);

    useEffect(() => {
        if (!canManageEnrollment) return;
        void loadEnrollments();
        const interval = setInterval(() => void loadEnrollments(), 10000);
        return () => clearInterval(interval);
    }, [canManageEnrollment, loadEnrollments]);

    useEffect(() => {
        if (labsLoaded || typeof ApiClient.getLabs !== 'function') return;
        let active = true;
        void Promise.resolve(ApiClient.getLabs())
            .then((availableLabs) => {
                if (!active || !Array.isArray(availableLabs)) return;
                setLabs(availableLabs);
                setLabIdInput((current) => current || availableLabs[0]?.lab_id || '');
                setLabsLoaded(true);
            })
            .catch(() => {});
        return () => {
            active = false;
        };
    }, [labsLoaded]);

    useEffect(() => {
        setDirectCredential(null);
        setDirectCredentialError(null);
        setDirectCredentialCopied('');
        if (!selected || typeof ApiClient.getLatestMaintenance !== 'function') {
            setLatestMaintenance(null);
            setLatestMaintenanceLoading(false);
            return;
        }
        let cancelled = false;
        setLatestMaintenanceLoading(true);
        ApiClient.getLatestMaintenance(selected.device_id)
            .then((rec) => {
                if (!cancelled) setLatestMaintenance(rec ?? null);
            })
            .catch(() => {
                if (!cancelled) setLatestMaintenance(null);
            })
            .finally(() => {
                if (!cancelled) setLatestMaintenanceLoading(false);
            });
        return () => {
            cancelled = true;
        };
    }, [selected]);

    const refreshFleet = async () => {
        setRefreshing(true);
        try {
            await Promise.all([loadDevices(), loadEnrollments()]);
        } finally {
            setRefreshing(false);
        }
    };

    const handleActivateWorkstation = async (device: EnrollmentRetryTarget | WorkstationEnrollment) => {
        if (enrollmentMutationInFlight.current) return;
        const target: EnrollmentRetryTarget = {
            device_id: device.device_id,
            device_name: device.device_name,
            pc_number: device.pc_number,
            lab_id: device.lab_id,
            lab_name: device.lab_name,
        };
        enrollmentMutationInFlight.current = true;
        setFormBusy(true);
        setEnrollmentDialogOpen(true);
        setSelected(null);
        setRetryTarget(null);
        setActivationTarget(target);
        setActivationMessage('Checking the registered workstation and current enrollment state…');
        setEnrollmentIssue(null);
        setEnrollmentCode(null);
        enrollmentCodeDeviceId.current = null;
        setFormError(null);
        try {
            const currentEnrollments = await ApiClient.getWorkstationEnrollments();
            const current = currentEnrollments.find((item) => item.device_id === target.device_id);
            if (!current) {
                setEnrollments(currentEnrollments);
                setActivationMessage('The registered workstation is not present in the enrollment response. Refresh the fleet and try again.');
                return;
            }
            setEnrollments(currentEnrollments);
            enrollmentRevision.current += 1;
            const currentStatus = getDisplayedEnrollmentStatus(current);
            if (currentStatus === 'ACTIVE') {
                setActivationMessage(
                    'This workstation already has an active device credential. The dashboard cannot start a powered-off Agent; ensure its Windows Agent service is running, then refresh for an authenticated heartbeat.',
                );
                await loadDevices();
                return;
            }
            if (currentStatus === 'PENDING') {
                setActivationMessage(
                    'A valid one-time code has already been issued and cannot be retrieved again. Enter that code in the local SmartLab Guardian Agent, or wait for it to expire before requesting a replacement.',
                );
                return;
            }

            const response = await ApiClient.retryWorkstationEnrollment(target.device_id);
            const { enrollment_code, ...issue } = response;
            setEnrollmentIssue(issue);
            setActivationTarget(null);
            const expiresAt = Date.parse(issue.expires_at);
            if (Number.isFinite(expiresAt) && expiresAt > Date.now()) {
                enrollmentCodeDeviceId.current = issue.device_id;
                setEnrollmentCode(enrollment_code);
            }
            setCopyMessage(null);
            upsertEnrollment(issue);
            await Promise.all([loadDevices(), loadEnrollments()]);
        } catch (activateError) {
            setFormError(activateError instanceof Error ? activateError.message : 'Unable to activate workstation.');
            setActivationMessage(null);
        } finally {
            setFormBusy(false);
            enrollmentMutationInFlight.current = false;
        }
    };

    const handleIssueDirectCredential = async (device: DashboardDevice) => {
        if (typeof ApiClient.rotateCredential !== 'function' || directCredentialBusy) return;
        setDirectCredentialBusy(true);
        setDirectCredentialError(null);
        setDirectCredentialCopied('');
        try {
            const issued = await ApiClient.rotateCredential(device.device_id);
            setDirectCredential(issued);
            await Promise.all([loadDevices(), loadEnrollments()]);
        } catch (credError) {
            setDirectCredentialError(credError instanceof Error ? credError.message : 'Unable to issue workstation agent.env credential.');
        } finally {
            setDirectCredentialBusy(false);
        }
    };

    const handleCopyDirectCredential = async (label: string, text: string) => {
        try {
            await navigator.clipboard.writeText(text);
            setDirectCredentialCopied(label);
        } catch {
            setDirectCredentialCopied('error');
        }
    };

    const openRevokeConfirmation = (device: DashboardDevice) => {
        if (enrollmentMutationInFlight.current) return;
        setRevokeTarget(device);
    };

    const handleRevokeEnrollment = async () => {
        if (!revokeTarget || enrollmentMutationInFlight.current) return;
        const device = revokeTarget;
        enrollmentMutationInFlight.current = true;
        setRevokingDeviceId(device.device_id);
        setEnrollmentError(null);
        try {
            await ApiClient.revokeWorkstationToken(device.device_id);
            const currentEnrollment = enrollments.find((item) => item.device_id === device.device_id);
            if (currentEnrollment) {
                upsertEnrollment({ ...currentEnrollment, status: 'REVOKED', expires_at: null });
            }
            setRevokeTarget(null);
            setSelected(null);
            await loadEnrollments();
        } catch (revokeError) {
            setEnrollmentError(revokeError instanceof Error ? revokeError.message : 'Unable to revoke device credential.');
        } finally {
            setRevokingDeviceId(null);
            enrollmentMutationInFlight.current = false;
        }
    };

    const handleUpdateWorkstation = async (event: FormEvent<HTMLFormElement>) => {
        event.preventDefault();
        if (!editTarget || editBusy) return;
        const deviceName = editNameInput.trim();
        if (!deviceName || deviceName.length > 255 || !editLabIdInput) {
            setEditError('Enter a workstation name and select an active laboratory.');
            return;
        }
        setEditBusy(true);
        setEditError(null);
        try {
            const updated = await ApiClient.updateWorkstation(editTarget.device_id, {
                device_name: deviceName,
                hostname: editHostnameInput.trim() || null,
                details: editDetailsInput.trim() || null,
                lab_id: editLabIdInput,
            });
            deviceFetchSequence.current += 1;
            enrollmentFetchSequence.current += 1;
            enrollmentRevision.current += 1;
            setDevices((current) => current.map((device) => device.device_id === updated.device_id
                ? {
                    ...device,
                    device_name: updated.device_name,
                    hostname: updated.hostname,
                    details: updated.details,
                    lab_id: updated.lab_id,
                    lab_name: updated.lab_name,
                }
                : device));
            setSelected((current) => current?.device_id === updated.device_id
                ? {
                    ...current,
                    device_name: updated.device_name,
                    hostname: updated.hostname,
                    details: updated.details,
                    lab_id: updated.lab_id,
                    lab_name: updated.lab_name,
                }
                : current);
            setEditTarget(null);
            await Promise.all([loadDevices(), loadEnrollments()]);
        } catch (updateError) {
            setEditError(updateError instanceof Error ? updateError.message : 'Unable to update workstation.');
        } finally {
            setEditBusy(false);
        }
    };

    const handleDecommissionWorkstation = async () => {
        if (!decommissionTarget || decommissioningDeviceId) return;
        const device = decommissionTarget;
        setDecommissioningDeviceId(device.device_id);
        setDecommissionError(null);
        try {
            await ApiClient.decommissionWorkstation(device.device_id);
            deviceFetchSequence.current += 1;
            enrollmentFetchSequence.current += 1;
            enrollmentRevision.current += 1;
            setDevices((current) => current.filter((item) => item.device_id !== device.device_id));
            setEnrollments((current) => current.filter((item) => item.device_id !== device.device_id));
            setSelected((current) => current?.device_id === device.device_id ? null : current);
            setDecommissionTarget(null);
        } catch (deleteError) {
            setDecommissionError(deleteError instanceof Error ? deleteError.message : 'Unable to decommission workstation.');
        } finally {
            setDecommissioningDeviceId(null);
        }
    };

    const loadLabs = useCallback(async () => {
        if (labsLoaded) return;
        setLabsLoading(true);
        try {
            const availableLabs = await ApiClient.getLabs();
            setLabs(availableLabs);
            setLabIdInput((current) => current || availableLabs[0]?.lab_id || '');
            setLabsLoaded(true);
        } catch (loadError) {
            setFormError(loadError instanceof Error ? loadError.message : 'Unable to load laboratories.');
        } finally {
            setLabsLoading(false);
        }
    }, [labsLoaded]);

    const openEditWorkstation = (device: DashboardDevice) => {
        setEditTarget(device);
        setEditNameInput(device.device_name);
        setEditHostnameInput(device.hostname || '');
        setEditDetailsInput(device.details || '');
        setEditLabIdInput(device.lab_id || '');
        setEditError(null);
        void loadLabs();
    };

    const openAddWorkstation = () => {
        if (enrollmentMutationInFlight.current) return;
        setSelected(null);
        setRetryTarget(null);
        setActivationTarget(null);
        setActivationMessage(null);
        setEnrollmentIssue(null);
        enrollmentCodeDeviceId.current = null;
        setEnrollmentCode(null);
        setFormError(null);
        setAddStep('details');
        setDeviceIdInput('');
        setDeviceNameInput('');
        setHostnameInput('');
        setDetailsInput('');
        setLabIdInput(labs[0]?.lab_id || '');
        setEnrollmentDialogOpen(true);
        void loadLabs();
    };

    const closeEnrollmentDialog = () => {
        if (formBusy) return;
        setEnrollmentDialogOpen(false);
        setEnrollmentIssue(null);
        enrollmentCodeDeviceId.current = null;
        setEnrollmentCode(null);
        setRetryTarget(null);
        setActivationTarget(null);
        setActivationMessage(null);
        setCopyMessage(null);
        setFormError(null);
        setDeviceIdInput('');
        setDeviceNameInput('');
        setHostnameInput('');
        setDetailsInput('');
        setLabIdInput('');
        setAddStep('details');
    };

    const handleCreateWorkstation = async (event: FormEvent<HTMLFormElement>) => {
        event.preventDefault();
        const deviceId = deviceIdInput.trim();
        const deviceName = deviceNameInput.trim();
        const hostname = hostnameInput.trim();
        const details = detailsInput.trim();
        if (addStep === 'details') {
            if (!deviceId) {
                setFormError('Workstation ID is required.');
                return;
            }
            if (!deviceName) {
                setFormError('Workstation name is required.');
                return;
            }
            if (!labIdInput) {
                setFormError('Select a laboratory assignment.');
                return;
            }
            if (deviceId.length > 100 || deviceName.length > 255 || hostname.length > 255 || details.length > 1000) {
                setFormError('Workstation ID, name, hostname, or details exceed their allowed length.');
                return;
            }
            if (deviceId.toUpperCase() === 'WEB_DASHBOARD') {
                setFormError('WEB_DASHBOARD is reserved and cannot be registered as a workstation.');
                return;
            }
            setDeviceIdInput(deviceId);
            setDeviceNameInput(deviceName);
            setHostnameInput(hostname);
            setDetailsInput(details);
            setFormError(null);
            setAddStep('review');
            return;
        }
        if (enrollmentMutationInFlight.current) return;
        enrollmentMutationInFlight.current = true;
        const revisionAtStart = enrollmentRevision.current;
        setFormBusy(true);
        setFormError(null);
        try {
            const response = await ApiClient.createWorkstation({
                device_id: deviceId,
                device_name: deviceName,
                hostname: hostname || null,
                details: details || null,
                lab_id: labIdInput,
            });
            const { enrollment_code, ...issue } = response;
            setEnrollmentIssue(issue);
            const expiresAt = Date.parse(issue.expires_at);
            if (Number.isFinite(expiresAt) && expiresAt > Date.now()) {
                enrollmentCodeDeviceId.current = issue.device_id;
                setEnrollmentCode(enrollment_code);
            } else {
                enrollmentCodeDeviceId.current = null;
                setEnrollmentCode(null);
            }
            setCopyMessage(null);
            setRetryTarget(null);
            if (revisionAtStart === enrollmentRevision.current) upsertEnrollment(issue);
            await Promise.all([loadDevices(), loadEnrollments()]);
        } catch (createError) {
            setFormError(createError instanceof Error ? createError.message : 'Unable to create workstation.');
        } finally {
            setFormBusy(false);
            enrollmentMutationInFlight.current = false;
        }
    };

    const beginRetryEnrollment = (device: EnrollmentRetryTarget | WorkstationEnrollment) => {
        if (enrollmentMutationInFlight.current) return;
        setSelected(null);
        setEnrollmentDialogOpen(true);
        setRetryTarget(device);
        setActivationTarget(null);
        setActivationMessage(null);
        setEnrollmentIssue(null);
        enrollmentCodeDeviceId.current = null;
        setEnrollmentCode(null);
        setFormError(null);
        setCopyMessage(null);
    };

    const handleRetryEnrollment = async () => {
        if (!retryTarget || enrollmentMutationInFlight.current) return;
        enrollmentMutationInFlight.current = true;
        const revisionAtStart = enrollmentRevision.current;
        setFormBusy(true);
        setFormError(null);
        try {
            const response = await ApiClient.retryWorkstationEnrollment(retryTarget.device_id);
            const { enrollment_code, ...issue } = response;
            setEnrollmentIssue(issue);
            const expiresAt = Date.parse(issue.expires_at);
            if (Number.isFinite(expiresAt) && expiresAt > Date.now()) {
                enrollmentCodeDeviceId.current = issue.device_id;
                setEnrollmentCode(enrollment_code);
            } else {
                enrollmentCodeDeviceId.current = null;
                setEnrollmentCode(null);
            }
            setCopyMessage(null);
            setRetryTarget(null);
            if (revisionAtStart === enrollmentRevision.current) upsertEnrollment(issue);
            await loadEnrollments();
        } catch (retryError) {
            setFormError(retryError instanceof Error ? retryError.message : 'Unable to retry enrollment.');
        } finally {
            setFormBusy(false);
            enrollmentMutationInFlight.current = false;
        }
    };

    const handleCopyEnrollmentCode = async () => {
        if (!enrollmentCode) return;
        try {
            await navigator.clipboard.writeText(enrollmentCode);
            setCopyMessage('Code copied. Transfer it only to the assigned workstation.');
        } catch {
            setCopyMessage('Clipboard access is unavailable. Select and copy the code manually.');
        }
    };

    const handleCloseRevokeConfirmation = () => {
        if (revokingDeviceId) return;
        setRevokeTarget(null);
    };

    const handleWSEvent = useCallback((event: WSEvent) => {
        const targetDeviceId = event.device_id || event.data?.device_id;
        if (!targetDeviceId) return;
        if (event.type === 'workstation.enrollment_updated' && event.data?.status) {
            if (!canManageEnrollment || !isWorkstationEnrollmentState(event.data.status)) return;
            const eventAt = Date.parse(event.timestamp);
            if (!Number.isFinite(eventAt)) return;
            const previousEventAt = enrollmentEventTimestamps.current.get(targetDeviceId);
            if (previousEventAt !== undefined && eventAt <= previousEventAt) return;
            const existing = enrollments.find((item) => item.device_id === targetDeviceId);
            const eventLabId = event.data.lab_id ?? event.lab_id;
            if (existing && eventLabId && existing.lab_id && eventLabId !== existing.lab_id) return;
            enrollmentEventTimestamps.current.set(targetDeviceId, eventAt);
            if (event.data.status !== 'PENDING' && enrollmentCodeDeviceId.current === targetDeviceId) {
                enrollmentCodeDeviceId.current = null;
                setEnrollmentCode(null);
                setCopyMessage(null);
            }
            upsertEnrollment({
                device_id: targetDeviceId,
                pc_number: event.data.pc_number || existing?.pc_number || targetDeviceId,
                device_name: event.data.device_name || existing?.device_name || targetDeviceId,
                hostname: event.data.hostname ?? existing?.hostname ?? null,
                details: event.data.details ?? existing?.details ?? null,
                lab_id: event.data.lab_id ?? existing?.lab_id ?? null,
                lab_name: event.data.lab_name ?? existing?.lab_name ?? '',
                status: event.data.status,
                last_seen_at: event.data.last_seen_at ?? existing?.last_seen_at ?? null,
                expires_at: event.data.expires_at ?? null,
            });
            return;
        }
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
    }, [canManageEnrollment, enrollments, upsertEnrollment]);

    useWebSocket(handleWSEvent);

    const labFilterOptions = useMemo(() => {
        const byId = new Map<string, string>();
        labs.forEach((lab) => byId.set(lab.lab_id, lab.name || lab.lab_id));
        devices.forEach((device) => {
            const key = device.lab_id || device.lab_name;
            if (key && !byId.has(key)) {
                byId.set(key, device.lab_name || key);
            }
        });
        if (selectedLabId && !byId.has(selectedLabId)) {
            byId.set(selectedLabId, selectedLabId);
        }
        return Array.from(byId.entries()).map(([lab_id, name]) => ({ lab_id, name }));
    }, [devices, labs, selectedLabId]);

    const filtered = useMemo(() => {
        const matching = devices.filter((device) => {
            const effectiveState = getEffectiveState(device);
            const text = `${device.pc_number} ${device.device_name} ${device.lab_name}`.toLowerCase();
            const telemetry = device.telemetry;
            const telemetryIsFresh = !isTelemetryStale(device);
            const matchesLab = !selectedLabId || device.lab_id === selectedLabId || device.lab_name === selectedLabId;
            const matchesResource = resource === 'Resource: All'
                || (telemetryIsFresh && resource === 'High CPU' && (telemetry?.cpu_percent ?? -1) > 80)
                || (telemetryIsFresh && resource === 'High Memory' && (telemetry?.memory_percent ?? -1) > 80)
                || (telemetryIsFresh && resource === 'High Disk' && (telemetry?.disk_percent ?? -1) > 80);
            return matchesLab && text.includes(search.toLowerCase()) && (status === 'All Status' || effectiveState === status) && matchesResource;
        });

        return matching.sort((first, second) => {
            if (sort === 'Sort: Last contact newest') {
                const firstSeen = Date.parse(first.last_seen_at ?? '');
                const secondSeen = Date.parse(second.last_seen_at ?? '');
                return (Number.isFinite(secondSeen) ? secondSeen : 0) - (Number.isFinite(firstSeen) ? firstSeen : 0);
            }
            if (sort === 'Sort: State') {
                return getEffectiveState(first).localeCompare(getEffectiveState(second))
                    || first.pc_number.localeCompare(second.pc_number, undefined, { numeric: true, sensitivity: 'base' });
            }
            return first.pc_number.localeCompare(second.pc_number, undefined, { numeric: true, sensitivity: 'base' });
        });
    }, [devices, resource, search, selectedLabId, sort, status]);

    const counts = devices.reduce<Record<string, number>>((result, device) => {
        const effectiveState = getEffectiveState(device);
        result[effectiveState] = (result[effectiveState] || 0) + 1;
        return result;
    }, {});
    const highResource = devices.filter((device) => !isTelemetryStale(device)
        && ((device.telemetry?.cpu_percent ?? -1) > 80
            || (device.telemetry?.memory_percent ?? -1) > 80
            || (device.telemetry?.disk_percent ?? -1) > 80)).length;
    const enrollmentByDevice = useMemo(
        () => new Map(enrollments.map((enrollment) => [enrollment.device_id, enrollment])),
        [enrollments],
    );
    const activeDialogDeviceId = enrollmentIssue?.device_id ?? retryTarget?.device_id ?? activationTarget?.device_id ?? null;
    const activeDialogEnrollment = activeDialogDeviceId ? enrollmentByDevice.get(activeDialogDeviceId) : undefined;
    const liveDialogStatus: WorkstationEnrollmentState = activeDialogEnrollment
        ? getDisplayedEnrollmentStatus(activeDialogEnrollment)
        : enrollmentIssue
            ? getDisplayedEnrollmentStatus(enrollmentIssue)
            : 'NOT_ENROLLED';

    useEffect(() => {
        if (!enrollmentCode || !enrollmentIssue) return;
        const expiresAt = Date.parse(enrollmentIssue.expires_at);
        const remainingMs = expiresAt - Date.now();
        if (!Number.isFinite(expiresAt) || remainingMs <= 0) return;
        const timeout = setTimeout(() => {
            enrollmentCodeDeviceId.current = null;
            setEnrollmentCode(null);
            setCopyMessage(null);
        }, remainingMs);
        return () => clearTimeout(timeout);
    }, [enrollmentCode, enrollmentIssue]);

    useEffect(() => {
        if (!canManageEnrollment || !enrollmentDialogOpen) return;
        if (liveDialogStatus !== 'PENDING' && liveDialogStatus !== 'ENROLLING') return;
        const interval = setInterval(() => void loadEnrollments(), 2500);
        return () => clearInterval(interval);
    }, [canManageEnrollment, enrollmentDialogOpen, liveDialogStatus, loadEnrollments]);

    return <div className="workstations-page">
        <div className="sg-ws-header">
            <div>
                <div className="workstations-page__eyebrow"><span className="live-dot" /> Backend device data</div>
                <h1>Workstations</h1>
                <p>Current device and telemetry data from SmartLab Guardian.</p>
            </div>
            <div className="sg-ws-actions">
                <button type="button" disabled={refreshing} className="sg-ws-btn sg-ws-btn--secondary" onClick={() => void refreshFleet()} aria-label="Refresh workstations">
                    <RefreshCw size={15} className={refreshing ? 'sg-ws-spin' : undefined} /> Refresh
                </button>
                {canManageEnrollment && <button type="button" className="sg-ws-btn sg-ws-btn--primary" onClick={openAddWorkstation}>
                    <Plus size={16} /> Add Workstation
                </button>}
            </div>
        </div>
        <div className="workstation-stats">
            {[
                { label: 'Total Workstations', value: devices.length, tone: 'workstation-stat--indigo', icon: <MonitorSmartphone size={17} />, hint: 'Reported by backend' },
                { label: 'Active', value: counts.ACTIVE || 0, tone: 'workstation-stat--green', icon: <Activity size={17} />, hint: 'Online workstations' },
                { label: 'Idle', value: counts.IDLE || 0, tone: 'workstation-stat--amber', icon: <Clock size={17} />, hint: 'Awaiting user input' },
                { label: 'Absent / Offline', value: (counts.ABSENT || 0) + (counts.OFFLINE || 0), tone: 'workstation-stat--red', icon: <WifiOff size={17} />, hint: 'Unreachable or absent' },
                { label: 'Background / Other', value: (counts.BACKGROUND_WORK || 0) + (counts.LIKELY_UNUSED || 0) + (counts.PROTECTED || 0), tone: 'workstation-stat--cyan', icon: <Layers size={17} />, hint: 'Protected or background' },
                { label: 'High Resource Usage', value: highResource, tone: 'workstation-stat--blue', icon: <Cpu size={17} />, hint: 'CPU / RAM / Disk > 80%' },
            ].map((stat) => (
                <div className={`workstation-stat ${stat.tone}`} key={stat.label}>
                    <div className="workstation-stat__top">
                        <span>{stat.label}</span>
                        <span className="workstation-stat__icon" aria-hidden="true">{stat.icon}</span>
                    </div>
                    <div className="workstation-stat__body">
                        <strong className="workstation-stat__value">{stat.value}</strong>
                        <small className="workstation-stat__hint">{stat.hint}</small>
                    </div>
                </div>
            ))}
        </div>
        <section className="fleet-panel">
            <div className="fleet-panel__header">
                <div>
                    <h2>Workstation Fleet</h2>
                    <p>Only registered devices returned by the backend are shown.</p>
                </div>
                <span className="fleet-count">{filtered.length} machines</span>
            </div>
            {enrollmentError && canManageEnrollment && <div role="alert" className="sg-ws-banner sg-ws-banner--warning">
                <span><strong>Enrollment status could not be refreshed.</strong> {enrollmentError}</span>
                <button type="button" className="sg-ws-banner-action" onClick={() => void loadEnrollments()}>Retry status</button>
            </div>}
            {error && <div role="alert" className="sg-ws-banner sg-ws-banner--error">
                <span><strong>Workstation data could not be refreshed.</strong> {error}</span>
                <button type="button" className="sg-ws-banner-action" onClick={() => void loadDevices()}>Retry fleet</button>
            </div>}
            <div className="workstation-filters">
                <div className="workstation-search">
                    <Search size={16} />
                    <input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search workstation..." />
                </div>
                <div className="sg-ws-filter-lab">
                    <select aria-label="Filter by laboratory" className="sg-ws-filter-lab-select" value={selectedLabId} onChange={(event) => setSelectedLabId(event.target.value)}>
                        <option value="">All Laboratories</option>
                        {labFilterOptions.map((lab) => <option key={lab.lab_id} value={lab.lab_id}>{lab.name}</option>)}
                    </select>
                </div>
                <CustomSelect value={status} options={states} onChange={setStatus} />
                <CustomSelect value={resource} options={['Resource: All', 'High CPU', 'High Memory', 'High Disk']} onChange={(value) => setResource(value as ResourceFilter)} />
                <CustomSelect value={sort} options={['Sort: Workstation A-Z', 'Sort: Last contact newest', 'Sort: State']} onChange={(value) => setSort(value as WorkstationSort)} />
                <div className="view-toggle">
                    <button type="button" className={viewMode === 'grid' ? 'active' : ''} onClick={() => setViewMode('grid')} aria-label="Grid view"><LayoutGrid size={16} /></button>
                    <button type="button" className={viewMode === 'list' ? 'active' : ''} onClick={() => setViewMode('list')} aria-label="List view"><List size={16} /></button>
                </div>
            </div>
            {loading && <div className="empty-fleet"><MonitorSmartphone size={42} /><strong>Loading workstations...</strong></div>}
            {!loading && error && devices.length === 0 && <div className="empty-fleet"><AlertTriangle size={42} /><strong>Unable to load workstations</strong><p>{error}</p><button type="button" className="empty-action-btn" onClick={() => void loadDevices()}>Retry</button></div>}
            {!loading && !error && filtered.length === 0 && <div className="empty-fleet"><MonitorSmartphone size={42} /><strong>No matching workstations</strong><p>No backend device data matches the current filters.</p></div>}
            {!loading && error && devices.length > 0 && filtered.length === 0 && <div className="empty-fleet"><MonitorSmartphone size={42} /><strong>No matching workstations</strong><p>Previously loaded backend data remains visible only when it matches the current filters.</p></div>}
            {!loading && filtered.length > 0 && <div className={viewMode === 'grid' ? 'sg-ws-grid' : 'sg-ws-list'}>{filtered.map((device) => {
                const enrollment = enrollmentByDevice.get(device.device_id);
                return <DeviceCard
                    key={device.device_id}
                    device={device}
                    enrollmentStatus={enrollment ? getDisplayedEnrollmentStatus(enrollment) : undefined}
                    canManageEnrollment={canManageEnrollment}
                    enrollmentUnavailable={Boolean(enrollmentError)}
                    isActivating={activationTarget?.device_id === device.device_id && formBusy}
                    isRevoking={revokingDeviceId === device.device_id}
                    isDecommissioning={decommissioningDeviceId === device.device_id}
                    onDetails={setSelected}
                    onActivate={handleActivateWorkstation}
                    onRevokeEnrollment={openRevokeConfirmation}
                    onEdit={openEditWorkstation}
                    onDecommission={(target) => { setDecommissionTarget(target); setDecommissionError(null); }}
                    onRefresh={() => void refreshFleet()}
                />;
            })}</div>}
        </section>
        {enrollmentDialogOpen && canManageEnrollment && (
            <div className="sg-ws-modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="enrollment-dialog-title">
                <section className="sg-ws-modal">
                    <header className="sg-ws-modal__header">
                        <div>
                            <div className="sg-ws-modal__eyebrow"><ShieldCheck size={15} /> Secure Agent enrollment</div>
                            <h2 id="enrollment-dialog-title" className="sg-ws-modal__title">{enrollmentIssue ? 'Connect workstation' : activationTarget ? `Connect ${activationTarget.pc_number}` : 'Add workstation'}</h2>
                            <p className="sg-ws-modal__subtitle">{enrollmentIssue ? `${enrollmentIssue.device_name} · ${enrollmentIssue.lab_name}` : activationTarget ? `${activationTarget.device_name} · ${activationTarget.lab_name}` : 'Register a workstation and prepare its Windows Agent pairing.'}</p>
                        </div>
                        <button type="button" disabled={formBusy} onClick={closeEnrollmentDialog} className="sg-ws-close-btn" aria-label="Close enrollment dialog"><X size={18} /></button>
                    </header>
                    {!enrollmentIssue && !activationTarget && !retryTarget && (
                        <ol aria-label="Add workstation steps" className="sg-ws-stepper">
                            {(['details', 'review'] as const).map((step, index) => {
                                const isCurrent = addStep === step;
                                const isComplete = step === 'details' && addStep === 'review';
                                return (
                                    <li key={step} className={`sg-ws-step ${isCurrent ? 'sg-ws-step--current' : isComplete ? 'sg-ws-step--done' : ''}`}>
                                        <span className="sg-ws-step__num">{isComplete ? '✓' : `0${index + 1}`}</span>
                                        <span>{step === 'details' ? 'Workstation details' : 'Review & register'}</span>
                                    </li>
                                );
                            })}
                        </ol>
                    )}
                    {formError && <div role="alert" className="sg-ws-notice sg-ws-notice--error">{formError}</div>}
                    {enrollmentIssue ? (
                        <div className="sg-ws-stack">
                            <EnrollmentProgressSteps status={liveDialogStatus} />
                            {liveDialogStatus === 'ACTIVE' ? (
                                <div role="status" className="sg-ws-notice sg-ws-notice--success">
                                    Workstation is now enrolled and verified active. The one-time enrollment code has been consumed and cleared.
                                </div>
                            ) : liveDialogStatus === 'ENROLLING' ? (
                                <div role="status" className="sg-ws-notice sg-ws-notice--teal">
                                    Enrollment code exchanged by workstation agent. Awaiting final confirmation…
                                </div>
                            ) : liveDialogStatus === 'FAILED' || liveDialogStatus === 'REVOKED' || liveDialogStatus === 'NOT_ENROLLED' ? (
                                <div role="alert" className="sg-ws-notice sg-ws-notice--warning">
                                    <p style={{ margin: 0 }}>
                                        {liveDialogStatus === 'FAILED'
                                            ? 'This enrollment attempt failed or its code expired.'
                                            : liveDialogStatus === 'REVOKED'
                                                ? 'The workstation credential was revoked.'
                                                : 'No active enrollment code exists for this workstation.'}
                                    </p>
                                    <button
                                        type="button"
                                        style={{ marginTop: 12 }}
                                        className="sg-ws-btn sg-ws-btn--primary sg-ws-btn--sm"
                                        onClick={() => beginRetryEnrollment(enrollmentIssue)}
                                    >
                                        Issue replacement code
                                    </button>
                                </div>
                            ) : liveDialogStatus === 'PENDING' && enrollmentCode ? (
                                <>
                                    <div className="sg-ws-code-box">
                                        <div className="sg-ws-code-box__head">
                                            <label htmlFor="enrollment-code" className="sg-ws-code-box__label">One-time enrollment code</label>
                                            <span className="sg-ws-code-box__expiry">Expires {new Date(enrollmentIssue.expires_at).toLocaleTimeString()}</span>
                                        </div>
                                        <code id="enrollment-code" className="sg-ws-code-value">{enrollmentCode}</code>
                                        <button type="button" style={{ marginTop: 12 }} onClick={() => void handleCopyEnrollmentCode()} className="sg-ws-btn sg-ws-btn--soft sg-ws-btn--sm">
                                            <Clipboard size={14} /> Copy code
                                        </button>
                                        {copyMessage && <p role="status" style={{ margin: '8px 0 0', fontSize: 12, color: '#15803D', fontWeight: 600 }}>{copyMessage}</p>}
                                    </div>
                                    <ol className="sg-ws-steps-copy">
                                        <li>On the assigned workstation, open the local SmartLab Guardian app and choose <strong>Connect Workstation</strong>. Paste this one-time code into the masked field. No terminal command or device token is needed.</li>
                                        <li>Keep the workstation ID, assigned laboratory, and HTTPS backend configuration unchanged. Transfer the code only to this workstation; never put it in chat, email, logs, or shared storage.</li>
                                        <li>The local service exchanges the code once, stores the device token with a restricted Windows ACL, and confirms authentication. The dashboard shows ACTIVE only after backend confirmation; fresh heartbeats and telemetry then update connection and metrics.</li>
                                    </ol>
                                    <p className="sg-ws-config-card" style={{ margin: 0, fontSize: 12, color: 'var(--sg-muted, #64748B)' }}>If enrollment is interrupted after the code is consumed, or the code expires, use Activate / Connect again to issue a replacement when the current challenge is no longer valid. Closing this dialog clears the code from page memory.</p>
                                </>
                            ) : (
                                <div role="status" className="sg-ws-config-card" style={{ fontSize: 13 }}>
                                    Waiting for the backend to confirm the enrollment state.
                                </div>
                            )}
                            <button type="button" disabled={formBusy} className="sg-ws-btn sg-ws-btn--secondary sg-ws-btn--full" onClick={closeEnrollmentDialog}>Done</button>
                        </div>
                    ) : activationTarget ? (
                        <div className="sg-ws-stack">
                            <div role={formError ? 'alert' : 'status'} className={`sg-ws-notice ${formError ? 'sg-ws-notice--error' : 'sg-ws-notice--info'}`} style={{ marginBottom: 0 }}>
                                {activationMessage || 'Checking workstation enrollment state…'}
                            </div>
                            <p className="sg-ws-helper">
                                The dashboard cannot remotely start a powered-off or uninstalled Agent. A Windows Agent service and local SmartLab Guardian app must be installed and running on the workstation.
                            </p>
                            <button type="button" disabled={formBusy} className="sg-ws-btn sg-ws-btn--secondary sg-ws-btn--full" onClick={closeEnrollmentDialog}>Done</button>
                        </div>
                    ) : retryTarget ? (
                        <div className="sg-ws-stack">
                            <p style={{ margin: 0, fontSize: 14, color: 'var(--sg-text-2, #334155)' }}>Issue a fresh one-time code for <strong>{retryTarget.device_name}</strong>. This invalidates any enrollment token that was issued but not saved.</p>
                            <div className="sg-ws-modal-actions sg-ws-modal-actions--end">
                                <button type="button" disabled={formBusy} onClick={closeEnrollmentDialog} className="sg-ws-btn sg-ws-btn--secondary">Cancel</button>
                                <button type="button" disabled={formBusy} onClick={() => void handleRetryEnrollment()} className="sg-ws-btn sg-ws-btn--primary">{formBusy ? 'Issuing…' : 'Issue new code'}</button>
                            </div>
                        </div>
                    ) : (
                        <form noValidate onSubmit={(event) => void handleCreateWorkstation(event)} className="sg-ws-form">
                            {addStep === 'details' ? (
                                <>
                                    <div className="sg-ws-field-grid">
                                        <div className="sg-ws-field">
                                            <div className="sg-ws-label-row">
                                                <label htmlFor="add-device-id" className="sg-ws-field-label">Workstation ID</label>
                                                <span className="sg-ws-required" aria-hidden="true">*</span>
                                            </div>
                                            <input
                                                id="add-device-id"
                                                required
                                                disabled={formBusy}
                                                maxLength={100}
                                                value={deviceIdInput}
                                                aria-invalid={Boolean(formError && !deviceIdInput.trim())}
                                                onChange={(event) => setDeviceIdInput(event.target.value)}
                                                aria-describedby="add-device-id-help"
                                                className="sg-ws-input"
                                                placeholder="e.g. PC-02"
                                            />
                                            <span id="add-device-id-help" className="sg-ws-helper">
                                                Unique device identity; existing IDs cannot be registered twice.
                                            </span>
                                        </div>
                                        <div className="sg-ws-field">
                                            <div className="sg-ws-label-row">
                                                <label htmlFor="add-device-name" className="sg-ws-field-label">Workstation name</label>
                                                <span className="sg-ws-required" aria-hidden="true">*</span>
                                            </div>
                                            <input
                                                id="add-device-name"
                                                required
                                                disabled={formBusy}
                                                maxLength={255}
                                                value={deviceNameInput}
                                                aria-invalid={Boolean(formError && !deviceNameInput.trim())}
                                                onChange={(event) => setDeviceNameInput(event.target.value)}
                                                aria-describedby="add-device-name-help"
                                                className="sg-ws-input"
                                                placeholder="e.g. Biology Lab Workstation 02"
                                            />
                                            <span id="add-device-name-help" className="sg-ws-helper">
                                                Display label shown across the dashboard and reports.
                                            </span>
                                        </div>
                                    </div>
                                    <div className="sg-ws-field">
                                        <label htmlFor="add-hostname" className="sg-ws-field-label">Hostname</label>
                                        <input
                                            id="add-hostname"
                                            disabled={formBusy}
                                            maxLength={255}
                                            value={hostnameInput}
                                            onChange={(event) => setHostnameInput(event.target.value)}
                                            aria-describedby="add-hostname-help"
                                            className="sg-ws-input"
                                            placeholder="Optional; reported by the Agent if left blank"
                                        />
                                        <span id="add-hostname-help" className="sg-ws-helper">
                                            Inventory metadata only; this does not rename Windows remotely.
                                        </span>
                                    </div>
                                    <div className="sg-ws-field">
                                        <label htmlFor="add-details" className="sg-ws-field-label">Details</label>
                                        <textarea
                                            id="add-details"
                                            disabled={formBusy}
                                            maxLength={1000}
                                            value={detailsInput}
                                            onChange={(event) => setDetailsInput(event.target.value)}
                                            aria-describedby="add-details-help"
                                            className="sg-ws-textarea"
                                            placeholder="Optional location or workstation notes"
                                        />
                                        <span id="add-details-help" className="sg-ws-helper">
                                            Optional physical seat, desk row, or asset notes.
                                        </span>
                                    </div>
                                    <div className="sg-ws-field">
                                        <div className="sg-ws-label-row">
                                            <label htmlFor="add-lab-id" className="sg-ws-field-label">Laboratory assignment</label>
                                            <span className="sg-ws-required" aria-hidden="true">*</span>
                                        </div>
                                        <select
                                            id="add-lab-id"
                                            required
                                            disabled={formBusy || labsLoading || labs.length === 0}
                                            value={labIdInput}
                                            onChange={(event) => setLabIdInput(event.target.value)}
                                            className="sg-ws-select"
                                        >
                                            <option value="">{labsLoading ? 'Loading laboratories…' : 'Select a laboratory'}</option>
                                            {labs.map((lab) => <option key={lab.lab_id} value={lab.lab_id}>{lab.name}</option>)}
                                        </select>
                                    </div>
                                    <div className="sg-ws-config-card">
                                        <div className="sg-ws-config-card__title"><MonitorSmartphone size={16} style={{ color: '#0D9488' }} /> Supported device configuration</div>
                                        <p>Windows workstation · SmartLab Guardian Agent · authenticated telemetry and heartbeat</p>
                                        <small>Configuration is determined by the installed Agent; unsupported device types cannot be selected.</small>
                                    </div>
                                    {labsLoaded && labs.length === 0 && <p role="status" className="sg-ws-notice sg-ws-notice--warning" style={{ marginBottom: 0 }}>No assigned active laboratories are available for this account.</p>}
                                    <div className="sg-ws-modal-actions">
                                        <button type="button" disabled={formBusy} onClick={closeEnrollmentDialog} className="sg-ws-btn sg-ws-btn--secondary">Cancel</button>
                                        <button type="submit" disabled={formBusy || labsLoading || labs.length === 0} className="sg-ws-btn sg-ws-btn--primary">
                                            Review workstation <ChevronDown size={15} style={{ transform: 'rotate(-90deg)' }} />
                                        </button>
                                    </div>
                                </>
                            ) : (
                                <>
                                    <div className="sg-ws-review-card">
                                        <div className="sg-ws-review-card__top">
                                            <div>
                                                <p className="sg-ws-review-card__kicker">Registration review</p>
                                                <h3 className="sg-ws-review-card__name">{deviceNameInput}</h3>
                                            </div>
                                            <span className="fleet-count">Windows Agent</span>
                                        </div>
                                        <dl className="sg-ws-review-grid">
                                            <div className="sg-ws-review-item"><dt>Unique device ID</dt><dd style={{ fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace' }}>{deviceIdInput}</dd></div>
                                            <div className="sg-ws-review-item"><dt>Hostname</dt><dd>{hostnameInput || 'Reported by Agent after pairing'}</dd></div>
                                            <div className="sg-ws-review-item"><dt>Assigned laboratory</dt><dd>{labs.find((lab) => lab.lab_id === labIdInput)?.name || 'Unavailable'}</dd></div>
                                            {detailsInput && <div className="sg-ws-review-item sg-ws-review-item--full"><dt>Details</dt><dd style={{ whiteSpace: 'pre-wrap' }}>{detailsInput}</dd></div>}
                                        </dl>
                                    </div>
                                    <div className="sg-ws-notice sg-ws-notice--warning" style={{ marginBottom: 0 }}>
                                        Registration creates one device record and a short-lived, single-use enrollment code. The code is shown once for transfer to this PC only. The device is not marked ACTIVE until its Agent authenticates and confirms enrollment.
                                    </div>
                                    <div className="sg-ws-modal-actions">
                                        <button type="button" disabled={formBusy} onClick={() => setAddStep('details')} className="sg-ws-btn sg-ws-btn--secondary">Back to details</button>
                                        <div className="sg-ws-actions">
                                            <button type="button" disabled={formBusy} onClick={closeEnrollmentDialog} className="sg-ws-btn sg-ws-btn--secondary">Cancel</button>
                                            <button type="submit" disabled={formBusy} className="sg-ws-btn sg-ws-btn--primary">
                                                <Plus size={15} /> {formBusy ? 'Registering…' : 'Confirm & register'}
                                            </button>
                                        </div>
                                    </div>
                                </>
                            )}
                        </form>
                    )}
                </section>
            </div>
        )}
        {selected && (
            <div className="sg-ws-modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="selected-workstation-title">
                <div className="sg-ws-modal sg-ws-modal--md">
                    <div className="sg-ws-modal__header">
                        <div className="sg-ws-modal__title-row">
                            <MonitorSmartphone style={{ color: '#4338E8' }} size={20} />
                            <h2 id="selected-workstation-title" className="sg-ws-modal__title">{selected.pc_number} - {selected.device_name}</h2>
                        </div>
                        <button type="button" onClick={() => setSelected(null)} className="sg-ws-close-btn" aria-label="Close dialog">
                            <X size={18} />
                        </button>
                    </div>

                    <div className="sg-ws-stack">
                        <div className="sg-ws-detail-grid">
                            <div><span className="sg-ws-detail-label">Device ID</span><div className="sg-ws-detail-val">{selected.device_id}</div></div>
                            <div><span className="sg-ws-detail-label">Laboratory</span><div className="sg-ws-detail-val">{selected.lab_name}</div></div>
                            <div><span className="sg-ws-detail-label">Hostname</span><div className="sg-ws-detail-val">{selected.hostname || 'Not reported'}</div></div>
                            <div><span className="sg-ws-detail-label">Details</span><div className="sg-ws-detail-val" style={{ whiteSpace: 'pre-wrap' }}>{selected.details || 'None'}</div></div>
                            <div><span className="sg-ws-detail-label">Status</span><div className="sg-ws-detail-val" style={{ color: getEffectiveState(selected) === 'OFFLINE' ? '#DC2626' : '#16A34A' }}>{getEffectiveState(selected)}</div></div>
                            <div><span className="sg-ws-detail-label">Last contact</span><div className="sg-ws-detail-val" title={selected.last_seen_at ? new Date(selected.last_seen_at).toLocaleString() : undefined}>{formatLastContact(selected.last_seen_at)}</div></div>
                        </div>

                        {canManageEnrollment && (() => {
                            const selectedEnrollment = enrollmentByDevice.get(selected.device_id);
                            const selectedEnrollmentStatus = selectedEnrollment ? getDisplayedEnrollmentStatus(selectedEnrollment) : undefined;
                            return (
                                <div className="sg-ws-detail-section sg-ws-stack">
                                    {selectedEnrollmentStatus ? (
                                        <>
                                            <div className="sg-ws-kv-row">
                                                <span className={enrollmentTone[selectedEnrollmentStatus]}>
                                                    Enrollment: {selectedEnrollmentStatus.replace('_', ' ')}
                                                </span>
                                                <div className="sg-ws-actions">
                                                    {(retryableEnrollmentStates.includes(selectedEnrollmentStatus)
                                                        || selectedEnrollmentStatus === 'PENDING'
                                                        || (selectedEnrollmentStatus === 'ACTIVE' && getEffectiveState(selected) === 'OFFLINE')) && (
                                                        <button
                                                            type="button"
                                                            disabled={formBusy}
                                                            className="sg-ws-link-btn"
                                                            onClick={() => void handleActivateWorkstation(selected)}
                                                        >
                                                            {selectedEnrollmentStatus === 'NOT_ENROLLED'
                                                                ? 'Activate / Connect'
                                                                : selectedEnrollmentStatus === 'PENDING'
                                                                    ? 'Check progress'
                                                                    : selectedEnrollmentStatus === 'ACTIVE'
                                                                        ? 'Check connection'
                                                                        : 'Retry connection'}
                                                        </button>
                                                    )}
                                                    {selectedEnrollmentStatus === 'ACTIVE' && (
                                                        <button
                                                            type="button"
                                                            disabled={revokingDeviceId === selected.device_id}
                                                            className="sg-ws-link-btn sg-ws-link-btn--danger"
                                                            onClick={() => openRevokeConfirmation(selected)}
                                                        >
                                                            {revokingDeviceId === selected.device_id ? 'Revoking…' : 'Revoke'}
                                                        </button>
                                                    )}
                                                </div>
                                            </div>
                                            <EnrollmentProgressSteps status={selectedEnrollmentStatus} />
                                        </>
                                    ) : (
                                        <p role="status" style={{ margin: 0, fontSize: 12, color: '#B45309' }}>
                                            {enrollmentError ? 'Enrollment status unavailable from the backend.' : 'Enrollment status has not been loaded.'}
                                        </p>
                                    )}
                                    {typeof ApiClient.rotateCredential === 'function' && (
                                        <div style={{ paddingTop: 10, borderTop: '1px solid #E2E8F0' }} className="sg-ws-stack">
                                            <div className="sg-ws-kv-row">
                                                <span style={{ fontSize: 12, color: '#64748B' }}>Direct agent.env provisioning (consolidated from Enrollment)</span>
                                                <button
                                                    type="button"
                                                    disabled={directCredentialBusy}
                                                    onClick={() => void handleIssueDirectCredential(selected)}
                                                    className="sg-ws-btn sg-ws-btn--soft sg-ws-btn--sm"
                                                >
                                                    <KeyRound size={12} />
                                                    {directCredentialBusy ? 'Issuing…' : selectedEnrollmentStatus === 'ACTIVE' ? 'Rotate agent.env token' : 'Issue direct agent.env'}
                                                </button>
                                            </div>
                                            {directCredentialError && (
                                                <p role="alert" style={{ margin: 0, fontSize: 12, color: '#DC2626' }}>{directCredentialError}</p>
                                            )}
                                            {directCredential && directCredential.device.device_id === selected.device_id && (() => {
                                                const envText = Object.entries(directCredential.agent_config)
                                                    .map(([k, v]) => `${k}=${v}`)
                                                    .join('\n');
                                                return (
                                                    <div className="sg-ws-code-box">
                                                        <p style={{ margin: 0, fontSize: 12, color: '#92400E' }}>One-time credential issued. Save this into <code>agent.env</code> now:</p>
                                                        <pre className="sg-ws-env-pre">{envText}</pre>
                                                        <div className="sg-ws-actions">
                                                            <button type="button" onClick={() => void handleCopyDirectCredential('config', envText)} className="sg-ws-btn sg-ws-btn--soft sg-ws-btn--sm">
                                                                <Copy size={11} /> {directCredentialCopied === 'config' ? 'Copied config' : 'Copy agent.env'}
                                                            </button>
                                                            <button type="button" onClick={() => void handleCopyDirectCredential('token', directCredential.token)} className="sg-ws-btn sg-ws-btn--secondary sg-ws-btn--sm">
                                                                <Copy size={11} /> {directCredentialCopied === 'token' ? 'Copied token' : 'Copy token'}
                                                            </button>
                                                        </div>
                                                    </div>
                                                );
                                            })()}
                                        </div>
                                    )}
                                </div>
                            );
                        })()}

                        {/* Explainable Intelligence & Safety Decision */}
                        <div className="sg-ws-detail-section sg-ws-detail-section--intel">
                            <div className="sg-ws-detail-section__head">Explainable Workstation Intelligence</div>
                            <div className="sg-ws-kv-row">
                                <span style={{ color: '#64748B' }}>Calculated State</span>
                                <strong style={{ color: '#4338E8' }}>{getEffectiveState(selected)}</strong>
                            </div>
                            <div className="sg-ws-kv-row">
                                <span style={{ color: '#64748B' }}>Safety Decision</span>
                                <strong style={{ color: '#16A34A' }}>{selected.intelligence?.decision || 'Not evaluated'}</strong>
                            </div>
                            <div style={{ marginTop: 10 }}>
                                <span className="sg-ws-detail-label">Reason / Explanation</span>
                                <div style={{ marginTop: 4, padding: '8px 10px', background: '#FFFFFF', borderRadius: 8, border: '1px solid #E2E8F0', fontSize: 12, color: '#172033', lineHeight: 1.45 }}>
                                    {selected.intelligence?.explanation || selected.intelligence?.reason || 'No intelligence evaluation is available.'}
                                </div>
                            </div>
                            <div className="sg-ws-detail-grid" style={{ marginTop: 10, background: '#FFFFFF' }}>
                                <div>
                                    <span className="sg-ws-detail-label">Presence Status</span>
                                    <div className="sg-ws-detail-val">{getEffectiveState(selected) === 'OFFLINE' ? 'UNKNOWN' : (selected.intelligence?.presence || 'UNKNOWN')}</div>
                                </div>
                                <div>
                                    <span className="sg-ws-detail-label">Workload</span>
                                    <div className="sg-ws-detail-val">{getEffectiveState(selected) === 'OFFLINE' ? 'UNKNOWN' : (selected.intelligence?.workload_status || 'UNKNOWN')}</div>
                                </div>
                                <div>
                                    <span className="sg-ws-detail-label">Confidence Score</span>
                                    <div className="sg-ws-detail-val">
                                        {selected.intelligence?.confidence != null
                                            ? `${Math.round(selected.intelligence.confidence * 100)}%`
                                            : 'Unavailable'}
                                    </div>
                                </div>
                                <div>
                                    <span className="sg-ws-detail-label">Missing / Unverified</span>
                                    <div className="sg-ws-detail-val" style={{ color: '#64748B' }}>{selected.intelligence?.missing_signals?.length ? selected.intelligence.missing_signals.join(', ') : 'None'}</div>
                                </div>
                            </div>
                        </div>

                        <div className="sg-ws-detail-section" style={{ background: '#F8FAFC' }}>
                            <div className="sg-ws-detail-section__head" style={{ color: '#64748B' }}>{isTelemetryStale(selected) ? 'Last Known Hardware Metrics · Stale' : 'Live Hardware Metrics'}</div>
                            <div className="sg-ws-kv-row">
                                <span>CPU Usage</span>
                                <strong style={{ color: '#0D9488' }}>{selected.telemetry?.cpu_percent != null ? (isTelemetryStale(selected) ? `${selected.telemetry.cpu_percent}% (stale)` : `${selected.telemetry.cpu_percent}%`) : 'Unavailable'}</strong>
                            </div>
                            <div className="sg-ws-kv-row">
                                <span>RAM Usage</span>
                                <strong style={{ color: '#2563EB' }}>{selected.telemetry?.memory_percent != null ? (isTelemetryStale(selected) ? `${selected.telemetry.memory_percent}% (stale)` : `${selected.telemetry.memory_percent}%`) : 'Unavailable'}</strong>
                            </div>
                            <div className="sg-ws-kv-row">
                                <span>Disk Usage</span>
                                <strong style={{ color: '#4338E8' }}>{selected.telemetry?.disk_percent != null ? (isTelemetryStale(selected) ? `${selected.telemetry.disk_percent}% (stale)` : `${selected.telemetry.disk_percent}%`) : 'Unavailable'}</strong>
                            </div>
                            <div className="sg-ws-kv-row">
                                <span>User Idle Time</span>
                                <strong style={{ color: '#D97706' }}>{getEffectiveState(selected) === 'OFFLINE' ? 'Unavailable' : formatIdleSeconds(selected.activity?.idle_seconds)}</strong>
                            </div>
                            <div className="sg-ws-kv-row">
                                <span>System Uptime</span>
                                <strong style={{ color: '#172033' }}>{selected.telemetry?.uptime_seconds != null ? `${(selected.telemetry.uptime_seconds / 3600).toFixed(1)} hours${isTelemetryStale(selected) ? ' (stale)' : ''}` : 'Unavailable'}</strong>
                            </div>
                        </div>

                        <div className="sg-ws-detail-section" style={{ background: '#F8FAFC' }}>
                            <div className="sg-ws-kv-row" style={{ marginBottom: 8 }}>
                                <span className="sg-ws-detail-section__head" style={{ marginBottom: 0, color: '#64748B' }}>Latest Maintenance</span>
                                <Link
                                    to={`/maintenance?device=${encodeURIComponent(selected.device_id)}`}
                                    className="sg-ws-link-btn"
                                >
                                    Manage Maintenance
                                </Link>
                            </div>
                            {latestMaintenanceLoading ? (
                                <p className="sg-ws-helper">Loading latest service record…</p>
                            ) : latestMaintenance ? (
                                <div className="sg-ws-stack" style={{ gap: 4, fontSize: 12 }}>
                                    <div className="sg-ws-kv-row">
                                        <span style={{ fontWeight: 600, color: '#172033' }}>{latestMaintenance.resolution_status}</span>
                                        <span style={{ color: '#64748B' }}>{new Date(latestMaintenance.maintenance_date).toLocaleDateString()}</span>
                                    </div>
                                    <p style={{ margin: 0, color: '#334155' }}>{latestMaintenance.issue_description}</p>
                                    <p style={{ margin: 0, color: '#64748B' }}>Technician: {latestMaintenance.technician_identifier}</p>
                                </div>
                            ) : (
                                <p className="sg-ws-helper">No maintenance records logged yet.</p>
                            )}
                        </div>
                    </div>

                    <div className="sg-ws-modal-actions" style={{ marginTop: 18 }}>
                        <button type="button" className="sg-ws-btn sg-ws-btn--soft sg-ws-btn--full" onClick={() => setSelected(null)}>Close</button>
                    </div>
                </div>
            </div>
        )}
        {editTarget && canManageEnrollment && (
            <div className="sg-ws-modal-backdrop sg-ws-modal-backdrop--high" role="dialog" aria-modal="true" aria-labelledby="edit-workstation-title">
                <section className="sg-ws-modal sg-ws-modal--md">
                    <div className="sg-ws-modal__header">
                        <div>
                            <h2 id="edit-workstation-title" className="sg-ws-modal__title">Edit workstation</h2>
                            <p className="sg-ws-modal__subtitle">Update its display name/hostname or lab assignment. The workstation ID is immutable.</p>
                        </div>
                        <button type="button" disabled={editBusy} onClick={() => setEditTarget(null)} className="sg-ws-close-btn" aria-label="Close edit dialog"><X size={18} /></button>
                    </div>
                    {editError && <p role="alert" className="sg-ws-notice sg-ws-notice--error">{editError}</p>}
                    <form noValidate className="sg-ws-form" onSubmit={(event) => void handleUpdateWorkstation(event)}>
                        <div className="sg-ws-field">
                            <div className="sg-ws-label-row">
                                <label htmlFor="edit-device-name" className="sg-ws-field-label">Workstation name</label>
                                <span className="sg-ws-required" aria-hidden="true">*</span>
                            </div>
                            <input
                                id="edit-device-name"
                                required
                                maxLength={255}
                                value={editNameInput}
                                onChange={(event) => setEditNameInput(event.target.value)}
                                disabled={editBusy}
                                className="sg-ws-input"
                            />
                        </div>
                        <div className="sg-ws-field">
                            <label htmlFor="edit-hostname" className="sg-ws-field-label">Hostname</label>
                            <input
                                id="edit-hostname"
                                maxLength={255}
                                value={editHostnameInput}
                                onChange={(event) => setEditHostnameInput(event.target.value)}
                                disabled={editBusy}
                                aria-describedby="edit-hostname-help"
                                className="sg-ws-input"
                            />
                            <span id="edit-hostname-help" className="sg-ws-helper">Inventory metadata only; this does not rename Windows remotely.</span>
                        </div>
                        <div className="sg-ws-field">
                            <label htmlFor="edit-details" className="sg-ws-field-label">Details</label>
                            <textarea
                                id="edit-details"
                                maxLength={1000}
                                value={editDetailsInput}
                                onChange={(event) => setEditDetailsInput(event.target.value)}
                                disabled={editBusy}
                                className="sg-ws-textarea"
                            />
                        </div>
                        <div className="sg-ws-field">
                            <div className="sg-ws-label-row">
                                <label htmlFor="edit-lab-id" className="sg-ws-field-label">Laboratory assignment</label>
                                <span className="sg-ws-required" aria-hidden="true">*</span>
                            </div>
                            <select
                                id="edit-lab-id"
                                required
                                value={editLabIdInput}
                                onChange={(event) => setEditLabIdInput(event.target.value)}
                                disabled={editBusy || labsLoading || labs.length === 0}
                                className="sg-ws-select"
                            >
                                {labsLoading && <option value="">Loading laboratories…</option>}
                                {!labsLoading && <option value="">Select a laboratory</option>}
                                {labs.map((lab) => <option key={lab.lab_id} value={lab.lab_id}>{lab.name}</option>)}
                            </select>
                        </div>
                        <div className="sg-ws-modal-actions sg-ws-modal-actions--end">
                            <button type="button" disabled={editBusy} onClick={() => setEditTarget(null)} className="sg-ws-btn sg-ws-btn--secondary">Cancel</button>
                            <button type="submit" disabled={editBusy || labsLoading || labs.length === 0} className="sg-ws-btn sg-ws-btn--primary">{editBusy ? 'Saving…' : 'Save changes'}</button>
                        </div>
                    </form>
                </section>
            </div>
        )}
        {decommissionTarget && canManageEnrollment && (
            <div className="sg-ws-modal-backdrop sg-ws-modal-backdrop--high" role="dialog" aria-modal="true" aria-labelledby="decommission-workstation-title">
                <section className="sg-ws-modal sg-ws-modal--sm sg-ws-modal--danger">
                    <h2 id="decommission-workstation-title" className="sg-ws-modal__title">Delete / decommission workstation?</h2>
                    <p className="sg-ws-modal__subtitle" style={{ marginTop: 10, color: '#334155' }}>
                        This removes <strong>{decommissionTarget.device_name}</strong> from the active fleet and revokes its device credential. The workstation record, telemetry, and audit history are retained. The ID cannot be registered again.
                    </p>
                    {decommissionError && <p role="alert" className="sg-ws-notice sg-ws-notice--error" style={{ marginTop: 12, marginBottom: 0 }}>{decommissionError}</p>}
                    <div className="sg-ws-modal-actions sg-ws-modal-actions--end" style={{ marginTop: 18 }}>
                        <button type="button" disabled={Boolean(decommissioningDeviceId)} onClick={() => setDecommissionTarget(null)} className="sg-ws-btn sg-ws-btn--secondary">Cancel</button>
                        <button type="button" disabled={Boolean(decommissioningDeviceId)} onClick={() => void handleDecommissionWorkstation()} className="sg-ws-btn sg-ws-btn--danger">
                            {decommissioningDeviceId ? 'Decommissioning…' : 'Confirm decommission'}
                        </button>
                    </div>
                </section>
            </div>
        )}
        {revokeTarget && canManageEnrollment && (
            <div className="sg-ws-modal-backdrop sg-ws-modal-backdrop--high" role="dialog" aria-modal="true" aria-labelledby="revoke-workstation-title">
                <section className="sg-ws-modal sg-ws-modal--sm sg-ws-modal--danger">
                    <h2 id="revoke-workstation-title" className="sg-ws-modal__title">Revoke workstation credential?</h2>
                    <p className="sg-ws-modal__subtitle" style={{ marginTop: 10, color: '#334155' }}>
                        This will revoke the device credential for <strong>{revokeTarget.device_name}</strong>. The workstation will need a new enrollment before it can authenticate again.
                    </p>
                    {enrollmentError && <p role="alert" className="sg-ws-notice sg-ws-notice--error" style={{ marginTop: 12, marginBottom: 0 }}>{enrollmentError}</p>}
                    <div className="sg-ws-modal-actions sg-ws-modal-actions--end" style={{ marginTop: 18 }}>
                        <button type="button" disabled={Boolean(revokingDeviceId)} onClick={handleCloseRevokeConfirmation} className="sg-ws-btn sg-ws-btn--secondary">Cancel</button>
                        <button type="button" disabled={Boolean(revokingDeviceId)} onClick={() => void handleRevokeEnrollment()} className="sg-ws-btn sg-ws-btn--danger">
                            {revokingDeviceId ? 'Revoking…' : 'Revoke credential'}
                        </button>
                    </div>
                </section>
            </div>
        )}
    </div>;
}
