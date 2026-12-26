/* ScreenQR PWA Service Worker — 100% Offline Cache-First + Android Share Target */
'use strict';

const CACHE_VERSION = 'v1.2.2-r3';
const STATIC_CACHE = `screenqr-static-${CACHE_VERSION}`;
const SHARE_CACHE = 'screenqr-share-inbox-v1';
const SHARED_IMAGE_KEY = '/__screenqr_shared_image__';
const SHARED_META_KEY = '/__screenqr_shared_meta__';

const PRECACHE_ASSETS = [
  './',
  './index.html',
  './styles.css',
  './app.js',
  './manifest.json',
  './vendor/jsqr.js',
  './icons/icon.svg',
  './icons/icon-192.png',
  './icons/icon-512.png',
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(STATIC_CACHE).then((cache) => {
      return Promise.allSettled(
        PRECACHE_ASSETS.map((asset) =>
          cache.add(new Request(asset, { cache: 'reload' }))
        )
      );
    })
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(
        keys
          .filter((key) => key !== STATIC_CACHE && key !== SHARE_CACHE)
          .map((key) => caches.delete(key))
      )
    ).then(() => self.clients.claim())
  );
});

/**
 * Resolve path relative to SW registration scope so both root (`/`)
 * and subpath deployments (e.g. GitHub Pages) work identically.
 */
function scopeUrl(relativePath) {
  const base = self.registration ? self.registration.scope : self.location.origin + '/';
  return new URL(relativePath, base).href;
}

/**
 * Intercept Android / ChromeOS Web Share Target POST (`multipart/form-data`).
 * Saves the shared screenshot in Cache API locally (never touches network!)
 * and redirects the client to `/?shared=1`.
 */
async function handleShareTargetPost(request) {
  try {
    const formData = await request.formData();
    const shareCache = await caches.open(SHARE_CACHE);

    // Clear previous inbox payload first
    await shareCache.delete(SHARED_IMAGE_KEY);
    await shareCache.delete(SHARED_META_KEY);

    let imageFile = formData.get('image');
    if (!(imageFile instanceof Blob) || imageFile.size === 0) {
      imageFile = null;
      for (const value of formData.values()) {
        if (value instanceof Blob && value.size > 0) {
          imageFile = value;
          break;
        }
      }
    }

    const title = String(formData.get('title') || '').trim();
    const text = String(formData.get('text') || '').trim();
    const sharedUrl = String(formData.get('url') || '').trim();

    if (imageFile) {
      const mime = imageFile.type || 'image/png';
      const filename = typeof imageFile.name === 'string' && imageFile.name
        ? imageFile.name
        : 'shared-screenshot.png';

      const imgResponse = new Response(imageFile, {
        status: 200,
        headers: {
          'Content-Type': mime,
          'X-ScreenQR-Filename': encodeURIComponent(filename),
          'X-ScreenQR-Shared-At': String(Date.now()),
        },
      });
      await shareCache.put(SHARED_IMAGE_KEY, imgResponse);
    }

    const meta = {
      hasImage: Boolean(imageFile),
      title,
      text,
      url: sharedUrl,
      timestamp: Date.now(),
    };
    await shareCache.put(
      SHARED_META_KEY,
      new Response(JSON.stringify(meta), {
        status: 200,
        headers: { 'Content-Type': 'application/json; charset=utf-8' },
      })
    );

    const redirectHref = scopeUrl('./?shared=1');
    return Response.redirect(redirectHref, 303);
  } catch (err) {
    const fallbackHref = scopeUrl('./?shared=error');
    return Response.redirect(fallbackHref, 303);
  }
}

/**
 * Serve stored Share Target payload to app.js cleanly via internal virtual endpoints.
 */
async function handleInternalShareRead(url) {
  const shareCache = await caches.open(SHARE_CACHE);
  const consume = url.searchParams.get('consume') === '1';
  const key = url.pathname.endsWith(SHARED_IMAGE_KEY) ? SHARED_IMAGE_KEY : SHARED_META_KEY;

  const cached = await shareCache.match(key);
  if (!cached) {
    return new Response(null, { status: 404, statusText: 'No shared payload' });
  }
  const clone = cached.clone();
  if (consume) {
    await shareCache.delete(key);
  }
  return clone;
}

self.addEventListener('fetch', (event) => {
  const { request } = event;
  const url = new URL(request.url);

  // 1. Android Share Target POST interception
  if (request.method === 'POST' && (url.pathname === '/share-target' || url.pathname.endsWith('/share-target'))) {
    event.respondWith(handleShareTargetPost(request));
    return;
  }

  // Only handle GET beyond Share Target POST
  if (request.method !== 'GET') {
    return;
  }

  // Only intercept same-origin requests
  if (url.origin !== self.location.origin) {
    return;
  }

  // 2. Internal virtual endpoints for reading the shared image/meta
  if (url.pathname.endsWith(SHARED_IMAGE_KEY) || url.pathname.endsWith(SHARED_META_KEY)) {
    event.respondWith(handleInternalShareRead(url));
    return;
  }

  // 3. Never cache CompanionServer API endpoints (/api/*)
  if (url.pathname.startsWith('/api/') || url.pathname.includes('/api/')) {
    event.respondWith(fetch(request));
    return;
  }

  // 3b. Network-first for OTA version manifest (never serve stale version.json)
  if (url.pathname === '/version.json' || url.pathname.endsWith('/version.json')) {
    event.respondWith(
      (async () => {
        try {
          const fresh = await fetch(new Request(request, { cache: 'no-store' }));
          if (fresh && fresh.ok) {
            return fresh;
          }
          return fresh;
        } catch (_) {
          return new Response(JSON.stringify({ error: 'offline' }), {
            status: 503,
            headers: { 'Content-Type': 'application/json; charset=utf-8' },
          });
        }
      })()
    );
    return;
  }

  // 4. Cache-first for offline-ready static app shell + background refresh
  event.respondWith(
    (async () => {
      const cache = await caches.open(STATIC_CACHE);

      // For navigation requests (`/?shared=1`, `/?action=file`, etc.), match index cleanly
      if (request.mode === 'navigate') {
        const cachedIndex =
          (await cache.match('./index.html')) ||
          (await cache.match('./')) ||
          (await cache.match('/index.html'));
        if (cachedIndex) {
          // Revalidate silently in background
          fetch(request)
            .then((networkRes) => {
              if (networkRes && networkRes.ok && networkRes.type === 'basic') {
                cache.put('./index.html', networkRes.clone());
              }
            })
            .catch(() => {});
          return cachedIndex;
        }
        try {
          const networkRes = await fetch(request);
          if (networkRes && networkRes.ok && networkRes.type === 'basic') {
            cache.put('./index.html', networkRes.clone());
          }
          return networkRes;
        } catch (_) {
          return new Response('ScreenQR Offline', {
            status: 503,
            headers: { 'Content-Type': 'text/plain; charset=utf-8' },
          });
        }
      }

      const cached = await cache.match(request, { ignoreSearch: true });
      if (cached) {
        // Silent background update when online
        fetch(request)
          .then((networkRes) => {
            if (networkRes && networkRes.ok && networkRes.type === 'basic') {
              cache.put(request, networkRes.clone());
            }
          })
          .catch(() => {});
        return cached;
      }

      try {
        const networkRes = await fetch(request);
        if (networkRes && networkRes.ok && networkRes.type === 'basic') {
          cache.put(request, networkRes.clone());
        }
        return networkRes;
      } catch (_) {
        const fallback = await cache.match('./index.html');
        return fallback || new Response('', { status: 504 });
      }
    })()
  );
});

self.addEventListener('message', (event) => {
  if (!event.data) return;
  if (event.data.type === 'SKIP_WAITING') {
    self.skipWaiting();
  } else if (event.data.type === 'GET_VERSION' && event.ports && event.ports[0]) {
    event.ports[0].postMessage({ version: CACHE_VERSION });
  }
});
