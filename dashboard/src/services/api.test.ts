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