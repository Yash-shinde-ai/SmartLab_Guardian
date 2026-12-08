const site = new URLSearchParams(location.search).get('site') ?? '';
document.querySelector('#site').textContent = site ? `Website: ${site}` : '';
