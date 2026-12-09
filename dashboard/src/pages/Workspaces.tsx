import { useMemo, type ReactNode } from 'react';
import { useSearchParams } from 'react-router-dom';
import AlertsPage from './AlertsPage';
import { CommandCenterPage, HelpQueuePage, VisionPage } from './Classroom';
import EnergyAnalytics from './EnergyAnalytics';
import LabAssistantPage from './LabAssistantPage';
import { SecurityEventsPage } from './LiveControl';
import { LabsPage } from './LiveFleet';
import { ShutdownPage } from './LiveOperations';
import OverridesPage from './OverridesPage';
import PoliciesPage from './PoliciesPage';
import PresenceDiagnostics from './PresenceDiagnostics';
import ReportsPage from './ReportsPage';
import RestrictedApplicationsPage from './RestrictedApplicationsPage';
import SchedulesPage from './SchedulesPage';
import SecurityActivityPage from './SecurityActivityPage';
import StudentActivity from './StudentActivity';
import SubjectsBatchesPage from './SubjectsBatchesPage';
import { RoleGuard } from '../components/RoleGuard';
import { ApiClient } from '../services/api';
import { useVerifiedSession } from '../services/session';
import { ADMIN_ONLY_ROLES, canAccessRestrictedApps } from '../utils/roles';

export interface WorkspaceTabDef {
  id: string;
  label: string;
  description?: string;
  render: () => ReactNode;
}

export function ClassroomSurface({ children }: { children: ReactNode }) {
  return (
    <div
      className="sg-classroom-surface"
      style={{
        background: 'var(--sg-surface, #FFFFFF)',
        color: 'var(--sg-text, #172033)',
        border: '1px solid var(--sg-border, #E2E8F0)',
        borderRadius: 16,
        padding: 20,
      }}
    >
      {children}
    </div>
  );
}

function TabbedWorkspace({
  title,
  subtitle,
  tabs,
  defaultTab,
}: {
  title: string;
  subtitle: string;
  tabs: WorkspaceTabDef[];
  defaultTab?: string;
}) {
  const [searchParams, setSearchParams] = useSearchParams();
  const requestedTab = searchParams.get('tab');
  const activeId = tabs.some((tab) => tab.id === requestedTab)
    ? requestedTab!
    : defaultTab && tabs.some((tab) => tab.id === defaultTab)
      ? defaultTab
      : tabs[0].id;
  const activeTab = useMemo(
    () => tabs.find((tab) => tab.id === activeId) ?? tabs[0],
    [activeId, tabs],
  );

  const handleSelectTab = (tabId: string) => {
    const next = new URLSearchParams(searchParams);
    next.set('tab', tabId);
    setSearchParams(next);
  };

  return (
    <div className="sg-hub">
      <div className="sg-hub-header">
        <div className="sg-hub-copy">
          <div className="sg-hub-title">{title}</div>
          <p>{activeTab.description ?? subtitle}</p>
        </div>
        <div className="sg-hub-tabs" role="tablist" aria-label={`${title} views`}>
          {tabs.map((tab) => {
            const selected = tab.id === activeTab.id;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                id={`tab-${tab.id}`}
                aria-selected={selected}
                aria-controls={`panel-${tab.id}`}
                className={`sg-hub-tab${selected ? ' is-active' : ''}`}
                onClick={() => handleSelectTab(tab.id)}
              >
                {tab.label}
              </button>
            );
          })}
        </div>
      </div>
      <div
        id={`panel-${activeTab.id}`}
        role="tabpanel"
        aria-labelledby={`tab-${activeTab.id}`}
        className="sg-hub-panel"
      >
        {activeTab.render()}
      </div>
    </div>
  );
}

export function MonitoringHubPage() {
  const defaultTab = 'activity';

  const tabs: WorkspaceTabDef[] = [
    {
      id: 'activity',
      label: 'Workstation Activity',
      description: 'Review reported application, website, and file activity alongside workstation status.',
      render: () => (
        <ClassroomSurface>
          <StudentActivity />
        </ClassroomSurface>
      ),
    },
    {
      id: 'presence',
      label: 'Presence Diagnostics',
      description: 'Review the latest presence observation and available workstation diagnostics.',
      render: () => (
        <ClassroomSurface>
          <PresenceDiagnostics />
        </ClassroomSurface>
      ),
    },
  ];

  return (
    <TabbedWorkspace
      title="Monitoring & Activity"
      subtitle="Reported activity, workstation status, and presence diagnostics."
      tabs={tabs}
      defaultTab={defaultTab}
    />
  );
}

export function LabsHubPage() {
  const tabs: WorkspaceTabDef[] = [
    {
      id: 'seat-map',
      label: 'Seat Map & Overview',
      description: 'Live laboratory capacity, workstation status tiles, and quick navigation.',
      render: () => (
        <ClassroomSurface>
          <LabsPage workstations />
        </ClassroomSurface>
      ),
    },
    {
      id: 'command',
      label: 'Command Center & Exam Mode',
      description: 'Broadcast messages, lock workstation screens, and manage exam restrictions.',
      render: () => (
        <ClassroomSurface>
          <CommandCenterPage />
        </ClassroomSurface>
      ),
    },
    {
      id: 'vision',
      label: 'Webcam Vision',
      description: 'Privacy-preserving per-lab occupancy and blocked camera checks.',
      render: () => (
        <ClassroomSurface>
          <VisionPage />
        </ClassroomSurface>
      ),
    },
  ];

  return (
    <TabbedWorkspace
      title="Labs & Command Center"
      subtitle="Live laboratory seat maps, remote commands, Exam Mode, and webcam vision controls."
      tabs={tabs}
      defaultTab="seat-map"
    />
  );
}

export function SchedulingHubPage() {
  const tabs: WorkspaceTabDef[] = [
    {
      id: 'timetable',
      label: 'Timetable & Practicals',
      description: 'Create, edit, and filter recurring or dated laboratory practical schedules.',
      render: () => <SchedulesPage />,
    },
    {
      id: 'subjects-batches',
      label: 'Subjects & Batches',
      description: 'Review subject and student batch assignments linked to practical schedules.',
      render: () => <SubjectsBatchesPage />,
    },
  ];

  return (
    <TabbedWorkspace
      title="Schedules & Subjects"
      subtitle="Manage practical timetables, teacher assignments, subjects, and student batches."
      tabs={tabs}
      defaultTab="timetable"
    />
  );
}

export function HelpHubPage() {
  const tabs: WorkspaceTabDef[] = [
    {
      id: 'queue',
      label: 'Live Help Queue',
      description: 'Respond to student raised-hand requests with live wait timers and history.',
      render: () => (
        <ClassroomSurface>
          <HelpQueuePage />
        </ClassroomSurface>
      ),
    },
    {
      id: 'classroom',
      label: 'Classroom Monitor',
      description: 'Active practical sessions, workstation telemetry, and classroom alerts.',
      render: () => <LabAssistantPage />,
    },
  ];

  return (
    <TabbedWorkspace
      title="Help Queue & Classroom"
      subtitle="Triage student assistance requests alongside live classroom practical activity."
      tabs={tabs}
      defaultTab="queue"
    />
  );
}

export function SecurityHubPage() {
  const tabs: WorkspaceTabDef[] = [
    {
      id: 'alerts',
      label: 'Alerts Queue',
      description: 'Real-time security and workstation alerts with acknowledge and resolve actions.',
      render: () => <AlertsPage />,
    },
    {
      id: 'events',
      label: 'Security Events Log',
      description: 'Windows sign-ins, concurrent logins, tamper flags, and policy violation events.',
      render: () => <SecurityEventsPage />,
    },
    {
      id: 'activity',
      label: 'Attributed Activity',
      description: 'Session-attributed security and restricted-application reports.',
      render: () => <SecurityActivityPage />,
    },
  ];

  return (
    <TabbedWorkspace
      title="Security & Alerts"
      subtitle="Real-time alert triage, raw security events, and attributed practical activity."
      tabs={tabs}
      defaultTab="alerts"
    />
  );
}

export function PoliciesHubPage() {
  const verified = useVerifiedSession();
  const role = verified?.role ?? ApiClient.getCurrentRole();
  const showRestrictedApps = role === null || canAccessRestrictedApps(role);

  const tabs: WorkspaceTabDef[] = [
    {
      id: 'policies',
      label: 'Power & Shutdown Policies',
      description: 'Configure idle thresholds, shutdown gating rules, and protected processes.',
      render: () => <PoliciesPage />,
    },
    ...(showRestrictedApps
      ? [
          {
            id: 'restricted-apps',
            label: 'Restricted Applications',
            description: 'Manage blocked executables enforced across laboratories and workstations.',
            render: () => (
              <RoleGuard allowed={ADMIN_ONLY_ROLES} title="Administrator Access Required">
                <RestrictedApplicationsPage />
              </RoleGuard>
            ),
          },
        ]
      : [
          {
            id: 'restricted-apps',
            label: 'Restricted Applications',
            description: 'Administrator-only blocklist policies.',
            render: () => (
              <RoleGuard allowed={ADMIN_ONLY_ROLES} title="Administrator Access Required">
                <RestrictedApplicationsPage />
              </RoleGuard>
            ),
          },
        ]),
  ];

  const visibleTabs = showRestrictedApps ? tabs : [tabs[0]];
  const [searchParams] = useSearchParams();
  const requestedRestricted = searchParams.get('tab') === 'restricted-apps';

  if (requestedRestricted && !showRestrictedApps) {
    return (
      <RoleGuard allowed={ADMIN_ONLY_ROLES} title="Administrator Access Required">
        <RestrictedApplicationsPage />
      </RoleGuard>
    );
  }

  return (
    <TabbedWorkspace
      title="Policies & App Control"
      subtitle="Govern workstation idle shutdown rules and restricted application blocklists."
      tabs={visibleTabs}
      defaultTab="policies"
    />
  );
}

export function ReportsHubPage() {
  const tabs: WorkspaceTabDef[] = [
    {
      id: 'reports',
      label: 'Reports & Exports',
      description: 'Generate activity, alert, attendance, and workstation utilization exports.',
      render: () => <ReportsPage />,
    },
    {
      id: 'energy',
      label: 'Energy Analytics',
      description: 'Track hourly energy consumption, modeled savings, and shutdown impact.',
      render: () => <EnergyAnalytics />,
    },
  ];

  return (
    <TabbedWorkspace
      title="Reports & Energy"
      subtitle="Operational reports, compliance exports, and laboratory energy analytics."
      tabs={tabs}
      defaultTab="reports"
    />
  );
}

export function PowerControlHubPage() {
  const tabs: WorkspaceTabDef[] = [
    {
      id: 'overrides',
      label: 'Active Overrides',
      description: 'Grant, extend, or revoke temporary keep-on overrides with audit logs.',
      render: () => <OverridesPage />,
    },
    {
      id: 'shutdown',
      label: 'Shutdown Queue & History',
      description: 'Monitor recorded shutdown workflows and cancel active countdown warnings.',
      render: () => <ShutdownPage />,
    },
  ];

  return (
    <TabbedWorkspace
      title="Overrides & Shutdown"
      subtitle="Manage temporary workstation power exceptions and monitor automated shutdown history."
      tabs={tabs}
      defaultTab="overrides"
    />
  );
}
