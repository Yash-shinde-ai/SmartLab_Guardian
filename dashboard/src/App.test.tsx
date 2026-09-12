import { render, screen } from '@testing-library/react';
import AppRouter from './router';

describe('SmartLab Guardian dashboard', () => {
    beforeEach(() => {
        window.localStorage.clear();
        window.history.pushState({}, '', '/dashboard');
    });

    it('renders the premium laboratory command-center dashboard for authenticated users', () => {
        window.localStorage.setItem('access_token', 'demo-token');

        render(<AppRouter />);

        expect(screen.getAllByText('Dashboard').length).toBeGreaterThan(0);
        expect(screen.getAllByText('SmartLab').length).toBeGreaterThan(0);
        expect(screen.getAllByText('Guardian').length).toBeGreaterThan(0);
    });
});
