import { useEffect, useRef, useState } from 'react';
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import {
  Activity,
  Bell,
  Calendar,
  ChevronDown,
  FileCheck,
  FileText,
  FlaskConical,
  Gauge,
  History,
  Eye,
  KeyRound,
  LayoutDashboard,
  LogOut,
  Menu,
  Monitor,
  Server,
  Settings,
  ShieldCheck,
  Sparkles,
  Zap,
} from 'lucide-react';
import { ADMIN_SESSION_EXPIRED_EVENT, ApiClient } from '../services/api';

const navItems = [
  { name: 'Dashboard', path: '/dashboard', icon: <LayoutDashboard size={17} /> },
  { name: 'SmartLab Intelligence', path: '/assistant', icon: <Sparkles size={17} /> },
  { name: 'Lab View', path: '/lab-view', icon: <Server size={17} /> },
  { name: 'Labs', path: '/labs', icon: <FlaskConical size={17} /> },
  { name: 'Workstations', path: '/computers', icon: <Monitor size={17} /> },
  { name: 'Activity', path: '/activity', icon: <Activity size={17} /> },
  { name: 'Intelligence', path: '/intelligence', icon: <Gauge size={17} /> },
  { name: 'Energy Analytics', path: '/energy-analytics', icon: <Zap size={17} /> },
  { name: 'Alerts', path: '/alerts', icon: <Bell size={17} /> },
  { name: 'Schedules', path: '/schedules', icon: <Calendar size={17} /> },
  { name: 'Policies', path: '/policies', icon: <FileCheck size={17} /> },
  { name: 'Reports', path: '/reports', icon: <FileText size={17} /> },
  { name: 'Overrides', path: '/overrides', icon: <KeyRound size={17} /> },
  { name: 'System Health', path: '/system-health', icon: <Gauge size={17} /> },
  { name: 'Presence Diagnostics', path: '/presence-diagnostics', icon: <Eye size={17} /> },
  { name: 'Settings', path: '/settings', icon: <Settings size={17} /> },
  { name: 'Audit Logs', path: '/audit-logs', icon: <History size={17} /> },
];

export default function DashboardLayout() {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [clock, setClock] = useState(new Date());
  const [unacknowledgedAlerts, setUnacknowledgedAlerts] = useState<number | null>(null);
  const [signingOut, setSigningOut] = useState(false);
  const [logoutError, setLogoutError] = useState('');
  const logoutInFlight = useRef(false);
  const location = useLocation();
  const navigate = useNavigate();
  const navigateRef = useRef(navigate);
  const currentNav = navItems.find((item) => location.pathname.startsWith(item.path))?.name || 'Dashboard';
  const storedRole = ApiClient.getCurrentRole();
  const adminId = ApiClient.getAdminId();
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
  }, []);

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
          {navItems.map((item) => (
            <NavLink
              key={item.name}
              to={item.path}
              onClick={() => setSidebarOpen(false)}
              className={({ isActive }) => `nav-item ${isActive ? 'nav-item-active' : ''}`}
            >
              <span className="nav-icon">{item.icon}</span>
              <span>{item.name}</span>
            </NavLink>
          ))}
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
            <div className="header-pill timestamp-pill">
              <span className="pill-dot" />
              {timeString}
            </div>
            <div className="header-pill date-pill">{dateString}</div>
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
            <div className="user-block">
              <div className="user-avatar">{(storedRole || adminId || '?').charAt(0).toUpperCase()}</div>
              <div className="user-copy">
                <div className="user-role">{roleLabel}</div>
                <div className="user-name">{adminLabel}</div>
              </div>
              <ChevronDown size={15} className="user-chevron" />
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
            <Outlet />
          </div>
        </div>
      </main>
    </div>
  );
}
