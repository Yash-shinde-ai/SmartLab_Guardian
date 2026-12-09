import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);

function createMockChrome(initialStorage = {}) {
  const store = new Map(Object.entries(structuredClone(initialStorage)));
  const listeners = {
    installed: [],
    startup: [],
    alarms: [],
    tabActivated: [],
    tabRemoved: [],
    windowFocus: [],
    windowRemoved: [],
    storageChanged: [],
    tabUpdated: [],
    webNavCommitted: [],
    webNavHistory: [],
    webNavCompleted: [],
    idleChanged: [],
  };
  let idleDetectionInterval = null;
  const updatedTabs = [];
  let tabsState = [{ id: 1, windowId: 10, active: true, url: 'https://www.youtube.com/watch?v=dQw4w9WgXcQ', title: 'YouTube' }];

  const chromeMock = {
    alarms: {
      create: async () => undefined,
      onAlarm: { addListener: (fn) => listeners.alarms.push(fn) },
    },
    runtime: {
      onInstalled: { addListener: (fn) => listeners.installed.push(fn) },
      onStartup: { addListener: (fn) => listeners.startup.push(fn) },
      getURL: (path) => `chrome-extension://smartlab-test/${path}`,
    },
    permissions: {
      request: async () => true,
    },
    storage: {
      local: {
        async get(keys) {
          if (typeof keys === 'string') {
            return store.has(keys) ? { [keys]: structuredClone(store.get(keys)) } : {};
          }
          const keyList = Array.isArray(keys) ? keys : Object.keys(keys ?? {});
          const out = {};
          for (const key of keyList) {
            if (store.has(key)) out[key] = structuredClone(store.get(key));
          }
          return out;
        },
        async set(values) {
          const changes = {};
          for (const [key, val] of Object.entries(values)) {
            const oldValue = store.get(key);
            store.set(key, structuredClone(val));
            changes[key] = { oldValue, newValue: structuredClone(val) };
          }
          for (const fn of listeners.storageChanged) {
            fn(changes, 'local');
          }
        },
        async remove(keys) {
          const keyList = Array.isArray(keys) ? keys : [keys];
          for (const key of keyList) store.delete(key);
        },
      },
      onChanged: { addListener: (fn) => listeners.storageChanged.push(fn) },
    },
    windows: {
      WINDOW_ID_NONE: -1,
      get: async (id) => ({ id, focused: true, incognito: false }),
      getLastFocused: async () => ({ id: 10, focused: true, incognito: false }),
      onFocusChanged: { addListener: (fn) => listeners.windowFocus.push(fn) },
      onRemoved: { addListener: (fn) => listeners.windowRemoved.push(fn) },
    },
    idle: {
      setDetectionInterval: (secs) => { idleDetectionInterval = secs; },
      onStateChanged: { addListener: (fn) => listeners.idleChanged.push(fn) },
      _getInterval: () => idleDetectionInterval,
    },
    webNavigation: {
      onCommitted: { addListener: (fn) => listeners.webNavCommitted.push(fn) },
      onHistoryStateUpdated: { addListener: (fn) => listeners.webNavHistory.push(fn) },
      onCompleted: { addListener: (fn) => listeners.webNavCompleted.push(fn) },
    },
    tabs: {
      get: async (id) => tabsState.find((t) => t.id === id) ?? null,
      query: async (q) => (q?.active ? tabsState.filter((t) => t.active && (!q.windowId || t.windowId === q.windowId)) : tabsState),
      update: async (tabId, props) => {
        updatedTabs.push({ tabId, ...props });
        return { id: tabId, ...props };
      },
      onActivated: { addListener: (fn) => listeners.tabActivated.push(fn) },
      onRemoved: { addListener: (fn) => listeners.tabRemoved.push(fn) },
      onUpdated: { addListener: (fn) => listeners.tabUpdated.push(fn) },
    },
    _store: store,
    _listeners: listeners,
    _updatedTabs: updatedTabs,
    _setTabs: (next) => { tabsState = next; },
  };
  return chromeMock;
}

const VALID_TOKEN = 'Abcd1234Efgh5678Ijkl9012Mnop3456';

test('setup allows empty approved sites for restricted-only monitoring and normalizes hosts', () => {
  const { parseSetupFields } = require('./setup.js');

  const parsedEmpty = parseSetupFields({
    server: 'http://127.0.0.1:8000',
    deviceId: 'LAB1-PC-01',
    token: VALID_TOKEN,
    sites: '   ',
  });
  assert.equal(parsedEmpty.server, 'http://127.0.0.1:8000');
  assert.equal(parsedEmpty.deviceId, 'LAB1-PC-01');
  assert.deepEqual(parsedEmpty.sites, []);
  assert.deepEqual(parsedEmpty.origins, ['http://127.0.0.1/*']);

  const parsedNormalized = parseSetupFields({
    server: 'https://smartlab.example.edu',
    deviceId: 'PC_02',
    token: VALID_TOKEN,
    sites: 'HTTPS://www.YouTube.com/watch?v=1, example.org., www.youtube.com',
  });
  assert.deepEqual(parsedNormalized.sites, ['www.youtube.com', 'example.org']);
  assert.deepEqual(parsedNormalized.origins, [
    'https://smartlab.example.edu/*',
    'https://www.youtube.com/*',
    'https://example.org/*',
  ]);
});

test('setup rejects invalid remote HTTP, malformed hostnames, WEB_DASHBOARD, and verifies live auth errors', async () => {
  const { parseSetupFields, verifyBackendPolicy } = require('./setup.js');

  assert.throws(
    () => parseSetupFields({ server: 'http://remote.example.edu', deviceId: 'PC-1', token: VALID_TOKEN, sites: '' }),
    /Use HTTPS/,
  );
  assert.throws(
    () => parseSetupFields({ server: 'https://smartlab.example.edu', deviceId: 'WEB_DASHBOARD', token: VALID_TOKEN, sites: '' }),
    /workstation ID/i,
  );
  assert.throws(
    () => parseSetupFields({ server: 'https://smartlab.example.edu', deviceId: 'PC-1', token: 'short', sites: '' }),
    /browser reporting token/i,
  );
  assert.throws(
    () => parseSetupFields({ server: 'https://smartlab.example.edu', deviceId: 'PC-1', token: VALID_TOKEN, sites: 'localhost' }),
    /website hostnames/i,
  );

  await assert.rejects(
    verifyBackendPolicy(
      { server: 'http://127.0.0.1:8000', deviceId: 'PC-1', token: VALID_TOKEN },
      async () => new Response('', { status: 401 }),
    ),
    /401/,
  );
  await assert.rejects(
    verifyBackendPolicy(
      { server: 'http://127.0.0.1:8000', deviceId: 'PC-1', token: VALID_TOKEN },
      async () => new Response('', { status: 404 }),
    ),
    /404/,
  );

  const policy = await verifyBackendPolicy(
    { server: 'http://127.0.0.1:8000', deviceId: 'PC-1', token: VALID_TOKEN },
    async () => new Response(JSON.stringify({ restricted_domains: ['steam.com'], enforce: true, exam_mode: false, policy_version: 3 }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    }),
  );
  assert.deepEqual(policy.domains, ['steam.com']);
  assert.equal(policy.enforce, true);
  assert.equal(policy.policyVersion, 3);
});

test('approvedPage and restrictedDomain normalize hostnames, trailing dots, and subdomains safely', () => {
  globalThis.chrome = createMockChrome();
  const bg = require('./background.js');
  bg._resetStateForTests();

  assert.equal(bg.approvedPage('https://www.YouTube.com./watch?v=dQw4w9WgXcQ&list=99', ['www.youtube.com']), 'https://www.youtube.com/watch?v=dQw4w9WgXcQ');
  assert.equal(bg.approvedPage('https://www.youtube.com/', []), null);
  assert.equal(bg.approvedPage('not-a-url', ['example.org']), null);

  assert.equal(bg.restrictedDomain('https://store.steampowered.com./app/10', ['steampowered.com']), 'store.steampowered.com');
  assert.equal(bg.restrictedDomain('https://STEAM.COM/login', ['https://Steam.com']), 'steam.com');
  assert.equal(bg.restrictedDomain('chrome-extension://smartlab-test/blocked.html?site=steam.com', ['steam.com']), null);
});

test('cold-start SW hydrates cached restrictions across HTTP 503 and queues failed violations with idempotent retry', async () => {
  const mockChrome = createMockChrome({
    capture: {
      server: 'http://127.0.0.1:8000',
      deviceId: 'PC-10',
      token: VALID_TOKEN,
      sites: [],
    },
    restrictions: {
      domains: ['discord.com'],
      enforce: true,
      examMode: true,
      policyVersion: 2,
      fetchedAt: Date.now() - 120_000,
    },
  });
  globalThis.chrome = mockChrome;
  const bg = require('./background.js');
  bg._resetStateForTests();

  const seenBodies = [];
  const transientFetch = async (url, init) => {
    if (url.includes('/policy')) {
      return new Response('unavailable', { status: 503 });
    }
    if (url.includes('/violations')) {
      seenBodies.push(JSON.parse(init.body));
      return new Response('unavailable', { status: 503 });
    }
    return new Response('', { status: 503 });
  };

  await bg.checkRestricted(7, 'https://ptb.discord.com/channels', transientFetch);

  // Blocked using hydrated cached policy even though /policy returned HTTP 503
  assert.equal(mockChrome._updatedTabs.length, 1);
  assert.match(mockChrome._updatedTabs[0].url, /blocked\.html\?site=ptb\.discord\.com/);

  // Violation queued in storage with original event_id for backoff retry
  const { pendingViolations } = await mockChrome.storage.local.get('pendingViolations');
  assert.equal(pendingViolations.length, 1);
  assert.equal(pendingViolations[0].domain, 'ptb.discord.com');
  assert.equal(pendingViolations[0].blocked, true);
  assert.equal(pendingViolations[0].event_id, seenBodies[0].event_id);

  // Simulate elapsed backoff window, then backend comes back -> flushes exact same event_id and clears queue
  pendingViolations[0].nextAttemptAt = Date.now() - 1;
  await mockChrome.storage.local.set({ pendingViolations });

  const replayed = [];
  await bg.flushQueues(async (url, init) => {
    if (url.includes('/violations')) {
      replayed.push(JSON.parse(init.body));
      return new Response(JSON.stringify({ status: 'RECORDED' }), { status: 202 });
    }
    return new Response('', { status: 204 });
  });

  assert.equal(replayed.length, 1);
  assert.equal(replayed[0].event_id, seenBodies[0].event_id);
  const afterFlush = await mockChrome.storage.local.get(['pendingViolations', 'syncStatus']);
  assert.deepEqual(afterFlush.pendingViolations, []);
  assert.equal(afterFlush.syncStatus.queuedViolations, 0);
});

test('storage.onChanged handler ignores syncStatus writes and resets only when capture changes', async () => {
  globalThis.chrome = createMockChrome();
  const bg = require('./background.js');
  bg._resetStateForTests();

  const noopFetch = async () => new Response(JSON.stringify({ restricted_domains: [] }), { status: 200 });
  assert.equal(bg.handleStorageChange({ syncStatus: { newValue: { ok: true } } }, 'local', noopFetch), null);
  assert.equal(bg.handleStorageChange({ capture: { newValue: { server: 'http://127.0.0.1:8000', deviceId: 'PC-1', token: VALID_TOKEN, sites: [] } } }, 'sync', noopFetch), null);
  const work = bg.handleStorageChange({ capture: { newValue: { server: 'http://127.0.0.1:8000', deviceId: 'PC-1', token: VALID_TOKEN, sites: [] } } }, 'local', noopFetch);
  assert.ok(work && typeof work.then === 'function');
  await work;
});

test('reportActivePage skips when sites is empty, queues on HTTP 503, and drops on HTTP 409', async () => {
  const mockChrome = createMockChrome({
    capture: { server: 'http://127.0.0.1:8000', deviceId: 'PC-2', token: VALID_TOKEN, sites: [] },
  });
  globalThis.chrome = mockChrome;
  const bg = require('./background.js');
  bg._resetStateForTests();

  let fetchCalls = 0;
  await bg.reportActivePage(async () => {
    fetchCalls += 1;
    return new Response(null, { status: 204 });
  });
  assert.equal(fetchCalls, 0);

  await mockChrome.storage.local.set({
    capture: { server: 'http://127.0.0.1:8000', deviceId: 'PC-2', token: VALID_TOKEN, sites: ['www.youtube.com'] },
  });
  await bg.reportActivePage(async (url) => (
    url.includes('/status')
      ? new Response(null, { status: 204 })
      : new Response('error', { status: 503 })
  ));
  const queued = await mockChrome.storage.local.get('pendingVisits');
  assert.equal(queued.pendingVisits.length, 1);
  assert.equal(queued.pendingVisits[0].url, 'https://www.youtube.com/watch?v=dQw4w9WgXcQ');

  queued.pendingVisits[0].nextAttemptAt = Date.now() - 1;
  await mockChrome.storage.local.set({ pendingVisits: queued.pendingVisits });
  await bg.flushQueues(async () => new Response(null, { status: 409 }));
  const afterDrop = await mockChrome.storage.local.get('pendingVisits');
  assert.deepEqual(afterDrop.pendingVisits, []);
});

test('sanitizeCapturedUrl strips credentials, sensitive query params, hashes, and enforces policy domain-only mode', () => {
  globalThis.chrome = createMockChrome();
  const bg = require('./background.js');
  bg._resetStateForTests();

  const cleaned = bg.sanitizeCapturedUrl(
    'https://user:pass@docs.python.org/3/library/os.html?section=files&access_token=SECRET123&password=pw#fragment',
    { captureFullUrl: true, privacyExcludedDomains: [], domains: [] },
  );
  assert.equal(cleaned.domain, 'docs.python.org');
  assert.equal(cleaned.urlPath, '/3/library/os.html?section=files');
  assert.equal(cleaned.fullUrl, 'https://docs.python.org/3/library/os.html?section=files');

  const excluded = bg.sanitizeCapturedUrl(
    'https://mail.internal.edu/inbox?id=42',
    { captureFullUrl: true, privacyExcludedDomains: ['internal.edu'], domains: [] },
  );
  assert.equal(excluded.domain, 'mail.internal.edu');
  assert.equal(excluded.urlPath, null);
  assert.equal(excluded.fullUrl, null);
  assert.equal(bg.sanitizeCapturedUrl('chrome://settings', {}), null);
});

test('active browsing timer tracks navigation, tab switches, focus blur, idle, and close without double counting', async () => {
  const mockChrome = createMockChrome();
  mockChrome._setTabs([
    { id: 1, windowId: 10, active: true, url: 'https://docs.python.org/3/', title: 'Python Docs' },
    { id: 2, windowId: 10, active: false, url: 'https://developer.mozilla.org/en-US/', title: 'MDN' },
  ]);
  globalThis.chrome = mockChrome;
  const bg = require('./background.js');
  bg._resetStateForTests();

  const delivered = [];
  const bridgeFetch = async (url, init) => {
    if (url.endsWith('/v1/extension/events')) {
      delivered.push(JSON.parse(init.body));
      return new Response(JSON.stringify({ status: 'accepted' }), { status: 202 });
    }
    if (url.endsWith('/v1/extension/policy')) {
      return new Response(JSON.stringify({ restricted_domains: [], enforce: false, exam_mode: false }), { status: 200 });
    }
    return new Response(null, { status: 204 });
  };

  const t0 = 1_700_000_000_000;
  // t0: open Tab 1 (docs.python.org)
  await bg.handleNavigationLifecycle({
    tabId: 1,
    windowId: 10,
    rawUrl: 'https://docs.python.org/3/',
    title: 'Python Docs',
    eventType: 'NAVIGATION',
    now: t0,
    fetchImpl: bridgeFetch,
  });

  // t0 + 10s: switch to Tab 2 (developer.mozilla.org) -> Tab 1 should have 10s active
  mockChrome._setTabs([
    { id: 1, windowId: 10, active: false, url: 'https://docs.python.org/3/', title: 'Python Docs' },
    { id: 2, windowId: 10, active: true, url: 'https://developer.mozilla.org/en-US/', title: 'MDN' },
  ]);
  await bg.handleTabActivated({ tabId: 2, windowId: 10, now: t0 + 10_000, fetchImpl: bridgeFetch });
  const tab1Deactivated = delivered.find((e) => e.domain === 'docs.python.org' && e.event_type === 'TAB_DEACTIVATED');
  assert.equal(tab1Deactivated.active_duration_seconds, 10);
  assert.equal(tab1Deactivated.inactive_duration_seconds, 0);

  // t0 + 15s: browser loses focus -> Tab 2 gets 5s active, Tab 1 gets 5s inactive
  await bg.handleWindowFocusChanged({ windowId: -1, now: t0 + 15_000, fetchImpl: bridgeFetch });
  const tab2Blurred = delivered.find((e) => e.domain === 'developer.mozilla.org' && e.event_type === 'WINDOW_BLUR');
  assert.equal(tab2Blurred.active_duration_seconds, 5);

  // t0 + 25s (10s blurred): focus returns -> Tab 2 must STILL have 5s active, and 10s inactive!
  await bg.handleWindowFocusChanged({ windowId: 10, now: t0 + 25_000, fetchImpl: bridgeFetch });
  const tab2Refocused = delivered.find((e) => e.domain === 'developer.mozilla.org' && e.event_type === 'WINDOW_FOCUS');
  assert.equal(tab2Refocused.active_duration_seconds, 5);
  assert.equal(tab2Refocused.inactive_duration_seconds, 10);

  // t0 + 35s: user goes idle after 10s active -> Tab 2 active=15s; then 20s idle until t0 + 55s -> Tab 2 idle=20s, active still 15s
  await bg.handleIdleStateChanged({ newState: 'idle', now: t0 + 35_000, fetchImpl: bridgeFetch });
  await bg.handleIdleStateChanged({ newState: 'active', now: t0 + 55_000, fetchImpl: bridgeFetch });
  const tab2IdleEnd = delivered.find((e) => e.domain === 'developer.mozilla.org' && e.event_type === 'IDLE_END');
  assert.equal(tab2IdleEnd.active_duration_seconds, 15);
  assert.equal(tab2IdleEnd.idle_duration_seconds, 20);

  // Return to Tab 1 at t0 + 55s -> stay 5s -> navigate Tab 1 to new URL at t0 + 60s -> Tab 1 final SESSION_END has 15s active (10s + 5s), 45s inactive (55-10)
  mockChrome._setTabs([
    { id: 1, windowId: 10, active: true, url: 'https://docs.python.org/3/', title: 'Python Docs' },
    { id: 2, windowId: 10, active: false, url: 'https://developer.mozilla.org/en-US/', title: 'MDN' },
  ]);
  await bg.handleTabActivated({ tabId: 1, windowId: 10, now: t0 + 55_000, fetchImpl: bridgeFetch });
  await bg.handleNavigationLifecycle({
    tabId: 1,
    windowId: 10,
    rawUrl: 'https://docs.python.org/3/library/json.html',
    title: 'json module',
    eventType: 'NAVIGATION',
    now: t0 + 60_000,
    fetchImpl: bridgeFetch,
  });
  const tab1Closed = delivered.find((e) => e.url_path === '/3/' && e.event_type === 'SESSION_END');
  assert.equal(tab1Closed.status, 'COMPLETED');
  assert.equal(tab1Closed.active_duration_seconds, 15);
  assert.equal(tab1Closed.inactive_duration_seconds, 45);
  assert.equal(tab1Closed.total_duration_seconds, 60);

  // Close browser window -> finalizes open visits cleanly with total elapsed consistent
  const closedList = await bg.handleWindowRemoved({ windowId: 10, now: t0 + 65_000, fetchImpl: bridgeFetch });
  assert.equal(closedList.length, 2);
  assert.ok(closedList.every((ev) => ev.status === 'COMPLETED'));

  // Incognito navigation must never record
  const incRes = await bg.handleNavigationLifecycle({
    tabId: 99,
    windowId: 99,
    rawUrl: 'https://secret.example.com/',
    incognito: true,
    now: t0 + 70_000,
    fetchImpl: bridgeFetch,
  });
  assert.equal(incRes, null);
  assert.equal(delivered.some((e) => e.domain === 'secret.example.com'), false);
});

test('extension queues web events when agent bridge is offline and flushes cleanly when reachable', async () => {
  const mockChrome = createMockChrome();
  globalThis.chrome = mockChrome;
  const bg = require('./background.js');
  bg._resetStateForTests();

  const failingFetch = async () => {
    throw new Error('ECONNREFUSED');
  };
  await bg.handleNavigationLifecycle({
    tabId: 5,
    windowId: 10,
    rawUrl: 'https://numpy.org/doc/',
    title: 'NumPy',
    now: 1_700_000_000_000,
    fetchImpl: failingFetch,
  });
  const queued = await mockChrome.storage.local.get('pendingWebEvents');
  assert.equal(queued.pendingWebEvents.length, 1);
  assert.equal(queued.pendingWebEvents[0].domain, 'numpy.org');

  const flushed = [];
  const count = await bg.flushWebEvents(async (url, init) => {
    flushed.push({ url, body: JSON.parse(init.body) });
    return new Response(JSON.stringify({ status: 'accepted' }), { status: 202 });
  });
  assert.equal(count, 1);
  assert.equal(flushed[0].body.domain, 'numpy.org');
  const after = await mockChrome.storage.local.get('pendingWebEvents');
  assert.deepEqual(after.pendingWebEvents, []);
});
