import { useState, useEffect, useCallback } from 'react';
import { Navigate } from 'react-router-dom';
import { History, RefreshCw, AlertTriangle } from 'lucide-react';
import { ApiClient } from '../services/api';
import type { AuditLogItem } from '../types/models';

export function ShutdownEvents() {
  return (
    <main className="space-y-3" aria-labelledby="shutdown-heading">
      <h1 id="shutdown-heading" className="text-2xl font-bold text-slate-800">Shutdown</h1>
      <p role="status" className="rounded-xl border border-slate-200 bg-white p-6 text-slate-600 shadow-sm">
        Shutdown execution is disabled in this pilot.
      </p>
    </main>
  );
}

export function Notifications() {
  return <Navigate to="/alerts" replace />;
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
    />
  );
}

export function Settings() {
  return (
    <main className="space-y-6" aria-labelledby="pilot-scope-heading">
      <header>
        <h1 id="pilot-scope-heading" className="text-2xl font-bold text-slate-800">Pilot scope &amp; limitations</h1>
        <p className="mt-1 text-sm text-slate-600">
          Read-only summary of active monitoring capabilities, privacy rules, retention defaults, and
          capabilities not provided by this pilot.
        </p>
      </header>

      <section
        aria-labelledby="pilot-security-scope-heading"
        className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm"
      >
        <h2 id="pilot-security-scope-heading" className="text-base font-semibold text-slate-800">
          Active Security &amp; Activity Monitoring Scope
        </h2>
        <ul className="mt-3 list-disc space-y-2.5 pl-6 text-slate-700">
          <li>
            Application usage and restricted-application process-name detection are active on
            enrolled workstations in both general Student Mode and scheduled lab sessions (matching
            is process-name only and can be bypassed by renaming an executable).
          </li>
          <li>
            Login-event monitoring and verified student-to-session-to-workstation identity mapping
            are not yet active.
          </li>
          <li>
            Workstation OS usernames recorded on security events are visible only to Lab
            Administrators (LAB_ADMIN) and Super Administrators (SUPER_ADMIN); usernames are hidden
            for FACULTY accounts.
          </li>
          <li>
            Security events are retained for 30 days by default before automated cleanup.
          </li>
        </ul>
      </section>

      <section
        aria-labelledby="pilot-disabled-scope-heading"
        className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm"
      >
        <h2 id="pilot-disabled-scope-heading" className="text-base font-semibold text-slate-800">
          Pilot Limitations &amp; Disabled Controls
        </h2>
        <ul className="mt-3 list-disc space-y-2.5 pl-6 text-slate-700">
          <li>Website and application blocking are not available.</li>
          <li>Shutdown execution is disabled.</li>
          <li>Website-domain monitoring is not available.</li>
          <li>Energy figures are modeled estimates, not measured electricity consumption.</li>
          <li>Monitoring covers only enrolled workstations.</li>
        </ul>
      </section>
    </main>
  );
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
}: {
  title: string;
  icon: React.ReactNode;
  headers: string[];
  rows: (string | React.ReactNode)[][];
  loading?: boolean;
  error?: string | null;
  onRetry?: () => void;
  emptyMessage?: string;
}) {
  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold text-slate-800 flex items-center gap-3">
          <span className="text-blue-600">{icon}</span> {title}
        </h1>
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
