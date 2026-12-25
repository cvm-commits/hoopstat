# -*- coding: utf-8 -*-
"""
HoopStat 실서버(Cloud Run + Firebase Hosting) 배포 스모크 검증기

배포 직후 실행하면 핵심 페이지·API를 읽기 전용(GET)으로 점검하고 컬러 리포트를 출력한다.

    python verify_live_deploy.py                         # https://hoopstat.web.app 점검
    python verify_live_deploy.py --url http://127.0.0.1:8080
    python verify_live_deploy.py --expect-version 20261225w1

- 표준 라이브러리만 사용한다(추가 설치 없음). 서버 데이터를 바꾸는 요청은 보내지 않는다.
- 종료 코드: 실패(FAIL)가 하나라도 있으면 1, 모두 통과(경고 포함)면 0.
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_URL = "https://hoopstat.web.app"
DEFAULT_VERSION = "20261225w1"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# 실제 브라우저와 같은 조건으로 점검한다(자동화 UA는 분당 20회 제한을 받는다)
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36 HoopStatDeployCheck/1.0",
    "X-HS-Client": "web-v4",
    "Accept": "*/*",
}


class _Color:
    def __init__(self, enabled: bool):
        self.on = enabled

    def _wrap(self, code: str, text: str) -> str:
        return f"\033[{code}m{text}\033[0m" if self.on else text

    def green(self, t): return self._wrap("92", t)
    def red(self, t): return self._wrap("91", t)
    def yellow(self, t): return self._wrap("93", t)
    def cyan(self, t): return self._wrap("96", t)
    def dim(self, t): return self._wrap("90", t)
    def bold(self, t): return self._wrap("1", t)


def _enable_windows_ansi() -> bool:
    """Windows 콘솔에서 ANSI 색상을 켠다. 실패하면 False."""
    if os.name != "nt":
        return True
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        return bool(kernel32.SetConsoleMode(handle, mode.value | 0x0004))
    except Exception:
        return False


class Resp:
    def __init__(self, status: int, headers, body: bytes, elapsed_ms: int, error: str = ""):
        self.status = status
        self.headers = {k.lower(): v for k, v in (headers or {}).items()}
        self.body = body or b""
        self.elapsed_ms = elapsed_ms
        self.error = error

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")

    def json(self):
        try:
            return json.loads(self.text)
        except Exception:
            return None

    def header(self, name: str) -> str:
        return str(self.headers.get(name.lower(), ""))


def fetch(base: str, path: str, timeout: float, retries: int = 2) -> Resp:
    """GET 한 번. 5xx·연결 오류·429 는 잠깐 쉬고 다시 시도한다(배포 직후 콜드 스타트 대비)."""
    url = base + path
    last = Resp(0, {}, b"", 0, "요청 안 됨")
    for attempt in range(retries + 1):
        t0 = time.time()
        try:
            req = urllib.request.Request(url, headers=HEADERS, method="GET")
            with urllib.request.urlopen(req, timeout=timeout) as r:
                last = Resp(r.status, dict(r.headers.items()), r.read(), int((time.time() - t0) * 1000))
        except urllib.error.HTTPError as e:
            body = b""
            try:
                body = e.read()
            except Exception:
                pass
            last = Resp(e.code, dict(e.headers.items()) if e.headers else {}, body, int((time.time() - t0) * 1000))
        except Exception as e:  # 연결 실패·타임아웃·DNS 등
            last = Resp(0, {}, b"", int((time.time() - t0) * 1000), f"{type(e).__name__}: {e}")
        if last.status in (0, 429, 500, 502, 503, 504) and attempt < retries:
            time.sleep(3 + attempt * 4)
            continue
        break
    return last


class Report:
    def __init__(self, color: _Color):
        self.c = color
        self.rows = []   # (level, name, detail, ms)

    def add(self, level: str, name: str, detail: str = "", ms: int = 0):
        self.rows.append((level, name, detail, ms))
        tag = {"PASS": self.c.green(" PASS "), "FAIL": self.c.red(" FAIL "), "WARN": self.c.yellow(" WARN ")}[level]
        took = self.c.dim(f"{ms:>5}ms") if ms else " " * 7
        line = f"[{tag}] {took}  {name}"
        if detail:
            line += self.c.dim(f"  — {detail}") if level == "PASS" else f"  — {detail}"
        print(line, flush=True)

    def check(self, ok: bool, name: str, detail: str = "", ms: int = 0, fail_detail: str = ""):
        self.add("PASS" if ok else "FAIL", name, detail if ok else (fail_detail or detail), ms)
        return ok

    def count(self, level: str) -> int:
        return sum(1 for r in self.rows if r[0] == level)


def _status_detail(r: Resp, extra: str = "") -> str:
    base = f"HTTP {r.status}" if r.status else f"연결 실패({r.error})"
    return f"{base}{' · ' + extra if extra else ''}"


def run(base: str, expect_version: str, timeout: float, color: _Color) -> int:
    rep = Report(color)
    print(color.bold(f"\n🏀 HoopStat 배포 스모크 검증 — {base}"))
    print(color.dim(f"   시각 {time.strftime('%Y-%m-%d %H:%M:%S')} · 기대 캐시 버전 {expect_version or '(검사 안 함)'}\n"))

    # ---------- 1. 페이지 ----------
    print(color.cyan("■ 페이지"))
    home = fetch(base, "/", timeout)
    ok = rep.check(home.status == 200 and "<html" in home.text.lower(), "GET /  (홈)", _status_detail(home, f"{len(home.body):,}B"), home.elapsed_ms)
    if ok:
        rep.check("/static/app.js" in home.text and "HoopStat" in home.text, "홈 HTML 에 app.js · 서비스명 포함", "", 0, "app.js 또는 HoopStat 문자열이 없습니다")
        if expect_version:
            has_ver = f"app.js?v={expect_version}" in home.text and f"styles.css?v={expect_version}" in home.text
            rep.check(has_ver, f"정적 자산 캐시 버전 {expect_version}", "최신 index.html 배포됨", 0,
                      "홈 HTML 의 app.js/styles.css 버전이 다릅니다 → 이전 이미지가 떠 있거나 CDN 캐시(최대 60초)가 아직 안 바뀜")
        rep.check('property="og:image"' in home.text, "홈 og:image 메타", "", 0, "og:image 메타 없음")
    for path, needle in (("/admin", "관리자"), ("/signup", "회원가입"), ("/login", "로그인"), ("/privacy", "개인정보"),
                         ("/terms", "약관"), ("/request-removal", "삭제"), ("/account-deletion", "회원 탈퇴")):
        r = fetch(base, path, timeout)
        good = r.status == 200 and "text/html" in r.header("content-type") and needle in r.text
        rep.check(good, f"GET {path}", _status_detail(r), r.elapsed_ms, _status_detail(r, f"HTML/'{needle}' 문구 확인 실패"))
        if good and path in ("/admin", "/login", "/signup"):
            rep.check("no-store" in r.header("cache-control"), f"{path} 응답 no-store", r.header("cache-control"), 0,
                      f"Cache-Control={r.header('cache-control') or '(없음)'}")

    # ---------- 2. PWA · SEO ----------
    print(color.cyan("\n■ PWA · SEO"))
    r = fetch(base, "/manifest.json", timeout)
    man = r.json() if r.status == 200 else None
    rep.check(bool(man and man.get("name") and man.get("icons")), "GET /manifest.json", _status_detail(r, f"icons {len((man or {}).get('icons') or [])}개"), r.elapsed_ms,
              _status_detail(r, "JSON·name·icons 확인 실패"))
    r = fetch(base, "/sw.js", timeout)
    rep.check(r.status == 200 and "javascript" in r.header("content-type") and "/api/" in r.text, "GET /sw.js", _status_detail(r, r.header("cache-control")), r.elapsed_ms,
              _status_detail(r, "서비스 워커 응답 확인 실패"))
    r = fetch(base, "/sitemap.xml", timeout)
    sm_ok = r.status == 200 and "<urlset" in r.text
    n_urls = r.text.count("<url>")
    n_team = r.text.count("/?team=")
    rep.check(sm_ok, "GET /sitemap.xml", _status_detail(r, f"URL {n_urls:,}개"), r.elapsed_ms, _status_detail(r, "<urlset> 없음"))
    if sm_ok:
        if n_team > 0:
            rep.add("PASS", "사이트맵에 팀 전용 페이지 URL 포함", f"/?team= {n_team:,}개")
        else:
            rep.add("WARN", "사이트맵에 팀 전용 페이지 URL 없음", "ep6 미배포이거나 조건(점수 기록 3경기 이상)에 맞는 팀이 없음")
    r = fetch(base, "/robots.txt", timeout)
    rep.check(r.status == 200 and "user-agent" in r.text.lower(), "GET /robots.txt", _status_detail(r), r.elapsed_ms, _status_detail(r))

    # ---------- 3. 공유 이미지 ----------
    print(color.cyan("\n■ 공유(OG) 이미지 — Pillow 포함 빌드 확인"))
    r = fetch(base, "/api/og/default.png", timeout)
    is_png = r.status == 200 and r.body[:8] == PNG_SIGNATURE and r.header("content-type").startswith("image/png")
    size = (int.from_bytes(r.body[16:20], "big"), int.from_bytes(r.body[20:24], "big")) if is_png and len(r.body) >= 24 else (0, 0)
    rep.check(is_png, "GET /api/og/default.png  (PNG 시그니처)", _status_detail(r, f"{size[0]}x{size[1]} · {len(r.body):,}B"), r.elapsed_ms,
              _status_detail(r, "PNG 시그니처(89 50 4E 47) 불일치"))
    if is_png:
        if size == (1200, 630) and len(r.body) > 8000:
            rep.add("PASS", "대표 카드가 Pillow 로 렌더됨", "1200x630")
        else:
            rep.add("WARN", "대표 카드가 단색 폴백으로 보임", f"{size[0]}x{size[1]} · {len(r.body):,}B → 이미지에 pillow 가 빠졌는지 확인(requirements_web.txt)")

    # ---------- 4. 공개 API ----------
    print(color.cyan("\n■ 공개 API"))
    r = fetch(base, "/api/rankings/players", timeout)
    data = r.json() if r.status == 200 else None
    rep.check(isinstance(data, dict), "GET /api/rankings/players", _status_detail(r), r.elapsed_ms, _status_detail(r, "JSON 객체가 아님"))
    # W1: 같은 이름 선수 추천(/similar) — 운영 PostgreSQL 에서 500 이 나던 경로. 순위표 첫 선수로 실제 호출해 본다.
    players = (data or {}).get("players") if isinstance(data, dict) else None
    if not players:
        r2 = fetch(base, "/api/rankings/players?period=all&min_games=0", timeout)
        d2 = r2.json() if r2.status == 200 else None
        players = (d2 or {}).get("players") if isinstance(d2, dict) else None
    pid = next((p.get("player_id") or p.get("id") for p in (players or []) if isinstance(p, dict) and (p.get("player_id") or p.get("id"))), None)
    if pid is None:
        rep.add("WARN", "GET /api/players/{id}/similar", "선수 순위가 비어 있어 건너뜀")
    else:
        r = fetch(base, f"/api/players/{pid}/similar", timeout)
        sim = r.json() if r.status == 200 else None
        rep.check(isinstance(sim, dict) and isinstance(sim.get("candidates"), list), f"GET /api/players/{pid}/similar",
                  _status_detail(r, f"같은 이름 후보 {len((sim or {}).get('candidates') or [])}명"), r.elapsed_ms,
                  _status_detail(r, "candidates 목록 없음 → Wave 1 미배포(운영 DB 500)이거나 서버 오류"))
    # W1: 공식 기록 서버 페이징(기본 100건)
    r = fetch(base, "/api/official-records", timeout)
    off = r.json() if r.status == 200 else None
    off_ok = (isinstance(off, dict) and isinstance(off.get("records"), list) and "has_more" in off and "total" in off
              and len(off.get("records") or []) <= 100)
    rep.check(off_ok, "GET /api/official-records  (서버 페이징 100건)",
              _status_detail(r, f"{len((off or {}).get('records') or [])}/{(off or {}).get('total', 0):,}건 · {len(r.body):,}B"), r.elapsed_ms,
              _status_detail(r, f"records/total/has_more 없음 또는 100건 초과({len(r.body):,}B) → Wave 1 미배포로 보임"))
    # W1: 전국 팀 지도 경량 응답(목록 60팀 + 지도 표시용 좌표 목록)
    r = fetch(base, "/api/teams/directory", timeout)
    tdir = r.json() if r.status == 200 else None
    dir_ok = isinstance(tdir, dict) and isinstance(tdir.get("teams"), list) and isinstance(tdir.get("map_teams"), list) and "has_more" in tdir
    rep.check(dir_ok, "GET /api/teams/directory  (경량 응답)",
              _status_detail(r, f"목록 {len((tdir or {}).get('teams') or [])}/{(tdir or {}).get('total', 0):,}팀 · {len(r.body):,}B"), r.elapsed_ms,
              _status_detail(r, f"teams/map_teams/has_more 없음({len(r.body):,}B) → Wave 1 미배포로 보임"))
    r = fetch(base, "/api/rankings/teams", timeout)
    data = r.json() if r.status == 200 else None
    groups = (data or {}).get("groups") if isinstance(data, dict) else None
    rep.check(isinstance(groups, list), "GET /api/rankings/teams", _status_detail(r, f"종별 {len(groups or [])}개"), r.elapsed_ms, _status_detail(r, "groups 목록 없음"))
    team_name, team_cat = "", ""
    for g in groups or []:
        for t in g.get("teams") or []:
            team_name = str(t.get("display_team_name") or t.get("team_name") or "").strip()
            team_cat = str(t.get("category") or g.get("category") or "").strip()
            if team_name:
                break
        if team_name:
            break
    if not team_name:
        rep.add("WARN", "GET /api/teams/profile", "팀 순위표에서 팀명을 얻지 못해 건너뜀")
    else:
        q = urllib.parse.urlencode({"team": team_name})
        r = fetch(base, f"/api/teams/profile?{q}", timeout)
        prof = r.json() if r.status == 200 else None
        good = isinstance(prof, dict) and bool(prof.get("team_name")) and "record" in prof and "roster" in prof
        rep.check(good, f"GET /api/teams/profile  ({team_name})", _status_detail(r, f"로스터 {len((prof or {}).get('roster') or [])}명"), r.elapsed_ms,
                  _status_detail(r, "team_name/record/roster 없음"))
        opps = (prof or {}).get("opponents") if good else None
        if good and opps is None:
            rep.add("WARN", "팀 프로필에 opponents(맞대결 후보) 없음", "ep6 미배포 상태로 보임")
        elif good and opps:
            opp = str(opps[0].get("name") or "")
            q = urllib.parse.urlencode({"team_a": prof["team_name"], "team_b": opp})
            r = fetch(base, f"/api/teams/h2h?{q}", timeout)
            h2h = r.json() if r.status == 200 else None
            good_h = isinstance(h2h, dict) and "record" in h2h and "recent_games" in h2h and "top_scorers" in h2h
            rep.check(good_h, f"GET /api/teams/h2h  ({prof['team_name']} vs {opp})",
                      _status_detail(r, f"{(h2h or {}).get('record', {}).get('record_str', '')} · 최근 {len((h2h or {}).get('recent_games') or [])}경기"),
                      r.elapsed_ms, _status_detail(r, "record/recent_games/top_scorers 없음"))
        elif good:
            rep.add("WARN", "GET /api/teams/h2h", "이 팀은 맞대결 상대가 없어 건너뜀")
    r = fetch(base, "/api/teams/h2h", timeout, retries=0)
    if r.status == 400:
        rep.add("PASS", "GET /api/teams/h2h  (파라미터 없음 → 400)", _status_detail(r), r.elapsed_ms)
    elif r.status == 404:
        rep.add("WARN", "GET /api/teams/h2h 라우트 없음", "ep6 미배포 상태로 보임(HTTP 404)", r.elapsed_ms)
    else:
        rep.add("FAIL", "GET /api/teams/h2h  (파라미터 없음 → 400)", _status_detail(r), r.elapsed_ms)

    # ---------- 4-2. 앱 스토어 심사 필수(App Links · Universal Links) ----------
    print(color.cyan("\n■ 앱 연결 파일(.well-known)"))
    r = fetch(base, "/.well-known/assetlinks.json", timeout)
    links = r.json() if r.status == 200 else None
    rep.check(isinstance(links, list) and "json" in r.header("content-type"), "GET /.well-known/assetlinks.json",
              _status_detail(r, f"앱 {len(links or [])}개" + ("" if links else " · 지문 미등록(HOOPSTAT_ANDROID_SHA256)")), r.elapsed_ms,
              _status_detail(r, "JSON 배열이 아님"))
    r = fetch(base, "/.well-known/apple-app-site-association", timeout)
    aasa = r.json() if r.status == 200 else None
    aasa_ok = isinstance(aasa, dict) and isinstance(aasa.get("applinks"), dict) and "json" in r.header("content-type")
    n_ios = len(((aasa or {}).get("applinks") or {}).get("details") or []) if isinstance(aasa, dict) else 0
    rep.check(aasa_ok, "GET /.well-known/apple-app-site-association",
              _status_detail(r, f"앱 {n_ios}개" + ("" if n_ios else " · 팀 ID 미등록(HOOPSTAT_APPLE_TEAM_ID)")), r.elapsed_ms,
              _status_detail(r, "applinks 객체 없음"))

    # ---------- 5. 보안 · 캐시 정책 ----------
    print(color.cyan("\n■ 보안 · 캐시 정책"))
    r = fetch(base, "/docs", timeout, retries=0)
    rep.check(r.status == 404, "GET /docs  (API 문서 비공개 → 404)", _status_detail(r), r.elapsed_ms, _status_detail(r, "운영에서 /docs 가 열려 있습니다(HOOPSTAT_ENABLE_DOCS 확인)"))
    r = fetch(base, "/openapi.json", timeout, retries=0)
    rep.check(r.status == 404, "GET /openapi.json  (→ 404)", _status_detail(r), r.elapsed_ms, _status_detail(r, "OpenAPI 스키마가 공개되어 있습니다"))
    r = fetch(base, "/api/auth/me", timeout)
    me = r.json() if r.status == 200 else None
    rep.check(r.status == 200 and isinstance(me, dict) and me.get("logged_in") is False, "GET /api/auth/me  (비로그인)", _status_detail(r), r.elapsed_ms, _status_detail(r))
    rep.check("no-store" in r.header("cache-control"), "/api/auth/me 응답 no-store", r.header("cache-control"), 0,
              f"Cache-Control={r.header('cache-control') or '(없음)'} → 로그인 정보가 CDN 에 캐시될 수 있습니다")
    r = fetch(base, "/api/user/favorites", timeout, retries=0)
    if r.status == 401:
        rep.add("PASS", "GET /api/user/favorites  (비로그인 → 401)", _status_detail(r), r.elapsed_ms)
        rep.check("no-store" in r.header("cache-control"), "/api/user/favorites 응답 no-store", r.header("cache-control"), 0,
                  f"Cache-Control={r.header('cache-control') or '(없음)'}")
    elif r.status in (404, 405):
        rep.add("WARN", "GET /api/user/favorites 라우트 없음", f"ep6 미배포 상태로 보임(HTTP {r.status})", r.elapsed_ms)
    else:
        rep.add("FAIL", "GET /api/user/favorites  (비로그인 → 401)", _status_detail(r), r.elapsed_ms)
    r = fetch(base, "/api/admin/overview", timeout, retries=0)
    rep.check(r.status in (401, 403), "GET /api/admin/overview  (PIN 없음 → 401/403)", _status_detail(r), r.elapsed_ms,
              _status_detail(r, "관리자 API 가 PIN 없이 열려 있습니다"))

    # ---------- 요약 ----------
    n_pass, n_fail, n_warn = rep.count("PASS"), rep.count("FAIL"), rep.count("WARN")
    print()
    summary = f"통과 {n_pass} · 실패 {n_fail} · 경고 {n_warn}"
    if n_fail:
        print(color.red(color.bold(f"✖ 배포 검증 실패 — {summary}")))
        for level, name, detail, _ms in rep.rows:
            if level == "FAIL":
                print(color.red(f"   · {name} — {detail}"))
    elif n_warn:
        print(color.yellow(color.bold(f"▲ 배포 검증 통과(경고 있음) — {summary}")))
    else:
        print(color.green(color.bold(f"✔ 배포 검증 통과 — {summary}")))
    print()
    return 1 if n_fail else 0


def main() -> int:
    ap = argparse.ArgumentParser(description="HoopStat 실서버 배포 스모크 검증(읽기 전용)")
    ap.add_argument("--url", default=DEFAULT_URL, help=f"점검할 서버 주소 (기본 {DEFAULT_URL})")
    ap.add_argument("--expect-version", default=DEFAULT_VERSION, help="홈 HTML 에 있어야 하는 app.js/styles.css 캐시 버전. 빈 문자열이면 검사 안 함")
    ap.add_argument("--timeout", type=float, default=25.0, help="요청 1건 제한 시간(초)")
    ap.add_argument("--no-color", action="store_true", help="색상 없이 출력")
    args = ap.parse_args()
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    base = args.url.strip().rstrip("/")
    if not base.lower().startswith(("http://", "https://")):
        base = "https://" + base
    use_color = not args.no_color and not os.environ.get("NO_COLOR") and sys.stdout.isatty() and _enable_windows_ansi()
    return run(base, args.expect_version.strip(), args.timeout, _Color(use_color))


if __name__ == "__main__":
    sys.exit(main())
