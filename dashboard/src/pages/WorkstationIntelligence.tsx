import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Activity,
  BrainCircuit,
  CalendarClock,
  Globe,
  HelpCircle,
  MonitorSmartphone,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  TriangleAlert,
} from 'lucide-react';
import { ApiClient } from '../services/api';
import type { ActivityCount, IntelligenceSummary, ScheduledActivity } from '../services/api';
import { useWebSocket } from '../hooks/useWebSocket';
import type { DashboardDevice } from '../types/models';
import type { WSEvent } from '../types/events';

function ActivityList({ title, entries, empty }: { title: string; entries: ActivityCount[]; empty: string }) {
  return (
    <div>
      <h3 className="text-sm font-bold text-[#172033] mb-2">{title}</h3>
      {entries.length ? (
        <ul className="space-y-1 text-sm text-[#334155]">
          {entries.map(({ name, workstations }) => (
            <li key={name}>
              {name} · {workstations} {workstations === 1 ? 'workstation' : 'workstations'}
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-[#64748B]">{empty}</p>
      )}
    </div>
  );
}

export default function WorkstationIntelligence() {
  const [devices, setDevices] = useState<DashboardDevice[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [summaryResult, setSummaryResult] = useState<IntelligenceSummary | null>(null);
  const [summaryError, setSummaryError] = useState('');
  const [summaryLoading, setSummaryLoading] = useState(false);
  const [scheduled, setScheduled] = useState<ScheduledActivity | null>(null);
  const [activityError, setActivityError] = useState('');
  const summarySeq = useRef(0);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const all = await ApiClient.getDevices();
      setDevices(all.filter((d) => d.device_id !== 'WEB_DASHBOARD'));
    } catch (loadError) {
      setDevices([]);
      setError(loadError instanceof Error ? loadError.message : 'Unable to load workstation intelligence from backend.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  useEffect(() => {
    const controller = new AbortController();
    let timer: number;
    async function refresh() {
      try {
        const data = await ApiClient.getScheduledActivity(controller.signal);
        if (controller.signal.aborted) return;
        if (data && Array.isArray(data.sessions) && Array.isArray(data.pages)) {
          setScheduled(data);
        }
        setActivityError('');
      } catch (cause) {
        if (controller.signal.aborted) return;
        setActivityError(cause instanceof Error ? cause.message : 'Could not load scheduled activity.');
      }
      timer = window.setTimeout(() => void refresh(), 15000);
    }
    void refresh();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, []);

  async function generateSummary() {
    const seq = ++summarySeq.current;
    setSummaryLoading(true);
    setSummaryError('');
    setSummaryResult(null);
    try {
      const result = await ApiClient.getIntelligenceSummary();
      if (seq === summarySeq.current) {
        setSummaryResult(result);
      }
    } catch (cause) {
      if (seq === summarySeq.current) {
        setSummaryError(cause instanceof Error ? cause.message : 'Could not generate a summary.');
      }
    } finally {
      if (seq === summarySeq.current) {
        setSummaryLoading(false);
      }
    }
  }

  const handleWSEvent = useCallback((event: WSEvent) => {
    const targetDeviceId = event.device_id || event.data?.device_id;
    if (!targetDeviceId) return;
    setDevices((current) => {
      if (event.type === 'device.offline') {
        return current.map((device) => device.device_id === targetDeviceId ? { ...device, state: 'OFFLINE' } : device);
      }
      if (event.type === 'device.online') {
        return current.map((device) => device.device_id === targetDeviceId ? {
          ...device,
          state: event.data?.state || (device.state === 'OFFLINE' ? 'ACTIVE' : device.state),
          intelligence: event.data?.intelligence ?? device.intelligence,
          last_seen_at: event.data?.last_seen_at ?? device.last_seen_at,
        } : device);
      }
      return current.map((device) => {
        if (device.device_id !== targetDeviceId) return device;
        if (event.type === 'telemetry.updated' && event.data?.telemetry) {
          return { ...device, telemetry: event.data.telemetry, last_seen_at: event.data.last_seen_at ?? device.last_seen_at };
        }
        if (event.type === 'activity.updated' && event.data?.activity) {
          return { ...device, activity: event.data.activity, last_seen_at: event.data.last_seen_at ?? device.last_seen_at };
        }
        if (event.type === 'state.changed' && event.data?.state) {
          const fallbackIntel = {
            ...(device.intelligence ?? {}),
            state: event.data.state,
            decision: event.data.decision ?? device.intelligence?.decision ?? 'KEEP_ON',
            reason: event.data.reason ?? device.intelligence?.reason ?? '',
            explanation: event.data.explanation ?? event.data.reason ?? device.intelligence?.explanation,
          };
          return {
            ...device,
            state: event.data.state,
            intelligence: event.data.intelligence ?? fallbackIntel,
          };
        }
        return device;
      });
    });
  }, []);

  const { connectionStatus } = useWebSocket(handleWSEvent);

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-[#172033]">Intelligence & Decision Engine</h1>
          <p className="text-sm text-[#64748B]">Real-time explainable workstation states, safety rules, and workload protections.</p>
        </div>
        <div className="flex gap-4">
          <div className="bg-[#FFFFFF] border border-[#E2E8F0] rounded-lg px-4 py-2 flex items-center gap-3 shadow-sm">
            <BrainCircuit className="text-[#4338E8]" size={20} />
            <div>
              <div className="text-xs text-[#64748B] font-semibold uppercase tracking-wider">Engine Status</div>
              <div className="text-sm font-bold text-[#172033]">Rule & Policy Engine ({connectionStatus})</div>
            </div>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        <div className="bg-gradient-to-br from-[#4338E8] to-[#3730A3] border border-[#4338E8]/30 rounded-xl p-6 text-white shadow-md">
          <div className="flex items-center gap-3 mb-4">
            <BrainCircuit size={28} />
            <h2 className="text-xl font-bold">Explainable State Classification</h2>
          </div>
          <p className="text-white/90 mb-6 text-sm leading-relaxed">
            Evaluates multi-signal telemetry (keyboard/mouse idle duration, CPU, RAM, disk, presence, and process execution). Workstations with insufficient or stale signals fail-safe to UNKNOWN.
          </p>
          <div className="bg-white/12 rounded-lg p-4 border border-white/20">
            <div className="text-xs text-[#E8EAFE] uppercase font-bold tracking-wider mb-1">State Evaluation Mode</div>
            <div className="text-xl font-bold">Deterministic Safety Rules</div>
          </div>
        </div>

        <div className="bg-gradient-to-br from-[#0D9488] to-[#0F766E] border border-[#0D9488]/30 rounded-xl p-6 text-white shadow-md">
          <div className="flex items-center gap-3 mb-4">
            <ShieldCheck size={28} />
            <h2 className="text-xl font-bold">Safety Engine & Protections</h2>
          </div>
          <p className="text-white/90 mb-6 text-sm leading-relaxed">
            The safety arbiter of action. Enforces administrator policies, evaluates protected workloads (Python, MATLAB, builds, renders), and guarantees that active student work is never disrupted.
          </p>
          <div className="bg-white/12 rounded-lg p-4 border border-white/20">
            <div className="text-xs text-[#CCFBF1] uppercase font-bold tracking-wider mb-1">Shutdown Governance</div>
            <div className="text-xl font-bold text-white">Gated by Active Policy &amp; Safety Checks</div>
          </div>
        </div>
      </div>

      <div className="bg-[#FFFFFF] rounded-xl shadow-sm border border-[#E2E8F0] overflow-hidden mt-6">
        <div className="p-6 border-b border-[#E2E8F0] bg-[#F8FAFC] flex items-center justify-between">
          <h2 className="text-lg font-bold text-[#172033] flex items-center gap-2">
            <Activity size={20} className="text-[#4338E8]" /> Live Workstation Decisions
          </h2>
          <span className="text-xs font-semibold text-[#64748B]">{devices.length} Workstation{devices.length === 1 ? '' : 's'} Reported</span>
        </div>

        {loading && (
          <div className="p-8 text-center text-[#64748B]">
            <MonitorSmartphone className="mx-auto mb-2 text-[#64748B] animate-pulse" size={32} />
            <div className="font-semibold text-[#172033]">Loading Workstation Intelligence...</div>
          </div>
        )}

        {!loading && error && (
          <div className="p-8 text-center text-[#334155]">
            <TriangleAlert className="mx-auto mb-2 text-[#D97706]" size={32} />
            <div className="font-semibold text-[#172033] mb-1">Unable to load intelligence data</div>
            <p className="text-sm text-[#64748B] mb-3">{error}</p>
            <button type="button" className="empty-action-btn" onClick={() => void loadData()}>Retry</button>
          </div>
        )}

        {!loading && !error && devices.length === 0 && (
          <div className="p-8 text-center text-[#64748B]">
            <MonitorSmartphone className="mx-auto mb-2 text-[#64748B]" size={32} />
            <div className="font-semibold text-[#334155]">No registered workstations reporting</div>
          </div>
        )}

        {!loading && !error && devices.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm whitespace-nowrap">
              <thead className="bg-[#F8FAFC] text-[#64748B] font-semibold border-b border-[#E2E8F0]">
                <tr>
                  <th className="px-6 py-4">Workstation</th>
                  <th className="px-6 py-4">Evaluated State</th>
                  <th className="px-6 py-4">Safety Decision</th>
                  <th className="px-6 py-4">Why? (Evidence & Explanation)</th>
                  <th className="px-6 py-4">Hardware Presence</th>
                  <th className="px-6 py-4">Confidence</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E2E8F0]">
                {devices.map((device) => {
                  const intel = device.intelligence;
                  const isSafe = intel?.decision !== 'SHUTDOWN_CANDIDATE';
                  const evalTime = intel?.last_evaluated_at ? new Date(intel.last_evaluated_at).toLocaleTimeString() : (device.last_seen_at ? new Date(device.last_seen_at).toLocaleTimeString() : 'Recent');

                  return (
                    <tr key={device.device_id} className="hover:bg-[#F3F6FC] transition-colors">
                      <td className="px-6 py-4">
                        <div className="font-bold text-[#172033]">{device.pc_number}</div>
                        <div className="text-xs text-[#64748B]">{device.lab_name} • {evalTime}</div>
                      </td>
                      <td className="px-6 py-4">
                        <span className="font-semibold text-[#3730A3] bg-[#E8EAFE] px-2.5 py-1 rounded-full border border-[#4338E8]/20">
                          {device.state}
                        </span>
                      </td>
                      <td className="px-6 py-4">
                        <div className="flex items-center gap-1.5 font-bold text-[#172033]">
                          {isSafe ? <ShieldCheck size={16} className="text-[#16A34A]" /> : <ShieldAlert size={16} className="text-[#D97706]" />}
                          <span>{intel?.decision || 'KEEP_ON'}</span>
                        </div>
                      </td>
                      <td className="px-6 py-4 text-[#334155] font-medium max-w-md whitespace-normal">
                        <div className="flex items-start gap-2">
                          <HelpCircle size={15} className="text-[#64748B] mt-0.5 shrink-0" />
                          <div className="text-xs leading-relaxed">
                            <div>{intel?.explanation || intel?.reason || 'Workstation status active based on telemetry.'}</div>
                            {intel?.missing_signals && intel.missing_signals.length > 0 && (
                              <div className="text-[#64748B] mt-0.5 text-[11px]">
                                Missing signals: {intel.missing_signals.join(', ')}
                              </div>
                            )}
                          </div>
                        </div>
                      </td>
                      <td className="px-6 py-4 text-xs font-semibold text-[#334155]">
                        {intel?.presence || 'UNKNOWN'}
                      </td>
                      <td className="px-6 py-4 text-xs text-[#64748B] font-medium">
                        {intel?.confidence != null ? `${Math.round(intel.confidence * 100)}%` : 'Unavailable'}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className="bg-[#FFFFFF] rounded-xl shadow-sm border border-[#E2E8F0] overflow-hidden mt-6">
        <div className="p-6 border-b border-[#E2E8F0] bg-[#F8FAFC] flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 className="text-lg font-bold text-[#172033] flex items-center gap-2">
              <Sparkles size={20} className="text-[#0D9488]" /> Smart Lab Intelligence Summary &amp; Scheduled Pages
            </h2>
            <p className="text-xs text-[#64748B] mt-1">
              Aggregate lab health summary and approved browser pages observed during scheduled practical sessions.
            </p>
          </div>
          <button
            type="button"
            className="policy-btn-primary"
            disabled={summaryLoading}
            onClick={() => void generateSummary()}
          >
            <BrainCircuit size={16} aria-hidden="true" />
            <span>{summaryLoading ? 'Generating…' : 'Generate summary'}</span>
          </button>
        </div>
        <div className="p-6 grid grid-cols-1 md:grid-cols-2 gap-6">
          <div className="border border-[#E2E8F0] bg-[#F8FAFC] rounded-lg p-4">
            <div className="text-xs text-[#64748B] font-semibold uppercase tracking-wider mb-2">
              Lab Health Summary {summaryResult?.model ? `(${summaryResult.model})` : ''}
            </div>
            {summaryError && <p role="alert" className="text-sm text-[#DC2626]">{summaryError}</p>}
            {summaryLoading && <p className="text-sm text-[#64748B]">Generating summary...</p>}
            {!summaryResult && !summaryError && !summaryLoading && (
              <p className="text-sm text-[#64748B]">Generate a summary while workstations are reporting.</p>
            )}
            {summaryResult && (
              <div className="space-y-4">
                <p className="text-sm text-[#172033]" aria-live="polite">{summaryResult.summary}</p>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 pt-2 border-t border-[#E2E8F0]">
                  <ActivityList
                    title="Completed app sessions"
                    entries={summaryResult.applications}
                    empty="No completed app sessions were reported."
                  />
                  <ActivityList
                    title="Browser detections"
                    entries={summaryResult.browsers}
                    empty="No browser detections were reported."
                  />
                </div>
              </div>
            )}
          </div>
          <div className="border border-[#E2E8F0] bg-[#F8FAFC] rounded-lg p-4 space-y-4">
            <div className="flex items-center justify-between">
              <span className="text-xs text-[#64748B] font-semibold uppercase tracking-wider flex items-center gap-1.5">
                <CalendarClock size={14} /> Classes in session
              </span>
              <span className="text-xs font-semibold text-[#172033]">
                {scheduled ? scheduled.sessions.length : '—'}
              </span>
            </div>
            {activityError && <p role="alert" className="text-sm text-[#DC2626]">{activityError}</p>}
            {scheduled && scheduled.sessions.length > 0 ? (
              <ul className="space-y-1 text-sm text-[#172033]">
                {scheduled.sessions.map(({ schedule_id, lab, batch }) => (
                  <li key={schedule_id}>
                    <strong>{batch}</strong> <span className="text-[#64748B]">· {lab}</span>
                  </li>
                ))}
              </ul>
            ) : (
              !activityError && <p className="text-sm text-[#64748B]">No active lab session.</p>
            )}
            <div className="pt-2 border-t border-[#E2E8F0]">
              <div className="text-xs text-[#64748B] font-semibold uppercase tracking-wider mb-2 flex items-center gap-1.5">
                <Globe size={14} /> Pages visited during lab sessions
              </div>
              {scheduled && scheduled.pages.length > 0 ? (
                <ul className="space-y-2 text-sm text-[#172033]">
                  {scheduled.pages.map(({ schedule_id, lab, batch, url, workstations }) => (
                    <li key={`${schedule_id}:${url}`}>
                      <div className="font-semibold">{batch} · {lab}</div>
                      <div className="text-xs text-[#334155] break-all">{url}</div>
                      <div className="text-xs text-[#64748B]">
                        {workstations} {workstations === 1 ? 'workstation' : 'workstations'}
                      </div>
                    </li>
                  ))}
                </ul>
              ) : (
                !activityError && (
                  <p className="text-sm text-[#64748B]">No approved pages were reported during a scheduled session.</p>
                )
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
