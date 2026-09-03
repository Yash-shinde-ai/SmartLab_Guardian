import React, { useState } from 'react';
import { Monitor, Activity, Server, AlertTriangle } from 'lucide-react';
import { AreaChart, Area, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, PieChart, Pie, Cell } from 'recharts';

const utilizationData = [
  { time: '08:00', value: 20 },
  { time: '10:00', value: 65 },
  { time: '12:00', value: 85 },
  { time: '14:00', value: 92 },
  { time: '16:00', value: 78 },
  { time: '18:00', value: 45 },
  { time: '20:00', value: 15 },
];

const stateData = [
  { name: 'Active', value: 45, color: '#3b82f6' },
  { name: 'Idle', value: 20, color: '#94a3b8' },
  { name: 'Background Work', value: 15, color: '#8b5cf6' },
  { name: 'Likely Unused', value: 20, color: '#f59e0b' },
];

export default function DashboardOverview() {
  const [stats] = useState({
    totalLabs: 4,
    totalPcs: 120,
    online: 110,
    offline: 10,
    active: 45,
    idle: 20,
    backgroundWork: 15,
    likelyUnused: 20,
    shutdownCandidates: 5,
    activeWarnings: 2,
  });

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6">
        <StatCard title="Total Labs" value={stats.totalLabs} icon={<Server />} color="text-slate-700" />
        <StatCard title="Total PCs" value={stats.totalPcs} icon={<Monitor />} color="text-slate-700" />
        <StatCard title="Online" value={stats.online} icon={<Activity />} color="text-emerald-600" bg="bg-emerald-50" />
        <StatCard title="Shutdown Candidates" value={stats.shutdownCandidates} icon={<AlertTriangle />} color="text-red-600" bg="bg-red-50" />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 bg-white p-6 rounded-xl shadow-sm border border-slate-200">
          <h2 className="text-lg font-bold text-slate-800 mb-6">Laboratory Utilization (Today)</h2>
          <div className="h-72">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={utilizationData} margin={{ top: 10, right: 10, left: -20, bottom: 0 }}>
                <defs>
                  <linearGradient id="colorValue" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#3b82f6" stopOpacity={0.3}/>
                    <stop offset="95%" stopColor="#3b82f6" stopOpacity={0}/>
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e2e8f0" />
                <XAxis dataKey="time" axisLine={false} tickLine={false} tick={{fill: '#64748b', fontSize: 12}} dy={10} />
                <YAxis axisLine={false} tickLine={false} tick={{fill: '#64748b', fontSize: 12}} />
                <Tooltip 
                  contentStyle={{ borderRadius: '8px', border: 'none', boxShadow: '0 4px 6px -1px rgb(0 0 0 / 0.1)' }}
                  labelStyle={{ color: '#64748b', fontWeight: 600, marginBottom: '4px' }}
                />
                <Area type="monotone" dataKey="value" stroke="#3b82f6" strokeWidth={3} fillOpacity={1} fill="url(#colorValue)" />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="bg-white p-6 rounded-xl shadow-sm border border-slate-200">
          <h2 className="text-lg font-bold text-slate-800 mb-6">Workstation States</h2>
          <div className="h-56 relative">
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie
                  data={stateData}
                  cx="50%"
                  cy="50%"
                  innerRadius={60}
                  outerRadius={80}
                  paddingAngle={5}
                  dataKey="value"
                  stroke="none"
                >
                  {stateData.map((entry, index) => (
                    <Cell key={`cell-${index}`} fill={entry.color} />
                  ))}
                </Pie>
                <Tooltip 
                  contentStyle={{ borderRadius: '8px', border: 'none', boxShadow: '0 4px 6px -1px rgb(0 0 0 / 0.1)' }}
                />
              </PieChart>
            </ResponsiveContainer>
            <div className="absolute inset-0 flex flex-col items-center justify-center pointer-events-none">
              <span className="text-3xl font-bold text-slate-800">{stats.online}</span>
              <span className="text-xs text-slate-500 font-medium">ONLINE</span>
            </div>
          </div>
          <div className="mt-4 space-y-3">
            {stateData.map(state => (
              <div key={state.name} className="flex items-center justify-between text-sm">
                <div className="flex items-center gap-2">
                  <span className="w-3 h-3 rounded-full" style={{ backgroundColor: state.color }}></span>
                  <span className="text-slate-600 font-medium">{state.name}</span>
                </div>
                <span className="font-semibold text-slate-800">{state.value}</span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

function StatCard({ title, value, icon, color = "text-slate-700", bg = "bg-slate-50" }: any) {
  return (
    <div className="bg-white p-6 rounded-xl shadow-sm border border-slate-200 flex flex-col justify-between">
      <div className="flex items-start justify-between mb-4">
        <div className={`p-3 rounded-lg ${bg} ${color}`}>
          {icon && React.cloneElement(icon, { size: 24, strokeWidth: 2 })}
        </div>
      </div>
      <div>
        <div className={`text-3xl font-bold ${color} tracking-tight`}>{value}</div>
        <div className="text-sm font-semibold text-slate-500 mt-1 uppercase tracking-wide">{title}</div>
      </div>
    </div>
  );
}
