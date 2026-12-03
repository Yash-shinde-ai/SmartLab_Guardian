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
import { ShutdownEvents, Notifications, AuditLog, Settings } from '../pages/ConfigPages';

function ProtectedLayout() {
  return ApiClient.hasValidSession() ? <DashboardLayout /> : <Navigate to="/login" replace />;
}

export default function AppRouter() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/login" element={<Login />} />

        {/* Protected Dashboard Routes */}
        <Route path="/" element={<ProtectedLayout />}>
          <Route index element={<Navigate to="/dashboard" replace />} />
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
          <Route path="policies" element={<PoliciesPage />} />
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

        <Route path="*" element={<Navigate to={ApiClient.hasValidSession() ? "/dashboard" : "/login"} replace />} />
      </Routes>
    </BrowserRouter>
  );
}
