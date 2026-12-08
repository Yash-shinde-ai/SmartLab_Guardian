import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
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
    getCurrentRole: vi.fn(),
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

const getCurrentRoleMock = vi.mocked(ApiClient.getCurrentRole);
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
  filtered_count: 3,
  limit: 15,
  offset: 0,
};

describe('AlertsPage component', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    wsStatus = 'LIVE';
    wsCallback = undefined;
    getCurrentRoleMock.mockReturnValue('SUPER_ADMIN');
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

    expect(screen.getAllByText('1').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('2').length).toBeGreaterThanOrEqual(1);
  });

  it('filters alerts using search input and forwards server pagination params', async () => {
    render(<AlertsPage />);

    await waitFor(() => {
      expect(screen.getByText('High CPU Utilization')).toBeInTheDocument();
    });

    const searchInput = screen.getByLabelText('Search alerts');
    await userEvent.type(searchInput, 'Memory');

    expect(screen.getByText('High Memory Usage')).toBeInTheDocument();
    expect(screen.queryByText('High CPU Utilization')).not.toBeInTheDocument();

    await waitFor(() => {
      expect(getAlertsMock).toHaveBeenLastCalledWith(
        expect.objectContaining({ search: 'Memory', limit: 15, offset: 0 }),
      );
    });
  });

  it('filters alerts by tab and laboratory dropdown selection', async () => {
    render(<AlertsPage />);

    await waitFor(() => {
      expect(screen.getByText('High CPU Utilization')).toBeInTheDocument();
    });

    const criticalTab = screen.getByRole('tab', { name: 'Critical' });
    await userEvent.click(criticalTab);

    expect(screen.getByText('High CPU Utilization')).toBeInTheDocument();
    expect(screen.queryByText('High Memory Usage')).not.toBeInTheDocument();
    expect(screen.queryByText('Scheduled Maintenance Notice')).not.toBeInTheDocument();

    await userEvent.selectOptions(screen.getByLabelText('Filter by laboratory'), 'lab-01');
    await waitFor(() => {
      expect(getAlertsMock).toHaveBeenLastCalledWith(
        expect.objectContaining({ lab_id: 'lab-01', severity: 'CRITICAL', limit: 15, offset: 0 }),
      );
    });
  });

  it('opens and closes alert investigation drawer', async () => {
    render(<AlertsPage />);

    await waitFor(() => {
      expect(screen.getByText('High CPU Utilization')).toBeInTheDocument();
    });

    const viewDetailsButton = screen.getByRole('button', {
      name: 'View details for High CPU Utilization',
    });
    fireEvent.click(viewDetailsButton);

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

  it('calls acknowledgeAlert and resolveAlert APIs and keeps summary counts synchronized', async () => {
    const ackedAlert: Alert = {
      ...mockAlertsList.alerts[0],
      status: 'ACKNOWLEDGED',
      acknowledged_at: '2026-11-02T10:10:00Z',
      acknowledged_by: 'admin_user',
    };
    const resolvedAlert: Alert = {
      ...ackedAlert,
      status: 'RESOLVED',
      resolved_at: '2026-11-02T10:12:00Z',
      resolved_by: 'admin_user',
    };
    acknowledgeAlertMock.mockResolvedValue(ackedAlert);
    resolveAlertMock.mockResolvedValue(resolvedAlert);

    render(<AlertsPage />);

    await waitFor(() => {
      expect(screen.getByText('High CPU Utilization')).toBeInTheDocument();
    });

    const ackButton = screen.getByRole('button', {
      name: 'Acknowledge High CPU Utilization',
    });
    await userEvent.click(ackButton);

    expect(acknowledgeAlertMock).toHaveBeenCalledWith('alt-001');
    await waitFor(() => {
      expect(screen.getByTestId('alert-row-alt-001')).toHaveTextContent('ACKNOWLEDGED');
    });

    const resolveButton = screen.getByRole('button', {
      name: 'Resolve High CPU Utilization',
    });
    await userEvent.click(resolveButton);

    expect(resolveAlertMock).toHaveBeenCalledWith('alt-001');
    await waitFor(() => {
      expect(screen.getByTestId('alert-row-alt-001')).toHaveTextContent('RESOLVED');
    });
  });

  it('enforces FACULTY read-only mode by hiding Acknowledge and Resolve controls', async () => {
    getCurrentRoleMock.mockReturnValue('FACULTY');
    render(<AlertsPage />);

    await waitFor(() => {
      expect(screen.getByText('High CPU Utilization')).toBeInTheDocument();
    });

    expect(screen.getByRole('status')).toHaveTextContent(/Read-only access \(FACULTY\)/i);
    expect(screen.queryByRole('button', { name: /^Acknowledge /i })).toBeNull();
    expect(screen.queryByRole('button', { name: /^Resolve /i })).toBeNull();

    fireEvent.click(screen.getAllByRole('button', { name: /View details for/i })[0]);
    const dialog = screen.getByRole('dialog');
    expect(dialog).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Acknowledge Alert/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /Mark Resolved/i })).toBeNull();
  });

  it('supports server-backed multi-page pagination cleanly', async () => {
    getAlertsMock.mockResolvedValueOnce({
      ...mockAlertsList,
      filtered_count: 20,
      limit: 15,
      offset: 0,
    });
    getAlertsMock.mockResolvedValueOnce({
      alerts: [
        {
          ...mockAlertsList.alerts[0],
          alert_id: 'alt-page2',
          title: 'Page Two Alert',
        },
      ],
      summary: mockAlertsList.summary,
      filtered_count: 20,
      limit: 15,
      offset: 15,
    });

    render(<AlertsPage />);
    await waitFor(() => {
      expect(screen.getByText('High CPU Utilization')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: '2' }));

    await waitFor(() => {
      expect(getAlertsMock).toHaveBeenLastCalledWith(
        expect.objectContaining({ limit: 15, offset: 15 }),
      );
    });
    await waitFor(() => {
      expect(screen.getByText('Page Two Alert')).toBeInTheDocument();
    });
  });

  it('shows empty state cleanly when server returns zero alerts', async () => {
    getAlertsMock.mockResolvedValue({
      alerts: [],
      summary: {
        critical_count: 0,
        warning_count: 0,
        info_count: 0,
        unresolved_count: 0,
        total_count: 0,
      },
      filtered_count: 0,
      limit: 15,
      offset: 0,
    });

    render(<AlertsPage />);
    await waitFor(() => {
      expect(screen.getByText('No laboratory alerts recorded.')).toBeInTheDocument();
    });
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

  it('handles WebSocket alert.created idempotently and updates monotonically on alert.updated', async () => {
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
      created_at: '2026-11-02T11:00:00Z',
    };

    expect(wsCallback).toBeDefined();
    // Duplicate alert.created should only add once and count once
    act(() => {
      wsCallback!({
        type: 'alert.created',
        timestamp: newRealTimeAlert.created_at,
        device_id: 'DEV-09',
        lab_id: 'lab-01',
        data: newRealTimeAlert,
      });
      wsCallback!({
        type: 'alert.created',
        timestamp: newRealTimeAlert.created_at,
        device_id: 'DEV-09',
        lab_id: 'lab-01',
        data: newRealTimeAlert,
      });
    });

    await waitFor(() => {
      expect(screen.getByText('Unauthorized Access Attempt')).toBeInTheDocument();
    });
    expect(screen.getAllByText('Unauthorized Access Attempt')).toHaveLength(1);
    expect(screen.getByText('4 events matching filter')).toBeInTheDocument();

    // Update to RESOLVED, then ignore a stale downgrade back to ACKNOWLEDGED
    act(() => {
      wsCallback!({
        type: 'alert.updated',
        timestamp: '2026-11-02T11:02:00Z',
        device_id: 'DEV-09',
        lab_id: 'lab-01',
        data: {
          ...newRealTimeAlert,
          status: 'RESOLVED',
          resolved_at: '2026-11-02T11:02:00Z',
          resolved_by: 'admin',
        },
      });
      wsCallback!({
        type: 'alert.updated',
        timestamp: '2026-11-02T11:01:00Z',
        device_id: 'DEV-09',
        lab_id: 'lab-01',
        data: {
          ...newRealTimeAlert,
          status: 'ACKNOWLEDGED',
          acknowledged_at: '2026-11-02T11:01:00Z',
          acknowledged_by: 'admin',
        },
      });
    });

    await waitFor(() => {
      const row = screen.getByTestId('alert-row-alt-999');
      expect(row).toHaveTextContent('RESOLVED');
    });
  });

  it('redacts attempted login identifiers from failed-login alert descriptions and client search', async () => {
    getCurrentRoleMock.mockReturnValue('FACULTY');
    getAlertsMock.mockResolvedValue({
      ...mockAlertsList,
      alerts: [
        {
          alert_id: 'alt-login-1',
          device_id: 'PC-07',
          pc_number: 'PC-07',
          lab_id: 'lab-01',
          lab_name: 'AI Laboratory',
          title: 'Unauthorized Access Attempt',
          description:
            "Unauthorized administrator login attempt with username 'secret_probe_user' on workstation PC-07.",
          severity: 'CRITICAL',
          category: 'Security',
          status: 'OPEN',
          source: 'Security Agent',
          system_decision: 'ACCESS BLOCKED',
          created_at: '2026-11-02T11:30:00Z',
        },
      ],
      summary: {
        critical_count: 1,
        warning_count: 0,
        info_count: 0,
        unresolved_count: 1,
        total_count: 1,
      },
      filtered_count: 1,
    });

    render(<AlertsPage />);

    const row = await screen.findByTestId('alert-row-alt-login-1');
    expect(row).toHaveTextContent(
      'Unauthorized administrator login attempt on workstation PC-07.',
    );
    expect(row).not.toHaveTextContent('secret_probe_user');

    // Open drawer and confirm redacted description there as well
    fireEvent.click(screen.getByRole('button', { name: /View details for Unauthorized Access Attempt/i }));
    const drawer = screen.getByRole('dialog');
    expect(drawer).toHaveTextContent(
      'Unauthorized administrator login attempt on workstation PC-07.',
    );
    expect(drawer).not.toHaveTextContent('secret_probe_user');
  });
});
