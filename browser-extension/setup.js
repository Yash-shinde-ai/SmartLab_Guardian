const DEVICE_ID_PATTERN = /^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$/;
const TOKEN_PATTERN = /^[A-Za-z0-9_-]{32,}$/;
const HOSTNAME_PATTERN = /^[a-z0-9-]+(?:\.[a-z0-9-]+)+$/;

function normalizeSiteInput(rawSite) {
  return String(rawSite ?? '')
    .trim()
    .toLowerCase()
    .replace(/^[a-z]+:\/\//, '')
    .split('/')[0]
    .split(':')[0]
    .replace(/\.$/, '');
}

function parseSetupFields({ server, deviceId, token, sites }) {
  let serverUrl;
  try {
    serverUrl = new URL(String(server ?? '').trim());
  } catch {
    throw new Error('Enter a valid backend address (https://... or local http://127.0.0.1:8000).');
  }
  const local = ['localhost', '127.0.0.1'].includes(serverUrl.hostname);
  if (serverUrl.protocol !== 'https:' && !(local && serverUrl.protocol === 'http:')) {
    throw new Error('Use HTTPS for a remote backend.');
  }
  if (serverUrl.pathname !== '/' || serverUrl.search || serverUrl.hash || serverUrl.username || serverUrl.password) {
    throw new Error('Enter the backend address without a path or credentials.');
  }

  const cleanDeviceId = String(deviceId ?? '').trim();
  const cleanToken = String(token ?? '').trim();
  if (!cleanDeviceId || cleanDeviceId.toUpperCase() === 'WEB_DASHBOARD' || !DEVICE_ID_PATTERN.test(cleanDeviceId)) {
    throw new Error('Enter a valid workstation ID (letters, numbers, dot, underscore, hyphen).');
  }
  if (!TOKEN_PATTERN.test(cleanToken)) {
    throw new Error('Enter a valid browser reporting token (at least 32 characters).');
  }

  const rawSites = String(sites ?? '')
    .split(',')
    .map(normalizeSiteInput)
    .filter(Boolean);
  const cleanSites = [...new Set(rawSites)];
  if (cleanSites.some((site) => !HOSTNAME_PATTERN.test(site))) {
    throw new Error('Enter comma-separated website hostnames (or leave blank).');
  }

  const origins = [
    `${serverUrl.protocol}//${serverUrl.hostname}/*`,
    ...cleanSites.map((site) => `https://${site}/*`),
  ];

  return {
    server: serverUrl.origin,
    deviceId: cleanDeviceId,
    token: cleanToken,
    sites: cleanSites,
    origins,
  };
}

async function verifyBackendPolicy(config, fetchImpl = fetch) {
  let response;
  try {
    response = await fetchImpl(
      `${config.server}/api/v1/browser-visits/policy?device_id=${encodeURIComponent(config.deviceId)}`,
      {
        headers: { 'X-SmartLab-Browser-Token': config.token },
        signal: AbortSignal.timeout(5000),
        redirect: 'error',
        credentials: 'omit',
      },
    );
  } catch {
    throw new Error('Unable to reach the lab backend. Verify the address and backend status.');
  }

  if (response.status === 401) {
    throw new Error('Authentication failed: invalid workstation browser token (401).');
  }
  if (response.status === 404) {
    throw new Error(`Workstation "${config.deviceId}" is not registered on the backend (404).`);
  }
  if (response.status === 503) {
    throw new Error('Backend browser capture tokens are not configured (503).');
  }
  if (!response.ok) {
    throw new Error(`Backend rejected policy check with HTTP ${response.status}.`);
  }

  const policy = await response.json();
  return {
    domains: Array.isArray(policy.restricted_domains) ? policy.restricted_domains : [],
    enforce: policy.enforce === true,
    examMode: policy.exam_mode === true,
    policyVersion: policy.policy_version ?? null,
    fetchedAt: Date.now(),
  };
}

function formatSummaryText(restrictions, syncStatus) {
  if (!restrictions && !syncStatus) return '';
  const parts = [];
  if (syncStatus?.message) parts.push(syncStatus.message);
  if (restrictions && Array.isArray(restrictions.domains)) {
    parts.push(
      `Policy: ${restrictions.domains.length} restricted domain(s) · `
      + `Enforcement ${restrictions.enforce ? 'ON' : 'MONITOR ONLY'}`
      + (restrictions.examMode ? ' · Exam mode ACTIVE' : ''),
    );
  }
  const queued = (Number(syncStatus?.queuedViolations) || 0) + (Number(syncStatus?.queuedVisits) || 0);
  if (queued > 0) parts.push(`Queued offline events waiting retry: ${queued}`);
  if (syncStatus?.updatedAt) {
    parts.push(`Last checked: ${new Date(syncStatus.updatedAt).toLocaleTimeString()}`);
  }
  return parts.join(' | ');
}

function initSetupPage(doc = document, chromeApi = chrome, fetchImpl = fetch) {
  const form = doc.querySelector('#setup-form') || doc.querySelector('form');
  const statusEl = doc.querySelector('#status');
  const summaryEl = doc.querySelector('#policy-summary');
  const agentStatusEl = doc.querySelector('#agent-bridge-status');
  const detectAgentBtn = doc.querySelector('#detect-agent');
  const saveBtn = doc.querySelector('#save-config');
  const testBtn = doc.querySelector('#test-connection');
  const clearBtn = doc.querySelector('#clear-config');

  async function probeLocalAgent() {
    if (!agentStatusEl) return null;
    try {
      const res = await fetchImpl('http://127.0.0.1:8765/v1/extension/status', {
        signal: AbortSignal.timeout(2000),
        redirect: 'error',
        credentials: 'omit',
      });
      if (!res.ok) {
        agentStatusEl.textContent = `Local Agent responded with HTTP ${res.status}.`;
        return null;
      }
      const data = await res.json();
      agentStatusEl.textContent = `Local Agent active: ${data.device_id} · Mode ${data.agent_mode || 'USER'} · Session ${data.device_session_id ? 'linked' : 'pending'}.`;
      return data;
    } catch {
      agentStatusEl.textContent = 'Local Agent bridge not detected on 127.0.0.1:8765 (use manual backend token below if standalone).';
      return null;
    }
  }
  void probeLocalAgent();

  if (detectAgentBtn) {
    detectAgentBtn.addEventListener('click', async () => {
      setBusy(true);
      try {
        const info = await probeLocalAgent();
        if (!info) {
          setStatus('Unable to connect to local Windows Agent on http://127.0.0.1:8765.', 'error');
          return;
        }
        await chromeApi.storage.local.set({
          capture: {
            useAgentBridge: true,
            agentUrl: 'http://127.0.0.1:8765',
            deviceId: info.device_id,
            sites: [],
          },
          restrictions: {
            domains: Array.isArray(info.restricted_domains) ? info.restricted_domains : [],
            enforce: info.enforce === true,
            examMode: info.exam_mode === true,
            policyVersion: info.policy_version ?? null,
            captureFullUrl: info.privacy_policy?.capture_full_url !== false,
            privacyExcludedDomains: Array.isArray(info.privacy_policy?.privacy_excluded_domains) ? info.privacy_policy.privacy_excluded_domains : [],
            fetchedAt: Date.now(),
          },
        });
        setStatus(`Connected to local Windows Agent (${info.device_id}).`, 'success');
      } finally {
        setBusy(false);
      }
    });
  }

  function setStatus(message, tone = 'neutral') {
    statusEl.textContent = message;
    statusEl.dataset.tone = tone;
  }

  function renderSummary(restrictions, syncStatus) {
    const text = formatSummaryText(restrictions, syncStatus);
    if (!summaryEl) return;
    if (!text) {
      summaryEl.hidden = true;
      summaryEl.textContent = '';
    } else {
      summaryEl.hidden = false;
      summaryEl.textContent = text;
    }
  }

  function setBusy(busy) {
    for (const btn of [saveBtn, testBtn, clearBtn]) {
      if (btn) btn.disabled = busy;
    }
  }

  chromeApi.storage.local.get(['capture', 'restrictions', 'syncStatus']).then(({ capture, restrictions, syncStatus }) => {
    if (capture) {
      for (const name of ['server', 'deviceId', 'token']) {
        form.elements.namedItem(name).value = capture[name] ?? '';
      }
      form.elements.namedItem('sites').value = Array.isArray(capture.sites) ? capture.sites.join(', ') : '';
      setStatus('Configuration loaded.', syncStatus?.ok === false ? 'error' : 'success');
    }
    renderSummary(restrictions, syncStatus);
  });

  async function requestPermissionsAndParse() {
    const fields = new FormData(form);
    const config = parseSetupFields({
      server: fields.get('server'),
      deviceId: fields.get('deviceId'),
      token: fields.get('token'),
      sites: fields.get('sites'),
    });
    if (!await chromeApi.permissions.request({ origins: config.origins })) {
      throw new Error('Browser permission was denied for the backend or selected websites.');
    }
    return config;
  }

  if (testBtn) {
    testBtn.addEventListener('click', async () => {
      setBusy(true);
      setStatus('Testing backend connectivity and workstation token...');
      try {
        const config = await requestPermissionsAndParse();
        const policy = await verifyBackendPolicy(config, fetchImpl);
        const syncStatus = {
          ok: true,
          statusCode: 200,
          updatedAt: Date.now(),
          message: 'Connection verified.',
        };
        setStatus(
          `Connection verified (${policy.domains.length} restricted domain(s), enforcement ${policy.enforce ? 'ON' : 'OFF'}).`,
          'success',
        );
        renderSummary(policy, syncStatus);
      } catch (error) {
        setStatus(error.message, 'error');
      } finally {
        setBusy(false);
      }
    });
  }

  if (clearBtn) {
    clearBtn.addEventListener('click', async () => {
      setBusy(true);
      try {
        await chromeApi.storage.local.remove([
          'capture',
          'restrictions',
          'syncStatus',
          'pendingViolations',
          'pendingVisits',
        ]);
        form.reset();
        setStatus('Browser reporting configuration cleared.');
        renderSummary(null, null);
      } finally {
        setBusy(false);
      }
    });
  }

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    setBusy(true);
    setStatus('Verifying workstation credentials and saving...');
    try {
      const config = await requestPermissionsAndParse();
      const policy = await verifyBackendPolicy(config, fetchImpl);
      const syncStatus = {
        ok: true,
        statusCode: 200,
        policyDomains: policy.domains.length,
        enforce: policy.enforce,
        examMode: policy.examMode,
        queuedViolations: 0,
        queuedVisits: 0,
        updatedAt: Date.now(),
        message: 'Connected and saved.',
      };
      await chromeApi.storage.local.set({
        capture: {
          server: config.server,
          deviceId: config.deviceId,
          token: config.token,
          sites: config.sites,
        },
        restrictions: policy,
        syncStatus,
      });
      setStatus(
        config.sites.length
          ? 'Connected. Restricted-site policy active and approved page reporting enabled for scheduled sessions.'
          : 'Connected. Restricted-site policy active (no approved-site page list configured).',
        'success',
      );
      renderSummary(policy, syncStatus);
    } catch (error) {
      setStatus(error.message, 'error');
    } finally {
      setBusy(false);
    }
  });
}

if (typeof document !== 'undefined' && typeof chrome !== 'undefined') {
  initSetupPage();
}

if (typeof module !== 'undefined' && module.exports) {
  module.exports = {
    formatSummaryText,
    initSetupPage,
    normalizeSiteInput,
    parseSetupFields,
    verifyBackendPolicy,
  };
}
