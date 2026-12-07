import { type FormEvent, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Activity, AlertTriangle, ChevronDown, Check, Clipboard, Eye, LayoutGrid, List, MonitorSmartphone, MoreHorizontal, Pencil, Plus, RefreshCw, Search, ShieldCheck, Trash2, X } from 'lucide-react';
import { ApiClient } from '../services/api';
import { useWebSocket } from '../hooks/useWebSocket';
import { formatIdleSeconds } from '../utils/formatIdleSeconds';
import type { DashboardDevice, Lab, WorkstationEnrollment, WorkstationEnrollmentIssue, WorkstationEnrollmentState } from '../types/models';
import type { WSEvent } from '../types/events';

type ResourceFilter = 'Resource: All' | 'High CPU' | 'High Memory' | 'High Disk';
type EnrollmentRetryTarget = Pick<DashboardDevice, 'device_id' | 'device_name' | 'pc_number' | 'lab_id' | 'lab_name'>;
type EnrollmentIssueSummary = Omit<WorkstationEnrollmentIssue, 'enrollment_code'>;
const states = ['All Status', 'ACTIVE', 'IDLE', 'ABSENT', 'OFFLINE', 'PROTECTED'];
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
        done: 'bg-emerald-400 text-slate-950',
        current: 'bg-cyan-400 text-slate-950 animate-pulse',
        error: 'bg-rose-400 text-slate-950',
        pending: 'bg-slate-700 text-slate-300',
    };

    const textClass = {
        done: 'text-emerald-300',
        current: 'text-cyan-200 font-semibold',
        error: 'text-rose-300',
        pending: 'text-slate-400',
    };

    return (
        <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3" aria-label="Enrollment progress">
            <div className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                Enrollment progress
            </div>
            <ol className="space-y-1.5 text-xs">
                {steps.map((step, idx) => (
                    <li key={step.key} className="flex items-center gap-2">
                        <span
                            className={`inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-full text-[10px] font-bold ${dotClass[step.state]}`}
                        >
                            {step.state === 'done' ? '✓' : idx + 1}
                        </span>
                        <span className={textClass[step.state]}>{step.label}</span>
                    </li>
                ))}
            </ol>
        </div>
    );
}

const enrollmentTone: Record<WorkstationEnrollmentState, string> = {
    NOT_ENROLLED: 'border-slate-600 bg-slate-800 text-slate-300',
    PENDING: 'border-amber-500/30 bg-amber-500/10 text-amber-300',
    ENROLLING: 'border-cyan-500/30 bg-cyan-500/10 text-cyan-300',
    ACTIVE: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300',
    FAILED: 'border-rose-500/30 bg-rose-500/10 text-rose-300',
    REVOKED: 'border-slate-500/30 bg-slate-700/70 text-slate-300',
};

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
                <strong style={isStale ? { color: '#94a3b8', fontStyle: 'italic' } : undefined}>{displayValue}</strong>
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
    const telemetry = device.telemetry;
    const activity = device.activity;
    const effectiveState = getEffectiveState(device);
    const isOffline = effectiveState === 'OFFLINE';
    const stale = isTelemetryStale(device);

    return (
        <article className={`workstation-card workstation-${effectiveState.toLowerCase()}`}>
            <div className="workstation-card__header">
                <div className="workstation-card__identity"><span className="workstation-card__icon"><MonitorSmartphone size={16} /></span><strong>{device.pc_number}</strong></div>
                <div className="flex items-center gap-1">
                    <button type="button" className="card-more" aria-label={`View ${device.pc_number}`} onClick={() => onDetails(device)}><Eye size={15} /></button>
                    <div className="relative">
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
                        {actionsOpen && <div role="menu" className="absolute right-0 top-full z-20 mt-1 min-w-48 rounded-xl border border-slate-700 bg-slate-900 p-1.5 shadow-xl">
                            <button type="button" role="menuitem" className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-xs text-slate-200 hover:bg-slate-800" onClick={() => { setActionsOpen(false); onDetails(device); }}>
                                <Eye size={14} /> View details / enrollment status
                            </button>
                            <button type="button" role="menuitem" className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-xs text-slate-200 hover:bg-slate-800" onClick={() => { setActionsOpen(false); onRefresh(); }}>
                                <RefreshCw size={14} /> Refresh status
                            </button>
                            {canManageEnrollment && <>
                                <button type="button" role="menuitem" className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-xs text-slate-200 hover:bg-slate-800" onClick={() => { setActionsOpen(false); onEdit(device); }}>
                                    <Pencil size={14} /> Edit workstation
                                </button>
                                {enrollmentStatus && (retryableEnrollmentStates.includes(enrollmentStatus) || enrollmentStatus === 'PENDING' || (enrollmentStatus === 'ACTIVE' && isOffline)) && (
                                    <button type="button" role="menuitem" disabled={isActivating} className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-xs text-cyan-200 hover:bg-slate-800 disabled:opacity-50" onClick={() => { setActionsOpen(false); onActivate(device); }}>
                                        <RefreshCw size={14} /> {enrollmentStatus === 'ACTIVE' ? 'Reconnect / check status' : enrollmentStatus === 'NOT_ENROLLED' ? 'Connect / activate' : enrollmentStatus === 'PENDING' ? 'View enrollment progress' : 'Retry connection'}
                                    </button>
                                )}
                                {enrollmentStatus === 'ACTIVE' && (
                                    <button type="button" role="menuitem" disabled={isRevoking} className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-xs text-rose-200 hover:bg-slate-800 disabled:opacity-50" onClick={() => { setActionsOpen(false); onRevokeEnrollment(device); }}>
                                        <X size={14} /> {isRevoking ? 'Disconnecting…' : 'Disconnect / revoke'}
                                    </button>
                                )}
                                <button type="button" role="menuitem" disabled={isDecommissioning} className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-xs text-rose-200 hover:bg-slate-800 disabled:opacity-50" onClick={() => { setActionsOpen(false); onDecommission(device); }}>
                                    <Trash2 size={14} /> {isDecommissioning ? 'Decommissioning…' : 'Delete / decommission'}
                                </button>
                            </>}
                        </div>}
                    </div>
                </div>
            </div>
            <div className="workstation-card__state"><span className="state-pulse" />{effectiveState}</div>
            <div className="workstation-card__lab">{device.lab_name || 'Laboratory unavailable'}</div>
            {enrollmentStatus && <div className="mt-3 flex items-center justify-between gap-2">
                <span className={`rounded-full border px-2.5 py-1 text-[10px] font-semibold tracking-wide ${enrollmentTone[enrollmentStatus]}`}>
                    Enrollment: {enrollmentStatus.replace('_', ' ')}
                </span>
                {canManageEnrollment && (retryableEnrollmentStates.includes(enrollmentStatus) || enrollmentStatus === 'PENDING' || (enrollmentStatus === 'ACTIVE' && isOffline)) && (
                    <button
                        type="button"
                        disabled={isActivating}
                        className="text-xs font-semibold text-cyan-300 hover:text-cyan-200 disabled:opacity-50"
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
                <div role="status" className="mt-3 rounded-lg border border-amber-500/20 bg-amber-500/5 px-3 py-2 text-xs text-amber-200">
                    Enrollment status unavailable
                </div>
            )}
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
    const [status, setStatus] = useState('All Status');
    const [resource, setResource] = useState<ResourceFilter>('Resource: All');
    const [viewMode, setViewMode] = useState<'grid' | 'list'>('grid');
    const [selected, setSelected] = useState<DashboardDevice | null>(null);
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
            if (!deviceId || !deviceName || !labIdInput) {
                setFormError('Enter a workstation ID and name, then select a laboratory.');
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
            if (!existing || (eventLabId && existing.lab_id && eventLabId !== existing.lab_id)) return;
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

    const filtered = useMemo(() => devices.filter((device) => {
        const effectiveState = getEffectiveState(device);
        const text = `${device.pc_number} ${device.device_name} ${device.lab_name}`.toLowerCase();
        const telemetry = device.telemetry;
        const telemetryIsFresh = !isTelemetryStale(device);
        const matchesResource = resource === 'Resource: All'
            || (telemetryIsFresh && resource === 'High CPU' && (telemetry?.cpu_percent ?? -1) > 80)
            || (telemetryIsFresh && resource === 'High Memory' && (telemetry?.memory_percent ?? -1) > 80)
            || (telemetryIsFresh && resource === 'High Disk' && (telemetry?.disk_percent ?? -1) > 80);
        return text.includes(search.toLowerCase()) && (status === 'All Status' || effectiveState === status) && matchesResource;
    }), [devices, resource, search, status]);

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
        <div className="workstations-page__header"><div><div className="workstations-page__eyebrow"><span className="live-dot" /> Backend device data</div><h1>Workstations</h1><p>Current device and telemetry data from SmartLab Guardian.</p></div>
            <div className="flex flex-wrap items-center gap-2">
                <button type="button" disabled={refreshing} className="inline-flex items-center gap-2 rounded-lg border border-slate-600/60 bg-slate-800/60 px-3 py-2.5 text-sm font-semibold text-slate-200 shadow-sm transition hover:bg-slate-700 disabled:opacity-50" onClick={() => void refreshFleet()} aria-label="Refresh workstations">
                    <RefreshCw size={15} className={refreshing ? 'animate-spin' : ''} /> Refresh
                </button>
                {canManageEnrollment && <button type="button" className="inline-flex items-center gap-2 rounded-lg border border-cyan-400/30 bg-cyan-500/10 px-4 py-2.5 text-sm font-semibold text-cyan-200 shadow-sm transition hover:bg-cyan-500/20" onClick={openAddWorkstation}>
                    <Plus size={16} /> Add Workstation
                </button>}
            </div>
        </div>
        <div className="workstation-stats">
            {[['Total Workstations', devices.length], ['Active', counts.ACTIVE || 0], ['Idle', counts.IDLE || 0], ['Absent / Offline', (counts.ABSENT || 0) + (counts.OFFLINE || 0)], ['Protected', counts.PROTECTED || 0], ['High Resource Usage', highResource]].map(([label, value]) => <div className="workstation-stat workstation-stat--cyan" key={label as string}><div className="workstation-stat__top"><span>{label}</span><MonitorSmartphone size={18} /></div><strong>{value}</strong><small>Reported by backend</small></div>)}
        </div>
        <section className="fleet-panel"><div className="fleet-panel__header"><div><h2>Workstation Fleet</h2><p>Only registered devices returned by the backend are shown.</p></div><span className="fleet-count">{filtered.length} machines</span></div>
            {enrollmentError && canManageEnrollment && <div role="alert" className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-500/25 bg-amber-500/5 px-4 py-3 text-sm text-amber-100">
                <span><strong>Enrollment status could not be refreshed.</strong> {enrollmentError}</span>
                <button type="button" className="font-semibold text-amber-200 underline underline-offset-2" onClick={() => void loadEnrollments()}>Retry status</button>
            </div>}
            {error && <div role="alert" className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-500/25 bg-rose-500/5 px-4 py-3 text-sm text-rose-100">
                <span><strong>Workstation data could not be refreshed.</strong> {error}</span>
                <button type="button" className="font-semibold text-rose-200 underline underline-offset-2" onClick={() => void loadDevices()}>Retry fleet</button>
            </div>}
            <div className="workstation-filters"><div className="workstation-search"><Search size={16} /><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search workstation..." /></div><CustomSelect value={status} options={states} onChange={setStatus} /><CustomSelect value={resource} options={['Resource: All', 'High CPU', 'High Memory', 'High Disk']} onChange={(value) => setResource(value as ResourceFilter)} /><div className="view-toggle"><button type="button" className={viewMode === 'grid' ? 'active' : ''} onClick={() => setViewMode('grid')} aria-label="Grid view"><LayoutGrid size={16} /></button><button type="button" className={viewMode === 'list' ? 'active' : ''} onClick={() => setViewMode('list')} aria-label="List view"><List size={16} /></button></div></div>
            {loading && <div className="empty-fleet"><MonitorSmartphone size={42} /><strong>Loading workstations...</strong></div>}
            {!loading && error && devices.length === 0 && <div className="empty-fleet"><AlertTriangle size={42} /><strong>Unable to load workstations</strong><p>{error}</p><button type="button" className="empty-action-btn" onClick={() => void loadDevices()}>Retry</button></div>}
            {!loading && !error && filtered.length === 0 && <div className="empty-fleet"><MonitorSmartphone size={42} /><strong>No matching workstations</strong><p>No backend device data matches the current filters.</p></div>}
            {!loading && error && devices.length > 0 && filtered.length === 0 && <div className="empty-fleet"><MonitorSmartphone size={42} /><strong>No matching workstations</strong><p>Previously loaded backend data remains visible only when it matches the current filters.</p></div>}
            {!loading && filtered.length > 0 && <div className={viewMode === 'grid' ? 'workstation-grid' : 'workstation-list'}>{filtered.map((device) => {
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
            <div className="fixed inset-0 z-[60] flex items-center justify-center bg-slate-950/75 p-4" role="dialog" aria-modal="true" aria-labelledby="enrollment-dialog-title">
                <section className="max-h-[calc(100vh-2rem)] w-full max-w-xl overflow-y-auto rounded-2xl border border-slate-700 bg-slate-900 p-5 text-slate-100 shadow-2xl sm:p-7">
                    <header className="mb-5 flex items-start justify-between gap-4 border-b border-slate-800 pb-4">
                        <div>
                            <div className="mb-2 flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-cyan-300"><ShieldCheck size={15} /> Secure Agent enrollment</div>
                            <h2 id="enrollment-dialog-title" className="text-xl font-bold text-white">{enrollmentIssue ? 'Connect workstation' : activationTarget ? `Connect ${activationTarget.pc_number}` : 'Add workstation'}</h2>
                            <p className="mt-1 text-sm text-slate-400">{enrollmentIssue ? `${enrollmentIssue.device_name} · ${enrollmentIssue.lab_name}` : activationTarget ? `${activationTarget.device_name} · ${activationTarget.lab_name}` : 'Register a workstation and prepare its Windows Agent pairing.'}</p>
                        </div>
                        <button type="button" disabled={formBusy} onClick={closeEnrollmentDialog} className="rounded-lg p-2 text-slate-400 hover:bg-slate-800 hover:text-white disabled:cursor-not-allowed disabled:opacity-50" aria-label="Close enrollment dialog"><X size={18} /></button>
                    </header>
                    {!enrollmentIssue && !activationTarget && !retryTarget && (
                        <ol aria-label="Add workstation steps" className="mb-5 grid grid-cols-2 gap-3">
                            {(['details', 'review'] as const).map((step, index) => {
                                const isCurrent = addStep === step;
                                const isComplete = step === 'details' && addStep === 'review';
                                return (
                                    <li key={step} className={`flex items-center gap-2 rounded-xl border px-3 py-2 text-xs ${isCurrent ? 'border-cyan-400/40 bg-cyan-500/10 text-cyan-100' : isComplete ? 'border-emerald-500/30 bg-emerald-500/5 text-emerald-200' : 'border-slate-700 bg-slate-950/50 text-slate-400'}`}>
                                        <span className="flex h-6 w-6 items-center justify-center rounded-full bg-slate-950 font-semibold">{isComplete ? '✓' : `0${index + 1}`}</span>
                                        <span>{step === 'details' ? 'Workstation details' : 'Review & register'}</span>
                                    </li>
                                );
                            })}
                        </ol>
                    )}
                    {formError && <div role="alert" className="mb-4 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-sm text-rose-200">{formError}</div>}
                    {enrollmentIssue ? (
                        <div className="space-y-4">
                            <EnrollmentProgressSteps status={liveDialogStatus} />
                            {liveDialogStatus === 'ACTIVE' ? (
                                <div role="status" className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-4 text-sm text-emerald-200">
                                    Workstation is now enrolled and verified active. The one-time enrollment code has been consumed and cleared.
                                </div>
                            ) : liveDialogStatus === 'ENROLLING' ? (
                                <div role="status" className="rounded-xl border border-cyan-500/30 bg-cyan-500/10 p-4 text-sm text-cyan-200">
                                    Enrollment code exchanged by workstation agent. Awaiting final confirmation…
                                </div>
                            ) : liveDialogStatus === 'FAILED' || liveDialogStatus === 'REVOKED' || liveDialogStatus === 'NOT_ENROLLED' ? (
                                <div role="alert" className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-4 text-sm text-amber-100">
                                    <p>
                                        {liveDialogStatus === 'FAILED'
                                            ? 'This enrollment attempt failed or its code expired.'
                                            : liveDialogStatus === 'REVOKED'
                                                ? 'The workstation credential was revoked.'
                                                : 'No active enrollment code exists for this workstation.'}
                                    </p>
                                    <button
                                        type="button"
                                        className="mt-3 rounded-lg bg-cyan-500 px-3 py-2 text-xs font-semibold text-slate-950 hover:bg-cyan-400"
                                        onClick={() => beginRetryEnrollment(enrollmentIssue)}
                                    >
                                        Issue replacement code
                                    </button>
                                </div>
                            ) : liveDialogStatus === 'PENDING' && enrollmentCode ? (
                                <>
                                    <div className="rounded-xl border border-amber-500/30 bg-amber-500/5 p-4">
                                        <div className="flex items-center justify-between gap-2">
                                            <label htmlFor="enrollment-code" className="text-xs font-semibold uppercase tracking-wider text-amber-200">One-time enrollment code</label>
                                            <span className="text-xs text-slate-400">Expires {new Date(enrollmentIssue.expires_at).toLocaleTimeString()}</span>
                                        </div>
                                        <code id="enrollment-code" className="mt-3 block overflow-wrap-anywhere rounded-lg border border-slate-700 bg-slate-950 p-3 font-mono text-sm text-cyan-100">{enrollmentCode}</code>
                                        <button type="button" onClick={() => void handleCopyEnrollmentCode()} className="mt-3 inline-flex items-center gap-2 rounded-lg bg-cyan-500/15 px-3 py-2 text-xs font-semibold text-cyan-200 hover:bg-cyan-500/25">
                                            <Clipboard size={14} /> Copy code
                                        </button>
                                        {copyMessage && <p role="status" className="mt-2 text-xs text-slate-300">{copyMessage}</p>}
                                    </div>
                                    <ol className="list-decimal space-y-2 pl-5 text-sm leading-relaxed text-slate-300">
                                        <li>On the assigned workstation, open the local SmartLab Guardian app and choose <strong>Connect Workstation</strong>. Paste this one-time code into the masked field. No terminal command or device token is needed.</li>
                                        <li>Keep the workstation ID, assigned laboratory, and HTTPS backend configuration unchanged. Transfer the code only to this workstation; never put it in chat, email, logs, or shared storage.</li>
                                        <li>The local service exchanges the code once, stores the device token with a restricted Windows ACL, and confirms authentication. The dashboard shows ACTIVE only after backend confirmation; fresh heartbeats and telemetry then update connection and metrics.</li>
                                    </ol>
                                    <p className="rounded-lg bg-slate-800/70 p-3 text-xs text-slate-400">If enrollment is interrupted after the code is consumed, or the code expires, use Activate / Connect again to issue a replacement when the current challenge is no longer valid. Closing this dialog clears the code from page memory.</p>
                                </>
                            ) : (
                                <div role="status" className="rounded-xl border border-slate-700 bg-slate-800/70 p-4 text-sm text-slate-300">
                                    Waiting for the backend to confirm the enrollment state.
                                </div>
                            )}
                            <button type="button" disabled={formBusy} className="empty-action-btn w-full disabled:opacity-50" onClick={closeEnrollmentDialog}>Done</button>
                        </div>
                    ) : activationTarget ? (
                        <div className="space-y-4">
                            <div role={formError ? 'alert' : 'status'} className={`rounded-xl border p-4 text-sm ${formError ? 'border-rose-500/30 bg-rose-500/10 text-rose-200' : 'border-cyan-500/25 bg-cyan-500/5 text-cyan-100'}`}>
                                {activationMessage || 'Checking workstation enrollment state…'}
                            </div>
                            <p className="text-xs leading-relaxed text-slate-400">
                                The dashboard cannot remotely start a powered-off or uninstalled Agent. A Windows Agent service and local SmartLab Guardian app must be installed and running on the workstation.
                            </p>
                            <button type="button" disabled={formBusy} className="empty-action-btn w-full disabled:opacity-50" onClick={closeEnrollmentDialog}>Done</button>
                        </div>
                    ) : retryTarget ? (
                        <div className="space-y-4">
                            <p className="text-sm text-slate-300">Issue a fresh one-time code for <strong>{retryTarget.device_name}</strong>. This invalidates any enrollment token that was issued but not saved.</p>
                            <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
                                <button type="button" disabled={formBusy} onClick={closeEnrollmentDialog} className="rounded-lg border border-slate-700 px-4 py-2.5 text-sm font-semibold text-slate-300 hover:bg-slate-800 disabled:opacity-50">Cancel</button>
                                <button type="button" disabled={formBusy} onClick={() => void handleRetryEnrollment()} className="rounded-lg bg-cyan-500 px-4 py-2.5 text-sm font-semibold text-slate-950 disabled:opacity-50">{formBusy ? 'Issuing…' : 'Issue new code'}</button>
                            </div>
                        </div>
                    ) : (
                        <form onSubmit={(event) => void handleCreateWorkstation(event)} className="space-y-4">
                            {addStep === 'details' ? (
                                <>
                                    <div className="grid gap-4 sm:grid-cols-2">
                                        <label className="block text-sm font-medium text-slate-300">Workstation ID
                                            <input required disabled={formBusy} maxLength={100} value={deviceIdInput} onChange={(event) => setDeviceIdInput(event.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2.5 text-white outline-none focus:border-cyan-400 disabled:opacity-50" placeholder="e.g. PC-02" />
                                            <span className="mt-1 block text-xs font-normal text-slate-500">Unique device identity; existing IDs cannot be registered twice.</span>
                                        </label>
                                        <label className="block text-sm font-medium text-slate-300">Workstation name
                                            <input required disabled={formBusy} maxLength={255} value={deviceNameInput} onChange={(event) => setDeviceNameInput(event.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2.5 text-white outline-none focus:border-cyan-400 disabled:opacity-50" placeholder="e.g. Biology Lab Workstation 02" />
                                        </label>
                                    </div>
                                    <label className="block text-sm font-medium text-slate-300">Hostname
                                        <input disabled={formBusy} maxLength={255} value={hostnameInput} onChange={(event) => setHostnameInput(event.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2.5 text-white outline-none focus:border-cyan-400 disabled:opacity-50" placeholder="Optional; reported by the Agent if left blank" />
                                        <span className="mt-1 block text-xs font-normal text-slate-500">Inventory metadata only; this does not rename Windows remotely.</span>
                                    </label>
                                    <label className="block text-sm font-medium text-slate-300">Details
                                        <textarea disabled={formBusy} maxLength={1000} value={detailsInput} onChange={(event) => setDetailsInput(event.target.value)} className="mt-1.5 min-h-20 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2.5 text-white outline-none focus:border-cyan-400 disabled:opacity-50" placeholder="Optional location or workstation notes" />
                                    </label>
                                    <label className="block text-sm font-medium text-slate-300">Laboratory assignment
                                        <select required disabled={formBusy || labsLoading || labs.length === 0} value={labIdInput} onChange={(event) => setLabIdInput(event.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2.5 text-white outline-none focus:border-cyan-400 disabled:opacity-50">
                                            <option value="">{labsLoading ? 'Loading laboratories…' : 'Select a laboratory'}</option>
                                            {labs.map((lab) => <option key={lab.lab_id} value={lab.lab_id}>{lab.name}</option>)}
                                        </select>
                                    </label>
                                    <div className="rounded-xl border border-slate-700/70 bg-slate-950/60 p-4">
                                        <div className="flex items-center gap-2 text-sm font-semibold text-slate-200"><MonitorSmartphone size={16} className="text-cyan-300" />Supported device configuration</div>
                                        <p className="mt-1 text-sm text-slate-400">Windows workstation · SmartLab Guardian Agent · authenticated telemetry and heartbeat</p>
                                        <p className="mt-2 text-xs text-slate-500">Configuration is determined by the installed Agent; unsupported device types cannot be selected.</p>
                                    </div>
                                    {labsLoaded && labs.length === 0 && <p role="status" className="text-sm text-amber-300">No assigned active laboratories are available for this account.</p>}
                                    <div className="flex flex-col-reverse gap-2 pt-2 sm:flex-row sm:justify-between">
                                        <button type="button" disabled={formBusy} onClick={closeEnrollmentDialog} className="rounded-lg border border-slate-700 px-4 py-2.5 text-sm font-semibold text-slate-300 hover:bg-slate-800 disabled:opacity-50">Cancel</button>
                                        <button type="submit" disabled={formBusy || labsLoading || labs.length === 0} className="inline-flex items-center justify-center gap-2 rounded-lg bg-cyan-500 px-4 py-2.5 text-sm font-semibold text-slate-950 disabled:cursor-not-allowed disabled:opacity-50">
                                            Review workstation <ChevronDown size={15} className="-rotate-90" />
                                        </button>
                                    </div>
                                </>
                            ) : (
                                <>
                                    <div className="rounded-2xl border border-slate-700 bg-slate-950/70 p-4 sm:p-5">
                                        <div className="mb-4 flex items-center justify-between">
                                            <div>
                                                <p className="text-xs font-semibold uppercase tracking-wider text-cyan-300">Registration review</p>
                                                <h3 className="mt-1 text-lg font-semibold text-white">{deviceNameInput}</h3>
                                            </div>
                                            <span className="rounded-full border border-cyan-500/30 bg-cyan-500/10 px-3 py-1 text-xs font-medium text-cyan-200">Windows Agent</span>
                                        </div>
                                        <dl className="grid gap-3 text-sm sm:grid-cols-2">
                                            <div className="rounded-lg bg-slate-900 p-3"><dt className="text-xs text-slate-500">Unique device ID</dt><dd className="mt-1 break-all font-mono text-slate-100">{deviceIdInput}</dd></div>
                                            <div className="rounded-lg bg-slate-900 p-3"><dt className="text-xs text-slate-500">Hostname</dt><dd className="mt-1 text-slate-100">{hostnameInput || 'Reported by Agent after pairing'}</dd></div>
                                            <div className="rounded-lg bg-slate-900 p-3"><dt className="text-xs text-slate-500">Assigned laboratory</dt><dd className="mt-1 text-slate-100">{labs.find((lab) => lab.lab_id === labIdInput)?.name || 'Unavailable'}</dd></div>
                                            {detailsInput && <div className="rounded-lg bg-slate-900 p-3 sm:col-span-2"><dt className="text-xs text-slate-500">Details</dt><dd className="mt-1 whitespace-pre-wrap text-slate-100">{detailsInput}</dd></div>}
                                        </dl>
                                    </div>
                                    <div className="rounded-xl border border-amber-500/20 bg-amber-500/5 p-4 text-sm text-amber-100">
                                        Registration creates one device record and a short-lived, single-use enrollment code. The code is shown once for transfer to this PC only. The device is not marked ACTIVE until its Agent authenticates and confirms enrollment.
                                    </div>
                                    <div className="flex flex-col-reverse gap-2 pt-2 sm:flex-row sm:justify-between">
                                        <button type="button" disabled={formBusy} onClick={() => setAddStep('details')} className="rounded-lg border border-slate-700 px-4 py-2.5 text-sm font-semibold text-slate-300 hover:bg-slate-800 disabled:opacity-50">Back to details</button>
                                        <button type="submit" disabled={formBusy} className="inline-flex items-center justify-center gap-2 rounded-lg bg-cyan-500 px-4 py-2.5 text-sm font-semibold text-slate-950 disabled:cursor-not-allowed disabled:opacity-50">
                                            <Plus size={15} /> {formBusy ? 'Registering…' : 'Confirm & register'}
                                        </button>
                                    </div>
                                </>
                            )}
                        </form>
                    )}
                </section>
            </div>
        )}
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
                            <div><span className="text-slate-400 text-xs">Hostname:</span> <div className="font-semibold text-slate-200">{selected.hostname || 'Not reported'}</div></div>
                            <div><span className="text-slate-400 text-xs">Details:</span> <div className="whitespace-pre-wrap font-semibold text-slate-200">{selected.details || 'None'}</div></div>
                            <div><span className="text-slate-400 text-xs">Status:</span> <div className={`font-semibold ${getEffectiveState(selected) === 'OFFLINE' ? 'text-slate-300' : 'text-emerald-300'}`}>{getEffectiveState(selected)}</div></div>
                            <div><span className="text-slate-400 text-xs">Last contact:</span> <div className="font-semibold text-slate-200" title={selected.last_seen_at ? new Date(selected.last_seen_at).toLocaleString() : undefined}>{formatLastContact(selected.last_seen_at)}</div></div>
                        </div>

                        {canManageEnrollment && (() => {
                            const selectedEnrollment = enrollmentByDevice.get(selected.device_id);
                            const selectedEnrollmentStatus = selectedEnrollment ? getDisplayedEnrollmentStatus(selectedEnrollment) : undefined;
                            return (
                                <div className="space-y-2 rounded-lg border border-slate-800 bg-slate-900/80 p-3">
                                    {selectedEnrollmentStatus ? (
                                        <>
                                            <div className="flex items-center justify-between gap-2">
                                                <span className={`rounded-full border px-2.5 py-1 text-[10px] font-semibold tracking-wide ${enrollmentTone[selectedEnrollmentStatus]}`}>
                                                    Enrollment: {selectedEnrollmentStatus.replace('_', ' ')}
                                                </span>
                                                <div className="flex items-center gap-3">
                                                    {(retryableEnrollmentStates.includes(selectedEnrollmentStatus)
                                                        || selectedEnrollmentStatus === 'PENDING'
                                                        || (selectedEnrollmentStatus === 'ACTIVE' && getEffectiveState(selected) === 'OFFLINE')) && (
                                                        <button
                                                            type="button"
                                                            disabled={formBusy}
                                                            className="text-xs font-semibold text-cyan-300 hover:text-cyan-200 disabled:opacity-50"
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
                                                    className="text-xs font-semibold text-rose-300 hover:text-rose-200 disabled:opacity-50"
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
                                        <p role="status" className="text-xs text-amber-200">
                                            {enrollmentError ? 'Enrollment status unavailable from the backend.' : 'Enrollment status has not been loaded.'}
                                        </p>
                                    )}
                                </div>
                            );
                        })()}

                        {/* Explainable Intelligence & Safety Decision */}
                        <div className="rounded-lg bg-indigo-950/40 border border-indigo-800/40 p-3 space-y-2">
                            <div className="text-xs font-bold uppercase tracking-wider text-indigo-300">Explainable Workstation Intelligence</div>
                            <div className="flex justify-between items-center text-xs">
                                <span className="text-slate-400">Calculated State</span>
                                <strong className="text-cyan-300">{getEffectiveState(selected)}</strong>
                            </div>
                            <div className="flex justify-between items-center text-xs">
                                <span className="text-slate-400">Safety Decision</span>
                                <strong className="text-emerald-300">{selected.intelligence?.decision || 'Not evaluated'}</strong>
                            </div>
                            <div className="text-xs">
                                <span className="text-slate-400">Reason / Explanation:</span>
                                <div className="text-slate-200 mt-0.5 p-1.5 bg-slate-900/60 rounded border border-slate-800 leading-relaxed">
                                    {selected.intelligence?.explanation || selected.intelligence?.reason || 'No intelligence evaluation is available.'}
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
                            <div className="text-xs font-bold uppercase tracking-wider text-slate-400">{isTelemetryStale(selected) ? 'Last Known Hardware Metrics · Stale' : 'Live Hardware Metrics'}</div>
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
                                <strong className="text-slate-200">{selected.telemetry?.uptime_seconds != null ? `${(selected.telemetry.uptime_seconds / 3600).toFixed(1)} hours${isTelemetryStale(selected) ? ' (stale)' : ''}` : 'Unavailable'}</strong>
                            </div>
                        </div>
                    </div>

                    <button type="button" className="empty-action-btn mt-5 w-full" onClick={() => setSelected(null)}>Close</button>
                </div>
            </div>
        )}
        {editTarget && canManageEnrollment && (
            <div className="fixed inset-0 z-[65] flex items-center justify-center bg-slate-950/80 p-4" role="dialog" aria-modal="true" aria-labelledby="edit-workstation-title">
                <section className="w-full max-w-lg rounded-2xl border border-slate-700 bg-slate-900 p-6 text-slate-100 shadow-2xl">
                    <h2 id="edit-workstation-title" className="text-lg font-bold text-white">Edit workstation</h2>
                    <p className="mt-2 text-sm text-slate-400">Update its display name/hostname or lab assignment. The workstation ID is immutable.</p>
                    {editError && <p role="alert" className="mt-3 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-sm text-rose-200">{editError}</p>}
                    <form className="mt-5 space-y-4" onSubmit={(event) => void handleUpdateWorkstation(event)}>
                        <label className="block text-sm font-medium text-slate-300">Workstation name
                            <input
                                required
                                maxLength={255}
                                value={editNameInput}
                                onChange={(event) => setEditNameInput(event.target.value)}
                                disabled={editBusy}
                                className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2.5 text-white outline-none focus:border-cyan-400 disabled:opacity-50"
                            />
                        </label>
                        <label className="block text-sm font-medium text-slate-300">Hostname
                            <input
                                maxLength={255}
                                value={editHostnameInput}
                                onChange={(event) => setEditHostnameInput(event.target.value)}
                                disabled={editBusy}
                                className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2.5 text-white outline-none focus:border-cyan-400 disabled:opacity-50"
                            />
                            <span className="mt-1 block text-xs font-normal text-slate-500">Inventory metadata only; this does not rename Windows remotely.</span>
                        </label>
                        <label className="block text-sm font-medium text-slate-300">Details
                            <textarea
                                maxLength={1000}
                                value={editDetailsInput}
                                onChange={(event) => setEditDetailsInput(event.target.value)}
                                disabled={editBusy}
                                className="mt-1.5 min-h-20 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2.5 text-white outline-none focus:border-cyan-400 disabled:opacity-50"
                            />
                        </label>
                        <label className="block text-sm font-medium text-slate-300">Laboratory assignment
                            <select
                                required
                                value={editLabIdInput}
                                onChange={(event) => setEditLabIdInput(event.target.value)}
                                disabled={editBusy || labsLoading || labs.length === 0}
                                className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2.5 text-white outline-none focus:border-cyan-400 disabled:opacity-50"
                            >
                                {labsLoading && <option value="">Loading laboratories…</option>}
                                {!labsLoading && <option value="">Select a laboratory</option>}
                                {labs.map((lab) => <option key={lab.lab_id} value={lab.lab_id}>{lab.name}</option>)}
                            </select>
                        </label>
                        <div className="flex flex-col-reverse gap-2 pt-2 sm:flex-row sm:justify-end">
                            <button type="button" disabled={editBusy} onClick={() => setEditTarget(null)} className="rounded-lg border border-slate-700 px-4 py-2.5 text-sm font-semibold text-slate-300 hover:bg-slate-800 disabled:opacity-50">Cancel</button>
                            <button type="submit" disabled={editBusy || labsLoading || labs.length === 0} className="rounded-lg bg-cyan-500 px-4 py-2.5 text-sm font-semibold text-slate-950 disabled:opacity-50">{editBusy ? 'Saving…' : 'Save changes'}</button>
                        </div>
                    </form>
                </section>
            </div>
        )}
        {decommissionTarget && canManageEnrollment && (
            <div className="fixed inset-0 z-[70] flex items-center justify-center bg-slate-950/80 p-4" role="dialog" aria-modal="true" aria-labelledby="decommission-workstation-title">
                <section className="w-full max-w-md rounded-2xl border border-rose-500/30 bg-slate-900 p-6 text-slate-100 shadow-2xl">
                    <h2 id="decommission-workstation-title" className="text-lg font-bold text-white">Delete / decommission workstation?</h2>
                    <p className="mt-3 text-sm text-slate-300">
                        This removes <strong>{decommissionTarget.device_name}</strong> from the active fleet and revokes its device credential. The workstation record, telemetry, and audit history are retained. The ID cannot be registered again.
                    </p>
                    {decommissionError && <p role="alert" className="mt-3 text-sm text-rose-300">{decommissionError}</p>}
                    <div className="mt-5 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
                        <button type="button" disabled={Boolean(decommissioningDeviceId)} onClick={() => setDecommissionTarget(null)} className="rounded-lg border border-slate-700 px-4 py-2.5 text-sm font-semibold text-slate-300 hover:bg-slate-800 disabled:opacity-50">Cancel</button>
                        <button type="button" disabled={Boolean(decommissioningDeviceId)} onClick={() => void handleDecommissionWorkstation()} className="rounded-lg bg-rose-500 px-4 py-2.5 text-sm font-semibold text-white disabled:opacity-50">
                            {decommissioningDeviceId ? 'Decommissioning…' : 'Confirm decommission'}
                        </button>
                    </div>
                </section>
            </div>
        )}
        {revokeTarget && canManageEnrollment && (
            <div className="fixed inset-0 z-[70] flex items-center justify-center bg-slate-950/80 p-4" role="dialog" aria-modal="true" aria-labelledby="revoke-workstation-title">
                <section className="w-full max-w-md rounded-2xl border border-rose-500/30 bg-slate-900 p-6 text-slate-100 shadow-2xl">
                    <h2 id="revoke-workstation-title" className="text-lg font-bold text-white">Revoke workstation credential?</h2>
                    <p className="mt-3 text-sm text-slate-300">
                        This will revoke the device credential for <strong>{revokeTarget.device_name}</strong>. The workstation will need a new enrollment before it can authenticate again.
                    </p>
                    {enrollmentError && <p role="alert" className="mt-3 text-sm text-rose-300">{enrollmentError}</p>}
                    <div className="mt-5 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
                        <button type="button" disabled={Boolean(revokingDeviceId)} onClick={handleCloseRevokeConfirmation} className="rounded-lg border border-slate-700 px-4 py-2.5 text-sm font-semibold text-slate-300 hover:bg-slate-800 disabled:opacity-50">Cancel</button>
                        <button type="button" disabled={Boolean(revokingDeviceId)} onClick={() => void handleRevokeEnrollment()} className="rounded-lg bg-rose-500 px-4 py-2.5 text-sm font-semibold text-white disabled:opacity-50">
                            {revokingDeviceId ? 'Revoking…' : 'Revoke credential'}
                        </button>
                    </div>
                </section>
            </div>
        )}
    </div>;
}
