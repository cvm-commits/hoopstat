# -*- coding: utf-8 -*-
"""
HoopStat 프로덕션 웹 서버 (FastAPI + Antigravity 시안 풀기능 SPA + Google Cloud Run 배포용)
- 기존 hoopstat.db / db.py / video_pipeline.py 100% 직결
"""
from collections import OrderedDict, deque
from contextlib import closing
from datetime import datetime, timedelta, timezone
import bisect
import hashlib
import hmac
import html as _html_mod
import ipaddress
import json as _json_mod
import math
import os
import re
import shutil
import tempfile
import threading
import time
from typing import Literal, Optional
from urllib.parse import quote as _url_quote

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import auto_schedule_sync
import auto_stats_sync
import db
import hs_story
import video_pipeline

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "web_static")
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads", "scoresheets")
os.makedirs(STATIC_DIR, exist_ok=True)
os.makedirs(UPLOAD_DIR, exist_ok=True)

db.init_db()

# A9: API 설계도(/docs, /redoc, /openapi.json)는 HOOPSTAT_ENABLE_DOCS=1 일 때만 공개한다.
_DOCS_ENABLED = os.environ.get("HOOPSTAT_ENABLE_DOCS", "").strip() == "1"
# 검색엔진 색인 스위치: HOOPSTAT_ALLOW_INDEX=1 한 줄이면 index.html robots 메타 · X-Robots-Tag 헤더 · /robots.txt
# 세 곳의 런칭 전 검색차단(noindex)이 한 번에 풀린다. 미설정(기본)이면 세 곳 모두 차단 유지.
_ALLOW_INDEX = os.environ.get("HOOPSTAT_ALLOW_INDEX", "").strip() == "1"
_ROBOTS_BLOCK = "noindex, nofollow, noarchive"
_ROBOTS_ALLOW = "index, follow, max-image-preview:large"
_SITE_URL = (os.environ.get("HOOPSTAT_SITE_URL", "").strip() or "https://hoopstat.web.app").rstrip("/")
app = FastAPI(
    title="HoopStat Web",
    version="4.0.0",
    docs_url="/docs" if _DOCS_ENABLED else None,
    redoc_url="/redoc" if _DOCS_ENABLED else None,
    openapi_url="/openapi.json" if _DOCS_ENABLED else None,
)
app.add_middleware(GZipMiddleware, minimum_size=500)


# ==================== 데이터 보호 · 크롤링 방지 · 워터마크 ====================
_RL_LOCK = threading.Lock()
_RL_GENERAL: dict[str, deque] = {}
_RL_DETAIL: dict[str, deque] = {}
_RL_ADMIN: dict[str, deque] = {}
_RL_PIN_FAIL: dict[str, deque] = {}
_ADMIN_RL_MAX = 20          # /api/admin 경로: IP당 분당 20회
_ADMIN_RL_MAX_AUTHED = 120  # 유효한 X-Admin-Pin 헤더(관리자 화면)는 분당 120회
_PIN_FAIL_MAX_CLIENT = 20   # PIN 실패: 클라이언트 IP당 분당 20회
_PIN_FAIL_MAX_PEER = 60     # PIN 실패: 위조 불가 peer IP당 분당 60회
_PIN_FAIL_MAX_GLOBAL = 200  # PIN 실패: 서버 전체 분당 200회
_MAX_UPLOAD_BYTES = 50 * 1024 * 1024  # A7: 요청 본문(파일 업로드) 50MB 제한
_NO_STORE = "private, no-store"
_BASE_SECURITY_HEADERS = (
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "strict-origin-when-cross-origin"),
    ("X-Frame-Options", "SAMEORIGIN"),
)
_PRIVATE_PAGE_PATHS = frozenset({"/admin", "/login", "/signup"})  # Batch D: 색인 스위치와 무관하게 항상 noindex · no-store
_BOT_UA_RE = re.compile(r"(python|scrapy|curl|wget|aiohttp|httpx|go-http-client|headless|playwright|selenium|puppeteer)", re.IGNORECASE)
_DETAIL_PATH_RE = re.compile(r"^/api/(players|games)/\d+")
_WATERMARK_SALT = os.environ.get("HOOPSTAT_WM_SALT", "HoopStat-KR-2026-DB93").strip()
_CANARY_PLAYER_IDS = {990001, 990002, 990003}
_CANARY_GAME_IDS = {990001, 990002}


# ---- A2: 관리자 PIN / 인증 서명키 (기본값 사용 시 서버 시작 로그에 WARNING) ----
_DEFAULT_ADMIN_PIN = "2026"
_ADMIN_PIN_ENV = os.environ.get("HOOPSTAT_ADMIN_PIN")
_ADMIN_PIN_IS_DEFAULT = _ADMIN_PIN_ENV is None or _ADMIN_PIN_ENV.strip() in ("", _DEFAULT_ADMIN_PIN)
ADMIN_PIN = (_DEFAULT_ADMIN_PIN if _ADMIN_PIN_IS_DEFAULT else _ADMIN_PIN_ENV).strip()

# ---- 관리자 PIN 변경: /admin 에서 바꾼 PIN 은 PBKDF2 해시로 admin_settings 테이블에 둔다 ----
# · DB 해시가 있으면 /admin 은 DB PIN 으로만 인증한다(환경변수 PIN 은 크론 4개 엔드포인트에서만 계속 허용).
# · DB 해시가 없으면 환경변수 PIN 으로 인증하고, 명시 설정된 초기 PIN 이면 must_change_pin 으로 변경을 유도한다.
# · PIN 분실 시: admin_settings 에서 key='admin_pin_hash' 행을 지우면 환경변수 PIN 으로 되돌아간다.
_ADMIN_PIN_HASH_KEY = "admin_pin_hash"
_ADMIN_PIN_NEW_RE = re.compile(r"^[\x21-\x7E]{8,64}$")   # X-Admin-Pin 헤더로 보내므로 공백 없는 출력 가능 ASCII
_ADMIN_PIN_WEAK = frozenset({
    "12345678", "123456789", "1234567890", "87654321", "password", "password1", "passw0rd", "qwer1234", "1q2w3e4r",
    "qwertyui", "qwerty123", "asdf1234", "abcd1234", "admin1234", "hoopstat", "hoopstat1", "hoopstat2026", "20262026",
})
_ADMIN_PIN_LOCK = threading.Lock()
_ADMIN_PIN_PROC_KEY = os.urandom(32)
# hash: 마지막으로 DB에서 읽은 해시(None=아직 못 읽음, ""=없음). ok_*: 마지막으로 검증에 성공한 (해시, PIN 다이제스트) — PBKDF2 반복 계산 절감용
_ADMIN_PIN_STATE: dict = {"hash": None, "ok_hash": "", "ok_digest": b""}
_ADMIN_SETTINGS_READY = False

# ---- A8: 프록시(Firebase Hosting CDN -> Cloud Run) 뒤 클라이언트 IP 추출 ----
# Cloud Run 프런트엔드는 자신에게 접속한 peer IP를 X-Forwarded-For 맨 뒤에 덧붙인다.
#   Hosting 경유 : [클라이언트가 임의로 보낸 값..., 실제 클라이언트 IP, Hosting CDN IP]
#   run.app 직접 : [클라이언트가 임의로 보낸 값..., 실제 클라이언트 IP]
# 맨 앞 값은 누구나 위조할 수 있으므로 절대 쓰지 않고, 오른쪽에서 HOPS 칸 건너뛴 값을 쓴다.
_ON_CLOUD_RUN = bool(os.environ.get("K_SERVICE", "").strip())
_TRUST_XFF = _ON_CLOUD_RUN or os.environ.get("HOOPSTAT_TRUST_XFF", "").strip() == "1"
try:
    _TRUSTED_PROXY_HOPS = max(0, min(5, int(os.environ.get("HOOPSTAT_TRUSTED_PROXY_HOPS", "1" if _ON_CLOUD_RUN else "0"))))
except ValueError:
    _TRUSTED_PROXY_HOPS = 1 if _ON_CLOUD_RUN else 0


def _norm_ip(raw: str) -> str:
    """IP 문자열을 검증·정규화한다. IPv6는 /64 단위로 묶어 주소 회전 우회를 막는다. 잘못된 값은 ''."""
    v = (raw or "").strip().strip('"')
    if v.startswith("["):  # [IPv6]:port
        v = v[1:].split("]")[0]
    elif v.count(":") == 1:  # IPv4:port
        v = v.split(":")[0]
    try:
        ip = ipaddress.ip_address(v)
    except ValueError:
        return ""
    if ip.version == 6:
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network(f"{ip}/64", strict=False).network_address) + "/64"
    return str(ip)


def _xff_chain(request: Request) -> list[str]:
    if not _TRUST_XFF:
        return []
    raw = request.headers.get("x-forwarded-for") or ""
    return [part.strip() for part in raw.split(",") if part.strip()]


def _peer_ip(request: Request) -> str:
    """위조할 수 없는 직전 접속자 IP (Cloud Run이 덧붙인 XFF 마지막 값, 로컬은 소켓 주소). 보안 카운터용."""
    chain = _xff_chain(request)
    if chain:
        ip = _norm_ip(chain[-1])
        if ip:
            return ip
    return _norm_ip(request.client.host if request.client else "") or "unknown"


def _client_ip(request: Request) -> str:
    """일반 호출 제한·방문자 집계용 클라이언트 IP. 신뢰 프록시 단수(HOPS)만큼 오른쪽에서 건너뛴 값을 쓴다."""
    chain = _xff_chain(request)
    if chain:
        idx = len(chain) - 1 - _TRUSTED_PROXY_HOPS
        if idx >= 0:
            ip = _norm_ip(chain[idx])
            if ip:
                return ip
    return _peer_ip(request)


def _rl_recent(bucket: dict, key: str, now: float, window: float = 60.0) -> deque:
    """_RL_LOCK을 잡은 상태에서 호출. 윈도우 밖 기록을 버린 deque를 돌려준다."""
    q = bucket.setdefault(key, deque())
    while q and now - q[0] > window:
        q.popleft()
    return q


def _env_pin_equals(supplied: str) -> bool:
    s = (supplied or "").strip()
    if not s or not ADMIN_PIN:
        return False
    return hmac.compare_digest(s.encode("utf-8"), ADMIN_PIN.encode("utf-8"))


def _ensure_admin_settings_table(conn) -> None:
    """admin_settings(key, value, updated_at) 를 처음 쓸 때 만든다. SQLite · PostgreSQL 공용 DDL."""
    global _ADMIN_SETTINGS_READY
    if _ADMIN_SETTINGS_READY:
        return
    ddl = "CREATE TABLE IF NOT EXISTS admin_settings (key TEXT PRIMARY KEY, value TEXT, updated_at TEXT)"
    with _ADMIN_PIN_LOCK:
        if _ADMIN_SETTINGS_READY:
            return
        try:
            conn.execute(ddl)
            conn.commit()
        except Exception:
            # 여러 인스턴스가 동시에 처음 만들 때 PostgreSQL 이 드물게 중복 오류를 낸다 → 되돌리고 한 번만 다시 시도
            try:
                conn.rollback()
            except Exception:
                pass
            conn.execute(ddl)
            conn.commit()
        _ADMIN_SETTINGS_READY = True


def _read_admin_pin_hash(conn) -> str:
    """DB에 저장된 관리자 PIN 해시("" = 아직 변경한 적 없음). 읽은 값은 미들웨어 등급 판정용으로 기억해 둔다."""
    _ensure_admin_settings_table(conn)
    row = conn.execute("SELECT value FROM admin_settings WHERE key = ?", (_ADMIN_PIN_HASH_KEY,)).fetchone()
    stored = str((row[0] if row else "") or "")
    with _ADMIN_PIN_LOCK:
        _ADMIN_PIN_STATE["hash"] = stored
    return stored


def _load_admin_pin_hash() -> Optional[str]:
    """관리자 인증 때마다 DB에서 새로 읽는다(다른 인스턴스에서 방금 바꾼 PIN 도 즉시 반영). 조회 실패는 None."""
    try:
        conn = db.get_connection()
        try:
            return _read_admin_pin_hash(conn)
        finally:
            conn.close()
    except Exception:
        return None


def _pin_digest(supplied: str) -> bytes:
    return hmac.new(_ADMIN_PIN_PROC_KEY, supplied.encode("utf-8"), hashlib.sha256).digest()


def _db_pin_equals(supplied: str, stored: str) -> bool:
    """DB 해시(PBKDF2) 검증. 같은 해시·같은 PIN 으로 이미 통과한 적이 있으면 다이제스트 비교만 한다."""
    s = (supplied or "").strip()
    if not s or not stored:
        return False
    digest = _pin_digest(s)
    with _ADMIN_PIN_LOCK:
        ok_hash, ok_digest = _ADMIN_PIN_STATE["ok_hash"], _ADMIN_PIN_STATE["ok_digest"]
    if ok_digest and ok_hash == stored and hmac.compare_digest(ok_digest, digest):
        return True
    if not _verify_password(s, stored):
        return False
    with _ADMIN_PIN_LOCK:
        _ADMIN_PIN_STATE["ok_hash"], _ADMIN_PIN_STATE["ok_digest"] = stored, digest
    return True


def _env_pin_for_cron_ok(supplied: str) -> bool:
    """크론 전용: 명시 설정된 환경변수 PIN 은 /admin 에서 PIN 을 바꾼 뒤에도 계속 통한다(GitHub Actions 시크릿 호환)."""
    return (not _ADMIN_PIN_IS_DEFAULT) and _env_pin_equals(supplied)


def _pin_matches(supplied: str, stored: Optional[str], allow_env: bool = False) -> bool:
    """stored: DB 해시(""=없음 → 환경변수 PIN, None=DB 확인 불가 → 크론 외에는 통과 불가)."""
    if stored is None:
        return allow_env and _env_pin_for_cron_ok(supplied)
    if not stored:
        return _env_pin_equals(supplied)
    return _db_pin_equals(supplied, stored) or (allow_env and _env_pin_for_cron_ok(supplied))


def _pin_fast_ok(supplied: str) -> bool:
    """미들웨어의 호출 제한 등급 판정 전용(인증 아님). DB 조회·PBKDF2 없이 기억해 둔 값으로만 본다."""
    s = (supplied or "").strip()
    if not s:
        return False
    with _ADMIN_PIN_LOCK:
        stored, ok_hash, ok_digest = _ADMIN_PIN_STATE["hash"], _ADMIN_PIN_STATE["ok_hash"], _ADMIN_PIN_STATE["ok_digest"]
    if stored:
        if ok_digest and ok_hash == stored and hmac.compare_digest(ok_digest, _pin_digest(s)):
            return True
        return _env_pin_for_cron_ok(s)
    return _env_pin_equals(s)


def _admin_pin_public_default(stored: Optional[str]) -> bool:
    """누구나 아는 기본 PIN(환경변수 미설정)으로 동작 중인지. /admin 에서 바꾼 DB PIN 이 있으면 아니다."""
    return bool(_ADMIN_PIN_IS_DEFAULT and not stored)


def _admin_must_change_pin(stored: Optional[str]) -> bool:
    """초기 PIN(환경변수 명시 설정)으로 로그인했고 아직 /admin 에서 바꾼 적이 없으면 첫 로그인 변경을 유도한다."""
    return bool(stored == "" and not _ADMIN_PIN_IS_DEFAULT)


def _supplied_admin_pin(request: Optional[Request], fallback: str = "") -> str:
    """관리자 PIN 추출: X-Admin-Pin 헤더 우선, 없으면 기존 body/query pin(하위 호환)."""
    if request is not None:
        hdr = (request.headers.get("x-admin-pin") or "").strip()
        if hdr:
            return hdr
    return str(fallback or "").strip()


def _admin_pin_ok(request: Request, fallback: str = "", allow_env: bool = False, supplied: Optional[str] = None) -> bool:
    """PIN 검증 + 무차별 대입 방어. 실패는 클라이언트 IP·peer IP·전역 3중 카운터로 분당 제한한다.
    allow_env=True(크론 4개 엔드포인트)는 DB PIN 과 환경변수 PIN 을 모두 받는다. supplied 를 주면 헤더 대신 그 값을 검증한다."""
    supplied = _supplied_admin_pin(request, fallback) if supplied is None else str(supplied or "").strip()
    if not supplied:
        return False
    cip, peer, now = _client_ip(request), _peer_ip(request), time.time()
    keys = ((f"c:{cip}", _PIN_FAIL_MAX_CLIENT), (f"p:{peer}", _PIN_FAIL_MAX_PEER), ("g:*", _PIN_FAIL_MAX_GLOBAL))
    with _RL_LOCK:
        if len(_RL_PIN_FAIL) > 5000:
            _RL_PIN_FAIL.clear()
        locked = any(len(_rl_recent(_RL_PIN_FAIL, k, now)) >= mx for k, mx in keys)
    if locked:
        _log_security_event("ADMIN_PIN_LOCKOUT_429", request)
        raise HTTPException(
            status_code=429,
            detail="관리자 인증 시도가 너무 많습니다. 1분 후 다시 시도해 주세요.",
            headers={"Retry-After": "60"},
        )
    stored = _load_admin_pin_hash()
    if _pin_matches(supplied, stored, allow_env):
        return True
    if stored is None:
        # 저장된 PIN 을 확인할 수 없으면 초기 PIN 으로 열어 주지 않고 닫는다(실패 횟수로는 세지 않는다)
        _log_security_event("ADMIN_PIN_STORE_UNAVAILABLE", request)
        raise HTTPException(
            status_code=503,
            detail="관리자 인증 정보를 확인하지 못했습니다. 잠시 후 다시 시도해 주세요.",
            headers={"Retry-After": "30"},
        )
    with _RL_LOCK:
        for k, _mx in keys:
            _rl_recent(_RL_PIN_FAIL, k, now).append(now)
    _log_security_event("ADMIN_PIN_FAIL", request)
    return False


def _make_fp(kind: str, obj_id: int) -> str:
    raw = f"{_WATERMARK_SALT}:{kind}:{obj_id}".encode("utf-8")
    return f"HS-{kind[:1].upper()}-{hashlib.sha256(raw).hexdigest()[:12]}"


def _log_security_event(event: str, request: Request, extra: dict | None = None):
    payload = {
        "security_event": event,
        "ts": _kst_now().isoformat(timespec="seconds"),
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
    # A5: 인증·관리자 경로 또는 자격증명(토큰·PIN)이 실린 요청의 응답은 CDN/브라우저 공용 캐시 금지
    is_sensitive = (
        path.startswith("/api/auth/")
        or path.startswith("/api/admin")
        or any(h in request.headers for h in ("authorization", "x-admin-pin", "x-hs-token"))
        or "pin" in request.query_params
    )
    if path.startswith("/api/admin"):
        # A2: 관리자 API 호출 제한 (기존에는 제한 대상에서 빠져 PIN 무제한 대입이 가능했음)
        ip = _client_ip(request)
        max_admin = _ADMIN_RL_MAX_AUTHED if _pin_fast_ok(request.headers.get("x-admin-pin") or "") else _ADMIN_RL_MAX
        now = time.time()
        with _RL_LOCK:
            if len(_RL_ADMIN) > 5000:
                _RL_ADMIN.clear()
            aq = _rl_recent(_RL_ADMIN, ip, now)
            admin_blocked = len(aq) >= max_admin
            if not admin_blocked:
                aq.append(now)
        if admin_blocked:
            _log_security_event("ADMIN_RATE_LIMIT_429", request)
            return JSONResponse(
                status_code=429,
                content={"detail": "관리자 API 요청이 너무 많습니다. 잠시 후 다시 시도해 주세요."},
                headers={"Retry-After": "60", "Cache-Control": _NO_STORE},
            )
    elif path.startswith("/api/og/"):
        # 카톡·SNS 미리보기 스크래퍼는 소수 IP를 함께 쓰므로 일반 API 한도(비브라우저 분당 20회)와 분리한다.
        # 이미 메모리 캐시에 있는 카드는 제한 없이 내려주고, 새로 그려야 하는 요청만 IP당 분당 60회로 묶는다.
        og_key = path
        if path == "/api/og/team.png":
            # 팀 카드는 쿼리(team·category)로 구분되므로 정규화한 캐시 키로 확인한다
            og_key = _og_team_key(*_team_query(request.query_params.get("team"), request.query_params.get("category")))
        if _og_cache_peek(og_key) is None:
            ip = _client_ip(request)
            now = time.time()
            with _RL_LOCK:
                if len(_RL_OG) > 5000:
                    _RL_OG.clear()
                oq = _rl_recent(_RL_OG, ip, now)
                og_blocked = len(oq) >= _OG_RL_MAX
                if not og_blocked:
                    oq.append(now)
            if og_blocked:
                return JSONResponse(
                    status_code=429,
                    content={"detail": "요청이 너무 많습니다. 잠시 후 다시 시도해 주세요."},
                    headers={"Retry-After": "60", "Cache-Control": _NO_STORE},
                )
    elif path.startswith("/api/"):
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
                headers={"Retry-After": "60", "Cache-Control": _NO_STORE},
            )

    response = await call_next(request)
    # 런칭 전 검색엔진 색인 차단 헤더 (HOOPSTAT_ALLOW_INDEX=1 이면 공개 페이지는 색인 허용, API·관리자 응답은 계속 차단)
    if not _ALLOW_INDEX or path.startswith("/api/") or path in _PRIVATE_PAGE_PATHS:
        response.headers["X-Robots-Tag"] = _ROBOTS_BLOCK
    # 홈 진입 시 초경량 방문자 기록 (비동기 스레드, 응답 지연 0ms, IP 원문 미저장)
    if request.method == "GET" and response.status_code == 200 and path in ("/", "/api/overview"):
        _record_visitor_async(request, path)
    if is_sensitive or (path.startswith("/api/") and (request.method != "GET" or response.status_code != 200)):
        # 개인화·관리자 응답과 API 오류/쓰기 응답은 어떤 캐시에도 저장하지 않는다.
        response.headers["Cache-Control"] = _NO_STORE
        response.headers["Pragma"] = "no-cache"
    elif request.method == "GET" and response.status_code == 200:
        if path == "/":
            response.headers["Cache-Control"] = "public, max-age=30, s-maxage=60, stale-while-revalidate=120"
        elif path in ("/sitemap.xml", "/robots.txt"):
            response.headers["Cache-Control"] = "public, max-age=600, s-maxage=3600"
        elif path.startswith("/api/og/"):
            pass  # 공유 이미지·앱 아이콘은 핸들러가 정한 캐시 정책(대표 1일 / 선수·경기 10분 / 폴백 2분)을 그대로 쓴다
        elif path.startswith("/api/"):
            response.headers["Cache-Control"] = "public, max-age=15, s-maxage=30, stale-while-revalidate=60"
            response.headers["X-HoopStat-License"] = "Protected-DB-Art93-No-Bulk-Scraping"
        elif path.startswith("/static/"):
            response.headers["Cache-Control"] = "public, max-age=3600, s-maxage=86400"
    # W1: 기본 보안 헤더. 전용 페이지(_page_response)가 이미 넣은 더 엄격한 값(DENY · no-referrer)은 덮어쓰지 않는다.
    for _hname, _hval in _BASE_SECURITY_HEADERS:
        if _hname not in response.headers:
            response.headers[_hname] = _hval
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
        today = _kst_now().strftime("%Y-%m-%d")
        now_s = _kst_now().strftime("%Y-%m-%d %H:%M:%S")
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
                try:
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
                finally:
                    conn.close()
            except Exception:
                pass

        threading.Thread(target=_bg_write, daemon=True).start()
    except Exception:
        pass


@app.get("/api/admin/visitors")
def api_admin_visitors(request: Request, pin: str = ""):
    """관리자 전용 자체 방문자 통계 조회 API (개인정보 IP 미포함, 익명 해시 집계)."""
    if not _admin_pin_ok(request, pin):
        raise HTTPException(status_code=403, detail="인증 실패")
    conn = db.get_connection()
    try:
        _ensure_visitor_table(conn)
        today = _kst_now().strftime("%Y-%m-%d")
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
    finally:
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
def api_admin_schedules_sync(request: Request, body: Optional[dict] = None, mode: str = "full"):
    """GitHub Actions / Cloud Scheduler 무인 크론이 호출하는 경기일정 자동 동기화 API."""
    if not _admin_pin_ok(request, str((body or {}).get("pin") or ""), allow_env=True):
        raise HTTPException(status_code=403, detail="인증 실패")
    safe_mode = "upcoming" if mode == "upcoming" else "full"
    res = auto_schedule_sync.sync_all(mode=safe_mode)
    _cache_clear()
    return {"ok": True, **res}


@app.post("/api/admin/stats/sync")
def api_admin_stats_sync(request: Request, body: Optional[dict] = None, max_pages: int = 2):
    """GitHub Actions 매일 새벽 04:30 무인 크론이 호출하는 종료 경기 공식 스탯 자동 증분 수집 API."""
    if not _admin_pin_ok(request, str((body or {}).get("pin") or ""), allow_env=True):
        raise HTTPException(status_code=403, detail="인증 실패")
    safe_pages = max(1, min(int(max_pages or 2), 5))
    res = auto_stats_sync.sync_recent_stats(max_pages=safe_pages)
    _cache_clear()
    return {"ok": True, **res}


@app.get("/robots.txt", response_class=PlainTextResponse)
def robots_txt():
    """런칭 전에는 검색엔진·자동화 봇 전체 차단, HOOPSTAT_ALLOW_INDEX=1 이면 공개 페이지 색인 허용 + 사이트맵 안내."""
    if _ALLOW_INDEX:
        return (
            "User-agent: *\n"
            "Allow: /\n"
            "Allow: /api/og/\n"
            "Disallow: /api/\n"
            f"Sitemap: {_SITE_URL}/sitemap.xml\n"
            "# HoopStat DB is protected under Korean Copyright Act Art. 93 and UCPA. Bulk scraping is prohibited.\n"
        )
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


class _BodyLimitMiddleware:
    """A7: 요청 본문 50MB 제한. multipart 파싱(핸들러 진입 전)보다 앞선 ASGI 수신 단계에서 누적 바이트를 끊는다."""

    def __init__(self, app, max_bytes: int):
        self.app = app
        self.max_bytes = max_bytes

    async def _reject(self, send):
        body = _json_mod.dumps(
            {"detail": f"요청 본문은 {self.max_bytes // (1024 * 1024)}MB 이하만 허용됩니다."}, ensure_ascii=False
        ).encode("utf-8")
        await send({
            "type": "http.response.start",
            "status": 413,
            "headers": [
                (b"content-type", b"application/json; charset=utf-8"),
                (b"content-length", str(len(body)).encode("ascii")),
                (b"cache-control", _NO_STORE.encode("ascii")),
                (b"connection", b"close"),
            ],
        })
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") not in ("POST", "PUT", "PATCH", "DELETE"):
            await self.app(scope, receive, send)
            return
        declared = dict(scope.get("headers") or []).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > self.max_bytes:
            await self._reject(send)
            return
        state = {"total": 0, "started": False, "over": False, "rejected": False}

        async def limited_receive():
            message = await receive()
            if message["type"] == "http.request":
                state["total"] += len(message.get("body") or b"")
                if state["total"] > self.max_bytes:
                    state["over"] = True
                    raise HTTPException(status_code=413, detail="요청 본문이 너무 큽니다.")
            return message

        async def tracked_send(message):
            if state["rejected"]:
                return  # 이미 413을 보냈으므로 앱이 만든 응답(프레임워크가 400 등으로 바꾼 것)은 버린다
            if state["over"] and not state["started"]:
                state["rejected"] = True
                await self._reject(send)
                return
            if message["type"] == "http.response.start":
                state["started"] = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracked_send)
        except Exception:
            if not state["over"] or state["started"]:
                raise
            if not state["rejected"]:
                state["rejected"] = True
                await self._reject(send)


app.add_middleware(_BodyLimitMiddleware, max_bytes=_MAX_UPLOAD_BYTES)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# 고속 인메모리 TTL 캐시 (53만 건 집계 응답을 4,000ms -> <5ms로 단축, 쓰기 시 자동 무효화)
# P2: 키가 상한을 넘으면 전체를 비우지 않고, 가장 오래 안 쓰인 검색·페이지 키부터 LRU로 축출한다.
#     기본 핵심 키("__"로 시작하는 base 데이터, overview, pro_players)는 축출 대상에서 제외해 항상 보존한다.
_API_CACHE: "OrderedDict" = OrderedDict()
_CACHE_TTL_SEC = 1800.0
_CACHE_SHORT_TTL_SEC = 600.0     # P4·P6: 팀 목록·대진표·지역 순위·팀 지도 등 탭 전환용 짧은 서버 캐시(10분)
_CACHE_MAX_KEYS = 400
_CACHE_PROTECTED_KEYS = frozenset({"overview", "pro_players"})
_CACHE_LOCK = threading.Lock()


def _cache_is_protected(key) -> bool:
    if isinstance(key, str):
        return key.startswith("__") or key in _CACHE_PROTECTED_KEYS
    # W1: 선수 요약 기본 행 ("__psc__", "all" | "2026" …). 시즌 수만큼만 생기므로 보호해도 늘어나지 않는다.
    # (날짜가 붙는 ("__psc__", "30d", 날짜) 는 매일 새 키가 생기므로 보호하지 않는다.)
    return isinstance(key, tuple) and len(key) == 2 and key[0] == "__psc__"


_CACHE_TLS = threading.local()   # 예열 스레드가 "캐시를 비우지 않고" 새 값을 계산해 교체할 때 쓰는 스레드별 우회 키
_CACHE_EPOCH = [0]               # _cache_clear() 가 불릴 때마다 +1 (무효화 이전에 시작한 계산 결과를 버리는 데 쓴다)


def _cache_get(key):
    if key in getattr(_CACHE_TLS, "bypass", ()):
        return None   # 이 스레드만 캐시 미스로 취급 → 새로 계산한 값이 _cache_set 으로 교체된다(다른 요청은 옛 값을 계속 받는다)
    with _CACHE_LOCK:
        item = _API_CACHE.get(key)
        if item is None:
            return None
        if (time.time() - item[0]) < item[2]:
            _API_CACHE.move_to_end(key)  # 최근 사용 표시
            return item[1]
        del _API_CACHE[key]  # 만료된 항목은 바로 정리
    return None


def _cache_set(key, val, ttl: Optional[float] = None):
    with _CACHE_LOCK:
        _API_CACHE[key] = (time.time(), val, float(ttl or _CACHE_TTL_SEC))
        _API_CACHE.move_to_end(key)
        over = len(_API_CACHE) - _CACHE_MAX_KEYS
        if over > 0:
            victims = []
            for k in _API_CACHE:  # 앞쪽 = 가장 오래 안 쓰인 키
                if k != key and not _cache_is_protected(k):
                    victims.append(k)
                    if len(victims) >= over:
                        break
            for k in victims:
                del _API_CACHE[k]
    return val


def _cache_age(key) -> Optional[float]:
    """캐시 항목이 만들어진 뒤 흐른 초. 없으면 None."""
    with _CACHE_LOCK:
        item = _API_CACHE.get(key)
    return None if item is None else (time.time() - item[0])


def _cache_clear():
    with _CACHE_LOCK:
        _API_CACHE.clear()
        _CACHE_EPOCH[0] += 1
    _player_detail_cache_clear()


# W1: 새 경기 한 건(득점 장면 없음)으로는 바뀌지 않고, 다시 만드는 데 수 초가 걸리는 기본 데이터·그 응답 캐시
_NEW_GAME_KEEP_KEYS = frozenset({
    "__base_player_map__", "__peer_index__", "__stat_rank_index__", "__tsc__", "__official_records__",
    "__qa_showcase__", "__dup_jersey_ids__", "__admin_counts__", "pro_players",
})
_NEW_GAME_KEEP_PREFIXES = frozenset({"__psc__", "r_players", "r_teams"})


def _cache_clear_for_new_game() -> None:
    """새 경기 등록·대표 영상 교체 뒤 무효화. 경기 목록에 기대는 캐시(경기·대회·홈 개요·대진표·팀 페이지·팀 지도·사이트맵)만 비운다.
    선수 요약·팀 전적·공식 기록은 남긴다(점수 없는 새 경기는 전적·순위에 들어가지 않는다).
    예전에는 회원이 경기를 한 건 등록할 때마다 전체 캐시를 비워, 다음 방문자들이 수 초짜리 재집계 비용을 냈다."""
    with _CACHE_LOCK:
        for k in list(_API_CACHE):
            if k in _NEW_GAME_KEEP_KEYS or (isinstance(k, tuple) and k and k[0] in _NEW_GAME_KEEP_PREFIXES):
                continue
            del _API_CACHE[k]
        _CACHE_EPOCH[0] += 1


_CACHE_BUILD_LOCKS: dict = {}
_CACHE_BUILD_LOCKS_GUARD = threading.Lock()


def _cache_build(key, builder, ttl: Optional[float] = None):
    """캐시에 없으면 builder() 로 만들어 저장한다. 같은 키를 여러 요청이 동시에 만들지 않게 키별 잠금을 건다
    (전체 공식 기록·팀 요약·시즌별 선수 요약처럼 만드는 데 오래 걸리는 기본 데이터용 — 키 수가 한정된 곳에만 쓴다).
    예열 스레드의 우회(_CACHE_TLS.bypass)와 무효화 세대(_CACHE_EPOCH)를 그대로 따른다."""
    cached = _cache_get(key)
    if cached is not None:
        return cached
    with _CACHE_BUILD_LOCKS_GUARD:
        lock = _CACHE_BUILD_LOCKS.setdefault(key, threading.Lock())
    with lock:
        if key not in getattr(_CACHE_TLS, "bypass", ()):
            cached = _cache_get(key)   # 기다리는 동안 다른 요청이 이미 만들었으면 그 값을 쓴다
            if cached is not None:
                return cached
        epoch = _CACHE_EPOCH[0]
        val = builder()
        if epoch != _CACHE_EPOCH[0]:
            return val                 # 만드는 도중 캐시가 무효화됐다 → 저장하지 않고 이번 요청에만 쓴다
        return _cache_set(key, val, ttl)


# ---- fp7: 선수 상세(GET /api/players/{id}) 전용 2분 TTL LRU 캐시 ----
# - 직렬화가 끝난 JSON 바이트를 저장한다(캐시 히트 = DB 0회 + 직렬화 0회, 캐시된 값이 뒤에서 변형될 일도 없다).
# - 키 = (선수 ID, game_id 필터, lite 여부). 선수 1명을 무효화하면 그 선수의 모든 변형 키를 지운다.
# - 세대 번호: 무효화 이전에 시작한 조회가 뒤늦게 옛 값을 저장하지 못하게 한다.
# - 응답은 로그인·권한과 무관하게 같다(공개 데이터만 담는다). 허니팟 ID·404 는 저장하지 않는다.
_PLAYER_DETAIL_CACHE: "OrderedDict" = OrderedDict()
_PLAYER_DETAIL_TTL_SEC = 120.0
_PLAYER_DETAIL_MAX_KEYS = 300
_PLAYER_DETAIL_MAX_BODY = 1_500_000          # 이보다 큰 응답(장면 수천 개)은 저장하지 않는다
_PLAYER_DETAIL_MAX_TOTAL = 48 * 1024 * 1024  # 전체 바이트 상한
_PLAYER_DETAIL_LOCK = threading.Lock()
_PLAYER_DETAIL_GEN = [0]
_PLAYER_DETAIL_BYTES = [0]


def _player_detail_gen() -> int:
    return _PLAYER_DETAIL_GEN[0]


def _player_detail_cache_get(key) -> Optional[bytes]:
    with _PLAYER_DETAIL_LOCK:
        item = _PLAYER_DETAIL_CACHE.get(key)
        if item is None:
            return None
        if (time.time() - item[0]) < _PLAYER_DETAIL_TTL_SEC:
            _PLAYER_DETAIL_CACHE.move_to_end(key)
            return item[1]
        _PLAYER_DETAIL_BYTES[0] -= len(item[1])
        del _PLAYER_DETAIL_CACHE[key]
    return None


def _player_detail_cache_set(key, body: bytes, gen: int) -> bool:
    if len(body) > _PLAYER_DETAIL_MAX_BODY:
        return False
    with _PLAYER_DETAIL_LOCK:
        if gen != _PLAYER_DETAIL_GEN[0]:
            return False   # 계산 도중 무효화가 일어났다 → 옛 값일 수 있으므로 버린다
        old = _PLAYER_DETAIL_CACHE.pop(key, None)
        if old is not None:
            _PLAYER_DETAIL_BYTES[0] -= len(old[1])
        _PLAYER_DETAIL_CACHE[key] = (time.time(), body)
        _PLAYER_DETAIL_BYTES[0] += len(body)
        while len(_PLAYER_DETAIL_CACHE) > 1 and (
            len(_PLAYER_DETAIL_CACHE) > _PLAYER_DETAIL_MAX_KEYS or _PLAYER_DETAIL_BYTES[0] > _PLAYER_DETAIL_MAX_TOTAL
        ):
            _k, victim = _PLAYER_DETAIL_CACHE.popitem(last=False)   # 가장 오래 안 쓰인 선수부터 축출
            _PLAYER_DETAIL_BYTES[0] -= len(victim[1])
    return True


def _player_detail_invalidate(*player_ids) -> int:
    """선수 1명(또는 여러 명)의 상세 캐시를 즉시 지운다(코치 피드백 작성 등). 지운 키 수를 돌려준다."""
    ids = {int(p) for p in player_ids if p is not None}
    with _PLAYER_DETAIL_LOCK:
        _PLAYER_DETAIL_GEN[0] += 1
        victims = [k for k in _PLAYER_DETAIL_CACHE if k[0] in ids]
        for k in victims:
            _PLAYER_DETAIL_BYTES[0] -= len(_PLAYER_DETAIL_CACHE.pop(k)[1])
    return len(victims)


def _player_detail_cache_clear():
    with _PLAYER_DETAIL_LOCK:
        _PLAYER_DETAIL_GEN[0] += 1
        _PLAYER_DETAIL_CACHE.clear()
        _PLAYER_DETAIL_BYTES[0] = 0


# ---- C6·C7: 한국시간(KST, UTC+9) 기준 "오늘"·현재 시즌 연도 (Cloud Run 컨테이너는 UTC라 datetime.now()를 쓰면 9시간 어긋난다) ----
_KST = timezone(timedelta(hours=9))


def _kst_now() -> datetime:
    """KST 현재 시각(naive). 서버 타임존 설정과 무관하게 항상 한국시간을 돌려준다."""
    return datetime.now(_KST).replace(tzinfo=None)


def _kst_today_str() -> str:
    return _kst_now().strftime("%Y-%m-%d")


def _season_year() -> int:
    """현재 시즌 연도 = KST 기준 올해 (2026-12-31 → 2026, 2027-01-01 00:00 KST → 2027)."""
    return _kst_now().year


def _is_season_str(v) -> bool:
    """'2024'처럼 4자리 연도이고 미래 연도가 아닌 시즌 문자열인지 검사한다."""
    s = str(v or "")
    return bool(re.fullmatch(r"20\d\d", s)) and int(s) <= _season_year()


def _get_all_games_base() -> list[dict]:
    cached = _cache_get("__base_games__")
    if cached is not None:
        return cached
    # W1: 기본 경기 목록부터 공개용 사본으로 만든다(내부 메모·등록자·서버 파일 경로·등록 시각 제외, 영상 주소 검증).
    #     이 목록을 쓰는 경기 목록·홈 개요·대진표·팀 페이지·사이트맵 어디에도 내부 필드가 실리지 않는다.
    rows = [_public_game(g) for g in db.get_filtered_games() if not _is_summary_placeholder(g)]
    return _cache_set("__base_games__", rows)


_MAX_PAGE_OFFSET = 1_000_000      # D7: 페이징 offset 상한(사실상 무제한, 비정상 값만 차단)
_DB_INT_MAX = 2_147_483_647       # PostgreSQL integer 상한. 이보다 큰 ID는 조회 오류(500) 대신 "없는 ID"(404)로 답한다


def _valid_row_id(value) -> bool:
    try:
        return 0 < int(value) <= _DB_INT_MAX
    except (TypeError, ValueError):
        return False
_CACHEABLE_PAGE_OFFSET = 500      # 이 offset 이하 페이지만 응답 캐시에 저장
_NOISE_TOUR_NAMES = {"유소년·지역 농구대회", "2026 지역·민간 유소년 농구대회", ""}
_NOISE_TOUR_RE = re.compile(r"(D리그|D-리그|G리그|NBA|배구|족구|발리볼|축구|야구|풋살|K리그|V리그|\bvs\b|공식 시즌기록)", re.I)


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
    epoch = _CACHE_EPOCH[0]
    pmap = _load_player_stats_map()
    if epoch != _CACHE_EPOCH[0]:
        return pmap   # 적재 도중 캐시 무효화(관리자 수정 등)가 있었다 → 이 값은 저장하지 않고 이번 요청에만 쓴다
    return _cache_set("__base_player_map__", pmap)


def _load_player_stats_map() -> dict[int, dict]:
    """player_summary_cache(period='all')를 DB에서 읽어 선수 요약 맵을 새로 만든다(캐시를 읽지도 쓰지도 않는다)."""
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
    for p in pmap.values():
        _apply_real_name(p)
    return pmap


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
    is_pub = 1 if _is_public_flag(prow["is_name_public"]) else 0
    rname = str(prow["real_name"] or "").strip()
    name_disp = rname if rname else "미등록"
    region_full = f"{prow['sido']} {prow['sigungu']}".strip() or "전국"
    return _attach_pro_badge({
        "player_id": int(prow["id"]),
        "team_name": prow["team_name"],
        "jersey_no": str(prow["jersey_no"] or ""),
        "real_name": rname,
        "is_name_public": is_pub,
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
        # C8: 사전 집계 캐시(payload)와 같은 필드를 채워 비교 표·레이더에 undefined가 찍히지 않게 한다.
        "region_sido": prow["sido"] or "미지정",
        "region_sigungu": prow["sigungu"] or "미지정",
        "rpg": round(reb / gp, 1),
        "apg": round(ast / gp, 1),
        "spg": round(stl / gp, 1),
        "bpg": round(blk / gp, 1),
        "tpg": round(tov / gp, 1),
        "fg3_pg": round(fg3 / gp, 1),
        "fd_pg": round(fd / gp, 1),
        "fg_pct_val": fg_pct,
        "fg3_pct_val": fg3_pct,
        "ft_pct_val": ft_pct,
        "fg2_str": f"{fg2}/{fg2 + fg2_m}" if (fg2 + fg2_m) else "-",
    })


def _refresh_core_caches():
    """핵심 캐시(경기·대회·선수 집계·홈 개요·순위)를 다시 채운다. 기동 예열과 관리자 "라이브 캐시 즉시 갱신"이 함께 쓴다."""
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


def _warm_extra_caches() -> int:
    """W1: 화면이 실제로 보내는 기본 요청과 그 밑의 기본 데이터를 미리 채운다(선수 순위 콜드 1.4~2.8초, 지역 순위·팀 지도·
    공식 기록의 첫 요청 지연 제거). 하나씩 차례로 돌고(DB를 동시에 두드리지 않는다), 하나가 실패해도 나머지는 계속한다.
    이미 캐시에 있는 항목은 0ms 로 지나간다. 반환값 = 성공한 단계 수."""
    cur = _season_year()
    ok = 0
    for step in (
        lambda: _psc_base_rows(str(cur)),                 # 올해 시즌 선수 요약
        lambda: _psc_base_rows(str(cur - 1)),             # 직전 시즌(새해 초 기본 화면 · 시즌 전환 탭)
        lambda: _psc_base_rows("all"),                    # 역대(선수 요약 맵을 다시 쓴다 → DB 조회 없음)
        lambda: api_player_rankings(min_games=5),         # 선수 순위 탭·홈 득점 순위의 기본 요청(5경기 이상)
        _get_team_summary_base,
        api_qa_showcase_players,
        _get_official_records_base,
        _get_teams_meta_base,
        api_region_rankings,
        api_teams_directory,
    ):
        try:
            step()
            ok += 1
        except Exception:
            pass
    return ok


_WARM_TICK_SEC = 300.0             # 예열 루프 점검 주기(5분)
_WARM_CORE_MAX_AGE_SEC = 690.0     # 경기·대회·홈 개요: 약 12분마다 새 값으로 교체(기존 주기 유지)
_WARM_PLAYER_MAP_MAX_AGE_SEC = 1140.0  # 선수 요약 맵(TTL 30분): 19분이 넘으면 미리 교체 → 늦어도 24분 안에 갱신, 만료(30분)를 밟지 않는다
_WARM_SHORT_MAX_AGE_SEC = 240.0    # 10분 캐시 기본 데이터(공식 기록·팀 마스터): 4분이 넘으면 다음 점검(5분 주기) 때 교체 → 만료(10분)를 밟지 않는다
_WARM_LOCK = threading.Lock()


def _soft_refresh_bases(player_map_replaced: bool = False) -> int:
    """W1: 만드는 데 오래 걸리는 기본 데이터를 만료 전에 "비우지 않고" 새 값으로 교체한다(방문자는 항상 캐시 히트).
    아직 없는 키는 건드리지 않는다(_warm_extra_caches 가 채운다). 반환값 = 교체한 키 수."""
    cur = _season_year()
    plan = (
        (("__psc__", str(cur)), lambda: _psc_base_rows(str(cur)), _WARM_PLAYER_MAP_MAX_AGE_SEC),
        (("__psc__", str(cur - 1)), lambda: _psc_base_rows(str(cur - 1)), _WARM_PLAYER_MAP_MAX_AGE_SEC),
        # 역대 행은 선수 요약 맵에서 만든다 → 맵이 방금 교체됐으면 나이와 무관하게 같이 맞춘다.
        (("__psc__", "all"), lambda: _psc_base_rows("all"), 0.0 if player_map_replaced else _WARM_PLAYER_MAP_MAX_AGE_SEC),
        ("__tsc__", _get_team_summary_base, _WARM_PLAYER_MAP_MAX_AGE_SEC),
        ("__qa_showcase__", api_qa_showcase_players, _WARM_PLAYER_MAP_MAX_AGE_SEC),
        ("__official_records__", _get_official_records_base, _WARM_SHORT_MAX_AGE_SEC),
        ("__teams_meta__", _get_teams_meta_base, _WARM_SHORT_MAX_AGE_SEC),
    )
    n = 0
    for key, fn, max_age in plan:
        age = _cache_age(key)
        if age is not None and age >= max_age and _soft_refresh((key,), fn):
            n += 1
    return n


def _soft_refresh(keys, fn) -> bool:
    """keys 를 "이 스레드에서만" 캐시 미스로 만들어 fn 이 새 값을 계산·교체하게 한다.
    캐시를 먼저 비우지 않으므로 계산이 끝날 때까지 다른 요청은 옛 값을 0ms 로 계속 받고, 계산이 실패하면 옛 값이 그대로 남는다."""
    _CACHE_TLS.bypass = frozenset(keys)
    try:
        fn()
        return True
    except Exception:
        return False
    finally:
        _CACHE_TLS.bypass = frozenset()


def _soft_refresh_tick() -> dict:
    """예열 루프 1회분. 만료가 가까운 핵심 캐시를 새 값으로 부드럽게 교체하고, 이미 만료된 응답 캐시를 다시 채운다."""
    done = {"core": False, "player_map": False}
    if not _WARM_LOCK.acquire(blocking=False):
        return done
    try:
        age = _cache_age("__base_games__")
        if age is None or age >= _WARM_CORE_MAX_AGE_SEC:
            _soft_refresh(("__base_games__",), _get_all_games_base)
            _soft_refresh(("__base_tournaments__",), _get_all_tournaments_base)
            _soft_refresh(("overview",), api_overview)
            done["core"] = True
        age = _cache_age("__base_player_map__")
        if age is None or age >= _WARM_PLAYER_MAP_MAX_AGE_SEC:
            done["player_map"] = _soft_refresh(("__base_player_map__",), _get_player_stats_map_base)
        try:
            _soft_refresh_bases(done["player_map"])   # W1: 시즌별 선수 요약 · 팀 전적 · 공식 기록 · 팀 마스터도 만료 전에 교체
        except Exception:
            pass
        # 선수 맵·경기 목록이 바뀌었으면 여기서 인덱스(또래 백분위·부문 순위·팀)를 미리 다시 만든다(첫 방문자가 비용을 내지 않게).
        for build in (_get_peer_index, _get_stat_rank_index, _get_team_index):
            try:
                build()
            except Exception:
                pass
        _refresh_core_caches()   # 만료된 응답 캐시(경기 목록·순위 기본 화면 등)만 다시 채워진다
        _warm_extra_caches()     # W1: 선수 순위 기본 요청 · 지역 순위 · 팀 지도 · 공식 기록도 같은 방식으로
    finally:
        _WARM_LOCK.release()
    return done


@app.on_event("startup")
def _warm_cache_on_startup():
    """서버 기동 직후 핵심 캐시를 채우고, 5분마다 만료가 가까운 캐시를 "비우지 않고 교체"해 사용자 요청이 항상 캐시 히트가 되게 한다.
    (예전에는 12분마다 키를 먼저 지운 뒤 다시 계산했고, 선수 요약 맵은 30분 만료 후 첫 방문자가 재적재 비용을 냈다.)"""
    def _bg():
        try:
            _refresh_core_caches()
        except Exception:
            pass
        try:
            _warm_extra_caches()
        except Exception:
            pass
        while True:
            time.sleep(_WARM_TICK_SEC)
            try:
                _soft_refresh_tick()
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


def _check_admin(request: Request, pin: str = "", allow_env: bool = False):
    """관리자 인증. X-Admin-Pin 헤더 우선, 기존 body/query pin도 하위 호환으로 허용.
    allow_env=True 는 크론 엔드포인트 전용(/admin 에서 PIN 을 바꾼 뒤에도 환경변수 PIN 허용)."""
    if not _admin_pin_ok(request, pin, allow_env=allow_env):
        raise HTTPException(status_code=403, detail="관리자 PIN이 일치하지 않습니다.")


def _require_user_or_admin(request: Request, pin: str = "") -> dict:
    """A7: 쓰기 API 보호. 로그인 회원(X-HS-Token) 또는 유효한 관리자 PIN이 있어야 통과한다."""
    if _admin_pin_ok(request, pin):
        return {"id": None, "name": "관리자", "role": "관리자", "is_admin": True}
    user = _current_user_from_request(request)
    if user:
        return user
    raise HTTPException(status_code=401, detail="로그인이 필요한 기능입니다. 로그인 후 다시 시도해 주세요.")


# ---- 실명 표시(대표 지시 2026-12-23: 등록된 실명은 모두 노출) / B: 외부 AI 이름 정규화 (공개 API 응답 경계에서 적용) ----
# HOOPSTAT_SHOW_ALL_REAL_NAMES=0 으로 두면 is_name_public=0 선수의 화면 라벨만 이전처럼 "미등록"으로 되돌릴 수 있다.
_SHOW_ALL_REAL_NAMES = os.environ.get("HOOPSTAT_SHOW_ALL_REAL_NAMES", "1").strip() != "0"
_PUBLIC_AI_SOURCE = "HoopStat AI 영상분석"
_EXTERNAL_AI_RE = re.compile(
    r"(gemini|claude|codex|chat\s*gpt|gpt|openai|anthropic|antigravity|copilot|제미나이|클로드|코덱스|안티그래비티)",
    re.IGNORECASE,
)
_SOURCE_KEYS = ("source", "source_type", "profile_source", "analysis_source")


def _is_public_flag(v) -> bool:
    """is_name_public 값을 엄격하게 해석한다 ("false"·"0" 같은 문자열을 공개로 오인하지 않음)."""
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "t", "y", "yes")
    return bool(v)


def _public_source(src):
    if isinstance(src, str) and src and _EXTERNAL_AI_RE.search(src):
        return _PUBLIC_AI_SOURCE
    return src


# ---- W1: 공개 응답의 영상 주소·내부 필드 정리 ----
_PUBLIC_GAME_FIELDS = (
    "id", "tournament", "game_date", "category", "team_a", "team_b", "youtube_url", "youtube_id", "analysis_status",
    "score_a_official", "score_b_official", "round_label", "host_region", "video_link_type", "video_start_sec",
    "score_a", "score_b", "event_count", "regions_str", "winner", "has_scoresheet_file",
)
_PUBLIC_VIDEO_FIELDS = (
    "id", "game_id", "youtube_url", "youtube_id", "camera_angle", "quality_score", "time_offset_sec",
    "best_for_team", "best_for_half", "is_primary", "source_type",
)
_VIDEO_ID_KEYS = ("youtube_id", "best_youtube_id")
_SAFE_URL_CACHE: "OrderedDict" = OrderedDict()
_SAFE_URL_CACHE_MAX = 4096


def _safe_video_url(url, youtube_id="") -> str:
    """db.safe_youtube_url 의 작은 메모(같은 경기 주소가 장면 수천 개에 반복되므로 한 번만 검사한다)."""
    key = (url, youtube_id)
    try:
        hit = _SAFE_URL_CACHE.get(key)
    except TypeError:
        return db.safe_youtube_url(url, youtube_id)
    if hit is None:
        hit = db.safe_youtube_url(url, youtube_id)
        with _CACHE_LOCK:
            _SAFE_URL_CACHE[key] = hit
            while len(_SAFE_URL_CACHE) > _SAFE_URL_CACHE_MAX:
                _SAFE_URL_CACHE.popitem(last=False)
    return hit


def _safe_video_fields(d: dict) -> dict:
    """dict 1건의 영상 필드를 안전한 값으로 바꾼다(제자리). 형식이 틀린 영상 ID는 비우고,
    youtube_url 은 엄격 검사를 통과한 값이거나 영상 ID로 다시 조립한 표준 주소만 남긴다."""
    for k in _VIDEO_ID_KEYS:
        if d.get(k) and not db.is_valid_youtube_id(d[k]):
            d[k] = ""
    if "youtube_url" in d:
        d["youtube_url"] = _safe_video_url(d.get("youtube_url") or "", d.get("youtube_id") or "")
    return d


def _public_game(g: dict, **extra) -> dict:
    """경기 dict 의 공개용 사본. 허용 목록 필드만 옮긴다 → 내부 메모(scoresheet_memo)·등록자(submitted_by)·
    서버 파일 경로(scoresheet_path)·등록 시각(created_at)은 나가지 않는다. 원본(공유 캐시)은 바꾸지 않는다."""
    out = {k: g[k] for k in _PUBLIC_GAME_FIELDS if k in g}
    out.update(extra)
    return _safe_video_fields(out)


def _public_video(v: dict) -> dict:
    """멀티앵글 영상 행의 공개용 사본(등록자 이름 uploader_name · 등록 시각 제외, 영상 주소 검증)."""
    return _safe_video_fields({k: v[k] for k in _PUBLIC_VIDEO_FIELDS if k in v})


def _sanitize_public(obj):
    """dict/list를 재귀 순회하며 source 계열 필드의 외부 AI 이름을 'HoopStat AI 영상분석'으로 바꾸고,
    영상 주소 필드(youtube_url · youtube_id · best_youtube_id)를 안전한 값으로 정리한다. 제자리 수정.
    (실명 real_name은 건드리지 않는다.)"""
    if isinstance(obj, dict):
        for k in _SOURCE_KEYS:
            if k in obj:
                obj[k] = _public_source(obj[k])
        if "youtube_url" in obj or "youtube_id" in obj or "best_youtube_id" in obj:
            _safe_video_fields(obj)
        for v in obj.values():
            if isinstance(v, (dict, list)):
                _sanitize_public(v)
    elif isinstance(obj, list):
        for v in obj:
            if isinstance(v, (dict, list)):
                _sanitize_public(v)
    return obj


def _shows_real_name(real_name, jersey_no, is_name_public=1) -> bool:
    """화면에 실명을 보여 줄 선수인지. 실명이 등록돼 있으면(자리표시값 '팀명 #번호' 제외) 공개 플래그와 무관하게 보여 준다."""
    rn = str(real_name or "").strip()
    if not rn or "#" in rn or str(jersey_no or "") in ("미상", "벤치"):
        return False
    return _SHOW_ALL_REAL_NAMES or _is_public_flag(is_name_public)


def _apply_real_name(p: dict) -> dict:
    """선수 요약 dict 1건의 표시용 이름을 등록된 실명으로 맞춘다(real_name·is_name_public 값은 그대로 둔다).
    db.py·사전 집계 캐시가 is_name_public=0 선수를 '미등록'으로 만들어 둔 경우에도 실명이 화면에 나오게 한다."""
    if _shows_real_name(p.get("real_name"), p.get("jersey_no"), p.get("is_name_public")):
        rn = str(p["real_name"]).strip()
        if "name_display" in p:
            p["name_display"] = rn
        if "player_label" in p:
            p["player_label"] = f"#{p.get('jersey_no')} {rn}"
            if "display_name" in p:
                p["display_name"] = f"{p.get('team_name') or ''} {p['player_label']}"
    return _apply_dup_jersey(p)


# ---- fp7: 같은 팀·같은 종별·같은 등번호인데 실명이 다른 선수 쌍 = "(중복백넘버)" 표기 ----
# DB: 두 번째 선수의 players.jersey_no 를 "12 (중복백넘버)" 로 저장해 UNIQUE(team_name, home_category, jersey_no)를 지킨다
#     (events.player_id 는 그대로라 두 선수 기록이 100% 분리 보존된다). 첫 번째 선수의 등번호·실명 원본은 건드리지 않는다.
# 화면: 두 선수 모두 "#12 홍길동 (중복백넘버)" 로 보이도록 응답 경계에서
#     jersey_no="12", jersey_dup=True, name_plain="홍길동", name_display="홍길동 (중복백넘버)" 를 내려준다.
_DUP_JERSEY_MARK = "(중복백넘버)"
_DUP_JERSEY_TAIL_RE = re.compile(r"\s*\(중복백넘버\d*\)\s*$")
_DUP_JERSEY_ANY_RE = re.compile(r"\s*\(중복백넘버\d*\)")


def _split_dup_jersey(jersey_no) -> tuple:
    """'12 (중복백넘버)' → ('12', True), '12' → ('12', False)."""
    s = "" if jersey_no is None else str(jersey_no)
    m = _DUP_JERSEY_TAIL_RE.search(s)
    return (s[:m.start()].strip(), True) if m else (s, False)


def _dup_jersey_player_ids() -> frozenset:
    """(중복백넘버) 표기 대상 선수 ID 집합: 마커가 저장된 선수 + 같은 팀·같은 종별에서 원래 번호를 쓰는 상대 선수. 10분 캐시."""
    cached = _cache_get("__dup_jersey_ids__")
    if cached is not None:
        return cached
    ids: set = set()
    try:
        with closing(db.get_connection()) as conn:
            marked = [dict(r) for r in conn.execute(
                "SELECT id, team_name, home_category, jersey_no FROM players WHERE jersey_no LIKE ?", ("%(중복백넘버%",)
            ).fetchall()]
            for m in marked:
                base, is_dup = _split_dup_jersey(m["jersey_no"])
                if not is_dup:
                    continue
                ids.add(int(m["id"]))
                for r in conn.execute(
                    "SELECT id FROM players WHERE team_name = ? AND jersey_no = ? AND COALESCE(home_category, '') = ?",
                    (m["team_name"], base, str(m["home_category"] or "")),
                ).fetchall():
                    ids.add(int(r["id"]))
    except Exception:
        return frozenset()   # 조회 실패는 저장하지 않는다(다음 요청에서 다시 시도)
    return _cache_set("__dup_jersey_ids__", frozenset(ids), _CACHE_SHORT_TTL_SEC)


def _apply_dup_jersey(p: dict) -> dict:
    """선수 dict 1건에 (중복백넘버) 표시 규칙을 적용한다. 제자리 수정, 여러 번 불러도 결과가 같다."""
    base, marked = _split_dup_jersey(p.get("jersey_no"))
    if not (marked or p.get("jersey_dup")):
        pid = p.get("player_id")
        if pid is None or isinstance(pid, bool) or not isinstance(pid, int) or pid not in _dup_jersey_player_ids():
            return p
    p["jersey_no"] = base
    p["jersey_dup"] = True
    if "name_display" in p:
        plain = _DUP_JERSEY_ANY_RE.sub("", str(p.get("name_display") or "")).strip() or "미등록"
        p["name_plain"] = plain
        p["name_display"] = f"{plain} {_DUP_JERSEY_MARK}"
    for k in ("player_label", "display_name"):
        if p.get(k):
            p[k] = f"{_DUP_JERSEY_ANY_RE.sub('', str(p[k])).strip()} {_DUP_JERSEY_MARK}"
    return p


# ==================== SEO · 카톡/SNS 공유 미리보기(동적 OG 메타) · 사이트맵 ====================
_DEFAULT_TITLE = "HoopStat — 대한민국 농구 기록 · 스카우팅 · 멀티앵글 하이라이트"
_DEFAULT_DESC = (
    "초·중·고·대학·동호회 농구 경기 결과와 선수별 득점·리바운드·어시스트 기록, 샷차트, "
    "멀티앵글 하이라이트 영상을 한곳에서 확인하는 대한민국 농구 기록실 HoopStat."
)
_INDEX_TEMPLATE = {"mtime": None, "html": ""}
_INDEX_TEMPLATE_LOCK = threading.Lock()
_META_SUBS = (
    # (패턴, 치환 템플릿, 값 키) — index.html의 기본 메타를 요청별 값으로 바꿔 끼운다.
    (re.compile(r"<title>.*?</title>", re.S), "<title>{v}</title>", "title"),
    (re.compile(r'<meta\s+name="description"\s+content="[^"]*"\s*/?>'), '<meta name="description" content="{v}">', "desc"),
    (re.compile(r'<meta\s+property="og:title"\s+content="[^"]*"\s*/?>'), '<meta property="og:title" content="{v}">', "title"),
    (re.compile(r'<meta\s+property="og:description"\s+content="[^"]*"\s*/?>'), '<meta property="og:description" content="{v}">', "desc"),
    (re.compile(r'<meta\s+property="og:url"\s+content="[^"]*"\s*/?>'), '<meta property="og:url" content="{v}">', "url"),
    (re.compile(r'<meta\s+name="twitter:title"\s+content="[^"]*"\s*/?>'), '<meta name="twitter:title" content="{v}">', "title"),
    (re.compile(r'<meta\s+name="twitter:description"\s+content="[^"]*"\s*/?>'), '<meta name="twitter:description" content="{v}">', "desc"),
    (re.compile(r'<link\s+rel="canonical"\s+href="[^"]*"\s*/?>'), '<link rel="canonical" href="{v}">', "url"),
    (re.compile(r'<meta\s+property="og:image"\s+content="[^"]*"\s*/?>'), '<meta property="og:image" content="{v}">', "image"),
    (re.compile(r'<meta\s+name="twitter:image"\s+content="[^"]*"\s*/?>'), '<meta name="twitter:image" content="{v}">', "image"),
)
_OG_IMAGE_META_RE = re.compile(r'(<meta\s+(?:property="og:image"|name="twitter:image")\s+content=")[^"]*(")')
_ROBOTS_META_RE = re.compile(r'<meta\s+name="robots"\s+content="[^"]*"\s*/?>')


def _load_index_template() -> Optional[str]:
    """index.html을 파일 변경 시에만 다시 읽는다. robots 메타는 HOOPSTAT_ALLOW_INDEX 스위치 값으로 맞춰 둔다."""
    index_path = os.path.join(STATIC_DIR, "index.html")
    try:
        mtime = os.path.getmtime(index_path)
    except OSError:
        return None
    with _INDEX_TEMPLATE_LOCK:
        if _INDEX_TEMPLATE["mtime"] != mtime:
            with open(index_path, encoding="utf-8") as f:
                html_text = f.read()
            robots = _ROBOTS_ALLOW if _ALLOW_INDEX else _ROBOTS_BLOCK
            html_text = _ROBOTS_META_RE.sub(lambda _m: f'<meta name="robots" content="{robots}">', html_text, count=1)
            # 기본 공유 이미지는 배포 도메인(HOOPSTAT_SITE_URL) 기준 절대 URL로 맞춘다
            default_og = _html_mod.escape(f"{_SITE_URL}/api/og/default.png", quote=True)
            html_text = _OG_IMAGE_META_RE.sub(lambda m: m.group(1) + default_og + m.group(2), html_text)
            _INDEX_TEMPLATE["html"] = html_text
            _INDEX_TEMPLATE["mtime"] = mtime
        return _INDEX_TEMPLATE["html"]


def _meta_text(v, limit: int = 160) -> str:
    """메타 태그에 넣을 값을 한 줄로 정리한다(제어문자·줄바꿈 제거, 길이 제한). HTML 이스케이프는 주입 단계에서 한다."""
    t = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", str(v if v is not None else ""))).strip()
    return t if len(t) <= limit else t[: limit - 1].rstrip() + "…"


def _parse_share_id(raw) -> Optional[int]:
    s = str(raw or "").strip()
    return int(s) if re.fullmatch(r"\d{1,9}", s) else None


def _player_share_meta(player_id: int) -> Optional[dict]:
    """/?player_id= 공유 미리보기용 제목·설명. 미존재·허니팟 ID는 None(기본 메타)."""
    if player_id in _CANARY_PLAYER_IDS:
        return None
    p = _get_player_stats_map_base().get(player_id)  # 인메모리 기본 캐시만 사용(임의 ID 대량 요청에도 DB 부하 없음)
    if not p:
        return None
    p = _apply_real_name(dict(p))
    jersey = str(p.get("jersey_no") or "").strip()
    team = db.clean_team_display_name(str(p.get("team_name") or "").strip()) or "소속 미상"
    cat = str(p.get("category") or "").strip()
    if _shows_real_name(p.get("real_name"), jersey, p.get("is_name_public")):
        who = str(p.get("real_name")).strip()
        who_full = f"{who} (#{jersey})" if jersey else who
    else:
        who = who_full = f"#{jersey} 선수" if jersey and jersey not in ("미상", "벤치") else "선수"
    head = " · ".join(x for x in (who_full, team, cat) if x)
    gp = int(p.get("games_played") or 0)
    stats = [f"평균 {p.get('ppg', 0)}득점"]
    if p.get("rpg") is not None:
        stats.append(f"{p.get('rpg')}리바운드")
    if p.get("apg") is not None:
        stats.append(f"{p.get('apg')}어시스트")
    desc = f"{team} {who}" + (f" · {cat}" if cat else "") + f" · {gp}경기 " + " ".join(stats)
    if p.get("total_pts") is not None:
        desc += f" (총 {p.get('total_pts')}점)"
    desc += " — 경기별 기록·샷차트·하이라이트 영상 보기"
    return {
        "title": _meta_text(f"{head} | 평균 {p.get('ppg', 0)}득점 — HoopStat", 90),
        "desc": _meta_text(desc, 180),
        "url": f"{_SITE_URL}/?player_id={player_id}",
        "image": f"{_SITE_URL}/api/og/player/{player_id}.png",
    }


def _game_share_meta(game_id: int) -> Optional[dict]:
    """/?game_id= 공유 미리보기용 제목·설명(대진·점수·날짜). 미존재·허니팟 ID는 None(기본 메타)."""
    if game_id in _CANARY_GAME_IDS:
        return None
    g = next((x for x in _get_all_games_base() if x.get("id") == game_id), None)  # 인메모리 기본 캐시에서 조회
    if not g:
        return None
    ta = db.clean_team_display_name(str(g.get("team_a") or "")) or "A팀"
    tb = db.clean_team_display_name(str(g.get("team_b") or "")) or "B팀"
    sa, sb = int(g.get("score_a") or 0), int(g.get("score_b") or 0)
    has_score = (sa + sb) > 0
    date = str(g.get("game_date") or "").strip()
    tour = str(g.get("tournament") or "").strip()
    cat = str(g.get("category") or "").strip()
    rnd = str(g.get("round_label") or "").strip()
    matchup = f"{ta} {sa} : {sb} {tb}" if has_score else f"{ta} vs {tb}"
    title = matchup + (f" ({date})" if date else "") + " — HoopStat"
    ctx = " · ".join(x for x in (date, tour, cat, rnd) if x)
    if has_score:
        desc = f"{ctx} · {ta} {sa} : {sb} {tb} 경기 결과 — 선수별 박스스코어·하이라이트 영상 보기"
    else:
        desc = f"{ctx} · {ta} vs {tb} — 경기 일정·기록·영상 보기"
    return {
        "title": _meta_text(title, 90),
        "desc": _meta_text(desc.lstrip(" ·"), 180),
        "url": f"{_SITE_URL}/?game_id={game_id}",
        "image": f"{_SITE_URL}/api/og/game/{game_id}.png",
    }


def _team_share_urls(canon: str, cat: str) -> tuple[str, str]:
    """팀 전용 페이지 공유 URL과 og:image URL(팀명·종별은 URL 인코딩)."""
    qs = "team=" + _url_quote(canon, safe="")
    if cat:
        qs += "&category=" + _url_quote(cat, safe="")
    return f"{_SITE_URL}/?{qs}", f"{_SITE_URL}/api/og/team.png?{qs}"


def _team_share_meta(team, category="") -> Optional[dict]:
    """/?team=<팀명>[&category=<종별>] 공유 미리보기용 제목·설명. 없는 팀·오염 팀명은 None(기본 메타)."""
    prof = _team_profile_data(team, category)
    if not prof:
        return None
    name, cat, rec = prof["team_name"], prof["category"], prof["record"]
    head = " · ".join(x for x in (name, cat) if x)
    if rec["games"]:
        rec_txt = f"{rec['wins']}승 {rec['losses']}패" + (f" {rec['draws']}무" if rec["draws"] else "")
        title = f"{head} | {rec_txt} (승률 {rec['win_rate']}%) — HoopStat"
        desc = f"{head} 팀 페이지 · {rec['games']}경기 {rec_txt} · 평균 {rec['avg_pts']}득점 / {rec['avg_allowed']}실점"
    else:
        title = f"{head} 팀 페이지 — HoopStat"
        desc = f"{head} 팀 페이지"
    top = (prof.get("leaders") or {}).get("pts")
    if top:
        desc += f" · 득점왕 {top['name_display']} {top['value']}점"
    desc += f" · 로스터 {prof['roster_total']}명 — 선수 기록·최근 경기·영상 보기"
    return {
        "title": _meta_text(title, 90),
        "desc": _meta_text(desc, 180),
        "url": prof["share"]["url"],
        "image": prof["share"]["og_image"],
    }


def _render_home_html(meta: Optional[dict]) -> Optional[str]:
    """index.html 템플릿의 <title>·description·og:*·twitter:*·canonical을 주어진 값으로 치환한다(모든 값 HTML 이스케이프)."""
    html_text = _load_index_template()
    if html_text is None or not meta:
        return html_text
    head_end = html_text.find("</head>")
    if head_end < 0:
        return html_text
    head, rest = html_text[:head_end], html_text[head_end:]
    for pat, tpl, key in _META_SUBS:
        val = _html_mod.escape(str(meta.get(key) or ""), quote=True)
        if val:
            head = pat.sub(lambda _m, _t=tpl, _v=val: _t.replace("{v}", _v), head, count=1)
    return head + rest


@app.get("/", response_class=HTMLResponse)
def serve_home(
    player_id: Optional[str] = None,
    game_id: Optional[str] = None,
    team: Optional[str] = None,
    category: Optional[str] = None,
):
    """홈 HTML. /?player_id=<id> · /?game_id=<id> · /?team=<팀명>[&category=<종별>] 로 들어오면 그 선수·경기·팀 정보로
    <title>·OG 메타를 바꿔 카카오톡·SNS 공유 미리보기가 맞춤형으로 뜨게 한다. (잘못된 값·조회 실패 시 기본 메타로 안전하게 폴백)"""
    meta = None
    try:
        pid = _parse_share_id(player_id if isinstance(player_id, str) else None)
        gid = _parse_share_id(game_id if isinstance(game_id, str) else None)
        if pid is not None:
            meta = _player_share_meta(pid)
        elif gid is not None:
            meta = _game_share_meta(gid)
        elif isinstance(team, str) and team.strip():
            meta = _team_share_meta(team, category if isinstance(category, str) else "")
    except Exception:
        meta = None
    html_text = _render_home_html(meta)
    if html_text is None:
        return HTMLResponse("<h3>HoopStat web_static/index.html 준비 중...</h3>")
    return HTMLResponse(html_text)


# ==================== Batch B: 카톡 공유 og:image PNG 자동 생성 · PWA(manifest / service worker) ====================
try:
    from PIL import Image as _PILImage, ImageDraw as _PILDraw, ImageFont as _PILFont
except Exception:  # Pillow 미설치 환경에서도 서버는 뜨고, 이미지는 단색 PNG로 폴백한다.
    _PILImage = _PILDraw = _PILFont = None

_OG_W, _OG_H = 1200, 630
_OG_BG = (11, 18, 32)          # #0b1220
_OG_PANEL = (19, 28, 46)
_OG_LINE = (38, 50, 74)
_OG_INK = (245, 247, 250)
_OG_INK2 = (158, 168, 186)
_OG_ACCENT = (232, 108, 44)    # #E86C2C
_OG_DARK = (8, 9, 12)
_OG_CACHE: "OrderedDict" = OrderedDict()   # 요청 경로 -> (만든 시각, PNG bytes, ttl)
_OG_CACHE_MAX = 128
_OG_CACHE_LOCK = threading.Lock()
_OG_RENDER_LOCK = threading.Lock()         # 같은 카드의 동시 캐시 미스가 중복 렌더되지 않게 직렬화
_OG_TTL_DYNAMIC = 600.0                    # 선수·경기 카드: 10분 (기록·실명 변경이 오래 남지 않게)
_OG_TTL_STATIC = 86400.0 * 30              # 대표 카드·아이콘
_OG_CC_DYNAMIC = "public, max-age=300, s-maxage=600, stale-while-revalidate=600"
_OG_CC_STATIC = "public, max-age=86400, s-maxage=86400"
_OG_CC_FALLBACK = "public, max-age=60, s-maxage=120"   # 미존재 ID → 대표 카드 폴백(신규 선수가 대표 카드로 굳지 않게 짧게)
_OG_RL_MAX = 60                            # 캐시에 없는 카드 렌더 요청: IP당 분당 60회 (캐시 히트는 제한 없음)
_RL_OG: dict[str, deque] = {}
# 한글 폰트 탐지 순서: NanumGothic → Malgun Gothic → NotoSansCJK (Cloud Run 이미지는 fonts-nanum 설치)
_OG_FONT_FAMILIES = (
    ("NanumGothic", ("NanumGothicBold.ttf", "NanumGothicExtraBold.ttf"), ("NanumGothic.ttf",)),
    ("Malgun Gothic", ("malgunbd.ttf",), ("malgun.ttf",)),
    ("NotoSansCJK", ("NotoSansCJK-Bold.ttc", "NotoSansCJKkr-Bold.otf", "NotoSansKR-Bold.otf", "NotoSansKR-Bold.ttf"),
     ("NotoSansCJK-Regular.ttc", "NotoSansCJKkr-Regular.otf", "NotoSansKR-Regular.otf", "NotoSansKR-Regular.ttf")),
)
_OG_FONT_DIRS = (
    os.path.join(BASE_DIR, "web_static", "fonts"),
    "/usr/share/fonts/truetype/nanum",
    "/usr/share/fonts/opentype/noto",
    "/usr/share/fonts/truetype/noto",
    "/usr/share/fonts/noto-cjk",
    "/usr/share/fonts",
    "/usr/local/share/fonts",
    os.path.join(os.environ.get("WINDIR") or r"C:\Windows", "Fonts"),
    os.path.join(os.environ.get("LOCALAPPDATA") or "", "Microsoft", "Windows", "Fonts"),
    "/Library/Fonts",
    "/System/Library/Fonts",
)
_OG_FONT_PATHS = {"resolved": False, "family": "", "bold": None, "regular": None}
_OG_FONT_OBJS: dict = {}


def _og_resolve_fonts() -> dict:
    """설치된 한글 폰트(굵게/보통) 파일 경로를 한 번만 찾는다. 없으면 Pillow 기본 폰트로 폴백(한글은 깨질 수 있어 경고 로그)."""
    if _OG_FONT_PATHS["resolved"]:
        return _OG_FONT_PATHS

    def _find(names):
        for d in _OG_FONT_DIRS:
            for n in names:
                fp = os.path.join(d, n)
                if d and os.path.isfile(fp):
                    return fp
        return None

    for family, bold_names, regular_names in _OG_FONT_FAMILIES:
        bold, regular = _find(bold_names), _find(regular_names)
        if bold or regular:
            _OG_FONT_PATHS.update(family=family, bold=bold or regular, regular=regular or bold)
            break
    else:
        print("[WARN] og:image 한글 폰트(NanumGothic/Malgun Gothic/NotoSansCJK)를 찾지 못해 기본 폰트로 폴백합니다. 한글이 깨질 수 있습니다.")
    _OG_FONT_PATHS["resolved"] = True
    return _OG_FONT_PATHS


def _og_font(size: int, bold: bool = True):
    key = (int(size), bool(bold))
    font = _OG_FONT_OBJS.get(key)
    if font is None:
        fp = _og_resolve_fonts()["bold" if bold else "regular"]
        try:
            font = _PILFont.truetype(fp, int(size)) if fp else None
        except Exception:
            font = None
        if font is None:
            try:
                font = _PILFont.load_default(int(size))
            except TypeError:  # 구버전 Pillow
                font = _PILFont.load_default()
        _OG_FONT_OBJS[key] = font
    return font


def _og_clean(v) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", str(v if v is not None else ""))).strip()


def _og_fit(draw, text: str, max_w: int, size: int, min_size: int, bold: bool = True):
    """max_w 안에 들어가도록 글자 크기를 줄이고, 최소 크기에서도 넘치면 말줄임(…)한다. (글꼴, 최종 문자열, 폭)을 돌려준다."""
    text = _og_clean(text)
    cur = int(size)
    while True:
        font = _og_font(cur, bold)
        width = draw.textlength(text, font=font)
        if width <= max_w or cur <= min_size:
            break
        cur = max(min_size, cur - 4)
    if width > max_w:
        while len(text) > 1 and draw.textlength(text + "…", font=font) > max_w:
            text = text[:-1].rstrip()
        text += "…"
        width = draw.textlength(text, font=font)
    return font, text, width


def _og_ball(size: int, pad_ratio: float = 0.0, bg=None):
    """HoopStat 농구공 로고(주황 원 + 검은 솔기). 4배 슈퍼샘플링 후 축소해 가장자리를 매끈하게 만든다."""
    ss = 4
    big = size * ss
    img = _PILImage.new("RGBA", (big, big), (bg + (255,)) if bg else (0, 0, 0, 0))
    d = _PILDraw.Draw(img)
    pad = int(big * pad_ratio)
    x0, y0, x1, y1 = pad, pad, big - pad - 1, big - pad - 1
    dia = x1 - x0
    lw = max(2, int(dia * 0.055))
    d.ellipse((x0, y0, x1, y1), fill=_OG_ACCENT)
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    d.line((cx, y0, cx, y1), fill=_OG_DARK, width=lw)
    d.line((x0, cy, x1, cy), fill=_OG_DARK, width=lw)
    off = int(dia * 0.72)
    d.arc((x0 - off, y0, x1 - off, y1), -62, 62, fill=_OG_DARK, width=lw)
    d.arc((x0 + off, y0, x1 + off, y1), 118, 242, fill=_OG_DARK, width=lw)
    # 원 바깥으로 삐져나온 솔기를 잘라 낸다
    mask = _PILImage.new("L", (big, big), 0)
    _PILDraw.Draw(mask).ellipse((x0, y0, x1, y1), fill=255)
    out = _PILImage.new("RGBA", (big, big), (bg + (255,)) if bg else (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    return out.resize((size, size), _PILImage.LANCZOS)


def _og_png(img) -> bytes:
    import io
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _og_plain_png(width: int, height: int, rgb=_OG_BG) -> bytes:
    """Pillow가 없을 때 쓰는 단색 PNG(순수 파이썬). 공유 미리보기·앱 아이콘이 깨진 이미지로 뜨는 것만 막는다."""
    import struct
    import zlib

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    row = b"\x00" + bytes(rgb) * width
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(row * height, 9))
        + chunk(b"IEND", b"")
    )


def _og_canvas():
    """공통 바탕: 다크 네이비 + 우측 대형 농구공 워터마크 + 상단 브랜드 줄 + 하단 주황 띠."""
    img = _PILImage.new("RGB", (_OG_W, _OG_H), _OG_BG)
    ball = _og_ball(560)
    faint = _PILImage.new("RGBA", ball.size, (0, 0, 0, 0))
    faint = _PILImage.blend(faint, ball, 0.10)
    img.paste(faint, (_OG_W - 400, _OG_H - 430), faint)
    d = _PILDraw.Draw(img)
    logo = _og_ball(64)
    img.paste(logo, (64, 48), logo)
    d.text((142, 80), "HoopStat", font=_og_font(40, True), fill=_OG_INK, anchor="lm")
    brand_w = d.textlength("HoopStat", font=_og_font(40, True))
    d.text((142 + brand_w + 18, 82), "대한민국 농구 기록실", font=_og_font(24, False), fill=_OG_INK2, anchor="lm")
    d.text((_OG_W - 64, 82), "hoopstat.web.app", font=_og_font(24, True), fill=_OG_ACCENT, anchor="rm")
    d.rectangle((0, _OG_H - 10, _OG_W, _OG_H), fill=_OG_ACCENT)
    return img, d


def _og_pill(d, x: int, y: int, text: str, size: int = 26, fill=_OG_ACCENT, ink=_OG_DARK, max_w: int = 700) -> int:
    font, text, width = _og_fit(d, text, max_w - 44, size, 18, True)
    h = size + 26
    d.rounded_rectangle((x, y, x + width + 44, y + h), radius=h // 2, fill=fill)
    d.text((x + 22, y + h // 2), text, font=font, fill=ink, anchor="lm")
    return int(x + width + 44)


def _og_render_default() -> bytes:
    img, d = _og_canvas()
    d.text((64, 250), "한국 농구의 모든 순간을", font=_og_font(76, True), fill=_OG_INK, anchor="lm")
    d.text((64, 346), "기록하다", font=_og_font(76, True), fill=_OG_ACCENT, anchor="lm")
    d.text((64, 438), "초 · 중 · 고 · 대학 · 동호회 경기 결과와 선수별 기록", font=_og_font(32, False), fill=_OG_INK2, anchor="lm")
    x = 64
    for label in ("경기 기록", "선수 순위", "샷차트", "하이라이트 영상"):
        x = _og_pill(d, x, 500, label, size=24, fill=_OG_PANEL, ink=_OG_INK, max_w=320) + 12
    return _og_png(img)


def _og_fmt_num(v) -> str:
    try:
        return f"{float(v):.1f}"
    except (TypeError, ValueError):
        return "-"


def _og_render_player(p: dict) -> bytes:
    """선수 스탯카드. 이름 표시는 공유 메타(_player_share_meta)와 같은 Phase 3 규칙(_shows_real_name)을 쓴다."""
    p = _apply_real_name(dict(p))
    jersey = _og_clean(p.get("jersey_no"))
    has_jersey = bool(jersey) and jersey not in ("미상", "벤치", "팀")
    team = db.clean_team_display_name(_og_clean(p.get("team_name"))) or "소속 미상"
    cat = _og_clean(p.get("category"))
    if _shows_real_name(p.get("real_name"), jersey, p.get("is_name_public")):
        who = _og_clean(p.get("real_name"))
    else:
        who = f"#{jersey} 선수" if has_jersey else "선수"
    try:
        badge = (_peer_percentiles(p) or {}).get("badge") or ""
    except Exception:
        badge = ""
    try:
        gp = int(p.get("games_played") or 0)
    except (TypeError, ValueError):
        gp = 0

    img, d = _og_canvas()
    x = 64
    if has_jersey:
        jfont, jtext, jw = _og_fit(d, f"#{jersey}", 230, 104, 56, True)
        d.text((x, 232), jtext, font=jfont, fill=_OG_ACCENT, anchor="lm")
        x = int(x + jw + 30)
    nfont, ntext, _nw = _og_fit(d, who, _OG_W - 64 - x, 96, 48, True)
    d.text((x, 228), ntext, font=nfont, fill=_OG_INK, anchor="lm")
    sub = " · ".join(v for v in (team, cat, f"{gp}경기 출전" if gp else "") if v)
    sfont, stext, _sw = _og_fit(d, sub, _OG_W - 128, 34, 22, False)
    d.text((64, 322), stext, font=sfont, fill=_OG_INK2, anchor="lm")
    if badge:
        _og_pill(d, 64, 358, badge, size=28)

    stats = (
        ("평균 득점", _og_fmt_num(_peer_value(p, "ppg", "total_pts"))),
        ("리바운드", _og_fmt_num(_peer_value(p, "rpg", "reb"))),
        ("어시스트", _og_fmt_num(_peer_value(p, "apg", "ast"))),
        ("공헌도", _og_fmt_num(_peer_value(p, "eff_pg", "eff"))),
    )
    gap, box_w, top, bottom = 20, (_OG_W - 128 - 60) // 4, 436, 590
    for i, (label, value) in enumerate(stats):
        bx = 64 + i * (box_w + gap)
        d.rounded_rectangle((bx, top, bx + box_w, bottom), radius=20, fill=_OG_PANEL, outline=_OG_LINE, width=2)
        d.text((bx + 26, top + 36), label, font=_og_font(24, False), fill=_OG_INK2, anchor="lm")
        vfont, vtext, _vw = _og_fit(d, value, box_w - 52, 68, 40, True)
        d.text((bx + 26, top + 102), vtext, font=vfont, fill=_OG_ACCENT if i == 0 else _OG_INK, anchor="lm")
    return _og_png(img)


@app.get("/api/config/public")
def api_public_config(response: Response):
    response.headers["Cache-Control"] = "public, max-age=300"
    return {"kakao_js_key": os.environ.get("HOOPSTAT_KAKAO_JS_KEY", "").strip()}


def _og_game_potg(game_id: int):
    # OG 캐시 미스 때만 상세 화면과 같은 실명·수훈선수 기준을 적용한다.
    try:
        _, players = db.get_game_player_stats(game_id, include_unknown=True)
        for player in players:
            _apply_real_name(player)
        return hs_story.pick_potg(players)
    except Exception as exc:
        print(f"[OG] POTG 조회 실패 game={game_id}: {exc!r}", flush=True)
        return None


def _og_render_game(g: dict) -> bytes:
    """경기 카드: 대회명 · 날짜 · 종별 · 홈팀 vs 원정팀 최종 스코어."""
    ta = db.clean_team_display_name(_og_clean(g.get("team_a"))) or "A팀"
    tb = db.clean_team_display_name(_og_clean(g.get("team_b"))) or "B팀"
    try:
        sa, sb = int(g.get("score_a") or 0), int(g.get("score_b") or 0)
    except (TypeError, ValueError):
        sa = sb = 0
    has_score = (sa + sb) > 0
    tour = _og_clean(g.get("tournament")) or "농구 경기"
    ctx = " · ".join(v for v in (_og_clean(g.get("game_date")), _og_clean(g.get("category")), _og_clean(g.get("round_label"))) if v)

    img, d = _og_canvas()
    tfont, ttext, _tw = _og_fit(d, tour, _OG_W - 128, 50, 30, True)
    d.text((64, 178), ttext, font=tfont, fill=_OG_INK, anchor="lm")
    if ctx:
        cfont, ctext, _cw = _og_fit(d, ctx, _OG_W - 128, 30, 22, False)
        d.text((64, 236), ctext, font=cfont, fill=_OG_INK2, anchor="lm")

    star = _og_game_potg(g["id"])
    offset = 36 if star else 0
    d.rounded_rectangle((64, 286 - offset // 2, _OG_W - 64, 580 - offset), radius=28, fill=_OG_PANEL, outline=_OG_LINE, width=2)
    mid_x, name_w = _OG_W // 2, 330
    left_cx, right_cx = 64 + 36 + name_w // 2, _OG_W - 64 - 36 - name_w // 2
    a_win, b_win = has_score and sa > sb, has_score and sb > sa
    for cx, name, role, win in ((left_cx, ta, "HOME", a_win), (right_cx, tb, "AWAY", b_win)):
        d.text((cx, 336 - offset), role, font=_og_font(22, True), fill=_OG_ACCENT if win else _OG_INK2, anchor="mm")
        nfont, ntext, _nw = _og_fit(d, name, name_w, 50, 28, True)
        d.text((cx, 420 - offset), ntext, font=nfont, fill=_OG_INK if (win or not has_score or sa == sb) else _OG_INK2, anchor="mm")
        if win:
            wfont = _og_font(24, True)
            ww = d.textlength("WIN", font=wfont)
            d.rounded_rectangle((cx - ww / 2 - 18, 486 - offset, cx + ww / 2 + 18, 530 - offset), radius=22, fill=_OG_ACCENT)
            d.text((cx, 508 - offset), "WIN", font=wfont, fill=_OG_DARK, anchor="mm")
    if has_score:
        sfont = _og_font(108, True)
        d.text((mid_x - 34, 424 - offset), str(sa), font=sfont, fill=_OG_ACCENT if a_win else _OG_INK, anchor="rm")
        d.text((mid_x, 416 - offset), ":", font=_og_font(84, True), fill=_OG_INK2, anchor="mm")
        d.text((mid_x + 34, 424 - offset), str(sb), font=sfont, fill=_OG_ACCENT if b_win else _OG_INK, anchor="lm")
        d.text((mid_x, 520 - offset), "최종 스코어", font=_og_font(24, False), fill=_OG_INK2, anchor="mm")
    else:
        d.text((mid_x, 424 - offset), "VS", font=_og_font(96, True), fill=_OG_ACCENT, anchor="mm")
        d.text((mid_x, 520 - offset), "경기 일정 · 기록", font=_og_font(24, False), fill=_OG_INK2, anchor="mm")
    if star:
        d.rounded_rectangle((64, 556, 196, 608), radius=14, fill=_OG_ACCENT)
        d.text((130, 582), "POTG", font=_og_font(28), fill=_OG_DARK, anchor="mm")
        stats = f"{star['pts']}점  ·  {star['reb']}리바운드  ·  {star['ast']}어시스트"
        font = _og_font(28)
        d.text((1136, 582), stats, font=font, fill=_OG_ACCENT, anchor="rm")
        label = f"{star['name_display']}  ·  {star['team_name']}"
        name_font, label, _ = _og_fit(d, label, 880 - d.textlength(stats, font=font), 32, 20)
        d.text((218, 582), label, font=name_font, fill=_OG_INK, anchor="lm")
    return _og_png(img)


def _og_render_team(prof: dict) -> bytes:
    """팀 카드: 팀명 · 종별 · 지역 + 전적/승률/평균 득점/평균 실점 + 팀 내 득점왕."""
    name = _og_clean(prof.get("team_name")) or "팀"
    cat = _og_clean(prof.get("category"))
    region = _og_clean(prof.get("region_full"))
    rec = prof.get("record") or {}
    games = int(rec.get("games") or 0)

    img, d = _og_canvas()
    x = 64
    if cat:
        _og_pill(d, x, 150, cat, size=24, max_w=520)
    nfont, ntext, _nw = _og_fit(d, name, _OG_W - 128, 96, 48, True)
    d.text((64, 262), ntext, font=nfont, fill=_OG_INK, anchor="lm")
    sub = " · ".join(v for v in (region, f"{games}경기" if games else "", f"로스터 {int(prof.get('roster_total') or 0)}명") if v)
    sfont, stext, _sw = _og_fit(d, sub, _OG_W - 128, 32, 22, False)
    d.text((64, 340), stext, font=sfont, fill=_OG_INK2, anchor="lm")
    top = (prof.get("leaders") or {}).get("pts")
    if top:
        who = _og_clean(top.get("name_display"))
        if who in ("", "미등록", "-"):
            who = f"#{_og_clean(top.get('jersey_no'))}"
        d.text((64, 392), f"득점왕 {who} · 평균 {_og_fmt_num(top.get('value'))}점", font=_og_font(28, True), fill=_OG_ACCENT, anchor="lm")

    rec_txt = f"{int(rec.get('wins') or 0)}승 {int(rec.get('losses') or 0)}패" if games else "-"
    stats = (
        ("전적", rec_txt),
        ("승률", f"{_og_fmt_num(rec.get('win_rate'))}%" if games else "-"),
        ("평균 득점", _og_fmt_num(rec.get("avg_pts")) if games else "-"),
        ("평균 실점", _og_fmt_num(rec.get("avg_allowed")) if games else "-"),
    )
    gap, box_w, top_y, bottom = 20, (_OG_W - 128 - 60) // 4, 436, 590
    for i, (label, value) in enumerate(stats):
        bx = 64 + i * (box_w + gap)
        d.rounded_rectangle((bx, top_y, bx + box_w, bottom), radius=20, fill=_OG_PANEL, outline=_OG_LINE, width=2)
        d.text((bx + 26, top_y + 36), label, font=_og_font(24, False), fill=_OG_INK2, anchor="lm")
        vfont, vtext, _vw = _og_fit(d, value, box_w - 52, 64, 34, True)
        d.text((bx + 26, top_y + 102), vtext, font=vfont, fill=_OG_ACCENT if i == 0 else _OG_INK, anchor="lm")
    return _og_png(img)


def _og_render_icon(size: int) -> bytes:
    """PWA 앱 아이콘(다크 바탕 + 농구공). 공은 가운데 60% 안에 두어 maskable 안전 영역을 지킨다."""
    return _og_png(_og_ball(size, pad_ratio=0.2, bg=_OG_BG))


def _og_cache_peek(key: str) -> Optional[bytes]:
    with _OG_CACHE_LOCK:
        item = _OG_CACHE.get(key)
        if item is None:
            return None
        if (time.time() - item[0]) < item[2]:
            _OG_CACHE.move_to_end(key)
            return item[1]
        del _OG_CACHE[key]
    return None


def _og_cached(key: str, ttl: float, render, fallback_size=(_OG_W, _OG_H)) -> bytes:
    """LRU 메모리 캐시(최대 128장). 렌더 실패·Pillow 미설치 시에는 단색 PNG로 폴백해 항상 유효한 PNG를 돌려준다."""
    data = _og_cache_peek(key)
    if data is not None:
        return data
    with _OG_RENDER_LOCK:
        data = _og_cache_peek(key)
        if data is not None:
            return data
        try:
            if _PILImage is None:
                raise RuntimeError("Pillow not installed")
            data = render()
        except Exception as exc:
            print(f"[WARN] og:image 렌더 실패({key}): {exc!r}")
            data, ttl = _og_plain_png(*fallback_size), 60.0
        with _OG_CACHE_LOCK:
            _OG_CACHE[key] = (time.time(), data, float(ttl))
            _OG_CACHE.move_to_end(key)
            while len(_OG_CACHE) > _OG_CACHE_MAX:
                _OG_CACHE.popitem(last=False)
    return data


def _og_response(data: bytes, cache_control: str) -> Response:
    return Response(content=data, media_type="image/png", headers={"Cache-Control": cache_control})


def _og_default_bytes() -> bytes:
    return _og_cached("/api/og/default.png", _OG_TTL_STATIC, _og_render_default)


@app.get("/api/og/default.png")
def api_og_default():
    """HoopStat 공식 대표 공유 이미지(1200×630)."""
    return _og_response(_og_default_bytes(), _OG_CC_STATIC)


@app.get("/api/og/icon-192.png")
def api_og_icon_192():
    return _og_response(_og_cached("/api/og/icon-192.png", _OG_TTL_STATIC, lambda: _og_render_icon(192), (192, 192)), _OG_CC_STATIC)


@app.get("/api/og/icon-512.png")
def api_og_icon_512():
    return _og_response(_og_cached("/api/og/icon-512.png", _OG_TTL_STATIC, lambda: _og_render_icon(512), (512, 512)), _OG_CC_STATIC)


@app.get("/api/og/player/{player_id}.png")
def api_og_player(player_id: str):
    """선수 스탯카드 공유 이미지. 미존재·허니팟·잘못된 ID는 대표 카드로 폴백한다(미리보기가 깨진 이미지로 뜨지 않게 항상 200).
    선수 요약은 인메모리 기본 캐시만 읽고, 폴백은 ID별로 캐시에 쌓지 않아 임의 ID 대량 요청이 캐시를 밀어내지 못한다."""
    pid = _parse_share_id(player_id)
    p = None
    if pid is not None and pid not in _CANARY_PLAYER_IDS:
        try:
            p = _get_player_stats_map_base().get(pid)
        except Exception:
            p = None
    if not p:
        return _og_response(_og_default_bytes(), _OG_CC_FALLBACK)
    return _og_response(_og_cached(f"/api/og/player/{pid}.png", _OG_TTL_DYNAMIC, lambda: _og_render_player(p)), _OG_CC_DYNAMIC)


@app.get("/api/og/game/{game_id}.png")
def api_og_game(game_id: str):
    """경기 결과 공유 이미지. 미존재·허니팟·잘못된 ID는 대표 카드로 폴백한다."""
    gid = _parse_share_id(game_id)
    g = None
    if gid is not None and gid not in _CANARY_GAME_IDS:
        try:
            g = next((x for x in _get_all_games_base() if x.get("id") == gid), None)
        except Exception:
            g = None
    if not g:
        return _og_response(_og_default_bytes(), _OG_CC_FALLBACK)
    return _og_response(_og_cached(f"/api/og/game/{gid}.png", _OG_TTL_DYNAMIC, lambda: _og_render_game(g)), _OG_CC_DYNAMIC)


def _og_team_key(canon: str, cat: str) -> str:
    return f"/api/og/team.png?team={canon}&category={cat}"


@app.get("/api/og/team.png")
def api_og_team(team: str = "", category: str = ""):
    """팀 전용 페이지 공유 이미지. 없는 팀·오염 팀명은 대표 카드로 폴백한다(폴백은 캐시에 쌓지 않음)."""
    prof = None
    try:
        prof = _team_profile_data(team, category)
    except Exception:
        prof = None
    if not prof:
        return _og_response(_og_default_bytes(), _OG_CC_FALLBACK)
    key = _og_team_key(prof["team_name"], prof["category"] if prof["category_filtered"] else "")
    return _og_response(_og_cached(key, _OG_TTL_DYNAMIC, lambda: _og_render_team(prof)), _OG_CC_DYNAMIC)


@app.get("/manifest.json")
def pwa_manifest():
    """PWA 웹 앱 매니페스트(홈 화면 앱 설치)."""
    path = os.path.join(STATIC_DIR, "manifest.json")
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="manifest not found")
    return FileResponse(path, media_type="application/manifest+json", headers={"Cache-Control": "public, max-age=600, s-maxage=3600"})


@app.get("/sw.js")
def pwa_service_worker():
    """서비스 워커는 사이트 전체(scope '/')를 맡아야 하므로 /static/ 이 아닌 루트 경로에서 내려준다. 항상 최신본을 확인하게 no-cache."""
    path = os.path.join(STATIC_DIR, "sw.js")
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="service worker not found")
    return FileResponse(path, media_type="application/javascript; charset=utf-8", headers={"Cache-Control": "no-cache, max-age=0"})


_SITEMAP_MAX_GAMES = 3000
_SITEMAP_MAX_PLAYERS = 5000
_SITEMAP_MAX_TEAMS = 1000
_SITEMAP_TEAM_MIN_GAMES = 3     # (팀, 종별)별로 점수가 기록된 경기가 이만큼 있어야 사이트맵에 올린다


def _sitemap_team_urls(today: str) -> list[tuple]:
    """상위 활성 팀의 팀 전용 페이지 URL. 팀 인덱스(캐시)만 사용(DB 조회 0회).
    동명 타 종별 팀이 섞이지 않게 (팀, 종별) 쌍마다 따로 내고, 오염 팀명(대회명이 팀명으로 들어간 행)은 뺀다."""
    date_re = re.compile(r"\d{4}-\d{2}-\d{2}")
    pairs = []
    for canon, ent in _get_team_index().items():
        if not canon or len(canon) > 80 or db.is_malformed_tournament_team(canon):
            continue
        per_cat: dict[str, list] = {}
        for g, _side in ent["games"]:
            cat = str(g.get("category") or "").strip()
            try:
                scored = (int(g.get("score_a") or 0) + int(g.get("score_b") or 0)) > 0
            except (TypeError, ValueError):
                scored = False
            if not cat or not scored:
                continue
            slot = per_cat.setdefault(cat, [0, ""])
            slot[0] += 1
            d = str(g.get("game_date") or "")[:10]
            if date_re.fullmatch(d) and today >= d > slot[1]:
                slot[1] = d
        for cat, (n, last) in per_cat.items():
            if n >= _SITEMAP_TEAM_MIN_GAMES:
                pairs.append((n, last, canon, cat))
    pairs.sort(key=lambda x: (-x[0], x[2], x[3]))
    return [(_team_share_urls(canon, cat)[0], last, "weekly", "0.6") for _n, last, canon, cat in pairs[:_SITEMAP_MAX_TEAMS]]


@app.get("/sitemap.xml")
def sitemap_xml():
    """검색엔진용 사이트맵: 홈 + 주요 경기(분석 완료 우선·최신순) + 주요 선수(출전 경기 많은 순) + 상위 활성 팀 전용 페이지 URL."""
    cached = _cache_get("__sitemap_xml__")
    if cached is None:
        esc = _html_mod.escape
        today = _kst_today_str()
        date_re = re.compile(r"\d{4}-\d{2}-\d{2}")
        urls = [(f"{_SITE_URL}/", today, "daily", "1.0")]
        games = [
            g for g in _get_all_games_base()
            if g.get("id") not in _CANARY_GAME_IDS
            and not db.is_malformed_tournament_team(str(g.get("team_a") or ""))
            and not db.is_malformed_tournament_team(str(g.get("team_b") or ""))
        ]
        games.sort(key=lambda g: (int(g.get("event_count") or 0) > 0, str(g.get("game_date") or ""), int(g.get("id") or 0)), reverse=True)
        for g in games[:_SITEMAP_MAX_GAMES]:
            d = str(g.get("game_date") or "")
            lastmod = d if date_re.fullmatch(d) and d <= today else ""
            urls.append((f"{_SITE_URL}/?game_id={int(g['id'])}", lastmod, "weekly", "0.7"))
        players = [
            (pid, p) for pid, p in _get_player_stats_map_base().items()
            if pid not in _CANARY_PLAYER_IDS
            and str(p.get("jersey_no") or "") not in ("미상", "벤치", "팀", "")
            and int(p.get("games_played") or 0) >= 1
            and not db.is_malformed_tournament_team(str(p.get("team_name") or ""))
        ]
        players.sort(key=lambda kv: (-int(kv[1].get("games_played") or 0), -float(kv[1].get("total_pts") or 0), kv[0]))
        for pid, _p in players[:_SITEMAP_MAX_PLAYERS]:
            urls.append((f"{_SITE_URL}/?player_id={int(pid)}", "", "weekly", "0.6"))
        try:
            urls.extend(_sitemap_team_urls(today))
        except Exception:
            pass  # 팀 URL 생성이 실패해도 홈·경기·선수 사이트맵은 그대로 내보낸다
        parts = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
        for loc, lastmod, freq, prio in urls:
            item = f"<url><loc>{esc(loc)}</loc>"
            if lastmod:
                item += f"<lastmod>{esc(lastmod)}</lastmod>"
            item += f"<changefreq>{freq}</changefreq><priority>{prio}</priority></url>"
            parts.append(item)
        parts.append("</urlset>")
        cached = _cache_set("__sitemap_xml__", "\n".join(parts) + "\n", _CACHE_SHORT_TTL_SEC)
    return Response(content=cached, media_type="application/xml; charset=utf-8")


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
    # C7: 시즌 연도는 KST 올해로 자동 전환. 새해 초처럼 올해 5경기 이상 선수가 아직 부족하면 직전 시즌으로 폴백한다.
    cur_season = _season_year()
    top_season = cur_season
    conn = db.get_connection()
    try:
        top_rows = []
        for _yr in (cur_season, cur_season - 1):
            top_rows = conn.execute(
                """
                SELECT payload_json FROM player_summary_cache
                WHERE period = ? AND games_played >= 5
                ORDER BY ppg DESC, games_played DESC
                LIMIT 40
                """,
                (str(_yr),),
            ).fetchall()
            if len(top_rows) >= 3:
                top_season = _yr
                break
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
            _attach_pro_badge(_apply_real_name(_json.loads(r["payload_json"])))
            for r in top_rows
        ]
        players_2026 = [
            p for p in players_2026
            if not p.get("pro_badge")
            and p.get("jersey_no") not in ("미상", "벤치", "팀")
            and int(p.get("games_played") or 0) >= 5
        ]
    else:
        players_2026 = []
        for _yr in (cur_season, cur_season - 1):
            players_2026 = [
                _attach_pro_badge(_apply_real_name(p))
                for p in db.get_player_stats_summary(include_unknown=False, sort_by="득점순", rank_mode="평균", season_filter=str(_yr), min_games=5)[:20]
            ]
            players_2026 = [p for p in players_2026 if not p.get("pro_badge")]
            if len(players_2026) >= 3:
                top_season = _yr
                break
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

    # W1: 상단 스코어 띠에는 점수가 있는 최근 경기를 싣는다(분석 대기 0:0 경기만 줄줄이 보이던 첫 화면 개선).
    #     점수 있는 경기가 4건도 안 되는 초기 상태에서는 예전처럼 최신 경기 8건을 그대로 보여 준다.
    def _has_score(g: dict) -> bool:
        try:
            return (int(g.get("score_a") or 0) + int(g.get("score_b") or 0)) > 0
        except (TypeError, ValueError):
            return False

    scored_games = [g for g in games if _has_score(g)][:8]
    ticker_games = scored_games if len(scored_games) >= 4 else games[:8]

    return _cache_set("overview", {
        "kpi": {
            "tournaments": len(tours),
            "games": len(games),
            "players": players_cnt,
            "events": events_cnt,
            "teams": len(teams),
        },
        "ticker": ticker_games,
        "recent_analyzed": recent_analyzed,
        "top_scorers": players_2026[:8],
        "season": {"current": cur_season, "top_scorers_season": top_season, "today": _kst_today_str()},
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
    q: str = "",
):
    # D4: 프론트가 q로 보내든 query로 보내든 같은 검색어로 처리한다(query 우선).
    # 내부 직접 호출(캐시 예열) 시 FastAPI 기본값 객체가 넘어오지 않도록 문자열로 정규화한다.
    query = (query if isinstance(query, str) else "").strip() or (q if isinstance(q, str) else "").strip()
    limit = max(1, min(50, int(limit or 8)))
    # D7: offset을 500에서 자르면 500건 이후 "더보기"가 같은 페이지를 반복한다 → 상한을 사실상 제거(음수만 방어).
    offset = max(0, min(_MAX_PAGE_OFFSET, int(offset or 0)))
    tour_limit = max(1, min(50, int(tour_limit or 6)))
    tour_offset = max(0, min(_MAX_PAGE_OFFSET, int(tour_offset or 0)))
    today_str = _kst_today_str()
    ckey = ("games", sido, category, query, date or "", format, year, limit, offset, tour_limit, tour_offset, today_str)
    # 깊은 페이지는 캐시 키만 늘리므로(400개 초과 시 오래된 검색 키가 LRU로 밀려남) 앞쪽 페이지만 캐시한다.
    cacheable = offset <= _CACHEABLE_PAGE_OFFSET and tour_offset <= _CACHEABLE_PAGE_OFFSET
    cached = _cache_get(ckey) if cacheable else None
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
            or str(g.get("game_date") or "").startswith(q_low)  # 안내 문구대로 '2026-12' 같은 날짜 검색 지원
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
            short = re.sub(r"^(20\d\d\s*|제\d+회\s*|하나은행\s*|자연치유도시제천\s*|하늘내린인제\s*)", "", tn).strip()
            tmap[tn] = {"tournament": tn, "short": short[:12], "count": 0, "category": g["category"]}
        tmap[tn]["count"] += 1
    dates_sorted = sorted(date_counts.items(), key=lambda x: x[0], reverse=True)
    date_tours_out = {
        d: sorted(tmap.values(), key=lambda x: -x["count"])[:3]
        for d, tmap in date_tours.items()
    }
    tournaments = [dict(t) for t in _get_all_tournaments_base()]
    matched_t = {g["tournament"] for g in all_filtered}
    if sido != "전체" or category != "전체" or query or format != "전체" or year != "전체":
        tournaments = [t for t in tournaments if t["tournament"] in matched_t]
    for t in tournaments:
        t["categories"] = db.sort_categories(t["categories"])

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
        # 폴백 일정은 종료일(_end)이 KST 오늘 이후인 것만 노출한다(이미 지난 대회가 "예정"으로 남지 않게).
        _fallback = [
            {"date": "2026-12-19 ~ 12-20", "_end": "2026-12-20", "tournament": "2026 KBA 디비전리그 전국 왕중왕전", "category": "동호회", "status": "예정"},
            {"date": "2027-01-23 ~ 01-31", "_end": "2027-01-31", "tournament": "2027 춘계 한국초등학교농구연맹전", "category": "초등부", "status": "접수예정"},
        ]
        upcoming_schedule = [
            {k: v for k, v in it.items() if k != "_end"} for it in _fallback if it["_end"] >= today_str
        ]

    page_games = games[offset : offset + limit]
    page_tours = tournaments[tour_offset : tour_offset + tour_limit]
    # 달력 전송량 경량화: 최근 90개 경기일만 date_tournaments 포함 (3년치 전체 300KB 전송 제거!)
    recent_dates_set = {d for d, _ in dates_sorted[:90]}
    compact_date_tours = {d: v for d, v in date_tours_out.items() if d in recent_dates_set}
    result = {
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
    }
    return _cache_set(ckey, result) if cacheable else result


@app.get("/api/tournaments/bracket")
def api_tournament_bracket(tournament: str, category: str = "전체"):
    """특정 대회의 종별·일자별 대진표 매치업을 반환한다."""
    ckey = ("bracket", tournament, category)
    cached = _cache_get(ckey)
    if cached is not None:
        return cached
    # 기존 코드는 db.get_filtered_games(category_filter=...)라는 없는 인자를 넘겨 항상 500이 났다.
    # 인메모리 기본 경기 목록(placeholder 제외 완료)에서 대회명·종별로 걸러 DB 전체 스캔 없이 응답한다.
    all_g = [
        g for g in _get_all_games_base()
        if g["tournament"] == tournament and (category == "전체" or g["category"] == category)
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
    return _cache_set(
        ckey,
        {"tournament": tournament, "category": category, "total_games": len(all_g), "rounds": rounds},
        _CACHE_SHORT_TTL_SEC,
    )


# ==================== Phase 5: 대회별 MVP · 베스트 5 자동 집계 ====================
_AWARDS_SKIP_JERSEYS = ("미상", "벤치", "팀", "?", "")
_AWARDS_SQL = """
    SELECT
        e.player_id AS player_id,
        COUNT(DISTINCT e.game_id) AS games_played,
        COALESCE(SUM(e.points), 0) AS total_pts,
        SUM(CASE WHEN e.event_type = '2점' THEN 1 ELSE 0 END) AS fg2,
        SUM(CASE WHEN e.event_type = '2점실패' THEN 1 ELSE 0 END) AS fg2_miss,
        SUM(CASE WHEN e.event_type = '3점' THEN 1 ELSE 0 END) AS fg3,
        SUM(CASE WHEN e.event_type = '3점실패' THEN 1 ELSE 0 END) AS fg3_miss,
        SUM(CASE WHEN e.event_type = '자유투' THEN 1 ELSE 0 END) AS ft,
        SUM(CASE WHEN e.event_type = '자유투실패' THEN 1 ELSE 0 END) AS ft_miss,
        SUM(CASE WHEN e.event_type IN ('리바운드', '공격리바운드', '수비리바운드') THEN 1 ELSE 0 END) AS reb,
        SUM(CASE WHEN e.event_type = '공격리바운드' THEN 1 ELSE 0 END) AS oreb,
        SUM(CASE WHEN e.event_type = '어시스트' THEN 1 ELSE 0 END) AS ast,
        SUM(CASE WHEN e.event_type = '스틸' THEN 1 ELSE 0 END) AS stl,
        SUM(CASE WHEN e.event_type = '블록' THEN 1 ELSE 0 END) AS blk,
        SUM(CASE WHEN e.event_type = '턴오버' THEN 1 ELSE 0 END) AS tov,
        SUM(CASE WHEN e.timestamp_sec > 0 THEN 1 ELSE 0 END) AS video_ev_cnt
    FROM events e
    WHERE e.game_id IN ({ph})
    GROUP BY e.player_id
"""
_AWARDS_SUM_KEYS = (
    "games_played", "total_pts", "fg2", "fg2_miss", "fg3", "fg3_miss", "ft", "ft_miss",
    "reb", "oreb", "ast", "stl", "blk", "tov", "video_ev_cnt",
)


def _awards_player_info(pids: list[int]) -> dict[int, dict]:
    """수상 후보 선수들의 팀·등번호·실명을 인메모리 선수 캐시에서 찾고, 캐시에 없는 선수만 단일 IN 조회로 보충한다."""
    pmap = _get_player_stats_map_base()
    info, missing = {}, []
    for pid in pids:
        p = pmap.get(pid)
        if p:
            info[pid] = p
        else:
            missing.append(pid)
    if missing:
        conn = db.get_connection()
        try:
            for i in range(0, len(missing), 900):
                chunk = missing[i:i + 900]
                rows = conn.execute(
                    "SELECT id, team_name, jersey_no, real_name, is_name_public FROM players "
                    f"WHERE id IN ({','.join('?' for _ in chunk)})",
                    chunk,
                ).fetchall()
                for r in rows:
                    info[int(r["id"])] = {
                        "team_name": r["team_name"],
                        "jersey_no": str(r["jersey_no"] or ""),
                        "real_name": str(r["real_name"] or ""),
                        "is_name_public": 1 if _is_public_flag(r["is_name_public"]) else 0,
                    }
        finally:
            conn.close()
    return info


@app.get("/api/tournaments/awards")
def api_tournament_awards(tournament: str, category: str = "전체"):
    """대회(선택: 종별)의 경기 이벤트를 선수별로 집계해 공헌도(EFF) 1위 MVP와 상위 5명(베스트 5)을 반환한다. 10분 캐시.
    순위 기준: 대회 누적 EFF → 경기당 EFF → 총 득점 → 출전 경기 수. 실명은 Phase 3 규칙(등록된 실명 전체 노출)을 따른다."""
    tournament = (tournament if isinstance(tournament, str) else "").strip()
    category = (category if isinstance(category, str) else "").strip() or "전체"
    ckey = ("awards", tournament, category)
    cached = _cache_get(ckey)
    if cached is not None:
        return cached
    # 대진표와 같은 인메모리 경기 목록(집계용 자리표시 경기 제외 완료)에서 대상 경기를 고른다 → 없는 대회명은 DB 조회 없이 끝난다.
    games = [
        g for g in _get_all_games_base()
        if g["tournament"] == tournament
        and (category == "전체" or g["category"] == category)
        and g.get("id") not in _CANARY_GAME_IDS
    ]
    gids = sorted({int(g["id"]) for g in games})
    cat_by_gid = {int(g["id"]): g.get("category") or "" for g in games}
    agg: dict[int, dict] = {}
    if gids:
        conn = db.get_connection()
        try:
            for i in range(0, len(gids), 900):  # SQLite 바인드 변수 상한 대비 청크(경기가 겹치지 않으므로 단순 합산 가능)
                chunk = gids[i:i + 900]
                rows = conn.execute(_AWARDS_SQL.format(ph=",".join("?" for _ in chunk)), chunk).fetchall()
                for r in rows:
                    a = agg.setdefault(int(r["player_id"]), dict.fromkeys(_AWARDS_SUM_KEYS, 0))
                    for k in _AWARDS_SUM_KEYS:
                        a[k] += int(r[k] or 0)
        finally:
            conn.close()

    info = _awards_player_info(sorted(agg)) if agg else {}
    cands = []
    for pid, a in agg.items():
        p = info.get(pid)
        if not p or pid in _CANARY_PLAYER_IDS:
            continue
        jersey = str(p.get("jersey_no") or "").strip()
        if jersey in _AWARDS_SKIP_JERSEYS:
            continue
        gp = int(a["games_played"] or 0)
        if gp < 1:
            continue
        row = dict(a)
        db._enrich_kbl_stats(row)  # 순위표·박스스코어와 같은 EFF 공식
        denom = max(1, gp)
        rn = str(p.get("real_name") or "").strip()
        shows = _shows_real_name(rn, jersey, p.get("is_name_public"))
        cands.append(_attach_pro_badge({
            "player_id": pid,
            "name_display": rn if shows else "미등록",
            "real_name": rn if shows else "",
            "team_name": p.get("team_name") or "",
            "jersey_no": jersey,
            "category": p.get("category") or (category if category != "전체" else ""),
            "games_played": gp,
            "total_pts": int(row["total_pts"]),
            "reb": int(row["reb"]),
            "ast": int(row["ast"]),
            "stl": int(row["stl"]),
            "blk": int(row["blk"]),
            "eff": int(row["eff"]),
            "ppg": round(row["total_pts"] / denom, 1),
            "rpg": round(row["reb"] / denom, 1),
            "apg": round(row["ast"] / denom, 1),
            "spg": round(row["stl"] / denom, 1),
            "eff_pg": round(row["eff"] / denom, 1),
        }))
    cands.sort(key=lambda x: (-x["eff"], -x["eff_pg"], -x["total_pts"], -x["games_played"], x["player_id"]))
    best5 = [{"rank": i + 1, **c} for i, c in enumerate(cands[:5])]
    result = {
        "tournament": tournament,
        "category": category,
        "total_games": len(games),
        "analyzed_games": sum(1 for g in games if int(g.get("event_count") or 0) > 0),
        "player_count": len(cands),
        "criteria": "대회 누적 공헌도(EFF) 순 · 동률 시 경기당 EFF → 총 득점",
        "categories": db.sort_categories({c for c in cat_by_gid.values() if c}),
        "mvp": best5[0] if best5 else None,
        "best5": best5,
    }
    return _cache_set(ckey, _sanitize_public(result), _CACHE_SHORT_TTL_SEC)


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
    if not _valid_row_id(game_id):
        raise HTTPException(status_code=404, detail="경기를 찾을 수 없습니다.")
    game_info, all_players = db.get_game_player_stats(game_id, include_unknown=True, sort_by=sort_by)
    if not game_info:
        raise HTTPException(status_code=404, detail="경기를 찾을 수 없습니다.")
    score_a = sum(p["total_pts"] for p in all_players if p["team_name"] == game_info["team_a"])
    score_b = sum(p["total_pts"] for p in all_players if p["team_name"] == game_info["team_b"])
    ev_score_a, ev_score_b = score_a, score_b
    # C1: 영상에서 일부 득점만 잡힌 부분 분석 경기는 공식 스코어를 우선 표시한다(점수가 반토막 나 보이지 않게).
    score_a, score_b = db.resolve_display_score(
        score_a, score_b, game_info.get("score_a_official"), game_info.get("score_b_official")
    )
    for p in all_players:
        _apply_real_name(p)
    players = all_players if include_unknown else [p for p in all_players if p["jersey_no"] not in ("미상", "벤치")]
    videos = [_public_video(v) for v in db.get_game_videos(game_id, primary_only=False)]
    has_scoresheet = bool((game_info.get("scoresheet_path") or "").strip() and os.path.exists(game_info["scoresheet_path"]))
    # W1: 허용 목록만 내보낸다(서버 파일 경로·내부 메모·등록자·등록 시각 제외). 첨부 파일 여부는 불리언으로만 알린다.
    game_public = _public_game(game_info, score_a=score_a, score_b=score_b, has_scoresheet_file=has_scoresheet)
    report = _game_report(game_info, all_players, score_a, score_b, ev_score_a, ev_score_b)
    return _sanitize_public({
        "game": game_public,
        "team_a_players": [p for p in players if p["team_name"] == game_info["team_a"]],
        "team_b_players": [p for p in players if p["team_name"] == game_info["team_b"]],
        "videos": videos,
        **report,
        "_meta": {
            "source": "HoopStat",
            "notice": "Protected under Korean Copyright Act Art. 93 & UCPA. Automated scraping prohibited.",
            "fp": _make_fp("game", game_id),
        },
    })


def _game_report(game_info: dict, all_players: list, score_a: int, score_b: int, ev_a: int, ev_b: int) -> dict:
    """W2-3: 수훈선수(POTG)·경기 스토리·쿼터별 득점 흐름. 항목마다 따로 감싸 실패해도 그 필드만 null 이고 경기 상세는 그대로 연다.
    박스스코어(이미 실명 적용됨)를 재사용하고, 쿼터 흐름만 득점 장면 집계 1회를 더 한다(득점 장면이 있을 때만)."""
    out = {"potg": None, "game_story": None, "quarter_scores": None, "quarter_meta": None}
    try:
        out["potg"] = hs_story.pick_potg(all_players)
    except Exception as exc:
        print(f"[W2] potg 계산 실패 game={game_info.get('id')}: {exc!r}", flush=True)
    if ev_a + ev_b > 0:
        try:
            rows = db.get_game_quarter_points(game_info["id"], game_info["team_a"], game_info["team_b"])
            out["quarter_scores"], out["quarter_meta"] = hs_story.quarter_flow(rows, game_info["team_a"], game_info["team_b"], ev_a, ev_b)
        except Exception as exc:
            print(f"[W2] 쿼터 흐름 계산 실패 game={game_info.get('id')}: {exc!r}", flush=True)
    try:
        out["game_story"] = hs_story.game_story(game_info, score_a, score_b, out["potg"], out["quarter_scores"])
    except Exception as exc:
        print(f"[W2] 경기 스토리 계산 실패 game={game_info.get('id')}: {exc!r}", flush=True)
    return out


@app.get("/api/games/{game_id}/scoresheet/file")
def api_game_scoresheet_file(game_id: int):
    if not _valid_row_id(game_id):
        raise HTTPException(status_code=404, detail="첨부된 기록지 파일이 없습니다.")
    conn = db.get_connection()
    try:
        row = conn.execute("SELECT scoresheet_path FROM games WHERE id = ?", (game_id,)).fetchone()
    finally:
        conn.close()
    if not row or not row["scoresheet_path"] or not os.path.exists(row["scoresheet_path"]):
        raise HTTPException(status_code=404, detail="첨부된 기록지 파일이 없습니다.")
    return FileResponse(row["scoresheet_path"], filename=os.path.basename(row["scoresheet_path"]))


# ==================== Phase 5: 같은 종별 또래 대비 백분위 (Peer Percentile) ====================
# (응답 키, 경기당 평균 필드, 누적 필드, 화면 라벨) — eff는 출전 경기 수가 다른 선수끼리 공정하게 보도록 경기당 EFF로 비교한다.
_PEER_METRICS = (
    ("ppg", "ppg", "total_pts", "득점"),
    ("rpg", "rpg", "reb", "리바운드"),
    ("apg", "apg", "ast", "어시스트"),
    ("spg", "spg", "stl", "스틸"),
    ("eff", "eff_pg", "eff", "공헌도"),
)
_PEER_SKIP_JERSEYS = ("미상", "벤치", "팀", "?", "")
_PEER_MIN_GAMES = 3        # 또래 풀·배지 대상은 3경기 이상 뛴 선수만(1경기 반짝 기록이 상위권을 차지하지 않게)
_PEER_MIN_COUNT = 10       # 또래가 이보다 적으면 배지를 만들지 않는다(표본 부족)
_PEER_AXIS_PCTL = 0.95     # 축 최대치 = 또래 95백분위(이상치 1~2명 때문에 모두가 점처럼 작아지지 않게)
_PEER_AXIS_FLOOR = {"ppg": 6.0, "rpg": 4.0, "apg": 2.0, "spg": 2.0, "eff": 8.0}
_NICE_STEPS = (1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 20, 25, 30, 35, 40, 50, 60, 80, 100)


def _nice_ceil(v: float) -> float:
    """축 눈금용 올림: 7.3 → 8, 13 → 15, 41 → 50."""
    for step in _NICE_STEPS:
        if v <= step:
            return float(step)
    return float(math.ceil(v / 50.0) * 50)


def _peer_value(p: dict, avg_key: str, total_key: str) -> float:
    try:
        if p.get(avg_key) is not None:
            return float(p.get(avg_key) or 0)
        return round(float(p.get(total_key) or 0) / max(1, int(p.get("games_played") or 0)), 1)
    except (TypeError, ValueError):
        return 0.0


def _peer_games(p: dict) -> int:
    try:
        return int(p.get("games_played") or 0)
    except (TypeError, ValueError):
        return 0


def _peer_category(p: dict) -> str:
    """또래 비교 대상이면 종별(= home_category 우선으로 정해진 category)을, 아니면 빈 문자열을 돌려준다."""
    if str(p.get("jersey_no") or "").strip() in _PEER_SKIP_JERSEYS or _peer_games(p) < 1:
        return ""
    return str(p.get("category") or "").strip()


def _get_peer_index() -> dict:
    """종별별 또래 지표 정렬 목록·축 최대치 인덱스. 이미 캐시된 선수 요약 맵만 훑어 만들며(DB 조회 0회),
    선수 맵이 새로 만들어질 때만 다시 계산한다."""
    pmap = _get_player_stats_map_base()
    cached = _cache_get("__peer_index__")
    if cached is not None and cached[0] is pmap:
        return cached[1]
    raw: dict[str, dict] = {}
    for pid, p in list(pmap.items()):
        cat = _peer_category(p)
        if not cat or _peer_games(p) < _PEER_MIN_GAMES:
            continue
        ent = raw.setdefault(cat, {"ids": set(), "vals": {m[0]: [] for m in _PEER_METRICS}})
        ent["ids"].add(pid)
        for key, avg_key, total_key, _lbl in _PEER_METRICS:
            ent["vals"][key].append(_peer_value(p, avg_key, total_key))
    index = {}
    for cat, ent in raw.items():
        svals = {k: sorted(v) for k, v in ent["vals"].items()}
        axis_max = {}
        for key, pool in svals.items():
            ref = pool[max(0, math.ceil(len(pool) * _PEER_AXIS_PCTL) - 1)] if pool else 0.0
            axis_max[key] = _nice_ceil(max(ref, _PEER_AXIS_FLOOR[key]))
        index[cat] = {"ids": frozenset(ent["ids"]), "count": len(ent["ids"]), "sorted": svals, "axis_max": axis_max}
    _cache_set("__peer_index__", (pmap, index))
    return index


def _peer_percentiles(player: dict) -> Optional[dict]:
    """선수 1명의 같은 종별 또래(3경기 이상 출전) 대비 상위 백분위(top_pct)·순위·비교 인원(peer_count)·종별 축 최대치(axis_max).
    본인이 3경기 미만이거나 또래가 10명 미만이면 수치는 주되 reliable=False·badge=""로 표시를 막는다."""
    cat = _peer_category(player)
    if not cat:
        return None
    ent = _get_peer_index().get(cat)
    in_pool = bool(ent) and player.get("player_id") in ent["ids"]
    pool_n = ent["count"] if ent else 0
    peer_count = pool_n + (0 if in_pool else 1)
    values, top_pct, rank = {}, {}, {}
    for key, avg_key, total_key, _lbl in _PEER_METRICS:
        v = _peer_value(player, avg_key, total_key)
        greater = (pool_n - bisect.bisect_right(ent["sorted"][key], v)) if ent else 0
        values[key] = v
        rank[key] = greater + 1
        top_pct[key] = max(1, min(100, math.ceil((greater + 1) * 100 / peer_count)))
    if ent:
        axis_max = dict(ent["axis_max"])
    else:
        axis_max = {k: _nice_ceil(max(values[k], _PEER_AXIS_FLOOR[k])) for k in values}
    axis_max["eff_pg"] = axis_max["eff"]   # 레이더 차트의 공헌도 축 필드명과 맞춘 별칭
    axis_max["fg_pct_val"] = 100.0
    reliable = peer_count >= _PEER_MIN_COUNT and _peer_games(player) >= _PEER_MIN_GAMES
    strengths = [(top_pct[m[0]], i, m[0], m[3]) for i, m in enumerate(_PEER_METRICS) if values[m[0]] > 0]
    best = None
    if reliable and strengths:
        b = min(strengths)
        best = {"key": b[2], "label": b[3], "top_pct": b[0], "value": values[b[2]]}
    return {
        "category": cat,
        "peer_count": peer_count,
        "min_peer_count": _PEER_MIN_COUNT,
        "min_games": _PEER_MIN_GAMES,
        "games_played": _peer_games(player),
        "reliable": reliable,
        "basis": f"통산 경기당 평균 · {_PEER_MIN_GAMES}경기 이상 출전 또래 기준 (공헌도는 경기당 EFF)",
        "values": values,
        "top_pct": top_pct,
        "rank": rank,
        "axis_max": axis_max,
        "labels": {m[0]: m[3] for m in _PEER_METRICS},
        "best": best,
        "badge": f"{cat} 또래 상위 {top_pct['eff']}%" if reliable else "",
    }


# ---- Batch C: 스탯별 전국 순위(같은 종별) — 캐시된 선수 요약 맵만 사용, 추가 DB 조회 0회 ----
_STAT_RANK_METRICS = (
    # (응답 키, 평균 필드, 합계 필드, 표시 이름, 순위 API 정렬 별칭)
    ("ppg_rank", "ppg", "total_pts", "득점", "ppg"),
    ("rpg_rank", "rpg", "reb", "리바운드", "rpg"),
    ("apg_rank", "apg", "ast", "어시스트", "apg"),
    ("spg_rank", "spg", "stl", "스틸", "spg"),
    ("bpg_rank", "bpg", "blk", "블록", "bpg"),
    ("tpm_rank", "fg3_pg", "fg3", "3점슛", "tpm"),
)
_STAT_RANK_BADGE_TOP = 20


def _get_stat_rank_index() -> dict:
    """종별별 6개 부문 경기당 평균의 오름차순 목록. 선수 맵이 새로 만들어질 때만 다시 계산한다(DB 조회 0회)."""
    pmap = _get_player_stats_map_base()
    cached = _cache_get("__stat_rank_index__")
    if cached is not None and cached[0] is pmap:
        return cached[1]
    raw: dict[str, dict] = {}
    for pid, p in list(pmap.items()):
        cat = _peer_category(p)
        if not cat or pid in _CANARY_PLAYER_IDS or _peer_games(p) < _PEER_MIN_GAMES:
            continue
        ent = raw.setdefault(cat, {"ids": set(), "vals": {m[0]: [] for m in _STAT_RANK_METRICS}})
        ent["ids"].add(pid)
        for key, avg_key, total_key, _lbl, _alias in _STAT_RANK_METRICS:
            ent["vals"][key].append(_peer_value(p, avg_key, total_key))
    index = {
        cat: {"ids": frozenset(ent["ids"]), "count": len(ent["ids"]), "sorted": {k: sorted(v) for k, v in ent["vals"].items()}}
        for cat, ent in raw.items()
    }
    _cache_set("__stat_rank_index__", (pmap, index))
    return index


def _stat_ranks(player: dict) -> Optional[dict]:
    """선수 1명의 같은 종별 내 득점·리바운드·어시스트·스틸·블록·3점슛 전국 순위(통산 경기당 평균, 3경기 이상 출전 선수 기준).
    공동 순위는 같은 등수(1·1·3위)로 매긴다. 본인이 3경기 미만이거나 해당 부문 기록이 0이면 그 부문은 None."""
    cat = _peer_category(player)
    if not cat:
        return None
    ent = _get_stat_rank_index().get(cat)
    games = _peer_games(player)
    qualified = games >= _PEER_MIN_GAMES
    in_pool = bool(ent) and player.get("player_id") in ent["ids"]
    pool_n = ent["count"] if ent else 0
    out = {
        "category": cat,
        "pool_count": pool_n + (0 if (in_pool or not qualified) else 1),
        "min_games": _PEER_MIN_GAMES,
        "games_played": games,
        "qualified": qualified,
        "badge_top": _STAT_RANK_BADGE_TOP,
        "basis": f"통산 경기당 평균 · {_PEER_MIN_GAMES}경기 이상 출전한 같은 종별 선수 기준",
        "labels": {m[0]: m[3] for m in _STAT_RANK_METRICS},
        "sort_keys": {m[0]: m[4] for m in _STAT_RANK_METRICS},
        "values": {},
    }
    for key, avg_key, total_key, _lbl, _alias in _STAT_RANK_METRICS:
        v = _peer_value(player, avg_key, total_key)
        out["values"][key] = v
        if not qualified or v <= 0:
            out[key] = None
            continue
        greater = (pool_n - bisect.bisect_right(ent["sorted"][key], v)) if ent else 0
        out[key] = greater + 1
    return out


_BRIEF_MAX_IDS = 30


@app.get("/api/players/brief")
def api_players_brief(ids: str = ""):
    """'내 선수' 즐겨찾기 빠른 보기용 초경량 요약(최대 30명). 인메모리 선수 요약 캐시만 읽어 DB 조회가 없다.
    이름 표시는 다른 공개 API와 같은 실명 규칙(_apply_real_name)을 따른다."""
    want: list[int] = []
    for tok in str(ids or "").split(","):
        pid = _parse_share_id(tok)
        if pid is not None and pid not in _CANARY_PLAYER_IDS and pid not in want:
            want.append(pid)
        if len(want) >= _BRIEF_MAX_IDS:
            break
    pmap = _get_player_stats_map_base() if want else {}
    out = []
    for pid in want:
        base_p = pmap.get(pid)
        if not base_p:
            continue
        p = _apply_real_name(dict(base_p))
        out.append({
            "player_id": pid,
            "name_display": p.get("name_display") or "미등록",
            "jersey_no": str(p.get("jersey_no") or ""),
            "team_name": p.get("team_name") or "",
            "category": p.get("category") or "",
            "games_played": _peer_games(p),
            "ppg": _peer_value(p, "ppg", "total_pts"),
            "rpg": _peer_value(p, "rpg", "reb"),
            "apg": _peer_value(p, "apg", "ast"),
            "eff_pg": _peer_value(p, "eff_pg", "eff"),
        })
    return {"players": out}


@app.get("/api/players/{player_id}")
def api_player_detail(player_id: int, request: Request, game_id: Optional[int] = None, lite: bool = False, fresh: bool = False):
    """선수 상세. 2분 TTL LRU 캐시(직렬화된 JSON) → 캐시 히트는 DB 0회.
    - lite=1 (새 프론트): events 에 has_location 을 싣고, game_id 필터가 없으면 내용이 같은 all_events_for_shot 을 생략한다(응답 절반).
      lite 없이 부르는 기존 클라이언트는 예전 응답 그대로 받는다.
    - fresh=1: 캐시를 읽지 않고 새로 계산한다(피드백 작성 직후 재조회용. 결과는 다시 캐시에 저장)."""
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
    if not _valid_row_id(player_id):
        raise HTTPException(status_code=404, detail="선수를 찾을 수 없습니다.")
    if game_id is not None and not _valid_row_id(game_id):
        game_id = None
    ckey = (int(player_id), game_id, bool(lite))
    if not fresh:
        body = _player_detail_cache_get(ckey)
        if body is not None:
            return Response(content=body, media_type="application/json", headers={"X-HS-Cache": "HIT"})
    gen = _player_detail_gen()
    payload = _build_player_detail(player_id, game_id, bool(lite))
    body = JSONResponse(content=jsonable_encoder(payload)).body
    _player_detail_cache_set(ckey, body, gen)
    return Response(content=body, media_type="application/json", headers={"X-HS-Cache": "MISS"})


def _build_player_detail(player_id: int, game_id: Optional[int], lite: bool) -> dict:
    """선수 상세 응답을 DB 연결 1개로 만든다(예전: 조회마다 연결을 따로 빌려 8회)."""
    pmap = _get_player_stats_map_base()
    base_p = pmap.get(player_id)
    if not base_p:
        # player_summary_cache 갱신 전 신규 분석 선수도 즉시 열리도록 실시간 DB 단건 조회 폴백
        base_p = _fetch_player_summary_live(player_id)
        if base_p:
            pmap[player_id] = base_p
    if not base_p:
        raise HTTPException(status_code=404, detail="선수를 찾을 수 없습니다.")
    player = _apply_real_name(dict(base_p))
    with closing(db.get_connection()) as conn:
        return _build_player_detail_with(conn, player, player_id, game_id, lite)


def _build_player_detail_with(conn, player: dict, player_id: int, game_id: Optional[int], lite: bool) -> dict:
    events = db.get_player_events(player_id, conn=conn)
    if game_id is not None:
        filtered_events = [e for e in events if e["game_id"] == game_id]
    else:
        filtered_events = events
    fb_map = db.get_feedbacks_for_player(player_id, conn=conn)

    def _has_location(ev) -> bool:
        # 반코트 샷 차트용 위치 확인 여부 (영상 분석 완료 슛만 true, 기록지 선반영은 false)
        return bool(
            (ev.get("timestamp_sec") or 0) > 0
            and ("기록지" not in str(ev.get("source") or ""))
            and ("선반영" not in str(ev.get("memo") or ""))
        )

    # 멀티앵글 자동 선택 정보 첨부
    enriched_events = []
    # P1: 이벤트마다 영상 목록을 조회하던 N+1(장면 300개 = DB 300회)을 경기 ID IN 절 단일 배치 조회로 통합
    active_gid = game_id or (filtered_events[0]["game_id"] if filtered_events else None)
    vid_gids = {ev["game_id"] for ev in filtered_events}
    if active_gid:
        vid_gids.add(active_gid)
    game_vids_cache = db.get_game_videos_batch(vid_gids, primary_only=True, conn=conn)
    for ev in filtered_events:
        gid = ev["game_id"]
        picked = db.pick_best_video_for_event(
            gid, ev["team_name"], ev.get("memo", ""), ev["youtube_id"], ev["timestamp_sec"],
            videos=game_vids_cache.get(gid, []),
        )
        enriched_events.append({
            **ev,
            **({"has_location": _has_location(ev)} if lite else {}),
            "best_youtube_id": picked["youtube_id"],
            "best_timestamp_sec": picked["timestamp_sec"],
            "best_camera_angle": picked["camera_angle"],
            "best_angle_reason": picked["reason"],
            "feedbacks": fb_map.get(ev["id"], []),
        })

    game_log = db.get_player_game_log(player_id, conn=conn)
    player["affiliations"] = [
        label for label in db.get_player_affiliations(player_id, conn=conn)
        if label["status"] in ("active", "former")
    ]
    player["play_up_games"] = db.get_play_up_games(game_log)
    season_hist = db.get_player_season_history(player_id, conn=conn)

    # 동명이인 오매칭 방지 (공개 실명 + 팀명 일치). 이름 조건은 SQL WHERE player_name = ? 로 건다(전체 풀스캔 제거).
    # (중복백넘버) 접미사가 붙은 표시 이름이 아니라 순수 이름(name_plain)으로 찾는다.
    official_name = str(player.get("name_plain") or player.get("name_display") or "")
    norm_team = "".join(str(player.get("team_name", "")).split())
    official = (
        [
            o for o in db.get_official_records(player_name=official_name, conn=conn)
            if "".join(str(o.get("team_name", "")).split()) == norm_team
        ]
        if official_name not in ("", "미등록", "-")
        else []
    )
    # KBL 유스 공식 프로필(출생연도·신장·포지션·시즌별 출전 성장 이력) 보강 조회 (14세 미만 보호: 연도만 노출)
    # (같은 연결의 마지막 조회로 둔다: 실패해도 앞선 조회 결과에 영향이 없고, 실패 시 rollback 으로 연결을 깨끗이 돌려준다)
    kbl_appearances = []
    try:
        conn_p = conn
        prow = conn_p.execute(
            "SELECT birth_year, height_cm, position_name, profile_source, kbl_player_no, is_name_public FROM players WHERE id = ?",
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
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
    angle_videos = [_public_video(v) for v in game_vids_cache.get(active_gid, [])] if active_gid else []

    # lite + game_id 필터 없음: events 가 전체 장면이고 has_location 도 들어 있으므로 all_events_for_shot 을 따로 보내지 않는다.
    # (기존 호출·경기 필터 호출은 예전처럼 전체 슛 장면을 all_events_for_shot 으로 내려준다)
    shot_events = None if (lite and game_id is None) else [{**ev, "has_location": _has_location(ev)} for ev in events]

    # Phase 5: 같은 종별 또래 대비 백분위(캐시된 선수 요약만 사용, 추가 DB 조회 없음). 실패해도 선수 상세는 그대로 연다.
    try:
        peer_pct = _peer_percentiles(player)
    except Exception:
        peer_pct = None

    # Batch C: 같은 종별 내 부문별 전국 순위(캐시된 선수 요약만 사용, 추가 DB 조회 없음)
    try:
        stat_ranks = _stat_ranks(player)
    except Exception:
        stat_ranks = None

    # W2-2·W2-4: 커리어 하이·마일스톤·최근 폼(이미 만든 game_log 만 사용, 추가 DB 조회 0회). 실패하면 그 필드만 null.
    story = _player_story(game_log, player_id)

    # B: source의 외부 AI 이름 정규화 (has_location은 원본 source로 이미 계산됨)
    return _sanitize_public({
        "player": _attach_pro_badge(player),
        "peer_percentiles": peer_pct,
        "stat_ranks": stat_ranks,
        **story,
        "events": enriched_events,
        **({} if shot_events is None else {"all_events_for_shot": shot_events}),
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
    })


_STORY_FIELDS = (("career_highs", hs_story.career_highs), ("milestones", hs_story.milestones), ("recent_form", hs_story.recent_form))


def _player_story(game_log: list, player_id: int) -> dict:
    out = {}
    for key, fn in _STORY_FIELDS:
        try:
            out[key] = fn(game_log)
        except Exception as exc:
            print(f"[W2] {key} 계산 실패 player={player_id}: {exc!r}", flush=True)
            out[key] = None
    return out


# ---- W2-1: 시즌 결산 카드 (Season Wrapped) — 10분 캐시, 선수 요약 맵 + game_log 만 사용 ----
_WRAPPED_TTL_SEC = 600.0


def _season_peer_player(player: dict, w: dict) -> dict:
    """또래 백분위 계산용: 통산 대신 그 시즌 경기당 평균을 넣은 선수 dict(종별·ID·등번호는 그대로)."""
    q = dict(player)
    q.update({"games_played": w["games"], "ppg": w["ppg"], "rpg": w["rpg"], "apg": w["apg"], "spg": w["spg"], "eff_pg": w["eff"]})
    return q


def _build_season_wrapped(player_id: int, year: Optional[int]) -> dict:
    pmap = _get_player_stats_map_base()
    base_p = pmap.get(player_id) or _fetch_player_summary_live(player_id)
    if not base_p:
        raise HTTPException(status_code=404, detail="선수를 찾을 수 없습니다.")
    player = _apply_real_name(dict(base_p))
    player.setdefault("player_id", player_id)
    with closing(db.get_connection()) as conn:
        game_log = db.get_player_game_log(player_id, conn=conn)
    if year is None:
        year = hs_story.pick_season_year(game_log, _kst_now().date())
    w = hs_story.season_wrapped(player, game_log, year)
    if w["games"]:
        try:
            peer = _peer_percentiles(_season_peer_player(player, w))
            if peer and peer.get("reliable") and peer.get("best"):
                w["peer_top_pct"] = peer["best"]["top_pct"]
                w["peer_label"] = peer["best"]["label"]
                w["peer_category"] = peer.get("category")
        except Exception as exc:
            print(f"[W2] 시즌 결산 또래 비교 실패 player={player_id}: {exc!r}", flush=True)
    w["peer_basis"] = f"{year} 시즌 경기당 평균을 같은 종별 또래(3경기 이상·10명 이상) 통산 평균과 비교" if w.get("peer_top_pct") else ""
    w["share_url"] = f"{_SITE_URL}/?player_id={player_id}&recap={year}"
    return w


@app.get("/api/players/{player_id}/season-wrapped")
def api_player_season_wrapped(player_id: int, year: Optional[int] = None):
    """🎁 시즌 결산 카드. year 가 없으면 KST 올해(1월에 올해 기록이 없으면 직전 시즌). 기록이 없는 해도 200(games=0)."""
    if player_id in _CANARY_PLAYER_IDS or not _valid_row_id(player_id):
        raise HTTPException(status_code=404, detail="선수를 찾을 수 없습니다.")
    if year is not None and not (2000 <= int(year) <= _season_year() + 1):
        raise HTTPException(status_code=400, detail="시즌 연도가 올바르지 않습니다.")
    key = ("__wrapped__", int(player_id), year)
    cached = _cache_get(key)
    if cached is not None:
        return cached
    epoch = _CACHE_EPOCH[0]
    val = _sanitize_public(_build_season_wrapped(int(player_id), year))
    if epoch == _CACHE_EPOCH[0]:
        _cache_set(key, val, _WRAPPED_TTL_SEC)
    return val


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
    """이름이 같은 다른 선수 기록(기록 합치기 추천). W1: SQLite 전용 함수를 쓰던 조회를 PostgreSQL 겸용으로 바꿨다.
    실명 규칙은 사이트 전체와 같다 — "등록된 실명은 모두 노출"이면 공개 플래그와 무관하게 같은 이름의 선수를 모두 후보로 준다."""
    if not _valid_row_id(player_id):
        raise HTTPException(status_code=404, detail="선수를 찾을 수 없습니다.")
    try:
        candidates = _player_operation(db.find_similar_players, player_id, limit, _SHOW_ALL_REAL_NAMES)
    except HTTPException:
        raise
    except Exception as exc:
        # DB 오류 원문(SQL·테이블명)을 화면에 내보내지 않는다. 원인은 서버 로그에만 남긴다.
        print(f"[HOOPSTAT] similar-players 조회 실패(player_id={player_id}): {type(exc).__name__}: {exc}", flush=True)
        raise HTTPException(status_code=503, detail="같은 이름의 선수 기록을 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.") from exc
    return {"candidates": [_apply_dup_jersey(c) for c in candidates]}


@app.post("/api/players/merge-request", status_code=201)
def api_create_merge_request(body: MergeRequestBody, request: Request):
    _require_user_or_admin(request)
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
        has_real = _shows_real_name(rn, d.get("jersey_no"), d.get("is_name_public"))
        d["name_display"] = rn if has_real else "미등록"
        d["real_name"] = rn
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


def _rank_sort_key(sort_by: str, avg: bool):
    """D3: 순위 정렬 옵션 → 정렬 키 함수. 프론트 <select id="rp-sort"> 옵션 값과 1:1로 맞춘다.
    (index.html은 '공헌도(EFF)순'을 보내므로 예전 표기 '공헌도순'도 함께 허용)"""
    def num(r, k):
        try:
            return float(r.get(k) or 0)
        except (TypeError, ValueError):
            return 0.0

    def gp(r):
        return int(r.get("games_played") or 0)

    def per_game(r, total_key, avg_key):
        if not avg:
            return num(r, total_key)
        if r.get(avg_key) is not None:
            return num(r, avg_key)
        return round(num(r, total_key) / max(1, gp(r)), 1)

    simple = {
        "득점순": ("total_pts", "ppg"),
        "리바운드순": ("reb", "rpg"),
        "어시스트순": ("ast", "apg"),
        "스틸순": ("stl", "spg"),
        "블록순": ("blk", "bpg"),
        "공헌도(EFF)순": ("eff", "eff_pg"),
        "공헌도순": ("eff", "eff_pg"),
        "3점슛순": ("fg3", "fg3_pg"),
        "파울유도순": ("fd", "fd_pg"),
    }
    if sort_by == "야투율순":
        # 시도 수가 너무 적은 선수(1/1 = 100%)가 1위가 되지 않도록 야투 시도 10개 이상을 먼저 세운다.
        # 실패 슛 기록이 없는(영상 미분석) 선수는 fg_pct_val이 0이라 자연히 뒤로 간다.
        return lambda r: (1 if num(r, "fg_att") >= _FG_PCT_MIN_ATT else 0, num(r, "fg_pct_val"), num(r, "fg_made"), gp(r))
    total_key, avg_key = simple.get(sort_by, simple["득점순"])
    # 동률일 때는 출전 경기 수가 많은 선수를 우선
    return lambda r: (per_game(r, total_key, avg_key), gp(r), num(r, "total_pts"))


_FG_PCT_MIN_ATT = 10
RANK_SORT_OPTIONS = ("득점순", "공헌도(EFF)순", "공헌도순", "야투율순", "리바운드순", "어시스트순", "스틸순", "블록순", "3점슛순", "파울유도순")
# Batch C: 부문별 6관왕 탭·외부 링크용 짧은 정렬 키(ppg·rpg·apg·spg·bpg·tpm)도 한글 옵션과 똑같이 받는다.
RANK_SORT_ALIASES = {
    "ppg": "득점순", "pts": "득점순",
    "rpg": "리바운드순", "reb": "리바운드순",
    "apg": "어시스트순", "ast": "어시스트순",
    "spg": "스틸순", "stl": "스틸순",
    "bpg": "블록순", "blk": "블록순",
    "tpm": "3점슛순", "fg3": "3점슛순", "3pm": "3점슛순",
    "eff": "공헌도(EFF)순", "fg_pct": "야투율순",
}
RANK_SORT_STAT_KEYS = {"득점순": "ppg", "리바운드순": "rpg", "어시스트순": "apg", "스틸순": "spg", "블록순": "bpg", "3점슛순": "tpm",
                       "공헌도(EFF)순": "eff", "공헌도순": "eff", "야투율순": "fg_pct", "파울유도순": "fd"}


def _recent_30d_rows(today_str: str) -> tuple[list[dict], str]:
    """C2: KST 오늘 기준 실제 최근 30일(오늘 포함, 미래 예정 경기 제외) 경기만으로 집계한 선수 스탯."""
    cutoff = (datetime.strptime(today_str, "%Y-%m-%d") - timedelta(days=30)).strftime("%Y-%m-%d")
    base_key = ("__psc__", "30d", today_str)
    rows = _cache_get(base_key)
    if rows is None:
        rows = [
            _attach_pro_badge(_apply_real_name(r))
            for r in db.get_player_stats_summary(include_unknown=True, date_from=cutoff, date_to=today_str)
        ]
        _cache_set(base_key, rows)
    return rows, cutoff


_RANK_FALLBACK_MIN_PLAYERS = 3   # 올해 시즌에 기준을 채운 선수가 이 수보다 적으면(새해 초) 직전 시즌을 기본으로 보여 준다


def _psc_base_rows(eff_period: str) -> list[dict]:
    """선수 요약 기본 행. 사전 집계(player_summary_cache)를 읽고, 없으면 실시간 집계한다.
    시즌별로 30분 캐시(LRU 축출 제외 보호 키)하고 키별 잠금으로 동시 요청이 같은 집계를 겹쳐 돌리지 않게 한다."""
    def _build():
        if eff_period == "all":
            # 역대 행은 선수 상세·검색이 쓰는 선수 요약 맵(같은 period='all' 사전 집계)과 내용이 같다.
            # 약 3만 행을 DB에서 한 번 더 읽고 JSON 으로 다시 풀지 않고, 맵의 행을 얕게 복사해 쓴다(값 객체는 공유).
            return [_attach_pro_badge(dict(p)) for p in _get_player_stats_map_base().values()]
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
            return [_attach_pro_badge(_apply_real_name(_json_mod.loads(r["payload_json"]))) for r in c_rows]
        eff_season = eff_period if eff_period != "all" else "전체"
        return [
            _attach_pro_badge(_apply_real_name(r))
            for r in db.get_player_stats_summary(include_unknown=True, season_filter=eff_season)
        ]

    return _cache_build(("__psc__", eff_period), _build)


def _rank_qualified_count(season: str, min_games: int) -> int:
    """그 시즌에 순위 기준(등번호 있음 · min_games 경기 이상 · 현역)을 채운 선수 수.
    min_games=0 으로 요청해도 그 시즌에 한 경기도 안 뛴 행은 세지 않는다(기록이 없는 시즌을 "채워진 시즌"으로 보지 않게)."""
    need = max(1, int(min_games or 0))
    return sum(
        1 for r in _psc_base_rows(season)
        if r.get("jersey_no") not in ("미상", "벤치", "팀")
        and int(r.get("games_played") or 0) >= need
        and not r.get("pro_badge")
    )


def _auto_rank_season(min_games: int) -> tuple[str, bool]:
    """기간을 정하지 않은 선수 순위 요청이 볼 시즌과 폴백 여부.
    올해 시즌에 기준을 채운 선수가 3명 미만이고 직전 시즌에는 3명 이상이면 (직전 시즌, True).
    직전 시즌도 비어 있으면 올해를 유지한다(빈 표 + 안내 문구)."""
    cur = _season_year()
    try:
        if _rank_qualified_count(str(cur), min_games) >= _RANK_FALLBACK_MIN_PLAYERS:
            return str(cur), False
        if _rank_qualified_count(str(cur - 1), min_games) >= _RANK_FALLBACK_MIN_PLAYERS:
            return str(cur - 1), True
    except Exception:
        pass
    return str(cur), False


@app.get("/api/rankings/players")
def api_player_rankings(
    rank_mode: str = "평균",
    sort_by: str = "득점순",
    category: str = "전체",
    sido: str = "전체",
    min_games: int = 1,
    season: str = "전체",
    period: str = "",
    query: str = "",
    limit: int = 30,
    offset: int = 0,
):
    limit = max(1, min(50, int(limit or 30)))
    # D7: 500건 이후에도 더보기가 이어지도록 offset 상한 제거
    offset = max(0, min(_MAX_PAGE_OFFSET, int(offset or 0)))
    try:
        min_games = max(0, int(min_games or 0))
    except (TypeError, ValueError):
        min_games = 1
    cur_season = str(_season_year())
    today_str = _kst_today_str()
    # C7: period 미지정·'current'는 KST 올해 시즌으로 자동 전환
    # W1: 자동 전환일 때만, 새해 초처럼 올해 시즌에 기준을 채운 선수가 3명 미만이면 직전 시즌 순위를 기본으로 보여 준다.
    #     (연도를 직접 지정한 요청은 그대로 그 연도만 본다.)
    req_period = (period if isinstance(period, str) else "").strip()
    auto_period = (not req_period) or req_period in ("current", "season")
    period = cur_season if auto_period else req_period
    query = (query if isinstance(query, str) else "").strip()
    sort_by = str(sort_by or "").strip()
    sort_by = RANK_SORT_ALIASES.get(sort_by.lower(), sort_by)
    if sort_by not in RANK_SORT_OPTIONS:
        sort_by = "득점순"
    ckey = ("r_players", rank_mode, sort_by, category, sido, min_games, season,
            "current" if auto_period else period, query, limit, offset, today_str)
    cacheable = offset <= _CACHEABLE_PAGE_OFFSET
    cached = _cache_get(ckey) if cacheable else None
    if cached is not None:
        return cached

    fallback_from = ""
    if auto_period:
        period, used_fallback = _auto_rank_season(min_games)
        if used_fallback:
            fallback_from = cur_season

    window_from = ""
    rows = None
    if period == "30d":
        try:
            rows, window_from = _recent_30d_rows(today_str)
        except Exception:
            rows = None  # 집계 실패 시 아래 통산 캐시 경로로 폴백
    if rows is None:
        if period == "all" or _is_season_str(period):
            eff_period = period
        else:
            eff_period = season if _is_season_str(season) else "all"
        rows = _psc_base_rows(eff_period)

    # 메모리 초고속 필터링 (1,200ms -> <5ms)
    filtered = [r for r in rows if r.get("jersey_no") not in ("미상", "벤치", "팀") and int(r.get("games_played") or 0) >= min_games]
    if category and category != "전체":
        filtered = [r for r in filtered if r.get("category") == category]
    if sido and sido != "전체":
        filtered = [r for r in filtered if r.get("region_sido") == sido]
    q_low = query.lower()
    if q_low:
        filtered = [
            r for r in filtered
            if q_low in (r.get("name_display") or "").lower()
            or q_low in (r.get("team_name") or "").lower()
            or q_low in str(r.get("jersey_no") or "").lower()
        ]

    # 현재 시즌·최근 30일 순위는 현역 선수만(프로 진출 선배 제외). 새해 초 직전 시즌 폴백도 "현재 시즌 화면"이므로 같은 규칙.
    if period in (cur_season, "30d") or fallback_from:
        filtered = [r for r in filtered if not r.get("pro_badge")]

    avg = rank_mode == "평균"
    filtered = sorted(filtered, key=_rank_sort_key(sort_by, avg), reverse=True)

    page = filtered[offset : offset + limit]
    result = {
        "total": len(filtered),
        "period": period,
        "requested_period": "current" if auto_period else req_period,
        "fallback": bool(fallback_from),
        "fallback_from": fallback_from,
        "season": cur_season,
        "sort_by": sort_by,
        "stat": RANK_SORT_STAT_KEYS.get(sort_by, "ppg"),
        "window": {"from": window_from, "to": today_str} if window_from else None,
        "min_games": min_games,
        "offset": offset,
        "limit": limit,
        "has_more": (offset + limit) < len(filtered),
        "players": page,
    }
    return _cache_set(ckey, result) if cacheable else result


def _get_team_summary_base() -> list[dict]:
    """전체 팀 전적 기본 행((팀, 종별)마다 1행). 팀 순위·지역 순위·전국 팀 지도가 함께 쓴다(30분 캐시, 축출 제외 보호 키).
    사전 집계(team_summary_cache)를 읽고, 비어 있거나 옛 규칙 판이면 실시간 집계한다.
    W1: 옛 판(점수 없는 0:0 분석 대기 경기를 무승부로 센 집계)에는 rec_v 표시가 없다 → 쓰지 않고 새 규칙으로 직접 계산한다.
        그래서 배포 직후 재집계(refresh_pg_summary_cache.py)를 돌리기 전에도 가짜 무승부가 화면에 나가지 않는다."""
    def _build():
        rows: list = []
        conn = db.get_connection()
        try:
            t_rows = conn.execute("SELECT payload_json FROM team_summary_cache").fetchall()
        except Exception:
            t_rows = []
        finally:
            conn.close()
        if t_rows:
            try:
                rows = [_json_mod.loads(r["payload_json"]) for r in t_rows]
            except Exception:
                rows = []
            if any(int(r.get("rec_v") or 0) < db.TEAM_RECORD_VERSION for r in rows):
                rows = []
        return rows or db.get_team_rankings()

    return _cache_build("__tsc__", _build)


@app.get("/api/rankings/teams")
def api_team_rankings(category: str = "전체", sido: str = "전체", per_cat_limit: int = 8, min_games: int = 5, min_tournaments: int = 2):
    per_cat_limit = max(1, min(50, int(per_cat_limit or 8)))
    min_games = max(1, min(20, int(min_games or 1)))
    min_tournaments = max(1, min(10, int(min_tournaments or 1)))
    ckey = ("r_teams", category, sido, per_cat_limit, min_games, min_tournaments)
    cached = _cache_get(ckey)
    if cached is not None:
        return cached
    base_teams = _get_team_summary_base()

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
    team_name = (team_name or "").strip()
    query = (query or "").strip()
    ckey = ("teams_roster", category, team_name, query)
    cached = _cache_get(ckey)
    if cached is not None:
        return cached
    if not team_name:
        params = []
        where = ["p.jersey_no NOT IN ('미상','벤치','팀')"]
        if category and category != "전체":
            where.append("g.category = ?")
            params.append(category)
        if query:
            where.append("p.team_name LIKE ?")
            params.append(f"%{query}%")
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
        with closing(db.get_connection()) as conn:
            teams = [dict(r) for r in conn.execute(sql, params).fetchall()]
        return _cache_set(ckey, {"teams": teams}, _CACHE_SHORT_TTL_SEC)
    rows = db.get_player_stats_summary(
        team_filter=team_name,
        game_category_filter=category if (category and category != "전체") else "전체",
        include_unknown=False,
        sort_by="득점순",
        rank_mode="평균",
    )
    rows = [_attach_pro_badge(_apply_real_name(r)) for r in rows]
    return _cache_set(ckey, {"team_name": team_name, "category": category, "players": rows}, _CACHE_SHORT_TTL_SEC)


# ==================== Batch C: 팀 전용 페이지 ====================
_TEAM_ROSTER_MAX = 100
_TEAM_RECENT_GAMES_MAX = 20
_TEAM_UPCOMING_MAX = 5
_TEAM_OPPONENTS_MAX = 60
_H2H_RECENT_MAX = 20
_H2H_SCORER_GAMES_MAX = 50      # 맞대결 최다 득점자는 최근 이 경기 수까지만 집계한다(이벤트 쿼리 1회)
_H2H_TOP_SCORERS = 3
_OFFICIAL_EVENT_SOURCE_RE = re.compile(r"(공식|기록지)")
_AI_EVENT_SOURCE_RE = re.compile(r"(AI|풀스캔|영상분석)", re.IGNORECASE)
_TEAM_LEADERS = (("pts", "ppg", "total_pts", "득점왕"), ("reb", "rpg", "reb", "리바운드왕"), ("ast", "apg", "ast", "어시스트왕"))


def _team_query(team, category="") -> tuple[str, str]:
    """요청의 팀명·종별을 정리한다. 팀명은 팀 순위표와 같은 모클럽명(clean_team_display_name)으로 맞추고, '전체'는 종별 미지정으로 본다."""
    t = _og_clean(team if isinstance(team, str) else "")[:80]
    c = _og_clean(category if isinstance(category, str) else "")[:40]
    return (db.clean_team_display_name(t) if t else ""), ("" if c == "전체" else c)


def _get_team_index() -> dict:
    """모클럽명 → {경기 목록(최신순), 선수 ID 목록}. 이미 캐시된 경기·선수 요약만 훑어 만들고(DB 조회 0회),
    두 기본 캐시가 새로 만들어질 때만 다시 계산한다. 없는 팀 조회는 dict 조회 한 번으로 끝난다."""
    games = _get_all_games_base()
    pmap = _get_player_stats_map_base()
    cached = _cache_get("__team_index__")
    if cached is not None and cached[0] is games and cached[1] is pmap:
        return cached[2]
    canon_memo: dict[str, str] = {}

    def canon_of(raw: str) -> str:
        c = canon_memo.get(raw)
        if c is None:
            c = "" if db.is_malformed_tournament_team(raw) else db.clean_team_display_name(raw)
            canon_memo[raw] = c
        return c

    index: dict[str, dict] = {}
    for g in games:
        if g.get("id") in _CANARY_GAME_IDS:
            continue
        seen = set()
        for side in ("team_a", "team_b"):
            raw = str(g.get(side) or "").strip()
            canon = canon_of(raw) if raw else ""
            if canon and canon not in seen:
                seen.add(canon)
                index.setdefault(canon, {"games": [], "players": []})["games"].append((g, side))
    for pid, p in list(pmap.items()):
        if pid in _CANARY_PLAYER_IDS or str(p.get("jersey_no") or "").strip() in _PEER_SKIP_JERSEYS:
            continue
        raw = str(p.get("team_name") or "").strip()
        canon = canon_of(raw) if raw else ""
        if canon:
            index.setdefault(canon, {"games": [], "players": []})["players"].append(pid)
    _cache_set("__team_index__", (games, pmap, index))
    return index


def _team_game_row(g: dict, side: str) -> dict:
    other = "team_b" if side == "team_a" else "team_a"
    try:
        sa, sb = int(g.get("score_a") or 0), int(g.get("score_b") or 0)
    except (TypeError, ValueError):
        sa = sb = 0
    my, opp = (sa, sb) if side == "team_a" else (sb, sa)
    has_score = (sa + sb) > 0
    # W1: 영상 주소는 엄격 검사(http·https 유튜브 주소)를 통과한 값이거나 영상 ID로 다시 조립한 표준 주소만 내보낸다.
    yt_id = str(g.get("youtube_id") or "").strip()
    if not db.is_valid_youtube_id(yt_id):
        yt_id = ""
    yt_url = _safe_video_url(str(g.get("youtube_url") or "").strip(), yt_id)
    return {
        "id": g.get("id"),
        "game_date": str(g.get("game_date") or ""),
        "tournament": str(g.get("tournament") or ""),
        "category": str(g.get("category") or ""),
        "round_label": str(g.get("round_label") or ""),
        "team_a": g.get("team_a"),
        "team_b": g.get("team_b"),
        "score_a": sa,
        "score_b": sb,
        "is_home": side == "team_a",
        "opponent": db.clean_team_display_name(str(g.get(other) or "")) or "상대팀",
        "my_score": my,
        "opp_score": opp,
        "has_score": has_score,
        "result": ("승" if my > opp else "패" if my < opp else "무") if has_score else "",
        "analysis_status": g.get("analysis_status") or "",
        "youtube_url": yt_url,
        "youtube_id": yt_id,
        "has_video": bool(yt_url),
    }


def _team_profile_data(team, category="") -> Optional[dict]:
    """팀 전용 페이지 데이터(전적·로스터·부문별 리더·최근 경기). 캐시된 경기·선수 요약만 사용(DB 조회 0회), 결과는 10분 캐시.
    없는 팀·오염 팀명(대회명이 팀명으로 들어간 행)은 None. 선수 이름은 다른 공개 API와 같은 실명 규칙(_apply_real_name)."""
    canon, cat = _team_query(team, category)
    if not canon or db.is_malformed_tournament_team(canon):
        return None
    ckey = ("team_profile", canon, cat)
    cached = _cache_get(ckey)
    if cached is not None:
        return cached
    ent = _get_team_index().get(canon)
    if not ent:
        return None
    pmap = _get_player_stats_map_base()
    all_players = [pmap[pid] for pid in ent["players"] if pid in pmap]
    cats = {str(g.get("category") or "").strip() for g, _s in ent["games"]} | {str(p.get("category") or "").strip() for p in all_players}
    cats.discard("")
    categories = db.sort_categories(cats)
    games = [(g, s) for g, s in ent["games"] if not cat or str(g.get("category") or "").strip() == cat]
    players = [p for p in all_players if not cat or str(p.get("category") or "").strip() == cat]
    if cat and not games and not players:
        return None

    today = _kst_today_str()
    rec = {"games": 0, "wins": 0, "losses": 0, "draws": 0, "pts_for": 0, "pts_against": 0}
    recent, upcoming = [], []
    for g, side in games:
        row = _team_game_row(g, side)
        if row["has_score"]:
            rec["games"] += 1
            rec["pts_for"] += row["my_score"]
            rec["pts_against"] += row["opp_score"]
            rec["wins" if row["result"] == "승" else "losses" if row["result"] == "패" else "draws"] += 1
        if not row["has_score"] and row["game_date"][:10] > today:
            upcoming.append(row)
        elif len(recent) < _TEAM_RECENT_GAMES_MAX:
            recent.append(row)
    n = max(1, rec["games"])
    rec.update(
        win_rate=round(rec["wins"] / n * 100, 1) if rec["games"] else 0.0,
        avg_pts=round(rec["pts_for"] / n, 1),
        avg_allowed=round(rec["pts_against"] / n, 1),
        pt_diff=round((rec["pts_for"] - rec["pts_against"]) / n, 1),
        record_str=f"{rec['wins']}승 {rec['losses']}패" + (f" {rec['draws']}무" if rec["draws"] else ""),
        total_games=len(games),
    )
    upcoming = sorted(upcoming, key=lambda r: (r["game_date"], r["id"] or 0))[:_TEAM_UPCOMING_MAX]

    roster = []
    for base_p in players:
        p = _attach_pro_badge(_apply_real_name(dict(base_p)))
        roster.append({
            "player_id": p.get("player_id"),
            "name_display": p.get("name_display") or "미등록",
            "jersey_no": str(p.get("jersey_no") or ""),
            "category": p.get("category") or "",
            "games_played": _peer_games(p),
            "total_pts": p.get("total_pts") or 0,
            "ppg": _peer_value(p, "ppg", "total_pts"),
            "rpg": _peer_value(p, "rpg", "reb"),
            "apg": _peer_value(p, "apg", "ast"),
            "spg": _peer_value(p, "spg", "stl"),
            "eff_pg": _peer_value(p, "eff_pg", "eff"),
            "pro_badge": p.get("pro_badge") or "",
        })
    roster.sort(key=lambda r: (-r["ppg"], -r["games_played"], -r["eff_pg"], str(r["jersey_no"])))

    # 팀 내 부문별 리더: 3경기 이상 뛴 선수가 있으면 그 안에서, 없으면 전체에서 뽑는다(1경기 반짝 기록 방지)
    lead_pool = [r for r in roster if r["games_played"] >= _PEER_MIN_GAMES] or [r for r in roster if r["games_played"] >= 1]
    leaders = {}
    for key, avg_key, _total_key, title in _TEAM_LEADERS:
        best = max(lead_pool, key=lambda r: (r[avg_key], r["games_played"]), default=None)
        if best and best[avg_key] > 0:
            leaders[key] = {
                "title": title, "stat": avg_key, "value": best[avg_key], "player_id": best["player_id"],
                "name_display": best["name_display"], "jersey_no": best["jersey_no"], "games_played": best["games_played"],
            }

    # ⚔️ 맞대결 비교용 상대팀 후보(경기 수 많은 순, 오염 팀명 제외)
    opp_counts: dict[str, int] = {}
    for g, side in games:
        raw_opp = str(g.get("team_b" if side == "team_a" else "team_a") or "").strip()
        if not raw_opp or db.is_malformed_tournament_team(raw_opp):
            continue
        opp = db.clean_team_display_name(raw_opp)
        if opp and opp != canon:
            opp_counts[opp] = opp_counts.get(opp, 0) + 1
    opponents = [{"name": k, "games": v} for k, v in sorted(opp_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:_TEAM_OPPONENTS_MAX]]

    regions: dict[str, int] = {}
    for p in players or all_players:
        rf = str(p.get("region_full") or "").strip()
        if rf and rf not in ("전국", "미지정", "미지정 미지정"):
            regions[rf] = regions.get(rf, 0) + 1
    share_url, og_image = _team_share_urls(canon, cat)
    result = {
        "team_name": canon,
        "category": cat or (categories[0] if len(categories) == 1 else "전체"),
        "category_filtered": bool(cat),
        "categories": categories,
        "region_full": max(regions, key=regions.get) if regions else "",
        "record": rec,
        "roster": roster[:_TEAM_ROSTER_MAX],
        "roster_total": len(roster),
        "leaders": leaders,
        "recent_games": recent,
        "upcoming_games": upcoming,
        "opponents": opponents,
        "share": {"url": share_url, "og_image": og_image},
        "_meta": {
            "source": "HoopStat",
            "notice": "Protected under Korean Copyright Act Art. 93 & UCPA. Automated scraping prohibited.",
        },
    }
    return _cache_set(ckey, result, _CACHE_SHORT_TTL_SEC)


@app.get("/api/teams/profile")
def api_team_profile(team: str = "", category: str = ""):
    """팀 전용 페이지: 팀명·종별·전적·로스터(실명)·팀 내 부문별 리더·최근 경기(유튜브 링크). 10분 캐시."""
    if not (team or "").strip():
        raise HTTPException(status_code=400, detail="team 파라미터(팀명)가 필요합니다.")
    prof = _team_profile_data(team, category)
    if not prof:
        raise HTTPException(status_code=404, detail="팀을 찾을 수 없습니다.")
    return prof


def _is_official_event_source(src) -> bool:
    txt = str(src or "")
    return bool(_OFFICIAL_EVENT_SOURCE_RE.search(txt)) and not _AI_EVENT_SOURCE_RE.search(txt)


def _h2h_top_scorers(game_ids: list[int], canon_a: str, canon_b: str) -> dict:
    """맞대결 경기들의 선수별 득점 합계(이벤트 쿼리 1회). 한 경기에서 같은 선수에게 공식기록과 AI 영상분석 득점이
    함께 있으면 공식기록만 센다(이중 집계 방지). 이름은 다른 공개 API와 같은 실명 규칙(_apply_real_name)."""
    out = {"team_a": [], "team_b": []}
    if not game_ids:
        return out
    ph = ",".join("?" for _ in game_ids)
    conn = db.get_connection()
    try:
        rows = conn.execute(
            f"""
            SELECT e.game_id AS game_id, e.player_id AS player_id, COALESCE(e.source, '') AS source, SUM(e.points) AS pts
            FROM events e
            WHERE e.game_id IN ({ph}) AND e.points > 0 AND e.player_id IS NOT NULL
            GROUP BY e.game_id, e.player_id, COALESCE(e.source, '')
            """,
            tuple(game_ids),
        ).fetchall()
    except Exception:
        rows = []
    finally:
        conn.close()
    by_game: dict[int, list] = {}
    for r in rows:
        by_game.setdefault(int(r["game_id"]), []).append((int(r["player_id"]), _is_official_event_source(r["source"]), int(r["pts"] or 0)))
    totals: dict[int, list] = {}   # pid → [득점 합계, 경기 수]
    for _gid, items in by_game.items():
        # 같은 선수에게 공식기록과 AI 영상분석 득점이 함께 있으면 공식기록만 센다(이중 집계 방지)
        has_official = {pid for pid, off, _pts in items if off}
        per_player: dict[int, int] = {}
        for pid, off, pts in items:
            if off or pid not in has_official:
                per_player[pid] = per_player.get(pid, 0) + pts
        for pid, pts in per_player.items():
            slot = totals.setdefault(pid, [0, 0])
            slot[0] += pts
            slot[1] += 1
    pmap = _get_player_stats_map_base()
    sides = {canon_a: "team_a", canon_b: "team_b"}
    for pid, (pts, n_games) in totals.items():
        base_p = pmap.get(pid)
        if not base_p or pid in _CANARY_PLAYER_IDS or str(base_p.get("jersey_no") or "").strip() in _PEER_SKIP_JERSEYS:
            continue
        raw_team = str(base_p.get("team_name") or "").strip()
        if not raw_team or db.is_malformed_tournament_team(raw_team):
            continue
        side = sides.get(db.clean_team_display_name(raw_team))
        if not side:
            continue
        p = _apply_real_name(dict(base_p))
        out[side].append({
            "player_id": pid,
            "name_display": p.get("name_display") or "미등록",
            "jersey_no": str(p.get("jersey_no") or ""),
            "pts": pts,
            "games": n_games,
            "ppg": round(pts / max(1, n_games), 1),
        })
    for side in out:
        out[side].sort(key=lambda r: (-r["pts"], r["games"], r["player_id"]))
        out[side] = out[side][:_H2H_TOP_SCORERS]
    return out


def _team_h2h_data(team_a, team_b, category="") -> Optional[dict]:
    """두 팀의 역대 맞대결 전적(team_a 기준 승·패·무, 평균 득실점, 최근 경기, 팀별 맞대결 최다 득점자). 10분 캐시.
    경기 목록·전적은 캐시된 경기 요약만 쓰고(DB 0회), 최다 득점자만 이벤트 합계 쿼리 1회를 쓴다. 없는 팀은 None."""
    canon_a, cat = _team_query(team_a, category)
    canon_b, _cat = _team_query(team_b, category)
    if not canon_a or not canon_b or canon_a == canon_b:
        return None
    if db.is_malformed_tournament_team(canon_a) or db.is_malformed_tournament_team(canon_b):
        return None
    index = _get_team_index()
    ent_a = index.get(canon_a)
    if not ent_a or canon_b not in index:
        return None   # 인덱스에 없는 팀은 캐시에 올리지 않는다(임의 파라미터로 캐시가 불어나지 않게)
    ckey = ("team_h2h", canon_a, canon_b, cat)
    cached = _cache_get(ckey)
    if cached is not None:
        return cached
    rows = []
    for g, side in ent_a["games"]:
        if cat and str(g.get("category") or "").strip() != cat:
            continue
        raw_opp = str(g.get("team_b" if side == "team_a" else "team_a") or "").strip()
        if not raw_opp or db.is_malformed_tournament_team(raw_opp) or db.clean_team_display_name(raw_opp) != canon_b:
            continue
        rows.append(_team_game_row(g, side))
    rows.sort(key=lambda r: (r["game_date"], r["id"] or 0), reverse=True)
    rec = {"games": 0, "wins": 0, "losses": 0, "draws": 0, "pts_for": 0, "pts_against": 0}
    for row in rows:
        if row["has_score"]:
            rec["games"] += 1
            rec["pts_for"] += row["my_score"]
            rec["pts_against"] += row["opp_score"]
            rec["wins" if row["result"] == "승" else "losses" if row["result"] == "패" else "draws"] += 1
    n = max(1, rec["games"])
    rec.update(
        win_rate=round(rec["wins"] / n * 100, 1) if rec["games"] else 0.0,
        avg_pts=round(rec["pts_for"] / n, 1),
        avg_allowed=round(rec["pts_against"] / n, 1),
        pt_diff=round((rec["pts_for"] - rec["pts_against"]) / n, 1),
        record_str=f"{rec['wins']}승 {rec['losses']}패" + (f" {rec['draws']}무" if rec["draws"] else ""),
        total_games=len(rows),
    )
    scorer_gids = [int(r["id"]) for r in rows if r["has_score"] and r["id"] is not None][:_H2H_SCORER_GAMES_MAX]
    result = {
        "team_a": canon_a,
        "team_b": canon_b,
        "category": cat or "전체",
        "record": rec,
        "last_meeting": rows[0]["game_date"] if rows else "",
        "recent_games": rows[:_H2H_RECENT_MAX],
        "top_scorers": _h2h_top_scorers(scorer_gids, canon_a, canon_b),
        "scorer_games": len(scorer_gids),
        "_meta": {
            "source": "HoopStat",
            "notice": "Protected under Korean Copyright Act Art. 93 & UCPA. Automated scraping prohibited.",
        },
    }
    return _cache_set(ckey, result, _CACHE_SHORT_TTL_SEC)


@app.get("/api/teams/h2h")
def api_team_h2h(team_a: str = "", team_b: str = "", category: str = ""):
    """⚔️ 라이벌 팀 맞대결 전적: team_a 기준 승·패·무, 평균 득실점, 최근 맞대결 경기, 팀별 맞대결 최다 득점자. 10분 캐시."""
    if not (team_a or "").strip() or not (team_b or "").strip():
        raise HTTPException(status_code=400, detail="team_a, team_b 파라미터(팀명)가 필요합니다.")
    if _team_query(team_a)[0] == _team_query(team_b)[0]:
        raise HTTPException(status_code=400, detail="서로 다른 두 팀을 골라 주세요.")
    data = _team_h2h_data(team_a, team_b, category)
    if not data:
        raise HTTPException(status_code=404, detail="팀을 찾을 수 없습니다.")
    return data


_REGION_LEVELS = ("시·도별", "시·군·구별")


@app.get("/api/rankings/regions")
def api_region_rankings(level: str = "시·도별", category: str = "전체", sido: str = "전체"):
    """지역 순위. W1: 요청마다 전체 경기·이벤트를 두 번 집계하던 것(콜드 10.8초)을, 이미 메모리에 있는
    팀 전적 기본 행과 선수 요약 기본 행으로 계산하도록 바꿨다(DB 조회 0회) + 10분 캐시."""
    level = level if level in _REGION_LEVELS else "시·도별"
    category = (category if isinstance(category, str) else "").strip()[:40] or "전체"
    sido = (sido if isinstance(sido, str) else "").strip()[:20] or "전체"
    ckey = ("region_rankings", level, category, sido)
    cached = _cache_get(ckey)
    if cached is not None:
        return cached
    rows = db.get_region_rankings(
        category_filter=category, sido_filter=sido, level=level,
        team_rows=_get_team_summary_base(), players=_psc_base_rows("all"),
    )
    return _cache_set(ckey, {"regions": rows}, _CACHE_SHORT_TTL_SEC)


_OFFICIAL_PAGE_DEFAULT = 100
_OFFICIAL_PAGE_MAX = 200
_OFFICIAL_TEAM_IDX = db.OFFICIAL_LIST_COLUMNS.index("team_name")


def _get_official_records_base() -> list:
    """공식 기록 전체 목록(경량 튜플)과 검색용 소문자 문자열. 10분 캐시(축출 제외 보호 키), 키 잠금으로 동시 적재 1회."""
    def _build():
        cols = db.OFFICIAL_LIST_COLUMNS
        i_team, i_name, i_league = cols.index("team_name"), cols.index("player_name"), cols.index("league_name")
        return [(f"{r[i_name]} {r[i_team]} {r[i_league]}".lower(), r) for r in db.get_official_record_rows()]

    return _cache_build("__official_records__", _build, _CACHE_SHORT_TTL_SEC)


@app.get("/api/official-records")
def api_official_records(team: str = "전체", query: str = "", limit: int = _OFFICIAL_PAGE_DEFAULT, offset: int = 0):
    """협회 공식 기록 목록. W1: 전체 1만여 행(5.2MB)을 한 번에 내려주던 것을 서버 페이징으로 바꿨다.
    limit(기본 100, 최대 200) · offset. 응답: records(화면에 쓰는 열만) · total(조건에 맞는 전체 건수) · has_more."""
    try:
        limit = max(1, min(_OFFICIAL_PAGE_MAX, int(limit)))
    except (TypeError, ValueError):
        limit = _OFFICIAL_PAGE_DEFAULT
    try:
        offset = max(0, min(_MAX_PAGE_OFFSET, int(offset)))
    except (TypeError, ValueError):
        offset = 0
    team = (team if isinstance(team, str) else "").strip() or "전체"
    q = (query if isinstance(query, str) else "").strip().lower()[:60]
    rows = _get_official_records_base()
    if team != "전체":
        rows = [x for x in rows if x[1][_OFFICIAL_TEAM_IDX] == team]
    if q:
        rows = [x for x in rows if q in x[0]]
    total = len(rows)
    cols = db.OFFICIAL_LIST_COLUMNS
    return {
        "records": [dict(zip(cols, x[1])) for x in rows[offset:offset + limit]],
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": (offset + limit) < total,
    }


# 전국 팀 지도 응답 경량화(W1): 화면이 쓰지 않는 열(region_sido · region_sigungu · wins · losses · win_rate)은 빼고,
# 대부분의 팀에서 똑같이 반복되는 값은 응답 맨 위 defaults 에 한 번만 싣고 각 팀 행에서는 생략한다.
_DIRECTORY_DEFAULTS = {
    "gender": "혼성",
    "inquiry_info": "협회·구단 공식 채널 문의",
    "record_str": "경기 수집 대기",
    "avg_pts": 0.0,
}


def _slim_directory_team(t: dict) -> dict:
    out = {
        "team_name": t.get("team_name"),
        "team_type": t.get("team_type"),
        "category": t.get("category") or "",
        "region_full": t.get("region_full") or "",
        "games": int(t.get("games") or 0),
    }
    if t.get("lat") is not None and t.get("lng") is not None:
        out["lat"], out["lng"] = t["lat"], t["lng"]
    if t.get("address") and t["address"] != out["region_full"]:
        out["address"] = t["address"]          # 생략되면 화면이 region_full 을 쓴다
    for k, default in _DIRECTORY_DEFAULTS.items():
        if t.get(k) is not None and t[k] != default:
            out[k] = t[k]
    return out


def _get_teams_meta_base() -> list[dict]:
    """팀 마스터(지역·유형·좌표·문의 안내) 전체 행. 10분 캐시."""
    return _cache_build("__teams_meta__", db.get_all_teams, _CACHE_SHORT_TTL_SEC)


_DIRECTORY_PAGE_DEFAULT = 60
_DIRECTORY_PAGE_MAX = 200


@app.get("/api/teams/directory")
def api_teams_directory(
    team_type: str = "전체",
    sido: str = "전체",
    category: str = "전체",
    query: str = "",
    limit: int = _DIRECTORY_PAGE_DEFAULT,
    offset: int = 0,
):
    """전국 팀 지도·팀 목록.
    W1: ① 요청마다 전체 경기·이벤트를 다시 집계하던 것(콜드 4.8초)을 메모리의 팀 전적 기본 행으로 계산한다(DB 조회 0회).
        ② 5천여 팀 전체(2.1MB)를 한 번에 내려주던 것을, 지도에 찍을 좌표 있는 팀(map_teams)과 표에 보일 한 쪽(teams,
           limit 기본 60 · 최대 200, offset)으로 나눠 준다. 화면이 쓰지 않는 열은 빼고, 반복되는 기본값은 defaults 로 한 번만 싣는다.
        ③ 10분 캐시. 자유 검색어가 붙은 요청은 키가 끝없이 늘 수 있어 캐시하지 않는다(메모리 계산이라 캐시 없이도 빠르다)."""
    query = (query if isinstance(query, str) else "").strip()[:60]
    team_type = (team_type if isinstance(team_type, str) else "").strip()[:40] or "전체"
    sido = (sido if isinstance(sido, str) else "").strip()[:20] or "전체"
    category = (category if isinstance(category, str) else "").strip()[:40] or "전체"
    try:
        limit = max(1, min(_DIRECTORY_PAGE_MAX, int(limit)))
    except (TypeError, ValueError):
        limit = _DIRECTORY_PAGE_DEFAULT
    try:
        offset = max(0, min(_MAX_PAGE_OFFSET, int(offset)))
    except (TypeError, ValueError):
        offset = 0
    cacheable = (not query) and offset <= _CACHEABLE_PAGE_OFFSET
    ckey = ("teams_directory", team_type, sido, category, limit, offset)  # 전국 팀 지도·팀 목록 공용
    if cacheable:
        cached = _cache_get(ckey)
        if cached is not None:
            return cached
    teams = db.get_teams_directory(
        team_type=team_type, sido=sido, category=category, query=query,
        teams=_get_teams_meta_base(), rankings=_get_team_summary_base(),
    )
    with_coords = [t for t in teams if t.get("lat") is not None and t.get("lng") is not None]
    result = {
        "total": len(teams),
        "with_coords": len(with_coords),
        "defaults": dict(_DIRECTORY_DEFAULTS),
        "teams": [_slim_directory_team(t) for t in teams[offset:offset + limit]],
        "limit": limit,
        "offset": offset,
        "has_more": (offset + limit) < len(teams),
    }
    if offset == 0:
        # 지도 마커는 첫 요청에서 한 번만 받는다("더 보기"로 표를 이어 받을 때는 다시 보내지 않는다).
        result["map_teams"] = [_slim_directory_team(t) for t in with_coords]
    return _cache_set(ckey, result, _CACHE_SHORT_TTL_SEC) if cacheable else result


class FeedbackBody(BaseModel):
    comment: str
    tag: str = "👍 굿플레이"
    coach_name: str = "감독"


@app.post("/api/events/{event_id}/feedback")
def api_add_feedback(event_id: int, body: FeedbackBody, request: Request):
    actor = _require_user_or_admin(request)
    if not body.comment.strip():
        raise HTTPException(status_code=400, detail="피드백 내용을 입력해 주세요.")
    # 작성자 사칭 방지: 로그인 회원은 가입 이름(+회원 유형)으로 고정, 관리자만 직접 입력 가능
    if actor.get("is_admin"):
        coach_name = (body.coach_name or "").strip()[:24] or "관리자"
    else:
        coach_name = f"{(actor.get('name') or '회원')[:24]} ({(actor.get('role') or '회원')[:10]})"
    db.add_coach_feedback(event_id, body.comment.strip()[:500], (body.tag or "")[:20], coach_name)
    # 피드백이 달린 선수의 상세 캐시만 즉시 지운다(다른 선수 캐시는 그대로 둔다)
    try:
        _player_detail_invalidate(*db.get_event_player_ids(event_id))
    except Exception:
        _player_detail_cache_clear()
    return {"ok": True}


class CorrectionBody(BaseModel):
    suggested_jersey_no: str
    reason: str = ""


@app.post("/api/events/{event_id}/correction")
def api_add_correction(event_id: int, body: CorrectionBody, request: Request):
    _require_user_or_admin(request)
    if not body.suggested_jersey_no.strip():
        raise HTTPException(status_code=400, detail="올바른 등번호를 입력해 주세요.")
    db.submit_correction(event_id, body.suggested_jersey_no.strip()[:8], body.reason.strip()[:300])
    return {"ok": True}


def _save_file(up: Optional[UploadFile], prefix: str) -> str:
    if not up or not up.filename:
        return ""
    ext = os.path.splitext(up.filename)[1].lower()
    if ext not in (".png", ".jpg", ".jpeg", ".webp", ".pdf", ".csv", ".xlsx", ".xls"):
        ext = ".bin"
    fname = f"scoresheet_{prefix}_{int(datetime.now().timestamp())}{ext}"
    out = os.path.join(UPLOAD_DIR, fname)
    try:
        with open(out, "wb") as f:
            _copy_limited(up.file, f)
    except HTTPException:
        if os.path.exists(out):
            os.remove(out)
        raise
    return out


def _copy_limited(src, dst, max_bytes: int = _MAX_UPLOAD_BYTES) -> int:
    """업로드 파일을 청크로 복사하며 max_bytes(기본 50MB)를 넘으면 413으로 중단한다."""
    total = 0
    while True:
        chunk = src.read(1024 * 1024)
        if not chunk:
            return total
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(status_code=413, detail=f"파일은 {max_bytes // (1024 * 1024)}MB 이하만 업로드할 수 있습니다.")
        dst.write(chunk)


_GAME_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_YT_URL_HELP = "올바른 유튜브 URL이 아닙니다. https://youtu.be/… 또는 https://www.youtube.com/watch?v=… 형식의 주소를 넣어 주세요."


def _valid_game_date(value: str) -> bool:
    """경기 날짜가 YYYY-MM-DD 형식이고 2000-01-01 ~ (KST 오늘 + 1년) 범위인지."""
    if not _GAME_DATE_RE.match(value or ""):
        return False
    try:
        d = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return False
    return datetime(2000, 1, 1).date() <= d <= (_kst_now().date() + timedelta(days=366))


def _remove_quiet(path: str) -> None:
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


@app.post("/api/games")
async def api_create_game(
    request: Request,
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
    _require_user_or_admin(request)
    # W1: 입력 검사를 파일 저장보다 먼저 한다(거절될 요청이 서버 디스크에 30MB 파일을 남기지 않게).
    tournament, category = (tournament or "").strip(), (category or "").strip()
    team_a, team_b, game_date = (team_a or "").strip(), (team_b or "").strip(), (game_date or "").strip()
    if not (tournament and category and team_a and team_b):
        raise HTTPException(status_code=400, detail="대회명·종별·양 팀 이름을 모두 입력해 주세요.")
    if len(tournament) > 120 or len(category) > 40 or len(team_a) > 60 or len(team_b) > 60:
        raise HTTPException(status_code=400, detail="대회명은 120자, 팀 이름은 60자 이내로 입력해 주세요.")
    if not _valid_game_date(game_date):
        raise HTTPException(status_code=400, detail="경기 날짜를 YYYY-MM-DD 형식(2000년 이후 ~ 오늘부터 1년 이내)으로 입력해 주세요.")
    yt_raw = (youtube_url or "").strip()
    yt_id = db.parse_youtube_url(yt_raw) if yt_raw else ""
    if yt_raw and not yt_id:
        raise HTTPException(status_code=400, detail=_YT_URL_HELP)
    has_video_file = bool(video_file and video_file.filename)
    if not yt_id:
        if has_video_file:
            # 직접 촬영 파일만으로는 경기를 만들 수 없다(예전에는 파일을 저장한 뒤 "올바른 유튜브 URL이 아닙니다"로 실패해 파일만 남았다).
            raise HTTPException(
                status_code=400,
                detail="직접 촬영 영상만으로는 아직 경기를 등록할 수 없습니다. 영상을 유튜브(일부공개)에 올린 뒤 그 주소를 함께 넣어 주세요.",
            )
        raise HTTPException(status_code=400, detail="유튜브 영상 URL 또는 직접 촬영 영상 파일 중 하나는 필수입니다.")

    saved_vid_path = ""
    ss_path = ""
    try:
        vid_note = ""
        if has_video_file:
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
        ss_path = _save_file(scoresheet_file, "web")
        memo = _clip(scoresheet_memo, 1000)
        memo_merged = f"{vid_note} {memo}".strip() if vid_note else memo
        gid = db.add_game(
            tournament, game_date, category, team_a, team_b,
            db.canonical_youtube_url(yt_id),          # 받은 글자가 아니라 영상 ID로 다시 조립한 표준 주소만 저장한다
            host_region=_clip(host_region, 60),
            scoresheet_path=ss_path,
            scoresheet_memo=memo_merged,
            submitted_by=_clip(submitted_by, 30),
            analysis_status="분석중",
        )
    except HTTPException:
        _remove_quiet(saved_vid_path)
        _remove_quiet(ss_path)
        raise
    except ValueError as ex:
        _remove_quiet(saved_vid_path)
        _remove_quiet(ss_path)
        raise HTTPException(status_code=400, detail=str(ex))
    except Exception as ex:
        _remove_quiet(saved_vid_path)
        _remove_quiet(ss_path)
        print(f"[HOOPSTAT] create_game failed: {type(ex).__name__}: {ex}", flush=True)   # 내부 오류 문구는 로그에만 남긴다
        raise HTTPException(status_code=503, detail="경기를 등록하지 못했습니다. 잠시 후 다시 시도해 주세요.")
    _cache_clear_for_new_game()
    msg = f"경기 #{gid} 등록 완료! " + ("직접 촬영 영상이 접수되었습니다." if saved_vid_path else "일정에 '분석중'으로 바로 반영되었습니다.")
    return {"ok": True, "game_id": gid, "message": msg}


class AddVideoBody(BaseModel):
    youtube_url: str
    camera_angle: str = "중앙 풀코트"
    quality_score: int = 1080
    time_offset_sec: int = 0
    best_for_team: str = "전체"
    best_for_half: str = "전체"
    uploader_name: str = ""


@app.post("/api/games/{game_id}/videos")
def api_add_game_video(game_id: int, body: AddVideoBody, request: Request):
    _require_user_or_admin(request)
    # W1: 영상 주소는 http(s) 유튜브 주소만, 화질은 정해진 값만 받는다(db 계층은 영상 ID로 다시 조립한 표준 주소를 저장한다).
    if not db.parse_youtube_url(body.youtube_url):
        raise HTTPException(status_code=400, detail=_YT_URL_HELP)
    if body.quality_score not in db.VIDEO_QUALITY_CHOICES:
        raise HTTPException(status_code=400, detail="화질은 360 · 480 · 720 · 1080 · 1440 · 2160 중에서 골라 주세요.")
    try:
        res = db.register_game_video(
            game_id,
            body.youtube_url,
            camera_angle=_clip(body.camera_angle, 30) or "중앙 풀코트",
            quality_score=body.quality_score,
            time_offset_sec=body.time_offset_sec,
            best_for_team=_clip(body.best_for_team, 60) or "전체",
            best_for_half=_clip(body.best_for_half, 20) or "전체",
            source_type="유튜브링크",
            uploader_name=_clip(body.uploader_name, 30),
        )
    except ValueError as ex:
        raise HTTPException(status_code=400, detail=str(ex))
    except Exception as ex:
        print(f"[HOOPSTAT] add_game_video failed: {type(ex).__name__}: {ex}", flush=True)   # 내부 오류 문구는 로그에만 남긴다
        raise HTTPException(status_code=503, detail="영상을 등록하지 못했습니다. 잠시 후 다시 시도해 주세요.")
    _player_detail_cache_clear()   # 대표 영상·멀티앵글이 바뀌면 선수 상세의 재생 영상도 바로 바뀌어야 한다
    if res.get("action") == "upgraded_primary":
        _cache_clear_for_new_game()   # 경기 대표 영상이 바뀌었다 → 경기 목록·홈 개요의 영상 링크도 바로 바뀌게
    return {"ok": True, **res}


@app.post("/api/games/{game_id}/videos/upload")
async def api_upload_direct_video(
    game_id: int,
    request: Request,
    camera_angle: str = Form("자동 판별 (AI)"),
    best_for_half: str = Form("전체"),
    video_file: UploadFile = File(...),
):
    _require_user_or_admin(request)
    tmp_path = None
    try:
        ext = os.path.splitext(video_file.filename or "v.mp4")[1].lower() or ".mp4"
        if ext not in (".mp4", ".mov", ".webm", ".m4v"):
            raise HTTPException(status_code=400, detail="영상 파일은 MP4 / MOV / WEBM 형식만 업로드 가능합니다.")
        with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tf:
            tmp_path = tf.name
            _copy_limited(video_file.file, tf)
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
    request: Request,
    scoresheet_memo: str = Form(""),
    scoresheet_file: Optional[UploadFile] = File(None),
):
    _require_user_or_admin(request)
    ss_path = _save_file(scoresheet_file, f"g{game_id}")
    if not ss_path and not scoresheet_memo.strip():
        raise HTTPException(status_code=400, detail="파일 또는 메모를 입력해 주세요.")
    db.update_game_scoresheet(game_id, ss_path, scoresheet_memo)
    return {"ok": True, "message": "공식 기록지가 경기에 첨부되었습니다."}


class AdminPinBody(BaseModel):
    pin: str = ""  # 하위 호환용. 신규 호출은 X-Admin-Pin 헤더 사용


@app.get("/api/admin/merges")
def api_admin_merges(
    request: Request,
    pin: str = Query(""),
    status: Literal["대기", "승인", "거절", "되돌림"] = "대기",
):
    _check_admin(request, pin)
    return {"requests": db.list_merge_requests(status)}


@app.post("/api/admin/merges/{req_id}/approve")
def api_admin_approve_merge(req_id: int, request: Request, body: Optional[AdminPinBody] = None):
    _check_admin(request, body.pin if body else "")
    ok = _player_operation(db.approve_merge_request, req_id)
    _cache_clear()
    return {"ok": ok}


@app.post("/api/admin/merges/{req_id}/reject")
def api_admin_reject_merge(req_id: int, request: Request, body: Optional[AdminPinBody] = None):
    _check_admin(request, body.pin if body else "")
    ok = _player_operation(db.reject_merge_request, req_id)
    _cache_clear()
    return {"ok": ok}


@app.post("/api/admin/merges/{req_id}/revert")
def api_admin_revert_merge(req_id: int, request: Request, body: Optional[AdminPinBody] = None):
    _check_admin(request, body.pin if body else "")
    ok = _player_operation(db.revert_merge_request, req_id)
    _cache_clear()
    return {"ok": ok}


class AdminAffiliationBody(AdminPinBody):
    team_name: str
    status: Literal["active", "former", "hidden"]


@app.post("/api/admin/players/{player_id}/affiliation")
def api_admin_player_affiliation(player_id: int, body: AdminAffiliationBody, request: Request):
    _check_admin(request, body.pin)
    _player_operation(db.set_player_affiliation_status, player_id, body.team_name, body.status)
    _cache_clear()
    return {"ok": True}


@app.post("/api/admin/verify")
def api_admin_verify(request: Request, body: Optional[AdminPinBody] = None):
    _check_admin(request, body.pin if body else "")
    return {"ok": True, "must_change_pin": _admin_must_change_pin(_load_admin_pin_hash())}


@app.post("/api/admin/auth/check")
def api_admin_auth_check(request: Request, body: Optional[AdminPinBody] = None):
    """/admin 로그인 확인. must_change_pin 이 true 면 화면이 '첫 로그인 비밀번호 변경' 창을 띄운다."""
    _check_admin(request, body.pin if body else "")
    return {"ok": True, "must_change_pin": _admin_must_change_pin(_load_admin_pin_hash())}


class AdminPinChangeBody(BaseModel):
    current_pin: str = ""
    new_pin: str = ""


@app.post("/api/admin/pin/change")
def api_admin_pin_change(body: AdminPinChangeBody, request: Request):
    """관리자 비밀번호(PIN) 변경. 새 PIN 은 PBKDF2-HMAC-SHA256 해시로만 admin_settings 에 저장한다."""
    current = (body.current_pin or "").strip()
    new_pin = (body.new_pin or "").strip()
    _check_admin(request, current)
    if not current or not _admin_pin_ok(request, supplied=current):
        raise HTTPException(status_code=403, detail="현재 비밀번호가 일치하지 않습니다.")
    if not _ADMIN_PIN_NEW_RE.match(new_pin):
        raise HTTPException(status_code=400, detail="새 비밀번호는 공백 없이 영문·숫자·기호 8~64자로 입력해 주세요.")
    if hmac.compare_digest(new_pin.encode("utf-8"), current.encode("utf-8")) or _env_pin_equals(new_pin):
        raise HTTPException(status_code=400, detail="새 비밀번호는 현재 비밀번호·초기 비밀번호와 달라야 합니다.")
    if len(set(new_pin)) < 3 or new_pin.lower() in _ADMIN_PIN_WEAK:
        raise HTTPException(status_code=400, detail="너무 쉬운 비밀번호입니다. 다른 사람이 짐작하기 어려운 값으로 정해 주세요.")
    new_hash = _hash_password(new_pin)
    conflict = "다른 곳에서 방금 비밀번호가 변경되었습니다. 다시 로그인한 뒤 시도해 주세요."
    conn = db.get_connection()
    try:
        stored = _read_admin_pin_hash(conn)
        if _admin_pin_public_default(stored) and _ON_CLOUD_RUN:
            # 누구나 아는 기본 PIN 으로 운영 서버의 관리자 비밀번호를 선점하지 못하게 한다
            raise HTTPException(
                status_code=409,
                detail="기본 관리자 PIN 상태에서는 비밀번호를 바꿀 수 없습니다. Cloud Run 환경변수 HOOPSTAT_ADMIN_PIN 을 먼저 설정해 주세요.",
            )
        if not _pin_matches(current, stored):
            raise HTTPException(status_code=409, detail=conflict)
        now_s = _now_str()
        if stored:   # 읽은 해시가 그대로일 때만 교체 → 동시에 들어온 변경 요청은 한쪽만 성공한다
            cur = conn.execute(
                "UPDATE admin_settings SET value = ?, updated_at = ? WHERE key = ? AND value = ?",
                (new_hash, now_s, _ADMIN_PIN_HASH_KEY, stored),
            )
        else:
            cur = conn.execute(
                "INSERT INTO admin_settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT(key) DO NOTHING",
                (_ADMIN_PIN_HASH_KEY, new_hash, now_s),
            )
        changed = cur.rowcount
        conn.commit()
    finally:
        conn.close()
    if changed != 1:
        raise HTTPException(status_code=409, detail=conflict)
    with _ADMIN_PIN_LOCK:
        _ADMIN_PIN_STATE.update({"hash": new_hash, "ok_hash": new_hash, "ok_digest": _pin_digest(new_pin)})
    _log_security_event("ADMIN_PIN_CHANGED", request, {"first_change": not stored})
    return {"ok": True, "must_change_pin": False, "message": "관리자 비밀번호를 변경했습니다. 다음 로그인부터 새 비밀번호를 사용해 주세요."}


@app.get("/api/admin/corrections")
def api_admin_corrections(request: Request, pin: str = Query("")):
    _check_admin(request, pin)
    return {"pending": db.get_pending_corrections()}


@app.post("/api/admin/corrections/{cid}/{action}")
def api_admin_correction_action(cid: int, action: str, request: Request, body: Optional[AdminPinBody] = None):
    _check_admin(request, body.pin if body else "")
    if action == "approve":
        ok = db.approve_correction(cid)
    elif action == "reject":
        ok = db.reject_correction(cid)
    else:
        raise HTTPException(status_code=400, detail="invalid action")
    _cache_clear()  # 등번호 정정 승인 결과가 순위·선수 화면에 바로 보이도록
    return {"ok": ok}


class AdminPlayerUpdate(BaseModel):
    pin: str = ""
    real_name: Optional[str] = None
    is_name_public: bool = False
    birth_year: Optional[int] = None
    jersey_no: Optional[str] = None   # Batch D: /admin 선수 관리 탭에서 등번호 수정(None 이면 그대로 둔다)


_JERSEY_RE = re.compile(r"^\d{1,3}$")


def _admin_change_jersey(pid: int, raw_jersey: str) -> bool:
    """선수 등번호를 바꾼다. 같은 팀·같은 종별에 이미 그 번호를 쓰는 선수가 있으면 409. 바뀌었으면 True."""
    jersey = str(raw_jersey or "").strip()
    # "12 (중복백넘버)" 선수의 이름만 고칠 때 폼이 기존 등번호를 그대로 되보내도 통과하도록, 값이 안 바뀐 경우는 형식 검사 전에 걸러낸다.
    jersey_ok = bool(_JERSEY_RE.match(jersey) or jersey in ("미상", "벤치"))
    if not jersey_ok and _DUP_JERSEY_MARK not in jersey:
        raise HTTPException(status_code=400, detail="등번호는 숫자(0~999) 또는 '미상'·'벤치'만 입력할 수 있습니다.")
    conn = db.get_connection()
    try:
        row = conn.execute("SELECT id, team_name, jersey_no, home_category FROM players WHERE id = ?", (pid,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="선수를 찾을 수 없습니다.")
        if str(row["jersey_no"] or "") == jersey:
            return False
        if not jersey_ok:
            raise HTTPException(status_code=400, detail="등번호는 숫자(0~999) 또는 '미상'·'벤치'만 입력할 수 있습니다.")
        clash = conn.execute(
            "SELECT id FROM players WHERE team_name = ? AND jersey_no = ? AND COALESCE(home_category, '') = ? AND id <> ?",
            (row["team_name"], jersey, str(row["home_category"] or ""), pid),
        ).fetchone()
        if clash:
            raise HTTPException(status_code=409, detail=f"같은 팀에 이미 #{jersey} 선수가 있습니다. (선수 ID {int(clash['id'])})")
        try:
            conn.execute("UPDATE players SET jersey_no = ? WHERE id = ?", (jersey, pid))
            conn.commit()
        except HTTPException:
            raise
        except Exception:
            conn.rollback()   # DB 고유 제약(팀·등번호) 충돌 — 다른 종별의 같은 번호 선수 등
            raise HTTPException(status_code=409, detail=f"같은 팀에 이미 #{jersey} 선수가 있어 등번호를 바꿀 수 없습니다.")
        return True
    finally:
        conn.close()


@app.post("/api/admin/players/{pid}")
def api_admin_update_player(pid: int, body: AdminPlayerUpdate, request: Request):
    _check_admin(request, body.pin)
    jersey_changed = _admin_change_jersey(pid, body.jersey_no) if body.jersey_no is not None else False
    db.update_player_consent(pid, body.real_name, body.is_name_public, birth_year=body.birth_year)
    if jersey_changed:
        _log_security_event("ADMIN_PLAYER_JERSEY_CHANGE", request, {"player_id": pid})
    # D16: 인메모리 캐시만 비우면 사전 집계 테이블(player_summary_cache.payload_json)에 남은 옛 이름이 다시 올라온다.
    # → 해당 선수의 집계 payload를 최신 이름으로 고친 뒤 캐시를 비워 즉시 반영한다.
    synced = _sync_player_summary_payload(pid)
    _cache_clear()  # 이름·출생연도 수정이 캐시된 응답에 즉시 반영되도록
    return {"ok": True, "summary_rows_synced": synced, "jersey_changed": jersey_changed}


def _sync_player_summary_payload(pid: int) -> int:
    """관리자가 고친 실명·공개 여부·출생연도를 player_summary_cache의 payload_json에 바로 반영한다. 고친 행 수를 돌려준다."""
    import json as _json
    conn = db.get_connection()
    try:
        prow = conn.execute(
            "SELECT team_name, jersey_no, real_name, is_name_public, birth_year FROM players WHERE id = ?", (pid,)
        ).fetchone()
        if not prow:
            return 0
        is_pub = _is_public_flag(prow["is_name_public"])
        rname = str(prow["real_name"] or "").strip()
        jno = str(prow["jersey_no"] or "")
        unknown = jno in ("미상", "벤치")
        show_name = _shows_real_name(rname, jno, is_pub)
        name_disp = rname if show_name else ("-" if unknown else "미등록")
        label = db.format_player_label(prow["team_name"], prow["jersey_no"], rname, 1 if show_name else 0)
        rows = conn.execute(
            "SELECT period, payload_json FROM player_summary_cache WHERE player_id = ?", (pid,)
        ).fetchall()
        n = 0
        for r in rows:
            try:
                payload = _json.loads(r["payload_json"])
            except Exception:
                continue
            payload["real_name"] = rname
            if "jersey_no" in payload:
                payload["jersey_no"] = jno
            payload["is_name_public"] = 1 if is_pub else 0
            payload["name_display"] = name_disp
            payload["player_label"] = label
            payload["display_name"] = f"{prow['team_name']} {label}"
            if prow["birth_year"] is not None:
                payload["birth_year"] = prow["birth_year"]
            conn.execute(
                "UPDATE player_summary_cache SET name_display = ?, payload_json = ? WHERE player_id = ? AND period = ?",
                (name_disp, _json.dumps(payload, ensure_ascii=False), pid, r["period"]),
            )
            n += 1
        conn.commit()
        return n
    except Exception:
        return 0
    finally:
        conn.close()


@app.get("/api/admin/players/{pid}")
def api_admin_get_player(pid: int, request: Request):
    """관리자 인증 요청에 선수 원본 정보(실명·공개 플래그·출생연도)를 돌려준다(응답은 no-store)."""
    _check_admin(request)
    conn = db.get_connection()
    try:
        row = conn.execute(
            "SELECT id, team_name, jersey_no, real_name, is_name_public, birth_year FROM players WHERE id = ?",
            (pid,),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="선수를 찾을 수 없습니다.")
    return {
        "player_id": int(row["id"]),
        "team_name": row["team_name"],
        "jersey_no": str(row["jersey_no"] or ""),
        "real_name": str(row["real_name"] or ""),
        "is_name_public": 1 if _is_public_flag(row["is_name_public"]) else 0,
        "birth_year": row["birth_year"],
    }


# ==================== 회원가입·로그인 (PBKDF2-SHA256 + 무상태 HMAC 토큰) ====================
import base64
import secrets

_AUTH_SECRET_ENV = os.environ.get("HOOPSTAT_AUTH_SECRET")
_AUTH_SECRET_IS_DEFAULT = _AUTH_SECRET_ENV is None or not _AUTH_SECRET_ENV.strip()
_AUTH_SECRET = ("hs-auth-2026-korea-bball-key-v1" if _AUTH_SECRET_IS_DEFAULT else _AUTH_SECRET_ENV.strip()).encode("utf-8")


@app.on_event("startup")
def _warn_insecure_defaults():
    """A2·A3: 환경변수가 없어 공개된 기본값으로 동작 중이면 시작 로그에 경고를 남긴다(서버는 계속 기동)."""
    if _ADMIN_PIN_IS_DEFAULT:
        print(
            "[HOOPSTAT_SEC] WARNING: HOOPSTAT_ADMIN_PIN 환경변수가 없어 공개된 기본 관리자 PIN으로 동작 중입니다. "
            "Cloud Run에 길고 무작위인 HOOPSTAT_ADMIN_PIN을 즉시 설정하세요. (GitHub Actions 시크릿도 같은 값으로)",
            flush=True,
        )
    if _AUTH_SECRET_IS_DEFAULT:
        print(
            "[HOOPSTAT_SEC] WARNING: HOOPSTAT_AUTH_SECRET 환경변수가 없어 공개된 기본 서명키로 동작 중입니다. "
            "누구나 회원 로그인 토큰을 위조할 수 있으니 Cloud Run에 무작위 HOOPSTAT_AUTH_SECRET을 즉시 설정하세요.",
            flush=True,
        )
    if _DOCS_ENABLED:
        print("[HOOPSTAT_SEC] WARNING: HOOPSTAT_ENABLE_DOCS=1 — /docs, /openapi.json 이 공개되어 있습니다.", flush=True)
_ALLOWED_ROLES = {"선수", "학부모", "학원·클럽", "단체·협회", "감독·코치", "동호인", "기타"}
_ROLE_ALIASES = {"코치·감독": "감독·코치", "코치": "감독·코치", "감독": "감독·코치", "동호회": "동호인"}
_TERMS_VERSION = "2026-12-25"   # /terms · /privacy 문서 판. 문서를 고치면 함께 올린다(가입 시 동의한 판을 기록).
_EMAIL_RE = re.compile(r"^[^@\s|]+@[^@\s|]+\.[^@\s|]+$")
_AUTH_TABLES_LOCK = threading.Lock()
_ALLOWED_PREFIXES = {"문의", "건의", "기록수정", "기타"}
_AUTH_BOARD_TABLES_READY = False


def _add_columns_if_missing(conn, table: str, columns: tuple) -> None:
    """기존 테이블에 없는 컬럼만 추가한다. columns = ((이름, "타입 DEFAULT ..."), ...). 테이블·컬럼명은 코드 상수만 넘긴다."""
    if os.environ.get("DATABASE_URL", "").strip():
        for name, ddl in columns:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {name} {ddl}")
        return
    have = {str(r[1]) for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    for name, ddl in columns:
        if name not in have:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")


def _ensure_auth_and_board_tables(conn):
    if _AUTH_BOARD_TABLES_READY:
        return
    with _AUTH_TABLES_LOCK:   # 동시 첫 요청이 테이블 생성·컬럼 추가를 겹쳐 실행하지 않게 한다
        _ensure_auth_and_board_tables_locked(conn)


def _ensure_auth_and_board_tables_locked(conn):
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
    # Batch D: 약관 동의 기록 · 비밀번호 재설정 시 기존 토큰 무효화용 컬럼 (기존 회원 행은 기본값으로 채워진다)
    _add_columns_if_missing(conn, "users", (
        ("terms_agreed_at", "TEXT DEFAULT ''"),
        ("terms_version", "TEXT DEFAULT ''"),
        ("token_version", "INTEGER DEFAULT 0"),
    ))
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


def _make_auth_token(user_id: int, email: str, role: str, token_version: int = 0) -> str:
    """무상태 로그인 토큰. token_version 은 비밀번호 재설정 때마다 1씩 올라가 그 전에 발급된 토큰을 모두 무효화한다.
    (버전 0은 Batch D 이전 형식 "uid|email|role|exp" 그대로라 기존 로그인 토큰도 계속 유효하다.)"""
    exp = int(time.time()) + 30 * 86400
    raw = f"{user_id}|{email}|{role}|{exp}"
    if int(token_version or 0) > 0:
        raw += f"|v{int(token_version)}"
    payload = base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii")
    sig = hmac.new(_AUTH_SECRET, payload.encode("ascii"), hashlib.sha256).hexdigest()[:32]
    return f"{payload}.{sig}"


def _parse_auth_token(token: str) -> dict | None:
    try:
        payload, sig = (token or "").strip().split(".", 1)
        expected = hmac.new(_AUTH_SECRET, payload.encode("ascii"), hashlib.sha256).hexdigest()[:32]
        if not hmac.compare_digest(sig, expected):
            return None
        raw = base64.urlsafe_b64decode(payload.encode("ascii")).decode("utf-8")
        ver = 0
        m_ver = re.search(r"\|v(\d{1,9})$", raw)
        if m_ver:
            ver = int(m_ver.group(1))
            raw = raw[:m_ver.start()]
        uid_s, email, role, exp_s = raw.split("|", 3)
        if int(exp_s) < int(time.time()):
            return None
        return {"user_id": int(uid_s), "email": email, "role": role, "token_version": ver}
    except Exception:
        return None


def _current_user_from_request(request: Request) -> dict | None:
    tok = (request.headers.get("x-hs-token") or "").strip()
    if not tok:
        authz = (request.headers.get("authorization") or "").strip()
        if authz.lower().startswith("bearer "):
            tok = authz[7:].strip()
    info = _parse_auth_token(tok)
    if not info:
        return None
    conn = db.get_connection()
    try:
        _ensure_auth_and_board_tables(conn)
        row = conn.execute(
            "SELECT id, email, name, role, org_name, birth_year, verified_status, created_at, token_version FROM users WHERE id = ?",
            (info["user_id"],),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    user = dict(row)
    # 비밀번호를 재설정하면 token_version 이 올라가 그 전에 발급된 토큰은 여기서 걸러진다.
    if int(user.pop("token_version", 0) or 0) != int(info.get("token_version") or 0):
        return None
    return user


class RegisterBody(BaseModel):
    email: str
    password: str
    name: str
    role: str = "선수"
    org_name: str = ""
    birth_year: Optional[int] = None
    # 이용약관·개인정보처리방침 동의. True 면 동의 시각·문서 판을 기록한다. 명시적으로 False 면 가입을 거절한다.
    # (None = 배포 직후 브라우저에 남아 있는 이전 화면 호환용. 화면은 모두 True 를 보낸다.)
    agree_terms: Optional[bool] = None


class LoginBody(BaseModel):
    email: str
    password: str


@app.post("/api/auth/register")
def api_auth_register(body: RegisterBody):
    email = (body.email or "").strip().lower()
    if len(email) < 5 or len(email) > 120 or not _EMAIL_RE.match(email):
        raise HTTPException(status_code=400, detail="올바른 이메일 주소를 입력해 주세요.")
    if len(body.password or "") < 6:
        raise HTTPException(status_code=400, detail="비밀번호는 6자 이상으로 입력해 주세요.")
    if len(body.password) > 200:
        raise HTTPException(status_code=400, detail="비밀번호가 너무 깁니다.")
    if body.agree_terms is False:
        raise HTTPException(status_code=400, detail="이용약관과 개인정보처리방침에 동의해야 가입할 수 있습니다.")
    name = (body.name or "").strip()[:30]
    if len(name) < 2:
        raise HTTPException(status_code=400, detail="이름(또는 닉네임)을 2자 이상 입력해 주세요.")
    role = _ROLE_ALIASES.get((body.role or "").strip(), (body.role or "").strip())
    if role not in _ALLOWED_ROLES:
        role = "선수"
    org_name = (body.org_name or "").strip()[:60]
    now_s = _kst_now().strftime("%Y-%m-%d %H:%M:%S")
    pw_hash = _hash_password(body.password)
    agreed_at, agreed_ver = (now_s, _TERMS_VERSION) if body.agree_terms else ("", "")

    conn = db.get_connection()
    try:
        _ensure_auth_and_board_tables(conn)
        exists = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if exists:
            raise HTTPException(status_code=409, detail="이미 가입된 이메일입니다. 로그인해 주세요.")
        cur = conn.execute(
            """
            INSERT INTO users (email, password_hash, name, role, org_name, birth_year, verified_status, created_at,
                               terms_agreed_at, terms_version)
            VALUES (?, ?, ?, ?, ?, ?, '미인증', ?, ?, ?)
            """,
            (email, pw_hash, name, role, org_name, body.birth_year, now_s, agreed_at, agreed_ver),
        )
        uid = int(cur.lastrowid)
        conn.commit()
    finally:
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
    try:
        _ensure_auth_and_board_tables(conn)
        row = conn.execute(
            "SELECT id, email, password_hash, name, role, org_name, verified_status, token_version FROM users WHERE email = ?",
            (email,),
        ).fetchone()
    finally:
        conn.close()
    if not row or not _verify_password(body.password or "", row["password_hash"]):
        raise HTTPException(status_code=401, detail="이메일 또는 비밀번호가 올바르지 않습니다.")
    token = _make_auth_token(int(row["id"]), row["email"], row["role"], int(row["token_version"] or 0))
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
    pin: str = ""
    admin_reply: str
    status: str = "답변완료"


@app.get("/api/board")
def api_board_list(prefix: str = "전체", q: str = "", limit: int = 30):
    limit = max(1, min(50, int(limit or 30)))
    conn = db.get_connection()
    try:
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
            # W1: 회원 번호(user_id)는 화면이 쓰지 않는 내부 값이라 공개 목록에서 뺐다.
            f"SELECT id, prefix, title, content, author_name, author_role, status, admin_reply, created_at FROM board_posts {wsql} ORDER BY id DESC LIMIT ?",
            tuple(params) + (limit,),
        ).fetchall()
    finally:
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
    now_s = _kst_now().strftime("%Y-%m-%d %H:%M:%S")

    conn = db.get_connection()
    try:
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
    finally:
        conn.close()
    return {"ok": True, "id": pid, "message": f"[{prefix}] 글이 등록되었습니다."}


@app.post("/api/board/{post_id}/reply")
def api_board_reply(post_id: int, body: BoardReplyBody, request: Request):
    _check_admin(request, body.pin)
    st = body.status if body.status in ("접수", "처리중", "답변완료") else "답변완료"
    conn = db.get_connection()
    try:
        _ensure_auth_and_board_tables(conn)
        conn.execute(
            "UPDATE board_posts SET admin_reply = ?, status = ? WHERE id = ?",
            ((body.admin_reply or "").strip()[:2000], st, post_id),
        )
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "message": "관리자 답변이 등록되었습니다."}


@app.post("/api/admin/muse/sync")
def api_admin_muse_sync(request: Request, body: Optional[AdminPinBody] = None, file_id: str = "1GkcJFOABz0l10AkNpHhjHI4W36lLSt38"):
    _check_admin(request, body.pin if body else "", allow_env=True)
    import import_muse_2026_pg
    res = import_muse_2026_pg.sync_from_gdrive(file_id=file_id)
    if res.get("ok") and (res.get("schedules_added", 0) > 0 or res.get("games_added", 0) > 0):
        _cache_clear()
    return res


class YtRotationBody(AdminPinBody):
    api_key: str = ""


@app.post("/api/admin/youtube/team-rotation")
def api_admin_yt_team_rotation(body: YtRotationBody, request: Request, max_batches: int = 95, start_date: str = "2026-01-01"):
    _check_admin(request, body.pin, allow_env=True)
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
    try:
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
    finally:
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
    now_s = _kst_now().strftime("%Y-%m-%d %H:%M:%S")
    organizer = (body.organizer or user.get("org_name") or user.get("name") or "").strip()[:60]
    conn = db.get_connection()
    try:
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
    finally:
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
    now_s = _kst_now().strftime("%Y-%m-%d %H:%M:%S")
    conn = db.get_connection()
    try:
        _ensure_recruit_tables(conn)
        exists = conn.execute("SELECT id, title FROM tournament_notices WHERE id = ?", (notice_id,)).fetchone()
        if not exists:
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
    finally:
        conn.close()
    return {"ok": True, "message": f"[{exists['title']}] {tname} 참가 신청이 접수되었습니다!"}


# ==================== Batch D: 전용 관리자 페이지(/admin) · 회원가입/로그인 페이지 · 비밀번호 재설정 · 법적 페이지 · 정정/삭제 요청 ====================
import smtplib
from email.mime.text import MIMEText

_PAGE_CACHE: dict = {}
_PAGE_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
    "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)
# W1: 회원·법적 고지 페이지는 메인 화면과 같은 Pretendard 가변 서브셋 글꼴(약 0.5MB, 필요한 글자 조각만 받음)을 쓴다.
#     글꼴 CDN 은 스타일시트(style-src)와 글꼴 파일(font-src)에만 허용한다. 스크립트·연결은 여전히 같은 출처만.
#     관리자 페이지(/admin)는 외부 요청을 전혀 하지 않는 기존 정책(_PAGE_CSP)을 그대로 쓴다.
_FONT_CDN = "https://cdn.jsdelivr.net"
_PAGE_CSP_FONT = (
    f"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' {_FONT_CDN}; font-src 'self' {_FONT_CDN}; "
    "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)
_RL_FORM: dict[str, deque] = {}          # 공개 폼(정정·삭제 요청, 비밀번호 재설정) 전용 호출 제한 버킷
_REMOVAL_STATUSES = ("접수", "처리완료", "반려")
_REMOVAL_REQUESTER_TYPES = ("선수 본인", "보호자(법정대리인)", "지도자·팀 관계자", "기타")
_REMOVAL_REQUEST_TYPES = ("정정", "비공개", "삭제")
_APPLICATION_STATUSES = ("접수", "확인", "승인", "반려")
_INQUIRY_STATUSES = ("접수", "처리중", "답변완료")
_PW_RESET_CODE_TTL = 30 * 60             # 재설정 코드 유효 시간: 30분
_PW_RESET_PENDING_TTL = 24 * 3600        # 메일 미설정 시 운영자 발급 대기 시간: 24시간
_PW_RESET_MAX_ATTEMPTS = 5               # 코드 1개당 입력 허용 횟수
_PW_RESET_MAX_ATTEMPTS_DAY = 15          # 회원 1명당 24시간 누적 입력 허용 횟수(코드 재발급으로 5회 제한을 우회하지 못하게)
_PW_RESET_MAX_REQUESTS_HOUR = 3          # 회원 1명당 1시간 재설정 요청 횟수
_PW_RESET_FAIL_MSG = "재설정 코드가 올바르지 않거나 만료되었습니다. 코드를 다시 확인하거나 재설정을 새로 요청해 주세요."
_BATCH_D_TABLES_READY = False
_CACHE_REFRESH_LOCK = threading.Lock()


def _page_response(filename: str, private: bool = False, webfont: bool = True) -> HTMLResponse:
    """web_static 의 독립 HTML 페이지를 내려준다. private 페이지(/admin·/login·/signup)는 어떤 캐시에도 저장하지 않고 색인도 막는다.
    webfont=False(관리자 페이지)는 글꼴 CDN 도 허용하지 않는 가장 엄격한 CSP 를 쓴다."""
    path = os.path.join(STATIC_DIR, filename)
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        raise HTTPException(status_code=404, detail="페이지를 찾을 수 없습니다.")
    cached = _PAGE_CACHE.get(filename)
    if not cached or cached[0] != mtime:
        with open(path, encoding="utf-8") as f:
            cached = (mtime, f.read())
        _PAGE_CACHE[filename] = cached
    headers = {
        "Content-Security-Policy": _PAGE_CSP_FONT if webfont else _PAGE_CSP,
        "X-Frame-Options": "DENY",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer" if private else "same-origin",
    }
    if private:
        headers["Cache-Control"] = _NO_STORE
        headers["Pragma"] = "no-cache"
        headers["X-Robots-Tag"] = "noindex, nofollow"
    else:
        headers["Cache-Control"] = "public, max-age=300, s-maxage=600"
    return HTMLResponse(cached[1], headers=headers)


@app.get("/admin", response_class=HTMLResponse)
def serve_admin_page():
    return _page_response("admin.html", private=True, webfont=False)


@app.get("/login", response_class=HTMLResponse)
def serve_login_page():
    return _page_response("auth.html", private=True)


@app.get("/signup", response_class=HTMLResponse)
def serve_signup_page():
    return _page_response("auth.html", private=True)


@app.get("/privacy", response_class=HTMLResponse)
def serve_privacy_page():
    return _page_response("privacy.html")


@app.get("/terms", response_class=HTMLResponse)
def serve_terms_page():
    return _page_response("terms.html")


@app.get("/request-removal", response_class=HTMLResponse)
def serve_request_removal_page():
    return _page_response("request_removal.html")


@app.get("/account-deletion", response_class=HTMLResponse)
def serve_account_deletion_page():
    """W1: 회원 탈퇴(계정 삭제) 전용 페이지. 앱 안 메뉴와 스토어 심사 서류의 "계정 삭제 주소"가 모두 이 주소를 가리킨다.
    로그인하지 않은 사람도 열 수 있어야 하므로 공개 페이지다(개인정보는 HTML 에 없고, 스크립트가 로그인 상태만 확인한다)."""
    return _page_response("account_deletion.html")


def _legacy_page_redirect(target: str) -> Response:
    return Response(status_code=301, headers={"Location": target, "Cache-Control": "public, max-age=3600"})


@app.get("/privacy.html", include_in_schema=False)
def legacy_privacy_html():
    return _legacy_page_redirect("/privacy")


@app.get("/terms.html", include_in_schema=False)
def legacy_terms_html():
    return _legacy_page_redirect("/terms")


@app.get("/request_removal.html", include_in_schema=False)
def legacy_request_removal_html():
    return _legacy_page_redirect("/request-removal")


@app.get("/account_deletion.html", include_in_schema=False)
def legacy_account_deletion_html():
    return _legacy_page_redirect("/account-deletion")


# ---- W1: 앱 링크 인증 파일 (Android App Links · iOS Universal Links) ----
# firebase.json 은 점(.)으로 시작하는 경로를 정적 배포에서 빼므로 서버 라우트로 내려준다(모든 경로가 Cloud Run 으로 넘어온다).
# 값은 Cloud Run 환경변수로 넣는다. 미설정이어도 404 가 아니라 "연결된 앱 없음"을 뜻하는 올바른 JSON 을 200 으로 돌려준다.
#   HOOPSTAT_ANDROID_SHA256 : 앱 서명 인증서 SHA-256 지문(쉼표로 여러 개. Play 앱 서명 키 + 업로드 키)
#   HOOPSTAT_APPLE_TEAM_ID  : Apple Developer 팀 ID(영문 대문자·숫자 10자)
_APP_PACKAGE_ID = "app.hoopstat.mobile"          # Android applicationId = iOS 번들 ID (mobile_app/capacitor.config.ts)
_SHA256_FP_RE = re.compile(r"^(?:[0-9A-F]{2}:){31}[0-9A-F]{2}$")
_APPLE_TEAM_ID_RE = re.compile(r"^[A-Z0-9]{10}$")
_WELL_KNOWN_CC = "public, max-age=300, s-maxage=300"   # 환경변수를 넣은 뒤 5분 안에 반영되게 짧게


def _android_cert_fingerprints() -> list[str]:
    """HOOPSTAT_ANDROID_SHA256 에서 형식이 맞는 지문만 골라 'AA:BB:…'(대문자, 콜론 구분) 로 돌려준다. 콜론 없는 64자 16진수도 받는다."""
    out: list[str] = []
    for part in re.split(r"[,;\s]+", os.environ.get("HOOPSTAT_ANDROID_SHA256", "")):
        fp = part.strip().upper()
        if re.fullmatch(r"[0-9A-F]{64}", fp):
            fp = ":".join(fp[i:i + 2] for i in range(0, 64, 2))
        if _SHA256_FP_RE.match(fp) and fp not in out:
            out.append(fp)
    return out


@app.get("/.well-known/assetlinks.json", include_in_schema=False)
def well_known_assetlinks():
    fps = _android_cert_fingerprints()
    statements = [{
        "relation": ["delegate_permission/common.handle_all_urls"],
        "target": {"namespace": "android_app", "package_name": _APP_PACKAGE_ID, "sha256_cert_fingerprints": fps},
    }] if fps else []
    return JSONResponse(statements, headers={"Cache-Control": _WELL_KNOWN_CC})


@app.get("/.well-known/apple-app-site-association", include_in_schema=False)
def well_known_apple_app_site_association():
    team = os.environ.get("HOOPSTAT_APPLE_TEAM_ID", "").strip().upper()
    if _APPLE_TEAM_ID_RE.match(team):
        body = {
            "applinks": {
                "details": [{
                    "appIDs": [f"{team}.{_APP_PACKAGE_ID}"],
                    # 앞에서부터 차례로 맞춰 본다 → 제외 규칙을 먼저 둔다(API·정적 파일·관리자 화면은 앱이 가로채지 않는다).
                    "components": [
                        {"/": "/api/*", "exclude": True},
                        {"/": "/static/*", "exclude": True},
                        {"/": "/admin*", "exclude": True},
                        {"/": "/.well-known/*", "exclude": True},
                        {"/": "*"},
                    ],
                }],
            },
        }
    else:
        body = {"applinks": {"apps": [], "details": []}}
    # 확장자가 없는 주소라 Content-Type 을 명시한다(Apple 은 application/json · 리다이렉트 없음 · HTTPS 를 요구한다).
    return Response(
        _json_mod.dumps(body, ensure_ascii=False, separators=(",", ":")),
        media_type="application/json",
        headers={"Cache-Control": _WELL_KNOWN_CC},
    )


def _ensure_batch_d_tables(conn):
    """정정·삭제 요청, 비밀번호 재설정 코드 테이블을 처음 쓸 때 만든다(회원·문의·대회 신청 테이블도 함께 보장)."""
    global _BATCH_D_TABLES_READY
    _ensure_auth_and_board_tables(conn)
    _ensure_recruit_tables(conn)
    if _BATCH_D_TABLES_READY:
        return
    with _AUTH_TABLES_LOCK:
        if _BATCH_D_TABLES_READY:
            return
        is_pg = bool(os.environ.get("DATABASE_URL", "").strip())
        pk = "SERIAL PRIMARY KEY" if is_pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS removal_requests (
                id {pk},
                requester_type TEXT NOT NULL,
                requester_name TEXT NOT NULL DEFAULT '',
                contact TEXT NOT NULL,
                request_type TEXT NOT NULL DEFAULT '삭제',
                target_player TEXT NOT NULL DEFAULT '',
                target_team TEXT NOT NULL DEFAULT '',
                target_url TEXT NOT NULL DEFAULT '',
                reason TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT '접수',
                admin_memo TEXT NOT NULL DEFAULT '',
                consent_at TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT ''
            )
            """
        )
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS password_reset_codes (
                id {pk},
                user_id INTEGER NOT NULL,
                email TEXT NOT NULL,
                code_hash TEXT NOT NULL DEFAULT '',
                expires_at INTEGER NOT NULL DEFAULT 0,
                attempts INTEGER NOT NULL DEFAULT 0,
                used_at TEXT NOT NULL DEFAULT '',
                issued_by TEXT NOT NULL DEFAULT 'pending',
                created_epoch INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.commit()
        _BATCH_D_TABLES_READY = True


def _now_str() -> str:
    return _kst_now().strftime("%Y-%m-%d %H:%M:%S")


def _rl_blocked(key: str, max_n: int, window: float) -> bool:
    now = time.time()
    with _RL_LOCK:
        return len(_rl_recent(_RL_FORM, key, now, window)) >= max_n


def _rl_note(key: str, window: float) -> None:
    now = time.time()
    with _RL_LOCK:
        if len(_RL_FORM) > 5000:
            _RL_FORM.clear()
        _rl_recent(_RL_FORM, key, now, window).append(now)


def _rl_allow(key: str, max_n: int, window: float) -> bool:
    """window 초 안에 max_n 번까지만 허용한다. 허용이면 기록하고 True."""
    now = time.time()
    with _RL_LOCK:
        if len(_RL_FORM) > 5000:
            _RL_FORM.clear()
        q = _rl_recent(_RL_FORM, key, now, window)
        if len(q) >= max_n:
            return False
        q.append(now)
        return True


def _too_many(detail: str) -> HTTPException:
    return HTTPException(status_code=429, detail=detail, headers={"Retry-After": "60"})


def _check_admin_pii(request: Request):
    """회원 이메일·신청자 연락처처럼 개인정보를 돌려주는 관리자 API용 인증.
    운영(Cloud Run)에서 공개된 기본 PIN 으로는 열리지 않게 한다 — HOOPSTAT_ADMIN_PIN 을 설정해야 쓸 수 있다."""
    _check_admin(request)
    with _ADMIN_PIN_LOCK:
        stored = _ADMIN_PIN_STATE["hash"]   # 바로 위 _check_admin 이 방금 DB에서 읽은 값
    if _admin_pin_public_default(stored) and _ON_CLOUD_RUN:
        raise HTTPException(
            status_code=409,
            detail="기본 관리자 PIN 으로는 개인정보 관리 기능을 쓸 수 없습니다. Cloud Run 환경변수 HOOPSTAT_ADMIN_PIN 을 설정한 뒤 다시 로그인해 주세요.",
        )


def _clip(v, n: int) -> str:
    return str(v or "").strip()[:n]


def _limit(v, default: int, cap: int) -> int:
    try:
        return max(1, min(cap, int(v or default)))
    except (TypeError, ValueError):
        return default


# ---------- 정보 정정·비공개·삭제 요청 (공개 접수 → /admin 에서 처리) ----------
class RemovalRequestBody(BaseModel):
    requester_type: str = ""
    requester_name: str = ""
    contact: str = ""
    request_type: str = "삭제"
    target_player: str = ""
    target_team: str = ""
    target_url: str = ""
    reason: str = ""
    consent: bool = False
    website: str = ""   # 사람 눈에는 안 보이는 칸. 자동 등록 프로그램이 채우면 저장하지 않는다.


@app.post("/api/removal-requests", status_code=201)
def api_create_removal_request(body: RemovalRequestBody, request: Request):
    ok_msg = "요청이 접수되었습니다. 운영팀이 확인한 뒤 남겨 주신 연락처로 처리 결과를 알려 드립니다."
    if (body.website or "").strip():
        return {"ok": True, "message": ok_msg}
    if body.consent is not True:
        raise HTTPException(status_code=400, detail="개인정보 수집·이용에 동의해야 요청을 접수할 수 있습니다.")
    requester_type = _clip(body.requester_type, 30)
    request_type = _clip(body.request_type, 10)
    if requester_type not in _REMOVAL_REQUESTER_TYPES:
        raise HTTPException(status_code=400, detail="요청자 유형을 선택해 주세요.")
    if request_type not in _REMOVAL_REQUEST_TYPES:
        raise HTTPException(status_code=400, detail="요청 종류(정정·비공개·삭제)를 선택해 주세요.")
    contact = _clip(body.contact, 120)
    if len(contact) < 7:
        raise HTTPException(status_code=400, detail="처리 결과를 받을 연락처(전화번호 또는 이메일)를 정확히 입력해 주세요.")
    target_player, target_team = _clip(body.target_player, 60), _clip(body.target_team, 80)
    if not target_player and not target_team:
        raise HTTPException(status_code=400, detail="대상 선수 이름 또는 팀 이름을 입력해 주세요.")
    reason = _clip(body.reason, 2000)
    if len(reason) < 5:
        raise HTTPException(status_code=400, detail="요청 사유를 5자 이상 입력해 주세요.")
    ip = _client_ip(request)
    if not _rl_allow(f"removal:{ip}", 5, 600.0):
        raise _too_many("요청이 너무 많습니다. 10분 후 다시 시도해 주세요.")
    now_s = _now_str()
    conn = db.get_connection()
    try:
        _ensure_batch_d_tables(conn)
        cur = conn.execute(
            """
            INSERT INTO removal_requests (
                requester_type, requester_name, contact, request_type, target_player, target_team, target_url,
                reason, status, admin_memo, consent_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '접수', '', ?, ?, ?)
            """,
            (requester_type, _clip(body.requester_name, 40), contact, request_type, target_player, target_team,
             _clip(body.target_url, 300), reason, now_s, now_s, now_s),
        )
        rid = int(cur.lastrowid)
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "id": rid, "message": ok_msg}


class RemovalStatusBody(BaseModel):
    status: str
    admin_memo: Optional[str] = None


@app.get("/api/admin/removal-requests")
def api_admin_removal_requests(request: Request, status: str = "전체", limit: int = 200):
    _check_admin_pii(request)
    conn = db.get_connection()
    try:
        _ensure_batch_d_tables(conn)
        where, params = "", []
        if status in _REMOVAL_STATUSES:
            where, params = "WHERE status = ?", [status]
        rows = conn.execute(
            f"""
            SELECT id, requester_type, requester_name, contact, request_type, target_player, target_team, target_url,
                   reason, status, admin_memo, created_at, updated_at
            FROM removal_requests {where}
            ORDER BY CASE WHEN status = '접수' THEN 0 ELSE 1 END, id DESC LIMIT ?
            """,
            tuple(params) + (_limit(limit, 200, 500),),
        ).fetchall()
    finally:
        conn.close()
    return {"requests": [dict(r) for r in rows], "statuses": list(_REMOVAL_STATUSES)}


@app.post("/api/admin/removal-requests/{req_id}/status")
def api_admin_removal_status(req_id: int, body: RemovalStatusBody, request: Request):
    _check_admin_pii(request)
    if body.status not in _REMOVAL_STATUSES:
        raise HTTPException(status_code=400, detail="상태는 접수 · 처리완료 · 반려 중 하나여야 합니다.")
    conn = db.get_connection()
    try:
        _ensure_batch_d_tables(conn)
        if body.admin_memo is None:
            cur = conn.execute(
                "UPDATE removal_requests SET status = ?, updated_at = ? WHERE id = ?", (body.status, _now_str(), req_id))
        else:
            cur = conn.execute(
                "UPDATE removal_requests SET status = ?, admin_memo = ?, updated_at = ? WHERE id = ?",
                (body.status, _clip(body.admin_memo, 1000), _now_str(), req_id),
            )
        changed = cur.rowcount
        conn.commit()
    finally:
        conn.close()
    if changed != 1:
        raise HTTPException(status_code=404, detail="요청을 찾을 수 없습니다.")
    _log_security_event("ADMIN_REMOVAL_STATUS", request, {"request_id": req_id, "status": body.status})
    return {"ok": True, "id": req_id, "status": body.status}


# ---------- 관리자 대시보드 개요 · 캐시 갱신 ----------
def _admin_scalar(conn, sql: str, params: tuple = ()) -> int:
    row = conn.execute(sql, params).fetchone()
    return int((row[0] if row else 0) or 0)


@app.get("/api/admin/overview")
def api_admin_overview(request: Request):
    _check_admin(request)
    now = int(time.time())
    conn = db.get_connection()
    try:
        _ensure_batch_d_tables(conn)
        big = _cache_get("__admin_counts__")   # 수십만 행 COUNT 는 60초만 기억해 둔다
        if big is None:
            big = _cache_set("__admin_counts__", {
                "games": _admin_scalar(conn, "SELECT COUNT(*) FROM games"),
                "players": _admin_scalar(conn, "SELECT COUNT(*) FROM players"),
                "events": _admin_scalar(conn, "SELECT COUNT(*) FROM events"),
            }, ttl=60.0)
        data = {
            **big,
            "users": _admin_scalar(conn, "SELECT COUNT(*) FROM users"),
            "pending_applications": _admin_scalar(conn, "SELECT COUNT(*) FROM tournament_applications WHERE status = '접수'"),
            "pending_inquiries": _admin_scalar(conn, "SELECT COUNT(*) FROM board_posts WHERE status <> '답변완료'"),
            "pending_removal_requests": _admin_scalar(conn, "SELECT COUNT(*) FROM removal_requests WHERE status = '접수'"),
            "pending_password_resets": _admin_scalar(
                conn,
                "SELECT COUNT(*) FROM password_reset_codes WHERE used_at = '' AND issued_by = 'pending' AND expires_at > ?",
                (now,),
            ),
        }
    finally:
        conn.close()
    with _CACHE_LOCK:
        data["cache_keys"] = len(_API_CACHE)
    data["server_time"] = _now_str()
    data["mail_configured"] = _smtp_config() is not None
    stored_pin_hash = _load_admin_pin_hash()
    data["pin_is_default"] = _admin_pin_public_default(stored_pin_hash)
    data["pii_locked"] = bool(data["pin_is_default"] and _ON_CLOUD_RUN)
    data["must_change_pin"] = _admin_must_change_pin(stored_pin_hash)   # 초기 PIN 그대로면 화면이 '첫 로그인 비밀번호 변경' 창을 띄운다
    data["pin_changed"] = bool(stored_pin_hash)
    return data


@app.post("/api/admin/cache/refresh")
def api_admin_cache_refresh(request: Request):
    """라이브 캐시 즉시 갱신: 서버 메모리 캐시를 비우고 핵심 캐시(경기·순위·홈 개요)를 이 요청 안에서 바로 다시 채운다."""
    _check_admin(request)
    if not _CACHE_REFRESH_LOCK.acquire(blocking=False):
        return {"ok": True, "already_running": True, "message": "이미 캐시를 갱신하고 있습니다. 잠시 후 확인해 주세요."}
    t0 = time.time()
    warmed = True
    try:
        _cache_clear()
        try:
            _refresh_core_caches()
        except Exception:
            warmed = False   # 예열이 실패해도 캐시는 비워졌으므로 다음 방문 때 새로 계산된다
        _warm_extra_caches()   # W1: 선수 순위 기본 요청 · 팀 전적 · 지역 순위 · 팀 지도 · 공식 기록 (단계별로 실패를 삼킨다)
    finally:
        _CACHE_REFRESH_LOCK.release()
    _log_security_event("ADMIN_CACHE_REFRESH", request)
    return {
        "ok": True,
        "warmed": warmed,
        "elapsed_ms": int((time.time() - t0) * 1000),
        "message": "라이브 캐시를 갱신했습니다. (방문자 브라우저·CDN에 남은 응답은 1~2분 안에 바뀝니다.)",
    }


# ---------- 선수 실명·등번호 관리 (검색) ----------
@app.get("/api/admin/players")
def api_admin_search_players(request: Request, q: str = "", limit: int = 50):
    """선수 이름·팀 이름으로 검색한다. 띄어 쓴 단어는 모두 포함(AND)해야 한다. 예: "삼성 김"."""
    _check_admin(request)
    tokens = [t for t in _clip(q, 60).split() if t][:4]
    if not tokens:
        return {"players": [], "query": ""}
    where, params = [], []
    for t in tokens:
        like = f"%{t}%"
        where.append("(real_name LIKE ? OR team_name LIKE ?)")
        params.extend([like, like])
    conn = db.get_connection()
    try:
        rows = conn.execute(
            f"""
            SELECT id, team_name, jersey_no, real_name, is_name_public, birth_year, home_category
            FROM players WHERE {' AND '.join(where)}
            ORDER BY team_name, home_category, jersey_no LIMIT ?
            """,
            tuple(params) + (_limit(limit, 50, 100),),
        ).fetchall()
    finally:
        conn.close()
    return {
        "query": " ".join(tokens),
        "players": [
            {
                "player_id": int(r["id"]),
                "team_name": r["team_name"],
                "jersey_no": str(r["jersey_no"] or ""),
                "real_name": str(r["real_name"] or ""),
                "is_name_public": 1 if _is_public_flag(r["is_name_public"]) else 0,
                "birth_year": r["birth_year"],
                "category": str(r["home_category"] or ""),
            }
            for r in rows
        ],
    }


# ---------- 대회 참가 신청 · 문의 관리 ----------
class AdminStatusBody(BaseModel):
    status: str


class AdminInquiryReplyBody(BaseModel):
    admin_reply: Optional[str] = None   # None 이면 답변은 그대로 두고 상태만 바꾼다
    status: str = "답변완료"


@app.get("/api/admin/applications")
def api_admin_applications(request: Request, status: str = "전체", limit: int = 200):
    _check_admin_pii(request)
    conn = db.get_connection()
    try:
        _ensure_batch_d_tables(conn)
        where, params = "", []
        if status in _APPLICATION_STATUSES:
            where, params = "WHERE a.status = ?", [status]
        rows = conn.execute(
            f"""
            SELECT a.id, a.notice_id, n.title AS notice_title, n.event_date, a.team_name, a.category, a.contact_name,
                   a.contact_phone, a.player_count, a.memo, a.status, a.created_at, a.user_id, u.email AS user_email
            FROM tournament_applications a
            LEFT JOIN tournament_notices n ON n.id = a.notice_id
            LEFT JOIN users u ON u.id = a.user_id
            {where}
            ORDER BY CASE WHEN a.status = '접수' THEN 0 ELSE 1 END, a.id DESC LIMIT ?
            """,
            tuple(params) + (_limit(limit, 200, 500),),
        ).fetchall()
    finally:
        conn.close()
    return {"applications": [dict(r) for r in rows], "statuses": list(_APPLICATION_STATUSES)}


@app.post("/api/admin/applications/{app_id}/status")
def api_admin_application_status(app_id: int, body: AdminStatusBody, request: Request):
    _check_admin_pii(request)
    if body.status not in _APPLICATION_STATUSES:
        raise HTTPException(status_code=400, detail="상태는 접수 · 확인 · 승인 · 반려 중 하나여야 합니다.")
    conn = db.get_connection()
    try:
        _ensure_batch_d_tables(conn)
        changed = conn.execute("UPDATE tournament_applications SET status = ? WHERE id = ?", (body.status, app_id)).rowcount
        conn.commit()
    finally:
        conn.close()
    if changed != 1:
        raise HTTPException(status_code=404, detail="신청 내역을 찾을 수 없습니다.")
    return {"ok": True, "id": app_id, "status": body.status}


@app.get("/api/admin/inquiries")
def api_admin_inquiries(request: Request, status: str = "전체", limit: int = 200):
    _check_admin(request)
    conn = db.get_connection()
    try:
        _ensure_batch_d_tables(conn)
        where, params = "", []
        if status in _INQUIRY_STATUSES:
            where, params = "WHERE status = ?", [status]
        elif status == "미처리":
            where = "WHERE status <> '답변완료'"
        rows = conn.execute(
            f"""
            SELECT id, prefix, title, content, author_name, author_role, user_id, status, admin_reply, created_at
            FROM board_posts {where}
            ORDER BY CASE WHEN status = '답변완료' THEN 1 ELSE 0 END, id DESC LIMIT ?
            """,
            tuple(params) + (_limit(limit, 200, 500),),
        ).fetchall()
    finally:
        conn.close()
    return {"inquiries": [dict(r) for r in rows], "statuses": list(_INQUIRY_STATUSES)}


@app.post("/api/admin/inquiries/{post_id}/reply")
def api_admin_inquiry_reply(post_id: int, body: AdminInquiryReplyBody, request: Request):
    _check_admin(request)
    if body.status not in _INQUIRY_STATUSES:
        raise HTTPException(status_code=400, detail="상태는 접수 · 처리중 · 답변완료 중 하나여야 합니다.")
    conn = db.get_connection()
    try:
        _ensure_batch_d_tables(conn)
        if body.admin_reply is None:
            cur = conn.execute("UPDATE board_posts SET status = ? WHERE id = ?", (body.status, post_id))
        else:
            cur = conn.execute(
                "UPDATE board_posts SET admin_reply = ?, status = ? WHERE id = ?",
                (_clip(body.admin_reply, 2000), body.status, post_id),
            )
        changed = cur.rowcount
        conn.commit()
    finally:
        conn.close()
    if changed != 1:
        raise HTTPException(status_code=404, detail="문의 글을 찾을 수 없습니다.")
    return {"ok": True, "id": post_id, "status": body.status, "message": "답변과 상태를 저장했습니다."}


# ---------- 회원 목록 ----------
@app.get("/api/admin/users")
def api_admin_users(request: Request, q: str = "", limit: int = 200):
    _check_admin_pii(request)
    conn = db.get_connection()
    try:
        _ensure_batch_d_tables(conn)
        where, params = "", []
        term = _clip(q, 60)
        if term:
            where, params = "WHERE email LIKE ? OR name LIKE ? OR org_name LIKE ?", [f"%{term}%"] * 3
        rows = conn.execute(
            f"""
            SELECT id, email, name, role, org_name, verified_status, created_at, terms_agreed_at
            FROM users {where} ORDER BY id DESC LIMIT ?
            """,
            tuple(params) + (_limit(limit, 200, 500),),
        ).fetchall()
        total = _admin_scalar(conn, "SELECT COUNT(*) FROM users")
    finally:
        conn.close()
    return {"total": total, "users": [dict(r) for r in rows]}


# ---------- 비밀번호 찾기 · 재설정 ----------
def _smtp_config() -> Optional[dict]:
    """메일 발송 설정(HOOPSTAT_SMTP_HOST / _PORT / _USER / _PASSWORD / _FROM). 호스트가 없으면 None = 메일 미설정."""
    host = os.environ.get("HOOPSTAT_SMTP_HOST", "").strip()
    if not host:
        return None
    try:
        port = int(os.environ.get("HOOPSTAT_SMTP_PORT", "587"))
    except ValueError:
        port = 587
    user = os.environ.get("HOOPSTAT_SMTP_USER", "").strip()
    return {
        "host": host,
        "port": port,
        "user": user,
        "password": os.environ.get("HOOPSTAT_SMTP_PASSWORD", ""),
        "sender": os.environ.get("HOOPSTAT_SMTP_FROM", "").strip() or user,
    }


def _pw_reset_hash(row_id: int, email: str, code: str) -> str:
    """재설정 코드는 평문으로 저장하지 않는다. 로그인 토큰 서명과 겹치지 않게 용도 구분자와 행 id 를 섞어 HMAC 한다."""
    msg = f"hs-pw-reset-v1|{int(row_id)}|{email}|{code}".encode("utf-8")
    return hmac.new(_AUTH_SECRET, msg, hashlib.sha256).hexdigest()


def _new_reset_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def _send_reset_mail(cfg: dict, email: str, code: str) -> None:
    body = (
        "안녕하세요, HoopStat 입니다.\n\n"
        f"비밀번호 재설정 코드: {code}\n\n"
        f"{_SITE_URL}/login 의 '비밀번호 찾기'에서 이 코드를 30분 안에 입력해 주세요.\n"
        "본인이 요청하지 않았다면 이 메일을 무시하셔도 됩니다. 비밀번호는 바뀌지 않습니다.\n"
    )
    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = "[HoopStat] 비밀번호 재설정 코드"
    msg["From"] = cfg["sender"]
    msg["To"] = email
    if cfg["port"] == 465:
        server = smtplib.SMTP_SSL(cfg["host"], cfg["port"], timeout=15)
    else:
        server = smtplib.SMTP(cfg["host"], cfg["port"], timeout=15)
        server.starttls()
    try:
        if cfg["user"]:
            server.login(cfg["user"], cfg["password"])
        server.sendmail(cfg["sender"], [email], msg.as_string())
    finally:
        try:
            server.quit()
        except Exception:
            pass


def _send_reset_mail_async(cfg: dict, email: str, code: str, row_id: int) -> None:
    """응답 시간으로 가입 여부가 드러나지 않게 메일은 별도 스레드에서 보낸다. 실패하면 그 요청을 운영자 발급 대기로 돌린다."""
    def _job():
        try:
            _send_reset_mail(cfg, email, code)
        except Exception as exc:
            print(f"[HOOPSTAT_SEC] WARNING: 비밀번호 재설정 메일 발송 실패(요청 #{row_id}): {type(exc).__name__}", flush=True)
            conn = db.get_connection()
            try:
                conn.execute(
                    "UPDATE password_reset_codes SET code_hash = '', issued_by = 'pending', expires_at = ? WHERE id = ? AND used_at = ''",
                    (int(time.time()) + _PW_RESET_PENDING_TTL, row_id),
                )
                conn.commit()
            except Exception:
                pass
            finally:
                conn.close()

    threading.Thread(target=_job, daemon=True).start()


class PasswordResetRequestBody(BaseModel):
    email: str = ""


class PasswordResetConfirmBody(BaseModel):
    email: str = ""
    code: str = ""
    new_password: str = ""


@app.post("/api/auth/password-reset/request")
def api_password_reset_request(body: PasswordResetRequestBody, request: Request):
    """비밀번호 재설정 요청. 가입 여부와 무관하게 항상 같은 응답을 돌려준다(가입된 이메일인지 알아낼 수 없게)."""
    email = _clip(body.email, 120).lower()
    if not _EMAIL_RE.match(email):
        raise HTTPException(status_code=400, detail="올바른 이메일 주소를 입력해 주세요.")
    if not _rl_allow(f"pwreq:{_client_ip(request)}", 5, 600.0):
        raise _too_many("재설정 요청이 너무 많습니다. 10분 후 다시 시도해 주세요.")
    cfg = _smtp_config()
    now = int(time.time())
    conn = db.get_connection()
    try:
        _ensure_batch_d_tables(conn)
        user = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if user:
            uid = int(user["id"])
            recent = _admin_scalar(
                conn, "SELECT COUNT(*) FROM password_reset_codes WHERE user_id = ? AND created_epoch > ?", (uid, now - 3600))
            if recent < _PW_RESET_MAX_REQUESTS_HOUR:
                # 새 요청이 생기면 이전 미사용 코드·대기 요청은 모두 폐기한다.
                conn.execute("UPDATE password_reset_codes SET expires_at = 0 WHERE user_id = ? AND used_at = ''", (uid,))
                cur = conn.execute(
                    """
                    INSERT INTO password_reset_codes (user_id, email, code_hash, expires_at, attempts, used_at, issued_by, created_epoch, created_at)
                    VALUES (?, ?, '', ?, 0, '', ?, ?, ?)
                    """,
                    (uid, email, now + (_PW_RESET_CODE_TTL if cfg else _PW_RESET_PENDING_TTL),
                     "mail" if cfg else "pending", now, _now_str()),
                )
                row_id = int(cur.lastrowid)
                code = None
                if cfg:
                    code = _new_reset_code()
                    conn.execute(
                        "UPDATE password_reset_codes SET code_hash = ? WHERE id = ?", (_pw_reset_hash(row_id, email, code), row_id))
                conn.commit()
                if cfg and code:
                    _send_reset_mail_async(cfg, email, code, row_id)
    finally:
        conn.close()
    if cfg:
        message = "가입된 이메일이라면 6자리 재설정 코드를 메일로 보냈습니다. 30분 안에 아래에 입력해 주세요. (메일이 안 보이면 스팸함도 확인해 주세요.)"
    else:
        message = (
            "재설정 요청을 접수했습니다. 지금은 자동 메일 발송을 준비 중이라, 가입된 이메일이라면 운영팀이 확인한 뒤 "
            "그 이메일 주소로 6자리 재설정 코드를 직접 보내 드립니다. 코드를 받으면 아래에 입력해 주세요."
        )
    return {"ok": True, "mail_configured": bool(cfg), "message": message}


@app.post("/api/auth/password-reset/confirm")
def api_password_reset_confirm(body: PasswordResetConfirmBody, request: Request):
    """재설정 코드 확인 + 새 비밀번호 저장. 코드 소비·비밀번호 교체·기존 토큰 무효화를 한 트랜잭션으로 처리한다."""
    email = _clip(body.email, 120).lower()
    code = re.sub(r"\s+", "", str(body.code or ""))
    new_pw = body.new_password or ""
    if len(new_pw) < 6:
        raise HTTPException(status_code=400, detail="새 비밀번호는 6자 이상으로 입력해 주세요.")
    if len(new_pw) > 200:
        raise HTTPException(status_code=400, detail="비밀번호가 너무 깁니다.")
    ip_key = f"pwfail:{_client_ip(request)}"
    if _rl_blocked(ip_key, 10, 60.0):
        raise _too_many("재설정 시도가 너무 많습니다. 1분 후 다시 시도해 주세요.")

    def _fail():
        _rl_note(ip_key, 60.0)
        return HTTPException(status_code=400, detail=_PW_RESET_FAIL_MSG)

    if not _EMAIL_RE.match(email) or not re.fullmatch(r"\d{6}", code):
        raise _fail()
    new_hash = _hash_password(new_pw)
    now = int(time.time())
    conn = db.get_connection()
    try:
        _ensure_batch_d_tables(conn)
        row = conn.execute(
            """
            SELECT id, user_id, code_hash FROM password_reset_codes
            WHERE email = ? AND used_at = '' AND code_hash <> '' AND expires_at > ?
            ORDER BY id DESC LIMIT 1
            """,
            (email, now),
        ).fetchone()
        if not row:
            raise _fail()
        rid, uid = int(row["id"]), int(row["user_id"])
        day_tries = _admin_scalar(
            conn, "SELECT COALESCE(SUM(attempts), 0) FROM password_reset_codes WHERE user_id = ? AND created_epoch > ?",
            (uid, now - 86400))
        if day_tries >= _PW_RESET_MAX_ATTEMPTS_DAY:
            raise _fail()
        # 시도 횟수를 먼저 원자적으로 올려 확정한다(동시에 여러 번 찔러도 코드당 5회를 넘길 수 없다).
        bumped = conn.execute(
            "UPDATE password_reset_codes SET attempts = attempts + 1 WHERE id = ? AND used_at = '' AND attempts < ?",
            (rid, _PW_RESET_MAX_ATTEMPTS),
        ).rowcount
        conn.commit()
        if bumped != 1:
            raise _fail()
        if not hmac.compare_digest(str(row["code_hash"]), _pw_reset_hash(rid, email, code)):
            raise _fail()
        used = conn.execute(
            "UPDATE password_reset_codes SET used_at = ? WHERE id = ? AND used_at = ''", (_now_str(), rid)).rowcount
        if used != 1:   # 같은 코드로 동시에 들어온 다른 요청이 먼저 썼다
            conn.rollback()
            raise _fail()
        conn.execute(
            "UPDATE users SET password_hash = ?, token_version = COALESCE(token_version, 0) + 1 WHERE id = ?", (new_hash, uid))
        conn.execute("UPDATE password_reset_codes SET expires_at = 0 WHERE user_id = ? AND used_at = ''", (uid,))
        conn.commit()
    finally:
        conn.close()
    _log_security_event("PASSWORD_RESET_DONE", request, {"user_id": uid})
    return {"ok": True, "message": "비밀번호를 바꿨습니다. 새 비밀번호로 로그인해 주세요. (다른 기기의 기존 로그인은 모두 해제됩니다.)"}


@app.get("/api/admin/password-resets")
def api_admin_password_resets(request: Request):
    """처리 대기 중이거나 아직 유효한 비밀번호 재설정 요청 목록(코드 자체는 저장하지 않으므로 보여 주지 않는다)."""
    _check_admin_pii(request)
    now = int(time.time())
    conn = db.get_connection()
    try:
        _ensure_batch_d_tables(conn)
        rows = conn.execute(
            """
            SELECT r.id, r.user_id, r.email, u.name, r.issued_by, r.attempts, r.expires_at, r.created_at
            FROM password_reset_codes r LEFT JOIN users u ON u.id = r.user_id
            WHERE r.used_at = '' AND r.expires_at > ?
            ORDER BY CASE WHEN r.issued_by = 'pending' THEN 0 ELSE 1 END, r.id DESC LIMIT 100
            """,
            (now,),
        ).fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        d = dict(r)
        d["expires_in_min"] = max(0, int((int(d.pop("expires_at") or 0) - now) / 60))
        d["state"] = {"pending": "발급 대기", "admin": "운영자 발급", "mail": "메일 발송"}.get(d["issued_by"], d["issued_by"])
        out.append(d)
    return {"requests": out, "mail_configured": _smtp_config() is not None}


@app.post("/api/admin/password-resets/{reset_id}/issue")
def api_admin_password_reset_issue(reset_id: int, request: Request):
    """메일 서버가 없을 때 운영자가 재설정 코드를 발급한다. 코드는 이 응답에 한 번만 나오고 DB에는 해시만 남는다.
    반드시 회원이 가입할 때 쓴 이메일 주소로만 전달해야 한다(전화·메신저로 요청한 사람에게 불러 주지 않는다)."""
    _check_admin_pii(request)
    now = int(time.time())
    conn = db.get_connection()
    try:
        _ensure_batch_d_tables(conn)
        row = conn.execute(
            "SELECT id, user_id, email, issued_by, attempts FROM password_reset_codes WHERE id = ? AND used_at = '' AND expires_at > ?",
            (reset_id, now),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="유효한 재설정 요청을 찾을 수 없습니다. (만료되었거나 이미 처리됨)")
        if int(row["attempts"] or 0) >= _PW_RESET_MAX_ATTEMPTS:
            raise HTTPException(status_code=409, detail="이 요청은 코드 입력 횟수를 모두 썼습니다. 회원이 비밀번호 찾기를 다시 요청해야 합니다.")
        if row["issued_by"] == "mail":
            raise HTTPException(status_code=409, detail="이 요청은 메일로 코드가 이미 발송되었습니다. 수동 발급은 발급 대기 요청에만 쓸 수 있습니다.")
        email, uid = str(row["email"]), int(row["user_id"])
        code = _new_reset_code()
        conn.execute("UPDATE password_reset_codes SET expires_at = 0 WHERE user_id = ? AND used_at = '' AND id <> ?", (uid, reset_id))
        conn.execute(
            "UPDATE password_reset_codes SET code_hash = ?, expires_at = ?, issued_by = 'admin' WHERE id = ?",
            (_pw_reset_hash(reset_id, email, code), now + _PW_RESET_CODE_TTL, reset_id),
        )
        conn.commit()
    finally:
        conn.close()
    _log_security_event("ADMIN_PW_RESET_CODE_ISSUED", request, {"reset_id": reset_id, "user_id": uid})
    return {
        "ok": True,
        "id": reset_id,
        "email": email,
        "code": code,
        "expires_in_min": _PW_RESET_CODE_TTL // 60,
        "message": "코드를 발급했습니다. 반드시 위 가입 이메일 주소로만 보내 주세요. 이 화면을 벗어나면 코드를 다시 볼 수 없습니다.",
    }


# ==================== 로그인 회원 즐겨찾기 서버 동기화 (ep6) ====================
# - 비로그인 방문자는 지금처럼 이 기기 localStorage(hs_fav_v1)만 쓴다.
# - 로그인 회원은 GET 으로 서버 목록을 받아 로컬과 합치고, 바뀔 때마다 PUT 으로 전체 목록을 올린다.
# - 서버에는 선수 ID·팀명(+종별)만 저장한다. 선수 이름·스탯은 저장하지 않고 화면이 /api/players/brief 로 다시 받는다(실명 규칙 일원화).
# - 요청에 X-HS-Token 이 실리므로 미들웨어가 응답을 항상 no-store 로 내려준다.
_FAV_MAX = 30
_FAV_BODY_MAX = 16 * 1024
_FAV_SCAN_MAX = 200             # 목록 하나에서 앞쪽 이 개수까지만 살펴본다
_FAV_TABLE_READY = False
_FAV_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")


def _ensure_favorites_table(conn):
    global _FAV_TABLE_READY
    if _FAV_TABLE_READY:
        return
    with _AUTH_TABLES_LOCK:
        if _FAV_TABLE_READY:
            return
        is_pg = bool(os.environ.get("DATABASE_URL", "").strip())
        pk = "SERIAL PRIMARY KEY" if is_pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS user_favorites (
                id {pk},
                user_id INTEGER NOT NULL UNIQUE,
                payload TEXT NOT NULL DEFAULT '{{}}',
                rev INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL DEFAULT ''
            )
            """
        )
        conn.commit()
        _FAV_TABLE_READY = True


def _fav_ts(v) -> int:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return 0
    return int(v) if 0 < v < 10**14 else 0


def _clean_favorites(players, teams) -> dict:
    """클라이언트가 보낸 즐겨찾기를 검증·정리한다: 양의 정수 선수 ID(불리언 거부), 팀명 80자·종별 40자, 중복 제거, 각 최대 30개."""
    out_p, seen_p = [], set()
    for item in (players if isinstance(players, list) else [])[:_FAV_SCAN_MAX]:
        raw, ts = (item.get("id"), item.get("ts")) if isinstance(item, dict) else (item, 0)
        if isinstance(raw, bool) or not isinstance(raw, int) or not (0 < raw < 2**31) or raw in seen_p:
            continue
        seen_p.add(raw)
        out_p.append({"id": raw, "ts": _fav_ts(ts)})
        if len(out_p) >= _FAV_MAX:
            break
    out_t, seen_t = [], set()
    for item in (teams if isinstance(teams, list) else [])[:_FAV_SCAN_MAX]:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            continue
        name = re.sub(r"\s+", " ", _FAV_CTRL_RE.sub(" ", item["name"])).strip()[:80]
        cat_raw = item.get("cat") if isinstance(item.get("cat"), str) else ""
        cat = re.sub(r"\s+", " ", _FAV_CTRL_RE.sub(" ", cat_raw)).strip()[:40]
        if not name or name in seen_t:
            continue
        seen_t.add(name)
        out_t.append({"name": name, "cat": cat, "ts": _fav_ts(item.get("ts"))})
        if len(out_t) >= _FAV_MAX:
            break
    return {"players": out_p, "teams": out_t}


def _fav_row_payload(row) -> dict:
    try:
        data = _json_mod.loads(row["payload"] or "{}")
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    return _clean_favorites(data.get("players"), data.get("teams"))


def _fav_response(row, favorites: Optional[dict] = None) -> dict:
    return {
        "ok": True,
        "exists": bool(row),
        "favorites": favorites if favorites is not None else (_fav_row_payload(row) if row else {"players": [], "teams": []}),
        "rev": int(row["rev"] or 0) if row else 0,
        "updated_at": str(row["updated_at"] or "") if row else "",
        "max": _FAV_MAX,
    }


def _require_login(request: Request) -> dict:
    user = _current_user_from_request(request)
    if not user:
        raise HTTPException(status_code=401, detail="로그인이 필요한 기능입니다. 로그인 후 다시 시도해 주세요.")
    return user


class FavoritesBody(BaseModel):
    players: list = []
    teams: list = []
    # 클라이언트가 마지막으로 받은 rev. 서버 rev 와 다르면(다른 기기에서 먼저 바꿈) 409 와 함께 서버 목록을 돌려준다.
    base_rev: Optional[int] = None


@app.get("/api/user/favorites")
def api_user_favorites_get(request: Request):
    """로그인 회원의 서버 저장 즐겨찾기(선수 ID·팀명). 비로그인은 401."""
    user = _require_login(request)
    conn = db.get_connection()
    try:
        _ensure_favorites_table(conn)
        row = conn.execute("SELECT payload, rev, updated_at FROM user_favorites WHERE user_id = ?", (int(user["id"]),)).fetchone()
    finally:
        conn.close()
    return JSONResponse(_fav_response(row), headers={"Cache-Control": _NO_STORE})


@app.put("/api/user/favorites")
def api_user_favorites_put(body: FavoritesBody, request: Request):
    """로그인 회원의 즐겨찾기 전체 목록을 저장한다(검증·중복 제거·각 30개 제한). base_rev 가 서버와 다르면 409."""
    user = _require_login(request)
    uid = int(user["id"])
    try:
        clen = int(request.headers.get("content-length") or 0)
    except ValueError:
        clen = 0
    if clen > _FAV_BODY_MAX:
        raise HTTPException(status_code=413, detail="즐겨찾기 데이터가 너무 큽니다.")
    if not _rl_allow(f"fav_put:{uid}", 40, 60.0):
        raise _too_many("즐겨찾기 저장 요청이 너무 많습니다. 잠시 후 다시 시도해 주세요.")
    favorites = _clean_favorites(body.players, body.teams)
    payload = _json_mod.dumps(favorites, ensure_ascii=False, separators=(",", ":"))
    if len(payload.encode("utf-8")) > _FAV_BODY_MAX:
        raise HTTPException(status_code=413, detail="즐겨찾기 데이터가 너무 큽니다.")
    now_s = _kst_now().strftime("%Y-%m-%d %H:%M:%S")
    conflict = None
    conn = db.get_connection()
    try:
        _ensure_favorites_table(conn)
        row = conn.execute("SELECT payload, rev, updated_at FROM user_favorites WHERE user_id = ?", (uid,)).fetchone()
        cur_rev = int(row["rev"] or 0) if row else 0
        if body.base_rev is not None and not isinstance(body.base_rev, bool) and int(body.base_rev) != cur_rev:
            conflict = _fav_response(row)
        elif row:
            # rev 조건부 갱신: 동시에 들어온 다른 저장이 먼저 끝났으면 0행 → 충돌로 처리
            cur = conn.execute(
                "UPDATE user_favorites SET payload = ?, rev = ?, updated_at = ? WHERE user_id = ? AND rev = ?",
                (payload, cur_rev + 1, now_s, uid, cur_rev),
            )
            if int(cur.rowcount or 0) != 1:
                conn.rollback()
                conflict = _fav_response(conn.execute("SELECT payload, rev, updated_at FROM user_favorites WHERE user_id = ?", (uid,)).fetchone())
            else:
                conn.commit()
                cur_rev += 1
        else:
            try:
                conn.execute(
                    "INSERT INTO user_favorites (user_id, payload, rev, updated_at) VALUES (?, ?, 1, ?)",
                    (uid, payload, now_s),
                )
                conn.commit()
                cur_rev = 1
            except Exception:
                # 같은 회원의 첫 저장이 동시에 두 번 들어온 경우(UNIQUE 충돌) → 먼저 저장된 목록을 돌려준다
                conn.rollback()
                conflict = _fav_response(conn.execute("SELECT payload, rev, updated_at FROM user_favorites WHERE user_id = ?", (uid,)).fetchone())
    finally:
        conn.close()
    if conflict is not None:
        conflict.update(ok=False, detail="다른 기기에서 즐겨찾기가 먼저 바뀌었습니다. 최신 목록과 합친 뒤 다시 저장합니다.")
        return JSONResponse(conflict, status_code=409, headers={"Cache-Control": _NO_STORE})
    return JSONResponse(
        {"ok": True, "exists": True, "favorites": favorites, "rev": cur_rev, "updated_at": now_s, "max": _FAV_MAX},
        headers={"Cache-Control": _NO_STORE},
    )


# ==================== W1: 회원 탈퇴 (앱 안에서 계정 삭제 — Google Play · App Store 심사 필수) ====================
# DELETE /api/auth/account  본문 {"password": "…"}  (로그인 토큰 필수)
# - 비밀번호를 다시 확인한 뒤 한 트랜잭션으로: 찜 목록 · 비밀번호 재설정 기록 · 대회 참가 신청(연락처 포함)을 지우고,
#   게시글은 남기되 작성자를 "탈퇴한 회원"으로 바꾸고 회원 연결을 끊고, 대회 공고의 회원 연결을 끊은 뒤, 회원 행을 지운다.
# - 회원 행이 없어지면 그 회원에게 발급된 로그인 토큰은 모두 거절된다(_current_user_from_request).
# - 같은 이메일로 다시 가입할 수 있다(새 회원 번호가 붙는다).
# - 일부 프록시·웹뷰가 DELETE 본문을 버리는 경우를 대비해 같은 동작의 POST /api/auth/account/delete 도 둔다(호출 제한은 함께 센다).
# - 이름 글자만 저장된 곳(코치 피드백 작성자 표기, 경기·영상 등록자 메모)은 회원과 연결돼 있지 않아 자동으로 지우지 못한다
#   → /account-deletion 안내와 개인정보처리방침에 적어 두고, 요청이 오면 /request-removal 로 처리한다.
_ACCOUNT_DELETE_MAX_TRIES = 5          # 회원 1명당 10분 동안 비밀번호 확인 실패 허용 횟수
_ACCOUNT_DELETE_WINDOW = 600.0
_DELETED_USER_NAME = "탈퇴한 회원"


async def _read_json_object(request: Request, max_bytes: int = 4096) -> dict:
    """요청 본문을 직접 읽어 JSON 객체로 푼다. 비어 있거나 형식이 틀리면 {} (FastAPI 의 422 대신 우리 문구의 400 으로 답하려고)."""
    try:
        raw = await request.body()
    except Exception:
        return {}
    if not raw or len(raw) > max_bytes:
        return {}
    try:
        data = _json_mod.loads(raw.decode("utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _account_delete_statements(uid: int, name: str) -> list[tuple]:
    """회원 1명의 데이터를 지우거나 익명화하는 SQL 목록(순서대로 실행). 마지막이 회원 행 삭제다."""
    stmts = [
        ("DELETE FROM user_favorites WHERE user_id = ?", (uid,)),
        ("DELETE FROM password_reset_codes WHERE user_id = ?", (uid,)),
        ("DELETE FROM tournament_applications WHERE user_id = ?", (uid,)),
        ("UPDATE board_posts SET author_name = ?, author_role = '', user_id = NULL WHERE user_id = ?", (_DELETED_USER_NAME, uid)),
    ]
    if name:
        # 공고의 주최자 칸에 회원 이름이 그대로 들어간 경우만 바꾼다(단체명은 개인정보가 아니라 공고 내용이므로 남긴다).
        stmts.append(("UPDATE tournament_notices SET organizer = ? WHERE user_id = ? AND organizer = ?", (_DELETED_USER_NAME, uid, name)))
    stmts.append(("UPDATE tournament_notices SET user_id = NULL WHERE user_id = ?", (uid,)))
    stmts.append(("DELETE FROM users WHERE id = ?", (uid,)))
    return stmts


def _delete_account(uid: int, password: str) -> str:
    """회원 탈퇴 본 처리(동기). 결과 코드: 'ok' | 'gone'(이미 없는 회원) | 'bad_password'. DB 오류는 예외로 올린다."""
    conn = db.get_connection()
    try:
        # 테이블 보장(CREATE TABLE · 커밋)은 삭제 트랜잭션을 시작하기 전에 끝낸다.
        _ensure_batch_d_tables(conn)      # users · board_posts · tournament_* · password_reset_codes
        _ensure_favorites_table(conn)
        row = conn.execute("SELECT id, name, password_hash FROM users WHERE id = ?", (uid,)).fetchone()
        if not row:
            return "gone"
        if not _verify_password(password, row["password_hash"]):
            return "bad_password"
        name = str(row["name"] or "").strip()
        try:
            for sql, params in _account_delete_statements(uid, name):
                conn.execute(sql, params)
            conn.commit()
        except Exception:
            conn.rollback()               # 중간에 하나라도 실패하면 아무것도 지우지 않는다
            raise
        # 삭제 도중 다른 기기에서 새로 들어온 행이 있으면 한 번 더 정리한다(몇 번을 돌려도 결과가 같은 문장들. 실패해도 탈퇴는 이미 끝났다).
        try:
            for sql, params in _account_delete_statements(uid, name)[:-1]:
                conn.execute(sql, params)
            conn.commit()
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
        return "ok"
    finally:
        conn.close()


async def _handle_account_delete(request: Request) -> JSONResponse:
    from starlette.concurrency import run_in_threadpool

    user = await run_in_threadpool(_current_user_from_request, request)
    if not user:
        raise HTTPException(status_code=401, detail="로그인이 필요한 기능입니다. 로그인 후 다시 시도해 주세요.")
    uid = int(user["id"])
    body = await _read_json_object(request)
    password = body.get("password")
    if not isinstance(password, str) or not password or len(password) > 200:
        return JSONResponse(
            {"ok": False, "code": "password_required", "detail": "본인 확인을 위해 현재 비밀번호를 입력해 주세요."},
            status_code=400,
        )
    rl_key = f"acct_del:{uid}"
    if _rl_blocked(rl_key, _ACCOUNT_DELETE_MAX_TRIES, _ACCOUNT_DELETE_WINDOW) or not _rl_allow(
        f"acct_del_ip:{_client_ip(request)}", 30, _ACCOUNT_DELETE_WINDOW
    ):
        raise _too_many("탈퇴 요청이 너무 많습니다. 10분 뒤에 다시 시도해 주세요.")
    try:
        outcome = await run_in_threadpool(_delete_account, uid, password)
    except Exception as ex:
        print(f"[HOOPSTAT] account delete failed: {type(ex).__name__}: {ex}", flush=True)   # 내부 오류 문구는 로그에만 남긴다
        raise HTTPException(status_code=503, detail="탈퇴를 처리하지 못했습니다. 지워진 정보는 없습니다. 잠시 후 다시 시도해 주세요.")
    if outcome == "gone":
        raise HTTPException(status_code=401, detail="로그인이 필요한 기능입니다. 로그인 후 다시 시도해 주세요.")
    if outcome == "bad_password":
        _rl_note(rl_key, _ACCOUNT_DELETE_WINDOW)
        _log_security_event("ACCOUNT_DELETE_BAD_PASSWORD", request, {"user_id": uid})
        raise HTTPException(status_code=403, detail="비밀번호가 올바르지 않습니다.")
    _log_security_event("ACCOUNT_DELETED", request, {"user_id": uid})
    return JSONResponse(
        {
            "ok": True,
            "deleted": True,
            "message": "회원 탈퇴가 완료되었습니다. 계정 정보·찜 목록·대회 참가 신청 내역을 삭제했습니다. 그동안 이용해 주셔서 감사합니다.",
        },
        headers={"Cache-Control": _NO_STORE},
    )


@app.delete("/api/auth/account")
async def api_auth_delete_account(request: Request):
    """회원 탈퇴(계정 삭제). 본문 {"password": "현재 비밀번호"} · 헤더 X-HS-Token. 401 비로그인 · 400 비밀번호 없음 · 403 비밀번호 불일치 · 429 과다 요청."""
    return await _handle_account_delete(request)


@app.post("/api/auth/account/delete")
async def api_auth_delete_account_post(request: Request):
    """DELETE 본문이 전달되지 않는 환경(일부 프록시·웹뷰)용 같은 동작의 POST 주소."""
    return await _handle_account_delete(request)
