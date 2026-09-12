import { useState } from 'react';
import { Activity, Globe, FolderOpen, Clock } from 'lucide-react';

const mockApps = [
  { id: 1, app: 'Visual Studio Code', category: 'Development', start: '10:15 AM', end: '11:45 AM', duration: '1h 30m' },
  { id: 2, app: 'Google Chrome', category: 'Browser', start: '10:20 AM', end: '11:45 AM', duration: '1h 25m' },
  { id: 3, app: 'Python 3.10', category: 'Development', start: '10:45 AM', end: '11:30 AM', duration: '45m' },
];

export default function StudentActivity() {
  const [activeTab, setActiveTab] = useState('Applications');
  const tabs = ['Applications', 'Web Activity', 'File Activity', 'Sessions'];

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold text-slate-800">Student Activity Audit</h1>
      </div>

      <div className="bg-white rounded-xl shadow-sm border border-slate-200 overflow-hidden">
        {/* Tabs */}
        <div className="flex border-b border-slate-200 bg-slate-50/50">
          {tabs.map(tab => (
            <button 
              key={tab}
              onClick={() => setActiveTab(tab)}
              className={`px-6 py-4 text-sm font-semibold border-b-2 transition-colors ${activeTab === tab ? 'border-blue-600 text-blue-700 bg-white' : 'border-transparent text-slate-500 hover:text-slate-700 hover:bg-slate-100'}`}
            >
              <div className="flex items-center gap-2">
                {tab === 'Applications' && <Activity size={18} />}
                {tab === 'Web Activity' && <Globe size={18} />}
                {tab === 'File Activity' && <FolderOpen size={18} />}
                {tab === 'Sessions' && <Clock size={18} />}
                {tab}
              </div>
            </button>
          ))}
        </div>

        {/* Content */}
        <div className="p-6">
          {activeTab === 'Applications' && (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm whitespace-nowrap">
                <thead className="bg-slate-50 text-slate-500 font-semibold border-b border-slate-200">
                  <tr>
                    <th className="px-6 py-4 rounded-tl-lg">Application</th>
                    <th className="px-6 py-4">Category</th>
                    <th className="px-6 py-4">Start Time</th>
                    <th className="px-6 py-4">End Time</th>
                    <th className="px-6 py-4 rounded-tr-lg">Duration</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 border-b border-slate-100">
                  {mockApps.map(app => (
                    <tr key={app.id} className="hover:bg-slate-50 transition-colors">
                      <td className="px-6 py-4 font-semibold text-slate-800">{app.app}</td>
                      <td className="px-6 py-4 text-slate-600 font-medium">
                        <span className="bg-slate-100 text-slate-600 px-2.5 py-1 rounded-md text-xs">{app.category}</span>
                      </td>
                      <td className="px-6 py-4 text-slate-500">{app.start}</td>
                      <td className="px-6 py-4 text-slate-500">{app.end}</td>
                      <td className="px-6 py-4 text-slate-700 font-medium">{app.duration}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          
          {activeTab !== 'Applications' && (
            <div className="h-48 flex items-center justify-center text-slate-400 font-medium border-2 border-dashed border-slate-200 rounded-lg bg-slate-50">
              Select a specific workstation in the Computers view to see {activeTab.toLowerCase()} data.
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
