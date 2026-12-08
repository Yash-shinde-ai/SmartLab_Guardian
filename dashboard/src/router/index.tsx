import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { ApiClient } from '../services/api';
import Login from '../pages/Login';
import DashboardPage from '../pages/DashboardPage';
import LabViewPage from '../pages/LabViewPage';
import DashboardLayout from '../layouts/DashboardLayout';
import Laboratories from '../pages/Laboratories';
import Computers from '../pages/Computers';
import StudentActivity from '../pages/StudentActivity';
import WorkstationIntelligence from '../pages/WorkstationIntelligence';
import EnergyAnalytics from '../pages/EnergyAnalytics';
import AlertsPage from '../pages/AlertsPage';
import SchedulesPage from '../pages/SchedulesPage';
import PoliciesPage from '../pages/PoliciesPage';
import UsersPage from '../pages/UsersPage';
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
import { getDefaultHomeRoute } from '../utils/roles';

function ProtectedLayout() {
  return ApiClient.hasValidSession() ? <DashboardLayout /> : <Navigate to="/login" replace />;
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

        {/* Protected Dashboard Routes */}
        <Route path="/" element={<ProtectedLayout />}>
          <Route index element={<DefaultRoleRedirect />} />
          <Route path="dashboard" element={<DashboardPage />} />
          <Route path="assistant" element={<AssistantPage />} />
          <Route path="lab-view" element={<LabViewPage />} />
          <Route path="labs" element={<Laboratories />} />
          <Route path="computers" element={<Computers />} />
          <Route path="activity" element={<StudentActivity />} />
          <Route path="intelligence" element={<WorkstationIntelligence />} />
          <Route path="energy-analytics" element={<EnergyAnalytics />} />
          <Route path="alerts" element={<AlertsPage />} />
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
          <Route path="users" element={<UsersPage />} />
          <Route path="audit-logs" element={<AuditLog />} />
          <Route path="settings" element={<Settings />} />
        </Route>

        <Route path="*" element={<WildcardRedirect />} />
      </Routes>
    </BrowserRouter>
  );
}
