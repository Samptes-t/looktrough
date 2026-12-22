/* Looktrough mobile — service worker.
   Garde l'application (fichiers statiques) : elle s'ouvre aussitôt, même hors ligne.
   L'instantané chiffré est gardé par mobile.js dans son propre cache : il
   reste illisible sans la clé de l'appareil. Les appels /api ne sont jamais
   servis depuis ce cache-ci. */

var VERSION = 'looktrough-app-24';
var FICHIERS = ['./', 'index.html', 'mobile.js', 'mobile.css', 'chiffrement.js', 'theme.js', 'manifest.webmanifest', 'icone.svg',
                'icone-192.png', 'icone-512.png'];

self.addEventListener('install', function (ev) {
  ev.waitUntil(caches.open(VERSION).then(function (c) { return c.addAll(FICHIERS); }).then(function () { return self.skipWaiting(); }));
});

self.addEventListener('activate', function (ev) {
  ev.waitUntil(caches.keys().then(function (cles) {
    return Promise.all(cles.filter(function (k) { return k.indexOf('looktrough-app-') === 0 && k !== VERSION; })
      .map(function (k) { return caches.delete(k); }));
  }).then(function () { return self.clients.claim(); }));
});

/* Ouverture immédiate : les fichiers de l'application sont servis depuis le cache du
   téléphone, et relus en arrière-plan (la version publiée suivante s'applique à
   l'ouverture d'après). Premier lancement ou fichier absent : réseau. */
self.addEventListener('fetch', function (ev) {
  var url = new URL(ev.request.url);
  if (ev.request.method !== 'GET' || url.pathname.indexOf('/api/') >= 0) return;
  var reseau = fetch(ev.request).then(function (r) {
    if (r && r.ok) { var copie = r.clone(); return caches.open(VERSION).then(function (c) { return c.put(ev.request, copie); }).then(function () { return r; }); }
    return r;
  });
  ev.waitUntil(reseau.catch(function () { /* hors ligne : la copie suffit */ }));
  ev.respondWith(caches.match(ev.request, { ignoreSearch: true }).then(function (enCache) {
    return enCache || reseau.catch(function () { return caches.match(ev.request); });
  }));
});
