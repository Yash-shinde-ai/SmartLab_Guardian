import React, { useState, useEffect, useCallback } from 'react';
import { Monitor, Activity, Server, Clock, AlertTriangle, RefreshCw } from 'lucide-react';
import { ResponsiveContainer, PieChart, Pie, Cell, Tooltip } from 'recharts';
import { ApiClient } from '../services/api';
import { useWebSocket } from '../hooks/useWebSocket';
import type { DashboardStats } from '../types/models';
import type { WSEvent } from '../types/events';

export default function DashboardOverview() {
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadStats = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await ApiClient.getDashboardStats();
      setStats(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load dashboard statistics.');
    } finally {
      setLoading(false);
    }
  }, []);

  const handleWSEvent = useCallback((_event: WSEvent) => {
    void ApiClient.getDashboardStats().then((data) => setStats(data)).catch(() => {});
  }, []);

  useWebSocket(handleWSEvent);

  useEffect(() => {
    void loadStats();
    const timer = setInterval(() => {
      void ApiClient.getDashboardStats().then((data) => setStats(data)).catch(() => {});
    }, 10000);
    return () => clearInterval(timer);
  }, [loadStats]);

  const stateData = stats
    ? [
        { name: 'Active', value: stats.active_workstations, color: '#3b82f6' },
        { name: 'Idle', value: stats.idle_workstations, color: '#f59e0b' },
        { name: 'Offline', value: stats.offline_workstations, color: '#94a3b8' },
      ].filter((s) => s.value > 0)
    : [];

  const totalStateCount = stateData.reduce((acc, curr) => acc + curr.value, 0);

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-slate-800">Dashboard Overview</h1>
          <p className="text-sm text-slate-500 mt-1">Real-time laboratory infrastructure metrics and operational status</p>
        </div>
        <button
          onClick={() => void loadStats()}
          disabled={loading}
          className="flex items-center gap-2 px-3 py-2 text-sm font-medium text-slate-700 bg-white border border-slate-300 rounded-lg hover:bg-slate-50 disabled:opacity-50 transition-colors shadow-sm"
          title="Refresh statistics"
        >
          <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
          Refresh
        </button>
      </div>

      {loading && (
        <div className="p-12 text-center bg-white rounded-xl shadow-sm border border-slate-200" data-testid="dashboard-loading">
          <div className="inline-block animate-spin text-blue-600 mb-3">
            <RefreshCw size={28} />
          </div>
          <h3 className="text-base font-semibold text-slate-800">Loading statistics</h3>
          <p className="text-sm text-slate-500 mt-1">Retrieving the latest lab and workstation metrics...</p>
        </div>
      )}

      {!loading && error && (
        <div className="p-6 bg-red-50 rounded-xl border border-red-200 flex flex-col items-center justify-center text-center" data-testid="dashboard-error">
          <AlertTriangle className="text-red-500 mb-2" size={32} />
          <h3 className="text-base font-semibold text-red-800">Unable to load dashboard statistics</h3>
          <p className="text-sm text-red-600 mt-1 max-w-md">{error}</p>
          <button
            onClick={() => void loadStats()}
            className="mt-4 px-4 py-2 bg-red-600 text-white rounded-lg text-sm font-medium hover:bg-red-700 transition-colors shadow-sm"
          >
            Retry
          </button>
        </div>
      )}

      {!loading && !error && stats && (
        <>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6">
            <StatCard
              title="Total Labs"
              value={stats.total_labs}
              icon={<Server />}
              color="text-slate-700"
              bg="bg-slate-50"
            />
            <StatCard
              title="Total PCs"
              value={stats.total_workstations}
              icon={<Monitor />}
              color="text-blue-600"
              bg="bg-blue-50"
            />
            <StatCard
              title="Online"
              value={stats.online_workstations}
              icon={<Activity />}
              color="text-emerald-600"
              bg="bg-emerald-50"
            />
            <StatCard
              title="Idle"
              value={stats.idle_workstations}
              icon={<Clock />}
              color="text-amber-600"
              bg="bg-amber-50"
            />
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            <div className="bg-white p-6 rounded-xl shadow-sm border border-slate-200">
              <h2 className="text-lg font-bold text-slate-800 mb-6">Workstation States</h2>
              {totalStateCount === 0 ? (
                <div className="h-56 flex flex-col items-center justify-center text-center text-slate-400" data-testid="empty-states">
                  <Monitor size={36} className="mb-2 opacity-50" />
                  <p className="text-sm font-medium">No workstations registered</p>
                  <p className="text-xs text-slate-400 mt-1">Connect laboratory workstations to view live state distribution.</p>
                </div>
              ) : (
                <>
                  <div className="h-56 relative">
                    <ResponsiveContainer width="100%" height="100%">
                      <PieChart>
                        <Pie
                          data={stateData}
                          cx="50%"
                          cy="50%"
                          innerRadius={60}
                          outerRadius={80}
                          paddingAngle={stateData.length > 1 ? 5 : 0}
                          dataKey="value"
                          stroke="none"
                        >
                          {stateData.map((entry, index) => (
                            <Cell key={`cell-${index}`} fill={entry.color} />
                          ))}
                        </Pie>
                        <Tooltip
                          contentStyle={{
                            borderRadius: '8px',
                            border: 'none',
                            boxShadow: '0 4px 6px -1px rgb(0 0 0 / 0.1)',
                          }}
                        />
                      </PieChart>
                    </ResponsiveContainer>
                    <div className="absolute inset-0 flex flex-col items-center justify-center pointer-events-none">
                      <span className="text-3xl font-bold text-slate-800">{stats.online_workstations}</span>
                      <span className="text-xs text-slate-500 font-medium">ONLINE</span>
                    </div>
                  </div>
                  <div className="mt-4 space-y-3">
                    {stateData.map((state) => (
                      <div key={state.name} className="flex items-center justify-between text-sm">
                        <div className="flex items-center gap-2">
                          <span className="w-3 h-3 rounded-full" style={{ backgroundColor: state.color }}></span>
                          <span className="text-slate-600 font-medium">{state.name}</span>
                        </div>
                        <span className="font-semibold text-slate-800">{state.value}</span>
                      </div>
                    ))}
                  </div>
                </>
              )}
            </div>

            <div className="lg:col-span-2 bg-white p-6 rounded-xl shadow-sm border border-slate-200 flex flex-col justify-between">
              <div>
                <h2 className="text-lg font-bold text-slate-800 mb-2">Energy & Sustainability Metrics</h2>
                <p className="text-sm text-slate-500 mb-6">Automated energy-saving calculations based on verified shutdown policies</p>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 mb-6">
                  <div className="p-4 rounded-lg bg-slate-50 border border-slate-100">
                    <div className="text-xs font-semibold text-slate-500 uppercase tracking-wider">Energy Saved</div>
                    <div className="text-2xl font-bold text-slate-800 mt-2">
                      {stats.energy_savings_kwh !== null ? `${stats.energy_savings_kwh} kWh` : 'Unavailable'}
                    </div>
                    <div className="text-xs text-slate-400 mt-1">
                      {stats.energy_savings_kwh !== null ? 'Measured from shutdown controller' : 'Requires telemetry energy model calculation'}
                    </div>
                  </div>

                  <div className="p-4 rounded-lg bg-slate-50 border border-slate-100">
                    <div className="text-xs font-semibold text-slate-500 uppercase tracking-wider">Carbon Offset</div>
                    <div className="text-2xl font-bold text-slate-800 mt-2">
                      {stats.carbon_savings_kg !== null ? `${stats.carbon_savings_kg} kg` : 'Unavailable'}
                    </div>
                    <div className="text-xs text-slate-400 mt-1">
                      {stats.carbon_savings_kg !== null ? 'Equivalent CO₂ reduction' : 'Requires telemetry energy model calculation'}
                    </div>
                  </div>
                </div>
              </div>

              <div className="p-4 bg-blue-50 border border-blue-100 rounded-lg text-sm text-blue-800">
                <span className="font-semibold">Operational Status: </span>
                {stats.total_workstations === 0
                  ? 'No devices enrolled. Register workstations via the agent service to begin telemetry tracking.'
                  : `${stats.online_workstations} of ${stats.total_workstations} workstations currently online across ${stats.total_labs} authorized laboratory facilities.`}
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}

function StatCard({ title, value, icon, color = 'text-slate-700', bg = 'bg-slate-50' }: {
  title: string;
  value: number | string;
  icon?: React.ReactNode;
  color?: string;
  bg?: string;
}) {
  return (
    <div className="bg-white p-6 rounded-xl shadow-sm border border-slate-200 flex flex-col justify-between">
      <div className="flex items-start justify-between mb-4">
        <div className={`p-3 rounded-lg ${bg} ${color}`}>
          {icon && React.isValidElement(icon) ? React.cloneElement(icon as React.ReactElement<{ size?: number; strokeWidth?: number }>, { size: 24, strokeWidth: 2 }) : null}
        </div>
      </div>
      <div>
        <div className={`text-3xl font-bold ${color} tracking-tight`}>{value}</div>
        <div className="text-sm font-semibold text-slate-500 mt-1 uppercase tracking-wide">{title}</div>
      </div>
    </div>
  );
}
