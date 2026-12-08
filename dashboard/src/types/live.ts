export type DashboardRole = 'SUPER_ADMIN' | 'LAB_ADMIN' | 'FACULTY';
export type AccountRole = DashboardRole | 'LAB_ASSISTANT' | 'SUBJECT_TEACHER' | 'STUDENT';

export type BrowserSession = {
  admin_id: string;
  username: string;
  role: DashboardRole | 'LAB_ASSISTANT' | 'SUBJECT_TEACHER' | 'STUDENT';
  expires_at: string;
};

export type Telemetry = {
  collected_at: string;
  cpu_percent: number;
  memory_percent: number;
  disk_percent: number;
  bytes_sent: number;
  bytes_received: number;
  uptime_seconds: number;
};

export type LiveDevice = {
  device_id: string;
  pc_number: string;
  device_name: string;
  lab_id: string | null;
  lab_name: string;
  last_seen_at: string | null;
  online: boolean;
  latest_telemetry: Telemetry | null;
  latest_activity?: { idle_seconds: number | null } | null;
  latest_decision?: { state: string; decision: string; recorded_at: string } | null;
  decommissioned_at?: string | null;
};

export type LiveLab = { lab_id: string; name: string; active: boolean; exam_mode?: boolean; exam_started_at?: string | null };

export type Overview = {
  generated_at: string;
  devices: LiveDevice[];
  labs: LiveLab[];
  counts: { registered: number; online: number; offline: number };
  health: { api: string; database: string; schema_revision?: string; response_time_ms?: number; uptime_seconds?: number };
  alerts?: LiveAlert[];
  help_queue?: HelpRequest[];
};

export type Severity = 'INFO' | 'WARNING' | 'HIGH';

export type LiveAlert = {
  id: string;
  device_id: string;
  pc_number: string;
  lab_id: string | null;
  kind: string;
  severity: Severity;
  detail: string;
  recorded_at: string;
};

export type SecurityEvent = {
  event_id: string;
  device_id: string;
  pc_number: string;
  lab_name: string;
  kind: string;
  severity: Severity;
  detail: string;
  windows_user: string | null;
  subject: string | null;
  action_taken: string | null;
  recorded_at: string;
};

export type SecurityPage = { items: SecurityEvent[]; total: number; offset: number; limit: number };

export type Account = {
  admin_id: string;
  username: string;
  role: AccountRole;
  enabled: boolean;
  lab_ids: string[];
};

export type Notification = {
  id: string;
  kind: string;
  title: string;
  description: string;
  lab_id: string | null;
  recorded_at: string;
  acknowledged: boolean;
};

export type AuditEvent = {
  event_id: string;
  actor: string;
  resource_type: string;
  resource_id: string;
  lab_id: string | null;
  result: string;
  recorded_at: string;
};

export type AuditPage = { items: AuditEvent[]; total: number; offset: number; limit: number };

export type ScheduleInput = {
  lab_id: string;
  schedule_name: string;
  description: string | null;
  weekday: number | null;
  schedule_date: string | null;
  start_time: string;
  end_time: string;
  enabled: boolean;
};

export type Schedule = ScheduleInput & { schedule_id: string };

export type PolicyInput = {
  lab_id: string;
  policy_name: string;
  effective_from: string;
  idle_threshold_seconds: number;
  warning_duration_seconds: number;
  minimum_confidence: number | null;
  allowed_shutdown_start: string | null;
  allowed_shutdown_end: string | null;
  protected_workloads: string[];
  restricted_applications: string[];
  restricted_domains: string[];
  enforce_restrictions: boolean;
  presence_required: boolean;
  enabled: boolean;
};

type ListField = 'protected_workloads' | 'restricted_applications' | 'restricted_domains';

export type Policy = Omit<PolicyInput, ListField> & {
  policy_id: string;
  version: number;
  effective_until: string | null;
} & { [key in ListField]: string | string[] };

export type Override = {
  override_id: string;
  device_id: string;
  reason: string;
  started_at?: string;
  expires_at: string;
  status: string;
};

/* ---------- Classroom: command center, exam mode, help queue, attendance, vision, enrollment ---------- */

export type CommandKind = 'MESSAGE' | 'LOCK_SCREEN';

export type CommandBatch = {
  batch_id: string;
  kind: CommandKind;
  message: string | null;
  issued_by: string;
  issued_at: string;
  expires_at: string;
  counts: Partial<Record<'PENDING' | 'DELIVERED' | 'COMPLETED' | 'FAILED' | 'EXPIRED', number>>;
  total: number;
  devices: { device_id: string; pc_number: string; status: string; result: string | null }[];
};

export type ExamState = {
  lab_id: string;
  lab_name: string;
  exam_mode: boolean;
  started_at: string | null;
  started_by: string | null;
  restricted_applications: string[];
  restricted_domains: string[];
};

export type HelpRequest = {
  request_id: string;
  device_id: string;
  pc_number: string;
  device_name: string;
  lab_id: string;
  lab_name: string;
  windows_user: string | null;
  message: string | null;
  status: 'OPEN' | 'ACKNOWLEDGED' | 'RESOLVED' | 'CANCELLED' | 'EXPIRED';
  created_at: string;
  acknowledged_at: string | null;
  acknowledged_by: string | null;
  resolved_at: string | null;
  waiting_seconds: number;
};

export type RosterEntry = { windows_user: string; display_name: string | null };

export type AttendanceStatus = 'PRESENT' | 'LATE' | 'ABSENT' | 'UNEXPECTED' | 'NOT_STARTED';

export type AttendanceReport = {
  schedule_id: string;
  schedule_name: string;
  lab_id: string;
  date: string;
  starts_at: string;
  ends_at: string;
  in_progress: boolean;
  grace_minutes: number;
  roster_size: number;
  counts: Record<'PRESENT' | 'LATE' | 'ABSENT' | 'UNEXPECTED', number>;
  students: {
    windows_user: string;
    display_name: string | null;
    status: AttendanceStatus;
    on_roster: boolean;
    first_seen: string | null;
    seat: string | null;
    device_id: string | null;
    seats: string[];
  }[];
};

export type VisionSignal = {
  observed_at: string;
  fresh: boolean;
  camera_status: 'ACTIVE' | 'BLOCKED' | 'UNAVAILABLE' | 'STALE';
  person_present: boolean | null;
  people_count: number | null;
  confidence: number | null;
  model: string | null;
  present_since: string | null;
  absent_since: string | null;
};

export type VisionOverview = {
  labs: { lab_id: string; name: string; vision_enabled: boolean; exam_mode: boolean }[];
  devices: { device_id: string; pc_number: string; lab_id: string; lab_name: string; vision: VisionSignal | null }[];
  absence_limit_seconds: number;
};

export type ManagedDevice = {
  device_id: string;
  pc_number: string;
  device_name: string;
  lab_id: string | null;
  lab_name: string;
  enrolled: boolean;
  enrolled_at: string | null;
  decommissioned_at: string | null;
  agent_version: string | null;
  last_seen_at: string | null;
  online: boolean;
};

export type IssuedCredential = {
  device: ManagedDevice;
  token: string;
  agent_config: Record<string, string>;
  notice: string;
};
