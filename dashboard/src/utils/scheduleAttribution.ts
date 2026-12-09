import type { ActivityReportItem, Alert, LabSchedule, SecurityEvent } from '../types/models';

export const WEEKDAY_SHORT = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'] as const;
const ALERT_DEDUP_WINDOW_MS = 10 * 60_000;
const CLOCK_SKEW_TOLERANCE_MS = 2 * 60_000;

export type TimeRangePreset = 'ALL' | 'TODAY' | '24H' | '7D' | '30D' | 'CUSTOM';

export interface ScheduleMatchResult {
  status: 'SCHEDULED' | 'UNSCHEDULED' | 'UNAVAILABLE';
  attributionSource: 'backend' | 'schedule_window' | 'none';
  matchedSchedules: LabSchedule[];
  explicitScheduleName?: string | null;
}

export function pad2(n: number): string {
  return String(n).padStart(2, '0');
}

export function localYmd(d: Date): string {
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
}

/** Matches Python datetime.weekday(): 0 = Monday .. 6 = Sunday. */
export function pythonWeekday(d: Date): number {
  return (d.getDay() + 6) % 7;
}

export function localHms(d: Date): string {
  return `${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`;
}

export function formatScheduleTime(raw?: string | null): string {
  if (!raw) return '--:--';
  return raw.length >= 5 ? raw.slice(0, 5) : raw;
}

export function normalizeTimeToHms(raw: string): string {
  if (/^\d{2}:\d{2}$/.test(raw)) return `${raw}:00`;
  return raw.slice(0, 8);
}

export function formatScheduleCadence(schedule: LabSchedule): string {
  if (schedule.schedule_date) return schedule.schedule_date;
  if (schedule.weekday !== null && schedule.weekday !== undefined) {
    return WEEKDAY_SHORT[schedule.weekday] ?? `Day ${schedule.weekday}`;
  }
  return 'Daily';
}

export function isScheduleForDate(schedule: LabSchedule, referenceDate: Date): boolean {
  if (schedule.schedule_date) {
    return schedule.schedule_date === localYmd(referenceDate);
  }
  if (schedule.weekday !== null && schedule.weekday !== undefined) {
    return schedule.weekday === pythonWeekday(referenceDate);
  }
  return true;
}

export function isScheduleLiveAt(schedule: LabSchedule, referenceDate: Date): boolean {
  if (!schedule.enabled || !isScheduleForDate(schedule, referenceDate)) {
    return false;
  }
  const hms = localHms(referenceDate);
  const startHms = normalizeTimeToHms(schedule.start_time);
  const endHms = normalizeTimeToHms(schedule.end_time);
  return startHms <= hms && hms <= endHms;
}

export function getScheduleWorkstationIds(schedule: LabSchedule): string[] {
  if (Array.isArray(schedule.workstation_ids) && schedule.workstation_ids.length > 0) {
    return schedule.workstation_ids;
  }
  if (Array.isArray(schedule.device_ids) && schedule.device_ids.length > 0) {
    return schedule.device_ids;
  }
  return [];
}

export function getScheduleSubjectLabel(schedule: LabSchedule): string | null {
  if (schedule.subject_name && schedule.subject_ref) {
    return `${schedule.subject_ref} — ${schedule.subject_name}`;
  }
  return schedule.subject_name ?? schedule.subject_ref ?? schedule.subject_code ?? null;
}

export function getScheduleBatchLabel(schedule: LabSchedule): string | null {
  if (schedule.batch_name && schedule.batch_ref) {
    return `${schedule.batch_ref} — ${schedule.batch_name}`;
  }
  return schedule.batch_name ?? schedule.batch_ref ?? schedule.batch_id ?? null;
}

export function buildActivityAlertLink(item: Pick<ActivityReportItem, 'device_id' | 'lab_id' | 'alert_id'>): string {
  const params = new URLSearchParams();
  params.set('category', 'Security');
  params.set('device_id', item.device_id);
  if (item.lab_id) {
    params.set('lab_id', item.lab_id);
  }
  if (item.alert_id) {
    params.set('alert_id', item.alert_id);
  }
  return `/alerts?${params.toString()}`;
}

/**
 * Classifies a security event as Scheduled vs Unscheduled.
 * Honors authoritative backend attribution (schedule_id, scheduled/is_scheduled, monitoring_mode)
 * before falling back to deterministic enabled schedule-window matching.
 */
export function resolveScheduleMatchForEvent(
  event: SecurityEvent,
  resolvedLabId: string | null,
  schedulesById: Record<string, LabSchedule>,
  schedulesByLab: Record<string, LabSchedule[]>,
  schedulesLoaded: boolean,
): ScheduleMatchResult {
  const mode = (event.monitoring_mode || '').trim().toUpperCase();
  const explicitScheduled =
    Boolean(event.schedule_id) ||
    event.scheduled === true ||
    event.is_scheduled === true ||
    mode === 'SCHEDULED' ||
    mode === 'PRACTICAL';
  const explicitUnscheduled =
    !event.schedule_id &&
    (event.scheduled === false ||
      event.is_scheduled === false ||
      mode === 'UNSCHEDULED' ||
      mode === 'GENERAL' ||
      mode === 'GENERAL_STUDENT_MODE');

  if (explicitScheduled) {
    const linked = event.schedule_id ? schedulesById[event.schedule_id] : undefined;
    return {
      status: 'SCHEDULED',
      attributionSource: 'backend',
      matchedSchedules: linked ? [linked] : [],
      explicitScheduleName: event.schedule_name ?? linked?.schedule_name ?? event.schedule_id ?? null,
    };
  }

  if (explicitUnscheduled) {
    return {
      status: 'UNSCHEDULED',
      attributionSource: 'backend',
      matchedSchedules: [],
    };
  }

  if (!schedulesLoaded) {
    return { status: 'UNAVAILABLE', attributionSource: 'none', matchedSchedules: [] };
  }

  if (!resolvedLabId) {
    return { status: 'UNSCHEDULED', attributionSource: 'schedule_window', matchedSchedules: [] };
  }

  const candidates = (schedulesByLab[resolvedLabId] ?? []).filter((s) => s.enabled);
  if (candidates.length === 0) {
    return { status: 'UNSCHEDULED', attributionSource: 'schedule_window', matchedSchedules: [] };
  }

  const parsed = new Date(event.occurred_at);
  if (Number.isNaN(parsed.getTime())) {
    return { status: 'UNAVAILABLE', attributionSource: 'none', matchedSchedules: [] };
  }

  const matched = candidates.filter((schedule) => {
    const scopeDevices = getScheduleWorkstationIds(schedule);
    if (scopeDevices.length > 0) {
      if (!scopeDevices.includes(event.device_id)) return false;
    }
    return isScheduleLiveAt(schedule, parsed);
  });

  if (matched.length === 0) {
    return { status: 'UNSCHEDULED', attributionSource: 'schedule_window', matchedSchedules: [] };
  }

  return { status: 'SCHEDULED', attributionSource: 'schedule_window', matchedSchedules: matched };
}

export function findRelatedSecurityAlert(event: SecurityEvent, alerts: Alert[]): Alert | null {
  if (event.alert_id) {
    const exact = alerts.find((a) => a.alert_id === event.alert_id);
    if (exact) return exact;
  }

  const eventMs = Date.parse(event.occurred_at);
  const receivedMs = Date.parse(event.received_at);
  const processName =
    typeof event.details?.process_name === 'string'
      ? event.details.process_name.toLowerCase()
      : null;

  const deviceCandidates = alerts.filter(
    (alert) =>
      alert.device_id === event.device_id &&
      (alert.category === 'Security' ||
        alert.system_decision === 'APP_VIOLATION' ||
        alert.title.toLowerCase().includes('restricted application')),
  );

  if (deviceCandidates.length === 0) return null;

  let best: { alert: Alert; score: number } | null = null;
  for (const alert of deviceCandidates) {
    const alertMs = Date.parse(alert.created_at);
    if (!Number.isFinite(alertMs)) continue;

    const deltas: number[] = [];
    if (Number.isFinite(eventMs)) {
      const diffFromOccurred = eventMs - alertMs;
      if (
        diffFromOccurred >= -CLOCK_SKEW_TOLERANCE_MS &&
        diffFromOccurred <= ALERT_DEDUP_WINDOW_MS
      ) {
        deltas.push(Math.abs(diffFromOccurred));
      }
    }
    if (Number.isFinite(receivedMs)) {
      const diffFromReceived = receivedMs - alertMs;
      if (
        diffFromReceived >= -CLOCK_SKEW_TOLERANCE_MS &&
        diffFromReceived <= ALERT_DEDUP_WINDOW_MS
      ) {
        deltas.push(Math.abs(diffFromReceived));
      }
    }

    if (deltas.length === 0) continue;

    let score = Math.min(...deltas);
    if (processName && alert.description.toLowerCase().includes(processName)) {
      score = Math.max(0, score - 60_000);
    }

    if (!best || score < best.score) {
      best = { alert, score };
    }
  }

  return best?.alert ?? null;
}

export function buildAlertLink(event: SecurityEvent, relatedAlert: Alert | null): string {
  const params = new URLSearchParams();
  params.set('category', 'Security');
  params.set('device_id', event.device_id);
  if (event.lab_id) {
    params.set('lab_id', event.lab_id);
  }
  if (relatedAlert) {
    params.set('alert_id', relatedAlert.alert_id);
  } else if (event.alert_id) {
    params.set('alert_id', event.alert_id);
  }
  return `/alerts?${params.toString()}`;
}

export function resolveTimeWindow(
  timeRange: TimeRangePreset,
  customStartLocal: string,
  customEndLocal: string,
): {
  start_time?: string;
  end_time?: string;
  error: string | null;
} {
  if (timeRange === 'ALL') return { error: null };

  if (timeRange === 'TODAY') {
    const now = new Date();
    const startOfDay = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 0, 0, 0);
    const endOfDay = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 23, 59, 59, 999);
    return {
      start_time: startOfDay.toISOString(),
      end_time: endOfDay.toISOString(),
      error: null,
    };
  }

  if (timeRange === 'CUSTOM') {
    const startMs = customStartLocal ? Date.parse(customStartLocal) : NaN;
    const endMs = customEndLocal ? Date.parse(customEndLocal) : NaN;

    if (customStartLocal && Number.isNaN(startMs)) {
      return { error: 'Invalid start date/time.' };
    }
    if (customEndLocal && Number.isNaN(endMs)) {
      return { error: 'Invalid end date/time.' };
    }
    if (Number.isFinite(startMs) && Number.isFinite(endMs) && startMs > endMs) {
      return { error: 'Start time must be before end time.' };
    }

    return {
      start_time: Number.isFinite(startMs) ? new Date(startMs).toISOString() : undefined,
      end_time: Number.isFinite(endMs) ? new Date(endMs).toISOString() : undefined,
      error: null,
    };
  }

  const nowMs = Date.now();
  const hours = timeRange === '24H' ? 24 : timeRange === '7D' ? 24 * 7 : 24 * 30;
  return {
    start_time: new Date(nowMs - hours * 3600_000).toISOString(),
    end_time: new Date(nowMs).toISOString(),
    error: null,
  };
}

export function isTimestampWithinWindow(
  rawTimestamp: string | null | undefined,
  startIso?: string,
  endIso?: string,
): boolean {
  if (!startIso && !endIso) return true;
  if (!rawTimestamp) return false;
  const ts = Date.parse(rawTimestamp);
  if (!Number.isFinite(ts)) return false;
  if (startIso) {
    const startMs = Date.parse(startIso);
    if (Number.isFinite(startMs) && ts < startMs) return false;
  }
  if (endIso) {
    const endMs = Date.parse(endIso);
    if (Number.isFinite(endMs) && ts > endMs) return false;
  }
  return true;
}
