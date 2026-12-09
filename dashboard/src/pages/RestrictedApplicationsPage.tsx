import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import {
  AlertTriangle,
  AppWindow,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Edit3,
  Info,
  Loader2,
  Pause,
  Play,
  Plus,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  Trash2,
  X,
} from 'lucide-react';
import { ApiClient } from '../services/api';
import { canAccessRestrictedApps } from '../utils/roles';
import type {
  Lab,
  RestrictedApplication,
  RestrictedApplicationCreate,
  RestrictedApplicationUpdate,
} from '../types/models';

const PAGE_SIZE = 50;
const ALL_SCOPES = 'ALL';
const GLOBAL_LAB_VALUE = '';
const CATEGORY_PRESETS = [
  'Gaming',
  'Remote Access',
  'Screen Recording',
  'File Sharing',
  'Proxy / VPN',
  'Other',
] as const;

type StatusFilter = 'ALL' | 'ENABLED' | 'DISABLED';

function isZeroAssignedLabScopeError(err: unknown): boolean {
  if (!(err instanceof Error)) return false;
  const msg = err.message.toLowerCase();
  return (
    msg.includes('only a super administrator can manage all-labs policies') ||
    msg.includes('insufficient role') ||
    msg.includes('http error 403')
  );
}

function normalizeProcessName(raw: string): string {
  return raw.trim().toLowerCase();
}

function validateProcessName(raw: string): string | null {
  const normalized = normalizeProcessName(raw);
  if (!normalized) {
    return 'Process name is required (for example, discord.exe or discord).';
  }
  if (normalized.length > 255) {
    return 'Process name must be 255 characters or fewer.';
  }
  if (normalized.includes('/') || normalized.includes('\\')) {
    return 'Enter only the executable or process name without path separators (/ or \\).';
  }
  return null;
}

function formatDateTime(raw: string | null | undefined): string {
  if (!raw) return '—';
  const parsed = new Date(raw);
  if (Number.isNaN(parsed.getTime())) return raw;
  return parsed.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function resolveScopeLabel(labId: string | null, labMap: Record<string, Lab>): string {
  if (!labId) return 'All Labs';
  return labMap[labId]?.name ?? labId;
}

interface EditorModalProps {
  existing: RestrictedApplication | null;
  labs: Lab[];
  isSuperAdmin: boolean;
  initialLabFilter: string;
  onSaved: (policy: RestrictedApplication, mode: 'create' | 'edit') => Promise<void> | void;
  onClose: () => void;
}

function RestrictedAppEditorModal({
  existing,
  labs,
  isSuperAdmin,
  initialLabFilter,
  onSaved,
  onClose,
}: EditorModalProps) {
  const defaultLabValue = existing
    ? (existing.lab_id ?? GLOBAL_LAB_VALUE)
    : isSuperAdmin
      ? initialLabFilter !== ALL_SCOPES
        ? initialLabFilter
        : GLOBAL_LAB_VALUE
      : (initialLabFilter !== ALL_SCOPES ? initialLabFilter : labs[0]?.lab_id) ?? '';

  const [processName, setProcessName] = useState(existing?.process_name ?? '');
  const [displayName, setDisplayName] = useState(existing?.display_name ?? '');
  const [category, setCategory] = useState(existing?.category ?? 'Gaming');
  const [labValue, setLabValue] = useState(defaultLabValue);
  const [enabled, setEnabled] = useState(existing?.enabled ?? true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const normalizedPreview = normalizeProcessName(processName);
  const showNormalizedPreview =
    processName.trim().length > 0 && normalizedPreview !== processName;

  const availableLabOptions = useMemo(() => {
    const map = new Map<string, string>();
    labs.forEach((lab) => {
      map.set(lab.lab_id, lab.name);
    });
    if (existing?.lab_id && !map.has(existing.lab_id)) {
      map.set(existing.lab_id, existing.lab_id);
    }
    return Array.from(map.entries()).map(([value, label]) => ({ value, label }));
  }, [existing, labs]);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);

    const processErr = validateProcessName(processName);
    if (processErr) {
      setError(processErr);
      return;
    }

    const trimmedDisplay = displayName.trim();
    if (!trimmedDisplay) {
      setError('Display name is required.');
      return;
    }
    if (trimmedDisplay.length > 255) {
      setError('Display name must be 255 characters or fewer.');
      return;
    }

    const trimmedCategory = category.trim();
    if (!trimmedCategory) {
      setError('Category is required.');
      return;
    }
    if (trimmedCategory.length > 100) {
      setError('Category must be 100 characters or fewer.');
      return;
    }

    const targetLabId = labValue === GLOBAL_LAB_VALUE ? null : labValue;
    if (!isSuperAdmin && !targetLabId) {
      setError('Only a Super Administrator can create or target All Labs policies.');
      return;
    }

    setSubmitting(true);
    try {
      if (existing) {
        const patch: RestrictedApplicationUpdate = {};
        if (normalizedPreview !== existing.process_name) {
          patch.process_name = normalizedPreview;
        }
        if (trimmedDisplay !== existing.display_name) {
          patch.display_name = trimmedDisplay;
        }
        if (trimmedCategory !== existing.category) {
          patch.category = trimmedCategory;
        }
        if (enabled !== existing.enabled) {
          patch.enabled = enabled;
        }
        if (targetLabId !== existing.lab_id) {
          patch.lab_id = targetLabId;
        }

        if (Object.keys(patch).length === 0) {
          setError('No changes detected.');
          setSubmitting(false);
          return;
        }

        const updated = await ApiClient.updateRestrictedApplication(existing.id, patch);
        await onSaved(updated, 'edit');
      } else {
        const payload: RestrictedApplicationCreate = {
          lab_id: targetLabId,
          process_name: normalizedPreview,
          display_name: trimmedDisplay,
          category: trimmedCategory,
          enabled,
        };
        const created = await ApiClient.createRestrictedApplication(payload);
        await onSaved(created, 'create');
      }
    } catch (err) {
      setError(
        err instanceof Error ? err.message : 'Unable to save restricted application policy.',
      );
      setSubmitting(false);
    }
  };

  return (
    <div className="policy-modal-backdrop" onClick={() => !submitting && onClose()}>
      <div
        className="policy-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="restricted-app-modal-title"
        onClick={(e) => e.stopPropagation()}
      >
        <button
          type="button"
          className="policy-modal-close"
          aria-label="Close restricted application modal"
          disabled={submitting}
          onClick={onClose}
        >
          <X size={16} />
        </button>

        <h2 id="restricted-app-modal-title">
          {existing ? 'Edit Restricted Application' : 'Add Restricted Application'}
        </h2>
        <p className="modal-subtitle">
          Flag detections when workstations report a matching foreground process name.
        </p>

        <form onSubmit={(e) => void handleSubmit(e)}>
          <div className="policy-form-section">
            <div className="policy-form-section-title">Application &amp; Scope Details</div>

            <div className="schedule-form-grid">
              <div className="schedule-field">
                <label htmlFor="restricted-process-name">Process Name</label>
                <input
                  id="restricted-process-name"
                  value={processName}
                  onChange={(e) => setProcessName(e.target.value)}
                  disabled={submitting}
                  placeholder="e.g. discord.exe or steam"
                  autoComplete="off"
                />
                <small className="schedule-field-hint">
                  <code>.exe</code> is optional; normalized to lowercase without path separators (
                  <code>/</code> or <code>\</code>).
                  {showNormalizedPreview && (
                    <>
                      {' '}
                      Will save as <code>{normalizedPreview}</code>.
                    </>
                  )}
                </small>
              </div>

              <div className="schedule-field">
                <label htmlFor="restricted-display-name">Display Name</label>
                <input
                  id="restricted-display-name"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  disabled={submitting}
                  placeholder="e.g. Discord Desktop"
                />
                <small className="schedule-field-hint">
                  Human-readable label shown to laboratory administrators.
                </small>
              </div>
            </div>

            <div className="schedule-form-grid">
              <div className="schedule-field">
                <label htmlFor="restricted-category">Category</label>
                <input
                  id="restricted-category"
                  value={category}
                  onChange={(e) => setCategory(e.target.value)}
                  disabled={submitting}
                  placeholder="e.g. Gaming"
                />
                <div className="policy-presets-row">
                  {CATEGORY_PRESETS.map((preset) => (
                    <button
                      key={preset}
                      type="button"
                      className={`policy-preset-btn${category.trim().toLowerCase() === preset.toLowerCase() ? ' is-active' : ''}`}
                      onClick={() => setCategory(preset)}
                      disabled={submitting}
                    >
                      {preset}
                    </button>
                  ))}
                </div>
              </div>

              <div className="schedule-field">
                <label htmlFor="restricted-lab-scope">Scope</label>
                <div className="policy-select" style={{ width: '100%' }}>
                  <select
                    id="restricted-lab-scope"
                    aria-label="Scope"
                    value={labValue}
                    onChange={(e) => setLabValue(e.target.value)}
                    disabled={submitting}
                  >
                    {isSuperAdmin && <option value={GLOBAL_LAB_VALUE}>All Labs (Global)</option>}
                    {!isSuperAdmin && availableLabOptions.length === 0 && (
                      <option value="">No assigned laboratory available</option>
                    )}
                    {availableLabOptions.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                  <ChevronDown size={14} />
                </div>
                <small className="schedule-field-hint">
                  {isSuperAdmin
                    ? 'All Labs policies apply across every enrolled workstation.'
                    : 'Lab Administrators can scope policies only to assigned laboratories.'}
                </small>
              </div>
            </div>

            <label className="policy-checkbox-label">
              <input
                type="checkbox"
                checked={enabled}
                onChange={(e) => setEnabled(e.target.checked)}
                disabled={submitting}
              />
              Enable policy immediately for workstation reporting
            </label>
          </div>

          <div className="schedule-form-safety" style={{ marginTop: 14 }}>
            <small>
              Detection notice: matching compares running process names only and can be bypassed by
              renaming an executable. Monitoring never kills or blocks running processes.
            </small>
          </div>

          {error && (
            <div className="schedule-form-error" role="alert">
              {error}
            </div>
          )}

          <div className="schedule-modal-actions">
            <button type="button" onClick={onClose} disabled={submitting}>
              Cancel
            </button>
            <button type="submit" disabled={submitting}>
              {submitting ? <Loader2 size={14} className="spin" /> : <Check size={14} />}
              {submitting ? 'Saving…' : existing ? 'Save Changes' : 'Add Policy'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

interface DeleteModalProps {
  policy: RestrictedApplication;
  scopeLabel: string;
  busy: boolean;
  error: string | null;
  onConfirm: () => Promise<void>;
  onClose: () => void;
}

function ConfirmDeleteModal({
  policy,
  scopeLabel,
  busy,
  error,
  onConfirm,
  onClose,
}: DeleteModalProps) {
  return (
    <div className="policy-modal-backdrop" onClick={() => !busy && onClose()}>
      <div
        className="policy-modal"
        style={{ maxWidth: 460 }}
        role="dialog"
        aria-modal="true"
        aria-labelledby="restricted-delete-title"
        onClick={(e) => e.stopPropagation()}
      >
        <button
          type="button"
          className="policy-modal-close"
          aria-label="Close delete confirmation"
          disabled={busy}
          onClick={onClose}
        >
          <X size={16} />
        </button>

        <h2 id="restricted-delete-title">Delete Restricted Application</h2>
        <p className="modal-subtitle">
          Remove this policy so agents no longer emit restriction events for its process name.
        </p>

        <div className="modal-details" style={{ marginTop: 14 }}>
          <div className="modal-detail-row">
            <span>Display Name</span>
            <strong>{policy.display_name}</strong>
          </div>
          <div className="modal-detail-row">
            <span>Process Name</span>
            <strong>
              <code>{policy.process_name}</code>
            </strong>
          </div>
          <div className="modal-detail-row">
            <span>Scope</span>
            <strong>{scopeLabel}</strong>
          </div>
        </div>

        <p className="modal-warning" style={{ marginTop: 14 }}>
          <AlertTriangle size={15} /> Historical security events remain stored until retention cleanup.
        </p>

        {error && (
          <div className="schedule-form-error" role="alert">
            {error}
          </div>
        )}

        <div className="modal-actions">
          <button type="button" onClick={onClose} disabled={busy}>
            Cancel
          </button>
          <button
            type="button"
            className="danger-button"
            onClick={() => void onConfirm()}
            disabled={busy}
          >
            {busy ? <Loader2 size={14} className="spin" /> : <Trash2 size={14} />}
            {busy ? 'Deleting…' : 'Confirm Delete'}
          </button>
        </div>
      </div>
    </div>
  );
}

export default function RestrictedApplicationsPage() {
  const role = typeof ApiClient.getCurrentRole === 'function' ? ApiClient.getCurrentRole() : null;
  const isSuperAdmin = role === 'SUPER_ADMIN';
  const canManage = canAccessRestrictedApps(role);

  const [policies, setPolicies] = useState<RestrictedApplication[]>([]);
  const [totalPolicies, setTotalPolicies] = useState(0);
  const [labs, setLabs] = useState<Lab[]>([]);
  const [labsLoaded, setLabsLoaded] = useState(false);
  const [zeroAssignedLabsNotice, setZeroAssignedLabsNotice] = useState(false);
  const [loading, setLoading] = useState(canManage);
  const [refreshing, setRefreshing] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [partialWarning, setPartialWarning] = useState<string | null>(null);
  const [opSuccess, setOpSuccess] = useState<string | null>(null);
  const [opError, setOpError] = useState<string | null>(null);

  const [selectedLab, setSelectedLab] = useState<string>(ALL_SCOPES);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('ALL');
  const [sortBy, setSortBy] = useState<'name' | 'process' | 'updated' | 'scope'>('name');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);

  const [editorTarget, setEditorTarget] = useState<
    { mode: 'create' } | { mode: 'edit'; policy: RestrictedApplication } | null
  >(null);
  const [deleteTarget, setDeleteTarget] = useState<RestrictedApplication | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [togglingId, setTogglingId] = useState<string | null>(null);

  const requestSeqRef = useRef(0);

  const loadData = useCallback(
    async (isBackground = false) => {
      if (!canManage) {
        setLoading(false);
        return;
      }

      const seq = ++requestSeqRef.current;
      if (isBackground) {
        setRefreshing(true);
      } else {
        setLoading(true);
      }
      setLoadError(null);
      setPartialWarning(null);
      setZeroAssignedLabsNotice(false);

      const hasClientFilters = statusFilter !== 'ALL' || search.trim() !== '';
      try {
        const [policiesRes, labsRes] = await Promise.allSettled([
          ApiClient.getRestrictedApplications({
            lab_id: selectedLab !== ALL_SCOPES ? selectedLab : undefined,
            limit: hasClientFilters ? 500 : PAGE_SIZE,
            offset: hasClientFilters ? 0 : (page - 1) * PAGE_SIZE,
          }),
          ApiClient.getLabs(),
        ]);

        if (seq !== requestSeqRef.current) return;

        const safeLabs = labsRes.status === 'fulfilled' && Array.isArray(labsRes.value) ? labsRes.value : [];
        const hasZeroLabs = labsRes.status === 'fulfilled' && safeLabs.length === 0;
        if (labsRes.status === 'fulfilled') {
          setLabs(safeLabs);
          setLabsLoaded(true);
        } else {
          setLabsLoaded(false);
        }

        if (policiesRes.status === 'rejected') {
          if (!isSuperAdmin && hasZeroLabs && isZeroAssignedLabScopeError(policiesRes.reason)) {
            setPolicies([]);
            setTotalPolicies(0);
            setZeroAssignedLabsNotice(true);
            return;
          }
          throw policiesRes.reason;
        }

        const nextItems = Array.isArray(policiesRes.value?.items) ? policiesRes.value.items : [];
        setPolicies(nextItems);
        setTotalPolicies(
          typeof policiesRes.value?.total === 'number' ? policiesRes.value.total : nextItems.length,
        );

        if (labsRes.status === 'rejected') {
          setPartialWarning('Laboratory names could not be loaded; displaying lab IDs.');
        } else if (!isSuperAdmin && hasZeroLabs) {
          setZeroAssignedLabsNotice(true);
        }
      } catch (err) {
        if (seq !== requestSeqRef.current) return;
        setLoadError(
          err instanceof Error ? err.message : 'Unable to load restricted application policies.',
        );
      } finally {
        if (seq === requestSeqRef.current) {
          setLoading(false);
          setRefreshing(false);
        }
      }
    },
    [canManage, isSuperAdmin, page, search, selectedLab, statusFilter],
  );

  useEffect(() => {
    void loadData(false);
  }, [loadData]);

  const labMap = useMemo(() => {
    const map: Record<string, Lab> = {};
    labs.forEach((lab) => {
      map[lab.lab_id] = lab;
    });
    return map;
  }, [labs]);

  const filteredPolicies = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = policies.filter((item) => {
      if (statusFilter === 'ENABLED' && !item.enabled) return false;
      if (statusFilter === 'DISABLED' && item.enabled) return false;
      if (!q) return true;
      const scopeName = resolveScopeLabel(item.lab_id, labMap).toLowerCase();
      return (
        item.process_name.toLowerCase().includes(q) ||
        item.display_name.toLowerCase().includes(q) ||
        item.category.toLowerCase().includes(q) ||
        scopeName.includes(q)
      );
    });
    const sorted = [...list];
    sorted.sort((a, b) => {
      switch (sortBy) {
        case 'process':
          return a.process_name.localeCompare(b.process_name);
        case 'updated':
          return Date.parse(b.updated_at) - Date.parse(a.updated_at);
        case 'scope':
          return resolveScopeLabel(a.lab_id, labMap).localeCompare(
            resolveScopeLabel(b.lab_id, labMap),
          );
        case 'name':
        default:
          return a.display_name.localeCompare(b.display_name);
      }
    });
    return sorted;
  }, [labMap, policies, search, sortBy, statusFilter]);

  const isClientFiltered = statusFilter !== 'ALL' || search.trim() !== '';
  const visiblePolicies = useMemo(() => {
    if (!isClientFiltered) return filteredPolicies;
    const start = (page - 1) * PAGE_SIZE;
    return filteredPolicies.slice(start, start + PAGE_SIZE);
  }, [filteredPolicies, isClientFiltered, page]);

  const effectiveTotal = isClientFiltered ? filteredPolicies.length : totalPolicies;
  const isMultiPage = effectiveTotal > PAGE_SIZE;
  const pageSuffix = isMultiPage ? ' (page)' : '';
  const enabledCount = useMemo(() => policies.filter((p) => p.enabled).length, [policies]);
  const disabledCount = policies.length - enabledCount;
  const globalCount = useMemo(() => policies.filter((p) => p.lab_id === null).length, [policies]);

  const totalPages = Math.max(1, Math.ceil(effectiveTotal / PAGE_SIZE));
  const hasFilters = selectedLab !== ALL_SCOPES || isClientFiltered;

  const canWritePolicy = (policy: RestrictedApplication): boolean => {
    if (policy.lab_id === null && !isSuperAdmin) return false;
    return true;
  };

  const handleToggleEnabled = async (policy: RestrictedApplication) => {
    if (!canWritePolicy(policy)) return;
    setOpError(null);
    setOpSuccess(null);
    setTogglingId(policy.id);
    try {
      const updated = await ApiClient.updateRestrictedApplication(policy.id, {
        enabled: !policy.enabled,
      });
      setOpSuccess(
        `${updated.display_name} (${updated.process_name}) ${updated.enabled ? 'enabled' : 'disabled'}.`,
      );
      await loadData(true);
    } catch (err) {
      setOpError(
        err instanceof Error ? err.message : 'Unable to update restricted application status.',
      );
    } finally {
      setTogglingId(null);
    }
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    setDeleteError(null);
    setDeleteBusy(true);
    try {
      await ApiClient.deleteRestrictedApplication(deleteTarget.id);
      const removed = deleteTarget;
      setDeleteTarget(null);
      setOpError(null);
      setOpSuccess(
        `Deleted restricted application policy "${removed.display_name}" (${removed.process_name}).`,
      );
      await loadData(true);
    } catch (err) {
      setDeleteError(
        err instanceof Error ? err.message : 'Unable to delete restricted application policy.',
      );
    } finally {
      setDeleteBusy(false);
    }
  };

  if (!canManage) {
    return (
      <div className="policies-page">
        <div className="policies-header">
          <div>
            <div className="policy-eyebrow">
              <span /> Security Policy Governance
            </div>
            <h1>Restricted Applications</h1>
            <p>Manage restricted process-name rules per laboratory or across all labs.</p>
          </div>
        </div>

        <div className="schedule-error-banner schedule-error-page" role="alert">
          <ShieldAlert size={22} />
          <strong>Administrator Access Required</strong>
          <p>
            Signed-in role <b>{role ?? 'unknown'}</b> does not have permission to view or manage
            restricted application rules. Please sign in as a Lab Administrator or Super
            Administrator.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="policies-page">
      <div className="policies-header">
        <div>
          <div className="policy-eyebrow">
            <span /> Security Policy Governance
          </div>
          <h1>Restricted Applications</h1>
          <p>
            Configure process names monitored on enrolled workstations and emit security alerts on
            detection.
          </p>
        </div>

        <div className="policies-header-actions">
          <button
            type="button"
            className="policy-btn-secondary"
            onClick={() => void loadData(true)}
            disabled={loading || refreshing}
          >
            <RefreshCw size={14} className={refreshing ? 'spin' : ''} />
            Refresh
          </button>
          <button
            type="button"
            className="policy-btn-primary"
            disabled={!isSuperAdmin && labsLoaded && labs.length === 0}
            title={
              !isSuperAdmin && labsLoaded && labs.length === 0
                ? 'No laboratory is assigned to your Lab Administrator account'
                : 'Add a restricted application rule'
            }
            onClick={() => {
              setOpError(null);
              setEditorTarget({ mode: 'create' });
            }}
          >
            <Plus size={15} /> Add Application
          </button>
        </div>
      </div>

      {/* Mandatory bypass & scope honesty banner */}
      <div className="schedule-readonly-banner" role="note">
        <Info size={16} aria-hidden="true" />
        <span>
          <strong>Process-name matching only:</strong> Detection matches running process names
          (normalized lowercase; <code>.exe</code> optional) and{' '}
          <strong>can be bypassed by renaming the executable</strong>. Applications are logged and
          alerted only — blocking or terminating processes is disabled.
          {!isSuperAdmin && (
            <>
              {' '}
              Lab Administrators can manage policies only in assigned labs; All Labs policies
              require a Super Administrator.
            </>
          )}
        </span>
      </div>

      {opSuccess && (
        <div className="policy-success-banner" role="status">
          <CheckCircle2 size={16} aria-hidden="true" />
          <span>{opSuccess}</span>
          <button
            type="button"
            aria-label="Dismiss success notification"
            onClick={() => setOpSuccess(null)}
          >
            <X size={14} />
          </button>
        </div>
      )}

      {(opError || partialWarning) && (
        <div className="schedule-error-banner" role="alert">
          <AlertTriangle size={16} aria-hidden="true" />
          <span>{opError || partialWarning}</span>
          <button
            type="button"
            aria-label="Dismiss error notification"
            onClick={() => {
              setOpError(null);
              setPartialWarning(null);
            }}
          >
            <X size={14} />
          </button>
        </div>
      )}

      {loading && (
        <section className="policy-panel" style={{ padding: '48px 24px', textAlign: 'center' }}>
          <Loader2
            size={28}
            className="spin"
            style={{ color: '#4338E8', margin: '0 auto 12px' }}
          />
          <div style={{ color: '#172033', fontSize: 14, fontWeight: 700 }}>
            Loading Restricted Application Policies…
          </div>
          <p style={{ color: '#64748B', fontSize: 12, marginTop: 6 }}>
            Synchronizing monitored process rules across your authorized laboratory scope.
          </p>
        </section>
      )}

      {!loading && loadError && (
        <div className="schedule-error-banner schedule-error-page" role="alert">
          <AlertTriangle size={22} />
          <strong>Unable to load restricted applications</strong>
          <p>{loadError}</p>
          <button type="button" className="policy-btn-primary" onClick={() => void loadData(false)}>
            <RefreshCw size={14} /> Retry
          </button>
        </div>
      )}

      {!loading && !loadError && zeroAssignedLabsNotice && (
        <section className="policy-panel">
          <div className="policy-empty-state" role="status">
            <ShieldAlert size={28} style={{ color: '#D97706', margin: '0 auto 10px' }} />
            <strong>No Laboratories Assigned to This Account</strong>
            <p>
              Your Lab Administrator account has no active laboratory assignments, so lab-scoped
              restricted application policies cannot be viewed or created. Request a laboratory
              assignment from a Super Administrator.
            </p>
          </div>
        </section>
      )}

      {!loading && !loadError && !zeroAssignedLabsNotice && (
        <>
          <div className="policy-stats">
            <div className="policy-stat">
              <div>
                <span>Configured Rules</span>
                <i style={{ color: '#4338E8' }}>
                  <AppWindow size={15} />
                </i>
              </div>
              <strong>{totalPolicies}</strong>
              <small>Policies returned in current scope</small>
            </div>
            <div className="policy-stat policy-stat--green">
              <div>
                <span>Enabled{pageSuffix}</span>
                <i>
                  <ShieldCheck size={15} />
                </i>
              </div>
              <strong>{enabledCount}</strong>
              <small>Active agent detection rules</small>
            </div>
            <div className="policy-stat policy-stat--amber">
              <div>
                <span>Disabled{pageSuffix}</span>
                <i>
                  <Pause size={15} />
                </i>
              </div>
              <strong>{disabledCount}</strong>
              <small>Saved but excluded from detection</small>
            </div>
            <div className="policy-stat policy-stat--purple">
              <div>
                <span>All Labs Rules{pageSuffix}</span>
                <i>
                  <ShieldAlert size={15} />
                </i>
              </div>
              <strong>{globalCount}</strong>
              <small>Global policies managed by Super Admin</small>
            </div>
          </div>

          <div
            className="policies-controls"
            style={{ justifyContent: 'space-between', flexWrap: 'wrap' }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
              <div className="policy-select">
                <select
                  aria-label="Filter by laboratory scope"
                  value={selectedLab}
                  onChange={(e) => {
                    setSelectedLab(e.target.value);
                    setPage(1);
                  }}
                >
                  <option value={ALL_SCOPES}>All Accessible Scopes</option>
                  {labs.map((lab) => (
                    <option key={lab.lab_id} value={lab.lab_id}>
                      {lab.name} (+ All Labs)
                    </option>
                  ))}
                </select>
                <ChevronDown size={14} />
              </div>

              <div className="policy-select">
                <select
                  aria-label="Filter by policy status"
                  value={statusFilter}
                  onChange={(e) => setStatusFilter(e.target.value as StatusFilter)}
                >
                  <option value="ALL">All Statuses</option>
                  <option value="ENABLED">Enabled Only</option>
                  <option value="DISABLED">Disabled Only</option>
                </select>
                <ChevronDown size={14} />
              </div>

              <div className="policy-select">
                <select
                  aria-label="Sort restricted applications"
                  value={sortBy}
                  onChange={(e) => setSortBy(e.target.value as 'name' | 'process' | 'updated' | 'scope')}
                >
                  <option value="name">Sort: Display Name</option>
                  <option value="process">Sort: Process Name</option>
                  <option value="scope">Sort: Lab Scope</option>
                  <option value="updated">Sort: Last Updated</option>
                </select>
                <ChevronDown size={14} />
              </div>
            </div>

            <div className="policy-search">
              <Search size={14} />
              <input
                aria-label="Search restricted applications"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search process name, display name, category…"
              />
            </div>
          </div>

          <section className="policy-panel">
            <div className="policy-panel-title">
              <div>
                <h2>Restricted Process Registry</h2>
                <p>
                  Showing {filteredPolicies.length} of {policies.length} loaded rules (
                  {totalPolicies} total in scope)
                </p>
              </div>
            </div>

            {filteredPolicies.length === 0 ? (
              <div className="policy-empty-state">
                <strong>
                  {totalPolicies === 0
                    ? 'No restricted application rules configured'
                    : 'No policies match your current filters'}
                </strong>
                <p>
                  {totalPolicies === 0
                    ? 'Add a restricted process rule to begin detecting restricted applications on enrolled workstations.'
                    : 'Clear or adjust your laboratory scope, status filter, or search text.'}
                </p>
                {hasFilters && (
                  <button
                    type="button"
                    className="policy-btn-secondary"
                    style={{ marginTop: 12 }}
                    onClick={() => {
                      setSelectedLab(ALL_SCOPES);
                      setStatusFilter('ALL');
                      setSearch('');
                      setPage(1);
                    }}
                  >
                    Reset Filters
                  </button>
                )}
              </div>
            ) : (
              <div className="policy-table-wrap">
                <table className="policy-table">
                  <thead>
                    <tr>
                      <th>Application</th>
                      <th>Process Name</th>
                      <th>Category</th>
                      <th>Scope</th>
                      <th>Status</th>
                      <th>Updated</th>
                      <th style={{ textAlign: 'right' }}>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {visiblePolicies.map((policy) => {
                      const writable = canWritePolicy(policy);
                      const isToggling = togglingId === policy.id;
                      const scopeLabel = resolveScopeLabel(policy.lab_id, labMap);
                      return (
                        <tr key={policy.id}>
                          <td>
                            <strong>{policy.display_name}</strong>
                            <small>Created by {policy.created_by}</small>
                          </td>
                          <td>
                            <code>{policy.process_name}</code>
                          </td>
                          <td>
                            <span className="policy-type">{policy.category}</span>
                          </td>
                          <td>
                            <span
                              className={
                                policy.lab_id === null
                                  ? 'policy-badge policy-badge--authoritative'
                                  : 'policy-chip'
                              }
                            >
                              {scopeLabel}
                            </span>
                            {policy.lab_id === null && !isSuperAdmin && (
                              <div style={{ color: '#64748B', fontSize: 10, marginTop: 4 }}>
                                Super Admin only
                              </div>
                            )}
                          </td>
                          <td>
                            <span
                              className={`policy-badge ${policy.enabled ? 'policy-badge--active' : 'policy-badge--disabled'}`}
                            >
                              {policy.enabled ? 'Enabled' : 'Disabled'}
                            </span>
                          </td>
                          <td>{formatDateTime(policy.updated_at)}</td>
                          <td style={{ textAlign: 'right' }}>
                            <div className="policy-row-actions">
                              <button
                                type="button"
                                className="policy-action-btn"
                                aria-label={`Edit ${policy.display_name}`}
                                disabled={!writable || isToggling}
                                title={
                                  writable
                                    ? `Edit ${policy.display_name}`
                                    : 'Only Super Admins can edit All Labs policies'
                                }
                                onClick={() => {
                                  setOpError(null);
                                  setEditorTarget({ mode: 'edit', policy });
                                }}
                              >
                                <Edit3 size={12} /> Edit
                              </button>
                              <button
                                type="button"
                                className="policy-action-btn"
                                aria-label={`${policy.enabled ? 'Disable' : 'Enable'} ${policy.display_name}`}
                                disabled={!writable || isToggling}
                                title={
                                  writable
                                    ? `${policy.enabled ? 'Disable' : 'Enable'} ${policy.display_name}`
                                    : 'Only Super Admins can toggle All Labs policies'
                                }
                                onClick={() => void handleToggleEnabled(policy)}
                              >
                                {isToggling ? (
                                  <Loader2 size={12} className="spin" />
                                ) : policy.enabled ? (
                                  <Pause size={12} />
                                ) : (
                                  <Play size={12} />
                                )}
                                {policy.enabled ? 'Disable' : 'Enable'}
                              </button>
                              <button
                                type="button"
                                className="policy-action-btn policy-action-btn--danger"
                                aria-label={`Delete ${policy.display_name}`}
                                disabled={!writable || isToggling}
                                title={
                                  writable
                                    ? `Delete ${policy.display_name}`
                                    : 'Only Super Admins can delete All Labs policies'
                                }
                                onClick={() => {
                                  setDeleteError(null);
                                  setDeleteTarget(policy);
                                }}
                              >
                                <Trash2 size={12} /> Delete
                              </button>
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}

            {totalPages > 1 && (
              <div className="alerts-pagination" style={{ marginTop: 16 }}>
                <span>
                  Page <b>{page}</b> of <b>{totalPages}</b> ({effectiveTotal} total policies)
                </span>
                <div>
                  <button
                    type="button"
                    aria-label="Previous policies page"
                    disabled={page <= 1}
                    onClick={() => setPage((p) => Math.max(1, p - 1))}
                  >
                    <ChevronLeft size={15} />
                  </button>
                  <button
                    type="button"
                    aria-label="Next policies page"
                    disabled={page >= totalPages}
                    onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                  >
                    <ChevronRight size={15} />
                  </button>
                </div>
              </div>
            )}
          </section>
        </>
      )}

      {editorTarget && (
        <RestrictedAppEditorModal
          existing={editorTarget.mode === 'edit' ? editorTarget.policy : null}
          labs={labs}
          isSuperAdmin={isSuperAdmin}
          initialLabFilter={selectedLab}
          onSaved={async (saved, mode) => {
            setEditorTarget(null);
            setOpError(null);
            setOpSuccess(
              mode === 'create'
                ? `Added restricted application "${saved.display_name}" (${saved.process_name}).`
                : `Updated restricted application "${saved.display_name}" (${saved.process_name}).`,
            );
            await loadData(true);
          }}
          onClose={() => setEditorTarget(null)}
        />
      )}

      {deleteTarget && (
        <ConfirmDeleteModal
          policy={deleteTarget}
          scopeLabel={resolveScopeLabel(deleteTarget.lab_id, labMap)}
          busy={deleteBusy}
          error={deleteError}
          onConfirm={handleConfirmDelete}
          onClose={() => {
            setDeleteError(null);
            setDeleteTarget(null);
          }}
        />
      )}
    </div>
  );
}
