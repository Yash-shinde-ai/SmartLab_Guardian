import { BrainCircuit, ShieldCheck, HelpCircle, Activity, ShieldAlert } from 'lucide-react';

const mockPredictions = [
  { pc: 'PC-07', time: 'Just now', prediction: 'LIKELY UNUSED', confidence: '89%', safetyDecision: 'KEEP ON', reason: 'Protected workload active (Python.exe)' },
  { pc: 'PC-12', time: '2 mins ago', prediction: 'LIKELY UNUSED', confidence: '94%', safetyDecision: 'SHUTDOWN PENDING', reason: 'Inactive beyond schedule limits' },
  { pc: 'PC-03', time: '15 mins ago', prediction: 'BACKGROUND WORK', confidence: '78%', safetyDecision: 'KEEP ON', reason: 'Sustained CPU usage (45%)' },
];

export default function WorkstationIntelligence() {
  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold text-slate-800">Intelligence & Decision Engine</h1>
        <div className="flex gap-4">
          <div className="bg-white border border-slate-200 rounded-lg px-4 py-2 flex items-center gap-3 shadow-sm">
            <BrainCircuit className="text-purple-600" size={20} />
            <div>
              <div className="text-xs text-slate-500 font-semibold uppercase tracking-wider">ML Model Status</div>
              <div className="text-sm font-bold text-slate-800">v2.1.4 (Active)</div>
            </div>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        <div className="bg-gradient-to-br from-indigo-500 to-purple-600 rounded-xl p-6 text-white shadow-md">
          <div className="flex items-center gap-3 mb-4">
            <BrainCircuit size={28} />
            <h2 className="text-xl font-bold">Predictive AI Model</h2>
          </div>
          <p className="text-indigo-100 mb-6">
            Analyzes telemetry, file activity, and presence to predict if a workstation is actively serving a student, performing background tasks, or genuinely unused.
          </p>
          <div className="bg-white/10 rounded-lg p-4 border border-white/20">
            <div className="text-xs text-indigo-200 uppercase font-bold tracking-wider mb-1">Target Accuracy</div>
            <div className="text-3xl font-bold">96.5%</div>
          </div>
        </div>

        <div className="bg-gradient-to-br from-emerald-500 to-teal-600 rounded-xl p-6 text-white shadow-md">
          <div className="flex items-center gap-3 mb-4">
            <ShieldCheck size={28} />
            <h2 className="text-xl font-bold">Safety Engine</h2>
          </div>
          <p className="text-emerald-100 mb-6">
            The final arbiter of action. Enforces administrator policies, evaluates protected workloads, and guarantees that no active work is disrupted.
          </p>
          <div className="bg-white/10 rounded-lg p-4 border border-white/20">
            <div className="text-xs text-emerald-200 uppercase font-bold tracking-wider mb-1">False Positives Prevented</div>
            <div className="text-3xl font-bold">142</div>
          </div>
        </div>
      </div>

      <div className="bg-white rounded-xl shadow-sm border border-slate-200 overflow-hidden mt-6">
        <div className="p-6 border-b border-slate-100 bg-slate-50/50 flex items-center justify-between">
          <h2 className="text-lg font-bold text-slate-800 flex items-center gap-2">
            <Activity size={20} className="text-blue-600" /> Recent Engine Decisions
          </h2>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm whitespace-nowrap">
            <thead className="bg-slate-50 text-slate-500 font-semibold border-b border-slate-200">
              <tr>
                <th className="px-6 py-4">Workstation</th>
                <th className="px-6 py-4">Time</th>
                <th className="px-6 py-4">AI Prediction</th>
                <th className="px-6 py-4">Safety Engine Decision</th>
                <th className="px-6 py-4">Why?</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {mockPredictions.map((row, i) => (
                <tr key={i} className="hover:bg-slate-50 transition-colors">
                  <td className="px-6 py-4 font-bold text-slate-800">{row.pc}</td>
                  <td className="px-6 py-4 text-slate-500">{row.time}</td>
                  <td className="px-6 py-4">
                    <div className="flex items-center gap-2">
                      <span className="font-semibold text-purple-700 bg-purple-50 px-2 py-1 rounded border border-purple-100">{row.prediction}</span>
                      <span className="text-xs text-slate-400 font-medium">{row.confidence}</span>
                    </div>
                  </td>
                  <td className="px-6 py-4">
                    <div className="flex items-center gap-2 font-bold text-slate-700">
                      {row.safetyDecision === 'KEEP ON' ? <ShieldCheck size={16} className="text-emerald-500" /> : <ShieldAlert size={16} className="text-red-500" />}
                      {row.safetyDecision}
                    </div>
                  </td>
                  <td className="px-6 py-4 text-slate-600 font-medium">
                    <div className="flex items-center gap-2">
                      <HelpCircle size={16} className="text-slate-400" />
                      {row.reason}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
