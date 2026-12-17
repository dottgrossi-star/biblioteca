// Service worker: l'app si apre anche quando il Mac non è raggiungibile.
const CACHE = 'biblioteca-app-{{ versione }}';
const FILE = {{ file|tojson }};

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(FILE)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys()
    .then((nomi) => Promise.all(nomi.filter((n) => n.startsWith('biblioteca-app-') && n !== CACHE).map((n) => caches.delete(n))))
    .then(() => self.clients.claim()));
});

self.addEventListener('fetch', (e) => {
  if (e.request.method !== 'GET') return;
  const url = new URL(e.request.url);
  if (url.origin !== self.location.origin || !FILE.includes(url.pathname + url.search)) return;
  // prima la copia salvata (funziona senza il Mac); intanto si aggiorna se il Mac risponde
  e.respondWith(caches.open(CACHE).then(async (c) => {
    const salvata = await c.match(e.request);
    const dallaRete = fetch(e.request)
      .then((r) => { if (r.ok) c.put(e.request, r.clone()); return r; })
      .catch(() => salvata);
    return salvata || dallaRete;
  }));
});
