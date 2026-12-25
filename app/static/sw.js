// sw.js — Dividend FIRE dashboard service worker.
//
// ============================================================================================
// ⚠️  THIS APP SHOWS MONEY NUMBERS. READ THIS BEFORE TOUCHING THE fetch HANDLER BELOW.  ⚠️
//
// A service worker that caches an HTML page or an /api response would let the browser show
// a STALE net worth / dividend / goal figure as if it were live — exactly the class of error
// this repo has spent many commits guarding against (Rule #1: never quote a number without
// verifying it; Rule #65: never present a stale/assumed number as current). A cache bug here
// is a real-money-mistake bug, not a cosmetic one.
//
// THEREFORE, PERMANENTLY:
//   - This service worker NEVER intercepts a page route or an /api response. Those requests
//     fall straight through to the network exactly as if no service worker were installed —
//     no event.respondWith() is ever called for them.
//   - It caches ONLY same-origin GET requests under /static/ (icons, css, vendored JS) — the
//     things that are never money data. Even for those, the strategy is NETWORK-FIRST: a
//     changed file is served fresh the moment it is fetched online; the cache is only a
//     fallback for when the phone is offline.
//
// A future session WILL be tempted to add "cache /cockpit for instant load" or "cache /api/*
// for offline view". DON'T. That is precisely the trade this file exists to refuse. If you
// need an offline view, build it as an explicit, clearly-labelled "last synced at TIME" screen
// — never let the browser's own cache silently stand in for a live number.
// ============================================================================================

const CACHE_NAME = 'invai-static-v1';
// Cache-busting: bump this (v1 -> v2) if the SET of cached static assets changes shape.
// Day-to-day file edits don't need a bump — network-first (below) already serves a changed
// CSS/JS/icon file the moment it's fetched online, with no waiting on a version number.

const NEVER_CACHE_PATHS = new Set(['/static/manifest.json', '/static/sw.js']);
// The manifest and this script are already re-fetched/re-diffed by the browser's own PWA
// update machinery; caching them ourselves would just shadow that mechanism.

self.addEventListener('install', () => {
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((names) => Promise.all(names.filter((n) => n !== CACHE_NAME).map((n) => caches.delete(n))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const req = event.request;

  // --- THE GUARD. Keep this the FIRST thing the handler does. ---
  // Anything that is not a same-origin GET under /static/ is left completely untouched:
  // no respondWith(), no caches.match(), no caches.put(). That includes every page route
  // (/cockpit, /portfolio, ...) and every /api/* call — i.e. every response that could ever
  // carry a rupee figure.
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (!url.pathname.startsWith('/static/')) return;
  if (NEVER_CACHE_PATHS.has(url.pathname)) return;

  // --- Network-first, cache as an offline fallback. Static assets only (see guard above). ---
  event.respondWith(
    fetch(req)
      .then((res) => {
        if (res && res.ok) {
          const copy = res.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(req, copy));
        }
        return res;
      })
      .catch(() => caches.match(req))
  );
});
