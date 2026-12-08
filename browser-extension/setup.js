const form = document.querySelector('form');
const status = document.querySelector('#status');

chrome.storage.local.get('capture').then(({ capture }) => {
  if (!capture) return;
  for (const name of ['server', 'deviceId', 'token']) form.elements.namedItem(name).value = capture[name];
  form.elements.namedItem('sites').value = capture.sites.join(', ');
  status.textContent = 'Reporting is configured.';
});

form.addEventListener('submit', async (event) => {
  event.preventDefault();
  const fields = new FormData(form);
  try {
    const serverUrl = new URL(fields.get('server'));
    const local = ['localhost', '127.0.0.1'].includes(serverUrl.hostname);
    if (serverUrl.protocol !== 'https:' && !(local && serverUrl.protocol === 'http:')) {
      throw new Error('Use HTTPS for a remote backend.');
    }
    if (serverUrl.pathname !== '/' || serverUrl.search || serverUrl.hash || serverUrl.username || serverUrl.password) {
      throw new Error('Enter the backend address without a path or credentials.');
    }
    const deviceId = fields.get('deviceId').trim();
    const token = fields.get('token').trim();
    const sites = [...new Set(fields.get('sites').toLowerCase().split(',').map(site => site.trim()).filter(Boolean))];
    if (!deviceId || !/^[A-Za-z0-9_-]{32,}$/.test(token)) {
      throw new Error('Enter the workstation ID and its browser reporting token.');
    }
    if (!sites.length || sites.some(site => !/^[a-z0-9-]+(?:\.[a-z0-9-]+)+$/.test(site))) {
      throw new Error('Enter comma-separated website hostnames.');
    }
    const origins = [`${serverUrl.protocol}//${serverUrl.hostname}/*`, ...sites.map(site => `https://${site}/*`)];
    if (!await chrome.permissions.request({ origins })) {
      throw new Error('Reporting needs access to the selected websites and lab backend.');
    }
    await chrome.storage.local.set({ capture: { server: serverUrl.origin, deviceId, token, sites } });
    status.textContent = 'Reporting is enabled when a lab session is active.';
  } catch (error) {
    status.textContent = error.message;
  }
});
