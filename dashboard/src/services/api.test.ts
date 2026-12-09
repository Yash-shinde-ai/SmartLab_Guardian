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

    it('sends authenticated update and decommission requests for a workstation', async () => {
        const fetchMock = vi.fn()
            .mockResolvedValueOnce(new Response(JSON.stringify({
                device_id: 'PC/07',
                pc_number: 'PC/07',
                device_name: 'Updated workstation',
                hostname: 'PC-07-HOST',
                details: 'Workstation notes',
                lab_name: 'Lab B',
                lab_id: 'LAB-B',
                last_seen_at: null,
            }), { status: 200, headers: { 'Content-Type': 'application/json' } }))
            .mockResolvedValueOnce(new Response(JSON.stringify({
                device_id: 'PC/07',
                status: 'DECOMMISSIONED',
                decommissioned_at: '2026-12-01T12:00:00Z',
            }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
        vi.stubGlobal('fetch', fetchMock);

        await ApiClient.updateWorkstation('PC/07', {
            device_name: 'Updated workstation',
            hostname: 'PC-07-HOST',
            details: 'Workstation notes',
            lab_id: 'LAB-B',
        });
        await ApiClient.decommissionWorkstation('PC/07');

        expect(fetchMock).toHaveBeenNthCalledWith(1, '/api/v1/workstation-enrollments/PC%2F07', expect.objectContaining({
            method: 'PUT',
            headers: expect.any(Headers),
            body: JSON.stringify({
                device_name: 'Updated workstation',
                hostname: 'PC-07-HOST',
                details: 'Workstation notes',
                lab_id: 'LAB-B',
            }),
        }));
        expect(fetchMock).toHaveBeenNthCalledWith(2, '/api/v1/workstation-enrollments/PC%2F07', expect.objectContaining({
            method: 'DELETE',
            headers: expect.any(Headers),
        }));
    });
});

describe('ApiClient system health', () => {
    afterEach(() => {
        vi.restoreAllMocks();
        localStorage.clear();
    });

    it('fetches the existing public health endpoint', async () => {
        const fetchMock = vi.fn().mockResolvedValue(
            new Response(JSON.stringify({ status: 'ok' }), {
                status: 200,
                headers: { 'Content-Type': 'application/json' },
            }),
        );
        vi.stubGlobal('fetch', fetchMock);

        await expect(ApiClient.getHealth()).resolves.toEqual({ status: 'ok' });
        expect(fetchMock).toHaveBeenCalledWith('/health');
    });

    it('surfaces an unavailable health endpoint', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(null, { status: 503 })));

        await expect(ApiClient.getHealth()).rejects.toThrow('Health check failed with HTTP 503');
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

        const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(mockEnergyResponse), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
        }));
        vi.stubGlobal('fetch', fetchMock);

        const result = await ApiClient.getEnergyAnalytics({
            time_range: 'today',
            start_time: '2026-10-31T00:00:00Z',
            end_time: '2026-11-01T00:00:00Z',
            lab_id: 'LAB-01',
            device_id: 'PC-01',
            granularity: 'weekly',
        });

        expect(result.is_estimated).toBe(true);
        expect(result.total_energy_saved_kwh).toBe(0.945);
        expect(result.assumptions.delta_wattage).toBe(63);
        expect(fetchMock).toHaveBeenCalledWith(
            expect.stringContaining('/api/v1/analytics/energy?'),
            expect.objectContaining({ headers: expect.any(Headers) }),
        );
        const requestUrl = new URL(fetchMock.mock.calls[0][0] as string, 'http://localhost');
        expect(requestUrl.searchParams.get('time_range')).toBe('today');
        expect(requestUrl.searchParams.get('start_time')).toBe('2026-10-31T00:00:00Z');
        expect(requestUrl.searchParams.get('end_time')).toBe('2026-11-01T00:00:00Z');
        expect(requestUrl.searchParams.get('lab_id')).toBe('LAB-01');
        expect(requestUrl.searchParams.get('device_id')).toBe('PC-01');
        expect(requestUrl.searchParams.get('granularity')).toBe('weekly');
        const requestHeaders = (fetchMock.mock.calls[0][1] as RequestInit).headers as Headers;
        expect(requestHeaders.get('Authorization')).toBe('Bearer test-token');
    });

    it('sends dashboard estimates to the admin-authenticated endpoint', async () => {
        const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({
            device_id: 'PC-01',
            consumption: {
                duration_seconds: 3600,
                power_watts: 100,
                energy_kwh: 0.1,
                cost: null,
                currency: null,
                measurement_type: 'ESTIMATED',
                power_method: 'PROFILE_CUSTOM',
                is_calibrated: false,
                is_energy_measured: false,
            },
            potential_savings: null,
            is_calibrated: false,
            physically_verified_power_off: false,
            verification_note: 'Not independently verified',
            profile_note: 'Unmetered estimate',
            read_only: true,
        }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
        vi.stubGlobal('fetch', fetchMock);
        const payload = {
            device_id: 'PC-01',
            duration_seconds: 3600,
            power_watts: 100,
        };

        await ApiClient.estimateEnergy(payload);

        expect(fetchMock).toHaveBeenCalledWith(
            '/api/v1/analytics/energy/admin-estimate',
            expect.objectContaining({
                method: 'POST',
                headers: expect.any(Headers),
                body: JSON.stringify(payload),
            }),
        );
        const requestHeaders = (fetchMock.mock.calls[0][1] as RequestInit).headers as Headers;
        expect(requestHeaders.get('Authorization')).toBe('Bearer test-token');
        expect(requestHeaders.get('X-Device-Token')).toBeNull();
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
        expect(ApiClient.getAdminId()).toBe('adm-123');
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

        await expect(ApiClient.logout()).resolves.toBe('logged-out');

        expect(fetchMock).toHaveBeenCalledTimes(1);
        const [url, init] = fetchMock.mock.calls[0];
        expect(url).toBe('/api/v1/auth/admin/logout');
        expect((init as RequestInit).method).toBe('POST');
        expect((init as RequestInit).body).toBeUndefined();
        const headers = new Headers((init as RequestInit).headers);
        expect(headers.get('Authorization')).toBe('Bearer tok-active');
        expect(headers.has('Content-Type')).toBe(false);
        expect(localStorage.getItem('access_token')).toBeNull();
        expect(localStorage.getItem('role')).toBeNull();
        expect(localStorage.getItem('admin_id')).toBeNull();
        expect(localStorage.getItem('expires_at')).toBeNull();
    });

    it('treats a 204 logout response as confirmed revocation', async () => {
        localStorage.setItem('access_token', 'tok-active');
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(null, { status: 204 })));

        await expect(ApiClient.logout()).resolves.toBe('logged-out');
        expect(localStorage.getItem('access_token')).toBeNull();
    });

    it.each([401, 403])('clears local state when logout returns %s because the server session is invalid', async (status) => {
        localStorage.setItem('access_token', 'tok-expired');
        localStorage.setItem('role', 'SUPER_ADMIN');
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(null, { status })));

        await expect(ApiClient.logout()).resolves.toBe('already-expired');
        expect(localStorage.getItem('access_token')).toBeNull();
        expect(localStorage.getItem('role')).toBeNull();
    });

    it('preserves local state when logout fails due to a network error', async () => {
        localStorage.setItem('access_token', 'tok-active');
        vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('network detail')));

        await expect(ApiClient.logout()).rejects.toThrow('Unable to reach the server.');
        expect(localStorage.getItem('access_token')).toBe('tok-active');
    });

    it('preserves local state when the server does not confirm logout', async () => {
        localStorage.setItem('access_token', 'tok-active');
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(null, { status: 503 })));

        await expect(ApiClient.logout()).rejects.toThrow('HTTP 503');
        expect(localStorage.getItem('access_token')).toBe('tok-active');
    });

    it('shares one in-flight request across concurrent logout calls', async () => {
        localStorage.setItem('access_token', 'tok-active');
        let resolveResponse: (response: Response) => void = () => {
            throw new Error('Logout fetch was not initialized.');
        };
        const fetchMock = vi.fn(() => new Promise<Response>((resolve) => {
            resolveResponse = resolve;
        }));
        vi.stubGlobal('fetch', fetchMock);

        const first = ApiClient.logout();
        const second = ApiClient.logout();

        expect(second).toBe(first);
        expect(fetchMock).toHaveBeenCalledTimes(1);
        resolveResponse(new Response(null, { status: 204 }));
        await Promise.all([first, second]);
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

    it('calls POST /devices/{id}/token/revoke via revokeWorkstationToken', async () => {
        localStorage.setItem('access_token', 'tok-admin');
        localStorage.setItem('expires_at', new Date(Date.now() + 60_000).toISOString());
        const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({
            device_id: 'PC-01',
            status: 'REVOKED',
            enrolled: false,
            device_token: 'must-not-reach-the-page',
            device_token_created_at: null,
        }), { status: 200 }));
        vi.stubGlobal('fetch', fetchMock);

        const result = await ApiClient.revokeWorkstationToken('PC-01');

        expect(result.status).toBe('REVOKED');
        expect(result.enrolled).toBe(false);
        expect(result).not.toHaveProperty('device_token');
        expect(result).not.toHaveProperty('device_token_created_at');
        expect(fetchMock).toHaveBeenCalledTimes(1);
        const [url, init] = fetchMock.mock.calls[0];
        expect(url).toBe('/api/v1/devices/PC-01/token/revoke');
        expect((init as RequestInit).method).toBe('POST');
        expect(new Headers((init as RequestInit).headers).get('Authorization')).toBe('Bearer tok-admin');
    });
});

describe('ApiClient monitoring policies requests', () => {
    beforeEach(() => {
        localStorage.setItem('access_token', 'test-policy-token');
        localStorage.setItem('expires_at', new Date(Date.now() + 60_000).toISOString());
    });

    afterEach(() => {
        vi.restoreAllMocks();
        localStorage.clear();
    });

    it('fetches policies via GET /policies', async () => {
        const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify([
            {
                policy_id: 'pol-1',
                lab_id: 'LAB-01',
                policy_name: 'Evening Lab Shutdown Policy',
                version: 2,
                effective_from: '2026-10-01T00:00:00Z',
                effective_until: null,
                idle_threshold_seconds: 1800,
                minimum_confidence: 0.75,
                warning_duration_seconds: 120,
                allowed_shutdown_start: '20:00:00',
                allowed_shutdown_end: '06:00:00',
                protected_workloads: 'ffmpeg.exe,python.exe',
                presence_required: true,
                enabled: true,
                created_by: 'admin-1',
            },
        ]), { status: 200, headers: { 'Content-Type': 'application/json' } }));
        vi.stubGlobal('fetch', fetchMock);

        const policies = await ApiClient.getPolicies();

        expect(policies).toHaveLength(1);
        expect(policies[0].policy_name).toBe('Evening Lab Shutdown Policy');
        expect(policies[0].version).toBe(2);
        expect(fetchMock).toHaveBeenCalledWith(
            '/api/v1/policies',
            expect.objectContaining({ headers: expect.any(Headers) }),
        );
    });

    it('creates a monitoring policy via POST /policies', async () => {
        const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({
            policy_id: 'pol-new',
            version: 1,
        }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
        vi.stubGlobal('fetch', fetchMock);

        const payload = {
            lab_id: 'LAB-01',
            policy_name: 'Lab 01 Policy',
            effective_from: '2026-10-01T00:00:00Z',
            idle_threshold_seconds: 1800,
            warning_duration_seconds: 120,
            allowed_shutdown_start: '20:00:00',
            allowed_shutdown_end: '06:00:00',
            protected_workloads: ['python.exe'],
            presence_required: true,
            enabled: true,
        };
        const result = await ApiClient.createPolicy(payload);

        expect(result).toEqual({ policy_id: 'pol-new', version: 1 });
        const [url, init] = fetchMock.mock.calls[0];
        expect(url).toBe('/api/v1/policies');
        expect((init as RequestInit).method).toBe('POST');
        expect(JSON.parse(String((init as RequestInit).body))).toEqual(payload);
    });

    it('revises an existing monitoring policy via PUT /policies/{policy_id}', async () => {
        const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({
            policy_id: 'pol-v2',
            version: 2,
        }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
        vi.stubGlobal('fetch', fetchMock);

        const payload = {
            lab_id: 'LAB-01',
            policy_name: 'Lab 01 Policy',
            effective_from: '2026-10-02T00:00:00Z',
            idle_threshold_seconds: 2400,
            warning_duration_seconds: 180,
            allowed_shutdown_start: '21:00:00',
            allowed_shutdown_end: '06:00:00',
            protected_workloads: ['matlab.exe'],
            presence_required: true,
            enabled: true,
        };
        const result = await ApiClient.updatePolicy('pol-1/v1', payload);

        expect(result).toEqual({ policy_id: 'pol-v2', version: 2 });
        const [url, init] = fetchMock.mock.calls[0];
        expect(url).toBe('/api/v1/policies/pol-1%2Fv1');
        expect((init as RequestInit).method).toBe('PUT');
    });

    it('propagates backend errors on policy mutations', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({
            detail: 'Both allowed_shutdown_start and allowed_shutdown_end must be set together',
        }), { status: 422, headers: { 'Content-Type': 'application/json' } })));

        await expect(ApiClient.createPolicy({
            lab_id: 'LAB-01',
            policy_name: 'Broken Policy',
            effective_from: '2026-10-01T00:00:00Z',
            idle_threshold_seconds: 1800,
            allowed_shutdown_start: '20:00:00',
        })).rejects.toThrow('Both allowed_shutdown_start and allowed_shutdown_end must be set together');
    });

    it('fetches filtered policies, policy detail, effective lab policy, status toggles, and archive endpoints', async () => {
        const policyObj = {
            policy_id: 'pol-1',
            lab_id: 'LAB-01',
            policy_name: 'Evening Guard',
            version: 1,
            effective_from: '2026-12-06T00:00:00Z',
            effective_until: null,
            idle_threshold_seconds: 1800,
            minimum_confidence: 0.75,
            warning_duration_seconds: 120,
            allowed_shutdown_start: '20:00:00',
            allowed_shutdown_end: '07:00:00',
            protected_workloads: 'python.exe',
            presence_required: true,
            enabled: true,
            created_by: 'admin-1',
        };
        const fetchMock = vi.fn()
            .mockResolvedValueOnce(new Response(JSON.stringify([policyObj]), { status: 200 }))
            .mockResolvedValueOnce(new Response(JSON.stringify(policyObj), { status: 200 }))
            .mockResolvedValueOnce(new Response(JSON.stringify(policyObj), { status: 200 }))
            .mockResolvedValueOnce(new Response(JSON.stringify({ policy_id: 'pol-2', version: 2, enabled: false }), { status: 200 }))
            .mockResolvedValueOnce(new Response(JSON.stringify({ status: 'archived', policy_id: 'pol-2', version: 2 }), { status: 200 }));
        vi.stubGlobal('fetch', fetchMock);

        const list = await ApiClient.getPolicies({ lab_id: 'LAB-01', enabled: true, active_only: true, limit: 50, offset: 0 });
        expect(list).toHaveLength(1);
        expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/policies?lab_id=LAB-01&enabled=true&active_only=true&limit=50&offset=0');

        const detail = await ApiClient.getPolicy('pol-1');
        expect(detail.policy_name).toBe('Evening Guard');
        expect(fetchMock.mock.calls[1][0]).toBe('/api/v1/policies/pol-1');

        const effective = await ApiClient.getLabEffectivePolicy('LAB-01');
        expect(effective?.policy_id).toBe('pol-1');
        expect(fetchMock.mock.calls[2][0]).toBe('/api/v1/labs/LAB-01/effective-policy');

        const toggled = await ApiClient.updatePolicyStatus('pol-1', false);
        expect(toggled).toEqual({ policy_id: 'pol-2', version: 2, enabled: false });
        expect(fetchMock.mock.calls[3][0]).toBe('/api/v1/policies/pol-1/status');
        expect((fetchMock.mock.calls[3][1] as RequestInit).method).toBe('PATCH');

        const archived = await ApiClient.archivePolicy('pol-2');
        expect(archived).toEqual({ status: 'archived', policy_id: 'pol-2', version: 2 });
        expect(fetchMock.mock.calls[4][0]).toBe('/api/v1/policies/pol-2');
        expect((fetchMock.mock.calls[4][1] as RequestInit).method).toBe('DELETE');
    });
});

describe('ApiClient alerts requests', () => {
    beforeEach(() => {
        localStorage.setItem('access_token', 'test-alerts-token');
        localStorage.setItem('expires_at', new Date(Date.now() + 60_000).toISOString());
    });

    afterEach(() => {
        vi.restoreAllMocks();
        localStorage.clear();
    });

    it('passes filter, search, and pagination query parameters to GET /alerts', async () => {
        const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({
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
            offset: 15,
        }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
        vi.stubGlobal('fetch', fetchMock);

        const res = await ApiClient.getAlerts({
            lab_id: 'LAB-01',
            severity: 'CRITICAL',
            status: 'OPEN',
            search: 'CPU',
            limit: 15,
            offset: 15,
        });

        expect(res.filtered_count).toBe(0);
        const [url] = fetchMock.mock.calls[0];
        expect(url).toBe('/api/v1/alerts?severity=CRITICAL&status=OPEN&lab_id=LAB-01&search=CPU&limit=15&offset=15');
    });

    it('calls POST /alerts/{id}/acknowledge and /resolve', async () => {
        const ackPayload = {
            alert_id: 'alt-1',
            title: 'Test',
            description: 'Test',
            severity: 'HIGH',
            category: 'System',
            status: 'ACKNOWLEDGED',
            source: 'PC Agent',
            created_at: '2026-11-01T10:00:00Z',
        };
        const resPayload = {
            ...ackPayload,
            status: 'RESOLVED',
        };
        const fetchMock = vi.fn()
            .mockResolvedValueOnce(new Response(JSON.stringify(ackPayload), { status: 200, headers: { 'Content-Type': 'application/json' } }))
            .mockResolvedValueOnce(new Response(JSON.stringify(resPayload), { status: 200, headers: { 'Content-Type': 'application/json' } }));
        vi.stubGlobal('fetch', fetchMock);

        await ApiClient.acknowledgeAlert('alt-1/sub');
        expect(fetchMock).toHaveBeenCalledWith(
            '/api/v1/alerts/alt-1%2Fsub/acknowledge',
            expect.objectContaining({ method: 'POST' }),
        );

        await ApiClient.resolveAlert('alt-1/sub');
        expect(fetchMock).toHaveBeenCalledWith(
            '/api/v1/alerts/alt-1%2Fsub/resolve',
            expect.objectContaining({ method: 'POST' }),
        );
    });
});

describe('ApiClient workstation overrides requests', () => {
    beforeEach(() => {
        localStorage.setItem('access_token', 'test-override-token');
        localStorage.setItem('expires_at', new Date(Date.now() + 60_000).toISOString());
    });

    afterEach(() => {
        vi.restoreAllMocks();
        localStorage.clear();
    });

    it('lists device overrides via GET /devices/{id}/overrides', async () => {
        const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify([
            {
                override_id: 'ovr-1',
                device_id: 'PC-01',
                admin_session_id: 'sess-1',
                reason: 'ML practical',
                started_at: '2026-12-06T05:00:00Z',
                expires_at: '2026-12-06T06:00:00Z',
                status: 'ACTIVE',
            },
        ]), { status: 200, headers: { 'Content-Type': 'application/json' } }));
        vi.stubGlobal('fetch', fetchMock);

        const list = await ApiClient.getDeviceOverrides('PC/01', { limit: 50, offset: 0 });
        expect(list).toHaveLength(1);
        expect(list[0].override_id).toBe('ovr-1');
        expect(fetchMock).toHaveBeenCalledWith(
            '/api/v1/devices/PC%2F01/overrides?limit=50&offset=0',
            expect.objectContaining({ headers: expect.any(Headers) }),
        );
    });

    it('creates a workstation override via POST /devices/{id}/overrides', async () => {
        const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({
            override_id: 'ovr-new',
            device_id: 'PC-01',
            admin_session_id: 'sess-1',
            reason: 'Exam session',
            started_at: '2026-12-06T05:00:00Z',
            expires_at: '2026-12-06T06:00:00Z',
            status: 'ACTIVE',
        }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
        vi.stubGlobal('fetch', fetchMock);

        const created = await ApiClient.createDeviceOverride('PC-01', {
            reason: 'Exam session',
            expires_at: '2026-12-06T06:00:00Z',
        });
        expect(created.override_id).toBe('ovr-new');
        const [url, init] = fetchMock.mock.calls[0];
        expect(url).toBe('/api/v1/devices/PC-01/overrides');
        expect((init as RequestInit).method).toBe('POST');
    });

    it('cancels an override via DELETE /overrides/{id} and propagates errors', async () => {
        const fetchMock = vi.fn()
            .mockResolvedValueOnce(new Response(JSON.stringify({ status: 'CANCELLED' }), { status: 200, headers: { 'Content-Type': 'application/json' } }))
            .mockResolvedValueOnce(new Response(JSON.stringify({ detail: 'Override must expire in the future' }), { status: 400, headers: { 'Content-Type': 'application/json' } }));
        vi.stubGlobal('fetch', fetchMock);

        const res = await ApiClient.cancelOverride('ovr/1');
        expect(res.status).toBe('CANCELLED');
        expect(fetchMock).toHaveBeenNthCalledWith(
            1,
            '/api/v1/overrides/ovr%2F1',
            expect.objectContaining({ method: 'DELETE' }),
        );

        await expect(ApiClient.createDeviceOverride('PC-01', {
            reason: 'Past expiry',
            expires_at: '2020-01-01T00:00:00Z',
        })).rejects.toThrow('Override must expire in the future');
    });

    it('extends an active override atomically via POST /overrides/{id}/extend', async () => {
        const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({
            override_id: 'ovr/1',
            device_id: 'PC-01',
            admin_session_id: 'sess-1',
            reason: 'Extended session',
            started_at: '2026-12-06T05:00:00Z',
            expires_at: '2026-12-06T07:00:00Z',
            status: 'ACTIVE',
        }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
        vi.stubGlobal('fetch', fetchMock);

        const extended = await ApiClient.extendOverride('ovr/1', {
            expires_at: '2026-12-06T07:00:00Z',
            reason: 'Extended session',
        });
        expect(extended.override_id).toBe('ovr/1');
        expect(fetchMock).toHaveBeenCalledWith(
            '/api/v1/overrides/ovr%2F1/extend',
            expect.objectContaining({
                method: 'POST',
                body: JSON.stringify({
                    expires_at: '2026-12-06T07:00:00Z',
                    reason: 'Extended session',
                }),
            }),
        );
    });
});

describe('ApiClient operational reports', () => {
    beforeEach(() => {
        localStorage.setItem('access_token', 'test-token');
    });

    afterEach(() => {
        vi.restoreAllMocks();
        localStorage.clear();
    });

    it('requests operational reports with query parameters and omits ALL placeholders', async () => {
        const mockReport = {
            category: 'ALERTS_INCIDENTS',
            generated_at: '2026-12-06T08:00:00Z',
            timezone: 'UTC',
            reporting_period: 'this_week',
            start_time: '2026-11-29T08:00:00Z',
            end_time: '2026-12-06T08:00:00Z',
            applied_filters: {
                category: 'ALERTS_INCIDENTS',
                time_range: 'week',
                start_time: '2026-11-29T08:00:00Z',
                end_time: '2026-12-06T08:00:00Z',
                lab_id: 'LAB-01',
                lab_name: 'AI Lab',
                device_id: 'PC-01',
                device_label: 'PC-01',
                granularity: 'daily',
                status_filter: 'OPEN',
                severity_filter: 'CRITICAL',
                search: 'CPU',
            },
            coverage: {
                total_devices_in_scope: 1,
                online_devices: 1,
                offline_devices: 0,
                fresh_telemetry_devices: 1,
                stale_or_missing_telemetry_devices: 0,
                fresh_activity_devices: 1,
                stale_or_missing_activity_devices: 0,
                devices_with_period_evidence: 1,
                data_coverage_percent: 100,
                latest_telemetry_at: '2026-12-06T07:59:50Z',
                latest_activity_at: '2026-12-06T07:59:50Z',
                freshness_threshold_seconds: 120,
                offline_threshold_seconds: 30,
                coverage_status: 'GOOD',
                data_notes: [],
            },
            summary: {
                total_labs: 1,
                total_workstations: 1,
                online_workstations: 1,
                offline_workstations: 0,
                active_workstations: 1,
                idle_workstations: 0,
                background_workstations: 0,
                likely_unused_workstations: 0,
                unknown_workstations: 0,
                average_utilization_percent: 82.5,
                active_duration_seconds: 3600,
                idle_duration_seconds: 760,
                background_work_duration_seconds: 0,
                unused_idle_share_percent: 17.4,
                total_energy_consumed_kwh: 0.42,
                idle_energy_consumed_kwh: 0.05,
                total_potential_energy_avoided_kwh: 0.1,
                estimated_consumption_cost: null,
                potential_cost_avoided: null,
                co2_avoided_kg: 0.082,
                currency: 'INR',
                is_energy_estimated: true,
                is_energy_measured: false,
                physically_verified_power_off: false,
                measurement_type: 'ESTIMATED',
                energy_verification_note: 'Model estimate',
                total_alerts: 1,
                open_alerts: 1,
                acknowledged_alerts: 0,
                resolved_alerts: 0,
                critical_alerts: 1,
                warning_alerts: 0,
                info_alerts: 0,
                mean_alert_resolution_minutes: null,
                total_shutdown_events: 0,
                completed_shutdown_events: 0,
                cancelled_shutdown_events: 0,
                failed_shutdown_events: 0,
                simulated_shutdown_events: 0,
                active_overrides_count: 0,
                enabled_schedules_count: 1,
                active_policies_count: 1,
                audit_events_total: null,
                audit_events_denied: null,
            },
            audit_access: { authorized: false, reason: 'Admin role required' },
            trend_series: [],
            breakdown_series: [],
            workstation_rows: [],
            energy_rows: [],
            alert_rows: [],
            audit_rows: [],
            assumptions: {},
        };
        const fetchMock = vi.fn().mockResolvedValue(
            new Response(JSON.stringify(mockReport), {
                status: 200,
                headers: { 'Content-Type': 'application/json' },
            }),
        );
        vi.stubGlobal('fetch', fetchMock);

        const result = await ApiClient.getReports({
            category: 'ALERTS_INCIDENTS',
            time_range: 'week',
            lab_id: 'LAB-01',
            device_id: 'PC-01',
            granularity: 'daily',
            status_filter: 'OPEN',
            severity_filter: 'CRITICAL',
            search: 'CPU',
        });

        expect(result.category).toBe('ALERTS_INCIDENTS');
        expect(fetchMock).toHaveBeenCalledWith(
            '/api/v1/analytics/reports?category=ALERTS_INCIDENTS&time_range=week&lab_id=LAB-01&device_id=PC-01&granularity=daily&status_filter=OPEN&severity_filter=CRITICAL&search=CPU',
            expect.objectContaining({ headers: expect.any(Headers) }),
        );
    });

    it('requests restricted application CRUD endpoints and security events with query parameters', async () => {
        window.localStorage.setItem('access_token', 'admin-token');
        window.localStorage.setItem('expires_at', new Date(Date.now() + 60_000).toISOString());

        const fetchMock = vi.fn().mockImplementation(async () =>
            new Response(JSON.stringify({ items: [], total: 0, limit: 50, offset: 0 }), {
                status: 200,
                headers: { 'Content-Type': 'application/json' },
            }),
        );
        vi.stubGlobal('fetch', fetchMock);

        await ApiClient.getRestrictedApplications({ lab_id: 'lab-01', limit: 50, offset: 0 });
        expect(fetchMock).toHaveBeenLastCalledWith(
            '/api/v1/security/restricted-applications?lab_id=lab-01&limit=50&offset=0',
            expect.objectContaining({ headers: expect.any(Headers) }),
        );

        await ApiClient.createRestrictedApplication({
            lab_id: null,
            process_name: 'steam.exe',
            display_name: 'Steam',
            category: 'Gaming',
            enabled: true,
        });
        expect(fetchMock).toHaveBeenLastCalledWith(
            '/api/v1/security/restricted-applications',
            expect.objectContaining({ method: 'POST' }),
        );

        await ApiClient.updateRestrictedApplication('ra-1', { enabled: false });
        expect(fetchMock).toHaveBeenLastCalledWith(
            '/api/v1/security/restricted-applications/ra-1',
            expect.objectContaining({ method: 'PATCH' }),
        );

        await ApiClient.deleteRestrictedApplication('ra-1');
        expect(fetchMock).toHaveBeenLastCalledWith(
            '/api/v1/security/restricted-applications/ra-1',
            expect.objectContaining({ method: 'DELETE' }),
        );

        await ApiClient.getSecurityEvents({
            lab_id: 'lab-01',
            device_id: 'dev-01',
            event_type: 'APP_VIOLATION',
            start_time: '2026-12-01T00:00:00Z',
            end_time: '2026-12-07T00:00:00Z',
            limit: 25,
            offset: 25,
        });
        expect(fetchMock).toHaveBeenLastCalledWith(
            '/api/v1/security/events?lab_id=lab-01&device_id=dev-01&event_type=APP_VIOLATION&start_time=2026-12-01T00%3A00%3A00Z&end_time=2026-12-07T00%3A00%3A00Z&limit=25&offset=25',
            expect.objectContaining({ headers: expect.any(Headers) }),
        );

        await ApiClient.getActivityReports({
            lab_id: 'lab-01',
            device_id: 'dev-01',
            schedule_id: 'sched-1',
            subject_ref: 'CS-301',
            batch_ref: 'BATCH-A',
            event_type: 'APP_VIOLATION',
            scheduled: true,
            start_time: '2026-12-01T00:00:00Z',
            end_time: '2026-12-07T00:00:00Z',
            limit: 25,
            offset: 50,
        });
        expect(fetchMock).toHaveBeenLastCalledWith(
            '/api/v1/activity/reports?lab_id=lab-01&device_id=dev-01&schedule_id=sched-1&subject_ref=CS-301&batch_ref=BATCH-A&event_type=APP_VIOLATION&start_time=2026-12-01T00%3A00%3A00Z&end_time=2026-12-07T00%3A00%3A00Z&scheduled=true&limit=25&offset=50',
            expect.objectContaining({ headers: expect.any(Headers) }),
        );
    });

    it('calls fleet and per-device maintenance endpoints cleanly', async () => {
        const fetchMock = vi.fn().mockResolvedValue({
            ok: true,
            status: 200,
            headers: new Headers({ 'content-type': 'application/json' }),
            json: async () => [],
        });
        vi.stubGlobal('fetch', fetchMock);

        await ApiClient.getMaintenanceRecords({
            lab_id: 'LAB-1',
            device_id: 'PC-1',
            resolution_status: 'OPEN',
        });
        expect(fetchMock).toHaveBeenLastCalledWith(
            '/api/v1/maintenance?lab_id=LAB-1&device_id=PC-1&resolution_status=OPEN',
            expect.objectContaining({ headers: expect.any(Headers) }),
        );

        await ApiClient.getDeviceMaintenanceHistory('PC-1', { limit: 20, offset: 0 });
        expect(fetchMock).toHaveBeenLastCalledWith(
            '/api/v1/devices/PC-1/maintenance?limit=20&offset=0',
            expect.objectContaining({ headers: expect.any(Headers) }),
        );

        await ApiClient.getLatestMaintenance('PC-1');
        expect(fetchMock).toHaveBeenLastCalledWith(
            '/api/v1/devices/PC-1/maintenance/latest',
            expect.objectContaining({ headers: expect.any(Headers) }),
        );

        await ApiClient.createMaintenanceRecord('PC-1', {
            issue_description: 'Fan',
            maintenance_date: '2026-12-01T10:00:00Z',
            action_taken: 'Cleaned',
            technician_identifier: 'tech-1',
            resolution_status: 'OPEN',
        });
        expect(fetchMock).toHaveBeenLastCalledWith(
            '/api/v1/devices/PC-1/maintenance',
            expect.objectContaining({ method: 'POST' }),
        );

        await ApiClient.updateMaintenanceRecord('rec-1', { resolution_status: 'RESOLVED' });
        expect(fetchMock).toHaveBeenLastCalledWith(
            '/api/v1/maintenance/rec-1',
            expect.objectContaining({ method: 'PATCH' }),
        );
    });
});