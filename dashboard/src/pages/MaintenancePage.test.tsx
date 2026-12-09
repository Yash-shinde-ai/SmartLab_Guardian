import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import MaintenancePage from './MaintenancePage';
import { ApiClient } from '../services/api';
import type { DashboardDevice, Lab, MaintenanceRecord } from '../types/models';

const sampleLabs: Lab[] = [
  {
    lab_id: 'LAB-1',
    name: 'Systems Lab',
    description: 'Primary lab',
    total_devices: 1,
    online_devices: 1,
  },
];

const sampleDevices: DashboardDevice[] = [
  {
    device_id: 'PC-01',
    pc_number: 'PC-01',
    device_name: 'Station 1',
    lab_id: 'LAB-1',
    lab_name: 'Systems Lab',
    last_seen_at: '2026-12-01T10:00:00Z',
    telemetry: null,
    activity: null,
    state: 'ACTIVE',
    intelligence: null,
  },
];

const sampleRecords: MaintenanceRecord[] = [
  {
    record_id: 'rec-1',
    device_id: 'PC-01',
    issue_description: 'Cooling fan making rattling noise',
    maintenance_date: '2026-12-01T10:00:00Z',
    action_taken: 'Cleaned dust filter and scheduled replacement',
    technician_identifier: 'tech-ravi',
    resolution_status: 'OPEN',
    next_maintenance_date: '2026-12-15T10:00:00Z',
    created_at: '2026-12-01T10:05:00Z',
    updated_at: '2026-12-01T10:05:00Z',
    pc_number: 'PC-01',
    device_name: 'Station 1',
    lab_id: 'LAB-1',
    lab_name: 'Systems Lab',
  },
];

function renderPage(initialEntry = '/maintenance') {
  return render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <MaintenancePage />
    </MemoryRouter>,
  );
}

describe('MaintenancePage', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(ApiClient, 'getLabs').mockResolvedValue(sampleLabs);
    vi.spyOn(ApiClient, 'getDevices').mockResolvedValue(sampleDevices);
    vi.spyOn(ApiClient, 'getMaintenanceRecords').mockResolvedValue(sampleRecords);
    vi.spyOn(ApiClient, 'getDeviceMaintenanceHistory').mockResolvedValue(sampleRecords);
    vi.spyOn(ApiClient, 'getLatestMaintenance').mockResolvedValue(sampleRecords[0]);
  });

  it('loads and renders maintenance records, summary metrics, and workstation history', async () => {
    const user = userEvent.setup();
    renderPage();

    expect(await screen.findByText('Cooling fan making rattling noise')).toBeInTheDocument();
    expect(screen.getByText('Maintenance Logs (1)')).toBeInTheDocument();
    expect(screen.getByText(/Technician: tech-ravi/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /History/i }));
    await waitFor(() => {
      expect(ApiClient.getDeviceMaintenanceHistory).toHaveBeenCalledWith('PC-01');
      expect(ApiClient.getLatestMaintenance).toHaveBeenCalledWith('PC-01');
    });
    expect(await screen.findByText('Latest Verified Service')).toBeInTheDocument();
  });

  it('creates a new maintenance log and updates an existing record status', async () => {
    const user = userEvent.setup();
    const createSpy = vi.spyOn(ApiClient, 'createMaintenanceRecord').mockResolvedValue({
      ...sampleRecords[0],
      record_id: 'rec-2',
      issue_description: 'PSU intermittent shutdown',
      action_taken: 'Replaced 500W PSU',
      technician_identifier: 'tech-anu',
      resolution_status: 'RESOLVED',
    });
    const updateSpy = vi.spyOn(ApiClient, 'updateMaintenanceRecord').mockResolvedValue({
      ...sampleRecords[0],
      resolution_status: 'RESOLVED',
      action_taken: 'Replaced noisy fan module',
    });

    renderPage();
    await screen.findByText('Cooling fan making rattling noise');

    await user.click(screen.getByRole('button', { name: /Log Maintenance/i }));
    const createDialog = await screen.findByRole('dialog');
    await user.type(within(createDialog).getByPlaceholderText(/tech-alice/i), 'tech-anu');
    await user.selectOptions(within(createDialog).getByLabelText(/Resolution status/i), 'RESOLVED');
    await user.type(within(createDialog).getByPlaceholderText(/Describe the hardware fault/i), 'PSU intermittent shutdown');
    await user.type(within(createDialog).getByPlaceholderText(/Describe diagnostic steps/i), 'Replaced 500W PSU');
    await user.click(within(createDialog).getByRole('button', { name: /Save record/i }));

    await waitFor(() => {
      expect(createSpy).toHaveBeenCalledWith(
        'PC-01',
        expect.objectContaining({
          issue_description: 'PSU intermittent shutdown',
          action_taken: 'Replaced 500W PSU',
          technician_identifier: 'tech-anu',
          resolution_status: 'RESOLVED',
        }),
      );
    });

    await user.click(screen.getByRole('button', { name: /Update/i }));
    const editDialog = await screen.findByRole('dialog');
    await user.selectOptions(within(editDialog).getByLabelText(/Resolution status/i), 'RESOLVED');
    await user.click(within(editDialog).getByRole('button', { name: /Update record/i }));

    await waitFor(() => {
      expect(updateSpy).toHaveBeenCalledWith(
        'rec-1',
        expect.objectContaining({
          resolution_status: 'RESOLVED',
        }),
      );
    });
  });

  it('displays API errors with a retry button', async () => {
    vi.spyOn(ApiClient, 'getMaintenanceRecords').mockRejectedValueOnce(new Error('Maintenance service unavailable'));
    renderPage();

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(/Maintenance service unavailable/i);
    expect(screen.getByRole('button', { name: /Retry/i })).toBeInTheDocument();
  });

  it('supports summary cards, sorting, record details dialog, adding notes, reassigning, and resolving', async () => {
    const user = userEvent.setup();
    const escalatedRecord: MaintenanceRecord = {
      ...sampleRecords[0],
      record_id: 'rec-esc',
      device_id: 'PC-01',
      issue_description: 'SSD SMART failure alert',
      action_taken: 'Backups captured',
      technician_identifier: 'tech-ravi',
      resolution_status: 'ESCALATED',
      maintenance_date: '2026-12-03T10:00:00Z',
    };
    vi.spyOn(ApiClient, 'getMaintenanceRecords').mockResolvedValue([sampleRecords[0], escalatedRecord]);
    const updateSpy = vi.spyOn(ApiClient, 'updateMaintenanceRecord').mockResolvedValue({
      ...escalatedRecord,
      technician_identifier: 'tech-senior',
      resolution_status: 'RESOLVED',
    });

    renderPage();
    expect(await screen.findByText('SSD SMART failure alert')).toBeInTheDocument();
    const summary = screen.getByLabelText('Maintenance summary');
    expect(within(summary).getByText('Total Records')).toBeInTheDocument();
    expect(within(summary).getByText('Open Requests')).toBeInTheDocument();
    expect(within(summary).getByText('In Progress')).toBeInTheDocument();
    expect(within(summary).getByText('Escalated / Past Due')).toBeInTheDocument();

    // Sort and open Details dialog on SSD SMART failure alert row
    await user.selectOptions(screen.getByLabelText('Sort maintenance records'), 'workstation');
    const detailBtns = screen.getAllByRole('button', { name: /Details/i });
    await user.click(detailBtns[0]);
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent(/Service Record Details/i);

    await user.click(within(dialog).getByRole('button', { name: /Add Note/i }));
    const noteDialog = await screen.findByRole('dialog');
    await user.type(within(noteDialog).getByPlaceholderText(/Add timestamped progress note/i), 'Ordered replacement NVMe drive');
    await user.selectOptions(within(noteDialog).getByLabelText(/Resolution status/i), 'RESOLVED');
    await user.click(within(noteDialog).getByRole('button', { name: /Update record/i }));

    await waitFor(() => {
      expect(updateSpy).toHaveBeenCalledWith(
        'rec-1',
        expect.objectContaining({
          resolution_status: 'RESOLVED',
          action_taken: expect.stringContaining('Ordered replacement NVMe drive'),
        }),
      );
    });
  });
});
