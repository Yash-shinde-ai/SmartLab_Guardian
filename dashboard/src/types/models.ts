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
  is_stale?: boolean;
}

export interface DeviceActivity {
  event_id: string;
  recorded_at: string;
  idle_seconds: number | null;
}

export interface WorkstationIntelligence {
  state: string;
  decision: string;
  reason: string;
  explanation: string;
  evidence?: Record<string, any>;
  missing_signals?: string[];
  confidence?: number | null;
  presence?: string;
  workload_status?: string;
  protected_workload?: boolean | null;
  last_evaluated_at?: string | null;
  policy_id?: string | null;
  policy_version?: number | null;
}

export interface DashboardDevice extends Device {
  state: string;
  intelligence?: WorkstationIntelligence | null;
  telemetry: DeviceTelemetry | null;
  activity: DeviceActivity | null;
}

export interface Lab {
  lab_id: string;
  name: string;
  description: string | null;
  total_devices: number;
  online_devices: number;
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

export interface ActivityRecord {
  event_id: string;
  device_id: string;
  device_session_id: string;
  timestamp: string;
}

export interface ActivityApplication extends ApplicationUsage { }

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

export interface LabSchedule {
  schedule_id: string;
  lab_id: string;
  schedule_name: string;
  description: string | null;
  weekday: number | null;
  schedule_date: string | null;
  start_time: string;
  end_time: string;
  enabled: boolean;
}

export interface LabScheduleCreate {
  lab_id: string;
  schedule_name: string;
  description?: string | null;
  weekday?: number | null;
  schedule_date?: string | null;
  start_time: string;
  end_time: string;
  enabled: boolean;
}

export interface DashboardStats {
  total_labs: number;
  total_workstations: number;
  online_workstations: number;
  offline_workstations: number;
  idle_workstations: number;
  active_workstations: number;
  energy_saved_kwh: number | null;
  energy_savings_usd: number | null;
  energy_savings_kwh?: number | null;
  carbon_savings_kg?: number | null;
  total_pcs?: number;
  online?: number;
  offline?: number;
  idle?: number;
  active?: number;
}

export interface AuditLogItem {
  event_id: string;
  admin_id: string;
  admin_username?: string | null;
  action?: string;
  lab_id?: string;
  resource_type: string;
  resource_id: string;
  resource_lab_id: string;
  result: string;
  recorded_at: string;
}

export interface EnergyAssumptions {
  idle_wattage: number;
  standby_wattage: number;
  delta_wattage: number;
  tariff_per_kwh: number | null;
  currency: string;
  co2_factor_kg_per_kwh: number | null;
  co2_source_reference?: string;
  co2_database_version?: string;
  co2_reporting_year?: string;
  co2_metric_type?: string;
  co2_includes_renewables?: boolean;
  co2_official_url?: string;
}

export interface DeviceEnergyAnalytics {
  device_id: string;
  pc_number: string;
  device_name: string;
  lab_id: string | null;
  lab_name: string;
  shutdown_commands_dispatched_count?: number;
  shutdown_events_count: number;
  simulated_events_count: number;
  incomplete_or_failed_events_count?: number;
  saved_hours: number;
  potential_energy_avoided_kwh?: number;
  energy_saved_kwh: number;
  potential_cost_avoided?: number | null;
  cost_saved: number | null;
  co2_avoided_kg: number | null;
  measurement_type: string;
  energy_metric_type?: string;
  physically_verified_power_off?: boolean;
  is_energy_measured?: boolean;
}

export interface LabEnergyAnalytics {
  lab_id: string;
  lab_name: string;
  total_devices: number;
  shutdown_commands_dispatched_count?: number;
  shutdown_events_count: number;
  simulated_events_count: number;
  incomplete_or_failed_events_count?: number;
  saved_hours: number;
  potential_energy_avoided_kwh?: number;
  energy_saved_kwh: number;
  potential_cost_avoided?: number | null;
  cost_saved: number | null;
  co2_avoided_kg: number | null;
  workstations: DeviceEnergyAnalytics[];
}

export interface EnergyAnalyticsResponse {
  reporting_period: string;
  start_time: string | null;
  end_time: string | null;
  is_estimated: boolean;
  measurement_type: string;
  energy_metric_type?: string;
  physically_verified_power_off?: boolean;
  is_energy_measured?: boolean;
  verification_status?: string;
  verification_note?: string;
  calculation_method: string;
  assumptions: EnergyAssumptions;
  total_labs: number;
  total_workstations: number;
  total_shutdown_commands_dispatched?: number;
  total_shutdown_events: number;
  simulated_events_count: number;
  incomplete_or_failed_events_count?: number;
  total_saved_hours: number;
  total_potential_energy_avoided_kwh?: number;
  total_energy_saved_kwh: number;
  total_potential_cost_avoided?: number | null;
  total_cost_saved: number | null;
  co2_avoided_kg: number | null;
  labs: LabEnergyAnalytics[];
}

export interface PresenceDiagnosticsResponse {
  device_id: string;
  pc_number: string;
  lab_id: string | null;
  lab_name: string;
  status: 'PRESENT' | 'NO_PERSON_DETECTED' | 'UNKNOWN';
  monitoring_enabled?: boolean;
  timestamp: string;
  detector_name: string;
  model_version?: string;
  inference_latency_ms?: number | null;
  detection_count: number;
  confidence_score?: number | null;
  confidence_description: string;
  error_code?: string | null;
  diagnostics_note?: string | null;
  camera_available: boolean;
  is_stale: boolean;
  last_updated_seconds_ago: number;
  last_successful_observation_at?: string | null;
  last_successful_status?: string | null;
  controls_shutdown: boolean;
  disclaimer: string;
}

export interface EnergyConsumptionEstimate {
  duration_seconds: number;
  power_watts: number;
  energy_kwh: number;
  cost: number | null;
  currency: string | null;
  measurement_type: string;
  power_method: string;
  is_calibrated: boolean;
  is_energy_measured: boolean;
}

export interface PotentialSavingsEstimate {
  eligible_duration_seconds: number;
  current_power_watts: number;
  target_power_watts: number;
  delta_power_watts: number;
  potential_savings_kwh: number;
  potential_cost_savings: number | null;
  currency: string | null;
  current_method: string;
  target_method: string;
  is_calibrated: boolean;
  assumptions_note: string;
}

export interface EnergyEstimationResponse {
  device_id: string | null;
  consumption: EnergyConsumptionEstimate;
  potential_savings: PotentialSavingsEstimate | null;
  is_calibrated: boolean;
  profile_note: string;
  read_only: boolean;
}

export interface EnergyEstimationRequest {
  device_id?: string;
  duration_seconds: number;
  power_watts?: number;
  measured_power_watts?: number;
  state?: string;
  target_power_watts?: number;
  target_state?: string;
  tariff_per_kwh?: number;
  currency?: string;
  use_telemetry?: boolean;
}

export type AlertSeverity = 'CRITICAL' | 'HIGH' | 'WARNING' | 'MEDIUM' | 'INFO' | 'LOW';
export type AlertStatus = 'OPEN' | 'ACKNOWLEDGED' | 'INVESTIGATING' | 'RESOLVED' | 'DISMISSED';
export type AlertCategory = 'Security' | 'Resource Usage' | 'Workstation' | 'Presence' | 'Policy' | 'System' | 'Schedule';

export interface Alert {
  alert_id: string;
  device_id?: string | null;
  pc_number?: string | null;
  lab_id?: string | null;
  lab_name?: string | null;
  title: string;
  description: string;
  severity: AlertSeverity;
  category: AlertCategory;
  status: AlertStatus;
  source: string;
  system_decision?: string | null;
  systemDecision?: string | null;
  ai_assessment?: string | null;
  aiAssessment?: string | null;
  created_at: string;
  acknowledged_at?: string | null;
  acknowledged_by?: string | null;
  resolved_at?: string | null;
  resolved_by?: string | null;
}

export interface AlertSummary {
  critical_count: number;
  warning_count: number;
  info_count: number;
  unresolved_count: number;
  total_count: number;
}

export interface AlertsListResponse {
  alerts: Alert[];
  summary: AlertSummary;
}



