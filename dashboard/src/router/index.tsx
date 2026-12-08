import type { ReactNode } from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { ApiClient } from '../services/api';
import DashboardLayout from '../layouts/DashboardLayout';
import Login from '../pages/Login';
import LabViewPage from '../pages/LabViewPage';
import Computers from '../pages/Computers';
import StudentActivity from '../pages/StudentActivity';
import WorkstationIntelligence from '../pages/WorkstationIntelligence';
import EnergyAnalytics from '../pages/EnergyAnalytics';
import AlertsPage from '../pages/AlertsPage';
import SchedulesPage from '../pages/SchedulesPage';
import PoliciesPage from '../pages/PoliciesPage';
import OverridesPage from '../pages/OverridesPage';
import ReportsPage from '../pages/ReportsPage';
import AssistantPage from '../pages/AssistantPage';
import PresenceDiagnostics from '../pages/PresenceDiagnostics';
import RestrictedApplicationsPage from '../pages/RestrictedApplicationsPage';
import SecurityActivityPage from '../pages/SecurityActivityPage';
import LabAssistantPage from '../pages/LabAssistantPage';
import SubjectsBatchesPage from '../pages/SubjectsBatchesPage';
import { SecurityEventsPage } from '../pages/LiveControl';
import { AuditPage, ShutdownPage, UsersPage } from '../pages/LiveOperations';
import { LabsPage, SettingsPage as LiveSettingsPage, SystemHealthPage as LiveSystemHealthPage } from '../pages/LiveFleet';
import { DashboardStage } from '../pages/DashboardStage';
import { AttendancePage, CommandCenterPage, EnrollmentPage, HelpQueuePage, VisionPage } from '../pages/Classroom';
import { RoleGuard } from '../components/RoleGuard';
import { OverviewProvider } from '../services/live';
import { SessionProvider, useToken } from '../services/session';
import {
  ADMIN_ONLY_ROLES,
  LAB_ASSISTANT_ROLES,
  OPERATIONAL_ROLES,
  SCHEDULE_READ_ROLES,
  getDefaultHomeRoute,
} from '../utils/roles';

function ClassroomSurface({ children }: { children: ReactNode }) {
  return (
    <div style={{ background: '#f4f6fb', color: '#0f172a', borderRadius: 16, padding: 24 }}>
      {children}
    </div>
  );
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
          <Route path="dashboard" element={<RoleGuard allowed={OPERATIONAL_ROLES}><ClassroomSurface><DashboardStage /></ClassroomSurface></RoleGuard>} />
          <Route path="live-overview" element={<Navigate to="/dashboard" replace />} />
          <Route path="assistant" element={<RoleGuard allowed={OPERATIONAL_ROLES}><AssistantPage /></RoleGuard>} />
          <Route path="lab-view" element={<RoleGuard allowed={OPERATIONAL_ROLES}><LabViewPage /></RoleGuard>} />
          <Route path="labs" element={<RoleGuard allowed={OPERATIONAL_ROLES}><ClassroomSurface><LabsPage workstations /></ClassroomSurface></RoleGuard>} />
          <Route path="computers" element={<RoleGuard allowed={OPERATIONAL_ROLES}><Computers /></RoleGuard>} />
          <Route path="activity" element={<RoleGuard allowed={OPERATIONAL_ROLES}><StudentActivity /></RoleGuard>} />
          <Route path="intelligence" element={<RoleGuard allowed={OPERATIONAL_ROLES}><WorkstationIntelligence /></RoleGuard>} />
          <Route path="energy-analytics" element={<RoleGuard allowed={OPERATIONAL_ROLES}><EnergyAnalytics /></RoleGuard>} />
          <Route path="alerts" element={<RoleGuard allowed={OPERATIONAL_ROLES}><AlertsPage /></RoleGuard>} />
          <Route path="security-events" element={<RoleGuard allowed={ADMIN_ONLY_ROLES}><ClassroomSurface><SecurityEventsPage /></ClassroomSurface></RoleGuard>} />
          <Route path="command-center" element={<RoleGuard allowed={OPERATIONAL_ROLES}><ClassroomSurface><CommandCenterPage /></ClassroomSurface></RoleGuard>} />
          <Route path="help-queue" element={<RoleGuard allowed={LAB_ASSISTANT_ROLES}><ClassroomSurface><HelpQueuePage /></ClassroomSurface></RoleGuard>} />
          <Route path="attendance" element={<RoleGuard allowed={SCHEDULE_READ_ROLES}><ClassroomSurface><AttendancePage /></ClassroomSurface></RoleGuard>} />
          <Route path="vision" element={<RoleGuard allowed={ADMIN_ONLY_ROLES}><ClassroomSurface><VisionPage /></ClassroomSurface></RoleGuard>} />
          <Route path="enrollment" element={<RoleGuard allowed={ADMIN_ONLY_ROLES}><ClassroomSurface><EnrollmentPage /></ClassroomSurface></RoleGuard>} />
          <Route path="schedules" element={<SchedulesPage />} />
          <Route path="subjects-batches" element={<SubjectsBatchesPage />} />
          <Route path="policies" element={<RoleGuard allowed={OPERATIONAL_ROLES}><PoliciesPage /></RoleGuard>} />
          <Route path="restricted-applications" element={<RestrictedApplicationsPage />} />
          <Route path="security-activity" element={<SecurityActivityPage />} />
          <Route path="lab-assistant" element={<LabAssistantPage />} />
          <Route path="reports" element={<RoleGuard allowed={OPERATIONAL_ROLES}><ReportsPage /></RoleGuard>} />
          <Route path="overrides" element={<RoleGuard allowed={OPERATIONAL_ROLES}><OverridesPage /></RoleGuard>} />
          <Route path="system-health" element={<RoleGuard allowed={OPERATIONAL_ROLES}><ClassroomSurface><LiveSystemHealthPage /></ClassroomSurface></RoleGuard>} />
          <Route path="presence-diagnostics" element={<RoleGuard allowed={OPERATIONAL_ROLES}><PresenceDiagnostics /></RoleGuard>} />
          <Route path="shutdown" element={<RoleGuard allowed={OPERATIONAL_ROLES}><ClassroomSurface><ShutdownPage /></ClassroomSurface></RoleGuard>} />
          <Route path="notifications" element={<Navigate to="/alerts" replace />} />
          <Route path="users" element={<RoleGuard allowed={['SUPER_ADMIN']}><ClassroomSurface><UsersPage /></ClassroomSurface></RoleGuard>} />
          <Route path="audit-logs" element={<RoleGuard allowed={OPERATIONAL_ROLES}><ClassroomSurface><AuditPage /></ClassroomSurface></RoleGuard>} />
          <Route path="settings" element={<RoleGuard allowed={OPERATIONAL_ROLES}><ClassroomSurface><LiveSettingsPage /></ClassroomSurface></RoleGuard>} />
        </Route>
        <Route path="*" element={<WildcardRedirect />} />
      </Routes>
    </BrowserRouter>
  );
}
