import { useState } from 'react';
import { BrainCircuit } from 'lucide-react';
import { useEffect } from 'react';
import { ApiClient } from '../services/api';
import type { ActivityCount, IntelligenceSummary, ScheduledActivity } from '../services/api';

function ActivityList({ title, entries, empty }: { title: string; entries: ActivityCount[]; empty: string }) {
  return (
    <div className="intelligence-body">
      <h3>{title}</h3>
      {entries.length ? (
        <ul>
          {entries.map(({ name, workstations }) => (
            <li key={name}>{name} · {workstations} {workstations === 1 ? 'workstation' : 'workstations'}</li>
          ))}
        </ul>
      ) : <p>{empty}</p>}
    </div>
  );
}

export default function WorkstationIntelligence() {
  const [result, setResult] = useState<IntelligenceSummary | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [scheduled, setScheduled] = useState<ScheduledActivity | null>(null);
  const [activityError, setActivityError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    let timer: number;
    async function refresh() {
      try {
        const data = await ApiClient.getScheduledActivity(controller.signal);
        if (controller.signal.aborted) return;
        setScheduled(data);
        setActivityError('');
      } catch (cause) {
        if (controller.signal.aborted) return;
        setActivityError(cause instanceof Error ? cause.message : 'Could not load scheduled activity.');
      }
      timer = window.setTimeout(() => void refresh(), 15000);
    }
    void refresh();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, []);

  async function generateSummary() {
    setLoading(true);
    setError('');
    setResult(null);
    try {
      setResult(await ApiClient.getIntelligenceSummary());
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not generate a summary.');
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="policies-page">
      <header className="policies-header">
        <div>
          <h1>Smart Lab Intelligence</h1>
          <p>Summarize recent workstation telemetry with Gemini.</p>
        </div>
        <div className="policies-header-actions">
          <button type="button" disabled={loading} onClick={() => void generateSummary()}>
            <BrainCircuit size={17} aria-hidden="true" />
            {loading ? 'Generating…' : 'Generate summary'}
          </button>
        </div>
      </header>
      <section className="policy-panel" aria-labelledby="gemini-summary-heading" aria-busy={loading}>
        <div className="policy-panel-title">
          <div>
            <h2 id="gemini-summary-heading">Lab health summary</h2>
            <p>Gemini receives aggregate CPU, memory, and disk usage from the last five minutes.</p>
          </div>
        </div>
        {error && <p role="alert">{error}</p>}
        {!result && !error && !loading && <p>Generate a summary when workstations are reporting.</p>}
        {result && (
          <div aria-live="polite">
            <p>{result.model} · {result.sampled_workstations} sampled {result.sampled_workstations === 1 ? 'workstation' : 'workstations'}</p>
            <p className="intelligence-body" style={{ whiteSpace: 'pre-wrap' }}>{result.summary}</p>
          </div>
        )}
      </section>
      <section className="policy-panel" aria-labelledby="lab-activity-heading">
        <div className="policy-panel-title">
          <div>
            <h2 id="lab-activity-heading">Recent lab activity</h2>
            <p>App sessions and browser detections from the last five minutes. A browser detection identifies the browser only.</p>
          </div>
        </div>
        {result ? (
          <>
            <ActivityList title="Completed app sessions" entries={result.applications} empty="No completed app sessions were reported." />
            <ActivityList title="Browser detections" entries={result.browsers} empty="No browser detections were reported." />
          </>
        ) : <p>Generate a summary to load recent activity.</p>}
      </section>
      <section className="policy-panel" aria-label="Energy and batch data">
        <div className="policy-panel-title">
          <div>
            <h2>Energy usage</h2>
            <p>Unavailable until a meter feed is connected.</p>
          </div>
          <div>
            <h2>Student batch</h2>
            {scheduled && (scheduled.sessions.length ? (
              <ul>{scheduled.sessions.map(({ schedule_id, lab, batch }) => <li key={schedule_id}>{batch} · {lab}</li>)}</ul>
            ) : <p>No active lab session.</p>)}
          </div>
        </div>
      </section>
      <section className="policy-panel" aria-labelledby="scheduled-pages-heading">
        <div className="policy-panel-title">
          <div>
            <h2 id="scheduled-pages-heading">Pages visited during lab sessions</h2>
            <p>Approved websites reported in the last five minutes, grouped by scheduled batch.</p>
          </div>
        </div>
        {activityError && <p role="alert">{activityError}</p>}
        {!scheduled && !activityError && <p role="status">Loading scheduled activity…</p>}
        {scheduled && (scheduled.pages.length ? (
          <ul>{scheduled.pages.map(({ schedule_id, lab, batch, url, workstations }) => (
            <li key={`${schedule_id}:${url}`}>
              <strong>{batch} · {lab}</strong>
              <div style={{ overflowWrap: 'anywhere' }}>{url}</div>
              <div>{workstations} {workstations === 1 ? 'workstation' : 'workstations'}</div>
            </li>
          ))}</ul>
        ) : <p>No approved pages were reported during a scheduled session.</p>)}
      </section>
    </div>
  );
}
