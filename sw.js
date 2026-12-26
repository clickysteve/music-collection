const COVER_CACHE = 'cover-art-v2';
const SHELL_CACHE = 'shell-v4';
const COVER_ORIGINS = ['coverartarchive.org', 'archive.org', 'mzstatic.com']; // CAA, its redirect host, iTunes

// App shell + data: network-first with cache fallback, so the site works
// offline (e.g. in a record shop basement) but always shows fresh data when
// there's a connection.
const SHELL_PATHS = ['./', 'classic/', 'add/', 'index.html', 'classic/index.html', 'add/index.html',
                     'albums.json', 'covers.json',
                     'fonts/anybody-latin.woff2', 'fonts/anybody-latin-ext.woff2', 'manifest.webmanifest',
                     'icon-192.png', 'icon-512.png', 'apple-touch-icon.png'];

self.addEventListener('install', (event) => {
    self.skipWaiting();
    event.waitUntil(
        caches.open(SHELL_CACHE).then(cache =>
            cache.addAll(SHELL_PATHS.map(p => new Request(p, { cache: 'no-cache' }))).catch(() => {})
        )
    );
});

self.addEventListener('activate', (event) => {
    event.waitUntil(
        caches.keys().then(keys =>
            Promise.all(
                keys.filter(k => k !== COVER_CACHE && k !== SHELL_CACHE).map(k => caches.delete(k))
            )
        ).then(() => self.clients.claim())
    );
});

function isShellRequest(url) {
    if (url.origin !== self.location.origin) return false;
    return SHELL_PATHS.some(p => new URL(p, self.registration.scope).pathname === url.pathname);
}

self.addEventListener('fetch', (event) => {
    const url = new URL(event.request.url);

    // Shell + data: network-first, fall back to cache when offline
    if (event.request.method === 'GET' && (isShellRequest(url) || event.request.mode === 'navigate')) {
        // On a weak signal, stop waiting after 3 seconds and use the saved copy.
        // The slow response still updates the cache for next time.
        const saved = () => caches.match(event.request, { ignoreSearch: true });
        const network = fetch(event.request).then(response => {
            if (response.ok) {
                const clone = response.clone();
                event.waitUntil(caches.open(SHELL_CACHE).then(cache => cache.put(event.request, clone)));
            }
            return response;
        });
        const patience = new Promise(resolve => setTimeout(resolve, 3000))
            .then(saved).then(cached => cached || network);
        event.waitUntil(network.catch(() => {}));
        event.respondWith(
            Promise.race([network, patience]).catch(() =>
                saved().then(cached => cached || new Response('Offline', { status: 503 }))
            )
        );
        return;
    }

    // Cover art: cache-first (covers never change for a given URL)
    const ownCover = url.href.startsWith(new URL('covers/', self.registration.scope).href);
    if (!ownCover && !COVER_ORIGINS.some(o => url.hostname.includes(o))) {
        return;
    }

    event.respondWith(
        caches.open(COVER_CACHE).then(cache =>
            cache.match(event.request).then(cached => {
                if (cached) return cached;

                return fetch(event.request).then(response => {
                    // Only cache successful image responses
                    if (response.ok && response.headers.get('content-type')?.startsWith('image')) {
                        cache.put(event.request, response.clone());
                    }
                    return response;
                }).catch(() => {
                    // Network failure — return nothing, let the placeholder SVG show
                    return new Response('', { status: 503 });
                });
            })
        )
    );
});
