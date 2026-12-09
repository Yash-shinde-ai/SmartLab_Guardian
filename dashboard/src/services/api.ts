import type {
  ActivityApplication,
  ActivityReportQueryParams,
  ActivityReportResponse,
  ApplicationUsage,
  AuditLogItem,
  DashboardDevice,
  DashboardStats,
  DecisionEvent,
  Device,
  EnergyAnalyticsResponse,
  EnergyEstimationRequest,
  EnergyEstimationResponse,
  FileActivity,
  FileActivityListResponse,
  Lab,
  MaintenanceRecord,
  MaintenanceRecordCreate,
  MaintenanceRecordUpdate,
  MonitoringAnalyticsQueryParams,
  MonitoringAnalyticsResponse,
  MonitoringFileQueryParams,
  MonitoringWebQueryParams,
  PolicyDisclosureSummary,
  WorkstationEnrollment,
  WorkstationEnrollmentIssue,
  WorkstationUpdate,
  WorkstationDecommission,
  DeviceTokenActionResponse,
  LabSchedule,
  LabScheduleCreate,
  ScheduleTeacher,
  MonitoringPolicy,
  MonitoringPolicyCreate,
  OverrideCancelResponse,
  PolicyArchiveResponse,
  PolicyMutationResponse,
  PolicyStatusUpdateResponse,
  Alert,
  AlertsListResponse,
  PresenceDiagnosticsResponse,
  ReportQueryParams,
  ReportResponse,
  RestrictedApplication,
  RestrictedApplicationCreate,
  RestrictedApplicationDeleteResponse,
  RestrictedApplicationListResponse,
  RestrictedApplicationUpdate,
  SecurityEventListResponse,
  SecurityEventQueryParams,
  ShutdownEvent,
  WebActivity,
  WebActivityListResponse,
  WorkstationOverride,
  WorkstationOverrideCreate,
  WorkstationOverrideExtend,
} from '../types/models';
import type {
  Account,
  AccountRole,
  AttendanceReport,
  AuditPage,
  BrowserSession,
  CommandBatch,
  CommandKind,
  ExamState,
  HelpRequest,
  IssuedCredential,
  ManagedDevice,
  Notification,
  Overview,
  Override,
  Policy,
  PolicyInput,
  RosterEntry,
  Schedule,
  ScheduleInput,
  SecurityPage,
  VisionOverview,
} from '../types/live';

const API_ORIGIN = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/+$/, '');
const API_BASE = `${API_ORIGIN}/api/v1`;
const ACCESS_TOKEN_KEY = 'access_token';
const ROLE_KEY = 'role';
const ADMIN_ID_KEY = 'admin_id';
const EXPIRES_AT_KEY = 'expires_at';
const DASHBOARD_DEVICE_ID_KEY = 'dashboard_device_id';
const DEFAULT_DASHBOARD_IDENTITY = 'WEB_DASHBOARD';
const SESSION_EVENT = 'smartlab-session';
export const ADMIN_SESSION_EXPIRED_EVENT = 'smartlab:admin-session-expired';

type LogoutResult = 'logged-out' | 'already-expired';

export type ActivityCount = { name: string; workstations: number };
type ActiveSession = { schedule_id: string; lab: string; batch: string };

export type ScheduledActivity = {
  sessions: ActiveSession[];
  pages: (ActiveSession & { url: string; workstations: number })[];
};

export type IntelligenceSummary = {
  summary: string;
  model: string;
  sampled_workstations: number;
  applications: ActivityCount[];
  browsers: ActivityCount[];
};

export type CopilotSource = {
  source_type?: 'doc' | 'database' | string;
  file?: string;
  section?: string;
  snippet?: string;
  record_id?: string;
  workstation_id?: string;
  status?: string;
  issue_type?: string;
  reported_at?: string;
  resolved_at?: string | null;
};

export type CopilotAction = {
  type: 'navigate' | 'create_override' | 'cancel_shutdown';
  label: string;
  path?: string | null;
  device_id?: string | null;
  minutes?: number | null;
  reason?: string | null;
};

export type CopilotReply = { reply: string; actions: CopilotAction[]; source: 'gemini' | 'built-in' };

export type CopilotMessageItem = {
  message_id: string;
  conversation_id: string;
  sequence_index: number;
  role: 'user' | 'assistant';
  content: string;
  source?: string | null;
  actions: CopilotAction[];
  sources: CopilotSource[];
  created_at?: string | null;
};

export type CopilotConversationSummary = {
  conversation_id: string;
  title: string;
  created_at?: string | null;
  updated_at?: string | null;
  message_count: number;
  last_message_preview?: string | null;
};

export type CopilotConversationDetail = CopilotConversationSummary & {
  messages: CopilotMessageItem[];
};

export type CopilotTurnResponse = {
  conversation_id: string;
  conversation_title: string;
  user_message: CopilotMessageItem;
  assistant_message: CopilotMessageItem;
  reply: string;
  answer: string;
  actions: CopilotAction[];
  sources: CopilotSource[];
  source: string;
  retrieval?: { top_k?: number };
};

export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

function segment(value: string) {
  return encodeURIComponent(value);
}

function body(method: 'POST' | 'PATCH' | 'PUT', data: unknown): RequestInit {
  return { method, body: JSON.stringify(data) };
}

function errorMessage(detail: unknown, fallback: string) {
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) return detail.map((item) => item?.msg).filter(Boolean).join(' ') || fallback;
  return fallback;
}

export class ApiClient {
  private static logoutInFlight: Promise<LogoutResult> | null = null;

  static subscribe = (callback: () => void) => {
    window.addEventListener(SESSION_EVENT, callback);
    window.addEventListener(ADMIN_SESSION_EXPIRED_EVENT, callback);
    window.addEventListener('storage', callback);
    return () => {
      window.removeEventListener(SESSION_EVENT, callback);
      window.removeEventListener(ADMIN_SESSION_EXPIRED_EVENT, callback);
      window.removeEventListener('storage', callback);
    };
  };

  static expireToken(expectedToken: string) {
    if (ApiClient.getToken() !== expectedToken) return;
    ApiClient.clearSession();
  }

  static clearSession(): void {
    if (typeof localStorage === 'undefined') return;
    localStorage.removeItem(ACCESS_TOKEN_KEY);
    localStorage.removeItem(ROLE_KEY);
    localStorage.removeItem(ADMIN_ID_KEY);
    localStorage.removeItem(EXPIRES_AT_KEY);
    if (typeof window !== 'undefined') {
      window.dispatchEvent(new Event(SESSION_EVENT));
    }
  }

  static hasValidSession = (): boolean => {
    if (typeof localStorage === 'undefined') return false;
    const token = localStorage.getItem(ACCESS_TOKEN_KEY);
    if (!token) return false;
    const expiresAt = localStorage.getItem(EXPIRES_AT_KEY);
    if (expiresAt) {
      const expiresMs = Date.parse(expiresAt);
      if (!Number.isFinite(expiresMs) || expiresMs <= Date.now()) {
        ApiClient.clearSession();
        return false;
      }
    }
    return true;
  };

  static getToken = (): string | null => {
    return ApiClient.hasValidSession() ? localStorage.getItem(ACCESS_TOKEN_KEY) : null;
  };

  static getCurrentRole(): string | null {
    return typeof localStorage === 'undefined' ? null : localStorage.getItem(ROLE_KEY);
  }

  static getAdminId(): string | null {
    return typeof localStorage === 'undefined' ? null : localStorage.getItem(ADMIN_ID_KEY);
  }

  private static handleUnauthorized(): void {
    ApiClient.clearSession();
    if (typeof window !== 'undefined') {
      window.dispatchEvent(new Event(ADMIN_SESSION_EXPIRED_EVENT));
    }
  }

  static expireSession(): void {
    ApiClient.handleUnauthorized();
  }

  private static resolveLoginDeviceId(explicitDeviceId?: string): string {
    const trimmedExplicit = typeof explicitDeviceId === 'string' ? explicitDeviceId.trim() : '';
    if (trimmedExplicit) return trimmedExplicit;
    const storedId = typeof localStorage !== 'undefined'
      ? (localStorage.getItem(DASHBOARD_DEVICE_ID_KEY) || '').trim()
      : '';
    if (storedId) return storedId;
    const configuredId = (import.meta.env.VITE_DASHBOARD_DEVICE_ID || '').trim();
    if (configuredId) return configuredId;
    return DEFAULT_DASHBOARD_IDENTITY;
  }

  private static createEventId(): string {
    if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
      return crypto.randomUUID();
    }
    return `WEB-LOGIN-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
  }

  private static async request<T>(
    path: string,
    options: RequestInit = {},
    authenticated = true,
  ): Promise<T> {
    const isAuthAttemptOrLogin =
      path.startsWith('/auth/admin/login') ||
      path.startsWith('/auth/browser/login') ||
      path.startsWith('/admin/access-attempt') ||
      path.startsWith('/auth/admin/logout');

    const rawToken = typeof localStorage !== 'undefined' ? localStorage.getItem(ACCESS_TOKEN_KEY) : null;
    if (rawToken && authenticated && !isAuthAttemptOrLogin && !ApiClient.hasValidSession()) {
      ApiClient.handleUnauthorized();
      throw new ApiError('Session expired', 401);
    }

    const token = authenticated ? ApiClient.getToken() : null;
    const headers = new Headers(options.headers);

    if (token) {
      headers.set('Authorization', `Bearer ${token}`);
    }

    if (!headers.has('Content-Type') && options.body) {
      headers.set('Content-Type', 'application/json');
    }

    const response = await fetch(`${API_BASE}${path}`, {
      ...options,
      headers,
      cache: 'no-store',
    });

    if (
      response.status === 401 &&
      !path.startsWith('/auth/admin/login') &&
      !path.startsWith('/auth/browser/login') &&
      !path.startsWith('/admin/access-attempt')
    ) {
      ApiClient.handleUnauthorized();
    }

    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(errorMessage(error?.detail, `HTTP ${response.status}`), response.status);
    }

    if (response.status === 204) return {} as T;

    return response.json();
  }

  // Auth
  static async login(payload: { username: string; password: string; device_id?: string }) {
    const event_id = ApiClient.createEventId();
    const device_id = ApiClient.resolveLoginDeviceId(payload?.device_id);

    await ApiClient.request<any>('/admin/access-attempt', {
      method: 'POST',
      body: JSON.stringify({
        event_id,
        device_id,
      }),
    });

    const res = await ApiClient.request<any>('/auth/admin/login', {
      method: 'POST',
      body: JSON.stringify({
        username: payload.username,
        password: payload.password,
        event_id,
        device_id,
      }),
    });
    if (res.access_token && typeof localStorage !== 'undefined') {
      localStorage.setItem(ACCESS_TOKEN_KEY, res.access_token);
      if (res.role) localStorage.setItem(ROLE_KEY, res.role);
      if (res.admin_id) localStorage.setItem(ADMIN_ID_KEY, res.admin_id);
      if (res.device_id) localStorage.setItem(DASHBOARD_DEVICE_ID_KEY, res.device_id);
      if (res.expires_at) localStorage.setItem(EXPIRES_AT_KEY, res.expires_at);
      if (typeof window !== 'undefined') {
        window.dispatchEvent(new Event(SESSION_EVENT));
      }
    }
    return res;
  }

  static session(signal?: AbortSignal) {
    return ApiClient.request<BrowserSession>('/auth/admin/session', { signal });
  }

  static logout(): Promise<LogoutResult> {
    if (ApiClient.logoutInFlight) return ApiClient.logoutInFlight;

    const request = ApiClient.performLogout();
    ApiClient.logoutInFlight = request;
    const clearInFlight = () => {
      if (ApiClient.logoutInFlight === request) ApiClient.logoutInFlight = null;
    };
    void request.then(clearInFlight, clearInFlight);
    return request;
  }

  private static async performLogout(): Promise<LogoutResult> {
    const token = typeof localStorage !== 'undefined' ? localStorage.getItem(ACCESS_TOKEN_KEY) : null;
    if (!token) {
      ApiClient.clearSession();
      return 'already-expired';
    }

    let response: Response;
    try {
      response = await fetch(`${API_BASE}/auth/admin/logout`, {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${token}`,
        },
      });
    } catch {
      throw new Error('Unable to reach the server.');
    }

    if (response.status === 401 || response.status === 403) {
      ApiClient.clearSession();
      return 'already-expired';
    }

    if (response.status === 200 || response.status === 204) {
      ApiClient.clearSession();
      return 'logged-out';
    }

    throw new Error(`The server could not confirm logout (HTTP ${response.status}).`);
  }

  // Assistant / Unified SmartLab Copilot
  static async getAssistantStatus() {
    return ApiClient.request<any>('/assistant/status');
  }

  static async listCopilotConversations(q = '', limit = 50): Promise<CopilotConversationSummary[]> {
    const query = new URLSearchParams();
    if (q.trim()) query.set('q', q.trim());
    if (limit !== 50) query.set('limit', String(limit));
    const suffix = query.toString() ? `?${query.toString()}` : '';
    return ApiClient.request<CopilotConversationSummary[]>(`/assistant/conversations${suffix}`);
  }

  static async createCopilotConversation(title?: string): Promise<CopilotConversationDetail> {
    return ApiClient.request<CopilotConversationDetail>(
      '/assistant/conversations',
      body('POST', title ? { title } : {}),
    );
  }

  static async getCopilotConversation(conversationId: string): Promise<CopilotConversationDetail> {
    return ApiClient.request<CopilotConversationDetail>(
      `/assistant/conversations/${segment(conversationId)}`,
    );
  }

  static async renameCopilotConversation(
    conversationId: string,
    title: string,
  ): Promise<CopilotConversationDetail> {
    return ApiClient.request<CopilotConversationDetail>(
      `/assistant/conversations/${segment(conversationId)}`,
      body('PATCH', { title }),
    );
  }

  static async deleteCopilotConversation(
    conversationId: string,
  ): Promise<{ deleted: boolean; conversation_id: string }> {
    return ApiClient.request<{ deleted: boolean; conversation_id: string }>(
      `/assistant/conversations/${segment(conversationId)}`,
      { method: 'DELETE' },
    );
  }

  static async sendCopilotTurn(input: {
    conversation_id?: string | null;
    message: string;
    page?: string;
  }): Promise<CopilotTurnResponse> {
    return ApiClient.request<CopilotTurnResponse>(
      '/assistant/chat',
      body('POST', {
        conversation_id: input.conversation_id || undefined,
        message: input.message,
        page: input.page || '/copilot',
        persist: true,
        unified: true,
      }),
    );
  }

  static async askAssistant(message: string) {
    return ApiClient.request<any>('/assistant/chat', {
      method: 'POST',
      body: JSON.stringify({ message }),
    });
  }

  static assistantChat(messages: { role: 'user' | 'assistant'; content: string }[], page: string) {
    return ApiClient.request<CopilotReply>('/assistant/chat', body('POST', { messages, page }));
  }

  // Devices & Monitoring
  static async getHealth(): Promise<{ status: string }> {
    const response = await fetch(`${API_ORIGIN}/health`);
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(
        errorMessage(error?.detail, `Health check failed with HTTP ${response.status}`),
        response.status,
      );
    }
    return response.json();
  }

  static async getDeviceState(deviceId: string) {
    return ApiClient.request<any>(`/devices/${segment(deviceId)}/state`);
  }

  static async getShutdownStatus(deviceId: string) {
    return ApiClient.request<any>(`/devices/${segment(deviceId)}/shutdown-status`);
  }

  static async cancelShutdown(deviceId: string, reason: string) {
    return ApiClient.request<any>(`/devices/${segment(deviceId)}/shutdown/cancel`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    });
  }

  static async getLabs(): Promise<Lab[]> {
    return ApiClient.request<Lab[]>('/labs');
  }

  static async getDevices(): Promise<DashboardDevice[]> {
    return ApiClient.request<DashboardDevice[]>('/devices');
  }

  static async getWorkstationEnrollments(): Promise<WorkstationEnrollment[]> {
    return ApiClient.request<WorkstationEnrollment[]>('/workstation-enrollments');
  }

  static async createWorkstation(payload: {
    device_id: string;
    device_name: string;
    hostname?: string | null;
    details?: string | null;
    lab_id: string;
  }): Promise<WorkstationEnrollmentIssue> {
    return ApiClient.request<WorkstationEnrollmentIssue>('/workstation-enrollments', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  static async updateWorkstation(deviceId: string, payload: WorkstationUpdate): Promise<Device> {
    return ApiClient.request<Device>(`/workstation-enrollments/${encodeURIComponent(deviceId)}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
  }

  // Live overview & Classroom controls
  static overview(signal: AbortSignal) {
    return ApiClient.request<Overview>('/admin/overview', { signal });
  }

  static overviewSocket() {
    const url = new URL(`${API_BASE}/admin/overview/ws`, window.location.href);
    url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
    return new WebSocket(url);
  }

  static getIntelligenceSummary() {
    return ApiClient.request<IntelligenceSummary>('/intelligence/summary', { method: 'POST' });
  }

  static getScheduledActivity(signal?: AbortSignal) {
    return ApiClient.request<ScheduledActivity>('/intelligence/scheduled-activity', { signal });
  }

  static users(signal: AbortSignal) {
    return ApiClient.request<Account[]>('/admin/users', { signal });
  }

  static createUser(data: { username: string; password: string; role: AccountRole }) {
    return ApiClient.request<Account>('/admin/users', body('POST', data));
  }

  static updateUser(id: string, data: Partial<Pick<Account, 'enabled' | 'role'>>) {
    return ApiClient.request<Account>(`/admin/users/${segment(id)}`, body('PATCH', data));
  }

  static setLabAssignment(id: string, lab: string, assigned: boolean) {
    return ApiClient.request<void>(`/admin/${segment(id)}/labs/${segment(lab)}`, {
      method: assigned ? 'POST' : 'DELETE',
    });
  }

  static notifications(signal: AbortSignal) {
    return ApiClient.request<Notification[]>('/admin/notifications', { signal });
  }

  static acknowledgeNotification(id: string) {
    return ApiClient.request<void>(`/admin/notifications/${segment(id)}/acknowledgement`, { method: 'PUT' });
  }

  static shutdownEvents(signal: AbortSignal) {
    return ApiClient.request<ShutdownEvent[]>('/admin/shutdown-events', { signal });
  }

  static auditEvents(query: string, offset: number, limit: number, signal: AbortSignal) {
    const params = new URLSearchParams({ q: query, offset: String(offset), limit: String(limit) });
    return ApiClient.request<AuditPage>(`/admin/audit-events?${params}`, { signal });
  }

  static schedules(lab: string, signal: AbortSignal) {
    return ApiClient.request<Schedule[]>(`/labs/${segment(lab)}/schedules`, { signal });
  }

  static saveSchedule(data: ScheduleInput, id?: string) {
    const path = id ? `/schedules/${segment(id)}` : `/labs/${segment(data.lab_id)}/schedules`;
    return ApiClient.request<Schedule>(path, body(id ? 'PUT' : 'POST', data));
  }

  static policies(signal: AbortSignal) {
    return ApiClient.request<Policy[]>('/policies', { signal });
  }

  static revisePolicy(id: string, data: PolicyInput) {
    return ApiClient.request<{ policy_id: string; version: number }>(`/policies/${segment(id)}`, body('PUT', data));
  }

  static securityEvents(
    filters: { kind?: string; severity?: string; device_id?: string; q?: string },
    offset: number,
    limit: number,
    signal: AbortSignal,
  ) {
    const params = new URLSearchParams({ offset: String(offset), limit: String(limit) });
    for (const [key, value] of Object.entries(filters)) if (value) params.set(key, value);
    return ApiClient.request<SecurityPage>(`/admin/security-events?${params}`, { signal });
  }

  static overrides(device: string, signal: AbortSignal) {
    return ApiClient.request<Override[]>(`/devices/${segment(device)}/overrides`, { signal });
  }

  static createOverride(device: string, data: { reason: string; expires_at: string }) {
    return ApiClient.request<Override>(`/devices/${segment(device)}/overrides`, body('POST', data));
  }

  static releaseOverride(id: string) {
    return ApiClient.request<void>(`/overrides/${segment(id)}`, { method: 'DELETE' });
  }

  static applications(device: string, signal: AbortSignal) {
    return ApiClient.request<ApplicationUsage[]>(`/devices/${segment(device)}/applications`, { signal });
  }

  static webActivity(device: string, signal: AbortSignal) {
    return ApiClient.request<WebActivity[]>(`/devices/${segment(device)}/web-activity`, { signal });
  }

  /* ---------- Classroom ---------- */

  static sendCommand(data: { kind: CommandKind; lab_id?: string; device_ids?: string[]; message?: string; ttl_minutes?: number }) {
    return ApiClient.request<{ batch_id: string; targets: number }>('/admin/commands', body('POST', data));
  }

  static commandBatches(signal: AbortSignal) {
    return ApiClient.request<CommandBatch[]>('/admin/commands', { signal });
  }

  static examStates(signal: AbortSignal) {
    return ApiClient.request<ExamState[]>('/admin/exam-mode', { signal });
  }

  static setExamMode(lab: string, data: { enabled: boolean; restricted_applications?: string[]; restricted_domains?: string[] }) {
    return ApiClient.request<ExamState>(`/admin/labs/${segment(lab)}/exam-mode`, body('POST', data));
  }

  static helpRequests(status: 'open' | 'all', signal: AbortSignal) {
    return ApiClient.request<HelpRequest[]>(`/admin/help-requests?status=${status}`, { signal });
  }

  static updateHelpRequest(id: string, step: 'acknowledge' | 'resolve') {
    return ApiClient.request<HelpRequest>(`/admin/help-requests/${segment(id)}/${step}`, { method: 'POST' });
  }

  static roster(schedule: string, signal: AbortSignal) {
    return ApiClient.request<RosterEntry[]>(`/schedules/${segment(schedule)}/roster`, { signal });
  }

  static saveRoster(schedule: string, entries: RosterEntry[]) {
    return ApiClient.request<RosterEntry[]>(`/schedules/${segment(schedule)}/roster`, body('PUT', { entries }));
  }

  static attendance(schedule: string, date: string, signal: AbortSignal) {
    const params = new URLSearchParams({ schedule_id: schedule, date });
    return ApiClient.request<AttendanceReport>(`/attendance?${params}`, { signal });
  }

  static async downloadAttendance(schedule: string, date: string) {
    const params = new URLSearchParams({ schedule_id: schedule, date });
    const rawToken = typeof localStorage !== 'undefined' ? localStorage.getItem(ACCESS_TOKEN_KEY) : null;
    if (rawToken && !ApiClient.hasValidSession()) {
      ApiClient.handleUnauthorized();
      throw new ApiError('Session expired', 401);
    }
    const token = ApiClient.getToken();
    const response = await fetch(`${API_BASE}/attendance.csv?${params}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      cache: 'no-store',
    });
    if (response.status === 401) {
      ApiClient.handleUnauthorized();
    }
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new ApiError(errorMessage(error?.detail, `HTTP ${response.status}`), response.status);
    }
    const url = URL.createObjectURL(await response.blob());
    const link = Object.assign(document.createElement('a'), { href: url, download: `attendance-${date}.csv` });
    link.click();
    URL.revokeObjectURL(url);
  }

  static vision(signal: AbortSignal) {
    return ApiClient.request<VisionOverview>('/admin/vision', { signal });
  }

  static setVision(lab: string, enabled: boolean) {
    return ApiClient.request<{ lab_id: string; vision_enabled: boolean }>(`/admin/labs/${segment(lab)}/vision`, body('POST', { enabled }));
  }

  static managedDevices(signal: AbortSignal) {
    return ApiClient.request<ManagedDevice[]>('/admin/devices', { signal });
  }

  static enrollDevice(data: { device_id: string; pc_number: string; device_name: string; lab_id: string }) {
    return ApiClient.request<IssuedCredential>('/admin/devices/enroll', body('POST', data));
  }

  static rotateCredential(device: string) {
    return ApiClient.request<IssuedCredential>(`/admin/devices/${segment(device)}/rotate-token`, { method: 'POST' });
  }

  static decommission(device: string) {
    return ApiClient.request<ManagedDevice>(`/admin/devices/${segment(device)}/decommission`, { method: 'POST' });
  }

  static decisions(device: string, signal: AbortSignal) {
    return ApiClient.request<DecisionEvent[]>(`/devices/${segment(device)}/decisions`, { signal });
  }

  static async decommissionWorkstation(deviceId: string): Promise<WorkstationDecommission> {
    return ApiClient.request<WorkstationDecommission>(`/workstation-enrollments/${encodeURIComponent(deviceId)}`, {
      method: 'DELETE',
    });
  }

  static async retryWorkstationEnrollment(deviceId: string): Promise<WorkstationEnrollmentIssue> {
    return ApiClient.request<WorkstationEnrollmentIssue>(
      `/workstation-enrollments/${encodeURIComponent(deviceId)}/retry`,
      { method: 'POST', body: JSON.stringify({}) },
    );
  }

  static async revokeWorkstationToken(deviceId: string): Promise<DeviceTokenActionResponse> {
    const response = await ApiClient.request<DeviceTokenActionResponse>(
      `/devices/${encodeURIComponent(deviceId)}/token/revoke`,
      { method: 'POST', body: JSON.stringify({}) },
    );
    return {
      device_id: response.device_id,
      status: response.status,
      enrolled: response.enrolled,
    };
  }

  static async getApplications(deviceId: string): Promise<ActivityApplication[]> {
    return ApiClient.request<ActivityApplication[]>(`/devices/${encodeURIComponent(deviceId)}/applications`);
  }

  static async getWebActivity(deviceId: string): Promise<WebActivity[]> {
    return ApiClient.request<WebActivity[]>(`/devices/${encodeURIComponent(deviceId)}/web-activity`);
  }

  static async getFileActivity(deviceId: string): Promise<FileActivity[]> {
    return ApiClient.request<FileActivity[]>(`/devices/${encodeURIComponent(deviceId)}/file-activity`);
  }

  static async getMonitoringWebActivity(
    params?: MonitoringWebQueryParams,
  ): Promise<WebActivityListResponse> {
    const query = new URLSearchParams();
    if (params?.lab_id) query.set('lab_id', params.lab_id);
    if (params?.device_id) query.set('device_id', params.device_id);
    if (params?.student) query.set('student', params.student);
    if (params?.browser) query.set('browser', params.browser);
    if (params?.domain) query.set('domain', params.domain);
    if (params?.classification) query.set('classification', params.classification);
    if (params?.status) query.set('status', params.status);
    if (params?.start_time) query.set('start_time', params.start_time);
    if (params?.end_time) query.set('end_time', params.end_time);
    if (params?.q) query.set('q', params.q);
    if (params?.limit != null) query.set('limit', String(params.limit));
    if (params?.offset != null) query.set('offset', String(params.offset));
    const qs = query.toString();
    return ApiClient.request<WebActivityListResponse>(`/monitoring/web-activity${qs ? `?${qs}` : ''}`);
  }

  static async getMonitoringFileActivity(
    params?: MonitoringFileQueryParams,
  ): Promise<FileActivityListResponse> {
    const query = new URLSearchParams();
    if (params?.lab_id) query.set('lab_id', params.lab_id);
    if (params?.device_id) query.set('device_id', params.device_id);
    if (params?.student) query.set('student', params.student);
    if (params?.operation) query.set('operation', params.operation);
    if (params?.file_extension) query.set('file_extension', params.file_extension);
    if (params?.start_time) query.set('start_time', params.start_time);
    if (params?.end_time) query.set('end_time', params.end_time);
    if (params?.q) query.set('q', params.q);
    if (params?.limit != null) query.set('limit', String(params.limit));
    if (params?.offset != null) query.set('offset', String(params.offset));
    const qs = query.toString();
    return ApiClient.request<FileActivityListResponse>(`/monitoring/file-activity${qs ? `?${qs}` : ''}`);
  }

  static async getMonitoringAnalytics(
    params?: MonitoringAnalyticsQueryParams,
  ): Promise<MonitoringAnalyticsResponse> {
    const query = new URLSearchParams();
    if (params?.lab_id) query.set('lab_id', params.lab_id);
    if (params?.device_id) query.set('device_id', params.device_id);
    if (params?.browser) query.set('browser', params.browser);
    if (params?.classification) query.set('classification', params.classification);
    if (params?.start_time) query.set('start_time', params.start_time);
    if (params?.end_time) query.set('end_time', params.end_time);
    const qs = query.toString();
    return ApiClient.request<MonitoringAnalyticsResponse>(`/monitoring/analytics${qs ? `?${qs}` : ''}`);
  }

  static async getMonitoringPolicyDisclosure(labId?: string): Promise<PolicyDisclosureSummary> {
    const query = labId ? `?lab_id=${encodeURIComponent(labId)}` : '';
    return ApiClient.request<PolicyDisclosureSummary>(`/monitoring/policy-disclosure${query}`);
  }

  // Schedules
  static async getSchedules(labId: string): Promise<LabSchedule[]> {
    return ApiClient.request<LabSchedule[]>(`/labs/${encodeURIComponent(labId)}/schedules`);
  }

  static async getScheduleTeachers(labId?: string): Promise<ScheduleTeacher[]> {
    const query = labId ? `?lab_id=${encodeURIComponent(labId)}` : '';
    return ApiClient.request<ScheduleTeacher[]>(`/schedules/teachers${query}`);
  }

  static async createSchedule(labId: string, payload: LabScheduleCreate): Promise<LabSchedule> {
    return ApiClient.request<LabSchedule>(`/labs/${encodeURIComponent(labId)}/schedules`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  static async updateSchedule(scheduleId: string, payload: LabScheduleCreate): Promise<LabSchedule> {
    return ApiClient.request<LabSchedule>(`/schedules/${encodeURIComponent(scheduleId)}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
  }

  static async deleteSchedule(scheduleId: string): Promise<void> {
    await ApiClient.request<unknown>(`/schedules/${encodeURIComponent(scheduleId)}`, {
      method: 'DELETE',
    });
  }

  // Monitoring Policies
  static async getPolicies(params?: {
    lab_id?: string;
    enabled?: boolean;
    active_only?: boolean;
    limit?: number;
    offset?: number;
  }): Promise<MonitoringPolicy[]> {
    const query = new URLSearchParams();
    if (params?.lab_id) query.set('lab_id', params.lab_id);
    if (params?.enabled != null) query.set('enabled', String(params.enabled));
    if (params?.active_only) query.set('active_only', 'true');
    if (params?.limit != null) query.set('limit', String(params.limit));
    if (params?.offset != null) query.set('offset', String(params.offset));
    const qs = query.toString();
    return ApiClient.request<MonitoringPolicy[]>(`/policies${qs ? `?${qs}` : ''}`);
  }

  static async getPolicy(policyId: string): Promise<MonitoringPolicy> {
    return ApiClient.request<MonitoringPolicy>(`/policies/${encodeURIComponent(policyId)}`);
  }

  static async getLabEffectivePolicy(labId: string): Promise<MonitoringPolicy | null> {
    return ApiClient.request<MonitoringPolicy | null>(
      `/labs/${encodeURIComponent(labId)}/effective-policy`,
    );
  }

  static async createPolicy(payload: MonitoringPolicyCreate | PolicyInput): Promise<PolicyMutationResponse> {
    return ApiClient.request<PolicyMutationResponse>('/policies', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  static async updatePolicy(
    policyId: string,
    payload: MonitoringPolicyCreate,
  ): Promise<PolicyMutationResponse> {
    return ApiClient.request<PolicyMutationResponse>(`/policies/${encodeURIComponent(policyId)}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
  }

  static async updatePolicyStatus(
    policyId: string,
    enabled: boolean,
  ): Promise<PolicyStatusUpdateResponse> {
    return ApiClient.request<PolicyStatusUpdateResponse>(
      `/policies/${encodeURIComponent(policyId)}/status`,
      {
        method: 'PATCH',
        body: JSON.stringify({ enabled }),
      },
    );
  }

  static async archivePolicy(policyId: string): Promise<PolicyArchiveResponse> {
    return ApiClient.request<PolicyArchiveResponse>(`/policies/${encodeURIComponent(policyId)}`, {
      method: 'DELETE',
    });
  }

  // Statistics & Audit Logs
  static async getDashboardStats(): Promise<DashboardStats> {
    return ApiClient.request<DashboardStats>('/dashboard/stats');
  }

  static async getAuditLogs(params?: {
    limit?: number;
    offset?: number;
    lab_id?: string;
    resource_type?: string;
  }): Promise<AuditLogItem[]> {
    const query = new URLSearchParams();
    if (params?.limit != null) query.set('limit', String(params.limit));
    if (params?.offset != null) query.set('offset', String(params.offset));
    if (params?.lab_id) query.set('lab_id', params.lab_id);
    if (params?.resource_type) query.set('resource_type', params.resource_type);
    const qs = query.toString();
    return ApiClient.request<AuditLogItem[]>(`/audit-logs${qs ? `?${qs}` : ''}`);
  }

  // Energy Analytics
  static async getEnergyAnalytics(params?: {
    time_range?: string;
    start_time?: string;
    end_time?: string;
    lab_id?: string;
    device_id?: string;
    granularity?: string;
    idle_wattage?: number;
    standby_wattage?: number;
    tariff_per_kwh?: number;
    currency?: string;
    co2_factor?: number;
  }): Promise<EnergyAnalyticsResponse> {
    const query = new URLSearchParams();
    if (params?.time_range) query.set('time_range', params.time_range);
    if (params?.start_time) query.set('start_time', params.start_time);
    if (params?.end_time) query.set('end_time', params.end_time);
    if (params?.lab_id) query.set('lab_id', params.lab_id);
    if (params?.device_id) query.set('device_id', params.device_id);
    if (params?.granularity) query.set('granularity', params.granularity);
    if (params?.idle_wattage != null) query.set('idle_wattage', String(params.idle_wattage));
    if (params?.standby_wattage != null) query.set('standby_wattage', String(params.standby_wattage));
    if (params?.tariff_per_kwh != null) query.set('tariff_per_kwh', String(params.tariff_per_kwh));
    if (params?.currency) query.set('currency', params.currency);
    if (params?.co2_factor != null) query.set('co2_factor', String(params.co2_factor));
    const qs = query.toString();
    return ApiClient.request<EnergyAnalyticsResponse>(`/analytics/energy${qs ? `?${qs}` : ''}`);
  }

  static async estimateEnergy(payload: EnergyEstimationRequest): Promise<EnergyEstimationResponse> {
    return ApiClient.request<EnergyEstimationResponse>('/analytics/energy/admin-estimate', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  // Presence Diagnostics (Phase 3)
  static async getPresenceDiagnostics(deviceId?: string): Promise<PresenceDiagnosticsResponse> {
    const qs = deviceId ? `?device_id=${encodeURIComponent(deviceId)}` : '';
    return ApiClient.request<PresenceDiagnosticsResponse>(`/diagnostics/presence${qs}`);
  }

  // Real-Time Alerts (Phase 2 & 3)
  static async getAlerts(params?: {
    severity?: string;
    status?: string;
    lab_id?: string;
    device_id?: string;
    category?: string;
    search?: string;
    limit?: number;
    offset?: number;
  }): Promise<AlertsListResponse> {
    const query = new URLSearchParams();
    if (params?.severity && params.severity !== 'All Severity') query.set('severity', params.severity);
    if (params?.status && params.status !== 'All Status') query.set('status', params.status);
    if (params?.lab_id && params.lab_id !== 'All Laboratories') query.set('lab_id', params.lab_id);
    if (params?.device_id) query.set('device_id', params.device_id);
    if (params?.category && params.category !== 'All') query.set('category', params.category);
    if (params?.search) query.set('search', params.search);
    if (params?.limit != null) query.set('limit', String(params.limit));
    if (params?.offset != null) query.set('offset', String(params.offset));

    const qs = query.toString();
    return ApiClient.request<AlertsListResponse>(`/alerts${qs ? `?${qs}` : ''}`);
  }

  static async acknowledgeAlert(alertId: string): Promise<Alert> {
    return ApiClient.request<Alert>(`/alerts/${encodeURIComponent(alertId)}/acknowledge`, {
      method: 'POST',
    });
  }

  static async resolveAlert(alertId: string): Promise<Alert> {
    return ApiClient.request<Alert>(`/alerts/${encodeURIComponent(alertId)}/resolve`, {
      method: 'POST',
    });
  }

  // Workstation Overrides (Phase 5)
  static async getDeviceOverrides(
    deviceId: string,
    params?: { limit?: number; offset?: number },
  ): Promise<WorkstationOverride[]> {
    const query = new URLSearchParams();
    if (params?.limit != null) query.set('limit', String(params.limit));
    if (params?.offset != null) query.set('offset', String(params.offset));
    const qs = query.toString();
    return ApiClient.request<WorkstationOverride[]>(
      `/devices/${encodeURIComponent(deviceId)}/overrides${qs ? `?${qs}` : ''}`,
    );
  }

  static async createDeviceOverride(
    deviceId: string,
    payload: WorkstationOverrideCreate,
  ): Promise<WorkstationOverride> {
    return ApiClient.request<WorkstationOverride>(
      `/devices/${encodeURIComponent(deviceId)}/overrides`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
    );
  }

  static async cancelOverride(overrideId: string): Promise<OverrideCancelResponse> {
    return ApiClient.request<OverrideCancelResponse>(
      `/overrides/${encodeURIComponent(overrideId)}`,
      {
        method: 'DELETE',
      },
    );
  }

  static async extendOverride(
    overrideId: string,
    payload: WorkstationOverrideExtend,
  ): Promise<WorkstationOverride> {
    return ApiClient.request<WorkstationOverride>(
      `/overrides/${encodeURIComponent(overrideId)}/extend`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
    );
  }

  // Operational Reports
  static async getReports(params?: ReportQueryParams): Promise<ReportResponse> {
    const query = new URLSearchParams();
    if (params?.category) query.set('category', params.category);
    if (params?.time_range) query.set('time_range', params.time_range);
    if (params?.start_time) query.set('start_time', params.start_time);
    if (params?.end_time) query.set('end_time', params.end_time);
    if (params?.lab_id) query.set('lab_id', params.lab_id);
    if (params?.device_id) query.set('device_id', params.device_id);
    if (params?.granularity) query.set('granularity', params.granularity);
    if (params?.status_filter && params.status_filter !== 'ALL') {
      query.set('status_filter', params.status_filter);
    }
    if (params?.severity_filter && params.severity_filter !== 'ALL') {
      query.set('severity_filter', params.severity_filter);
    }
    if (params?.search?.trim()) query.set('search', params.search.trim());
    const qs = query.toString();
    return ApiClient.request<ReportResponse>(`/analytics/reports${qs ? `?${qs}` : ''}`);
  }

  // Restricted Application Policies & Security Events
  static async getRestrictedApplications(params?: {
    lab_id?: string;
    limit?: number;
    offset?: number;
  }): Promise<RestrictedApplicationListResponse> {
    const query = new URLSearchParams();
    if (params?.lab_id) query.set('lab_id', params.lab_id);
    if (params?.limit != null) query.set('limit', String(params.limit));
    if (params?.offset != null) query.set('offset', String(params.offset));
    const qs = query.toString();
    return ApiClient.request<RestrictedApplicationListResponse>(
      `/security/restricted-applications${qs ? `?${qs}` : ''}`,
    );
  }

  static async getRestrictedApplication(policyId: string): Promise<RestrictedApplication> {
    return ApiClient.request<RestrictedApplication>(
      `/security/restricted-applications/${encodeURIComponent(policyId)}`,
    );
  }

  static async createRestrictedApplication(
    payload: RestrictedApplicationCreate,
  ): Promise<RestrictedApplication> {
    return ApiClient.request<RestrictedApplication>('/security/restricted-applications', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  static async updateRestrictedApplication(
    policyId: string,
    payload: RestrictedApplicationUpdate,
  ): Promise<RestrictedApplication> {
    return ApiClient.request<RestrictedApplication>(
      `/security/restricted-applications/${encodeURIComponent(policyId)}`,
      {
        method: 'PATCH',
        body: JSON.stringify(payload),
      },
    );
  }

  static async deleteRestrictedApplication(
    policyId: string,
  ): Promise<RestrictedApplicationDeleteResponse> {
    return ApiClient.request<RestrictedApplicationDeleteResponse>(
      `/security/restricted-applications/${encodeURIComponent(policyId)}`,
      {
        method: 'DELETE',
      },
    );
  }

  static async getSecurityEvents(
    params?: SecurityEventQueryParams,
  ): Promise<SecurityEventListResponse> {
    const query = new URLSearchParams();
    if (params?.lab_id) query.set('lab_id', params.lab_id);
    if (params?.device_id) query.set('device_id', params.device_id);
    if (params?.event_type) query.set('event_type', params.event_type);
    if (params?.start_time) query.set('start_time', params.start_time);
    if (params?.end_time) query.set('end_time', params.end_time);
    if (params?.limit != null) query.set('limit', String(params.limit));
    if (params?.offset != null) query.set('offset', String(params.offset));
    const qs = query.toString();
    return ApiClient.request<SecurityEventListResponse>(`/security/events${qs ? `?${qs}` : ''}`);
  }

  // Authoritative Practical & Lab Activity Reports
  static async getActivityReports(
    params?: ActivityReportQueryParams,
  ): Promise<ActivityReportResponse> {
    const query = new URLSearchParams();
    if (params?.lab_id) query.set('lab_id', params.lab_id);
    if (params?.device_id) query.set('device_id', params.device_id);
    if (params?.schedule_id) query.set('schedule_id', params.schedule_id);
    if (params?.subject_ref) query.set('subject_ref', params.subject_ref);
    if (params?.batch_ref) query.set('batch_ref', params.batch_ref);
    if (params?.event_type) query.set('event_type', params.event_type);
    if (params?.start_time) query.set('start_time', params.start_time);
    if (params?.end_time) query.set('end_time', params.end_time);
    if (params?.scheduled !== undefined) query.set('scheduled', String(params.scheduled));
    if (params?.limit != null) query.set('limit', String(params.limit));
    if (params?.offset != null) query.set('offset', String(params.offset));
    const qs = query.toString();
    return ApiClient.request<ActivityReportResponse>(`/activity/reports${qs ? `?${qs}` : ''}`);
  }

  // Workstation Maintenance Management
  static async getMaintenanceRecords(params?: {
    lab_id?: string;
    device_id?: string;
    resolution_status?: string;
    limit?: number;
    offset?: number;
  }): Promise<MaintenanceRecord[]> {
    const query = new URLSearchParams();
    if (params?.lab_id) query.set('lab_id', params.lab_id);
    if (params?.device_id) query.set('device_id', params.device_id);
    if (params?.resolution_status) query.set('resolution_status', params.resolution_status);
    if (params?.limit != null) query.set('limit', String(params.limit));
    if (params?.offset != null) query.set('offset', String(params.offset));
    const qs = query.toString();
    return ApiClient.request<MaintenanceRecord[]>(`/maintenance${qs ? `?${qs}` : ''}`);
  }

  static async getDeviceMaintenanceHistory(
    deviceId: string,
    params?: { limit?: number; offset?: number },
  ): Promise<MaintenanceRecord[]> {
    const query = new URLSearchParams();
    if (params?.limit != null) query.set('limit', String(params.limit));
    if (params?.offset != null) query.set('offset', String(params.offset));
    const qs = query.toString();
    return ApiClient.request<MaintenanceRecord[]>(
      `/devices/${encodeURIComponent(deviceId)}/maintenance${qs ? `?${qs}` : ''}`,
    );
  }

  static async getLatestMaintenance(deviceId: string): Promise<MaintenanceRecord | null> {
    return ApiClient.request<MaintenanceRecord | null>(
      `/devices/${encodeURIComponent(deviceId)}/maintenance/latest`,
    );
  }

  static async createMaintenanceRecord(
    deviceId: string,
    payload: MaintenanceRecordCreate,
  ): Promise<MaintenanceRecord> {
    return ApiClient.request<MaintenanceRecord>(
      `/devices/${encodeURIComponent(deviceId)}/maintenance`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
    );
  }

  static async updateMaintenanceRecord(
    recordId: string,
    payload: MaintenanceRecordUpdate,
  ): Promise<MaintenanceRecord> {
    return ApiClient.request<MaintenanceRecord>(
      `/maintenance/${encodeURIComponent(recordId)}`,
      {
        method: 'PATCH',
        body: JSON.stringify(payload),
      },
    );
  }
}

