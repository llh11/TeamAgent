/* Document requests are measured on the server. Report only changes of the visible screen. */
const siteViews = (() => {
  const pagePath = location.pathname.replace(/\/$/, '');
  const documentName = {
    '/app': 'app', '/platform': 'platform', '/s/index.html': 'app', '/s/platform.html': 'platform'
  }[pagePath] || 'landing';
  let active = documentName;
  let identity = null;

  function report(page) {
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    const id = Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('');
    const body = new Blob([JSON.stringify({page, id})], {type: 'application/json'});
    if (!navigator.sendBeacon?.('/api/public/view', body)) {
      fetch('/api/public/view', {method: 'POST', body, credentials: 'same-origin', keepalive: true}).catch(() => {});
    }
  }

  function show(screen, {initial = false, context = ''} = {}) {
    const page = documentName + ':' + screen;
    const next = page + ':' + context;
    if (next === identity) return;
    identity = next;
    active = page;
    if (!initial) report(page);
  }

  function onHash(initial) {
    const screen = location.hash.slice(1);
    const landing = ['manifesto', 'flow', 'start', 'features', 'research', 'forge', 'skill', 'trust', 'community', 'faq'];
    const app = ['project-tasks', 'conversation', 'coordination-page', 'delivery', 'team-settings'];
    if (documentName === 'landing' && landing.includes(screen)) show(screen, {initial});
    if (documentName === 'app' && app.includes(screen)) show(screen, {initial});
  }

  onHash(true);
  window.addEventListener('hashchange', () => onHash(false));
  window.addEventListener('pageshow', event => { if (event.persisted) report(active); });
  return {show};
})();
