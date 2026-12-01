/**
 * SchedulesPage tests
 *
 * Verifies:
 * - Page loads schedules from the backend API on mount.
 * - Persisted schedule ID (from the server response) is shown, not a fake local one.
 * - Create calls the API and uses the server-returned schedule.
 * - Edit calls the API update endpoint.
 * - Delete calls the API delete endpoint.
 * - API error on load displays an error message.
 * - No hardcoded/mock fallback schedule data is ever used.
 */
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import SchedulesPage from './SchedulesPage';

// ---------------------------------------------------------------------------
// Mock ApiClient
// ---------------------------------------------------------------------------

const {
  getLabs,
  getSchedules,
  createSchedule,
  updateSchedule,
  deleteSchedule,
} = vi.hoisted(() => ({
  getLabs: vi.fn(),
  getSchedules: vi.fn(),
  createSchedule: vi.fn(),
  updateSchedule: vi.fn(),
  deleteSchedule: vi.fn(),
}));

vi.mock('../services/api', () => ({
  ApiClient: { getLabs, getSchedules, createSchedule, updateSchedule, deleteSchedule },
}));

// ---------------------------------------------------------------------------
// Fixtures
// ---------------------------------------------------------------------------

const LAB_A = { lab_id: 'LAB-A', name: 'Alpha Lab', description: null, total_devices: 3, online_devices: 2 };

const SCHEDULE_1 = {
  schedule_id: 'real-uuid-aaaa-bbbb-cccc-ddddeeeeeeee',
  lab_id: 'LAB-A',
  schedule_name: 'Morning Session',
  description: null,
  weekday: 0,
  schedule_date: null,
  start_time: '09:00:00',
  end_time: '12:00:00',
  enabled: true,
};

const SCHEDULE_CREATED = {
  schedule_id: 'real-uuid-1111-2222-3333-444455556666',
  lab_id: 'LAB-A',
  schedule_name: 'New API Schedule',
  description: null,
  weekday: null,
  schedule_date: null,
  start_time: '14:00:00',
  end_time: '16:00:00',
  enabled: true,
};

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

describe('SchedulesPage', () => {
  beforeEach(() => {
    getLabs.mockReset();
    getSchedules.mockReset();
    createSchedule.mockReset();
    updateSchedule.mockReset();
    deleteSchedule.mockReset();
  });

  it('loads and displays schedules from the backend API', async () => {
    getLabs.mockResolvedValue([LAB_A]);
    getSchedules.mockResolvedValue([SCHEDULE_1]);

    render(<SchedulesPage />);

    // Loading state first
    expect(screen.getByText(/loading schedules from database/i)).toBeInTheDocument();

    // Then the schedule name appears
    await waitFor(() => {
      expect(screen.getByText('Morning Session')).toBeInTheDocument();
    });

    expect(getLabs).toHaveBeenCalledTimes(1);
    expect(getSchedules).toHaveBeenCalledWith('LAB-A');
  });

  it('shows the server-persisted schedule ID, not a fake local ID', async () => {
    getLabs.mockResolvedValue([LAB_A]);
    getSchedules.mockResolvedValue([SCHEDULE_1]);

    render(<SchedulesPage />);

    await waitFor(() => screen.getByText('Morning Session'));

    // The truncated UUID should appear in the DOM (first 8 chars)
    const truncated = SCHEDULE_1.schedule_id.slice(0, 8);
    expect(screen.getByText(new RegExp(truncated))).toBeInTheDocument();

    // There must be NO fake SCH- prefix ids
    expect(screen.queryByText(/SCH-\d+/)).toBeNull();
  });

  it('does not fall back to hardcoded demo schedules on empty API response', async () => {
    getLabs.mockResolvedValue([LAB_A]);
    getSchedules.mockResolvedValue([]);

    render(<SchedulesPage />);

    await waitFor(() => screen.getByText(/no schedules yet/i));

    // None of the old demo schedule names should appear
    expect(screen.queryByText('Morning Practical')).toBeNull();
    expect(screen.queryByText('End of Day Shutdown')).toBeNull();
    expect(screen.queryByText('Energy Saving Warning')).toBeNull();
  });

  it('shows an error message when the API fails to load', async () => {
    getLabs.mockRejectedValue(new Error('Unable to load schedules'));

    render(<SchedulesPage />);

    await waitFor(() => {
      const errorEls = screen.getAllByText(/unable to load schedules/i);
      expect(errorEls.length).toBeGreaterThan(0);
    });

    // No schedules should be rendered
    expect(screen.queryByText('Morning Session')).toBeNull();
  });

  it('calls createSchedule API and uses the server-returned persisted object', async () => {
    getLabs.mockResolvedValue([LAB_A]);
    getSchedules.mockResolvedValue([]);
    createSchedule.mockResolvedValue(SCHEDULE_CREATED);

    render(<SchedulesPage />);

    await waitFor(() => screen.getByText(/no schedules yet/i));

    // Open the form
    fireEvent.click(screen.getByText(/create schedule/i));

    // Fill in the name
    const nameInput = screen.getByPlaceholderText(/e.g. Morning Practical/i);
    fireEvent.change(nameInput, { target: { value: 'New API Schedule' } });

    // Submit
    const createBtns = screen.getAllByRole('button', { name: /create schedule/i });
    const submitBtn = createBtns[createBtns.length - 1]; // The one in the modal
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(createSchedule).toHaveBeenCalledTimes(1);
    });

    // The server-returned schedule name must appear
    await waitFor(() => {
      expect(screen.getByText('New API Schedule')).toBeInTheDocument();
    });

    // The server-returned ID's prefix must be shown, not a fake SCH-
    const truncated = SCHEDULE_CREATED.schedule_id.slice(0, 8);
    expect(screen.getByText(new RegExp(truncated))).toBeInTheDocument();
    expect(screen.queryByText(/SCH-\d+/)).toBeNull();
  });

  it('calls updateSchedule API when saving an edited schedule', async () => {
    const updatedSchedule = { ...SCHEDULE_1, schedule_name: 'Updated Morning Session' };
    getLabs.mockResolvedValue([LAB_A]);
    getSchedules.mockResolvedValue([SCHEDULE_1]);
    updateSchedule.mockResolvedValue(updatedSchedule);

    render(<SchedulesPage />);

    await waitFor(() => screen.getByText('Morning Session'));

    // Open action menu for the schedule
    const moreBtn = screen.getByRole('button', { name: '' }); // MoreHorizontal icon button
    fireEvent.click(moreBtn);

    const editBtn = screen.getByRole('button', { name: /edit/i });
    fireEvent.click(editBtn);

    // Update the name
    const nameInput = screen.getByPlaceholderText(/e.g. Morning Practical/i);
    fireEvent.change(nameInput, { target: { value: 'Updated Morning Session' } });

    const saveBtn = screen.getByRole('button', { name: /save changes/i });
    fireEvent.click(saveBtn);

    await waitFor(() => {
      expect(updateSchedule).toHaveBeenCalledWith(SCHEDULE_1.schedule_id, expect.objectContaining({
        schedule_name: 'Updated Morning Session',
      }));
    });

    await waitFor(() => {
      expect(screen.getByText('Updated Morning Session')).toBeInTheDocument();
    });
  });

  it('calls deleteSchedule API and removes the schedule from the list', async () => {
    getLabs.mockResolvedValue([LAB_A]);
    getSchedules.mockResolvedValue([SCHEDULE_1]);
    deleteSchedule.mockResolvedValue(undefined);

    render(<SchedulesPage />);

    await waitFor(() => screen.getByText('Morning Session'));

    // Open action menu
    const moreBtn = screen.getAllByRole('button').find((b) => b.className.includes('schedule-more'));
    if (!moreBtn) throw new Error('Could not find more button');
    fireEvent.click(moreBtn);

    const deleteBtn = screen.getByRole('button', { name: /delete/i });
    fireEvent.click(deleteBtn);

    // Confirm dialog appears
    await waitFor(() => screen.getByText(/delete schedule\?/i));

    const confirmBtn = screen.getByRole('button', { name: /delete schedule/i });
    fireEvent.click(confirmBtn);

    await waitFor(() => {
      expect(deleteSchedule).toHaveBeenCalledWith(SCHEDULE_1.schedule_id);
    });

    // Schedule should be gone from the list
    await waitFor(() => {
      expect(screen.queryByText('Morning Session')).toBeNull();
    });
  });

  it('shows an operation error when deleteSchedule API fails', async () => {
    getLabs.mockResolvedValue([LAB_A]);
    getSchedules.mockResolvedValue([SCHEDULE_1]);
    deleteSchedule.mockRejectedValue(new Error('Unable to delete schedule'));

    render(<SchedulesPage />);

    await waitFor(() => screen.getByText('Morning Session'));

    const moreBtn = screen.getAllByRole('button').find((b) => b.className.includes('schedule-more'));
    if (!moreBtn) throw new Error('Could not find more button');
    fireEvent.click(moreBtn);

    const deleteBtn = screen.getByRole('button', { name: /delete/i });
    fireEvent.click(deleteBtn);

    await waitFor(() => screen.getByText(/delete schedule\?/i));
    fireEvent.click(screen.getByRole('button', { name: /delete schedule/i }));

    await waitFor(() => {
      expect(screen.getByText(/unable to delete schedule/i)).toBeInTheDocument();
    });

    // Schedule must still be shown (was not removed on error)
    expect(screen.getByText('Morning Session')).toBeInTheDocument();
  });
});
