/* Waterline School Fee Tracker: service worker (offline support).
 *
 * Network first, cache as fallback: when online the bursar always gets the
 * latest page; when offline (or the network is very slow) the cached copy
 * opens instantly. Records live in IndexedDB, never in this cache, and no
 * request here goes anywhere except waterline.ng itself. Only the tracker page
 * itself is served from the cache: the downloads (offline copy, starter pack)
 * always come from the network.
 */
var CACHE = 'wl-fee-tracker-v2';
var SHELL = [
  '/fee-tracker/',
  '/fee-tracker/app.js',
  '/fee-tracker/logic.js',
  '/fee-tracker/db.js',
  '/fee-tracker/hosted.js',
  '/fee-tracker/fee-tracker.css',
  '/fee-tracker/manifest.webmanifest',
  '/fee-tracker/icon.svg',
  '/fee-tracker/icon-192.png',
  '/fee-tracker/icon-512.png',
  '/assets/tokens.css',
  '/assets/config.js',
  '/collections/assets/cl.css'
];
var TIMEOUT_MS = 4000;

self.addEventListener('install', function (event) {
  event.waitUntil(caches.open(CACHE).then(function (c) {
    // cache: 'reload' skips the HTTP cache so a fresh install gets fresh files.
    return Promise.all(SHELL.map(function (url) {
      return fetch(new Request(url, { cache: 'reload' })).then(function (r) { if (r.ok) return c.put(url, r); });
    }));
  }).then(function () { return self.skipWaiting(); }));
});

self.addEventListener('activate', function (event) {
  event.waitUntil(caches.keys().then(function (keys) {
    return Promise.all(keys.filter(function (k) { return k.indexOf('wl-fee-tracker-') === 0 && k !== CACHE; })
      .map(function (k) { return caches.delete(k); }));
  }).then(function () { return self.clients.claim(); }));
});

function cacheKey(request) {
  var url = new URL(request.url);
  if (request.mode === 'navigate') return '/fee-tracker/';
  return url.pathname; // ignore ?v= query strings
}

self.addEventListener('fetch', function (event) {
  var req = event.request;
  if (req.method !== 'GET') return;
  var url = new URL(req.url);
  if (url.origin !== self.location.origin) return; // fonts etc.: let the browser handle them
  if (req.mode === 'navigate' && url.pathname !== '/fee-tracker/' && url.pathname !== '/fee-tracker/index.html') return;
  var key = cacheKey(req);
  if (req.mode !== 'navigate' && SHELL.indexOf(key) === -1) return;

  event.respondWith(caches.open(CACHE).then(function (cache) {
    var network = fetch(req).then(function (res) {
      if (res && res.ok && !res.redirected) cache.put(key, res.clone());
      return res;
    });
    var timeout = new Promise(function (resolve) { setTimeout(resolve, TIMEOUT_MS); });
    return Promise.race([network, timeout.then(function () { return cache.match(key); })])
      .then(function (res) { return res || network; })
      .catch(function () {
        return cache.match(key).then(function (hit) { return hit || Response.error(); });
      });
  }));
});
