import { useState } from 'react';
import { BrainCircuit, CalendarClock, Globe, Monitor, Sparkles } from 'lucide-react';
import { Notice, Page, Panel, StatCard, Stats } from '../components/LiveUi';
import { useEffect } from 'react';
import { ApiClient } from '../services/api';
import type { ActivityCount, IntelligenceSummary, ScheduledActivity } from '../services/api';

function ActivityList({ title, entries, empty }: { title: string; entries: ActivityCount[]; empty: string }) {
  return (
    <div>
      <h3 style={{ margin: '0 0 10px', fontSize: 14 }}>{title}</h3>
      {entries.length ? (
        <ul className="sg-list">
          {entries.map(({ name, workstations }) => (
            <li key={name}>{name} · {workstations} {workstations === 1 ? 'workstation' : 'workstations'}</li>
          ))}
        </ul>
      ) : <p className="sg-muted">{empty}</p>}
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
    <Page section="Monitoring" title="Smart Lab Intelligence" detail="A Gemini-written health summary of your labs, plus the pages open during scheduled classes."
      actions={<button type="button" className="sg-btn primary" disabled={loading} onClick={() => void generateSummary()}>
        <BrainCircuit size={17} aria-hidden="true" />{loading ? 'Generating…' : 'Generate summary'}
      </button>}>
      <Stats>
        <StatCard icon={Sparkles} tone="violet" label="Model" value={result?.model ?? '—'} hint="Gemini via the backend" />
        <StatCard icon={Monitor} tone="blue" label="Sampled workstations" value={result?.sampled_workstations ?? '—'} hint="Latest sample, last 5 minutes" />
        <StatCard icon={CalendarClock} tone="green" label="Classes in session" value={scheduled ? scheduled.sessions.length : '—'} />
        <StatCard icon={Globe} tone="amber" label="Lesson pages open" value={scheduled ? scheduled.pages.length : '—'} hint="Approved sites only" />
      </Stats>
      <div className="sg-grid-2">
        <Panel title="Lab health summary" subtitle="Gemini receives only aggregate CPU, memory and disk usage.">
          <div aria-busy={loading}>
            {error && <p role="alert" className="sg-notice error">{error}</p>}
            {loading && <Notice waiting />}
            {!result && !error && !loading && <p className="sg-muted">Generate a summary while workstations are reporting.</p>}
            {result && <p className="sg-prose" aria-live="polite">{result.summary}</p>}
          </div>
        </Panel>
        <Panel title="Recent lab activity" subtitle="App sessions and browser detections from the last five minutes.">
          {result ? (
            <div style={{ display: 'grid', gap: 18 }}>
              <ActivityList title="Completed app sessions" entries={result.applications} empty="No completed app sessions were reported." />
              <ActivityList title="Browser detections" entries={result.browsers} empty="No browser detections were reported." />
            </div>
          ) : <p className="sg-muted">Generate a summary to load recent activity.</p>}
        </Panel>
      </div>
      <div className="sg-grid-2">
        <Panel title="Classes in session">
          {scheduled ? (scheduled.sessions.length ? (
            <ul className="sg-list">{scheduled.sessions.map(({ schedule_id, lab, batch }) => <li key={schedule_id}><strong>{batch}</strong><span className="sg-muted">{lab}</span></li>)}</ul>
          ) : <p className="sg-muted">No active lab session.</p>) : <Notice waiting />}
        </Panel>
        <Panel title="Pages visited during lab sessions" subtitle="Approved websites reported in the last five minutes, grouped by class.">
          {activityError && <p role="alert" className="sg-notice error">{activityError}</p>}
          {!scheduled && !activityError && <Notice waiting />}
          {scheduled && (scheduled.pages.length ? (
            <ul className="sg-list">{scheduled.pages.map(({ schedule_id, lab, batch, url, workstations }) => (
              <li key={`${schedule_id}:${url}`} style={{ display: 'grid' }}>
                <strong>{batch} · {lab}</strong>
                <span style={{ overflowWrap: 'anywhere' }}>{url}</span>
                <span className="sg-muted">{workstations} {workstations === 1 ? 'workstation' : 'workstations'}</span>
              </li>
            ))}</ul>
          ) : <p className="sg-muted">No approved pages were reported during a scheduled session.</p>)}
        </Panel>
      </div>
    </Page>
  );
}
