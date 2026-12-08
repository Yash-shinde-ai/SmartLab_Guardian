import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import DashboardLayout from '../layouts/DashboardLayout';
import Login from '../pages/Login';
import WorkstationIntelligence from '../pages/WorkstationIntelligence';
import {
  EnergyPage, LabsPage, ReportsPage, SettingsPage, SystemHealthPage, WorkstationsPage,
} from '../pages/LiveFleet';
import { AuditPage, NotificationsPage, ShutdownPage, StudentActivityPage, UsersPage } from '../pages/LiveOperations';
import { OverridesPage, PoliciesPage, SchedulesPage, SecurityEventsPage } from '../pages/LiveControl';
import { DashboardStage } from '../pages/DashboardStage';
import { AttendancePage, CommandCenterPage, EnrollmentPage, HelpQueuePage, VisionPage } from '../pages/Classroom';
import { OverviewProvider } from '../services/live';
import { SessionGate, useToken } from '../services/session';

function ProtectedLayout() {
  return (
    <SessionGate>
      <OverviewProvider>
        <DashboardLayout />
      </OverviewProvider>
    </SessionGate>
  );
}

function Fallback() {
  return <Navigate to={useToken() ? '/dashboard' : '/login'} replace />;
}

export default function AppRouter() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="/" element={<ProtectedLayout />}>
          <Route index element={<Navigate to="/dashboard" replace />} />
          <Route path="dashboard" element={<DashboardStage />} />
          <Route path="intelligence" element={<WorkstationIntelligence />} />
          <Route path="lab-view" element={<LabsPage workstations />} />
          <Route path="labs" element={<LabsPage />} />
          <Route path="computers" element={<WorkstationsPage />} />
          <Route path="activity" element={<StudentActivityPage />} />
          <Route path="energy-analytics" element={<EnergyPage />} />
          <Route path="alerts" element={<SecurityEventsPage />} />
          <Route path="notifications" element={<NotificationsPage />} />
          <Route path="command-center" element={<CommandCenterPage />} />
          <Route path="help-queue" element={<HelpQueuePage />} />
          <Route path="attendance" element={<AttendancePage />} />
          <Route path="vision" element={<VisionPage />} />
          <Route path="enrollment" element={<EnrollmentPage />} />
          <Route path="schedules" element={<SchedulesPage />} />
          <Route path="policies" element={<PoliciesPage />} />
          <Route path="shutdown" element={<ShutdownPage />} />
          <Route path="overrides" element={<OverridesPage />} />
          <Route path="reports" element={<ReportsPage />} />
          <Route path="system-health" element={<SystemHealthPage />} />
          <Route path="users" element={<UsersPage />} />
          <Route path="audit-logs" element={<AuditPage />} />
          <Route path="settings" element={<SettingsPage />} />
        </Route>
        <Route path="*" element={<Fallback />} />
      </Routes>
    </BrowserRouter>
  );
}
