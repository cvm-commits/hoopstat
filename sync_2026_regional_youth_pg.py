# -*- coding: utf-8 -*-
"""
2026 전국 시도협회장배 · 지자체장배 · 민간 유소년 · WKBL 유소녀 경기 자동 수집기 (Cloud SQL 직결)
- 유튜브 공개 경기 영상(40개 전국 지역·지자체·협회·민간대회 키워드)에서
  실제 '팀A vs 팀B' 대진이 명확히 표기된 2026년 경기만 정밀 추출하여 games(analysis_status='대기')에 등록!
- 집 PC 3-AI 영상 분석 워커가 바로 분석할 수 있도록 youtube_url/youtube_id까지 함께 저장합니다.
- 중복 영상(youtube_id) 및 중복 경기(같은 날짜+양팀)는 자동 스킵합니다.
"""
import os
import re
import ssl
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import psycopg2

PG_DSN = os.environ.get(
    "DATABASE_URL",
    "postgresql://postgres:HoopStat2026!PgSql@8.230.7.212:5432/postgres?sslmode=require",
)
CTX = ssl._create_unverified_context()
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"

SEARCH_QUERIES = [
    # 시도협회장배 & 지자체장배
    "2026 협회장배 유소년 농구대회 vs",
    "2026 구청장배 유소년 농구대회 vs",
    "2026 시장배 유소년 농구대회 vs",
    "2026 군수배 유소년 농구대회 vs",
    "2026 도지사배 유소년 농구대회 vs",
    "2026 교육감배 농구대회 vs",
    "2026 경기도 농구협회장배 유소년 vs",
    "2026 서울 농구협회장배 유소년 vs",
    "2026 부산 농구협회장배 유소년 vs",
    "2026 인천 농구협회장배 유소년 vs",
    "2026 대구 농구대회 유소년 vs",
    "2026 대전 농구대회 유소년 vs",
    "2026 광주 농구대회 유소년 vs",
    "2026 울산 농구대회 유소년 vs",
    "2026 강원 유소년 농구대회 vs",
    "2026 충북 유소년 농구대회 vs",
    "2026 충남 유소년 농구대회 vs",
    "2026 전북 유소년 농구대회 vs",
    "2026 전남 유소년 농구대회 vs",
    "2026 경북 유소년 농구대회 vs",
    "2026 경남 유소년 농구대회 vs",
    "2026 제주 유소년 농구대회 vs",
    # 구/시별 대표 대회 & 민간 사설 대회
    "2026 노원구 유소년 농구 vs",
    "2026 강서구 유소년 농구 vs",
    "2026 강남구 유소년 농구 vs",
    "2026 송파구 유소년 농구 vs",
    "2026 수원시 유소년 농구 vs",
    "2026 용인시 유소년 농구 vs",
    "2026 성남시 유소년 농구 vs",
    "2026 고양시 유소년 농구 vs",
    "2026 화성시 유소년 농구 vs",
    "2026 상주 곶감배 유소년 농구",
    "2026 어시스트 유소년 농구대회 vs",
    "2026 HOOPCITY 유소년 농구 vs",
    "2026 나는 농구선수다 유소년",
    "2026 WKBL 유소녀 농구 vs",
    "2026 리틀 KBL 유소년 농구 vs",
    "2026 전국 유소년 농구대회 U10 vs",
    "2026 전국 유소년 농구대회 U12 vs",
    "2026 전국 유소년 농구대회 U15 vs",
]

NOISE_WORDS = (
    "결승", "준결승", "4강", "8강", "16강", "예선", "본선", "풀리그", "조별", "리그",
    "1경기", "2경기", "3경기", "4경기", "5경기", "6경기", "7경기", "8경기",
    "A코트", "B코트", "C코트", "1코트", "2코트", "하이라이트", "풀영상", "직캠",
    "남자부", "여자부", "여초부", "여중부", "남초부", "남중부", "초등부", "중등부", "고등부",
    "대표팀", "유소년", "농구대회", "농구클럽", "경기", "일차", "오전", "오후",
)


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
    if "생활체육" in t or "동호회" in t or "일반부" in t:
        return "동호회"
    return "유소년 U12"


def _infer_region(title: str) -> str:
    for kw, region in [
        ("서울", "서울특별시"), ("강서", "서울특별시"), ("노원", "서울특별시"), ("강남", "서울특별시"), ("송파", "서울특별시"),
        ("경기", "경기도"), ("수원", "경기도"), ("용인", "경기도"), ("성남", "경기도"), ("고양", "경기도"), ("화성", "경기도"), ("부천", "경기도"), ("시흥", "경기도"), ("안양", "경기도"),
        ("인천", "인천광역시"), ("부산", "부산광역시"), ("대구", "대구광역시"), ("대전", "대전광역시"),
        ("광주", "광주광역시"), ("울산", "울산광역시"), ("강원", "강원도"), ("인제", "강원도"), ("횡성", "강원도"), ("양구", "강원도"),
        ("충북", "충청북도"), ("제천", "충청북도"), ("충남", "충청남도"), ("아산", "충청남도"),
        ("전북", "전라북도"), ("전남", "전라남도"), ("경북", "경상북도"), ("상주", "경상북도"),
        ("경남", "경상남도"), ("통영", "경상남도"), ("제주", "제주특별자치도"),
    ]:
        if kw in title:
            return region
    return "전국"


def _clean_side(s: str) -> str:
    s = re.sub(r"\[[^\]]*\]|\([^)]*\)|【[^】]*】", " ", s)
    s = re.sub(r"202\d[./\-]\d{1,2}[./\-]\d{1,2}", " ", s)
    s = re.sub(r"\bU[-_]?\d{1,2}\b|\bW_?U\d{1,2}\b", " ", s, flags=re.I)
    s = re.sub(r"[|#🔥🏀▶★☆※/_]+", " ", s)
    toks = [t.strip(".,-:") for t in s.split() if t.strip(".,-:")]
    # 앞/뒤 노이즈 토큰 제거
    cleaned = []
    for t in toks:
        if any(t == nw or t.endswith("대회") or t.endswith("리그전") or t.endswith("챔피언십") or t.endswith("최강전") or t.endswith("회장배") or t.endswith("장배") for nw in NOISE_WORDS):
            continue
        if re.match(r"^202\d년?$", t) or re.match(r"^제?\d+회$", t) or re.match(r"^\d+일차$", t) or re.match(r"^\d+Q$", t, re.I):
            continue
        cleaned.append(t)
    # 너무 길면 뒤/앞 2토큰만
    if len(cleaned) > 3:
        cleaned = cleaned[-2:]
    out = " ".join(cleaned).strip()
    if len(out) < 2 or len(out) > 22:
        return ""
    if not re.search(r"[가-힣a-zA-Z]{2,}", out):
        return ""
    return out


def parse_yt_match(title: str) -> tuple[str, str, str, str] | None:
    """제목에서 (tournament, team_a, team_b, game_date) 추출. 실패 시 None."""
    if "2026" not in title:
        return None
    # 하이라이트/쇼츠/홍보 제외
    if any(k in title for k in ("쇼츠", "#shorts", "하이라이트", "예고", "홍보", "브이로그", "vlog", "인터뷰")):
        return None

    # 날짜 추출
    dm = re.search(r"(2026)[./\-](\d{1,2})[./\-](\d{1,2})", title)
    gdate = f"2026-{int(dm.group(2)):02d}-{int(dm.group(3)):02d}" if dm else "2026-11-01"

    # 대진 분리 (vs / VS / : )
    m = re.search(r"(.+?)\s+(?:vs\.?|VS\.?|Vs\.?)\s+(.+)", title)
    if not m:
        # [U-15] 시흥삼성 : 우리은행 [2026 ...] 패턴
        m = re.search(r"\]\s*([가-힣a-zA-Z0-9\s]{2,18})\s*:\s*([가-힣a-zA-Z0-9\s]{2,18})\s*\[", title)
    if not m:
        return None

    left, right = m.group(1), m.group(2)
    # 왼쪽은 마지막 부분, 오른쪽은 앞 부분
    ta = _clean_side(left[-35:])
    tb = _clean_side(right[:35])
    if not ta or not tb or _norm_team(ta) == _norm_team(tb):
        return None

    # 대회명 추출
    tm = re.search(r"(2026[^\[\]\|]{4,45}(?:대회|리그전|리그|최강전|컵|배|챔피언십|선수권))", title)
    if tm:
        tourn = re.sub(r"\s+", " ", tm.group(1)).strip()
    else:
        tm2 = re.search(r"\[([^\]]*2026[^\]]*)\]", title)
        tourn = tm2.group(1).strip() if tm2 else "2026 지역·민간 유소년 농구대회"

    return (tourn[:90], ta, tb, gdate)


def search_yt(q: str) -> list[tuple[str, str]]:
    try:
        url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(q)
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ko-KR,ko;q=0.9"})
        with urllib.request.urlopen(req, context=CTX, timeout=12) as r:
            h = r.read().decode("utf-8", "ignore")
        vids = re.findall(r'"videoId":"([A-Za-z0-9_-]{11})".*?"title":\{"runs":\[\{"text":"([^"]+)"', h)
        return vids
    except Exception:
        return []


def main():
    t0 = time.time()
    raw_vids: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        for res in ex.map(search_yt, SEARCH_QUERIES):
            for vid, ttl in res:
                if vid not in raw_vids:
                    raw_vids[vid] = ttl

    print(f"[지역·지자체·민간 유소년 유튜브] 고유 영상 {len(raw_vids)}건 스캔 완료", flush=True)
    parsed_items = []
    for vid, ttl in raw_vids.items():
        p = parse_yt_match(ttl)
        if p:
            tourn, ta, tb, gd = p
            parsed_items.append({
                "vid": vid,
                "url": f"https://www.youtube.com/watch?v={vid}",
                "tournament": tourn,
                "team_a": ta,
                "team_b": tb,
                "game_date": gd,
                "category": _infer_cat(ttl),
                "region": _infer_region(ttl),
                "raw_title": ttl[:140],
            })
    print(f"[파싱 통과] 대진 명확 2026 경기 {len(parsed_items)}건 추출!", flush=True)

    conn = psycopg2.connect(PG_DSN)
    with conn.cursor() as cur:
        cur.execute("SELECT youtube_id, game_date, team_a, team_b FROM games WHERE game_date LIKE '2026-%'")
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

    inserted = skipped = 0
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with conn.cursor() as cur:
        for it in parsed_items:
            if it["vid"] in existing_vids:
                skipped += 1
                continue
            key = (it["game_date"], _norm_team(it["team_a"]), _norm_team(it["team_b"]))
            if key in existing_keys:
                skipped += 1
                continue
            for tn in (it["team_a"], it["team_b"]):
                cur.execute(
                    "INSERT INTO teams (team_name, category, region_sido, region_sigungu) VALUES (%s, %s, %s, '미지정') ON CONFLICT (team_name) DO NOTHING",
                    (tn, it["category"], it["region"]),
                )
            cur.execute(
                """INSERT INTO games (tournament, game_date, category, team_a, team_b, youtube_url, youtube_id,
                   created_at, host_region, scoresheet_memo, analysis_status)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, '대기')""",
                (
                    it["tournament"], it["game_date"], it["category"],
                    it["team_a"], it["team_b"], it["url"], it["vid"],
                    now, it["region"], f"지역·민간 유소년 유튜브 자동 수집 | {it['raw_title']}",
                ),
            )
            existing_vids.add(it["vid"])
            existing_keys.add(key)
            existing_keys.add((it["game_date"], _norm_team(it["team_b"]), _norm_team(it["team_a"])))
            inserted += 1
    conn.commit()
    conn.close()
    print(f"=== 지역·지자체·민간 유소년 2026 수집 완료 ({time.time()-t0:.1f}초): 신규 +{inserted}경기 (영상분석 대기열 자동 연동) | 스킵 {skipped} ===", flush=True)


if __name__ == "__main__":
    main()
