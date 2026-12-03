import { ApiClient } from './api';

describe('ApiClient device requests', () => {
    beforeEach(() => {
        localStorage.setItem('access_token', 'test-token');
    });

    afterEach(() => {
        vi.restoreAllMocks();
        localStorage.clear();
    });

    it('returns the backend device response', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify([
            {
                device_id: 'PC-01',
                pc_number: 'PC-01',
                device_name: 'Lab PC 01',
                lab_name: 'Lab A',
                lab_id: 'LAB-A',
                last_seen_at: null,
                state: 'ACTIVE',
                telemetry: {
                    event_id: 'telemetry-1',
                    collected_at: '2026-09-13T00:00:00Z',
                    cpu_percent: 18,
                    memory_percent: 61,
                    disk_percent: 40,
                    bytes_sent: 1,
                    bytes_received: 2,
                    uptime_seconds: 3,
                },
                activity: null,
            },
        ]), { status: 200, headers: { 'Content-Type': 'application/json' } })));

        const devices = await ApiClient.getDevices();

        expect(devices[0].pc_number).toBe('PC-01');
        expect(devices[0].telemetry?.cpu_percent).toBe(18);
        expect(fetch).toHaveBeenCalledWith('/api/v1/devices', expect.objectContaining({
            headers: expect.any(Headers),
        }));
    });

    it('surfaces backend failures instead of returning mock devices', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: 'Backend unavailable' }), {
            status: 503,
            headers: { 'Content-Type': 'application/json' },
        })));

        await expect(ApiClient.getDevices()).rejects.toThrow('Backend unavailable');
    });
});

describe('ApiClient dashboard stats and audit logs', () => {
    beforeEach(() => {
        localStorage.setItem('access_token', 'test-token');
    });

    afterEach(() => {
        vi.restoreAllMocks();
        localStorage.clear();
    });

    it('returns dashboard statistics from backend', async () => {
        const mockStats = {
            total_labs: 3,
            total_workstations: 25,
            online_workstations: 20,
            offline_workstations: 5,
            active_workstations: 15,
            idle_workstations: 5,
            energy_savings_kwh: null,
            carbon_savings_kg: null,
        };

        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(mockStats), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
        })));

        const stats = await ApiClient.getDashboardStats();

        expect(stats.total_labs).toBe(3);
        expect(stats.total_workstations).toBe(25);
        expect(stats.online_workstations).toBe(20);
        expect(stats.energy_savings_kwh).toBeNull();
        expect(fetch).toHaveBeenCalledWith('/api/v1/dashboard/stats', expect.objectContaining({
            headers: expect.any(Headers),
        }));
    });

    it('returns paginated audit logs from backend', async () => {
        const mockAuditLogs = [
            {
                event_id: 1,
                admin_id: 'admin-1',
                admin_username: 'admin',
                action: 'SCHEDULE_CREATED',
                resource_type: 'SCHEDULE',
                resource_id: 'SCHED-01',
                lab_id: 'LAB-A',
                result: 'SUCCESS',
                details: {},
                recorded_at: '2026-10-31T20:00:00Z',
            },
        ];

        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(mockAuditLogs), {
            status: 200,
            headers: {
                'Content-Type': 'application/json',
                'X-Total-Count': '1',
            },
        })));

        const result = await ApiClient.getAuditLogs({ limit: 10, offset: 0, lab_id: 'LAB-A' });

        expect(result).toHaveLength(1);
        expect(result[0].action).toBe('SCHEDULE_CREATED');
        expect(fetch).toHaveBeenCalledWith(
            expect.stringContaining('/api/v1/audit-logs?limit=10&offset=0&lab_id=LAB-A'),
            expect.objectContaining({
                headers: expect.any(Headers),
            }),
        );
    });

    it('returns energy analytics from backend', async () => {
        const mockEnergyResponse = {
            reporting_period: 'today',
            start_time: '2026-10-31T00:00:00Z',
            end_time: '2026-10-31T20:00:00Z',
            is_estimated: true,
            measurement_type: 'ESTIMATED',
            calculation_method: 'Test calculation',
            assumptions: {
                idle_wattage: 65,
                standby_wattage: 2,
                delta_wattage: 63,
                tariff_per_kwh: 0.15,
                currency: 'USD',
                co2_factor_kg_per_kwh: 0.82,
            },
            total_labs: 1,
            total_workstations: 10,
            total_shutdown_events: 5,
            total_saved_hours: 15.0,
            total_energy_saved_kwh: 0.945,
            total_cost_saved: 0.14,
            co2_avoided_kg: 0.775,
            labs: [],
        };

        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(mockEnergyResponse), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
        })));

        const result = await ApiClient.getEnergyAnalytics({ time_range: 'today', lab_id: 'LAB-01' });

        expect(result.is_estimated).toBe(true);
        expect(result.total_energy_saved_kwh).toBe(0.945);
        expect(result.assumptions.delta_wattage).toBe(63);
        expect(fetch).toHaveBeenCalledWith(
            expect.stringContaining('/api/v1/analytics/energy?time_range=today&lab_id=LAB-01'),
            expect.objectContaining({
                headers: expect.any(Headers),
            }),
        );
    });
});

describe('ApiClient Stage 2B authentication and session lifecycle', () => {
    afterEach(() => {
        vi.restoreAllMocks();
        localStorage.clear();
    });

    it('logs in using WEB_DASHBOARD identity rather than hardcoded PC-01 and stores session metadata', async () => {
        const expiresAt = new Date(Date.now() + 30 * 60_000).toISOString();
        const fetchMock = vi.fn()
            .mockResolvedValueOnce(new Response(JSON.stringify({ status: 'PENDING' }), { status: 200 }))
            .mockResolvedValueOnce(new Response(JSON.stringify({
                admin_session_id: 'sess-123',
                admin_id: 'adm-123',
                device_id: 'WEB_DASHBOARD',
                access_token: 'tok-xyz',
                role: 'SUPER_ADMIN',
                expires_at: expiresAt,
            }), { status: 200 }));
        vi.stubGlobal('fetch', fetchMock);

        await ApiClient.login({ username: 'admin', password: 'SuperSecretPassword123!' });

        expect(fetchMock).toHaveBeenCalledTimes(2);
        const attemptBody = JSON.parse((fetchMock.mock.calls[0][1] as RequestInit).body as string);
        const loginBody = JSON.parse((fetchMock.mock.calls[1][1] as RequestInit).body as string);
        expect(attemptBody.device_id).toBe('WEB_DASHBOARD');
        expect(attemptBody.device_id).not.toBe('PC-01');
        expect(loginBody.device_id).toBe('WEB_DASHBOARD');
        expect(loginBody.event_id).toBe(attemptBody.event_id);
        expect(localStorage.getItem('access_token')).toBe('tok-xyz');
        expect(localStorage.getItem('admin_id')).toBe('adm-123');
        expect(localStorage.getItem('expires_at')).toBe(expiresAt);
    });

    it('uses an explicit or configured dynamic device_id when provided', async () => {
        const fetchMock = vi.fn()
            .mockResolvedValueOnce(new Response(JSON.stringify({ status: 'PENDING' }), { status: 200 }))
            .mockResolvedValueOnce(new Response(JSON.stringify({
                access_token: 'tok-dyn',
                role: 'LAB_ADMIN',
                expires_at: new Date(Date.now() + 60_000).toISOString(),
            }), { status: 200 }));
        vi.stubGlobal('fetch', fetchMock);

        await ApiClient.login({ username: 'lab', password: 'SecretPassword123!', device_id: 'PC-LAB-09' });

        const attemptBody = JSON.parse((fetchMock.mock.calls[0][1] as RequestInit).body as string);
        expect(attemptBody.device_id).toBe('PC-LAB-09');
    });

    it('calls server-side POST /auth/admin/logout and clears local storage cleanly', async () => {
        localStorage.setItem('access_token', 'tok-active');
        localStorage.setItem('role', 'SUPER_ADMIN');
        localStorage.setItem('admin_id', 'adm-1');
        localStorage.setItem('expires_at', new Date(Date.now() + 60_000).toISOString());

        const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ status: 'LOGGED_OUT' }), { status: 200 }));
        vi.stubGlobal('fetch', fetchMock);

        await ApiClient.logout();

        expect(fetchMock).toHaveBeenCalledWith(
            '/api/v1/auth/admin/logout',
            expect.objectContaining({
                method: 'POST',
                headers: expect.objectContaining({
                    Authorization: 'Bearer tok-active',
                }),
            }),
        );
        expect(localStorage.getItem('access_token')).toBeNull();
        expect(localStorage.getItem('role')).toBeNull();
        expect(localStorage.getItem('admin_id')).toBeNull();
        expect(localStorage.getItem('expires_at')).toBeNull();
    });

    it('clears expired local sessions consistently before making requests and on 401 responses', async () => {
        localStorage.setItem('access_token', 'tok-expired');
        localStorage.setItem('expires_at', new Date(Date.now() - 10_000).toISOString());
        const fetchMock = vi.fn();
        vi.stubGlobal('fetch', fetchMock);

        await expect(ApiClient.getDevices()).rejects.toThrow('Session expired');
        expect(fetchMock).not.toHaveBeenCalled();
        expect(localStorage.getItem('access_token')).toBeNull();

        localStorage.setItem('access_token', 'tok-revoked');
        localStorage.setItem('expires_at', new Date(Date.now() + 60_000).toISOString());
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: 'Authentication required' }), { status: 401 })));

        await expect(ApiClient.getDevices()).rejects.toThrow('Authentication required');
        expect(localStorage.getItem('access_token')).toBeNull();
    });
});