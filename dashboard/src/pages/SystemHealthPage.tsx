import { useCallback, useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { ApiClient } from '../services/api';
import type { DashboardDevice } from '../types/models';

interface ApiHealth {
  status: string;
}

interface LoadState<T> {
  value: T | null;
  error: string | null;
  checkedAt: string | null;
}

function formatTimestamp(value: string | null): string {
  if (!value) return 'Not available in this pilot';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? 'Not available in this pilot' : date.toLocaleString();
}

function formatTelemetryFreshness(value: string | null, stale: boolean | undefined): string {
  if (!value) return 'Not available in this pilot';
  const timestamp = Date.parse(value);
  if (!Number.isFinite(timestamp)) return 'Not available in this pilot';
  const ageSeconds = Math.max(0, Math.floor((Date.now() - timestamp) / 1000));
  const age = ageSeconds < 60
    ? `${ageSeconds} seconds ago`
    : `${Math.floor(ageSeconds / 60)} minutes ago`;
  return `${stale ? 'Stale' : 'Reported'} · ${age} · ${formatTimestamp(value)}`;
}

function SourceNote({ source, checkedAt }: { source: string; checkedAt: string | null }) {
  return (
    <p className="mt-2 text-xs text-slate-500">
      Source: {source} · Checked: {formatTimestamp(checkedAt)}
    </p>
  );
}

function SystemHealthPage() {
  const [health, setHealth] = useState<LoadState<ApiHealth>>({
    value: null,
    error: null,
    checkedAt: null,
  });
  const [devices, setDevices] = useState<LoadState<DashboardDevice[]>>({
    value: null,
    error: null,
    checkedAt: null,
  });
  const [refreshing, setRefreshing] = useState(false);

  const refresh = useCallback(async () => {
    setRefreshing(true);
    const [healthResult, devicesResult] = await Promise.allSettled([
      ApiClient.getHealth(),
      ApiClient.getDevices(),
    ]);
    const checkedAt = new Date().toISOString();

    if (healthResult.status === 'fulfilled') {
      setHealth({ value: healthResult.value, error: null, checkedAt });
    } else {
      setHealth({
        value: null,
        error: healthResult.reason instanceof Error ? healthResult.reason.message : 'Unable to load API status.',
        checkedAt,
      });
    }

    if (devicesResult.status === 'fulfilled') {
      setDevices({ value: devicesResult.value, error: null, checkedAt });
    } else {
      setDevices({
        value: null,
        error: devicesResult.reason instanceof Error ? devicesResult.reason.message : 'Unable to load workstation data.',
        checkedAt,
      });
    }
    setRefreshing(false);
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const onlineCount = devices.value?.filter((device) => device.state !== 'OFFLINE').length;
  const offlineCount = devices.value?.filter((device) => device.state === 'OFFLINE').length;
  const lastTelemetry = devices.value
    ?.flatMap((device) => device.telemetry?.collected_at ? [{
      timestamp: device.telemetry.collected_at,
      stale: device.telemetry.is_stale,
    }] : [])
    .map((entry) => ({ ...entry, time: Date.parse(entry.timestamp) }))
    .filter((entry) => Number.isFinite(entry.time))
    .sort((left, right) => right.time - left.time)[0] ?? null;

  return (
    <main className="space-y-6" aria-labelledby="system-health-heading">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 id="system-health-heading" className="text-2xl font-bold text-slate-800">System Health</h1>
          <p className="mt-1 text-sm text-slate-600">
            Pilot status from the existing API and enrolled workstation data only.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void refresh()}
          disabled={refreshing}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 disabled:opacity-60"
        >
          <RefreshCw size={15} className={refreshing ? 'animate-spin' : ''} />
          Refresh
        </button>
      </header>

      <section className="grid gap-4 md:grid-cols-3" aria-label="Available system health data">
        <article className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="text-sm font-semibold text-slate-600">Backend API liveness</h2>
          <p className="mt-3 text-xl font-semibold text-slate-900">
            {health.error ? 'Unavailable' : health.value?.status ?? 'Loading…'}
          </p>
          {health.error && <p role="alert" className="mt-2 text-sm text-rose-700">{health.error}</p>}
          <p className="mt-2 text-xs text-slate-500">
            This endpoint does not verify database or downstream service health.
          </p>
          <SourceNote source="GET /health" checkedAt={health.checkedAt} />
        </article>

        <article className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="text-sm font-semibold text-slate-600">Workstations online / offline</h2>
          <p className="mt-3 text-xl font-semibold text-slate-900">
            {devices.error ? 'Unavailable' : devices.value ? `${onlineCount} online · ${offlineCount} offline` : 'Loading…'}
          </p>
          {devices.error && <p role="alert" className="mt-2 text-sm text-rose-700">{devices.error}</p>}
          <SourceNote source="GET /api/v1/devices (backend-reported state)" checkedAt={devices.checkedAt} />
        </article>

        <article className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="text-sm font-semibold text-slate-600">Latest reported telemetry</h2>
          <p className="mt-3 text-xl font-semibold text-slate-900">
            {devices.error
              ? 'Unavailable'
              : devices.value
                ? formatTelemetryFreshness(lastTelemetry?.timestamp ?? null, lastTelemetry?.stale)
                : 'Loading…'}
          </p>
          <SourceNote source="Latest collected_at among returned workstation telemetry" checkedAt={devices.checkedAt} />
        </article>
      </section>

      <p className="text-sm text-slate-600">
        Database diagnostics, service uptime, API performance, backups, sensors, and incident monitoring:
        Not available in this pilot.
      </p>
    </main>
  );
}

export default SystemHealthPage;
