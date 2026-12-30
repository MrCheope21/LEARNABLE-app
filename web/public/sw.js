/* Recallable service worker: makes the app installable and keeps it opening without a network.
 *
 * - Never touches /api or /health: answers, grades and schedules always come from the server.
 * - Pages (navigations): network first, but a server that takes more than SHELL_WAIT_MS isn't waited
 *   for: the cached app shell opens meanwhile. Without a network the shell opens too, and shows
 *   its own "you're offline" notice.
 *   An open page can ask for the current version ("renew-shell") and learn that it runs an older one
 *   (src/app/update.tsx).
 * - Fingerprinted files under /assets/ never change: cache first.
 * - Everything else of ours (icons, manifest): network first, cache as a fallback.
 *
 * Bump VERSION to drop old caches after a change to this file.
 */
const VERSION = "v4";
const SHELL_WAIT_MS = 800;
const CACHE = `learnable-${VERSION}`;
const SHELL = ["/", "/manifest.json", "/favicon.svg", "/icons/icon-192.png"];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE)
      .then((cache) => cache.addAll(SHELL))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((key) => key.startsWith("learnable-") && key !== CACHE).map((key) => caches.delete(key))))
      .then(() => self.clients.claim()),
  );
});

const filesOf = (html) => [...new Set(html.match(/\/assets\/[^"']+/g) || [])];

/** Keeps a page as the shell that opens without a network, once its own files are kept too: a
 * shell whose files are gone would open blank. */
async function keepShell(response) {
  if (!(response.headers.get("content-type") || "").includes("text/html")) return;
  const html = await response.clone().text();
  const files = filesOf(html);
  const cache = await caches.open(CACHE);
  const missing = [];
  for (const file of files) if (!(await cache.match(file))) missing.push(file);
  await cache.addAll(missing);
  await cache.put("/", response);
}

/** Fetches the server's page, keeps it, and returns the files it names. */
async function renewShell() {
  const response = await fetch("/", { cache: "no-cache" });
  if (!response.ok) return [];
  const html = await response.clone().text();
  await keepShell(response);
  return filesOf(html);
}

self.addEventListener("message", (event) => {
  const reply = event.ports[0];
  if (!event.data || event.data.type !== "renew-shell" || !reply) return;
  event.waitUntil(renewShell().then((files) => reply.postMessage({ files }), () => undefined));
});

function put(request, response) {
  if (response && response.ok && response.type === "basic") {
    const copy = response.clone();
    caches.open(CACHE).then((cache) => cache.put(request, copy));
  }
  return response;
}

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/api") || url.pathname === "/health" || url.pathname === "/sw.js") return;

  // A file opened in its own tab (a picture of the guide) is a navigation too, but not the app.
  const isFile = /\.[a-z0-9]+$/i.test(url.pathname);
  if (request.mode === "navigate" && !isFile) {
    let kept = Promise.resolve();
    const fresh = fetch(request).then((response) => {
      // Every route is the same single page: the latest copy is kept under "/".
      if (response.ok) kept = keepShell(response.clone());
      return response;
    });
    const shell = () => caches.match("/");
    const slow = new Promise((resolve) => setTimeout(resolve, SHELL_WAIT_MS)).then(shell);
    event.waitUntil(fresh.then(() => kept).catch(() => undefined)); // renewed even if it came late
    event.respondWith(
      Promise.race([fresh, slow])
        .then((response) => response || fresh)
        .catch(() => shell().then((cached) => cached || Response.error())),
    );
    return;
  }
  if (url.pathname.startsWith("/assets/")) {
    event.respondWith(caches.match(request).then((cached) => cached || fetch(request).then((response) => put(request, response))));
    return;
  }
  event.respondWith(
    fetch(request)
      .then((response) => put(request, response))
      .catch(() => caches.match(request).then((cached) => cached || Response.error())),
  );
});

// A push from the server (the daily review reminder): show it; a tap opens the app there.
self.addEventListener("push", (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch {
    data = {};
  }
  event.waitUntil(
    self.registration.showNotification(data.title || "Recallable", {
      body: data.body || "",
      icon: "/icons/icon-192.png",
      badge: "/icons/icon-192.png",
      tag: "learnable-reminder",
      data: { url: data.url || "/" },
    }),
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const target = new URL((event.notification.data && event.notification.data.url) || "/", self.location.origin).href;
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((windows) => {
      for (const client of windows) {
        if ("focus" in client) {
          client.navigate(target).catch(() => undefined);
          return client.focus();
        }
      }
      return self.clients.openWindow(target);
    }),
  );
});
