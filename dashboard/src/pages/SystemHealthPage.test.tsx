import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import SystemHealthPage from './SystemHealthPage';
import { ApiClient } from '../services/api';

vi.mock('../services/api', () => ({
  ApiClient: {
    getHealth: vi.fn(),
    getDevices: vi.fn(),
  },
}));

const getHealth = vi.mocked(ApiClient.getHealth);
const getDevices = vi.mocked(ApiClient.getDevices);

function workstation(deviceId: string, state: string, collectedAt: string | null) {
  return {
    device_id: deviceId,
    pc_number: deviceId,
    device_name: deviceId,
    lab_name: 'Lab',
    lab_id: 'LAB-1',
    last_seen_at: null,
    state,
    telemetry: collectedAt ? {
      event_id: `${deviceId}-telemetry`,
      collected_at: collectedAt,
      cpu_percent: 1,
      memory_percent: 1,
      disk_percent: 1,
      bytes_sent: 0,
      bytes_received: 0,
      uptime_seconds: 1,
    } : null,
    activity: null,
  };
}

describe('SystemHealthPage', () => {
  beforeEach(() => {
    getHealth.mockReset();
    getDevices.mockReset();
  });

  it('shows only existing API and workstation data with source labels', async () => {
    getHealth.mockResolvedValue({ status: 'ok' });
    getDevices.mockResolvedValue([
      workstation('PC-01', 'ACTIVE', '2026-12-07T06:00:00Z'),
      workstation('PC-02', 'OFFLINE', null),
    ]);

    render(<SystemHealthPage />);

    expect(await screen.findByText('ok')).toBeInTheDocument();
    expect(screen.getByText('1 online · 1 offline')).toBeInTheDocument();
    expect(screen.getByText(/GET \/health/)).toBeInTheDocument();
    expect(screen.getByText(/GET \/api\/v1\/devices/)).toBeInTheDocument();
    expect(screen.getByText(/Database diagnostics.*Not available in this pilot/)).toBeInTheDocument();
    expect(screen.queryByText(/98\.7%|14d 08h|184 MB|ML Advisory Engine/)).not.toBeInTheDocument();
  });

  it('re-fetches both sources when Refresh is clicked', async () => {
    getHealth
      .mockResolvedValueOnce({ status: 'ok' })
      .mockResolvedValueOnce({ status: 'ok' });
    getDevices
      .mockResolvedValueOnce([workstation('PC-01', 'ACTIVE', null)])
      .mockResolvedValueOnce([
        workstation('PC-01', 'ACTIVE', null),
        workstation('PC-02', 'ACTIVE', null),
      ]);

    render(<SystemHealthPage />);
    await screen.findByText('1 online · 0 offline');
    fireEvent.click(screen.getByRole('button', { name: 'Refresh' }));

    await waitFor(() => expect(screen.getByText('2 online · 0 offline')).toBeInTheDocument());
    expect(getHealth).toHaveBeenCalledTimes(2);
    expect(getDevices).toHaveBeenCalledTimes(2);
  });

  it('shows unavailable states when an API source fails', async () => {
    getHealth.mockRejectedValue(new Error('Health endpoint unavailable'));
    getDevices.mockRejectedValue(new Error('Device endpoint unavailable'));

    render(<SystemHealthPage />);

    expect(await screen.findByText('Health endpoint unavailable')).toBeInTheDocument();
    expect(screen.getByText('Device endpoint unavailable')).toBeInTheDocument();
    expect(screen.getAllByText('Unavailable')).toHaveLength(3);
  });
});
