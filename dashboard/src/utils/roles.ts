/**
 * Centralized role capability helpers aligned with backend RBAC:
 * - SUPER_ADMIN: institution-wide administration & reports
 * - LAB_ADMIN: assigned laboratory administration & reports
 * - LAB_ASSISTANT: assigned laboratory activity reports (/api/v1/activity/reports)
 * - SUBJECT_TEACHER: own schedules & practical activity in assigned laboratories
 * - FACULTY: existing operational access in assigned laboratories
 * - STUDENT: no administrative or monitoring dashboard privileges
 */

export const ALL_DASHBOARD_ROLES = [
  'SUPER_ADMIN',
  'LAB_ADMIN',
  'LAB_ASSISTANT',
  'SUBJECT_TEACHER',
  'FACULTY',
] as const;

export const OPERATIONAL_ROLES = ['SUPER_ADMIN', 'LAB_ADMIN', 'FACULTY'] as const;
export const ADMIN_ONLY_ROLES = ['SUPER_ADMIN', 'LAB_ADMIN'] as const;
export const SCHEDULE_READ_ROLES = [
  'SUPER_ADMIN',
  'LAB_ADMIN',
  'SUBJECT_TEACHER',
  'FACULTY',
] as const;
export const LAB_ASSISTANT_ROLES = [
  'SUPER_ADMIN',
  'LAB_ADMIN',
  'LAB_ASSISTANT',
  'FACULTY',
] as const;

export function hasRole(role: string | null, allowed: readonly string[]): boolean {
  return role !== null && allowed.includes(role);
}

export function hasOperationalAccess(role: string | null): boolean {
  return hasRole(role, OPERATIONAL_ROLES);
}

export function hasActivityReportAccess(role: string | null): boolean {
  return hasRole(role, ALL_DASHBOARD_ROLES);
}

export function hasMonitoringAccess(role: string | null): boolean {
  return hasActivityReportAccess(role);
}

export function isAdminRole(role: string | null): boolean {
  return hasRole(role, ADMIN_ONLY_ROLES);
}

export function isStudentRole(role: string | null): boolean {
  return role === 'STUDENT';
}

export function canAccessRestrictedApps(role: string | null): boolean {
  return isAdminRole(role);
}

export function canViewWindowsUsernames(role: string | null): boolean {
  return isAdminRole(role);
}

export function canManageSchedules(role: string | null): boolean {
  return hasRole(role, ['SUPER_ADMIN', 'LAB_ADMIN', 'SUBJECT_TEACHER']);
}

export function canManageMonitoringPolicies(role: string | null): boolean {
  return isAdminRole(role);
}

export function canListMonitoringPoliciesAndAudit(role: string | null): boolean {
  return hasOperationalAccess(role);
}

export function canListSchedules(role: string | null): boolean {
  return hasRole(role, SCHEDULE_READ_ROLES);
}

export function canManageAlerts(role: string | null): boolean {
  return isAdminRole(role);
}

export function canAccessAlertsFeed(role: string | null): boolean {
  return hasOperationalAccess(role);
}

export function canListLabsAndDevices(role: string | null): boolean {
  return hasOperationalAccess(role);
}

export function canSelectLabsAndWorkstations(role: string | null): boolean {
  return hasRole(role, SCHEDULE_READ_ROLES);
}

export function getDefaultHomeRoute(role: string | null): string {
  if (role === 'LAB_ASSISTANT') return '/help-queue?tab=classroom';
  if (role === 'SUBJECT_TEACHER') return '/security-activity';
  return '/dashboard';
}
