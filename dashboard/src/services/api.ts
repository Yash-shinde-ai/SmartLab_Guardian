import type {
  ActivityApplication,
  AuditLogItem,
  DashboardDevice,
  DashboardStats,
  EnergyAnalyticsResponse,
  EnergyEstimationRequest,
  EnergyEstimationResponse,
  FileActivity,
  Lab,
  LabSchedule,
  LabScheduleCreate,
  Alert,
  AlertsListResponse,
  PresenceDiagnosticsResponse,
  WebActivity,
} from '../types/models';

const API_BASE = `${import.meta.env.VITE_API_BASE_URL || ''}/api/v1`.replace(/\/+$/, '');

export class ApiClient {
  private static getToken() {
    return localStorage.getItem('access_token');
  }

  private static async request<T>(path: string, options: RequestInit = {}): Promise<T> {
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
      localStorage.removeItem('access_token');
      localStorage.removeItem('role');
      if (window.location.pathname !== '/login') {
        window.location.href = '/login';
      }
    }

    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new Error(error.detail || `HTTP Error ${response.status}`);
    }

    if (response.status === 204) return {} as T;

    return response.json();
  }

  // Auth
  static async login(payload: any) {
    const event_id = "WEB-LOGIN-" + Date.now();
    const device_id = "PC-01";

    // Create access attempt for canonical PC-01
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
    if (res.access_token) {
      localStorage.setItem('access_token', res.access_token);
      localStorage.setItem('role', res.role);
    }
    return res;
  }

  static logout() {
    localStorage.removeItem('access_token');
    localStorage.removeItem('role');
    window.location.href = '/login';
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
    if (params?.idle_wattage != null) query.set('idle_wattage', String(params.idle_wattage));
    if (params?.standby_wattage != null) query.set('standby_wattage', String(params.standby_wattage));
    if (params?.tariff_per_kwh != null) query.set('tariff_per_kwh', String(params.tariff_per_kwh));
    if (params?.currency) query.set('currency', params.currency);
    const qs = query.toString();
    return this.request<EnergyAnalyticsResponse>(`/analytics/energy${qs ? `?${qs}` : ''}`);
  }

  static async estimateEnergy(payload: EnergyEstimationRequest): Promise<EnergyEstimationResponse> {
    return this.request<EnergyEstimationResponse>('/analytics/energy/estimate', {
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
  }): Promise<AlertsListResponse> {
    const query = new URLSearchParams();
    if (params?.severity && params.severity !== 'All Severity') query.set('severity', params.severity);
    if (params?.status && params.status !== 'All Status') query.set('status', params.status);
    if (params?.lab_id && params.lab_id !== 'All Laboratories') query.set('lab_id', params.lab_id);
    if (params?.device_id) query.set('device_id', params.device_id);
    if (params?.category && params.category !== 'All') query.set('category', params.category);
    if (params?.search) query.set('search', params.search);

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
}

