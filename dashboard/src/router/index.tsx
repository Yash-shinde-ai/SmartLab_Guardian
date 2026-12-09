import { BrowserRouter, Navigate, Route, Routes, useSearchParams } from 'react-router-dom';
import { ApiClient } from '../services/api';
import DashboardLayout from '../layouts/DashboardLayout';
import Login from '../pages/Login';
import Computers from '../pages/Computers';
import AssistantPage from '../pages/AssistantPage';
import SecurityActivityPage from '../pages/SecurityActivityPage';
import MaintenancePage from '../pages/MaintenancePage';
import { AuditPage, UsersPage } from '../pages/LiveOperations';
import { SettingsPage as LiveSettingsPage, SystemHealthPage as LiveSystemHealthPage } from '../pages/LiveFleet';
import { DashboardStage } from '../pages/DashboardStage';
import { AttendancePage } from '../pages/Classroom';
import {
  ClassroomSurface,
  HelpHubPage,
  LabsHubPage,
  MonitoringHubPage,
  PoliciesHubPage,
  PowerControlHubPage,
  ReportsHubPage,
  SchedulingHubPage,
  SecurityHubPage,
} from '../pages/Workspaces';
import { RoleGuard } from '../components/RoleGuard';
import { OverviewProvider } from '../services/live';
import { SessionProvider, useToken } from '../services/session';
import {
  ALL_DASHBOARD_ROLES,
  LAB_ASSISTANT_ROLES,
  OPERATIONAL_ROLES,
  SCHEDULE_READ_ROLES,
  getDefaultHomeRoute,
} from '../utils/roles';

function RedirectWithTab({ to, tab }: { to: string; tab?: string }) {
  const [searchParams] = useSearchParams();
  const next = new URLSearchParams(searchParams);
  if (tab) {
    next.set('tab', tab);
  }
  const query = next.toString();
  return <Navigate to={query ? `${to}?${query}` : to} replace />;
}

function ProtectedLayout() {
  const token = useToken();
  if (!token || !ApiClient.hasValidSession()) {
    return <Navigate to="/login" replace />;
  }
  return (
    <SessionProvider>
      <OverviewProvider>
        <DashboardLayout />
      </OverviewProvider>
    </SessionProvider>
  );
}

function DefaultRoleRedirect() {
  return <Navigate to={getDefaultHomeRoute(ApiClient.getCurrentRole())} replace />;
}

function WildcardRedirect() {
  return (
    <Navigate
      to={ApiClient.hasValidSession() ? getDefaultHomeRoute(ApiClient.getCurrentRole()) : '/login'}
      replace
    />
  );
}

export default function AppRouter() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="/" element={<ProtectedLayout />}>
          <Route index element={<DefaultRoleRedirect />} />

          {/* Overview */}
          <Route path="dashboard" element={<RoleGuard allowed={OPERATIONAL_ROLES}><ClassroomSurface><DashboardStage /></ClassroomSurface></RoleGuard>} />
          <Route path="live-overview" element={<Navigate to="/dashboard" replace />} />
          <Route path="copilot" element={<RoleGuard allowed={OPERATIONAL_ROLES}><AssistantPage /></RoleGuard>} />
          <Route path="assistant" element={<RedirectWithTab to="/copilot" />} />

          {/* Workstations & Power */}
          <Route path="computers" element={<RoleGuard allowed={OPERATIONAL_ROLES}><Computers /></RoleGuard>} />
          <Route path="lab-view" element={<RedirectWithTab to="/computers" />} />
          <Route path="enrollment" element={<RedirectWithTab to="/computers" />} />
          <Route path="activity" element={<RoleGuard allowed={OPERATIONAL_ROLES}><MonitoringHubPage /></RoleGuard>} />
          <Route path="intelligence" element={<RedirectWithTab to="/activity" tab="activity" />} />
          <Route path="presence-diagnostics" element={<RedirectWithTab to="/activity" tab="presence" />} />
          <Route path="maintenance" element={<RoleGuard allowed={OPERATIONAL_ROLES}><MaintenancePage /></RoleGuard>} />
          <Route path="overrides" element={<RoleGuard allowed={OPERATIONAL_ROLES}><PowerControlHubPage /></RoleGuard>} />
          <Route path="shutdown" element={<RedirectWithTab to="/overrides" tab="shutdown" />} />

          {/* Labs & Teaching */}
          <Route path="labs" element={<RoleGuard allowed={OPERATIONAL_ROLES}><LabsHubPage /></RoleGuard>} />
          <Route path="command-center" element={<RedirectWithTab to="/labs" tab="command" />} />
          <Route path="vision" element={<RedirectWithTab to="/labs" tab="vision" />} />
          <Route path="schedules" element={<RoleGuard allowed={SCHEDULE_READ_ROLES}><SchedulingHubPage /></RoleGuard>} />
          <Route path="subjects-batches" element={<RedirectWithTab to="/schedules" tab="subjects-batches" />} />
          <Route path="attendance" element={<RoleGuard allowed={SCHEDULE_READ_ROLES}><ClassroomSurface><AttendancePage /></ClassroomSurface></RoleGuard>} />
          <Route path="help-queue" element={<RoleGuard allowed={LAB_ASSISTANT_ROLES}><HelpHubPage /></RoleGuard>} />
          <Route path="lab-assistant" element={<RedirectWithTab to="/help-queue" tab="classroom" />} />

          {/* Security & Compliance */}
          <Route path="alerts" element={<RoleGuard allowed={OPERATIONAL_ROLES}><SecurityHubPage /></RoleGuard>} />
          <Route path="notifications" element={<RedirectWithTab to="/alerts" tab="alerts" />} />
          <Route path="security-events" element={<RedirectWithTab to="/alerts" tab="events" />} />
          <Route path="security-activity" element={<RoleGuard allowed={ALL_DASHBOARD_ROLES}><SecurityActivityPage /></RoleGuard>} />
          <Route path="policies" element={<RoleGuard allowed={OPERATIONAL_ROLES}><PoliciesHubPage /></RoleGuard>} />
          <Route path="restricted-applications" element={<RedirectWithTab to="/policies" tab="restricted-apps" />} />

          {/* Analytics & System */}
          <Route path="reports" element={<RoleGuard allowed={OPERATIONAL_ROLES}><ReportsHubPage /></RoleGuard>} />
          <Route path="energy-analytics" element={<RedirectWithTab to="/reports" tab="energy" />} />
          <Route path="system-health" element={<RoleGuard allowed={OPERATIONAL_ROLES}><ClassroomSurface><LiveSystemHealthPage /></ClassroomSurface></RoleGuard>} />
          <Route path="audit-logs" element={<RoleGuard allowed={OPERATIONAL_ROLES}><ClassroomSurface><AuditPage /></ClassroomSurface></RoleGuard>} />
          <Route path="users" element={<RoleGuard allowed={['SUPER_ADMIN']}><ClassroomSurface><UsersPage /></ClassroomSurface></RoleGuard>} />
          <Route path="settings" element={<RoleGuard allowed={OPERATIONAL_ROLES}><ClassroomSurface><LiveSettingsPage /></ClassroomSurface></RoleGuard>} />
        </Route>
        <Route path="*" element={<WildcardRedirect />} />
      </Routes>
    </BrowserRouter>
  );
}
