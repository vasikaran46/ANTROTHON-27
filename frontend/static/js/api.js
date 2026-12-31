/**
 * Shared API client & configuration loader for Cloudflare Pages -> Render Backend.
 */
(function () {
  const ADMIN_TOKEN_KEY = 'antrothon_admin_token';
  let publicConfigPromise = null;

  function getBaseUrl() {
    const raw = (window.ANTROTHON_RUNTIME && window.ANTROTHON_RUNTIME.API_BASE_URL)
      ? String(window.ANTROTHON_RUNTIME.API_BASE_URL).trim()
      : '';
    return raw.replace(/\/+$/, '');
  }

  function buildUrl(path) {
    if (!path) return getBaseUrl();
    if (/^https?:\/\//i.test(path)) return path;
    const normalizedPath = path.startsWith('/') ? path : '/' + path;
    const base = getBaseUrl();
    return base ? `${base}${normalizedPath}` : normalizedPath;
  }

  function resolveAssetUrl(path) {
    if (!path) return '';
    if (/^https?:\/\//i.test(path)) return path;
    if (path.startsWith('/static/uploads/')) {
      return buildUrl(path);
    }
    return path;
  }

  function getAdminToken() {
    try {
      return sessionStorage.getItem(ADMIN_TOKEN_KEY) || '';
    } catch (e) {
      return '';
    }
  }

  function setAdminToken(token) {
    try {
      if (token) {
        sessionStorage.setItem(ADMIN_TOKEN_KEY, token);
      } else {
        sessionStorage.removeItem(ADMIN_TOKEN_KEY);
      }
    } catch (e) {}
  }

  function clearAdminToken() {
    setAdminToken('');
  }

  async function apiFetch(path, options = {}) {
    const url = buildUrl(path);
    const headers = new Headers(options.headers || {});
    const token = getAdminToken();
    if (token && !headers.has('Authorization')) {
      headers.set('Authorization', `Bearer ${token}`);
    }
    return window.fetch(url, {
      ...options,
      headers
    });
  }

  async function loadPublicConfig() {
    if (publicConfigPromise) return publicConfigPromise;
    publicConfigPromise = (async () => {
      try {
        const res = await apiFetch('/api/config');
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const cfg = await res.json();
        window.ANTROTHON_CONFIG = cfg;
        return cfg;
      } catch (err) {
        console.warn('Could not load live /api/config, using static defaults:', err);
        return null;
      }
    })();
    return publicConfigPromise;
  }

  window.AntrothonAPI = {
    getBaseUrl,
    url: buildUrl,
    assetUrl: resolveAssetUrl,
    fetch: apiFetch,
    getAdminToken,
    setAdminToken,
    clearAdminToken,
    loadPublicConfig
  };
})();
