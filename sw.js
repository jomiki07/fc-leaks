// Bilder ändern sich nie: einmal geladen, kommen sie vom Gerät. Die Seite startet sofort vom Gerät und wird im Hintergrund erneuert,
// Daten kommen frisch aus dem Netz, ohne Netz der letzte Stand
const PAGE = 'seite-1', PICS = 'bilder-1', MAX = 500;
addEventListener('install', e => { skipWaiting(); e.waitUntil(caches.open(PAGE).then(c => c.addAll(['./', 'posts.json'].map(u => new Request(u, { cache: 'no-cache' }))))); });
addEventListener('activate', e => e.waitUntil((async () => {
  for (const k of await caches.keys()) if (k !== PAGE && k !== PICS) await caches.delete(k);
  await clients.claim();
})()));
const keep = async (name, key, res) => {
  const c = await caches.open(name);
  await c.put(key, res);
  if (name !== PICS || Math.random() > .05) return; // aufräumen reicht ab und zu
  const all = await c.keys();
  for (const k of all.slice(0, Math.max(0, all.length - MAX))) await c.delete(k);
};
addEventListener('fetch', e => {
  const q = e.request, u = new URL(q.url);
  if (q.method !== 'GET' || u.origin !== location.origin) return;
  const pic = u.pathname.includes('/img/'), key = u.origin + u.pathname;
  if (q.mode === 'navigate') {
    // Erst antworten, dann vergleichen: Der Start wartet auf nichts
    const had = caches.match(key), old = caches.match(key).then(r => r && r.text());
    const net = fetch(u, { cache: 'no-cache' }).then(async res => {
      if (!res.ok) return res;
      const [now, was] = await Promise.all([res.clone().text(), old]);
      if (was !== now) await keep(PAGE, key, res.clone());
      if (was && was !== now) for (const c of await clients.matchAll()) c.postMessage('neu');
      return res;
    });
    e.waitUntil(net.catch(() => {}));
    return e.respondWith(had.then(r => r || net));
  }
  e.respondWith((async () => {
    if (pic) { const had = await caches.match(key); if (had) return had; }
    try {
      const res = await fetch(q);
      if (res.ok) e.waitUntil(keep(pic ? PICS : PAGE, key, res.clone()));
      return res;
    } catch (err) {
      const had = !u.search && await caches.match(key); // ?… = von Hand aktualisiert: dann ehrlich melden, dass kein Netz da ist
      if (had) return had;
      throw err;
    }
  })());
});
