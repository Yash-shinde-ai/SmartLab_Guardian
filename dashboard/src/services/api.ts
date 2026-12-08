import type {
  ActivityApplication,
  ActivityReportQueryParams,
  ActivityReportResponse,
  AuditLogItem,
  DashboardDevice,
  DashboardStats,
  Device,
  EnergyAnalyticsResponse,
  EnergyEstimationRequest,
  EnergyEstimationResponse,
  FileActivity,
  Lab,
  WorkstationEnrollment,
  WorkstationEnrollmentIssue,
  WorkstationUpdate,
  WorkstationDecommission,
  DeviceTokenActionResponse,
  LabSchedule,
  LabScheduleCreate,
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
  WebActivity,
  WorkstationOverride,
  WorkstationOverrideCreate,
  WorkstationOverrideExtend,
} from '../types/models';

const API_ORIGIN = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/+$/, '');
const API_BASE = `${API_ORIGIN}/api/v1`;
const ACCESS_TOKEN_KEY = 'access_token';
const ROLE_KEY = 'role';
const ADMIN_ID_KEY = 'admin_id';
const EXPIRES_AT_KEY = 'expires_at';
const DASHBOARD_DEVICE_ID_KEY = 'dashboard_device_id';
const DEFAULT_DASHBOARD_IDENTITY = 'WEB_DASHBOARD';
export const ADMIN_SESSION_EXPIRED_EVENT = 'smartlab:admin-session-expired';

type LogoutResult = 'logged-out' | 'already-expired';

export class ApiClient {
  private static logoutInFlight: Promise<LogoutResult> | null = null;

  static clearSession(): void {
    if (typeof localStorage === 'undefined') return;
    localStorage.removeItem(ACCESS_TOKEN_KEY);
    localStorage.removeItem(ROLE_KEY);
    localStorage.removeItem(ADMIN_ID_KEY);
    localStorage.removeItem(EXPIRES_AT_KEY);
  }

  static hasValidSession(): boolean {
    if (typeof localStorage === 'undefined') return false;
    const token = localStorage.getItem(ACCESS_TOKEN_KEY);
    if (!token) return false;
    const expiresAt = localStorage.getItem(EXPIRES_AT_KEY);
    if (expiresAt) {
      const expiresMs = Date.parse(expiresAt);
      if (!Number.isFinite(expiresMs) || expiresMs <= Date.now()) {
        this.clearSession();
        return false;
      }
    }
    return true;
  }

  static getToken(): string | null {
    return this.hasValidSession() ? localStorage.getItem(ACCESS_TOKEN_KEY) : null;
  }

  static getCurrentRole(): string | null {
    return typeof localStorage === 'undefined' ? null : localStorage.getItem(ROLE_KEY);
  }

  static getAdminId(): string | null {
    return typeof localStorage === 'undefined' ? null : localStorage.getItem(ADMIN_ID_KEY);
  }

  private static handleUnauthorized(): void {
    this.clearSession();
    if (typeof window !== 'undefined') {
      window.dispatchEvent(new Event(ADMIN_SESSION_EXPIRED_EVENT));
    }
  }

  static expireSession(): void {
    this.handleUnauthorized();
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

  private static async request<T>(path: string, options: RequestInit = {}): Promise<T> {
    const isAuthAttemptOrLogin =
      path.startsWith('/auth/admin/login') ||
      path.startsWith('/admin/access-attempt') ||
      path.startsWith('/auth/admin/logout');

    const rawToken = typeof localStorage !== 'undefined' ? localStorage.getItem(ACCESS_TOKEN_KEY) : null;
    if (rawToken && !isAuthAttemptOrLogin && !this.hasValidSession()) {
      this.handleUnauthorized();
      throw new Error('Session expired');
    }

    const token = this.getToken();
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
    });

    if (response.status === 401 && !path.startsWith('/auth/admin/login')) {
      this.handleUnauthorized();
    }

    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new Error(error.detail || `HTTP Error ${response.status}`);
    }

    if (response.status === 204) return {} as T;

    return response.json();
  }

  // Auth
  static async login(payload: { username: string; password: string; device_id?: string }) {
    const event_id = this.createEventId();
    const device_id = this.resolveLoginDeviceId(payload?.device_id);

    await this.request<any>('/admin/access-attempt', {
      method: 'POST',
      body: JSON.stringify({
        event_id,
        device_id,
      }),
    });

    const res = await this.request<any>('/auth/admin/login', {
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
      if (res.expires_at) localStorage.setItem(EXPIRES_AT_KEY, res.expires_at);
    }
    return res;
  }

  static logout(): Promise<LogoutResult> {
    if (this.logoutInFlight) return this.logoutInFlight;

    const request = this.performLogout();
    this.logoutInFlight = request;
    const clearInFlight = () => {
      if (this.logoutInFlight === request) this.logoutInFlight = null;
    };
    void request.then(clearInFlight, clearInFlight);
    return request;
  }

  private static async performLogout(): Promise<LogoutResult> {
    const token = typeof localStorage !== 'undefined' ? localStorage.getItem(ACCESS_TOKEN_KEY) : null;
    if (!token) {
      this.clearSession();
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
      this.clearSession();
      return 'already-expired';
    }

    if (response.status === 200 || response.status === 204) {
      this.clearSession();
      return 'logged-out';
    }

    throw new Error(`The server could not confirm logout (HTTP ${response.status}).`);
  }

  // Assistant / RAG
  static async getAssistantStatus() {
    return this.request<any>('/assistant/status');
  }

  static async askAssistant(message: string) {
    return this.request<any>('/assistant/chat', {
      method: 'POST',
      body: JSON.stringify({ message }),
    });
  }

  // Devices & Monitoring
  static async getHealth(): Promise<{ status: string }> {
    const response = await fetch(`${API_ORIGIN}/health`);
    if (!response.ok) {
      throw new Error(`Health check failed with HTTP ${response.status}`);
    }
    return response.json();
  }

  static async getDeviceState(deviceId: string) {
    return this.request<any>(`/devices/${deviceId}/state`);
  }

  static async getShutdownStatus(deviceId: string) {
    return this.request<any>(`/devices/${deviceId}/shutdown-status`);
  }

  static async cancelShutdown(deviceId: string, reason: string) {
    return this.request<any>(`/devices/${deviceId}/shutdown/cancel`, {
      method: 'POST',
      body: JSON.stringify({ reason })
    });
  }

  // Dashboard Overviews (Gaps in backend, returning mocks or failing gracefully)
  static async getLabs(): Promise<Lab[]> {
    return this.request<Lab[]>('/labs');
  }

  static async getDevices(): Promise<DashboardDevice[]> {
    return this.request<DashboardDevice[]>('/devices');
  }

  static async getWorkstationEnrollments(): Promise<WorkstationEnrollment[]> {
    return this.request<WorkstationEnrollment[]>('/workstation-enrollments');
  }

  static async createWorkstation(payload: {
    device_id: string;
    device_name: string;
    hostname?: string | null;
    details?: string | null;
    lab_id: string;
  }): Promise<WorkstationEnrollmentIssue> {
    return this.request<WorkstationEnrollmentIssue>('/workstation-enrollments', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  static async updateWorkstation(deviceId: string, payload: WorkstationUpdate): Promise<Device> {
    return this.request<Device>(`/workstation-enrollments/${encodeURIComponent(deviceId)}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
  }

  static async decommissionWorkstation(deviceId: string): Promise<WorkstationDecommission> {
    return this.request<WorkstationDecommission>(`/workstation-enrollments/${encodeURIComponent(deviceId)}`, {
      method: 'DELETE',
    });
  }

  static async retryWorkstationEnrollment(deviceId: string): Promise<WorkstationEnrollmentIssue> {
    return this.request<WorkstationEnrollmentIssue>(
      `/workstation-enrollments/${encodeURIComponent(deviceId)}/retry`,
      { method: 'POST', body: JSON.stringify({}) },
    );
  }

  static async revokeWorkstationToken(deviceId: string): Promise<DeviceTokenActionResponse> {
    const response = await this.request<DeviceTokenActionResponse>(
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
    return this.request<ActivityApplication[]>(`/devices/${encodeURIComponent(deviceId)}/applications`);
  }

  static async getWebActivity(deviceId: string): Promise<WebActivity[]> {
    return this.request<WebActivity[]>(`/devices/${encodeURIComponent(deviceId)}/web-activity`);
  }

  static async getFileActivity(deviceId: string): Promise<FileActivity[]> {
    return this.request<FileActivity[]>(`/devices/${encodeURIComponent(deviceId)}/file-activity`);
  }

  // Schedules
  static async getSchedules(labId: string): Promise<LabSchedule[]> {
    return this.request<LabSchedule[]>(`/labs/${encodeURIComponent(labId)}/schedules`);
  }

  static async createSchedule(labId: string, payload: LabScheduleCreate): Promise<LabSchedule> {
    return this.request<LabSchedule>(`/labs/${encodeURIComponent(labId)}/schedules`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  static async updateSchedule(scheduleId: string, payload: LabScheduleCreate): Promise<LabSchedule> {
    return this.request<LabSchedule>(`/schedules/${encodeURIComponent(scheduleId)}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
  }

  static async deleteSchedule(scheduleId: string): Promise<void> {
    await this.request<unknown>(`/schedules/${encodeURIComponent(scheduleId)}`, {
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
    return this.request<MonitoringPolicy[]>(`/policies${qs ? `?${qs}` : ''}`);
  }

  static async getPolicy(policyId: string): Promise<MonitoringPolicy> {
    return this.request<MonitoringPolicy>(`/policies/${encodeURIComponent(policyId)}`);
  }

  static async getLabEffectivePolicy(labId: string): Promise<MonitoringPolicy | null> {
    return this.request<MonitoringPolicy | null>(
      `/labs/${encodeURIComponent(labId)}/effective-policy`,
    );
  }

  static async createPolicy(payload: MonitoringPolicyCreate): Promise<PolicyMutationResponse> {
    return this.request<PolicyMutationResponse>('/policies', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  static async updatePolicy(
    policyId: string,
    payload: MonitoringPolicyCreate,
  ): Promise<PolicyMutationResponse> {
    return this.request<PolicyMutationResponse>(`/policies/${encodeURIComponent(policyId)}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
  }

  static async updatePolicyStatus(
    policyId: string,
    enabled: boolean,
  ): Promise<PolicyStatusUpdateResponse> {
    return this.request<PolicyStatusUpdateResponse>(
      `/policies/${encodeURIComponent(policyId)}/status`,
      {
        method: 'PATCH',
        body: JSON.stringify({ enabled }),
      },
    );
  }

  static async archivePolicy(policyId: string): Promise<PolicyArchiveResponse> {
    return this.request<PolicyArchiveResponse>(`/policies/${encodeURIComponent(policyId)}`, {
      method: 'DELETE',
    });
  }

  // Statistics & Audit Logs
  static async getDashboardStats(): Promise<DashboardStats> {
    return this.request<DashboardStats>('/dashboard/stats');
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
    return this.request<AuditLogItem[]>(`/audit-logs${qs ? `?${qs}` : ''}`);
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
    const qs = query.toString();
    return this.request<EnergyAnalyticsResponse>(`/analytics/energy${qs ? `?${qs}` : ''}`);
  }

  static async estimateEnergy(payload: EnergyEstimationRequest): Promise<EnergyEstimationResponse> {
    return this.request<EnergyEstimationResponse>('/analytics/energy/admin-estimate', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  // Presence Diagnostics (Phase 3)
  static async getPresenceDiagnostics(deviceId?: string): Promise<PresenceDiagnosticsResponse> {
    const qs = deviceId ? `?device_id=${encodeURIComponent(deviceId)}` : '';
    return this.request<PresenceDiagnosticsResponse>(`/diagnostics/presence${qs}`);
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
    return this.request<AlertsListResponse>(`/alerts${qs ? `?${qs}` : ''}`);
  }

  static async acknowledgeAlert(alertId: string): Promise<Alert> {
    return this.request<Alert>(`/alerts/${encodeURIComponent(alertId)}/acknowledge`, {
      method: 'POST',
    });
  }

  static async resolveAlert(alertId: string): Promise<Alert> {
    return this.request<Alert>(`/alerts/${encodeURIComponent(alertId)}/resolve`, {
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
    return this.request<WorkstationOverride[]>(
      `/devices/${encodeURIComponent(deviceId)}/overrides${qs ? `?${qs}` : ''}`,
    );
  }

  static async createDeviceOverride(
    deviceId: string,
    payload: WorkstationOverrideCreate,
  ): Promise<WorkstationOverride> {
    return this.request<WorkstationOverride>(
      `/devices/${encodeURIComponent(deviceId)}/overrides`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
    );
  }

  static async cancelOverride(overrideId: string): Promise<OverrideCancelResponse> {
    return this.request<OverrideCancelResponse>(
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
    return this.request<WorkstationOverride>(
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
    return this.request<ReportResponse>(`/analytics/reports${qs ? `?${qs}` : ''}`);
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
    return this.request<RestrictedApplicationListResponse>(
      `/security/restricted-applications${qs ? `?${qs}` : ''}`,
    );
  }

  static async getRestrictedApplication(policyId: string): Promise<RestrictedApplication> {
    return this.request<RestrictedApplication>(
      `/security/restricted-applications/${encodeURIComponent(policyId)}`,
    );
  }

  static async createRestrictedApplication(
    payload: RestrictedApplicationCreate,
  ): Promise<RestrictedApplication> {
    return this.request<RestrictedApplication>('/security/restricted-applications', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  static async updateRestrictedApplication(
    policyId: string,
    payload: RestrictedApplicationUpdate,
  ): Promise<RestrictedApplication> {
    return this.request<RestrictedApplication>(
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
    return this.request<RestrictedApplicationDeleteResponse>(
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
    if (params?.schedule_id) query.set('schedule_id', params.schedule_id);
    if (params?.subject_id) query.set('subject_id', params.subject_id);
    if (params?.batch_id) query.set('batch_id', params.batch_id);
    if (params?.monitoring_mode) query.set('monitoring_mode', params.monitoring_mode);
    if (params?.start_time) query.set('start_time', params.start_time);
    if (params?.end_time) query.set('end_time', params.end_time);
    if (params?.limit != null) query.set('limit', String(params.limit));
    if (params?.offset != null) query.set('offset', String(params.offset));
    const qs = query.toString();
    return this.request<SecurityEventListResponse>(`/security/events${qs ? `?${qs}` : ''}`);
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
    return this.request<ActivityReportResponse>(`/activity/reports${qs ? `?${qs}` : ''}`);
  }
}

