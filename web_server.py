# -*- coding: utf-8 -*-
"""
HoopStat 프로덕션 웹 서버 (FastAPI + Antigravity 시안 풀기능 SPA + Google Cloud Run 배포용)
- 기존 hoopstat.db / db.py / video_pipeline.py 100% 직결
"""
from collections import deque
from datetime import datetime
import hashlib
import json as _json_mod
import os
import re
import shutil
import tempfile
import threading
import time
from typing import Literal, Optional

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import auto_schedule_sync
import auto_stats_sync
import db
import video_pipeline

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "web_static")
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads", "scoresheets")
os.makedirs(STATIC_DIR, exist_ok=True)
os.makedirs(UPLOAD_DIR, exist_ok=True)

db.init_db()

app = FastAPI(title="HoopStat Web", version="4.0.0")
app.add_middleware(GZipMiddleware, minimum_size=500)


# ==================== 데이터 보호 · 크롤링 방지 · 워터마크 ====================
_RL_LOCK = threading.Lock()
_RL_GENERAL: dict[str, deque] = {}
_RL_DETAIL: dict[str, deque] = {}
_BOT_UA_RE = re.compile(r"(python|scrapy|curl|wget|aiohttp|httpx|go-http-client|headless|playwright|selenium|puppeteer)", re.IGNORECASE)
_DETAIL_PATH_RE = re.compile(r"^/api/(players|games)/\d+")
_WATERMARK_SALT = os.environ.get("HOOPSTAT_WM_SALT", "HoopStat-KR-2026-DB93").strip()
_CANARY_PLAYER_IDS = {990001, 990002, 990003}
_CANARY_GAME_IDS = {990001, 990002}


def _client_ip(request: Request) -> str:
    xff = (request.headers.get("x-forwarded-for") or "").strip()
    if xff:
        return xff.split(",")[0].strip()
    return (request.client.host if request.client else "unknown") or "unknown"


def _make_fp(kind: str, obj_id: int) -> str:
    raw = f"{_WATERMARK_SALT}:{kind}:{obj_id}".encode("utf-8")
    return f"HS-{kind[:1].upper()}-{hashlib.sha256(raw).hexdigest()[:12]}"


def _log_security_event(event: str, request: Request, extra: dict | None = None):
    payload = {
        "security_event": event,
        "ts": datetime.now().isoformat(timespec="seconds"),
        "ip": _client_ip(request),
        "path": request.url.path,
        "ua": (request.headers.get("user-agent") or "")[:120],
        **(extra or {}),
    }
    print(f"[HOOPSTAT_SEC] {_json_mod.dumps(payload, ensure_ascii=False)}", flush=True)


@app.middleware("http")
async def _rate_limit_and_cdn_headers(request: Request, call_next):
    """IP별 슬라이딩 윈도우 호출 제한(대량 크롤링 차단) + 공개 GET API CDN 캐시 헤더 부여."""
    path = request.url.path
    if path.startswith("/api/") and not path.startswith("/api/admin"):
        ip = _client_ip(request)
        ua = request.headers.get("user-agent") or ""
        has_client_hdr = request.headers.get("x-hs-client") == "web-v4"
        is_bot_ua = bool(_BOT_UA_RE.search(ua)) or (not ua.strip())
        is_detail = bool(_DETAIL_PATH_RE.match(path))

        # 정상 브라우저(web-v4): 분당 일반 120 / 상세 40 | 자동화 UA·직접 호출: 분당 일반 20 / 상세 10
        max_gen = 120 if (has_client_hdr and not is_bot_ua) else 20
        max_det = 40 if (has_client_hdr and not is_bot_ua) else 10
        now = time.time()
        window = 60.0

        blocked = False
        with _RL_LOCK:
            if len(_RL_GENERAL) > 5000:
                _RL_GENERAL.clear()
                _RL_DETAIL.clear()
            gq = _RL_GENERAL.setdefault(ip, deque())
            while gq and now - gq[0] > window:
                gq.popleft()
            if len(gq) >= max_gen:
                blocked = True
            else:
                gq.append(now)
                if is_detail:
                    dq = _RL_DETAIL.setdefault(ip, deque())
                    while dq and now - dq[0] > window:
                        dq.popleft()
                    if len(dq) >= max_det:
                        blocked = True
                    else:
                        dq.append(now)

        if blocked:
            _log_security_event("RATE_LIMIT_429", request, {"is_detail": is_detail, "is_bot_ua": is_bot_ua})
            return JSONResponse(
                status_code=429,
                content={"detail": "요청이 너무 많습니다. 잠시 후 다시 시도해 주세요. (자동화 대량 수집은 약관상 금지되어 있습니다.)"},
                headers={"Retry-After": "60"},
            )

    response = await call_next(request)
    # 런칭 전 검색엔진 색인 완전 차단 헤더
    response.headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
    # 홈 진입 시 초경량 방문자 기록 (비동기 스레드, 응답 지연 0ms, IP 원문 미저장)
    if request.method == "GET" and response.status_code == 200 and path in ("/", "/api/overview"):
        _record_visitor_async(request, path)
    if request.method == "GET" and response.status_code == 200:
        if path == "/":
            response.headers["Cache-Control"] = "public, max-age=30, s-maxage=60, stale-while-revalidate=120"
        elif path.startswith("/api/") and not path.startswith("/api/admin"):
            response.headers["Cache-Control"] = "public, max-age=15, s-maxage=30, stale-while-revalidate=60"
            response.headers["X-HoopStat-License"] = "Protected-DB-Art93-No-Bulk-Scraping"
        elif path.startswith("/static/"):
            response.headers["Cache-Control"] = "public, max-age=3600, s-maxage=86400"
    return response


_VISITOR_TABLE_READY = False
_VISITOR_SEEN_LOCK = threading.Lock()
_VISITOR_SEEN_DAY: str = ""
_VISITOR_SEEN_SET: set[str] = set()


def _ensure_visitor_table(conn):
    global _VISITOR_TABLE_READY
    if _VISITOR_TABLE_READY:
        return
    is_pg = bool(os.environ.get("DATABASE_URL", "").strip())
    pk = "SERIAL PRIMARY KEY" if is_pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS visitor_hits (
            id {pk},
            visit_date TEXT NOT NULL,
            visitor_hash TEXT NOT NULL,
            device_type TEXT DEFAULT 'desktop',
            referrer TEXT DEFAULT '',
            path TEXT DEFAULT '/',
            hits INTEGER DEFAULT 1,
            last_seen TEXT NOT NULL,
            UNIQUE(visit_date, visitor_hash)
        )
        """
    )
    conn.commit()
    _VISITOR_TABLE_READY = True


def _record_visitor_async(request: Request, path: str):
    """방문자 IP는 원문 저장 없이 일별 해시(12자)로만 익명 집계한다."""
    try:
        ip = _client_ip(request)
        ua = (request.headers.get("user-agent") or "").lower()
        ref = (request.headers.get("referer") or "").strip()[:160]
        if any(k in ref for k in ("hoopstat.web.app", "run.app", "localhost")):
            ref = ""
        if any(k in ua for k in ("bot", "crawl", "spider", "slurp", "headless", "curl", "python")):
            dev = "bot"
        elif any(k in ua for k in ("mobile", "android", "iphone", "ipad")):
            dev = "mobile"
        else:
            dev = "desktop"
        today = datetime.now().strftime("%Y-%m-%d")
        now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        vhash = hashlib.sha256(f"{today}|{ip}|hs-visit".encode("utf-8")).hexdigest()[:12]

        # 같은 날 같은 방문자는 메모리에서 1차 필터링해 DB 쓰기 부하 최소화
        is_first_in_mem = False
        with _VISITOR_SEEN_LOCK:
            global _VISITOR_SEEN_DAY
            if _VISITOR_SEEN_DAY != today:
                _VISITOR_SEEN_DAY = today
                _VISITOR_SEEN_SET.clear()
            if vhash not in _VISITOR_SEEN_SET:
                _VISITOR_SEEN_SET.add(vhash)
                is_first_in_mem = True
        if not is_first_in_mem and path != "/":
            return

        def _bg_write():
            try:
                conn = db.get_connection()
                _ensure_visitor_table(conn)
                conn.execute(
                    """
                    INSERT INTO visitor_hits (visit_date, visitor_hash, device_type, referrer, path, hits, last_seen)
                    VALUES (?, ?, ?, ?, ?, 1, ?)
                    ON CONFLICT(visit_date, visitor_hash) DO UPDATE SET
                        hits = visitor_hits.hits + 1,
                        last_seen = excluded.last_seen,
                        referrer = CASE WHEN visitor_hits.referrer = '' THEN excluded.referrer ELSE visitor_hits.referrer END
                    """,
                    (today, vhash, dev, ref, path[:40], now_s),
                )
                conn.commit()
                conn.close()
            except Exception:
                pass

        threading.Thread(target=_bg_write, daemon=True).start()
    except Exception:
        pass


@app.get("/api/admin/visitors")
def api_admin_visitors(pin: str = ""):
    """관리자 전용 자체 방문자 통계 조회 API (개인정보 IP 미포함, 익명 해시 집계)."""
    if str(pin or "").strip() != ADMIN_PIN:
        raise HTTPException(status_code=403, detail="인증 실패")
    conn = db.get_connection()
    _ensure_visitor_table(conn)
    today = datetime.now().strftime("%Y-%m-%d")
    t_row = conn.execute(
        "SELECT COUNT(*) AS u, COALESCE(SUM(hits), 0) AS h FROM visitor_hits WHERE visit_date = ?",
        (today,),
    ).fetchone()
    all_row = conn.execute(
        "SELECT COUNT(*) AS u, COALESCE(SUM(hits), 0) AS h FROM visitor_hits"
    ).fetchone()
    daily = conn.execute(
        """
        SELECT visit_date,
               COUNT(*) AS unique_visitors,
               COALESCE(SUM(hits), 0) AS total_hits,
               SUM(CASE WHEN device_type='mobile' THEN 1 ELSE 0 END) AS mobile,
               SUM(CASE WHEN device_type='desktop' THEN 1 ELSE 0 END) AS desktop,
               SUM(CASE WHEN device_type='bot' THEN 1 ELSE 0 END) AS bot
        FROM visitor_hits
        GROUP BY visit_date
        ORDER BY visit_date DESC
        LIMIT 14
        """
    ).fetchall()
    recent = conn.execute(
        """
        SELECT visit_date, visitor_hash, device_type, referrer, hits, last_seen
        FROM visitor_hits
        ORDER BY last_seen DESC
        LIMIT 20
        """
    ).fetchall()
    conn.close()
    return {
        "today": today,
        "today_unique": int(t_row["u"] or 0),
        "today_hits": int(t_row["h"] or 0),
        "total_unique_days": int(all_row["u"] or 0),
        "total_hits": int(all_row["h"] or 0),
        "daily_14d": [dict(r) for r in daily],
        "recent": [dict(r) for r in recent],
    }


@app.post("/api/admin/schedules/sync")
def api_admin_schedules_sync(body: dict, mode: str = "full"):
    """GitHub Actions / Cloud Scheduler 무인 크론이 호출하는 경기일정 자동 동기화 API."""
    pin = str((body or {}).get("pin") or "").strip()
    if pin != ADMIN_PIN:
        raise HTTPException(status_code=403, detail="인증 실패")
    safe_mode = "upcoming" if mode == "upcoming" else "full"
    res = auto_schedule_sync.sync_all(mode=safe_mode)
    _cache_clear()
    return {"ok": True, **res}


@app.post("/api/admin/stats/sync")
def api_admin_stats_sync(body: dict, max_pages: int = 2):
    """GitHub Actions 매일 새벽 04:30 무인 크론이 호출하는 종료 경기 공식 스탯 자동 증분 수집 API."""
    pin = str((body or {}).get("pin") or "").strip()
    if pin != ADMIN_PIN:
        raise HTTPException(status_code=403, detail="인증 실패")
    safe_pages = max(1, min(int(max_pages or 2), 5))
    res = auto_stats_sync.sync_recent_stats(max_pages=safe_pages)
    _cache_clear()
    return {"ok": True, **res}


@app.get("/robots.txt", response_class=PlainTextResponse)
def robots_txt():
    """런칭 전 검색엔진 및 자동화 봇 전체 차단."""
    return (
        "User-agent: *\n"
        "Disallow: /\n"
        "# Pre-launch mode: search engine indexing is temporarily disabled.\n"
        "# HoopStat DB is protected under Korean Copyright Act Art. 93 and UCPA.\n"
    )


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

ADMIN_PIN = os.environ.get("HOOPSTAT_ADMIN_PIN", "2026").strip()

# 고속 인메모리 TTL 캐시 (53만 건 집계 응답을 4,000ms -> <5ms로 단축, 쓰기 시 자동 무효화)
_API_CACHE: dict = {}
_CACHE_TTL_SEC = 1800.0
_CACHE_LOCK = threading.Lock()


def _cache_get(key):
    with _CACHE_LOCK:
        item = _API_CACHE.get(key)
        if item and (time.time() - item[0]) < _CACHE_TTL_SEC:
            return item[1]
    return None


def _cache_set(key, val):
    with _CACHE_LOCK:
        if len(_API_CACHE) > 400:
            _API_CACHE.clear()
        _API_CACHE[key] = (time.time(), val)
    return val


def _cache_clear():
    with _CACHE_LOCK:
        _API_CACHE.clear()


def _get_all_games_base() -> list[dict]:
    cached = _cache_get("__base_games__")
    if cached is not None:
        return cached
    rows = [g for g in db.get_filtered_games() if not _is_summary_placeholder(g)]
    return _cache_set("__base_games__", rows)


_NOISE_TOUR_NAMES = {"유소년·지역 농구대회", "2026 지역·민간 유소년 농구대회", ""}
_NOISE_TOUR_RE = re.compile(r"(D리그|D-리그|G리그|NBA|배구|축구|야구|풋살|K리그|V리그|\bvs\b|공식 시즌기록)", re.I)


def _get_all_tournaments_base() -> list[dict]:
    cached = _cache_get("__base_tournaments__")
    if cached is not None:
        return cached
    raw = db.get_tournaments_summary()
    rows = [
        t for t in raw
        if (t.get("tournament") or "").strip() not in _NOISE_TOUR_NAMES
        and not _NOISE_TOUR_RE.search(t.get("tournament") or "")
        and int(t.get("game_count") or 0) >= 3
        and int(t.get("team_count") or 0) >= 2
    ]
    return _cache_set("__base_tournaments__", rows)


def _get_player_stats_map_base() -> dict[int, dict]:
    cached = _cache_get("__base_player_map__")
    if cached is not None:
        return cached
    import json as _json
    conn = db.get_connection()
    try:
        rows = conn.execute("SELECT player_id, payload_json FROM player_summary_cache WHERE period = 'all'").fetchall()
    except Exception:
        rows = []
    finally:
        conn.close()
    if rows:
        pmap = {int(r["player_id"]): _json.loads(r["payload_json"]) for r in rows}
    else:
        all_p = db.get_player_stats_summary(include_unknown=True)
        pmap = {int(p["player_id"]): p for p in all_p}
    return _cache_set("__base_player_map__", pmap)


def _fetch_player_summary_live(player_id: int) -> Optional[dict]:
    """player_summary_cache에 아직 반영되지 않은 신규 분석 선수 1명의 누적 스탯을 DB에서 실시간 계산한다."""
    conn = db.get_connection()
    try:
        prow = conn.execute(
            """
            SELECT p.id, p.team_name, p.jersey_no, p.real_name, p.is_name_public,
                   COALESCE(t.category, '') AS team_cat,
                   COALESCE(t.region_sido, '') AS sido,
                   COALESCE(t.region_sigungu, '') AS sigungu
            FROM players p
            LEFT JOIN teams t ON t.team_name = p.team_name
            WHERE p.id = ?
            """,
            (player_id,),
        ).fetchone()
        if not prow:
            return None
        evs = conn.execute(
            """
            SELECT e.game_id, e.event_type, e.points, e.timestamp_sec, g.category
            FROM events e
            JOIN games g ON g.id = e.game_id
            WHERE e.player_id = ?
            """,
            (player_id,),
        ).fetchall()
    finally:
        conn.close()

    gids = set()
    fg2 = fg2_m = fg3 = fg3_m = ft = ft_m = 0
    reb = oreb = dreb = ast = stl = blk = tov = pf = fd = total_pts = 0
    has_vid = False
    game_cat = ""
    for e in evs:
        gids.add(e["game_id"])
        if not game_cat and e["category"]:
            game_cat = e["category"]
        if int(e["timestamp_sec"] or 0) > 0:
            has_vid = True
        et = str(e["event_type"] or "")
        pts = int(e["points"] or 0)
        total_pts += pts
        if et in ("2점", "2점성공", "1점"):
            fg2 += 1
        elif et in ("2점실패", "1점실패"):
            fg2_m += 1
        elif et in ("3점", "3점성공"):
            fg3 += 1
        elif et == "3점실패":
            fg3_m += 1
        elif et in ("자유투", "자유투성공"):
            ft += 1
        elif et == "자유투실패":
            ft_m += 1
        elif et == "공격리바운드":
            reb += 1
            oreb += 1
        elif et == "수비리바운드":
            reb += 1
            dreb += 1
        elif et == "리바운드":
            reb += 1
            dreb += 1
        elif et == "어시스트":
            ast += 1
        elif et == "스틸":
            stl += 1
        elif et == "블록":
            blk += 1
        elif et == "턴오버":
            tov += 1
        elif et == "파울":
            pf += 1
        elif et == "파울유도":
            fd += 1

    gp = max(len(gids), 1)
    fg_made = fg2 + fg3
    fg_att = fg_made + fg2_m + fg3_m
    fg3_att = fg3 + fg3_m
    ft_att = ft + ft_m
    fg_pct = round(fg_made / fg_att * 100, 1) if fg_att else 0.0
    fg3_pct = round(fg3 / fg3_att * 100, 1) if fg3_att else 0.0
    ft_pct = round(ft / ft_att * 100, 1) if ft_att else 0.0
    eff = total_pts + reb + ast + stl + blk - (fg_att - fg_made) - (ft_att - ft) - tov
    rname = str(prow["real_name"] or "").strip()
    is_pub = int(prow["is_name_public"] or 0)
    name_disp = rname if (rname and is_pub) else "미등록"
    region_full = f"{prow['sido']} {prow['sigungu']}".strip() or "전국"
    return _attach_pro_badge({
        "player_id": int(prow["id"]),
        "team_name": prow["team_name"],
        "jersey_no": str(prow["jersey_no"] or ""),
        "real_name": rname,
        "name_display": name_disp,
        "category": prow["team_cat"] or game_cat or "유소년 U12",
        "region_full": region_full,
        "games_played": len(gids),
        "total_pts": total_pts,
        "ppg": round(total_pts / gp, 1),
        "fg_made": fg_made,
        "fg_att": fg_att,
        "fg2": fg2,
        "fg2_att": fg2 + fg2_m,
        "fg3": fg3,
        "fg3_att": fg3_att,
        "ft": ft,
        "ft_att": ft_att,
        "fg_str": f"{fg_made}/{fg_att} ({fg_pct}%)" if fg_att else f"{fg_made}성공",
        "fg3_str": f"{fg3}/{fg3_att} ({fg3_pct}%)" if fg3_att else f"{fg3}성공",
        "ft_str": f"{ft}/{ft_att} ({ft_pct}%)" if ft_att else f"{ft}성공",
        "reb": reb,
        "oreb": oreb,
        "dreb": dreb,
        "ast": ast,
        "stl": stl,
        "blk": blk,
        "tov": tov,
        "pf": pf,
        "fd": fd,
        "eff": eff,
        "eff_pg": round(eff / gp, 1),
        "has_video_stats": has_vid,
    })


@app.on_event("startup")
def _warm_cache_on_startup():
    """서버 기동 직후 및 12분마다 백그라운드에서 핵심 캐시를 미리 갱신해 사용자 요청 시 0ms 캐시 히트를 유지한다."""
    def _refresh_once():
        _get_all_games_base()
        _get_all_tournaments_base()
        try:
            api_overview()
        except Exception:
            pass
        _get_player_stats_map_base()
        api_overview()
        api_games()
        api_player_rankings()
        api_team_rankings()
        api_pro_players()

    def _bg():
        while True:
            try:
                _refresh_once()
            except Exception:
                pass
            time.sleep(720)
            # 12분마다 백그라운드 갱신 전에 만료 임박 키만 조용히 재계산
            try:
                with _CACHE_LOCK:
                    for k in ("__base_games__", "__base_tournaments__", "overview"):
                        _API_CACHE.pop(k, None)
            except Exception:
                pass

    threading.Thread(target=_bg, daemon=True).start()


# 프로(KBL/WKBL) 진출 선배 라벨 매핑 (동명이인 방지를 위해 (이름, 출신팀) 정확 매칭 우선)
PRO_ALUMNI = {
    "에디 다니엘": "KBL · 서울 SK",
    "에디다니엘": "KBL · 서울 SK",
}
PRO_ALUMNI_EXACT = {
    ("에디 다니엘", "용산고"): "KBL · 서울 SK",
    ("에디다니엘", "용산고"): "KBL · 서울 SK",
    ("김건하", "무룡고"): "KBL · 울산 현대모비스",
    ("양우혁", "삼일고"): "KBL · 대구 한국가스공사",
    ("이주영", "연세대"): "KBL · 서울 삼성",
    ("이동근", "고려대"): "KBL · 부산 KCC",
    ("이채형", "연세대"): "KBL · 창원 LG",
    ("이민지", "숙명여고"): "WKBL · 아산 우리은행",
    ("송윤하", "숙명여고"): "WKBL · 청주 KB스타즈",
}


def _get_pro_badge(name: str, team_name: str = "") -> str:
    n = (name or "").strip()
    t = (team_name or "").strip()
    if (n, t) in PRO_ALUMNI_EXACT:
        return "PRO · " + PRO_ALUMNI_EXACT[(n, t)]
    if n in PRO_ALUMNI:
        return "PRO · " + PRO_ALUMNI[n]
    return ""


def _attach_pro_badge(p: dict) -> dict:
    name = (p.get("real_name") or p.get("name_display") or "").strip()
    team = (p.get("team_name") or "").strip()
    p["pro_badge"] = _get_pro_badge(name, team)
    return p


@app.get("/api/pro-players")
def api_pro_players():
    """프로(KBL·WKBL) 진출 선배 선수 목록과 학창 시절 실전 스탯을 반환한다."""
    cached = _cache_get("pro_players")
    if cached is not None:
        return cached
    pmap = _get_player_stats_map_base()
    pros = []
    for p in pmap.values():
        badge = _get_pro_badge(p.get("real_name") or p.get("name_display") or "", p.get("team_name") or "")
        if not badge:
            continue
        item = dict(p)
        item["pro_badge"] = badge
        item["league"] = "WKBL" if "WKBL" in badge else "KBL"
        pros.append(item)
    pros.sort(key=lambda x: (-int(x.get("games_played") or 0), -float(x.get("avg_points") or 0)))
    return _cache_set("pro_players", {"players": pros})


def _check_admin(pin: str):
    if (pin or "").strip() != ADMIN_PIN:
        raise HTTPException(status_code=403, detail="관리자 PIN이 일치하지 않습니다.")


@app.get("/", response_class=HTMLResponse)
def serve_home():
    index_path = os.path.join(STATIC_DIR, "index.html")
    if not os.path.exists(index_path):
        return HTMLResponse("<h3>HoopStat web_static/index.html 준비 중...</h3>")
    with open(index_path, encoding="utf-8") as f:
        return HTMLResponse(f.read())


def _is_summary_placeholder(g: dict) -> bool:
    ta = str(g.get("team_a") or "")
    tb = str(g.get("team_b") or "")
    return ("공식기록" in ta) or ("공식집계" in tb) or (ta == "KBA 3x3 공식등록") or (tb == "KBA 생활체육")


@app.get("/api/overview")
def api_overview():
    cached = _cache_get("overview")
    if cached is not None:
        return cached
    import json as _json
    tours = [t for t in _get_all_tournaments_base() if "공식 시즌기록" not in t["tournament"] and "공식 랭킹" not in t["tournament"] and "공식 리그" not in t["tournament"]]
    games = _get_all_games_base()
    # 사전 집계 테이블에서 규정경기수(5경기 이상) 충족 & #미상 제외 상위 20명 초고속 조회
    conn = db.get_connection()
    try:
        top_rows = conn.execute(
            """
            SELECT payload_json FROM player_summary_cache
            WHERE period = '2026' AND games_played >= 5
            ORDER BY ppg DESC, games_played DESC
            LIMIT 40
            """
        ).fetchall()
        players_cnt = conn.execute("SELECT COUNT(*) FROM players WHERE jersey_no NOT IN ('미상','벤치','팀')").fetchone()[0]
        # 최근 영상 분석이 완료된 경기 TOP 12 (인덱스 기반 최근 8,000건 서브쿼리 -> ~15ms 초고속)
        recent_rows = conn.execute(
            """
            WITH recent_ai AS (
                SELECT id, game_id, player_id, event_type
                FROM events
                WHERE source = 'HoopStat AI 영상분석'
                ORDER BY id DESC
                LIMIT 8000
            )
            SELECT e.game_id, COUNT(e.id) AS ev_cnt, MAX(e.id) AS max_eid
            FROM recent_ai e
            JOIN players p ON p.id = e.player_id
            WHERE p.jersey_no IS NOT NULL
              AND p.jersey_no NOT IN ('미상', '벤치', '팀', '?', '')
            GROUP BY e.game_id
            HAVING COUNT(DISTINCT e.player_id) >= 3
               AND COUNT(DISTINCT e.event_type) >= 4
               AND COUNT(e.id) >= 12
            ORDER BY max_eid DESC
            LIMIT 12
            """
        ).fetchall()
    except Exception:
        top_rows = []
        players_cnt = 0
        recent_rows = []
    finally:
        conn.close()
    if top_rows:
        players_2026 = [
            _attach_pro_badge(_json.loads(r["payload_json"]))
            for r in top_rows
        ]
        players_2026 = [
            p for p in players_2026
            if not p.get("pro_badge")
            and p.get("jersey_no") not in ("미상", "벤치", "팀")
            and int(p.get("games_played") or 0) >= 5
        ]
    else:
        players_2026 = [
            _attach_pro_badge(p)
            for p in db.get_player_stats_summary(include_unknown=False, sort_by="득점순", rank_mode="평균", season_filter="2026", min_games=5)[:20]
        ]
        players_2026 = [p for p in players_2026 if not p.get("pro_badge")]
    teams = db.get_all_teams()
    seasons = db.get_available_seasons()
    _STANDARD_SIDOS = [
        "서울특별시", "경기도", "인천광역시",
        "부산광역시", "대구광역시", "대전광역시", "광주광역시", "울산광역시", "세종특별자치시",
        "강원도", "충청북도", "충청남도", "전라북도", "전라남도", "경상북도", "경상남도", "제주특별자치도",
    ]
    sidos = list(_STANDARD_SIDOS)
    cats = db.sort_categories({g["category"] for g in games} | {t["category"] for t in teams if t.get("category")})
    events_cnt = sum(t["event_count"] for t in tours)

    games_by_id = {g["id"]: g for g in games}
    recent_analyzed = []
    for r in recent_rows:
        gid = r["game_id"] if isinstance(r, dict) else r[0]
        ev_cnt = r["ev_cnt"] if isinstance(r, dict) else r[1]
        g = games_by_id.get(gid)
        if g:
            recent_analyzed.append({
                "id": g["id"],
                "game_date": g.get("game_date", ""),
                "category": g.get("category", ""),
                "tournament": g.get("tournament", ""),
                "team_a": g.get("team_a", ""),
                "team_b": g.get("team_b", ""),
                "score_a": g.get("score_a", 0),
                "score_b": g.get("score_b", 0),
                "event_count": int(ev_cnt or 0),
            })

    return _cache_set("overview", {
        "kpi": {
            "tournaments": len(tours),
            "games": len(games),
            "players": players_cnt,
            "events": events_cnt,
            "teams": len(teams),
        },
        "ticker": games[:8],
        "recent_analyzed": recent_analyzed,
        "top_scorers": players_2026[:8],
        "filters": {
            "sidos": sidos,
            "categories": cats,
            "seasons": seasons,
        },
    })


@app.get("/api/games")
def api_games(
    sido: str = "전체",
    category: str = "전체",
    query: str = "",
    date: Optional[str] = None,
    format: str = "전체",
    year: str = "전체",
    limit: int = 8,
    offset: int = 0,
    tour_limit: int = 6,
    tour_offset: int = 0,
):
    limit = max(1, min(50, int(limit or 8)))
    offset = max(0, min(500, int(offset or 0)))
    tour_limit = max(1, min(50, int(tour_limit or 6)))
    tour_offset = max(0, min(300, int(tour_offset or 0)))
    ckey = ("games", sido, category, query.strip(), date or "", format, year, limit, offset, tour_limit, tour_offset)
    cached = _cache_get(ckey)
    if cached is not None:
        return cached
    # 메모리 캐시된 전체 경기에서 즉시 필터링 (2,200ms -> <3ms)
    all_filtered = _get_all_games_base()
    if sido and sido != "전체":
        all_filtered = [g for g in all_filtered if g.get("host_region") == sido or g.get("region_sido") == sido]
    if category and category != "전체":
        all_filtered = [g for g in all_filtered if g.get("category") == category]
    q_low = (query or "").strip().lower()
    if q_low:
        all_filtered = [
            g for g in all_filtered
            if q_low in (g.get("tournament") or "").lower()
            or q_low in (g.get("team_a") or "").lower()
            or q_low in (g.get("team_b") or "").lower()
        ]
    if year and year != "전체":
        all_filtered = [g for g in all_filtered if str(g.get("game_date", "")).startswith(year)]
    if format == "3x3":
        all_filtered = [g for g in all_filtered if g["category"] == "3x3"]
    elif format == "5x5":
        all_filtered = [g for g in all_filtered if g["category"] != "3x3"]
    games = [g for g in all_filtered if g["game_date"] == date] if date else all_filtered
    date_counts = {}
    date_tours = {}
    for g in all_filtered:
        d = g["game_date"]
        date_counts[d] = date_counts.get(d, 0) + 1
        tmap = date_tours.setdefault(d, {})
        tn = g["tournament"]
        if tn not in tmap:
            # 달력 칸에 깔끔하게 들어가는 짧은 대회명
            short = re.sub(r"^(202[4-6]\s*|제\d+회\s*|하나은행\s*|자연치유도시제천\s*|하늘내린인제\s*)", "", tn).strip()
            tmap[tn] = {"tournament": tn, "short": short[:12], "count": 0, "category": g["category"]}
        tmap[tn]["count"] += 1
    dates_sorted = sorted(date_counts.items(), key=lambda x: x[0], reverse=True)
    date_tours_out = {
        d: sorted(tmap.values(), key=lambda x: -x["count"])[:3]
        for d, tmap in date_tours.items()
    }
    tournaments = [dict(t) for t in _get_all_tournaments_base()]
    matched_t = {g["tournament"] for g in all_filtered}
    if sido != "전체" or category != "전체" or query.strip() or format != "전체" or year != "전체":
        tournaments = [t for t in tournaments if t["tournament"] in matched_t]
    for t in tournaments:
        t["categories"] = db.sort_categories(t["categories"])

    today_str = datetime.now().strftime("%Y-%m-%d")
    upcoming = [
        {"date": g["game_date"], "tournament": g["tournament"], "team_a": g["team_a"], "team_b": g["team_b"], "category": g["category"], "id": g["id"]}
        for g in all_filtered if g["game_date"] >= today_str
    ][:8]
    # 자동 수집된 공식 예정 일정 우선 노출 (DB에 없으면 기본 공식 일정 폴백)
    try:
        upcoming_schedule = auto_schedule_sync.get_upcoming_schedules_for_api(limit=6)
    except Exception:
        upcoming_schedule = []
    if not upcoming_schedule:
        upcoming_schedule = [
            {"date": "2026-12-19 ~ 12-20", "tournament": "2026 KBA 디비전리그 전국 왕중왕전", "category": "동호회", "status": "예정"},
            {"date": "2027-01-23 ~ 01-31", "tournament": "2027 춘계 한국초등학교농구연맹전", "category": "초등부", "status": "접수예정"},
        ]

    page_games = games[offset : offset + limit]
    page_tours = tournaments[tour_offset : tour_offset + tour_limit]
    # 달력 전송량 경량화: 최근 90개 경기일만 date_tournaments 포함 (3년치 전체 300KB 전송 제거!)
    recent_dates_set = {d for d, _ in dates_sorted[:90]}
    compact_date_tours = {d: v for d, v in date_tours_out.items() if d in recent_dates_set}
    return _cache_set(ckey, {
        "total_filtered": len(all_filtered),
        "total_matching_date": len(games),
        "total_tournaments": len(tournaments),
        "offset": offset,
        "limit": limit,
        "has_more": (offset + limit) < len(games),
        "has_more_tournaments": (tour_offset + tour_limit) < len(tournaments),
        "games": page_games,
        "dates": [{"date": d, "count": c} for d, c in dates_sorted[:90]] if offset == 0 else [],
        "date_tournaments": compact_date_tours if offset == 0 else {},
        "tournaments": page_tours if offset == 0 else [],
        "upcoming": upcoming if offset == 0 else [],
        "upcoming_schedule": upcoming_schedule if offset == 0 else [],
    })


@app.get("/api/tournaments/bracket")
def api_tournament_bracket(tournament: str, category: str = "전체"):
    """특정 대회의 종별·일자별 대진표 매치업을 반환한다."""
    all_g = [
        g for g in db.get_filtered_games(query=tournament, category_filter=category)
        if not _is_summary_placeholder(g) and g["tournament"] == tournament
    ]
    by_key = {}
    for g in all_g:
        key = (g["game_date"], g.get("category") or "기타")
        by_key.setdefault(key, []).append(g)
    rounds = []
    sorted_keys = sorted(by_key.keys(), key=lambda x: (x[0], x[1]), reverse=True)
    for idx, (d, cat) in enumerate(sorted_keys):
        glist = by_key[(d, cat)]
        if len(glist) <= 2 and idx == 0:
            rlabel = f"[{cat}] 결승 / 최종 라운드"
        elif len(glist) <= 4 and idx == 0:
            rlabel = f"[{cat}] 결선 / 4강 라운드"
        else:
            rlabel = f"[{cat}] {d} 매치업"
        rounds.append({"date": d, "category": cat, "label": rlabel, "games": glist})
    return {"tournament": tournament, "category": category, "total_games": len(all_g), "rounds": rounds}


@app.get("/api/games/{game_id}")
def api_game_detail(game_id: int, request: Request, sort_by: str = "득점순", include_unknown: bool = False):
    if game_id in _CANARY_GAME_IDS:
        _log_security_event("HONEYPOT_GAME_HIT", request, {"game_id": game_id})
        return {
            "game": {
                "id": game_id,
                "tournament": "2026 포천 아카이브 시범리그",
                "game_date": "2026-02-29",
                "category": "유소년 U12",
                "team_a": "한빛농구클럽",
                "team_b": "청솔스포츠",
                "score_a": 42,
                "score_b": 39,
                "youtube_url": "",
                "has_scoresheet_file": False,
            },
            "team_a_players": [],
            "team_b_players": [],
            "videos": [],
            "_meta": {"source": "HoopStat", "fp": f"HS-CNRY-G-{game_id}", "notice": "Protected-DB-Art93"},
        }
    game_info, all_players = db.get_game_player_stats(game_id, include_unknown=True, sort_by=sort_by)
    if not game_info:
        raise HTTPException(status_code=404, detail="경기를 찾을 수 없습니다.")
    score_a = sum(p["total_pts"] for p in all_players if p["team_name"] == game_info["team_a"])
    score_b = sum(p["total_pts"] for p in all_players if p["team_name"] == game_info["team_b"])
    if game_info.get("score_a_official") is not None and game_info.get("score_b_official") is not None:
        if score_a == 0 and score_b == 0:
            score_a, score_b = int(game_info["score_a_official"]), int(game_info["score_b_official"])
    players = all_players if include_unknown else [p for p in all_players if p["jersey_no"] not in ("미상", "벤치")]
    videos = db.get_game_videos(game_id, primary_only=False)
    has_scoresheet = bool((game_info.get("scoresheet_path") or "").strip() and os.path.exists(game_info["scoresheet_path"]))
    return {
        "game": {
            **game_info,
            "score_a": score_a,
            "score_b": score_b,
            "has_scoresheet_file": has_scoresheet,
        },
        "team_a_players": [p for p in players if p["team_name"] == game_info["team_a"]],
        "team_b_players": [p for p in players if p["team_name"] == game_info["team_b"]],
        "videos": videos,
        "_meta": {
            "source": "HoopStat",
            "notice": "Protected under Korean Copyright Act Art. 93 & UCPA. Automated scraping prohibited.",
            "fp": _make_fp("game", game_id),
        },
    }


@app.get("/api/games/{game_id}/scoresheet/file")
def api_game_scoresheet_file(game_id: int):
    conn = db.get_connection()
    row = conn.execute("SELECT scoresheet_path FROM games WHERE id = ?", (game_id,)).fetchone()
    conn.close()
    if not row or not row["scoresheet_path"] or not os.path.exists(row["scoresheet_path"]):
        raise HTTPException(status_code=404, detail="첨부된 기록지 파일이 없습니다.")
    return FileResponse(row["scoresheet_path"], filename=os.path.basename(row["scoresheet_path"]))


@app.get("/api/players/{player_id}")
def api_player_detail(player_id: int, request: Request, game_id: Optional[int] = None):
    if player_id in _CANARY_PLAYER_IDS:
        _log_security_event("HONEYPOT_PLAYER_HIT", request, {"player_id": player_id})
        return {
            "player": {
                "player_id": player_id,
                "team_name": "한빛농구클럽",
                "jersey_no": "99",
                "real_name": "서진호",
                "name_display": "서진호",
                "category": "유소년 U12",
                "region_full": "경기도 포천시",
                "games_played": 1,
                "total_pts": 11,
                "ppg": 11.0,
                "reb": 4,
                "ast": 2,
                "eff": 13.0,
                "fg_str": "4/9 (44.4%)",
                "fg3_str": "1/3 (33.3%)",
            },
            "events": [],
            "all_events_for_shot": [],
            "game_log": [],
            "season_history": [],
            "official_records": [],
            "angle_videos": [],
            "_meta": {"source": "HoopStat", "fp": f"HS-CNRY-P-{player_id}", "notice": "Protected-DB-Art93"},
        }
    pmap = _get_player_stats_map_base()
    base_p = pmap.get(player_id)
    if not base_p:
        # player_summary_cache 갱신 전 신규 분석 선수도 즉시 열리도록 실시간 DB 단건 조회 폴백
        base_p = _fetch_player_summary_live(player_id)
        if base_p:
            pmap[player_id] = base_p
    if not base_p:
        raise HTTPException(status_code=404, detail="선수를 찾을 수 없습니다.")
    player = dict(base_p)
    events = db.get_player_events(player_id)
    if game_id is not None:
        filtered_events = [e for e in events if e["game_id"] == game_id]
    else:
        filtered_events = events
    fb_map = db.get_feedbacks_for_events([e["id"] for e in filtered_events])

    # 멀티앵글 자동 선택 정보 첨부
    enriched_events = []
    game_vids_cache = {}
    for ev in filtered_events:
        gid = ev["game_id"]
        if gid not in game_vids_cache:
            game_vids_cache[gid] = db.get_game_videos(gid, primary_only=True)
        picked = db.pick_best_video_for_event(gid, ev["team_name"], ev.get("memo", ""), ev["youtube_id"], ev["timestamp_sec"])
        enriched_events.append({
            **ev,
            "best_youtube_id": picked["youtube_id"],
            "best_timestamp_sec": picked["timestamp_sec"],
            "best_camera_angle": picked["camera_angle"],
            "best_angle_reason": picked["reason"],
            "feedbacks": fb_map.get(ev["id"], []),
        })

    game_log = db.get_player_game_log(player_id)
    player["affiliations"] = [
        label for label in db.get_player_affiliations(player_id)
        if label["status"] in ("active", "former")
    ]
    # KBL 유스 공식 프로필(출생연도·신장·포지션·시즌별 출전 성장 이력) 보강 조회 (14세 미만 보호: 연도만 노출)
    kbl_appearances = []
    try:
        conn_p = db.get_connection()
        prow = conn_p.execute(
            "SELECT birth_year, height_cm, position_name, profile_source, kbl_player_no FROM players WHERE id = ?",
            (player_id,),
        ).fetchone()
        if prow:
            player["birth_year"] = prow["birth_year"] or player.get("birth_year")
            player["height_cm"] = prow["height_cm"]
            player["position_name"] = prow["position_name"] or ""
            player["profile_source"] = prow["profile_source"] or ""
            player["kbl_player_no"] = prow["kbl_player_no"]
            if prow["kbl_player_no"]:
                krow = conn_p.execute(
                    "SELECT appearances_json, club_name, school FROM kbl_youth_profiles WHERE kbl_player_no = ?",
                    (prow["kbl_player_no"],),
                ).fetchone()
                if krow and krow["appearances_json"]:
                    import json as _kjson
                    raw_apps = _kjson.loads(krow["appearances_json"])
                    if isinstance(raw_apps, list):
                        kbl_appearances = sorted(
                            raw_apps,
                            key=lambda x: (-int(x.get("season_year") or 0), str(x.get("tournament") or "")),
                        )
        conn_p.close()
    except Exception:
        pass
    player["play_up_games"] = db.get_play_up_games(game_log)
    season_hist = db.get_player_season_history(player_id)

    # 동명이인 오매칭 방지 (공개 실명 + 팀명 일치)
    norm_team = "".join(str(player.get("team_name", "")).split())
    official = (
        [
            o for o in db.get_official_records(player_name=player["name_display"])
            if "".join(str(o.get("team_name", "")).split()) == norm_team
        ]
        if player.get("is_name_public") and player["name_display"] not in ("미등록", "-")
        else []
    )
    active_gid = game_id or (filtered_events[0]["game_id"] if filtered_events else None)
    angle_videos = db.get_game_videos(active_gid, primary_only=True) if active_gid else []

    # 반코트 샷 차트용 위치 확인 여부 플래그 (영상 분석 완료 슛만 true, 기록지 선반영은 false)
    shot_events = []
    for ev in events:
        src = str(ev.get("source") or "")
        memo = str(ev.get("memo") or "")
        has_loc = bool(
            (ev.get("timestamp_sec") or 0) > 0
            and ("기록지" not in src)
            and ("선반영" not in memo)
            and ("기록지 선반영" not in memo)
        )
        shot_events.append({**ev, "has_location": has_loc})

    return {
        "player": _attach_pro_badge(player),
        "events": enriched_events,
        "all_events_for_shot": shot_events,
        "game_log": game_log,
        "season_history": season_hist,
        "kbl_appearances": kbl_appearances,
        "official_records": official,
        "angle_videos": angle_videos,
        "_meta": {
            "source": "HoopStat",
            "notice": "Protected under Korean Copyright Act Art. 93 & UCPA. Automated scraping prohibited.",
            "fp": _make_fp("player", player_id),
        },
    }


class MergeRequestBody(BaseModel):
    primary_player_id: int
    secondary_player_id: int
    action_type: Literal["merge", "transfer"] = "merge"
    requester_note: str = ""


def _player_operation(operation, *args):
    try:
        return operation(*args)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except db.PlayerMergeConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/players/{player_id}/similar")
def api_similar_players(player_id: int, limit: int = Query(12, ge=1, le=100)):
    return {"candidates": _player_operation(db.find_similar_players, player_id, limit)}


@app.post("/api/players/merge-request", status_code=201)
def api_create_merge_request(body: MergeRequestBody):
    request_id = _player_operation(
        db.create_merge_request, body.primary_player_id, body.secondary_player_id,
        body.action_type, body.requester_note,
    )
    return {"ok": True, "request_id": request_id, "status": "대기"}


@app.get("/api/qa/showcase-players")
def api_qa_showcase_players():
    """검수용 샘플 데이터: 종별 영상 타임라인 + 반코트 샷차트가 완비된 상위 선수 2명씩 반환한다."""
    cached = _cache_get("__qa_showcase__")
    if cached is not None:
        return cached
    conn = db.get_connection()
    try:
        rows = conn.execute(
            """
            SELECT
                e.player_id,
                p.team_name,
                p.jersey_no,
                COALESCE(p.real_name, '') AS real_name,
                p.is_name_public,
                COALESCE(NULLIF(p.home_category,''), MAX(g.category)) AS category,
                COUNT(DISTINCT e.game_id) AS games_cnt,
                SUM(CASE WHEN e.timestamp_sec > 0 AND COALESCE(g.youtube_id,'') != '' THEN 1 ELSE 0 END) AS vid_ev_cnt,
                SUM(CASE WHEN e.timestamp_sec > 0 AND COALESCE(g.youtube_id,'') != ''
                          AND e.event_type IN ('2점','2점실패','3점','3점실패')
                          AND COALESCE(e.memo,'') NOT LIKE '%선반영%'
                          AND COALESCE(e.source,'') NOT LIKE '%기록지%' THEN 1 ELSE 0 END) AS shot_loc_cnt,
                COALESCE(SUM(e.points), 0) AS total_pts
            FROM events e
            JOIN players p ON e.player_id = p.id
            JOIN games g ON e.game_id = g.id
            WHERE p.jersey_no NOT IN ('미상', '벤치', '팀')
              AND e.timestamp_sec > 0
              AND COALESCE(g.youtube_id, '') != ''
            GROUP BY e.player_id, p.team_name, p.jersey_no, p.real_name, p.is_name_public, p.home_category
            HAVING SUM(CASE WHEN e.timestamp_sec > 0 AND e.event_type IN ('2점','2점실패','3점','3점실패')
                             AND COALESCE(e.memo,'') NOT LIKE '%선반영%'
                             AND COALESCE(e.source,'') NOT LIKE '%기록지%' THEN 1 ELSE 0 END) >= 3
            """
        ).fetchall()
    finally:
        conn.close()

    by_cat: dict[str, list[dict]] = {}
    for r in rows:
        d = dict(r)
        rn = (d.get("real_name") or "").strip()
        has_real = bool(d.get("is_name_public") and rn and "#" not in rn)
        d["name_display"] = rn if has_real else "미등록"
        d["has_real_name"] = 1 if has_real else 0
        d["is_sample"] = True
        cat = d.get("category") or "기타"
        by_cat.setdefault(cat, []).append(d)

    groups = []
    for cat in db.sort_categories(by_cat.keys()):
        cands = sorted(
            by_cat[cat],
            key=lambda x: (-x["has_real_name"], -int(x["shot_loc_cnt"] or 0), -int(x["vid_ev_cnt"] or 0), -int(x["total_pts"] or 0)),
        )[:2]
        groups.append({"category": cat, "players": cands})

    return _cache_set("__qa_showcase__", {"groups": groups, "total_players": sum(len(g["players"]) for g in groups)})


@app.get("/api/rankings/players")
def api_player_rankings(
    rank_mode: str = "평균",
    sort_by: str = "득점순",
    category: str = "전체",
    sido: str = "전체",
    min_games: int = 1,
    season: str = "전체",
    period: str = "2026",
    query: str = "",
    limit: int = 30,
    offset: int = 0,
):
    limit = max(1, min(50, int(limit or 30)))
    offset = max(0, min(500, int(offset or 0)))
    ckey = ("r_players", rank_mode, sort_by, category, sido, min_games, season, period, query.strip(), limit, offset)
    cached = _cache_get(ckey)
    if cached is not None:
        return cached

    import json as _json
    eff_period = period if period in ("all", "2026", "2025", "2024") else (season if season in ("2026", "2025", "2024") else "all")
    base_key = ("__psc__", eff_period)
    rows = _cache_get(base_key)
    if rows is None:
        conn = db.get_connection()
        try:
            c_rows = conn.execute(
                "SELECT payload_json FROM player_summary_cache WHERE period = ?",
                (eff_period,),
            ).fetchall()
        except Exception:
            c_rows = []
        finally:
            conn.close()
        if c_rows:
            rows = [_attach_pro_badge(_json.loads(r["payload_json"])) for r in c_rows]
        else:
            eff_season = eff_period if eff_period != "all" else "전체"
            rows = [_attach_pro_badge(r) for r in db.get_player_stats_summary(include_unknown=True, season_filter=eff_season)]
        _cache_set(base_key, rows)

    # 메모리 초고속 필터링 (1,200ms -> <5ms)
    filtered = [r for r in rows if r.get("jersey_no") not in ("미상", "벤치", "팀") and int(r.get("games_played") or 0) >= min_games]
    if category and category != "전체":
        filtered = [r for r in filtered if r.get("category") == category]
    if sido and sido != "전체":
        filtered = [r for r in filtered if r.get("region_sido") == sido]
    q_low = (query or "").strip().lower()
    if q_low:
        filtered = [
            r for r in filtered
            if q_low in (r.get("name_display") or "").lower()
            or q_low in (r.get("team_name") or "").lower()
            or q_low in str(r.get("jersey_no") or "").lower()
        ]

    if period == "2026":
        filtered = [r for r in filtered if not r.get("pro_badge")]
    elif period == "30d":
        all_g = _get_all_games_base()
        if all_g:
            from datetime import timedelta
            latest_dt = datetime.strptime(all_g[0]["game_date"][:10], "%Y-%m-%d")
            cutoff = (latest_dt - timedelta(days=30)).strftime("%Y-%m-%d")
            recent_gids = [g["id"] for g in all_g if g["game_date"][:10] >= cutoff]
            conn = db.get_connection()
            recent_pids = {
                row[0]
                for row in conn.execute(
                    f"SELECT DISTINCT player_id FROM events WHERE game_id IN ({','.join('?'*len(recent_gids))})",
                    recent_gids,
                ).fetchall()
            } if recent_gids else set()
            conn.close()
            filtered = [r for r in filtered if r["player_id"] in recent_pids and not r.get("pro_badge")]

    avg = rank_mode == "평균"
    sort_key_map = {
        "득점순": "ppg" if avg else "total_pts",
        "리바운드순": "rpg" if avg else "reb",
        "어시스트순": "apg" if avg else "ast",
        "스틸순": "spg" if avg else "stl",
        "블록순": "bpg" if avg else "blk",
        "공헌도순": "eff_pg" if avg else "eff",
    }
    sk = sort_key_map.get(sort_by, "ppg" if avg else "total_pts")
    # 동률일 때는 출전 경기 수가 많은 선수를 우선
    filtered.sort(key=lambda r: (float(r.get(sk) or 0), int(r.get("games_played") or 0), int(r.get("total_pts") or 0)), reverse=True)

    page = filtered[offset : offset + limit]
    return _cache_set(ckey, {
        "total": len(filtered),
        "period": period,
        "min_games": min_games,
        "offset": offset,
        "limit": limit,
        "has_more": (offset + limit) < len(filtered),
        "players": page,
    })


@app.get("/api/rankings/teams")
def api_team_rankings(category: str = "전체", sido: str = "전체", per_cat_limit: int = 8, min_games: int = 5, min_tournaments: int = 2):
    per_cat_limit = max(1, min(50, int(per_cat_limit or 8)))
    min_games = max(1, min(20, int(min_games or 1)))
    min_tournaments = max(1, min(10, int(min_tournaments or 1)))
    ckey = ("r_teams", category, sido, per_cat_limit, min_games, min_tournaments)
    cached = _cache_get(ckey)
    if cached is not None:
        return cached
    import json as _json
    base_teams = _cache_get("__tsc__")
    if base_teams is None:
        conn = db.get_connection()
        try:
            t_rows = conn.execute("SELECT payload_json FROM team_summary_cache").fetchall()
        except Exception:
            t_rows = []
        finally:
            conn.close()
        base_teams = [_json.loads(r["payload_json"]) for r in t_rows] if t_rows else db.get_team_rankings()
        _cache_set("__tsc__", base_teams)

    rows = [
        r for r in base_teams
        if int(r.get("games") or 0) >= min_games and int(r.get("tournaments") or 1) >= min_tournaments
    ]
    if category and category != "전체":
        rows = [r for r in rows if r.get("category") == category]
    if sido and sido != "전체":
        rows = [r for r in rows if r.get("region_sido") == sido]

    # 보정승률((승+2)/(경기+4)) 우선, 동률 시 참가 대회 수 -> 경기 수 -> 득실차 -> 평균득점 순
    rows.sort(
        key=lambda x: (
            -float(x.get("power_win_rate") if x.get("power_win_rate") is not None else ((int(x.get("wins") or 0) + 2) / (max(1, int(x.get("games") or 1)) + 4) * 100)),
            -int(x.get("tournaments") or 1),
            -int(x.get("games") or 0),
            -float(x.get("pt_diff") or 0),
            -float(x.get("avg_pts") or 0),
        )
    )

    grouped = {}
    for r in rows:
        grouped.setdefault(r["category"], []).append(r)
    ordered_cats = db.sort_categories(grouped.keys())
    return _cache_set(ckey, {
        "min_games": min_games,
        "min_tournaments": min_tournaments,
        "groups": [
            {
                "category": c,
                "total_teams": len(grouped[c]),
                "has_more": len(grouped[c]) > per_cat_limit,
                "teams": grouped[c][:per_cat_limit],
            }
            for c in ordered_cats
        ],
    })


@app.get("/api/teams/roster")
def api_team_roster(category: str = "전체", team_name: str = "", query: str = ""):
    """단계별 3단 선수 선택기(종별 -> 팀 -> 팀 로스터)용 초고속 API (종별 기준 엄격 분리)."""
    conn = db.get_connection()
    if not team_name.strip():
        params = []
        where = ["p.jersey_no NOT IN ('미상','벤치','팀')"]
        if category and category != "전체":
            where.append("g.category = ?")
            params.append(category)
        if query.strip():
            where.append("p.team_name LIKE ?")
            params.append(f"%{query.strip()}%")
        sql = f"""
            SELECT p.team_name,
                   COALESCE(MAX(g.category), '미지정') AS category,
                   COUNT(DISTINCT p.id) AS player_cnt
            FROM events e
            JOIN games g ON e.game_id = g.id
            JOIN players p ON p.id = COALESCE(e.original_player_id, e.player_id)
            WHERE {' AND '.join(where)}
            GROUP BY p.team_name
            ORDER BY player_cnt DESC, p.team_name ASC
            LIMIT 80
        """
        teams = [dict(r) for r in conn.execute(sql, params).fetchall()]
        conn.close()
        return {"teams": teams}
    conn.close()
    rows = db.get_player_stats_summary(
        team_filter=team_name.strip(),
        game_category_filter=category if (category and category != "전체") else "전체",
        include_unknown=False,
        sort_by="득점순",
        rank_mode="평균",
    )
    rows = [_attach_pro_badge(r) for r in rows]
    return {"team_name": team_name.strip(), "category": category, "players": rows}


@app.get("/api/rankings/regions")
def api_region_rankings(level: str = "시·도별", category: str = "전체", sido: str = "전체"):
    rows = db.get_region_rankings(category_filter=category, sido_filter=sido, level=level)
    return {"regions": rows}


@app.get("/api/official-records")
def api_official_records(team: str = "전체", query: str = ""):
    rows = db.get_official_records(team_filter=team)
    if query.strip():
        q = query.strip().lower()
        rows = [r for r in rows if q in f"{r['player_name']} {r['team_name']} {r['league_name']}".lower()]
    return {"records": rows}


@app.get("/api/teams/directory")
def api_teams_directory(
    team_type: str = "전체",
    sido: str = "전체",
    category: str = "전체",
    query: str = "",
):
    teams = db.get_teams_directory(team_type=team_type, sido=sido, category=category, query=query)
    return {"total": len(teams), "teams": teams}


class FeedbackBody(BaseModel):
    comment: str
    tag: str = "👍 굿플레이"
    coach_name: str = "감독"


@app.post("/api/events/{event_id}/feedback")
def api_add_feedback(event_id: int, body: FeedbackBody):
    if not body.comment.strip():
        raise HTTPException(status_code=400, detail="피드백 내용을 입력해 주세요.")
    db.add_coach_feedback(event_id, body.comment, body.tag, body.coach_name)
    return {"ok": True}


class CorrectionBody(BaseModel):
    suggested_jersey_no: str
    reason: str = ""


@app.post("/api/events/{event_id}/correction")
def api_add_correction(event_id: int, body: CorrectionBody):
    if not body.suggested_jersey_no.strip():
        raise HTTPException(status_code=400, detail="올바른 등번호를 입력해 주세요.")
    db.submit_correction(event_id, body.suggested_jersey_no.strip(), body.reason.strip())
    return {"ok": True}


def _save_file(up: Optional[UploadFile], prefix: str) -> str:
    if not up or not up.filename:
        return ""
    ext = os.path.splitext(up.filename)[1].lower()
    if ext not in (".png", ".jpg", ".jpeg", ".webp", ".pdf", ".csv", ".xlsx", ".xls"):
        ext = ".bin"
    fname = f"scoresheet_{prefix}_{int(datetime.now().timestamp())}{ext}"
    out = os.path.join(UPLOAD_DIR, fname)
    with open(out, "wb") as f:
        shutil.copyfileobj(up.file, f)
    return out


@app.post("/api/games")
async def api_create_game(
    tournament: str = Form(...),
    game_date: str = Form(...),
    category: str = Form(...),
    team_a: str = Form(...),
    team_b: str = Form(...),
    youtube_url: str = Form(""),
    host_region: str = Form(""),
    scoresheet_memo: str = Form(""),
    submitted_by: str = Form("학부모"),
    scoresheet_file: Optional[UploadFile] = File(None),
    video_file: Optional[UploadFile] = File(None),
):
    try:
        yt = (youtube_url or "").strip()
        vid_note = ""
        saved_vid_path = ""
        if video_file and video_file.filename:
            ext = os.path.splitext(video_file.filename)[1].lower()
            if ext not in (".mp4", ".mov", ".webm", ".m4v"):
                raise HTTPException(status_code=400, detail="영상 파일은 MP4 / MOV / WEBM 형식만 업로드 가능합니다.")
            data = video_file.file.read(31 * 1024 * 1024)
            if len(data) > 30 * 1024 * 1024:
                raise HTTPException(status_code=413, detail="직접 업로드는 30MB 이하만 지원합니다. 풀경기 대용량 영상은 유튜브(일부공개) 링크로 등록해 주세요.")
            os.makedirs(UPLOAD_DIR, exist_ok=True)
            safe_fn = f"direct_{int(time.time())}_{hashlib.sha256(data[:4096]).hexdigest()[:8]}{ext}"
            saved_vid_path = os.path.join(UPLOAD_DIR, safe_fn)
            with open(saved_vid_path, "wb") as wf:
                wf.write(data)
            vid_note = f"[직접촬영영상:{safe_fn}]"
            if not yt:
                yt = f"direct://{safe_fn}"
        if not yt:
            raise HTTPException(status_code=400, detail="유튜브 영상 URL 또는 직접 촬영 영상 파일 중 하나는 필수입니다.")
        ss_path = _save_file(scoresheet_file, "web")
        memo_merged = f"{vid_note} {scoresheet_memo}".strip() if vid_note else scoresheet_memo
        gid = db.add_game(
            tournament, game_date, category, team_a, team_b, yt,
            host_region=host_region,
            scoresheet_path=ss_path,
            scoresheet_memo=memo_merged,
            submitted_by=submitted_by,
            analysis_status="분석중",
        )
        _cache_clear()
        msg = f"경기 #{gid} 등록 완료! " + ("직접 촬영 영상이 접수되었습니다." if saved_vid_path else "일정에 '분석중'으로 바로 반영되었습니다.")
        return {"ok": True, "game_id": gid, "message": msg}
    except HTTPException:
        raise
    except Exception as ex:
        raise HTTPException(status_code=400, detail=str(ex))


class AddVideoBody(BaseModel):
    youtube_url: str
    camera_angle: str = "중앙 풀코트"
    quality_score: int = 1080
    time_offset_sec: int = 0
    best_for_team: str = "전체"
    best_for_half: str = "전체"
    uploader_name: str = ""


@app.post("/api/games/{game_id}/videos")
def api_add_game_video(game_id: int, body: AddVideoBody):
    try:
        res = db.register_game_video(
            game_id,
            body.youtube_url,
            camera_angle=body.camera_angle,
            quality_score=body.quality_score,
            time_offset_sec=body.time_offset_sec,
            best_for_team=body.best_for_team,
            best_for_half=body.best_for_half,
            source_type="유튜브링크",
            uploader_name=body.uploader_name,
        )
        return {"ok": True, **res}
    except Exception as ex:
        raise HTTPException(status_code=400, detail=str(ex))


@app.post("/api/games/{game_id}/videos/upload")
async def api_upload_direct_video(
    game_id: int,
    camera_angle: str = Form("자동 판별 (AI)"),
    best_for_half: str = Form("전체"),
    video_file: UploadFile = File(...),
):
    tmp_path = None
    try:
        ext = os.path.splitext(video_file.filename or "v.mp4")[1] or ".mp4"
        with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tf:
            shutil.copyfileobj(video_file.file, tf)
            tmp_path = tf.name
        chk = video_pipeline.verify_basketball_video(tmp_path)
        if not chk["passed"]:
            return {"ok": False, "stage": "verify_rejected", "message": chk["reason"], "check": chk}
        final_angle = chk["detected_angle"] if camera_angle == "자동 판별 (AI)" else camera_angle
        up = video_pipeline.upload_to_youtube_channel(
            tmp_path,
            f"[HoopStat] Game #{game_id} ({final_angle})",
            "HoopStat 자동 검수 업로드 영상",
        )
        if up["uploaded"] and up["youtube_url"]:
            reg = db.register_game_video(
                game_id,
                up["youtube_url"],
                camera_angle=final_angle,
                quality_score=chk["meta"]["quality_score"],
                best_for_half=best_for_half,
                source_type="직접업로드(자동)",
            )
            return {"ok": True, "stage": "uploaded", "message": f"{up['message']} | {reg['message']}", "check": chk}
        return {"ok": True, "stage": "verified_no_oauth", "message": f"AI 농구 영상 검수 통과({final_angle} · {chk['meta']['quality_score']}p). {up['message']}", "check": chk}
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.remove(tmp_path)


@app.post("/api/games/{game_id}/scoresheet")
async def api_attach_scoresheet(
    game_id: int,
    scoresheet_memo: str = Form(""),
    scoresheet_file: Optional[UploadFile] = File(None),
):
    ss_path = _save_file(scoresheet_file, f"g{game_id}")
    if not ss_path and not scoresheet_memo.strip():
        raise HTTPException(status_code=400, detail="파일 또는 메모를 입력해 주세요.")
    db.update_game_scoresheet(game_id, ss_path, scoresheet_memo)
    return {"ok": True, "message": "공식 기록지가 경기에 첨부되었습니다."}


class AdminPinBody(BaseModel):
    pin: str


@app.get("/api/admin/merges")
def api_admin_merges(
    pin: str = Query(...),
    status: Literal["대기", "승인", "거절", "되돌림"] = "대기",
):
    _check_admin(pin)
    return {"requests": db.list_merge_requests(status)}


@app.post("/api/admin/merges/{req_id}/approve")
def api_admin_approve_merge(req_id: int, body: AdminPinBody):
    _check_admin(body.pin)
    ok = _player_operation(db.approve_merge_request, req_id)
    _cache_clear()
    return {"ok": ok}


@app.post("/api/admin/merges/{req_id}/reject")
def api_admin_reject_merge(req_id: int, body: AdminPinBody):
    _check_admin(body.pin)
    ok = _player_operation(db.reject_merge_request, req_id)
    _cache_clear()
    return {"ok": ok}


@app.post("/api/admin/merges/{req_id}/revert")
def api_admin_revert_merge(req_id: int, body: AdminPinBody):
    _check_admin(body.pin)
    ok = _player_operation(db.revert_merge_request, req_id)
    _cache_clear()
    return {"ok": ok}


class AdminAffiliationBody(AdminPinBody):
    team_name: str
    status: Literal["active", "former", "hidden"]


@app.post("/api/admin/players/{player_id}/affiliation")
def api_admin_player_affiliation(player_id: int, body: AdminAffiliationBody):
    _check_admin(body.pin)
    _player_operation(db.set_player_affiliation_status, player_id, body.team_name, body.status)
    return {"ok": True}


@app.post("/api/admin/verify")
def api_admin_verify(body: AdminPinBody):
    _check_admin(body.pin)
    return {"ok": True}


@app.get("/api/admin/corrections")
def api_admin_corrections(pin: str = Query(...)):
    _check_admin(pin)
    return {"pending": db.get_pending_corrections()}


@app.post("/api/admin/corrections/{cid}/{action}")
def api_admin_correction_action(cid: int, action: str, body: AdminPinBody):
    _check_admin(body.pin)
    if action == "approve":
        ok = db.approve_correction(cid)
    elif action == "reject":
        ok = db.reject_correction(cid)
    else:
        raise HTTPException(status_code=400, detail="invalid action")
    return {"ok": ok}


class AdminPlayerUpdate(BaseModel):
    pin: str
    real_name: Optional[str] = None
    is_name_public: bool = False
    birth_year: Optional[int] = None


@app.post("/api/admin/players/{pid}")
def api_admin_update_player(pid: int, body: AdminPlayerUpdate):
    _check_admin(body.pin)
    db.update_player_consent(pid, body.real_name, body.is_name_public, birth_year=body.birth_year)
    return {"ok": True}


# ==================== 회원가입·로그인 (PBKDF2-SHA256 + 무상태 HMAC 토큰) ====================
import base64
import hmac
import secrets

_AUTH_SECRET = os.environ.get("HOOPSTAT_AUTH_SECRET", "hs-auth-2026-korea-bball-key-v1").encode("utf-8")
_ALLOWED_ROLES = {"선수", "학부모", "학원·클럽", "단체·협회", "감독·코치"}
_ALLOWED_PREFIXES = {"문의", "건의", "기록수정", "기타"}
_AUTH_BOARD_TABLES_READY = False


def _ensure_auth_and_board_tables(conn):
    global _AUTH_BOARD_TABLES_READY
    if _AUTH_BOARD_TABLES_READY:
        return
    is_pg = bool(os.environ.get("DATABASE_URL", "").strip())
    pk = "SERIAL PRIMARY KEY" if is_pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS users (
            id {pk},
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            name TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT '선수',
            org_name TEXT DEFAULT '',
            birth_year INTEGER DEFAULT NULL,
            verified_status TEXT NOT NULL DEFAULT '미인증',
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS board_posts (
            id {pk},
            prefix TEXT NOT NULL DEFAULT '문의',
            title TEXT NOT NULL,
            content TEXT NOT NULL,
            author_name TEXT NOT NULL,
            author_role TEXT DEFAULT '일반',
            user_id INTEGER DEFAULT NULL,
            status TEXT NOT NULL DEFAULT '접수',
            admin_reply TEXT DEFAULT '',
            created_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    _AUTH_BOARD_TABLES_READY = True


def _hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 200_000)
    return f"pbkdf2$200000${salt}${dk.hex()}"


def _verify_password(password: str, stored: str) -> bool:
    try:
        _, iters, salt, hex_dk = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), int(iters))
        return hmac.compare_digest(dk.hex(), hex_dk)
    except Exception:
        return False


def _make_auth_token(user_id: int, email: str, role: str) -> str:
    exp = int(time.time()) + 30 * 86400
    payload = base64.urlsafe_b64encode(f"{user_id}|{email}|{role}|{exp}".encode("utf-8")).decode("ascii")
    sig = hmac.new(_AUTH_SECRET, payload.encode("ascii"), hashlib.sha256).hexdigest()[:32]
    return f"{payload}.{sig}"


def _parse_auth_token(token: str) -> dict | None:
    try:
        payload, sig = (token or "").strip().split(".", 1)
        expected = hmac.new(_AUTH_SECRET, payload.encode("ascii"), hashlib.sha256).hexdigest()[:32]
        if not hmac.compare_digest(sig, expected):
            return None
        raw = base64.urlsafe_b64decode(payload.encode("ascii")).decode("utf-8")
        uid_s, email, role, exp_s = raw.split("|", 3)
        if int(exp_s) < int(time.time()):
            return None
        return {"user_id": int(uid_s), "email": email, "role": role}
    except Exception:
        return None


def _current_user_from_request(request: Request) -> dict | None:
    tok = request.headers.get("x-hs-token") or ""
    info = _parse_auth_token(tok)
    if not info:
        return None
    conn = db.get_connection()
    _ensure_auth_and_board_tables(conn)
    row = conn.execute(
        "SELECT id, email, name, role, org_name, birth_year, verified_status, created_at FROM users WHERE id = ?",
        (info["user_id"],),
    ).fetchone()
    conn.close()
    return dict(row) if row else None


class RegisterBody(BaseModel):
    email: str
    password: str
    name: str
    role: str = "선수"
    org_name: str = ""
    birth_year: Optional[int] = None


class LoginBody(BaseModel):
    email: str
    password: str


@app.post("/api/auth/register")
def api_auth_register(body: RegisterBody):
    email = (body.email or "").strip().lower()
    if "@" not in email or len(email) < 5:
        raise HTTPException(status_code=400, detail="올바른 이메일 주소를 입력해 주세요.")
    if len(body.password or "") < 6:
        raise HTTPException(status_code=400, detail="비밀번호는 6자 이상으로 입력해 주세요.")
    name = (body.name or "").strip()[:30]
    if len(name) < 2:
        raise HTTPException(status_code=400, detail="이름(또는 닉네임)을 2자 이상 입력해 주세요.")
    role = body.role if body.role in _ALLOWED_ROLES else "선수"
    org_name = (body.org_name or "").strip()[:60]
    now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    pw_hash = _hash_password(body.password)

    conn = db.get_connection()
    _ensure_auth_and_board_tables(conn)
    exists = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
    if exists:
        conn.close()
        raise HTTPException(status_code=409, detail="이미 가입된 이메일입니다. 로그인해 주세요.")
    cur = conn.execute(
        """
        INSERT INTO users (email, password_hash, name, role, org_name, birth_year, verified_status, created_at)
        VALUES (?, ?, ?, ?, ?, ?, '미인증', ?)
        """,
        (email, pw_hash, name, role, org_name, body.birth_year, now_s),
    )
    uid = int(cur.lastrowid)
    conn.commit()
    conn.close()
    token = _make_auth_token(uid, email, role)
    return {
        "ok": True,
        "token": token,
        "user": {"id": uid, "email": email, "name": name, "role": role, "org_name": org_name, "verified_status": "미인증"},
        "message": f"{name}님({role}) 회원가입이 완료되었습니다!",
    }


@app.post("/api/auth/login")
def api_auth_login(body: LoginBody):
    email = (body.email or "").strip().lower()
    conn = db.get_connection()
    _ensure_auth_and_board_tables(conn)
    row = conn.execute(
        "SELECT id, email, password_hash, name, role, org_name, verified_status FROM users WHERE email = ?",
        (email,),
    ).fetchone()
    conn.close()
    if not row or not _verify_password(body.password or "", row["password_hash"]):
        raise HTTPException(status_code=401, detail="이메일 또는 비밀번호가 올바르지 않습니다.")
    token = _make_auth_token(int(row["id"]), row["email"], row["role"])
    return {
        "ok": True,
        "token": token,
        "user": {
            "id": int(row["id"]),
            "email": row["email"],
            "name": row["name"],
            "role": row["role"],
            "org_name": row["org_name"] or "",
            "verified_status": row["verified_status"] or "미인증",
        },
        "message": f"{row['name']}님 환영합니다!",
    }


@app.get("/api/auth/me")
def api_auth_me(request: Request):
    user = _current_user_from_request(request)
    return {"logged_in": bool(user), "user": user}


# ==================== 문의 · 건의 · 기록수정 통합 게시판 ====================
class BoardPostBody(BaseModel):
    prefix: str = "문의"
    title: str
    content: str
    author_name: str = ""
    author_role: str = "일반"


class BoardReplyBody(BaseModel):
    pin: str
    admin_reply: str
    status: str = "답변완료"


@app.get("/api/board")
def api_board_list(prefix: str = "전체", q: str = "", limit: int = 30):
    limit = max(1, min(50, int(limit or 30)))
    conn = db.get_connection()
    _ensure_auth_and_board_tables(conn)
    where = []
    params = []
    if prefix and prefix != "전체" and prefix in _ALLOWED_PREFIXES:
        where.append("prefix = ?")
        params.append(prefix)
    if (q or "").strip():
        like = f"%{(q or '').strip()}%"
        where.append("(title LIKE ? OR content LIKE ? OR author_name LIKE ?)")
        params.extend([like, like, like])
    wsql = ("WHERE " + " AND ".join(where)) if where else ""
    rows = conn.execute(
        f"SELECT id, prefix, title, content, author_name, author_role, user_id, status, admin_reply, created_at FROM board_posts {wsql} ORDER BY id DESC LIMIT ?",
        tuple(params) + (limit,),
    ).fetchall()
    conn.close()
    return {"posts": [dict(r) for r in rows]}


@app.post("/api/board")
def api_board_create(body: BoardPostBody, request: Request):
    user = _current_user_from_request(request)
    if not user:
        raise HTTPException(status_code=401, detail="로그인한 회원만 글을 작성할 수 있습니다.")
    prefix = body.prefix if body.prefix in _ALLOWED_PREFIXES else "문의"
    title = (body.title or "").strip()[:120]
    content = (body.content or "").strip()[:2000]
    if len(title) < 2 or len(content) < 4:
        raise HTTPException(status_code=400, detail="제목(2자 이상)과 내용(4자 이상)을 입력해 주세요.")
    author_name = (user["name"] or "회원")[:24]
    author_role = (user["role"] or "일반")[:16]
    uid = int(user["id"])
    now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    conn = db.get_connection()
    _ensure_auth_and_board_tables(conn)
    cur = conn.execute(
        """
        INSERT INTO board_posts (prefix, title, content, author_name, author_role, user_id, status, admin_reply, created_at)
        VALUES (?, ?, ?, ?, ?, ?, '접수', '', ?)
        """,
        (prefix, title, content, author_name, author_role, uid, now_s),
    )
    pid = int(cur.lastrowid)
    conn.commit()
    conn.close()
    return {"ok": True, "id": pid, "message": f"[{prefix}] 글이 등록되었습니다."}


@app.post("/api/board/{post_id}/reply")
def api_board_reply(post_id: int, body: BoardReplyBody):
    _check_admin(body.pin)
    st = body.status if body.status in ("접수", "처리중", "답변완료") else "답변완료"
    conn = db.get_connection()
    _ensure_auth_and_board_tables(conn)
    conn.execute(
        "UPDATE board_posts SET admin_reply = ?, status = ? WHERE id = ?",
        ((body.admin_reply or "").strip()[:2000], st, post_id),
    )
    conn.commit()
    conn.close()
    return {"ok": True, "message": "관리자 답변이 등록되었습니다."}


@app.post("/api/admin/muse/sync")
def api_admin_muse_sync(body: AdminPinBody, file_id: str = "1GkcJFOABz0l10AkNpHhjHI4W36lLSt38"):
    _check_admin(body.pin)
    import import_muse_2026_pg
    res = import_muse_2026_pg.sync_from_gdrive(file_id=file_id)
    if res.get("ok") and (res.get("schedules_added", 0) > 0 or res.get("games_added", 0) > 0):
        _cache_clear()
    return res


class YtRotationBody(AdminPinBody):
    api_key: str = ""


@app.post("/api/admin/youtube/team-rotation")
def api_admin_yt_team_rotation(body: YtRotationBody, max_batches: int = 95, start_date: str = "2026-01-01"):
    _check_admin(body.pin)
    import sync_youtube_team_rotation
    res = sync_youtube_team_rotation.run_team_rotation(
        max_batches=max(1, min(96, int(max_batches))),
        published_after=f"{start_date}T00:00:00Z",
        api_key=body.api_key,
    )
    if res.get("ok") and res.get("games_added", 0) > 0:
        _cache_clear()
    return res


# ==================== 대회 참가 모집 · 일정 중개 (수집 + 직접 등록 + 바로 신청) ====================
_RECRUIT_TABLES_READY = False


def _ensure_recruit_tables(conn):
    global _RECRUIT_TABLES_READY
    if _RECRUIT_TABLES_READY:
        return
    is_pg = bool(os.environ.get("DATABASE_URL", "").strip())
    pk = "SERIAL PRIMARY KEY" if is_pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS tournament_notices (
            id {pk},
            title TEXT NOT NULL,
            organizer TEXT DEFAULT '',
            region TEXT DEFAULT '전국',
            category TEXT DEFAULT '유소년 전체',
            event_date TEXT DEFAULT '',
            deadline_date TEXT DEFAULT '',
            fee_info TEXT DEFAULT '',
            apply_url TEXT DEFAULT '',
            allow_direct_apply INTEGER DEFAULT 1,
            description TEXT DEFAULT '',
            source TEXT DEFAULT '직접등록',
            user_id INTEGER DEFAULT NULL,
            status TEXT DEFAULT '모집중',
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS tournament_applications (
            id {pk},
            notice_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            team_name TEXT NOT NULL,
            category TEXT DEFAULT '',
            contact_name TEXT NOT NULL,
            contact_phone TEXT NOT NULL,
            player_count INTEGER DEFAULT 10,
            memo TEXT DEFAULT '',
            status TEXT DEFAULT '접수',
            created_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    _RECRUIT_TABLES_READY = True


class RecruitNoticeBody(BaseModel):
    title: str
    organizer: str = ""
    region: str = "전국"
    category: str = "유소년 전체"
    event_date: str = ""
    deadline_date: str = ""
    fee_info: str = ""
    apply_url: str = ""
    allow_direct_apply: bool = True
    description: str = ""


class RecruitApplyBody(BaseModel):
    team_name: str
    category: str = ""
    contact_name: str
    contact_phone: str
    player_count: int = 10
    memo: str = ""


@app.get("/api/tournaments/recruit")
def api_recruit_list(status: str = "전체", q: str = "", limit: int = 50):
    limit = max(1, min(80, int(limit or 50)))
    conn = db.get_connection()
    _ensure_recruit_tables(conn)
    where = []
    params = []
    if status in ("모집중", "마감", "예정"):
        where.append("n.status = ?")
        params.append(status)
    if (q or "").strip():
        like = f"%{(q or '').strip()}%"
        where.append("(n.title LIKE ? OR n.region LIKE ? OR n.category LIKE ? OR n.organizer LIKE ?)")
        params.extend([like, like, like, like])
    wsql = ("WHERE " + " AND ".join(where)) if where else ""
    rows = conn.execute(
        f"""
        SELECT n.id, n.title, n.organizer, n.region, n.category, n.event_date, n.deadline_date,
               n.fee_info, n.apply_url, n.allow_direct_apply, n.description, n.source, n.status, n.created_at,
               (SELECT COUNT(*) FROM tournament_applications a WHERE a.notice_id = n.id) AS apply_count
        FROM tournament_notices n
        {wsql}
        ORDER BY CASE WHEN n.status = '모집중' THEN 0 WHEN n.status = '예정' THEN 1 ELSE 2 END, n.id DESC
        LIMIT ?
        """,
        tuple(params) + (limit,),
    ).fetchall()
    conn.close()
    return {"notices": [dict(r) for r in rows]}


@app.post("/api/tournaments/recruit")
def api_recruit_create(body: RecruitNoticeBody, request: Request):
    user = _current_user_from_request(request)
    if not user:
        raise HTTPException(status_code=401, detail="로그인한 회원만 대회 모집 공고를 등록할 수 있습니다.")
    title = (body.title or "").strip()[:120]
    if len(title) < 3:
        raise HTTPException(status_code=400, detail="대회명을 3자 이상 입력해 주세요.")
    now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    organizer = (body.organizer or user.get("org_name") or user.get("name") or "").strip()[:60]
    conn = db.get_connection()
    _ensure_recruit_tables(conn)
    cur = conn.execute(
        """
        INSERT INTO tournament_notices (
            title, organizer, region, category, event_date, deadline_date,
            fee_info, apply_url, allow_direct_apply, description, source, user_id, status, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'HoopStat 직접등록', ?, '모집중', ?)
        """,
        (
            title,
            organizer,
            (body.region or "전국").strip()[:50],
            (body.category or "유소년 전체").strip()[:60],
            (body.event_date or "").strip()[:30],
            (body.deadline_date or "").strip()[:20],
            (body.fee_info or "").strip()[:60],
            (body.apply_url or "").strip()[:240],
            1 if body.allow_direct_apply else 0,
            (body.description or "").strip()[:1500],
            int(user["id"]),
            now_s,
        ),
    )
    nid = int(cur.lastrowid)
    conn.commit()
    conn.close()
    return {"ok": True, "id": nid, "message": "대회 참가 모집 공고가 등록되었습니다!"}


@app.post("/api/tournaments/recruit/{notice_id}/apply")
def api_recruit_apply(notice_id: int, body: RecruitApplyBody, request: Request):
    user = _current_user_from_request(request)
    if not user:
        raise HTTPException(status_code=401, detail="로그인한 회원만 대회 참가 신청을 할 수 있습니다.")
    tname = (body.team_name or "").strip()[:60]
    cname = (body.contact_name or user.get("name") or "").strip()[:30]
    cphone = (body.contact_phone or "").strip()[:30]
    if len(tname) < 2 or len(cphone) < 7:
        raise HTTPException(status_code=400, detail="팀명(2자 이상)과 연락처를 정확히 입력해 주세요.")
    now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = db.get_connection()
    _ensure_recruit_tables(conn)
    exists = conn.execute("SELECT id, title FROM tournament_notices WHERE id = ?", (notice_id,)).fetchone()
    if not exists:
        conn.close()
        raise HTTPException(status_code=404, detail="대회 공고를 찾을 수 없습니다.")
    conn.execute(
        """
        INSERT INTO tournament_applications (
            notice_id, user_id, team_name, category, contact_name, contact_phone, player_count, memo, status, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '접수', ?)
        """,
        (
            notice_id,
            int(user["id"]),
            tname,
            (body.category or "").strip()[:40],
            cname,
            cphone,
            max(1, min(50, int(body.player_count or 10))),
            (body.memo or "").strip()[:500],
            now_s,
        ),
    )
    conn.commit()
    conn.close()
    return {"ok": True, "message": f"[{exists['title']}] {tname} 참가 신청이 접수되었습니다!"}
