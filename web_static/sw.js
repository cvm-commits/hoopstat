/* HoopStat 서비스 워커 — 가벼운 오프라인 셸.
   - 홈 HTML('/')과 /static/ 정적 자산만 "네트워크 우선, 실패 시 캐시" 로 다룬다.
   - /api/ 로 시작하는 모든 요청(/api/auth/ 포함)은 손대지 않고 그대로 네트워크로 보낸다(절대 캐시하지 않음).
   - 비상 해제: 이 파일을 캐시 삭제 + self.registration.unregister() 만 하는 내용으로 바꿔 배포하면 된다. */
const HS_SW_VERSION = 'hs-shell-v1';
const HS_SHELL_URL = '/';
const HS_NET_TIMEOUT_MS = 4000;

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(HS_SW_VERSION)
      .then((cache) => cache.add(new Request(HS_SHELL_URL, { cache: 'reload' })))
      .catch(() => null)
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k.startsWith('hs-shell-') && k !== HS_SW_VERSION).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

function hsCacheable(response) {
  return Boolean(response) && response.status === 200 && response.type === 'basic';
}

/* 같은 파일의 이전 ?v= 버전을 지워 캐시가 계속 쌓이지 않게 한다. */
async function hsPutStatic(cache, request, response) {
  const url = new URL(request.url);
  const old = await cache.keys(request, { ignoreSearch: true });
  await Promise.all(old.filter((k) => new URL(k.url).pathname === url.pathname && k.url !== request.url).map((k) => cache.delete(k)));
  await cache.put(request, response);
}

function hsFetchWithTimeout(request) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('timeout')), HS_NET_TIMEOUT_MS);
    fetch(request).then(
      (res) => { clearTimeout(timer); resolve(res); },
      (err) => { clearTimeout(timer); reject(err); }
    );
  });
}

async function hsNavigate(request, url) {
  const cache = await caches.open(HS_SW_VERSION);
  const cached = await cache.match(HS_SHELL_URL);
  try {
    // 캐시된 셸이 있을 때만 4초 제한을 건다(없으면 끝까지 네트워크를 기다린다).
    const response = await (cached ? hsFetchWithTimeout(request) : fetch(request));
    // 쿼리가 없는 순수 '/' 의 정상 응답만 셸로 저장한다(/?player_id= 처럼 공유 메타가 바뀐 HTML은 저장하지 않음).
    if (hsCacheable(response) && !url.search) cache.put(HS_SHELL_URL, response.clone()).catch(() => null);
    return response;
  } catch (err) {
    if (cached) return cached;
    return new Response(
      '<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">' +
      '<title>HoopStat — 오프라인</title><body style="margin:0;display:grid;place-items:center;min-height:100vh;background:#0b1220;color:#f5f7fa;font-family:sans-serif;text-align:center;">' +
      '<div><h1 style="font-size:22px;">인터넷에 연결되어 있지 않습니다</h1><p style="color:#9ea8ba;">연결 상태를 확인한 뒤 다시 시도해 주세요.</p>' +
      '<button onclick="location.reload()" style="margin-top:12px;height:44px;padding:0 20px;border:0;border-radius:10px;background:#E86C2C;color:#08090C;font-weight:800;font-size:15px;">다시 시도</button></div></body></html>',
      { status: 503, headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' } }
    );
  }
}

async function hsStatic(request) {
  const cache = await caches.open(HS_SW_VERSION);
  try {
    const response = await fetch(request);
    if (hsCacheable(response)) hsPutStatic(cache, request, response.clone()).catch(() => null);
    return response;
  } catch (err) {
    const cached = (await cache.match(request)) || (await cache.match(request, { ignoreSearch: true }));
    if (cached) return cached;
    throw err;
  }
}

self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  // API 응답(로그인·개인화·기록 데이터 포함)은 서비스 워커가 절대 가로채거나 캐시하지 않는다.
  if (url.pathname.startsWith('/api/')) return;
  if (request.headers.has('authorization') || request.headers.has('x-hs-token') || request.headers.has('x-admin-pin')) return;
  if (request.mode === 'navigate') {
    if (url.pathname === '/') event.respondWith(hsNavigate(request, url));
    return;
  }
  if (!url.pathname.startsWith('/static/')) return;
  if (url.pathname.startsWith('/static/media/') || request.headers.has('range')) return;  // 영상(Range 요청)은 캐시하지 않는다
  event.respondWith(hsStatic(request));
});
