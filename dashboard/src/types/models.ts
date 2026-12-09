export interface Device {
  device_id: string;
  pc_number: string;
  device_name: string;
  hostname?: string | null;
  details?: string | null;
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

export type WorkstationEnrollmentState =
  | 'NOT_ENROLLED'
  | 'PENDING'
  | 'ENROLLING'
  | 'ACTIVE'
  | 'FAILED'
  | 'REVOKED';

export interface WorkstationEnrollment {
  device_id: string;
  pc_number: string;
  device_name: string;
  hostname?: string | null;
  details?: string | null;
  lab_id: string | null;
  lab_name: string;
  status: WorkstationEnrollmentState;
  last_seen_at: string | null;
  expires_at: string | null;
}

export interface WorkstationUpdate {
  device_name: string;
  hostname: string | null;
  details: string | null;
  lab_id: string;
}

export interface WorkstationDecommission {
  device_id: string;
  status: 'DECOMMISSIONED';
  decommissioned_at: string;
}

export interface WorkstationEnrollmentIssue extends WorkstationEnrollment {
  status: 'PENDING';
  expires_at: string;
  enrollment_code: string;
}

export interface DeviceTokenActionResponse {
  device_id: string;
  status: string;
  enrolled: boolean;
}

export interface WebActivity {
  event_id: string;
  visit_id?: string | null;
  device_id: string;
  lab_id?: string | null;
  lab_name?: string | null;
  device_session_id: string | null;
  browser: string;
  domain: string | null;
  url_path?: string | null;
  full_url?: string | null;
  page_title?: string | null;
  event_type?: string;
  visit_started_at?: string | null;
  last_activity_at?: string | null;
  ended_at?: string | null;
  active_duration_seconds?: number;
  inactive_duration_seconds?: number;
  idle_duration_seconds?: number;
  total_duration_seconds?: number;
  classification?: string;
  status?: string;
  subject_username?: string | null;
  tab_id?: number | null;
  window_id?: number | null;
  collector?: string;
  timestamp: string;
}

export interface FileActivity {
  event_id: string;
  device_id: string;
  lab_id?: string | null;
  lab_name?: string | null;
  device_session_id: string;
  operation: string;
  file_name: string;
  file_extension: string;
  directory: string;
  process_name?: string | null;
  previous_file_name?: string | null;
  previous_directory?: string | null;
  subject_username?: string | null;
  source_mechanism?: string;
  timestamp: string;
}

export interface WebActivityListResponse {
  items: WebActivity[];
  total: number;
  limit: number;
  offset: number;
}

export interface FileActivityListResponse {
  items: FileActivity[];
  total: number;
  limit: number;
  offset: number;
}

export interface DomainAnalyticsRow {
  domain: string;
  visits: number;
  active_duration_seconds: number;
  total_duration_seconds: number;
  classification: string;
}

export interface ClassificationBreakdownRow {
  classification: string;
  visits: number;
  active_duration_seconds: number;
}

export interface TrendBucketRow {
  bucket: string;
  academic_seconds: number;
  non_academic_seconds: number;
  other_seconds: number;
  total_active_seconds: number;
  visits: number;
  file_events: number;
}

export interface FileActivitySummary {
  total_events: number;
  creates: number;
  modifies: number;
  renames: number;
  deletes: number;
  top_extensions: Array<{ extension: string; count: number }>;
  top_workstations: Array<{ device_id: string; count: number }>;
}

export interface PolicyDisclosureSummary {
  monitoring_active: boolean;
  capture_full_url: boolean;
  privacy_excluded_domains: string[];
  incognito_excluded: boolean;
  screenshots_disabled: boolean;
  keylogging_disabled: boolean;
  retention_days: Record<string, number>;
  restricted_domains_count: number;
}

export interface MonitoringAnalyticsResponse {
  total_browsing_seconds: number;
  academic_seconds: number;
  productivity_seconds: number;
  non_academic_seconds: number;
  restricted_seconds: number;
  neutral_seconds: number;
  idle_seconds: number;
  total_visits: number;
  most_visited_websites: DomainAnalyticsRow[];
  top_websites_by_active_duration: DomainAnalyticsRow[];
  classification_breakdown: ClassificationBreakdownRow[];
  file_activity_summary: FileActivitySummary;
  daily_trends: TrendBucketRow[];
  weekly_trends: TrendBucketRow[];
  policy_disclosure: PolicyDisclosureSummary;
}

export interface MonitoringWebQueryParams {
  lab_id?: string;
  device_id?: string;
  student?: string;
  browser?: string;
  domain?: string;
  classification?: string;
  status?: string;
  start_time?: string;
  end_time?: string;
  q?: string;
  limit?: number;
  offset?: number;
}

export interface MonitoringFileQueryParams {
  lab_id?: string;
  device_id?: string;
  student?: string;
  operation?: string;
  file_extension?: string;
  start_time?: string;
  end_time?: string;
  q?: string;
  limit?: number;
  offset?: number;
}

export interface MonitoringAnalyticsQueryParams {
  lab_id?: string;
  device_id?: string;
  browser?: string;
  classification?: string;
  start_time?: string;
  end_time?: string;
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
  device_session_id?: string | null;
  status: string;
  reason: string;
  policy_id?: string | null;
  policy_version?: number | null;
  cancellation_reason?: string | null;
  created_at: string;
  candidate_at?: string | null;
  warning_started_at?: string | null;
  countdown_started_at?: string | null;
  executed_at?: string | null;
  completed_at?: string | null;
  cancelled_at?: string | null;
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

export interface ScheduleTeacher {
  admin_id: string;
  username: string;
  role: string;
  lab_ids: string[];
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
  subject_name?: string | null;
  subject_ref?: string | null;
  subject_code?: string | null;
  batch_name?: string | null;
  batch_ref?: string | null;
  batch_id?: string | null;
  teacher_admin_id?: string | null;
  teacher_name?: string | null;
  workstation_ids?: string[];
  device_ids?: string[] | null;
  created_by?: string | null;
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
  subject_name?: string | null;
  subject_ref?: string | null;
  batch_name?: string | null;
  batch_ref?: string | null;
  teacher_admin_id?: string | null;
  workstation_ids?: string[];
}

export interface MonitoringPolicy {
  policy_id: string;
  lab_id: string | null;
  policy_name: string;
  version: number;
  effective_from: string;
  effective_until: string | null;
  idle_threshold_seconds: number;
  minimum_confidence: number | null;
  warning_duration_seconds: number;
  allowed_shutdown_start: string | null;
  allowed_shutdown_end: string | null;
  protected_workloads: string;
  restricted_applications?: string[] | string;
  restricted_domains?: string[] | string;
  enforce_restrictions?: boolean;
  presence_required: boolean;
  enabled: boolean;
  created_by: string;
}

export interface MonitoringPolicyCreate {
  lab_id?: string | null;
  policy_name: string;
  effective_from: string;
  effective_until?: string | null;
  idle_threshold_seconds: number;
  minimum_confidence?: number | null;
  warning_duration_seconds?: number;
  allowed_shutdown_start?: string | null;
  allowed_shutdown_end?: string | null;
  protected_workloads?: string[];
  restricted_applications?: string[];
  restricted_domains?: string[];
  enforce_restrictions?: boolean;
  presence_required?: boolean;
  enabled?: boolean;
}

export interface PolicyMutationResponse {
  policy_id: string;
  version: number;
}

export interface PolicyStatusUpdateResponse {
  policy_id: string;
  version: number;
  enabled: boolean;
}

export interface PolicyArchiveResponse {
  status: string;
  policy_id: string;
  version: number;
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
  active_wattage?: number;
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
  energy_consumed_kwh?: number;
  estimated_cost?: number | null;
  active_duration_seconds?: number;
  idle_duration_seconds?: number;
  background_work_duration_seconds?: number;
}

export interface EnergySeriesPoint {
  bucket_start: string;
  bucket_end: string;
  label: string;
  energy_consumed_kwh: number;
  estimated_cost: number | null;
  active_duration_seconds: number;
  idle_duration_seconds: number;
  background_work_duration_seconds: number;
}

export interface DeviceEnergyDurationAnalytics {
  device_id: string;
  pc_number: string;
  device_name: string;
  lab_id: string | null;
  lab_name: string;
  start_time: string | null;
  end_time: string | null;
  energy_consumed_kwh: number;
  estimated_cost: number | null;
  active_duration_seconds: number;
  idle_duration_seconds: number;
  background_work_duration_seconds: number;
  measurement_type: string;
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
  total_energy_consumed_kwh?: number;
  estimated_cost?: number | null;
  active_devices?: number;
  average_consumption_kwh_per_device?: number;
  idle_energy_consumed_kwh?: number;
  active_duration_seconds?: number;
  idle_duration_seconds?: number;
  background_work_duration_seconds?: number;
  granularity?: string;
  series?: EnergySeriesPoint[];
  devices?: DeviceEnergyDurationAnalytics[];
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
  physically_verified_power_off: boolean;
  verification_note: string;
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
  filtered_count?: number;
  limit?: number;
  offset?: number;
}

export type OverrideBackendStatus = 'ACTIVE' | 'EXPIRED' | 'CANCELLED' | string;

export interface WorkstationOverride {
  override_id: string;
  device_id: string;
  admin_session_id: string;
  reason: string;
  started_at: string;
  expires_at: string;
  status: OverrideBackendStatus;
}

export interface WorkstationOverrideCreate {
  reason: string;
  expires_at: string;
}

export interface WorkstationOverrideExtend {
  expires_at: string;
  reason?: string | null;
}

export interface OverrideCancelResponse {
  status: string;
}

export type ReportCategory =
  | 'OVERVIEW'
  | 'WORKSTATION_ACTIVITY'
  | 'ENERGY_USAGE'
  | 'IDLE_UTILIZATION'
  | 'ALERTS_INCIDENTS'
  | 'ADMINISTRATIVE_AUDIT';

export type ReportTimeRange = 'today' | 'week' | 'month' | 'all' | 'custom';
export type ReportGranularity = 'daily' | 'weekly' | 'monthly';

export interface ReportAppliedFilters {
  category: string;
  time_range: string;
  start_time: string | null;
  end_time: string | null;
  lab_id: string | null;
  lab_name: string | null;
  device_id: string | null;
  device_label: string | null;
  granularity: string;
  status_filter: string | null;
  severity_filter: string | null;
  search: string | null;
}

export interface ReportDataCoverage {
  total_devices_in_scope: number;
  online_devices: number;
  offline_devices: number;
  fresh_telemetry_devices: number;
  stale_or_missing_telemetry_devices: number;
  fresh_activity_devices: number;
  stale_or_missing_activity_devices: number;
  devices_with_period_evidence: number;
  data_coverage_percent: number | null;
  latest_telemetry_at: string | null;
  latest_activity_at: string | null;
  freshness_threshold_seconds: number;
  offline_threshold_seconds: number;
  coverage_status: 'GOOD' | 'PARTIAL' | 'STALE' | 'NO_DATA' | string;
  data_notes: string[];
}

export interface ReportOverviewSummary {
  total_labs: number;
  total_workstations: number;
  online_workstations: number;
  offline_workstations: number;
  active_workstations: number;
  idle_workstations: number;
  background_workstations: number;
  likely_unused_workstations: number;
  unknown_workstations: number;
  average_utilization_percent: number | null;
  active_duration_seconds: number;
  idle_duration_seconds: number;
  background_work_duration_seconds: number;
  unused_idle_share_percent: number | null;
  total_energy_consumed_kwh: number | null;
  idle_energy_consumed_kwh: number | null;
  total_potential_energy_avoided_kwh: number | null;
  estimated_consumption_cost: number | null;
  potential_cost_avoided: number | null;
  co2_avoided_kg: number | null;
  currency: string;
  is_energy_estimated: boolean;
  is_energy_measured: boolean;
  physically_verified_power_off: boolean;
  measurement_type: string;
  energy_verification_note: string;
  total_alerts: number;
  open_alerts: number;
  acknowledged_alerts: number;
  resolved_alerts: number;
  critical_alerts: number;
  warning_alerts: number;
  info_alerts: number;
  mean_alert_resolution_minutes: number | null;
  total_shutdown_events: number;
  completed_shutdown_events: number;
  cancelled_shutdown_events: number;
  failed_shutdown_events: number;
  simulated_shutdown_events: number;
  active_overrides_count: number;
  enabled_schedules_count: number;
  active_policies_count: number;
  audit_events_total: number | null;
  audit_events_denied: number | null;
}

export interface ReportAuditAccess {
  authorized: boolean;
  reason: string | null;
}

export interface ReportTrendPoint {
  label: string;
  bucket_start: string | null;
  bucket_end: string | null;
  primary_value: number;
  secondary_value: number | null;
  tertiary_value: number | null;
}

export interface ReportBreakdownPoint {
  name: string;
  value: number;
  tone: string;
}

export interface ReportWorkstationRow {
  device_id: string;
  pc_number: string;
  device_name: string;
  lab_id: string | null;
  lab_name: string;
  current_state: string;
  decision: string;
  reason: string;
  telemetry_fresh: boolean;
  activity_fresh: boolean;
  cpu_percent: number | null;
  memory_percent: number | null;
  disk_percent: number | null;
  idle_seconds: number | null;
  active_duration_seconds: number;
  idle_duration_seconds: number;
  background_work_duration_seconds: number;
  utilization_percent: number | null;
  energy_consumed_kwh: number;
  potential_energy_avoided_kwh: number;
  estimated_cost: number | null;
  shutdown_events_count: number;
  simulated_events_count: number;
  active_override_count: number;
  last_seen_at: string | null;
  data_status: string;
}

export interface ReportEnergyRow {
  device_id: string;
  pc_number: string;
  device_name: string;
  lab_id: string | null;
  lab_name: string;
  energy_consumed_kwh: number;
  estimated_cost: number | null;
  saved_hours: number;
  potential_energy_avoided_kwh: number;
  potential_cost_avoided: number | null;
  co2_avoided_kg: number | null;
  shutdown_commands_dispatched_count: number;
  simulated_events_count: number;
  incomplete_or_failed_events_count: number;
  active_duration_seconds: number;
  idle_duration_seconds: number;
  background_work_duration_seconds: number;
  measurement_type: string;
}

export interface ReportAlertRow {
  alert_id: string;
  title: string;
  severity: string;
  category: string;
  status: string;
  lab_id: string | null;
  lab_name: string | null;
  device_id: string | null;
  pc_number: string | null;
  source: string;
  system_decision: string | null;
  created_at: string;
  acknowledged_at: string | null;
  resolved_at: string | null;
}

export interface ReportAuditRow {
  event_id: string;
  recorded_at: string;
  admin_id: string;
  admin_username: string | null;
  admin_role: string | null;
  resource_type: string;
  resource_id: string;
  resource_lab_id: string;
  lab_name: string | null;
  result: string;
}

export interface ReportResponse {
  category: ReportCategory | string;
  generated_at: string;
  timezone: string;
  reporting_period: string;
  start_time: string | null;
  end_time: string;
  applied_filters: ReportAppliedFilters;
  coverage: ReportDataCoverage;
  summary: ReportOverviewSummary;
  audit_access: ReportAuditAccess;
  trend_series: ReportTrendPoint[];
  breakdown_series: ReportBreakdownPoint[];
  workstation_rows: ReportWorkstationRow[];
  energy_rows: ReportEnergyRow[];
  alert_rows: ReportAlertRow[];
  audit_rows: ReportAuditRow[];
  assumptions: Record<string, unknown>;
}

export interface ReportQueryParams {
  category?: ReportCategory | string;
  time_range?: ReportTimeRange;
  start_time?: string;
  end_time?: string;
  lab_id?: string;
  device_id?: string;
  granularity?: ReportGranularity;
  status_filter?: string;
  severity_filter?: string;
  search?: string;
}

export interface RestrictedApplication {
  id: string;
  lab_id: string | null;
  process_name: string;
  display_name: string;
  category: string;
  enabled: boolean;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface RestrictedApplicationCreate {
  lab_id?: string | null;
  process_name: string;
  display_name: string;
  category: string;
  enabled?: boolean;
}

export interface RestrictedApplicationUpdate {
  lab_id?: string | null;
  process_name?: string;
  display_name?: string;
  category?: string;
  enabled?: boolean;
}

export interface RestrictedApplicationListResponse {
  items: RestrictedApplication[];
  total: number;
  limit: number;
  offset: number;
}

export interface RestrictedApplicationDeleteResponse {
  status: string;
  id: string;
}

export interface SecurityEventDetails {
  process_name?: string | null;
  policy_id?: string | null;
  [key: string]: unknown;
}

export interface SecurityEvent {
  id: string;
  device_id: string;
  lab_id: string | null;
  event_type: string;
  severity: string;
  subject_username: string | null;
  details: SecurityEventDetails;
  occurred_at: string;
  received_at: string;
  schedule_id?: string | null;
  schedule_name?: string | null;
  scheduled?: boolean | null;
  is_scheduled?: boolean | null;
  monitoring_mode?: string | null;
  attribution_source?: string | null;
  device_session_id?: string | null;
  subject_id?: string | null;
  batch_id?: string | null;
  batch_name?: string | null;
  subject_name?: string | null;
  teacher_id?: string | null;
  teacher_name?: string | null;
  alert_id?: string | null;
  alert_status?: string | null;
  student_id?: string | null;
  student_name?: string | null;
  student_mapping_verified?: boolean;
}

export interface SecurityEventListResponse {
  items: SecurityEvent[];
  total: number;
  limit: number;
  offset: number;
}

export interface SecurityEventQueryParams {
  lab_id?: string;
  device_id?: string;
  event_type?: string;
  start_time?: string;
  end_time?: string;
  limit?: number;
  offset?: number;
}

export interface ActivityReportDetails {
  process_name?: string | null;
  application_name?: string | null;
  duration_seconds?: number | null;
  policy_id?: string | null;
  attribution_issue?: string | null;
  [key: string]: unknown;
}

export interface ActivityReportItem {
  event_id: string;
  source_type: string;
  event_type: string;
  occurred_at: string;
  received_at: string;
  device_id: string;
  lab_id: string | null;
  schedule_id: string | null;
  schedule_name: string | null;
  subject_name: string | null;
  subject_ref: string | null;
  batch_name: string | null;
  batch_ref: string | null;
  teacher_admin_id: string | null;
  attribution_status: string;
  subject_username: string | null;
  details: ActivityReportDetails;
  severity: string | null;
  alert_id: string | null;
  alert_title: string | null;
  alert_severity: string | null;
}

export interface ActivityReportResponse {
  items: ActivityReportItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface ActivityReportQueryParams {
  lab_id?: string;
  device_id?: string;
  schedule_id?: string;
  subject_ref?: string;
  batch_ref?: string;
  event_type?: string;
  start_time?: string;
  end_time?: string;
  scheduled?: boolean;
  limit?: number;
  offset?: number;
}

export interface MaintenanceRecord {
  record_id: string;
  device_id: string;
  issue_description: string;
  maintenance_date: string;
  action_taken: string;
  technician_identifier: string;
  resolution_status: string;
  next_maintenance_date: string | null;
  created_at: string | null;
  updated_at: string | null;
  pc_number?: string | null;
  device_name?: string | null;
  lab_id?: string | null;
  lab_name?: string | null;
}

export interface MaintenanceRecordCreate {
  issue_description: string;
  maintenance_date: string;
  action_taken: string;
  technician_identifier: string;
  resolution_status: string;
  next_maintenance_date?: string | null;
}

export interface MaintenanceRecordUpdate {
  issue_description?: string | null;
  maintenance_date?: string | null;
  action_taken?: string | null;
  technician_identifier?: string | null;
  resolution_status?: string | null;
  next_maintenance_date?: string | null;
}




