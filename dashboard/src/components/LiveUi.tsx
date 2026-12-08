import { useEffect, useState } from 'react';
import type { ComponentType, ReactNode } from 'react';
import { AlertTriangle, ChevronLeft, ChevronRight, Inbox } from 'lucide-react';
import { useOverview } from '../services/live';

export type Resource<T> = { data: T | null; error: string; refresh: () => void };

export function useResource<T>(load: (signal: AbortSignal) => Promise<T>, period = 0): Resource<T> {
  const [result, setResult] = useState<{
    source: typeof load; data: T | null; error: string;
  } | null>(null);
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    let timer: number;
    async function reload() {
      try {
        const data = await load(controller.signal);
        if (!controller.signal.aborted) setResult({ source: load, data, error: '' });
      } catch (cause) {
        if (!controller.signal.aborted) {
          const error = cause instanceof Error ? cause.message : 'The request failed.';
          setResult(current => ({ source: load, data: current?.source === load ? current.data : null, error }));
        }
      }
      if (period && !controller.signal.aborted) timer = window.setTimeout(() => void reload(), period);
    }
    void reload();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [load, period, revision]);
  const active = result?.source === load ? result : null;
  return { data: active?.data ?? null, error: active?.error ?? '', refresh: () => setRevision(value => value + 1) };
}

export function useAction(refresh: () => void) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function submit(operation: () => Promise<unknown>) {
    if (busy) return false;
    setBusy(true);
    setError('');
    try {
      await operation();
      refresh();
      return true;
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'The action failed.');
      return false;
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, submit };
}

/* ---------- Layout primitives ---------- */

export function Page({ title, detail, section, actions, children }: {
  title: string; detail: string; section?: string; actions?: ReactNode; children: ReactNode;
}) {
  return (
    <div className="sg-route">
      <header className="sg-page-head">
        <div>
          {section && <div className="sg-crumbs">{section} <ChevronRight size={14} /> <strong>{title}</strong></div>}
          <h1>{title}</h1>
          <p>{detail}</p>
        </div>
        {actions && <div className="sg-page-actions">{actions}</div>}
      </header>
      {children}
    </div>
  );
}

export function Panel({ title, subtitle, actions, flush = false, children }: {
  title: string; subtitle?: string; actions?: ReactNode; flush?: boolean; children: ReactNode;
}) {
  return (
    <section className={`sg-card${flush ? ' flush' : ''}`}>
      <div className="sg-card-head">
        <div><h2>{title}</h2>{subtitle && <p>{subtitle}</p>}</div>
        {actions}
      </div>
      {children}
    </section>
  );
}

export type Tone = 'blue' | 'violet' | 'amber' | 'red' | 'green' | 'cyan';

export function StatCard({ icon: Icon, label, value, hint, tone = 'blue' }: {
  icon: ComponentType<{ size?: number; strokeWidth?: number }>; label: string; value: ReactNode; hint?: string; tone?: Tone;
}) {
  return (
    <div className={`sg-stat tone-${tone}`}>
      <div className="sg-stat-icon"><Icon size={26} strokeWidth={1.8} /></div>
      <div>
        <div className="sg-stat-label">{label}</div>
        <div className="sg-stat-value">{value}</div>
        {hint && <div className="sg-stat-hint">{hint}</div>}
      </div>
    </div>
  );
}

export function Stats({ children }: { children: ReactNode }) {
  return <div className="sg-stats">{children}</div>;
}

export function Pill({ tone = 'slate', children, dot = false }: { tone?: 'blue' | 'green' | 'amber' | 'red' | 'slate' | 'violet'; children: ReactNode; dot?: boolean }) {
  return <span className={`sg-pill ${tone}`}>{dot && <i />}{children}</span>;
}

const statusTones: Record<string, 'blue' | 'green' | 'amber' | 'red' | 'slate' | 'violet'> = {
  ONLINE: 'green', OFFLINE: 'slate', DECOMMISSIONED: 'slate', ACTIVE: 'green', ENABLED: 'green', DISABLED: 'slate',
  CANDIDATE: 'amber', WARNING: 'amber', COUNTDOWN: 'red', EXECUTING: 'red', COMPLETED: 'blue', FAILED: 'red',
  CANCELLED: 'slate', EXPIRED: 'slate', PAUSED: 'slate', SUPERSEDED: 'slate', SCHEDULED: 'violet',
  HIGH: 'red', INFO: 'blue', ACKNOWLEDGED: 'green', NEW: 'violet', KEEP_ON: 'green', SHUTDOWN_CANDIDATE: 'amber',
  AUTHORIZED: 'green', DENIED: 'red', ALLOWED: 'green', REPORTED: 'blue', TERMINATED: 'red', BLOCKED: 'red',
  OPEN: 'amber', RESOLVED: 'blue', PENDING: 'slate', DELIVERED: 'blue', PRESENT: 'green', LATE: 'amber', ABSENT: 'red',
  UNEXPECTED: 'violet',
};

export function StatusPill({ status }: { status: string }) {
  const key = status.toUpperCase().replace(/\s+/g, '_');
  const label = status.charAt(0).toUpperCase() + status.slice(1).toLowerCase().replace(/_/g, ' ');
  return <Pill tone={statusTones[key] ?? 'slate'} dot>{label}</Pill>;
}

export function Meter({ value }: { value?: number | null }) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return <span className="sg-muted">—</span>;
  const clamped = Math.max(0, Math.min(100, value));
  return (
    <div className="sg-meter" title={`${value.toFixed(1)}%`}>
      <div className="sg-meter-track"><div className={`sg-meter-fill${clamped >= 90 ? ' hot' : clamped >= 70 ? ' warn' : ''}`} style={{ width: `${clamped}%` }} /></div>
      <span>{value.toFixed(1)}%</span>
    </div>
  );
}

export function Notice({ error, waiting = false }: { error?: string; waiting?: boolean }) {
  if (error) return <p className="sg-notice error" role="alert"><AlertTriangle size={18} />{error}</p>;
  return waiting ? (
    <div role="status" aria-label="Loading" style={{ display: 'grid', gap: 10, padding: '6px 0 14px' }}>
      <div className="sg-skeleton" style={{ width: '60%' }} /><div className="sg-skeleton" /><div className="sg-skeleton" style={{ width: '80%' }} />
    </div>
  ) : null;
}

export function OverviewNotice() {
  const { snapshot, transport, error } = useOverview();
  return (
    <>
      <Notice error={error} waiting={!snapshot} />
      {snapshot && transport === 'stale' && (
        <p className="sg-notice warn" role="status"><AlertTriangle size={18} />Showing the last received data. Updated {timestamp(snapshot.generated_at)}.</p>
      )}
    </>
  );
}

export function DataTable({ headers, rows, empty }: {
  headers: string[];
  rows: { key: string; cells: ReactNode[] }[];
  empty: string;
}) {
  if (!rows.length) return <div className="sg-empty"><Inbox size={34} strokeWidth={1.5} /><span>{empty}</span></div>;
  return (
    <div className="sg-table-wrap">
      <table className="sg-table">
        <thead><tr>{headers.map(header => <th key={header} scope="col">{header}</th>)}</tr></thead>
        <tbody>{rows.map(row => <tr key={row.key}>{row.cells.map((cell, index) => <td key={headers[index]}>{cell}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}

function pageWindow(current: number, count: number): (number | '…')[] {
  if (count <= 7) return Array.from({ length: count }, (_, index) => index);
  const pages = new Set([0, count - 1, current - 1, current, current + 1].filter(page => page >= 0 && page < count));
  const sorted = [...pages].sort((a, b) => a - b);
  const result: (number | '…')[] = [];
  sorted.forEach((page, index) => {
    if (index && page - sorted[index - 1] > 1) result.push('…');
    result.push(page);
  });
  return result;
}

export function Paginator({ offset, limit, total, onChange, onLimitChange, noun = 'records' }: {
  offset: number;
  limit: number;
  total: number;
  onChange: (offset: number) => void;
  onLimitChange?: (limit: number) => void;
  noun?: string;
}) {
  if (!total) return null;
  const current = Math.floor(offset / limit);
  const count = Math.ceil(total / limit);
  return (
    <nav className="sg-pager" aria-label="Pagination">
      <span>Showing {offset + 1}–{Math.min(offset + limit, total)} of {total} {noun}</span>
      <div className="sg-pager-right">
        {onLimitChange && (
          <label className="sg-muted">Rows per page{' '}
            <select className="sg-select" value={limit} onChange={event => onLimitChange(Number(event.target.value))}>
              {[10, 15, 25, 50].map(size => <option key={size}>{size}</option>)}
            </select>
          </label>
        )}
        <div className="sg-pages">
          <button type="button" className="sg-page-btn edge" aria-label="Previous" disabled={!offset} onClick={() => onChange(Math.max(0, offset - limit))}><ChevronLeft size={16} /></button>
          {pageWindow(current, count).map((page, index) => page === '…'
            ? <span key={`gap-${index}`} className="sg-page-btn" aria-hidden="true">…</span>
            : <button key={page} type="button" className={`sg-page-btn${page === current ? ' is-current' : ''}`} aria-current={page === current ? 'page' : undefined} onClick={() => onChange(page * limit)}>{page + 1}</button>)}
          <button type="button" className="sg-page-btn edge" aria-label="Next" disabled={offset + limit >= total} onClick={() => onChange(offset + limit)}><ChevronRight size={16} /></button>
        </div>
      </div>
    </nav>
  );
}

export function timestamp(value?: string | null) {
  if (!value) return 'Unavailable';
  const date = new Date(/(?:Z|[+-]\d{2}:?\d{2})$/i.test(value) ? value : value + 'Z');
  return Number.isFinite(date.getTime()) ? date.toLocaleString(undefined, { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : 'Unavailable';
}

export function relative(value?: string | null) {
  if (!value) return 'Never';
  const date = new Date(/(?:Z|[+-]\d{2}:?\d{2})$/i.test(value) ? value : value + 'Z');
  const seconds = Math.round((Date.now() - date.getTime()) / 1000);
  if (!Number.isFinite(seconds)) return 'Unavailable';
  if (seconds < 10) return 'Just now';
  if (seconds < 60) return `${seconds}s ago`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} h ago`;
  return timestamp(value);
}

export function percent(value?: number | null) {
  return typeof value === 'number' && Number.isFinite(value) ? `${value.toFixed(1)}%` : 'Unavailable';
}
