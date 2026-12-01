import { useState, useEffect, useCallback } from 'react';
import {
  Camera,
  CheckCircle2,
  AlertTriangle,
  Clock,
  Cpu,
  Eye,
  Info,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  User,
  UserX,
  Activity,
} from 'lucide-react';
import { ApiClient } from '../services/api';
import { useWebSocket } from '../hooks/useWebSocket';
import type { PresenceDiagnosticsResponse } from '../types/models';

export default function PresenceDiagnostics() {
  const [data, setData] = useState<PresenceDiagnosticsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const fetchDiagnostics = useCallback(async (isBackground = false) => {
    if (!isBackground) {
      setLoading(true);
    }
    setError(null);
    try {
      const res = await ApiClient.getPresenceDiagnostics();
      setData(res);
    } catch (err: any) {
      if (!isBackground) {
        setError(err?.message || 'Failed to fetch webcam presence diagnostics.');
      }
    } finally {
      if (!isBackground) {
        setLoading(false);
      }
    }
  }, []);

  // Real-time WebSocket subscriber
  useWebSocket(
    useCallback((event: any) => {
      if (event?.type === 'presence.diagnostics') {
        void fetchDiagnostics(true);
      }
    }, [fetchDiagnostics])
  );

  // Initial fetch and 5-second freshness polling interval
  useEffect(() => {
    void fetchDiagnostics(false);
    const interval = window.setInterval(() => {
      void fetchDiagnostics(true);
    }, 5000);
    return () => window.clearInterval(interval);
  }, [fetchDiagnostics]);

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5 flex-wrap">
            <h1 className="text-2xl font-bold text-slate-800 tracking-tight">Webcam Presence Diagnostics</h1>
            <span className="px-2.5 py-0.5 text-[11px] font-bold rounded-full bg-amber-100 text-amber-800 border border-amber-300">
              EXPERIMENTAL DIAGNOSTICS (NO SHUTDOWN CONTROL)
            </span>
            {data && (
              <span className={`px-2.5 py-0.5 text-[11px] font-bold rounded-full border ${
                data.monitoring_enabled && data.error_code !== 'DISABLED'
                  ? 'bg-emerald-100 text-emerald-800 border-emerald-300'
                  : 'bg-slate-100 text-slate-700 border-slate-300'
              }`}>
                {data.monitoring_enabled && data.error_code !== 'DISABLED' ? 'MONITORING ENABLED' : 'MONITORING DISABLED'}
              </span>
            )}
          </div>
          <p className="text-sm text-slate-500 mt-1">
            Offline MediaPipe BlazePose person-detector diagnostic telemetry for testing reliability and behavior.
          </p>
        </div>

        <button
          onClick={() => void fetchDiagnostics(false)}
          disabled={loading}
          data-testid="presence-diag-refresh"
          className="inline-flex items-center gap-2 px-4 py-2 text-sm font-medium text-slate-700 bg-white border border-slate-300 rounded-lg hover:bg-slate-50 disabled:opacity-50 transition-colors shadow-sm self-start"
        >
          <RefreshCw size={15} className={loading ? 'animate-spin' : ''} />
          Refresh Status
        </button>
      </div>

      {/* Prominent Safety & Isolation Disclaimer */}
      <div className="p-4 bg-amber-50 rounded-xl border border-amber-200 text-amber-900 flex items-start gap-3 shadow-sm">
        <ShieldAlert size={22} className="text-amber-600 shrink-0 mt-0.5" />
        <div className="space-y-1 text-xs">
          <div className="font-bold text-sm text-amber-950 flex items-center gap-2">
            Safety & Isolation Guarantee
          </div>
          <p>
            <strong>Diagnostics Only:</strong> This module runs exclusively to evaluate camera sensor availability, neural network inference latency, and detection confidence scores under real laboratory conditions.
            <strong> It is strictly isolated and cannot authorize, initiate, or execute workstation shutdowns.</strong>
          </p>
          <p className="text-amber-800">
            <strong>Privacy Protection:</strong> Frames are processed ephemerally in-memory and immediately discarded. No video, images, or biometric features are saved to disk or transmitted over the network.
          </p>
        </div>
      </div>

      {loading && !data && (
        <div className="p-12 text-center bg-white rounded-xl shadow-sm border border-slate-200" data-testid="presence-diag-loading">
          <RefreshCw className="mx-auto text-blue-500 animate-spin mb-3" size={28} />
          <p className="text-sm text-slate-600 font-medium">Querying presence diagnostics telemetry...</p>
        </div>
      )}

      {error && (
        <div className="p-6 bg-rose-50 border border-rose-200 rounded-xl text-rose-800 flex items-start justify-between" data-testid="presence-diag-error">
          <div className="flex items-start gap-3">
            <AlertTriangle className="text-rose-600 shrink-0 mt-0.5" size={20} />
            <div>
              <h3 className="font-semibold text-sm">Failed to Load Diagnostics</h3>
              <p className="text-xs text-rose-700 mt-1">{error}</p>
            </div>
          </div>
          <button
            onClick={() => void fetchDiagnostics(false)}
            data-testid="presence-diag-retry"
            className="px-3 py-1.5 text-xs font-semibold bg-rose-600 text-white rounded-lg hover:bg-rose-700 transition"
          >
            Retry
          </button>
        </div>
      )}

      {data && (
        <>
          {/* Diagnostic Key Metrics Grid */}
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6">
            {/* Status Card */}
            <div className="bg-white p-6 rounded-xl shadow-sm border border-slate-200 flex flex-col justify-between">
              <div className="flex items-start justify-between mb-4">
                <div className={`p-3 rounded-lg ${
                  data.status === 'PRESENT'
                    ? 'bg-emerald-50 text-emerald-600'
                    : data.status === 'NO_PERSON_DETECTED'
                    ? 'bg-amber-50 text-amber-600'
                    : 'bg-slate-100 text-slate-600'
                }`}>
                  {data.status === 'PRESENT' ? <User size={24} /> : data.status === 'NO_PERSON_DETECTED' ? <UserX size={24} /> : <Eye size={24} />}
                </div>
                <span className={`text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-full ${
                  data.status === 'PRESENT'
                    ? 'bg-emerald-100 text-emerald-800'
                    : data.status === 'NO_PERSON_DETECTED'
                    ? 'bg-amber-100 text-amber-800'
                    : 'bg-slate-100 text-slate-700'
                }`}>
                  {data.status}
                </span>
              </div>
              <div>
                <div className="text-2xl font-bold text-slate-800 tracking-tight">{data.status}</div>
                <div className="text-xs font-semibold text-slate-500 mt-1 uppercase tracking-wider">Detection Status</div>
                <div className="text-xs text-slate-400 mt-0.5">
                  {data.status === 'UNKNOWN' ? 'Inconclusive / Stale / Awaiting frames' : `${data.detection_count} person detected`}
                </div>
              </div>
            </div>

            {/* Camera Availability */}
            <div className="bg-white p-6 rounded-xl shadow-sm border border-slate-200 flex flex-col justify-between">
              <div className="flex items-start justify-between mb-4">
                <div className={`p-3 rounded-lg ${data.camera_available ? 'bg-blue-50 text-blue-600' : 'bg-rose-50 text-rose-600'}`}>
                  <Camera size={24} />
                </div>
                <span className={`text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-full ${
                  data.camera_available ? 'bg-blue-100 text-blue-800' : 'bg-rose-100 text-rose-800'
                }`}>
                  {data.camera_available ? 'OPERATIONAL' : 'UNAVAILABLE'}
                </span>
              </div>
              <div>
                <div className="text-2xl font-bold text-slate-800 tracking-tight">
                  {data.camera_available ? 'Available' : 'Unavailable'}
                </div>
                <div className="text-xs font-semibold text-slate-500 mt-1 uppercase tracking-wider">Camera Sensor</div>
                <div className="text-xs text-slate-400 mt-0.5">
                  {data.camera_available ? 'Hardware device active' : (data.error_code || 'Offline')}
                </div>
              </div>
            </div>

            {/* Uncalibrated Detector Score */}
            <div className="bg-white p-6 rounded-xl shadow-sm border border-slate-200 flex flex-col justify-between">
              <div className="flex items-start justify-between mb-4">
                <div className="p-3 rounded-lg bg-indigo-50 text-indigo-600">
                  <CheckCircle2 size={24} />
                </div>
                <span className="text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-full bg-slate-100 text-slate-700">
                  UNCALIBRATED
                </span>
              </div>
              <div>
                <div className="text-2xl font-bold text-slate-800 tracking-tight">
                  {data.confidence_score != null ? data.confidence_score.toFixed(2) : 'N/A'}
                </div>
                <div className="text-xs font-semibold text-slate-500 mt-1 uppercase tracking-wider">Confidence Score</div>
                <div className="text-xs text-slate-400 mt-0.5">Detector sigmoid score (not probability)</div>
              </div>
            </div>

            {/* Inference Latency */}
            <div className="bg-white p-6 rounded-xl shadow-sm border border-slate-200 flex flex-col justify-between">
              <div className="flex items-start justify-between mb-4">
                <div className="p-3 rounded-lg bg-purple-50 text-purple-600">
                  <Cpu size={24} />
                </div>
                <span className="text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-full bg-purple-100 text-purple-800">
                  CPU INFERENCE
                </span>
              </div>
              <div>
                <div className="text-2xl font-bold text-slate-800 tracking-tight">
                  {data.inference_latency_ms != null ? `${data.inference_latency_ms.toFixed(1)} ms` : 'N/A'}
                </div>
                <div className="text-xs font-semibold text-slate-500 mt-1 uppercase tracking-wider">Inference Latency</div>
                <div className="text-xs text-slate-400 mt-0.5">OpenCV DNN forward execution</div>
              </div>
            </div>
          </div>

          {/* Detailed Diagnostic Specifications */}
          <div className="bg-white rounded-xl shadow-sm border border-slate-200 overflow-hidden">
            <div className="px-6 py-4 border-b border-slate-200 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
              <div>
                <h2 className="text-lg font-bold text-slate-800">Diagnostics Contract & Sensor Metadata</h2>
                <p className="text-xs text-slate-500 mt-0.5">
                  Target Workstation: <strong className="text-slate-700">{data.pc_number}</strong> (ID: {data.device_id}) • Lab: <strong className="text-slate-700">{data.lab_name}</strong>
                </p>
              </div>
              <div className="flex items-center gap-2">
                <span className={`inline-flex items-center gap-1.5 text-xs font-semibold px-2.5 py-1 rounded-full ${
                  data.is_stale ? 'bg-rose-100 text-rose-700' : 'bg-emerald-100 text-emerald-700'
                }`}>
                  <Clock size={12} />
                  {data.is_stale ? `Stale (${data.last_updated_seconds_ago}s old)` : `Active (${data.last_updated_seconds_ago}s ago)`}
                </span>
              </div>
            </div>

            <div className="p-6 space-y-4 text-sm">
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
                <div className="p-3 bg-slate-50 rounded-lg border border-slate-100">
                  <span className="text-xs font-semibold text-slate-500 uppercase">Detector Architecture</span>
                  <p className="font-medium text-slate-800 mt-0.5">{data.detector_name}</p>
                  <p className="text-xs text-slate-400 font-mono mt-0.5">{data.model_version || 'N/A'}</p>
                </div>

                <div className="p-3 bg-slate-50 rounded-lg border border-slate-100">
                  <span className="text-xs font-semibold text-slate-500 uppercase">Observation Timestamps</span>
                  <p className="font-medium text-slate-800 mt-0.5">
                    Latest: {new Date(data.timestamp).toLocaleTimeString()}
                  </p>
                  <p className="text-xs text-slate-500 mt-0.5">
                    Last Conclusive: {data.last_successful_observation_at ? `${new Date(data.last_successful_observation_at).toLocaleTimeString()} (${data.last_successful_status})` : 'None in current session'}
                  </p>
                </div>

                <div className="p-3 bg-slate-50 rounded-lg border border-slate-100">
                  <span className="text-xs font-semibold text-slate-500 uppercase">Diagnostic / Error Code</span>
                  <p className="font-medium text-slate-800 mt-0.5 font-mono">{data.error_code || 'NONE (HEALTHY)'}</p>
                  <p className="text-xs text-slate-500 mt-0.5">
                    {data.is_stale ? 'Report exceeds 30s freshness threshold' : 'Sensor stream healthy'}
                  </p>
                </div>

                <div className="p-3 bg-slate-50 rounded-lg border border-slate-100">
                  <span className="text-xs font-semibold text-slate-500 uppercase">Score Classification</span>
                  <p className="font-medium text-slate-800 mt-0.5">{data.confidence_description}</p>
                  <p className="text-xs text-slate-500 mt-0.5">Value: {data.confidence_score != null ? data.confidence_score.toFixed(4) : 'None'}</p>
                </div>

                <div className="p-3 bg-slate-50 rounded-lg border border-slate-100">
                  <span className="text-xs font-semibold text-slate-500 uppercase">Monitoring State</span>
                  <p className="font-medium text-slate-800 mt-0.5 flex items-center gap-1.5">
                    <Activity size={16} className={data.monitoring_enabled ? 'text-emerald-600' : 'text-slate-400'} />
                    {data.monitoring_enabled ? 'Active (Configured)' : 'Disabled by Configuration'}
                  </p>
                  <p className="text-xs text-slate-500 mt-0.5">SMARTLAB_WEBCAM_PRESENCE_ENABLED</p>
                </div>

                <div className="p-3 bg-slate-50 rounded-lg border border-slate-100">
                  <span className="text-xs font-semibold text-slate-500 uppercase">Shutdown Authority</span>
                  <p className="font-semibold text-rose-600 mt-0.5 flex items-center gap-1.5">
                    <ShieldCheck size={16} className="text-emerald-600" />
                    BLOCKED (Controls Shutdown: {String(data.controls_shutdown)})
                  </p>
                  <p className="text-xs text-slate-500 mt-0.5">Cannot trigger or authorize shutdown controllers</p>
                </div>
              </div>

              {data.diagnostics_note && (
                <div className="p-3.5 bg-blue-50 border border-blue-200 rounded-lg text-xs text-blue-900 flex items-start gap-2.5">
                  <Info size={16} className="text-blue-600 shrink-0 mt-0.5" />
                  <div>
                    <span className="font-semibold">Diagnostic Observation: </span>
                    {data.diagnostics_note}
                  </div>
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}

