/* Service worker: la app abre y funciona en el gimnasio sin cobertura.
 *
 * - La cáscara (página, estilos, scripts, iconos) se sirve de la caché al
 *   instante y se actualiza por detrás: con una señal mala, esperar a la red
 *   para pintar la página es quedarse mirando una pantalla en blanco. La
 *   versión nueva se ve la siguiente vez que se abre.
 * - /api/ nunca se cachea aquí: lo que hay que recordar sin red lo guarda la
 *   propia app (almacen.js), que sabe qué es cada cosa.
 * - Las fotos no cambian nunca (su nombre es la huella del contenido): de la caché
 *   si están, y se guardan la primera vez que se ven.
 */
const VERSION = 'registro-v11';
const FOTOS = 'registro-fotos-v1';
// Todo lo que la página carga, sin excepción: con que falte uno, abrir la app
// sin cobertura (en una pestaña nueva, no recargando) se queda a medias. Lo
// comprueba tests/test_telefono_platillos.py contra el propio index.html.
const CASCARA = [
  '/', '/manifest.webmanifest', '/colores.css', '/static/app.css', '/static/tema.js', '/static/nucleo.js',
  '/static/almacen.js', '/static/app.js', '/static/icono.svg', '/static/icono-180.png',
  '/static/icono-192.png', '/static/icono-512.png',
];

self.addEventListener('install', ev => {
  ev.waitUntil(caches.open(VERSION).then(c => c.addAll(CASCARA)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', ev => {
  ev.waitUntil(
    caches.keys()
      .then(claves => Promise.all(claves.filter(k => k !== VERSION && k !== FOTOS).map(k => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', ev => {
  const req = ev.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith('/api/')) return;

  if (url.pathname.startsWith('/fotos/')) {
    ev.respondWith(caches.open(FOTOS).then(async c => {
      const guardada = await c.match(req);
      if (guardada) return guardada;
      const r = await fetch(req);
      if (r.ok) c.put(req, r.clone());
      return r;
    }));
    return;
  }

  const clave = url.pathname === '/' || url.pathname === '/index.html' ? '/' : req;
  ev.respondWith(caches.open(VERSION).then(async c => {
    const guardada = await c.match(clave);
    const red = fetch(req).then(r => {
      if (r.ok) c.put(clave, r.clone());
      return r;
    }).catch(() => guardada);
    return guardada || red;
  }));
});
