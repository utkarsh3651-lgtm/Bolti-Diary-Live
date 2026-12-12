// Offline shell: the app opens and records visits with no network. Visits queue in IndexedDB.
const VERSION = 'bolti-v2.0.0';
const SHELL = ['/', '/index.html', '/css/app.css', '/js/app.js', '/js/api.js', '/js/i18n.js', '/js/voice.js', '/js/rules.js', '/js/extras.js',
  '/js/extract-local.js', '/shared/danger_rules.json', '/assets/icons.svg', '/assets/icon.svg', '/manifest.webmanifest',
  '/assets/fonts/mukta-latin-400-normal.woff2', '/assets/fonts/mukta-devanagari-400-normal.woff2',
  '/assets/fonts/mukta-latin-600-normal.woff2', '/assets/fonts/mukta-devanagari-600-normal.woff2',
  '/assets/fonts/mukta-latin-700-normal.woff2', '/assets/fonts/mukta-devanagari-700-normal.woff2',
  '/assets/fonts/mukta-latin-800-normal.woff2', '/assets/fonts/mukta-devanagari-800-normal.woff2'];
self.addEventListener('install', (e) => { e.waitUntil(caches.open(VERSION).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting())); });
self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== VERSION).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || url.origin !== location.origin || url.pathname.startsWith('/api/')) return;
  // network first so updates show immediately; cache when offline
  e.respondWith(fetch(e.request).then((res) => {
    if (res.ok) { const copy = res.clone(); caches.open(VERSION).then((c) => c.put(e.request, copy)); }
    return res;
  }).catch(() => caches.match(e.request).then((hit) => hit || caches.match('/index.html'))));
});
