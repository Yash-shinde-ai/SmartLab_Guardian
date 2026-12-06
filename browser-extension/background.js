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
