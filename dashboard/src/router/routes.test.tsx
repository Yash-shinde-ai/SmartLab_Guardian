import { describe, expect, it } from 'vitest';
import { allPages, navGroups } from '../layouts/DashboardLayout';
import {
  ADMIN_ONLY_ROLES,
  LAB_ASSISTANT_ROLES,
  OPERATIONAL_ROLES,
  SCHEDULE_READ_ROLES,
  getDefaultHomeRoute,
} from '../utils/roles';

describe('Dashboard navigation and route RBAC consistency', () => {
  it('organizes consolidated operational pages without duplicates and enforces per-role access', () => {
    expect(navGroups.map((g) => g.label)).toEqual([
      'Overview',
      'Workstations & Power',
      'Labs & Teaching',
      'Security & Compliance',
      'Analytics & System',
    ]);

    for (const role of OPERATIONAL_ROLES) {
      const paths = allPages(role).map((p) => p.path);
      expect(new Set(paths).size).toBe(paths.length);
      expect(paths).toContain('/dashboard');
      expect(paths).toContain('/copilot');
      expect(paths).toContain('/computers');
      expect(paths).toContain('/activity');
      expect(paths).toContain('/maintenance');
      expect(paths).toContain('/overrides');
      expect(paths).toContain('/labs');
      expect(paths).toContain('/schedules');
      expect(paths).toContain('/attendance');
      expect(paths).toContain('/help-queue');
      expect(paths).toContain('/alerts');
      expect(paths).toContain('/policies');
      expect(paths).toContain('/reports');
      expect(paths).toContain('/system-health');
      expect(paths).toContain('/audit-logs');
      expect(paths).toContain('/settings');

      // Retired overlapping/duplicate routes must not appear as sidebar entries
      expect(paths).not.toContain('/lab-view');
      expect(paths).not.toContain('/live-overview');
      expect(paths).not.toContain('/assistant');
      expect(paths).not.toContain('/notifications');
      expect(paths).not.toContain('/enrollment');
      expect(paths).not.toContain('/intelligence');
      expect(paths).not.toContain('/presence-diagnostics');
      expect(paths).not.toContain('/command-center');
      expect(paths).not.toContain('/vision');
      expect(paths).not.toContain('/subjects-batches');
      expect(paths).not.toContain('/restricted-applications');
      expect(paths).not.toContain('/security-events');
      expect(paths).not.toContain('/security-activity');
      expect(paths).not.toContain('/energy-analytics');
      expect(paths).not.toContain('/shutdown');
      expect(paths).not.toContain('/lab-assistant');
    }

    expect(allPages('SUPER_ADMIN').map((p) => p.path)).toContain('/users');
    expect(allPages('LAB_ADMIN').map((p) => p.path)).not.toContain('/users');

    const assistantPaths = allPages('LAB_ASSISTANT').map((p) => p.path);
    expect(assistantPaths).toEqual(['/help-queue', '/security-activity']);

    const teacherPaths = allPages('SUBJECT_TEACHER').map((p) => p.path);
    expect(teacherPaths).toEqual(['/schedules', '/attendance', '/security-activity']);

    expect(getDefaultHomeRoute('LAB_ASSISTANT')).toBe('/help-queue?tab=classroom');
    expect(getDefaultHomeRoute('SUBJECT_TEACHER')).toBe('/security-activity');
    expect(getDefaultHomeRoute('SUPER_ADMIN')).toBe('/dashboard');
    expect(ADMIN_ONLY_ROLES).toEqual(['SUPER_ADMIN', 'LAB_ADMIN']);
    expect(LAB_ASSISTANT_ROLES).toContain('LAB_ASSISTANT');
    expect(SCHEDULE_READ_ROLES).toContain('SUBJECT_TEACHER');
  });
});
