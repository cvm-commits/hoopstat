/*!
 * HoopStat 훕스탯 네이티브 브리지
 *
 * 앱(WebView) 안에서만 동작한다. 일반 브라우저에서는 아무 일도 하지 않는다.
 *  - Android 하드웨어 뒤로가기: 웹 히스토리 뒤로 → 최상단에서 한 번 더 누르면 앱 종료
 *  - 딥링크: hoopstat://player/123, hoopstat://game/456, hoopstat://team/팀명, https://hoopstat.web.app/...
 *  - 외부 링크: 유튜브·지도·전화 등은 해당 앱으로, 그 밖의 사이트는 인앱 브라우저로
 *  - 공유: navigator.share 가 없는 WebView 에 네이티브 공유 시트를 연결
 *
 * 이 파일은 두 경로로 로드된다.
 *  1) 오프라인 화면(www/index.html)의 <script> 태그
 *  2) 실서비스 페이지: 네이티브 코드가 페이지 로드 직후 주입
 *     (Android MainActivity.java / iOS CapacitorView.swift)
 * 웹(web_static) 쪽 코드는 전혀 수정하지 않아도 된다.
 */
(function () {
  'use strict';

  if (window.__hoopstatNativeBridge) return;            // 중복 주입 방지
  var cap = window.Capacitor;
  if (!cap || typeof cap.isNativePlatform !== 'function' || !cap.isNativePlatform()) return;

  var SITE_HOST = 'hoopstat.web.app';
  var SITE_ORIGIN = 'https://' + SITE_HOST;
  var LOCAL_HOSTS = ['localhost', ''];                  // 앱 내장 오프라인 화면
  var here = window.location.hostname;
  if (here !== SITE_HOST && LOCAL_HOSTS.indexOf(here) === -1) return;   // 신뢰하는 출처에서만 동작
  if (window.top !== window.self) return;               // 메인 프레임에서만
  window.__hoopstatNativeBridge = true;

  var IS_OFFLINE_PAGE = here !== SITE_HOST;
  var EXIT_WINDOW_MS = 2000;
  // 해당 앱(유튜브·카카오톡 등)이나 기본 브라우저로 넘겨야 하는 호스트
  var SYSTEM_HOSTS = /(^|\.)(youtube\.com|youtu\.be|instagram\.com|facebook\.com|kakao\.com|naver\.me|map\.naver\.com|maps\.google\.com|maps\.apple\.com|apps\.apple\.com|play\.google\.com)$/i;
  var SYSTEM_SCHEMES = /^(tel|mailto|sms|geo|market|intent|kakaotalk|kakaolink|youtube|vnd\.youtube|itms-apps):/i;

  /*
   * 실서비스 페이지에는 @capacitor/core JS 번들이 없어서 Capacitor.Plugins.App 같은 프록시가 만들어지지 않는다.
   * 그래서 네이티브 브리지가 항상 제공하는 저수준 호출(nativePromise / addListener)을 직접 쓴다.
   */
  function hasPlugin(name) {
    if (cap.Plugins && cap.Plugins[name]) return true;
    var headers = cap.PluginHeaders;
    if (!headers || !headers.length) return false;
    for (var i = 0; i < headers.length; i++) if (headers[i] && headers[i].name === name) return true;
    return false;
  }
  /** 네이티브 플러그인 메서드 호출 → Promise */
  function call(name, method, options) {
    try {
      var proxy = cap.Plugins && cap.Plugins[name];
      if (proxy && typeof proxy[method] === 'function') return Promise.resolve(proxy[method](options || {}));
      if (hasPlugin(name) && typeof cap.nativePromise === 'function') return cap.nativePromise(name, method, options || {});
    } catch (e) { return Promise.reject(e); }
    return Promise.reject(new Error(name + ' 플러그인을 사용할 수 없습니다'));
  }
  /** 네이티브 이벤트 구독 */
  function listen(name, eventName, handler) {
    try {
      var proxy = cap.Plugins && cap.Plugins[name];
      if (proxy && typeof proxy.addListener === 'function') return proxy.addListener(eventName, handler);
      if (hasPlugin(name) && typeof cap.addListener === 'function') return cap.addListener(name, eventName, handler);
    } catch (e) { /* 무시 */ }
    return null;
  }
  function quiet(promise) {
    if (promise && typeof promise.catch === 'function') promise.catch(function () {});
  }
  function safe(fn) {
    try {
      var out = fn();
      if (out && typeof out.catch === 'function') out.catch(function () {});
      return out;
    } catch (e) { return undefined; }
  }

  /* ---------- 토스트 ---------- */
  var toastTimer = null;
  function toast(msg) {
    var el = document.getElementById('hs-native-toast');
    if (!el) {
      el = document.createElement('div');
      el.id = 'hs-native-toast';
      el.setAttribute('role', 'status');
      el.style.cssText = [
        'position:fixed', 'left:50%', 'bottom:calc(72px + env(safe-area-inset-bottom, 0px))',
        'transform:translateX(-50%)', 'z-index:2147483647', 'max-width:84vw',
        'padding:11px 18px', 'border-radius:999px', 'background:rgba(11,18,32,.94)', 'color:#fff',
        'font:600 14px/1.35 -apple-system,BlinkMacSystemFont,"Malgun Gothic","Apple SD Gothic Neo",sans-serif',
        'box-shadow:0 6px 24px rgba(0,0,0,.35)', 'pointer-events:none', 'opacity:0',
        'transition:opacity .18s ease', 'text-align:center', 'white-space:nowrap'
      ].join(';');
      (document.body || document.documentElement).appendChild(el);
    }
    el.textContent = msg;
    el.style.opacity = '1';
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.style.opacity = '0'; }, EXIT_WINDOW_MS);
  }

  /* ---------- 뒤로가기 ---------- */
  var lastBackAt = 0;
  function exitOrWarn() {
    var now = Date.now();
    if (now - lastBackAt < EXIT_WINDOW_MS) {
      quiet(call('App', 'exitApp'));
      return;
    }
    lastBackAt = now;
    toast('한 번 더 누르면 앱이 종료됩니다');
  }
  function onBackButton(ev) {
    if (IS_OFFLINE_PAGE) return exitOrWarn();
    var st = window.history.state;
    if (st && st.hoopstat && typeof st.depth === 'number') {
      // 웹(app.js)이 화면 깊이를 직접 기록한다: depth 0 = 최상단(홈)
      if (st.depth > 0) return window.history.back();
      return exitOrWarn();
    }
    // 로그인·약관 등 깊이 정보가 없는 페이지: WebView 히스토리로 판단
    if (ev && ev.canGoBack && window.history.length > 1) return window.history.back();
    exitOrWarn();
  }

  /* ---------- 외부 링크 ---------- */
  function isInternal(u) {
    return (u.protocol === 'https:' || u.protocol === 'http:') && u.hostname === window.location.hostname
      || u.hostname === SITE_HOST;
  }
  /** 해당 앱/기본 브라우저로 넘긴다. (앱 밖 주소로의 이동은 Capacitor 가 시스템에 위임한다) */
  function openInSystem(url) {
    window.location.href = url;
  }
  /** 외부 주소를 연다. 유튜브·지도 등은 해당 앱으로, 나머지는 인앱 브라우저로. */
  function openExternal(url) {
    var u;
    try { u = new URL(url, window.location.href); } catch (e) { return false; }
    if (SYSTEM_SCHEMES.test(u.href)) { openInSystem(u.href); return true; }
    if (u.protocol !== 'https:' && u.protocol !== 'http:') return false;
    if (SYSTEM_HOSTS.test(u.hostname)) { openInSystem(u.href); return true; }
    if (hasPlugin('Browser')) {
      // 인앱 브라우저(Android Custom Tabs / iOS Safari 뷰). 실패하면 기본 브라우저로.
      call('Browser', 'open', { url: u.href, toolbarColor: '#0b1220' }).catch(function () { openInSystem(u.href); });
      return true;
    }
    openInSystem(u.href);
    return true;
  }
  function onDocumentClick(e) {
    if (e.defaultPrevented || e.button > 0) return;
    var a = e.target && e.target.closest ? e.target.closest('a[href]') : null;
    if (!a) return;
    var href = a.getAttribute('href') || '';
    if (!href || href.charAt(0) === '#' || /^javascript:/i.test(href)) return;
    if (/^hoopstat:/i.test(href)) { e.preventDefault(); routeDeepLink(href); return; }
    var u;
    try { u = new URL(href, window.location.href); } catch (err) { return; }
    if (isInternal(u)) return;                           // 사이트 내부 이동은 그대로
    if (a.hasAttribute('download')) return;
    e.preventDefault();
    openExternal(u.href);
  }
  function patchWindowOpen() {
    var nativeOpen = window.open;
    window.open = function (url) {
      if (typeof url === 'string' && url) {
        var u = null;
        try { u = new URL(url, window.location.href); } catch (e) { u = null; }
        if (u && !isInternal(u) && (SYSTEM_SCHEMES.test(u.href) || /^https?:$/.test(u.protocol))) {
          openExternal(u.href);
          return null;
        }
      }
      return nativeOpen.apply(window, arguments);
    };
  }

  /* ---------- 딥링크 ---------- */
  /** 딥링크 → { type, id, sub } 또는 { type:'web', url } 또는 null */
  function parseDeepLink(raw) {
    if (!raw || typeof raw !== 'string') return null;
    var m = raw.match(/^hoopstat:\/{2,3}(player|game|team|rankings|home)(?:\/([^/?#]+))?(?:\/(\d+))?/i);
    if (m) {
      var type = m[1].toLowerCase();
      var id = m[2] ? decodeURIComponent(m[2]) : '';
      if ((type === 'player' || type === 'game') && !/^\d+$/.test(id)) return null;
      if (type === 'team' && !id) return null;
      return { type: type, id: id, sub: m[3] || '' };
    }
    try {
      var u = new URL(raw);
      if (u.protocol === 'https:' && u.hostname === SITE_HOST) return { type: 'web', url: u.href };
    } catch (e) { /* 무시 */ }
    return null;
  }
  function deepLinkToUrl(link) {
    switch (link.type) {
      case 'player': return SITE_ORIGIN + '/?player_id=' + link.id + (link.sub ? '#player/' + link.id + '/' + link.sub : '');
      case 'game': return SITE_ORIGIN + '/?game_id=' + link.id;
      case 'team': return SITE_ORIGIN + '/?team=' + encodeURIComponent(link.id);
      case 'rankings': return SITE_ORIGIN + '/#rankings';
      case 'home': return SITE_ORIGIN + '/';
      case 'web': return link.url;
      default: return SITE_ORIGIN + '/';
    }
  }
  /**
   * 딥링크로 화면을 연다.
   * opts.cold = true(앱이 꺼진 상태에서 링크로 실행): 웹 초기화가 끝나기 전일 수 있어 주소로 이동시킨다.
   */
  function routeDeepLink(raw, opts) {
    var link = parseDeepLink(raw);
    if (!link) return false;
    var cold = !!(opts && opts.cold);
    var ready = !IS_OFFLINE_PAGE && !cold && document.readyState === 'complete';
    if (ready && link.type === 'player' && typeof window.openPlayerDetail === 'function') {
      safe(function () { return window.openPlayerDetail(parseInt(link.id, 10), link.sub ? parseInt(link.sub, 10) : null); });
      return true;
    }
    if (ready && link.type === 'game' && typeof window.openGameDetail === 'function') {
      safe(function () { return window.openGameDetail(parseInt(link.id, 10)); });
      return true;
    }
    var target = deepLinkToUrl(link);
    if (target === window.location.href) return true;
    if (target.split('#')[0] === window.location.href.split('#')[0]) {
      window.location.href = target;                    // 해시만 다르면 새로고침 없이 이동
      return true;
    }
    window.location.assign(target);
    return true;
  }
  function handleLaunchUrl() {
    safe(function () {
      return call('App', 'getLaunchUrl').then(function (res) {
        var url = res && res.url;
        if (!url) return;
        // 같은 실행 링크를 새로고침 때마다 다시 처리하지 않도록 1회만 처리
        var KEY = 'hs_native_launch_url';
        try {
          if (window.sessionStorage.getItem(KEY) === url) return;
          window.sessionStorage.setItem(KEY, url);
        } catch (e) { /* sessionStorage 사용 불가 시 그대로 진행 */ }
        var link = parseDeepLink(url);
        if (!link) return;
        if (deepLinkToUrl(link).split('#')[0] === window.location.href.split('#')[0]) return;
        routeDeepLink(url, { cold: true });
      });
    });
  }

  /* ---------- 공유 ---------- */
  function share(data) {
    data = data || {};
    return call('Share', 'share', {
      title: data.title || document.title,
      text: data.text || '',
      url: data.url || window.location.href,
      dialogTitle: data.dialogTitle || '공유하기'
    });
  }
  function polyfillWebShare() {
    if (typeof navigator.share === 'function' || !hasPlugin('Share')) return;
    try {
      navigator.share = function (data) { return share(data).then(function () {}); };
    } catch (e) { /* 읽기 전용이면 무시 */ }
  }

  /* ---------- 초기화 ---------- */
  function initPlugins() {
    if (hasPlugin('App')) {
      listen('App', 'backButton', onBackButton);
      listen('App', 'appUrlOpen', function (ev) { if (ev && ev.url) routeDeepLink(ev.url); });
      handleLaunchUrl();
    }
    if (hasPlugin('StatusBar')) {
      quiet(call('StatusBar', 'setStyle', { style: 'DARK' }));               // 어두운 배경 + 밝은 글자
      if (cap.getPlatform && cap.getPlatform() === 'android') {
        quiet(call('StatusBar', 'setBackgroundColor', { color: '#0b1220' }));
      }
    }
    polyfillWebShare();
  }
  function waitForPlugins(tries) {
    if (hasPlugin('App') || tries <= 0) return initPlugins();
    setTimeout(function () { waitForPlugins(tries - 1); }, 100);
  }

  document.addEventListener('click', onDocumentClick, true);
  patchWindowOpen();
  if (!IS_OFFLINE_PAGE) {
    window.addEventListener('offline', function () { toast('인터넷 연결이 끊겼습니다'); });
    window.addEventListener('online', function () { toast('다시 연결되었습니다'); });
  }
  waitForPlugins(50);

  // 웹 쪽에서 필요하면 쓸 수 있는 공개 헬퍼
  window.HoopStatNative = {
    isNative: true,
    platform: cap.getPlatform ? cap.getPlatform() : 'unknown',
    openExternal: openExternal,
    routeDeepLink: routeDeepLink,
    parseDeepLink: parseDeepLink,
    share: share,
    toast: toast
  };
})();
