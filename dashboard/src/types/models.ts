export interface Device {
  device_id: string;
  pc_number: string;
  lab_id: string;
  lab_name: string;
  os_info: string;
  agent_version: string;
  status: string;
  last_seen: string;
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
