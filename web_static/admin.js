/* HoopStat 전용 관리자 대시보드 (/admin)
   - 관리자 PIN 은 sessionStorage 에만 임시 보관하고(탭을 닫으면 사라짐), 모든 호출은 X-Admin-Pin 헤더로만 보낸다.
     URL 쿼리에는 절대 싣지 않는다(서버·CDN 로그에 남기 때문).
   - 서버에서 온 값은 전부 textContent 로만 그린다(HTML 로 해석하지 않음).
   - 30분 동안 조작이 없으면 자동 로그아웃한다. */
(function () {
  'use strict';

  var PIN_KEY = 'hs_admin_pin';
  var IDLE_LIMIT_MS = 30 * 60 * 1000;
  var pin = null;
  var lastActive = Date.now();
  var currentTab = 'overview';
  var inboxMode = 'inquiries';
  var pinModalForced = false;   // 첫 로그인 변경 창은 닫을 수 없다(변경하거나 로그아웃만 가능)
  var loadSeq = {};   // 탭별 최신 요청 번호(늦게 도착한 이전 응답이 화면을 덮어쓰지 않게)

  function $(id) { return document.getElementById(id); }

  /* el('div', {class:'x', text:'…'}, [자식…]) — 문자열 값은 항상 텍스트로만 들어간다. */
  function el(tag, attrs, children) {
    var node = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      var v = attrs[k];
      if (v === null || v === undefined || v === false) return;
      if (k === 'text') node.textContent = String(v);
      else if (k === 'class') node.className = v;
      else if (k === 'on') Object.keys(v).forEach(function (ev) { node.addEventListener(ev, v[ev]); });
      else if (k === 'value') node.value = v;
      else node.setAttribute(k, v === true ? '' : String(v));
    });
    (children || []).forEach(function (c) {
      if (c === null || c === undefined || c === false) return;
      node.appendChild(typeof c === 'string' ? document.createTextNode(c) : c);
    });
    return node;
  }
  function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); return node; }
  function fill(node, children) { clear(node); children.forEach(function (c) { if (c) node.appendChild(c); }); return node; }
  function num(v) { return Number(v || 0).toLocaleString('ko-KR'); }

  var toastTimer = null;
  function toast(text, bad) {
    var t = $('toast');
    t.textContent = text;
    t.className = 'toast' + (bad ? ' bad' : '');
    t.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { t.hidden = true; }, bad ? 6000 : 3200);
  }

  /* ---------- 인증 · API ---------- */
  function ApiError(message, status) { this.message = message; this.status = status; }

  async function api(path, opts) {
    opts = opts || {};
    var headers = { 'X-HS-Client': 'web-v4', 'X-Admin-Pin': opts.pin || pin || '' };
    var init = { method: opts.method || 'GET', headers: headers, cache: 'no-store' };
    if (opts.body !== undefined) {
      headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(opts.body);
    }
    var res;
    try { res = await fetch(path, init); }
    catch (e) { throw new ApiError('서버에 연결하지 못했습니다. 인터넷 연결을 확인해 주세요.', 0); }
    var data = await res.json().catch(function () { return {}; });
    if (res.ok) return data;
    var detail = typeof data.detail === 'string' && data.detail ? data.detail : '';
    if (res.status === 403) {
      // PIN 이 틀렸거나 바뀌었다 → 보관한 PIN 을 버리고 로그인 화면으로
      if (!opts.pin) logout('관리자 PIN이 맞지 않아 로그아웃되었습니다. 다시 로그인해 주세요.');
      throw new ApiError(detail || '관리자 PIN이 일치하지 않습니다.', 403);
    }
    if (res.status === 429) {
      // 잠금 상태에서는 다시 시도할수록 잠금이 길어지므로 PIN 은 그대로 두고 기다리라고만 안내한다
      throw new ApiError(detail || '요청이 너무 많습니다. 1분 뒤 다시 시도해 주세요.', 429);
    }
    if (res.status === 504 || res.status === 502) {
      throw new ApiError('응답이 늦어 연결이 끊겼습니다. 작업은 서버에서 계속 진행 중일 수 있으니 잠시 뒤 현황을 새로고침해 주세요.', res.status);
    }
    throw new ApiError(detail || '요청을 처리하지 못했습니다. (오류 ' + res.status + ')', res.status);
  }

  function showApp() {
    $('login-view').hidden = true;
    $('app-view').hidden = false;
    lastActive = Date.now();
    switchTab('overview');
  }

  function logout(message) {
    pin = null;
    try { sessionStorage.removeItem(PIN_KEY); } catch (e) { /* 무시 */ }
    closePinModal();
    $('app-view').hidden = true;
    $('login-view').hidden = false;
    $('pin-input').value = '';
    $('login-err').textContent = message || '';
    ['player-results', 'inbox-list', 'removal-list', 'user-list', 'reset-section', 'ov-cards'].forEach(function (id) { clear($(id)); });
    $('pin-input').focus();
  }

  $('login-form').addEventListener('submit', async function (e) {
    e.preventDefault();
    var input = $('pin-input').value.trim();
    var btn = $('login-btn');
    $('login-err').textContent = '';
    if (!input || /[^\x21-\x7E]/.test(input)) { $('login-err').textContent = '관리자 PIN을 정확히 입력해 주세요.'; return; }
    btn.disabled = true; btn.textContent = '확인 중…';
    try {
      var auth = await api('/api/admin/auth/check', { method: 'POST', body: {}, pin: input });
      pin = input;
      try { sessionStorage.setItem(PIN_KEY, input); } catch (e2) { /* 저장소를 못 쓰면 이 화면에서만 유지 */ }
      $('pin-input').value = '';
      showApp();
      if (auth.must_change_pin) openPinModal(true);
    } catch (err) {
      $('login-err').textContent = err.message;
    } finally {
      btn.disabled = false; btn.textContent = '로그인';
    }
  });

  $('logout-btn').addEventListener('click', function () { logout('로그아웃되었습니다.'); });

  /* ---------- 관리자 비밀번호(PIN) 변경 ---------- */
  function openPinModal(forced) {
    if (!$('pin-modal').hidden && pinModalForced) return;   // 이미 첫 로그인 변경 창이 떠 있다
    pinModalForced = Boolean(forced);
    $('pin-modal-title').textContent = forced ? '🔐 첫 로그인 비밀번호 변경' : '🔐 관리자 비밀번호 변경';
    $('pin-modal-desc').textContent = forced
      ? '초기 비밀번호로 로그인하셨습니다. 안전을 위해 지금 새 비밀번호로 바꿔 주세요. 바꾼 뒤에는 새 비밀번호로만 로그인됩니다.'
      : '현재 비밀번호를 확인한 뒤 새 비밀번호로 바꿉니다. 바꾼 뒤에는 새 비밀번호로만 로그인됩니다.';
    $('pin-cancel-btn').hidden = pinModalForced;
    $('pin-logout-btn').hidden = !pinModalForced;
    ['pin-current', 'pin-new', 'pin-new2'].forEach(function (id) { $(id).value = ''; });
    $('pin-err').textContent = '';
    $('pin-modal').hidden = false;
    $('pin-current').focus();
  }

  function closePinModal() {
    pinModalForced = false;
    $('pin-modal').hidden = true;
    ['pin-current', 'pin-new', 'pin-new2'].forEach(function (id) { $(id).value = ''; });
    $('pin-err').textContent = '';
  }

  $('pin-change-btn').addEventListener('click', function () { openPinModal(false); });
  $('pin-cancel-btn').addEventListener('click', function () { if (!pinModalForced) closePinModal(); });
  $('pin-logout-btn').addEventListener('click', function () { logout('로그아웃되었습니다.'); });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && !$('pin-modal').hidden && !pinModalForced) closePinModal();
  });

  $('pin-form').addEventListener('submit', async function (e) {
    e.preventDefault();
    var cur = $('pin-current').value.trim();
    var next = $('pin-new').value.trim();
    var next2 = $('pin-new2').value.trim();
    var err = $('pin-err');
    var btn = $('pin-save-btn');
    err.textContent = '';
    if (!cur) { err.textContent = '현재 비밀번호를 입력해 주세요.'; $('pin-current').focus(); return; }
    if (!/^[\x21-\x7E]{8,64}$/.test(next)) { err.textContent = '새 비밀번호는 공백 없이 영문·숫자·기호 8~64자로 입력해 주세요.'; $('pin-new').focus(); return; }
    if (next !== next2) { err.textContent = '새 비밀번호와 확인 입력이 서로 다릅니다.'; $('pin-new2').focus(); return; }
    if (next === cur) { err.textContent = '새 비밀번호는 현재 비밀번호와 달라야 합니다.'; $('pin-new').focus(); return; }
    if (btn.disabled) return;
    btn.disabled = true; btn.textContent = '변경 중…';
    try {
      // 현재 비밀번호를 헤더로도 보낸다(opts.pin) → 틀려도 로그아웃되지 않고 이 창에 안내만 뜬다
      await api('/api/admin/pin/change', { method: 'POST', body: { current_pin: cur, new_pin: next }, pin: cur });
      pin = next;
      try { sessionStorage.setItem(PIN_KEY, next); } catch (e2) { /* 저장소를 못 쓰면 이 화면에서만 유지 */ }
      closePinModal();
      toast('관리자 비밀번호를 변경했습니다. 다음부터 새 비밀번호로 로그인해 주세요.');
      loadOverview();
    } catch (ex) {
      err.textContent = ex.message || '비밀번호를 변경하지 못했습니다.';
    } finally {
      btn.disabled = false; btn.textContent = '비밀번호 변경';
    }
  });

  ['click', 'keydown', 'input'].forEach(function (ev) {
    document.addEventListener(ev, function () { lastActive = Date.now(); }, true);
  });
  setInterval(function () {
    if (pin && Date.now() - lastActive > IDLE_LIMIT_MS) logout('30분 동안 사용하지 않아 자동 로그아웃되었습니다.');
  }, 30000);

  /* ---------- 탭 ---------- */
  var LOADERS = {
    overview: loadOverview,
    players: function () { $('player-q').focus(); },
    inbox: loadInbox,
    removal: loadRemoval,
    users: loadUsers,
  };

  function switchTab(tab) {
    currentTab = tab;
    document.querySelectorAll('.tab').forEach(function (b) {
      b.setAttribute('aria-selected', String(b.getAttribute('data-tab') === tab));
    });
    Object.keys(LOADERS).forEach(function (t) { $('tab-' + t).hidden = t !== tab; });
    window.scrollTo(0, 0);
    LOADERS[tab]();
  }
  document.querySelectorAll('.tab').forEach(function (b) {
    b.addEventListener('click', function () { switchTab(b.getAttribute('data-tab')); });
  });

  function loading(node, text) { fill(node, [el('div', { class: 'empty', text: text || '불러오는 중…' })]); }
  function failed(node, err, retry) {
    if (err.status === 403) return;   // 이미 로그인 화면으로 돌아갔다
    fill(node, [el('div', { class: 'empty' }, [
      el('div', { text: err.message, style: 'color:var(--danger);font-weight:700;margin-bottom:10px;' }),
      el('button', { class: 'btn btn-ghost btn-sm', type: 'button', text: '다시 시도', on: { click: retry } }),
    ])]);
  }
  function begin(key) { loadSeq[key] = (loadSeq[key] || 0) + 1; return loadSeq[key]; }
  function stale(key, seq) { return loadSeq[key] !== seq || !pin; }

  function setBadge(id, n) {
    var b = $(id);
    b.hidden = !(n > 0);
    b.textContent = n > 99 ? '99+' : String(n || '');
  }

  async function runButton(btn, busyText, fn) {
    if (btn.disabled) return;
    var old = btn.textContent;
    btn.disabled = true; btn.textContent = busyText;
    try { await fn(); }
    catch (err) { if (err.status !== 403) toast(err.message || '처리하지 못했습니다.', true); }
    finally { btn.disabled = false; btn.textContent = old; }
  }

  function statusPill(status) {
    var cls = 's-mid';
    if (status === '접수' || status === '발급 대기') cls = 's-new';
    else if (['답변완료', '처리완료', '승인'].indexOf(status) >= 0) cls = 's-ok';
    else if (status === '반려') cls = 's-no';
    return el('span', { class: 'pill ' + cls, text: status || '-' });
  }

  function statusSelect(statuses, current) {
    var sel = el('select', { class: 'sel', 'aria-label': '상태' });
    statuses.forEach(function (s) { sel.appendChild(el('option', { value: s, text: s })); });
    if (statuses.indexOf(current) < 0 && current) sel.appendChild(el('option', { value: current, text: current }));
    sel.value = current;
    return sel;
  }

  function kv(pairs) {
    var dl = el('dl', { class: 'kv' });
    pairs.forEach(function (p) {
      if (p[1] === null || p[1] === undefined || p[1] === '') return;
      dl.appendChild(el('dt', { text: p[0] }));
      dl.appendChild(el('dd', {}, [typeof p[1] === 'string' || typeof p[1] === 'number' ? String(p[1]) : p[1]]));
    });
    return dl;
  }

  /* ---------- 1. 대시보드 개요 ---------- */
  async function loadOverview() {
    var seq = begin('overview');
    var box = $('ov-cards');
    if (!box.firstChild) loading(box);
    try {
      var d = await api('/api/admin/overview');
      if (stale('overview', seq)) return;
      var notices = [];
      if (d.must_change_pin) {
        openPinModal(true);   // 새로고침해도 초기 비밀번호를 바꿀 때까지 다시 뜬다
        notices.push(el('div', { class: 'notice danger', text: '초기 비밀번호를 사용 중입니다. 오른쪽 위 [비밀번호 변경]에서 새 비밀번호로 바꿔 주세요.' }));
      }
      if (d.pii_locked) {
        notices.push(el('div', { class: 'notice danger', text: '기본 관리자 PIN을 쓰고 있어 회원·신청·삭제요청 관리 기능이 잠겨 있습니다. Cloud Run 환경변수 HOOPSTAT_ADMIN_PIN 에 길고 무작위인 값을 설정해 주세요.' }));
      } else if (d.pin_is_default) {
        notices.push(el('div', { class: 'notice danger', text: '공개된 기본 관리자 PIN으로 동작 중입니다. 운영 서버에는 반드시 HOOPSTAT_ADMIN_PIN 을 설정해 주세요.' }));
      }
      if (!d.mail_configured) {
        notices.push(el('div', { class: 'notice', text: '메일 서버가 설정되지 않아 비밀번호 재설정 코드는 [회원] 탭에서 직접 발급해 회원의 가입 이메일로 보내야 합니다.' }));
      }
      fill($('ov-notices'), notices);
      $('ov-sub').textContent = '서비스 현황과 처리할 일을 한눈에 봅니다. (서버 기준 ' + d.server_time + ')';
      var cards = [
        ['총 경기', d.games], ['총 선수', d.players], ['총 기록(이벤트)', d.events], ['가입 회원', d.users, 'users'],
        ['미처리 대회 신청', d.pending_applications, 'inbox:applications', true],
        ['미처리 문의', d.pending_inquiries, 'inbox:inquiries', true],
        ['미처리 정정·삭제 요청', d.pending_removal_requests, 'removal', true],
        ['비밀번호 재설정 대기', d.pending_password_resets, 'users', true],
      ];
      fill(box, cards.map(function (c) {
        var isTodo = c[3] && Number(c[1]) > 0;
        var inner = [el('div', { class: 'stat-label', text: c[0] }), el('div', { class: 'stat-num', text: num(c[1]) })];
        if (!c[2]) return el('div', { class: 'stat' }, inner);
        return el('button', {
          class: 'stat link' + (isTodo ? ' todo' : ''), type: 'button', 'aria-label': c[0] + ' ' + num(c[1]) + '건 보기',
          on: { click: function () {
            var parts = c[2].split(':');
            if (parts[1]) inboxMode = parts[1];
            switchTab(parts[0]);
          } },
        }, inner);
      }));
      setBadge('badge-inbox', Number(d.pending_applications) + Number(d.pending_inquiries));
      setBadge('badge-removal', Number(d.pending_removal_requests));
      setBadge('badge-users', Number(d.pending_password_resets));
    } catch (err) {
      if (!stale('overview', seq)) failed(box, err, loadOverview);
    }
  }

  $('btn-reload').addEventListener('click', function () { runButton(this, '불러오는 중…', loadOverview); });
  $('btn-cache').addEventListener('click', function () {
    runButton(this, '갱신 중…', async function () {
      var r = await api('/api/admin/cache/refresh', { method: 'POST', body: {} });
      $('ov-action-result').textContent = r.message + (r.elapsed_ms ? ' (' + (r.elapsed_ms / 1000).toFixed(1) + '초)' : '');
      toast(r.already_running ? r.message : '라이브 캐시를 갱신했습니다.');
      loadOverview();
    });
  });
  $('btn-sync').addEventListener('click', function () {
    if (!window.confirm('경기 일정을 지금 동기화할까요? 1분 넘게 걸릴 수 있습니다.')) return;
    runButton(this, '동기화 중…', async function () {
      var r = await api('/api/admin/schedules/sync', { method: 'POST', body: {} });
      var c = r.fetched || {};
      var parts = Object.keys(c).map(function (k) { return k + ' ' + num(c[k]) + '건'; });
      if (r.upserted !== undefined) parts.push('반영 ' + num(r.upserted) + '건');
      $('ov-action-result').textContent = '일정 동기화를 마쳤습니다.' + (parts.length ? ' (' + parts.join(' · ') + ')' : '');
      toast('일정 동기화를 마쳤습니다.');
      loadOverview();
    });
  });

  /* ---------- 2. 선수 실명·등번호 ---------- */
  $('player-search-form').addEventListener('submit', function (e) { e.preventDefault(); searchPlayers(); });

  async function searchPlayers() {
    var q = $('player-q').value.trim();
    var box = $('player-results');
    if (!q) { fill(box, [el('div', { class: 'empty', text: '이름이나 팀 이름을 입력하고 검색해 주세요.' })]); return; }
    var seq = begin('players');
    loading(box, '찾는 중…');
    try {
      var d = await api('/api/admin/players?q=' + encodeURIComponent(q));
      if (stale('players', seq)) return;
      if (!d.players.length) {
        fill(box, [el('div', { class: 'empty', text: '"' + q + '" 에 맞는 선수가 없습니다. 이름 일부나 팀 이름만 넣어 다시 찾아보세요.' })]);
        return;
      }
      var tbody = el('tbody');
      d.players.forEach(function (p) { tbody.appendChild(playerRow(p)); });
      fill(box, [
        el('div', { class: 'meta', style: 'margin-bottom:8px;', text: d.players.length + '명' + (d.players.length >= 50 ? ' (최대 50명까지 표시 — 검색어를 더 구체적으로 넣어 주세요)' : '') }),
        el('div', { class: 'tbl-wrap' }, [el('table', {}, [
          el('thead', {}, [el('tr', {}, ['ID', '팀', '종별', '등번호', '실명', ''].map(function (h) { return el('th', { text: h }); }))]),
          tbody,
        ])]),
      ]);
    } catch (err) {
      if (!stale('players', seq)) failed(box, err, searchPlayers);
    }
  }

  function playerRow(p) {
    var jersey = el('input', { class: 'inp jersey', type: 'text', value: p.jersey_no, maxlength: 3, 'aria-label': '등번호' });
    var name = el('input', { class: 'inp', type: 'text', value: p.real_name, maxlength: 30, placeholder: '실명 미등록', 'aria-label': '실명' });
    var saved = { jersey: p.jersey_no, name: p.real_name };
    var btn = el('button', { class: 'btn btn-sm', type: 'button', text: '저장' });
    btn.addEventListener('click', function () {
      var newJersey = jersey.value.trim();
      var newName = name.value.trim();
      if (newJersey === saved.jersey && newName === saved.name) { toast('바뀐 내용이 없습니다.'); return; }
      if (!/^\d{1,3}$/.test(newJersey) && newJersey !== '미상' && newJersey !== '벤치') {
        toast('등번호는 숫자(0~999) 또는 미상·벤치만 입력할 수 있습니다.', true); jersey.focus(); return;
      }
      runButton(btn, '저장 중…', async function () {
        var body = { real_name: newName, is_name_public: Boolean(p.is_name_public) };
        if (p.birth_year !== null && p.birth_year !== undefined) body.birth_year = p.birth_year;
        if (newJersey !== saved.jersey) body.jersey_no = newJersey;
        await api('/api/admin/players/' + p.player_id, { method: 'POST', body: body });
        saved = { jersey: newJersey, name: newName };
        toast(p.team_name + ' #' + newJersey + ' ' + (newName || '(실명 없음)') + ' 저장했습니다.');
      });
    });
    return el('tr', {}, [
      el('td', { class: 'nowrap', text: p.player_id }),
      el('td', {}, [el('a', { href: '/?player_id=' + encodeURIComponent(p.player_id), target: '_blank', rel: 'noopener', text: p.team_name })]),
      el('td', { class: 'nowrap', text: p.category || '-' }),
      el('td', {}, [jersey]),
      el('td', {}, [name]),
      el('td', { class: 'nowrap' }, [btn]),
    ]);
  }

  /* ---------- 3. 대회 신청 · 문의 ---------- */
  var INBOX = {
    inquiries: { statuses: ['접수', '처리중', '답변완료'], extra: ['미처리'], def: '미처리' },
    applications: { statuses: ['접수', '확인', '승인', '반려'], extra: [], def: '전체' },
  };

  function syncInboxControls(resetFilter) {
    var isInq = inboxMode === 'inquiries';
    $('inbox-show-inq').className = 'btn btn-sm' + (isInq ? '' : ' btn-ghost');
    $('inbox-show-app').className = 'btn btn-sm' + (isInq ? ' btn-ghost' : '');
    $('inbox-show-inq').setAttribute('aria-pressed', String(isInq));
    $('inbox-show-app').setAttribute('aria-pressed', String(!isInq));
    var sel = $('inbox-filter');
    if (resetFilter || sel.getAttribute('data-mode') !== inboxMode) {
      var cfg = INBOX[inboxMode];
      fill(sel, ['전체'].concat(cfg.extra, cfg.statuses).map(function (s) { return el('option', { value: s, text: s }); }));
      sel.value = cfg.def;
      sel.setAttribute('data-mode', inboxMode);
    }
  }
  $('inbox-show-inq').addEventListener('click', function () { inboxMode = 'inquiries'; loadInbox(); });
  $('inbox-show-app').addEventListener('click', function () { inboxMode = 'applications'; loadInbox(); });
  $('inbox-filter').addEventListener('change', loadInbox);

  async function loadInbox() {
    syncInboxControls(false);
    var seq = begin('inbox');
    var mode = inboxMode;
    var box = $('inbox-list');
    loading(box);
    try {
      var d = await api('/api/admin/' + mode + '?status=' + encodeURIComponent($('inbox-filter').value));
      if (stale('inbox', seq)) return;
      var rows = mode === 'inquiries' ? d.inquiries : d.applications;
      if (!rows.length) {
        fill(box, [el('div', { class: 'empty', text: mode === 'inquiries' ? '해당하는 문의 게시글이 없습니다.' : '해당하는 대회 참가 신청이 없습니다.' })]);
        return;
      }
      fill(box, rows.map(mode === 'inquiries' ? inquiryCard : applicationCard));
    } catch (err) {
      if (!stale('inbox', seq)) failed(box, err, loadInbox);
    }
  }

  function inquiryCard(p) {
    var pillBox = el('span', {}, [statusPill(p.status)]);
    var reply = el('textarea', { class: 'ta', maxlength: 2000, placeholder: '운영팀 답변을 입력하세요. 저장하면 게시판에 공개됩니다.', 'aria-label': '운영팀 답변' });
    reply.value = p.admin_reply || '';
    var sel = statusSelect(INBOX.inquiries.statuses, p.admin_reply ? p.status : '답변완료');
    var btn = el('button', { class: 'btn btn-sm', type: 'button', text: '답변·상태 저장' });
    btn.addEventListener('click', function () {
      var text = reply.value.trim();
      if (sel.value === '답변완료' && !text) { toast('답변 내용을 입력하거나 상태를 접수·처리중으로 바꿔 주세요.', true); reply.focus(); return; }
      runButton(btn, '저장 중…', async function () {
        await api('/api/admin/inquiries/' + p.id + '/reply', { method: 'POST', body: { admin_reply: text, status: sel.value } });
        p.status = sel.value; p.admin_reply = text;
        fill(pillBox, [statusPill(p.status)]);
        toast('문의 #' + p.id + ' 저장했습니다.');
        loadOverviewBadges();
      });
    });
    return el('article', { class: 'panel' }, [
      el('div', { class: 'panel-head' }, [
        el('div', { class: 'panel-title', text: '[' + p.prefix + '] ' + p.title }),
        pillBox,
      ]),
      el('div', { class: 'meta', text: '#' + p.id + ' · ' + p.author_name + ' (' + (p.author_role || '회원') + ') · ' + p.created_at }),
      el('div', { class: 'body-text', text: p.content }),
      reply,
      el('div', { class: 'row' }, [sel, btn]),
    ]);
  }

  function applicationCard(a) {
    var pillBox = el('span', {}, [statusPill(a.status)]);
    var sel = statusSelect(INBOX.applications.statuses, a.status);
    var btn = el('button', { class: 'btn btn-sm', type: 'button', text: '상태 저장' });
    btn.addEventListener('click', function () {
      runButton(btn, '저장 중…', async function () {
        await api('/api/admin/applications/' + a.id + '/status', { method: 'POST', body: { status: sel.value } });
        a.status = sel.value;
        fill(pillBox, [statusPill(a.status)]);
        toast('신청 #' + a.id + ' 상태를 ' + a.status + '(으)로 바꿨습니다.');
        loadOverviewBadges();
      });
    });
    return el('article', { class: 'panel' }, [
      el('div', { class: 'panel-head' }, [
        el('div', { class: 'panel-title', text: a.team_name + (a.category ? ' · ' + a.category : '') }),
        pillBox,
      ]),
      el('div', { class: 'meta', text: '#' + a.id + ' · ' + a.created_at }),
      kv([
        ['대회', (a.notice_title || '(삭제된 공고 #' + a.notice_id + ')') + (a.event_date ? ' · ' + a.event_date : '')],
        ['담당자', a.contact_name],
        ['연락처', a.contact_phone],
        ['참가 인원', a.player_count ? a.player_count + '명' : ''],
        ['신청 회원', a.user_email],
        ['메모', a.memo],
      ]),
      el('div', { class: 'row' }, [sel, btn]),
    ]);
  }

  /* 처리 후 탭 숫자만 조용히 다시 맞춘다(실패해도 화면은 그대로 둔다). */
  async function loadOverviewBadges() {
    try {
      var d = await api('/api/admin/overview');
      setBadge('badge-inbox', Number(d.pending_applications) + Number(d.pending_inquiries));
      setBadge('badge-removal', Number(d.pending_removal_requests));
      setBadge('badge-users', Number(d.pending_password_resets));
    } catch (e) { /* 숫자 갱신 실패는 무시 */ }
  }

  /* ---------- 4. 정정·삭제 요청 ---------- */
  $('removal-filter').addEventListener('change', loadRemoval);

  async function loadRemoval() {
    var seq = begin('removal');
    var box = $('removal-list');
    loading(box);
    try {
      var d = await api('/api/admin/removal-requests?status=' + encodeURIComponent($('removal-filter').value));
      if (stale('removal', seq)) return;
      if (!d.requests.length) { fill(box, [el('div', { class: 'empty', text: '해당하는 요청이 없습니다.' })]); return; }
      fill(box, d.requests.map(function (r) { return removalCard(r, d.statuses); }));
    } catch (err) {
      if (!stale('removal', seq)) failed(box, err, loadRemoval);
    }
  }

  function removalCard(r, statuses) {
    var pillBox = el('span', {}, [statusPill(r.status)]);
    var memo = el('textarea', { class: 'ta', maxlength: 1000, placeholder: '처리 메모 (관리자만 봅니다. 예: 12/24 보호자 통화 확인 후 이름 비공개 처리)', 'aria-label': '처리 메모' });
    memo.value = r.admin_memo || '';
    var sel = statusSelect(statuses, r.status);
    var btn = el('button', { class: 'btn btn-sm', type: 'button', text: '상태·메모 저장' });
    btn.addEventListener('click', function () {
      runButton(btn, '저장 중…', async function () {
        await api('/api/admin/removal-requests/' + r.id + '/status', { method: 'POST', body: { status: sel.value, admin_memo: memo.value.trim() } });
        r.status = sel.value;
        fill(pillBox, [statusPill(r.status)]);
        toast('요청 #' + r.id + ' 상태를 ' + r.status + '(으)로 저장했습니다.');
        loadOverviewBadges();
      });
    });
    var target = [r.target_player, r.target_team].filter(Boolean).join(' · ');
    var searchBtn = el('button', { class: 'btn btn-ghost btn-sm', type: 'button', text: '이 선수 찾기' });
    searchBtn.addEventListener('click', function () {
      $('player-q').value = [r.target_team, r.target_player].filter(Boolean).join(' ').replace(/[#()]/g, ' ').replace(/\d+/g, ' ').trim() || target;
      switchTab('players');
      searchPlayers();
    });
    var safeUrl = /^https?:\/\//i.test(r.target_url || '') ? r.target_url : '';
    return el('article', { class: 'panel' }, [
      el('div', { class: 'panel-head' }, [
        el('div', { class: 'panel-title', text: '[' + r.request_type + '] ' + (target || '(대상 미기재)') }),
        pillBox,
      ]),
      el('div', { class: 'meta', text: '#' + r.id + ' · 접수 ' + r.created_at + (r.updated_at && r.updated_at !== r.created_at ? ' · 수정 ' + r.updated_at : '') }),
      kv([
        ['요청자', r.requester_type + (r.requester_name ? ' · ' + r.requester_name : '')],
        ['연락처', r.contact],
        ['대상 선수', r.target_player],
        ['대상 팀', r.target_team],
        ['화면 주소', safeUrl ? el('a', { href: safeUrl, target: '_blank', rel: 'noopener noreferrer', text: safeUrl }) : r.target_url],
      ]),
      el('div', { class: 'body-text', text: r.reason }),
      memo,
      el('div', { class: 'row' }, [sel, btn, searchBtn]),
    ]);
  }

  /* ---------- 5. 회원 · 비밀번호 재설정 ---------- */
  $('user-search-form').addEventListener('submit', function (e) { e.preventDefault(); loadUserList(); });

  function loadUsers() { loadResets(); loadUserList(); }

  async function loadUserList() {
    var seq = begin('users');
    var box = $('user-list');
    loading(box);
    try {
      var q = $('user-q').value.trim();
      var d = await api('/api/admin/users' + (q ? '?q=' + encodeURIComponent(q) : ''));
      if (stale('users', seq)) return;
      $('users-sub').textContent = '전체 회원 ' + num(d.total) + '명' + (q ? ' 중 검색 결과 ' + d.users.length + '명' : ' · 최근 가입 순 ' + d.users.length + '명 표시');
      if (!d.users.length) { fill(box, [el('div', { class: 'empty', text: q ? '검색 결과가 없습니다.' : '아직 가입한 회원이 없습니다.' })]); return; }
      var tbody = el('tbody');
      d.users.forEach(function (u) {
        tbody.appendChild(el('tr', {}, [
          el('td', { class: 'nowrap', text: u.id }),
          el('td', { text: u.email }),
          el('td', { text: u.name }),
          el('td', { class: 'nowrap', text: u.role }),
          el('td', { text: u.org_name || '-' }),
          el('td', { class: 'nowrap', text: u.created_at }),
          el('td', { class: 'nowrap', text: u.terms_agreed_at ? '동의' : '기록 없음' }),
        ]));
      });
      fill(box, [el('div', { class: 'tbl-wrap' }, [el('table', {}, [
        el('thead', {}, [el('tr', {}, ['ID', '이메일', '이름', '역할', '소속', '가입일', '약관 동의'].map(function (h) { return el('th', { class: 'nowrap', text: h }); }))]),
        tbody,
      ])])]);
    } catch (err) {
      if (!stale('users', seq)) failed(box, err, loadUserList);
    }
  }

  async function loadResets() {
    var seq = begin('resets');
    var box = $('reset-section');
    try {
      var d = await api('/api/admin/password-resets');
      if (stale('resets', seq)) return;
      if (!d.requests.length) { clear(box); return; }
      var nodes = [
        el('h3', { style: 'margin-top:0;', text: '비밀번호 재설정 요청 ' + d.requests.length + '건' }),
        el('div', { class: 'notice', text: '코드는 반드시 회원이 가입할 때 쓴 이메일 주소로만 보내 주세요. 전화·메신저로 요청한 사람에게 코드를 불러 주면 다른 사람이 계정을 가져갈 수 있습니다.' }),
      ];
      d.requests.forEach(function (r) { nodes.push(resetCard(r)); });
      nodes.push(el('h3', { text: '회원 목록' }));
      fill(box, nodes);
    } catch (err) {
      if (stale('resets', seq) || err.status === 403) return;
      fill(box, [el('div', { class: 'notice danger', text: '비밀번호 재설정 요청을 불러오지 못했습니다: ' + err.message })]);
    }
  }

  function resetCard(r) {
    var out = el('div');
    var children = [
      el('div', { class: 'panel-head' }, [
        el('div', { class: 'panel-title', text: r.email + (r.name ? ' (' + r.name + ')' : '') }),
        statusPill(r.state),
      ]),
      el('div', { class: 'meta', text: '#' + r.id + ' · 요청 ' + r.created_at + ' · 남은 시간 ' + r.expires_in_min + '분 · 코드 입력 ' + r.attempts + '회' }),
    ];
    if (r.issued_by !== 'mail') {
      var btn = el('button', { class: 'btn btn-sm', type: 'button', text: r.issued_by === 'admin' ? '코드 다시 발급' : '코드 발급' });
      btn.addEventListener('click', function () {
        if (!window.confirm(r.email + ' 회원의 재설정 코드를 발급할까요?\n코드는 이 화면에 한 번만 표시됩니다.')) return;
        runButton(btn, '발급 중…', async function () {
          var d = await api('/api/admin/password-resets/' + r.id + '/issue', { method: 'POST', body: {} });
          var mailBody = '안녕하세요, HoopStat 입니다.\n\n비밀번호 재설정 코드: ' + d.code + '\n\n' + location.origin +
            '/login 의 "비밀번호 찾기"에서 ' + d.expires_in_min + '분 안에 입력해 주세요.\n본인이 요청하지 않았다면 이 메일을 무시해 주세요.';
          var mailto = 'mailto:' + encodeURIComponent(d.email) + '?subject=' + encodeURIComponent('[HoopStat] 비밀번호 재설정 코드') + '&body=' + encodeURIComponent(mailBody);
          var copyBtn = el('button', { class: 'btn btn-ghost btn-sm', type: 'button', text: '코드 복사' });
          copyBtn.addEventListener('click', async function () {
            try { await navigator.clipboard.writeText(d.code); toast('코드를 복사했습니다.'); }
            catch (e) { toast('복사하지 못했습니다. 코드를 직접 선택해 복사해 주세요.', true); }
          });
          fill(out, [el('div', { class: 'codebox' }, [
            el('div', { class: 'meta', text: d.email + ' 에게 보낼 코드 (' + d.expires_in_min + '분 동안 유효)' }),
            el('div', { class: 'code', text: d.code }),
            el('div', { class: 'row' }, [el('a', { class: 'btn btn-sm', href: mailto, text: '가입 이메일로 메일 쓰기' }), copyBtn]),
            el('div', { class: 'meta', style: 'margin-top:8px;', text: d.message }),
          ])]);
          loadOverviewBadges();
        });
      });
      children.push(el('div', { class: 'row' }, [btn]));
    }
    children.push(out);
    return el('article', { class: 'panel' }, children);
  }

  /* ---------- 시작 ---------- */
  (function init() {
    var saved = null;
    try { saved = sessionStorage.getItem(PIN_KEY); } catch (e) { saved = null; }
    if (saved) { pin = saved; showApp(); }
    else { $('pin-input').focus(); }
  })();
})();
