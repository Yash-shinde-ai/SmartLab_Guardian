import type { ReactNode } from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { ApiClient } from '../services/api';
import DashboardLayout from '../layouts/DashboardLayout';
import Login from '../pages/Login';
import DashboardPage from '../pages/DashboardPage';
import LabViewPage from '../pages/LabViewPage';
import Laboratories from '../pages/Laboratories';
import Computers from '../pages/Computers';
import StudentActivity from '../pages/StudentActivity';
import WorkstationIntelligence from '../pages/WorkstationIntelligence';
import EnergyAnalytics from '../pages/EnergyAnalytics';
import AlertsPage from '../pages/AlertsPage';
import SchedulesPage from '../pages/SchedulesPage';
import PoliciesPage from '../pages/PoliciesPage';
import OverridesPage from '../pages/OverridesPage';
import ReportsPage from '../pages/ReportsPage';
import SystemHealthPage from '../pages/SystemHealthPage';
import AssistantPage from '../pages/AssistantPage';
import PresenceDiagnostics from '../pages/PresenceDiagnostics';
import RestrictedApplicationsPage from '../pages/RestrictedApplicationsPage';
import SecurityActivityPage from '../pages/SecurityActivityPage';
import LabAssistantPage from '../pages/LabAssistantPage';
import SubjectsBatchesPage from '../pages/SubjectsBatchesPage';
import { ShutdownEvents, Notifications, AuditLog, Settings } from '../pages/ConfigPages';
import { SecurityEventsPage } from '../pages/LiveControl';
import { UsersPage } from '../pages/LiveOperations';
import { DashboardStage } from '../pages/DashboardStage';
import { AttendancePage, CommandCenterPage, EnrollmentPage, HelpQueuePage, VisionPage } from '../pages/Classroom';
import { OverviewProvider } from '../services/live';
import { SessionProvider, useToken } from '../services/session';
import { getDefaultHomeRoute } from '../utils/roles';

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
          <Route path="dashboard" element={<DashboardPage />} />
          <Route path="live-overview" element={<ClassroomSurface><DashboardStage /></ClassroomSurface>} />
          <Route path="assistant" element={<AssistantPage />} />
          <Route path="lab-view" element={<LabViewPage />} />
          <Route path="labs" element={<Laboratories />} />
          <Route path="computers" element={<Computers />} />
          <Route path="activity" element={<StudentActivity />} />
          <Route path="intelligence" element={<WorkstationIntelligence />} />
          <Route path="energy-analytics" element={<EnergyAnalytics />} />
          <Route path="alerts" element={<AlertsPage />} />
          <Route path="security-events" element={<ClassroomSurface><SecurityEventsPage /></ClassroomSurface>} />
          <Route path="command-center" element={<ClassroomSurface><CommandCenterPage /></ClassroomSurface>} />
          <Route path="help-queue" element={<ClassroomSurface><HelpQueuePage /></ClassroomSurface>} />
          <Route path="attendance" element={<ClassroomSurface><AttendancePage /></ClassroomSurface>} />
          <Route path="vision" element={<ClassroomSurface><VisionPage /></ClassroomSurface>} />
          <Route path="enrollment" element={<ClassroomSurface><EnrollmentPage /></ClassroomSurface>} />
          <Route path="schedules" element={<SchedulesPage />} />
          <Route path="subjects-batches" element={<SubjectsBatchesPage />} />
          <Route path="policies" element={<PoliciesPage />} />
          <Route path="restricted-applications" element={<RestrictedApplicationsPage />} />
          <Route path="security-activity" element={<SecurityActivityPage />} />
          <Route path="lab-assistant" element={<LabAssistantPage />} />
          <Route path="reports" element={<ReportsPage />} />
          <Route path="overrides" element={<OverridesPage />} />
          <Route path="system-health" element={<SystemHealthPage />} />
          <Route path="presence-diagnostics" element={<PresenceDiagnostics />} />
          <Route path="shutdown" element={<ShutdownEvents />} />
          <Route path="notifications" element={<Notifications />} />
          <Route path="users" element={<ClassroomSurface><UsersPage /></ClassroomSurface>} />
          <Route path="audit-logs" element={<AuditLog />} />
          <Route path="settings" element={<Settings />} />
        </Route>

        <Route path="*" element={<WildcardRedirect />} />
      </Routes>
    </BrowserRouter>
  );
}
