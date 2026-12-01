import { useEffect, useState } from 'react';
import { Server, Monitor, Activity, AlertTriangle } from 'lucide-react';
import { ApiClient } from '../services/api';
import type { Lab } from '../types/models';

export default function Laboratories() {
  const [labs, setLabs] = useState<Lab[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadLabs = async () => {
    setLoading(true);
    setError(null);
    try {
      setLabs(await ApiClient.getLabs());
    } catch (loadError) {
      setLabs([]);
      setError(loadError instanceof Error ? loadError.message : 'Unable to load laboratories.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadLabs();
  }, []);

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold text-slate-800">Laboratories Overview</h1>
      </div>

      {loading && <p className="text-slate-500">Loading laboratories...</p>}
      {!loading && error && (
        <div className="space-y-3 text-slate-600">
          <p>Unable to load laboratory data: {error}</p>
          <button type="button" className="empty-action-btn" onClick={() => void loadLabs()}>Retry</button>
        </div>
      )}
      {!loading && !error && labs.length === 0 && <p className="text-slate-500">No laboratories found.</p>}

      {!loading && !error && labs.length > 0 && <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-6">
        {labs.map(lab => (
          <div key={lab.lab_id} className="bg-white rounded-xl shadow-sm border border-slate-200 overflow-hidden hover:shadow-md transition-shadow cursor-pointer">
            <div className="p-6 border-b border-slate-100 flex items-center justify-between bg-slate-50/50">
              <div className="flex items-center gap-3">
                <div className="p-2.5 bg-blue-100 text-blue-700 rounded-lg">
                  <Server size={24} />
                </div>
                <div>
                  <h2 className="text-lg font-bold text-slate-800">{lab.name}</h2>
                  <p className="text-sm text-slate-500 font-medium">{lab.total_devices} Workstations</p>
                </div>
              </div>
            </div>

            <div className="p-6 space-y-4">
              <div className="flex justify-between items-center text-sm">
                <span className="flex items-center gap-2 text-emerald-600 font-semibold">
                  <Activity size={16} /> Online
                </span>
                <span className="font-bold text-slate-800">{lab.online_devices}</span>
              </div>

              <div className="flex justify-between items-center text-sm">
                <span className="flex items-center gap-2 text-slate-500 font-medium">
                  <Monitor size={16} /> Idle
                </span>
                <span className="font-bold text-slate-800">Not available</span>
              </div>

              <div className="flex justify-between items-center text-sm">
                <span className="flex items-center gap-2 text-slate-500 font-medium">
                  <Monitor size={16} /> Description
                </span>
                <span className="max-w-[60%] text-right text-slate-600">{lab.description || 'Not available'}</span>
              </div>

              <div className="flex justify-between items-center text-sm pt-4 border-t border-slate-100">
                <span className="flex items-center gap-2 text-slate-400 font-medium">
                  <AlertTriangle size={16} /> Offline
                </span>
                <span className="font-bold text-slate-500">{lab.total_devices - lab.online_devices}</span>
              </div>
            </div>
          </div>
        ))}
      </div>}
    </div>
  );
}
