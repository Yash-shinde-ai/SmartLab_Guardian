import { useCallback, useEffect, useState } from 'react';
import { BrainCircuit, ShieldCheck, HelpCircle, Activity, ShieldAlert, MonitorSmartphone, TriangleAlert } from 'lucide-react';
import { ApiClient } from '../services/api';
import { useWebSocket } from '../hooks/useWebSocket';
import type { DashboardDevice } from '../types/models';
import type { WSEvent } from '../types/events';

export default function WorkstationIntelligence() {
  const [devices, setDevices] = useState<DashboardDevice[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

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

  const handleWSEvent = useCallback((event: WSEvent) => {
    const targetDeviceId = event.device_id || event.data?.device_id;
    if (!targetDeviceId) return;
    setDevices((current) => {
      if (event.type === 'device.offline') {
        return current.map((device) => device.device_id === targetDeviceId ? { ...device, state: 'OFFLINE' } : device);
      }
      if (event.type === 'device.online') {
        return current.map((device) => device.device_id === targetDeviceId ? { ...device, last_seen_at: event.data?.last_seen_at ?? device.last_seen_at } : device);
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
          return {
            ...device,
            state: event.data.state,
            intelligence: event.data.intelligence ?? (device.intelligence ? { ...device.intelligence, state: event.data.state, explanation: event.data.explanation ?? event.data.reason } : null)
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
          <h1 className="text-2xl font-bold text-slate-800">Intelligence & Decision Engine</h1>
          <p className="text-sm text-slate-500">Real-time explainable workstation states, safety rules, and workload protections.</p>
        </div>
        <div className="flex gap-4">
          <div className="bg-white border border-slate-200 rounded-lg px-4 py-2 flex items-center gap-3 shadow-sm">
            <BrainCircuit className="text-purple-600" size={20} />
            <div>
              <div className="text-xs text-slate-500 font-semibold uppercase tracking-wider">Engine Status</div>
              <div className="text-sm font-bold text-slate-800">Rule & Policy Engine ({connectionStatus})</div>
            </div>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        <div className="bg-gradient-to-br from-indigo-500 to-purple-600 rounded-xl p-6 text-white shadow-md">
          <div className="flex items-center gap-3 mb-4">
            <BrainCircuit size={28} />
            <h2 className="text-xl font-bold">Explainable State Classification</h2>
          </div>
          <p className="text-indigo-100 mb-6 text-sm leading-relaxed">
            Evaluates multi-signal telemetry (keyboard/mouse idle duration, CPU, RAM, disk, presence, and process execution). Workstations with insufficient or stale signals fail-safe to UNKNOWN.
          </p>
          <div className="bg-white/10 rounded-lg p-4 border border-white/20">
            <div className="text-xs text-indigo-200 uppercase font-bold tracking-wider mb-1">State Evaluation Mode</div>
            <div className="text-xl font-bold">Deterministic Safety Rules</div>
          </div>
        </div>

        <div className="bg-gradient-to-br from-emerald-500 to-teal-600 rounded-xl p-6 text-white shadow-md">
          <div className="flex items-center gap-3 mb-4">
            <ShieldCheck size={28} />
            <h2 className="text-xl font-bold">Safety Engine & Protections</h2>
          </div>
          <p className="text-emerald-100 mb-6 text-sm leading-relaxed">
            The safety arbiter of action. Enforces administrator policies, evaluates protected workloads (Python, MATLAB, builds, renders), and guarantees that active student work is never disrupted.
          </p>
          <div className="bg-white/10 rounded-lg p-4 border border-white/20">
            <div className="text-xs text-emerald-200 uppercase font-bold tracking-wider mb-1">Actual Shutdown Execution</div>
            <div className="text-xl font-bold text-emerald-100">Strictly Disabled (Safety Lock)</div>
          </div>
        </div>
      </div>

      <div className="bg-white rounded-xl shadow-sm border border-slate-200 overflow-hidden mt-6">
        <div className="p-6 border-b border-slate-100 bg-slate-50/50 flex items-center justify-between">
          <h2 className="text-lg font-bold text-slate-800 flex items-center gap-2">
            <Activity size={20} className="text-blue-600" /> Live Workstation Decisions
          </h2>
          <span className="text-xs font-semibold text-slate-500">{devices.length} Workstation{devices.length === 1 ? '' : 's'} Reported</span>
        </div>

        {loading && (
          <div className="p-8 text-center text-slate-500">
            <MonitorSmartphone className="mx-auto mb-2 text-slate-400 animate-pulse" size={32} />
            <div className="font-semibold">Loading Workstation Intelligence...</div>
          </div>
        )}

        {!loading && error && (
          <div className="p-8 text-center text-slate-600">
            <TriangleAlert className="mx-auto mb-2 text-amber-500" size={32} />
            <div className="font-semibold text-slate-800 mb-1">Unable to load intelligence data</div>
            <p className="text-sm text-slate-500 mb-3">{error}</p>
            <button type="button" className="empty-action-btn" onClick={() => void loadData()}>Retry</button>
          </div>
        )}

        {!loading && !error && devices.length === 0 && (
          <div className="p-8 text-center text-slate-500">
            <MonitorSmartphone className="mx-auto mb-2 text-slate-400" size={32} />
            <div className="font-semibold">No registered workstations reporting</div>
          </div>
        )}

        {!loading && !error && devices.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm whitespace-nowrap">
              <thead className="bg-slate-50 text-slate-500 font-semibold border-b border-slate-200">
                <tr>
                  <th className="px-6 py-4">Workstation</th>
                  <th className="px-6 py-4">Evaluated State</th>
                  <th className="px-6 py-4">Safety Decision</th>
                  <th className="px-6 py-4">Why? (Evidence & Explanation)</th>
                  <th className="px-6 py-4">Hardware Presence</th>
                  <th className="px-6 py-4">Confidence</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {devices.map((device) => {
                  const intel = device.intelligence;
                  const isSafe = intel?.decision !== 'SHUTDOWN_CANDIDATE';
                  const evalTime = intel?.last_evaluated_at ? new Date(intel.last_evaluated_at).toLocaleTimeString() : (device.last_seen_at ? new Date(device.last_seen_at).toLocaleTimeString() : 'Recent');

                  return (
                    <tr key={device.device_id} className="hover:bg-slate-50 transition-colors">
                      <td className="px-6 py-4">
                        <div className="font-bold text-slate-800">{device.pc_number}</div>
                        <div className="text-xs text-slate-400">{device.lab_name} • {evalTime}</div>
                      </td>
                      <td className="px-6 py-4">
                        <span className="font-semibold text-purple-700 bg-purple-50 px-2.5 py-1 rounded-full border border-purple-200">
                          {device.state}
                        </span>
                      </td>
                      <td className="px-6 py-4">
                        <div className="flex items-center gap-1.5 font-bold text-slate-700">
                          {isSafe ? <ShieldCheck size={16} className="text-emerald-500" /> : <ShieldAlert size={16} className="text-amber-500" />}
                          <span>{intel?.decision || 'KEEP_ON'}</span>
                        </div>
                      </td>
                      <td className="px-6 py-4 text-slate-600 font-medium max-w-md whitespace-normal">
                        <div className="flex items-start gap-2">
                          <HelpCircle size={15} className="text-slate-400 mt-0.5 shrink-0" />
                          <div className="text-xs leading-relaxed">
                            <div>{intel?.explanation || intel?.reason || 'Workstation status active based on telemetry.'}</div>
                            {intel?.missing_signals && intel.missing_signals.length > 0 && (
                              <div className="text-slate-400 mt-0.5 text-[11px]">
                                Missing signals: {intel.missing_signals.join(', ')}
                              </div>
                            )}
                          </div>
                        </div>
                      </td>
                      <td className="px-6 py-4 text-xs font-semibold text-slate-500">
                        {intel?.presence || 'UNKNOWN'}
                      </td>
                      <td className="px-6 py-4 text-xs text-slate-400 font-medium">
                        Unavailable (not fabricated)
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
