/* HoopStat 전용 로그인 · 회원가입 · 비밀번호 찾기 페이지 (/login, /signup)
   - 로그인 토큰은 메인 화면(app.js)과 같은 localStorage 키(hs_auth_token)에 저장한다.
   - 인라인 스크립트·인라인 이벤트 없이 동작한다(페이지 CSP: script-src 'self'). */
(function () {
  'use strict';

  var TOKEN_KEY = 'hs_auth_token';
  var TABS = ['login', 'signup', 'reset'];
  var TITLES = {
    login: ['로그인', 'HoopStat 계정으로 로그인해 주세요.'],
    signup: ['회원가입', '내 선수 · 내 팀 기록을 더 편하게 보려면 가입해 주세요.'],
    reset: ['비밀번호 찾기', '가입한 이메일로 재설정 코드를 받아 새 비밀번호를 정합니다.'],
  };
  var busy = false;

  function $(id) { return document.getElementById(id); }

  function showMsg(text, kind) {
    var el = $('auth-msg');
    if (!text) { el.hidden = true; el.textContent = ''; return; }
    el.className = 'msg msg-' + (kind || 'err');
    el.textContent = text;
    el.hidden = false;
    el.scrollIntoView({ block: 'nearest' });
  }

  /* 로그인 후 돌아갈 곳: 같은 사이트 안의 경로만 허용한다(외부 주소로 튕기지 않게). */
  function nextPath() {
    var next = new URLSearchParams(location.search).get('next') || '/';
    if (next.charAt(0) !== '/' || next.charAt(1) === '/' || next.indexOf('\\') >= 0) return '/';
    return next;
  }

  function tabFromLocation() {
    var q = new URLSearchParams(location.search).get('tab');
    if (TABS.indexOf(q) >= 0) return q;
    return location.pathname.replace(/\/+$/, '') === '/signup' ? 'signup' : 'login';
  }

  function setTab(tab, pushUrl) {
    if (TABS.indexOf(tab) < 0) tab = 'login';
    TABS.forEach(function (t) {
      $('tab-' + t).setAttribute('aria-selected', String(t === tab));
      $('panel-' + t).hidden = t !== tab;
    });
    $('auth-title').textContent = TITLES[tab][0];
    $('auth-sub').textContent = TITLES[tab][1];
    document.title = TITLES[tab][0] + ' — HoopStat';
    showMsg('');
    if (pushUrl) {
      var params = new URLSearchParams(location.search);
      params.delete('tab');
      if (tab === 'reset') params.set('tab', 'reset');
      var qs = params.toString();
      history.replaceState(null, '', (tab === 'signup' ? '/signup' : '/login') + (qs ? '?' + qs : ''));
    }
    var first = $('panel-' + tab).querySelector('input:not([type=checkbox])');
    if (first && window.matchMedia('(min-width: 700px)').matches) first.focus();
  }

  function showResetStep(step) {
    $('form-reset-request').hidden = step !== 'request';
    $('form-reset-confirm').hidden = step !== 'confirm';
    if (step === 'confirm' && !$('rs-email2').value) $('rs-email2').value = $('rs-email').value.trim();
  }

  async function postJson(url, body) {
    var res;
    try {
      res = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-HS-Client': 'web-v4' },
        body: JSON.stringify(body),
        cache: 'no-store',
      });
    } catch (e) {
      throw new Error('서버에 연결하지 못했습니다. 인터넷 연결을 확인한 뒤 다시 시도해 주세요.');
    }
    var data = await res.json().catch(function () { return {}; });
    if (!res.ok) {
      var detail = data && data.detail;
      throw new Error(typeof detail === 'string' && detail ? detail : '요청을 처리하지 못했습니다. 잠시 후 다시 시도해 주세요.');
    }
    return data;
  }

  /* 제출 중 버튼을 잠가 두 번 눌러도 한 번만 처리되게 한다. */
  async function withBusy(form, label, fn) {
    if (busy) return;
    var btn = form.querySelector('button[type=submit]');
    var old = btn.textContent;
    busy = true; btn.disabled = true; btn.textContent = label;
    try { await fn(); }
    catch (err) { showMsg(err.message || '요청을 처리하지 못했습니다.'); }
    finally { busy = false; btn.disabled = false; btn.textContent = old; }
  }

  function saveTokenAndGo(res) {
    try { localStorage.setItem(TOKEN_KEY, res.token); }
    catch (e) { throw new Error('이 브라우저에서는 로그인 정보를 저장할 수 없습니다. 사생활 보호 모드를 끄고 다시 시도해 주세요.'); }
    showMsg((res.message || '완료되었습니다.') + ' 홈으로 이동합니다…', 'ok');
    setTimeout(function () { location.replace(nextPath()); }, 600);
  }

  function validEmail(v) { return /^[^@\s|]+@[^@\s|]+\.[^@\s|]+$/.test(v); }

  function requireChecked(id) {
    var box = $(id);
    var row = box.closest('.agree');
    if (box.checked) { row.classList.remove('invalid'); return true; }
    row.classList.add('invalid');
    box.focus();
    return false;
  }

  $('panel-login').addEventListener('submit', function (e) {
    e.preventDefault();
    var email = $('login-email').value.trim();
    var pw = $('login-pw').value;
    if (!validEmail(email)) { showMsg('이메일 주소를 정확히 입력해 주세요.'); $('login-email').focus(); return; }
    if (!pw) { showMsg('비밀번호를 입력해 주세요.'); $('login-pw').focus(); return; }
    withBusy(this, '로그인 중…', async function () {
      saveTokenAndGo(await postJson('/api/auth/login', { email: email, password: pw }));
    });
  });

  $('panel-signup').addEventListener('submit', function (e) {
    e.preventDefault();
    var email = $('su-email').value.trim();
    var pw = $('su-pw').value;
    var name = $('su-name').value.trim();
    if (!validEmail(email)) { showMsg('이메일 주소를 정확히 입력해 주세요.'); $('su-email').focus(); return; }
    if (pw.length < 6) { showMsg('비밀번호는 6자 이상으로 입력해 주세요.'); $('su-pw').focus(); return; }
    if (pw !== $('su-pw2').value) { showMsg('비밀번호와 비밀번호 확인이 서로 다릅니다.'); $('su-pw2').focus(); return; }
    if (name.length < 2) { showMsg('이름 또는 닉네임을 2자 이상 입력해 주세요.'); $('su-name').focus(); return; }
    var okTerms = requireChecked('su-agree-terms');
    var okPrivacy = requireChecked('su-agree-privacy');
    var okAge = requireChecked('su-agree-age');
    if (!okTerms || !okPrivacy) { showMsg('이용약관과 개인정보처리방침에 동의해야 가입할 수 있습니다.'); return; }
    if (!okAge) { showMsg('만 14세 미만은 보호자(법정대리인)가 대신 가입해 주세요.'); return; }
    withBusy(this, '가입 중…', async function () {
      saveTokenAndGo(await postJson('/api/auth/register', {
        email: email, password: pw, name: name,
        role: $('su-role').value, org_name: $('su-org').value.trim(), agree_terms: true,
      }));
    });
  });

  $('form-reset-request').addEventListener('submit', function (e) {
    e.preventDefault();
    var email = $('rs-email').value.trim();
    if (!validEmail(email)) { showMsg('가입한 이메일 주소를 정확히 입력해 주세요.'); $('rs-email').focus(); return; }
    withBusy(this, '요청 중…', async function () {
      var res = await postJson('/api/auth/password-reset/request', { email: email });
      $('rs-email2').value = email;
      showResetStep('confirm');
      showMsg(res.message, 'info');
    });
  });

  $('form-reset-confirm').addEventListener('submit', function (e) {
    e.preventDefault();
    var email = $('rs-email2').value.trim();
    var code = $('rs-code').value.replace(/\s+/g, '');
    var pw = $('rs-pw').value;
    if (!validEmail(email)) { showMsg('가입한 이메일 주소를 정확히 입력해 주세요.'); $('rs-email2').focus(); return; }
    if (!/^\d{6}$/.test(code)) { showMsg('재설정 코드는 숫자 6자리입니다.'); $('rs-code').focus(); return; }
    if (pw.length < 6) { showMsg('새 비밀번호는 6자 이상으로 입력해 주세요.'); $('rs-pw').focus(); return; }
    if (pw !== $('rs-pw2').value) { showMsg('새 비밀번호와 확인이 서로 다릅니다.'); $('rs-pw2').focus(); return; }
    withBusy(this, '변경 중…', async function () {
      var res = await postJson('/api/auth/password-reset/confirm', { email: email, code: code, new_password: pw });
      try { localStorage.removeItem(TOKEN_KEY); } catch (e2) { /* 저장소를 못 쓰는 브라우저 */ }
      $('form-reset-confirm').reset();
      showResetStep('request');
      setTab('login', true);
      $('login-email').value = email;
      showMsg(res.message, 'ok');
    });
  });

  $('btn-have-code').addEventListener('click', function () { showMsg(''); showResetStep('confirm'); });
  $('btn-need-code').addEventListener('click', function () { showMsg(''); showResetStep('request'); });

  document.querySelectorAll('[data-tab]').forEach(function (el) {
    el.addEventListener('click', function () { setTab(el.getAttribute('data-tab'), true); });
  });
  ['su-agree-terms', 'su-agree-privacy', 'su-agree-age'].forEach(function (id) {
    $(id).addEventListener('change', function () { if (this.checked) this.closest('.agree').classList.remove('invalid'); });
  });

  $('btn-logout').addEventListener('click', function () {
    try { localStorage.removeItem(TOKEN_KEY); } catch (e) { /* 무시 */ }
    $('panel-logged').hidden = true;
    document.querySelector('.auth-tabs').hidden = false;
    setTab(tabFromLocation(), false);
    showMsg('로그아웃되었습니다.', 'ok');
  });

  /* 이미 로그인한 상태로 들어오면 폼 대신 안내를 보여 준다. */
  async function checkExistingSession() {
    var tok = null;
    try { tok = localStorage.getItem(TOKEN_KEY); } catch (e) { return; }
    if (!tok) return;
    try {
      var r = await fetch('/api/auth/me', { headers: { 'X-HS-Token': tok, 'X-HS-Client': 'web-v4' }, cache: 'no-store' });
      var d = await r.json();
      if (!r.ok) return;
      if (!d.logged_in || !d.user) { localStorage.removeItem(TOKEN_KEY); return; }
      if (busy) return;
      TABS.forEach(function (t) { $('panel-' + t).hidden = true; });
      document.querySelector('.auth-tabs').hidden = true;
      $('auth-title').textContent = '이미 로그인되어 있습니다';
      $('auth-sub').textContent = '';
      $('logged-text').textContent = d.user.name + ' 님 (' + d.user.role + ' · ' + d.user.email + ')';
      $('panel-logged').hidden = false;
    } catch (e) { /* 확인 실패 시에는 폼을 그대로 둔다 */ }
  }

  setTab(tabFromLocation(), false);
  checkExistingSession();
})();
