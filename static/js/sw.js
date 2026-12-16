/* Autivo Service Worker (Version __VERSION__) – macht Autivo als App installierbar.
 * Seiten kommen immer frisch vom Server (Daten sind live). Nur wenn die Verbindung kurz weg ist,
 * erscheint statt einer Browser-Fehlerseite die Autivo-Seite „Keine Verbindung“ – sie versucht es selbst erneut.
 * CSS/JS/Bilder kommen ebenfalls frisch und werden nur für den Offline-Fall zwischengespeichert. Nie gespeichert: /api/, Formulare, Dateien.
 */
const CACHE = "autivo-__VERSION__";
const VORAB = ["/offline/", "/static/css/autivo.css", "/static/app/icon-192.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(VORAB)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((namen) => Promise.all(namen.filter((n) => n.startsWith("autivo-") && n !== CACHE)
    .map((n) => caches.delete(n)))).then(() => self.clients.claim()));
});

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (req.mode === "navigate") {
    e.respondWith(fetch(req).catch(() => caches.match("/offline/")));
    return;
  }
  if (url.pathname.startsWith("/static/")) {
    // Erst das Netz (Dateinamen ohne Versions-Hash: nach einem Update sofort die neue Datei), Cache nur ohne Verbindung
    e.respondWith(caches.open(CACHE).then((c) => fetch(req).then((r) => {
      if (r.ok) c.put(req, r.clone());
      return r;
    }).catch(() => c.match(req))));
  }
});

/* Klick auf eine Benachrichtigung (Web-Push, falls später genutzt) öffnet die passende Seite */
self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const ziel = (e.notification.data && e.notification.data.url) || "/";
  e.waitUntil(self.clients.openWindow(ziel));
});
