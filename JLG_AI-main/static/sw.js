// Recibe lo que se comparte con JLG IA desde otras apps y pone una pantalla propia mientras el servidor despierta.
// No guarda chats ni páginas: solo esa pantalla y su esfera.
// Al cambiar la pantalla hay que subir el número de ESPERA.
const ESPERA = 'espera-1', PANTALLA = '/static/despertando.html', ESFERA = '/static/orbe/esfera.png';
const PAGINAS = ['/', '/login', '/registro', '/asistente', '/privacidad'];

self.addEventListener('install', (e) => {
  self.skipWaiting();
  // Si no se pueden guardar, lo de compartir sigue funcionando
  e.waitUntil(caches.open(ESPERA).then((c) => c.addAll([PANTALLA, ESFERA])).catch(() => {}));
});
self.addEventListener('activate', (e) => e.waitUntil((async () => {
  for (const n of await caches.keys()) if (n.startsWith('espera-') && n !== ESPERA) await caches.delete(n);
  await self.clients.claim();
})()));

let despierto = 0; // cuándo se supo que ya contestaba: desde entonces se le da más tiempo y no se repite la pantalla

async function preguntar(pedido) {
  const r = await fetch(pedido);
  if (r.headers.get('X-JLG')) despierto = Date.now();
  return r;
}

async function abrir(pedido) {
  const pantalla = await caches.match(PANTALLA);
  if (!pantalla) return fetch(pedido);
  const tarde = new Promise((si) => setTimeout(si, Date.now() - despierto < 60000 ? 45000 : 5000, null));
  const corte = new AbortController();
  const r = await Promise.race([fetch(pedido, { signal: corte.signal }).catch(() => null), tarde]);
  if (!r) corte.abort(); // una petición colgada frenaría las siguientes a la misma página
  // Las redirecciones no dejan leer cabeceras. Sin la marca X-JLG, contestó el alojamiento y no la app
  return r && (r.type === 'opaqueredirect' || r.headers.get('X-JLG')) ? r : pantalla;
}

self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url);
  if (e.request.method === 'GET' && url.origin === location.origin) {
    if (e.request.mode === 'navigate' && PAGINAS.includes(url.pathname)) e.respondWith(abrir(e.request));
    else if (url.pathname === '/despierta') e.respondWith(preguntar(e.request));
    else if (url.pathname === ESFERA) e.respondWith(caches.match(ESFERA).then((r) => r || fetch(e.request)));
    return;
  }
  if (e.request.method !== 'POST' || url.origin !== location.origin || url.pathname !== '/compartir') return;
  e.respondWith((async () => {
    try {
      const datos = await e.request.formData();
      const caja = await caches.open('compartido');
      const archivo = datos.getAll('archivos').find((f) => f && f.size);
      const texto = ['title', 'text', 'url'].map((c) => datos.get(c)).filter(Boolean).join('\n').slice(0, 4000);
      await caja.delete('/compartido/archivo');
      await caja.put('/compartido/texto', new Response(texto));
      if (archivo && archivo.size <= 50 * 1024 * 1024) {
        await caja.put('/compartido/archivo', new Response(archivo, {
          headers: { 'Content-Type': archivo.type || 'application/octet-stream', 'X-Nombre': encodeURIComponent(archivo.name || 'compartido') },
        }));
      }
    } catch {}
    return Response.redirect('/?compartido=1', 303);
  })());
});
