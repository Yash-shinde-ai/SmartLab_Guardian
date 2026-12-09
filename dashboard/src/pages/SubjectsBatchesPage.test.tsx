import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import SubjectsBatchesPage from './SubjectsBatchesPage';
import { ApiClient } from '../services/api';

vi.mock('../services/api', () => ({
  ApiClient: {
    getCurrentRole: vi.fn(),
    getAdminId: vi.fn(),
    getLabs: vi.fn(),
    getDevices: vi.fn(),
    getSchedules: vi.fn(),
    getScheduleTeachers: vi.fn(),
    getActivityReports: vi.fn(),
    createSchedule: vi.fn(),
    updateSchedule: vi.fn(),
    deleteSchedule: vi.fn(),
  },
}));

const getCurrentRoleMock = vi.mocked(ApiClient.getCurrentRole);
const getAdminIdMock = vi.mocked(ApiClient.getAdminId);
const getLabsMock = vi.mocked(ApiClient.getLabs);
const getDevicesMock = vi.mocked(ApiClient.getDevices);
const getSchedulesMock = vi.mocked(ApiClient.getSchedules);
const getScheduleTeachersMock = vi.mocked(ApiClient.getScheduleTeachers);
const getActivityReportsMock = vi.mocked(ApiClient.getActivityReports);
const createScheduleMock = vi.mocked(ApiClient.createSchedule);

function renderPage() {
  return render(
    <MemoryRouter>
      <SubjectsBatchesPage />
    </MemoryRouter>,
  );
}

describe('SubjectsBatchesPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    getCurrentRoleMock.mockReturnValue('LAB_ADMIN');
    getAdminIdMock.mockReturnValue('admin-1');
    getScheduleTeachersMock.mockResolvedValue([
      { admin_id: 'teacher-1', username: 'Prof. One', role: 'SUBJECT_TEACHER', lab_ids: ['lab-01'] },
      { admin_id: 'teacher-2', username: 'Prof. Two', role: 'SUBJECT_TEACHER', lab_ids: ['lab-01'] },
    ]);
    getLabsMock.mockResolvedValue([
      { lab_id: 'lab-01', name: 'Systems Lab', description: null, total_devices: 2, online_devices: 2 },
    ]);
    getDevicesMock.mockResolvedValue([
      {
        device_id: 'dev-01',
        pc_number: 'PC-01',
        device_name: 'Sys-01',
        lab_id: 'lab-01',
        lab_name: 'Systems Lab',
        last_seen_at: new Date().toISOString(),
        state: 'ACTIVE',
        telemetry: null,
        activity: null,
      },
      {
        device_id: 'dev-02',
        pc_number: 'PC-02',
        device_name: 'Sys-02',
        lab_id: 'lab-01',
        lab_name: 'Systems Lab',
        last_seen_at: new Date().toISOString(),
        state: 'ACTIVE',
        telemetry: null,
        activity: null,
      },
    ]);
    getSchedulesMock.mockResolvedValue([
      {
        schedule_id: 'sched-1',
        lab_id: 'lab-01',
        schedule_name: 'OS Lab Session',
        description: null,
        weekday: 1,
        schedule_date: null,
        start_time: '09:00:00',
        end_time: '11:00:00',
        enabled: true,
        subject_ref: 'CS-301',
        subject_name: 'Operating Systems',
        batch_ref: 'BATCH-A',
        batch_name: 'CSE Batch A',
        teacher_admin_id: 'teacher-1',
        workstation_ids: ['dev-01'],
      },
    ]);
    getActivityReportsMock.mockResolvedValue({
      items: [
        {
          event_id: 'ev-1',
          source_type: 'APPLICATION_SESSION',
          device_id: 'dev-01',
          lab_id: 'lab-01',
          event_type: 'APPLICATION_SESSION',
          severity: null,
          subject_username: 'student01',
          occurred_at: new Date().toISOString(),
          received_at: new Date().toISOString(),
          attribution_status: 'SCHEDULED',
          schedule_id: 'sched-1',
          schedule_name: 'OS Lab Session',
          subject_name: 'Operating Systems',
          subject_ref: 'CS-301',
          batch_name: 'CSE Batch A',
          batch_ref: 'BATCH-A',
          teacher_admin_id: 'teacher-1',
          alert_id: null,
          alert_title: null,
          alert_severity: null,
          details: { process_name: 'code.exe' },
        },
      ],
      total: 1,
      limit: 500,
      offset: 0,
    });
  });

  it('derives subject and batch assignments and opens Activity links', async () => {
    const user = userEvent.setup();
    renderPage();

    expect(await screen.findByText('Operating Systems')).toBeInTheDocument();
    expect(screen.getByText('CS-301')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /View Activity/i })).toHaveAttribute(
      'href',
      '/security-activity?subject_ref=CS-301',
    );

    await user.click(screen.getByRole('button', { name: /Batches \(1\)/i }));
    expect(screen.getByText('CSE Batch A')).toBeInTheDocument();
    expect(screen.getByText('BATCH-A')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /View Activity/i })).toHaveAttribute(
      'href',
      '/security-activity?batch_ref=BATCH-A',
    );
  });

  it('creates a practical schedule with Subject, Batch, Teacher, and Workstation scope via createSchedule', async () => {
    const user = userEvent.setup();
    createScheduleMock.mockResolvedValue({
      schedule_id: 'sched-2',
      lab_id: 'lab-01',
      schedule_name: 'DBMS Practical B2',
      description: null,
      weekday: null,
      schedule_date: '2026-12-08',
      start_time: '14:00:00',
      end_time: '16:00:00',
      enabled: true,
      subject_ref: 'CS-302',
      subject_name: 'Database Systems',
      batch_ref: 'BATCH-B2',
      batch_name: 'CSE Batch B2',
      teacher_admin_id: 'teacher-2',
      workstation_ids: ['dev-02'],
    });

    renderPage();
    await screen.findByText('Operating Systems');

    await user.click(screen.getByRole('button', { name: /Assign Practical/i }));
    const dialog = screen.getByRole('dialog');
    await user.type(within(dialog).getByLabelText('Practical Session Name'), 'DBMS Practical B2');
    await user.type(within(dialog).getByLabelText('Subject Code / Ref'), 'CS-302');
    await user.type(within(dialog).getByLabelText('Subject Name'), 'Database Systems');
    await user.type(within(dialog).getByLabelText('Batch Code / Ref'), 'BATCH-B2');
    await user.type(within(dialog).getByLabelText('Batch Name'), 'CSE Batch B2');
    await user.type(within(dialog).getByLabelText('Subject Teacher Admin ID (Optional)'), 'teacher-2');
    await user.click(within(dialog).getByRole('button', { name: 'PC-02' }));
    await user.click(within(dialog).getByRole('button', { name: /Create Practical/i }));

    await waitFor(() => {
      expect(createScheduleMock).toHaveBeenCalledWith(
        'lab-01',
        expect.objectContaining({
          schedule_name: 'DBMS Practical B2',
          subject_ref: 'CS-302',
          subject_name: 'Database Systems',
          batch_ref: 'BATCH-B2',
          batch_name: 'CSE Batch B2',
          teacher_admin_id: 'teacher-2',
          workstation_ids: ['dev-02'],
        }),
      );
    });
  });

  it('denies unauthorized LAB_ASSISTANT and STUDENT roles cleanly', () => {
    getCurrentRoleMock.mockReturnValue('LAB_ASSISTANT');
    const { unmount } = renderPage();
    expect(screen.getByRole('alert')).toHaveTextContent('Access Restricted');
    expect(getLabsMock).not.toHaveBeenCalled();
    unmount();

    getCurrentRoleMock.mockReturnValue('STUDENT');
    renderPage();
    expect(screen.getByRole('alert')).toHaveTextContent('Access Restricted');
  });

  it('allows SUBJECT_TEACHER to inspect and manage practical schedules via /labs and /schedules/teachers', async () => {
    getCurrentRoleMock.mockReturnValue('SUBJECT_TEACHER');
    getAdminIdMock.mockReturnValue('teacher-1');
    getScheduleTeachersMock.mockResolvedValue([
      { admin_id: 'teacher-1', username: 'Prof. One', role: 'SUBJECT_TEACHER', lab_ids: ['lab-01'] },
    ]);
    renderPage();

    expect(await screen.findByText('Operating Systems')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Assign Practical/i })).toBeInTheDocument();
    expect(getLabsMock).toHaveBeenCalled();
    expect(getDevicesMock).toHaveBeenCalled();
    expect(getSchedulesMock).toHaveBeenCalledWith('lab-01');
  });
});
