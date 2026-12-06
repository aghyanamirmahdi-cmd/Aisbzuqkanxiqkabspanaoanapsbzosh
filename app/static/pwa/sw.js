/* Service Worker پلتفرم — فقط پوستهٔ برنامه (HTML/CSS/JS/آیکن) کش می‌شود.
   هیچ درخواست /api، /admin یا غیر-GET و هیچ داده‌ٔ کاربر هرگز کش نمی‌شود. */
const VERSION = 'v2';
const CACHE = 'platform-shell-' + VERSION;
const SHELL = ['/', '/static/style.css', '/static/common.js', '/static/pwa/offline.html', '/static/pwa/offline.js',
  '/static/pwa/icon-192.png', '/static/pwa/icon-512.png'];

self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => Promise.allSettled(SHELL.map(u => c.add(u)))).then(() => self.skipWaiting()));
});

self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k.startsWith('platform-shell-') && k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

async function networkFirst(req, fallbackUrl) {
  const cache = await caches.open(CACHE);
  try {
    const res = await fetch(req);
    if (res.ok && res.type === 'basic') cache.put(req, res.clone());
    return res;
  } catch (err) {
    return (await cache.match(req)) || (fallbackUrl && (await cache.match(fallbackUrl))) || Response.error();
  }
}

self.addEventListener('fetch', e => {
  const req = e.request, url = new URL(req.url);
  if (req.method !== 'GET' || url.origin !== location.origin) return;
  const p = url.pathname;
  if (req.mode === 'navigate') {
    if (p !== '/') return;  // /admin و بقیه مستقیم از شبکه
    e.respondWith(networkFirst(new Request('/'), '/static/pwa/offline.html'));
    return;
  }
  // فقط فایل‌های ثابت؛ شبکه اول تا نسخه‌ها هرگز ناهماهنگ نشوند، کش فقط برای آفلاین
  if (p.startsWith('/static/') && !p.startsWith('/static/study-space/vendor/')) e.respondWith(networkFirst(req));
});
