import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import RestrictedApplicationsPage from './RestrictedApplicationsPage';
import { ApiClient } from '../services/api';
import type { RestrictedApplication, RestrictedApplicationListResponse } from '../types/models';

vi.mock('../services/api', () => ({
  ApiClient: {
    getCurrentRole: vi.fn(),
    getRestrictedApplications: vi.fn(),
    getLabs: vi.fn(),
    createRestrictedApplication: vi.fn(),
    updateRestrictedApplication: vi.fn(),
    deleteRestrictedApplication: vi.fn(),
  },
}));

const getCurrentRoleMock = vi.mocked(ApiClient.getCurrentRole);
const getRestrictedAppsMock = vi.mocked(ApiClient.getRestrictedApplications);
const getLabsMock = vi.mocked(ApiClient.getLabs);
const createRestrictedAppMock = vi.mocked(ApiClient.createRestrictedApplication);
const updateRestrictedAppMock = vi.mocked(ApiClient.updateRestrictedApplication);
const deleteRestrictedAppMock = vi.mocked(ApiClient.deleteRestrictedApplication);

const globalRule: RestrictedApplication = {
  id: 'ra-global-1',
  lab_id: null,
  process_name: 'steam.exe',
  display_name: 'Steam Client',
  category: 'Gaming',
  enabled: true,
  created_by: 'super-admin-1',
  created_at: '2026-12-06T08:00:00Z',
  updated_at: '2026-12-06T08:30:00Z',
};

const labRule: RestrictedApplication = {
  id: 'ra-lab-1',
  lab_id: 'lab-01',
  process_name: 'anydesk.exe',
  display_name: 'AnyDesk Remote',
  category: 'Remote Access',
  enabled: false,
  created_by: 'lab-admin-1',
  created_at: '2026-12-06T09:00:00Z',
  updated_at: '2026-12-06T09:15:00Z',
};

const listPayload: RestrictedApplicationListResponse = {
  items: [globalRule, labRule],
  total: 2,
  limit: 50,
  offset: 0,
};

describe('RestrictedApplicationsPage component', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    getCurrentRoleMock.mockReturnValue('SUPER_ADMIN');
    getRestrictedAppsMock.mockResolvedValue(listPayload);
    getLabsMock.mockResolvedValue([
      { lab_id: 'lab-01', name: 'AI Laboratory', description: null, total_devices: 12, online_devices: 10 },
      { lab_id: 'lab-02', name: 'Systems Lab', description: null, total_devices: 8, online_devices: 6 },
    ]);
  });

  it('renders loading state initially', () => {
    getRestrictedAppsMock.mockReturnValue(new Promise(() => {}));
    render(<RestrictedApplicationsPage />);
    expect(screen.getByText('Loading Restricted Application Policies…')).toBeInTheDocument();
  });

  it('denies non-admin roles without querying the restricted applications endpoint', () => {
    getCurrentRoleMock.mockReturnValue('FACULTY');
    render(<RestrictedApplicationsPage />);

    expect(screen.getByRole('alert')).toHaveTextContent('Administrator Access Required');
    expect(getRestrictedAppsMock).not.toHaveBeenCalled();
  });

  it('renders policies, lab names, real counts, and the rename-bypass honesty banner', async () => {
    render(<RestrictedApplicationsPage />);

    expect(await screen.findByText('Steam Client')).toBeInTheDocument();
    expect(screen.getByText('steam.exe')).toBeInTheDocument();
    expect(screen.getByText('All Labs')).toBeInTheDocument();
    expect(screen.getByText('AnyDesk Remote')).toBeInTheDocument();
    expect(screen.getByText('AI Laboratory')).toBeInTheDocument();
    expect(screen.getByText(/can be bypassed by renaming the executable/i)).toBeInTheDocument();
  });

  it('renders empty state when no policies are configured', async () => {
    getRestrictedAppsMock.mockResolvedValue({ items: [], total: 0, limit: 50, offset: 0 });
    render(<RestrictedApplicationsPage />);

    expect(await screen.findByText('No restricted application rules configured')).toBeInTheDocument();
  });

  it('renders load error with retry action and recovers on retry', async () => {
    const user = userEvent.setup();
    getRestrictedAppsMock
      .mockRejectedValueOnce(new Error('Database timeout'))
      .mockResolvedValueOnce(listPayload);

    render(<RestrictedApplicationsPage />);

    expect(await screen.findByText('Unable to load restricted applications')).toBeInTheDocument();
    expect(screen.getByText('Database timeout')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Retry/i }));
    expect(await screen.findByText('Steam Client')).toBeInTheDocument();
  });

  it('validates inputs and normalizes process names to lowercase when creating', async () => {
    const user = userEvent.setup();
    createRestrictedAppMock.mockResolvedValue({
      ...labRule,
      id: 'ra-new-1',
      process_name: 'discord.exe',
      display_name: 'Discord',
      category: 'Other',
      enabled: true,
    });

    render(<RestrictedApplicationsPage />);
    await screen.findByText('Steam Client');

    await user.click(screen.getByRole('button', { name: /Add Application/i }));

    // Empty process validation
    await user.click(screen.getByRole('button', { name: 'Add Policy' }));
    expect(screen.getByRole('alert')).toHaveTextContent('Process name is required');
    expect(createRestrictedAppMock).not.toHaveBeenCalled();

    // Path separator validation
    await user.type(screen.getByLabelText('Process Name'), 'C:\\Games\\Discord.exe');
    await user.click(screen.getByRole('button', { name: 'Add Policy' }));
    expect(screen.getByRole('alert')).toHaveTextContent('without path separators');
    expect(createRestrictedAppMock).not.toHaveBeenCalled();

    // Valid normalized creation
    await user.clear(screen.getByLabelText('Process Name'));
    await user.type(screen.getByLabelText('Process Name'), '  Discord.EXE ');
    await user.type(screen.getByLabelText('Display Name'), ' Discord ');
    await user.selectOptions(screen.getByLabelText('Scope'), 'lab-01');
    await user.click(screen.getByRole('button', { name: 'Add Policy' }));

    await waitFor(() => {
      expect(createRestrictedAppMock).toHaveBeenCalledWith({
        lab_id: 'lab-01',
        process_name: 'discord.exe',
        display_name: 'Discord',
        category: 'Gaming',
        enabled: true,
      });
    });
  });

  it('surfaces backend conflict error inside editor modal without crashing', async () => {
    const user = userEvent.setup();
    createRestrictedAppMock.mockRejectedValue(
      new Error('Restricted application rule already exists for this scope'),
    );

    render(<RestrictedApplicationsPage />);
    await screen.findByText('Steam Client');

    await user.click(screen.getByRole('button', { name: /Add Application/i }));
    await user.type(screen.getByLabelText('Process Name'), 'steam.exe');
    await user.type(screen.getByLabelText('Display Name'), 'Steam Duplicate');
    await user.click(screen.getByRole('button', { name: 'Add Policy' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Restricted application rule already exists for this scope',
    );
  });

  it('locks All Labs mutations for LAB_ADMIN while allowing lab-scoped edits, toggle, and confirmed delete', async () => {
    const user = userEvent.setup();
    getCurrentRoleMock.mockReturnValue('LAB_ADMIN');
    updateRestrictedAppMock.mockResolvedValue({ ...labRule, enabled: true });
    deleteRestrictedAppMock.mockResolvedValue({ status: 'deleted', id: labRule.id });

    render(<RestrictedApplicationsPage />);
    await screen.findByText('Steam Client');

    // Global All Labs policy buttons must be disabled for LAB_ADMIN
    expect(screen.getByRole('button', { name: 'Edit Steam Client' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Disable Steam Client' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Delete Steam Client' })).toBeDisabled();

    // Lab-scoped toggle works
    await user.click(screen.getByRole('button', { name: 'Enable AnyDesk Remote' }));
    await waitFor(() => {
      expect(updateRestrictedAppMock).toHaveBeenCalledWith('ra-lab-1', { enabled: true });
    });

    // LAB_ADMIN editor modal omits All Labs option
    await user.click(screen.getByRole('button', { name: /Add Application/i }));
    expect(screen.queryByRole('option', { name: 'All Labs (Global)' })).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Cancel' }));

    // Delete requires explicit confirmation
    await user.click(screen.getByRole('button', { name: 'Delete AnyDesk Remote' }));
    expect(screen.getByRole('dialog')).toHaveTextContent('Delete Restricted Application');
    expect(deleteRestrictedAppMock).not.toHaveBeenCalled();

    await user.click(screen.getByRole('button', { name: 'Confirm Delete' }));
    await waitFor(() => {
      expect(deleteRestrictedAppMock).toHaveBeenCalledWith('ra-lab-1');
    });
  });

  it('edits an existing policy and submits only changed fields', async () => {
    const user = userEvent.setup();
    updateRestrictedAppMock.mockResolvedValue({
      ...labRule,
      display_name: 'AnyDesk Support Client',
    });

    render(<RestrictedApplicationsPage />);
    await screen.findByText('AnyDesk Remote');

    await user.click(screen.getByRole('button', { name: 'Edit AnyDesk Remote' }));
    const displayInput = screen.getByLabelText('Display Name');
    await user.clear(displayInput);
    await user.type(displayInput, 'AnyDesk Support Client');
    await user.click(screen.getByRole('button', { name: 'Save Changes' }));

    await waitFor(() => {
      expect(updateRestrictedAppMock).toHaveBeenCalledWith('ra-lab-1', {
        display_name: 'AnyDesk Support Client',
      });
    });
  });

  it('handles LAB_ADMIN with zero assigned labs calmly while still failing loudly on genuine API errors', async () => {
    getCurrentRoleMock.mockReturnValue('LAB_ADMIN');
    getLabsMock.mockResolvedValueOnce([]);
    getRestrictedAppsMock.mockRejectedValueOnce(
      new Error('Only a super administrator can manage all-labs policies'),
    );

    const { unmount } = render(<RestrictedApplicationsPage />);

    expect(await screen.findByRole('status')).toHaveTextContent(
      'No Laboratories Assigned to This Account',
    );
    expect(screen.getByRole('button', { name: /Add Application/i })).toBeDisabled();
    unmount();

    // Non-scope error (e.g. backend 500) must still show fatal error + Retry
    getLabsMock.mockResolvedValueOnce([]);
    getRestrictedAppsMock.mockRejectedValueOnce(new Error('HTTP Error 500'));
    render(<RestrictedApplicationsPage />);

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Unable to load restricted applications',
    );
    expect(screen.getByRole('button', { name: /Retry/i })).toBeInTheDocument();
  });
});
