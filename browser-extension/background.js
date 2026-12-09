const ALARM_NAME = 'scheduled-lab-page';
const DEFAULT_AGENT_BRIDGE_URL = 'http://127.0.0.1:8765';
const POLICY_TTL_MS = 60_000;
const VIOLATION_DEDUPE_MS = 120_000;
const REPORT_DEDUPE_MS = 60_000;
const BASE_BACKOFF_MS = 15_000;
const MAX_BACKOFF_MS = 300_000;
const MAX_QUEUE_ITEMS = 50;
const MAX_WEB_EVENT_QUEUE = 500;
const MAX_QUEUE_AGE_MS = 24 * 60 * 60 * 1000;
const IDLE_DETECTION_SECONDS = 60;
const ACTIVE_HEARTBEAT_GAP_MS = 45_000;

const SENSITIVE_QUERY_KEYS = new Set([
  'token',
  'access_token',
  'id_token',
  'refresh_token',
  'code',
  'password',
  'passwd',
  'pwd',
  'secret',
  'key',
  'api_key',
  'apikey',
  'auth',
  'authorization',
  'session',
  'sessionid',
  'sid',
  'jwt',
  'bearer',
  'oauth',
  'sig',
  'signature',
  'state',
  'nonce',
  'credential',
]);

let lastReport;
let reporting = false;
let flushingQueue = false;
let flushingWebEvents = false;
let restrictions = {
  domains: [],
  enforce: false,
  examMode: false,
  policyVersion: null,
  captureFullUrl: true,
  privacyExcludedDomains: [],
  fetchedAt: 0,
};
const recentViolations = new Map();
let trackerLock = Promise.resolve();

function withTrackerLock(fn) {
  const run = trackerLock.then(fn, fn);
  trackerLock = run.catch(() => undefined);
  return run;
}

function normalizeHost(value) {
  if (typeof value !== 'string') return '';
  return value
    .trim()
    .toLowerCase()
    .replace(/^[a-z]+:\/\//, '')
    .split('/')[0]
    .split(':')[0]
    .replace(/^\*?\./, '')
    .replace(/\.$/, '');
}

function normalizeDomainList(domains) {
  if (!Array.isArray(domains)) return [];
  return [...new Set(domains.map(normalizeHost).filter(Boolean))];
}

function domainMatches(host, domain) {
  const cleanHost = normalizeHost(host);
  const cleanDomain = normalizeHost(domain);
  if (!cleanHost || !cleanDomain) return false;
  return cleanHost === cleanDomain || cleanHost.endsWith(`.${cleanDomain}`);
}

function detectBrowserName(ua = typeof navigator !== 'undefined' ? navigator.userAgent : '') {
  const text = String(ua || '');
  if (text.includes('Edg/') || text.includes('Edge/')) return 'Edge';
  if (text.includes('Firefox/')) return 'Firefox';
  return 'Chrome';
}

function sanitizeCapturedUrl(rawUrl, policy = restrictions) {
  if (typeof rawUrl !== 'string' || !rawUrl) return null;
  let parsed;
  try {
    parsed = new URL(rawUrl);
  } catch {
    return null;
  }
  if (!['http:', 'https:'].includes(parsed.protocol)) return null;
  const host = normalizeHost(parsed.hostname);
  if (!host) return null;

  const excludedList = normalizeDomainList(policy?.privacyExcludedDomains);
  const captureFull = policy?.captureFullUrl !== false;
  const isRestricted = Boolean(restrictedDomain(rawUrl, policy?.domains));
  if (!captureFull || excludedList.some((item) => domainMatches(host, item))) {
    return {
      domain: host,
      urlPath: null,
      fullUrl: null,
      normalizedKey: `${parsed.protocol}//${host}`,
    };
  }

  const cleanedParams = new URLSearchParams();
  if (!isRestricted) {
    for (const [k, v] of parsed.searchParams.entries()) {
      const lower = k.toLowerCase();
      if (SENSITIVE_QUERY_KEYS.has(lower) || lower.includes('token') || lower.includes('password') || lower.includes('secret')) {
        continue;
      }
      cleanedParams.append(k, v);
    }
  }
  const searchStr = cleanedParams.toString();
  const pathPart = parsed.pathname || '/';
  const urlPath = `${pathPart}${searchStr ? `?${searchStr}` : ''}`.slice(0, 2048);
  const portPart = parsed.port ? `:${parsed.port}` : '';
  const fullUrl = `${parsed.protocol}//${host}${portPart}${urlPath}`.slice(0, 2048);
  return {
    domain: host,
    urlPath,
    fullUrl,
    normalizedKey: fullUrl,
  };
}

function approvedPage(rawUrl, sites) {
  const normalizedSites = normalizeDomainList(sites);
  if (!normalizedSites.length || typeof rawUrl !== 'string' || !rawUrl) return null;
  let page;
  try {
    page = new URL(rawUrl);
  } catch {
    return null;
  }
  const host = normalizeHost(page.hostname);
  if (
    page.protocol !== 'https:'
    || page.port
    || page.username
    || page.password
    || !host
    || !normalizedSites.includes(host)
  ) {
    return null;
  }
  const video = host === 'www.youtube.com' || host === 'youtube.com'
    ? page.searchParams.get('v')
    : null;
  const search = page.pathname === '/watch' && video && /^[A-Za-z0-9_-]{11}$/.test(video) ? `?v=${video}` : '';
  return `https://${host}${page.pathname}${search}`;
}

function restrictedDomain(rawUrl, domains = restrictions.domains) {
  if (typeof rawUrl !== 'string' || !rawUrl) return null;
  let host;
  try {
    const page = new URL(rawUrl);
    if (!['http:', 'https:'].includes(page.protocol)) return null;
    host = normalizeHost(page.hostname);
  } catch {
    return null;
  }
  if (!host) return null;
  const list = normalizeDomainList(domains);
  return list.find((domain) => domainMatches(host, domain)) ? host : null;
}

function nextBackoffDelayMs(attempts) {
  const exp = Math.max(0, Number(attempts) || 0);
  return Math.min(MAX_BACKOFF_MS, BASE_BACKOFF_MS * (2 ** exp));
}

function shouldDropPermanentStatus(status) {
  return status >= 400 && status < 500 && status !== 408 && status !== 429;
}

async function persistSyncStatus(patch) {
  const { syncStatus = {} } = await chrome.storage.local.get('syncStatus');
  await chrome.storage.local.set({
    syncStatus: {
      ...syncStatus,
      ...patch,
      updatedAt: Date.now(),
    },
  });
}

async function hydrateRestrictionsFromStorage() {
  if (restrictions.fetchedAt) return restrictions;
  const stored = await chrome.storage.local.get('restrictions');
  if (stored.restrictions && Array.isArray(stored.restrictions.domains)) {
    restrictions = {
      domains: normalizeDomainList(stored.restrictions.domains),
      enforce: stored.restrictions.enforce === true,
      examMode: stored.restrictions.examMode === true,
      policyVersion: stored.restrictions.policyVersion ?? null,
      captureFullUrl: stored.restrictions.captureFullUrl !== false,
      privacyExcludedDomains: normalizeDomainList(stored.restrictions.privacyExcludedDomains),
      fetchedAt: Number(stored.restrictions.fetchedAt) || 0,
    };
  }
  return restrictions;
}

function emptyTracker(now = Date.now()) {
  return {
    activeTabId: null,
    focusedWindowId: null,
    browserFocused: true,
    idleState: 'active',
    lastTickAt: now,
    visitsByTab: {},
  };
}

async function loadTracker(now = Date.now()) {
  const data = await chrome.storage.local.get('visitTracker');
  const raw = data?.visitTracker;
  if (!raw || typeof raw !== 'object') {
    return emptyTracker(now);
  }
  return {
    activeTabId: typeof raw.activeTabId === 'number' ? raw.activeTabId : null,
    focusedWindowId: typeof raw.focusedWindowId === 'number' ? raw.focusedWindowId : null,
    browserFocused: raw.browserFocused !== false,
    idleState: raw.idleState === 'idle' || raw.idleState === 'locked' ? raw.idleState : 'active',
    lastTickAt: Number.isFinite(raw.lastTickAt) ? raw.lastTickAt : now,
    visitsByTab: raw.visitsByTab && typeof raw.visitsByTab === 'object' ? raw.visitsByTab : {},
  };
}

async function saveTracker(tracker) {
  await chrome.storage.local.set({ visitTracker: tracker });
}

function advanceVisitTimers(tracker, now = Date.now()) {
  const prev = Number.isFinite(tracker.lastTickAt) ? tracker.lastTickAt : now;
  const delta = Math.max(0, now - prev);
  if (delta > 0) {
    for (const [tabKey, visit] of Object.entries(tracker.visitsByTab)) {
      if (!visit || typeof visit !== 'object') continue;
      const tabId = Number(tabKey);
      const isForegroundActive = (
        tracker.idleState === 'active'
        && tracker.browserFocused
        && tracker.activeTabId !== null
        && tabId === tracker.activeTabId
        && (tracker.focusedWindowId === null || visit.window_id === tracker.focusedWindowId)
      );
      if (isForegroundActive) {
        visit.active_ms = (Number(visit.active_ms) || 0) + delta;
        visit.last_activity_at = now;
      } else if (
        tracker.idleState !== 'active'
        && tracker.activeTabId !== null
        && tabId === tracker.activeTabId
        && (tracker.focusedWindowId === null || visit.window_id === tracker.focusedWindowId)
      ) {
        visit.idle_ms = (Number(visit.idle_ms) || 0) + delta;
      } else {
        visit.inactive_ms = (Number(visit.inactive_ms) || 0) + delta;
      }
    }
  }
  tracker.lastTickAt = now;
}

function roundSec(ms) {
  return Math.round(Math.max(0, Number(ms) || 0) / 10) / 100;
}

function buildWebActivityPayload(visit, eventType, status, now = Date.now(), capture = null) {
  const activeSec = roundSec(visit.active_ms);
  const inactiveSec = roundSec(visit.inactive_ms);
  const idleSec = roundSec(visit.idle_ms);
  const totalSec = Math.round((activeSec + inactiveSec + idleSec) * 100) / 100;
  return {
    event_id: crypto.randomUUID(),
    visit_id: visit.visit_id,
    device_id: capture?.deviceId || undefined,
    browser: visit.browser || detectBrowserName(),
    domain: visit.domain,
    url_path: visit.url_path ?? null,
    full_url: visit.full_url ?? null,
    page_title: visit.page_title ? String(visit.page_title).slice(0, 512) : null,
    event_type: eventType,
    status,
    tab_id: typeof visit.tab_id === 'number' ? visit.tab_id : null,
    window_id: typeof visit.window_id === 'number' ? visit.window_id : null,
    visit_started_at: (Number(visit.started_at) || now) / 1000,
    last_activity_at: (Number(visit.last_activity_at) || Number(visit.started_at) || now) / 1000,
    ended_at: status === 'COMPLETED' || status === 'BLOCKED' || status === 'INTERRUPTED' ? now / 1000 : null,
    active_duration_seconds: activeSec,
    inactive_duration_seconds: inactiveSec,
    idle_duration_seconds: idleSec,
    total_duration_seconds: totalSec,
    timestamp: now / 1000,
    collector: 'browser_extension',
  };
}

async function enqueueWebEvent(payload, maxItems = MAX_WEB_EVENT_QUEUE) {
  const now = Date.now();
  const data = await chrome.storage.local.get('pendingWebEvents');
  const existing = Array.isArray(data.pendingWebEvents) ? data.pendingWebEvents : [];
  const filtered = existing.filter((item) => item && now - (Number(item.createdAt) || now) < MAX_QUEUE_AGE_MS);
  if (payload.event_id && filtered.some((item) => item.event_id === payload.event_id)) {
    return filtered.length;
  }
  filtered.push({
    ...payload,
    createdAt: now,
    attempts: Number(payload.attempts) || 0,
    nextAttemptAt: Number(payload.nextAttemptAt) || now,
  });
  const trimmed = filtered.slice(-maxItems);
  await chrome.storage.local.set({ pendingWebEvents: trimmed });
  return trimmed.length;
}

function shouldUseAgentBridge(capture) {
  if (capture?.useAgentBridge === false) return false;
  if (capture?.useAgentBridge === true) return true;
  // When no manual direct-backend credentials exist, auto-connect via local Windows Agent bridge.
  return !(capture?.server && capture?.deviceId && capture?.token);
}

async function sendWebEventToBridgeOrBackend(capture, payload, fetchImpl = fetch) {
  const agentUrl = (capture?.agentUrl || DEFAULT_AGENT_BRIDGE_URL).replace(/\/+$/, '');
  if (shouldUseAgentBridge(capture)) {
    try {
      const res = await fetchImpl(`${agentUrl}/v1/extension/events`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
        signal: AbortSignal.timeout(3000),
        redirect: 'error',
        credentials: 'omit',
      });
      if (res.ok) {
        return { delivered: true, via: 'agent_bridge', status: res.status };
      }
      if (shouldDropPermanentStatus(res.status)) {
        return { delivered: false, permanent: true, status: res.status };
      }
    } catch {
      // Agent bridge unreachable on loopback; fallback to configured direct backend if available
    }
  }

  if (capture?.server && capture?.deviceId && capture?.token) {
    const body = { ...payload, device_id: capture.deviceId };
    try {
      const res = await fetchImpl(`${capture.server}/api/v1/browser-visits/events`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-SmartLab-Browser-Token': capture.token,
        },
        body: JSON.stringify(body),
        signal: AbortSignal.timeout(5000),
        redirect: 'error',
        credentials: 'omit',
      });
      if (res.ok || res.status === 409) {
        return { delivered: true, via: 'backend_direct', status: res.status };
      }
      if (shouldDropPermanentStatus(res.status)) {
        return { delivered: false, permanent: true, status: res.status };
      }
      return { delivered: false, permanent: false, status: res.status };
    } catch {
      return { delivered: false, permanent: false, status: 0 };
    }
  }
  return { delivered: false, permanent: false, status: 0 };
}

async function flushWebEvents(fetchImpl = fetch) {
  if (flushingWebEvents) return 0;
  flushingWebEvents = true;
  let deliveredCount = 0;
  try {
    const { capture = null, pendingWebEvents = [] } = await chrome.storage.local.get(['capture', 'pendingWebEvents']);
    const list = Array.isArray(pendingWebEvents) ? pendingWebEvents : [];
    if (!list.length) return 0;
    const now = Date.now();
    const remaining = [];
    for (const item of list) {
      if (!item || now - (Number(item.createdAt) || now) >= MAX_QUEUE_AGE_MS) continue;
      if ((Number(item.nextAttemptAt) || 0) > now) {
        remaining.push(item);
        continue;
      }
      const res = await sendWebEventToBridgeOrBackend(capture, item, fetchImpl);
      if (res.delivered) {
        deliveredCount += 1;
        continue;
      }
      if (res.permanent) {
        continue;
      }
      const attempts = (Number(item.attempts) || 0) + 1;
      remaining.push({
        ...item,
        attempts,
        nextAttemptAt: now + nextBackoffDelayMs(attempts),
      });
    }
    await chrome.storage.local.set({ pendingWebEvents: remaining.slice(-MAX_WEB_EVENT_QUEUE) });
    await persistSyncStatus({ queuedWebEvents: remaining.length });
    return deliveredCount;
  } finally {
    flushingWebEvents = false;
  }
}

async function dispatchWebEvent(payload, fetchImpl = fetch) {
  const { capture = null } = await chrome.storage.local.get('capture');
  const res = await sendWebEventToBridgeOrBackend(capture, payload, fetchImpl);
  if (res.delivered || res.permanent) {
    return res;
  }
  await enqueueWebEvent(payload);
  return res;
}

function getTabVisitStatus(tracker, visit, tabId) {
  if (tracker.idleState !== 'active') return 'IDLE';
  if (!tracker.browserFocused) return 'PAUSED';
  if (tracker.activeTabId === Number(tabId) && (tracker.focusedWindowId === null || visit.window_id === tracker.focusedWindowId)) {
    return 'ACTIVE';
  }
  return 'PAUSED';
}

async function handleNavigationLifecycle({
  tabId,
  windowId = null,
  rawUrl,
  title = null,
  eventType = 'NAVIGATION',
  incognito = false,
  now = Date.now(),
  fetchImpl = fetch,
}) {
  return withTrackerLock(async () => {
    if (incognito || tabId === undefined || tabId === null) return null;
    await hydrateRestrictionsFromStorage();
    const sanitized = sanitizeCapturedUrl(rawUrl, restrictions);
    const tracker = await loadTracker(now);
    advanceVisitTimers(tracker, now);
    const { capture = null } = await chrome.storage.local.get('capture');

    const tabKey = String(tabId);
    const existing = tracker.visitsByTab[tabKey];

    if (!sanitized) {
      if (existing) {
        delete tracker.visitsByTab[tabKey];
        await saveTracker(tracker);
        const closedPayload = buildWebActivityPayload(existing, 'SESSION_END', 'COMPLETED', now, capture);
        await dispatchWebEvent(closedPayload, fetchImpl);
      } else {
        await saveTracker(tracker);
      }
      return null;
    }

    if (windowId !== null && windowId !== undefined) {
      if (tracker.activeTabId === null) {
        tracker.activeTabId = Number(tabId);
      }
      if (tracker.focusedWindowId === null) {
        tracker.focusedWindowId = Number(windowId);
      }
    }

    const isSamePage = existing && existing.normalized_key === sanitized.normalizedKey;
    if (isSamePage) {
      let emitted = null;
      if (title && title !== existing.page_title) {
        existing.page_title = String(title).slice(0, 512);
        const status = getTabVisitStatus(tracker, existing, tabId);
        const updatePayload = buildWebActivityPayload(existing, eventType === 'NAVIGATION' ? 'VISIT_UPDATE' : eventType, status, now, capture);
        emitted = updatePayload;
        await dispatchWebEvent(updatePayload, fetchImpl);
      }
      await saveTracker(tracker);
      return emitted;
    }

    if (existing) {
      const closedPayload = buildWebActivityPayload(existing, 'SESSION_END', 'COMPLETED', now, capture);
      await dispatchWebEvent(closedPayload, fetchImpl);
    }

    const isRestricted = Boolean(restrictedDomain(rawUrl, restrictions.domains));
    const initialStatus = isRestricted && restrictions.enforce
      ? 'BLOCKED'
      : getTabVisitStatus(tracker, { window_id: windowId ?? tracker.focusedWindowId }, tabId);

    const newVisit = {
      visit_id: crypto.randomUUID(),
      tab_id: Number(tabId),
      window_id: windowId ?? tracker.focusedWindowId,
      browser: detectBrowserName(),
      domain: sanitized.domain,
      url_path: sanitized.urlPath,
      full_url: sanitized.fullUrl,
      normalized_key: sanitized.normalizedKey,
      page_title: title ? String(title).slice(0, 512) : null,
      started_at: now,
      last_activity_at: now,
      active_ms: 0,
      inactive_ms: 0,
      idle_ms: 0,
      last_heartbeat_at: now,
    };

    if (!(isRestricted && restrictions.enforce)) {
      tracker.visitsByTab[tabKey] = newVisit;
    } else {
      delete tracker.visitsByTab[tabKey];
    }
    await saveTracker(tracker);

    const startPayload = buildWebActivityPayload(newVisit, eventType, initialStatus, now, capture);
    await dispatchWebEvent(startPayload, fetchImpl);
    return startPayload;
  });
}

async function handleTabActivated({ tabId, windowId = null, now = Date.now(), fetchImpl = fetch }) {
  return withTrackerLock(async () => {
    const tracker = await loadTracker(now);
    advanceVisitTimers(tracker, now);
    const { capture = null } = await chrome.storage.local.get('capture');

    const prevTabId = tracker.activeTabId;
    if (prevTabId !== null && prevTabId !== Number(tabId)) {
      const prevVisit = tracker.visitsByTab[String(prevTabId)];
      if (prevVisit) {
        const pausedPayload = buildWebActivityPayload(prevVisit, 'TAB_DEACTIVATED', 'PAUSED', now, capture);
        await dispatchWebEvent(pausedPayload, fetchImpl);
      }
    }

    tracker.activeTabId = Number(tabId);
    if (windowId !== null && windowId !== undefined) {
      tracker.focusedWindowId = Number(windowId);
      tracker.browserFocused = true;
    }

    let currentVisit = tracker.visitsByTab[String(tabId)];
    if (!currentVisit && typeof chrome !== 'undefined' && chrome.tabs?.get) {
      try {
        const tab = await chrome.tabs.get(Number(tabId));
        if (tab && !tab.incognito && tab.url) {
          await hydrateRestrictionsFromStorage();
          const sanitized = sanitizeCapturedUrl(tab.url, restrictions);
          if (sanitized) {
            currentVisit = {
              visit_id: crypto.randomUUID(),
              tab_id: Number(tabId),
              window_id: tab.windowId ?? windowId ?? tracker.focusedWindowId,
              browser: detectBrowserName(),
              domain: sanitized.domain,
              url_path: sanitized.urlPath,
              full_url: sanitized.fullUrl,
              normalized_key: sanitized.normalizedKey,
              page_title: tab.title ? String(tab.title).slice(0, 512) : null,
              started_at: now,
              last_activity_at: now,
              active_ms: 0,
              inactive_ms: 0,
              idle_ms: 0,
              last_heartbeat_at: now,
            };
            tracker.visitsByTab[String(tabId)] = currentVisit;
          }
        }
      } catch {
        // Tab closed concurrently before inspection
      }
    }

    await saveTracker(tracker);
    if (currentVisit) {
      const status = getTabVisitStatus(tracker, currentVisit, tabId);
      const activePayload = buildWebActivityPayload(currentVisit, 'TAB_ACTIVATED', status, now, capture);
      await dispatchWebEvent(activePayload, fetchImpl);
      return activePayload;
    }
    return null;
  });
}

async function handleTabRemoved({ tabId, now = Date.now(), fetchImpl = fetch }) {
  return withTrackerLock(async () => {
    const tracker = await loadTracker(now);
    advanceVisitTimers(tracker, now);
    const { capture = null } = await chrome.storage.local.get('capture');
    const visit = tracker.visitsByTab[String(tabId)];
    if (tracker.activeTabId === Number(tabId)) {
      tracker.activeTabId = null;
    }
    if (!visit) {
      await saveTracker(tracker);
      return null;
    }
    delete tracker.visitsByTab[String(tabId)];
    await saveTracker(tracker);
    const endPayload = buildWebActivityPayload(visit, 'SESSION_END', 'COMPLETED', now, capture);
    await dispatchWebEvent(endPayload, fetchImpl);
    return endPayload;
  });
}

async function handleWindowRemoved({ windowId, now = Date.now(), fetchImpl = fetch }) {
  return withTrackerLock(async () => {
    const tracker = await loadTracker(now);
    advanceVisitTimers(tracker, now);
    const { capture = null } = await chrome.storage.local.get('capture');
    const closedPayloads = [];
    for (const [tabKey, visit] of Object.entries(tracker.visitsByTab)) {
      if (visit && Number(visit.window_id) === Number(windowId)) {
        delete tracker.visitsByTab[tabKey];
        if (tracker.activeTabId === Number(tabKey)) tracker.activeTabId = null;
        closedPayloads.push(buildWebActivityPayload(visit, 'SESSION_END', 'COMPLETED', now, capture));
      }
    }
    if (tracker.focusedWindowId === Number(windowId)) {
      tracker.focusedWindowId = null;
      tracker.browserFocused = false;
    }
    await saveTracker(tracker);
    for (const payload of closedPayloads) {
      await dispatchWebEvent(payload, fetchImpl);
    }
    return closedPayloads;
  });
}

async function handleWindowFocusChanged({ windowId, now = Date.now(), fetchImpl = fetch }) {
  return withTrackerLock(async () => {
    const tracker = await loadTracker(now);
    advanceVisitTimers(tracker, now);
    const { capture = null } = await chrome.storage.local.get('capture');
    const noneId = typeof chrome !== 'undefined' && chrome.windows?.WINDOW_ID_NONE !== undefined
      ? chrome.windows.WINDOW_ID_NONE
      : -1;

    if (windowId === noneId || windowId === null || windowId === undefined) {
      const prevActive = tracker.activeTabId !== null ? tracker.visitsByTab[String(tracker.activeTabId)] : null;
      tracker.browserFocused = false;
      await saveTracker(tracker);
      if (prevActive) {
        const blurPayload = buildWebActivityPayload(prevActive, 'WINDOW_BLUR', 'PAUSED', now, capture);
        await dispatchWebEvent(blurPayload, fetchImpl);
        return blurPayload;
      }
      return null;
    }

    let focusedWin = null;
    if (typeof chrome !== 'undefined' && chrome.windows?.get) {
      try {
        focusedWin = await chrome.windows.get(Number(windowId));
      } catch {
        focusedWin = null;
      }
    }
    if (focusedWin?.incognito) {
      tracker.browserFocused = false;
      await saveTracker(tracker);
      return null;
    }

    const prevActive = tracker.activeTabId !== null ? tracker.visitsByTab[String(tracker.activeTabId)] : null;
    tracker.browserFocused = true;
    tracker.focusedWindowId = Number(windowId);

    if (typeof chrome !== 'undefined' && chrome.tabs?.query) {
      try {
        const [activeTab] = await chrome.tabs.query({ active: true, windowId: Number(windowId) });
        if (activeTab?.id !== undefined) {
          if (prevActive && tracker.activeTabId !== Number(activeTab.id)) {
            await dispatchWebEvent(buildWebActivityPayload(prevActive, 'TAB_DEACTIVATED', 'PAUSED', now, capture), fetchImpl);
          }
          tracker.activeTabId = Number(activeTab.id);
          if (!tracker.visitsByTab[String(activeTab.id)] && activeTab.url && !activeTab.incognito) {
            await hydrateRestrictionsFromStorage();
            const sanitized = sanitizeCapturedUrl(activeTab.url, restrictions);
            if (sanitized) {
              tracker.visitsByTab[String(activeTab.id)] = {
                visit_id: crypto.randomUUID(),
                tab_id: Number(activeTab.id),
                window_id: Number(windowId),
                browser: detectBrowserName(),
                domain: sanitized.domain,
                url_path: sanitized.urlPath,
                full_url: sanitized.fullUrl,
                normalized_key: sanitized.normalizedKey,
                page_title: activeTab.title ? String(activeTab.title).slice(0, 512) : null,
                started_at: now,
                last_activity_at: now,
                active_ms: 0,
                inactive_ms: 0,
                idle_ms: 0,
                last_heartbeat_at: now,
              };
            }
          }
        }
      } catch {
        // Ignore transient query errors
      }
    }

    await saveTracker(tracker);
    const activeVisit = tracker.activeTabId !== null ? tracker.visitsByTab[String(tracker.activeTabId)] : null;
    if (activeVisit) {
      const status = getTabVisitStatus(tracker, activeVisit, tracker.activeTabId);
      const focusPayload = buildWebActivityPayload(activeVisit, 'WINDOW_FOCUS', status, now, capture);
      await dispatchWebEvent(focusPayload, fetchImpl);
      return focusPayload;
    }
    return null;
  });
}

async function handleIdleStateChanged({ newState, now = Date.now(), fetchImpl = fetch }) {
  return withTrackerLock(async () => {
    const tracker = await loadTracker(now);
    advanceVisitTimers(tracker, now);
    const { capture = null } = await chrome.storage.local.get('capture');
    const prevIdle = tracker.idleState;
    tracker.idleState = newState === 'idle' || newState === 'locked' ? newState : 'active';
    await saveTracker(tracker);

    if (prevIdle === tracker.idleState) return null;
    const activeVisit = tracker.activeTabId !== null ? tracker.visitsByTab[String(tracker.activeTabId)] : null;
    if (!activeVisit) return null;

    const eventType = tracker.idleState === 'active' ? 'IDLE_END' : 'IDLE_START';
    const status = getTabVisitStatus(tracker, activeVisit, tracker.activeTabId);
    const payload = buildWebActivityPayload(activeVisit, eventType, status, now, capture);
    await dispatchWebEvent(payload, fetchImpl);
    return payload;
  });
}

async function tickOpenVisits(now = Date.now(), fetchImpl = fetch) {
  return withTrackerLock(async () => {
    const tracker = await loadTracker(now);
    advanceVisitTimers(tracker, now);
    const { capture = null } = await chrome.storage.local.get('capture');
    const activeVisit = tracker.activeTabId !== null ? tracker.visitsByTab[String(tracker.activeTabId)] : null;
    let payload = null;
    if (activeVisit && now - (Number(activeVisit.last_heartbeat_at) || 0) >= ACTIVE_HEARTBEAT_GAP_MS) {
      activeVisit.last_heartbeat_at = now;
      const status = getTabVisitStatus(tracker, activeVisit, tracker.activeTabId);
      payload = buildWebActivityPayload(activeVisit, 'VISIT_UPDATE', status, now, capture);
    }
    await saveTracker(tracker);
    if (payload) {
      await dispatchWebEvent(payload, fetchImpl);
    }
    return payload;
  });
}

async function enqueueItem(storageKey, payload) {
  const now = Date.now();
  const data = await chrome.storage.local.get(storageKey);
  const existing = Array.isArray(data[storageKey]) ? data[storageKey] : [];
  const filtered = existing.filter((item) => item && now - (Number(item.createdAt) || now) < MAX_QUEUE_AGE_MS);
  const duplicateIndex = filtered.findIndex((item) => (
    (payload.event_id && item.event_id === payload.event_id)
    || (storageKey === 'pendingVisits' && payload.url && item.url === payload.url)
  ));
  if (duplicateIndex >= 0) {
    return filtered.length;
  }
  filtered.push({
    ...payload,
    createdAt: Number(payload.createdAt) || now,
    attempts: Number(payload.attempts) || 0,
    nextAttemptAt: Number(payload.nextAttemptAt) || now + nextBackoffDelayMs(payload.attempts || 0),
  });
  const trimmed = filtered.slice(-MAX_QUEUE_ITEMS);
  await chrome.storage.local.set({ [storageKey]: trimmed });
  return trimmed.length;
}

async function sendViolation(capture, item, fetchImpl = fetch) {
  if (shouldUseAgentBridge(capture)) {
    const agentUrl = (capture?.agentUrl || DEFAULT_AGENT_BRIDGE_URL).replace(/\/+$/, '');
    try {
      const bridgeRes = await fetchImpl(`${agentUrl}/v1/extension/violations`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          event_id: item.event_id,
          domain: item.domain,
          blocked: Boolean(item.blocked),
          timestamp: (item.createdAt || Date.now()) / 1000,
        }),
        signal: AbortSignal.timeout(3000),
        redirect: 'error',
        credentials: 'omit',
      });
      if (bridgeRes.ok || shouldDropPermanentStatus(bridgeRes.status) || !(capture?.server && capture?.token)) {
        return bridgeRes;
      }
    } catch {
      // Fallback to direct backend endpoint below if configured
    }
  }
  const response = await fetchImpl(`${capture.server}/api/v1/browser-visits/violations`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-SmartLab-Browser-Token': capture.token },
    body: JSON.stringify({
      event_id: item.event_id,
      device_id: capture.deviceId,
      domain: item.domain,
      blocked: Boolean(item.blocked),
    }),
    signal: AbortSignal.timeout(5000),
    redirect: 'error',
    credentials: 'omit',
  });
  return response;
}

async function sendVisit(capture, url, fetchImpl = fetch) {
  const endpoint = `${capture.server}/api/v1/browser-visits`;
  const headers = { 'X-SmartLab-Browser-Token': capture.token };
  const status = await fetchImpl(`${endpoint}/status?device_id=${encodeURIComponent(capture.deviceId)}`, {
    headers,
    signal: AbortSignal.timeout(5000),
    redirect: 'error',
    credentials: 'omit',
  });
  if (!status.ok) return status;
  return fetchImpl(endpoint, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...headers },
    body: JSON.stringify({ device_id: capture.deviceId, url }),
    signal: AbortSignal.timeout(5000),
    redirect: 'error',
    credentials: 'omit',
  });
}

async function flushQueues(fetchImpl = fetch) {
  if (flushingQueue) return;
  flushingQueue = true;
  try {
    await flushWebEvents(fetchImpl);
    const { capture, pendingViolations = [], pendingVisits = [] } = await chrome.storage.local.get([
      'capture',
      'pendingViolations',
      'pendingVisits',
    ]);
    if (!capture) return;
    const now = Date.now();

    const nextViolations = [];
    for (const item of Array.isArray(pendingViolations) ? pendingViolations : []) {
      if (!item || now - (Number(item.createdAt) || now) >= MAX_QUEUE_AGE_MS) continue;
      if ((Number(item.nextAttemptAt) || 0) > now) {
        nextViolations.push(item);
        continue;
      }
      try {
        const res = await sendViolation(capture, item, fetchImpl);
        if (res.ok || shouldDropPermanentStatus(res.status)) continue;
      } catch {
        // Keep in queue for exponential backoff retry.
      }
      const attempts = (Number(item.attempts) || 0) + 1;
      nextViolations.push({
        ...item,
        attempts,
        nextAttemptAt: now + nextBackoffDelayMs(attempts),
      });
    }

    const nextVisits = [];
    for (const item of Array.isArray(pendingVisits) ? pendingVisits : []) {
      if (!item || now - (Number(item.createdAt) || now) >= MAX_QUEUE_AGE_MS) continue;
      if ((Number(item.nextAttemptAt) || 0) > now) {
        nextVisits.push(item);
        continue;
      }
      try {
        const res = await sendVisit(capture, item.url, fetchImpl);
        if (res.ok || res.status === 409 || shouldDropPermanentStatus(res.status)) continue;
      } catch {
        // Keep in queue for exponential backoff retry.
      }
      const attempts = (Number(item.attempts) || 0) + 1;
      nextVisits.push({
        ...item,
        attempts,
        nextAttemptAt: now + nextBackoffDelayMs(attempts),
      });
    }

    await chrome.storage.local.set({
      pendingViolations: nextViolations.slice(-MAX_QUEUE_ITEMS),
      pendingVisits: nextVisits.slice(-MAX_QUEUE_ITEMS),
    });
    await persistSyncStatus({
      queuedViolations: nextViolations.length,
      queuedVisits: nextVisits.length,
    });
  } finally {
    flushingQueue = false;
  }
}

async function reportActivePage(fetchImpl = fetch) {
  if (reporting) return;
  reporting = true;
  try {
    const { capture } = await chrome.storage.local.get('capture');
    if (!capture || !Array.isArray(capture.sites) || !capture.sites.length) return;
    const window = await chrome.windows.getLastFocused();
    if (!window?.focused || window.incognito) return;
    const [tab] = await chrome.tabs.query({ active: true, windowId: window.id });
    if (!tab?.url || tab.incognito) return;
    const url = approvedPage(tab.url, capture.sites);
    if (!url || url.length > 2048) return;
    const key = `${capture.server}:${capture.deviceId}:${url}`;
    if (lastReport?.key === key && Date.now() - lastReport.time < REPORT_DEDUPE_MS) return;

    try {
      const response = await sendVisit(capture, url, fetchImpl);
      if (response.ok) {
        lastReport = { key, time: Date.now() };
      } else if (response.status >= 500 || response.status === 408 || response.status === 429) {
        await enqueueItem('pendingVisits', { url });
      }
    } catch {
      await enqueueItem('pendingVisits', { url });
    }
  } finally {
    reporting = false;
  }
}

async function loadRestrictions(force = false, fetchImpl = fetch) {
  const { capture = null } = await chrome.storage.local.get('capture');
  await hydrateRestrictionsFromStorage();
  if (!force && restrictions.fetchedAt && Date.now() - restrictions.fetchedAt < POLICY_TTL_MS) {
    return capture;
  }

  // Try Local Agent Bridge when configured or as zero-config managed workstation policy source
  const agentUrl = (capture?.agentUrl || DEFAULT_AGENT_BRIDGE_URL).replace(/\/+$/, '');
  if (shouldUseAgentBridge(capture)) {
    try {
      const bridgeRes = await fetchImpl(`${agentUrl}/v1/extension/policy`, {
        signal: AbortSignal.timeout(2500),
        redirect: 'error',
        credentials: 'omit',
      });
      if (bridgeRes.ok) {
        const policy = await bridgeRes.json();
        restrictions = {
          domains: normalizeDomainList(policy.restricted_domains),
          enforce: policy.enforce === true,
          examMode: policy.exam_mode === true,
          policyVersion: policy.policy_version ?? null,
          captureFullUrl: policy.capture_full_url !== false,
          privacyExcludedDomains: normalizeDomainList(policy.privacy_excluded_domains),
          fetchedAt: Date.now(),
        };
        await chrome.storage.local.set({ restrictions });
        await persistSyncStatus({
          ok: true,
          statusCode: bridgeRes.status,
          policyDomains: restrictions.domains.length,
          enforce: restrictions.enforce,
          examMode: restrictions.examMode,
          agentConnected: true,
          message: 'Connected via local Windows Agent.',
        });
        return capture ?? { agentUrl, useAgentBridge: true };
      }
    } catch {
      // Agent bridge not running or unreachable; fall back to direct backend if capture is set
    }
  }

  if (!capture || !capture.server || !capture.deviceId || !capture.token) return capture;

  try {
    const response = await fetchImpl(
      `${capture.server}/api/v1/browser-visits/policy?device_id=${encodeURIComponent(capture.deviceId)}`,
      {
        headers: { 'X-SmartLab-Browser-Token': capture.token },
        signal: AbortSignal.timeout(5000),
        redirect: 'error',
        credentials: 'omit',
      },
    );
    if (response.ok) {
      const policy = await response.json();
      restrictions = {
        domains: normalizeDomainList(policy.restricted_domains),
        enforce: policy.enforce === true,
        examMode: policy.exam_mode === true,
        policyVersion: policy.policy_version ?? null,
        captureFullUrl: policy.capture_full_url !== false,
        privacyExcludedDomains: normalizeDomainList(policy.privacy_excluded_domains),
        fetchedAt: Date.now(),
      };
      await chrome.storage.local.set({ restrictions });
      await persistSyncStatus({
        ok: true,
        statusCode: response.status,
        policyDomains: restrictions.domains.length,
        enforce: restrictions.enforce,
        examMode: restrictions.examMode,
        message: 'Connected and synced policy.',
      });
    } else {
      await persistSyncStatus({
        ok: false,
        statusCode: response.status,
        message: `Backend returned HTTP ${response.status}; using cached policy.`,
      });
    }
  } catch {
    await persistSyncStatus({
      ok: false,
      statusCode: 0,
      message: 'Backend unreachable; using cached policy.',
    });
  }
  return capture;
}

async function checkRestricted(tabId, rawUrl, fetchImpl = fetch) {
  const capture = await loadRestrictions(false, fetchImpl);
  if (!rawUrl) return;
  const host = restrictedDomain(rawUrl, restrictions.domains);
  if (!host) return;
  const blocked = restrictions.enforce;
  if (blocked && typeof chrome !== 'undefined' && chrome.tabs?.update) {
    const page = chrome.runtime.getURL(`blocked.html?site=${encodeURIComponent(host)}`);
    chrome.tabs.update(tabId, { url: page }).catch(() => undefined);
  }
  if (!capture) return;
  const last = recentViolations.get(host) ?? 0;
  if (Date.now() - last < VIOLATION_DEDUPE_MS) return;
  const eventPayload = {
    event_id: crypto.randomUUID(),
    device_id: capture.deviceId,
    domain: host,
    blocked,
  };
  recentViolations.set(host, Date.now());
  try {
    const response = await sendViolation(capture, eventPayload, fetchImpl);
    if (!response.ok && !shouldDropPermanentStatus(response.status)) {
      await enqueueItem('pendingViolations', eventPayload);
    } else if (response.status === 409) {
      await loadRestrictions(true, fetchImpl);
    }
  } catch {
    await enqueueItem('pendingViolations', eventPayload);
  }
}

async function refreshPolicyAndScanTabs(fetchImpl = fetch) {
  await flushQueues(fetchImpl);
  await loadRestrictions(true, fetchImpl);
  for (const tab of await chrome.tabs.query({})) {
    if (tab.id !== undefined && tab.url) {
      await checkRestricted(tab.id, tab.url, fetchImpl);
    }
  }
}

function handleStorageChange(changes, areaName, fetchImpl = fetch) {
  if (areaName !== 'local' || !changes?.capture) return null;
  lastReport = undefined;
  restrictions = {
    domains: [],
    enforce: false,
    examMode: false,
    policyVersion: null,
    captureFullUrl: true,
    privacyExcludedDomains: [],
    fetchedAt: 0,
  };
  recentViolations.clear();
  return refreshPolicyAndScanTabs(fetchImpl).then(() => reportActivePage(fetchImpl));
}

function registerExtensionListeners() {
  if (typeof chrome === 'undefined' || !chrome.alarms || !chrome.tabs || !chrome.storage) return;
  const ensureAlarm = () => void chrome.alarms.create(ALARM_NAME, { periodInMinutes: 1 });
  chrome.runtime?.onInstalled?.addListener(() => {
    ensureAlarm();
    void loadRestrictions(true);
  });
  chrome.runtime?.onStartup?.addListener(() => {
    ensureAlarm();
    void refreshPolicyAndScanTabs();
  });
  if (chrome.idle?.setDetectionInterval) {
    try {
      chrome.idle.setDetectionInterval(IDLE_DETECTION_SECONDS);
    } catch {
      // Optional in non-browser harnesses
    }
  }
  chrome.idle?.onStateChanged?.addListener((newState) => {
    void handleIdleStateChanged({ newState });
  });
  chrome.alarms?.onAlarm?.addListener(({ name }) => {
    if (name !== ALARM_NAME) return;
    void tickOpenVisits()
      .then(() => refreshPolicyAndScanTabs())
      .then(() => reportActivePage());
  });
  chrome.webNavigation?.onCommitted?.addListener((details) => {
    if (details.frameId !== 0 || !details.url) return;
    const isRedirect = Array.isArray(details.transitionQualifiers)
      && (details.transitionQualifiers.includes('client_redirect') || details.transitionQualifiers.includes('server_redirect'));
    void handleNavigationLifecycle({
      tabId: details.tabId,
      rawUrl: details.url,
      eventType: isRedirect ? 'REDIRECT' : 'NAVIGATION',
    });
  });
  chrome.webNavigation?.onHistoryStateUpdated?.addListener((details) => {
    if (details.frameId !== 0 || !details.url) return;
    void handleNavigationLifecycle({
      tabId: details.tabId,
      rawUrl: details.url,
      eventType: 'URL_CHANGE',
    });
  });
  chrome.webNavigation?.onCompleted?.addListener((details) => {
    if (details.frameId !== 0 || !details.url) return;
    if (chrome.tabs?.get) {
      chrome.tabs.get(details.tabId).then((tab) => {
        if (!tab || tab.incognito) return;
        void handleNavigationLifecycle({
          tabId: details.tabId,
          windowId: tab.windowId,
          rawUrl: tab.url || details.url,
          title: tab.title || null,
          eventType: 'NAVIGATION',
          incognito: tab.incognito,
        });
      }).catch(() => undefined);
    }
  });
  chrome.tabs?.onActivated?.addListener((activeInfo) => {
    void handleTabActivated({ tabId: activeInfo.tabId, windowId: activeInfo.windowId })
      .then(() => reportActivePage());
  });
  chrome.tabs?.onRemoved?.addListener((tabId) => {
    void handleTabRemoved({ tabId });
  });
  chrome.windows?.onFocusChanged?.addListener((windowId) => {
    void handleWindowFocusChanged({ windowId })
      .then(() => reportActivePage());
  });
  chrome.windows?.onRemoved?.addListener((windowId) => {
    void handleWindowRemoved({ windowId });
  });
  chrome.storage?.onChanged?.addListener((changes, areaName) => {
    handleStorageChange(changes, areaName);
  });
  chrome.tabs.onUpdated.addListener((tabId, change, tab) => {
    if (change.url || change.status === 'loading') {
      void checkRestricted(tabId, change.url ?? tab.url);
    }
    if ((change.url || change.title || change.status === 'complete') && (tab?.url || change.url)) {
      void handleNavigationLifecycle({
        tabId,
        windowId: tab?.windowId ?? null,
        rawUrl: change.url ?? tab.url,
        title: change.title ?? tab?.title ?? null,
        eventType: change.url ? 'URL_CHANGE' : 'VISIT_UPDATE',
        incognito: Boolean(tab?.incognito),
      });
    }
    if (tab.active && (change.url || change.status === 'complete')) {
      void reportActivePage();
    }
  });
}

function _resetStateForTests() {
  lastReport = undefined;
  reporting = false;
  flushingQueue = false;
  flushingWebEvents = false;
  restrictions = {
    domains: [],
    enforce: false,
    examMode: false,
    policyVersion: null,
    captureFullUrl: true,
    privacyExcludedDomains: [],
    fetchedAt: 0,
  };
  recentViolations.clear();
  trackerLock = Promise.resolve();
}

registerExtensionListeners();

if (typeof module !== 'undefined' && module.exports) {
  module.exports = {
    advanceVisitTimers,
    approvedPage,
    buildWebActivityPayload,
    checkRestricted,
    detectBrowserName,
    domainMatches,
    flushQueues,
    flushWebEvents,
    handleIdleStateChanged,
    handleNavigationLifecycle,
    handleStorageChange,
    handleTabActivated,
    handleTabRemoved,
    handleWindowFocusChanged,
    handleWindowRemoved,
    hydrateRestrictionsFromStorage,
    loadRestrictions,
    nextBackoffDelayMs,
    normalizeDomainList,
    normalizeHost,
    refreshPolicyAndScanTabs,
    reportActivePage,
    restrictedDomain,
    sanitizeCapturedUrl,
    tickOpenVisits,
    _resetStateForTests,
  };
}
