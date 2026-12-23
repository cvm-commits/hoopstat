/* HoopStat 정보 정정·비공개·삭제 요청 폼 (/request-removal) — 인라인 스크립트 없이 동작(CSP: script-src 'self') */
(function () {
  'use strict';

  var busy = false;
  function $(id) { return document.getElementById(id); }

  function showMsg(text, kind) {
    var el = $('rr-msg');
    if (!text) { el.hidden = true; el.textContent = ''; return; }
    el.className = 'msg msg-' + (kind || 'err');
    el.textContent = text;
    el.hidden = false;
    el.scrollIntoView({ block: 'nearest' });
  }

  function fail(id, text) {
    showMsg(text);
    $(id).focus();
    return false;
  }

  /* 선수 화면에서 넘어온 경우(/request-removal?player=…&team=…&url=…) 칸을 미리 채운다. */
  function prefill() {
    var p = new URLSearchParams(location.search);
    [['player', 'rr-player', 60], ['team', 'rr-team', 80], ['url', 'rr-url', 300]].forEach(function (m) {
      var v = (p.get(m[0]) || '').trim();
      if (v) $(m[1]).value = v.slice(0, m[2]);
    });
  }

  $('rr-form').addEventListener('submit', async function (e) {
    e.preventDefault();
    if (busy) return;
    var body = {
      requester_type: $('rr-who').value,
      request_type: $('rr-type').value,
      requester_name: $('rr-name').value.trim(),
      contact: $('rr-contact').value.trim(),
      target_player: $('rr-player').value.trim(),
      target_team: $('rr-team').value.trim(),
      target_url: $('rr-url').value.trim(),
      reason: $('rr-reason').value.trim(),
      consent: $('rr-agree').checked,
      website: $('rr-website').value,
    };
    if (!body.requester_type) return fail('rr-who', '요청자 유형을 선택해 주세요.');
    if (body.contact.length < 7) return fail('rr-contact', '처리 결과를 받을 연락처(전화번호 또는 이메일)를 정확히 입력해 주세요.');
    if (!body.target_player && !body.target_team) return fail('rr-player', '대상 선수 이름 또는 소속 팀을 입력해 주세요.');
    if (body.reason.length < 5) return fail('rr-reason', '요청 사유와 내용을 5자 이상 입력해 주세요.');
    if (!body.consent) {
      $('rr-agree').closest('.agree').classList.add('invalid');
      return fail('rr-agree', '개인정보 수집·이용에 동의해야 요청을 접수할 수 있습니다.');
    }

    var btn = this.querySelector('button[type=submit]');
    busy = true; btn.disabled = true; btn.textContent = '보내는 중…';
    try {
      var res;
      try {
        res = await fetch('/api/removal-requests', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-HS-Client': 'web-v4' },
          body: JSON.stringify(body),
          cache: 'no-store',
        });
      } catch (netErr) {
        throw new Error('서버에 연결하지 못했습니다. 인터넷 연결을 확인한 뒤 다시 시도해 주세요. (입력한 내용은 그대로 남아 있습니다.)');
      }
      var data = await res.json().catch(function () { return {}; });
      if (!res.ok) {
        throw new Error(typeof data.detail === 'string' && data.detail ? data.detail : '요청을 접수하지 못했습니다. 잠시 후 다시 시도해 주세요.');
      }
      showMsg('');
      $('rr-done-text').textContent = (data.message || '요청이 접수되었습니다.') + (data.id ? ' (접수 번호 ' + data.id + ')' : '');
      $('rr-form').hidden = true;
      $('rr-done').hidden = false;
      $('rr-done').scrollIntoView({ block: 'start' });
    } catch (err) {
      showMsg(err.message);
    } finally {
      busy = false; btn.disabled = false; btn.textContent = '요청 보내기';
    }
  });

  $('rr-agree').addEventListener('change', function () {
    if (this.checked) this.closest('.agree').classList.remove('invalid');
  });

  $('rr-again').addEventListener('click', function () {
    ['rr-player', 'rr-team', 'rr-url', 'rr-reason'].forEach(function (id) { $(id).value = ''; });
    $('rr-agree').checked = false;
    $('rr-done').hidden = true;
    $('rr-form').hidden = false;
    $('rr-player').focus();
  });

  prefill();
})();
