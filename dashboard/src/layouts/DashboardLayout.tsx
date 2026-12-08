import { useEffect, useMemo, useRef, useState } from 'react';
import type { ComponentType } from 'react';
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import {
  Activity, Bell, BrainCircuit, Building2, Calendar, ChevronDown, ChevronsLeft, ClipboardCheck, FileCheck, FileText,
  Gauge, Hand, History, KeyRound, LayoutDashboard, LogOut, Menu, Monitor, MonitorSmartphone, Power, RadioTower, ScanFace,
  Search, Settings, ShieldAlert, ShieldCheck, Sparkles, User, Users, Zap,
} from 'lucide-react';
import { ApiClient } from '../services/api';
import { useOverview } from '../services/live';
import { useSession } from '../services/session';
import CommandPalette from '../components/CommandPalette';
import Copilot from '../components/Copilot';

type Icon = ComponentType<{ size?: number }>;
type NavLeaf = { name: string; path: string; icon: Icon; superOnly?: boolean; managerOnly?: boolean };
type NavGroup = { name: string; icon: Icon; children: NavLeaf[] };
type NavSection = { label: string; items: (NavLeaf | NavGroup)[] };

export const navSections: NavSection[] = [
  {
    label: 'MONITORING',
    items: [
      { name: 'Dashboard', path: '/dashboard', icon: LayoutDashboard },
      { name: 'Smart Lab Intelligence', path: '/intelligence', icon: BrainCircuit },
      {
        name: 'Laboratories', icon: Building2, children: [
          { name: 'Lab View', path: '/lab-view', icon: Building2 },
          { name: 'All Laboratories', path: '/labs', icon: Building2 },
          { name: 'Workstations', path: '/computers', icon: Monitor },
        ],
      },
      { name: 'Student Activity', path: '/activity', icon: Activity },
    ],
  },
  {
    label: 'CLASSROOM',
    items: [
      { name: 'Command Center', path: '/command-center', icon: RadioTower },
      { name: 'Help Queue', path: '/help-queue', icon: Hand },
      { name: 'Attendance', path: '/attendance', icon: ClipboardCheck },
      { name: 'Webcam Vision', path: '/vision', icon: ScanFace },
    ],
  },
  {
    label: 'SECURITY',
    items: [
      { name: 'Security Events', path: '/alerts', icon: ShieldAlert },
      { name: 'Notifications', path: '/notifications', icon: Bell },
      { name: 'Audit Logs', path: '/audit-logs', icon: History },
    ],
  },
  {
    label: 'CONTROL',
    items: [
      { name: 'Schedules', path: '/schedules', icon: Calendar },
      { name: 'Policies', path: '/policies', icon: FileCheck },
      {
        name: 'Power', icon: Power, children: [
          { name: 'Shutdown', path: '/shutdown', icon: Power },
          { name: 'Overrides', path: '/overrides', icon: KeyRound },
        ],
      },
    ],
  },
  {
    label: 'INSIGHTS',
    items: [
      { name: 'Energy Analytics', path: '/energy-analytics', icon: Zap },
      { name: 'Reports', path: '/reports', icon: FileText },
      { name: 'System Health', path: '/system-health', icon: Gauge },
    ],
  },
  {
    label: 'ADMINISTRATION',
    items: [
      { name: 'Users', path: '/users', icon: Users, superOnly: true },
      { name: 'Enroll Workstations', path: '/enrollment', icon: MonitorSmartphone, managerOnly: true },
      { name: 'Settings', path: '/settings', icon: Settings },
    ],
  },
];

export const roleLabels = { SUPER_ADMIN: 'Super Admin', LAB_ADMIN: 'Lab Admin', FACULTY: 'Faculty', STUDENT: 'Student' };

const transportLabels = { connecting: 'Connecting', live: 'Live', polling: 'Polling', stale: 'Reconnecting' };

function isGroup(item: NavLeaf | NavGroup): item is NavGroup {
  return 'children' in item;
}

export function allPages(role: string) {
  return navSections.flatMap(section => section.items.flatMap(item => isGroup(item) ? item.children : [item]))
    .filter(item => (!item.superOnly || role === 'SUPER_ADMIN') && (!item.managerOnly || role !== 'FACULTY'));
}

export default function DashboardLayout() {
  const account = useSession();
  const overview = useOverview();
  const location = useLocation();
  const navigate = useNavigate();
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [copilotOpen, setCopilotOpen] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [unread, setUnread] = useState(0);
  const [openGroups, setOpenGroups] = useState<Record<string, boolean>>({});
  const menuRef = useRef<HTMLDivElement>(null);
  const alerts = overview.snapshot?.alerts ?? [];

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setPaletteOpen(value => !value);
      }
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'j') {
        event.preventDefault();
        setCopilotOpen(value => !value);
      }
    }
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    let timer: number;
    async function refresh() {
      try {
        const feed = await ApiClient.notifications(controller.signal);
        if (!controller.signal.aborted && Array.isArray(feed)) setUnread(feed.filter(item => !item.acknowledged).length);
      } catch {
        // The bell keeps its last count while the server is unreachable.
      }
      timer = window.setTimeout(() => void refresh(), 15000);
    }
    void refresh();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [location.pathname]);

  useEffect(() => {
    function close(event: MouseEvent) {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) setMenuOpen(false);
    }
    document.addEventListener('mousedown', close);
    return () => document.removeEventListener('mousedown', close);
  }, []);

  const current = useMemo(() => allPages(account.role).find(page => page.path === location.pathname), [account.role, location.pathname]);

  async function signOut() {
    try {
      await ApiClient.logout();
    } catch {
      // The browser session is cleared even if the server is unreachable.
    }
  }

  function leaf(item: NavLeaf, sub = false) {
    const Icon = item.icon;
    const hands = overview.snapshot?.help_queue?.filter(request => request.status === 'OPEN').length ?? 0;
    const badge = item.path === '/alerts' ? alerts.length : item.path === '/help-queue' ? hands : 0;
    return (
      <NavLink key={item.path} to={item.path} title={item.name} onClick={() => setMobileOpen(false)}
        className={({ isActive }) => `sg-nav-item${sub ? ' sg-sub-item' : ''}${isActive ? ' is-active' : ''}`}>
        <Icon size={sub ? 17 : 19} /><span className="sg-label">{item.name}</span>
        {badge > 0 && <span className="sg-nav-badge sg-label">{badge}</span>}
      </NavLink>
    );
  }

  return (
    <div className={`sg-shell${collapsed ? ' is-collapsed' : ''}${mobileOpen ? ' is-mobile-open' : ''}`}>
      <aside className="sg-sidebar" aria-label="Main">
        <div className="sg-brand">
          <div className="sg-brand-mark"><ShieldCheck size={20} /></div>
          <div className="sg-brand-text">
            <div className="sg-brand-name">SmartLab Guardian</div>
            <div className="sg-brand-sub">LAB CONTROL</div>
          </div>
          <button type="button" className="sg-collapse-btn" aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'} onClick={() => setCollapsed(value => !value)}><ChevronsLeft size={18} /></button>
        </div>
        <nav className="sg-nav" aria-label="Sidebar navigation">
          <button type="button" className="sg-copilot-link" onClick={() => setCopilotOpen(true)} title="AI Lab Copilot">
            <Sparkles size={19} /><span className="sg-label">AI Lab Copilot</span><span className="sg-spark">⌘J</span>
          </button>
          {navSections.map(section => (
            <div key={section.label}>
              <div className="sg-section-label">{section.label}</div>
              {section.items.map(item => {
                if (!isGroup(item)) {
                  const hidden = (item.superOnly && account.role !== 'SUPER_ADMIN') || (item.managerOnly && account.role === 'FACULTY');
                  return hidden ? null : leaf(item);
                }
                const hasActive = item.children.some(child => child.path === location.pathname);
                const open = openGroups[item.name] ?? hasActive;
                const Icon = item.icon;
                return (
                  <div key={item.name} className={`sg-group${open ? ' is-open' : ''}`}>
                    <button type="button" className={`sg-group-toggle${hasActive ? ' has-active' : ''}`} aria-expanded={open} title={item.name}
                      onClick={() => collapsed ? navigate(item.children[0].path) : setOpenGroups(groups => ({ ...groups, [item.name]: !open }))}>
                      <Icon size={19} /><span className="sg-label">{item.name}</span><ChevronDown className="sg-chev" size={16} />
                    </button>
                    <div className="sg-group-items"><div>{item.children.map(child => leaf(child, true))}</div></div>
                  </div>
                );
              })}
            </div>
          ))}
        </nav>
        <div className="sg-sidebar-foot">
          <button type="button" className="sg-logout" onClick={() => void signOut()} title="Sign out"><LogOut size={19} /><span className="sg-label">Sign out</span></button>
        </div>
      </aside>

      <div className="sg-main">
        <header className="sg-topbar">
          <button type="button" className="sg-icon-btn" aria-label="Open menu" onClick={() => window.innerWidth <= 1080 ? setMobileOpen(true) : setCollapsed(value => !value)}><Menu size={20} /></button>
          <button type="button" className="sg-search" onClick={() => setPaletteOpen(true)} aria-label="Search pages and workstations">
            <Search size={18} /><span>Search pages, workstations, labs…</span><kbd className="sg-kbd">Ctrl K</kbd>
          </button>
          <div className="sg-top-right">
            <span className={`sg-live-pill ${overview.transport}`} role="status"><i />{transportLabels[overview.transport]}</span>
            <NavLink className="sg-icon-btn" to="/notifications" aria-label="Notification feed">
              <Bell size={20} />{unread > 0 && <span className="sg-bell-count">{unread > 9 ? '9+' : unread}</span>}
            </NavLink>
            <div className="sg-divider-v" />
            <div ref={menuRef} style={{ position: 'relative' }}>
              <button type="button" className="sg-profile" aria-haspopup="menu" aria-expanded={menuOpen} onClick={() => setMenuOpen(value => !value)}>
                <div className="sg-avatar">{account.username[0]?.toUpperCase()}</div>
                <div className="sg-profile-text">
                  <div className="sg-profile-name">{account.username}</div>
                  <div className="sg-profile-role">{roleLabels[account.role]}</div>
                </div>
                <ChevronDown size={16} />
              </button>
              {menuOpen && (
                <div className="sg-menu" role="menu">
                  <NavLink to="/settings" role="menuitem" onClick={() => setMenuOpen(false)}><User size={16} /> Your session</NavLink>
                  <button type="button" role="menuitem" onClick={() => { setMenuOpen(false); setCopilotOpen(true); }}><Sparkles size={16} /> Ask Lab Copilot</button>
                  <button type="button" role="menuitem" className="danger" onClick={() => void signOut()}><LogOut size={16} /> Sign out</button>
                </div>
              )}
            </div>
          </div>
        </header>

        {alerts.length > 0 && location.pathname !== '/alerts' && (
          <div className="sg-alert-strip" role="alert">
            <ShieldAlert size={18} />
            <span><strong>{alerts.length} security alert{alerts.length === 1 ? '' : 's'} in the last 15 minutes.</strong> Latest: {alerts[0].pc_number} · {alerts[0].detail}</span>
            <NavLink to="/alerts">Review</NavLink>
          </div>
        )}
        <main className="sg-content" aria-label={current?.name ?? 'Content'}>
          <Outlet key={location.pathname} />
        </main>
      </div>

      {mobileOpen && <div className="sg-overlay" style={{ zIndex: 25 }} onClick={() => setMobileOpen(false)} />}
      {paletteOpen && <CommandPalette onClose={() => setPaletteOpen(false)} onCopilot={() => { setPaletteOpen(false); setCopilotOpen(true); }} />}
      {copilotOpen
        ? <Copilot onClose={() => setCopilotOpen(false)} />
        : <button type="button" className="sg-copilot-fab" aria-label="Open AI Lab Copilot" onClick={() => setCopilotOpen(true)}><Sparkles size={24} /></button>}
    </div>
  );
}
