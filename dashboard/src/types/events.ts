import type { Alert, DeviceActivity, DeviceTelemetry, WorkstationEnrollment, WorkstationIntelligence } from './models';

export type ConnectionState = 'LIVE' | 'CONNECTING' | 'RECONNECTING' | 'OFFLINE';

export interface TelemetryUpdatedData {
  telemetry: DeviceTelemetry;
  last_seen_at?: string | null;
}

export interface StateChangedData {
  state: string;
  decision?: string;
  reason?: string;
  explanation?: string;
  intelligence?: WorkstationIntelligence | null;
  policy_id?: string;
  policy_version?: number;
  recorded_at?: string;
  last_seen_at?: string | null;
}

export interface ActivityUpdatedData {
  activity: DeviceActivity;
  last_seen_at?: string | null;
}

export interface DeviceOnlineData {
  device_id: string;
  pc_number: string;
  device_name: string;
  lab_name: string;
  lab_id?: string | null;
  last_seen_at?: string | null;
  state?: string;
  intelligence?: WorkstationIntelligence | null;
}

export interface WorkstationEnrollmentUpdatedData extends WorkstationEnrollment {
  enrolled?: boolean;
}

export type AlertEventData = Alert;

export interface WSEvent<T = any> {
  type:
  | 'telemetry.updated'
  | 'activity.updated'
  | 'state.changed'
  | 'device.online'
  | 'device.offline'
  | 'status.snapshot'
  | 'presence.diagnostics'
  | 'workstation.enrollment_updated'
  | 'alert.created'
  | 'alert.updated'
  | string;
  timestamp: string;
  device_id?: string;
  lab_id?: string;
  data: T;
}
