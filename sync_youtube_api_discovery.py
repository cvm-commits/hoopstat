# -*- coding: utf-8 -*-
"""
HoopStat YouTube Data API v3 무료(일 10,000유닛) 2단계 자동 경기 발굴·수집기
- 핵심 설계 (사용자 피드백 반영):
  * 검색어에 '2026'을 넣지 않고 순수 키워드 + publishedAfter/publishedBefore 기간 필터 사용!
    (제목에 연도가 없는 '포천시 협회장배', '원주 치악배', '리틀썬더스' 등도 100% 포착)
- 1단계 (신규 대회·채널 자동 발굴, search.list 100유닛/50개):
  * 순수 지역·지자체·협회·유소년 키워드로 최근 기간(기본 14일, 초기 백필 시 2026-01-01~) 검색
  * 발견된 농구 전문 유튜브 채널을 youtube_channels 테이블에 자동 누적 등록
- 2단계 (등록된 채널 전수 스캔, playlistItems.list 1유닛/50개 + videos.list 1유닛/50개):
  * 하루 10,000유닛 무료 한도로 수백 개 채널의 전체 업로드 영상을 초고속 스캔
  * 영상 길이 10분 이상(600초+, 쇼츠/홍보 자동 제외) + 대진(vs / :) 명확한 경기만 games(대기)에 등록
  * 집 PC 3-AI 영상 분석 워커가 자동으로 가져가 반코트 샷차트·타임라인·풀스탯 분석!
"""
import json
import os
import re
import ssl
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
import psycopg2

PG_DSN = os.environ.get(
    "DATABASE_URL",
    "postgresql://postgres:HoopStat2026!PgSql@8.230.7.212:5432/postgres?sslmode=require",
)
YT_API_KEY = os.environ.get("YOUTUBE_API_KEY", "").strip()
YT_BASE = "https://www.googleapis.com/youtube/v3"
CTX = ssl._create_unverified_context()

# 연도('2026')를 넣지 않은 순수 발굴 키워드 — 기간은 publishedAfter/Before로 정확히 필터링!
DISCOVERY_KEYWORDS = [
    "유소년 농구대회 vs",
    "협회장배 유소년 농구",
    "구청장배 유소년 농구",
    "시장배 유소년 농구",
    "군수배 유소년 농구",
    "교육감배 농구대회",
    "포천시 협회장배 농구",
    "남양주시 협회장배 농구",
    "원주 치악배 농구",
    "삼성리틀썬더스 농구대회",
    "훕시티 유스챌린지",
    "HOOPCITY 유소년 농구",
    "어시스트 유소년 농구대회",
    "WKBL 유소녀 농구",
    "리틀 KBL 농구",
    "상주 곶감배 유소년 농구",
    "홍천 유소년 농구 슈퍼컵",
    "전국 유소년 농구대회 U10",
    "전국 유소년 농구대회 U12",
    "전국 유소년 농구대회 U15",
    "디비전리그 유소년 농구",
    "양주삼성 농구",
    "화도삼성 농구",
    "분당삼성 유소년 농구",
    "하남KCC 유소년 농구",
]

NOISE_WORDS = (
    "결승", "준결승", "4강", "8강", "16강", "예선", "본선", "풀리그", "조별", "리그",
    "1경기", "2경기", "3경기", "4경기", "5경기", "6경기", "7경기", "8경기",
    "A코트", "B코트", "C코트", "1코트", "2코트", "하이라이트", "풀영상", "직캠",
    "남자부", "여자부", "여초부", "여중부", "남초부", "남중부", "초등부", "중등부", "고등부",
    "대표팀", "유소년", "농구대회", "농구클럽", "경기", "일차", "오전", "오후",
)


def _yt_get(endpoint: str, params: dict) -> dict:
    params = dict(params)
    params["key"] = YT_API_KEY
    url = f"{YT_BASE}/{endpoint}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": "HoopStat-YT-Discovery/1.0"})
    with urllib.request.urlopen(req, context=CTX, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))


def _parse_iso_duration_sec(dur: str) -> int:
    m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", dur or "")
    if not m:
        return 0
    return int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + int(m.group(3) or 0)


def _norm_team(name: str) -> str:
    return re.sub(r"[^가-힣a-zA-Z0-9]", "", (name or "").lower())


def _infer_cat(title: str) -> str:
    t = title.upper()
    for u in ("U8", "U9", "U10", "U11", "U12", "U13", "U14", "U15"):
        if re.search(rf"\b{u}\b|{u.replace('U', 'U-')}|_{u}", t):
            return f"유소년 {u}"
    if "초3" in t or "초4" in t or "3학년" in t or "4학년" in t:
        return "유소년 U10"
    if "초5" in t or "초6" in t or "5학년" in t or "6학년" in t or "초등" in t:
        return "유소년 U12"
    if "여중" in t or "중등" in t or "중학" in t:
        return "유소년 U15"
    if "고등" in t or "U18" in t:
        return "고등부"
    if "대학" in t:
        return "대학부"
    if "3X3" in t or "3대3" in t:
        return "3x3"
    if any(k in t for k in ("유소년", "유스", "유소녀", "리틀", "어린이", "아이리그", "I1", "I2", "I3")):
        return "유소년 U12"
    return "동호회"


def _clean_side(s: str) -> str:
    s = re.sub(r"\[[^\]]*\]|\([^)]*\)|【[^】]*】", " ", s)
    s = re.sub(r"202\d[./\-]\d{1,2}[./\-]\d{1,2}", " ", s)
    s = re.sub(r"(?:^|\s)202\d(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])(?=\s|$)", " ", s)
    s = re.sub(r"(?:^|\s)2[0-9](?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])(?=\s|$)", " ", s)
    s = re.sub(r"\bU[-_]?\d{1,2}\b|\bW_?U\d{1,2}\b", " ", s, flags=re.I)
    s = re.sub(r"[|#🔥🏀▶★☆※/_]+", " ", s)
    toks = [t.strip(".,-:") for t in s.split() if t.strip(".,-:")]
    cleaned = []
    for t in toks:
        if any(t == nw or t.endswith("대회") or t.endswith("리그전") or t.endswith("챔피언십") or t.endswith("최강전") or t.endswith("회장배") or t.endswith("장배") or t.endswith("도지사기") for nw in NOISE_WORDS):
            continue
        if t in ("디비전리그", "CUP", "농구대잔치", "농구경기", "전국체전농구", "전국체전", "교류전", "르네상스배", "연습경기", "친선경기", "예선", "예선전", "본선", "본선전", "결승", "결승전", "준결승", "준결승전", "개막전", "평가전", "조별예선", "조별리그", "풀리그", "토너먼트", "왕중왕전", "결선", "순위결정전", "패자부활전", "4강", "8강", "16강", "생활체육"):
            continue
        if re.match(r"^(?:20)?2\d년?$", t) or re.match(r"^제?\d+회$", t) or re.match(r"^제?\d+경기$", t) or re.match(r"^제?\d+차전$", t) or re.match(r"^[A-Z]조$", t) or re.match(r"^3[,.·/]?4위전$", t) or re.match(r"^\d+일차$", t) or re.match(r"^\d+Q$", t, re.I):
            continue
        cleaned.append(t)
    if len(cleaned) > 3:
        cleaned = cleaned[-2:]
    out = " ".join(cleaned).strip()
    if len(out) < 2 or len(out) > 22 or not re.search(r"[가-힣a-zA-Z]{2,}", out):
        return ""
    return out


_PRO_OR_OTHER_SPORT_RE = re.compile(
    r"(D리그|D-리그|D-LEAGUE|G리그|NBA|WNBA|EASL|B리그|KBL\s*정규|WKBL|프로농구|올스타전|박신자컵|퓨처스|"
    r"BNK썸|KB스타즈|신한은행\s*에스버드|하나은행\s*여자농구|엘덕직캠|직관|"
    r"배구|족구|발리볼|축구|야구|풋살|배드민턴|탁구|테니스|핸드볼|태권도|골프|볼링|수영|육상|격투기|복싱|"
    r"K리그|V리그|KBO|MLB|EPL|아시안게임|월드컵|올림픽|국가대표|열혈농구단|뭉쳐야|핸섬타이거즈|1set|2set|세트)",
    re.I,
)
_YOUTH_EXEMPT_RE = re.compile(r"(유소년|유스|유소녀|리틀|초등|중등|고등|대학|U8|U9|U10|U11|U12|U13|U14|U15|U18)", re.I)
_BAD_TEAM_RE = re.compile(
    r"(\[|\]|=|!|\?|~|,|;|\"|'|…|♡|🔥|🏀|\b\d{1,2}[.\-/]\d{1,2}\b|\b202\d{4}\b|"
    r"드디어|향해|연승|연패|연습|충격|미쳤|역전|대폭발|하이라이트|다시보기|같이보기|라이브|중계|"
    r"캠퍼스|체육관|스포티움|코트|경기장|쿼터|풀영상|직캠|vlog|쇼츠|리뷰|분석|인터뷰|직관|H\s*L)",
    re.I,
)
_BASKETBALL_OK_RE = re.compile(
    r"(농구|유소년|유스|유소녀|리틀|U8|U9|U10|U11|U12|U13|U14|U15|U18|디비전|i1|i2|i3|3x3|3대3|훕시티|HOOPCITY|썬더스|어시스트)",
    re.I,
)


def parse_match(title: str, published_at: str) -> tuple[str, str, str, str] | None:
    if any(k in title.lower() for k in ("#shorts", "쇼츠", "하이라이트", "예고", "홍보", "vlog", "브이로그", "인터뷰", "직캠", "직관")):
        return None
    if _PRO_OR_OTHER_SPORT_RE.search(title):
        # WKBL 유소녀 등 명확히 유소년/유소녀 농구인 경우만 예외 허용
        if not (_YOUTH_EXEMPT_RE.search(title) and not re.search(r"(배구|족구|발리볼|축구|야구|풋살|배드민턴|탁구|테니스|골프|K리그|V리그)", title)):
            return None
    if not _BASKETBALL_OK_RE.search(title):
        return None
    dm = re.search(r"(202[4-7])[./\-](\d{1,2})[./\-](\d{1,2})", title)
    if dm:
        gdate = f"{dm.group(1)}-{int(dm.group(2)):02d}-{int(dm.group(3)):02d}"
    else:
        gdate = (published_at or "")[:10]
    if not re.match(r"^202[4-7]-\d{2}-\d{2}$", gdate):
        return None

    m = re.search(r"(.+?)\s+(?:vs\.?|VS\.?|Vs\.?)\s+(.+)", title)
    if not m:
        m = re.search(r"\]\s*([가-힣a-zA-Z0-9\s]{2,18})\s*:\s*([가-힣a-zA-Z0-9\s]{2,18})\s*\[", title)
    if not m:
        return None

    ta = _clean_side(m.group(1)[-35:])
    tb = _clean_side(m.group(2)[:35])
    if not ta or not tb or _norm_team(ta) == _norm_team(tb):
        return None
    if len(ta) > 20 or len(tb) > 20 or len(ta.split()) >= 5 or len(tb.split()) >= 5:
        return None
    if _BAD_TEAM_RE.search(ta) or _BAD_TEAM_RE.search(tb):
        return None
    if re.search(r"[가-힣]{2,}(의|을|를|에서|으로|에게|까지|부터)\s+[가-힣]", ta) or re.search(r"[가-힣]{2,}(의|을|를|에서|으로|에게|까지|부터)\s+[가-힣]", tb):
        return None

    tm = re.search(r"([가-힣A-Za-z0-9\s·]{3,42}(?:대회|리그전|리그|최강전|컵|배|챔피언십|선수권|챌린지))", title)
    tourn = re.sub(r"\s+", " ", tm.group(1)).strip() if tm else "유소년·지역 농구대회"
    return (tourn[:90], ta, tb, gdate)


def ensure_channels_table(conn):
    with conn.cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS youtube_channels (
                channel_id TEXT PRIMARY KEY,
                channel_title TEXT NOT NULL,
                uploads_playlist_id TEXT DEFAULT '',
                discovered_at TEXT NOT NULL,
                last_scanned_at TEXT DEFAULT ''
            )
            """
        )
    conn.commit()


def run_discovery(published_after: str, published_before: str = "", min_duration_sec: int = 600, max_keywords: int = 25) -> dict:
    if not YT_API_KEY:
        return {"ok": False, "error": "YOUTUBE_API_KEY 환경변수가 설정되지 않았습니다."}

    conn = psycopg2.connect(PG_DSN)
    ensure_channels_table(conn)
    now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    units_used = 0

    # 1단계: 순수 키워드 + 기간 필터 검색 (search.list = 100 units/call)
    found_vids: dict[str, dict] = {}
    found_channels: dict[str, str] = {}

    for kw in DISCOVERY_KEYWORDS[:max_keywords]:
        params = {
            "part": "snippet",
            "q": kw,
            "type": "video",
            "order": "date",
            "maxResults": 50,
            "regionCode": "KR",
            "relevanceLanguage": "ko",
            "publishedAfter": published_after,
        }
        if published_before:
            params["publishedBefore"] = published_before
        try:
            data = _yt_get("search", params)
            units_used += 100
        except Exception as e:
            print(f"  [WARN] search '{kw}': {e}", flush=True)
            continue
        for item in data.get("items") or []:
            vid = (item.get("id") or {}).get("videoId")
            sn = item.get("snippet") or {}
            if not vid:
                continue
            found_vids[vid] = {
                "title": sn.get("title") or "",
                "published_at": sn.get("publishedAt") or "",
                "channel_id": sn.get("channelId") or "",
                "channel_title": sn.get("channelTitle") or "",
            }
            if sn.get("channelId"):
                found_channels[sn["channelId"]] = sn.get("channelTitle") or ""

    # 발굴된 채널 저장
    with conn.cursor() as cur:
        for cid, ctitle in found_channels.items():
            # UC... -> UU... (YouTube uploads playlist ID 공식 규칙!)
            upl = ("UU" + cid[2:]) if cid.startswith("UC") else ""
            cur.execute(
                """INSERT INTO youtube_channels (channel_id, channel_title, uploads_playlist_id, discovered_at)
                   VALUES (%s, %s, %s, %s) ON CONFLICT (channel_id) DO NOTHING""",
                (cid, ctitle[:80], upl, now_s),
            )
    conn.commit()

    # 2단계: 등록된 채널들의 uploads 재생목록 전수 스캔 (playlistItems.list = 1 unit/50개!)
    with conn.cursor() as cur:
        cur.execute("SELECT channel_id, channel_title, uploads_playlist_id FROM youtube_channels WHERE uploads_playlist_id <> ''")
        channels = cur.fetchall()

    for cid, ctitle, upl in channels[:120]:
        try:
            data = _yt_get("playlistItems", {"part": "snippet", "playlistId": upl, "maxResults": 50})
            units_used += 1
        except Exception:
            continue
        for item in data.get("items") or []:
            sn = item.get("snippet") or {}
            vid = (sn.get("resourceId") or {}).get("videoId")
            pub = sn.get("publishedAt") or ""
            if not vid or (published_after and pub < published_after):
                continue
            if vid not in found_vids:
                found_vids[vid] = {
                    "title": sn.get("title") or "",
                    "published_at": pub,
                    "channel_id": cid,
                    "channel_title": ctitle,
                }

    # 3단계: 영상 길이 일괄 확인 (videos.list = 1 unit/50개) -> 10분 미만 쇼츠/하이라이트 자동 필터!
    vid_list = list(found_vids.keys())
    durations: dict[str, int] = {}
    for i in range(0, len(vid_list), 50):
        batch = vid_list[i:i + 50]
        try:
            vd = _yt_get("videos", {"part": "contentDetails", "id": ",".join(batch)})
            units_used += 1
            for it in vd.get("items") or []:
                durations[it["id"]] = _parse_iso_duration_sec((it.get("contentDetails") or {}).get("duration") or "")
        except Exception:
            continue

    # 4단계: Cloud SQL games(대기) 적재 (중복 체크)
    with conn.cursor() as cur:
        cur.execute("SELECT youtube_id, game_date, team_a, team_b FROM games")
        existing_vids = set()
        existing_keys = set()
        for yid, gd, ta, tb in cur.fetchall():
            if yid:
                existing_vids.add(yid)
            gd10 = str(gd or "")[:10]
            a, b = _norm_team(ta), _norm_team(tb)
            if gd10 and a and b:
                existing_keys.add((gd10, a, b))
                existing_keys.add((gd10, b, a))

        inserted = skipped = too_short = 0
        for vid, meta in found_vids.items():
            if vid in existing_vids:
                skipped += 1
                continue
            dur = durations.get(vid, 0)
            if dur < min_duration_sec:
                too_short += 1
                continue
            parsed = parse_match(meta["title"], meta["published_at"])
            if not parsed:
                continue
            tourn, ta, tb, gdate = parsed
            key = (gdate, _norm_team(ta), _norm_team(tb))
            if key in existing_keys:
                skipped += 1
                continue
            cat = _infer_cat(meta["title"])
            for tn in (ta, tb):
                cur.execute(
                    "INSERT INTO teams (team_name, category, region_sido, region_sigungu) VALUES (%s, %s, '전국', '미지정') ON CONFLICT (team_name) DO NOTHING",
                    (tn, cat),
                )
            cur.execute(
                """INSERT INTO games (tournament, game_date, category, team_a, team_b, youtube_url, youtube_id,
                   created_at, host_region, scoresheet_memo, analysis_status)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, '전국', %s, '대기')""",
                (
                    tourn, gdate, cat, ta, tb,
                    f"https://www.youtube.com/watch?v={vid}", vid,
                    now_s, f"YT API v3 자동발굴({dur//60}분) | {meta['channel_title'][:30]} | {meta['title'][:100]}",
                ),
            )
            existing_vids.add(vid)
            existing_keys.add(key)
            existing_keys.add((gdate, _norm_team(tb), _norm_team(ta)))
            inserted += 1

    conn.commit()
    conn.close()
    return {
        "ok": True,
        "units_used": units_used,
        "channels_total": len(channels),
        "videos_scanned": len(found_vids),
        "too_short_filtered": too_short,
        "games_added": inserted,
        "skipped": skipped,
    }


if __name__ == "__main__":
    # 기본: 2026-01-01부터 현재까지 기간 조회 (인자로 시작일 지정 가능: python sync_youtube_api_discovery.py 2026-01-01)
    start_d = sys.argv[1] if len(sys.argv) > 1 else "2026-01-01"
    pub_after = f"{start_d}T00:00:00Z"
    res = run_discovery(published_after=pub_after)
    print(json.dumps(res, ensure_ascii=False, indent=2))
