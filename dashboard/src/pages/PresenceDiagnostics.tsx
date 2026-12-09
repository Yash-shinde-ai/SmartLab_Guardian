import { useState, useEffect, useCallback } from 'react';
import {
  Activity,
  AlertTriangle,
  Camera,
  CheckCircle2,
  Clock,
  Cpu,
  Eye,
  Info,
  MonitorSmartphone,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  User,
  UserX,
} from 'lucide-react';
import { ApiClient } from '../services/api';
import { useWebSocket } from '../hooks/useWebSocket';
import type { WSEvent } from '../types/events';
import type { DashboardDevice, PresenceDiagnosticsResponse } from '../types/models';
import './PresenceDiagnostics.css';

function formatTimestamp(value: string | null | undefined): string {
  if (!value) return 'Not reported';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? 'Timestamp unavailable' : date.toLocaleString();
}

function presenceTone(status: PresenceDiagnosticsResponse['status']): string {
  if (status === 'PRESENT') return 'presence-badge presence-badge--success';
  if (status === 'NO_PERSON_DETECTED') return 'presence-badge presence-badge--warning';
  return 'presence-badge presence-badge--neutral';
}

export default function PresenceDiagnostics() {
  const [devices, setDevices] = useState<DashboardDevice[]>([]);
  const [selectedDeviceId, setSelectedDeviceId] = useState('');
  const [data, setData] = useState<PresenceDiagnosticsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [deviceError, setDeviceError] = useState<string | null>(null);
  const [pollWarning, setPollWarning] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    void ApiClient.getDevices()
      .then((list) => {
        if (active) setDevices(list.filter((device) => device.device_id !== 'WEB_DASHBOARD'));
      })
      .catch((loadError: unknown) => {
        if (active) setDeviceError(loadError instanceof Error ? loadError.message : 'Unable to load workstation details.');
      });
    return () => { active = false; };
  }, []);

  const fetchDiagnostics = useCallback(async (isBackground = false) => {
    if (!isBackground) {
      setLoading(true);
      setError(null);
    }
    try {
      const result = await ApiClient.getPresenceDiagnostics(selectedDeviceId || undefined);
      setData(result);
      setPollWarning(null);
      setError(null);
    } catch (loadError: unknown) {
      const message = loadError instanceof Error ? loadError.message : 'Unable to load presence diagnostics.';
      if (isBackground) setPollWarning(message);
      else setError(message);
    } finally {
      if (!isBackground) setLoading(false);
    }
  }, [selectedDeviceId]);

  useWebSocket(
    useCallback((event: WSEvent) => {
      if (event?.type === 'presence.diagnostics') void fetchDiagnostics(true);
    }, [fetchDiagnostics]),
  );

  useEffect(() => {
    void fetchDiagnostics(false);
    const interval = window.setInterval(() => void fetchDiagnostics(true), 5000);
    return () => window.clearInterval(interval);
  }, [fetchDiagnostics]);

  const selectedDevice = devices.find((device) => device.device_id === (data?.device_id ?? selectedDeviceId));
  const currentStatus = data?.status ?? 'UNKNOWN';

  return (
    <section className="presence-page">
      <header className="presence-header">
        <div>
          <p className="presence-eyebrow">Workstation diagnostics</p>
          <div className="presence-title-row">
            <h1>Webcam Presence Diagnostics</h1>
            <span className="presence-badge presence-badge--warning">Experimental · no shutdown control</span>
            <span className={`presence-badge ${data?.monitoring_enabled ? 'presence-badge--success' : 'presence-badge--neutral'}`}>
              {data?.monitoring_enabled ? 'MONITORING ENABLED' : data?.monitoring_enabled === false ? 'MONITORING DISABLED' : 'MONITORING STATUS UNAVAILABLE'}
            </span>
          </div>
          <p className="presence-subtitle">Latest person-detector telemetry and workstation contact details. This view does not expose images or video.</p>
        </div>
        <div className="presence-actions">
          <label className="presence-select">
            <MonitorSmartphone size={16} aria-hidden="true" />
            <span className="sr-only">Select workstation for diagnostics</span>
            <select
              aria-label="Select workstation for diagnostics"
              value={selectedDeviceId}
              onChange={(event) => setSelectedDeviceId(event.target.value)}
            >
              <option value="">Default Workstation</option>
              {devices.map((device) => (
                <option key={device.device_id} value={device.device_id}>
                  {device.pc_number} · {device.lab_name}
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            className="presence-button"
            onClick={() => void fetchDiagnostics(false)}
            disabled={loading}
            data-testid="presence-diag-refresh"
          >
            <RefreshCw size={15} className={loading ? 'presence-spin' : undefined} />
            Refresh
          </button>
        </div>
      </header>

      {deviceError && <div role="status" className="presence-message presence-message--warning">Workstation contact details are unavailable: {deviceError}</div>}
      {pollWarning && !error && <div role="status" className="presence-message presence-message--warning">Background refresh warning: {pollWarning}</div>}

      <div className="presence-safety">
        <ShieldAlert size={20} aria-hidden="true" />
        <div>
          <strong>Diagnostics only</strong>
          <p>{data?.disclaimer || 'Presence diagnostics do not authorize, initiate, or execute workstation shutdowns.'}</p>
        </div>
      </div>

      {loading && !data && (
        <div className="presence-loading" data-testid="presence-diag-loading">
          <RefreshCw className="presence-spin" size={24} />
          <span>Querying presence diagnostics telemetry...</span>
        </div>
      )}

      {error && (
        <div role="alert" className="presence-error" data-testid="presence-diag-error">
          <div>
            <AlertTriangle size={18} aria-hidden="true" />
            <div><strong>Diagnostics could not be loaded</strong><p>{error}</p></div>
          </div>
          <button type="button" onClick={() => void fetchDiagnostics(false)} data-testid="presence-diag-retry">Retry</button>
        </div>
      )}

      {data && (
        <>
          <section className="presence-workstation" aria-label="Selected workstation status">
            <div className="presence-workstation__identity">
              <MonitorSmartphone size={20} aria-hidden="true" />
              <div><strong>{data.pc_number}</strong><span>{data.lab_name} · {data.device_id}</span></div>
            </div>
            <div className="presence-workstation__field">
              <span>Presence state</span>
              <strong className={presenceTone(currentStatus)}>{currentStatus.replaceAll('_', ' ')}</strong>
            </div>
            <div className="presence-workstation__field">
              <span>Workstation state</span>
              <strong>{selectedDevice?.state ?? 'Unavailable'}</strong>
            </div>
            <div className="presence-workstation__field">
              <span>Last activity</span>
              <strong>{formatTimestamp(selectedDevice?.activity?.recorded_at)}</strong>
            </div>
            <div className="presence-workstation__field">
              <span>Last heartbeat/contact</span>
              <strong>{formatTimestamp(selectedDevice?.last_seen_at)}</strong>
            </div>
            <div className="presence-workstation__field">
              <span>Telemetry collected</span>
              <strong>{formatTimestamp(selectedDevice?.telemetry?.collected_at)}</strong>
            </div>
          </section>

          <section className="presence-metrics" aria-label="Latest presence diagnostic metrics">
            <article className="presence-metric">
              <div className="presence-metric__top"><span className="presence-icon presence-icon--neutral">{currentStatus === 'PRESENT' ? <User size={18} /> : currentStatus === 'NO_PERSON_DETECTED' ? <UserX size={18} /> : <Eye size={18} />}</span><span className={presenceTone(currentStatus)}>{currentStatus.replaceAll('_', ' ')}</span></div>
              <strong className="presence-metric__value">{currentStatus.replaceAll('_', ' ')}</strong>
              <span className="presence-metric__label">Detection status</span>
              <small>{currentStatus === 'UNKNOWN' ? 'Inconclusive, stale, or awaiting observations' : `${data.detection_count} person${data.detection_count === 1 ? '' : 's'} detected`}</small>
            </article>
            <article className="presence-metric">
              <div className="presence-metric__top"><span className={`presence-icon ${data.camera_available ? 'presence-icon--info' : 'presence-icon--critical'}`}><Camera size={18} /></span><span className={`presence-badge ${data.camera_available ? 'presence-badge--info' : 'presence-badge--critical'}`}>{data.camera_available ? 'Available' : 'Unavailable'}</span></div>
              <strong className="presence-metric__value">{data.camera_available ? 'Available' : 'Unavailable'}</strong>
              <span className="presence-metric__label">Camera sensor</span>
              <small>{data.camera_available ? 'Reported as available by the diagnostic source' : data.error_code || 'Availability not reported'}</small>
            </article>
            <article className="presence-metric">
              <div className="presence-metric__top"><span className="presence-icon presence-icon--neutral"><CheckCircle2 size={18} /></span><span className="presence-badge presence-badge--neutral">Uncalibrated</span></div>
              <strong className="presence-metric__value">{data.confidence_score == null ? 'Unavailable' : data.confidence_score.toFixed(2)}</strong>
              <span className="presence-metric__label">Detector score</span>
              <small>{data.confidence_score == null ? 'No score reported' : 'Detector output score; not an absolute probability'}</small>
            </article>
            <article className="presence-metric">
              <div className="presence-metric__top"><span className="presence-icon presence-icon--info"><Cpu size={18} /></span><span className="presence-badge presence-badge--info">Inference</span></div>
              <strong className="presence-metric__value">{data.inference_latency_ms == null ? 'Unavailable' : `${data.inference_latency_ms.toFixed(1)} ms`}</strong>
              <span className="presence-metric__label">Inference latency</span>
              <small>Latest reported detector forward-pass time</small>
            </article>
          </section>

          <section className="presence-details">
            <header className="presence-details__header">
              <div><h2>Diagnostic details</h2><p>Latest observation and source-reported telemetry for {data.pc_number}.</p></div>
              <span className={`presence-badge ${data.is_stale ? 'presence-badge--critical' : 'presence-badge--success'}`}>
                <Clock size={12} />{data.is_stale ? `Stale · ${data.last_updated_seconds_ago}s old` : `Updated ${data.last_updated_seconds_ago}s ago`}
              </span>
            </header>
            <div className="presence-detail-grid">
              <div><span>Detector</span><strong>{data.detector_name || 'Unavailable'}</strong><small>{data.model_version || 'Model version not reported'}</small></div>
              <div><span>Latest observation</span><strong>{formatTimestamp(data.timestamp)}</strong><small>Last successful: {data.last_successful_observation_at ? `${formatTimestamp(data.last_successful_observation_at)}${data.last_successful_status ? ` (${data.last_successful_status})` : ''}` : 'Not reported'}</small></div>
              <div><span>Diagnostic code</span><strong>{data.error_code || 'No error reported'}</strong><small>{data.is_stale ? 'The observation is marked stale by the backend.' : 'The observation is within the reported freshness window.'}</small></div>
              <div><span>Score description</span><strong>{data.confidence_description || 'Unavailable'}</strong><small>Score: {data.confidence_score == null ? 'Not reported' : data.confidence_score.toFixed(4)}</small></div>
              <div><span>Monitoring configuration</span><strong><Activity size={15} className={data.monitoring_enabled ? 'presence-inline-icon presence-inline-icon--success' : 'presence-inline-icon'} />{data.monitoring_enabled ? 'Enabled' : 'Disabled or unreported'}</strong><small>Source setting: SMARTLAB_WEBCAM_PRESENCE_ENABLED</small></div>
              <div><span>Shutdown authority</span><strong><ShieldCheck size={15} className="presence-inline-icon presence-inline-icon--success" />Not available to diagnostics</strong><small>Controls shutdown: {String(data.controls_shutdown)}</small></div>
            </div>
            {data.diagnostics_note && <p className="presence-observation"><Info size={15} /><span><strong>Source note:</strong> {data.diagnostics_note}</span></p>}
            <p className="presence-history-note">This endpoint provides the latest diagnostic snapshot and last successful observation, not a full historical event log.</p>
          </section>
        </>
      )}
    </section>
  );
}
