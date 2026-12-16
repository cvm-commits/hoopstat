# -*- coding: utf-8 -*-
"""
2026 KBL 유스 공식 API (양구 클럽대회 + 제천 11월 드림컵) Cloud SQL 직결 수집기
"""
import json
import os
import re
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import psycopg2

PG_DSN = os.environ.get(
    "DATABASE_URL",
    "postgresql://postgres:HoopStat2026!PgSql@8.230.7.212:5432/postgres?sslmode=require",
)
API_BASE = "https://youth-api.kbl.or.kr/web/youth"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
    "Origin": "https://youth.kbl.or.kr",
    "Referer": "https://youth.kbl.or.kr/",
    "Channel": "WEB",
    "TeamCode": "YH",
    "lang": "ko",
    "X-Requested-With": "XMLHttpRequest",
}


def _get_json(path: str):
    req = urllib.request.Request(API_BASE + path, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=12) as r:
        return json.loads(r.read().decode("utf-8"))


def _norm_team(name: str) -> str:
    return re.sub(r"[^가-힣a-zA-Z0-9]", "", (name or "").lower())


def _infer_cat(u_code: str, title: str) -> str:
    t = f"{u_code} {title}".upper()
    for u in ("U8", "U9", "U10", "U11", "U12", "U13", "U14", "U15", "U18"):
        if u in t or u.replace("U", "U-") in t:
            return f"유소년 {u}"
    return "유소년 U12"


def main():
    t0 = time.time()
    all_gmkeys = []
    for sk, label in ((1, "2026 KBL 유스클럽농구대회"), (5, "2026 KBL 유스 클럽 드림컵 IN 제천"), (2, "2026 KBL 유스 Y리그")):
        try:
            seasons = _get_json(f"/seasons?seasonKind={sk}")
        except Exception:
            continue
        for s in seasons:
            if "2026" not in str(s.get("year", "")) and "2026" not in str(s.get("title", "")):
                continue
            sc = s.get("seasonCode")
            stitle = (s.get("title") or label).strip()
            try:
                ms = _get_json(f"/matches?seasonKind={sk}&seasonCode={sc}")
            except Exception:
                continue
            for m in ms:
                if m.get("gmkey"):
                    all_gmkeys.append((m["gmkey"], stitle))
    print(f"[KBL 유스 2026] 총 {len(all_gmkeys)}경기 상세 조회 중...", flush=True)

    def fetch_detail(arg):
        gmkey, stitle = arg
        try:
            d = _get_json(f"/matches/{gmkey}")
            d["_tournament"] = stitle
            return d
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=12) as ex:
        details = [x for x in ex.map(fetch_detail, all_gmkeys) if x]

    conn = psycopg2.connect(PG_DSN)
    with conn.cursor() as cur:
        cur.execute("SELECT game_date, team_a, team_b FROM games WHERE game_date LIKE '2026-%'")
        existing = set()
        for gd, ta, tb in cur.fetchall():
            gd10 = str(gd or "")[:10]
            a, b = _norm_team(ta), _norm_team(tb)
            if gd10 and a and b:
                existing.add((gd10, a, b))
                existing.add((gd10, b, a))

    inserted = skipped = 0
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with conn.cursor() as cur:
        for d in details:
            gd = str(d.get("gameDate") or "").strip()[:10]
            sa = int(d.get("homeScore") or 0)
            sb = int(d.get("awayScore") or 0)
            if not re.match(r"^2026-\d{2}-\d{2}$", gd) or (sa == 0 and sb == 0):
                skipped += 1
                continue
            ta = (d.get("tnameH") or d.get("tnameSH") or "").strip()
            tb = (d.get("tnameA") or d.get("tnameSA") or "").strip()
            if not ta or not tb:
                skipped += 1
                continue
            key = (gd, _norm_team(ta), _norm_team(tb))
            if key in existing:
                skipped += 1
                continue
            cat = _infer_cat(str(d.get("school") or ""), f"{ta} {tb}")
            venue = (d.get("place") or "전국").strip()[:60]
            q_memo = f"KBL 유스 공식 API (gmkey={d.get('gmkey')}) | Q:{d.get('home1q',0)}-{d.get('away1q',0)}/{d.get('home2q',0)}-{d.get('away2q',0)}/{d.get('home3q',0)}-{d.get('away3q',0)}/{d.get('home4q',0)}-{d.get('away4q',0)}"
            for tn in (ta, tb):
                cur.execute(
                    "INSERT INTO teams (team_name, category, region_sido, region_sigungu) VALUES (%s, %s, '전국', '미지정') ON CONFLICT (team_name) DO NOTHING",
                    (tn, cat),
                )
            cur.execute(
                """INSERT INTO games (tournament, game_date, category, team_a, team_b, youtube_url, youtube_id,
                   created_at, host_region, score_a_official, score_b_official, scoresheet_memo, analysis_status)
                   VALUES (%s, %s, %s, %s, %s, '', '', %s, %s, %s, %s, %s, '완료')""",
                (d["_tournament"][:100], gd, cat, ta[:40], tb[:40], now, venue, sa, sb, q_memo),
            )
            existing.add(key)
            existing.add((gd, _norm_team(tb), _norm_team(ta)))
            inserted += 1
    conn.commit()
    conn.close()
    print(f"=== KBL 유스 2026 완료 ({time.time()-t0:.1f}초): 신규 +{inserted}경기 | 스킵 {skipped} ===", flush=True)


if __name__ == "__main__":
    main()
