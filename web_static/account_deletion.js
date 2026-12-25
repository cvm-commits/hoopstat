/* HoopStat 회원 탈퇴(계정 삭제) 페이지 (/account-deletion)
   - 로그인 토큰은 메인 화면(app.js)·로그인 페이지(auth.js)와 같은 localStorage 키(hs_auth_token)를 쓴다.
   - 로그인 상태면 비밀번호만, 아니면 이메일 + 비밀번호로 본인 확인한 뒤 DELETE /api/auth/account 를 부른다.
   - 인라인 스크립트·인라인 이벤트 없이 동작한다(페이지 CSP: script-src 'self'). */
(function () {
  'use strict';

  var TOKEN_KEY = 'hs_auth_token';
  /* 탈퇴가 끝나면 이 기기에 남은 계정 관련 저장값도 지운다(찜 목록 · 찜 동기화 표시). */
  var LOCAL_KEYS = [TOKEN_KEY, 'hs_fav_v1', 'hs_fav_owner', 'hs_fav_dirty', 'hs_fav_rev'];
  var busy = false;
  var session = null;       // { token, user } — 이미 로그인한 상태로 들어온 경우

  function $(id) { return document.getElementById(id); }

  function showMsg(text, kind) {
    var el = $('del-msg');
    if (!text) { el.hidden = true; el.textContent = ''; return; }
    el.className = 'msg msg-' + (kind || 'err');
    el.textContent = text;
    el.hidden = false;
    el.scrollIntoView({ block: 'nearest' });
  }

  function readToken() {
    try { return localStorage.getItem(TOKEN_KEY) || ''; } catch (e) { return ''; }
  }

  function clearLocalAccountData() {
    LOCAL_KEYS.forEach(function (k) {
      try { localStorage.removeItem(k); } catch (e) { /* 저장소를 못 쓰는 브라우저 */ }
    });
  }

  function validEmail(v) { return /^[^@\s|]+@[^@\s|]+\.[^@\s|]+$/.test(v); }

  /* 응답을 { status, data } 로 돌려준다. 연결 실패만 예외로 던진다. */
  async function call(method, url, body, token) {
    var headers = { 'Content-Type': 'application/json', 'X-HS-Client': 'web-v4' };
    if (token) headers['X-HS-Token'] = token;
    var res;
    try {
      res = await fetch(url, { method: method, headers: headers, body: body ? JSON.stringify(body) : undefined, cache: 'no-store' });
    } catch (e) {
      throw new Error('서버에 연결하지 못했습니다. 인터넷 연결을 확인한 뒤 다시 시도해 주세요.');
    }
    var data = await res.json().catch(function () { return {}; });
    return { status: res.status, data: data || {} };
  }

  function detailOf(r, fallback) {
    var d = r.data && r.data.detail;
    return (typeof d === 'string' && d) ? d : fallback;
  }

  function showForm(user) {
    $('del-checking').hidden = true;
    $('del-done').hidden = true;
    $('del-form').hidden = false;
    var logged = Boolean(user);
    $('del-email-row').hidden = logged;
    $('del-switch-row').hidden = !logged;
    var info = $('del-logged-text');
    if (logged) {
      info.textContent = user.name + ' 님 (' + user.email + ') 계정을 삭제합니다.';
      info.hidden = false;
    } else {
      info.hidden = true;
      info.textContent = '';
    }
  }

  function showDone(message) {
    $('del-form').hidden = true;
    $('del-checking').hidden = true;
    showMsg('');
    $('del-done-text').textContent = message || '회원 탈퇴가 완료되었습니다. 그동안 이용해 주셔서 감사합니다.';
    $('del-done').hidden = false;
    $('del-done').scrollIntoView({ block: 'nearest' });
  }

  /* 탈퇴 요청. DELETE 본문이 전달되지 않는 환경(일부 프록시·웹뷰)이면 같은 동작의 POST 주소로 한 번 더 보낸다. */
  async function requestDeletion(token, password) {
    var r = await call('DELETE', '/api/auth/account', { password: password }, token);
    var bodyLost = r.status === 400 && r.data && r.data.code === 'password_required';
    if (bodyLost || r.status === 405 || r.status === 501) {
      r = await call('POST', '/api/auth/account/delete', { password: password }, token);
    }
    return r;
  }

  async function submit() {
    var pw = $('del-pw').value;
    var email = $('del-email').value.trim();
    if (!session && !validEmail(email)) { showMsg('가입한 이메일 주소를 정확히 입력해 주세요.'); $('del-email').focus(); return; }
    if (!pw) { showMsg('본인 확인을 위해 현재 비밀번호를 입력해 주세요.'); $('del-pw').focus(); return; }
    var box = $('del-agree');
    var row = box.closest('.agree');
    if (!box.checked) {
      row.classList.add('invalid');
      showMsg('안내 내용을 확인하고 계정 삭제에 동의해 주세요.');
      box.focus();
      return;
    }
    row.classList.remove('invalid');

    var token = session ? session.token : '';
    if (!token) {
      // 로그인하지 않은 상태: 이메일 + 비밀번호로 먼저 본인 확인(토큰은 이 요청에만 쓰고 기기에 저장하지 않는다)
      var login = await call('POST', '/api/auth/login', { email: email, password: pw });
      if (login.status !== 200 || !login.data.token) {
        showMsg(detailOf(login, '이메일 또는 비밀번호가 올바르지 않습니다.'));
        return;
      }
      token = login.data.token;
    }

    var r = await requestDeletion(token, pw);
    if (r.status === 200 && r.data && r.data.ok) {
      clearLocalAccountData();
      session = null;
      $('del-form').reset();
      showDone(r.data.message);
      return;
    }
    if (r.status === 401) {
      // 로그인 정보가 만료됐거나 이미 삭제된 계정 → 이메일부터 다시 확인한다
      try { localStorage.removeItem(TOKEN_KEY); } catch (e) { /* 무시 */ }
      session = null;
      showForm(null);
      showMsg('로그인 정보가 만료되었습니다. 가입한 이메일과 비밀번호를 입력해 다시 시도해 주세요.');
      return;
    }
    if (r.status === 403) { showMsg(detailOf(r, '비밀번호가 올바르지 않습니다.')); $('del-pw').focus(); return; }
    if (r.status === 429) { showMsg(detailOf(r, '요청이 너무 많습니다. 10분 뒤에 다시 시도해 주세요.')); return; }
    showMsg(detailOf(r, '탈퇴를 처리하지 못했습니다. 지워진 정보는 없습니다. 잠시 후 다시 시도해 주세요.'));
  }

  $('del-form').addEventListener('submit', function (e) {
    e.preventDefault();
    if (busy) return;
    var btn = $('del-submit');
    var old = btn.textContent;
    busy = true; btn.disabled = true; btn.textContent = '처리 중…';
    showMsg('');
    submit()
      .catch(function (err) { showMsg((err && err.message) || '요청을 처리하지 못했습니다. 잠시 후 다시 시도해 주세요.'); })
      .then(function () { busy = false; btn.disabled = false; btn.textContent = old; });
  });

  $('del-agree').addEventListener('change', function () {
    if (this.checked) this.closest('.agree').classList.remove('invalid');
  });

  $('del-switch').addEventListener('click', function () {
    session = null;                  // 이 화면에서만 다른 계정으로 바꾼다(기기의 로그인 상태는 건드리지 않는다)
    showMsg('');
    showForm(null);
    $('del-email').focus();
  });

  async function init() {
    var tok = readToken();
    if (tok) {
      try {
        var r = await call('GET', '/api/auth/me', null, tok);
        if (r.status === 200 && r.data.logged_in && r.data.user) {
          session = { token: tok, user: r.data.user };
        } else if (r.status === 200) {
          try { localStorage.removeItem(TOKEN_KEY); } catch (e) { /* 무시 */ }
        }
      } catch (e) { /* 확인 실패 → 이메일 + 비밀번호 폼으로 진행 */ }
    }
    if ($('del-done').hidden) showForm(session ? session.user : null);
  }

  init();
})();
