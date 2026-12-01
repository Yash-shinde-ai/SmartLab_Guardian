import { useState, useEffect, useCallback } from 'react';
import { FileCheck, Calendar, PowerOff, Bell, History, RefreshCw, AlertTriangle } from 'lucide-react';
import { ApiClient } from '../services/api';
import type { AuditLogItem } from '../types/models';

export function Schedules() {
  return <GenericTablePage title="Schedules" icon={<Calendar />} headers={['Lab', 'Schedule Name', 'Start', 'End', 'Status']} rows={[['AIML LAB 1', 'Standard Weekday', '08:00', '18:00', 'Active']]} />
}

export function Policies() {
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold text-slate-800">Policies</h1>
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
        <div className="bg-white p-6 rounded-xl shadow-sm border border-slate-200">
          <div className="flex items-center gap-2 text-blue-600 mb-4 font-bold text-lg">
            <FileCheck /> Default Policy
          </div>
          <div className="space-y-3 text-sm text-slate-600">
            <div className="flex justify-between"><span>Version:</span> <span className="font-semibold text-slate-800">v1.2</span></div>
            <div className="flex justify-between"><span>Idle Threshold:</span> <span className="font-semibold text-slate-800">15 mins</span></div>
            <div className="flex justify-between"><span>Shutdown Window:</span> <span className="font-semibold text-slate-800">20:00 - 06:00</span></div>
            <div className="flex justify-between"><span>Protected Apps:</span> <span className="font-semibold text-slate-800">Python, Matlab</span></div>
            <div className="flex justify-between border-t border-slate-100 pt-3 mt-3"><span>Status:</span> <span className="font-bold text-emerald-600">Active</span></div>
          </div>
        </div>
      </div>
    </div>
  );
}

export function ShutdownEvents() {
  return <GenericTablePage title="Shutdown Events" icon={<PowerOff />} headers={['Workstation', 'Status', 'Time Remaining', 'Reason', 'Action']} rows={[['PC-12', 'SHUTDOWN PENDING', '42 seconds', 'Inactive after laboratory schedule', 'CANCEL SHUTDOWN']]} />
}

export function Notifications() {
  return <GenericTablePage title="Notifications" icon={<Bell />} headers={['Severity', 'Time', 'Message']} rows={[['High', '2 mins ago', 'Administrator Access Attempt'], ['Medium', '10 mins ago', 'Shutdown Candidate: PC-12']]} />
}

export function AuditLog() {
  const [logs, setLogs] = useState<AuditLogItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadLogs = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const response = await ApiClient.getAuditLogs({ limit: 50, offset: 0 });
      setLogs(Array.isArray(response) ? response : []);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load audit records.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadLogs();
  }, [loadLogs]);

  const rows = logs.map((item) => [
    new Date(item.recorded_at).toLocaleString(),
    item.admin_username || item.admin_id,
    item.action,
    `${item.resource_type}${item.resource_id ? ` (${item.resource_id})` : ''}`,
    item.lab_id || 'All Labs',
    item.result,
  ]);

  return (
    <GenericTablePage
      title="Audit Logs"
      icon={<History />}
      headers={['Timestamp', 'Administrator', 'Action', 'Resource', 'Lab', 'Result']}
      rows={rows}
      loading={loading}
      error={error}
      onRetry={() => void loadLogs()}
      emptyMessage="No audit logs recorded."
      hideAddNew={true}
    />
  );
}

export function Settings() {
  return <div className="p-8 text-slate-500">Settings Configuration (Pending Backend)</div>
}

function GenericTablePage({
  title,
  icon,
  headers,
  rows,
  loading = false,
  error = null,
  onRetry,
  emptyMessage = 'No records found.',
  hideAddNew = false,
}: {
  title: string;
  icon: React.ReactNode;
  headers: string[];
  rows: (string | React.ReactNode)[][];
  loading?: boolean;
  error?: string | null;
  onRetry?: () => void;
  emptyMessage?: string;
  hideAddNew?: boolean;
}) {
  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold text-slate-800 flex items-center gap-3">
          <span className="text-blue-600">{icon}</span> {title}
        </h1>
        {!hideAddNew && (
          <button className="bg-blue-600 text-white px-4 py-2 rounded-lg font-medium shadow-sm hover:bg-blue-700">
            Add New
          </button>
        )}
      </div>

      {loading && (
        <div className="p-12 text-center bg-white rounded-xl shadow-sm border border-slate-200" data-testid="table-loading">
          <div className="inline-block animate-spin text-blue-600 mb-3">
            <RefreshCw size={28} />
          </div>
          <p className="text-sm text-slate-500">Loading {title.toLowerCase()}...</p>
        </div>
      )}

      {!loading && error && (
        <div className="p-6 bg-red-50 rounded-xl border border-red-200 flex flex-col items-center justify-center text-center" data-testid="table-error">
          <AlertTriangle className="text-red-500 mb-2" size={32} />
          <h3 className="text-base font-semibold text-red-800">Unable to load {title.toLowerCase()}</h3>
          <p className="text-sm text-red-600 mt-1 max-w-md">{error}</p>
          {onRetry && (
            <button
              onClick={onRetry}
              className="mt-4 px-4 py-2 bg-red-600 text-white rounded-lg text-sm font-medium hover:bg-red-700 transition-colors shadow-sm"
            >
              Retry
            </button>
          )}
        </div>
      )}

      {!loading && !error && (
        <div className="bg-white rounded-xl shadow-sm border border-slate-200 overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm whitespace-nowrap">
              <thead className="bg-slate-50 text-slate-500 font-semibold border-b border-slate-200">
                <tr>
                  {headers.map((h: string) => (
                    <th key={h} className="px-6 py-4">
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {rows.length === 0 ? (
                  <tr>
                    <td colSpan={headers.length} className="px-6 py-12 text-center text-slate-400" data-testid="table-empty">
                      {emptyMessage}
                    </td>
                  </tr>
                ) : (
                  rows.map((row: (string | React.ReactNode)[], i: number) => (
                    <tr key={i} className="hover:bg-slate-50">
                      {row.map((cell: string | React.ReactNode, j: number) => (
                        <td key={j} className="px-6 py-4 font-medium text-slate-700">
                          {cell === 'Active' ? (
                            <span className="text-emerald-600">{cell}</span>
                          ) : cell === 'CANCEL SHUTDOWN' ? (
                            <button className="text-red-600 font-bold hover:underline">{cell}</button>
                          ) : (
                            cell
                          )}
                        </td>
                      ))}
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
