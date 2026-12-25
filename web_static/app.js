/* HoopStat Production Web App JS */
/* C6·C7: "오늘"과 현재 시즌 연도는 브라우저 시간대·UTC가 아니라 한국시간(KST, UTC+9) 기준으로 계산한다.
   kstNow()가 돌려주는 Date는 9시간을 더한 값이므로 반드시 getUTC*()·toISOString()으로 읽는다. */
function kstNow() { return new Date(Date.now() + 9 * 3600 * 1000); }
function kstTodayIso() { return kstNow().toISOString().slice(0, 10); }
function kstYear() { return kstNow().getUTCFullYear(); }
function kstMonth() { return kstNow().getUTCMonth() + 1; }
function isSeasonPeriod(v) { return /^20\d\d$/.test(String(v || '')); }
function periodLabel(v) {
  if (isSeasonPeriod(v)) return `${v} 시즌`;
  return { '30d': '최근 30일', 'all': '역대 전체' }[v] || String(v || '');
}
/* C8: 누락·null·NaN 스탯은 0(또는 지정 기본값)으로 표시한다. */
function nz(v, d = 0) {
  if (v === null || v === undefined || v === '') return d;
  const n = Number(v);
  return Number.isFinite(n) ? n : d;
}

const STATE = {
  view: 'games',
  prevView: 'games',
  rankSub: 'players',
  _navSeq: 0,
  _gameReqNo: 0,          // 경기 상세 요청 번호(늦게 도착한 응답을 버리는 데 쓴다 → reloadCurrentGame)
  selectedDate: null,
  gameFormat: '전체',
  gameYear: '전체',
  rankPeriod: 'current',          // W1: 기본은 '현재 시즌'(서버가 새해 초에는 직전 시즌으로 넘겨 준다)
  rankSeasonShown: '',            // 'current' 요청에 서버가 실제로 보여 준 시즌(칩 강조·안내 문구용)
  sideSeasonShown: '',
  allTimePlayers: [],
  calYear: kstYear(),
  calMonth: kstMonth(),
  datesMap: {},
  currentGameId: null,
  currentTeam: null,
  teamPrevView: 'games',
  gameFromTeam: false,
  currentPlayerData: null,
  playerStatFilter: '전체',
  adminPin: null,
  allRankedPlayers: [],
  leafletMap: null,
  leafletLayer: null,
  reelClips: [],
  reelIdx: 0,
  drawColor: '#E8501A',
  isDrawing: false,
};

const TEAM_TYPE_LABELS = {
  '학교운동부': '학교 농구부',
  '전문클럽': '전문 클럽',
  '유소년클럽': '유소년 클럽',
  '학교스포츠클럽': '학교스포츠클럽',
  '동호회': '동호회',
};
const TEAM_TYPE_COLORS = {
  '학교운동부': '#C83226',
  '전문클럽': '#6D28D9',
  '유소년클럽': '#1D4ED8',
  '학교스포츠클럽': '#D97706',
  '동호회': '#047857',
};
const STAT_FILTER_MAP = {
  '전체': null,
  '득점': ['1점', '2점', '3점', '자유투'],
  '야투': ['1점', '2점', '2점실패', '3점', '3점실패'],
  '2점': ['2점', '2점실패'],
  '3점': ['3점', '3점실패'],
  '자유투': ['자유투', '자유투실패'],
  '리바운드': ['리바운드', '공격리바운드', '수비리바운드'],
  '어시스트': ['어시스트'],
  '스틸': ['스틸'],
  '블록': ['블록'],
  '턴오버': ['턴오버'],
  '파울': ['파울', '파울유도'],
};

function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, m => ({ '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;' }[m]));
}
function fmtMmss(sec) {
  const s = Math.max(0, parseInt(sec || 0, 10));
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
}
function toast(msg) {
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.classList.add('show');
  clearTimeout(window._toastT);
  window._toastT = setTimeout(() => el.classList.remove('show'), 2800);
}
function catTagClass(cat) {
  const c = String(cat || '');
  if (c.includes('3x3')) return 'tag tag-amber';
  if (c.includes('고등') || c.includes('중등')) return 'tag tag-purple';
  if (c.includes('대학') || c.includes('초등')) return 'tag tag-accent';
  if (c.includes('동호회')) return 'tag tag-green';
  return 'tag tag-blue';
}
function proBadgeHtml(p) {
  if (!p || !p.pro_badge) return '';
  return ` <span style="display:inline-block;padding:2px 6px;border-radius:4px;background:#14181F;color:#FBBF24;font-size:10.5px;font-weight:800;vertical-align:middle;margin-left:4px;">${esc(p.pro_badge)}</span>`;
}

async function loadSideScorers(period, btn) {
  document.querySelectorAll('#side-period-btns .chip').forEach(b => b.classList.remove('accent-active'));
  if (btn) btn.classList.add('accent-active');
  const isCurrent = period === 'current';
  document.getElementById('side-period-tag').textContent = periodLabel(isCurrent ? (STATE.sideSeasonShown || String(kstYear())) : period);
  const minG = period === '30d' ? 2 : 5;
  const data = await apiGet(`/api/rankings/players?rank_mode=%ED%8F%89%EA%B7%A0&sort_by=%EB%93%9D%EC%A0%90%EC%88%9C&period=${encodeURIComponent(period)}&min_games=${minG}`);
  if (isCurrent && data.period) {
    // W1: '현재 시즌'은 서버가 정한 실제 집계 시즌(새해 초에는 직전 시즌)을 라벨에 쓴다
    STATE.sideSeasonShown = String(data.period);
    document.getElementById('side-period-tag').textContent = periodLabel(STATE.sideSeasonShown);
    if (btn) btn.textContent = periodLabel(STATE.sideSeasonShown);
  }
  const top = (data.players || []).slice(0, 8);
  document.getElementById('side-top-scorers').innerHTML = top.map((p, idx) => `
    <div class="leader-item" onclick="openPlayerDetail(${p.player_id})">
      <div class="l-rank ${idx < 3 ? 'top' : ''}">${idx + 1}</div>
      <div class="l-info">
        <strong>#${esc(p.jersey_no)} ${esc(p.name_display)}${proBadgeHtml(p)}</strong>
        <span>${esc(p.team_name)} · ${esc(p.category)}</span>
      </div>
      <div class="l-stat"><strong>${p.ppg}</strong><span>PPG</span></div>
    </div>`).join('') || '<div class="sec-sub" style="padding:12px;">해당 기간 기록이 없습니다.</div>';
}

function setRankPeriod(period, btn) {
  STATE.rankPeriod = period;
  document.querySelectorAll('#rp-period-tabs .chip').forEach(b => b.classList.remove('accent-active'));
  if (btn) btn.classList.add('accent-active');
  loadPlayerRankings();
}

async function openProCompare(targetPid, opts = {}) {
  switchView('rankings', { silent: true });
  STATE.rankSub = 'radar';
  if (!opts.fromPop) navPush({ view: 'rankings', rankSub: 'radar' });
  document.querySelectorAll('.mobile-nav button, .nav-btn').forEach(b => b.classList.remove('active'));
  document.querySelectorAll('[data-view="compare"]').forEach(b => b.classList.add('active'));
  const radarBtn = Array.from(document.querySelectorAll('#rank-subtabs .subtab-btn')).find(b => b.textContent.includes('레이더'));
  if (radarBtn) {
    document.querySelectorAll('#rank-subtabs .subtab-btn').forEach(b => b.classList.remove('active'));
    radarBtn.classList.add('active');
    radarBtn.scrollIntoView({ behavior: 'smooth', inline: 'center', block: 'nearest' });
    document.querySelectorAll('.rsub-pane').forEach(p => p.style.display = 'none');
    document.getElementById('rsub-radar').style.display = 'block';
  }
  // D1·D2: 지정한 선수(targetPid)를 직접 비교함에 올리고, 메뉴로만 들어온 경우에는 기존 비교함을 그대로 둔다.
  await initRadarCompare({ targetPid: targetPid || null, proPreset: true });
  updateFloatingCompareBar();
}

function compareCurrentPlayerWithPro() {
  const pid = STATE.currentPlayerData?.player?.player_id;
  if (!pid) { toast('비교할 선수를 먼저 선택해 주세요.'); return; }
  openProCompare(pid);
}

async function presetProMatchup() {
  await initRadarCompare({ proPreset: true });
  toast('프로 선배 목록이 준비되었습니다! 원하는 프로 선수를 클릭해 비교해 보세요.');
}

async function loadProRosterPanel() {
  const wrap = document.getElementById('pro-roster-panel');
  if (!wrap) return;
  if (!STATE.proPlayers) {
    wrap.innerHTML = '<div style="font-size:12px; color:#94A3B8;">프로 선배 목록 불러오는 중...</div>';
    try {
      const d = await apiGet('/api/pro-players');
      STATE.proPlayers = d.players || [];
    } catch {
      STATE.proPlayers = [];
    }
  }
  const pickedIds = new Set((STATE.radarPicked || []).map(p => String(p.player_id)));
  if (!STATE.proPlayers.length) {
    wrap.innerHTML = '<div style="font-size:12px; color:#94A3B8;">등록된 프로 선배 기록이 없습니다.</div>';
    return;
  }
  wrap.innerHTML = STATE.proPlayers.map(p => {
    const active = pickedIds.has(String(p.player_id));
    const badgeColor = p.league === 'WKBL' ? '#F472B6' : '#FF8A65';
    return `<button type="button" onclick="pickProForRadar(${p.player_id})"
      style="text-align:left; padding:10px 12px; border-radius:10px; cursor:pointer; transition:all .15s;
             border:1px solid ${active ? '#E8501A' : '#334155'};
             background:${active ? 'rgba(232,80,26,0.22)' : 'rgba(255,255,255,0.05)'}; color:#fff;">
      <div style="display:flex; justify-content:space-between; align-items:center; gap:6px; margin-bottom:4px;">
        <span style="font-size:10.5px; font-weight:800; color:${badgeColor};">${esc(p.pro_badge)}</span>
        ${active ? '<span style="font-size:10px; font-weight:800; color:#FDE68A;">✓ 비교중</span>' : '<span style="font-size:10px; color:#94A3B8;">+ 비교</span>'}
      </div>
      <div style="font-size:14px; font-weight:900;">${esc(p.name_display)} <span style="font-size:11.5px; font-weight:600; color:#CBD5E1;">(${esc(p.team_name)})</span></div>
      <div style="font-size:11.5px; color:#94A3B8; margin-top:3px;">${p.games_played}경기 · 평균 <strong style="color:#fff;">${p.ppg ?? p.avg_points ?? 0}점</strong> · 리바 ${p.rpg ?? p.avg_rebounds ?? 0} · 어시 ${p.apg ?? p.avg_assists ?? 0}</div>
    </button>`;
  }).join('');
}

function pickProForRadar(pid) {
  const pro = (STATE.proPlayers || []).find(p => String(p.player_id) === String(pid));
  if (!pro) return;
  STATE.radarPicked = STATE.radarPicked || [];
  const exists = STATE.radarPicked.findIndex(p => String(p.player_id) === String(pid));
  if (exists >= 0) {
    STATE.radarPicked.splice(exists, 1);
  } else {
    if (STATE.radarPicked.length >= 4) STATE.radarPicked.shift();
    STATE.radarPicked.unshift(normalizeComparePlayer(pro));
  }
  renderRadarChips();
  drawRadar();
  loadProRosterPanel();
  toast(`${pro.name_display} (${pro.pro_badge}) 레이더 비교 반영!`);
}

/* 요청 헤더 구성.
   - 관리자 PIN은 URL 쿼리(서버·CDN 로그에 남음)가 아니라 X-Admin-Pin 헤더로만 보낸다.
   - 공개 GET에는 토큰/PIN을 붙이지 않아 CDN 캐시를 그대로 쓴다. (/api/admin/ GET과 쓰기 요청에만 첨부) */
function hsHeaders(url, opts = {}) {
  const h = { 'X-HS-Client': 'web-v4' };
  if (opts.json) h['Content-Type'] = 'application/json';
  const isAdminUrl = String(url).startsWith('/api/admin/');
  if (STATE.adminPin && (isAdminUrl || opts.write)) h['X-Admin-Pin'] = STATE.adminPin;
  if (opts.write && !isAdminUrl) {
    const tok = localStorage.getItem('hs_auth_token');
    if (tok) h['X-HS-Token'] = tok;
  }
  return h;
}
/* 로그인이 필요한 쓰기 기능: 401이면 안내 후 로그인 창을 연다. */
function hsHandleAuthRequired(detail) {
  toast(detail || '로그인이 필요한 기능입니다. 로그인 후 다시 시도해 주세요.');
  if (typeof openAuthModal === 'function') openAuthModal();
}
function hsCanWrite() {
  return Boolean(STATE.adminPin || (STATE.user && localStorage.getItem('hs_auth_token')));
}
/* W1: 실패한 응답은 status·안내 문구를 가진 오류로 던진다(화면에 JSON 원문이 그대로 나오지 않게).
   - 서버가 준 detail 문자열이 있으면 그것을, 없으면 상태 코드별 고정 문구를 쓴다.
   - 429(요청 과다)는 2초 뒤 한 번만 자동으로 다시 시도한다.
   - 연결 자체가 실패하면 status 0 + network=true. */
function hsApiError(status, detail) {
  const fallback = status === 404 ? '찾을 수 없는 정보입니다.'
    : status === 429 ? '요청이 많습니다. 잠시 후 다시 시도해 주세요.'
    : status >= 500 ? '서버가 잠시 응답하지 않습니다. 잠시 후 다시 시도해 주세요.'
    : '요청을 처리하지 못했습니다.';
  const err = new Error((typeof detail === 'string' && detail.trim()) ? detail.trim().slice(0, 200) : fallback);
  err.status = status;
  err.hsApi = true;
  return err;
}
async function apiGet(url, retried) {
  let r;
  try {
    r = await fetch(url, { headers: hsHeaders(url) });
  } catch (_) {
    const err = new Error(navigator.onLine === false
      ? '인터넷 연결을 확인한 뒤 다시 시도해 주세요.'
      : '서버에 연결하지 못했습니다. 잠시 후 다시 시도해 주세요.');
    err.status = 0;
    err.network = true;
    err.hsApi = true;
    throw err;
  }
  if (r.status === 429 && retried !== true) {
    await new Promise(resolve => setTimeout(resolve, 2000));
    return apiGet(url, true);
  }
  if (!r.ok) {
    let detail = '';
    try {
      const body = await r.json();
      if (body && typeof body.detail === 'string') detail = body.detail;
    } catch (_) { /* JSON 이 아닌 오류 응답 → 고정 문구 */ }
    throw hsApiError(r.status, detail);
  }
  return hsNormalizeApi(await r.json());
}
/* 화면 어디에서도 잡지 않은 조회 실패(탭 전환·필터 변경 등)는 조용히 멈추지 않게 토스트로 한 번 알린다(5초에 1번). */
let _hsLastApiToast = 0;
window.addEventListener('unhandledrejection', (e) => {
  const err = e && e.reason;
  if (!err || !err.hsApi) return;
  e.preventDefault();
  const now = Date.now();
  if (now - _hsLastApiToast < 5000) return;
  _hsLastApiToast = now;
  toast(err.message || '기록을 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.');
});

/* W1: 영상 링크는 서버가 준 주소를 그대로 href 에 넣지 않는다.
   영상 ID가 유튜브 형식(11자)일 때만 주소를 직접 조립하고, 아니면 빈 문자열(= 링크를 그리지 않는다). */
const HS_YT_ID_RE = /^[0-9A-Za-z_-]{11}$/;
function hsYtWatchUrl(ytId, startSec) {
  const id = String(ytId || '');
  if (!HS_YT_ID_RE.test(id)) return '';
  const st = parseInt(startSec || 0, 10);
  return `https://www.youtube.com/watch?v=${id}${st > 0 ? `&t=${st}s` : ''}`;
}

/* ==================== fp7: (중복백넘버) 표시 규칙 + 선수 요약 기억 ====================
   같은 팀·같은 종별·같은 등번호인데 실명이 다른 선수는 DB에 jersey_no 가 "12 (중복백넘버)" 로 저장된다.
   서버가 jersey_no="12", name_display="홍길동 (중복백넘버)" 로 정리해 내려주지만, 정리되지 않은 값이 와도
   화면이 항상 "#12 홍길동 (중복백넘버)" 로 그려지도록 모든 API 응답을 여기서 한 번 더 정리한다.
   같은 순회에서 선수 요약(이름·등번호·팀·종별·평균 득점)을 기억해 두었다가 선수 상세의 즉시 헤더에 쓴다. */
const HS_DUP_JERSEY_MARK = '(중복백넘버)';
const HS_DUP_JERSEY_RE = /\s*\(중복백넘버\d*\)/g;
const HS_PLAYER_BRIEF = new Map();   // player_id → { name_display, jersey_no, team_name, category, ppg }
const HS_PLAYER_BRIEF_MAX = 4000;
function hsSplitDupJersey(v) {
  const raw = String(v ?? '');
  if (raw.indexOf('(중복백넘버') < 0) return { no: raw, dup: false };
  return { no: raw.replace(HS_DUP_JERSEY_RE, '').trim(), dup: true };
}
function hsWithDupMark(text) {
  const plain = String(text ?? '').replace(HS_DUP_JERSEY_RE, '').trim();
  return `${plain} ${HS_DUP_JERSEY_MARK}`;
}
function hsRememberPlayerBrief(o) {
  const pid = Number(o.player_id);
  if (!pid) return;
  if (HS_PLAYER_BRIEF.size >= HS_PLAYER_BRIEF_MAX && !HS_PLAYER_BRIEF.has(pid)) {
    HS_PLAYER_BRIEF.delete(HS_PLAYER_BRIEF.keys().next().value);   // 가장 먼저 들어온 항목부터 버린다
  }
  const prev = HS_PLAYER_BRIEF.get(pid) || {};
  HS_PLAYER_BRIEF.set(pid, {
    name_display: o.name_display,
    jersey_no: o.jersey_no ?? prev.jersey_no ?? '',
    team_name: o.team_name ?? prev.team_name ?? '',
    category: o.category ?? prev.category ?? '',
    ppg: o.ppg ?? prev.ppg ?? null,
  });
}
function hsNormalizeApi(node) {
  if (Array.isArray(node)) {
    for (let i = 0; i < node.length; i++) { const v = node[i]; if (v && typeof v === 'object') hsNormalizeApi(v); }
    return node;
  }
  if (!node || typeof node !== 'object') return node;
  if (typeof node.jersey_no === 'string' && node.jersey_no.indexOf('(중복백넘버') >= 0) {
    node.jersey_no = hsSplitDupJersey(node.jersey_no).no;
    node.jersey_dup = true;
    if (typeof node.name_display === 'string') {
      if (node.name_plain == null) node.name_plain = node.name_display.replace(HS_DUP_JERSEY_RE, '').trim();
      node.name_display = hsWithDupMark(node.name_display);
    }
    if (typeof node.player_label === 'string') node.player_label = hsWithDupMark(node.player_label);
  }
  if (node.player_id != null && typeof node.name_display === 'string' && typeof node.team_name === 'string') hsRememberPlayerBrief(node);
  for (const k in node) { const v = node[k]; if (v && typeof v === 'object') hsNormalizeApi(v); }
  return node;
}

/* ==================== fp7: 선수 상세 0.1초 — 클라이언트 메모리 캐시(2분) + 중복 요청 방지 + 누르는 순간 미리 받기 ==================== */
const PLAYER_CACHE_TTL_MS = 120000;
const PLAYER_CACHE_MAX = 40;
const HS_PLAYER_CACHE = new Map();      // 요청 URL → { t, data }
const HS_PLAYER_INFLIGHT = new Map();   // 요청 URL → Promise (연타·prefetch 와 실제 클릭이 같은 요청 1건을 공유)
let HS_PLAYER_FRESH_UNTIL = 0;          // 글을 쓴 직후 2분은 서버·CDN 캐시를 건너뛰고 새로 받는다
const HS_PREFETCH_LOG = [];             // 최근 prefetch 시각(호출 제한 보호)
function playerDetailUrl(pid, gameId) {
  return `/api/players/${Number(pid)}?lite=1${gameId ? `&game_id=${Number(gameId)}` : ''}`;
}
function playerCachePeek(url) {
  const hit = HS_PLAYER_CACHE.get(url);
  if (!hit) return null;
  if (Date.now() - hit.t >= PLAYER_CACHE_TTL_MS) { HS_PLAYER_CACHE.delete(url); return null; }
  HS_PLAYER_CACHE.delete(url); HS_PLAYER_CACHE.set(url, hit);   // 최근 사용 표시(LRU)
  return hit.data;
}
function playerCachePut(url, data) {
  HS_PLAYER_CACHE.delete(url);
  HS_PLAYER_CACHE.set(url, { t: Date.now(), data });
  while (HS_PLAYER_CACHE.size > PLAYER_CACHE_MAX) HS_PLAYER_CACHE.delete(HS_PLAYER_CACHE.keys().next().value);
}
function invalidatePlayerCache(pid) {
  /* pid 가 없으면 전부, 있으면 그 선수의 모든 URL 변형(경기 필터 포함)을 지운다. 진행 중이던 요청 결과도 저장되지 않게 한다. */
  const prefix = pid ? `/api/players/${Number(pid)}?` : '/api/players/';
  for (const k of [...HS_PLAYER_CACHE.keys()]) if (k.startsWith(prefix)) HS_PLAYER_CACHE.delete(k);
  for (const k of [...HS_PLAYER_INFLIGHT.keys()]) if (k.startsWith(prefix)) HS_PLAYER_INFLIGHT.delete(k);
}
function fetchPlayerDetail(pid, gameId = null, opts = {}) {
  const url = playerDetailUrl(pid, gameId);
  const fresh = Boolean(opts.fresh) || Date.now() < HS_PLAYER_FRESH_UNTIL;
  if (!fresh) {
    const cached = playerCachePeek(url);
    if (cached) return Promise.resolve(cached);
    const pending = HS_PLAYER_INFLIGHT.get(url);
    if (pending) return pending;
  }
  const reqUrl = fresh ? `${url}&fresh=1&_=${Date.now()}` : url;
  const req = apiGet(reqUrl).then(data => {
    if (HS_PLAYER_INFLIGHT.get(url) === req) { HS_PLAYER_INFLIGHT.delete(url); playerCachePut(url, data); }
    return data;
  }, err => {
    if (HS_PLAYER_INFLIGHT.get(url) === req) HS_PLAYER_INFLIGHT.delete(url);   // 실패한 요청은 바로 지워 다음 클릭이 다시 시도한다
    throw err;
  });
  HS_PLAYER_INFLIGHT.set(url, req);
  return req;
}
function prefetchPlayer(pid, gameId = null) {
  /* 누른 선수 1명만 미리 받는다(목록 전체 prefetch 금지). 10초에 6건까지만 — 서버 호출 제한 보호. */
  if (!pid) return;
  const url = playerDetailUrl(pid, gameId);
  if (HS_PLAYER_INFLIGHT.has(url) || playerCachePeek(url)) return;
  const now = Date.now();
  while (HS_PREFETCH_LOG.length && now - HS_PREFETCH_LOG[0] > 10000) HS_PREFETCH_LOG.shift();
  if (HS_PREFETCH_LOG.length >= 6) return;
  HS_PREFETCH_LOG.push(now);
  fetchPlayerDetail(pid, gameId).catch(() => {});
}
function playerLinkTarget(node) {
  /* 클릭하면 선수 상세가 열리는 요소에서 (선수 ID, 경기 ID)를 읽는다. */
  if (!node || !node.closest) return null;
  const act = node.closest('[data-hs-act="openPlayer"], [data-hs-act="favOpenPlayer"]');
  if (act && act.dataset.pid) return { pid: parseInt(act.dataset.pid, 10) || 0, gid: null };
  const oc = node.closest('[onclick*="openPlayerDetail("]');
  if (!oc) return null;
  const m = /openPlayerDetail\((\d+)(?:\s*,\s*(\d+))?/.exec(oc.getAttribute('onclick') || '');
  return m ? { pid: parseInt(m[1], 10), gid: m[2] ? parseInt(m[2], 10) : null } : null;
}
(function hsBindPlayerPrefetch() {
  let touchTimer = null, sx = 0, sy = 0;
  const cancel = () => { if (touchTimer) { clearTimeout(touchTimer); touchTimer = null; } };
  document.addEventListener('pointerdown', (e) => {
    if (e.button > 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    const t = playerLinkTarget(e.target);
    if (!t || !t.pid) return;
    if (e.pointerType === 'touch') {
      // 터치는 스크롤 시작과 구분하려고 70ms 동안 손가락이 안 움직였을 때만 받는다
      cancel(); sx = e.clientX; sy = e.clientY;
      touchTimer = setTimeout(() => { touchTimer = null; prefetchPlayer(t.pid, t.gid); }, 70);
    } else {
      prefetchPlayer(t.pid, t.gid);
    }
  }, { passive: true });
  document.addEventListener('pointermove', (e) => {
    if (touchTimer && (Math.abs(e.clientX - sx) > 8 || Math.abs(e.clientY - sy) > 8)) cancel();
  }, { passive: true });
  document.addEventListener('pointercancel', cancel, { passive: true });
})();
/* 반코트 샷 차트용 장면: lite 응답은 events 에 has_location 이 들어 있어 all_events_for_shot 을 따로 받지 않는다. */
function shotEventsOf(data) {
  return (data && (data.all_events_for_shot || data.events)) || [];
}
async function apiPostJson(url, body) {
  const r = await fetch(url, {
    method: 'POST',
    headers: hsHeaders(url, { json: true, write: true }),
    body: JSON.stringify(body || {}),
  });
  const data = await r.json().catch(() => ({}));
  if (r.status === 401) hsHandleAuthRequired(data.detail);
  if (!r.ok) throw new Error(data.detail || '요청 실패');
  // 피드백·정정·관리자 수정 등 무엇이든 쓰기가 성공하면 이미 본 선수 캐시를 버리고, 2분 동안은 서버·CDN 캐시도 건너뛴다.
  invalidatePlayerCache();
  HS_PLAYER_FRESH_UNTIL = Date.now() + PLAYER_CACHE_TTL_MS;
  return data;
}

/* ==================== 안전한 클릭 위임 (저장형 XSS 방어) ====================
   팀명·대회명·메모 같은 사용자 데이터를 onclick="fn('...')" 문자열에 끼워 넣으면 HTML 이스케이프가
   속성 파싱 때 풀려 스크립트가 실행된다. 데이터는 data-* 속성(esc 적용)에만 싣고,
   아래 허용 목록에 등록된 동작만 dataset에서 값을 읽어 실행한다. */
const HS_ACTIONS = {
  selectDate: el => selectDate(el.dataset.date || null),
  teamGames: el => filterByTeamGames(el.dataset.team || ''),
  teamGamesQuery: el => {
    document.getElementById('g-query').value = el.dataset.team || '';
    switchView('games');
    loadGames();
  },
  teamRankCat: el => {
    document.getElementById('rt-cat').value = el.dataset.cat || '';
    loadTeamRankings(60);
  },
  switchCam: el => manualSwitchCam(el.dataset.yt || '', el.dataset.angle || '', parseInt(el.dataset.qual, 10) || 0),
  playEvent: el => {
    const evs = (STATE.currentPlayerData && STATE.currentPlayerData.events) || [];
    const ev = evs.find(x => String(x.id) === String(el.dataset.evid));
    if (ev) playEventClip(ev, true);
  },
  ytFacadePlay: () => mountYtFromFacade(),
  playerRetry: el => openPlayerDetail(parseInt(el.dataset.pid, 10), parseInt(el.dataset.gid, 10) || null, { fromPop: true }),
  eventModal: el => openEventModal(el.dataset.mode === 'feedback' ? 'feedback' : 'correction', parseInt(el.dataset.evid, 10), el.dataset.jno || ''),
  mapTeam: el => {
    const tm = (STATE.mapTableTeams || [])[parseInt(el.dataset.idx, 10)];
    if (tm) showMapTeamPanel(tm);
  },
  pickMultiGame: el => selectMultiTargetGame(parseInt(el.dataset.gid, 10), el.dataset.label || ''),
  adminAff: el => {
    const st = el.dataset.status;
    if (!['active', 'former', 'hidden'].includes(st)) return null;
    return adminChangeAffiliation(parseInt(el.dataset.pid, 10), el.dataset.team || '', st);
  },
  recruitApply: el => openRecruitApplyModal(parseInt(el.dataset.nid, 10), el.dataset.title || '', el.dataset.cat || ''),
  favPlayer: el => toggleFavPlayer(parseInt(el.dataset.pid, 10)),
  favTeam: el => toggleFavTeam(el.dataset.team || '', el.dataset.cat || ''),
  favOpenPlayer: el => openPlayerDetail(parseInt(el.dataset.pid, 10)),
  favRemovePlayer: el => toggleFavPlayer(parseInt(el.dataset.pid, 10)),
  favRemoveTeam: el => toggleFavTeam(el.dataset.team || '', ''),
  teamPage: el => openTeamProfile(el.dataset.team || '', el.dataset.cat || ''),
  teamShare: () => shareTeamPage(),
  teamBack: () => goBackFromTeam(),
  openPlayer: el => openPlayerDetail(parseInt(el.dataset.pid, 10)),
  openGame: el => openGameDetail(parseInt(el.dataset.gid, 10)),
  rankStat: el => setRankStat(el.dataset.sort || '득점순'),
  statRankGo: el => goStatRanking(el.dataset.sort || '득점순', el.dataset.cat || ''),
  homeRetry: el => retryHomeLoad(el),
  gameRetry: () => reloadCurrentGame(),
  goHome: () => goHomeFromError(),
  officialMore: () => loadOfficialRecords(true),
  mapMore: () => loadTeamsMap(true),
};
document.addEventListener('click', (e) => {
  const el = e.target && e.target.closest ? e.target.closest('[data-hs-act]') : null;
  if (!el) return;
  const name = el.dataset.hsAct;
  if (!Object.prototype.hasOwnProperty.call(HS_ACTIONS, name)) return;
  try {
    const out = HS_ACTIONS[name](el, e);
    if (out && typeof out.catch === 'function') out.catch(err => toast((err && err.message) || '요청 실패'));
  } catch (err) {
    toast((err && err.message) || '요청 실패');
  }
});

/* ==================== 브라우저 뒤로가기 (History API) ==================== */
function _navHash(st) {
  if (st.view === 'player' && st.playerId) {
    return st.playerGameId ? `#player/${st.playerId}/${st.playerGameId}` : `#player/${st.playerId}`;
  }
  if (st.view === 'games' && st.gameId) return `#game/${st.gameId}`;
  if (st.view === 'rankings') return st.rankSub && st.rankSub !== 'players' ? `#rankings/${st.rankSub}` : '#rankings';
  if (st.view && st.view !== 'games') return `#${st.view}`;
  return '#games';
}
/* D8: 직전 히스토리 상태. popstate에서 "모달만 닫힌 것인지"를 판별해 화면 전체 재로딩을 막는 데 쓴다. */
let _NAV_CUR = null;
/* Batch C: 팀 전용 페이지는 공유 가능한 주소(/?team=팀명&category=종별)를 쓴다. 다른 화면으로 넘어갈 때는 그 쿼리를 떼어 낸다. */
function teamPagePath(name, cat) {
  return `/?team=${encodeURIComponent(name)}${cat ? `&category=${encodeURIComponent(cat)}` : ''}`;
}
function _navUrl(st) {
  if (st.view === 'team' && st.teamName) return teamPagePath(st.teamName, st.teamCat || '');
  const hash = _navHash(st);
  return /[?&]team=/.test(window.location.search) ? window.location.pathname + hash : hash;
}
function _navViewKey(st) {
  if (!st) return '';
  return JSON.stringify([st.view || 'games', st.gameId || null, st.playerId || null, st.playerGameId || null, st.rankSub || 'players', st.teamName || null, st.teamCat || null]);
}
function _navKey(st) {
  return JSON.stringify([st.view || 'games', st.gameId || null, st.playerId || null, st.playerGameId || null, st.rankSub || 'players', st.modalId || null, st.teamName || null, st.teamCat || null]);
}
function navPush(partial) {
  const cur = history.state && history.state.hoopstat ? history.state : { hoopstat: true, depth: 0, view: 'games', rankSub: 'players' };
  const next = {
    hoopstat: true,
    depth: (cur.depth || 0) + 1,
    view: partial.view || 'games',
    gameId: partial.gameId ?? null,
    playerId: partial.playerId ?? null,
    playerGameId: partial.playerGameId ?? null,
    rankSub: partial.rankSub || STATE.rankSub || 'players',
    modalId: partial.modalId ?? null,
    teamName: partial.view === 'team' ? (partial.teamName || null) : null,
    teamCat: partial.view === 'team' ? (partial.teamCat || null) : null,
  };
  if (_navKey(cur) === _navKey(next)) return;
  history.pushState(next, '', _navUrl(next));
  _NAV_CUR = next;
}
function navReplace(partial) {
  const cur = history.state && history.state.hoopstat ? history.state : { hoopstat: true, depth: 0, view: 'games', rankSub: 'players' };
  const next = {
    hoopstat: true,
    depth: cur.depth || 0,
    view: partial.view || cur.view || 'games',
    gameId: partial.gameId !== undefined ? partial.gameId : (cur.gameId ?? null),
    playerId: partial.playerId !== undefined ? partial.playerId : (cur.playerId ?? null),
    playerGameId: partial.playerGameId !== undefined ? partial.playerGameId : (cur.playerGameId ?? null),
    rankSub: partial.rankSub || cur.rankSub || STATE.rankSub || 'players',
    modalId: partial.modalId !== undefined ? partial.modalId : null,
  };
  const isTeam = next.view === 'team';
  next.teamName = isTeam ? (partial.teamName !== undefined ? partial.teamName : (cur.teamName ?? null)) : null;
  next.teamCat = isTeam ? (partial.teamCat !== undefined ? partial.teamCat : (cur.teamCat ?? null)) : null;
  history.replaceState(next, '', _navUrl(next));
  _NAV_CUR = next;
}
function openModalEl(id) {
  const el = document.getElementById(id);
  if (!el) return;
  el.classList.add('open');
  const cur = history.state && history.state.hoopstat ? history.state : { view: STATE.view, gameId: STATE.currentGameId, rankSub: STATE.rankSub };
  navPush({ ...cur, modalId: id });
}
function _closeAllModalsDom() {
  document.querySelectorAll('.modal-backdrop.open, .modal.open').forEach(m => m.classList.remove('open'));
}
window.addEventListener('popstate', async (ev) => {
  const st = ev.state;
  const prev = _NAV_CUR;
  _NAV_CUR = (st && st.hoopstat) ? st : null;
  _closeAllModalsDom();
  // D8: 모달을 닫아서(닫기 버튼·바깥 클릭·뒤로가기) 같은 화면으로 돌아온 경우에는
  // 화면을 다시 그리지 않는다 → 스크롤이 맨 위로 튀거나 영상·필터가 초기화되지 않는다.
  if (prev && prev.modalId && st && st.hoopstat && !st.modalId && _navViewKey(prev) === _navViewKey(st)) {
    return;
  }
  if (!st || !st.hoopstat) {
    switchView('games', { fromPop: true });
    return;
  }
  if (st.modalId) {
    const el = document.getElementById(st.modalId);
    if (el) el.classList.add('open');
    return;
  }
  if (st.view === 'player' && st.playerId) {
    await openPlayerDetail(st.playerId, st.playerGameId || null, { fromPop: true });
    return;
  }
  if (st.view === 'games' && st.gameId) {
    await openGameDetail(st.gameId, { fromPop: true });
    return;
  }
  if (st.view === 'team') {
    if (st.teamName) await openTeamProfile(st.teamName, st.teamCat || '', { fromPop: true });
    else switchView('games', { fromPop: true });
    return;
  }
  if (st.view === 'rankings') {
    switchView('rankings', { fromPop: true });
    const sub = st.rankSub || 'players';
    const rbtn = Array.from(document.querySelectorAll('#rank-subtabs .subtab-btn')).find(b => (b.getAttribute('onclick') || '').includes(`'${sub}'`));
    if (rbtn) switchRankSub(sub, rbtn, { fromPop: true });
    return;
  }
  switchView(st.view || 'games', { fromPop: true });
});

function ensureLeafletLoaded() {
  if (window.L) return Promise.resolve();
  if (window._leafletPromise) return window._leafletPromise;
  window._leafletPromise = new Promise((resolve, reject) => {
    const css = document.createElement('link');
    css.rel = 'stylesheet';
    css.href = 'https://unpkg.com/leaflet@1.9.4/dist/leaflet.css';
    document.head.appendChild(css);
    const sc = document.createElement('script');
    sc.src = 'https://unpkg.com/leaflet@1.9.4/dist/leaflet.js';
    sc.onload = () => resolve();
    sc.onerror = reject;
    document.head.appendChild(sc);
  });
  return window._leafletPromise;
}

/* ==================== 뷰 전환 ==================== */
function switchView(name, opts = {}) {
  if (STATE.view !== 'player') STATE.prevView = STATE.view;
  // D10: 선수 화면을 떠나면 유튜브 iframe을 비워 소리가 계속 나지 않게 한다.
  if (name !== 'player') stopPlayerVideos();
  STATE.view = name;
  if (!opts.fromPop && !opts.silent) {
    STATE._navSeq++;
    navPush({ view: name, gameId: null, playerId: null, rankSub: name === 'rankings' ? STATE.rankSub : 'players' });
  }
  document.querySelectorAll('.view-section').forEach(el => el.classList.remove('active'));
  document.getElementById('view-' + name).classList.add('active');
  document.querySelectorAll('[data-view]').forEach(b => b.classList.toggle('active', b.dataset.view === name));
  const moreBtn = document.getElementById('mnav-more-btn');
  if (moreBtn) moreBtn.classList.toggle('active', ['recruit', 'board', 'upload', 'admin'].includes(name));
  const navMore = document.getElementById('nav-more-btn');      // 데스크톱 상단바 '더보기 ▾'(접힌 메뉴의 화면일 때 강조)
  if (navMore) navMore.classList.toggle('active', ['recruit', 'board', 'upload'].includes(name));
  window.scrollTo({ top: 0, behavior: 'smooth' });

  if (name === 'games') {
    document.getElementById('games-list-stage').style.display = 'block';
    document.getElementById('game-detail-stage').style.display = 'none';
  }
  if (name === 'rankings' && !opts.silent) loadPlayerRankings();
  if (name === 'board') loadBoardPosts();
  if (name === 'recruit') loadRecruitNotices();
  if (name === 'map') {
    ensureLeafletLoaded().then(() => {
      onMapTypeChange();
      setTimeout(() => { if (STATE.leafletMap) STATE.leafletMap.invalidateSize(); }, 180);
    });
  }
  if (name === 'upload') populateUploadGameSelect();
  if (name === 'admin') { loadAdminMerges('대기'); loadAdminCorrections(); }
  if (typeof updateFloatingCompareBar === 'function') updateFloatingCompareBar();
}

/* C7: 연도가 들어간 탭·라벨(시즌 탭, 연도 필터, 득점 리더 기간)을 KST 올해 기준으로 다시 그린다.
   2026년 12월에는 2026·2025·2024, 2027년 1월 1일 0시(KST)부터는 2027·2026·2025가 자동으로 나온다. */
function renderSeasonControls() {
  const y = kstYear();
  const years = [y, y - 1, y - 2];
  const cur = String(y);
  const yearTabs = document.getElementById('game-year-tabs');
  if (yearTabs) {
    const sel = STATE.gameYear || '전체';
    yearTabs.innerHTML =
      `<button class="chip ${sel === '전체' ? 'accent-active' : ''}" style="padding:4px 10px; font-size:12px;" onclick="setGameYear('전체', this)">전체 연도</button>` +
      years.map(v => `<button class="chip ${sel === String(v) ? 'accent-active' : ''}" style="padding:4px 10px; font-size:12px;" onclick="setGameYear('${v}', this)">${v}</button>`).join('');
  }
  const sideBtns = document.getElementById('side-period-btns');
  // W1: 첫 칩은 연도 고정이 아니라 '현재 시즌'을 요청한다. 라벨은 서버가 실제로 집계한 시즌(새해 초에는 직전 시즌).
  const sideSeason = STATE.sideSeasonShown || cur;
  if (sideBtns) {
    sideBtns.innerHTML = [['current', `${sideSeason} 시즌`], ['30d', '최근 30일'], ['all', '역대 전체']]
      .map(([v, lbl], i) => `<button class="chip ${i === 0 ? 'accent-active' : ''}" style="flex:1; padding:4px 6px; font-size:11.5px;" onclick="loadSideScorers('${v}', this)">${lbl}</button>`).join('');
  }
  const sideTag = document.getElementById('side-period-tag');
  if (sideTag) sideTag.textContent = `${sideSeason} 시즌`;
  renderRankPeriodChips();
  const calTitle = document.getElementById('cal-month-title');
  if (calTitle) calTitle.textContent = `${STATE.calYear}년 ${STATE.calMonth}월`;
}
/* 선수 순위 기간 칩. 기본('current')일 때는 서버가 실제로 보여 준 시즌(응답 전에는 올해)을 강조한다. */
function renderRankPeriodChips() {
  const rpChips = document.getElementById('rp-period-chips');
  if (!rpChips) return;
  const y = kstYear();
  const rp = (!STATE.rankPeriod || STATE.rankPeriod === 'current') ? (STATE.rankSeasonShown || String(y)) : STATE.rankPeriod;
  const items = [...[y, y - 1, y - 2].map(v => [String(v), `${v} 시즌`]), ['30d', '최근 30일 (HOT)'], ['all', '역대 전체 (PRO 포함)']];
  rpChips.innerHTML = items
    .map(([v, lbl]) => `<button class="chip ${rp === v ? 'accent-active' : ''}" onclick="setRankPeriod('${v}', this)">${lbl}</button>`).join('');
}
/* W1: 새해 초처럼 올해 시즌 순위가 비어 서버가 직전 시즌을 대신 보여 줄 때 한 줄 안내를 띄운다. */
function syncRankSeasonNote(requested, shown, data) {
  if (requested === 'current' && STATE.rankSeasonShown !== shown) {
    STATE.rankSeasonShown = shown;
    renderRankPeriodChips();
  }
  const note = document.getElementById('rp-season-note');
  if (!note) return;
  if (requested === 'current' && data && data.fallback && data.fallback_from) {
    note.textContent = `${data.fallback_from} 시즌 기록이 쌓이는 중 · ${shown} 시즌 순위를 보여 드립니다`;
    note.hidden = false;
  } else {
    note.hidden = true;
    note.textContent = '';
  }
}

/* D12: 통합 검색(상단 검색창·모바일 더보기 공용) */
function runGlobalSearch(q) {
  const query = String(q || '').trim();
  const rq = document.getElementById('rp-query');
  if (rq) rq.value = query;
  const subBtn = Array.from(document.querySelectorAll('#rank-subtabs .subtab-btn')).find(b => (b.getAttribute('onclick') || '').includes("'players'"));
  if (STATE.view === 'rankings' && STATE.rankSub === 'players') {
    loadPlayerRankings();
  } else {
    switchView('rankings', { silent: true });
    navPush({ view: 'rankings', rankSub: 'players' });
    if (subBtn) switchRankSub('players', subBtn);
    else loadPlayerRankings();
  }
}

/* D12: 모바일 하단 탭 "더보기" 시트 (대회 모집·문의 게시판·영상 등록·통합 검색·로그인)
   W1: 데스크톱 상단바의 '더보기 ▾'도 같은 시트를 연다. */
function openMobileMore() {
  openModalEl('modal-mobile-more');
}
/* W1: 상단바 메뉴가 자리를 넘치면(설치 버튼·관리자 메뉴가 나타남, 글꼴 폭 차이 등) '대회 모집'·'문의 · 건의'를 '더보기'로 접는다.
   화면 폭 구간별 기본 모양은 CSS가 잡고, 여기서는 실제 폭을 재서 모자랄 때만 html.hs-nav-tight 표시를 붙인다. */
function hsFitTopbar() {
  const root = document.documentElement;
  const nav = document.querySelector('.topbar .nav-links');
  if (!nav) return;
  root.classList.remove('hs-nav-tight');
  if (nav.offsetParent === null) return;                 // 모바일: 메뉴 줄이 숨겨져 있다
  if (nav.scrollWidth > nav.clientWidth + 1) root.classList.add('hs-nav-tight');
}
let _hsFitRaf = 0;
function hsFitTopbarSoon() {
  if (_hsFitRaf) return;
  _hsFitRaf = requestAnimationFrame(() => { _hsFitRaf = 0; hsFitTopbar(); });
}
window.addEventListener('resize', hsFitTopbarSoon);
window.addEventListener('load', hsFitTopbar);
document.addEventListener('DOMContentLoaded', hsFitTopbar);
if (document.fonts && document.fonts.ready && typeof document.fonts.ready.then === 'function') {
  document.fonts.ready.then(hsFitTopbar).catch(() => {});   // 웹폰트가 들어오면 글자 폭이 달라진다
}
function mobileMoreGo(view) {
  const el = document.getElementById('modal-mobile-more');
  if (el) el.classList.remove('open');
  if (history.state && history.state.hoopstat && history.state.modalId === 'modal-mobile-more') navReplace({ modalId: null });
  if (view === 'auth') { openAuthModal(); return; }
  switchView(view);
}
function mobileMoreSearch(e) {
  if (e) e.preventDefault();
  const inp = document.getElementById('mobile-search-in');
  const q = (inp && inp.value || '').trim();
  if (!q) { toast('검색할 선수 이름이나 팀 이름을 입력해 주세요.'); return; }
  const el = document.getElementById('modal-mobile-more');
  if (el) el.classList.remove('open');
  if (history.state && history.state.hoopstat && history.state.modalId === 'modal-mobile-more') navReplace({ modalId: null });
  if (inp) inp.blur();
  runGlobalSearch(q);
}

/* ==================== 초기 로드 ==================== */
async function initApp() {
  renderSeasonControls();
  document.getElementById('up-date').value = kstTodayIso();
  document.getElementById('global-search').addEventListener('keydown', e => {
    if (e.key === 'Enter') runGlobalSearch(e.target.value);
  });

  // 0ms 즉시 표시: 직전 방문 때 캐시해 둔 띠배너 데이터가 있으면 API 응답 전에 먼저 렌더링
  try {
    const cachedRa = JSON.parse(localStorage.getItem('hs_recent_analyzed_v1') || '[]');
    if (Array.isArray(cachedRa) && cachedRa.length) initAnalyzedRibbon(cachedRa);
  } catch (_) {}

  // ⭐ 찜한 선수·팀 빠른 보기: 저장된 스냅샷으로 0ms 렌더 후, 가벼운 요약 API로 최신 스탯을 뒤에서 갱신
  renderFavQuick();
  favRefreshPlayers();

  // 초기 히스토리 기준점 설정 전에 원본 URL 해시/쿼리 파라미터를 먼저 보존!
  const urlParams = new URLSearchParams(window.location.search);
  const qpPid = urlParams.get('player_id');
  const qpGid = urlParams.get('game_id');
  const qpTeam = (urlParams.get('team') || '').trim();
  const qpTeamCat = (urlParams.get('category') || '').trim();
  const hash = (window.location.hash || '').replace(/^#/, '');

  // 홈탭 초고속 로딩: /api/overview 와 /api/games 를 순차 대기가 아닌 병렬로 동시 호출!
  // W1: 둘 중 하나라도 실패하면 "로딩 중..."에서 멈추지 않고 안내 상자 + "다시 시도" 버튼을 보여 준다(loadHomeData).
  const homePromise = loadHomeData();
  navReplace({ view: 'games', gameId: null, playerId: null, rankSub: 'players' });
  // W1: 공유 링크(선수·경기·팀)는 홈 데이터를 기다리지 않고, 홈 데이터가 실패해도 바로 연다.
  if (qpPid && /^\d+$/.test(qpPid)) {
    openPlayerDetail(parseInt(qpPid, 10));
  } else if (qpGid && /^\d+$/.test(qpGid)) {
    openGameDetail(parseInt(qpGid, 10));
  } else if (qpGid) {
    showGameNotFound();                       // ?game_id=abc 처럼 숫자가 아닌 주소
  } else if (qpTeam) {
    openTeamProfile(qpTeam, qpTeamCat, { fromUrl: true });
  } else if (hash.startsWith('game/')) {
    const gid = parseInt(hash.split('/')[1], 10);
    if (gid) openGameDetail(gid);
  } else if (hash.startsWith('player/')) {
    const parts = hash.split('/');
    const pid = parseInt(parts[1], 10);
    const gid = parts[2] ? parseInt(parts[2], 10) : null;
    if (pid) openPlayerDetail(pid, gid);
  } else if (hash.startsWith('rankings')) {
    const sub = hash.split('/')[1] || 'players';
    switchView('rankings');
    const rbtn = Array.from(document.querySelectorAll('#rank-subtabs .subtab-btn')).find(b => (b.getAttribute('onclick') || '').includes(`'${sub}'`));
    if (rbtn && sub !== 'players') switchRankSub(sub, rbtn);
  } else if (['map', 'upload', 'board', 'recruit'].includes(hash)) {
    switchView(hash);
  }
  await homePromise;
}

/* W1: 홈 첫 화면 데이터(개요 + 경기 목록). 실패해도 예외를 밖으로 던지지 않고 안내 상자를 띄운다. */
let _homeLoading = null;
function loadHomeData() {
  if (_homeLoading) return _homeLoading;
  _homeLoading = (async () => {
    const results = await Promise.allSettled([loadHomeOverview(), loadGames()]);
    const failed = results.find(r => r.status === 'rejected');
    if (failed) { showHomeLoadError(failed.reason); return false; }
    clearHomeLoadError();
    return true;
  })().finally(() => { _homeLoading = null; });
  return _homeLoading;
}
function showHomeLoadError(err) {
  const stage = document.getElementById('games-list-stage');
  if (!stage) return;
  let box = document.getElementById('home-load-error');
  if (!box) {
    box = document.createElement('div');
    box.id = 'home-load-error';
    box.className = 'hs-error-box';
    box.setAttribute('role', 'alert');
    stage.insertBefore(box, stage.firstChild);
  }
  const msg = navigator.onLine === false
    ? '인터넷 연결을 확인한 뒤 다시 시도해 주세요.'
    : ((err && err.hsApi && err.message) || '잠시 후 다시 시도해 주세요.');
  box.innerHTML = `<strong>기록을 불러오지 못했습니다</strong>
    <p>${esc(msg)}</p>
    <div class="hs-error-actions"><button class="btn-primary" type="button" data-hs-act="homeRetry">다시 시도</button></div>`;
  box.hidden = false;
  const stuck = /로딩 중|불러오는 중/;
  const kpi = document.getElementById('hero-kpi-line');
  if (kpi && stuck.test(kpi.textContent)) kpi.textContent = '기록을 불러오지 못했습니다. 아래 "다시 시도"를 눌러 주세요.';
  const tc = document.getElementById('ticker-count');
  if (tc && stuck.test(tc.textContent)) tc.textContent = '연결 확인 필요';
}
function clearHomeLoadError() {
  const box = document.getElementById('home-load-error');
  if (box) { box.hidden = true; box.innerHTML = ''; }
}
function retryHomeLoad(btn) {
  if (btn) { btn.disabled = true; btn.textContent = '다시 불러오는 중…'; }
  return loadHomeData();
}
// 끊겼던 연결이 돌아오면 안내 상자가 떠 있는 동안에는 자동으로 한 번 다시 불러온다.
window.addEventListener('online', () => {
  const box = document.getElementById('home-load-error');
  if (box && !box.hidden) loadHomeData();
});

/* 주의: '다시 시도'로 여러 번 불릴 수 있다 → 두 번째 실행에서도 같은 결과가 나와야 한다(요소 id 유지 · 필터 선택값 보존). */
async function loadHomeOverview() {
  const ov = await apiGet('/api/overview');
  const tickerCount = document.getElementById('ticker-count');
  if (tickerCount) tickerCount.textContent = `${ov.kpi.games}경기`;
  document.getElementById('hero-kpi-line').textContent =
    `등록 대회 ${ov.kpi.tournaments}개 · 전체 ${ov.kpi.games}경기 · 선수 ${ov.kpi.players.toLocaleString()}명 · 누적 기록 ${ov.kpi.events.toLocaleString()}건`;
  document.getElementById('side-teams-cnt').textContent = `전국 ${ov.kpi.teams}팀`;

  // 필터 옵션 채우기
  const fillOpts = (id, list) => {
    const el = document.getElementById(id);
    if (!el) return;
    const prev = el.value;
    el.innerHTML = '<option value="전체">전체</option>' + list.map(v => `<option value="${esc(v)}">${esc(v)}</option>`).join('');
    if (prev && Array.from(el.options).some(o => o.value === prev)) el.value = prev;   // 다시 불러와도 고른 값 유지
  };
  fillOpts('g-sido', ov.filters.sidos);
  fillOpts('g-cat', ov.filters.categories);
  fillOpts('rp-sido', ov.filters.sidos);
  fillOpts('rp-cat', ov.filters.categories);
  fillOpts('rt-sido', ov.filters.sidos);
  fillOpts('rt-cat', ov.filters.categories);
  fillOpts('rr-cat', ov.filters.categories);
  fillOpts('rsc-cat', ov.filters.categories);
  fillOpts('radar-cat', ov.filters.categories);
  fillOpts('m-sido', ov.filters.sidos);

  // 최상단 스코어 티커
  const ticker = document.getElementById('ticker-inner');
  ticker.innerHTML = `<div class="ticker-label"><strong>SCORES</strong><span id="ticker-count">${ov.kpi.games}경기</span></div>` +
    ov.ticker.map(g => {
      const isUnscored = !g.score_a && !g.score_b;
      const aW = !isUnscored && g.score_a > g.score_b, bW = !isUnscored && g.score_b > g.score_a;
      return `<div class="ticker-card" onclick="openGameDetail(${g.id})">
        <div class="ticker-meta"><span>${esc(g.category)}</span><span class="live-tag">${(!isUnscored && g.analysis_status === '완료') ? '하이라이트' : pendingGameLabel(g)}</span></div>
        <div class="ticker-row ${aW ? 'w' : 'l'}"><span>${esc(g.team_a)}</span><span>${isUnscored ? '-' : g.score_a}</span></div>
        <div class="ticker-row ${bW ? 'w' : 'l'}"><span>${esc(g.team_b)}</span><span>${isUnscored ? '-' : g.score_b}</span></div>
      </div>`;
    }).join('');

  // 홈탭 최상단: 최근 분석 완료 경기 세로 슬라이드 띠배너 (+ 다음 방문 0ms 즉시 렌더용 캐시 저장)
  const raList = ov.recent_analyzed || [];
  try { if (raList.length) localStorage.setItem('hs_recent_analyzed_v1', JSON.stringify(raList)); } catch (_) {}
  initAnalyzedRibbon(raList);

  // 우측 사이드바 득점 리더 (새해 초 등 올해 기록이 부족하면 서버가 직전 시즌으로 폴백 → 실제 집계 시즌을 라벨에 표시)
  const topSeason = ov.season && ov.season.top_scorers_season;
  if (topSeason) {
    STATE.sideSeasonShown = String(topSeason);
    document.getElementById('side-period-tag').textContent = `${topSeason} 시즌`;
    const firstChip = document.querySelector('#side-period-btns .chip');
    if (firstChip) firstChip.textContent = `${topSeason} 시즌`;
  }
  document.getElementById('side-top-scorers').innerHTML = ov.top_scorers.slice(0, 6).map((p, i) => `
    <div class="rank-item" onclick="openPlayerDetail(${p.player_id})">
      <div class="ri-left">
        <span class="ri-num ${i < 3 ? 'top' : ''}">${i + 1}</span>
        <div>
          <div class="ri-name">#${esc(p.jersey_no)} ${esc(p.name_display)}</div>
          <div class="ri-meta">${esc(p.team_name)} · ${esc(p.category)}</div>
        </div>
      </div>
      <div class="ri-stat"><div class="ri-val">${p.ppg}</div><div class="ri-sub">EFF ${p.eff_pg}</div></div>
    </div>
  `).join('');
}

/* ==================== VIEW 1: 경기 · 일정 & 달력 ==================== */
function setGameFormat(fmt, btn) {
  STATE.gameFormat = fmt;
  STATE.selectedDate = null;
  document.querySelectorAll('#format-tabs .subtab-btn').forEach(b => b.classList.remove('active'));
  if (btn) btn.classList.add('active');
  if (fmt === '3x3') {
    document.getElementById('g-cat').value = '전체';
  }
  loadGames();
}

function setGameYear(yr, btn) {
  STATE.gameYear = yr;
  STATE.selectedDate = null;
  document.querySelectorAll('#game-year-tabs .chip').forEach(b => b.classList.remove('accent-active'));
  if (btn) btn.classList.add('accent-active');
  loadGames();
}

const _SHIELD_PALETTE = ['#1B4DFF', '#DC2626', '#059669', '#7C3AED', '#EA580C', '#0284C7', '#D97706', '#0F172A'];
function _teamShieldColor(name) {
  let h = 0;
  const s = String(name || '');
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0;
  return _SHIELD_PALETTE[h % _SHIELD_PALETTE.length];
}
function _fmtYtTime(sec) {
  const s = parseInt(sec || 0, 10);
  if (!s || s <= 0) return '';
  const hh = Math.floor(s / 3600), mm = Math.floor((s % 3600) / 60), ss = s % 60;
  return `${String(hh).padStart(2,'0')}:${String(mm).padStart(2,'0')}:${String(ss).padStart(2,'0')}`;
}

function _renderGameCardHtml(g) {
  const aW = g.score_a > g.score_b, bW = g.score_b > g.score_a;
  const monoA = esc((g.team_a || '').replace(/\s/g, '').slice(0, 2));
  const monoB = esc((g.team_b || '').replace(/\s/g, '').slice(0, 2));
  const colA = _teamShieldColor(g.team_a);
  const colB = _teamShieldColor(g.team_b);
  const shortDate = (g.game_date || '').length >= 10 ? g.game_date.slice(5).replace('-', '.') : (g.game_date || '');
  const stSec = parseInt(g.video_start_sec || 0, 10);
  const ytHref = hsYtWatchUrl(g.youtube_id, stSec);
  const ytPill = ytHref
    ? `<a class="hs-yt-pill" href="${esc(ytHref)}" target="_blank" rel="noopener" onclick="event.stopPropagation()">▶ ${stSec > 0 ? '중계 ' + _fmtYtTime(stSec) : '중계 영상'}</a>`
    : `<span class="hs-ev-pill">장면 ${g.event_count || 0}건</span>`;

  return `<article class="hs-game-card" onclick="openGameDetail(${g.id})">
    <div class="cgc-top">
      <div class="cgc-meta">
        <span class="${catTagClass(g.category)}">${esc(g.category)}</span>
        <span class="cgc-tour">${esc(g.tournament)} · ${esc(shortDate)}</span>
      </div>
      ${ytPill}
    </div>
    <div class="cgc-board">
      <div class="cgc-team left ${aW ? 'win' : (bW ? 'lose' : '')}">
        <span class="cgc-tname">${esc(g.team_a)}</span>
        <span class="shield-emblem" style="background:${colA};">${monoA}</span>
      </div>
      <div class="cgc-score-box">
        ${(!g.score_a && !g.score_b)
          ? `<span class="cgc-status" style="background:rgba(249,115,22,0.14);color:#ea580c;border:1px solid rgba(249,115,22,0.35);padding:3px 10px;border-radius:999px;font-weight:800;">${pendingGameLabel(g)}</span>`
          : `<span class="cgc-num ${aW ? 'win' : ''}">${g.score_a}</span><span class="cgc-status">종료</span><span class="cgc-num ${bW ? 'win' : ''}">${g.score_b}</span>`}
      </div>
      <div class="cgc-team right ${bW ? 'win' : (aW ? 'lose' : '')}">
        <span class="shield-emblem" style="background:${colB};">${monoB}</span>
        <span class="cgc-tname">${esc(g.team_b)}</span>
      </div>
    </div>
  </article>`;
}

async function loadGames(append = false) {
  const sido = document.getElementById('g-sido').value;
  const cat = document.getElementById('g-cat').value;
  const q = document.getElementById('g-query').value.trim();
  const limit = 8;
  const offset = append ? (STATE._gamesLoadedCount || 0) : 0;
  const params = new URLSearchParams({
    sido, category: cat, query: q,
    format: STATE.gameFormat || '전체',
    year: STATE.gameYear || '전체',
    limit: String(limit),
    offset: String(offset),
    tour_limit: '6',
    tour_offset: '0',
  });
  if (STATE.selectedDate) params.set('date', STATE.selectedDate);

  const data = await apiGet('/api/games?' + params.toString());
  const grid = document.getElementById('games-grid');

  if (!append) {
    STATE._gamesLoadedCount = data.games.length;
    STATE.datesMap = {};
    STATE.dateToursMap = data.date_tournaments || {};
    (data.dates || []).forEach(d => { STATE.datesMap[d.date] = d.count; });

    // 다가오는 예정 일정 날짜(범위 포함: 예 2026-12-19 ~ 12-20)를 달력 마킹용 맵으로 확장
    STATE.upcomingDatesMap = {};
    (data.upcoming || []).forEach(u => {
      if (u.date) (STATE.upcomingDatesMap[u.date.slice(0, 10)] ||= []).push({ tournament: `${u.tournament} (${u.team_a} vs ${u.team_b})`, category: u.category, status: '예정', id: u.id });
    });
    (data.upcoming_schedule || []).forEach(u => {
      const m = String(u.date || '').match(/(\d{4}-\d{2}-\d{2})(?:\s*~\s*(?:(\d{4})-)?(\d{2}-\d{2}))?/);
      if (!m) return;
      const startD = new Date(m[1] + 'T00:00:00');
      const endStr = m[3] ? `${m[2] || m[1].slice(0, 4)}-${m[3]}` : m[1];
      const endD = new Date(endStr + 'T00:00:00');
      for (let dt = new Date(startD), guard = 0; dt <= endD && guard < 15; dt.setDate(dt.getDate() + 1), guard++) {
        const key = `${dt.getFullYear()}-${String(dt.getMonth()+1).padStart(2,'0')}-${String(dt.getDate()).padStart(2,'0')}`;
        (STATE.upcomingDatesMap[key] ||= []).push(u);
      }
    });

    // 날짜 문자열('2026-12-19 ~ 12-20' 등)을 '12월 19일 ~ 20일' 형태로 변환 (연도 제거)
    const fmtKrDate = (raw) => {
      const m = String(raw || '').match(/(\d{4})-(\d{2})-(\d{2})(?:\s*~\s*(?:(\d{4})-)?(\d{2})-(\d{2}))?/);
      if (!m) return String(raw || '');
      const sm = parseInt(m[2], 10), sd = parseInt(m[3], 10);
      if (!m[5]) return `${sm}월 ${sd}일`;
      const em = parseInt(m[5], 10), ed = parseInt(m[6], 10);
      return sm === em ? `${sm}월 ${sd}일 ~ ${ed}일` : `${sm}월 ${sd}일 ~ ${em}월 ${ed}일`;
    };

    // 달력 하단 요약 + 같은 날짜 여러 대회 펼쳐보기 지원
    const upBox = document.getElementById('upcoming-strip');
    if (upBox) {
      const selDate = STATE.selectedDate;
      const selTours = selDate && STATE.dateToursMap ? (STATE.dateToursMap[selDate] || []) : [];
      const selUp = selDate && STATE.upcomingDatesMap ? (STATE.upcomingDatesMap[selDate] || []) : [];

      const renderFootWithExpand = (badgeHtml, dateLabel, isUp, items, rightBtnHtml) => {
        const first = items[0];
        const extra = items.slice(1);
        const expandBtn = extra.length > 0
          ? `<button class="ccf-expand-btn" id="ccf-expand-btn" onclick="toggleDayEventsList(${extra.length})">+${extra.length}개 펼쳐보기 ▾</button>`
          : '';
        const extraHtml = extra.length > 0
          ? `<div class="ccf-extra-list" id="cal-day-extra-list" style="display:none;">
              ${extra.map(it => `<div class="ccf-extra-row">
                <span class="${catTagClass(it.category)}">${esc(it.category || (isUp ? '예정' : '대회'))}</span>
                <span class="ccf-extra-title">${esc(it.tournament)}</span>
                ${it.date ? `<span class="ccf-extra-date">${esc(fmtKrDate(it.date))}</span>` : ''}
              </div>`).join('')}
            </div>`
          : '';
        upBox.innerHTML = `<div class="ccf-main-row">
          <div class="ccf-left">
            <div class="ccf-meta-row">
              ${badgeHtml}
              <strong class="ccf-date ${isUp ? 'upcoming' : ''}">${esc(dateLabel)}</strong>
              <span class="${catTagClass(first.category)}">${esc(first.category || (isUp ? '예정' : '대회'))}</span>
            </div>
            <span class="ccf-title">${esc(first.tournament)}</span>
          </div>
          <div class="ccf-right">
            ${expandBtn}
            ${rightBtnHtml}
          </div>
        </div>${extraHtml}`;
      };

      if (selDate && selUp.length) {
        const mmdd = fmtKrDate(selDate);
        renderFootWithExpand(
          `<span class="ccf-badge upcoming">다가오는 일정</span>`,
          mmdd, true, selUp,
          `<button class="ccf-link" onclick="selectDate(null)">전체 보기 ›</button>`
        );
      } else if (selDate && selTours.length) {
        const mmdd = fmtKrDate(selDate);
        const dCnt = STATE.datesMap[selDate] || 0;
        renderFootWithExpand(
          `<span class="ccf-badge past">지난 경기 ${dCnt}건</span>`,
          mmdd, false, selTours,
          `<button class="ccf-link" onclick="document.getElementById('games-grid').scrollIntoView({behavior:'smooth'})">경기 보기 ›</button>`
        );
      } else if (data.upcoming_schedule && data.upcoming_schedule.length) {
        const firstDateKey = String(data.upcoming_schedule[0].date || '').slice(0, 10);
        const sameDayList = data.upcoming_schedule.filter(x => String(x.date || '').slice(0, 10) === firstDateKey);
        const showList = sameDayList.length > 1 ? sameDayList : data.upcoming_schedule.slice(0, 6);
        renderFootWithExpand(
          `<span class="ccf-badge upcoming">다가오는 일정</span>`,
          fmtKrDate(showList[0].date), true, showList,
          `<button class="ccf-link" onclick="document.getElementById('games-grid').scrollIntoView({behavior:'smooth'})">최근 경기 ›</button>`
        );
      }
    }

    if (!STATE._calInitDone && (data.dates || []).length) {
      STATE._calInitDone = true;
      const latest = data.dates[0].date;
      STATE.calYear = parseInt(latest.slice(0, 4), 10);
      STATE.calMonth = parseInt(latest.slice(5, 7), 10);
    }

    const strip = document.getElementById('date-strip');
    const topDates = (data.dates || []).slice(0, 9);
    strip.innerHTML = `<button class="chip ${!STATE.selectedDate ? 'accent-active' : ''}" onclick="selectDate(null)">최근 (${data.total_filtered})</button>` +
      topDates.map(d => `<button class="chip ${STATE.selectedDate === d.date ? 'accent-active' : ''}" data-hs-act="selectDate" data-date="${esc(d.date)}">${esc(String(d.date).slice(5))} (${esc(d.count)})</button>`).join('');

    renderCalendar();

    if (!data.games.length) {
      grid.innerHTML = '<div class="sec-sub" style="padding:20px;">조건에 맞는 경기가 없습니다.</div>';
    } else {
      grid.innerHTML = data.games.map(_renderGameCardHtml).join('');
    }
  } else {
    STATE._gamesLoadedCount = (STATE._gamesLoadedCount || 0) + data.games.length;
    grid.insertAdjacentHTML('beforeend', data.games.map(_renderGameCardHtml).join(''));
  }

  // '더보기' 버튼 관리
  let moreBtnWrap = document.getElementById('games-more-wrap');
  if (!moreBtnWrap) {
    moreBtnWrap = document.createElement('div');
    moreBtnWrap.id = 'games-more-wrap';
    moreBtnWrap.style.cssText = 'text-align:center; margin-top:14px;';
    grid.parentNode.insertBefore(moreBtnWrap, grid.nextSibling);
  }
  const remain = Math.max(0, (data.total_matching_date || data.total_filtered || 0) - (STATE._gamesLoadedCount || 0));
  moreBtnWrap.innerHTML = data.has_more
    ? `<button class="btn-ghost" style="width:100%; max-width:320px; min-height:44px;" onclick="loadGames(true)">경기 8개 더보기 (남은 ${remain.toLocaleString()}경기)</button>`
    : '';

  if (append) return;

  // 대회별 모아보기 (홈 초기 6개만 렌더링 + 더보기 버튼 -> 모바일 DOM 550개 폭발 제거!)
  STATE._toursLoadedCount = (data.tournaments || []).length;
  const totalTours = data.total_tournaments || STATE._toursLoadedCount;
  document.getElementById('tour-count-sub').textContent = `총 ${totalTours.toLocaleString()}개 대회 (최근 ${STATE._toursLoadedCount}개 표시)`;
  const tGrid = document.getElementById('tournaments-grid');
  tGrid.innerHTML = (data.tournaments || []).map(_renderTourCardHtml).join('');
  let tMore = document.getElementById('tours-more-wrap');
  if (!tMore) {
    tMore = document.createElement('div');
    tMore.id = 'tours-more-wrap';
    tMore.style.cssText = 'text-align:center; margin-top:12px;';
    tGrid.parentNode.insertBefore(tMore, tGrid.nextSibling);
  }
  const tRemain = Math.max(0, totalTours - STATE._toursLoadedCount);
  tMore.innerHTML = data.has_more_tournaments
    ? `<button class="btn-ghost" style="width:100%; max-width:320px; min-height:44px;" onclick="loadMoreTournaments()">대회 12개 더보기 (남은 ${tRemain.toLocaleString()}개)</button>`
    : '';
}

function _renderTourCardHtml(t) {
  return `<article class="game-card" data-tour="${esc(t.tournament)}" onclick="filterByTournament(this.dataset.tour)">
    <div class="gc-top">
      <span>${esc(t.start_date === t.end_date ? t.start_date : t.start_date + ' ~ ' + t.end_date)}</span>
      <span>${(t.categories || []).slice(0, 3).map(c => `<span class="${catTagClass(c)}">${esc(c)}</span>`).join(' ')}</span>
    </div>
    <div style="font-size:15px; font-weight:800; margin-bottom:6px;">${esc(t.tournament)}</div>
    <div class="gc-foot">
      <span>${esc(t.host_region)} · ${t.game_count}경기 · ${t.team_count}팀</span>
      <span class="gc-link">일정 보기 ›</span>
    </div>
  </article>`;
}

async function loadMoreTournaments() {
  const sido = document.getElementById('g-sido').value;
  const cat = document.getElementById('g-cat').value;
  const q = document.getElementById('g-query').value.trim();
  const off = STATE._toursLoadedCount || 0;
  const params = new URLSearchParams({
    sido, category: cat, query: q,
    format: STATE.gameFormat || '전체',
    year: STATE.gameYear || '전체',
    limit: '1', offset: '0',
    tour_limit: '12', tour_offset: String(off),
  });
  const data = await apiGet('/api/games?' + params.toString());
  const tGrid = document.getElementById('tournaments-grid');
  const rows = data.tournaments || [];
  STATE._toursLoadedCount = off + rows.length;
  tGrid.insertAdjacentHTML('beforeend', rows.map(_renderTourCardHtml).join(''));
  const totalTours = data.total_tournaments || STATE._toursLoadedCount;
  document.getElementById('tour-count-sub').textContent = `총 ${totalTours.toLocaleString()}개 대회 (${STATE._toursLoadedCount}개 표시)`;
  const tMore = document.getElementById('tours-more-wrap');
  const tRemain = Math.max(0, totalTours - STATE._toursLoadedCount);
  if (tMore) {
    tMore.innerHTML = data.has_more_tournaments
      ? `<button class="btn-ghost" style="width:100%; max-width:320px; min-height:44px;" onclick="loadMoreTournaments()">대회 12개 더보기 (남은 ${tRemain.toLocaleString()}개)</button>`
      : '';
  }
}

function selectDate(d) {
  STATE.selectedDate = d;
  document.getElementById('tournament-bracket-wrap').style.display = 'none';
  loadGames();
}
function filterByTeamGames(teamName) {
  switchView('games');
  document.getElementById('g-query').value = teamName;
  STATE.selectedDate = null;
  document.getElementById('tournament-bracket-wrap').style.display = 'none';
  loadGames();
  window.scrollTo({ top: 0, behavior: 'smooth' });
}
async function filterByTournament(name) {
  document.getElementById('g-query').value = name;
  STATE.selectedDate = null;
  await loadGames();
  await openTournamentBracket(name); toast(`"${name}" 경기 일정을 불러왔습니다.`); const _bw = document.getElementById('tournament-bracket-wrap'); const _gg = document.getElementById('games-grid'); if (_bw && _bw.style.display !== 'none') _bw.scrollIntoView({ behavior: 'smooth', block: 'start' }); else if (_gg) _gg.scrollIntoView({ behavior: 'smooth', block: 'start' });
  window.scrollTo({ top: 0, behavior: 'smooth' });
}
async function openTournamentBracket(name) {
  const wrap = document.getElementById('tournament-bracket-wrap');
  // Phase 5: 대진표와 대회 MVP·베스트 5를 함께 불러온다(수상 집계가 실패해도 대진표는 그대로 표시).
  const [data, awards] = await Promise.all([
    apiGet(`/api/tournaments/bracket?tournament=${encodeURIComponent(name)}`),
    apiGet(`/api/tournaments/awards?tournament=${encodeURIComponent(name)}`).catch(() => null),
  ]);
  if (!data.rounds || !data.rounds.length) { wrap.style.display = 'none'; return; }
  wrap.style.display = 'block';
  wrap.innerHTML = `
    <div style="padding:14px; border:1px solid var(--line-strong); border-radius:12px; background:var(--surface);">
      <div class="sec-head" style="margin-bottom:10px;">
        <div>
          <strong style="font-size:15px;">🏆 ${esc(data.tournament)} — 대진표 · 라운드별 매치업</strong>
          <div class="sec-sub">총 ${data.total_games}경기 · 경기 카드 클릭 시 박스스코어 이동</div>
        </div>
        <button class="btn-ghost btn-sm" onclick="document.getElementById('tournament-bracket-wrap').style.display='none'; document.getElementById('g-query').value=''; loadGames();">대진표 닫기</button>
      </div>
      ${tournamentAwardsHtml(awards)}
      <div style="display:flex; gap:12px; overflow-x:auto; padding-bottom:6px;">
        ${data.rounds.slice(0, 5).map(rd => `
          <div style="min-width:230px; flex:0 0 230px; background:var(--surface-sub); border:1px solid var(--line); border-radius:10px; padding:10px;">
            <div style="font-size:12px; font-weight:800; color:var(--accent); margin-bottom:8px;">${esc(rd.label)} (${rd.games.length})</div>
            ${rd.games.slice(0, 6).map(g => {
              const isUnscored = !g.score_a && !g.score_b;
              const aW = !isUnscored && g.score_a > g.score_b, bW = !isUnscored && g.score_b > g.score_a;
              return `<div onclick="openGameDetail(${g.id})" style="background:var(--surface); border:1px solid var(--line); border-radius:7px; padding:7px 9px; margin-bottom:6px; cursor:pointer; font-size:12px;">
                <div style="display:flex; justify-content:space-between; font-weight:${aW?'800':'500'}; color:${aW?'var(--ink)':'var(--ink-2)'};"><span>${esc(g.team_a)}</span><span>${isUnscored ? pendingGameLabel(g) : g.score_a}</span></div>
                <div style="display:flex; justify-content:space-between; font-weight:${bW?'800':'500'}; color:${bW?'var(--ink)':'var(--ink-2)'}; margin-top:2px;"><span>${esc(g.team_b)}</span><span>${isUnscored ? '-' : g.score_b}</span></div>
              </div>`;
            }).join('')}
          </div>
        `).join('')}
      </div>
    </div>`;
}
/* Phase 5: 대회 MVP & 베스트 5 요약 카드 (카드 클릭 → 선수 상세) */
function tournamentAwardsHtml(aw) {
  const list = (aw && aw.best5) || [];
  if (!aw || !aw.mvp || !list.length) return '';
  const cards = list.map((p, i) => {
    const mvp = i === 0;
    return `<button type="button" onclick="openPlayerDetail(${Number(p.player_id) || 0})" title="선수 상세 보기"
        style="flex:0 0 ${mvp ? 196 : 164}px; text-align:left; cursor:pointer; font:inherit; color:var(--ink); background:var(--surface); border:${mvp ? '2px solid var(--accent)' : '1px solid var(--line)'}; border-radius:9px; padding:9px 11px;">
      <div style="font-size:11px; font-weight:800; letter-spacing:.02em; color:${mvp ? 'var(--accent)' : 'var(--ink-3)'};">${mvp ? '🏆 MVP' : `베스트 ${i + 1}`}</div>
      <div style="font-size:14.5px; font-weight:800; margin-top:2px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">${esc(p.name_display)} <span style="font-size:11.5px; font-weight:600; color:var(--ink-3);">#${esc(p.jersey_no)}</span></div>
      <div style="font-size:11.5px; color:var(--ink-2); white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">${esc(p.team_name)} · ${nz(p.games_played)}경기</div>
      <div style="font-size:11.5px; color:var(--ink-2); margin-top:6px;">평균 <strong style="color:var(--ink);">${nz(p.ppg)}</strong>점 · ${nz(p.rpg)}리바 · ${nz(p.apg)}어시</div>
      <div style="font-size:11.5px; color:var(--ink-2);">공헌도 <strong style="color:var(--ink);">${nz(p.eff_pg)}</strong>/G (누적 ${nz(p.eff)})</div>
    </button>`;
  }).join('');
  return `
      <div style="margin-bottom:12px; padding:12px; border:1px solid var(--line); border-radius:10px; background:var(--surface-sub);">
        <div style="display:flex; justify-content:space-between; align-items:baseline; gap:8px; flex-wrap:wrap; margin-bottom:8px;">
          <strong style="font-size:14px;">🏆 대회 MVP &amp; 베스트 5</strong>
          <span class="sec-sub">${esc(aw.criteria || '공헌도(EFF) 순')} · 기록된 선수 ${nz(aw.player_count)}명</span>
        </div>
        <div style="display:flex; gap:8px; overflow-x:auto; padding-bottom:4px;">${cards}</div>
      </div>`;
}
function toggleCalendar() {
  const el = document.getElementById('calendar-wrap');
  if (!el) return;
  const hide = el.style.display !== 'none';
  el.style.display = hide ? 'none' : 'block';
  const btn = document.getElementById('btn-calendar-toggle');
  if (btn) {
    btn.textContent = hide ? '달력 보기' : '달력 숨기기';
    btn.setAttribute('aria-expanded', hide ? 'false' : 'true');
  }
}
/* 점수가 아직 없는 경기 배지: 영상이 있으면 기록을 만드는 중, 없으면 영상 자체가 미등록 */
function pendingGameLabel(g) {
  return (g && (g.youtube_id || g.youtube_url)) ? '기록 준비 중' : '영상 미등록';
}
function shiftMonth(delta) {
  STATE.calMonth += delta;
  if (STATE.calMonth < 1) { STATE.calMonth = 12; STATE.calYear--; }
  if (STATE.calMonth > 12) { STATE.calMonth = 1; STATE.calYear++; }
  renderCalendar();
}
function toggleDayEventsList(extraCnt) {
  const list = document.getElementById('cal-day-extra-list');
  const btn = document.getElementById('ccf-expand-btn');
  if (!list) return;
  const open = list.style.display === 'none';
  list.style.display = open ? 'flex' : 'none';
  if (btn) btn.textContent = open ? '접기 ▴' : `+${extraCnt}개 펼쳐보기 ▾`;
}

function toggleMobileCalendar() {
  const grid = document.getElementById('cal-grid');
  const btn = document.getElementById('btn-cal-toggle');
  if (!grid) return;
  const collapsed = grid.classList.toggle('mobile-collapsed');
  if (btn) btn.textContent = collapsed ? '달력 펼치기 ▾' : '달력 접기 ▴';
}

function renderCalendar() {
  document.getElementById('cal-month-title').textContent = `${STATE.calYear}년 ${STATE.calMonth}월`;
  const gridEl = document.getElementById('cal-grid');
  if (window.innerWidth <= 768 && !STATE._mobileCalInit) {
    STATE._mobileCalInit = true;
    if (gridEl) gridEl.classList.remove('mobile-collapsed');
    const btn = document.getElementById('btn-cal-toggle');
    if (btn) btn.textContent = '달력 접기 ▴';
  }
  const firstDow = new Date(STATE.calYear, STATE.calMonth - 1, 1).getDay();
  const daysInMonth = new Date(STATE.calYear, STATE.calMonth, 0).getDate();
  const todayIso = kstTodayIso();
  let html = ['일','월','화','수','목','금','토'].map((d, idx) => `<div class="cal-dow ${idx===0?'sun':(idx===6?'sat':'')}">${d}</div>`).join('');
  for (let i = 0; i < firstDow; i++) html += `<span class="cal-day empty"></span>`;
  for (let d = 1; d <= daysInMonth; d++) {
    const ds = `${STATE.calYear}-${String(STATE.calMonth).padStart(2,'0')}-${String(d).padStart(2,'0')}`;
    const cnt = STATE.datesMap[ds] || 0;
    const upList = (STATE.upcomingDatesMap && STATE.upcomingDatesMap[ds]) || [];
    const tours = (STATE.dateToursMap && STATE.dateToursMap[ds]) || [];
    const dow = (firstDow + d - 1) % 7;
    const dowCls = dow === 0 ? 'sun' : (dow === 6 ? 'sat' : '');
    const isSel = STATE.selectedDate === ds;
    const isToday = ds === todayIso;
    const stateCls = isSel ? 'selected' : (upList.length > 0 ? 'has-upcoming' : (cnt > 0 ? 'has-game' : ''));
    const tip = upList.length > 0
      ? `${ds} · 다가오는 일정: ${upList.map(u => u.tournament).join(', ')}`
      : (cnt > 0 ? `${ds} · 지난 경기 ${cnt}건${tours.length ? ' (' + tours.map(t => t.short).join(', ') + ')' : ''}` : ds);
    const subTag = upList.length > 0
      ? `<span class="cal-dot up" aria-label="다가오는 예정 일정"></span>`
      : (cnt > 0 ? `<span class="cal-dot past" aria-label="지난 경기 ${cnt}건"></span>` : '');
    html += `<button class="cal-day ${dowCls} ${stateCls} ${isToday ? 'today' : ''}" title="${esc(tip)}" onclick="selectDate('${ds}')">
      <span class="cal-num">${d}</span>
      ${subTag}
    </button>`;
  }
  document.getElementById('cal-grid').innerHTML = html;
}

/* ==================== 경기 박스스코어 상세 ==================== */
async function openGameDetail(gameId, opts = {}) {
  const seq = ++STATE._navSeq;
  STATE.currentGameId = gameId;
  STATE.gameFromTeam = STATE.view === 'team';
  switchView('games', { silent: true });
  if (!opts.fromPop) navPush({ view: 'games', gameId });
  document.getElementById('games-list-stage').style.display = 'none';
  const stage = document.getElementById('game-detail-stage');
  // 직전의 '경기를 찾을 수 없습니다' 안내가 새 경기를 불러오는 동안 남아 보이지 않게 한다
  if (stage.classList.contains('gd-error')) showGameLoading();
  stage.style.display = 'block';
  await reloadCurrentGame(seq);
}
/* 경기 상세 영역을 '불러오는 중' 상태로 바꾼다. 지난 안내나 다른 경기 내용이 남아 보이지 않게 하고,
   그려진 경기가 없으니 도구 묶음도 숨긴다(gd-error = 그려진 경기가 없는 상태 → 경기를 다 그리면 reloadCurrentGame 이 뗀다). */
function showGameLoading() {
  STATE.currentGameData = null;   // 영역에 그려진 경기가 없다 → 응답이 버려져도 다음에 돌아올 때 gameStageIsCurrent() 가 거짓이라 새로 불러온다
  document.getElementById('game-detail-stage').classList.add('gd-error');
  document.getElementById('gd-breadcrumb').textContent = '';
  document.getElementById('gd-content').innerHTML = '<div class="sec-sub" style="padding:14px 0;" role="status">경기 기록을 불러오는 중…</div>';
}
/* 경기 상세 영역에 지금 그려진 내용이 STATE.currentGameId 의 경기인지. 불러오는 도중에 화면을 옮기면 어긋날 수 있다. */
function gameStageIsCurrent() {
  const d = STATE.currentGameData;
  return Boolean(d && d.game && String(d.game.id) === String(STATE.currentGameId));
}
function closeGameDetail() {
  if (STATE.gameFromTeam && STATE.currentTeam) {
    // 팀 전용 페이지에서 연 경기는 다시 그 팀 페이지로 돌아간다
    STATE.gameFromTeam = false;
    STATE.currentGameId = null;
    openTeamProfile(STATE.currentTeam.team_name, STATE.currentTeam.category_filtered ? STATE.currentTeam.category : '');
    return;
  }
  STATE.currentGameId = null;
  document.getElementById('game-detail-stage').style.display = 'none';
  document.getElementById('games-list-stage').style.display = 'block';
  navReplace({ view: 'games', gameId: null });
  window.scrollTo({ top: 0, behavior: 'smooth' });
}
/* W1: 없는 경기(삭제·병합·잘못된 주소)는 빈 화면 대신 안내 + 홈으로 돌아가기, 그 밖의 실패는 다시 시도 버튼. */
function showGameNotFound() {
  STATE.currentGameData = null;
  switchView('games', { silent: true });
  document.getElementById('games-list-stage').style.display = 'none';
  document.getElementById('game-detail-stage').style.display = 'block';
  renderGameLoadError({ status: 404 });
}
function renderGameLoadError(err) {
  STATE.currentGameData = null;
  const notFound = Boolean(err && [400, 404, 410, 422].includes(err.status));
  const title = notFound ? '경기를 찾을 수 없습니다' : '경기 기록을 불러오지 못했습니다';
  const desc = notFound
    ? '삭제되었거나 다른 경기와 합쳐진 경기일 수 있어요. 주소를 다시 확인하거나 홈에서 경기를 찾아 주세요.'
    : ((err && err.hsApi && err.message) || '네트워크 상태를 확인한 뒤 다시 시도해 주세요.');
  document.getElementById('gd-breadcrumb').textContent = title;
  document.getElementById('game-detail-stage').classList.add('gd-error');   // 경기가 없으니 요약 복사·정렬 도구는 숨긴다(styles.css)
  document.getElementById('gd-content').innerHTML = `<div class="hs-error-box" role="alert">
      <strong>${esc(title)}</strong>
      <p>${esc(desc)}</p>
      <div class="hs-error-actions">
        ${notFound ? '' : '<button class="btn-ghost" type="button" data-hs-act="gameRetry">다시 시도</button>'}
        <button class="btn-primary" type="button" data-hs-act="goHome">홈으로 돌아가기</button>
      </div>
    </div>`;
}
function goHomeFromError() {
  STATE.currentGameId = null;
  STATE.gameFromTeam = false;
  switchView('games');
  // 주소에 남은 경기 번호(?game_id=…)를 지운다 → 새로고침해도 다시 안내 화면으로 돌아가지 않는다
  try {
    const u = new URL(window.location.href);
    if (u.searchParams.has('game_id')) {
      u.searchParams.delete('game_id');
      history.replaceState(history.state, '', u.pathname + u.search + u.hash);
    }
  } catch (_) { /* 주소를 못 바꿔도 화면 동작에는 영향이 없다 */ }
  const box = document.getElementById('home-load-error');
  if (box && !box.hidden) return loadHomeData();   // 홈 데이터도 실패한 상태였다면 같이 다시 불러온다
  return null;
}
async function reloadCurrentGame(reqSeq = null) {
  const sort = document.getElementById('gd-sort').value;
  const incUnk = document.getElementById('gd-inc-unk').checked;
  const gameId = STATE.currentGameId;
  const reqNo = ++STATE._gameReqNo;
  /* 늦게 도착한 응답은 화면에 반영하지 않는다. ① 그 사이 다른 화면으로 옮겼거나(_navSeq) ② 같은 영역을 다시 요청했거나
     (정렬·'다시 시도'를 연달아 누름 → 마지막 요청만 반영) ③ 다른 경기를 열었거나 닫았을 때.
     이 확인이 없으면 이전 경기의 늦은 응답·늦은 실패 안내가 지금 보고 있는 경기를 덮는다. */
  const isStale = () => (reqSeq !== null && reqSeq !== STATE._navSeq) || reqNo !== STATE._gameReqNo || String(gameId) !== String(STATE.currentGameId);
  let data;
  try {
    data = await apiGet(`/api/games/${gameId}?sort_by=${encodeURIComponent(sort)}&include_unknown=${incUnk}`);
  } catch (err) {
    if (isStale()) return;
    renderGameLoadError(err);
    return;
  }
  if (isStale()) return;
  STATE.currentGameData = data;
  document.getElementById('game-detail-stage').classList.remove('gd-error');
  const g = data.game;
  document.getElementById('gd-breadcrumb').textContent = `${g.tournament} › ${g.team_a} vs ${g.team_b}`;
  const aW = g.score_a > g.score_b, bW = g.score_b > g.score_a;
  const noScore = !g.score_a && !g.score_b;

  const renderBox = (tname, tscore, list) => !list.length ? `
    <div class="card">
      <div class="sec-head" style="margin-bottom:6px;">
        <h3 class="sec-title">${noScore ? esc(tname) : `${esc(tname)} — ${tscore}점`}</h3>
        <span class="tag">${noScore ? '점수 미등록' : '최종 점수 등록'}</span>
      </div>
      <div class="sec-sub" style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
        <span>${noScore ? '아직 점수가 등록되지 않았어요.' : '최종 점수만 등록된 경기입니다.'} 유튜브 경기 영상을 연결하면 선수별 박스스코어·하이라이트·샷 차트가 자동 생성됩니다.</span>
        <button class="btn-primary btn-sm" onclick="switchView('upload')">이 경기 영상 등록 / AI 분석 요청 →</button>
      </div>
    </div>` : `
    <div class="card">
      <div class="sec-head">
        <h3 class="sec-title">${esc(tname)} — ${tscore}점</h3>
        <span class="sec-sub">출전 ${list.length}명 · 선수 이름 클릭 시 타임라인 이동</span>
      </div>
      <div class="tbl-wrap">
        <table class="box">
          <thead><tr><th class="l">선수</th><th>득점</th><th>야투(FG%)</th><th>3점(%)</th><th>FT(%)</th><th>리바(공/수)</th><th>어시</th><th>스틸</th><th>블록</th><th>턴오버</th><th>공헌도</th></tr></thead>
          <tbody>
            ${list.map(p => `<tr>
              <td class="l"><button class="p-link-btn" onclick="openPlayerDetail(${p.player_id}, ${g.id})"><span class="jno">#${esc(p.jersey_no)}</span>${esc(p.name_display)}</button><button class="btn-ghost btn-sm" style="height:22px;padding:0 6px;font-size:11px;margin-left:4px;" onclick="quickAddCompare(${p.player_id})">+비교</button></td>
              <td class="pts-b">${p.total_pts}</td><td>${esc(p.fg_str)}</td><td>${esc(p.fg3_str)}</td><td>${esc(p.ft_str)}</td>
              <td>${p.has_video_stats ? `${p.reb} (${p.oreb}/${p.dreb})` : `${p.reb}`}</td><td>${p.ast}</td><td>${p.stl}</td><td>${p.blk}</td><td>${p.has_video_stats || p.tov > 0 ? p.tov : '<span style="color:var(--ink-3);font-size:11px;">(준비 중)</span>'}</td><td><strong>${p.eff}</strong></td>
            </tr>`).join('')}
          </tbody>
        </table>
      </div>
    </div>`;

  // W1: 등록자가 적은 내부 메모는 공개 화면에 싣지 않는다(서버 응답에서도 빠졌다). 첨부 파일 링크만 보여 준다.
  const ssHtml = g.has_scoresheet_file ? `
    <div class="card" style="background:var(--accent-soft); border-color:#FDD4C6;">
      <div class="sec-head" style="margin-bottom:0;">
        <strong>첨부된 공식 기록지</strong>
        <a class="btn-dark btn-sm" href="/api/games/${Number(g.id)}/scoresheet/file" target="_blank" rel="noopener">기록지 파일 열기/다운로드</a>
      </div>
    </div>` : '';
  const ytOrigin = hsYtWatchUrl(g.youtube_id, g.video_start_sec);

  document.getElementById('gd-content').innerHTML = `
    <div class="card">
      <div class="gc-top">
        <span>${esc(g.game_date)} · ${esc(g.tournament)} · ${esc(g.host_region || '')}</span>
        <div style="display:flex; gap:6px; align-items:center;">
          <span class="${catTagClass(g.category)}">${esc(g.category)}</span>
          ${ytOrigin ? `<a class="btn-ghost btn-sm" href="${esc(ytOrigin)}" target="_blank" rel="noopener">유튜브 원본 ↗</a>` : ''}
        </div>
      </div>
      <div class="sb-row ${aW ? 'win' : 'lose'}"><span class="sb-team">${teamLinkHtml(g.team_a, g.category)}</span><span class="sb-score">${g.score_a}</span></div>
      <div class="sb-row ${bW ? 'win' : 'lose'}"><span class="sb-team">${teamLinkHtml(g.team_b, g.category)}</span><span class="sb-score">${g.score_b}</span></div>
      ${data.videos.length > 1 ? `<div class="sec-sub" style="margin-top:8px;">멀티앵글 영상 ${data.videos.length}개 등록됨</div>` : ''}
    </div>
    ${gameReportHtml(data)}
    ${ssHtml}
    ${bW ? renderBox(g.team_b, g.score_b, data.team_b_players) + renderBox(g.team_a, g.score_a, data.team_a_players) : renderBox(g.team_a, g.score_a, data.team_a_players) + renderBox(g.team_b, g.score_b, data.team_b_players)}
  `;
}

/* ==================== VIEW 2: 순위 · 선수 검색 ==================== */
function switchRankSub(name, btn, opts = {}) {
  STATE.rankSub = name;
  if (!opts.fromPop) navReplace({ view: 'rankings', rankSub: name });
  document.querySelectorAll('#rank-subtabs .subtab-btn').forEach(b => b.classList.remove('active'));
  if (btn) btn.classList.add('active');
  document.querySelectorAll('.rsub-pane').forEach(p => p.style.display = 'none');
  document.getElementById('rsub-' + name).style.display = 'block';
  if (name === 'players') loadPlayerRankings();
  if (name === 'teams') loadTeamRankings();
  if (name === 'shotchart') initRankShotChart();
  if (name === 'radar') initRadarCompare();
  if (name === 'regions') loadRegionRankings();
  if (name === 'official') loadOfficialRecords();
}

/* 2-2.5. 순위 탭 내 반코트 샷 차트 탐색기 (3단 종별->팀->로스터 + 빠른 검색) */
async function loadStepTeams(prefix) {
  const cat = document.getElementById(`${prefix}-cat`)?.value || '전체';
  const data = await apiGet(`/api/teams/roster?category=${encodeURIComponent(cat)}`);
  const sel = document.getElementById(`${prefix}-team`);
  if (!sel) return;
  sel.innerHTML = '<option value="">-- 팀을 고르세요 --</option>' +
    (data.teams || []).map(t => `<option value="${esc(t.team_name)}">${esc(t.team_name)} (${t.player_cnt}명 · ${esc(t.category)})</option>`).join('');
  if (prefix === 'rsc') { loadQaShowcase(); searchShotPlayers(); }
  else searchRadarPlayers();
}

async function loadStepRoster(prefix) {
  const tname = document.getElementById(`${prefix}-team`)?.value || '';
  const cat = document.getElementById(`${prefix}-cat`)?.value || '전체';
  if (!tname) {
    if (prefix === 'rsc') { loadQaShowcase(); searchShotPlayers(); }
    else searchRadarPlayers();
    return;
  }
  const data = await apiGet(`/api/teams/roster?team_name=${encodeURIComponent(tname)}&category=${encodeURIComponent(cat)}`);
  const players = data.players || [];
  if (prefix === 'rsc') {
    STATE.shotSearchPool = players;
    const curId = STATE.rankShotPlayerData?.player?.player_id;
    document.getElementById('rsc-results').innerHTML =
      `<span style="font-size:12px;font-weight:800;color:var(--ink-2);align-self:center;margin-right:4px;">${esc(tname)} 로스터:</span>` +
      players.map(p => `<button class="chip ${String(p.player_id) === String(curId) ? 'accent-active' : ''}" onclick="selectShotPlayer(${p.player_id})">#${esc(p.jersey_no)} ${esc(p.name_display)} (${p.ppg}점)</button>`).join('');
  } else {
    STATE.radarSearchResults = players;
    const pickedIds = new Set((STATE.radarPicked || []).map(p => String(p.player_id)));
    document.getElementById('radar-search-results').innerHTML =
      `<span style="font-size:12px;font-weight:800;color:var(--ink-2);align-self:center;margin-right:4px;">${esc(tname)} 로스터 (클릭해 담기):</span>` +
      players.map(p => {
        const isPicked = pickedIds.has(String(p.player_id));
        return `<button class="chip ${isPicked ? 'accent-active' : ''}" onclick="toggleRadarPlayer(${p.player_id})">${isPicked ? '✓ ' : '+ '}#${esc(p.jersey_no)} ${esc(p.name_display)} (${p.ppg}점)</button>`;
      }).join('');
  }
}

async function loadQaShowcase(forceShuffle = false) {
  try {
    if (!STATE._qaShowcaseGroups) {
      const data = await apiGet('/api/qa/showcase-players');
      STATE._qaShowcaseGroups = data.groups || [];
    }
    const groups = STATE._qaShowcaseGroups || [];
    if (!groups.length) return;

    const pickFor = (cat) => {
      if (cat && cat !== '전체') {
        const g = groups.find(x => x.category === cat);
        return { label: `${cat} · 영상과 샷 차트가 있는 선수`, list: g ? g.players.slice(0, 2) : [] };
      }
      if (forceShuffle || !STATE._qaRandPair) {
        const pool = groups.flatMap(g => g.players.map(p => ({ ...p, category: g.category })));
        for (let i = pool.length - 1; i > 0; i--) {
          const j = Math.floor(Math.random() * (i + 1));
          [pool[i], pool[j]] = [pool[j], pool[i]];
        }
        STATE._qaRandPair = pool.slice(0, 2);
      }
      return { label: '영상과 샷 차트가 있는 선수', list: STATE._qaRandPair };
    };

    const renderCompact = (mode, cat) => {
      const { label, list } = pickFor(cat);
      if (!list.length) return '';
      return `<div style="background:rgba(232,108,44,0.10); border:1px solid rgba(232,108,44,0.35); border-radius:10px; padding:8px 12px; display:flex; align-items:center; justify-content:space-between; gap:8px; flex-wrap:wrap;">
        <div style="display:flex; align-items:center; gap:7px; flex-wrap:wrap; min-width:0; max-width:100%;">
          <span style="background:#E86C2C; color:#08090C; font-size:11px; font-weight:900; padding:2px 7px; border-radius:6px; white-space:nowrap;">추천 선수</span>
          <span style="font-size:12px; font-weight:800; color:#FDBA74; white-space:nowrap;">${esc(label)}</span>
          ${list.map(p => {
            const act = mode === 'shot' ? `selectShotPlayer(${p.player_id})` : `openPlayerDetail(${p.player_id})`;
            return `<button class="chip chip-wrap" style="background:#161920; border-color:rgba(232,108,44,0.45); color:#F4F5F7; font-size:12px; padding:3px 9px;" onclick="${act}">
              ${cat === '전체' ? `<span style="color:#FB923C;font-weight:800;">[${esc(p.category)}]</span> ` : ''}${esc(p.team_name)} #${esc(p.jersey_no)} <strong>${esc(p.name_display)}</strong>
              <span style="color:#9EA5B0; font-size:11px;">(샷 ${p.shot_loc_cnt} · 영상 ${p.vid_ev_cnt})</span>
            </button>`;
          }).join('')}
        </div>
        ${cat === '전체' ? `<button class="btn-ghost btn-sm" style="height:26px;font-size:11.5px;display:inline-flex;align-items:center;gap:5px;" onclick="loadQaShowcase(true)"><img src="/static/icons/shuffle.svg" alt="다른 추천 선수 보기" width="12" height="12"><span>다른 선수</span></button>` : ''}
      </div>`;
    };

    const rpCat = document.getElementById('rp-cat')?.value || '전체';
    const rscCat = document.getElementById('rsc-cat')?.value || '전체';
    const elP = document.getElementById('qa-showcase-players');
    const elS = document.getElementById('qa-showcase-shot');
    if (elP) elP.innerHTML = renderCompact('player', rpCat);
    if (elS) elS.innerHTML = renderCompact('shot', rscCat);
  } catch (e) {}
}

async function initRankShotChart() {
  loadQaShowcase();
  await loadStepTeams('rsc');
  if (!STATE.rankShotPlayerData && STATE.shotSearchPool?.length) {
    await selectShotPlayer(STATE.shotSearchPool[0].player_id);
  }
}
function debouncedShotSearch() {
  clearTimeout(window._shotSearchT);
  window._shotSearchT = setTimeout(searchShotPlayers, 200);
}
async function searchShotPlayers() {
  const q = (document.getElementById('rsc-search')?.value || '').trim();
  const cat = document.getElementById('rsc-cat')?.value || '전체';
  const data = await apiGet(`/api/rankings/players?rank_mode=%ED%8F%89%EA%B7%A0&sort_by=%EB%93%9D%EC%A0%90%EC%88%9C&period=all&category=${encodeURIComponent(cat)}&query=${encodeURIComponent(q)}`);
  STATE.shotSearchPool = (data.players || []).slice(0, 12);
  const curId = STATE.rankShotPlayerData?.player?.player_id;
  document.getElementById('rsc-results').innerHTML = STATE.shotSearchPool.map(p => `
    <button class="chip ${String(p.player_id) === String(curId) ? 'accent-active' : ''}" onclick="selectShotPlayer(${p.player_id})">
      ${esc(p.team_name)} #${esc(p.jersey_no)} ${esc(p.name_display)} (${p.ppg}점)
    </button>`).join('') || '<span class="sec-sub">검색 결과가 없습니다. 다른 이름이나 팀명을 입력해 보세요.</span>';
}
async function selectShotPlayer(pid) {
  const data = await fetchPlayerDetail(pid);
  STATE.rankShotPlayerData = data;
  const p = data.player;
  document.getElementById('rsc-selected-label').innerHTML =
    `선택된 선수: <span style="color:var(--accent);">#${esc(p.jersey_no)} ${esc(p.name_display)}</span> (${esc(p.team_name)} · ${esc(p.category)})${proBadgeHtml(p)}`;
  renderRankShotChart();
  if (document.getElementById('rsc-team')?.value) {
    loadStepRoster('rsc');
  } else {
    searchShotPlayers();
  }
}
function renderRankShotChart() {
  const data = STATE.rankShotPlayerData;
  if (!data) return;
  const stype = document.getElementById('rsc-type').value;
  let evs = shotEventsOf(data).filter(e => ['2점','2점실패','3점','3점실패'].includes(e.event_type));
  if (stype === '2pt') evs = evs.filter(e => e.event_type.startsWith('2점'));
  if (stype === '3pt') evs = evs.filter(e => e.event_type.startsWith('3점'));
  renderShotChartInto(evs, 'rsc-svg-mount', 'rsc-zone-table', data.player);
}
function openSelectedRankShotPlayer() {
  const pid = STATE.rankShotPlayerData?.player?.player_id;
  if (pid) openPlayerDetail(parseInt(pid, 10));
}

async function loadPlayerRankings(append = false) {
  if (!append) loadQaShowcase();
  const mode = document.getElementById('rp-mode').value;
  const sort = document.getElementById('rp-sort').value;
  syncRankStatTabs(sort);
  const cat = document.getElementById('rp-cat').value;
  const sido = document.getElementById('rp-sido').value;
  const query = document.getElementById('rp-query').value.trim();
  const reqPeriod = STATE.rankPeriod || 'current';
  const selMinG = parseInt(document.getElementById('rp-min-games')?.value || '5', 10);
  // 이름·팀 직접 검색 시에는 1경기 선수도 찾을 수 있도록 자동 완화 (잠정 배지 표기)
  const minGames = query ? 1 : (reqPeriod === '30d' ? Math.min(selMinG, 2) : selMinG);
  const limit = 30;
  const offset = append ? (STATE.allRankedPlayers || []).length : 0;
  const data = await apiGet(`/api/rankings/players?rank_mode=${encodeURIComponent(mode)}&sort_by=${encodeURIComponent(sort)}&category=${encodeURIComponent(cat)}&sido=${encodeURIComponent(sido)}&period=${encodeURIComponent(reqPeriod)}&min_games=${minGames}&query=${encodeURIComponent(query)}&limit=${limit}&offset=${offset}`);
  // W1: 기본('current') 요청은 서버가 정한 실제 시즌으로 제목·칩·안내를 그린다(새해 초에는 직전 시즌으로 넘어간다).
  const period = reqPeriod === 'current' ? String(data.period || kstYear()) : reqPeriod;
  syncRankSeasonNote(reqPeriod, period, data);
  STATE.allRankedPlayers = append ? [...(STATE.allRankedPlayers || []), ...data.players] : data.players;
  const avg = mode === '평균';
  const pLbl = isSeasonPeriod(period)
    ? (period === String(kstYear()) ? `${period} 시즌 현역` : `${period} 시즌`)
    : (period === '30d'
      ? (data.window && data.window.from ? `최근 30일 (${data.window.from.slice(5)} ~ ${data.window.to.slice(5)})` : '최근 30일')
      : '역대 전체(PRO 포함)');
  const qLbl = minGames >= 5 ? ' · 공식 순위(5경기 이상)' : ' · 잠정 기록(1~4경기) 포함';
  document.getElementById('rp-summary').textContent = `[${pLbl}${qLbl}] 검색된 선수 ${data.total.toLocaleString()}명 (${STATE.allRankedPlayers.length}명 표시 · 클릭 시 개인 타임라인 이동)`;
  const remain = Math.max(0, data.total - STATE.allRankedPlayers.length);
  if (!STATE.allRankedPlayers.length) {
    const hint = (isSeasonPeriod(period) && period === String(kstYear()) && !query)
      ? `아직 ${period} 시즌 기준을 채운 선수가 없습니다. 오른쪽 기준을 '전체 보기'로 바꾸거나 ${Number(period) - 1} 시즌을 선택해 보세요.`
      : '조건에 맞는 선수가 없습니다. 기간·종별·지역 조건을 바꿔 보세요.';
    document.getElementById('rp-table-wrap').innerHTML = `<div class="sec-sub" style="padding:22px; text-align:center;">${esc(hint)}</div>`;
    return;
  }
  // 부문별 6관왕: 블록·3점슛 부문은 기본 표에 없는 열이라 순위 기준 열을 하나 더 보여 준다
  const extraCol = { '블록순': [avg ? '평균블록' : '블록', p => (avg ? nz(p.bpg) : nz(p.blk))], '3점슛순': [avg ? '평균3점슛' : '3점슛 성공', p => (avg ? nz(p.fg3_pg) : nz(p.fg3))] }[sort] || null;
  const hot = k => (RANK_SORT_HOT_COL[sort] === k ? ' class="rank-hot"' : '');
  document.getElementById('rp-table-wrap').innerHTML = `
    <table class="box">
      <thead><tr><th>순위</th><th class="l">선수</th><th class="l">소속팀</th><th>종별</th><th>경기</th>${extraCol ? `<th class="rank-hot">${extraCol[0]}</th>` : ''}<th${hot('pts')}>${avg?'평균득점':'득점'}</th><th>야투</th><th>3점</th><th>FT</th><th${hot('reb')}>${avg?'평균리바':'리바'}</th><th${hot('ast')}>${avg?'평균어시':'어시'}</th><th${hot('stl')}>${avg?'평균스틸':'스틸'}</th><th>${avg?'평균공헌도':'공헌도'}</th></tr></thead>
      <tbody>
        ${STATE.allRankedPlayers.map((p, i) => `<tr>
          <td><strong>${i + 1}위</strong></td>
          <td class="l">
            <button class="p-link-btn" onclick="openPlayerDetail(${p.player_id})"><span class="jno">#${esc(p.jersey_no)}</span>${esc(p.name_display)}</button>${proBadgeHtml(p)}
            <button class="btn-ghost btn-sm" style="height:22px;padding:0 6px;font-size:11px;margin-left:4px;" onclick="quickAddCompare(${p.player_id})">+비교</button>
            ${favPlayerBtnHtml(p.player_id, true)}
          </td>
          <td class="l"><strong>${esc(p.team_name)}</strong> <span style="color:var(--ink-3);font-size:11px;">${esc(p.region_full)}</span></td>
          <td><span class="${catTagClass(p.category)}">${esc(p.category)}</span></td>
          <td>${p.games_played}${p.games_played < 5 ? ' <span class="tag" style="font-size:10px;padding:1px 4px;background:#FEF3C7;color:#B45309;">잠정</span>' : ''}</td>
          ${extraCol ? `<td class="rank-hot"><strong>${extraCol[1](p)}</strong></td>` : ''}
          <td class="pts-b">${avg ? p.ppg : p.total_pts}</td>
          <td>${esc(p.fg_str)}</td><td>${esc(p.fg3_str)}</td><td>${esc(p.ft_str)}</td>
          <td${hot('reb')}>${avg ? p.rpg : p.reb}</td><td${hot('ast')}>${avg ? p.apg : p.ast}</td><td${hot('stl')}>${avg ? p.spg : p.stl}</td>
          <td><strong>${avg ? p.eff_pg : p.eff}</strong></td>
        </tr>`).join('')}
      </tbody>
    </table>
    ${data.has_more ? `<div style="text-align:center; padding:12px;"><button class="btn-ghost" style="min-width:220px;" onclick="loadPlayerRankings(true)">선수 30명 더보기 (남은 ${remain.toLocaleString()}명)</button></div>` : ''}`;
}

/* Batch C: 부문별 6관왕 탭(득점·리바운드·어시스트·스틸·블록·3점슛). 정렬 셀렉트(#rp-sort)와 항상 같은 값을 가리킨다. */
const RANK_SORT_HOT_COL = { '득점순': 'pts', '리바운드순': 'reb', '어시스트순': 'ast', '스틸순': 'stl' };
const RANK_STAT_SORTS = { ppg: '득점순', rpg: '리바운드순', apg: '어시스트순', spg: '스틸순', bpg: '블록순', tpm: '3점슛순' };
function syncRankStatTabs(sort) {
  document.querySelectorAll('#rp-stat-tabs [data-hs-act="rankStat"]').forEach(b => {
    const on = b.dataset.sort === sort;
    b.classList.toggle('accent-active', on);
    b.setAttribute('aria-selected', String(on));
  });
}
function setRankStat(sort) {
  const sel = document.getElementById('rp-sort');
  if (!sel || !Array.from(sel.options).some(o => o.value === sort)) return null;
  sel.value = sort;
  return loadPlayerRankings();   // 첫 페이지부터 다시 조회
}
/* 선수 상세의 순위 뱃지 클릭 → 그 종별·부문의 역대 전체 랭킹으로 이동 */
function goStatRanking(sortKey, cat) {
  const sort = RANK_STAT_SORTS[sortKey] || sortKey;
  const setVal = (id, v) => {
    const el = document.getElementById(id);
    if (el && Array.from(el.options || []).some(o => o.value === v)) el.value = v;
  };
  setVal('rp-sort', sort);
  setVal('rp-mode', '평균');
  setVal('rp-cat', cat || '전체');
  setVal('rp-sido', '전체');
  const q = document.getElementById('rp-query');
  if (q) q.value = '';
  STATE.rankPeriod = 'all';
  renderSeasonControls();
  const subBtn = Array.from(document.querySelectorAll('#rank-subtabs .subtab-btn')).find(b => (b.getAttribute('onclick') || '').includes("'players'"));
  switchView('rankings', { silent: true });
  navPush({ view: 'rankings', rankSub: 'players' });
  if (subBtn) switchRankSub('players', subBtn);
  else loadPlayerRankings();
}

async function loadTeamRankings(perCatLimit = 8) {
  const cat = document.getElementById('rt-cat').value;
  const sido = document.getElementById('rt-sido').value;
  const rawRule = String(document.getElementById('rt-min-games')?.value || '5:2');
  const [mgStr, mtStr] = rawRule.split(':');
  const minGames = parseInt(mgStr || '5', 10);
  const minTours = parseInt(mtStr || '2', 10);
  const lim = (cat && cat !== '전체') ? 50 : perCatLimit;
  const data = await apiGet(`/api/rankings/teams?category=${encodeURIComponent(cat)}&sido=${encodeURIComponent(sido)}&per_cat_limit=${lim}&min_games=${minGames}&min_tournaments=${minTours}`);
  document.getElementById('rt-groups').innerHTML = data.groups.map((grp) => `
    <div style="margin-bottom:18px;">
      <div class="sec-head" style="margin-bottom:8px;">
        <strong style="font-size:15px;">${esc(grp.category)} (${grp.total_teams || grp.teams.length}팀)</strong>
        ${grp.has_more ? `<button class="btn-ghost btn-sm" data-hs-act="teamRankCat" data-cat="${esc(grp.category)}">전체 ${grp.total_teams}팀 보기 ›</button>` : ''}
      </div>
      <div class="tbl-wrap">
        <table class="box">
          <thead><tr><th>순위</th><th class="l">팀명</th><th class="l">지역</th><th>대회</th><th>경기</th><th>승-패</th><th>승률</th><th>보정 승률</th><th>득실차</th></tr></thead>
          <tbody>
            ${grp.teams.map((t, i) => {
              const tCnt = t.tournaments || 1;
              const isProv = (t.games < 5 || tCnt < 2);
              const badge = tCnt < 2
                ? ' <span class="tag orange" style="font-size:10px;padding:1px 5px;">단일대회</span>'
                : (t.games < 5 ? ' <span class="tag orange" style="font-size:10px;padding:1px 5px;">잠정</span>' : '');
              const pwr = t.power_win_rate != null ? t.power_win_rate : ((t.wins + 2) / (Math.max(1, t.games) + 4) * 100).toFixed(1);
              return `<tr>
              <td><strong>${i + 1}위</strong></td>
              <td class="l"><button class="p-link-btn" data-hs-act="teamPage" data-team="${esc(t.team_name)}" data-cat="${esc(grp.category)}" title="팀 전용 페이지 보기"><strong>${esc(t.display_team_name || t.team_name)}</strong></button>${favTeamBtnHtml(t.team_name, grp.category, true)}</td>
              <td class="l">${esc(t.region_full)}</td>
              <td>${tCnt}대회${isProv ? badge : ''}</td>
              <td>${t.games}</td><td>${t.wins}승 ${t.losses}패</td>
              <td>${t.win_rate}%</td>
              <td class="pts-b" title="보정 승률 = (승+2)/(경기+4)">${pwr}%</td>
              <td>${t.pt_diff > 0 ? '+' : ''}${t.pt_diff}</td>
            </tr>`;
            }).join('')}
          </tbody>
        </table>
      </div>
    </div>
  `).join('') || '<div class="sec-sub">조건에 맞는 팀 순위가 없습니다. (단일대회 팀을 보려면 상단 기준을 변경해 보세요)</div>';
}

/* 6각 레이더 차트 비교 (검색 자동완성 + 최대 4명 칩 선택 방식) */
const RADAR_COLORS = ['#E86C2C', '#60A5FA', '#34D399', '#A78BFA'];

/* Phase 5: 레이더 축 최대값을 고정값(득점 35 등) 대신 종별 또래 기준(axis_max) 또는 선택 선수 기록에 맞춘다.
   → 유소년 선수의 도형이 성인 기준 축 때문에 점처럼 작아지지 않는다. */
const RADAR_AXIS_FLOOR = { ppg: 6, rpg: 4, apg: 2, spg: 2, eff_pg: 8 };
const NICE_STEPS = [1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 20, 25, 30, 35, 40, 50, 60, 80, 100];
function niceCeil(v) {
  const n = nz(v);
  for (const s of NICE_STEPS) if (n <= s) return s;
  return Math.ceil(n / 50) * 50;
}
function rememberPeerAxis(data) {
  const pp = data && data.peer_percentiles;
  if (!pp || !pp.category || !pp.axis_max) return;
  STATE.peerAxisByCat = STATE.peerAxisByCat || {};
  STATE.peerAxisByCat[pp.category] = pp.axis_max;
}
function radarAxisScale(picked) {
  const cats = [...new Set(picked.map(p => p.category || ''))];
  const peerAxis = (cats.length === 1 && cats[0]) ? (STATE.peerAxisByCat || {})[cats[0]] : null;
  const max = { fg_pct_val: 100 };
  Object.keys(RADAR_AXIS_FLOOR).forEach(k => {
    const top = Math.max(0, ...picked.map(p => nz(p[k])));
    const peerMax = peerAxis ? nz(peerAxis[k]) : 0;
    max[k] = peerMax > 0
      ? Math.max(peerMax, niceCeil(top))                       // 같은 종별: 또래 기준 축(넘치면 그만큼만 확대)
      : Math.max(RADAR_AXIS_FLOOR[k], niceCeil(top * 1.25));   // 종별 혼합·기준 미확인: 선택 선수 기록에 맞춘 동적 축
  });
  return { max, note: peerAxis ? `${cats[0]} 또래 상위권 기준 축` : '선택한 선수 기록에 맞춘 자동 축' };
}

/* C8: 비교함에 담는 선수 객체의 스탯 필드를 숫자로 정규화한다(신규 선수·실시간 집계 경로의 누락 필드 → 0). */
function normalizeComparePlayer(p) {
  if (!p) return p;
  const gp = Math.max(1, nz(p.games_played, 0));
  const perGame = (avgKey, totalKey) => (p[avgKey] !== undefined && p[avgKey] !== null)
    ? nz(p[avgKey])
    : Math.round((nz(p[totalKey]) / gp) * 10) / 10;
  const fgAtt = nz(p.fg_att);
  return {
    ...p,
    jersey_no: p.jersey_no ?? '',
    name_display: p.name_display || '미등록',
    team_name: p.team_name || '',
    games_played: nz(p.games_played),
    ppg: perGame('ppg', 'total_pts'),
    rpg: perGame('rpg', 'reb'),
    apg: perGame('apg', 'ast'),
    spg: perGame('spg', 'stl'),
    bpg: perGame('bpg', 'blk'),
    eff_pg: perGame('eff_pg', 'eff'),
    fg_pct_val: (p.fg_pct_val !== undefined && p.fg_pct_val !== null)
      ? nz(p.fg_pct_val)
      : (fgAtt > 0 ? Math.round((nz(p.fg_made) / fgAtt) * 1000) / 10 : 0),
  };
}

/* D1: 비교 대상 선수를 ID로 직접 찾는다. (통산 상위 30명 목록에 없으면 엉뚱한 1위 선수가 올라가던 문제 수정)
   현재 열려 있는 선수 → 이미 받아 둔 목록 → 선수 상세 API 순서로 조회한다. */
async function resolveComparePlayer(pid) {
  if (!pid) return null;
  const same = p => p && String(p.player_id) === String(pid);
  const cur = STATE.currentPlayerData && STATE.currentPlayerData.player;
  let p = same(cur) ? cur
    : ((STATE.radarPicked || []).find(same)
      || (STATE.allRankedPlayers || []).find(same)
      || (STATE.allTimePlayers || []).find(same)
      || (STATE.proPlayers || []).find(same));
  if (!p) {
    try { const d = await fetchPlayerDetail(pid); rememberPeerAxis(d); p = d.player; } catch (_) { p = null; }
  }
  return p ? normalizeComparePlayer(p) : null;
}

async function initRadarCompare(opts = {}) {
  if (typeof opts !== 'object' || opts === null) opts = {};
  const targetPid = opts.targetPid || null;
  await loadProRosterPanel();
  // D2: 이미 담아 둔 비교함은 절대 덮어쓰지 않는다.
  let picked = (STATE.radarPicked || []).map(normalizeComparePlayer);
  const firstPro = (STATE.proPlayers && STATE.proPlayers[0]) ? normalizeComparePlayer(STATE.proPlayers[0]) : null;

  if (targetPid) {
    const target = await resolveComparePlayer(targetPid);
    if (target) {
      const rest = picked.filter(p => String(p.player_id) !== String(target.player_id));
      // 비교함에 프로 선배가 한 명도 없을 때만 대표 프로 선배 1명을 함께 올린다.
      const needPro = firstPro && !target.pro_badge && !rest.some(p => p.pro_badge);
      picked = [target, ...(needPro ? [firstPro] : []), ...rest].slice(0, 4);
    } else {
      toast('선수 정보를 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.');
    }
  } else if (!picked.length) {
    // 비교함이 비어 있을 때만 예시(프로 선배 + 득점 상위 선수)를 채운다.
    if (!STATE.allTimePlayers.length) {
      try {
        const allData = await apiGet('/api/rankings/players?rank_mode=%ED%8F%89%EA%B7%A0&sort_by=%EB%93%9D%EC%A0%90%EC%88%9C&period=all');
        STATE.allTimePlayers = allData.players || [];
      } catch (_) { STATE.allTimePlayers = []; }
    }
    const pool = STATE.allTimePlayers.map(normalizeComparePlayer);
    if (opts.proPreset && firstPro) {
      const second = pool.find(p => String(p.player_id) !== String(firstPro.player_id));
      picked = [firstPro, ...(second ? [second] : [])];
    } else {
      picked = pool.slice(0, 2);
    }
  }
  STATE.radarPicked = picked;
  renderRadarChips();
  drawRadar();
  loadProRosterPanel();
  await loadStepTeams('radar');
}

/* 어디서나 [+비교] 버튼으로 비교함에 담기 + 하단 플로팅 트레이 */
async function quickAddCompare(pid) {
  STATE.radarPicked = STATE.radarPicked || [];
  if (STATE.radarPicked.some(p => String(p.player_id) === String(pid))) {
    toast('이미 비교함에 담겨 있는 선수입니다.');
    updateFloatingCompareBar();
    return;
  }
  if (STATE.radarPicked.length >= 4) {
    toast('비교함은 최대 4명까지 담을 수 있습니다.');
    updateFloatingCompareBar();
    return;
  }
  let p = (STATE.allRankedPlayers || []).find(x => String(x.player_id) === String(pid))
    || (STATE.allTimePlayers || []).find(x => String(x.player_id) === String(pid));
  if (!p) {
    const d = await fetchPlayerDetail(pid);
    rememberPeerAxis(d);
    p = d.player;
  }
  if (p) {
    p = normalizeComparePlayer(p);
    STATE.radarPicked.push(p);
    toast(`${p.team_name} #${p.jersey_no} ${p.name_display} 비교함에 담김! (${STATE.radarPicked.length}/4)`);
    renderRadarChips();
    updateFloatingCompareBar();
  }
}

function updateFloatingCompareBar() {
  const bar = document.getElementById('floating-compare-bar');
  if (!bar) return;
  const list = STATE.radarPicked || [];
  if (!list.length || STATE.view === 'rankings' && document.getElementById('rsub-radar')?.style.display === 'block') {
    bar.style.display = 'none';
    return;
  }
  bar.style.display = 'flex';
  const names = list.map(p => `#${p.jersey_no} ${p.name_display}`).join(', ');
  document.getElementById('fcb-text').textContent = `비교함 (${list.length}/4): ${names}`;
}

function goCompareFromTray() {
  document.getElementById('floating-compare-bar').style.display = 'none';
  switchView('rankings');
  const radarBtn = Array.from(document.querySelectorAll('#rank-subtabs .subtab-btn')).find(b => b.textContent.includes('레이더'));
  if (radarBtn) {
    document.querySelectorAll('#rank-subtabs .subtab-btn').forEach(b => b.classList.remove('active'));
    radarBtn.classList.add('active');
    document.querySelectorAll('.rsub-pane').forEach(p => p.style.display = 'none');
    document.getElementById('rsub-radar').style.display = 'block';
  }
  renderRadarChips();
  drawRadar();
  loadStepTeams('radar');
}

function debouncedRadarSearch() {
  clearTimeout(window._radarSearchT);
  window._radarSearchT = setTimeout(searchRadarPlayers, 200);
}

async function searchRadarPlayers() {
  const q = (document.getElementById('radar-search')?.value || '').trim();
  const cat = document.getElementById('radar-cat')?.value || '전체';
  const data = await apiGet(`/api/rankings/players?rank_mode=%ED%8F%89%EA%B7%A0&sort_by=%EB%93%9D%EC%A0%90%EC%88%9C&period=all&category=${encodeURIComponent(cat)}&query=${encodeURIComponent(q)}`);
  STATE.radarSearchResults = (data.players || []).slice(0, 12);
  const pickedIds = new Set((STATE.radarPicked || []).map(p => String(p.player_id)));
  document.getElementById('radar-search-results').innerHTML = STATE.radarSearchResults.map(p => {
    const isPicked = pickedIds.has(String(p.player_id));
    const proTag = p.pro_badge ? `[PRO] ` : '';
    return `<button class="chip ${isPicked ? 'accent-active' : ''}" onclick="toggleRadarPlayer(${p.player_id})">
      ${isPicked ? '✓ ' : '+ '}${esc(proTag)}${esc(p.team_name)} #${esc(p.jersey_no)} ${esc(p.name_display)} (${p.ppg}점)
    </button>`;
  }).join('') || '<span class="sec-sub">검색 결과가 없습니다.</span>';
}

function toggleRadarPlayer(pid) {
  STATE.radarPicked = STATE.radarPicked || [];
  const idx = STATE.radarPicked.findIndex(p => String(p.player_id) === String(pid));
  if (idx >= 0) {
    STATE.radarPicked.splice(idx, 1);
  } else {
    if (STATE.radarPicked.length >= 4) {
      toast('최대 4명까지 비교할 수 있습니다. 기존 선수를 ×로 빼고 추가해 주세요.');
      return;
    }
    const found = (STATE.radarSearchResults || []).find(p => String(p.player_id) === String(pid))
      || (STATE.allTimePlayers || []).find(p => String(p.player_id) === String(pid));
    if (found) STATE.radarPicked.push(normalizeComparePlayer(found));
  }
  renderRadarChips();
  drawRadar();
  searchRadarPlayers();
}

function removeRadarPlayer(pid) {
  STATE.radarPicked = (STATE.radarPicked || []).filter(p => String(p.player_id) !== String(pid));
  renderRadarChips();
  drawRadar();
  searchRadarPlayers();
}

function clearRadarSelection() {
  STATE.radarPicked = [];
  renderRadarChips();
  drawRadar();
  searchRadarPlayers();
  updateFloatingCompareBar();
}

function renderRadarChips() {
  const list = STATE.radarPicked || [];
  const box = document.getElementById('radar-selected-chips');
  if (!list.length) {
    box.innerHTML = '<span class="sec-sub">아래 검색창에서 비교할 선수를 클릭해 추가하세요 (최대 4명)</span>';
    return;
  }
  box.innerHTML = list.map((p, i) => `
    <span style="display:inline-flex;align-items:center;gap:6px;padding:5px 10px;border-radius:99px;background:var(--surface-sub);color:var(--ink);border:1.5px solid ${RADAR_COLORS[i]};font-size:12.5px;font-weight:800;">
      <i style="width:9px;height:9px;border-radius:50%;background:${RADAR_COLORS[i]};display:inline-block;"></i>
      ${esc(p.team_name)} #${esc(p.jersey_no)} ${esc(p.name_display)}${proBadgeHtml(p)}
      <button onclick="removeRadarPlayer(${p.player_id})" style="border:0;background:transparent;cursor:pointer;font-weight:900;color:var(--ink-3);padding:0 2px;">×</button>
    </span>`).join('');
}

function drawRadar() {
  const picked = STATE.radarPicked || [];
  if (!picked.length) {
    document.getElementById('radar-svg-wrap').innerHTML = '<div class="sec-sub" style="padding:40px 12px;">비교할 선수를 1명 이상 선택해 주세요.</div>';
    document.getElementById('radar-table-wrap').innerHTML = '';
    return;
  }
  const scale = radarAxisScale(picked);
  const axes = [
    { k: 'ppg', lbl: '득점' },
    { k: 'fg_pct_val', lbl: '야투%' },
    { k: 'rpg', lbl: '리바운드' },
    { k: 'apg', lbl: '어시스트' },
    { k: 'spg', lbl: '스틸' },
    { k: 'eff_pg', lbl: '공헌도' },
  ].map(ax => ({ ...ax, max: scale.max[ax.k] || 1 }));
  const colors = RADAR_COLORS;
  const cx = 160, cy = 155, r = 105;
  const pt = (idx, ratio) => {
    const a = (-90 + idx * 60) * Math.PI / 180;
    return [cx + Math.cos(a) * r * ratio, cy + Math.sin(a) * r * ratio];
  };
  let grid = [0.25, 0.5, 0.75, 1].map(lv => `<polygon points="${axes.map((_, i) => pt(i, lv).join(',')).join(' ')}" fill="none" stroke="#E5E8EB"/>`).join('');
  let labels = axes.map((ax, i) => {
    const [x, y] = pt(i, 1.18);
    return `<text x="${x}" y="${y}" text-anchor="middle" font-size="11.5" font-weight="700" fill="#4B5563">${ax.lbl}<tspan x="${x}" dy="11" font-size="9" font-weight="500" fill="#9CA3AF">최대 ${ax.max}</tspan></text>`;
  }).join('');
  let polys = picked.map((p, pi) => {
    const pts = axes.map((ax, i) => pt(i, Math.min(1, Math.max(0.08, (Number(p[ax.k]) || 0) / ax.max))).join(',')).join(' ');
    return `<polygon points="${pts}" fill="${colors[pi]}28" stroke="${colors[pi]}" stroke-width="2.2"/>`;
  }).join('');
  document.getElementById('radar-svg-wrap').innerHTML = `
    <svg viewBox="0 0 320 310" style="width:100%; max-width:340px;">${grid}${polys}${labels}</svg>
    <div style="display:flex; justify-content:center; gap:12px; flex-wrap:wrap; font-size:12px; font-weight:700;">
      ${picked.map((p, i) => `<span style="color:${colors[i]};">● ${esc(p.team_name)} #${esc(p.jersey_no)} ${esc(p.name_display)}</span>`).join('')}
    </div>
    <div class="sec-sub" style="margin-top:6px; font-size:11.5px;">축 기준: ${esc(scale.note)}</div>`;
  document.getElementById('radar-table-wrap').innerHTML = `
    <table class="box">
      <thead><tr><th class="l">선수</th><th>평균득점</th><th>야투%</th><th>리바</th><th>어시</th><th>스틸</th><th>공헌도</th></tr></thead>
      <tbody>${picked.map(p => `<tr><td class="l"><strong>${esc(p.team_name)} #${esc(p.jersey_no)} ${esc(p.name_display)}</strong>${proBadgeHtml(p)}</td><td class="pts-b">${nz(p.ppg)}</td><td>${nz(p.fg_pct_val)}%</td><td>${nz(p.rpg)}</td><td>${nz(p.apg)}</td><td>${nz(p.spg)}</td><td><strong>${nz(p.eff_pg)}</strong></td></tr>`).join('')}</tbody>
    </table>`;
}

async function loadRegionRankings() {
  const level = document.getElementById('rr-level').value;
  const cat = document.getElementById('rr-cat').value;
  const data = await apiGet(`/api/rankings/regions?level=${encodeURIComponent(level)}&category=${encodeURIComponent(cat)}`);
  document.getElementById('rr-table-wrap').innerHTML = `
    <table class="box">
      <thead><tr><th>순위</th><th class="l">지역</th><th>팀 수</th><th>경기 수</th><th>승률</th><th>평균득점</th><th class="l">대표 팀</th><th class="l">지역 최다 득점자</th></tr></thead>
      <tbody>${data.regions.map((r, i) => `<tr><td><strong>${i+1}위</strong></td><td class="l"><strong>${esc(r.region_full)}</strong></td><td>${r.team_count}</td><td>${r.total_games}</td><td class="pts-b">${r.win_rate}%</td><td>${r.avg_pts}</td><td class="l">${esc(r.top_team)}</td><td class="l">${esc(r.region_mvp)}</td></tr>`).join('')}</tbody>
    </table>`;
}

/* W1: 공식 기록은 한 번에 100건씩 받는다(예전: 1만여 건 5.2MB · 화면 요소 16만 개를 한꺼번에 그렸다). */
const OFFICIAL_PAGE_SIZE = 100;
function officialRowHtml(o) {
  return `<tr><td class="l"><strong>${esc(o.team_name)}</strong></td><td>#${esc(o.jersey_no)}</td><td class="l"><strong>${esc(o.player_name)}</strong></td><td class="l">${esc(o.league_name)}</td><td>${nz(o.games)}</td><td class="pts-b">${nz(o.pts)} (${nz(o.ppg)})</td><td>${nz(o.reb)}</td><td>${nz(o.ast)}</td><td>${nz(o.stl)}</td></tr>`;
}
function officialMoreHtml(shown, total, hasMore) {
  const remain = Math.max(0, total - shown);
  return `<span>전체 ${total.toLocaleString()}건 중 ${shown.toLocaleString()}건 표시</span>` +
    (hasMore ? `<button class="btn-ghost" type="button" data-hs-act="officialMore">${Math.min(OFFICIAL_PAGE_SIZE, remain)}건 더 보기 (남은 ${remain.toLocaleString()}건)</button>` : '');
}
async function loadOfficialRecords(append = false) {
  const q = document.getElementById('ro-q').value.trim();
  const st = STATE.official || (STATE.official = { q: '', shown: 0, seq: 0 });
  if (append && st.q !== q) append = false;          // 검색어가 바뀌었으면 처음부터
  const offset = append ? st.shown : 0;
  const seq = ++st.seq;
  const data = await apiGet(`/api/official-records?query=${encodeURIComponent(q)}&limit=${OFFICIAL_PAGE_SIZE}&offset=${offset}`);
  if (seq !== st.seq) return;                        // 더 늦게 보낸 요청이 이미 화면을 그렸다
  const wrap = document.getElementById('ro-table-wrap');
  const records = data.records || [];
  const total = Number(data.total) || 0;
  st.q = q;
  st.shown = offset + records.length;
  const tbody = append ? wrap.querySelector('tbody') : null;
  const more = append ? wrap.querySelector('.list-more-row') : null;
  if (tbody && more) {
    tbody.insertAdjacentHTML('beforeend', records.map(officialRowHtml).join(''));
    more.innerHTML = officialMoreHtml(st.shown, total, Boolean(data.has_more));
    return;
  }
  if (!records.length) {
    wrap.innerHTML = '<div class="sec-sub" style="padding:22px; text-align:center;">조건에 맞는 공식 기록이 없습니다. 검색어를 바꿔 보세요.</div>';
    return;
  }
  wrap.innerHTML = `
    <table class="box">
      <thead><tr><th class="l">팀</th><th>등번호</th><th class="l">선수명</th><th class="l">공식 리그</th><th>경기</th><th>득점(평균)</th><th>리바</th><th>어시</th><th>스틸</th></tr></thead>
      <tbody>${records.map(officialRowHtml).join('')}</tbody>
    </table>
    <div class="list-more-row">${officialMoreHtml(st.shown, total, Boolean(data.has_more))}</div>`;
}

/* ==================== VIEW 3: 선수 상세 & 4대 프로 스튜디오 ==================== */
/* Phase 5: 같은 종별 또래 대비 백분위. 표본이 충분할 때(reliable)만 보여 준다. */
function peerBadgeText(pp) {
  if (!pp || !pp.reliable) return '';
  const eff = nz(pp.top_pct && pp.top_pct.eff, 100);
  if (eff <= 50) return `${pp.category} 또래 상위 ${eff}%`;
  if (pp.best && nz(pp.best.top_pct, 100) <= 50) return `${pp.category} 또래 ${pp.best.label} 상위 ${pp.best.top_pct}%`;
  return '';
}
/* Batch C: 같은 종별 내 부문별 전국 순위 뱃지. 상위 20위 안에 든 부문만 순위가 높은 것부터 보여 준다. */
function statRankBadgeHtml(sr) {
  if (!sr || !sr.qualified) return '';
  const top = nz(sr.badge_top, 20);
  const items = ['ppg_rank', 'rpg_rank', 'apg_rank', 'spg_rank', 'bpg_rank', 'tpm_rank']
    .filter(k => sr[k] != null && Number(sr[k]) >= 1 && Number(sr[k]) <= top)
    .map(k => ({ rank: Number(sr[k]), label: (sr.labels && sr.labels[k]) || k, sort: (sr.sort_keys && sr.sort_keys[k]) || 'ppg' }))
    .sort((a, b) => a.rank - b.rank);
  if (!items.length) return '';
  const catShort = String(sr.category || '').replace(/^유소년\s*/, '');
  const chips = items.map((it, i) =>
    `<button type="button" class="srb-item ${it.rank <= 3 ? 'top3' : ''}" data-hs-act="statRankGo" data-sort="${esc(it.sort)}" data-cat="${esc(sr.category)}">${esc(it.label)}${i === 0 ? ' 전국' : ''} ${it.rank}위</button>`
  ).join('<span class="srb-dot" aria-hidden="true">·</span>');
  return `<div class="stat-rank-badge" title="${esc(sr.basis || '')} (${nz(sr.pool_count).toLocaleString()}명 중)">
      <span class="srb-ico" aria-hidden="true">🏅</span><strong class="srb-cat">${esc(catShort)}</strong>${chips}
    </div>`;
}
function peerPercentileHtml(pp) {
  if (!pp || !pp.reliable || !pp.top_pct) return '';
  const bars = ['ppg', 'rpg', 'apg', 'spg', 'eff'].map(k => {
    const top = Math.min(100, Math.max(1, nz(pp.top_pct[k], 100)));
    const strong = top <= 30;
    const label = (pp.labels && pp.labels[k]) || k;
    return `<div style="flex:1 1 150px; min-width:136px;">
        <div style="display:flex; justify-content:space-between; align-items:baseline; gap:6px; font-size:12px;">
          <span style="font-weight:700; color:var(--ink-2);">${esc(label)} <span style="font-weight:500; color:var(--ink-3);">${nz(pp.values && pp.values[k])}/G</span></span>
          <strong style="color:${strong ? 'var(--accent)' : 'var(--ink-2)'};">상위 ${top}%</strong>
        </div>
        <div style="height:6px; border-radius:99px; background:var(--line); overflow:hidden; margin-top:5px;" role="img" aria-label="${esc(label)} 또래 상위 ${top}%">
          <div style="width:${Math.max(4, 101 - top)}%; height:100%; border-radius:99px; background:${strong ? 'var(--accent)' : 'var(--ink-3)'};"></div>
        </div>
      </div>`;
  }).join('');
  const badge = peerBadgeText(pp);
  return `
    <div class="card" style="padding:12px 16px; margin:10px 0 14px;">
      <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; flex-wrap:wrap; margin-bottom:10px;">
        <div>
          <strong style="font-size:14px;">또래 비교 · ${esc(pp.category)}</strong>
          <div class="sec-sub" style="font-size:11.5px;">${nz(pp.min_games, 3)}경기 이상 뛴 같은 종별 선수 ${nz(pp.peer_count).toLocaleString()}명과 비교 · 통산 경기당 평균</div>
        </div>
        ${badge ? `<span class="tag tag-accent" style="font-size:12.5px; font-weight:800; padding:4px 10px;">${esc(badge)}</span>` : ''}
      </div>
      <div style="display:flex; flex-wrap:wrap; gap:12px 18px;">${bars}</div>
    </div>`;
}

/* 선수 상세가 오기 전에 먼저 그리는 상단 헤더: 목록·순위에서 이미 아는 값만 쓴다(없으면 회색 자리표시). */
function playerHeroQuickHtml(b) {
  const sk = (w, h = 14) => `<span class="pd-sk" style="width:${w}px;height:${h}px;"></span>`;
  const kpi = (val, lbl, em) => `<div class="ph-kpi${em ? ' em' : ''}"><strong>${val}</strong><span>${lbl}</span></div>`;
  return `
    <div class="player-header pd-hero-quick" aria-busy="true">
      <div class="ph-id">
        <div class="ph-jersey">${b && b.jersey_no !== '' && b.jersey_no != null ? `#${esc(b.jersey_no)}` : '#'}</div>
        <div>
          <div class="ph-meta" style="flex-wrap:wrap;gap:6px;">${b && b.team_name ? `<strong style="background:var(--surface-sub);padding:2px 8px;border-radius:6px;border:1px solid var(--line);">${esc(b.team_name)}</strong>` : sk(90)}${b && b.category ? `<span class="${catTagClass(b.category)}">${esc(b.category)}</span>` : sk(60)}</div>
          <h1 class="ph-name">${b && b.name_display ? esc(b.name_display) : sk(140, 26)}</h1>
        </div>
      </div>
      <div class="ph-kpis">
        ${kpi(b && b.ppg != null ? `${esc(b.ppg)}점` : sk(44, 20), '평균 득점', true)}
        ${kpi(sk(52, 20), '야투 (FG%)')}${kpi(sk(32, 20), '리바운드')}${kpi(sk(32, 20), '공헌도 EFF')}
      </div>
    </div>`;
}
function showPlayerSkeleton(playerId) {
  const view = document.getElementById('view-player');
  view.classList.remove('pd-error');
  view.classList.add('pd-loading');
  document.getElementById('player-hero-mount').innerHTML = playerHeroQuickHtml(HS_PLAYER_BRIEF.get(Number(playerId)) || null);
  const storyMount = document.getElementById('player-story-mount');
  if (storyMount) storyMount.innerHTML = '';   // W2: 직전 선수의 최근 폼·커리어 하이가 남지 않게
  const sk = document.getElementById('player-skeleton');
  if (sk) sk.innerHTML = `
    <div class="pd-sk-row">${'<span class="pd-sk pd-sk-chip"></span>'.repeat(6)}</div>
    <div class="card pd-sk-card">
      <div class="pd-sk-row">${'<span class="pd-sk pd-sk-tab"></span>'.repeat(3)}</div>
      <div class="pd-sk-grid">
        <span class="pd-sk pd-sk-video"></span>
        <div class="pd-sk-lines">${'<span class="pd-sk pd-sk-line"></span>'.repeat(6)}</div>
      </div>
    </div>
    <div class="card pd-sk-card"><div class="pd-sk-lines">${'<span class="pd-sk pd-sk-line"></span>'.repeat(4)}</div></div>`;
}
function showPlayerLoadError(playerId, gameId) {
  const view = document.getElementById('view-player');
  view.classList.add('pd-loading', 'pd-error');
  const sk = document.getElementById('player-skeleton');
  if (sk) sk.innerHTML = `<div class="card" style="text-align:center; padding:28px 16px;">
      <div style="font-weight:800; margin-bottom:6px;">선수 기록을 불러오지 못했습니다.</div>
      <div class="sec-sub" style="margin-bottom:12px;">네트워크 상태를 확인한 뒤 다시 시도해 주세요.</div>
      <button class="btn-primary btn-sm" type="button" data-hs-act="playerRetry" data-pid="${Number(playerId) || 0}" data-gid="${Number(gameId) || 0}">다시 시도</button>
    </div>`;
}

async function openPlayerDetail(playerId, gameId = null, opts = {}) {
  const seq = ++STATE._navSeq;
  if (!opts.fromPop) navPush({ view: 'player', playerId, playerGameId: gameId });
  const fresh = Boolean(opts.fresh) || Date.now() < HS_PLAYER_FRESH_UNTIL;
  const cached = fresh ? null : playerCachePeek(playerDetailUrl(playerId, gameId));
  if (cached) {
    // 이미 본 선수(재클릭·뒤로가기): 네트워크 없이 0ms 로 바로 그린다
    switchView('player', { silent: true });
    renderPlayerDetail(cached, gameId);
    return;
  }
  // 같은 선수를 새로 고치는 경우(피드백 저장 직후 등)는 화면을 그대로 두고 조용히 갱신한다
  const samePlayerOpen = STATE.view === 'player' && STATE.currentPlayerData
    && String(STATE.currentPlayerData.player.player_id) === String(playerId);
  if (!samePlayerOpen) {
    // 응답을 기다리지 않고 즉시 화면 전환 → 아는 정보로 헤더 + 스켈레톤
    stopPlayerVideos();
    STATE.currentPlayerData = null;
    switchView('player', { silent: true });
    showPlayerSkeleton(playerId);
  }
  let data;
  try {
    data = await fetchPlayerDetail(playerId, gameId, { fresh });
  } catch (err) {
    if (seq !== STATE._navSeq) return;
    if (!samePlayerOpen) showPlayerLoadError(playerId, gameId);
    toast('선수 기록을 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.');
    return;
  }
  if (seq !== STATE._navSeq) return;   // 그 사이 다른 화면으로 이동했으면 늦게 온 응답은 버린다(캐시에는 남는다)
  renderPlayerDetail(data, gameId);
}

function renderPlayerDetail(data, gameId = null) {
  STATE.currentPlayerData = data;
  STATE.playerStatFilter = '전체';
  rememberPeerAxis(data);
  const pview = document.getElementById('view-player');
  pview.classList.remove('pd-loading', 'pd-error');
  const skMount = document.getElementById('player-skeleton');
  if (skMount) skMount.innerHTML = '';

  const p = data.player;
  const affHtml = (p.affiliations && p.affiliations.length)
    ? p.affiliations.map(a => a.status === 'former'
        ? `<span class="tag" style="opacity:0.75;">전 소속: ${esc(a.team_name)}</span>`
        : `<strong style="background:var(--surface-sub);padding:2px 8px;border-radius:6px;border:1px solid var(--line);">${esc(a.team_name)}</strong>`
      ).join(' ')
    : teamLinkHtml(p.team_name, p.category);
  const playUpCnt = (p.play_up_games || []).length;
  const playUpHtml = playUpCnt > 0 ? `<span class="tag tag-accent">상위 종별 출전 ${playUpCnt}경기</span>` : '';
  document.getElementById('btn-admin-edit-player').style.display = STATE.adminPin ? 'inline-flex' : 'none';
  const bioBits = [];
  if (p.birth_year) bioBits.push(`${p.birth_year}년생`);
  if (p.height_cm) bioBits.push(`${p.height_cm}cm`);
  if (p.position_name) bioBits.push(p.position_name);
  const peerPct = data.peer_percentiles || null;
  const peerBadge = peerBadgeText(peerPct);
  const peerBadgeHtml = peerBadge ? `<span class="tag tag-accent" style="font-weight:800;">${esc(peerBadge)}</span>` : '';
  const bioHtml = bioBits.length
    ? `<div style="margin-top:4px; font-size:12.5px; color:var(--ink-2); font-weight:600;">${esc(bioBits.join(' · '))}${p.profile_source ? ` <span style="font-size:11px; color:var(--ink-3); font-weight:500;">(${esc(p.profile_source)})</span>` : ''}</div>`
    : '';
  document.getElementById('player-hero-mount').innerHTML = `
    <div class="player-header">
      <div class="ph-id">
        <div class="ph-jersey">#${esc(p.jersey_no)}</div>
        <div>
          <div class="ph-meta" style="flex-wrap:wrap;gap:6px;">${affHtml}<span class="${catTagClass(p.category)}">${esc(p.category)}</span><span>${esc(p.region_full)}</span>${proBadgeHtml(p)}${playUpHtml}${peerBadgeHtml}</div>
          <h1 class="ph-name">${esc(p.name_display)}</h1>
          ${bioHtml}
          ${statRankBadgeHtml(data.stat_ranks)}
        </div>
      </div>
      <div class="ph-kpis">
        <div class="ph-kpi em"><strong>${p.total_pts}점</strong><span>총 득점 (${p.ppg}/G)</span></div>
        <div class="ph-kpi"><strong>${esc(p.fg_str)}</strong><span>야투 (FG%)</span></div>
        <div class="ph-kpi"><strong>${p.reb}</strong><span>리바운드</span></div>
        <div class="ph-kpi"><strong>${p.eff}</strong><span>공헌도 EFF</span></div>
      </div>
    </div>${peerPercentileHtml(peerPct)}`;

  favOnPlayerOpened(p);

  // 공식 기록 확인 배지
  const offMount = document.getElementById('player-official-mount');
  if (data.official_records.length) {
    const o = data.official_records[0];
    offMount.innerHTML = `<div class="card" style="background:var(--green-soft); border-color:#CBEFD9; padding:12px 16px; margin-bottom:14px; font-size:13px;">
      <strong>공식 기록 확인됨</strong> (${esc(o.league_name)}) — 공식 ${o.games}경기 ${o.pts}득점 (평균 ${o.ppg}점) · ${o.reb}리바 · ${o.ast}어시 · ${o.stl}스틸
    </div>`;
  } else offMount.innerHTML = '';

  // W2: 📅 최근 폼 · 주말 리포트 / 🏆 커리어 하이 / 마일스톤 뱃지 (응답에 실린 값만 사용 — 추가 요청 0회)
  renderPlayerStory(data);
  maybeOpenRecapFromUrl(p);

  // 경기별 타임라인 선택 바 ('전체' 없이 1경기 단위 선택 — 영상 타임라인이 있는 최신 경기 기본 선택)
  const gpBox = document.getElementById('player-game-picker');
  const gl = data.game_log || [];
  const allEvsAll = data.events || [];
  const vidCountByGid = {};
  allEvsAll.forEach(ev => {
    if ((ev.timestamp_sec || 0) > 0) {
      const k = String(ev.game_id);
      vidCountByGid[k] = (vidCountByGid[k] || 0) + 1;
    }
  });
  let defaultGid = gameId ? String(gameId) : null;
  if (!defaultGid && gl.length) {
    const firstWithVid = gl.find(g => (vidCountByGid[String(g.game_id)] || 0) > 0);
    defaultGid = String((firstWithVid || gl[0]).game_id);
  }
  STATE.timelineGameId = defaultGid;

  if (gl.length > 0) {
    gpBox.style.display = 'block';
    document.getElementById('player-game-chips').innerHTML = gl.map(g => {
      const vc = vidCountByGid[String(g.game_id)] || 0;
      const vidBadge = vc > 0 ? ` · ▶${vc}` : '';
      return `<button class="chip ${String(STATE.timelineGameId) === String(g.game_id) ? 'accent-active' : ''}" data-gid="${g.game_id}" onclick="selectTimelineGame(${g.game_id}, this)">${esc(g.game_date.slice(5))} vs ${esc(g.opponent)} (${g.total_pts}점${vidBadge})</button>`;
    }).join('');
  } else {
    gpBox.style.display = 'none';
  }

  renderPlayerStatFilterButtons();
  renderPlayerTimeline();
  renderPlayerCamBar();
  // D10: 실제 영상(유튜브 ID)이 있는 장면만 재생 대상으로 삼고, 없으면 플레이어를 비운다(직전 선수 영상·유튜브 오류 화면 방지).
  const hasVid = ev => (ev.timestamp_sec || 0) > 0 && Boolean(ev.best_youtube_id || ev.youtube_id);
  const curGameEvs = allEvsAll.filter(ev => hasVid(ev) && (!STATE.timelineGameId || String(ev.game_id) === String(STATE.timelineGameId)));
  const anyVidEv = curGameEvs[0] || allEvsAll.find(hasVid);
  if (anyVidEv) playEventClip(anyVidEv, false);
  else clearYtPlayer('이 선수는 아직 등록된 경기 영상이 없습니다. (공식 기록 기반)');
  renderPlayerGameLog();
  initShotChartFilters();
  buildHighlightReel();
  initTacticalBoard();
}

function selectTimelineGame(gid, btn) {
  STATE.timelineGameId = String(gid);
  document.querySelectorAll('#player-game-chips .chip').forEach(c => c.classList.toggle('accent-active', String(c.dataset.gid) === String(gid)));
  renderPlayerTimeline();
  const evs = (STATE.currentPlayerData?.events || []).filter(e => (e.timestamp_sec || 0) > 0 && (e.best_youtube_id || e.youtube_id) && String(e.game_id) === String(gid));
  if (evs.length) playEventClip(evs[0], false);
  else clearYtPlayer('이 경기는 영상 타임라인이 없습니다. ▶ 표시가 있는 경기를 선택해 주세요.');
}

function goBackFromPlayer() {
  // 유튜브 iframe src 변경으로 history.back()이 iframe 내부 히스토리에 가로채이는 현상 방지 -> 직접 뷰 복귀
  if ((STATE.prevView === 'games' || !STATE.prevView) && STATE.currentGameId) {
    stopPlayerVideos();
    STATE.view = 'games';
    document.querySelectorAll('.view-section').forEach(el => el.classList.remove('active'));
    document.getElementById('view-games').classList.add('active');
    document.querySelectorAll('[data-view]').forEach(b => b.classList.toggle('active', b.dataset.view === 'games'));
    document.getElementById('games-list-stage').style.display = 'none';
    document.getElementById('game-detail-stage').style.display = 'block';
    // 그려진 내용이 이 경기가 아니면(불러오는 도중에 화면을 옮긴 경우 등) 새로 불러온다 → 지난 안내·다른 경기 내용·멈춘 '불러오는 중'이 남지 않는다
    if (!gameStageIsCurrent()) { showGameLoading(); reloadCurrentGame(STATE._navSeq); }
    navReplace({ view: 'games', gameId: STATE.currentGameId, playerId: null, playerGameId: null });
    window.scrollTo({ top: 0, behavior: 'smooth' });
    return;
  }
  if (STATE.prevView === 'team' && STATE.currentTeam) {
    // 팀 전용 페이지의 로스터에서 들어온 선수 → 그 팀 페이지로 복귀
    openTeamProfile(STATE.currentTeam.team_name, STATE.currentTeam.category_filtered ? STATE.currentTeam.category : '');
    return;
  }
  switchView(STATE.prevView || 'games');
}

function renderPlayerStatFilterButtons() {
  const p = STATE.currentPlayerData.player;
  const hv = Boolean(p.has_video_stats);
  const btns = [
    ['전체', `전체 (${p.eff})`],
    ['득점', `득점 ${p.total_pts}점`],
    ['야투', hv ? `야투 ${p.fg_made}/${p.fg_att}` : `야투 ${p.fg_made}성공 (기록 준비 중)`],
    ['2점', hv ? `2점 ${p.fg2}/${p.fg2_att}` : `2점 ${p.fg2}성공 (기록 준비 중)`],
    ['3점', hv ? `3점 ${p.fg3}/${p.fg3_att}` : `3점 ${p.fg3}성공 (기록 준비 중)`],
    ['자유투', hv ? `FT ${p.ft}/${p.ft_att}` : `FT ${p.ft}성공 (기록 준비 중)`],
    ['리바운드', `리바 ${p.reb}`],
    ['어시스트', `어시 ${p.ast}`],
    ['스틸', `스틸 ${p.stl}`],
    ['블록', `블록 ${p.blk}`],
    ['턴오버', hv || p.tov > 0 ? `턴오버 ${p.tov}` : `턴오버 (기록 준비 중)`],
    ['파울', hv ? `파울 ${p.fd}/${p.pf}` : `파울 ${p.pf}`],
  ];
  document.getElementById('player-stat-filters').innerHTML = btns.map(([k, lbl]) => `
    <button class="sf-btn ${STATE.playerStatFilter === k ? 'active' : ''}" onclick="setPlayerStatFilter('${k}')">${lbl}</button>
  `).join('');
}

function setPlayerStatFilter(code) {
  STATE.playerStatFilter = (STATE.playerStatFilter === code && code !== '전체') ? '전체' : code;
  renderPlayerStatFilterButtons();
  renderPlayerTimeline();
}

function renderPlayerCamBar() {
  const vids = STATE.currentPlayerData.angle_videos || [];
  const bar = document.getElementById('player-cam-bar');
  if (vids.length < 2) { bar.innerHTML = ''; return; }
  bar.innerHTML = vids.map(v => `
    <button class="chip" data-hs-act="switchCam" data-yt="${esc(v.youtube_id)}" data-angle="${esc(v.camera_angle)}" data-qual="${esc(v.quality_score)}">${esc(v.camera_angle)} (${esc(v.quality_score)}p)</button>
  `).join('');
}
function manualSwitchCam(ytId, angle, qual) {
  const sec = window._curStartSec || 0;
  setYtIframe(ytId, sec, true);
  document.getElementById('player-angle-note').textContent = `수동 각도 전환: ${angle} (${qual}p)`;
}
/* D10: iframe을 src 없는 새 노드로 교체해 재생·소리를 확실히 멈춘다.
   (src만 about:blank로 바꾸면 브라우저 히스토리에 항목이 쌓여 뒤로가기가 꼬인다) */
function _resetIframe(id) {
  const old = document.getElementById(id);
  if (!old || !old.getAttribute('src')) return;
  const fresh = old.cloneNode(false);
  fresh.removeAttribute('src');
  old.replaceWith(fresh);
}
/* fp7: 유튜브 지연 로딩 — 선수 상세가 열릴 때는 썸네일 + 재생 버튼만 그리고, 누를 때 iframe 을 붙인다. */
function hideYtFacade() {
  const f = document.getElementById('yt-facade');
  if (f) f.hidden = true;
}
function showYtFacade(ytId) {
  const f = document.getElementById('yt-facade');
  const img = document.getElementById('yt-facade-img');
  if (!f || !img) return false;
  const src = `https://i.ytimg.com/vi/${encodeURIComponent(String(ytId))}/hqdefault.jpg`;
  img.onerror = () => { img.classList.add('is-broken'); };   // 썸네일이 없어도 재생 버튼은 남는다
  if (img.getAttribute('src') !== src) { img.classList.remove('is-broken'); img.src = src; }
  f.hidden = false;
  return true;
}
function mountYtFromFacade() {
  if (window._curYtId) setYtIframe(window._curYtId, window._curStartSec || 0, true);
}
function clearYtPlayer(msg) {
  _resetIframe('yt-iframe');
  hideYtFacade();
  window._curYtId = '';
  window._curStartSec = 0;
  const cap = document.getElementById('yt-caption');
  if (cap) cap.textContent = msg || '';
  const note = document.getElementById('player-angle-note');
  if (note) note.textContent = '';
}
function stopPlayerVideos() {
  clearYtPlayer('');
  _resetIframe('reel-iframe');
}
function setYtIframe(ytId, sec, autoplay) {
  if (!ytId) { clearYtPlayer('이 장면에는 연결된 영상이 없습니다.'); return; }
  window._curYtId = ytId;
  window._curStartSec = sec;
  const seek = Math.max(0, parseInt(sec || 0, 10) - 3);
  const safeYt = encodeURIComponent(String(ytId || ''));  // 영상 ID를 URL·HTML에 그대로 끼워 넣지 않는다
  if (!autoplay && showYtFacade(ytId)) {
    _resetIframe('yt-iframe');   // 무거운 유튜브 iframe 은 아직 붙이지 않는다(재생 버튼·타임라인 '보기'를 누를 때 마운트)
  } else {
    hideYtFacade();
    document.getElementById('yt-iframe').src = `https://www.youtube.com/embed/${safeYt}?start=${seek}&autoplay=${autoplay ? 1 : 0}&rel=0`;
  }
  document.getElementById('yt-caption').innerHTML = `시작 시점 ${fmtMmss(seek)} (3초 전 재생) · <a href="https://www.youtube.com/watch?v=${safeYt}&t=${seek}s" target="_blank" style="color:var(--accent);font-weight:700;">유튜브 원본에서 보기 ↗</a>`;
}
function playEventClip(ev, autoplay = true) {
  setYtIframe(ev.best_youtube_id || ev.youtube_id, ev.best_timestamp_sec ?? ev.timestamp_sec, autoplay);
  document.getElementById('player-angle-note').textContent = ev.best_angle_reason || (ev.best_camera_angle ? `재생 각도: ${ev.best_camera_angle}` : '');
  document.querySelectorAll('#player-tl-list .tl-row').forEach(r => r.classList.toggle('active', r.dataset.evid === String(ev.id)));
}

function renderPlayerTimeline() {
  const rawEvs = (STATE.currentPlayerData.events || []).filter(e => (e.timestamp_sec || 0) > 0);
  const gameEvs = STATE.timelineGameId
    ? rawEvs.filter(e => String(e.game_id) === String(STATE.timelineGameId))
    : rawEvs;
  const allowed = STAT_FILTER_MAP[STATE.playerStatFilter];
  const shown = allowed ? gameEvs.filter(e => allowed.includes(e.event_type)) : gameEvs;
  const selGame = (STATE.currentPlayerData.game_log || []).find(g => String(g.game_id) === String(STATE.timelineGameId));
  const gameLbl = selGame ? `${selGame.game_date.slice(5)} vs ${selGame.opponent}` : '선택 경기';
  document.getElementById('tl-count-lbl').textContent = `${gameLbl} 타임라인 — ${STATE.playerStatFilter} (${shown.length}건)`;
  if (!shown.length) {
    document.getElementById('player-tl-list').innerHTML = `<div class="sec-sub" style="padding:18px;text-align:center;">${
      gameEvs.length === 0
        ? '이 경기는 공식 기록지 기반 경기입니다 (영상 타임라인 없음). 위 경기 선택 바에서 <strong>▶ 표시</strong>가 있는 경기를 눌러 영상 타임라인을 확인하세요.'
        : `선택한 스탯 필터(${esc(STATE.playerStatFilter)})에 해당하는 장면이 없습니다.`
    }</div>`;
    return;
  }
  document.getElementById('player-tl-list').innerHTML = shown.map(ev => `
    <div class="tl-row" data-evid="${esc(ev.id)}">
      <span class="tl-time">${fmtMmss(ev.timestamp_sec)}</span>
      <div class="tl-desc">
        ${esc(ev.event_type)}${ev.points > 0 ? ` (+${esc(ev.points)}점)` : ''}
        <small>${esc(ev.tournament)} · ${esc(ev.memo)}</small>
        ${(ev.feedbacks || []).map(fb => `<div class="fb-badge"><strong>${esc(fb.tag)} · ${esc(fb.coach_name)}</strong>: ${esc(fb.comment)}</div>`).join('')}
      </div>
      <div style="display:flex; gap:4px; flex-shrink:0;">
        <button class="btn-primary btn-sm" data-hs-act="playEvent" data-evid="${esc(ev.id)}">보기</button>
        <button class="btn-ghost btn-sm" data-hs-act="eventModal" data-mode="feedback" data-evid="${esc(ev.id)}" data-jno="${esc(ev.jersey_no)}">피드백 남기기</button>
        <button class="btn-ghost btn-sm" data-hs-act="eventModal" data-mode="correction" data-evid="${esc(ev.id)}" data-jno="${esc(ev.jersey_no)}">등번호 정정</button>
      </div>
    </div>
  `).join('') || '<div class="sec-sub" style="padding:16px;">해당 조건의 타임라인 기록이 없습니다.</div>';
}

function switchPlayerProTab(name, btn) {
  document.querySelectorAll('#player-pro-tabs .subtab-btn').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  document.querySelectorAll('.ppro-pane').forEach(p => p.style.display = 'none');
  document.getElementById('ppro-' + name).style.display = 'block';
  if (name === 'shotchart') renderShotChart();
  if (name === 'board') initTacticalBoard();
}

/* 반코트 SVG 샷 차트 */
function initShotChartFilters() {
  const evs = shotEventsOf(STATE.currentPlayerData);
  const seasons = [...new Set(evs.map(e => (e.game_date || '').slice(0, 4)).filter(Boolean))].sort().reverse();
  const games = [...new Map(evs.map(e => [e.game_id, `${e.game_date} ${e.team_a} vs ${e.team_b}`])).entries()];
  window._scMeta = { seasons, games };
  document.getElementById('sc-mode').onchange = () => {
    const m = document.getElementById('sc-mode').value;
    const sub = document.getElementById('sc-sub');
    if (m === 'season') sub.innerHTML = seasons.map(s => `<option value="${s}">${s}년</option>`).join('');
    else if (m === 'game') sub.innerHTML = games.map(([id, lbl]) => `<option value="${id}">${esc(lbl)}</option>`).join('');
    else sub.innerHTML = '<option value="all">전체</option>';
    renderShotChart();
  };
}
function renderShotChart() {
  const mode = document.getElementById('sc-mode').value;
  const sub = document.getElementById('sc-sub').value;
  const stype = document.getElementById('sc-type').value;
  let evs = shotEventsOf(STATE.currentPlayerData).filter(e => ['2점','2점실패','3점','3점실패'].includes(e.event_type));
  if (mode === 'season' && sub !== 'all') evs = evs.filter(e => (e.game_date || '').startsWith(sub));
  if (mode === 'game' && sub !== 'all') evs = evs.filter(e => String(e.game_id) === String(sub));
  if (stype === '2pt') evs = evs.filter(e => e.event_type.startsWith('2점'));
  if (stype === '3pt') evs = evs.filter(e => e.event_type.startsWith('3점'));
  renderShotChartInto(evs, 'shot-svg-mount', 'shot-zone-table');
}

function renderShotChartInto(evs, svgMountId, tableMountId, playerMeta) {
  const zones = { '페인트존': {m:0,a:0}, '미들레인지': {m:0,a:0}, '3점 윙/코너': {m:0,a:0}, '3점 탑': {m:0,a:0} };
  const unknown = { m2:0, a2:0, m3:0, a3:0 };
  const locShots = [];

  // 영상 위치가 확인된 슛(has_location=true)과 기록지 선반영(위치 미상)을 엄격히 분리
  evs.forEach((e) => {
    const made = e.event_type === '2점' || e.event_type === '3점';
    const is3 = e.event_type.startsWith('3점');
    const memo = e.memo || '';
    const hasLoc = (e.has_location !== undefined)
      ? Boolean(e.has_location)
      : (Number(e.timestamp_sec || 0) > 0 && !memo.includes('선반영') && !memo.includes('공식 기록지'));

    if (!hasLoc) {
      if (is3) { unknown.a3++; if (made) unknown.m3++; }
      else { unknown.a2++; if (made) unknown.m2++; }
      return;
    }

    let z = '페인트존';
    if (is3) {
      if (/코너|왼쪽|오른쪽|좌측|우측|윙/.test(memo)) z = '3점 윙/코너';
      else z = '3점 탑';
    } else if (/미들|점프|엘보|베이스라인|풀업|페이드/.test(memo)) {
      z = '미들레인지';
    } else {
      z = '페인트존';
    }
    zones[z].a++;
    if (made) zones[z].m++;
    locShots.push({ e, made, is3, memo, z });
  });

  // 선수·장면별 고유 해시(event.id + timestamp_sec) 기반 배치 (모든 선수가 동일 패턴이 되는 버그 제거)
  const dots = locShots.map(({ e, made, memo, z }) => {
    const seed = (Number(e.id || 1) * 2654435761 + Number(e.timestamp_sec || 7) * 40503) >>> 0;
    const u1 = (seed % 1000) / 1000;
    const u2 = ((seed >>> 10) % 1000) / 1000;
    let x = 180, y = 70;
    if (z === '3점 윙/코너') {
      const isLeft = /왼쪽|좌측/.test(memo) || (!/오른쪽|우측/.test(memo) && (seed & 1) === 0);
      x = isLeft ? (26 + u1 * 34) : (300 + u1 * 34);
      y = 95 + u2 * 115;
    } else if (z === '3점 탑') {
      x = 120 + u1 * 120;
      y = 212 + u2 * 38;
    } else if (z === '미들레인지') {
      x = 85 + u1 * 190;
      y = 128 + u2 * 52;
    } else {
      x = 138 + u1 * 84;
      y = 32 + u2 * 78;
    }
    return made
      ? `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="5.5" fill="#E8501A" stroke="#fff" stroke-width="1.4" opacity="0.92"/>`
      : `<text x="${x.toFixed(1)}" y="${(y + 4).toFixed(1)}" text-anchor="middle" font-size="11" font-weight="900" fill="#64748B" opacity="0.88">×</text>`;
  }).join('');

  const zFill = (z) => {
    const { m, a } = zones[z];
    if (!a) return 'rgba(241,245,249,0.5)';
    const pct = m / a;
    if (pct >= 0.5) return 'rgba(232,80,26,0.22)';
    if (pct >= 0.35) return 'rgba(245,158,11,0.18)';
    return 'rgba(100,116,139,0.14)';
  };
  const zBadge = (z, bx, by) => {
    const { m, a } = zones[z];
    if (!a) return '';
    const pct = Math.round((m * 100) / a);
    return `<g><rect x="${bx - 24}" y="${by - 10}" width="48" height="19" rx="5" fill="#0F172A" opacity="0.82"/><text x="${bx}" y="${by + 3}" text-anchor="middle" font-size="10" font-weight="800" fill="#fff">${pct}% (${m}/${a})</text></g>`;
  };

  const unkTotal = unknown.a2 + unknown.a3;
  const unkMade = unknown.m2 + unknown.m3;
  const emptyOverlay = locShots.length === 0
    ? `<rect x="45" y="102" width="270" height="68" rx="10" fill="#0F172A" opacity="0.86"/>
       <text x="180" y="131" text-anchor="middle" font-size="12.5" font-weight="800" fill="#fff">${unkTotal > 0 ? '영상 위치 분석 대기중 (기록지 선반영)' : '등록된 야투 기록이 없습니다'}</text>
       <text x="180" y="152" text-anchor="middle" font-size="11" fill="#CBD5E1">${unkTotal > 0 ? `위치 미상 야투 ${unkMade}/${unkTotal} (2점 ${unknown.m2}/${unknown.a2} · 3점 ${unknown.m3}/${unknown.a3})` : '영상 분석이 완료되면 구역별 샷 차트가 표시됩니다'}</text>`
    : '';

  document.getElementById(svgMountId).innerHTML = `
    <svg viewBox="0 0 360 280" style="width:100%; max-width:400px; background:#0B0D11; border:1px solid rgba(255,255,255,0.12); border-radius:10px;">
      <rect x="10" y="10" width="340" height="260" fill="none" stroke="rgba(255,255,255,0.22)" stroke-width="1.8"/>
      <rect x="125" y="10" width="110" height="110" fill="${zFill('페인트존')}" stroke="rgba(255,255,255,0.22)" stroke-width="1.5"/>
      <path d="M 35 10 L 35 105 A 145 145 0 0 0 325 105 L 325 10" fill="none" stroke="rgba(255,255,255,0.26)" stroke-width="1.8"/>
      <circle cx="180" cy="40" r="9" fill="none" stroke="#E86C2C" stroke-width="2.2"/>
      ${dots}
      ${zBadge('페인트존', 180, 114)}
      ${zBadge('미들레인지', 180, 162)}
      ${zBadge('3점 탑', 180, 246)}
      ${emptyOverlay}
    </svg>
    <div class="sec-sub" style="margin-top:6px;">● 성공(앰버) · × 실패(실버) · 추정 슛 위치 <strong>${locShots.length}개</strong> (영상 기반)${unkTotal > 0 ? ` · 위치 미상(기록지) <strong>${unkTotal}개</strong>` : ''}</div>`;

  const hdr = playerMeta ? `<div style="margin-bottom:10px; padding:10px 12px; background:var(--surface-sub); border:1px solid var(--line); border-radius:8px; font-size:13px;">
    <strong>#${esc(playerMeta.jersey_no)} ${esc(playerMeta.name_display)}</strong> · ${esc(playerMeta.team_name)} (${esc(playerMeta.category)}) · 야투 <strong>${esc(playerMeta.fg_str)}</strong> · 3점 <strong>${esc(playerMeta.fg3_str)}</strong>
  </div>` : '';
  const unkRow = unkTotal > 0
    ? `<tr style="background:rgba(232,108,44,0.10);"><td class="l"><strong>위치 미상 (기록지 선반영)</strong></td><td>${unkMade} / ${unkTotal} <span style="font-size:11px;color:var(--ink-3);">(2P ${unknown.m2}/${unknown.a2} · 3P ${unknown.m3}/${unknown.a3})</span></td><td class="pts-b">${(unkMade * 100 / unkTotal).toFixed(1)}%</td></tr>`
    : '';
  document.getElementById(tableMountId).innerHTML = hdr + `
    <table class="box">
      <thead><tr><th class="l">구역 (영상 분석 기준)</th><th>성공 / 시도</th><th>성공률</th></tr></thead>
      <tbody>${Object.entries(zones).map(([k, v]) => `<tr><td class="l"><strong>${k}</strong></td><td>${v.m} / ${v.a}</td><td class="pts-b">${v.a ? (v.m*100/v.a).toFixed(1) + '%' : '-'}</td></tr>`).join('')}${unkRow}</tbody>
    </table>`;
}

/* 자동 하이라이트 릴 */
function buildHighlightReel() {
  const preset = document.getElementById('reel-preset').value;
  const evs = (STATE.currentPlayerData.events || []).filter(e => e.timestamp_sec > 0);
  if (preset === 'score') STATE.reelClips = evs.filter(e => e.points > 0);
  else if (preset === '3pt') STATE.reelClips = evs.filter(e => e.event_type === '3점');
  else STATE.reelClips = evs;
  STATE.reelIdx = 0;
  document.getElementById('reel-status').textContent = `총 ${STATE.reelClips.length}개 하이라이트 장면 준비됨`;
}
function startReelPlay() {
  if (!STATE.reelClips.length) { toast('재생할 하이라이트 장면이 없습니다.'); return; }
  STATE.reelIdx = 0;
  playReelIndex();
}
function nextReelClip() {
  if (!STATE.reelClips.length) return;
  STATE.reelIdx = (STATE.reelIdx + 1) % STATE.reelClips.length;
  playReelIndex();
}
function playReelIndex() {
  const ev = STATE.reelClips[STATE.reelIdx];
  const reelYt = ev.best_youtube_id || ev.youtube_id;
  if (!reelYt) { toast('이 장면에는 연결된 영상이 없습니다.'); return; }
  const seek = Math.max(0, (ev.best_timestamp_sec ?? ev.timestamp_sec) - 3);
  document.getElementById('reel-iframe').src = `https://www.youtube.com/embed/${encodeURIComponent(String(reelYt))}?start=${seek}&autoplay=1&rel=0`;
  document.getElementById('reel-status').textContent = `[${STATE.reelIdx+1}/${STATE.reelClips.length}] ${fmtMmss(ev.timestamp_sec)} ${ev.event_type} — ${ev.memo}`;
}

/* 코치 전술 드로잉 보드 */
function initTacticalBoard() {
  const cvs = document.getElementById('tactical-canvas');
  if (!cvs || cvs.dataset.ready) return;
  cvs.dataset.ready = '1';
  const ctx = cvs.getContext('2d');
  drawCourtBg(ctx, cvs);
  const pos = e => {
    const r = cvs.getBoundingClientRect();
    const t = e.touches ? e.touches[0] : e;
    return [(t.clientX - r.left) * (cvs.width / r.width), (t.clientY - r.top) * (cvs.height / r.height)];
  };
  const start = e => { STATE.isDrawing = true; const [x, y] = pos(e); ctx.beginPath(); ctx.moveTo(x, y); ctx.strokeStyle = STATE.drawColor; ctx.lineWidth = 3; ctx.lineCap = 'round'; };
  const move = e => { if (!STATE.isDrawing) return; e.preventDefault(); const [x, y] = pos(e); ctx.lineTo(x, y); ctx.stroke(); };
  const end = () => { STATE.isDrawing = false; };
  cvs.addEventListener('mousedown', start); cvs.addEventListener('mousemove', move); window.addEventListener('mouseup', end);
  cvs.addEventListener('touchstart', start, {passive:false}); cvs.addEventListener('touchmove', move, {passive:false}); window.addEventListener('touchend', end);
}
function drawCourtBg(ctx, cvs) {
  ctx.fillStyle = '#F8FAFC'; ctx.fillRect(0, 0, cvs.width, cvs.height);
  ctx.strokeStyle = '#94A3B8'; ctx.lineWidth = 2;
  ctx.strokeRect(20, 20, 520, 400);
  ctx.fillStyle = '#FFF2ED'; ctx.fillRect(200, 20, 160, 175); ctx.strokeRect(200, 20, 160, 175);
  ctx.beginPath(); ctx.arc(280, 195, 55, 0, Math.PI * 2); ctx.stroke();
  ctx.beginPath(); ctx.moveTo(60, 20); ctx.lineTo(60, 165); ctx.arc(280, 165, 220, Math.PI, 0, true); ctx.lineTo(500, 20); ctx.stroke();
  ctx.strokeStyle = '#E8501A'; ctx.beginPath(); ctx.arc(280, 58, 12, 0, Math.PI * 2); ctx.stroke();
}
function setDrawColor(c) { STATE.drawColor = c; }
function clearTacticalBoard() { const cvs = document.getElementById('tactical-canvas'); drawCourtBg(cvs.getContext('2d'), cvs); }
function saveTacticalPng() {
  const a = document.createElement('a');
  a.download = `HoopStat_전술보드.png`;
  a.href = document.getElementById('tactical-canvas').toDataURL('image/png');
  a.click();
}

function renderPlayerGameLog() {
  const gl = STATE.currentPlayerData.game_log || [];
  renderPlayerTrendChart();
  const fmtStart = (sec) => {
    const s = parseInt(sec || 0, 10);
    if (!s || s <= 0) return '';
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = s % 60;
    return h > 0
      ? `${String(h).padStart(2,'0')}:${String(m).padStart(2,'0')}:${String(r).padStart(2,'0')}`
      : `${String(m).padStart(2,'0')}:${String(r).padStart(2,'0')}`;
  };
  const ytCell = (g) => {
    const st = parseInt(g.video_start_sec || 0, 10);
    const url = esc(hsYtWatchUrl(g.youtube_id, st));   // 영상 ID 형식이 아니면 빈 값 → 링크를 그리지 않는다
    if (!url) return `<span style="color:#CBD5E1; font-size:11px;">-</span>`;
    const lt = g.video_link_type || '';
    if (lt === 'chapter' && st > 0) {
      return `<a href="${url}" target="_blank" rel="noopener" title="합본 중계 영상에서 이 경기 시작 시각(${fmtStart(st)})으로 바로 이동"
        style="display:inline-flex; align-items:center; gap:3px; padding:3px 7px; border-radius:6px; background:#DC2626; color:#fff; font-size:11px; font-weight:800; text-decoration:none; white-space:nowrap;">▶ 중계 ${fmtStart(st)}</a>`;
    }
    if (lt === 'broadcast') {
      return `<a href="${url}" target="_blank" rel="noopener" title="해당 날짜·종별 대회 합본 중계 영상(경기 시작 시각 미확인)"
        style="display:inline-flex; align-items:center; gap:3px; padding:3px 7px; border-radius:6px; background:#EA580C; color:#fff; font-size:11px; font-weight:800; text-decoration:none; white-space:nowrap;">▶ 대회중계</a>`;
    }
    return `<a href="${url}" target="_blank" rel="noopener" title="유튜브 단독 경기 영상 바로보기"
      style="display:inline-flex; align-items:center; gap:3px; padding:3px 8px; border-radius:6px; background:#FF0000; color:#fff; font-size:11px; font-weight:800; text-decoration:none; white-space:nowrap;">▶ 유튜브</a>`;
  };
  document.getElementById('player-gamelog-wrap').innerHTML = `
    <table class="box">
      <thead><tr><th>영상</th><th>날짜</th><th class="l">대회명</th><th>종별</th><th class="l">상대팀</th><th>결과</th><th>득점</th><th>야투</th><th>3점</th><th>FT</th><th>리바</th><th>어시</th><th>스틸</th><th>공헌도</th></tr></thead>
      <tbody>${gl.map(g => `<tr><td>${ytCell(g)}</td><td>${esc(g.game_date)}</td><td class="l">${esc(g.tournament)}</td><td>${esc(g.category)}</td><td class="l">${esc(g.opponent)}</td><td>${esc(g.result_str)}</td><td class="pts-b">${g.total_pts}</td><td>${esc(g.fg_str)}</td><td>${esc(g.fg3_str)}</td><td>${esc(g.ft_str)}</td><td>${g.reb}</td><td>${g.ast}</td><td>${g.stl}</td><td><strong>${g.eff}</strong></td></tr>`).join('')}</tbody>
    </table>`;
  const sh = STATE.currentPlayerData.season_history || [];
  const kblApps = STATE.currentPlayerData.kbl_appearances || [];
  const shHtml = sh.length ? `
    <table class="box">
      <thead><tr><th>시즌</th><th>종별</th><th class="l">소속팀</th><th>경기</th><th>평균득점</th><th>야투</th><th>평균리바</th><th>평균어시</th><th>평균공헌도</th></tr></thead>
      <tbody>${sh.map(s => `<tr><td>${s.season_year}년</td><td>${esc(s.category)}</td><td class="l">${esc(s.team_name)}</td><td>${s.games_played}</td><td class="pts-b">${s.ppg}</td><td>${esc(s.fg_str)}</td><td>${s.rpg}</td><td>${s.apg}</td><td><strong>${s.eff_pg}</strong></td></tr>`).join('')}</tbody>
    </table>` : '';
  const kblHtml = kblApps.length ? `
    <div style="margin-top:${sh.length ? '14px' : '0'};">
      <div style="font-size:12.5px;font-weight:800;color:#FDBA74;margin-bottom:6px;">KBL 유스 공식 시즌 출전 · 성장 이력 (${kblApps.length}회)</div>
      <table class="box">
        <thead><tr><th>시즌</th><th class="l">대회명</th><th>종별(U부)</th><th class="l">출전 대표팀</th><th>등번호</th></tr></thead>
        <tbody>${kblApps.map(a => `<tr><td>${esc(a.season_year)}년</td><td class="l">${esc(a.tournament || '')}</td><td><span class="tag orange">${esc(a.u_label || '-')}</span></td><td class="l">${esc(a.team_title || a.franchise || '')}</td><td>#${esc(a.jersey_no ?? '-')}</td></tr>`).join('')}</tbody>
      </table>
    </div>` : '';
  document.getElementById('player-season-wrap').innerHTML = (shHtml + kblHtml) || '<div class="sec-sub" style="padding:12px;">아직 집계된 시즌 성장이력이 없습니다.</div>';
}

/* 스탯카드 하단 워터마크 주소 (스테이징·로컬에서 만든 카드에도 항상 실서비스 주소를 새긴다) */
const SHARE_SITE_HOST = 'hoopstat.web.app';

/* 스탯카드 공유 미리보기 모달 (바이럴 트레이딩 카드) */
function openShareCardModal() {
  const data = STATE.currentPlayerData;
  if (!data) return;
  const p = data.player;
  renderShareCardCanvas(p, shotEventsOf(data));
  const url = `${window.location.origin}/?player_id=${p.player_id}`;
  document.getElementById('share-kakao-preview').textContent =
    `🏀 [HoopStat 스탯카드]\n${p.team_name} #${p.jersey_no} ${p.name_display} (${p.category})\n• 득점 ${p.total_pts}점 (평균 ${p.ppg}점) | 야투 ${p.fg_str}\n• 리바 ${p.reb} | 어시 ${p.ast} | 스틸 ${p.stl} | 공헌도 EFF ${p.eff}\n▶ 영상 하이라이트 & 샷차트 보기:\n${url}`;
  openModalEl('modal-share-card');
}

function renderShareCardCanvas(p, allEvents) {
  const cvs = document.getElementById('share-card-canvas');
  const ctx = cvs.getContext('2d');
  const W = cvs.width, H = cvs.height;

  // 다크 코트 그라데이션 배경
  const bg = ctx.createLinearGradient(0, 0, W, H);
  bg.addColorStop(0, '#0F1419');
  bg.addColorStop(1, '#1B2330');
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, W, H);

  // 상단 코트 오렌지 포인트 바
  ctx.fillStyle = '#E8501A';
  ctx.fillRect(0, 0, W, 14);

  // 배경 미세 농구 코트 라인 워터마크
  ctx.strokeStyle = 'rgba(255,255,255,0.05)';
  ctx.lineWidth = 3;
  ctx.beginPath(); ctx.arc(W - 90, 150, 140, 0, Math.PI * 2); ctx.stroke();

  // 상단 브랜드 & 종별 배지
  ctx.fillStyle = '#E8501A';
  ctx.font = '900 22px "Pretendard Variable", Pretendard, "Malgun Gothic", sans-serif';
  ctx.fillText('HOOPSTAT', 44, 64);
  ctx.fillStyle = '#9AA2AC';
  ctx.font = '700 16px "Pretendard Variable", Pretendard, "Malgun Gothic", sans-serif';
  ctx.fillText('OFFICIAL PLAYER CARD', 176, 63);

  // 종별 태그 우측 상단
  const catTxt = p.category || '농구';
  ctx.font = '800 18px "Pretendard Variable", Pretendard, "Malgun Gothic", sans-serif';
  const cw = ctx.measureText(catTxt).width + 28;
  ctx.fillStyle = 'rgba(232,80,26,0.22)';
  ctx.fillRect(W - 44 - cw, 38, cw, 34);
  ctx.fillStyle = '#FF8A65';
  ctx.fillText(catTxt, W - 44 - cw + 14, 61);

  // 등번호 빅 배지 + 선수명
  ctx.fillStyle = '#E8501A';
  ctx.fillRect(44, 108, 128, 128);
  ctx.fillStyle = '#FFFFFF';
  ctx.font = '900 62px "Pretendard Variable", Pretendard, "Malgun Gothic", sans-serif';
  ctx.textAlign = 'center';
  ctx.fillText('#' + String(p.jersey_no || '0'), 108, 194);
  ctx.textAlign = 'left';

  ctx.fillStyle = '#FFFFFF';
  ctx.font = '900 54px "Pretendard Variable", Pretendard, "Malgun Gothic", sans-serif';
  ctx.fillText(String(p.name_display || '미등록').slice(0, 8), 196, 166);
  ctx.fillStyle = '#CBD5E1';
  ctx.font = '700 24px "Pretendard Variable", Pretendard, "Malgun Gothic", sans-serif';
  ctx.fillText(`${p.team_name}  ·  ${p.region_full || '대한민국'}`, 196, 206);
  ctx.fillStyle = '#94A3B8';
  ctx.font = '600 18px "Pretendard Variable", Pretendard, "Malgun Gothic", sans-serif';
  ctx.fillText(`출전 ${p.games_played ?? 0}경기 기준  ·  AI 멀티앵글 영상 기록`, 196, 236);

  // 6대 스탯 KPI 박스 (3x2)
  const fgPctCalc = (p.has_video_stats && p.fg_att) ? `${((p.fg_made * 100) / p.fg_att).toFixed(1)}%` : '준비 중';
  const fgSubCalc = p.has_video_stats ? `${p.fg_made}/${p.fg_att}` : `${p.fg_made}성공 (영상대기)`;
  const kpis = [
    ['PTS (평균)', `${p.ppg}`, `총 ${p.total_pts}득점`, true],
    ['FG% (야투)', fgPctCalc, fgSubCalc, false],
    ['EFF (공헌도)', `${p.eff}`, `평균 ${p.eff_pg || p.eff}`, true],
    ['REB (리바)', `${p.reb}`, `평균 ${p.rpg}`, false],
    ['AST (어시)', `${p.ast}`, `평균 ${p.apg}`, false],
    ['STL / BLK', `${p.stl} / ${p.blk}`, `3점 ${p.fg3}/${p.fg3_att}`, false],
  ];
  kpis.forEach((k, idx) => {
    const col = idx % 3, row = Math.floor(idx / 3);
    const x = 44 + col * 230, y = 276 + row * 124;
    ctx.fillStyle = k[3] ? 'rgba(232,80,26,0.16)' : 'rgba(255,255,255,0.06)';
    ctx.fillRect(x, y, 214, 108);
    ctx.strokeStyle = k[3] ? 'rgba(232,80,26,0.55)' : 'rgba(255,255,255,0.12)';
    ctx.lineWidth = 1.5;
    ctx.strokeRect(x, y, 214, 108);

    ctx.fillStyle = '#9AA2AC';
    ctx.font = '700 16px "Pretendard Variable", Pretendard, "Malgun Gothic", sans-serif';
    ctx.fillText(k[0], x + 16, y + 30);
    ctx.fillStyle = k[3] ? '#FF7849' : '#FFFFFF';
    ctx.font = '900 36px "Pretendard Variable", Pretendard, "Malgun Gothic", sans-serif';
    ctx.fillText(k[1], x + 16, y + 72);
    ctx.fillStyle = '#94A3B8';
    ctx.font = '600 15px "Pretendard Variable", Pretendard, "Malgun Gothic", sans-serif';
    ctx.fillText(k[2], x + 16, y + 96);
  });

  // 미니 반코트 샷 차트 박스
  const cx = 44, cy = 544, cw2 = W - 88, ch2 = 304;
  ctx.fillStyle = 'rgba(255,255,255,0.04)';
  ctx.fillRect(cx, cy, cw2, ch2);
  ctx.strokeStyle = 'rgba(255,255,255,0.14)';
  ctx.strokeRect(cx, cy, cw2, ch2);

  ctx.fillStyle = '#CBD5E1';
  ctx.font = '800 17px "Pretendard Variable", Pretendard, "Malgun Gothic", sans-serif';
  ctx.fillText('SHOT CHART (반코트 야투 분포)', cx + 18, cy + 32);

  // 코트 라인
  const ox = cx + 160, oy = cy + 48, scale = 1.0;
  ctx.strokeStyle = 'rgba(148,163,184,0.45)';
  ctx.lineWidth = 2;
  ctx.strokeRect(ox, oy, 352, 236);
  ctx.fillStyle = 'rgba(232,80,26,0.10)';
  ctx.fillRect(ox + 120, oy, 112, 102);
  ctx.strokeRect(ox + 120, oy, 112, 102);
  ctx.beginPath();
  ctx.moveTo(ox + 34, oy); ctx.lineTo(ox + 34, oy + 96);
  ctx.arc(ox + 176, oy + 96, 142, Math.PI, 0, true);
  ctx.lineTo(ox + 318, oy); ctx.stroke();
  ctx.strokeStyle = '#E8501A';
  ctx.beginPath(); ctx.arc(ox + 176, oy + 32, 9, 0, Math.PI * 2); ctx.stroke();

  const shots = allEvents.filter(e => ['2점','2점실패','3점','3점실패'].includes(e.event_type));
  shots.forEach((e, i) => {
    const made = e.event_type === '2점' || e.event_type === '3점';
    const is3 = e.event_type.startsWith('3점');
    const memo = e.memo || '';
    let sx = 176, sy = 62;
    if (is3) {
      if (memo.includes('코너') || memo.includes('왼쪽') || memo.includes('오른쪽')) {
        sx = memo.includes('왼쪽') ? 40 + (i * 17 % 35) : 275 + (i * 19 % 35);
        sy = 128 + (i * 23 % 60);
      } else {
        sx = 130 + (i * 29 % 90); sy = 195 + (i * 13 % 25);
      }
    } else if (memo.includes('미들') || memo.includes('점프')) {
      sx = 90 + (i * 31 % 170); sy = 120 + (i * 17 % 42);
    } else {
      sx = 136 + (i * 23 % 80); sy = 40 + (i * 19 % 50);
    }
    if (made) {
      ctx.fillStyle = '#E8501A';
      ctx.beginPath(); ctx.arc(ox + sx, oy + sy, 6.5, 0, Math.PI * 2); ctx.fill();
      ctx.strokeStyle = '#FFFFFF'; ctx.lineWidth = 1.5; ctx.stroke();
    } else {
      ctx.fillStyle = '#94A3B8';
      ctx.font = '900 14px "Pretendard Variable", Pretendard, "Malgun Gothic", sans-serif';
      ctx.fillText('×', ox + sx - 4, oy + sy + 5);
    }
  });

  // 하단 푸터: 구분선 + 서명(좌) + 사이트 주소 워터마크(우) — 이미지가 저장·재공유돼도 출처가 남는다
  ctx.strokeStyle = 'rgba(255,255,255,0.10)';
  ctx.lineWidth = 1;
  ctx.beginPath(); ctx.moveTo(44, H - 66); ctx.lineTo(W - 44, H - 66); ctx.stroke();
  ctx.textBaseline = 'alphabetic';
  ctx.fillStyle = '#64748B';
  ctx.font = '700 15px "Pretendard Variable", Pretendard, "Malgun Gothic", sans-serif';
  ctx.fillText('HOOPSTAT · 대한민국 농구 AI 기록 · 스카우팅', 44, H - 32);
  ctx.textAlign = 'right';
  ctx.fillStyle = '#FF8A65';
  ctx.font = '800 19px "Pretendard Variable", Pretendard, "Malgun Gothic", sans-serif';
  ctx.fillText(SHARE_SITE_HOST, W - 44, H - 32);
  ctx.textAlign = 'left';
}

function downloadShareCardPng() {
  const p = STATE.currentPlayerData.player;
  const a = document.createElement('a');
  a.download = `HoopStat_스탯카드_${p.team_name}_${p.jersey_no}_${p.name_display}.png`;
  a.href = document.getElementById('share-card-canvas').toDataURL('image/png');
  a.click();
  toast('스탯카드 이미지(PNG)가 저장되었습니다!');
}

/* 클립보드 복사: 표준 API가 막힌 환경(구형 브라우저·권한 거부·비보안 컨텍스트)은 임시 textarea로 대체한다. 성공 여부를 돌려준다. */
async function copyTextSafe(text) {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch (err) { /* 아래 대체 경로로 진행 */ }
  try {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    ta.style.cssText = 'position:fixed;top:0;left:0;opacity:0;';
    (document.querySelector("dialog[open]") || document.body).appendChild(ta);
    ta.select();
    ta.setSelectionRange(0, text.length);
    const ok = document.execCommand('copy');
    ta.remove();
    return ok;
  } catch (err) {
    return false;
  }
}

function playerShareUrl(p) {
  return `${window.location.origin}/?player_id=${p.player_id}`;
}

async function copyPlayerShareLink() {
  const p = STATE.currentPlayerData?.player;
  if (!p) return;
  const ok = await copyTextSafe(playerShareUrl(p));
  toast(ok ? '선수 공유 링크가 복사되었습니다!' : '복사하지 못했습니다. 주소창의 링크를 길게 눌러 복사해 주세요.');
}

/* 공유 버튼: 모바일 등 navigator.share 지원 기기는 네이티브 공유창(카톡·문자 등), 미지원·취소·실패 시 링크 클립보드 복사 */
async function sharePlayerCard() {
  const p = STATE.currentPlayerData?.player;
  if (!p) return;
  const url = playerShareUrl(p);
  if (typeof navigator.share === 'function') {
    try {
      await navigator.share({
        title: `${p.name_display} · ${p.team_name} | HoopStat`,
        text: `🏀 ${p.team_name} #${p.jersey_no} ${p.name_display} (${p.category}) · 평균 ${p.ppg}득점`,
        url,
      });
      return;
    } catch (err) { /* 공유창 취소(AbortError)·실패 → 아래 클립보드 복사로 대체 */ }
  }
  const ok = await copyTextSafe(url);
  toast(ok ? '선수 공유 링크가 복사되었습니다!' : '복사하지 못했습니다. 주소창의 링크를 길게 눌러 복사해 주세요.');
}

async function copyKakaoStatText() {
  const p = STATE.currentPlayerData?.player;
  if (!p) return;
  const txt = document.getElementById('share-kakao-preview').textContent ||
    `🏀 [HoopStat 스탯카드]\n${p.team_name} #${p.jersey_no} ${p.name_display} (${p.category})\n득점 ${p.total_pts}점 | 야투 ${p.fg_str} | 리바 ${p.reb} | 어시 ${p.ast} | 공헌도 ${p.eff}\n▶ ${playerShareUrl(p)}`;
  const ok = await copyTextSafe(txt);
  toast(ok ? '카톡 공유 텍스트와 링크가 복사되었습니다!' : '복사하지 못했습니다. 아래 미리보기 글을 길게 눌러 복사해 주세요.');
}
function downloadPlayerCsv() {
  const gl = STATE.currentPlayerData.game_log || [];
  const p = STATE.currentPlayerData.player;
  const hdr = '날짜,대회명,종별,상대팀,결과,득점,야투,3점,FT,리바,어시,스틸,공헌도\n';
  const rows = gl.map(g => [g.game_date, g.tournament, g.category, g.opponent, g.result_str, g.total_pts, g.fg_str, g.fg3_str, g.ft_str, g.reb, g.ast, g.stl, g.eff].map(v => `"${String(v).replace(/"/g,'""')}"`).join(',')).join('\n');
  const blob = new Blob(['\uFEFF' + hdr + rows], { type: 'text/csv;charset=utf-8;' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `HoopStat_${p.team_name}_${p.jersey_no}.csv`;
  a.click();
}

/* 코치 피드백 / 수정 제안 모달 */
function openEventModal(mode, evId, curJno) {
  if (!hsCanWrite()) { hsHandleAuthRequired('로그인한 회원만 피드백·수정 제안을 남길 수 있습니다.'); return; }
  const title = document.getElementById('ea-title');
  const body = document.getElementById('ea-body');
  const btn = document.getElementById('ea-submit-btn');
  if (mode === 'feedback') {
    title.textContent = '감독 · 코치 1:1 피드백 남기기';
    body.innerHTML = `
      <div class="field" style="margin-bottom:8px;"><label>태그</label><select id="fb-tag"><option>👍 굿플레이</option><option>🎯 슛교정</option><option>⚠️ 수비보완</option><option>🧠 전술·패스</option></select></div>
      <div class="field" style="margin-bottom:8px;"><label>작성자</label><input id="fb-coach" value="${esc(STATE.adminPin ? '관리자' : `${(STATE.user && STATE.user.name) || '회원'} (${(STATE.user && STATE.user.role) || '회원'})`)}" ${STATE.adminPin ? '' : 'readonly'}></div>
      <div class="field"><label>피드백 메모</label><input id="fb-txt" placeholder="예: 왼손 더 올리고 리바운드!"></div>`;
    btn.onclick = async () => {
      try {
        await apiPostJson(`/api/events/${evId}/feedback`, {
          tag: document.getElementById('fb-tag').value,
          coach_name: document.getElementById('fb-coach').value,
          comment: document.getElementById('fb-txt').value,
        });
      } catch (err) { toast(err.message); return; }
      closeModal('modal-event-action');
      toast('코치 피드백이 저장되었습니다!');
      openPlayerDetail(STATE.currentPlayerData.player.player_id, null, { fresh: true });
    };
  } else {
    title.textContent = '등번호 수정 제안';
    body.innerHTML = `
      <div class="field" style="margin-bottom:8px;"><label>올바른 등번호 (현재 #${esc(curJno)})</label><input id="cr-no" placeholder="예: 10"></div>
      <div class="field"><label>사유</label><input id="cr-rsn" placeholder="예: 10번 선수입니다"></div>`;
    btn.onclick = async () => {
      try {
        await apiPostJson(`/api/events/${evId}/correction`, {
          suggested_jersey_no: document.getElementById('cr-no').value,
          reason: document.getElementById('cr-rsn').value,
        });
      } catch (err) { toast(err.message); return; }
      closeModal('modal-event-action');
      toast('등번호 수정 제안이 등록되었습니다!');
    };
  }
  openModalEl('modal-event-action');
}

/* ==================== VIEW 4: 전국 팀 지도 (실제 Leaflet 180팀) ==================== */
function onMapTypeChange() {
  const t = document.getElementById('m-type').value;
  const lbl = document.getElementById('m-cat-label');
  const sel = document.getElementById('m-cat');
  let opts = ['전체','초등부','중등부','고등부','대학부','유소년 U8','유소년 U9','유소년 U10','유소년 U11','유소년 U12','유소년 U15','학교스포츠클럽','동호회'];
  if (t === '학교운동부') { lbl.textContent = '종별'; opts = ['전체','초등부','중등부','고등부','대학부']; }
  else if (t === '전문클럽' || t === '유소년클럽') { lbl.textContent = '연령대'; opts = ['전체','유소년 U8','유소년 U9','유소년 U10','유소년 U11','유소년 U12','유소년 U15']; }
  else if (t === '동호회') { lbl.textContent = '종별'; opts = ['전체','동호회']; }
  else { lbl.textContent = '종별 · 연령'; }
  sel.innerHTML = opts.map(o => `<option value="${o}">${o}</option>`).join('');
  loadTeamsMap();
}

/* W1: 팀 지도 응답은 지도에 찍을 좌표 있는 팀(map_teams)과 표 한 쪽(teams, 60팀씩)으로 나뉘어 온다.
   대부분의 팀에서 같은 값(성별·문의 안내·전적 문구)은 응답의 defaults 에 한 번만 실려 온다 → 여기서 채워 쓴다. */
const MAP_PAGE_SIZE = 60;
function mapTeamWithDefaults(tm, defaults) {
  const d = defaults || {};
  return {
    gender: d.gender ?? '혼성',
    inquiry_info: d.inquiry_info ?? '협회·구단 공식 채널 문의',
    record_str: d.record_str ?? '경기 수집 대기',
    avg_pts: d.avg_pts ?? 0,
    address: tm.region_full || '',
    ...tm,
  };
}
function mapTableRowHtml(tm, idx) {
  return `<tr style="cursor:pointer;" data-hs-act="mapTeam" data-idx="${idx}">
        <td class="l"><strong>${esc(tm.team_name)}</strong></td>
        <td><span class="tag">${esc(TEAM_TYPE_LABELS[tm.team_type] || tm.team_type)}</span></td>
        <td>${esc(tm.category || '-')}</td><td>${esc(tm.gender)}</td><td class="l">${esc(tm.region_full)}</td>
        <td class="${tm.games>0?'pts-b':''}">${esc(tm.record_str)}</td><td class="l">${esc(tm.inquiry_info)}</td>
      </tr>`;
}
function mapMoreHtml(shown, total, hasMore) {
  const remain = Math.max(0, total - shown);
  return `<span>전체 ${total.toLocaleString()}팀 중 ${shown.toLocaleString()}팀 표시</span>` +
    (hasMore ? `<button class="btn-ghost" type="button" data-hs-act="mapMore">${Math.min(MAP_PAGE_SIZE, remain)}팀 더 보기 (남은 ${remain.toLocaleString()}팀)</button>` : '');
}
async function loadTeamsMap(append = false) {
  const t = document.getElementById('m-type').value;
  const c = document.getElementById('m-cat').value;
  const s = document.getElementById('m-sido').value;
  const q = document.getElementById('m-query').value.trim();
  const st = STATE.mapList || (STATE.mapList = { key: '', seq: 0 });
  const key = JSON.stringify([t, c, s, q]);
  if (append && st.key !== key) append = false;      // 조건이 바뀌었으면 처음부터
  const offset = append ? (STATE.mapTableTeams || []).length : 0;
  const seq = ++st.seq;
  const data = await apiGet(`/api/teams/directory?team_type=${encodeURIComponent(t)}&category=${encodeURIComponent(c)}&sido=${encodeURIComponent(s)}&query=${encodeURIComponent(q)}&limit=${MAP_PAGE_SIZE}&offset=${offset}`);
  if (seq !== st.seq) return;
  st.key = key;
  const total = Number(data.total) || 0;
  const pageTeams = (data.teams || []).map(tm => mapTeamWithDefaults(tm, data.defaults));
  if (append) {
    const base = (STATE.mapTableTeams || []).length;
    STATE.mapTableTeams = [...(STATE.mapTableTeams || []), ...pageTeams];
    const wrap = document.getElementById('map-table-wrap');
    const tbody = wrap.querySelector('tbody');
    const more = wrap.querySelector('.list-more-row');
    if (tbody) tbody.insertAdjacentHTML('beforeend', pageTeams.map((tm, i) => mapTableRowHtml(tm, base + i)).join(''));
    if (more) more.innerHTML = mapMoreHtml(STATE.mapTableTeams.length, total, Boolean(data.has_more));
    return;
  }
  const mapTeams = (data.map_teams || []).map(tm => mapTeamWithDefaults(tm, data.defaults));
  const withCoords = Number(data.with_coords ?? mapTeams.length) || 0;
  document.getElementById('map-summary-line').textContent = `검색 결과 ${total.toLocaleString()}팀 · 지도 표시 ${withCoords.toLocaleString()}팀 · 마커 클릭 시 전적 및 진학·입단 안내 확인`;

  if (!STATE.leafletMap) {
    STATE.leafletMap = L.map('leaflet-map').setView([36.35, 127.8], 7);
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', { attribution: '© OpenStreetMap' }).addTo(STATE.leafletMap);
    STATE.leafletLayer = L.layerGroup().addTo(STATE.leafletMap);
  }
  STATE.leafletLayer.clearLayers();
  const bounds = [];
  mapTeams.forEach(team => {
    if (!team.lat || !team.lng) return;
    bounds.push([team.lat, team.lng]);
    const color = TEAM_TYPE_COLORS[team.team_type] || '#4B5563';
    const hasRec = team.games > 0;
    const mk = L.circleMarker([team.lat, team.lng], {
      radius: hasRec ? 8 : 6,
      fillColor: color,
      color: hasRec ? '#0F1419' : '#FFFFFF',
      weight: hasRec ? 2.2 : 1.5,
      fillOpacity: 0.9,
    }).addTo(STATE.leafletLayer);
    mk.on('click', () => showMapTeamPanel(team));
  });
  if (bounds.length > 1) STATE.leafletMap.fitBounds(bounds, { padding: [24, 24] });
  else if (bounds.length === 1) STATE.leafletMap.setView(bounds[0], 13);
  STATE.mapTableTeams = pageTeams;
  if (pageTeams.length) {
    showMapTeamPanel(pageTeams[0]);
  } else {
    document.getElementById('map-selected-panel').innerHTML = '<div class="sec-sub" style="padding:18px 4px;">조건에 맞는 팀이 없습니다. 검색 조건을 바꿔 보세요.</div>';
  }
  document.getElementById('map-table-wrap').innerHTML = !pageTeams.length ? '' : `
    <table class="box">
      <thead><tr><th class="l">팀명</th><th>소속 유형</th><th>종별</th><th>성별</th><th class="l">지역</th><th>HoopStat 전적</th><th class="l">진학 · 입단 안내</th></tr></thead>
      <tbody>${pageTeams.map((tm, idx) => mapTableRowHtml(tm, idx)).join('')}</tbody>
    </table>
    <div class="list-more-row">${mapMoreHtml(pageTeams.length, total, Boolean(data.has_more))}</div>`;
}

function showMapTeamPanel(tm) {
  document.getElementById('map-selected-panel').innerHTML = `
    <div class="sec-head">
      <h2 class="sec-title">${esc(tm.team_name)}</h2>
      <span class="tag tag-accent">${esc(TEAM_TYPE_LABELS[tm.team_type] || tm.team_type)}</span>
    </div>
    <div class="sec-sub" style="margin-bottom:12px;">${esc(tm.category)} · ${esc(tm.gender)} · ${esc(tm.address)}</div>
    <div style="padding:12px 14px; background:var(--surface-sub); border:1px solid var(--line); border-radius:9px; margin-bottom:10px;">
      <div style="font-size:11.5px; color:var(--ink-3); font-weight:700;">HoopStat 공식 전적</div>
      <div style="font-size:16px; font-weight:900; margin-top:3px;">${esc(tm.record_str)}${tm.games > 0 ? ` · 평균 ${esc(tm.avg_pts)}점` : ''}</div>
    </div>
    <div style="padding:12px 14px; background:var(--surface-sub); border:1px solid var(--line); border-radius:9px; margin-bottom:14px;">
      <div style="font-size:11.5px; color:var(--ink-3); font-weight:700;">진학 · 입단 문의 안내</div>
      <div style="font-size:13px; margin-top:3px;">${esc(tm.inquiry_info)}</div>
    </div>
    <button class="btn-primary" style="width:100%;" data-hs-act="teamPage" data-team="${esc(tm.team_name)}" data-cat="">팀 전용 페이지 보기 ›</button>
    <button class="btn-ghost" style="width:100%; margin-top:8px;" data-hs-act="teamGamesQuery" data-team="${esc(tm.team_name)}">이 팀 경기 기록 검색 ›</button>
    <div style="margin-top:8px;">${favTeamBtnHtml(tm.team_name, tm.category, false)}</div>`;
}

/* ==================== VIEW 5: 영상 · 기록지 등록 ==================== */
async function populateUploadGameSelect() {
  const data = await apiGet('/api/games');
  const listEl = document.getElementById('mv-game-results');
  if (listEl) _renderMultiGameCandidates(data.games || []);
}
let _mvSearchTimer = null;
function searchMultiTargetGames(q) {
  if (_mvSearchTimer) clearTimeout(_mvSearchTimer);
  _mvSearchTimer = setTimeout(async () => {
    const query = (q || '').trim();
    const url = query.length >= 1
      ? `/api/games?query=${encodeURIComponent(query)}&limit=15`
      : '/api/games?limit=12';
    try {
      const data = await apiGet(url);
      _renderMultiGameCandidates(data.games || []);
    } catch (e) {}
  }, 280);
}
function _renderMultiGameCandidates(games) {
  const box = document.getElementById('mv-game-results');
  if (!box) return;
  if (!games.length) {
    box.innerHTML = '<div class="sec-sub" style="padding:8px;">검색된 경기가 없습니다.</div>';
    return;
  }
  box.innerHTML = games.map(g => {
    const label = `[${g.game_date}] ${g.team_a} vs ${g.team_b} · ${g.tournament}`;
    return `<button type="button" class="btn-ghost btn-sm" style="width:100%;justify-content:flex-start;text-align:left;height:auto;padding:7px 10px;white-space:normal;line-height:1.35;" data-hs-act="pickMultiGame" data-gid="${esc(g.id)}" data-label="${esc(label)}">
      <span><strong>${esc(g.team_a)} vs ${esc(g.team_b)}</strong> <span style="color:var(--ink-3);font-size:11px;">(${esc(g.game_date)} · ${esc(g.tournament)})</span></span>
    </button>`;
  }).join('');
}
function selectMultiTargetGame(gid, label) {
  const inp = document.getElementById('mv-game-sel');
  const sel = document.getElementById('mv-game-selected');
  if (inp) inp.value = String(gid);
  if (sel) {
    sel.style.display = 'block';
    sel.innerHTML = `<strong style="color:var(--accent);">선택된 경기 #${esc(gid)}</strong> · ${esc(label)}`;
  }
  const box = document.getElementById('mv-game-results');
  if (box) box.innerHTML = '';
}
function switchMvSub(mode, btn) {
  btn.parentElement.querySelectorAll('.subtab-btn').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  document.getElementById('mv-form-url').style.display = mode === 'url' ? 'block' : 'none';
  document.getElementById('mv-form-file').style.display = mode === 'file' ? 'block' : 'none';
}
async function submitNewGame(e) {
  e.preventDefault();
  const yt = (document.getElementById('up-yt-url')?.value || '').trim();
  const vf = document.getElementById('up-vid-file')?.files?.[0];
  if (!yt && !vf) { toast('유튜브 URL 또는 직접 촬영 영상 파일 중 하나를 입력해 주세요.'); return; }
  if (vf && vf.size > 30 * 1024 * 1024) {
    toast('직접 업로드는 30MB 이하만 지원합니다. 대용량 풀경기는 유튜브(일부공개) 링크로 올려주세요.');
    return;
  }
  if (!hsCanWrite()) { hsHandleAuthRequired('로그인한 회원만 경기를 등록할 수 있습니다.'); return; }
  const fd = new FormData(e.target);
  const r = await fetch('/api/games', { method: 'POST', headers: hsHeaders('/api/games', { write: true }), body: fd });
  const data = await r.json().catch(() => ({}));
  if (r.status === 401) { hsHandleAuthRequired(data.detail); return; }
  if (!r.ok) { toast(data.detail || '등록 실패'); return; }
  toast(data.message);
  e.target.reset();
  loadGames();
}
const HS_MAX_UPLOAD_BYTES = 50 * 1024 * 1024;
async function submitMultiVideoUrl(e) {
  e.preventDefault();
  const gid = document.getElementById('mv-game-sel').value;
  if (!gid) { toast('먼저 위에서 대상 경기를 검색해 선택해 주세요.'); return; }
  if (!hsCanWrite()) { hsHandleAuthRequired('로그인한 회원만 영상을 추가할 수 있습니다.'); return; }
  try {
    const res = await apiPostJson(`/api/games/${gid}/videos`, {
      youtube_url: document.getElementById('mv-url').value,
      camera_angle: document.getElementById('mv-angle').value,
      quality_score: parseInt(document.getElementById('mv-qual').value, 10),
      best_for_half: document.getElementById('mv-half').value,
    });
    toast(res.message);
    document.getElementById('mv-url').value = '';
  } catch (err) { toast(err.message); }
}
async function submitDirectVideoFile(e) {
  e.preventDefault();
  const gid = document.getElementById('mv-game-sel').value;
  if (!gid) { toast('먼저 위에서 대상 경기를 검색해 선택해 주세요.'); return; }
  if (!hsCanWrite()) { hsHandleAuthRequired('로그인한 회원만 영상을 올릴 수 있습니다.'); return; }
  const vf = document.getElementById('dv-file').files[0];
  if (!vf) { toast('업로드할 영상 파일을 선택해 주세요.'); return; }
  if (vf.size > HS_MAX_UPLOAD_BYTES) { toast('영상 파일은 50MB 이하만 올릴 수 있습니다. 대용량 풀경기는 유튜브(일부공개) 링크로 등록해 주세요.'); return; }
  const fd = new FormData();
  fd.append('video_file', vf);
  fd.append('camera_angle', document.getElementById('dv-angle').value);
  fd.append('best_for_half', document.getElementById('dv-half').value);
  toast('AI가 농구 경기 영상인지 검수 중입니다...');
  const url = `/api/games/${encodeURIComponent(gid)}/videos/upload`;
  const r = await fetch(url, { method: 'POST', headers: hsHeaders(url, { write: true }), body: fd });
  const data = await r.json().catch(() => ({}));
  if (r.status === 401) { hsHandleAuthRequired(data.detail); return; }
  if (!r.ok) { toast(data.detail || '업로드 실패'); return; }
  toast(data.message || '처리 완료');
}
async function submitAttachScoresheet(e) {
  e.preventDefault();
  const gid = document.getElementById('mv-game-sel').value;
  if (!gid) { toast('먼저 위에서 대상 경기를 검색해 선택해 주세요.'); return; }
  if (!hsCanWrite()) { hsHandleAuthRequired('로그인한 회원만 기록지를 첨부할 수 있습니다.'); return; }
  const fd = new FormData();
  const f = document.getElementById('att-ss-file').files[0];
  if (f && f.size > HS_MAX_UPLOAD_BYTES) { toast('기록지 파일은 50MB 이하만 첨부할 수 있습니다.'); return; }
  if (f) fd.append('scoresheet_file', f);
  fd.append('scoresheet_memo', document.getElementById('att-ss-memo').value);
  const url = `/api/games/${encodeURIComponent(gid)}/scoresheet`;
  const r = await fetch(url, { method: 'POST', headers: hsHeaders(url, { write: true }), body: fd });
  const data = await r.json().catch(() => ({}));
  if (r.status === 401) { hsHandleAuthRequired(data.detail); return; }
  if (!r.ok) { toast(data.detail || '첨부 실패'); return; }
  toast(data.message);
}

/* ==================== 관리자 PIN & 모달 ==================== */
function openAdminModal() {
  if (STATE.adminPin) { switchView('admin'); return; }
  openModalEl('modal-admin');
}
function closeModal(id) {
  const el = document.getElementById(id);
  if (el) el.classList.remove('open');
  if (history.state && history.state.hoopstat && history.state.modalId === id) {
    history.back();
  }
}
async function verifyAdminPin() {
  const pin = document.getElementById('admin-pin-in').value.trim();
  if (!pin || /[^\x21-\x7E]/.test(pin)) { toast('관리자 PIN을 정확히 입력해 주세요.'); return; }
  try {
    const r = await fetch('/api/admin/verify', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-HS-Client': 'web-v4', 'X-Admin-Pin': pin },
      body: '{}',
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || '관리자 인증에 실패했습니다.');
    STATE.adminPin = pin;
    document.getElementById('admin-pin-in').value = '';
    document.getElementById('nav-admin-btn').style.display = 'inline-block';
    hsFitTopbar();
    document.getElementById('footer-admin-btn').textContent = '관리자 모드 (열기)';
    document.getElementById('footer-admin-btn').style.display = '';
    // 모달 닫기(history.back)와 화면 전환(pushState)이 겹치면 모달이 다시 열릴 수 있어, 모달 상태를 교체한 뒤 이동한다.
    document.getElementById('modal-admin').classList.remove('open');
    if (history.state && history.state.hoopstat && history.state.modalId === 'modal-admin') navReplace({ modalId: null });
    toast('관리자 모드가 활성화되었습니다.');
    switchView('admin');
  } catch (err) { toast(err.message); }
}
function logoutAdmin() {
  STATE.adminPin = null;
  document.getElementById('nav-admin-btn').style.display = 'none';
  hsFitTopbar();
  document.getElementById('footer-admin-btn').textContent = '관리자 로그인';
  switchView('games');
}
async function loadAdminCorrections() {
  if (!STATE.adminPin) return;
  const data = await apiGet('/api/admin/corrections');
  document.getElementById('admin-corrections-list').innerHTML = data.pending.length ? data.pending.map(c => `
    <div class="tl-row" style="margin-bottom:8px;">
      <div class="tl-desc">[${fmtMmss(c.timestamp_sec)}] ${esc(c.team_name)} #${esc(c.current_jersey_no)} → <strong>#${esc(c.suggested_jersey_no)}</strong> (${esc(c.event_type)}) <small>사유: ${esc(c.reason || '-')}</small></div>
      <div style="display:flex; gap:6px;">
        <button class="btn-primary btn-sm" onclick="handleCorrection(${c.id}, 'approve')">승인</button>
        <button class="btn-ghost btn-sm" onclick="handleCorrection(${c.id}, 'reject')">거절</button>
      </div>
    </div>
  `).join('') : '<div class="sec-sub">승인 대기 중인 수정 제안이 없습니다.</div>';
}
async function handleCorrection(cid, action) {
  await apiPostJson(`/api/admin/corrections/${cid}/${action}`, {});
  toast(action === 'approve' ? '수정 제안을 승인했습니다.' : '수정 제안을 거절했습니다.');
  loadAdminCorrections();
}
async function openPlayerEditModal() {
  const p = STATE.currentPlayerData.player;
  // 공개 API는 비공개 선수의 실명을 내려주지 않으므로, 관리자 전용 API로 원본을 받아 채운다.
  let src = { real_name: p.is_name_public ? (p.real_name || '') : '', is_name_public: p.is_name_public, birth_year: p.is_name_public ? p.birth_year : null };
  try { src = await apiGet(`/api/admin/players/${p.player_id}`); } catch (err) {}
  document.getElementById('ep-name').value = src.real_name || '';
  document.getElementById('ep-by').value = src.birth_year ? src.birth_year : '';
  document.getElementById('ep-pub').checked = Boolean(src.is_name_public);
  openModalEl('modal-edit-player');
}
async function savePlayerEdit() {
  const p = STATE.currentPlayerData.player;
  const by = document.getElementById('ep-by').value.trim();
  const rname = document.getElementById('ep-name').value.trim();
  await apiPostJson(`/api/admin/players/${p.player_id}`, {
    real_name: (p.is_name_public || rname) ? rname : null,
    is_name_public: document.getElementById('ep-pub').checked,
    birth_year: /^\d{4}$/.test(by) ? parseInt(by, 10) : null,
  });
  closeModal('modal-edit-player');
  toast('선수 정보가 저장되었습니다!');
  openPlayerDetail(p.player_id, null, { fresh: true });
}

/* ==================== 선수 기록 병합 · 복수 소속 · 이적 관리 ==================== */
async function openPlayerMergeModal() {
  const data = STATE.currentPlayerData;
  if (!data) return;
  const p = data.player;
  document.getElementById('pm-note').value = '';
  document.getElementById('pm-manual-q').value = '';
  document.getElementById('pm-manual-list').innerHTML = '';

  // 1. 현재 등록된 소속 라벨 표시
  const affs = p.affiliations || [{ team_name: p.team_name, category: p.category, status: 'active', is_primary: 1 }];
  document.getElementById('pm-affiliations-list').innerHTML = affs.map(a => {
    const badge = a.status === 'active'
      ? '<span class="tag tag-green">현재 소속</span>'
      : (a.status === 'former' ? '<span class="tag">이전 소속(이적)</span>' : '<span class="tag">숨김</span>');
    const adminBtns = STATE.adminPin ? `
      <div style="display:flex;gap:4px;">
        <button class="btn-ghost btn-sm" style="height:24px;font-size:11px;" data-hs-act="adminAff" data-pid="${esc(p.player_id)}" data-team="${esc(a.team_name)}" data-status="active">현재</button>
        <button class="btn-ghost btn-sm" style="height:24px;font-size:11px;" data-hs-act="adminAff" data-pid="${esc(p.player_id)}" data-team="${esc(a.team_name)}" data-status="former">이적(전소속)</button>
        <button class="btn-ghost btn-sm" style="height:24px;font-size:11px;" data-hs-act="adminAff" data-pid="${esc(p.player_id)}" data-team="${esc(a.team_name)}" data-status="hidden">숨김</button>
      </div>` : '';
    return `<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:6px 8px;background:var(--surface-sub);border:1px solid var(--line);border-radius:7px;font-size:13px;">
      <span><strong>${esc(a.team_name)}</strong> ${badge}</span>${adminBtns}
    </div>`;
  }).join('');

  // 2. 유사 선수 자동 추천 조회
  document.getElementById('pm-similar-list').innerHTML = '<div class="sec-sub">유사 기록 찾는 중...</div>';
  openModalEl('modal-player-merge');
  try {
    const res = await apiGet(`/api/players/${p.player_id}/similar`);
    const cands = res.candidates || [];
    document.getElementById('pm-similar-list').innerHTML = cands.length ? cands.map(c => renderMergeCandidateCard(p.player_id, c)).join('')
      : '<div class="sec-sub">동명이인·유사 이름의 다른 팀 기록이 발견되지 않았습니다. 아래 검색으로 직접 찾을 수 있습니다.</div>';
  } catch (err) {
    document.getElementById('pm-similar-list').innerHTML = `<div class="sec-sub">${esc(err.message)}</div>`;
  }
}

function renderMergeCandidateCard(primaryPid, c) {
  return `<div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;padding:9px 11px;background:var(--surface-sub);border:1px solid var(--line);border-radius:8px;font-size:12.5px;">
    <div>
      <strong>${esc(c.team_name)}</strong> #${esc(c.jersey_no)} ${esc(c.real_name || c.name_display || '미등록')}
      <span class="${catTagClass(c.category)}">${esc(c.category || '미지정')}</span>
      <div class="sec-sub">${c.games_played || 0}경기 · 총 ${c.total_pts || 0}득점</div>
    </div>
    <div style="display:flex;gap:5px;">
      <button class="btn-primary btn-sm" onclick="submitPlayerMergeRequest(${primaryPid}, ${c.player_id}, 'merge')">복수 소속 병합</button>
      <button class="btn-dark btn-sm" onclick="submitPlayerMergeRequest(${primaryPid}, ${c.player_id}, 'transfer')">팀 이적 신청</button>
    </div>
  </div>`;
}

async function searchManualMergeCandidates() {
  const q = document.getElementById('pm-manual-q').value.trim();
  const pid = STATE.currentPlayerData?.player?.player_id;
  if (!q || !pid) return;
  const data = await apiGet(`/api/rankings/players?period=all&query=${encodeURIComponent(q)}`);
  const list = (data.players || []).filter(x => x.player_id !== pid).slice(0, 8);
  document.getElementById('pm-manual-list').innerHTML = list.length
    ? list.map(c => renderMergeCandidateCard(pid, c)).join('')
    : '<div class="sec-sub">검색 결과가 없습니다.</div>';
}

async function submitPlayerMergeRequest(primaryPid, secondaryPid, actionType) {
  if (!hsCanWrite()) { hsHandleAuthRequired('로그인한 회원만 기록 병합·이적 요청을 보낼 수 있습니다.'); return; }
  const note = document.getElementById('pm-note').value.trim();
  try {
    await apiPostJson('/api/players/merge-request', {
      primary_player_id: primaryPid,
      secondary_player_id: secondaryPid,
      action_type: actionType,
      requester_note: note,
    });
    toast(actionType === 'merge' ? '복수 소속 기록 병합 요청이 접수되었습니다! (관리자 승인 시 합산)' : '팀 이적(기존 라벨 이전) 요청이 접수되었습니다!');
    closeModal('modal-player-merge');
  } catch (err) { toast(err.message); }
}

async function adminChangeAffiliation(playerId, teamName, status) {
  await apiPostJson(`/api/admin/players/${playerId}/affiliation`, { team_name: teamName, status });
  toast({ active: '현재 소속으로 변경했습니다', former: '이전 소속으로 변경했습니다', hidden: '소속을 숨겼습니다' }[status] || '소속 상태를 변경했습니다');
  await openPlayerDetail(playerId);
  openPlayerMergeModal();
}

async function loadAdminMerges(status = '대기', btn = null) {
  if (!STATE.adminPin) return;
  if (btn) {
    document.querySelectorAll('#admin-merge-tabs .subtab-btn').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
  }
  const data = await apiGet(`/api/admin/merges?status=${encodeURIComponent(status)}`);
  const reqs = data.requests || [];
  document.getElementById('admin-merges-list').innerHTML = reqs.length ? reqs.map(r => {
    const typeLbl = r.action_type === 'transfer' ? '팀 이적(전소속 처리)' : '복수 소속 기록 합산';
    const actBtns = status === '대기'
      ? `<button class="btn-primary btn-sm" onclick="adminActMerge(${r.id}, 'approve')">승인(합산)</button>
         <button class="btn-ghost btn-sm" onclick="adminActMerge(${r.id}, 'reject')">거절</button>`
      : (status === '승인'
          ? `<button class="btn-dark btn-sm" onclick="adminActMerge(${r.id}, 'revert')">되돌리기(Undo)</button>`
          : '');
    return `<div class="tl-row" style="margin-bottom:8px;">
      <div class="tl-desc">
        <span class="tag tag-accent">${typeLbl}</span>
        <strong>${esc(r.primary_team_name)} #${esc(r.primary_jersey_no)} ${esc(r.primary_name || '미등록')}</strong>
        ← ${esc(r.secondary_team_name)} #${esc(r.secondary_jersey_no)} ${esc(r.secondary_name || '미등록')} (${r.secondary_pts || 0}점)
        <small>메모: ${esc(r.requester_note || '-')}</small>
      </div>
      <div style="display:flex;gap:6px;">${actBtns}</div>
    </div>`;
  }).join('') : `<div class="sec-sub">'${esc(status)}' 상태의 선수 병합·이적 요청이 없습니다.</div>`;
}

async function adminActMerge(reqId, action) {
  try {
    await apiPostJson(`/api/admin/merges/${reqId}/${action}`, {});
    const msg = action === 'approve' ? '선수 병합·이적을 승인했습니다!' : (action === 'revert' ? '병합을 안전하게 되돌렸습니다!' : '요청을 거절했습니다.');
    toast(msg);
    loadAdminMerges(action === 'revert' ? '승인' : '대기');
  } catch (err) { toast(err.message); }
}

window.addEventListener('DOMContentLoaded', initApp);


/* ==================== Home Hero 4-Stage Real-Video Motion Controller (2026-12-16) ==================== */
let _hmTimer = null;
let _hmIdx = 0;
const _HM_DURATIONS = [4600, 2600, 2600, 3600];

function _animateStatTick(elId, fromVal, toVal, dec) {
  const el = document.getElementById(elId);
  if (!el) return;
  el.textContent = fromVal.toFixed(dec);
  const start = performance.now();
  const dur = 850;
  function tick(now) {
    const t = Math.min(1, (now - start) / dur);
    const eased = 1 - Math.pow(1 - t, 3);
    el.textContent = (fromVal + (toVal - fromVal) * eased).toFixed(dec);
    if (t < 1) requestAnimationFrame(tick);
  }
  setTimeout(() => requestAnimationFrame(tick), 260);
}

function setHeroMotionStep(idx, manual) {
  _hmIdx = ((idx % 4) + 4) % 4;
  document.querySelectorAll('.hm-scene').forEach(el => {
    el.classList.toggle('active', Number(el.dataset.scene) === _hmIdx);
  });
  document.querySelectorAll('.hm-step').forEach(el => {
    el.classList.toggle('active', Number(el.dataset.step) === _hmIdx);
  });
  const vid = document.getElementById('hm-video');
  if (vid) {
    if (_hmIdx === 0) {
      try { vid.currentTime = 0; vid.play().catch(() => {}); } catch (e) {}
    } else {
      try { vid.pause(); } catch (e) {}
    }
  }
  if (_hmIdx === 3) {
    _animateStatTick('hm-val-ppg', 21.8, 22.5, 1);
    _animateStatTick('hm-val-rpg', 12.8, 13.3, 1);
    _animateStatTick('hm-val-apg', 3.8, 4.0, 1);
    _animateStatTick('hm-val-spg', 3.0, 3.2, 1);
    _animateStatTick('hm-val-eff', 31.4, 33.2, 1);
  }
  if (_hmTimer) clearTimeout(_hmTimer);
  _hmTimer = setTimeout(() => {
    const homeSec = document.getElementById('view-games');
    if (homeSec && homeSec.classList.contains('active') && !document.hidden) {
      setHeroMotionStep(_hmIdx + 1, false);
    } else {
      _hmTimer = setTimeout(() => setHeroMotionStep(_hmIdx, false), 2000);
    }
  }, manual ? _HM_DURATIONS[_hmIdx] + 1500 : _HM_DURATIONS[_hmIdx]);
}

document.addEventListener('DOMContentLoaded', () => {
  if (document.getElementById('hm-stage')) {
    setHeroMotionStep(0, false);
  }
});


/* ==================== 회원가입 · 로그인 (5종 회원유형) ==================== */
STATE.user = null;

async function initAuthSession() {
  const tok = localStorage.getItem('hs_auth_token');
  if (!tok) { _renderAuthButton(); return; }
  try {
    const r = await fetch('/api/auth/me', { headers: { 'X-HS-Token': tok, 'X-HS-Client': 'web-v4' } });
    if (!r.ok) throw new Error('auth check failed');  // 일시 오류(429·5xx)로는 로그인 토큰을 지우지 않는다
    const d = await r.json();
    if (d.logged_in && d.user) {
      STATE.user = d.user;
      favSyncOnLogin();
    } else {
      localStorage.removeItem('hs_auth_token');
      STATE.user = null;
    }
  } catch (e) { STATE.user = null; }
  _renderAuthButton();
}

function _renderAuthButton() {
  const btn = document.getElementById('btn-auth-top');
  if (!btn) return;
  const bpDisp = document.getElementById('bp-author-display');
  // 전용 /signup · 비밀번호 찾기 링크는 로그인하지 않은 방문자에게만 보인다
  const signupTop = document.getElementById('btn-signup-top');
  if (signupTop) signupTop.style.display = STATE.user ? 'none' : '';
  document.querySelectorAll('[data-guest-only]').forEach((a) => { a.style.display = STATE.user ? 'none' : ''; });
  // W1: 회원 탈퇴 같은 회원 전용 링크는 로그인한 회원에게만 보인다
  document.querySelectorAll('[data-user-only]').forEach((a) => { a.style.display = STATE.user ? '' : 'none'; });
  hsFitTopbarSoon();   // 버튼 글자("로그인" ↔ "이름 (회원유형)") 길이가 바뀌면 상단바 폭을 다시 맞춘다
  if (STATE.user) {
    btn.textContent = `${STATE.user.name} (${STATE.user.role})`;
    btn.title = `${STATE.user.name} (${STATE.user.role})`;
    const upSub = document.getElementById('up-submitted-by');
    if (bpDisp) bpDisp.value = `${STATE.user.name} (${STATE.user.role})`;
    if (upSub) upSub.value = STATE.user.role;
  } else {
    btn.textContent = '로그인';
    btn.removeAttribute('title');
    if (bpDisp) bpDisp.value = '';
    const f = document.getElementById('board-write-form');
    if (f) f.style.display = 'none';
  }
}

function openAuthModal() {
  const logged = document.getElementById('auth-logged-panel');
  const guest = document.getElementById('auth-guest-panel');
  if (STATE.user) {
    if (logged) logged.style.display = 'block';
    if (guest) guest.style.display = 'none';
    document.getElementById('auth-user-name').textContent = `${STATE.user.name} · ${STATE.user.role}`;
    document.getElementById('auth-user-meta').textContent = `${STATE.user.email}${STATE.user.org_name ? ' · ' + STATE.user.org_name : ''} · 상태: ${STATE.user.verified_status || '미인증'}`;
  } else {
    if (logged) logged.style.display = 'none';
    if (guest) guest.style.display = 'block';
    switchAuthTab('login');
  }
  openModalEl('modal-auth');
}

function switchAuthTab(mode) {
  document.getElementById('auth-tab-login').classList.toggle('active', mode === 'login');
  document.getElementById('auth-tab-reg').classList.toggle('active', mode === 'register');
  document.getElementById('form-login').style.display = mode === 'login' ? 'block' : 'none';
  document.getElementById('form-register').style.display = mode === 'register' ? 'block' : 'none';
}

async function submitLogin(e) {
  e.preventDefault();
  try {
    const res = await apiPostJson('/api/auth/login', {
      email: document.getElementById('login-email').value,
      password: document.getElementById('login-pw').value,
    });
    localStorage.setItem('hs_auth_token', res.token);
    STATE.user = res.user;
    _renderAuthButton();
    closeModalEl('modal-auth');
    toast(res.message);
    favSyncOnLogin();
  } catch (err) { toast(err.message || '로그인 실패'); }
}

/* A10: 필수 개인정보 수집·이용 동의 확인. 미체크면 안내를 띄우고 false를 돌려준다. */
function hsRequireConsent(boxId, msg) {
  const box = document.getElementById(boxId);
  if (box && box.checked) { hsClearConsentError(boxId); return true; }
  const err = document.getElementById(`${boxId}-err`);
  if (err) err.style.display = 'block';
  if (box) {
    const row = box.closest('.consent-row');
    if (row) row.classList.add('invalid');
    box.focus();
  }
  toast(msg);
  return false;
}
function hsClearConsentError(boxId) {
  const err = document.getElementById(`${boxId}-err`);
  if (err) err.style.display = 'none';
  const box = document.getElementById(boxId);
  const row = box && box.closest('.consent-row');
  if (row) row.classList.remove('invalid');
}

async function submitRegister(e) {
  e.preventDefault();
  if (!hsRequireConsent('reg-agree', '이용약관과 개인정보처리방침에 동의해야 가입할 수 있어요.')) return;
  try {
    const res = await apiPostJson('/api/auth/register', {
      role: document.getElementById('reg-role').value,
      name: document.getElementById('reg-name').value,
      org_name: document.getElementById('reg-org').value,
      email: document.getElementById('reg-email').value,
      password: document.getElementById('reg-pw').value,
      agree_terms: true,
    });
    localStorage.setItem('hs_auth_token', res.token);
    STATE.user = res.user;
    _renderAuthButton();
    closeModalEl('modal-auth');
    toast(res.message);
    favSyncOnLogin();
  } catch (err) { toast(err.message || '회원가입 실패'); }
}

function logoutUser() {
  favOnLogout();
  localStorage.removeItem('hs_auth_token');
  STATE.user = null;
  _renderAuthButton();
  renderFavQuick();
  closeModalEl('modal-auth');
  toast('로그아웃되었습니다.');
}

/* ==================== 문의 · 건의 · 기록수정 통합 게시판 ==================== */
STATE.boardPrefix = '전체';

function toggleBoardWriteForm(forceOpen) {
  const f = document.getElementById('board-write-form');
  if (!f) return;
  const show = typeof forceOpen === 'boolean' ? forceOpen : (f.style.display === 'none');
  if (show && (!STATE.user || !localStorage.getItem('hs_auth_token'))) {
    toast('스팸 방지를 위해 로그인한 회원만 글을 작성할 수 있습니다.');
    openAuthModal();
    return;
  }
  f.style.display = show ? 'block' : 'none';
  if (show) _renderAuthButton();
}

function selectBoardPrefix(prefix, btn) {
  STATE.boardPrefix = prefix;
  document.querySelectorAll('#board-prefix-chips .chip').forEach(c => c.classList.remove('accent-active'));
  if (btn) btn.classList.add('accent-active');
  loadBoardPosts();
}

async function loadBoardPosts() {
  const q = (document.getElementById('board-search')?.value || '').trim();
  const list = document.getElementById('board-list');
  if (!list) return;
  try {
    const data = await apiGet(`/api/board?prefix=${encodeURIComponent(STATE.boardPrefix)}&q=${encodeURIComponent(q)}&limit=30`);
    const posts = data.posts || [];
    if (!posts.length) {
      list.innerHTML = '<div class="sec-sub" style="padding:20px;text-align:center;">등록된 게시글이 없습니다. 첫 번째 문의나 건의를 남겨보세요!</div>';
      return;
    }
    list.innerHTML = posts.map(p => {
      const pCls = p.prefix === '기록수정' ? 'tag orange' : (p.prefix === '건의' ? 'tag blue' : 'tag');
      const sCls = p.status === '답변완료' ? 'tag green' : 'tag';
      const replyHtml = p.admin_reply
        ? `<div style="margin-top:10px;padding:10px 12px;border-radius:8px;background:rgba(232,108,44,0.10);border:1px solid rgba(232,108,44,0.35);font-size:12.5px;line-height:1.55;">
            <strong style="color:#FDBA74;">HoopStat 운영팀 답변</strong><div style="margin-top:4px;color:var(--ink);white-space:pre-wrap;">${esc(p.admin_reply)}</div>
          </div>`
        : '';
      return `<details style="background:var(--surface-sub);border:1px solid var(--line);border-radius:10px;padding:12px 14px;">
        <summary style="cursor:pointer;list-style:none;display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
          <div style="display:flex;align-items:center;gap:7px;flex-wrap:wrap;min-width:0;">
            <span class="${pCls}">[${esc(p.prefix)}]</span>
            <strong style="font-size:14px;color:var(--ink);">${esc(p.title)}</strong>
          </div>
          <div style="display:flex;align-items:center;gap:8px;font-size:11.5px;color:var(--ink-3);">
            <span>${esc(p.author_name)} (${esc(p.author_role || '일반')})</span>
            <span>${esc((p.created_at || '').slice(0, 10))}</span>
            <span class="${sCls}">${esc(p.status)}</span>
          </div>
        </summary>
        <div style="margin-top:10px;padding-top:10px;border-top:1px solid var(--line);font-size:13px;color:var(--ink-2);line-height:1.65;white-space:pre-wrap;">${esc(p.content)}</div>
        ${replyHtml}
      </details>`;
    }).join('');
  } catch (e) {
    list.innerHTML = '<div class="sec-sub">게시판을 불러오지 못했습니다.</div>';
  }
}

async function submitBoardPost(e) {
  e.preventDefault();
  const tok = localStorage.getItem('hs_auth_token');
  if (!STATE.user || !tok) {
    toast('로그인한 회원만 글을 작성할 수 있습니다.');
    openAuthModal();
    return;
  }
  const headers = { 'Content-Type': 'application/json', 'X-HS-Client': 'web-v4', 'X-HS-Token': tok };
  const r = await fetch('/api/board', {
    method: 'POST',
    headers,
    body: JSON.stringify({
      prefix: document.getElementById('bp-prefix').value,
      title: document.getElementById('bp-title').value,
      content: document.getElementById('bp-content').value,
    }),
  });
  const d = await r.json();
  if (r.status === 401) {
    toast(d.detail || '로그인이 필요합니다.');
    openAuthModal();
    return;
  }
  if (!r.ok) { toast(d.detail || '등록 실패'); return; }
  toast(d.message);
  e.target.reset();
  _renderAuthButton();
  toggleBoardWriteForm(false);
  loadBoardPosts();
}

document.addEventListener('DOMContentLoaded', () => { initAuthSession(); });

function closeModalEl(id) { closeModal(id); }
window.addEventListener('popstate', () => {
  document.querySelectorAll('.modal-backdrop.open').forEach(m => m.classList.remove('open'));
});


/* ==================== 대회 모집 안내 ==================== */
STATE.recruitStatus = '전체';

function toggleRecruitWriteForm(forceOpen) {
  const f = document.getElementById('recruit-write-form');
  if (!f) return;
  const show = typeof forceOpen === 'boolean' ? forceOpen : (f.style.display === 'none');
  if (show && (!STATE.user || !localStorage.getItem('hs_auth_token'))) {
    toast('로그인한 회원만 대회 모집 공고를 등록할 수 있습니다.');
    openAuthModal();
    return;
  }
  f.style.display = show ? 'block' : 'none';
}

function selectRecruitStatus(st, btn) {
  STATE.recruitStatus = st;
  document.querySelectorAll('#recruit-status-chips .chip').forEach(c => c.classList.remove('accent-active'));
  if (btn) btn.classList.add('accent-active');
  loadRecruitNotices();
}

async function loadRecruitNotices() {
  const q = (document.getElementById('recruit-search')?.value || '').trim();
  const list = document.getElementById('recruit-list');
  if (!list) return;
  try {
    const data = await apiGet(`/api/tournaments/recruit?status=${encodeURIComponent(STATE.recruitStatus)}&q=${encodeURIComponent(q)}&limit=50`);
    const rows = data.notices || [];
    if (!rows.length) {
      list.innerHTML = '<div class="sec-sub" style="grid-column:1/-1;padding:24px;text-align:center;">등록된 대회 모집 공고가 없습니다. 상단 [+ 대회 모집 등록]으로 첫 대회를 등록해 보세요!</div>';
      return;
    }
    list.innerHTML = rows.map(n => {
      const stCls = n.status === '모집중' ? 'tag orange' : (n.status === '예정' ? 'tag blue' : 'tag');
      const applyBtn = n.allow_direct_apply
        ? `<button class="btn-primary btn-sm" data-hs-act="recruitApply" data-nid="${esc(n.id)}" data-title="${esc(n.title)}" data-cat="${esc(n.category || '')}">HoopStat 바로 신청 (${esc(n.apply_count || 0)})</button>`
        : '';
      const extBtn = (n.apply_url && /^https?:\/\//i.test(n.apply_url))
        ? `<a class="btn-ghost btn-sm" href="${esc(n.apply_url)}" target="_blank" rel="noopener noreferrer" style="text-decoration:none;display:inline-flex;align-items:center;">공식 안내·신청 ↗</a>`
        : '';
      return `<div style="background:var(--surface-sub);border:1px solid var(--line);border-radius:12px;padding:14px;display:flex;flex-direction:column;justify-content:space-between;gap:10px;">
        <div>
          <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;margin-bottom:6px;flex-wrap:wrap;">
            <span class="${stCls}">${esc(n.status || '모집중')}</span>
            <span style="font-size:11px;color:var(--ink-3);">${esc(n.source || '직접등록')}</span>
          </div>
          <div style="font-size:15px;font-weight:900;color:var(--ink);line-height:1.35;margin-bottom:6px;">${esc(n.title)}</div>
          <div style="font-size:12px;color:var(--ink-2);line-height:1.6;">
            ${n.event_date ? `<div><strong>개최일:</strong> ${esc(n.event_date)}</div>` : ''}
            ${n.deadline_date ? `<div><strong>접수마감:</strong> <span style="color:#FDBA74;">${esc(n.deadline_date)}</span></div>` : ''}
            <div><strong>지역:</strong> ${esc(n.region || '전국')} · <strong>종별:</strong> ${esc(n.category || '전체')}</div>
            ${n.fee_info ? `<div><strong>참가비:</strong> ${esc(n.fee_info)}</div>` : ''}
            ${n.organizer ? `<div><strong>주최:</strong> ${esc(n.organizer)}</div>` : ''}
          </div>
          ${n.description ? `<div style="margin-top:8px;padding-top:8px;border-top:1px solid var(--line);font-size:12px;color:var(--ink-3);line-height:1.5;white-space:pre-wrap;">${esc(n.description)}</div>` : ''}
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;padding-top:6px;">
          ${applyBtn}
          ${extBtn}
        </div>
      </div>`;
    }).join('');
  } catch (e) {
    list.innerHTML = '<div class="sec-sub" style="grid-column:1/-1;">대회 모집 목록을 불러오지 못했습니다.</div>';
  }
}

async function submitRecruitNotice(e) {
  e.preventDefault();
  const tok = localStorage.getItem('hs_auth_token');
  if (!STATE.user || !tok) {
    toast('로그인이 필요합니다.');
    openAuthModal();
    return;
  }
  const r = await fetch('/api/tournaments/recruit', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-HS-Client': 'web-v4', 'X-HS-Token': tok },
    body: JSON.stringify({
      title: document.getElementById('rc-title').value,
      organizer: document.getElementById('rc-org').value,
      region: document.getElementById('rc-region').value,
      category: document.getElementById('rc-cat').value,
      event_date: document.getElementById('rc-evdate').value,
      deadline_date: document.getElementById('rc-deadline').value,
      fee_info: document.getElementById('rc-fee').value,
      apply_url: document.getElementById('rc-url').value,
      allow_direct_apply: document.getElementById('rc-direct').checked,
      description: document.getElementById('rc-desc').value,
    }),
  });
  const d = await r.json();
  if (!r.ok) { toast(d.detail || '등록 실패'); return; }
  toast(d.message);
  e.target.reset();
  toggleRecruitWriteForm(false);
  loadRecruitNotices();
}

function openRecruitApplyModal(noticeId, title, cat) {
  if (!STATE.user || !localStorage.getItem('hs_auth_token')) {
    toast('로그인한 회원만 대회 참가 신청을 할 수 있습니다.');
    openAuthModal();
    return;
  }
  document.getElementById('ra-notice-id').value = String(noticeId);
  document.getElementById('ra-modal-title').textContent = '대회 참가 신청';
  document.getElementById('ra-modal-sub').textContent = title;
  if (cat) document.getElementById('ra-cat').value = cat;
  if (STATE.user.name) document.getElementById('ra-name').value = STATE.user.name;
  if (STATE.user.org_name) document.getElementById('ra-team').value = STATE.user.org_name;
  openModalEl('modal-recruit-apply');
}

async function submitRecruitApply(e) {
  e.preventDefault();
  const tok = localStorage.getItem('hs_auth_token');
  if (!STATE.user || !tok) { toast('로그인이 필요합니다.'); openAuthModal(); return; }
  if (!hsRequireConsent('ra-agree', '개인정보 수집·이용에 동의해야 신청할 수 있어요.')) return;
  const nid = document.getElementById('ra-notice-id').value;
  const r = await fetch(`/api/tournaments/recruit/${nid}/apply`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-HS-Client': 'web-v4', 'X-HS-Token': tok },
    body: JSON.stringify({
      team_name: document.getElementById('ra-team').value,
      category: document.getElementById('ra-cat').value,
      contact_name: document.getElementById('ra-name').value,
      contact_phone: document.getElementById('ra-phone').value,
      player_count: Number(document.getElementById('ra-cnt').value || 10),
      memo: document.getElementById('ra-memo').value,
    }),
  });
  const d = await r.json();
  if (!r.ok) { toast(d.detail || '신청 실패'); return; }
  toast(d.message);
  e.target.reset();
  closeModalEl('modal-recruit-apply');
  loadRecruitNotices();
}


/* ==================== 홈탭 최상단: 최근 분석 완료 경기 세로 슬라이드 띠배너 ==================== */
let _arItems = [];
let _arIdx = 0;
let _arTimer = null;
let _arPaused = false;

function _arRowHeight() {
  const vp = document.querySelector('#analyzed-ribbon .ar-viewport');
  return vp ? vp.clientHeight || 44 : 44;
}

function _renderAnalyzedRibbonPos(instant = false) {
  const track = document.getElementById('ar-track');
  const counter = document.getElementById('ar-counter');
  if (!track || !_arItems.length) return;
  const h = _arRowHeight();
  track.classList.toggle('no-anim', !!instant);
  track.style.transform = `translateY(-${_arIdx * h}px)`;
  const displayIdx = (_arIdx % _arItems.length) + 1;
  if (counter) counter.textContent = `${displayIdx}/${_arItems.length}`;
}

function stepAnalyzedRibbon(delta = 1) {
  if (_arItems.length <= 1) return;
  const track = document.getElementById('ar-track');
  if (!track) return;
  if (delta > 0) {
    _arIdx += 1;
    _renderAnalyzedRibbonPos(false);
    // 복제된 마지막(첫 항목 사본)에 도달하면 애니메이션 직후 0번으로 매끄럽게 리셋
    if (_arIdx >= _arItems.length) {
      setTimeout(() => {
        _arIdx = 0;
        _renderAnalyzedRibbonPos(true);
      }, 500);
    }
  } else {
    if (_arIdx <= 0) {
      _arIdx = _arItems.length;
      _renderAnalyzedRibbonPos(true);
      requestAnimationFrame(() => {
        requestAnimationFrame(() => {
          _arIdx = _arItems.length - 1;
          _renderAnalyzedRibbonPos(false);
        });
      });
    } else {
      _arIdx -= 1;
      _renderAnalyzedRibbonPos(false);
    }
  }
}

function initAnalyzedRibbon(items) {
  const box = document.getElementById('analyzed-ribbon');
  const track = document.getElementById('ar-track');
  if (!box || !track) return;
  if (!items || !items.length) {
    box.style.display = 'none';
    return;
  }
  _arItems = items;
  _arIdx = 0;
  // 매끄러운 무한 아래->위 슬라이드를 위해 첫 번째 항목을 맨 끝에 1개 복제
  const loopList = items.length > 1 ? [...items, items[0]] : items;
  track.innerHTML = loopList.map(g => {
    const scoreTxt = (g.score_a || g.score_b) ? `${g.score_a}:${g.score_b}` : '';
    return `<div class="ar-item" onclick="openGameDetail(${g.id})" title="${esc(g.tournament)} · ${esc(g.team_a)} vs ${esc(g.team_b)}">
      <span class="ar-cat">${esc(g.category || '농구')}</span>
      <span class="ar-match">${esc(g.team_a)} vs ${esc(g.team_b)}</span>
      ${scoreTxt ? `<span class="ar-score">${scoreTxt}</span>` : ''}
      <span class="ar-tour">· ${esc(g.tournament)} (${esc(g.game_date)})</span>
      <span class="ar-ev">▶ ${g.event_count}장면</span>
    </div>`;
  }).join('');

  box.style.display = 'flex';
  _renderAnalyzedRibbonPos(true);

  if (!box.dataset.bound) {
    box.dataset.bound = '1';
    box.addEventListener('mouseenter', () => { _arPaused = true; });
    box.addEventListener('mouseleave', () => { _arPaused = false; });
    window.addEventListener('resize', () => _renderAnalyzedRibbonPos(true));
  }
  if (_arTimer) clearInterval(_arTimer);
  if (items.length > 1) {
    _arTimer = setInterval(() => {
      if (!_arPaused && document.visibilityState === 'visible') {
        stepAnalyzedRibbon(1);
      }
    }, 3500);
  }
}

/* 관리자 진입: 공개 푸터에는 버튼을 노출하지 않고, /?admin=1 로 접속했을 때만 버튼과 로그인 창을 연다. */
window.addEventListener('load', () => {
  if (new URLSearchParams(window.location.search).get('admin') !== '1') return;
  const btn = document.getElementById('footer-admin-btn');
  if (btn) btn.style.display = '';
  openAdminModal();
});

/* ==================== ⭐ 내 선수 · 내 팀 즐겨찾기 (localStorage 기반, 로그인 불필요) ====================
   - 비로그인 방문자는 이 기기 브라우저에만 저장된다. 로그인 회원은 서버와 동기화된다(아래 ep6-C 참고). 저장 형식: hs_fav_v1 = { players:[...], teams:[...] }
   - 선수 스냅샷(이름·팀·평균 스탯)은 홈 진입 때 /api/players/brief 로 다시 받아 서버의 최신 표시 규칙과 항상 맞춘다.
   - 저장값은 화면에 넣을 때 전부 esc() 처리하고, 동작은 data-hs-act 허용 목록으로만 실행한다. */
const FAV_KEY = 'hs_fav_v1';
const FAV_MAX = 30;
let _favState = null;
let _favRefreshAt = 0;

function _favNum(v) {
  const n = Number(v);
  return Number.isFinite(n) ? Math.round(n * 10) / 10 : 0;
}
function favLoad() {
  if (_favState) return _favState;
  let raw = {};
  try { raw = JSON.parse(localStorage.getItem(FAV_KEY) || '{}') || {}; } catch (_) { raw = {}; }
  const players = (Array.isArray(raw.players) ? raw.players : [])
    .filter(x => x && Number.isInteger(x.id) && x.id > 0)
    .slice(0, FAV_MAX);
  const teams = (Array.isArray(raw.teams) ? raw.teams : [])
    .filter(x => x && typeof x.name === 'string' && x.name.trim())
    .slice(0, FAV_MAX);
  _favState = { players, teams };
  return _favState;
}
function favSave() {
  try { localStorage.setItem(FAV_KEY, JSON.stringify(favLoad())); return true; } catch (_) { return false; }
}
function isFavPlayer(pid) { return favLoad().players.some(x => x.id === Number(pid)); }
function isFavTeam(name) { return favLoad().teams.some(x => x.name === String(name)); }

function favPlayerSnapshot(p) {
  const gp = Math.max(0, parseInt(p.games_played, 10) || 0);
  const per = (avg, total) => (avg != null ? _favNum(avg) : _favNum((Number(total) || 0) / Math.max(1, gp)));
  return {
    id: Number(p.player_id),
    name: String(p.name_display || '미등록'),
    jersey: String(p.jersey_no == null ? '' : p.jersey_no),
    team: String(p.team_name || ''),
    cat: String(p.category || ''),
    gp,
    ppg: per(p.ppg, p.total_pts),
    rpg: per(p.rpg, p.reb),
    apg: per(p.apg, p.ast),
    ts: Date.now(),
  };
}
function _favFindPlayer(pid) {
  const cur = STATE.currentPlayerData && STATE.currentPlayerData.player;
  if (cur && Number(cur.player_id) === pid) return cur;
  const ranked = (STATE.allRankedPlayers || []).find(x => Number(x.player_id) === pid);
  if (ranked) return ranked;
  const t = STATE.currentTeam;
  const row = t && (t.roster || []).find(x => Number(x.player_id) === pid);
  return row ? { ...row, team_name: t.team_name } : null;
}

function favPlayerBtnHtml(pid, compact) {
  const on = isFavPlayer(pid);
  return compact
    ? `<button type="button" class="fav-star ${on ? 'on' : ''}" data-hs-act="favPlayer" data-pid="${Number(pid)}" data-compact="1" aria-pressed="${on}" title="⭐ 내 선수 찜하기" aria-label="내 선수 찜하기">${on ? '★' : '☆'}</button>`
    : `<button type="button" class="btn-ghost btn-sm fav-btn ${on ? 'on' : ''}" data-hs-act="favPlayer" data-pid="${Number(pid)}" aria-pressed="${on}">${on ? '⭐ 내 선수 찜 완료' : '⭐ 내 선수 찜하기'}</button>`;
}
function favTeamBtnHtml(name, cat, compact) {
  const on = isFavTeam(name);
  const data = `data-hs-act="favTeam" data-team="${esc(name)}" data-cat="${esc(cat || '')}" aria-pressed="${on}"`;
  return compact
    ? `<button type="button" class="fav-star ${on ? 'on' : ''}" ${data} data-compact="1" title="⭐ 내 팀 찜하기" aria-label="내 팀 찜하기">${on ? '★' : '☆'}</button>`
    : `<button type="button" class="btn-ghost fav-btn ${on ? 'on' : ''}" style="width:100%;" ${data}>${on ? '⭐ 내 팀 찜 완료' : '⭐ 내 팀 찜하기'}</button>`;
}
/* 화면에 떠 있는 모든 찜 버튼의 켜짐/꺼짐 표시를 저장 상태와 맞춘다. */
function favSyncButtons() {
  document.querySelectorAll('[data-hs-act="favPlayer"], [data-hs-act="favTeam"]').forEach(el => {
    const isTeam = el.dataset.hsAct === 'favTeam';
    const on = isTeam ? isFavTeam(el.dataset.team || '') : isFavPlayer(parseInt(el.dataset.pid, 10));
    el.classList.toggle('on', on);
    el.setAttribute('aria-pressed', String(on));
    if (el.dataset.compact) el.textContent = on ? '★' : '☆';
    else if (isTeam) el.textContent = on ? '⭐ 내 팀 찜 완료' : '⭐ 내 팀 찜하기';
    else el.textContent = on ? '⭐ 내 선수 찜 완료' : '⭐ 내 선수 찜하기';
  });
}
function _favCommit(msg) {
  const saved = favSave();
  favMarkDirty();
  favSyncButtons();
  renderFavQuick();
  toast(saved ? msg : `${msg} (이 브라우저는 저장이 막혀 있어 창을 닫으면 사라집니다)`);
}
function toggleFavPlayer(pid) {
  pid = Number(pid);
  if (!Number.isInteger(pid) || pid <= 0) return;
  const fav = favLoad();
  const idx = fav.players.findIndex(x => x.id === pid);
  if (idx >= 0) {
    fav.players.splice(idx, 1);
    _favCommit('내 선수에서 뺐습니다.');
    return;
  }
  if (fav.players.length >= FAV_MAX) { toast(`내 선수는 최대 ${FAV_MAX}명까지 찜할 수 있습니다.`); return; }
  const src = _favFindPlayer(pid);
  fav.players.unshift(src ? favPlayerSnapshot(src) : { id: pid, name: '선수', jersey: '', team: '', cat: '', gp: 0, ppg: 0, rpg: 0, apg: 0, ts: 0 });
  _favCommit('⭐ 내 선수로 찜했습니다. 홈 상단 빠른 보기에서 바로 확인하세요!');
  if (!src) favRefreshPlayers(true);
}
function toggleFavTeam(name, cat) {
  name = String(name || '').trim();
  if (!name) return;
  const fav = favLoad();
  const idx = fav.teams.findIndex(x => x.name === name);
  if (idx >= 0) {
    fav.teams.splice(idx, 1);
    _favCommit('내 팀에서 뺐습니다.');
    return;
  }
  if (fav.teams.length >= FAV_MAX) { toast(`내 팀은 최대 ${FAV_MAX}팀까지 찜할 수 있습니다.`); return; }
  fav.teams.unshift({ name, cat: String(cat || ''), ts: Date.now() });
  _favCommit('⭐ 내 팀으로 찜했습니다. 홈 상단 빠른 보기에서 바로 확인하세요!');
}
/* 선수 상세를 열 때: 상단 찜 버튼을 이 선수에 연결하고, 이미 찜한 선수면 스냅샷을 방금 받은 최신 스탯으로 바꾼다. */
function favOnPlayerOpened(p) {
  const btn = document.getElementById('btn-fav-player');
  if (btn) btn.dataset.pid = String(p.player_id);
  const fav = favLoad();
  const idx = fav.players.findIndex(x => x.id === Number(p.player_id));
  if (idx >= 0) {
    fav.players[idx] = favPlayerSnapshot(p);
    favSave();
    renderFavQuick();
  }
  favSyncButtons();
}
/* 찜한 선수 스냅샷을 초경량 요약 API(서버 메모리 캐시, DB 조회 없음)로 한 번에 갱신한다. */
async function favRefreshPlayers(force = false) {
  const fav = favLoad();
  if (!fav.players.length) return;
  if (!force && Date.now() - _favRefreshAt < 60000) return;
  _favRefreshAt = Date.now();
  try {
    const data = await apiGet(`/api/players/brief?ids=${fav.players.map(x => x.id).join(',')}`);
    const byId = new Map((data.players || []).map(p => [Number(p.player_id), p]));
    let changed = false;
    favLoad().players.forEach((x, i, arr) => {
      const p = byId.get(x.id);
      if (p) { arr[i] = favPlayerSnapshot(p); changed = true; }
    });
    if (changed) { favSave(); renderFavQuick(); }
  } catch (_) { /* 오프라인·호출 제한 시에는 저장된 스냅샷을 그대로 보여 준다 */ }
}
/* 홈 상단 "⭐ 내 선수 · 내 팀 빠른 보기" — 찜이 1개 이상일 때만 나타난다. */
function renderFavQuick() {
  const box = document.getElementById('fav-quick');
  const body = document.getElementById('fav-quick-body');
  if (!box || !body) return;
  const fav = favLoad();
  if (!fav.players.length && !fav.teams.length) {
    box.hidden = true;
    body.innerHTML = '';
    return;
  }
  const one = v => _favNum(v).toFixed(1);
  const playersHtml = fav.players.map(x => {
    const jersey = x.jersey && !['미상', '벤치'].includes(x.jersey) ? `#${esc(x.jersey)}` : '★';
    const meta = [x.team, x.cat].filter(Boolean).map(esc).join(' · ');
    const stats = x.gp > 0
      ? `<b>${one(x.ppg)}</b>득점 · <b>${one(x.rpg)}</b>리바 · <b>${one(x.apg)}</b>어시 <i>(${parseInt(x.gp, 10)}경기 평균)</i>`
      : '기록 불러오는 중…';
    return `<div class="fav-card">
      <button type="button" class="fav-card-main" data-hs-act="favOpenPlayer" data-pid="${x.id}" aria-label="${esc(x.name)} 선수 상세 보기">
        <span class="fav-jersey">${jersey}</span>
        <span class="fav-info"><strong>${esc(x.name)}</strong><em>${meta || '소속 정보 없음'}</em><span class="fav-stats">${stats}</span></span>
        <span class="fav-go" aria-hidden="true">상세 ›</span>
      </button>
      <button type="button" class="fav-x" data-hs-act="favRemovePlayer" data-pid="${x.id}" aria-label="${esc(x.name)} 찜 해제" title="찜 해제">×</button>
    </div>`;
  }).join('');
  const teamsHtml = fav.teams.map(x => `<div class="fav-card fav-card-team">
      <button type="button" class="fav-card-main" data-hs-act="teamPage" data-team="${esc(x.name)}" data-cat="${esc(x.cat || '')}" aria-label="${esc(x.name)} 팀 전용 페이지 보기">
        <span class="fav-jersey fav-team-ico">TEAM</span>
        <span class="fav-info"><strong>${esc(x.name)}</strong><em>${esc(x.cat || '내 팀')}</em><span class="fav-stats">전적 · 로스터 · 최근 경기 바로가기</span></span>
        <span class="fav-go" aria-hidden="true">팀 페이지 ›</span>
      </button>
      <button type="button" class="fav-x" data-hs-act="favRemoveTeam" data-team="${esc(x.name)}" aria-label="${esc(x.name)} 찜 해제" title="찜 해제">×</button>
    </div>`).join('');
  body.innerHTML =
    (playersHtml ? `<div class="fav-group"><div class="fav-group-label">내 선수 ${fav.players.length}명</div><div class="fav-row">${playersHtml}</div></div>` : '') +
    (teamsHtml ? `<div class="fav-group"><div class="fav-group-label">내 팀 ${fav.teams.length}팀</div><div class="fav-row">${teamsHtml}</div></div>` : '');
  const sub = document.getElementById('fav-quick-sub');
  if (sub) sub.textContent = favSyncLabel();
  box.hidden = false;
}
/* 다른 탭에서 찜을 바꾸면 이 탭도 따라 바뀐다. */
window.addEventListener('storage', (e) => {
  if (e.key !== FAV_KEY) return;
  _favState = null;
  favSyncButtons();
  renderFavQuick();
});

/* ==================== 홈 화면 앱 설치 (PWA) ====================
   "앱으로 설치" 버튼은 브라우저가 설치 가능하다고 알려 줄 때(beforeinstallprompt)만 나타난다.
   이미 설치했거나 지원하지 않는 브라우저(iOS 사파리 등)에서는 버튼이 보이지 않는다. */
/* W1: Capacitor 네이티브 앱(안드로이드·iOS) 안에서 열린 화면인지 판별한다.
   앱 안에서는 "📲 홈 화면에 추가" 배너·"앱으로 설치" 버튼 같은 웹 전용 안내를 띄우지 않는다(스토어 심사 지적 사항).
   신호: ① 네이티브 브리지가 넣는 window.Capacitor ② 앱 브리지 전역(HoopStatNative) ③ 앱이 붙이는 User-Agent 표시(HoopStatApp/…).
   브리지는 페이지보다 조금 늦게 붙을 수 있어 상수로 굳히지 않고 쓸 때마다 확인한다. */
function hsIsNativeApp() {
  try {
    const cap = window.Capacitor;
    if (cap && typeof cap.isNativePlatform === 'function' && cap.isNativePlatform()) return true;
    if (cap && typeof cap.getPlatform === 'function' && ['android', 'ios'].includes(cap.getPlatform())) return true;
    if (window.HoopStatNative && window.HoopStatNative.isNative) return true;
  } catch (_) { /* 접근 실패 → User-Agent 로 판단 */ }
  return /\bHoopStatApp\//.test(navigator.userAgent || '');
}
let _hsInstallEvt = null;
function hsSetInstallVisible(show) {
  const on = Boolean(show) && !hsIsNativeApp();
  document.querySelectorAll('[data-pwa-install]').forEach(el => { el.hidden = !on; });
  hsFitTopbar();
}
window.addEventListener('beforeinstallprompt', (e) => {
  e.preventDefault();
  if (hsIsNativeApp()) return;      // 앱 안에서는 설치 안내를 받지 않는다
  _hsInstallEvt = e;
  hsSetInstallVisible(true);
});
window.addEventListener('appinstalled', () => {
  _hsInstallEvt = null;
  hsSetInstallVisible(false);
  toast('HoopStat 앱이 홈 화면에 설치되었습니다!');
});
async function hsPromptInstall() {
  const evt = _hsInstallEvt;
  if (!evt) return;
  _hsInstallEvt = null;          // 설치 안내창은 이벤트 1개당 한 번만 띄울 수 있다
  hsSetInstallVisible(false);
  try {
    await evt.prompt();
    await evt.userChoice;
  } catch (_) { /* 사용자가 닫았거나 브라우저가 거부 → 다음 beforeinstallprompt 때 버튼이 다시 나타난다 */ }
}
/* 서비스 워커 등록: 오프라인 셸·정적 자산만 다루고 /api/ 응답은 캐시하지 않는다(sw.js 참고). */
if ('serviceWorker' in navigator && window.isSecureContext) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(() => null);
  });
}

/* ==================== Batch C: 팀 전용 페이지 (Team Profile View) ====================
   - 주소: /?team=<팀명>&category=<종별>  (카톡·SNS 공유 시 서버가 팀 전용 제목·og:image를 넣어 준다)
   - 진입: 팀 순위표 · 팀 지도 · 경기 상세 팀명 · 홈 즐겨찾기 팀 */
function teamLinkHtml(name, cat) {
  return `<button type="button" class="team-link" data-hs-act="teamPage" data-team="${esc(name)}" data-cat="${esc(cat || '')}" title="팀 전용 페이지 보기"><strong>${esc(name)}</strong></button>`;
}
function _teamCatParam(t) {
  return t && t.category_filtered ? String(t.category || '') : '';
}
async function openTeamProfile(teamName, category = '', opts = {}) {
  const name = String(teamName || '').trim();
  if (!name) return;
  let cat = String(category || '').trim();
  if (cat === '전체') cat = '';
  const seq = ++STATE._navSeq;
  const fetchProfile = c => apiGet(`/api/teams/profile?team=${encodeURIComponent(name)}${c ? `&category=${encodeURIComponent(c)}` : ''}`);
  let data = null;
  try {
    data = await fetchProfile(cat);
  } catch (err) {
    // 찜해 둔 종별 표기가 경기 종별과 다를 수 있다 → 종별 없이 한 번 더 찾는다
    if (cat) { try { data = await fetchProfile(''); } catch (_) { data = null; } }
  }
  if (seq !== STATE._navSeq) return;
  if (!data) {
    if (opts.fromPop || opts.fromUrl) {
      toast('팀 정보를 찾지 못했습니다. 팀명을 다시 확인해 주세요.');
      if (opts.fromPop) switchView('games', { fromPop: true });
      return;
    }
    toast('아직 팀 전용 페이지가 준비되지 않은 팀입니다. 경기 검색 결과로 이동합니다.');
    filterByTeamGames(name);
    return;
  }
  if (!['team', 'player'].includes(STATE.view) && !(STATE.view === 'games' && STATE.gameFromTeam)) {
    STATE.teamPrevView = STATE.view;
    // 경기 상세 화면의 팀명을 눌러 들어온 경우에만 그 경기로 되돌아간다
    const gdStage = document.getElementById('game-detail-stage');
    STATE.teamPrevGameId = (STATE.view === 'games' && gdStage && gdStage.style.display === 'block') ? STATE.currentGameId : null;
  }
  STATE.currentTeam = data;
  switchView('team', { silent: true });
  if (!opts.fromPop) navPush({ view: 'team', teamName: data.team_name, teamCat: _teamCatParam(data) });
  renderTeamProfile(data);
}
function goBackFromTeam() {
  const prev = STATE.teamPrevView || 'games';
  if (prev === 'games' && STATE.teamPrevGameId) { openGameDetail(STATE.teamPrevGameId); return; }
  switchView(prev === 'team' || prev === 'player' ? 'games' : prev);
}
function renderTeamProfile(t) {
  const mount = document.getElementById('team-profile-mount');
  if (!mount) return;
  const rec = t.record || {};
  const catParam = _teamCatParam(t);
  const favBtn = document.getElementById('btn-fav-team');
  if (favBtn) { favBtn.dataset.team = t.team_name; favBtn.dataset.cat = catParam || (t.categories && t.categories[0]) || ''; }
  const one = v => nz(v).toFixed(1);
  const mono = esc(String(t.team_name || '').replace(/\s/g, '').slice(0, 2));
  const played = nz(rec.games);
  const catChips = (t.categories || []).length > 1
    ? `<div class="team-cat-chips" aria-label="종별 선택">
        <button type="button" class="chip ${catParam ? '' : 'accent-active'}" data-hs-act="teamPage" data-team="${esc(t.team_name)}" data-cat="">전체 종별</button>
        ${t.categories.map(c => `<button type="button" class="chip ${catParam === c ? 'accent-active' : ''}" data-hs-act="teamPage" data-team="${esc(t.team_name)}" data-cat="${esc(c)}">${esc(c)}</button>`).join('')}
      </div>` : '';
  const leaders = ['pts', 'reb', 'ast'].map(k => (t.leaders || {})[k]).filter(Boolean);
  const leadersHtml = leaders.length ? `
    <div class="team-leaders">
      ${leaders.map(l => `<button type="button" class="team-leader" data-hs-act="openPlayer" data-pid="${Number(l.player_id)}" aria-label="${esc(l.title)} ${esc(l.name_display)} 선수 상세 보기">
        <span class="tl-title">👑 ${esc(l.title)}</span>
        <span class="tl-name"><span class="jno">#${esc(l.jersey_no)}</span> ${esc(l.name_display)}</span>
        <span class="tl-val"><b>${one(l.value)}</b> /G <i>${nz(l.games_played)}경기</i></span>
      </button>`).join('')}
    </div>` : '';
  const showCat = !catParam && (t.categories || []).length > 1;
  const roster = t.roster || [];
  const rosterHtml = roster.length ? `
    <div class="tbl-wrap">
      <table class="box">
        <thead><tr><th class="l">선수</th>${showCat ? '<th>종별</th>' : ''}<th>경기</th><th>평균 득점</th><th>리바운드</th><th>어시스트</th><th>공헌도(EFF)</th></tr></thead>
        <tbody>
          ${roster.map(p => `<tr>
            <td class="l"><button class="p-link-btn" data-hs-act="openPlayer" data-pid="${Number(p.player_id)}"><span class="jno">#${esc(p.jersey_no)}</span>${esc(p.name_display)}</button>${proBadgeHtml(p)}${favPlayerBtnHtml(p.player_id, true)}</td>
            ${showCat ? `<td><span class="${catTagClass(p.category)}">${esc(p.category)}</span></td>` : ''}
            <td>${nz(p.games_played)}</td>
            <td class="pts-b">${one(p.ppg)}</td><td>${one(p.rpg)}</td><td>${one(p.apg)}</td><td><strong>${one(p.eff_pg)}</strong></td>
          </tr>`).join('')}
        </tbody>
      </table>
    </div>
    ${nz(t.roster_total) > roster.length ? `<div class="sec-sub" style="margin-top:8px;">평균 득점 상위 ${roster.length}명만 표시했습니다. (전체 ${nz(t.roster_total).toLocaleString()}명)</div>` : ''}`
    : '<div class="sec-sub" style="padding:14px 0;">아직 등록된 선수 기록이 없습니다.</div>';
  const gameRow = g => teamGameRowHtml(g, showCat);
  const recent = t.recent_games || [];
  const upcoming = t.upcoming_games || [];
  mount.innerHTML = `
    <div class="player-header team-hero">
      <div class="ph-id">
        <span class="team-emblem" style="background:${_teamShieldColor(t.team_name)};">${mono}</span>
        <div>
          <div class="ph-meta" style="flex-wrap:wrap;gap:6px;">${t.category && t.category !== '전체' ? `<span class="${catTagClass(t.category)}">${esc(t.category)}</span>` : '<span class="tag">전체 종별</span>'}${t.region_full ? `<span>${esc(t.region_full)}</span>` : ''}</div>
          <h1 class="ph-name">${esc(t.team_name)}</h1>
          <div style="margin-top:4px; font-size:12.5px; color:var(--ink-2); font-weight:600;">로스터 ${nz(t.roster_total).toLocaleString()}명 · 기록된 경기 ${nz(rec.total_games).toLocaleString()}경기</div>
        </div>
      </div>
      <div class="ph-kpis">
        <div class="ph-kpi em"><strong>${played ? esc(rec.record_str) : '-'}</strong><span>전적 (${played}경기)</span></div>
        <div class="ph-kpi"><strong>${played ? one(rec.win_rate) + '%' : '-'}</strong><span>승률</span></div>
        <div class="ph-kpi"><strong>${played ? one(rec.avg_pts) : '-'}</strong><span>평균 득점</span></div>
        <div class="ph-kpi"><strong>${played ? one(rec.avg_allowed) : '-'}</strong><span>평균 실점</span></div>
      </div>
    </div>
    ${catChips}
    ${leadersHtml}
    ${teamH2hCardHtml(t)}
    <div class="card">
      <div class="sec-head"><h3 class="sec-title">팀 로스터</h3><span class="sec-sub">선수 이름을 누르면 선수 상세로 이동합니다</span></div>
      ${rosterHtml}
    </div>
    ${upcoming.length ? `<div class="card">
      <div class="sec-head"><h3 class="sec-title">다가오는 경기</h3><span class="sec-sub">${upcoming.length}경기</span></div>
      <div class="team-games">${upcoming.map(gameRow).join('')}</div>
    </div>` : ''}
    <div class="card">
      <div class="sec-head"><h3 class="sec-title">최근 경기</h3><span class="sec-sub">경기를 누르면 박스스코어 · 하이라이트로 이동합니다</span></div>
      ${recent.length ? `<div class="team-games">${recent.map(gameRow).join('')}</div>` : '<div class="sec-sub" style="padding:14px 0;">아직 기록된 경기가 없습니다.</div>'}
      <div style="margin-top:12px;"><button type="button" class="btn-ghost btn-sm" data-hs-act="teamGames" data-team="${esc(t.team_name)}">이 팀 전체 경기 검색 ›</button></div>
    </div>`;
  favSyncButtons();
}
let kakaoReady;
function prepareKakao() {
  if (!kakaoReady) {
    kakaoReady = fetch('/api/config/public', { signal: AbortSignal.timeout(6000) })
      .then(r => r.json()).then(async ({ kakao_js_key }) => {
        if (!kakao_js_key) return null;
        if (!window.Kakao) {
          await new Promise((resolve, reject) => {
            const script = document.createElement('script');
            script.src = 'https://t1.kakaocdn.net/kakao_js_sdk/2.7.4/kakao.min.js';
            const timer = setTimeout(() => { script.remove(); reject(); }, 8000);
            script.onload = () => { clearTimeout(timer); resolve(); };
            script.onerror = () => { clearTimeout(timer); script.remove(); reject(); };
            document.head.appendChild(script);
          });
        }
        if (!window.Kakao.isInitialized()) window.Kakao.init(kakao_js_key);
        return window.Kakao;
      }).catch(() => { kakaoReady = null; return null; });
  }
  return kakaoReady;
}

function openKakaoSheet(kind) {
  const origin = `https://${SHARE_SITE_HOST}`;
  let path, imagePath, title, description, summary;
  if (kind === 'team') {
    const t = STATE.currentTeam;
    if (!t) return;
    path = teamPagePath(t.team_name, _teamCatParam(t));
    imagePath = '/api/og/team.png' + path.slice(1);
    title = t.team_name + (_teamCatParam(t) ? ` (${t.category})` : '');
    const rec = t.record || {};
    description = nz(rec.games) ? `${rec.games}경기 · ${rec.record_str} · 승률 ${rec.win_rate}%` : '로스터 · 최근 경기 보기';
    summary = `🏀 ${title}\n${description}\n${origin}${path}`;
  } else if (kind === 'game') {
    const data = STATE.currentGameData;
    const g = data?.game;
    if (!g || String(g.id) !== String(STATE.currentGameId)) return toast('경기 정보를 불러오는 중입니다.');
    path = `/?game_id=${Number(g.id)}`;
    imagePath = `/api/og/game/${Number(g.id)}.png`;
    summary = buildGameKakaoSummary(data);
    title = summary.split('\n')[1];
    description = [g.tournament, g.category, g.game_date].filter(Boolean).join(' · ');
  } else {
    const data = STATE.currentPlayerData;
    const p = data?.player;
    if (!p) return toast('선수 정보를 불러오는 중입니다.');
    path = `/?player_id=${Number(p.player_id)}`;
    imagePath = `/api/og/player/${Number(p.player_id)}.png`;
    summary = buildPlayerKakaoSummary(data);
    title = `${p.team_name} · ${p.name_display} 선수 기록`;
    description = summary.split('\n')[1];
  }

  const url = origin + path;
  const sheet = document.getElementById('kakao-sheet');
  const preview = document.getElementById('kakao-preview');
  const status = document.getElementById('kakao-status');
  const send = document.getElementById('kakao-link');
  const save = document.getElementById('kakao-image');
  status.textContent = '';
  preview.alt = title;
  preview.onerror = () => { status.textContent = '이미지를 불러오지 못했어요. 링크나 요약을 공유해 주세요.'; };
  preview.src = imagePath;
  sheet.showModal();

  // SDK 준비는 시트를 열 때 끝내 공유 버튼 클릭 시 팝업 권한을 유지한다.
  send.disabled = true;
  const ready = prepareKakao();
  ready.then(() => { send.disabled = false; });
  send.onclick = async () => {
    const Kakao = await ready;
    if (Kakao) {
      const link = { mobileWebUrl: url, webUrl: url };
      try {
        await Kakao.Share.sendDefault({
          objectType: 'feed',
          content: { title, description, imageUrl: origin + imagePath, imageWidth: 1200, imageHeight: 630, link },
          buttons: [{ title: '영상·기록 바로 보기', link }],
        });
        return;
      } catch (err) { if (err?.name === 'AbortError') return; }
    }
    if (await copyTextSafe(url)) {
      sheet.close();
      toast('카톡에 붙여넣으면 큰 이미지 링크카드로 표시돼요!');
    } else {
      status.textContent = '링크를 길게 눌러 복사해 주세요. ' + url;
    }
  };
  save.onclick = async () => {
    save.disabled = true;
    try {
      const response = await fetch(imagePath);
      if (!response.ok) throw new Error();
      const blob = await response.blob();
      if (blob.type !== 'image/png') throw new Error();
      const pngFile = new File([blob], `HoopStat-${kind}.png`, { type: 'image/png' });
      const payload = { files: [pngFile], title, url };
      if (/Android|iPhone|iPad|iPod/i.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1)) {
        try {
          if (navigator.share && navigator.canShare?.(payload)) {
            await navigator.share(payload);
            return;
          }
        } catch (err) { if (err?.name === 'AbortError') return; }
      }
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = pngFile.name;
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 30000);
    } catch {
      status.textContent = '카드를 저장하지 못했어요. 다시 시도해 주세요.';
    } finally { save.disabled = false; }
  };
  document.getElementById('kakao-text').onclick = () => {
    sheet.close();
    _copyKakaoSummary(summary);
  };
}

function shareTeamPage() { openKakaoSheet('team'); }

/* ==================== ep6-A: 📋 단톡방 요약 복사 (경기 상세 · 선수 상세) ====================
   학부모 단톡방에 그대로 붙여 넣는 순수 텍스트 요약. 화면에 넣는 HTML이 아니므로 esc()를 쓰지 않는다(&amp; 가 그대로 복사되지 않게).
   링크는 스테이징·로컬에서 복사해도 항상 실서비스 주소(hoopstat.web.app)를 쓴다. */
function _kakaoLine(v) { return String(v == null ? '' : v).replace(/\s+/g, ' ').trim(); }
function _kakaoPlayerStat(p) {
  const jno = _kakaoLine(p.jersey_no);
  const bits = [`${nz(p.total_pts)}점`];
  if (nz(p.reb) > 0) bits.push(`${nz(p.reb)}리바`);
  if (nz(p.ast) > 0) bits.push(`${nz(p.ast)}어시`);
  if (nz(p.stl) > 0) bits.push(`${nz(p.stl)}스틸`);
  return `${jno && !['미상', '벤치'].includes(jno) ? `#${jno} ` : ''}${_kakaoLine(p.name_display) || '미등록'} ${bits.join(' ')}`;
}
function buildGameKakaoSummary(data) {
  const g = (data && data.game) || {};
  const sa = nz(g.score_a), sb = nz(g.score_b);
  const head = [_kakaoLine(g.tournament), _kakaoLine(g.category)].filter(Boolean).join(' ');
  const lines = [`🏀 [${head || 'HoopStat 경기 기록'}]`];
  lines.push(sa || sb
    ? `${_kakaoLine(g.team_a)} ${sa} : ${sb} ${_kakaoLine(g.team_b)}`
    : `${_kakaoLine(g.team_a)} vs ${_kakaoLine(g.team_b)} (점수 미등록)`);
  const when = [_kakaoLine(g.game_date), _kakaoLine(g.round_label)].filter(Boolean).join(' · ');
  if (when) lines.push(`📅 ${when}`);
  const top = (list) => (list || [])
    .filter(p => !['미상', '벤치', '팀'].includes(String(p.jersey_no)) && nz(p.total_pts) > 0)
    .slice().sort((x, y) => nz(y.total_pts) - nz(x.total_pts)).slice(0, 2);
  const stars = [[g.team_a, top(data.team_a_players)], [g.team_b, top(data.team_b_players)]].filter(x => x[1].length);
  if (stars.length) {
    lines.push('⭐ 주요 선수');
    stars.forEach(([tname, ps]) => lines.push(`· ${_kakaoLine(tname)}: ${ps.map(_kakaoPlayerStat).join(' / ')}`));
  }
  lines.push(`▶ 영상 보기: https://${SHARE_SITE_HOST}/?game_id=${Number(g.id)}`);
  return lines.join('\n');
}
function buildPlayerKakaoSummary(data) {
  const p = (data && data.player) || {};
  const gp = Math.max(0, parseInt(p.games_played, 10) || (data.game_log || []).length || 0);
  const per = (avg, total) => (avg != null && avg !== '' ? _favNum(avg) : _favNum(nz(total) / Math.max(1, gp))).toFixed(1);
  const jno = _kakaoLine(p.jersey_no);
  const who = [_kakaoLine(p.team_name), jno && !['미상', '벤치'].includes(jno) ? `#${jno}` : '', _kakaoLine(p.name_display)].filter(Boolean).join(' ');
  const lines = [`🏀 [HoopStat 선수 기록] ${who}${p.category ? ` (${_kakaoLine(p.category)})` : ''}`];
  lines.push(`📊 ${gp}경기 평균 ${per(p.ppg, p.total_pts)}득점 · ${per(p.rpg, p.reb)}리바운드 · ${per(p.apg, p.ast)}어시스트${p.fg_str ? ` · 야투 ${_kakaoLine(p.fg_str)}` : ''}`);
  const last = (data.game_log || [])[0];
  if (last) {
    const d = String(last.game_date || '');
    const md = d.length >= 10 ? `${d.slice(5, 7)}.${d.slice(8, 10)}` : d;
    lines.push(`🔥 최근 경기 ${md} vs ${_kakaoLine(last.opponent)} ${_kakaoLine(last.result_str)} — ${nz(last.total_pts)}점 ${nz(last.reb)}리바 ${nz(last.ast)}어시`);
  }
  lines.push(`▶ 영상 보기: https://${SHARE_SITE_HOST}/?player_id=${Number(p.player_id)}`);
  return lines.join('\n');
}
async function _copyKakaoSummary(text) {
  const ok = await copyTextSafe(text);
  toast(ok ? '📋 단톡방 요약이 복사되었습니다! 카톡 대화창에 붙여넣기 하세요.' : '복사하지 못했습니다. 잠시 후 다시 시도해 주세요.');
  return ok;
}
async function copyGameKakaoSummary() {
  const data = STATE.currentGameData;
  if (!data || !data.game || String(data.game.id) !== String(STATE.currentGameId)) { toast('경기 정보를 불러오는 중입니다. 잠시 후 다시 눌러 주세요.'); return; }
  await _copyKakaoSummary(buildGameKakaoSummary(data));
}
async function copyPlayerKakaoSummary() {
  const data = STATE.currentPlayerData;
  if (!data || !data.player) return;
  await _copyKakaoSummary(buildPlayerKakaoSummary(data));
}
HS_ACTIONS.copyGameSummary = () => openKakaoSheet('game');
HS_ACTIONS.copyPlayerSummary = () => openKakaoSheet('player');

/* ==================== ep6-B: 📲 iOS 홈 화면에 추가 안내 배너 ====================
   iOS 사파리는 beforeinstallprompt 가 없어 "앱으로 설치" 버튼이 뜨지 않는다 → 직접 안내한다.
   - 대상: iPhone/iPad(iPadOS 데스크톱 UA 포함) + 홈 화면 앱(standalone)으로 연 상태가 아님
   - × 닫기: 이번 방문 동안만 숨김 / "다시 보지 않기": localStorage(hs_ios_a2hs_hide)에 저장해 계속 숨김
   - 카카오톡·네이버 등 앱 안 브라우저는 홈 화면 추가가 안 되므로 "Safari로 열기"부터 안내한다. */
const IOS_A2HS_KEY = 'hs_ios_a2hs_hide';
function hsIsIosDevice() {
  const ua = navigator.userAgent || '';
  return /iPhone|iPad|iPod/.test(ua) || (navigator.platform === 'MacIntel' && (navigator.maxTouchPoints || 0) > 1);
}
function hsIsStandalone() {
  const standalone = window.navigator.standalone === true;
  return standalone || Boolean(window.matchMedia && window.matchMedia('(display-mode: standalone)').matches);
}
function hsIosA2hsHidden() {
  try { if (localStorage.getItem(IOS_A2HS_KEY) === '1') return true; } catch (_) { /* 저장소 차단 → 세션 값만 본다 */ }
  try { return sessionStorage.getItem(IOS_A2HS_KEY) === '1'; } catch (_) { return false; }
}
function initIosA2hsBanner() {
  const box = document.getElementById('ios-a2hs-banner');
  if (!box) return;
  if (hsIsNativeApp()) { box.hidden = true; return; }   // W1: 설치된 앱 안에서 "홈 화면에 추가"를 권하지 않는다
  if (!hsIsIosDevice() || hsIsStandalone() || hsIosA2hsHidden()) { box.hidden = true; return; }
  const inApp = /KAKAOTALK|NAVER|Instagram|FBAN|FBAV|Line\//i.test(navigator.userAgent || '');
  const msg = document.getElementById('ios-a2hs-msg');
  if (msg) {
    msg.textContent = inApp
      ? "먼저 화면 아래 ⋯(더보기) → 'Safari로 열기'를 누른 뒤, 공유 버튼(□↑) → '홈 화면에 추가'를 눌러 주세요."
      : "공유 버튼(□↑) → '홈 화면에 추가'를 누르면 앱처럼 바로 열 수 있어요.";
  }
  box.hidden = false;
}
function closeIosA2hsBanner(forever) {
  const box = document.getElementById('ios-a2hs-banner');
  if (box) box.hidden = true;
  try { sessionStorage.setItem(IOS_A2HS_KEY, '1'); } catch (_) { /* 무시 */ }
  if (forever) {
    try { localStorage.setItem(IOS_A2HS_KEY, '1'); } catch (_) { /* 무시 */ }
  }
}
HS_ACTIONS.iosA2hsClose = () => closeIosA2hsBanner(false);
HS_ACTIONS.iosA2hsNever = () => closeIosA2hsBanner(true);
window.addEventListener('load', () => setTimeout(initIosA2hsBanner, 1200));

/* ==================== ep6-C: 로그인 회원 즐겨찾기 서버 동기화 ====================
   - 비로그인: 지금처럼 이 기기(hs_fav_v1)에만 저장.
   - 로그인: GET /api/user/favorites 로 서버 목록을 받아 로컬과 맞춘 뒤, 찜을 바꿀 때마다 PUT 으로 전체 목록을 올린다.
   - hs_fav_owner = 이 기기 목록을 마지막으로 맞춘 회원 ID.
       · 없음(비회원이 모은 찜)   → 서버 목록과 합쳐서(최초 1회 병합) 올린다
       · 같은 회원 + 미전송 변경   → 로컬을 올린다(서버가 먼저 바뀌었으면 409 → 합친 뒤 다시 올림)
       · 같은 회원 + 변경 없음     → 서버 목록을 그대로 따른다(다른 기기에서 뺀 찜이 되살아나지 않게)
       · 다른 회원                → 섞지 않고 서버 목록으로 바꾼다(같은 기기를 쓰는 가족 계정끼리 찜이 넘어가지 않게)
   - 서버에는 선수 ID·팀명만 간다. 이름·스탯 스냅샷은 /api/players/brief 로 다시 받는다. */
const FAV_OWNER_KEY = 'hs_fav_owner';
const FAV_DIRTY_KEY = 'hs_fav_dirty';
const FAV_REV_KEY = 'hs_fav_rev';
const FAV_SYNC_DEBOUNCE_MS = 1500;
let _favSyncTimer = null;
let _favSyncedUid = '';

function _favLsGet(k) { try { return localStorage.getItem(k) || ''; } catch (_) { return ''; } }
function _favLsSet(k, v) { try { if (v === '' || v == null) localStorage.removeItem(k); else localStorage.setItem(k, String(v)); } catch (_) { /* 무시 */ } }
function _favAuth() {
  const tok = _favLsGet('hs_auth_token');
  const uid = STATE.user && STATE.user.id != null ? String(STATE.user.id) : '';
  return tok && uid ? { tok, uid } : null;
}
function _favBlankPlayer(id, ts) {
  return { id, name: '선수', jersey: '', team: '', cat: '', gp: 0, ppg: 0, rpg: 0, apg: 0, ts: Number(ts) || 0 };
}
/* 서버 목록(ID·팀명)을 화면용 로컬 형식으로 바꾼다. 이미 갖고 있는 선수 스냅샷은 그대로 살린다. */
function _favFromServer(server, local) {
  const known = new Map(((local && local.players) || []).map(x => [x.id, x]));
  const players = ((server && server.players) || [])
    .map(x => ({ id: Number(x && x.id), ts: x && x.ts }))
    .filter(x => Number.isInteger(x.id) && x.id > 0)
    .map(x => known.get(x.id) || _favBlankPlayer(x.id, x.ts));
  const teams = ((server && server.teams) || [])
    .filter(x => x && typeof x.name === 'string' && x.name.trim())
    .map(x => ({ name: x.name.trim(), cat: String(x.cat || ''), ts: Number(x.ts) || 0 }));
  return { players: players.slice(0, FAV_MAX), teams: teams.slice(0, FAV_MAX) };
}
/* 합집합 병합: 이 기기 목록을 앞에 두고, 서버에만 있는 항목을 뒤에 붙인다. 30개를 넘으면 뒤쪽을 자른다. */
function favMergeLists(local, server) {
  const remote = _favFromServer(server, local);
  const pids = new Set(local.players.map(x => x.id));
  const tnames = new Set(local.teams.map(x => x.name));
  return {
    players: local.players.concat(remote.players.filter(x => !pids.has(x.id))).slice(0, FAV_MAX),
    teams: local.teams.concat(remote.teams.filter(x => !tnames.has(x.name))).slice(0, FAV_MAX),
  };
}
function _favSameAsServer(local, server) {
  const sp = ((server && server.players) || []).map(x => Number(x.id)).join(',');
  const st = ((server && server.teams) || []).map(x => `${x.name}|${x.cat || ''}`).join('\n');
  return sp === local.players.map(x => x.id).join(',') && st === local.teams.map(x => `${x.name}|${x.cat || ''}`).join('\n');
}
function _favApply(next) {
  _favState = next;
  favSave();
  favSyncButtons();
  renderFavQuick();
}
function favSyncLabel() {
  const a = _favAuth();
  return a && _favSyncedUid === a.uid ? '로그인 계정에 자동 저장 · 다른 기기에서도 그대로 보입니다' : '이 기기에만 저장됩니다 · 로그인하면 다른 기기와 동기화';
}
/* 찜이 바뀔 때마다 호출: 미전송 표시를 남기고, 로그인 상태면 잠시 모았다가 서버에 올린다. */
function favMarkDirty() {
  _favLsSet(FAV_DIRTY_KEY, '1');
  if (!_favAuth()) return;
  clearTimeout(_favSyncTimer);
  _favSyncTimer = setTimeout(() => { _favSyncTimer = null; favPushNow(); }, FAV_SYNC_DEBOUNCE_MS);
}
/* 로컬 전체 목록을 서버에 올린다. fetch 호출까지는 동기적으로 실행되므로 로그아웃·탭 닫기 직전에도 쓸 수 있다(keepalive). */
function favPushNow(opts = {}) {
  const a = _favAuth();
  if (!a || _favSyncedUid !== a.uid || _favLsGet(FAV_OWNER_KEY) !== a.uid) return Promise.resolve(false);
  const fav = favLoad();
  const body = {
    players: fav.players.map(x => ({ id: x.id, ts: Number(x.ts) || 0 })),
    teams: fav.teams.map(x => ({ name: x.name, cat: x.cat || '', ts: Number(x.ts) || 0 })),
    base_rev: parseInt(_favLsGet(FAV_REV_KEY), 10) || 0,
  };
  const sentKey = JSON.stringify([body.players.map(x => x.id), body.teams.map(x => x.name)]);
  return fetch('/api/user/favorites', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', 'X-HS-Client': 'web-v4', 'X-HS-Token': a.tok },
    body: JSON.stringify(body),
    keepalive: Boolean(opts.keepalive),
  }).then(async (r) => {
    const d = await r.json().catch(() => ({}));
    const now = _favAuth();
    if (!now || now.uid !== a.uid) return false;           // 응답을 기다리는 사이 로그아웃·계정 전환 → 버린다
    if (r.status === 409 && d.favorites) {
      // 다른 기기에서 먼저 바뀜 → 서버 목록과 합친 뒤 한 번만 다시 올린다
      _favLsSet(FAV_REV_KEY, d.rev || 0);
      _favApply(favMergeLists(favLoad(), d.favorites));
      favRefreshPlayers(true);
      return opts.retried ? false : favPushNow({ retried: true });
    }
    if (!r.ok) return false;                                // 일시 오류 → 미전송 표시를 남겨 두고 다음 기회에 다시 올린다
    _favLsSet(FAV_REV_KEY, d.rev || 0);
    const cur = favLoad();
    if (JSON.stringify([cur.players.map(x => x.id), cur.teams.map(x => x.name)]) === sentKey && !_favSyncTimer) _favLsSet(FAV_DIRTY_KEY, '');
    return true;
  }).catch(() => false);
}
/* 로그인·세션 복원 직후 1회: 서버 목록을 받아 로컬과 맞춘다. GET 이 실패하면 아무것도 올리지 않는다. */
async function favSyncOnLogin() {
  const a = _favAuth();
  if (!a) return;
  let d = null;
  try {
    const r = await fetch('/api/user/favorites', { headers: { 'X-HS-Client': 'web-v4', 'X-HS-Token': a.tok } });
    if (!r.ok) return;
    d = await r.json();
  } catch (_) { return; }
  const now = _favAuth();
  if (!now || now.uid !== a.uid || !d || !d.favorites) return;
  const owner = _favLsGet(FAV_OWNER_KEY);
  const dirty = _favLsGet(FAV_DIRTY_KEY) === '1';
  _favState = null;                                          // 다른 탭에서 바뀐 값까지 다시 읽는다
  const local = favLoad();
  let next;
  if (owner && owner !== a.uid) next = _favFromServer(d.favorites, { players: [], teams: [] });
  else if (!owner) next = favMergeLists(local, d.favorites);
  else if (dirty) next = local;
  else next = _favFromServer(d.favorites, local);
  const needPush = !_favSameAsServer(next, d.favorites);
  _favLsSet(FAV_OWNER_KEY, a.uid);
  _favLsSet(FAV_REV_KEY, d.rev || 0);
  _favLsSet(FAV_DIRTY_KEY, needPush ? '1' : '');
  _favSyncedUid = a.uid;
  _favApply(next);
  favRefreshPlayers(true);
  if (needPush) await favPushNow();
}
/* 로그아웃 직전: 예약된 전송을 취소하고, 미전송 변경이 있으면 토큰이 지워지기 전에 마지막으로 올린다. */
function favOnLogout() {
  const pending = Boolean(_favSyncTimer);
  clearTimeout(_favSyncTimer);
  _favSyncTimer = null;
  if (pending || _favLsGet(FAV_DIRTY_KEY) === '1') favPushNow({ keepalive: true });
  _favSyncedUid = '';
}
/* 탭을 닫거나 다른 앱으로 넘어갈 때: 디바운스 대기 중인 변경을 바로 올린다. */
window.addEventListener('pagehide', () => {
  if (!_favSyncTimer) return;
  clearTimeout(_favSyncTimer);
  _favSyncTimer = null;
  favPushNow({ keepalive: true });
});

/* ==================== ep6-D: ⚔️ 상대팀 맞대결 전적 비교 (팀 전용 페이지) ==================== */
function teamGameRowHtml(g, showCat) {
  const cls = g.result === '승' ? 'win' : (g.result === '패' ? 'lose' : (g.result === '무' ? 'draw' : 'none'));
  const shortDate = (g.game_date || '').length >= 10 ? `${g.game_date.slice(2, 4)}.${g.game_date.slice(5, 7)}.${g.game_date.slice(8, 10)}` : (g.game_date || '');
  const score = g.has_score ? `<b>${nz(g.my_score)} : ${nz(g.opp_score)}</b>` : '<b class="tg-pending">기록 준비 중</b>';
  return `<div class="team-game-row">
      <span class="tg-result ${cls}">${esc(g.result || '예정')}</span>
      <button type="button" class="tg-main" data-hs-act="openGame" data-gid="${Number(g.id)}" aria-label="${esc(shortDate)} ${esc(g.opponent)}전 경기 상세 보기">
        <span class="tg-match"><span class="tg-date">${esc(shortDate)}</span> vs ${esc(g.opponent)} ${score}</span>
        <span class="tg-tour">${esc([g.tournament, g.round_label, showCat ? g.category : ''].filter(Boolean).join(' · '))}</span>
      </button>
      ${hsYtWatchUrl(g.youtube_id) ? `<a class="hs-yt-pill" href="${esc(hsYtWatchUrl(g.youtube_id))}" target="_blank" rel="noopener" aria-label="유튜브 경기 영상 새 창으로 열기">▶ 영상</a>` : ''}
    </div>`;
}
function teamH2hCardHtml(t) {
  const opps = t.opponents || [];
  const options = opps.map(o => `<option value="${esc(o.name)}">${esc(o.name)} (${nz(o.games)}경기)</option>`).join('');
  return `<div class="card h2h-card" id="team-h2h-card">
      <div class="sec-head"><h3 class="sec-title">⚔️ 상대팀 맞대결 전적 비교</h3><span class="sec-sub">상대팀을 고르면 역대 전적과 최근 경기 기록이 바로 표시됩니다</span></div>
      <div class="h2h-controls">
        <select id="h2h-select" aria-label="맞붙은 상대팀 선택" ${opps.length ? '' : 'disabled'}>
          <option value="">${opps.length ? `맞붙은 상대팀 선택 (${opps.length}팀)` : '아직 맞붙은 상대팀 기록이 없습니다'}</option>
          ${options}
        </select>
        <div class="h2h-search">
          <input id="h2h-search" type="search" list="h2h-datalist" placeholder="상대팀 이름으로 검색" autocomplete="off" maxlength="80" aria-label="상대팀 이름으로 검색">
          <datalist id="h2h-datalist">${opps.map(o => `<option value="${esc(o.name)}"></option>`).join('')}</datalist>
          <button type="button" class="btn-primary btn-sm" data-hs-act="h2hSearch">전적 보기</button>
        </div>
      </div>
      <div id="h2h-result" aria-live="polite"></div>
    </div>`;
}
function renderTeamH2h(d) {
  const box = document.getElementById('h2h-result');
  if (!box) return;
  const rec = d.record || {};
  const one = v => nz(v).toFixed(1);
  const played = nz(rec.games);
  const diff = nz(rec.pt_diff);
  const scorerCol = (tname, list) => `<div class="h2h-scorers">
      <div class="h2h-scorers-title">👑 ${esc(tname)} 맞대결 최다 득점</div>
      ${(list || []).length ? list.map((s, i) => `<button type="button" class="h2h-scorer" data-hs-act="openPlayer" data-pid="${Number(s.player_id)}" aria-label="${esc(s.name_display)} 선수 상세 보기">
          <span class="h2h-rank">${i + 1}</span>
          <span class="h2h-sname"><span class="jno">#${esc(s.jersey_no)}</span> ${esc(s.name_display)}</span>
          <span class="h2h-spts"><b>${nz(s.pts)}</b>점 <i>${nz(s.games)}경기</i></span>
        </button>`).join('') : '<div class="sec-sub" style="padding:8px 0;">선수별 득점 기록이 아직 없습니다.</div>'}
    </div>`;
  const recent = d.recent_games || [];
  const ts = d.top_scorers || {};
  box.innerHTML = `
    <div class="h2h-head">
      <span class="h2h-team">${esc(d.team_a)}</span>
      <span class="h2h-record">${played ? esc(rec.record_str) : '기록 없음'}</span>
      <button type="button" class="h2h-team h2h-opp" data-hs-act="teamPage" data-team="${esc(d.team_b)}" data-cat="${esc(d.category && d.category !== '전체' ? d.category : '')}" title="상대팀 페이지 보기">${esc(d.team_b)} ›</button>
    </div>
    ${played ? `<div class="ph-kpis h2h-kpis">
      <div class="ph-kpi em"><strong>${one(rec.win_rate)}%</strong><span>맞대결 승률 (${played}경기)</span></div>
      <div class="ph-kpi"><strong>${one(rec.avg_pts)}</strong><span>평균 득점</span></div>
      <div class="ph-kpi"><strong>${one(rec.avg_allowed)}</strong><span>평균 실점</span></div>
      <div class="ph-kpi"><strong>${diff > 0 ? '+' : ''}${one(diff)}</strong><span>평균 득실차</span></div>
    </div>
    <div class="h2h-scorer-grid">${scorerCol(d.team_a, ts.team_a)}${scorerCol(d.team_b, ts.team_b)}</div>
    ${nz(rec.games) > nz(d.scorer_games) ? `<div class="sec-sub" style="margin-top:6px;">최다 득점자는 최근 ${nz(d.scorer_games)}경기 기준입니다.</div>` : ''}` : ''}
    ${recent.length
      ? `<div class="h2h-sub">최근 맞대결 ${recent.length}경기${nz(rec.total_games) > recent.length ? ` (전체 ${nz(rec.total_games)}경기)` : ''}</div><div class="team-games">${recent.map(g => teamGameRowHtml(g, d.category === '전체')).join('')}</div>`
      : `<div class="sec-sub" style="padding:14px 0;">${esc(d.team_a)} · ${esc(d.team_b)} 두 팀이 맞붙은 기록이 아직 없습니다.</div>`}`;
}
async function loadTeamH2H(oppName) {
  const t = STATE.currentTeam;
  const box = document.getElementById('h2h-result');
  const opp = String(oppName || '').trim();
  if (!t || !box) return;
  if (!opp) { box.innerHTML = ''; return; }
  if (opp === t.team_name) { toast('서로 다른 팀을 골라 주세요.'); return; }
  const seq = (STATE._h2hSeq = (STATE._h2hSeq || 0) + 1);
  const cat = _teamCatParam(t);
  box.innerHTML = '<div class="sec-sub" style="padding:14px 0;">맞대결 전적을 불러오는 중…</div>';
  let d = null;
  try {
    d = await apiGet(`/api/teams/h2h?team_a=${encodeURIComponent(t.team_name)}&team_b=${encodeURIComponent(opp)}${cat ? `&category=${encodeURIComponent(cat)}` : ''}`);
  } catch (_) { d = null; }
  if (seq !== STATE._h2hSeq || STATE.currentTeam !== t) return;
  if (!d) {
    box.innerHTML = '<div class="sec-sub" style="padding:14px 0;">상대팀을 찾지 못했습니다. 팀 이름을 다시 확인해 주세요.</div>';
    return;
  }
  renderTeamH2h(d);
}
function submitTeamH2hSearch() {
  const input = document.getElementById('h2h-search');
  const sel = document.getElementById('h2h-select');
  const name = String((input && input.value) || '').trim();
  if (!name) { toast('상대팀 이름을 입력해 주세요.'); if (input) input.focus(); return; }
  if (sel) sel.value = Array.from(sel.options).some(o => o.value === name) ? name : '';
  loadTeamH2H(name);
}
HS_ACTIONS.h2hSearch = () => submitTeamH2hSearch();
document.addEventListener('change', (e) => {
  if (!e.target || e.target.id !== 'h2h-select') return;
  const input = document.getElementById('h2h-search');
  if (input) input.value = e.target.value || '';
  loadTeamH2H(e.target.value);
});
document.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && e.target && e.target.id === 'h2h-search') { e.preventDefault(); submitTeamH2hSearch(); }
});

/* ==================== ep6-E: 📈 최근 10경기 득점 · 공헌도(EFF) 성장 추이 (선수 상세) ====================
   이미 받아 둔 경기별 기록지(game_log)만으로 그린다(추가 API·DB 조회 0회). viewBox 기반 반응형 SVG.
   - y축은 하나(득점·EFF 모두 같은 눈금), 득점=실선+원, EFF=점선+사각형(색만으로 구분하지 않는다)
   - 점에 마우스를 올리거나 누르면 그 경기의 득점·EFF·상대팀이 툴팁으로 나온다. 화면낭독기용 요약표도 함께 넣는다. */
const TREND_MAX_GAMES = 10;
const TREND_COLORS = { pts: '#E86C2C', eff: '#338ced' };
function _trendNum(v) { const n = Number(v); return Number.isFinite(n) ? n : 0; }
function playerTrendSeries(gameLog) {
  return (gameLog || []).slice(0, TREND_MAX_GAMES).reverse().map(g => {
    const d = String(g.game_date || '');
    return {
      label: d.length >= 10 ? `${d.slice(5, 7)}.${d.slice(8, 10)}` : d,
      date: d,
      opponent: String(g.opponent || ''),
      result: String(g.result_str || ''),
      pts: _trendNum(g.total_pts),
      eff: _trendNum(g.eff),
    };
  });
}
function renderPlayerTrendChart() {
  const card = document.getElementById('player-trend-card');
  const mount = document.getElementById('player-trend-mount');
  if (!card || !mount) return;
  const rows = playerTrendSeries((STATE.currentPlayerData && STATE.currentPlayerData.game_log) || []);
  if (rows.length < 2) { card.hidden = true; mount.innerHTML = ''; return; }
  // 좁은 화면(휴대폰)은 작은 viewBox 로 그려 축·라벨 글자가 줄어들지 않게 한다
  const narrow = window.innerWidth < 560;
  const W = narrow ? 360 : 640, H = narrow ? 240 : 260, L = narrow ? 30 : 38, R = narrow ? 40 : 46, T = 18, B = 40;
  const vals = rows.flatMap(r => [r.pts, r.eff]);
  const minV = Math.min(...vals);
  const hi = niceCeil(Math.max(1, ...vals));
  const lo = minV < 0 ? -niceCeil(Math.abs(minV)) : 0;
  const span = (hi - lo) || 1;
  const x = i => L + (i * (W - L - R)) / (rows.length - 1);
  const y = v => T + (H - T - B) * (1 - (v - lo) / span);
  const f = n => (Math.round(n * 10) / 10).toFixed(1);
  const ticks = [0, 1, 2, 3, 4].map(k => lo + (span * k) / 4);
  const grid = ticks.map(v => `<line x1="${L}" y1="${f(y(v))}" x2="${W - R}" y2="${f(y(v))}" class="trend-grid${Math.abs(v) < 1e-9 ? ' zero' : ''}"/><text x="${L - 8}" y="${f(y(v) + 4)}" text-anchor="end" class="trend-axis">${Number.isInteger(v) ? v : v.toFixed(1)}</text>`).join('');
  const step = rows.length > (narrow ? 5 : 6) ? 2 : 1;
  const xLabels = rows.map((r, i) => ((rows.length - 1 - i) % step === 0)
    ? `<text x="${f(x(i))}" y="${H - B + 18}" text-anchor="middle" class="trend-axis">${esc(r.label)}</text>` : '').join('');
  const path = key => rows.map((r, i) => `${i ? 'L' : 'M'}${f(x(i))},${f(y(r[key]))}`).join(' ');
  const last = rows[rows.length - 1];
  // 오른쪽 끝 직접 라벨: 두 값이 붙어 있으면 위아래로 벌린다
  let yPts = y(last.pts), yEff = y(last.eff);
  if (Math.abs(yPts - yEff) < 14) { const mid = (yPts + yEff) / 2, up = last.pts >= last.eff ? -7 : 7; yPts = mid + up; yEff = mid - up; }
  const dots = rows.map((r, i) => `
    <circle cx="${f(x(i))}" cy="${f(y(r.pts))}" r="4.5" fill="${TREND_COLORS.pts}" class="trend-dot"/>
    <rect x="${f(x(i) - 4)}" y="${f(y(r.eff) - 4)}" width="8" height="8" rx="1.5" fill="${TREND_COLORS.eff}" class="trend-dot"/>`).join('');
  const band = (W - L - R) / (rows.length - 1);
  const hits = rows.map((r, i) => `<rect x="${f(x(i) - band / 2)}" y="${T}" width="${f(band)}" height="${H - T - B}" fill="transparent" class="trend-hit" data-i="${i}" tabindex="0" role="img" aria-label="${esc(`${r.date} ${r.opponent}전 ${r.pts}득점, 공헌도 ${r.eff}`)}"/>`).join('');
  const avg = k => rows.reduce((s, r) => s + r[k], 0) / rows.length;
  const half = Math.floor(rows.length / 2);
  const mean = (arr, k) => arr.reduce((s, r) => s + r[k], 0) / Math.max(1, arr.length);
  const delta = k => mean(rows.slice(rows.length - half), k) - mean(rows.slice(0, half), k);
  const arrow = v => (v > 0.05 ? `▲ ${v.toFixed(1)}` : (v < -0.05 ? `▼ ${Math.abs(v).toFixed(1)}` : '― 변동 없음'));
  mount.innerHTML = `
    <div class="trend-legend">
      <span><i class="trend-key pts"></i>득점 <b>평균 ${avg('pts').toFixed(1)}</b> <em title="최근 절반 경기 평균 − 이전 절반 경기 평균">${arrow(delta('pts'))}</em></span>
      <span><i class="trend-key eff"></i>공헌도(EFF) <b>평균 ${avg('eff').toFixed(1)}</b> <em title="최근 절반 경기 평균 − 이전 절반 경기 평균">${arrow(delta('eff'))}</em></span>
    </div>
    <div class="trend-wrap">
      <svg class="trend-svg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid meet" role="img" aria-label="최근 ${rows.length}경기 득점·공헌도 성장 추이 그래프">
        ${grid}${xLabels}
        <line x1="0" y1="${T}" x2="0" y2="${H - B}" class="trend-cross" id="trend-cross" visibility="hidden"/>
        <path d="${path('eff')}" fill="none" stroke="${TREND_COLORS.eff}" stroke-width="2" stroke-dasharray="6 4" stroke-linejoin="round" stroke-linecap="round"/>
        <path d="${path('pts')}" fill="none" stroke="${TREND_COLORS.pts}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>
        ${dots}
        <text x="${W - R + 8}" y="${f(yPts + 4)}" class="trend-end">${last.pts}점</text>
        <text x="${W - R + 8}" y="${f(yEff + 4)}" class="trend-end">${last.eff}</text>
        ${hits}
      </svg>
      <div class="trend-tip" id="trend-tip" hidden></div>
    </div>
    <div class="sr-only"><table class="sr-only"><caption>최근 ${rows.length}경기 득점·공헌도</caption>
      <thead><tr><th>날짜</th><th>상대팀</th><th>득점</th><th>공헌도</th></tr></thead>
      <tbody>${rows.map(r => `<tr><td>${esc(r.date)}</td><td>${esc(r.opponent)}</td><td>${r.pts}</td><td>${r.eff}</td></tr>`).join('')}</tbody>
    </table></div>`;
  card.hidden = false;
  const sub = document.getElementById('player-trend-sub');
  if (sub) sub.textContent = `최근 ${rows.length}경기 · 왼쪽이 오래된 경기, 오른쪽이 가장 최근 경기`;
  const svg = mount.querySelector('svg');
  const tip = document.getElementById('trend-tip');
  const cross = document.getElementById('trend-cross');
  const show = (i) => {
    const r = rows[i];
    if (!r) return;
    cross.setAttribute('x1', f(x(i))); cross.setAttribute('x2', f(x(i))); cross.setAttribute('visibility', 'visible');
    tip.innerHTML = `<strong>${esc(r.label)} vs ${esc(r.opponent || '-')}</strong>${r.result ? `<span>${esc(r.result)}</span>` : ''}
      <span><i class="trend-key pts"></i>득점 <b>${r.pts}</b></span><span><i class="trend-key eff"></i>공헌도 <b>${r.eff}</b></span>`;
    tip.hidden = false;
    tip.style.left = `${Math.min(78, Math.max(22, (x(i) / W) * 100))}%`;
  };
  const hide = () => { tip.hidden = true; cross.setAttribute('visibility', 'hidden'); };
  const hitOf = e => (e.target && e.target.closest ? e.target.closest('.trend-hit') : null);
  svg.addEventListener('pointermove', (e) => { const el = hitOf(e); if (el) show(Number(el.dataset.i)); });
  svg.addEventListener('pointerdown', (e) => { const el = hitOf(e); if (el) show(Number(el.dataset.i)); });
  svg.addEventListener('focusin', (e) => { const el = hitOf(e); if (el) show(Number(el.dataset.i)); });
  svg.addEventListener('pointerleave', hide);
  svg.addEventListener('focusout', hide);
}

/* ==================== Wave 2: 최근 폼 · 커리어 하이 · 마일스톤 · 🎁 시즌 결산 · 🏅 경기 리포트 ====================
   - 선수 화면 카드 3종은 선수 상세 응답(recent_form · career_highs · milestones)만 쓴다(추가 요청 0회). 값이 null 이면 카드를 숨긴다.
   - 시즌 결산은 버튼을 누를 때만 /api/players/{id}/season-wrapped 를 부른다(서버 10분 캐시 + 화면 메모리 캐시). */
function _w2Date(s) {
  s = String(s || '');
  return s.length >= 10 ? `${Number(s.slice(5, 7))}/${Number(s.slice(8, 10))}` : s;
}
function _w2Signed(v) {
  const n = Number(v) || 0;
  return `${n > 0 ? '+' : ''}${n}`;
}

function recentFormHtml(f) {
  if (!f || !f.last_game_line) return '';
  const dirMark = d => (d === 'up' ? '<span class="w2-up" aria-label="상승">▲</span>'
    : d === 'down' ? '<span class="w2-down" aria-label="하락">▼</span>' : '<span class="w2-flat" aria-label="유지">–</span>');
  const trend = f.trend
    ? `<span class="w2-trend w2-trend-${esc(f.trend_dir || 'flat')}">${f.trend_dir === 'up' ? '▲ ' : f.trend_dir === 'down' ? '▼ ' : ''}${esc(f.trend)}</span>`
    : '';
  const grid = f.compare && (f.stats || []).length
    ? `<div class="w2-form-grid">${f.stats.map(s => `
        <div class="w2-form-cell">
          <span class="w2-k">${esc(s.label)}</span>
          <strong>${esc(s.recent)}</strong>
          <span class="w2-cmp">${dirMark(s.dir)} ${esc(_w2Signed(s.delta))} <em>평균 ${esc(s.season)}</em></span>
        </div>`).join('')}</div>`
    : '<div class="w2-sub">경기가 더 쌓이면 최근 3경기와 시즌 평균을 비교해 드려요.</div>';
  const wk = f.weekend ? (() => {
    const w = f.weekend;
    const bits = [`${w.games}경기`, `${w.pts}득점`];
    if (w.reb) bits.push(`${w.reb}리바`);
    if (w.ast) bits.push(`${w.ast}어시`);
    if (w.wins) bits.push(`${w.wins}승`);
    return `<div class="w2-weekend">🗓️ <strong>${esc(w.label)}</strong> ${esc(bits.join(' · '))}</div>`;
  })() : '';
  return `<div class="card w2-card w2-form" id="player-form-card">
      <div class="w2-head"><h3 class="sec-title">📅 최근 폼 · 주말 리포트</h3>${trend}</div>
      <div class="w2-sub">최근 ${esc(f.window)}경기 평균 vs ${esc(f.basis)}</div>
      ${grid}
      <div class="w2-last">🏀 ${esc(f.last_game_line)}</div>
      ${wk}
    </div>`;
}

function careerHighsHtml(list) {
  if (!Array.isArray(list) || !list.length) return '';
  return `<div class="card w2-card" id="player-highs-card">
      <div class="w2-head"><h3 class="sec-title">🏆 커리어 하이</h3><span class="w2-sub">한 경기 최고 기록</span></div>
      <div class="w2-highs">${list.map(h => `
        <button type="button" class="w2-high" onclick="openGameDetail(${Number(h.game_id) || 0})" title="${esc(h.game_date)} vs ${esc(h.opponent)}">
          <span class="w2-k">${esc(h.label)}</span>
          <strong>${esc(h.value)}</strong>
          <span class="w2-meta">${esc(_w2Date(h.game_date))} vs ${esc(h.opponent)}</span>
        </button>`).join('')}</div>
    </div>`;
}

function milestonesHtml(list) {
  if (!Array.isArray(list) || !list.length) return '';
  return `<div class="card w2-card" id="player-milestones-card">
      <div class="w2-head"><h3 class="sec-title">🎖️ 마일스톤 뱃지</h3><span class="w2-sub">${list.length}개 획득 · 달성 순서</span></div>
      <ol class="w2-ms">${list.map(m => `
        <li class="w2-badge w2-badge-${esc(m.kind || 'game')}">
          <span class="w2-ico" aria-hidden="true">${esc(m.icon || '🏅')}</span>
          <span class="w2-bt"><strong>${esc(m.label)}</strong>${Number(m.count) > 1 ? `<em>×${esc(m.count)}</em>` : ''}
            <span class="w2-meta">${esc(m.game_date)} vs ${esc(m.opponent)}</span></span>
        </li>`).join('')}</ol>
    </div>`;
}

function renderPlayerStory(data) {
  const mount = document.getElementById('player-story-mount');
  if (!mount) return;
  let html = '';
  try {
    const form = recentFormHtml(data && data.recent_form);
    const side = careerHighsHtml(data && data.career_highs) + milestonesHtml(data && data.milestones);
    html = form || side ? `<div class="w2-grid">${form}${side ? `<div class="w2-col">${side}</div>` : ''}</div>` : '';
  } catch (err) {
    html = '';   // 카드 계산이 실패해도 선수 화면의 나머지는 그대로 연다
  }
  mount.innerHTML = html;
}

/* ---- 🎁 시즌 결산 카드 (Season Wrapped) ---- */
const HS_WRAPPED = new Map();
let HS_WRAPPED_CUR = null;
let HS_RECAP_URL_DONE = false;

function maybeOpenRecapFromUrl(p) {
  if (HS_RECAP_URL_DONE) return;
  HS_RECAP_URL_DONE = true;
  try {
    const q = new URLSearchParams(window.location.search);
    if (q.get('recap') && String(q.get('player_id')) === String(p.player_id)) setTimeout(() => openSeasonWrapped(), 0);
  } catch (_) { /* 주소 해석 실패는 무시 */ }
}

async function openSeasonWrapped() {
  const p = STATE.currentPlayerData && STATE.currentPlayerData.player;
  if (!p) return;
  const pid = Number(p.player_id);
  const body = document.getElementById('wrapped-body');
  const cvs = document.getElementById('wrapped-canvas');
  const box = document.getElementById('modal-season-wrapped');
  HS_WRAPPED_CUR = null;
  box.classList.remove('wrapped-ready');
  cvs.style.display = 'none';
  body.innerHTML = '<div class="w2-sub" style="padding:18px 4px;">시즌 결산을 만드는 중…</div>';
  if (!box.classList.contains('open')) openModalEl('modal-season-wrapped');
  let w = HS_WRAPPED.get(pid);
  if (!w) {
    try {
      w = await apiGet(`/api/players/${pid}/season-wrapped`);
      HS_WRAPPED.set(pid, w);
    } catch (err) {
      body.innerHTML = '<div class="hs-error-box" role="alert"><strong>시즌 결산을 불러오지 못했습니다</strong><p>잠시 후 다시 시도해 주세요.</p></div>';
      return;
    }
  }
  const cur = STATE.currentPlayerData && STATE.currentPlayerData.player;
  if (!cur || Number(cur.player_id) !== pid) return;   // 기다리는 동안 다른 선수로 옮겼다
  renderSeasonWrapped(w);
}

function renderSeasonWrapped(w) {
  const body = document.getElementById('wrapped-body');
  const cvs = document.getElementById('wrapped-canvas');
  const box = document.getElementById('modal-season-wrapped');
  document.getElementById('wrapped-title').textContent = `🎁 ${w.year} 시즌 결산 카드`;
  if (!w.games) {
    HS_WRAPPED_CUR = null;
    cvs.style.display = 'none';
    body.innerHTML = `<div class="w2-empty"><strong>${esc(w.player_name)} 선수의 ${esc(w.year)}년 기록이 아직 없어요</strong><p>${esc(w.basis || '')}</p></div>`;
    return;
  }
  HS_WRAPPED_CUR = w;
  box.classList.add('wrapped-ready');
  body.innerHTML = `<div class="w2-sub wrapped-basis">${esc(w.basis || '')}${w.peer_basis ? ` · ${esc(w.peer_basis)}` : ''}</div>`;
  cvs.style.display = 'block';
  drawSeasonWrappedCanvas(cvs, w);
}

function _wrappedFit(ctx, text, maxW, size, weight) {
  let s = size;
  const f = px => `${weight} ${px}px "Pretendard Variable", Pretendard, "Malgun Gothic", sans-serif`;
  ctx.font = f(s);
  while (s > 14 && ctx.measureText(text).width > maxW) { s -= 2; ctx.font = f(s); }
  return s;
}

function _wrappedRound(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
}

function drawSeasonWrappedCanvas(cvs, w) {
  const ctx = cvs.getContext('2d');
  const W = cvs.width, H = cvs.height, PAD = 72;
  const GOLD = '#E9C46A', GOLD_HI = '#FFE29A', INK = '#F7F3E8', DIM = '#B9B2A1';
  const bg = ctx.createLinearGradient(0, 0, W, H);
  bg.addColorStop(0, '#0B0C10');
  bg.addColorStop(0.55, '#14120C');
  bg.addColorStop(1, '#241B08');
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, W, H);
  // 골드 빛 번짐 + 코트 원 워터마크
  const glow = ctx.createRadialGradient(W - 120, 160, 20, W - 120, 160, 520);
  glow.addColorStop(0, 'rgba(233,196,106,0.30)');
  glow.addColorStop(1, 'rgba(233,196,106,0)');
  ctx.fillStyle = glow;
  ctx.fillRect(0, 0, W, H);
  ctx.strokeStyle = 'rgba(233,196,106,0.10)';
  ctx.lineWidth = 4;
  ctx.beginPath(); ctx.arc(W - 140, 210, 200, 0, Math.PI * 2); ctx.stroke();
  ctx.beginPath(); ctx.arc(W - 140, 210, 120, 0, Math.PI * 2); ctx.stroke();
  const goldGrad = ctx.createLinearGradient(0, 0, W, 0);
  goldGrad.addColorStop(0, '#B8892B'); goldGrad.addColorStop(0.5, GOLD_HI); goldGrad.addColorStop(1, '#B8892B');
  ctx.fillStyle = goldGrad;
  ctx.fillRect(0, 0, W, 12);
  ctx.fillRect(0, H - 12, W, 12);

  ctx.textAlign = 'left';
  ctx.fillStyle = GOLD;
  ctx.font = '900 30px "Pretendard Variable", Pretendard, "Malgun Gothic", sans-serif';
  ctx.fillText('HOOPSTAT', PAD, 100);
  ctx.fillStyle = DIM;
  ctx.font = '700 26px "Pretendard Variable", Pretendard, "Malgun Gothic", sans-serif';
  ctx.fillText(`${w.year} SEASON WRAPPED`, PAD + 190, 99);

  // 선수
  ctx.fillStyle = INK;
  const name = String(w.player_name || '미등록');
  _wrappedFit(ctx, name, W - PAD * 2, 92, 900);
  ctx.fillText(name, PAD, 226);
  ctx.fillStyle = DIM;
  const sub = [w.jersey_no ? `#${w.jersey_no}` : '', w.team_name, w.category].filter(Boolean).join('  ·  ');
  _wrappedFit(ctx, sub, W - PAD * 2, 34, 700);
  ctx.fillText(sub, PAD, 282);

  // 아키타입 배지
  let y = 330;
  if (w.archetype) {
    const label = `${w.archetype.emoji || ''} ${w.archetype.label}`.trim();
    ctx.font = '900 40px "Pretendard Variable", Pretendard, "Malgun Gothic", sans-serif';
    const bw = Math.min(W - PAD * 2, ctx.measureText(label).width + 64);
    ctx.fillStyle = goldGrad;
    _wrappedRound(ctx, PAD, y, bw, 76, 38); ctx.fill();
    ctx.fillStyle = '#1A1408';
    _wrappedFit(ctx, label, bw - 64, 40, 900);
    ctx.fillText(label, PAD + 32, y + 52);
    ctx.fillStyle = DIM;
    _wrappedFit(ctx, w.archetype.desc || '', W - PAD * 2, 28, 600);
    ctx.fillText(w.archetype.desc || '', PAD, y + 122);
    y += 160;
  }

  // 큰 숫자 3칸
  const big = [[`${w.games}`, '경기'], [`${w.total_pts}`, '총 득점'], [`${w.ppg}`, '경기당 득점']];
  const colW = (W - PAD * 2) / 3;
  big.forEach(([v, l], i) => {
    const x = PAD + colW * i;
    ctx.fillStyle = GOLD_HI;
    _wrappedFit(ctx, v, colW - 20, 112, 900);
    ctx.fillText(v, x, y + 110);
    ctx.fillStyle = DIM;
    ctx.font = '700 28px "Pretendard Variable", Pretendard, "Malgun Gothic", sans-serif';
    ctx.fillText(l, x, y + 152);
  });
  y += 196;

  // 평균 지표 (기록된 항목만 + 공헌도)
  const rec = new Set(w.recorded || []);
  const avg = [['rpg', 'reb', '리바운드'], ['apg', 'ast', '어시스트'], ['spg', 'stl', '스틸'], ['bpg', 'blk', '블록']]
    .filter(([, k]) => rec.has(k)).map(([f, , l]) => [w[f], l]);
  avg.push([w.eff, '공헌도 EFF']);
  const cells = avg.slice(0, 5);
  const cw = (W - PAD * 2 - 16 * (cells.length - 1)) / cells.length;
  cells.forEach(([v, l], i) => {
    const x = PAD + (cw + 16) * i;
    ctx.fillStyle = 'rgba(233,196,106,0.10)';
    _wrappedRound(ctx, x, y, cw, 132, 22); ctx.fill();
    ctx.strokeStyle = 'rgba(233,196,106,0.35)'; ctx.lineWidth = 2; ctx.stroke();
    ctx.fillStyle = INK;
    ctx.textAlign = 'center';
    _wrappedFit(ctx, String(v), cw - 20, 52, 900);
    ctx.fillText(String(v), x + cw / 2, y + 70);
    ctx.fillStyle = DIM;
    _wrappedFit(ctx, l, cw - 16, 22, 700);
    ctx.fillText(l, x + cw / 2, y + 108);
    ctx.textAlign = 'left';
  });
  y += 172;

  // 최고의 경기
  if (w.best_game) {
    const b = w.best_game;
    ctx.fillStyle = 'rgba(255,255,255,0.05)';
    _wrappedRound(ctx, PAD, y, W - PAD * 2, 190, 26); ctx.fill();
    ctx.fillStyle = GOLD;
    ctx.font = '800 26px "Pretendard Variable", Pretendard, "Malgun Gothic", sans-serif';
    ctx.fillText('🏆 시즌 최고의 경기', PAD + 32, y + 50);
    ctx.fillStyle = INK;
    const line1 = `${_w2Date(b.game_date)} vs ${b.opponent || '상대'}${b.result_str && b.result_str !== '결과 미집계' ? `  ·  ${b.result_str}` : ''}`;
    _wrappedFit(ctx, line1, W - PAD * 2 - 64, 36, 800);
    ctx.fillText(line1, PAD + 32, y + 104);
    const bits = [`${b.pts}득점`];
    if (rec.has('reb') && b.reb) bits.push(`${b.reb}리바`);
    if (rec.has('ast') && b.ast) bits.push(`${b.ast}어시`);
    if (rec.has('stl') && b.stl) bits.push(`${b.stl}스틸`);
    if (rec.has('fg3') && b.fg3) bits.push(`3점 ${b.fg3}개`);
    bits.push(`EFF ${b.eff}`);
    ctx.fillStyle = GOLD_HI;
    _wrappedFit(ctx, bits.join('  '), W - PAD * 2 - 64, 44, 900);
    ctx.fillText(bits.join('  '), PAD + 32, y + 160);
    y += 226;
  }

  // 또래 비교 / 시즌 전적
  const extra = [];
  if (w.peer_top_pct) extra.push(`${w.peer_category || w.category} 또래 ${w.peer_label || ''} 상위 ${w.peer_top_pct}%`.replace(/\s+/g, ' '));
  if (w.wins || w.losses) extra.push(`${w.wins}승 ${w.losses}패`);
  if (w.tournaments) extra.push(`대회 ${w.tournaments}개 출전`);
  if (extra.length) {
    ctx.fillStyle = INK;
    _wrappedFit(ctx, extra.join('  ·  '), W - PAD * 2, 34, 800);
    ctx.fillText(extra.join('  ·  '), PAD, Math.min(y + 30, H - 150));
  }

  // 하단
  ctx.fillStyle = DIM;
  _wrappedFit(ctx, w.basis || '', W - PAD * 2, 22, 600);
  ctx.fillText(w.basis || '', PAD, H - 90);
  ctx.fillStyle = GOLD;
  ctx.font = '800 26px "Pretendard Variable", Pretendard, "Malgun Gothic", sans-serif';
  ctx.fillText(SHARE_SITE_HOST, PAD, H - 46);
}

function _wrappedFileName(w) {
  return `HoopStat_${w.year}_시즌결산_${w.team_name}_${w.jersey_no}_${w.player_name}.png`.replace(/[\\/:*?"<>|\s]+/g, '_');
}

function downloadWrappedPng() {
  const w = HS_WRAPPED_CUR;
  if (!w) return;
  const a = document.createElement('a');
  a.download = _wrappedFileName(w);
  a.href = document.getElementById('wrapped-canvas').toDataURL('image/png');
  a.click();
  toast('시즌 결산 카드(PNG)가 저장되었습니다!');
}

async function shareWrapped() {
  const w = HS_WRAPPED_CUR;
  if (!w) return;
  const url = `${window.location.origin}/?player_id=${Number(w.player_id)}&recap=${Number(w.year)}`;
  const text = `🎁 ${w.player_name} (${w.team_name}) ${w.year} 시즌 결산 — ${w.games}경기 ${w.total_pts}득점 · 평균 ${w.ppg}점${w.archetype ? ` · ${w.archetype.label}` : ''}`;
  if (typeof navigator.share === 'function') {
    try {
      const blob = await new Promise(res => document.getElementById('wrapped-canvas').toBlob(res, 'image/png'));
      const file = blob ? new File([blob], _wrappedFileName(w), { type: 'image/png' }) : null;
      if (file && navigator.canShare && navigator.canShare({ files: [file] })) {
        await navigator.share({ title: `${w.player_name} ${w.year} 시즌 결산 | HoopStat`, text, files: [file] });
      } else {
        await navigator.share({ title: `${w.player_name} ${w.year} 시즌 결산 | HoopStat`, text, url });
      }
      return;
    } catch (err) { /* 취소·실패 → 링크 복사 */ }
  }
  const ok = await copyTextSafe(`${text}\n▶ ${url}`);
  toast(ok ? '시즌 결산 링크가 복사되었습니다!' : '복사하지 못했습니다. 주소창의 링크를 길게 눌러 복사해 주세요.');
}

/* ---- 🏅 경기 리포트: 수훈선수(POTG) · 경기 스토리 · 쿼터별 득점 흐름 ---- */
function gameReportHtml(data) {
  if (!data) return '';
  const g = data.game || {};
  const potg = data.potg || null;
  const story = data.game_story || '';
  const qs = Array.isArray(data.quarter_scores) ? data.quarter_scores : [];
  if (!potg && !story && !qs.length) return '';
  const potgHtml = potg ? `
    <div class="w2-potg">
      <div class="w2-potg-medal" aria-hidden="true">🏅</div>
      <div class="w2-potg-main">
        <span class="w2-k">수훈선수 POTG</span>
        <button class="p-link-btn w2-potg-name" type="button" onclick="openPlayerDetail(${Number(potg.player_id) || 0}, ${Number(g.id) || 0})"><span class="jno">#${esc(potg.jersey_no)}</span>${esc(potg.name_display)}</button>
        <span class="w2-meta">${esc(potg.team_name)}</span>
      </div>
      <div class="w2-potg-stats">
        <span><strong>${esc(potg.pts)}</strong>득점</span>
        ${potg.reb ? `<span><strong>${esc(potg.reb)}</strong>리바</span>` : ''}
        ${potg.ast ? `<span><strong>${esc(potg.ast)}</strong>어시</span>` : ''}
        <span class="em"><strong>${esc(potg.eff)}</strong>EFF</span>
      </div>
    </div>` : '';
  let qHtml = '';
  if (qs.length) {
    const maxQ = Math.max(1, ...qs.map(q => Math.max(Number(q.a) || 0, Number(q.b) || 0)));
    const meta = data.quarter_meta || {};
    qHtml = `
      <div class="w2-qflow" id="gd-quarter-flow">
        <div class="w2-qlegend"><span class="w2-dot a"></span>${esc(g.team_a)} <span class="w2-dot b"></span>${esc(g.team_b)}</div>
        ${qs.map(q => `
          <div class="w2-qrow">
            <span class="w2-ql">${esc(q.label)}</span>
            <div class="w2-qbars">
              <div class="w2-qline"><div class="w2-qtrack"><div class="w2-qbar a" style="width:${Math.round((Number(q.a) || 0) * 100 / maxQ)}%"></div></div><span class="w2-qv">${esc(q.a)}</span></div>
              <div class="w2-qline"><div class="w2-qtrack"><div class="w2-qbar b" style="width:${Math.round((Number(q.b) || 0) * 100 / maxQ)}%"></div></div><span class="w2-qv">${esc(q.b)}</span></div>
            </div>
          </div>`).join('')}
        ${meta.basis ? `<div class="w2-sub">${esc(meta.basis)}</div>` : ''}
      </div>`;
  }
  return `<div class="card w2-card w2-report" id="gd-report-card">
      <div class="w2-head"><h3 class="sec-title">🏅 수훈선수 (POTG) &amp; 경기 리포트</h3></div>
      ${potgHtml}
      ${story ? `<p class="w2-story">${esc(story)}</p>` : ''}
      ${qHtml}
    </div>`;
}
