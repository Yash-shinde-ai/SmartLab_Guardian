import { useState, useMemo } from 'react';
import {
  AlertTriangle, Check, ChevronDown, Clock, Eye, FileText,
  KeyRound, MoreHorizontal, Pause, Play, Power, RefreshCw,
  Search, ShieldAlert, Trash2, X, CalendarClock, Ban, PlayCircle,
  ShieldCheck, Clock3, Activity, MonitorSmartphone, User, Zap, Settings,
  ArrowRight, AlertCircle
} from 'lucide-react';

type OverrideType = 'PAUSE_MONITORING' | 'PREVENT_SHUTDOWN' | 'EXTEND_SESSION' | 'DISABLE_POLICY' | 'RESUME_MONITORING' | 'FORCE_SHUTDOWN';
type OverrideStatus = 'ACTIVE' | 'SCHEDULED' | 'EXPIRING_SOON' | 'EXPIRED' | 'REVOKED' | 'FAILED';
type TargetType = 'WORKSTATION' | 'LAB' | 'MULTIPLE';

interface Workstation {
  id: string;
  lab: string;
  status: 'ONLINE' | 'OFFLINE' | 'IDLE';
  currentPolicy: string;
  lastActivity: string;
  currentUser?: string;
}

interface Override {
  id: string;
  type: OverrideType;
  targetType: TargetType;
  targets: string[];
  lab: string;
  status: OverrideStatus;
  startedAt: string;
  expiresAt: string;
  requestedBy: string;
  reason: string;
  notes?: string;
}

interface AuditLogEntry {
  id: string;
  timestamp: string;
  administrator: string;
  action: string;
  target: string;
  previousPolicyState: string;
  overrideState: string;
  duration: string;
  reason: string;
  result: string;
}

const LABS = ['All Laboratories', 'AI/ML Laboratory', 'Data Science Lab', 'Computer Lab 1', 'Computer Lab 2', 'Networking Lab'];
const WORKSTATIONS: Workstation[] = [
  { id: 'PC-001', lab: 'Computer Lab 1', status: 'ONLINE', currentPolicy: 'Idle Shutdown Enabled', lastActivity: '2 mins ago', currentUser: 'student_01' },
  { id: 'PC-002', lab: 'Computer Lab 1', status: 'ONLINE', currentPolicy: 'Idle Shutdown Enabled', lastActivity: '5 mins ago', currentUser: 'student_02' },
  { id: 'PC-003', lab: 'Computer Lab 1', status: 'IDLE', currentPolicy: 'Idle Shutdown Enabled', lastActivity: '15 mins ago' },
  { id: 'PC-004', lab: 'Computer Lab 1', status: 'ONLINE', currentPolicy: 'Protected (Session Active)', lastActivity: '1 min ago', currentUser: 'faculty_01' },
  { id: 'PC-005', lab: 'AI/ML Laboratory', status: 'ONLINE', currentPolicy: 'High CPU Protection', lastActivity: '3 mins ago', currentUser: 'researcher_01' },
  { id: 'PC-006', lab: 'AI/ML Laboratory', status: 'OFFLINE', currentPolicy: 'Standard', lastActivity: '2 hours ago' },
  { id: 'PC-007', lab: 'Data Science Lab', status: 'ONLINE', currentPolicy: 'Idle Shutdown Enabled', lastActivity: '8 mins ago', currentUser: 'student_03' },
  { id: 'PC-008', lab: 'Data Science Lab', status: 'IDLE', currentPolicy: 'Idle Shutdown Enabled', lastActivity: '20 mins ago' },
];

const ACTIVE_OVERRIDES: Override[] = [
  {
    id: 'OVR-001',
    type: 'PREVENT_SHUTDOWN',
    targetType: 'MULTIPLE',
    targets: ['PC-001', 'PC-002', 'PC-003'],
    lab: 'Computer Lab 1',
    status: 'ACTIVE',
    startedAt: '05:30 PM',
    expiresAt: '06:00 PM',
    requestedBy: 'Administrator',
    reason: 'Extended practical session',
    notes: 'Faculty requested additional time for ML training'
  },
  {
    id: 'OVR-002',
    type: 'PAUSE_MONITORING',
    targetType: 'WORKSTATION',
    targets: ['PC-005'],
    lab: 'AI/ML Laboratory',
    status: 'EXPIRING_SOON',
    startedAt: '04:45 PM',
    expiresAt: '05:15 PM',
    requestedBy: 'Lab Manager',
    reason: 'System maintenance',
  },
];

const SCHEDULED_OVERRIDES: Override[] = [
  {
    id: 'OVR-003',
    type: 'DISABLE_POLICY',
    targetType: 'LAB',
    targets: ['Computer Lab 1'],
    lab: 'Computer Lab 1',
    status: 'SCHEDULED',
    startedAt: '09:00 AM',
    expiresAt: '05:00 PM',
    requestedBy: 'Administrator',
    reason: 'Scheduled maintenance window',
  },
];

const AUDIT_LOG: AuditLogEntry[] = [
  {
    id: 'AUD-001',
    timestamp: '08:42 PM',
    administrator: 'Administrator',
    action: 'Prevent Shutdown',
    target: 'Lab 1 / PC-004',
    previousPolicyState: 'Shutdown Enabled',
    overrideState: 'Shutdown Prevented',
    duration: '30 min',
    reason: 'Extended practical session',
    result: 'Successful'
  },
  {
    id: 'AUD-002',
    timestamp: '07:15 PM',
    administrator: 'Lab Manager',
    action: 'Pause Monitoring',
    target: 'AI/ML Lab / PC-005',
    previousPolicyState: 'Monitoring Active',
    overrideState: 'Monitoring Paused',
    duration: '15 min',
    reason: 'System maintenance',
    result: 'Successful'
  },
  {
    id: 'AUD-003',
    timestamp: '06:30 PM',
    administrator: 'Administrator',
    action: 'Revoke Override',
    target: 'Lab 1 / PC-001',
    previousPolicyState: 'Override Active',
    overrideState: 'Policy Restored',
    duration: 'N/A',
    reason: 'Session completed',
    result: 'Successful'
  },
];

const OVERRIDE_TYPES: { type: OverrideType; label: string; icon: any; dangerous: boolean }[] = [
  { type: 'PAUSE_MONITORING', label: 'Pause Monitoring', icon: <Pause size={16} />, dangerous: false },
  { type: 'RESUME_MONITORING', label: 'Resume Monitoring', icon: <Play size={16} />, dangerous: false },
  { type: 'PREVENT_SHUTDOWN', label: 'Prevent Shutdown', icon: <ShieldCheck size={16} />, dangerous: false },
  { type: 'FORCE_SHUTDOWN', label: 'Force Shutdown', icon: <Power size={16} />, dangerous: true },
  { type: 'EXTEND_SESSION', label: 'Extend Session', icon: <Clock3 size={16} />, dangerous: false },
  { type: 'DISABLE_POLICY', label: 'Disable Policy', icon: <Ban size={16} />, dangerous: true },
];

const DURATION_OPTIONS = ['15 minutes', '30 minutes', '1 hour', '2 hours', 'Until end of session', 'Custom'];

function SelectControl({ value, options, onChange }: { value: string; options: string[]; onChange: (value: string) => void }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="override-select">
      <button type="button" className="override-select__button" onClick={() => setOpen((current) => !current)}>
        <span>{value}</span>
        <ChevronDown size={14} />
      </button>
      {open && (
        <div className="override-select__menu">
          {options.map((option) => (
            <button
              type="button"
              key={option}
              onClick={() => {
                onChange(option);
                setOpen(false);
              }}
            >
              {option}
              {option === value && <Check size={14} />}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function StatusBadge({ status }: { status: OverrideStatus }) {
  const config: Record<OverrideStatus, { color: string; label: string }> = {
    ACTIVE: { color: '#4ade80', label: 'Active' },
    SCHEDULED: { color: '#60a5fa', label: 'Scheduled' },
    EXPIRING_SOON: { color: '#fbbf24', label: 'Expiring Soon' },
    EXPIRED: { color: '#94a3b8', label: 'Expired' },
    REVOKED: { color: '#f87171', label: 'Revoked' },
    FAILED: { color: '#ef4444', label: 'Failed' },
  };
  const { color, label } = config[status];
  return (
    <span className="override-status-badge" style={{ color, borderColor: color }}>
      <span className="status-dot" style={{ background: color }} />
      {label}
    </span>
  );
}

function StatCard({ label, value, icon, tone }: { label: string; value: string; icon: any; tone: string }) {
  const toneColors: Record<string, string> = {
    blue: '#60a5fa',
    green: '#4ade80',
    amber: '#fbbf24',
    red: '#f87171',
    cyan: '#22d3ee',
  };
  return (
    <div className="override-stat-card">
      <div className="override-stat-top">
        <span>{label}</span>
        <span className="override-stat-icon" style={{ color: toneColors[tone], borderColor: toneColors[tone] }}>
          {icon}
        </span>
      </div>
      <div className="override-stat-value">{value}</div>
    </div>
  );
}

function WorkstationSelector({
  selected,
  onSelect,
  onClear
}: {
  selected: Workstation[];
  onSelect: (ws: Workstation) => void;
  onClear: () => void;
}) {
  const [search, setSearch] = useState('');
  const [labFilter, setLabFilter] = useState('All Laboratories');

  const filtered = WORKSTATIONS.filter((ws) => {
    const matchesSearch = `${ws.id} ${ws.lab}`.toLowerCase().includes(search.toLowerCase());
    const matchesLab = labFilter === 'All Laboratories' || ws.lab === labFilter;
    return matchesSearch && matchesLab;
  });

  return (
    <div className="workstation-selector">
      <div className="selector-header">
        <h3>Select Target</h3>
        <div className="selector-actions">
          <button type="button" onClick={onClear} disabled={selected.length === 0}>
            Clear Selection
          </button>
        </div>
      </div>

      <div className="selector-filters">
        <div className="selector-search">
          <Search size={14} />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search workstations..."
          />
        </div>
        <SelectControl value={labFilter} options={LABS} onChange={setLabFilter} />
      </div>

      <div className="workstation-list">
        {filtered.map((ws) => {
          const isSelected = selected.some((s) => s.id === ws.id);
          return (
            <button
              key={ws.id}
              type="button"
              className={`workstation-item ${isSelected ? 'selected' : ''}`}
              onClick={() => onSelect(ws)}
            >
              <div className="workstation-item-main">
                <div className="workstation-item-header">
                  <span className="workstation-id">{ws.id}</span>
                  <MonitorSmartphone size={14} />
                </div>
                <div className="workstation-lab">{ws.lab}</div>
              </div>
              <div className="workstation-item-details">
                <div className="workstation-detail">
                  <span>Status:</span>
                  <strong>{ws.status}</strong>
                </div>
                <div className="workstation-detail">
                  <span>Policy:</span>
                  <strong>{ws.currentPolicy}</strong>
                </div>
                {ws.currentUser && (
                  <div className="workstation-detail">
                    <User size={12} />
                    <strong>{ws.currentUser}</strong>
                  </div>
                )}
                <div className="workstation-detail">
                  <Clock size={12} />
                  <span>{ws.lastActivity}</span>
                </div>
              </div>
              {isSelected && <Check size={16} className="selection-check" />}
            </button>
          );
        })}
      </div>
    </div>
  );
}

function OverrideConfig({
  selectedType,
  onTypeChange,
  duration,
  onDurationChange,
  reason,
  onReasonChange,
  notes,
  onNotesChange
}: {
  selectedType: OverrideType;
  onTypeChange: (type: OverrideType) => void;
  duration: string;
  onDurationChange: (duration: string) => void;
  reason: string;
  onReasonChange: (reason: string) => void;
  notes: string;
  onNotesChange: (notes: string) => void;
}) {
  const selectedOverride = OVERRIDE_TYPES.find((o) => o.type === selectedType);

  return (
    <div className="override-config">
      <h3>Override Configuration</h3>

      <div className="config-field">
        <label>Override Type</label>
        <div className="override-type-grid">
          {OVERRIDE_TYPES.map((override) => (
            <button
              key={override.type}
              type="button"
              className={`override-type-button ${selectedType === override.type ? 'active' : ''} ${override.dangerous ? 'dangerous' : ''}`}
              onClick={() => onTypeChange(override.type)}
            >
              <span className="override-type-icon">{override.icon}</span>
              <span>{override.label}</span>
              {override.dangerous && <AlertTriangle size={12} className="danger-icon" />}
            </button>
          ))}
        </div>
      </div>

      <div className="config-field">
        <label>Duration</label>
        <SelectControl value={duration} options={DURATION_OPTIONS} onChange={onDurationChange} />
      </div>

      <div className="config-field">
        <label>Reason for Override <span className="required">*</span></label>
        <input
          value={reason}
          onChange={(e) => onReasonChange(e.target.value)}
          placeholder="e.g., Faculty requested additional practical time"
          className="config-input"
        />
      </div>

      <div className="config-field">
        <label>Notes (Optional)</label>
        <textarea
          value={notes}
          onChange={(e) => onNotesChange(e.target.value)}
          placeholder="Additional context or instructions..."
          className="config-textarea"
          rows={3}
        />
      </div>

      {selectedOverride?.dangerous && (
        <div className="config-warning">
          <AlertTriangle size={16} />
          <div>
            <strong>Dangerous Action</strong>
            <span>This action will significantly impact system operations. Ensure you have proper authorization.</span>
          </div>
        </div>
      )}
    </div>
  );
}

function ConfirmationModal({
  isOpen,
  onClose,
  onConfirm,
  targets,
  overrideType,
  duration,
  reason,
  isDangerous
}: {
  isOpen: boolean;
  onClose: () => void;
  onConfirm: () => void;
  targets: Workstation[];
  overrideType: OverrideType;
  duration: string;
  reason: string;
  isDangerous: boolean;
}) {
  if (!isOpen) return null;

  const overrideLabel = OVERRIDE_TYPES.find((o) => o.type === overrideType)?.label || overrideType;
  const targetSummary = targets.length === 1
    ? targets[0].id
    : `${targets[0].lab} → ${targets.map((t) => t.id).join(', ')}`;

  return (
    <div className="override-modal-backdrop" onClick={onClose}>
      <div className="override-modal" onClick={(e) => e.stopPropagation()}>
        <button type="button" className="override-modal-close" onClick={onClose}>
          <X size={18} />
        </button>

        <div className="modal-icon">
          {isDangerous ? <AlertTriangle size={32} /> : <ShieldCheck size={32} />}
        </div>

        <h2>Confirm Override</h2>
        <p className="modal-subtitle">You are about to apply the following override:</p>

        <div className="modal-details">
          <div className="modal-detail-row">
            <span>Action:</span>
            <strong>{overrideLabel}</strong>
          </div>
          <div className="modal-detail-row">
            <span>Target:</span>
            <strong>{targetSummary}</strong>
          </div>
          <div className="modal-detail-row">
            <span>Duration:</span>
            <strong>{duration}</strong>
          </div>
          <div className="modal-detail-row">
            <span>Reason:</span>
            <strong>{reason}</strong>
          </div>
        </div>

        {isDangerous && (
          <div className="modal-warning">
            <AlertTriangle size={16} />
            <span>This action will temporarily supersede the configured automation policy and may impact system operations.</span>
          </div>
        )}

        <div className="modal-actions">
          <button type="button" onClick={onClose}>Cancel</button>
          <button
            type="button"
            className={isDangerous ? 'danger-button' : 'confirm-button'}
            onClick={onConfirm}
          >
            {isDangerous ? <Power size={14} /> : <Check size={14} />}
            Confirm Override
          </button>
        </div>
      </div>
    </div>
  );
}

function ActiveOverridesTable({ overrides, onExtend, onRevoke, onViewDetails }: {
  overrides: Override[];
  onExtend: (id: string) => void;
  onRevoke: (id: string) => void;
  onViewDetails: (id: string) => void;
}) {
  const [menuOpen, setMenuOpen] = useState<string | null>(null);

  const getRemainingTime = (expiresAt: string) => {
    const now = new Date();
    const expires = new Date(expiresAt);
    const diff = expires.getTime() - now.getTime();
    const minutes = Math.floor(diff / 60000);
    return minutes > 0 ? `${minutes} min` : 'Expired';
  };

  return (
    <div className="overrides-table-section">
      <div className="overrides-table-header">
        <h2>Active Overrides</h2>
        <span className="overrides-count">{overrides.length} active</span>
      </div>

      <div className="overrides-table-wrap">
        <table className="overrides-table">
          <thead>
            <tr>
              <th>Target</th>
              <th>Lab</th>
              <th>Override</th>
              <th>Started</th>
              <th>Expires</th>
              <th>Remaining</th>
              <th>Requested By</th>
              <th>Reason</th>
              <th>Status</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {overrides.map((override) => (
              <tr key={override.id}>
                <td>
                  <strong>{override.targets.join(', ')}</strong>
                </td>
                <td>{override.lab}</td>
                <td>
                  <span className="override-type-cell">
                    {OVERRIDE_TYPES.find((o) => o.type === override.type)?.icon}
                    {OVERRIDE_TYPES.find((o) => o.type === override.type)?.label}
                  </span>
                </td>
                <td>{override.startedAt}</td>
                <td>{override.expiresAt}</td>
                <td>
                  <strong>{getRemainingTime(override.expiresAt)}</strong>
                </td>
                <td>{override.requestedBy}</td>
                <td>{override.reason}</td>
                <td><StatusBadge status={override.status} /></td>
                <td className="actions-cell">
                  <button
                    type="button"
                    className="table-more-button"
                    onClick={() => setMenuOpen(menuOpen === override.id ? null : override.id)}
                  >
                    <MoreHorizontal size={16} />
                  </button>
                  {menuOpen === override.id && (
                    <div className="action-menu">
                      <button type="button" onClick={() => { onViewDetails(override.id); setMenuOpen(null); }}>
                        <Eye size={14} /> View Details
                      </button>
                      <button type="button" onClick={() => { onExtend(override.id); setMenuOpen(null); }}>
                        <Clock3 size={14} /> Extend
                      </button>
                      <button type="button" onClick={() => { onRevoke(override.id); setMenuOpen(null); }} className="danger">
                        <Trash2 size={14} /> Revoke
                      </button>
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function ScheduledOverridesTable({ overrides, onEdit, onCancel, onRunNow }: {
  overrides: Override[];
  onEdit: (id: string) => void;
  onCancel: (id: string) => void;
  onRunNow: (id: string) => void;
}) {
  const [menuOpen, setMenuOpen] = useState<string | null>(null);

  return (
    <div className="overrides-table-section">
      <div className="overrides-table-header">
        <h2>Scheduled Overrides</h2>
        <span className="overrides-count">{overrides.length} scheduled</span>
      </div>

      <div className="overrides-table-wrap">
        <table className="overrides-table">
          <thead>
            <tr>
              <th>Override</th>
              <th>Target</th>
              <th>Start</th>
              <th>End</th>
              <th>Requested By</th>
              <th>Status</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {overrides.map((override) => (
              <tr key={override.id}>
                <td>
                  <span className="override-type-cell">
                    {OVERRIDE_TYPES.find((o) => o.type === override.type)?.icon}
                    {OVERRIDE_TYPES.find((o) => o.type === override.type)?.label}
                  </span>
                </td>
                <td>
                  <strong>{override.targets.join(', ')}</strong>
                  <small>{override.lab}</small>
                </td>
                <td>{override.startedAt}</td>
                <td>{override.expiresAt}</td>
                <td>{override.requestedBy}</td>
                <td><StatusBadge status={override.status} /></td>
                <td className="actions-cell">
                  <button
                    type="button"
                    className="table-more-button"
                    onClick={() => setMenuOpen(menuOpen === override.id ? null : override.id)}
                  >
                    <MoreHorizontal size={16} />
                  </button>
                  {menuOpen === override.id && (
                    <div className="action-menu">
                      <button type="button" onClick={() => { onEdit(override.id); setMenuOpen(null); }}>
                        <Settings size={14} /> Edit
                      </button>
                      <button type="button" onClick={() => { onRunNow(override.id); setMenuOpen(null); }}>
                        <PlayCircle size={14} /> Run Now
                      </button>
                      <button type="button" onClick={() => { onCancel(override.id); setMenuOpen(null); }} className="danger">
                        <X size={14} /> Cancel
                      </button>
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function AuditLogSection({ entries }: { entries: AuditLogEntry[] }) {
  return (
    <div className="audit-log-section">
      <div className="audit-log-header">
        <h2>Override History / Audit Log</h2>
        <button type="button" className="export-button">
          <FileText size={14} /> Export Log
        </button>
      </div>

      <div className="audit-log-table-wrap">
        <table className="audit-log-table">
          <thead>
            <tr>
              <th>Timestamp</th>
              <th>Administrator</th>
              <th>Action</th>
              <th>Target</th>
              <th>Previous State</th>
              <th>Override State</th>
              <th>Duration</th>
              <th>Reason</th>
              <th>Result</th>
            </tr>
          </thead>
          <tbody>
            {entries.map((entry) => (
              <tr key={entry.id}>
                <td>{entry.timestamp}</td>
                <td>{entry.administrator}</td>
                <td>
                  <span className="audit-action">{entry.action}</span>
                </td>
                <td>{entry.target}</td>
                <td>{entry.previousPolicyState}</td>
                <td>{entry.overrideState}</td>
                <td>{entry.duration}</td>
                <td>{entry.reason}</td>
                <td>
                  <span className={`audit-result ${entry.result === 'Successful' ? 'success' : 'failed'}`}>
                    {entry.result === 'Successful' ? <Check size={12} /> : <AlertCircle size={12} />}
                    {entry.result}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export default function OverridesPage() {
  const [selectedWorkstations, setSelectedWorkstations] = useState<Workstation[]>([]);
  const [overrideType, setOverrideType] = useState<OverrideType>('PREVENT_SHUTDOWN');
  const [duration, setDuration] = useState('30 minutes');
  const [reason, setReason] = useState('');
  const [notes, setNotes] = useState('');
  const [showConfirm, setShowConfirm] = useState(false);
  const [activeTab, setActiveTab] = useState<'active' | 'scheduled' | 'audit'>('active');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const stats = useMemo(() => ({
    active: ACTIVE_OVERRIDES.filter((o) => o.status === 'ACTIVE').length,
    scheduled: SCHEDULED_OVERRIDES.length,
    expiringSoon: ACTIVE_OVERRIDES.filter((o) => o.status === 'EXPIRING_SOON').length,
    todayActions: AUDIT_LOG.filter((a) => a.timestamp.includes('PM')).length,
  }), []);

  const handleWorkstationSelect = (workstation: Workstation) => {
    setSelectedWorkstations((prev) => {
      const exists = prev.some((w) => w.id === workstation.id);
      if (exists) {
        return prev.filter((w) => w.id !== workstation.id);
      }
      return [...prev, workstation];
    });
  };

  const handleApplyOverride = () => {
    if (selectedWorkstations.length === 0) {
      setError('Please select at least one target workstation');
      return;
    }
    if (!reason.trim()) {
      setError('Please provide a reason for the override');
      return;
    }
    setShowConfirm(true);
  };

  const handleConfirmOverride = () => {
    setLoading(true);
    setError('');

    // Simulate API call
    setTimeout(() => {
      setLoading(false);
      setShowConfirm(false);
      setSelectedWorkstations([]);
      setReason('');
      setNotes('');
      // In real implementation, this would call the backend API
    }, 1500);
  };

  const handleRevokeOverride = (id: string) => {
    // In real implementation, this would call the backend API
    console.log('Revoke override:', id);
  };

  const handleExtendOverride = (id: string) => {
    // In real implementation, this would call the backend API
    console.log('Extend override:', id);
  };

  const isDangerous = OVERRIDE_TYPES.find((o) => o.type === overrideType)?.dangerous || false;

  return (
    <div className="overrides-page">
      <div className="overrides-header">
        <div>
          <div className="overrides-eyebrow">
            <span className="live-dot" />
            Administrator Override Access
          </div>
          <h1>Override Center</h1>
          <p>Temporarily override automated monitoring, workstation policies, and scheduled actions.</p>
        </div>
        <div className="overrides-header-actions">
          <span className="system-online">
            <span className="status-dot" />
            System Online
          </span>
          <button type="button" className="refresh-button">
            <RefreshCw size={14} />
            Refresh
          </button>
        </div>
      </div>

      {/* Security Banner */}
      <div className="security-banner">
        <div className="security-banner-content">
          <ShieldAlert size={20} />
          <div>
            <strong>Manual Override Controls</strong>
            <span>Manual overrides can temporarily supersede automated policies and schedules. All override actions are logged for auditing.</span>
          </div>
        </div>
        <div className="security-badge">
          <KeyRound size={14} />
          Authorization Required
        </div>
      </div>

      {/* Summary Cards */}
      <div className="override-stats-grid">
        <StatCard label="Active Overrides" value={stats.active.toString()} icon={<Activity size={18} />} tone="blue" />
        <StatCard label="Scheduled Overrides" value={stats.scheduled.toString()} icon={<CalendarClock size={18} />} tone="cyan" />
        <StatCard label="Expiring Soon" value={stats.expiringSoon.toString()} icon={<Clock size={18} />} tone="amber" />
        <StatCard label="Today's Actions" value={stats.todayActions.toString()} icon={<Zap size={18} />} tone="green" />
      </div>

      {/* Quick Override Section */}
      <div className="quick-override-section">
        <div className="section-header">
          <h2>Quick Override</h2>
          <p>Quickly intervene without navigating through multiple pages</p>
        </div>

        <div className="quick-override-grid">
          <WorkstationSelector
            selected={selectedWorkstations}
            onSelect={handleWorkstationSelect}
            onClear={() => setSelectedWorkstations([])}
          />

          <OverrideConfig
            selectedType={overrideType}
            onTypeChange={setOverrideType}
            duration={duration}
            onDurationChange={setDuration}
            reason={reason}
            onReasonChange={setReason}
            notes={notes}
            onNotesChange={setNotes}
          />
        </div>

        {error && (
          <div className="override-error">
            <AlertCircle size={16} />
            {error}
          </div>
        )}

        <div className="quick-override-actions">
          <button
            type="button"
            className="apply-override-button"
            onClick={handleApplyOverride}
            disabled={selectedWorkstations.length === 0 || !reason.trim() || loading}
          >
            {loading ? (
              <>
                <RefreshCw size={16} className="spinner" />
                Applying...
              </>
            ) : (
              <>
                <ShieldCheck size={16} />
                Apply Override
                <ArrowRight size={16} />
              </>
            )}
          </button>
        </div>
      </div>

      {/* Tabs */}
      <div className="override-tabs">
        <button
          type="button"
          className={`override-tab ${activeTab === 'active' ? 'active' : ''}`}
          onClick={() => setActiveTab('active')}
        >
          <Activity size={14} />
          Active Overrides
        </button>
        <button
          type="button"
          className={`override-tab ${activeTab === 'scheduled' ? 'active' : ''}`}
          onClick={() => setActiveTab('scheduled')}
        >
          <CalendarClock size={14} />
          Scheduled Overrides
        </button>
        <button
          type="button"
          className={`override-tab ${activeTab === 'audit' ? 'active' : ''}`}
          onClick={() => setActiveTab('audit')}
        >
          <FileText size={14} />
          Audit Log
        </button>
      </div>

      {/* Tab Content */}
      {activeTab === 'active' && (
        <ActiveOverridesTable
          overrides={ACTIVE_OVERRIDES}
          onExtend={handleExtendOverride}
          onRevoke={handleRevokeOverride}
          onViewDetails={(id) => console.log('View details:', id)}
        />
      )}

      {activeTab === 'scheduled' && (
        <ScheduledOverridesTable
          overrides={SCHEDULED_OVERRIDES}
          onEdit={(id) => console.log('Edit:', id)}
          onCancel={(id) => console.log('Cancel:', id)}
          onRunNow={(id) => console.log('Run now:', id)}
        />
      )}

      {activeTab === 'audit' && <AuditLogSection entries={AUDIT_LOG} />}

      {/* Confirmation Modal */}
      <ConfirmationModal
        isOpen={showConfirm}
        onClose={() => setShowConfirm(false)}
        onConfirm={handleConfirmOverride}
        targets={selectedWorkstations}
        overrideType={overrideType}
        duration={duration}
        reason={reason}
        isDangerous={isDangerous}
      />
    </div>
  );
}
