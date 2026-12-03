import { useEffect, useState } from 'react';
import { NavLink, Outlet, useLocation } from 'react-router-dom';
import {
  Bell,
  Calendar,
  ChevronDown,
  FileCheck,
  FileText,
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
  User,
  Zap,
} from 'lucide-react';
import { ApiClient } from '../services/api';

const navItems = [
  { name: 'Dashboard', path: '/dashboard', icon: <LayoutDashboard size={17} /> },
  { name: 'SmartLab Intelligence', path: '/assistant', icon: <Sparkles size={17} /> },
  { name: 'Lab View', path: '/lab-view', icon: <Server size={17} /> },
  { name: 'Workstations', path: '/computers', icon: <Monitor size={17} /> },
  { name: 'Energy Analytics', path: '/energy-analytics', icon: <Zap size={17} /> },
  { name: 'Alerts', path: '/alerts', icon: <Bell size={17} /> },
  { name: 'Schedules', path: '/schedules', icon: <Calendar size={17} /> },
  { name: 'Policies', path: '/policies', icon: <FileCheck size={17} /> },
  { name: 'Reports', path: '/reports', icon: <FileText size={17} /> },
  { name: 'Overrides', path: '/overrides', icon: <KeyRound size={17} /> },
  { name: 'System Health', path: '/system-health', icon: <Gauge size={17} /> },
  { name: 'Presence Diagnostics', path: '/presence-diagnostics', icon: <Eye size={17} /> },
  { name: 'Settings', path: '/settings', icon: <Settings size={17} /> },
  { name: 'Users', path: '/users', icon: <User size={17} /> },
  { name: 'Audit Logs', path: '/audit-logs', icon: <History size={17} /> },
];

export default function DashboardLayout() {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [clock, setClock] = useState(new Date());
  const [signingOut, setSigningOut] = useState(false);
  const location = useLocation();
  const currentNav = navItems.find((item) => location.pathname.startsWith(item.path))?.name || 'Dashboard';
  const storedRole = typeof localStorage !== 'undefined' ? (localStorage.getItem('role') || 'Administrator') : 'Administrator';

  const handleLogout = async () => {
    if (signingOut) return;
    setSigningOut(true);
    await ApiClient.logout();
  };

  useEffect(() => {
    const timer = window.setInterval(() => setClock(new Date()), 1000);
    return () => window.clearInterval(timer);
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
            <div className="admin-avatar">A</div>
            <div className="admin-meta">
              <div className="admin-name">Admin</div>
              <div className="admin-role">Administrator</div>
              <div className="admin-status"><span className="status-dot" /> Online</div>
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
            <button className="notification-button" aria-label="Notifications">
              <Bell size={16} />
              <span className="notification-badge">3</span>
            </button>
            <div className="user-block">
              <div className="user-avatar">A</div>
              <div className="user-copy">
                <div className="user-role">{storedRole}</div>
                <div className="user-name">Administrator</div>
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

        <div className="content-shell">
          <div className="content-inner">
            <Outlet />
          </div>
        </div>
      </main>
    </div>
  );
}
