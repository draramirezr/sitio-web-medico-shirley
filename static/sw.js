// Service worker RETIRADO (diciembre 2026).
// El anterior interceptaba todas las peticiones y precargaba ~1,9 MB de fotos, lo que
// subía el LCP en celulares. Esta versión solo existe para limpiar a los visitantes que
// ya lo tenían instalado: borra su caché y se da de baja. No intercepta nada (sin "fetch").
self.addEventListener('install', () => {
  self.skipWaiting();
});

self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys()
      .then(keys => Promise.all(keys.filter(k => k.indexOf('drashirley-') === 0).map(k => caches.delete(k))))
      .then(() => self.registration.unregister())
      .catch(() => {})
  );
});
