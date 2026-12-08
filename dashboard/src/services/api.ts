import type { ApplicationUsage, DecisionEvent, ShutdownEvent, WebActivity } from '../types/models';
import type {
  Account, AccountRole, AttendanceReport, AuditPage, BrowserSession, CommandBatch, CommandKind, ExamState, HelpRequest,
  IssuedCredential, ManagedDevice, Notification, Overview, Override, Policy, PolicyInput, RosterEntry, Schedule,
  ScheduleInput, SecurityPage, VisionOverview,
} from '../types/live';

const API_BASE = '/api/v1';
const TOKEN_KEY = 'access_token';
const SESSION_EVENT = 'smartlab-session';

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

export type CopilotAction = {
  type: 'navigate' | 'create_override' | 'cancel_shutdown';
  label: string;
  path?: string | null;
  device_id?: string | null;
  minutes?: number | null;
  reason?: string | null;
};

export type CopilotReply = { reply: string; actions: CopilotAction[]; source: 'gemini' | 'built-in' };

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
  if (Array.isArray(detail)) return detail.map(item => item?.msg).filter(Boolean).join(' ') || fallback;
  return fallback;
}

export class ApiClient {
  static getToken() {
    return localStorage.getItem(TOKEN_KEY);
  }

  static subscribe(callback: () => void) {
    window.addEventListener(SESSION_EVENT, callback);
    window.addEventListener('storage', callback);
    return () => {
      window.removeEventListener(SESSION_EVENT, callback);
      window.removeEventListener('storage', callback);
    };
  }

  static expireToken(expectedToken: string) {
    if (ApiClient.getToken() !== expectedToken) return;
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem('role');
    window.dispatchEvent(new Event(SESSION_EVENT));
  }

  private static async request<T>(path: string, options: RequestInit = {}, authenticated = true): Promise<T> {
    const token = authenticated ? ApiClient.getToken() : null;
    const headers = new Headers(options.headers);
    if (token) headers.set('Authorization', `Bearer ${token}`);
    if (options.body) headers.set('Content-Type', 'application/json');

    const response = await fetch(`${API_BASE}${path}`, { ...options, headers, cache: 'no-store' });
    if (!response.ok) {
      if (response.status === 401 && token) ApiClient.expireToken(token);
      const error = await response.json().catch(() => ({}));
      throw new ApiError(errorMessage(error?.detail, `HTTP ${response.status}`), response.status);
    }
    if (response.status === 204) return undefined as T;
    return response.json();
  }

  static async login(credentials: { username: string; password: string }) {
    const response = await ApiClient.request<{ access_token: string }>(
      '/auth/browser/login', body('POST', credentials), false,
    );
    if (!response.access_token) throw new Error('The server did not issue a browser session.');
    localStorage.setItem(TOKEN_KEY, response.access_token);
    localStorage.removeItem('role');
    window.dispatchEvent(new Event(SESSION_EVENT));
  }

  static session(signal: AbortSignal) {
    return ApiClient.request<BrowserSession>('/auth/admin/session', { signal });
  }

  static async logout() {
    const token = ApiClient.getToken();
    if (!token) return;
    try {
      await ApiClient.request('/auth/admin/logout', { method: 'POST', signal: AbortSignal.timeout(5000) });
    } finally {
      ApiClient.expireToken(token);
    }
  }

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

  static getScheduledActivity(signal: AbortSignal) {
    return ApiClient.request<ScheduledActivity>('/intelligence/scheduled-activity', { signal });
  }

  static assistantChat(messages: { role: 'user' | 'assistant'; content: string }[], page: string) {
    return ApiClient.request<CopilotReply>('/assistant/chat', body('POST', { messages, page }));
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

  static cancelShutdown(deviceId: string, reason: string) {
    return ApiClient.request<void>(`/devices/${segment(deviceId)}/shutdown/cancel`, body('POST', { reason }));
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

  static deleteSchedule(id: string) {
    return ApiClient.request<void>(`/schedules/${segment(id)}`, { method: 'DELETE' });
  }

  static policies(signal: AbortSignal) {
    return ApiClient.request<Policy[]>('/policies', { signal });
  }

  static createPolicy(data: PolicyInput) {
    return ApiClient.request<{ policy_id: string; version: number }>('/policies', body('POST', data));
  }

  static revisePolicy(id: string, data: PolicyInput) {
    return ApiClient.request<{ policy_id: string; version: number }>(`/policies/${segment(id)}`, body('PUT', data));
  }

  static securityEvents(filters: { kind?: string; severity?: string; device_id?: string; q?: string }, offset: number, limit: number, signal: AbortSignal) {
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
    const token = ApiClient.getToken();
    const response = await fetch(`${API_BASE}/attendance.csv?${params}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {}, cache: 'no-store',
    });
    if (!response.ok) throw new ApiError(`HTTP ${response.status}`, response.status);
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
}
