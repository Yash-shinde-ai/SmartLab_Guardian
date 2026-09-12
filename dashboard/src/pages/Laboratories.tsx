import { Server, Monitor, Activity, AlertTriangle, Cpu } from 'lucide-react';

const mockLabs = [
  { id: 'L1', name: 'AIML LAB 1', totalPcs: 30, online: 27, idle: 2, backgroundWork: 1, offline: 3 },
  { id: 'L2', name: 'CYBER LAB', totalPcs: 40, online: 38, idle: 0, backgroundWork: 5, offline: 2 },
  { id: 'L3', name: 'DATA SCIENCE LAB', totalPcs: 25, online: 20, idle: 10, backgroundWork: 2, offline: 5 },
  { id: 'L4', name: 'GENERAL COMP 1', totalPcs: 50, online: 48, idle: 15, backgroundWork: 0, offline: 2 },
];

export default function Laboratories() {
  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold text-slate-800">Laboratories Overview</h1>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-6">
        {mockLabs.map(lab => (
          <div key={lab.id} className="bg-white rounded-xl shadow-sm border border-slate-200 overflow-hidden hover:shadow-md transition-shadow cursor-pointer">
            <div className="p-6 border-b border-slate-100 flex items-center justify-between bg-slate-50/50">
              <div className="flex items-center gap-3">
                <div className="p-2.5 bg-blue-100 text-blue-700 rounded-lg">
                  <Server size={24} />
                </div>
                <div>
                  <h2 className="text-lg font-bold text-slate-800">{lab.name}</h2>
                  <p className="text-sm text-slate-500 font-medium">{lab.totalPcs} Workstations</p>
                </div>
              </div>
            </div>
            
            <div className="p-6 space-y-4">
              <div className="flex justify-between items-center text-sm">
                <span className="flex items-center gap-2 text-emerald-600 font-semibold">
                  <Activity size={16} /> Online
                </span>
                <span className="font-bold text-slate-800">{lab.online}</span>
              </div>
              
              <div className="flex justify-between items-center text-sm">
                <span className="flex items-center gap-2 text-slate-500 font-medium">
                  <Monitor size={16} /> Idle
                </span>
                <span className="font-bold text-slate-800">{lab.idle}</span>
              </div>
              
              <div className="flex justify-between items-center text-sm">
                <span className="flex items-center gap-2 text-purple-600 font-medium">
                  <Cpu size={16} /> Background Work
                </span>
                <span className="font-bold text-slate-800">{lab.backgroundWork}</span>
              </div>
              
              <div className="flex justify-between items-center text-sm pt-4 border-t border-slate-100">
                <span className="flex items-center gap-2 text-slate-400 font-medium">
                  <AlertTriangle size={16} /> Offline
                </span>
                <span className="font-bold text-slate-500">{lab.offline}</span>
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
