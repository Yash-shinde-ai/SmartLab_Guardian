import { useState, useMemo } from 'react';
import {
    Search,
    X,
    Eye,
    MoreHorizontal,
    AlertCircle,
} from 'lucide-react';

// Types
interface WorkstationUser {
    id: string;
    name: string;
    userId: string;
    workstationId: string;
    workstationName: string;
    status: 'Active' | 'Idle' | 'Offline' | 'Unknown';
    sessionStart: string;
    lastActivity: string;
    sessionDuration: string;
    labName: string;
}

interface UserDetailData extends WorkstationUser {
    sessionId: string;
    sessionStatus: 'Active' | 'Paused' | 'Ended';
    activityLog: Array<{
        time: string;
        event: string;
    }>;
}

// Demo data
const DEMO_USERS: WorkstationUser[] = [
    {
        id: 'USER-001',
        name: 'Aisha Patel',
        userId: 'AP-2401',
        workstationId: 'WS-LAB-A-01',
        workstationName: 'Lab A - Workstation 1',
        status: 'Active',
        sessionStart: '2026-01-09 09:15:00',
        lastActivity: '1 min ago',
        sessionDuration: '2h 45m',
        labName: 'AI/ML Laboratory',
    },
    {
        id: 'USER-002',
        name: 'Marcus Johnson',
        userId: 'MJ-2402',
        workstationId: 'WS-LAB-A-02',
        workstationName: 'Lab A - Workstation 2',
        status: 'Active',
        sessionStart: '2026-01-09 08:30:00',
        lastActivity: '3 min ago',
        sessionDuration: '3h 30m',
        labName: 'AI/ML Laboratory',
    },
    {
        id: 'USER-003',
        name: 'Dr. Elena Rodriguez',
        userId: 'ER-2403',
        workstationId: 'WS-LAB-B-03',
        workstationName: 'Lab B - Workstation 3',
        status: 'Idle',
        sessionStart: '2026-01-09 07:45:00',
        lastActivity: '45 min ago',
        sessionDuration: '4h 15m',
        labName: 'Data Science Lab',
    },
    {
        id: 'USER-004',
        name: 'James Chen',
        userId: 'JC-2404',
        workstationId: 'WS-LAB-C-04',
        workstationName: 'Lab C - Workstation 4',
        status: 'Active',
        sessionStart: '2026-01-09 10:00:00',
        lastActivity: '2 min ago',
        sessionDuration: '1h 20m',
        labName: 'Computer Lab 1',
    },
    {
        id: 'USER-005',
        name: 'Sofia Martinez',
        userId: 'SM-2405',
        workstationId: 'WS-LAB-C-05',
        workstationName: 'Lab C - Workstation 5',
        status: 'Offline',
        sessionStart: '--',
        lastActivity: '2 hours ago',
        sessionDuration: '--',
        labName: 'Computer Lab 1',
    },
    {
        id: 'USER-006',
        name: 'Raj Kumar',
        userId: 'RK-2406',
        workstationId: 'WS-LAB-B-06',
        workstationName: 'Lab B - Workstation 6',
        status: 'Active',
        sessionStart: '2026-01-09 09:30:00',
        lastActivity: 'Just now',
        sessionDuration: '2h 20m',
        labName: 'Data Science Lab',
    },
    {
        id: 'USER-007',
        name: 'Amara Okonkwo',
        userId: 'AO-2407',
        workstationId: 'WS-LAB-A-07',
        workstationName: 'Lab A - Workstation 7',
        status: 'Idle',
        sessionStart: '2026-01-09 08:15:00',
        lastActivity: '1 hour ago',
        sessionDuration: '3h 45m',
        labName: 'AI/ML Laboratory',
    },
];

// Summary Cards Component
function SummaryCard({ label, value }: { label: string; value: string }) {
    return (
        <div className="users-summary-card">
            <div className="card-label">{label}</div>
            <div className="card-value">{value}</div>
        </div>
    );
}

// Status Badge Component
function StatusBadge({ status }: { status: 'Active' | 'Idle' | 'Offline' | 'Unknown' }) {
    const statusConfig = {
        Active: { color: '#34d399', label: 'Active' },
        Idle: { color: '#fbbf24', label: 'Idle' },
        Offline: { color: '#fb7185', label: 'Offline' },
        Unknown: { color: '#94a3b8', label: 'Unknown' },
    };

    const config = statusConfig[status];

    return (
        <span className="status-badge" style={{ '--status-color': config.color } as any}>
            <span className="status-dot" />
            {config.label}
        </span>
    );
}

// User Detail Drawer
function UserDetailDrawer({
    user,
    onClose,
}: {
    user: WorkstationUser;
    onClose: () => void;
}) {
    const detailData: UserDetailData = {
        ...user,
        sessionId: `SESSION-${user.id}-20260109`,
        sessionStatus: user.status === 'Offline' ? 'Ended' : user.status === 'Idle' ? 'Paused' : 'Active',
        activityLog: [
            { time: '10:42 AM', event: 'Session started' },
            { time: '10:50 AM', event: 'User activity detected - Python development' },
            { time: '11:15 AM', event: 'Code compile initiated' },
            { time: '11:32 AM', event: 'User became idle' },
            { time: '11:58 AM', event: 'Activity resumed' },
        ],
    };

    return (
        <div className="users-drawer-backdrop" onClick={onClose}>
            <aside className="users-detail-drawer" onClick={(e) => e.stopPropagation()}>
                <button type="button" className="drawer-close-btn" onClick={onClose}>
                    <X size={18} />
                </button>

                <div className="drawer-header">
                    <h2>User Details</h2>
                    <p className="drawer-subtitle">Workstation session information</p>
                </div>

                <div className="drawer-section">
                    <h3>User Information</h3>
                    <div className="detail-row">
                        <span className="detail-label">User Name</span>
                        <span className="detail-value">{detailData.name}</span>
                    </div>
                    <div className="detail-row">
                        <span className="detail-label">User ID</span>
                        <span className="detail-value">{detailData.userId}</span>
                    </div>
                    <div className="detail-row">
                        <span className="detail-label">Session ID</span>
                        <span className="detail-value" style={{ fontSize: '11px', fontFamily: 'monospace' }}>
                            {detailData.sessionId}
                        </span>
                    </div>
                </div>

                <div className="drawer-section">
                    <h3>Workstation</h3>
                    <div className="detail-row">
                        <span className="detail-label">Workstation ID</span>
                        <span className="detail-value">{detailData.workstationId}</span>
                    </div>
                    <div className="detail-row">
                        <span className="detail-label">Workstation Name</span>
                        <span className="detail-value">{detailData.workstationName}</span>
                    </div>
                    <div className="detail-row">
                        <span className="detail-label">Laboratory</span>
                        <span className="detail-value">{detailData.labName}</span>
                    </div>
                    <div className="detail-row">
                        <span className="detail-label">Status</span>
                        <StatusBadge status={detailData.status} />
                    </div>
                </div>

                <div className="drawer-section">
                    <h3>Current Session</h3>
                    <div className="detail-row">
                        <span className="detail-label">Session Start</span>
                        <span className="detail-value">
                            {detailData.sessionStart === '--' ? '--' : detailData.sessionStart}
                        </span>
                    </div>
                    <div className="detail-row">
                        <span className="detail-label">Last Activity</span>
                        <span className="detail-value">{detailData.lastActivity}</span>
                    </div>
                    <div className="detail-row">
                        <span className="detail-label">Session Duration</span>
                        <span className="detail-value">
                            {detailData.sessionDuration === '--' ? '--' : detailData.sessionDuration}
                        </span>
                    </div>
                    <div className="detail-row">
                        <span className="detail-label">Session Status</span>
                        <span className="detail-value">{detailData.sessionStatus}</span>
                    </div>
                </div>

                <div className="drawer-section">
                    <h3>Activity Log</h3>
                    {detailData.activityLog.length > 0 ? (
                        <div className="activity-timeline">
                            {detailData.activityLog.map((entry, idx) => (
                                <div key={idx} className="timeline-entry">
                                    <span className="timeline-time">{entry.time}</span>
                                    <span className="timeline-event">{entry.event}</span>
                                </div>
                            ))}
                        </div>
                    ) : (
                        <div className="no-data">No activity data available.</div>
                    )}
                </div>

                <div className="drawer-footer">
                    <p className="privacy-note">
                        SmartLab Guardian displays only information required for laboratory monitoring and
                        workstation management.
                    </p>
                </div>
            </aside>
        </div>
    );
}

// Main Users Page Component
export default function UsersPage() {
    const [users] = useState<WorkstationUser[]>(DEMO_USERS);
    const [search, setSearch] = useState('');
    const [statusFilter, setStatusFilter] = useState('All');
    const [workstationFilter, setWorkstationFilter] = useState('All');
    const [sessionFilter, setSessionFilter] = useState('All');
    const [selectedUser, setSelectedUser] = useState<WorkstationUser | null>(null);

    // Calculate summary stats
    const totalUsers = users.length;
    const activeSessions = users.filter((u) => u.status === 'Active').length;
    const workstationsInUse = new Set(users.filter((u) => u.status !== 'Offline').map((u) => u.workstationId))
        .size;
    const offlineUsers = users.filter((u) => u.status === 'Offline').length;

    // Filter users
    const filteredUsers = useMemo(() => {
        return users.filter((user) => {
            const matchesSearch =
                user.name.toLowerCase().includes(search.toLowerCase()) ||
                user.userId.toLowerCase().includes(search.toLowerCase()) ||
                user.workstationId.toLowerCase().includes(search.toLowerCase());

            const matchesStatus = statusFilter === 'All' || user.status === statusFilter;

            const matchesSession =
                sessionFilter === 'All' ||
                (sessionFilter === 'Active' && user.status === 'Active') ||
                (sessionFilter === 'Ended' && user.status === 'Offline');

            return matchesSearch && matchesStatus && matchesSession;
        });
    }, [users, search, statusFilter, sessionFilter, workstationFilter]);

    const clearFilters = () => {
        setSearch('');
        setStatusFilter('All');
        setWorkstationFilter('All');
        setSessionFilter('All');
    };

    return (
        <div className="users-page">
            {/* Page Header */}
            <div className="users-page-header">
                <div className="header-content">
                    <h1 className="page-title">Users</h1>
                    <p className="page-subtitle">Monitor workstation users and their active laboratory sessions.</p>
                </div>
                <div className="header-actions">
                    <button className="action-btn" title="User creation not yet supported">
                        + Add User
                    </button>
                    <button className="action-btn secondary">Export</button>
                </div>
            </div>

            {/* Summary Cards */}
            <div className="users-summary-grid">
                <SummaryCard label="Total Users" value={String(totalUsers)} />
                <SummaryCard label="Active Sessions" value={String(activeSessions)} />
                <SummaryCard label="Workstations In Use" value={String(workstationsInUse)} />
                <SummaryCard label="Offline / Inactive" value={String(offlineUsers)} />
            </div>

            {/* Search and Filter Bar */}
            <div className="users-toolbar">
                <div className="search-box">
                    <Search size={16} />
                    <input
                        type="text"
                        placeholder="Search users, workstation ID..."
                        value={search}
                        onChange={(e) => setSearch(e.target.value)}
                    />
                </div>

                <div className="filter-controls">
                    <div className="filter-group">
                        <label>Status</label>
                        <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
                            <option>All</option>
                            <option>Active</option>
                            <option>Idle</option>
                            <option>Offline</option>
                        </select>
                    </div>

                    <div className="filter-group">
                        <label>Session</label>
                        <select value={sessionFilter} onChange={(e) => setSessionFilter(e.target.value)}>
                            <option>All</option>
                            <option>Active</option>
                            <option>Ended</option>
                        </select>
                    </div>

                    <button className="clear-filters-btn" onClick={clearFilters}>
                        Clear Filters
                    </button>
                </div>
            </div>

            {/* Users Table */}
            <div className="users-table-container">
                {filteredUsers.length > 0 ? (
                    <table className="users-table">
                        <thead>
                            <tr>
                                <th>User</th>
                                <th>Workstation</th>
                                <th>Status</th>
                                <th>Session Start</th>
                                <th>Last Activity</th>
                                <th>Session Duration</th>
                                <th>Actions</th>
                            </tr>
                        </thead>
                        <tbody>
                            {filteredUsers.map((user) => (
                                <tr key={user.id}>
                                    <td>
                                        <div className="user-cell">
                                            <div className="user-name">{user.name}</div>
                                            <div className="user-id">{user.userId}</div>
                                        </div>
                                    </td>
                                    <td>
                                        <div className="workstation-cell">
                                            <div className="ws-id">{user.workstationId}</div>
                                            <div className="ws-lab">{user.labName}</div>
                                        </div>
                                    </td>
                                    <td>
                                        <StatusBadge status={user.status} />
                                    </td>
                                    <td className="time-cell">{user.sessionStart}</td>
                                    <td className="time-cell">{user.lastActivity}</td>
                                    <td className="time-cell">{user.sessionDuration}</td>
                                    <td>
                                        <div className="actions-cell">
                                            <button
                                                className="icon-btn"
                                                onClick={() => setSelectedUser(user)}
                                                title="View details"
                                            >
                                                <Eye size={16} />
                                            </button>
                                            <button className="icon-btn" title="More options">
                                                <MoreHorizontal size={16} />
                                            </button>
                                        </div>
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                ) : (
                    <div className="empty-state">
                        <AlertCircle size={32} />
                        <h3>
                            {search || statusFilter !== 'All' || sessionFilter !== 'All'
                                ? 'No matching users'
                                : 'No users found'}
                        </h3>
                        <p>
                            {search || statusFilter !== 'All' || sessionFilter !== 'All'
                                ? 'Try changing your search or filters.'
                                : 'Users will appear here when workstation sessions are detected.'}
                        </p>
                        {(search || statusFilter !== 'All' || sessionFilter !== 'All') && (
                            <button className="empty-action-btn" onClick={clearFilters}>
                                Clear Filters
                            </button>
                        )}
                    </div>
                )}
            </div>

            {/* User Detail Drawer */}
            {selectedUser && <UserDetailDrawer user={selectedUser} onClose={() => setSelectedUser(null)} />}
        </div>
    );
}
