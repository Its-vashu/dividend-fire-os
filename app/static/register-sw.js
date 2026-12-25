// register-sw.js — kept as an EXTERNAL file (not an inline <script> in base.html) so
// registration works regardless of the app's script-src CSP policy (app/security.py can
// tighten script-src to drop 'unsafe-inline' independently; 'self' external scripts are
// unaffected either way).
//
// Failure here is always non-fatal: the dashboard is fully functional with zero service
// worker. This only affects home-screen installability and offline icon/css caching — it
// must never gate or delay any real page content (Rule #1/#65: nothing here decides what
// counts as "live").
if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/static/sw.js').catch(() => {
      // Silent: an unregistered SW just means no home-screen install / no offline assets.
    });
  });
}
