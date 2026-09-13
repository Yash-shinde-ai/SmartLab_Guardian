export interface Device {
  device_id: string;
  pc_number: string;
  device_name: string;
  lab_name: string;
  lab_id: string | null;
  last_seen_at: string | null;
}

export interface DeviceTelemetry {
  event_id: string;
  collected_at: string;
  cpu_percent: number;
  memory_percent: number;
  disk_percent: number;
  bytes_sent: number;
  bytes_received: number;
  uptime_seconds: number;
}

export interface DeviceActivity {
  event_id: string;
  recorded_at: string;
  idle_seconds: number | null;
}

export interface DashboardDevice extends Device {
  state: string;
  telemetry: DeviceTelemetry | null;
  activity: DeviceActivity | null;
}

export interface Lab {
  lab_id: string;
  lab_name: string;
  building: string;
  room_number: string;
}

export interface WebActivity {
  event_id: string;
  device_id: string;
  device_session_id: string;
  browser: string;
  domain: string;
  url_path?: string;
  timestamp: string;
}

export interface FileActivity {
  event_id: string;
  device_id: string;
  device_session_id: string;
  operation: string;
  file_name: string;
  file_extension: string;
  directory: string;
  process_name?: string;
  timestamp: string;
}

export interface ApplicationUsage {
  event_id: string;
  device_id: string;
  device_session_id: string;
  process_name: string;
  started_at: string;
  ended_at?: string;
  duration_seconds: number;
}

export interface DecisionEvent {
  event_id: string;
  device_id: string;
  state: string;
  decision: string;
  reason: string;
  policy_id?: string;
  policy_version?: number;
  recorded_at: string;
}

export interface ShutdownEvent {
  event_id: string;
  device_id: string;
  status: string;
  reason: string;
  policy_id?: string;
  cancellation_reason?: string;
  created_at: string;
  warning_started_at?: string;
  countdown_started_at?: string;
  cancelled_at?: string;
}

export interface MLPrediction {
  device_id: string;
  prediction: string;
  model_version: string;
  timestamp: string;
}

export interface AdminSession {
  admin_session_id: string;
  role: string;
  expires_at: string;
}
