import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import UsersPage from './UsersPage';
import { Notifications, Settings, ShutdownEvents } from './ConfigPages';

describe('pilot honesty pages', () => {
  it('replaces the fabricated user directory with an unavailable state', () => {
    render(<UsersPage />);

    expect(screen.getByRole('status')).toHaveTextContent(
      'User management is not available in this pilot.',
    );
    expect(screen.queryByRole('button', { name: /add|export/i })).not.toBeInTheDocument();
    expect(screen.queryByText('Aisha Patel')).not.toBeInTheDocument();
  });

  it('states that shutdown execution is disabled and offers no cancellation action', () => {
    render(<ShutdownEvents />);

    expect(screen.getByRole('status')).toHaveTextContent(
      'Shutdown execution is disabled in this pilot.',
    );
    expect(screen.queryByRole('button', { name: /cancel shutdown/i })).not.toBeInTheDocument();
    expect(screen.queryByText('PC-12')).not.toBeInTheDocument();
  });

  it('routes notifications to the real Alerts page instead of sample rows', () => {
    render(
      <MemoryRouter initialEntries={['/notifications']}>
        <Routes>
          <Route path="/notifications" element={<Notifications />} />
          <Route path="/alerts" element={<div>Real alerts page</div>} />
        </Routes>
      </MemoryRouter>,
    );

    expect(screen.getByText('Real alerts page')).toBeInTheDocument();
    expect(screen.queryByText('Administrator Access Attempt')).not.toBeInTheDocument();
  });

  it('shows read-only pilot limitations, security scope, privacy, and retention rules without editable controls', () => {
    render(<Settings />);

    expect(screen.getByText(/Pilot scope & limitations/i)).toBeInTheDocument();
    expect(screen.getByText(/Application usage and restricted-application process-name detection are active/i)).toBeInTheDocument();
    expect(screen.getByText(/Login-event monitoring and verified student-to-session-to-workstation identity mapping are not yet active/i)).toBeInTheDocument();
    expect(screen.getByText(/visible only to Lab Administrators \(LAB_ADMIN\) and Super Administrators \(SUPER_ADMIN\)/i)).toBeInTheDocument();
    expect(screen.getByText(/retained for 30 days by default/i)).toBeInTheDocument();
    expect(screen.getByText('Website and application blocking are not available.')).toBeInTheDocument();
    expect(screen.getByText('Shutdown execution is disabled.')).toBeInTheDocument();
    expect(screen.getByText('Website-domain monitoring is not available.')).toBeInTheDocument();
    expect(screen.getByText(/Energy figures are modeled estimates, not measured/)).toBeInTheDocument();
    expect(screen.getByText('Monitoring covers only enrolled workstations.')).toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });
});
