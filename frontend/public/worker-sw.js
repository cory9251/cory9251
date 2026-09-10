/* HCOB Worker PWA service worker.
 *
 * Scope is /crew (registered from the worker layout). We use two strategies:
 *   - Network-first for /api/* — always try the live API, fall back to a
 *     small offline JSON envelope if the network is dead. Never cache-first
 *     API data — worker assignments/clock state must be fresh.
 *   - Cache-first for the app shell (JS/CSS/fonts/icons) — new versions land
 *     on the next deploy because the SW re-fetches its own hash-versioned
 *     assets and drops the stale ones.
 *
 * We deliberately keep the SW tiny (no Workbox) so a bad deploy can't brick
 * the installed app.
 */

const VERSION = "hcob-worker-v1";
const APP_SHELL = "hcob-worker-shell-v1";
const RUNTIME = "hcob-worker-runtime-v1";
const OFFLINE_URL = "/worker-offline.html";
const APP_SHELL_URLS = [
  "/crew",
  "/worker-offline.html",
  "/worker-icon-192.png",
  "/worker-icon-512.png",
  "/worker-icon-maskable.png",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    (async () => {
      const cache = await caches.open(APP_SHELL);
      // Best-effort: don't fail install if one URL 404s.
      await Promise.all(
        APP_SHELL_URLS.map((u) =>
          cache.add(new Request(u, { cache: "reload" })).catch(() => {})
        )
      );
      self.skipWaiting();
    })()
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      const keys = await caches.keys();
      await Promise.all(
        keys
          .filter((k) => k !== APP_SHELL && k !== RUNTIME)
          .map((k) => caches.delete(k))
      );
      await self.clients.claim();
    })()
  );
});

// Allow the page to hot-swap the SW by posting SKIP_WAITING.
self.addEventListener("message", (event) => {
  if (event.data && event.data.type === "SKIP_WAITING") {
    self.skipWaiting();
  }
});

function isApiRequest(url) {
  return url.pathname.startsWith("/api/");
}

function isNavigationRequest(request) {
  return request.mode === "navigate";
}

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") return;

  const url = new URL(request.url);

  // Only handle same-origin requests.
  if (url.origin !== self.location.origin) return;

  // API — network-first, no caching (worker state must be fresh).
  if (isApiRequest(url)) {
    event.respondWith(
      fetch(request).catch(() =>
        new Response(
          JSON.stringify({
            offline: true,
            detail:
              "You're offline — reconnect to sync assignments and clock-in.",
          }),
          { status: 503, headers: { "Content-Type": "application/json" } }
        )
      )
    );
    return;
  }

  // Navigations — try network, fall back to cached /crew shell, then offline page.
  if (isNavigationRequest(request)) {
    event.respondWith(
      (async () => {
        try {
          const fresh = await fetch(request);
          const cache = await caches.open(RUNTIME);
          cache.put(request, fresh.clone()).catch(() => {});
          return fresh;
        } catch (e) {
          const cache = await caches.open(APP_SHELL);
          const cached =
            (await cache.match(request)) ||
            (await cache.match("/crew")) ||
            (await cache.match(OFFLINE_URL));
          return (
            cached ||
            new Response("You're offline.", {
              status: 503,
              headers: { "Content-Type": "text/plain" },
            })
          );
        }
      })()
    );
    return;
  }

  // Static assets — cache-first with stale-while-revalidate.
  event.respondWith(
    (async () => {
      const cache = await caches.open(RUNTIME);
      const cached = await cache.match(request);
      const network = fetch(request)
        .then((resp) => {
          if (resp && resp.status === 200 && resp.type === "basic") {
            cache.put(request, resp.clone()).catch(() => {});
          }
          return resp;
        })
        .catch(() => null);
      return cached || network || fetch(request);
    })()
  );
});

// Placeholder for future push notification support.
self.addEventListener("push", (event) => {
  if (!event.data) return;
  try {
    const payload = event.data.json();
    const title = payload.title || "HCOB Worker";
    const options = {
      body: payload.body || "",
      icon: "/worker-icon-192.png",
      badge: "/worker-icon-192.png",
      data: { url: payload.url || "/crew" },
      tag: payload.tag || "hcob-worker",
    };
    event.waitUntil(self.registration.showNotification(title, options));
  } catch (e) {
    // Ignore malformed pushes.
  }
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const target = (event.notification.data && event.notification.data.url) || "/crew";
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((list) => {
      for (const c of list) {
        if (c.url.includes(target) && "focus" in c) return c.focus();
      }
      if (self.clients.openWindow) return self.clients.openWindow(target);
    })
  );
});

self.VERSION = VERSION;
