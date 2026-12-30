// Solo recibe lo que se comparte con JLG IA desde otras apps. No guarda páginas ni toca lo demás.
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url);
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
