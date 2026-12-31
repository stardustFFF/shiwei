/* LitAssistant 文献简报 Service Worker（仅在 HTTPS / localhost 等安全上下文下由页面注册）
   - 页面导航（/）：网络优先，成功就更新缓存；断网/服务不可达时回退到手机上的缓存副本
   - 静态资源（manifest、图标）：缓存优先
   - /api/ 接口一律不经过缓存：标记同步由页面里的本地数据 + 差异同步负责 */
const CACHE = 'lit-brief-v1';
const SHELL = ['/manifest.webmanifest', '/icon-192.png', '/icon-512.png', '/apple-touch-icon.png', '/favicon.ico'];

self.addEventListener('install', function () {
  self.skipWaiting();
});

self.addEventListener('activate', function (e) {
  e.waitUntil(
    caches.keys().then(function (keys) {
      return Promise.all(keys.filter(function (k) { return k !== CACHE; }).map(function (k) { return caches.delete(k); }));
    }).then(function () { return self.clients.claim(); })
  );
});

self.addEventListener('fetch', function (e) {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.indexOf('/api/') === 0) return;

  /* 页面导航：网络优先；离线回退缓存；缓存键统一为根地址 */
  if (req.mode === 'navigate' || url.pathname === '/' || url.pathname === '/latest' || url.pathname === '/index.html') {
    e.respondWith(
      fetch(req).then(function (res) {
        if (res && res.ok) {
          const copy = res.clone();
          caches.open(CACHE).then(function (c) { c.put('/', copy); });
        }
        return res;
      }).catch(function () {
        return caches.match('/').then(function (hit) { return hit || Response.error(); });
      })
    );
    return;
  }

  if (SHELL.indexOf(url.pathname) !== -1) {
    e.respondWith(
      caches.match(req).then(function (hit) {
        if (hit) return hit;
        return fetch(req).then(function (res) {
          if (res && res.ok) {
            const copy = res.clone();
            caches.open(CACHE).then(function (c) { c.put(req, copy); });
          }
          return res;
        }).catch(function () { return Response.error(); });
      })
    );
  }
});
