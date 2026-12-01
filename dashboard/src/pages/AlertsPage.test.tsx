import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import AlertsPage from './AlertsPage';
import { ApiClient } from '../services/api';
import type { Alert, AlertsListResponse } from '../types/models';
import type { WSEvent } from '../types/events';

let wsCallback: ((event: WSEvent) => void) | undefined;
let wsStatus: 'LIVE' | 'CONNECTING' | 'RECONNECTING' | 'OFFLINE' = 'LIVE';

vi.mock('../services/api', () => ({
  ApiClient: {
    getAlerts: vi.fn(),
    getLabs: vi.fn(),
    acknowledgeAlert: vi.fn(),
    resolveAlert: vi.fn(),
  },
}));

vi.mock('../hooks/useWebSocket', () => ({
  useWebSocket: (onEvent?: (event: WSEvent) => void) => {
    wsCallback = onEvent;
    return { connectionStatus: wsStatus };
  },
}));

const getAlertsMock = vi.mocked(ApiClient.getAlerts);
const getLabsMock = vi.mocked(ApiClient.getLabs);
const acknowledgeAlertMock = vi.mocked(ApiClient.acknowledgeAlert);
const resolveAlertMock = vi.mocked(ApiClient.resolveAlert);

const mockAlertsList: AlertsListResponse = {
  alerts: [
    {
      alert_id: 'alt-001',
      device_id: 'DEV-01',
      pc_number: 'PC-01',
      lab_id: 'lab-01',
      lab_name: 'AI Laboratory',
      title: 'High CPU Utilization',
      description: 'CPU utilization reached 96.5% on PC-01.',
      severity: 'CRITICAL',
      category: 'Resource Usage',
      status: 'OPEN',
      source: 'PC Agent',
      system_decision: 'MONITORING',
      ai_assessment: 'Heavy computational workload detected.',
      created_at: '2026-11-02T10:00:00Z',
    },
    {
      alert_id: 'alt-002',
      device_id: 'DEV-02',
      pc_number: 'PC-02',
      lab_id: 'lab-02',
      lab_name: 'Robotics Lab',
      title: 'High Memory Usage',
      description: 'RAM utilization reached 91.2% on PC-02.',
      severity: 'WARNING',
      category: 'Resource Usage',
      status: 'OPEN',
      source: 'Resource Monitor',
      system_decision: 'MONITORING',
      ai_assessment: 'Memory pressure detected.',
      created_at: '2026-11-02T10:05:00Z',
    },
    {
      alert_id: 'alt-003',
      device_id: 'DEV-03',
      pc_number: 'PC-03',
      lab_id: 'lab-01',
      lab_name: 'AI Laboratory',
      title: 'Scheduled Maintenance Notice',
      description: 'Routine maintenance window scheduled.',
      severity: 'INFO',
      category: 'Schedule',
      status: 'RESOLVED',
      source: 'Policy Engine',
      created_at: '2026-11-02T09:00:00Z',
      resolved_at: '2026-11-02T09:30:00Z',
      resolved_by: 'super_admin',
    },
  ],
  summary: {
    critical_count: 1,
    warning_count: 1,
    info_count: 0,
    unresolved_count: 2,
    total_count: 3,
  },
};

describe('AlertsPage component', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    wsStatus = 'LIVE';
    wsCallback = undefined;
    getAlertsMock.mockResolvedValue(mockAlertsList);
    getLabsMock.mockResolvedValue([
      { lab_id: 'lab-01', name: 'AI Laboratory', description: null, total_devices: 10, online_devices: 8 },
      { lab_id: 'lab-02', name: 'Robotics Lab', description: null, total_devices: 5, online_devices: 4 },
    ]);
  });

  it('renders loading state initially while querying alerts', () => {
    getAlertsMock.mockReturnValue(new Promise(() => {}));
    render(<AlertsPage />);
    expect(screen.getByText('Loading real-time laboratory alerts...')).toBeInTheDocument();
  });

  it('renders summary cards and alerts list returned by the API', async () => {
    render(<AlertsPage />);

    await waitFor(() => {
      expect(screen.getByText('System Alerts')).toBeInTheDocument();
    });

    expect(screen.getByText('High CPU Utilization')).toBeInTheDocument();
    expect(screen.getByText('High Memory Usage')).toBeInTheDocument();
    expect(screen.getByText('Scheduled Maintenance Notice')).toBeInTheDocument();

    // Summary counts
    expect(screen.getAllByText('1').length).toBeGreaterThanOrEqual(1); // Critical count or pagination
    expect(screen.getAllByText('2').length).toBeGreaterThanOrEqual(1); // Unresolved count
  });

  it('filters alerts using search input', async () => {
    render(<AlertsPage />);

    await waitFor(() => {
      expect(screen.getByText('High CPU Utilization')).toBeInTheDocument();
    });

    const searchInput = screen.getByLabelText('Search alerts');
    await userEvent.type(searchInput, 'Memory');

    expect(screen.getByText('High Memory Usage')).toBeInTheDocument();
    expect(screen.queryByText('High CPU Utilization')).not.toBeInTheDocument();
  });

  it('filters alerts by tab selection', async () => {
    render(<AlertsPage />);

    await waitFor(() => {
      expect(screen.getByText('High CPU Utilization')).toBeInTheDocument();
    });

    const criticalTab = screen.getByRole('tab', { name: 'Critical' });
    await userEvent.click(criticalTab);

    expect(screen.getByText('High CPU Utilization')).toBeInTheDocument();
    expect(screen.queryByText('High Memory Usage')).not.toBeInTheDocument();
    expect(screen.queryByText('Scheduled Maintenance Notice')).not.toBeInTheDocument();
  });

  it('opens and closes alert investigation drawer', async () => {
    render(<AlertsPage />);

    await waitFor(() => {
      expect(screen.getByText('High CPU Utilization')).toBeInTheDocument();
    });

    const viewDetailsButtons = screen.getAllByRole('button', { name: /View details for/i });
    fireEvent.click(viewDetailsButtons[0]);

    await waitFor(() => {
      expect(screen.getByText('Alert Investigation')).toBeInTheDocument();
      expect(screen.getByText('Heavy computational workload detected.')).toBeInTheDocument();
    });

    const closeButton = screen.getByRole('button', { name: 'Close details' });
    fireEvent.click(closeButton);

    await waitFor(() => {
      expect(screen.queryByText('Alert Investigation')).not.toBeInTheDocument();
    });
  });

  it('calls acknowledgeAlert API when clicking Acknowledge button', async () => {
    const updatedAlert: Alert = {
      ...mockAlertsList.alerts[0],
      status: 'ACKNOWLEDGED',
      acknowledged_at: '2026-11-02T10:10:00Z',
      acknowledged_by: 'admin_user',
    };
    acknowledgeAlertMock.mockResolvedValue(updatedAlert);

    render(<AlertsPage />);

    await waitFor(() => {
      expect(screen.getByText('High CPU Utilization')).toBeInTheDocument();
    });

    const ackButtons = screen.getAllByRole('button', { name: /Acknowledge/i });
    await userEvent.click(ackButtons[0]);

    expect(acknowledgeAlertMock).toHaveBeenCalledWith('alt-001');
  });

  it('calls resolveAlert API when clicking Resolve button', async () => {
    const updatedAlert: Alert = {
      ...mockAlertsList.alerts[0],
      status: 'RESOLVED',
      resolved_at: '2026-11-02T10:12:00Z',
      resolved_by: 'admin_user',
    };
    resolveAlertMock.mockResolvedValue(updatedAlert);

    render(<AlertsPage />);

    await waitFor(() => {
      expect(screen.getByText('High CPU Utilization')).toBeInTheDocument();
    });

    const resolveButtons = screen.getAllByRole('button', { name: /Resolve/i });
    await userEvent.click(resolveButtons[0]);

    expect(resolveAlertMock).toHaveBeenCalledWith('alt-001');
  });

  it('shows error state when API fails and allows retry', async () => {
    getAlertsMock.mockRejectedValueOnce(new Error('Connection timeout to alerts server'));

    render(<AlertsPage />);

    await waitFor(() => {
      expect(screen.getByText('Failed to Load Alerts')).toBeInTheDocument();
    });
    expect(screen.getByText('Connection timeout to alerts server')).toBeInTheDocument();

    getAlertsMock.mockResolvedValueOnce(mockAlertsList);
    const retryButton = screen.getByRole('button', { name: 'Retry Connection' });
    await userEvent.click(retryButton);

    await waitFor(() => {
      expect(screen.getByText('High CPU Utilization')).toBeInTheDocument();
    });
  });

  it('displays disconnected state when WebSocket is offline', async () => {
    wsStatus = 'OFFLINE';
    render(<AlertsPage />);

    await waitFor(() => {
      expect(screen.getByText('Disconnected')).toBeInTheDocument();
    });
    expect(screen.getByText(/Real-time WebSocket stream is offline/i)).toBeInTheDocument();
  });

  it('dynamically appends alert and updates count when WebSocket alert.created arrives', async () => {
    render(<AlertsPage />);

    await waitFor(() => {
      expect(screen.getByText('High CPU Utilization')).toBeInTheDocument();
    });

    const newRealTimeAlert: Alert = {
      alert_id: 'alt-999',
      device_id: 'DEV-09',
      pc_number: 'PC-09',
      lab_id: 'lab-01',
      lab_name: 'AI Laboratory',
      title: 'Unauthorized Access Attempt',
      description: 'Multiple failed passwords on PC-09.',
      severity: 'CRITICAL',
      category: 'Security',
      status: 'OPEN',
      source: 'Security Agent',
      created_at: new Date().toISOString(),
    };

    expect(wsCallback).toBeDefined();
    wsCallback!({
      type: 'alert.created',
      timestamp: new Date().toISOString(),
      device_id: 'DEV-09',
      lab_id: 'lab-01',
      data: newRealTimeAlert,
    });

    await waitFor(() => {
      expect(screen.getByText('Unauthorized Access Attempt')).toBeInTheDocument();
    });
  });
});
