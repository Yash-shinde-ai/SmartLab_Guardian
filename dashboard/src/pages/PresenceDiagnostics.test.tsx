import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import PresenceDiagnostics from './PresenceDiagnostics';
import { ApiClient } from '../services/api';

vi.mock('../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../services/api')>();
  class MockApiClient extends actual.ApiClient {
    static getPresenceDiagnostics = vi.fn();
  }
  return {
    ...actual,
    ApiClient: MockApiClient,
  };
});

const getPresenceDiagnostics = vi.mocked(ApiClient.getPresenceDiagnostics);

describe('PresenceDiagnostics page component', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('displays loading state while diagnostics are being queried', () => {
    getPresenceDiagnostics.mockReturnValue(new Promise(() => {}));
    render(<PresenceDiagnostics />);
    expect(screen.getByTestId('presence-diag-loading')).toBeInTheDocument();
    expect(screen.getByText('Querying presence diagnostics telemetry...')).toBeInTheDocument();
  });

  it('renders diagnostics telemetry upon success', async () => {
    getPresenceDiagnostics.mockResolvedValue({
      device_id: 'PC-DIAG-01',
      pc_number: 'PC-01',
      lab_id: 'LAB-01',
      lab_name: 'AI/ML Lab',
      status: 'PRESENT',
      timestamp: '2026-10-31T12:00:00Z',
      detector_name: 'MediaPipe BlazePose Person Detector',
      model_version: 'person_detection_mediapipe_2023mar.onnx (2023mar)',
      inference_latency_ms: 78.4,
      detection_count: 1,
      confidence_score: 0.74,
      confidence_description: 'Uncalibrated detector output score (0.0 to 1.0); not an absolute probability',
      error_code: null,
      diagnostics_note: 'Person detected (1 bounding box). Uncalibrated detector score: 0.74.',
      camera_available: true,
      is_stale: false,
      last_updated_seconds_ago: 3.2,
      controls_shutdown: false,
      disclaimer: 'EXPERIMENTAL DIAGNOSTICS ONLY: This presence evaluation is isolated and strictly diagnostics-only. It does not trigger, authorize, or execute workstation shutdowns.',
    });

    render(<PresenceDiagnostics />);

    await waitFor(() => expect(screen.queryByTestId('presence-diag-loading')).not.toBeInTheDocument());

    expect(screen.getByText('Webcam Presence Diagnostics')).toBeInTheDocument();
    expect(screen.getByText('EXPERIMENTAL DIAGNOSTICS (NO SHUTDOWN CONTROL)')).toBeInTheDocument();
    expect(screen.getAllByText('PRESENT').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('Available')).toBeInTheDocument();
    expect(screen.getByText('0.74')).toBeInTheDocument();
    expect(screen.getByText('78.4 ms')).toBeInTheDocument();
    expect(screen.getByText('Active (3.2s ago)')).toBeInTheDocument();
    expect(screen.getByText(/BLOCKED \(Controls Shutdown: false\)/)).toBeInTheDocument();
    expect(screen.getByText(/Person detected \(1 bounding box\)/)).toBeInTheDocument();
  });

  it('displays stale warning when diagnostics are older than 30s', async () => {
    getPresenceDiagnostics.mockResolvedValue({
      device_id: 'PC-DIAG-01',
      pc_number: 'PC-01',
      lab_id: 'LAB-01',
      lab_name: 'AI/ML Lab',
      status: 'UNKNOWN',
      timestamp: '2026-10-31T11:59:00Z',
      detector_name: 'MediaPipe BlazePose Person Detector',
      model_version: 'person_detection_mediapipe_2023mar.onnx (2023mar)',
      inference_latency_ms: null,
      detection_count: 0,
      confidence_score: null,
      confidence_description: 'Uncalibrated detector output score',
      error_code: 'STALE_RESULT',
      diagnostics_note: 'Diagnostics report is stale (45s old > 30s threshold). Camera may be inactive.',
      camera_available: false,
      is_stale: true,
      last_updated_seconds_ago: 45.0,
      controls_shutdown: false,
      disclaimer: 'EXPERIMENTAL DIAGNOSTICS ONLY',
    });

    render(<PresenceDiagnostics />);

    await waitFor(() => expect(screen.queryByTestId('presence-diag-loading')).not.toBeInTheDocument());

    expect(screen.getAllByText('UNKNOWN').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('Stale (45s old)')).toBeInTheDocument();
    expect(screen.getAllByText('STALE_RESULT').length).toBeGreaterThanOrEqual(1);
  });

  it('displays error state and retries successfully', async () => {
    getPresenceDiagnostics.mockRejectedValueOnce(new Error('Connection to backend failed'));

    render(<PresenceDiagnostics />);

    await waitFor(() => expect(screen.getByTestId('presence-diag-error')).toBeInTheDocument());
    expect(screen.getByText('Connection to backend failed')).toBeInTheDocument();

    getPresenceDiagnostics.mockResolvedValueOnce({
      device_id: 'PC-DIAG-01',
      pc_number: 'PC-01',
      lab_id: 'LAB-01',
      lab_name: 'AI/ML Lab',
      status: 'NO_PERSON_DETECTED',
      timestamp: '2026-10-31T12:00:00Z',
      detector_name: 'MediaPipe BlazePose Person Detector',
      detection_count: 0,
      confidence_score: null,
      confidence_description: 'Uncalibrated detector output score',
      camera_available: true,
      is_stale: false,
      last_updated_seconds_ago: 1.0,
      controls_shutdown: false,
      disclaimer: 'EXPERIMENTAL DIAGNOSTICS ONLY',
    });

    const retryBtn = screen.getByTestId('presence-diag-retry');
    await userEvent.click(retryBtn);

    await waitFor(() => expect(screen.queryByTestId('presence-diag-error')).not.toBeInTheDocument());
    expect(screen.getAllByText('NO_PERSON_DETECTED').length).toBeGreaterThanOrEqual(1);
  });

  it('renders disabled monitoring state and guarantees zero video/image elements in DOM', async () => {
    getPresenceDiagnostics.mockResolvedValue({
      device_id: 'PC-DIAG-02',
      pc_number: 'PC-02',
      lab_id: 'LAB-01',
      lab_name: 'AI/ML Lab',
      status: 'UNKNOWN',
      monitoring_enabled: false,
      timestamp: '2026-10-31T12:00:00Z',
      detector_name: 'MediaPipe BlazePose Person Detector',
      detection_count: 0,
      confidence_score: null,
      confidence_description: 'Uncalibrated detector output score',
      error_code: 'DISABLED',
      diagnostics_note: 'Webcam presence diagnostics is disabled by configuration (SMARTLAB_WEBCAM_PRESENCE_ENABLED=false).',
      camera_available: false,
      is_stale: false,
      last_updated_seconds_ago: 0.0,
      last_successful_observation_at: '2026-10-31T11:50:00Z',
      last_successful_status: 'PRESENT',
      controls_shutdown: false,
      disclaimer: 'EXPERIMENTAL DIAGNOSTICS ONLY',
    });

    const { container } = render(<PresenceDiagnostics />);

    await waitFor(() => expect(screen.queryByTestId('presence-diag-loading')).not.toBeInTheDocument());

    expect(screen.getByText('MONITORING DISABLED')).toBeInTheDocument();
    expect(screen.getByText('Disabled by Configuration')).toBeInTheDocument();
    expect(screen.getByText(/Last Conclusive:/)).toBeInTheDocument();
    expect(screen.getByText(/\(PRESENT\)/)).toBeInTheDocument();

    // Zero image, video, or canvas elements rendered anywhere on page (Privacy Guarantee)
    expect(container.querySelectorAll('video').length).toBe(0);
    expect(container.querySelectorAll('img').length).toBe(0);
    expect(container.querySelectorAll('canvas').length).toBe(0);
  });
});
