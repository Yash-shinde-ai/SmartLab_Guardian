import { useEffect, useState } from 'react';
import { Activity, Clock, FileText, Globe, MonitorSmartphone } from 'lucide-react';
import { ApiClient } from '../services/api';
import type { ActivityApplication, DashboardDevice, FileActivity, WebActivity } from '../types/models';

type ActivityTab = 'Applications' | 'Web Activity' | 'File Activity' | 'Sessions';

function formatDate(value: string | null | undefined): string {
    return value ? new Date(value).toLocaleString() : 'Not reported';
}

export default function StudentActivity() {
    const [devices, setDevices] = useState<DashboardDevice[]>([]);
    const [deviceId, setDeviceId] = useState('');
    const [activeTab, setActiveTab] = useState<ActivityTab>('Applications');
    const [applications, setApplications] = useState<ActivityApplication[]>([]);
    const [webActivity, setWebActivity] = useState<WebActivity[]>([]);
    const [fileActivity, setFileActivity] = useState<FileActivity[]>([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);
    const tabs: ActivityTab[] = ['Applications', 'Web Activity', 'File Activity', 'Sessions'];

    useEffect(() => {
        const requestedDevice = new URLSearchParams(window.location.search).get('device');
        void ApiClient.getDevices().then((result) => {
            setDevices(result);
            const matched = requestedDevice
                ? result.find((item) => item.device_id === requestedDevice)?.device_id
                : undefined;
            setDeviceId(matched || result[0]?.device_id || '');
        }).catch((loadError) => {
            setError(loadError instanceof Error ? loadError.message : 'Unable to load devices.');
        }).finally(() => setLoading(false));
    }, []);

    useEffect(() => {
        if (!deviceId || activeTab === 'Sessions') return;
        setLoading(true);
        setError(null);
        const request = activeTab === 'Applications'
            ? ApiClient.getApplications(deviceId).then(setApplications)
            : activeTab === 'Web Activity'
                ? ApiClient.getWebActivity(deviceId).then(setWebActivity)
                : ApiClient.getFileActivity(deviceId).then(setFileActivity);
        void request.catch((loadError) => setError(loadError instanceof Error ? loadError.message : 'Unable to load activity.')).finally(() => setLoading(false));
    }, [activeTab, deviceId]);

    const selectedDevice = devices.find((device) => device.device_id === deviceId);
    const empty = !loading && !error && ((activeTab === 'Applications' && applications.length === 0) || (activeTab === 'Web Activity' && webActivity.length === 0) || (activeTab === 'File Activity' && fileActivity.length === 0));

    return <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-4"><div><h1 className="text-2xl font-bold text-slate-800">Workstation Activity</h1><p className="text-sm text-slate-500">Activity reported for a registered workstation.</p></div><label className="flex items-center gap-2 text-sm font-medium text-slate-600"><MonitorSmartphone size={16} /><select value={deviceId} onChange={(event) => setDeviceId(event.target.value)} disabled={devices.length === 0} className="rounded-md border border-slate-300 bg-white px-3 py-2"><option value="">Select workstation</option>{devices.map((device) => <option key={device.device_id} value={device.device_id}>{device.pc_number} - {device.lab_name}</option>)}</select></label></div>
        <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm"><div className="flex overflow-x-auto border-b border-slate-200 bg-slate-50/50">{tabs.map((tab) => <button key={tab} type="button" onClick={() => setActiveTab(tab)} className={`whitespace-nowrap border-b-2 px-6 py-4 text-sm font-semibold ${activeTab === tab ? 'border-blue-600 bg-white text-blue-700' : 'border-transparent text-slate-500'}`}>{tab}</button>)}</div>
            <div className="p-6">
                {loading && <div className="flex items-center gap-2 text-slate-500"><Activity size={18} /> Loading activity...</div>}
                {!loading && error && <div className="text-slate-600">Unable to load activity: {error}</div>}
                {!loading && !error && !deviceId && <div className="text-slate-500">No registered workstation is available.</div>}
                {!loading && !error && activeTab === 'Sessions' && <div className="flex items-center gap-2 text-slate-500"><Clock size={18} /> Session history is not provided by the current backend API.</div>}
                {empty && <div className="text-slate-500">No {activeTab.toLowerCase()} reported for {selectedDevice?.pc_number || 'this workstation'}.</div>}
                {!loading && !error && activeTab === 'Applications' && applications.length > 0 && <table className="w-full text-left text-sm"><thead className="border-b border-slate-200 text-slate-500"><tr><th className="px-4 py-3">Process</th><th className="px-4 py-3">Started</th><th className="px-4 py-3">Ended</th><th className="px-4 py-3">Duration</th></tr></thead><tbody className="divide-y divide-slate-100">{applications.map((item) => <tr key={item.event_id}><td className="px-4 py-3 font-semibold text-slate-800">{item.process_name}</td><td className="px-4 py-3 text-slate-500">{formatDate(item.started_at)}</td><td className="px-4 py-3 text-slate-500">{formatDate(item.ended_at)}</td><td className="px-4 py-3 text-slate-600">{item.duration_seconds == null ? 'Not reported' : `${Math.round(item.duration_seconds / 60)} min`}</td></tr>)}</tbody></table>}
                {!loading && !error && activeTab === 'Web Activity' && webActivity.length > 0 && <table className="w-full text-left text-sm"><thead className="border-b border-slate-200 text-slate-500"><tr><th className="px-4 py-3"><Globe size={15} /></th><th className="px-4 py-3">Browser</th><th className="px-4 py-3">Domain</th><th className="px-4 py-3">Timestamp</th></tr></thead><tbody className="divide-y divide-slate-100">{webActivity.map((item) => <tr key={item.event_id}><td className="px-4 py-3 text-slate-500">Web</td><td className="px-4 py-3 text-slate-700">{item.browser}</td><td className="px-4 py-3 text-slate-700">{item.domain || 'Not reported'}</td><td className="px-4 py-3 text-slate-500">{formatDate(item.timestamp)}</td></tr>)}</tbody></table>}
                {!loading && !error && activeTab === 'File Activity' && fileActivity.length > 0 && <table className="w-full text-left text-sm"><thead className="border-b border-slate-200 text-slate-500"><tr><th className="px-4 py-3"><FileText size={15} /></th><th className="px-4 py-3">Operation</th><th className="px-4 py-3">Extension</th><th className="px-4 py-3">Process</th><th className="px-4 py-3">Timestamp</th></tr></thead><tbody className="divide-y divide-slate-100">{fileActivity.map((item) => <tr key={item.event_id}><td className="px-4 py-3 text-slate-500">File event</td><td className="px-4 py-3 text-slate-700">{item.operation}</td><td className="px-4 py-3 text-slate-700">{item.file_extension || 'Not reported'}</td><td className="px-4 py-3 text-slate-700">{item.process_name || 'Not reported'}</td><td className="px-4 py-3 text-slate-500">{formatDate(item.timestamp)}</td></tr>)}</tbody></table>}
            </div>
        </div>
    </div>;
}
