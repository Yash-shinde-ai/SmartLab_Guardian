import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { SystemHealthPage } from './LiveFleet';
import { useOverview } from '../services/live';

vi.mock('../services/live', () => ({
  useOverview: vi.fn(),
}));

const useOverviewMock = vi.mocked(useOverview);

describe('SystemHealthPage (LiveFleet)', () => {
  beforeEach(() => {
    useOverviewMock.mockReset();
  });

  it('renders live API, database, schema revision, transport, and telemetry stats', () => {
    useOverviewMock.mockReturnValue({
      snapshot: {
        generated_at: '2026-12-08T10:00:00Z',
        counts: { registered: 2, online: 1, offline: 1 },
        labs: [{ lab_id: 'LAB-1', name: 'Lab 1', active: true }],
        devices: [
          {
            device_id: 'PC-01',
            pc_number: 'PC-01',
            device_name: 'PC-01',
            lab_id: 'LAB-1',
            lab_name: 'Lab 1',
            last_seen_at: '2026-12-08T09:59:50Z',
            online: true,
            latest_telemetry: {
              collected_at: '2026-12-08T09:59:50Z',
              cpu_percent: 12,
              memory_percent: 45,
              disk_percent: 55,
              bytes_sent: 100,
              bytes_received: 200,
              uptime_seconds: 1200,
            },
          },
        ],
        health: {
          api: 'ok',
          database: 'ok',
          schema_revision: 'ecfc11a7d044',
          response_time_ms: 3.4,
          uptime_seconds: 3720,
        },
      },
      transport: 'live',
      error: '',
      activate: vi.fn(),
      refresh: vi.fn(),
    });

    render(
      <MemoryRouter>
        <SystemHealthPage />
      </MemoryRouter>,
    );

    expect(screen.getAllByText('Healthy')).toHaveLength(2);
    expect(screen.getByText(/Schema ecfc11a7d044/)).toBeInTheDocument();
    expect(screen.getByText('Live')).toBeInTheDocument();
    expect(screen.getByText('3.4 ms')).toBeInTheDocument();
    expect(screen.getByText('1 h 2 min')).toBeInTheDocument();
    expect(screen.getByText('1 / 2')).toBeInTheDocument();
  });

  it('shows waiting / error notice when overview connection fails', () => {
    useOverviewMock.mockReturnValue({
      snapshot: null,
      transport: 'stale',
      error: 'Overview stream disconnected',
      activate: vi.fn(),
      refresh: vi.fn(),
    });

    render(
      <MemoryRouter>
        <SystemHealthPage />
      </MemoryRouter>,
    );

    expect(screen.getByText(/Overview stream disconnected/)).toBeInTheDocument();
  });
});
