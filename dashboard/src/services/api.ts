const API_BASE = '/api/v1';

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
    const device_id = "WEB_DASHBOARD";
    
    // Ensure dashboard device is registered
    await this.request<any>('/devices/register', {
      method: 'POST',
      body: JSON.stringify({
        device_id,
        pc_number: "DASHBOARD",
        device_name: "Web Dashboard Client",
        lab_name: "Admin Office"
      }),
    }).catch(() => {});

    // Create access attempt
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

  // Devices & Monitoring
  static getIntelligenceSummary() {
    return this.request<IntelligenceSummary>('/intelligence/summary', { method: 'POST' });
  }

  static getScheduledActivity(signal: AbortSignal) {
    return this.request<ScheduledActivity>('/intelligence/scheduled-activity', { signal });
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
  static async getLabs() {
    return this.request<any[]>('/labs').catch(() => {
      console.warn("API Gap: GET /labs missing. Returning mock.");
      return [{ lab_id: "L1", lab_name: "Demo Lab" }];
    });
  }
  
  static async getDevices() {
    return this.request<any[]>('/devices').catch(() => {
      console.warn("API Gap: GET /devices missing. Returning mock.");
      return [{ device_id: "D1", pc_number: "PC-01", status: "ONLINE", lab_name: "Demo Lab" }];
    });
  }
}
