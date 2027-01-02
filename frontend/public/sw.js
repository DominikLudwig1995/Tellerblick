// App shell for offline use. Answers of the API are kept by the app itself (src/offline.ts), photos here.
const CACHE = "tellerblick-v1";
const PHOTOS = "tellerblick-photos"; // cleared by the app when another person logs in
const MAX_PHOTOS = 300;
const SHELL = ["/", "/manifest.webmanifest", "/icon.svg", "/icon-192.png"];

self.addEventListener("install", (event) => {
  self.skipWaiting();
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)).catch(() => undefined));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((key) => key !== CACHE && key !== PHOTOS).map((key) => caches.delete(key))))
      .then(() => self.clients.claim()),
  );
});

async function store(key, response) {
  // A redirect to the login page of a proxy must never replace the app.
  if (response.ok && response.type === "basic" && !response.redirected) {
    const cache = await caches.open(CACHE);
    await cache.put(key, response.clone());
  }
  return response;
}

/** A photo never changes, but the server is asked first: it knows who may see it. */
async function photo(request) {
  const cache = await caches.open(PHOTOS);
  try {
    const response = await fetch(request);
    if (response.ok && response.type === "basic" && !response.redirected) {
      await cache.put(request, response.clone());
      const keys = await cache.keys();
      await Promise.all(keys.slice(0, Math.max(0, keys.length - MAX_PHOTOS)).map((key) => cache.delete(key)));
    } else if ([403, 404].includes(response.status)) await cache.delete(request);
    return response;
  } catch {
    return (await cache.match(request)) || Response.error();
  }
}

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const url = new URL(request.url);
  if (request.method === "GET" && /^\/api\/meals\/\d+\/photo$/.test(url.pathname) && url.origin === location.origin) {
    event.respondWith(photo(request));
    return;
  }
  if (request.method !== "GET" || url.origin !== location.origin || url.pathname.startsWith("/api/")) return;
  if (request.mode === "navigate") {
    // network first, so a new version arrives at once
    event.respondWith(
      fetch(request)
        .then((response) => (url.pathname === "/" ? store("/", response) : response))
        .catch(() => caches.match("/")),
    );
    return;
  }
  if (url.pathname.startsWith("/assets/")) {
    // file names contain a hash
    event.respondWith(caches.match(request).then((hit) => hit || fetch(request).then((r) => store(request, r))));
    return;
  }
  event.respondWith(fetch(request).then((r) => store(request, r)).catch(() => caches.match(request)));
});

self.addEventListener("push", (event) => {
  const { title, body, url, tag } = event.data.json();
  event.waitUntil(
    self.registration.showNotification(title, { body, tag, icon: "/icon-192.png", lang: "de", data: { url } }),
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = new URL(event.notification.data.url, location.origin).href;
  event.waitUntil(
    self.clients.matchAll({ type: "window" }).then(async ([open]) => {
      if (!open) return self.clients.openWindow(url);
      await open.navigate(url).catch(() => undefined);
      return open.focus();
    }),
  );
});
