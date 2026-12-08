import { useEffect, useRef, useState, type ComponentType, type ReactNode } from 'react';
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import {
  Activity,
  Bell,
  BookOpen,
  Calendar,
  ChevronDown,
  ClipboardCheck,
  Eye,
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
  MonitorSmartphone,
  Power,
  RadioTower,
  ScanFace,
  Search,
  Server,
  Settings,
  Shield,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Users,
  Zap,
} from 'lucide-react';
import { ADMIN_SESSION_EXPIRED_EVENT, ApiClient } from '../services/api';
import { useOverview } from '../services/live';
import { useVerifiedSession } from '../services/session';
import CommandPalette from '../components/CommandPalette';
import Copilot from '../components/Copilot';
import {
  ADMIN_ONLY_ROLES,
  ALL_DASHBOARD_ROLES,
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
  icon: ReactNode;
  iconComponent: ComponentType<{ size?: number }>;
  roles: readonly string[];
}

const navItems: NavItem[] = [
  { name: 'Dashboard', path: '/dashboard', icon: <LayoutDashboard size={17} />, iconComponent: LayoutDashboard, roles: OPERATIONAL_ROLES },
  { name: 'SmartLab Intelligence', path: '/assistant', icon: <Sparkles size={17} />, iconComponent: Sparkles, roles: OPERATIONAL_ROLES },
  { name: 'Lab View', path: '/lab-view', icon: <Server size={17} />, iconComponent: Server, roles: OPERATIONAL_ROLES },
  { name: 'Labs', path: '/labs', icon: <FlaskConical size={17} />, iconComponent: FlaskConical, roles: OPERATIONAL_ROLES },
  { name: 'Workstations', path: '/computers', icon: <Monitor size={17} />, iconComponent: Monitor, roles: OPERATIONAL_ROLES },
  { name: 'Activity', path: '/activity', icon: <Activity size={17} />, iconComponent: Activity, roles: OPERATIONAL_ROLES },
  { name: 'Intelligence', path: '/intelligence', icon: <Gauge size={17} />, iconComponent: Gauge, roles: OPERATIONAL_ROLES },
  { name: 'Command Center', path: '/command-center', icon: <RadioTower size={17} />, iconComponent: RadioTower, roles: OPERATIONAL_ROLES },
  { name: 'Help Queue', path: '/help-queue', icon: <Hand size={17} />, iconComponent: Hand, roles: LAB_ASSISTANT_ROLES },
  { name: 'Attendance', path: '/attendance', icon: <ClipboardCheck size={17} />, iconComponent: ClipboardCheck, roles: SCHEDULE_READ_ROLES },
  { name: 'Webcam Vision', path: '/vision', icon: <ScanFace size={17} />, iconComponent: ScanFace, roles: ADMIN_ONLY_ROLES },
  { name: 'Energy Analytics', path: '/energy-analytics', icon: <Zap size={17} />, iconComponent: Zap, roles: OPERATIONAL_ROLES },
  { name: 'Alerts', path: '/alerts', icon: <Bell size={17} />, iconComponent: Bell, roles: OPERATIONAL_ROLES },
  {
    name: 'Security & Activity',
    path: '/security-activity',
    icon: <Shield size={17} />,
    iconComponent: Shield,
    roles: ALL_DASHBOARD_ROLES,
  },
  {
    name: 'Security Events',
    path: '/security-events',
    icon: <ShieldAlert size={17} />,
    iconComponent: ShieldAlert,
    roles: ADMIN_ONLY_ROLES,
  },
  {
    name: 'Lab Assistant',
    path: '/lab-assistant',
    icon: <ShieldCheck size={17} />,
    iconComponent: ShieldCheck,
    roles: LAB_ASSISTANT_ROLES,
  },
  { name: 'Schedules', path: '/schedules', icon: <Calendar size={17} />, iconComponent: Calendar, roles: SCHEDULE_READ_ROLES },
  { name: 'Subjects & Batches', path: '/subjects-batches', icon: <BookOpen size={17} />, iconComponent: BookOpen, roles: SCHEDULE_READ_ROLES },
  { name: 'Policies', path: '/policies', icon: <FileCheck size={17} />, iconComponent: FileCheck, roles: OPERATIONAL_ROLES },
  {
    name: 'Restricted Applications',
    path: '/restricted-applications',
    icon: <ShieldAlert size={17} />,
    iconComponent: ShieldAlert,
    roles: ADMIN_ONLY_ROLES,
  },
  { name: 'Reports', path: '/reports', icon: <FileText size={17} />, iconComponent: FileText, roles: OPERATIONAL_ROLES },
  { name: 'Overrides', path: '/overrides', icon: <KeyRound size={17} />, iconComponent: KeyRound, roles: OPERATIONAL_ROLES },
  { name: 'Shutdown', path: '/shutdown', icon: <Power size={17} />, iconComponent: Power, roles: OPERATIONAL_ROLES },
  { name: 'System Health', path: '/system-health', icon: <Gauge size={17} />, iconComponent: Gauge, roles: OPERATIONAL_ROLES },
  { name: 'Presence Diagnostics', path: '/presence-diagnostics', icon: <Eye size={17} />, iconComponent: Eye, roles: OPERATIONAL_ROLES },
  { name: 'Enroll Workstations', path: '/enrollment', icon: <MonitorSmartphone size={17} />, iconComponent: MonitorSmartphone, roles: ADMIN_ONLY_ROLES },
  { name: 'Settings', path: '/settings', icon: <Settings size={17} />, iconComponent: Settings, roles: OPERATIONAL_ROLES },
  { name: 'Audit Logs', path: '/audit-logs', icon: <History size={17} />, iconComponent: History, roles: OPERATIONAL_ROLES },
];

export const roleLabels: Record<string, string> = {
  SUPER_ADMIN: 'Super Admin',
  LAB_ADMIN: 'Lab Admin',
  LAB_ASSISTANT: 'Lab Assistant',
  SUBJECT_TEACHER: 'Subject Teacher',
  FACULTY: 'Faculty',
  STUDENT: 'Student',
};

export function allPages(role: string | null) {
  const items = navItems
    .filter((item) => role !== null && item.roles.includes(role))
    .map((item) => ({ name: item.name, path: item.path, icon: item.iconComponent }));
  if (role === 'SUPER_ADMIN') {
    items.push({ name: 'Users', path: '/users', icon: Users });
  }
  return items;
}

export default function DashboardLayout() {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [clock, setClock] = useState(new Date());
  const [unacknowledgedAlerts, setUnacknowledgedAlerts] = useState<number | null>(null);
  const [signingOut, setSigningOut] = useState(false);
  const [logoutError, setLogoutError] = useState('');
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [copilotOpen, setCopilotOpen] = useState(false);
  const [accountMenuOpen, setAccountMenuOpen] = useState(false);
  const logoutInFlight = useRef(false);
  const location = useLocation();
  const navigate = useNavigate();
  const navigateRef = useRef(navigate);
  const verifiedSession = useVerifiedSession();
  const { snapshot: overviewSnapshot } = useOverview(false);
  const storedRole = verifiedSession?.role ?? ApiClient.getCurrentRole();
  const isStudentRole = checkIsStudentRole(storedRole);
  const canUseCopilot = storedRole === null || hasOperationalAccess(storedRole);
  const canManageAdminSecurity = isAdminRole(storedRole);
  // Keep alert polling active only for roles authorized on GET /alerts (or tests without stored role)
  const canAccessMonitoringAlerts =
    storedRole === null || canAccessAlertsFeed(storedRole);
  const currentNav = isStudentRole
    ? 'Access Restricted'
    : location.pathname.startsWith('/users')
      ? 'Users'
      : location.pathname.startsWith('/live-overview')
        ? 'Dashboard'
        : navItems.find((item) => location.pathname.startsWith(item.path))?.name || 'Dashboard';
  const visibleNavItems = navItems.filter(
    (item) => storedRole !== null && item.roles.includes(storedRole),
  );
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
    const timer = window.setInterval(() => setClock(new Date()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    if (isStudentRole) return;
    function onKey(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setPaletteOpen((value) => !value);
      }
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'j' && canUseCopilot) {
        event.preventDefault();
        setCopilotOpen((value) => !value);
      }
    }
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [isStudentRole, canUseCopilot]);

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

      <aside className={`sidebar ${sidebarOpen ? 'sidebar-open' : 'sidebar-collapsed'}`}>
        <div className="brand-block">
          <div className="brand-icon">
            <ShieldCheck size={18} />
          </div>
          <div className="brand-copy">
            <div className="brand-name">SmartLab Guardian</div>
            <div className="brand-tag">Privacy-Preserving AI • IoT</div>
            <div className="brand-subtag">Laboratory Management</div>
          </div>
        </div>

        <nav className="sidebar-nav" aria-label="Sidebar navigation">
          {visibleNavItems.length === 0 ? (
            <div style={{ padding: '12px 14px', color: '#8195a8', fontSize: 12 }}>
              {isStudentRole
                ? 'Student accounts cannot access administrative or monitoring views.'
                : 'No navigation links available for this session role.'}
            </div>
          ) : (
            visibleNavItems.map((item) => (
              <NavLink
                key={item.name}
                to={item.path}
                onClick={() => setSidebarOpen(false)}
                className={({ isActive }) => `nav-item ${isActive ? 'nav-item-active' : ''}`}
              >
                <span className="nav-icon">{item.icon}</span>
                <span>{item.name}</span>
                {item.path === '/help-queue' && openHelpCount > 0 && (
                  <span className="notification-badge" style={{ marginLeft: 'auto', position: 'static' }}>
                    {openHelpCount}
                  </span>
                )}
              </NavLink>
            ))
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
            <button className="menu-button" onClick={() => setSidebarOpen(true)} aria-label="Open menu">
              <Menu size={18} />
            </button>
          </div>

          <div className="page-context">{currentNav}</div>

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
                {canUseCopilot && (
                  <button
                    type="button"
                    className="header-pill"
                    onClick={() => setCopilotOpen(true)}
                    aria-label="Open AI Lab Copilot"
                  >
                    <Sparkles size={14} />
                    <span>Copilot</span>
                  </button>
                )}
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
                title="Open alerts"
              >
                <Bell size={16} />
                {unacknowledgedAlerts !== null && unacknowledgedAlerts > 0 && (
                  <span className="notification-badge">{unacknowledgedAlerts}</span>
                )}
              </NavLink>
            )}
            <div className="relative">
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
              {accountMenuOpen && !isStudentRole && (
                <div
                  role="menu"
                  className="absolute right-0 top-full z-40 mt-2 w-48 rounded-xl border border-slate-700 bg-slate-900 p-1.5 shadow-xl"
                >
                  {canUseCopilot && (
                    <Link
                      to="/settings"
                      role="menuitem"
                      className="block rounded-lg px-3 py-2 text-sm text-slate-200 hover:bg-slate-800"
                      onClick={() => setAccountMenuOpen(false)}
                    >
                      Settings
                    </Link>
                  )}
                  {storedRole === 'SUPER_ADMIN' && (
                    <Link
                      to="/users"
                      role="menuitem"
                      className="block rounded-lg px-3 py-2 text-sm text-slate-200 hover:bg-slate-800"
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
            className="mx-4 mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-sm text-rose-100"
            role="alert"
          >
            <span>{logoutError}</span>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                className="rounded-lg border border-rose-300/30 px-3 py-1.5 font-medium hover:bg-rose-500/15"
                onClick={() => void handleLogout()}
              >
                Retry
              </button>
              <button
                type="button"
                className="rounded-lg border border-amber-300/30 px-3 py-1.5 font-medium text-amber-100 hover:bg-amber-500/15"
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
                <Link to={canManageAdminSecurity ? '/security-events' : '/alerts'}>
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
        <CommandPalette
          onClose={() => setPaletteOpen(false)}
          onCopilot={() => {
            setPaletteOpen(false);
            setCopilotOpen(true);
          }}
        />
      )}
      {!isStudentRole && canUseCopilot && copilotOpen && <Copilot onClose={() => setCopilotOpen(false)} />}
    </div>
  );
}
