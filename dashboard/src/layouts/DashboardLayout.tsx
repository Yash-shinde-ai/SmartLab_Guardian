import { useEffect, useRef, useState, type ComponentType, type ReactNode } from 'react';
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import {
  Activity,
  Bell,
  Calendar,
  ChevronDown,
  ClipboardCheck,
  FileCheck,
  FileText,
  FlaskConical,
  Gauge,
  Hand,
  History,
  KeyRound,
  LayoutDashboard,
  LogOut,
  Menu,
  Monitor,
  PanelLeftClose,
  PanelLeftOpen,
  Search,
  Settings,
  Shield,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Users,
  Wrench,
} from 'lucide-react';
import { ADMIN_SESSION_EXPIRED_EVENT, ApiClient } from '../services/api';
import { useOverview } from '../services/live';
import { useVerifiedSession } from '../services/session';
import CommandPalette from '../components/CommandPalette';
import {
  LAB_ASSISTANT_ROLES,
  OPERATIONAL_ROLES,
  SCHEDULE_READ_ROLES,
  canAccessAlertsFeed,
  hasOperationalAccess,
  isAdminRole,
  isStudentRole as checkIsStudentRole,
} from '../utils/roles';

interface NavItem {
  name: string;
  path: string;
  group: string;
  icon: ReactNode;
  iconComponent: ComponentType<{ size?: number }>;
  roles: readonly string[];
  keywords?: string[];
}

export interface NavGroup {
  id: string;
  label: string;
  items: NavItem[];
}

const NON_OPERATIONAL_MONITORING_ROLES = ['LAB_ASSISTANT', 'SUBJECT_TEACHER'] as const;
const SUPER_ADMIN_ONLY_ROLES = ['SUPER_ADMIN'] as const;

export const navGroups: NavGroup[] = [
  {
    id: 'overview',
    label: 'Overview',
    items: [
      {
        name: 'Dashboard',
        path: '/dashboard',
        group: 'Overview',
        icon: <LayoutDashboard size={17} />,
        iconComponent: LayoutDashboard,
        roles: OPERATIONAL_ROLES,
        keywords: ['overview', 'home', 'live', 'radar'],
      },
      {
        name: 'Copilot',
        path: '/copilot',
        group: 'Overview',
        icon: <Sparkles size={17} />,
        iconComponent: Sparkles,
        roles: OPERATIONAL_ROLES,
        keywords: ['smartlab intelligence', 'ai', 'docs', 'rag', 'chat', 'copilot', 'assistant'],
      },
    ],
  },
  {
    id: 'workstations',
    label: 'Workstations & Power',
    items: [
      {
        name: 'Workstations',
        path: '/computers',
        group: 'Workstations & Power',
        icon: <Monitor size={17} />,
        iconComponent: Monitor,
        roles: OPERATIONAL_ROLES,
        keywords: ['pcs', 'devices', 'enrollment', 'inventory', 'fleet'],
      },
      {
        name: 'Monitoring & Activity',
        path: '/activity',
        group: 'Workstations & Power',
        icon: <Activity size={17} />,
        iconComponent: Activity,
        roles: OPERATIONAL_ROLES,
        keywords: ['intelligence', 'decisions', 'telemetry', 'web', 'file', 'presence diagnostics'],
      },
      {
        name: 'Maintenance',
        path: '/maintenance',
        group: 'Workstations & Power',
        icon: <Wrench size={17} />,
        iconComponent: Wrench,
        roles: OPERATIONAL_ROLES,
        keywords: ['repairs', 'tickets', 'service'],
      },
      {
        name: 'Overrides & Shutdown',
        path: '/overrides',
        group: 'Workstations & Power',
        icon: <KeyRound size={17} />,
        iconComponent: KeyRound,
        roles: OPERATIONAL_ROLES,
        keywords: ['shutdown', 'keep on', 'power', 'exceptions'],
      },
    ],
  },
  {
    id: 'labs-teaching',
    label: 'Labs & Teaching',
    items: [
      {
        name: 'Labs & Command Center',
        path: '/labs',
        group: 'Labs & Teaching',
        icon: <FlaskConical size={17} />,
        iconComponent: FlaskConical,
        roles: OPERATIONAL_ROLES,
        keywords: ['seat map', 'command center', 'exam mode', 'lock screen', 'vision', 'camera'],
      },
      {
        name: 'Schedules & Subjects',
        path: '/schedules',
        group: 'Labs & Teaching',
        icon: <Calendar size={17} />,
        iconComponent: Calendar,
        roles: SCHEDULE_READ_ROLES,
        keywords: ['timetable', 'practicals', 'subjects', 'batches', 'teacher'],
      },
      {
        name: 'Attendance',
        path: '/attendance',
        group: 'Labs & Teaching',
        icon: <ClipboardCheck size={17} />,
        iconComponent: ClipboardCheck,
        roles: SCHEDULE_READ_ROLES,
        keywords: ['roster', 'register', 'present', 'late', 'csv'],
      },
      {
        name: 'Help Queue',
        path: '/help-queue',
        group: 'Labs & Teaching',
        icon: <Hand size={17} />,
        iconComponent: Hand,
        roles: LAB_ASSISTANT_ROLES,
        keywords: ['raise hand', 'lab assistant', 'classroom', 'student support'],
      },
    ],
  },
  {
    id: 'security',
    label: 'Security & Compliance',
    items: [
      {
        name: 'Security & Alerts',
        path: '/alerts',
        group: 'Security & Compliance',
        icon: <ShieldAlert size={17} />,
        iconComponent: ShieldAlert,
        roles: OPERATIONAL_ROLES,
        keywords: ['alerts', 'notifications', 'security events', 'violations', 'logins', 'activity'],
      },
      {
        name: 'Security & Activity',
        path: '/security-activity',
        group: 'Security & Compliance',
        icon: <Shield size={17} />,
        iconComponent: Shield,
        roles: NON_OPERATIONAL_MONITORING_ROLES,
        keywords: ['security', 'activity', 'violations'],
      },
      {
        name: 'Policies & App Control',
        path: '/policies',
        group: 'Security & Compliance',
        icon: <FileCheck size={17} />,
        iconComponent: FileCheck,
        roles: OPERATIONAL_ROLES,
        keywords: ['idle rules', 'restricted applications', 'blocklist', 'apps'],
      },
    ],
  },
  {
    id: 'analytics-system',
    label: 'Analytics & System',
    items: [
      {
        name: 'Reports & Energy',
        path: '/reports',
        group: 'Analytics & System',
        icon: <FileText size={17} />,
        iconComponent: FileText,
        roles: OPERATIONAL_ROLES,
        keywords: ['energy analytics', 'kwh', 'savings', 'exports', 'csv', 'reports'],
      },
      {
        name: 'System Health',
        path: '/system-health',
        group: 'Analytics & System',
        icon: <Gauge size={17} />,
        iconComponent: Gauge,
        roles: OPERATIONAL_ROLES,
        keywords: ['api', 'database', 'uptime', 'latency'],
      },
      {
        name: 'Audit Logs',
        path: '/audit-logs',
        group: 'Analytics & System',
        icon: <History size={17} />,
        iconComponent: History,
        roles: OPERATIONAL_ROLES,
        keywords: ['authorization', 'audit', 'trail'],
      },
      {
        name: 'Users',
        path: '/users',
        group: 'Analytics & System',
        icon: <Users size={17} />,
        iconComponent: Users,
        roles: SUPER_ADMIN_ONLY_ROLES,
        keywords: ['accounts', 'roles', 'permissions', 'teachers', 'assistants'],
      },
      {
        name: 'Settings',
        path: '/settings',
        group: 'Analytics & System',
        icon: <Settings size={17} />,
        iconComponent: Settings,
        roles: OPERATIONAL_ROLES,
        keywords: ['session', 'preferences', 'shortcuts', 'privacy'],
      },
    ],
  },
];

const navItems: NavItem[] = navGroups.flatMap((group) => group.items);

const TAB_LABELS: Record<string, string> = {
  activity: 'Workstation Activity',
  presence: 'Presence Diagnostics',
  'seat-map': 'Seat Map & Overview',
  command: 'Command Center & Exam Mode',
  vision: 'Webcam Vision',
  timetable: 'Timetable & Practicals',
  'subjects-batches': 'Subjects & Batches',
  queue: 'Live Help Queue',
  classroom: 'Classroom Monitor',
  alerts: 'Alerts Queue',
  events: 'Security Events Log',
  policies: 'Power & Shutdown Policies',
  'restricted-apps': 'Restricted Applications',
  reports: 'Reports & Exports',
  energy: 'Energy Analytics',
  overrides: 'Active Overrides',
  shutdown: 'Shutdown Queue & History',
};

export const roleLabels: Record<string, string> = {
  SUPER_ADMIN: 'Super Admin',
  LAB_ADMIN: 'Lab Admin',
  LAB_ASSISTANT: 'Lab Assistant',
  SUBJECT_TEACHER: 'Subject Teacher',
  FACULTY: 'Faculty',
  STUDENT: 'Student',
};

export function allPages(role: string | null) {
  return navItems
    .filter((item) => role !== null && item.roles.includes(role))
    .map((item) => ({
      name: item.name,
      path: item.path,
      group: item.group,
      icon: item.iconComponent,
      keywords: item.keywords ?? [],
    }));
}

export default function DashboardLayout() {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem('smartlab.sidebar_collapsed') === 'true';
    } catch {
      return false;
    }
  });
  const [collapsedGroups, setCollapsedGroups] = useState<Record<string, boolean>>(() => {
    try {
      const raw = window.localStorage.getItem('smartlab.nav_collapsed_groups');
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed === 'object') return parsed as Record<string, boolean>;
      }
    } catch {
      // Ignore storage restrictions
    }
    return {};
  });
  const [clock, setClock] = useState(new Date());
  const [unacknowledgedAlerts, setUnacknowledgedAlerts] = useState<number | null>(null);
  const [signingOut, setSigningOut] = useState(false);
  const [logoutError, setLogoutError] = useState('');
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [accountMenuOpen, setAccountMenuOpen] = useState(false);
  const accountMenuRef = useRef<HTMLDivElement>(null);
  const logoutInFlight = useRef(false);
  const location = useLocation();
  const navigate = useNavigate();
  const navigateRef = useRef(navigate);
  const verifiedSession = useVerifiedSession();
  const storedRole = verifiedSession?.role ?? ApiClient.getCurrentRole();
  const isStudentRole = checkIsStudentRole(storedRole);
  const canUseCopilot = storedRole === null || hasOperationalAccess(storedRole);
  const { snapshot: overviewSnapshot } = useOverview(storedRole !== null && hasOperationalAccess(storedRole));
  const canManageAdminSecurity = isAdminRole(storedRole);
  const hasAccountMenu = !isStudentRole && (canUseCopilot || storedRole === 'SUPER_ADMIN');
  // Keep alert polling active only for roles authorized on GET /alerts (or tests without stored role)
  const canAccessMonitoringAlerts =
    storedRole === null || canAccessAlertsFeed(storedRole);

  const activeNavItem = navItems.find(
    (item) => location.pathname === item.path || location.pathname.startsWith(`${item.path}/`),
  );
  const activeGroupId =
    (activeNavItem
      ? navGroups.find((g) => g.items.some((i) => i.path === activeNavItem.path))?.id
      : undefined) ?? null;
  const currentTabParam = new URLSearchParams(location.search).get('tab');
  const currentTabLabel = currentTabParam ? TAB_LABELS[currentTabParam] : undefined;
  const currentNav = isStudentRole
    ? 'Access Restricted'
    : activeNavItem?.name || 'Dashboard';
  const currentGroup = isStudentRole
    ? 'Restricted'
    : activeNavItem?.group || 'Overview';

  const visibleGroups = navGroups
    .map((group) => ({
      ...group,
      items: group.items.filter((item) => storedRole !== null && item.roles.includes(storedRole)),
    }))
    .filter((group) => group.items.length > 0);
  const hasVisibleNavItems = visibleGroups.length > 0;

  const toggleDesktopCollapse = () => {
    setSidebarCollapsed((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem('smartlab.sidebar_collapsed', String(next));
      } catch {
        // Ignore storage restrictions
      }
      return next;
    });
  };

  const toggleGroup = (groupId: string) => {
    setCollapsedGroups((prev) => {
      const next = { ...prev, [groupId]: !prev[groupId] };
      try {
        window.localStorage.setItem('smartlab.nav_collapsed_groups', JSON.stringify(next));
      } catch {
        // Ignore storage restrictions
      }
      return next;
    });
  };

  const adminId = verifiedSession?.admin_id || ApiClient.getAdminId();
  const overviewAlerts = overviewSnapshot?.alerts ?? [];
  const openHelpCount = (overviewSnapshot?.help_queue ?? []).filter((item) => item.status === 'OPEN').length;
  const roleLabel = storedRole
    ? storedRole.toLowerCase().split('_').map((part) => part.charAt(0).toUpperCase() + part.slice(1)).join(' ')
    : 'Role unavailable';
  const adminLabel = adminId ? `Admin ${adminId}` : 'Administrator ID unavailable';

  const handleLogout = async () => {
    if (logoutInFlight.current) return;
    logoutInFlight.current = true;
    setSigningOut(true);
    setLogoutError('');

    try {
      const result = await ApiClient.logout();
      window.alert(
        result === 'logged-out'
          ? 'Signed out successfully.'
          : 'Your session had already expired.',
      );
      navigate('/login', { replace: true });
    } catch (error) {
      const detail = error instanceof Error ? error.message : 'Unexpected logout failure.';
      setLogoutError(
        `${detail} Your browser session remains active. Retry, or clear this browser session anyway. ` +
          'The server session may remain valid until it expires.',
      );
      setSigningOut(false);
      logoutInFlight.current = false;
    }
  };

  const handleClearBrowserSession = () => {
    ApiClient.clearSession();
    window.alert('This browser session was cleared. The server session may remain valid until it expires.');
    navigate('/login', { replace: true });
  };

  useEffect(() => {
    if (!activeGroupId) return;
    setCollapsedGroups((prev) => {
      if (!prev[activeGroupId]) return prev;
      const next = { ...prev, [activeGroupId]: false };
      try {
        window.localStorage.setItem('smartlab.nav_collapsed_groups', JSON.stringify(next));
      } catch {
        // Ignore storage restrictions
      }
      return next;
    });
  }, [activeGroupId, location.pathname, location.search]);

  useEffect(() => {
    if (!sidebarOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setSidebarOpen(false);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [sidebarOpen]);

  useEffect(() => {
    const timer = window.setInterval(() => setClock(new Date()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    if (!accountMenuOpen) return;
    function onPointerDown(event: MouseEvent) {
      if (accountMenuRef.current && !accountMenuRef.current.contains(event.target as Node)) {
        setAccountMenuOpen(false);
      }
    }
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') setAccountMenuOpen(false);
    }
    document.addEventListener('mousedown', onPointerDown);
    window.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [accountMenuOpen]);

  useEffect(() => {
    if (isStudentRole) return;
    function onKey(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setPaletteOpen((value) => !value);
      }
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'j' && canUseCopilot) {
        event.preventDefault();
        navigate('/copilot');
      }
    }
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [isStudentRole, canUseCopilot, navigate]);

  useEffect(() => {
    if (!canAccessMonitoringAlerts) return;

    let active = true;
    const loadUnacknowledgedAlerts = async () => {
      try {
        const response = await ApiClient.getAlerts({ status: 'OPEN', limit: 1, offset: 0 });
        if (active && typeof response?.filtered_count === 'number' && Number.isFinite(response.filtered_count)) {
          setUnacknowledgedAlerts(response.filtered_count);
        }
      } catch {
        if (active) setUnacknowledgedAlerts(null);
      }
    };

    void loadUnacknowledgedAlerts();
    const timer = window.setInterval(() => void loadUnacknowledgedAlerts(), 60_000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [canAccessMonitoringAlerts]);

  useEffect(() => {
    navigateRef.current = navigate;
  }, [navigate]);

  useEffect(() => {
    const handleSessionExpired = () => navigateRef.current('/login', { replace: true });
    window.addEventListener(ADMIN_SESSION_EXPIRED_EVENT, handleSessionExpired);
    if (!ApiClient.hasValidSession()) {
      navigateRef.current('/login', { replace: true });
    }
    return () => window.removeEventListener(ADMIN_SESSION_EXPIRED_EVENT, handleSessionExpired);
  }, []);

  const timeString = clock.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  const dateString = clock.toLocaleDateString([], { month: 'short', day: 'numeric', year: 'numeric' });

  return (
    <div className="dashboard-shell">
      {sidebarOpen && <div className="mobile-backdrop" onClick={() => setSidebarOpen(false)} />}

      <aside
        className={`sidebar ${sidebarOpen ? 'sidebar-open' : 'sidebar-collapsed'}${sidebarCollapsed ? ' sidebar-desktop-collapsed' : ''}`}
      >
        <div className="brand-block">
          <div className="brand-icon">
            <ShieldCheck size={18} />
          </div>
          <div className="brand-copy">
            <div className="brand-name">SmartLab Guardian</div>
            <div className="brand-tag">Privacy-Preserving AI • IoT</div>
            <div className="brand-subtag">Laboratory Management</div>
          </div>
          <button
            type="button"
            className="sidebar-collapse-toggle"
            onClick={toggleDesktopCollapse}
            aria-label={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            title={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          >
            {sidebarCollapsed ? <PanelLeftOpen size={16} /> : <PanelLeftClose size={16} />}
          </button>
        </div>

        <nav className="sidebar-nav" aria-label="Sidebar navigation">
          {!hasVisibleNavItems ? (
            <div style={{ padding: '12px 14px', color: 'rgba(255, 255, 255, 0.65)', fontSize: 12 }}>
              {isStudentRole
                ? 'Student accounts cannot access administrative or monitoring views.'
                : 'No navigation links available for this session role.'}
            </div>
          ) : (
            visibleGroups.map((group) => {
              const isGroupCollapsed = Boolean(collapsedGroups[group.id]) && !sidebarCollapsed;
              const isGroupActive = activeGroupId === group.id;
              const groupListId = `sidebar-group-${group.id}`;
              return (
                <div
                  key={group.id}
                  className={`sidebar-group${isGroupActive ? ' sidebar-group--active' : ''}`}
                >
                  {!sidebarCollapsed && (
                    <button
                      type="button"
                      className="sidebar-section-btn"
                      aria-expanded={!isGroupCollapsed}
                      aria-controls={groupListId}
                      onClick={() => toggleGroup(group.id)}
                    >
                      <span className="sidebar-section-label">{group.label}</span>
                      <ChevronDown
                        size={13}
                        className={`sidebar-section-chevron${isGroupCollapsed ? ' is-collapsed' : ''}`}
                      />
                    </button>
                  )}
                  {!isGroupCollapsed && (
                    <div id={groupListId} className="sidebar-group-items">
                      {group.items.map((item) => (
                        <NavLink
                          key={item.path}
                          to={item.path}
                          title={sidebarCollapsed ? item.name : undefined}
                          onClick={() => setSidebarOpen(false)}
                          className={({ isActive }) => `nav-item ${isActive ? 'nav-item-active' : ''}`}
                        >
                          <span className="nav-icon">{item.icon}</span>
                          <span className="nav-item-label">{item.name}</span>
                          {item.path === '/help-queue' && openHelpCount > 0 && (
                            <span className="notification-badge" style={{ marginLeft: 'auto', position: 'static' }}>
                              {openHelpCount}
                            </span>
                          )}
                        </NavLink>
                      ))}
                    </div>
                  )}
                </div>
              );
            })
          )}
        </nav>

        <div className="sidebar-footer">
          <div className="sidebar-admin-block">
            <div className="admin-avatar">{(storedRole || adminId || '?').charAt(0).toUpperCase()}</div>
            <div className="admin-meta">
              <div className="admin-name">{adminLabel}</div>
              <div className="admin-role">{roleLabel}</div>
            </div>
          </div>
        </div>
      </aside>

      <main className="main-panel">
        <header className="topbar">
          <div className="mobile-menu-wrap">
            <button
              type="button"
              className="menu-button"
              onClick={() => setSidebarOpen(true)}
              aria-label="Open menu"
            >
              <Menu size={18} />
            </button>
          </div>

          <nav className="page-context" aria-label="Breadcrumb">
            <span className="breadcrumb-group">{currentGroup}</span>
            <span className="breadcrumb-sep" aria-hidden="true">/</span>
            <span className="breadcrumb-current">{currentNav}</span>
            {currentTabLabel && (
              <>
                <span className="breadcrumb-sep breadcrumb-tab-sep" aria-hidden="true">·</span>
                <span className="breadcrumb-tab">{currentTabLabel}</span>
              </>
            )}
          </nav>

          <div className="header-actions">
            {!isStudentRole && (
              <>
                <button
                  type="button"
                  className="header-pill"
                  onClick={() => setPaletteOpen(true)}
                  aria-label="Search pages and workstations"
                >
                  <Search size={14} />
                  <span>Search</span>
                </button>
              </>
            )}
            <div className="header-pill timestamp-pill">
              <span className="pill-dot" />
              {timeString}
            </div>
            <div className="header-pill date-pill">{dateString}</div>
            {canAccessMonitoringAlerts && (
              <NavLink
                to="/alerts"
                className="notification-button"
                aria-label={unacknowledgedAlerts === null ? 'Alerts' : `Alerts, ${unacknowledgedAlerts} unacknowledged`}
                title="Open Security & Alerts"
              >
                <Bell size={16} />
                {unacknowledgedAlerts !== null && unacknowledgedAlerts > 0 && (
                  <span className="notification-badge">{unacknowledgedAlerts}</span>
                )}
              </NavLink>
            )}
            <div className="relative" ref={accountMenuRef}>
              {hasAccountMenu ? (
                <button
                  type="button"
                  className="user-block"
                  aria-expanded={accountMenuOpen}
                  aria-haspopup="menu"
                  onClick={() => setAccountMenuOpen((open) => !open)}
                >
                  <div className="user-avatar">{(storedRole || adminId || '?').charAt(0).toUpperCase()}</div>
                  <div className="user-copy">
                    <div className="user-role">{roleLabel}</div>
                    <div className="user-name">{adminLabel}</div>
                  </div>
                  <ChevronDown size={15} className="user-chevron" />
                </button>
              ) : (
                <div className="user-block">
                  <div className="user-avatar">{(storedRole || adminId || '?').charAt(0).toUpperCase()}</div>
                  <div className="user-copy">
                    <div className="user-role">{roleLabel}</div>
                    <div className="user-name">{adminLabel}</div>
                  </div>
                </div>
              )}
              {accountMenuOpen && hasAccountMenu && (
                <div
                  role="menu"
                  className="absolute right-0 top-full z-40 mt-2 w-48 rounded-xl border border-[#E2E8F0] bg-[#FFFFFF] p-1.5 shadow-xl"
                >
                  {canUseCopilot && (
                    <Link
                      to="/settings"
                      role="menuitem"
                      className="block rounded-lg px-3 py-2 text-sm text-[#172033] hover:bg-[#E8EAFE] hover:text-[#3730A3]"
                      onClick={() => setAccountMenuOpen(false)}
                    >
                      Settings
                    </Link>
                  )}
                  {storedRole === 'SUPER_ADMIN' && (
                    <Link
                      to="/users"
                      role="menuitem"
                      className="block rounded-lg px-3 py-2 text-sm text-[#172033] hover:bg-[#E8EAFE] hover:text-[#3730A3]"
                      onClick={() => setAccountMenuOpen(false)}
                    >
                      User Accounts
                    </Link>
                  )}
                </div>
              )}
            </div>
            <button
              type="button"
              className="header-pill"
              onClick={() => void handleLogout()}
              disabled={signingOut}
              aria-label="Sign out"
            >
              <LogOut size={14} />
              <span>{signingOut ? 'Signing out...' : 'Sign Out'}</span>
            </button>
          </div>
        </header>

        {logoutError && (
          <div
            className="mx-4 mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#DC2626]/25 bg-[#FEE2E2] px-4 py-3 text-sm text-[#991B1B]"
            role="alert"
          >
            <span>{logoutError}</span>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                className="rounded-lg border border-[#DC2626]/30 bg-white px-3 py-1.5 font-medium text-[#DC2626] hover:bg-[#FECACA]/40"
                onClick={() => void handleLogout()}
              >
                Retry
              </button>
              <button
                type="button"
                className="rounded-lg border border-[#D97706]/30 bg-white px-3 py-1.5 font-medium text-[#B45309] hover:bg-[#FEF3C7]"
                onClick={handleClearBrowserSession}
              >
                Clear this browser session anyway
              </button>
            </div>
          </div>
        )}

        <div className="content-shell">
          <div className="content-inner">
            {!isStudentRole && canUseCopilot && overviewAlerts.length > 0 && (
              <div className="sg-security-banner" role="alert">
                <ShieldAlert size={16} />
                <span>
                  <strong>
                    {overviewAlerts.length} security{' '}
                    {overviewAlerts.length === 1 ? 'alert' : 'alerts'}
                  </strong>{' '}
                  in the last 15 minutes — {overviewAlerts[0].pc_number}:{' '}
                  {overviewAlerts[0].detail}
                </span>
                <Link to={canManageAdminSecurity ? '/alerts?tab=events' : '/alerts'}>
                  {canManageAdminSecurity ? 'Review events' : 'Review alerts'}
                </Link>
              </div>
            )}
            {isStudentRole ? (
              <div className="schedule-error-banner schedule-error-page" role="alert">
                <ShieldAlert size={22} />
                <strong>Student Role Has No Dashboard Access</strong>
                <p>
                  Student accounts are not permitted to access SmartLab Guardian administrative or
                  laboratory monitoring pages.
                </p>
              </div>
            ) : (
              <Outlet />
            )}
          </div>
        </div>
      </main>

      {!isStudentRole && paletteOpen && (
        <CommandPalette onClose={() => setPaletteOpen(false)} />
      )}
    </div>
  );
}
