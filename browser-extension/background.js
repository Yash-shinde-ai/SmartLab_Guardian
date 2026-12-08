let lastReport;
let reporting = false;

function approvedPage(rawUrl, sites) {
  const page = new URL(rawUrl);
  if (page.protocol !== 'https:' || page.port || page.username || page.password || !sites.includes(page.hostname)) return null;
  const video = page.hostname === 'www.youtube.com' || page.hostname === 'youtube.com'
    ? page.searchParams.get('v')
    : null;
  const search = page.pathname === '/watch' && video && /^[A-Za-z0-9_-]{11}$/.test(video) ? `?v=${video}` : '';
  return `${page.origin}${page.pathname}${search}`;
}

async function reportActivePage() {
  if (reporting) return;
  reporting = true;
  try {
    const { capture } = await chrome.storage.local.get('capture');
    if (!capture) return;
    const window = await chrome.windows.getLastFocused();
    if (!window.focused || window.incognito) return;
    const [tab] = await chrome.tabs.query({ active: true, windowId: window.id });
    if (!tab?.url || tab.incognito) return;
    const url = approvedPage(tab.url, capture.sites);
    if (!url || url.length > 2048) return;
    const key = `${capture.server}:${capture.deviceId}:${url}`;
    if (lastReport?.key === key && Date.now() - lastReport.time < 60000) return;
    const endpoint = `${capture.server}/api/v1/browser-visits`;
    const headers = { 'X-SmartLab-Browser-Token': capture.token };
    const status = await fetch(`${endpoint}/status?device_id=${encodeURIComponent(capture.deviceId)}`, {
      headers,
      signal: AbortSignal.timeout(5000),
      redirect: 'error',
      credentials: 'omit',
    });
    if (!status.ok) return;
    const response = await fetch(endpoint, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...headers },
      body: JSON.stringify({ device_id: capture.deviceId, url }),
      signal: AbortSignal.timeout(5000),
      redirect: 'error',
      credentials: 'omit',
    });
    if (response.ok) lastReport = { key, time: Date.now() };
  } catch {
    // The next browser event or alarm retries if the backend is temporarily unavailable.
  } finally {
    reporting = false;
  }
}

const alarm = 'scheduled-lab-page';
chrome.runtime.onInstalled.addListener(() => void chrome.alarms.create(alarm, { periodInMinutes: 1 }));
chrome.runtime.onStartup.addListener(() => void chrome.alarms.create(alarm, { periodInMinutes: 1 }));
chrome.alarms.onAlarm.addListener(({ name }) => { if (name === alarm) void reportActivePage(); });
chrome.tabs.onActivated.addListener(() => void reportActivePage());
chrome.windows.onFocusChanged.addListener(() => void reportActivePage());
chrome.storage.onChanged.addListener(() => void reportActivePage());
chrome.tabs.onUpdated.addListener((_, change, tab) => {
  if (tab.active && (change.url || change.status === 'complete')) void reportActivePage();
});

// ---------------------------------------------------------------------------
// Restricted websites: the lab policy lists domains; visits are reported and,
// when the administrator turns on enforcement, the tab is sent to a block page.
// Only the domain of a restricted site is ever reported, never full URLs.
// ---------------------------------------------------------------------------
let restrictions = { domains: [], enforce: false, fetchedAt: 0 };
const recentViolations = new Map();

async function loadRestrictions(force = false) {
  const { capture } = await chrome.storage.local.get('capture');
  if (!capture) return null;
  if (!force && Date.now() - restrictions.fetchedAt < 60000) return capture;
  try {
    const response = await fetch(`${capture.server}/api/v1/browser-visits/policy?device_id=${encodeURIComponent(capture.deviceId)}`, {
      headers: { 'X-SmartLab-Browser-Token': capture.token },
      signal: AbortSignal.timeout(5000), redirect: 'error', credentials: 'omit',
    });
    if (response.ok) {
      const policy = await response.json();
      restrictions = {
        domains: Array.isArray(policy.restricted_domains) ? policy.restricted_domains : [],
        enforce: policy.enforce === true,
        fetchedAt: Date.now(),
      };
      await chrome.storage.local.set({ restrictions });
    }
  } catch {
    // Offline: keep using the last known list (also persisted for service-worker restarts).
    const stored = await chrome.storage.local.get('restrictions');
    if (stored.restrictions && !restrictions.fetchedAt) restrictions = stored.restrictions;
  }
  return capture;
}

function restrictedDomain(rawUrl) {
  let host;
  try {
    const page = new URL(rawUrl);
    if (!['http:', 'https:'].includes(page.protocol)) return null;
    host = page.hostname.toLowerCase().replace(/\.$/, '');
  } catch {
    return null;
  }
  return restrictions.domains.find(domain => host === domain || host.endsWith(`.${domain}`)) ? host : null;
}

async function checkRestricted(tabId, rawUrl) {
  const capture = await loadRestrictions();
  if (!capture || !rawUrl) return;
  const host = restrictedDomain(rawUrl);
  if (!host) return;
  const blocked = restrictions.enforce;
  if (blocked) {
    const page = chrome.runtime.getURL(`blocked.html?site=${encodeURIComponent(host)}`);
    chrome.tabs.update(tabId, { url: page }).catch(() => undefined);
  }
  const last = recentViolations.get(host) ?? 0;
  if (Date.now() - last < 120000) return;
  recentViolations.set(host, Date.now());
  try {
    await fetch(`${capture.server}/api/v1/browser-visits/violations`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-SmartLab-Browser-Token': capture.token },
      body: JSON.stringify({ event_id: crypto.randomUUID(), device_id: capture.deviceId, domain: host, blocked }),
      signal: AbortSignal.timeout(5000), redirect: 'error', credentials: 'omit',
    });
  } catch {
    recentViolations.delete(host);
  }
}

chrome.tabs.onUpdated.addListener((tabId, change, tab) => {
  if (change.url || change.status === 'loading') void checkRestricted(tabId, change.url ?? tab.url);
});
chrome.alarms.onAlarm.addListener(async ({ name }) => {
  if (name !== alarm) return;
  await loadRestrictions(true);
  for (const tab of await chrome.tabs.query({})) if (tab.id !== undefined) void checkRestricted(tab.id, tab.url);
});
