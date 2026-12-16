# -*- coding: utf-8 -*-
"""
2026년 한국중고농구연맹(KSSBF) 6대 전국 엘리트 대회 공식 PDF 기록지 Cloud SQL 직결 수집기 (0원)
- 대상 대회 (2026년):
  * ctchk=B, ctid=119: 2026 제63회 춘계 전국남녀중고농구연맹전
  * ctchk=C, ctid=120: 2026 제51회 협회장기 전국남녀중고농구대회
  * ctchk=D, ctid=121: 2026 신한 SOL Bank 연맹회장기 전국남녀중고농구대회
  * ctchk=G, ctid=125: 2026 제56회 추계전국남녀중고농구연맹전
  * ctchk=H, ctid=122: 2026 한국중고농구 주말리그
  * ctchk=I, ctid=124: 2026 한국중고농구 주말리그 왕중왕전
- 각 경기 상세 페이지에서 공식 한경기종합기록 PDF를 다운로드·좌표 정밀 파싱하여
  2점/3점/자유투(성공·실패 포함), 리바운드, 어시스트, 스틸, 블록, 턴오버, 파울을 모두 적재합니다.
"""
import os
import re
import ssl
import time
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import psycopg2
from psycopg2.extras import execute_values
import pymupdf

from import_kba_official_boxscores import clean_team_name

PG_DSN = os.environ.get(
    "DATABASE_URL",
    "postgresql://postgres:HoopStat2026!PgSql@8.230.7.212:5432/postgres?sslmode=require",
)
CTX = ssl._create_unverified_context()
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"

KSSBF_2026_CONTESTS = [
    ("B", "119", "2026 제63회 춘계 전국남녀중고농구연맹전"),
    ("C", "120", "2026 제51회 협회장기 전국남녀중고농구대회"),
    ("D", "121", "2026 신한 SOL Bank 연맹회장기 전국남녀중고농구대회"),
    ("G", "125", "2026 제56회 추계전국남녀중고농구연맹전"),
    ("H", "122", "2026 한국중고농구 주말리그"),
    ("I", "124", "2026 한국중고농구 주말리그 왕중왕전"),
]


def _norm_team(name: str) -> str:
    return re.sub(r"[^가-힣a-zA-Z0-9]", "", (name or "").lower())


def fetch_bytes(url: str, timeout: int = 15) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": "http://www.kssbf.or.kr/"})
    with urllib.request.urlopen(req, context=CTX, timeout=timeout) as r:
        return r.read()


def fetch_text(url: str, timeout: int = 12) -> str:
    raw = fetch_bytes(url, timeout=timeout)
    for enc in ("utf-8", "euc-kr", "cp949"):
        try:
            return raw.decode(enc)
        except Exception:
            pass
    return raw.decode("utf-8", "ignore")


def parse_kssbf_pdf(pdf_bytes: bytes) -> dict | None:
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        words = doc[0].get_text("words")
    except Exception:
        return None

    rows_by_y: dict[int, list[tuple[float, str]]] = defaultdict(list)
    for x0, y0, x1, y1, w, *_ in words:
        rows_by_y[round(y0 / 6) * 6].append((x0, w))

    sorted_ys = sorted(rows_by_y.keys())
    game_date = ""
    category = ""
    venue = ""

    # 상단 메타 파싱
    for y in sorted_ys:
        if y > 110:
            break
        row = sorted(rows_by_y[y])
        joined = " ".join(w for _, w in row)
        if not game_date:
            m = re.search(r"(202\d-\d{2}-\d{2})", joined)
            if m:
                game_date = m.group(1)
        if "대회구분" in joined:
            if "중등" in joined or "중학" in joined:
                category = "중등부"
            elif "고등" in joined:
                category = "고등부"
        if "경기장" in joined:
            parts = [w for x, w in row if 72 <= x <= 260 and w != ":"]
            if parts:
                venue = "".join(parts)

    # 팀 섹션 헤더 탐색: MIN 이 있는 줄 (x~272)에서 x<200 위치의 팀명
    team_headers = []
    for y in sorted_ys:
        row = sorted(rows_by_y[y])
        has_min = any(260 <= x <= 285 and w == "MIN" for x, w in row)
        if has_min:
            tname = "".join(w for x, w in row if x < 200 and w not in ("POINTS", "TOT")).strip()
            if tname:
                team_headers.append((y, clean_team_name(tname)))
    if len(team_headers) < 2:
        return None

    def extract_team(y_start: int, y_end: int) -> tuple[list[dict], int]:
        players = []
        tot_pts = 0
        cand_ys = [y for y in sorted_ys if y_start + 8 < y < y_end]
        for y in cand_ys:
            row = sorted(rows_by_y[y])
            if any(w == "TOTAL" for _, w in row):
                break
            if any(w in ("감독", "코치", "Time") for _, w in row):
                break
            # 합계 줄은 x~266에 "200:00" 등 분합계가 있음
            if any(260 <= x <= 285 and re.match(r"^\d{3}:\d{2}$", w) for x, w in row):
                for x, w in row:
                    if 235 <= x <= 260 and w.isdigit():
                        tot_pts = int(w)
                continue
            # 헤더 줄 스킵
            if any(w in ("1Q", "2Q", "OR", "DR", "FG") for _, w in row):
                continue

            name = ""
            jno = ""
            mins = ""
            pts = m2 = a2 = m3 = a3 = ftm = fta = reb = ast = stl = blk = tov = pf = 0
            for x, w in row:
                if x < 76 and re.fullmatch(r"[가-힣]{2,5}", w):
                    name = w
                elif 84 <= x <= 110 and w.isdigit():
                    jno = str(int(w))
                elif 235 <= x <= 259 and w.isdigit():
                    pts = int(w)
                elif 264 <= x <= 295 and ":" in w:
                    mins = w
                elif 297 <= x <= 316 and w.isdigit():
                    m2 = int(w)
                elif 317 <= x <= 334 and w.isdigit():
                    a2 = int(w)
                elif 355 <= x <= 373 and w.isdigit():
                    m3 = int(w)
                elif 374 <= x <= 392 and w.isdigit():
                    a3 = int(w)
                elif 430 <= x <= 449 and w.isdigit():
                    ftm = int(w)
                elif 450 <= x <= 468 and w.isdigit():
                    fta = int(w)
                elif 522 <= x <= 544 and w.isdigit():
                    reb = int(w)
                elif 547 <= x <= 568 and w.isdigit():
                    ast = int(w)
                elif 570 <= x <= 590 and w.isdigit():
                    stl = int(w)
                elif 612 <= x <= 632 and w.isdigit():
                    blk = int(w)
                elif 634 <= x <= 654 and w.isdigit():
                    tov = int(w)
                elif 656 <= x <= 678 and w.isdigit():
                    pf = int(w)

            if name and jno:
                if mins != "0:00" or (pts + a2 + a3 + fta + reb + ast + stl + blk + tov + pf) > 0:
                    players.append({
                        "name": name, "jersey_no": jno, "pts": pts,
                        "m2": m2, "miss2": max(0, a2 - m2),
                        "m3": m3, "miss3": max(0, a3 - m3),
                        "ftm": ftm, "missft": max(0, fta - ftm),
                        "reb": reb, "ast": ast, "stl": stl, "blk": blk, "tov": tov, "pf": pf,
                    })
        if tot_pts == 0:
            tot_pts = sum(p["pts"] for p in players)
        return players, tot_pts

    y1, team_a = team_headers[0]
    y2, team_b = team_headers[1]
    pa, sa = extract_team(y1, y2 - 10)
    pb, sb = extract_team(y2, max(sorted_ys) + 20)
    if not pa and not pb:
        return None

    if not category:
        if team_a.endswith("중") or team_b.endswith("중"):
            category = "중등부"
        else:
            category = "고등부"

    return {
        "team_a": team_a, "team_b": team_b,
        "score_a": sa, "score_b": sb,
        "players_a": pa, "players_b": pb,
        "game_date": game_date, "category": category, "venue": venue,
    }


def collect_kssbf_gmids() -> list[dict]:
    tasks = []
    seen = set()
    for ctchk, ctid, title in KSSBF_2026_CONTESTS:
        cnt = 0
        for pg in range(1, 35):
            try:
                h = fetch_text(f"http://www.kssbf.or.kr/game/contest.php?bmode=list&ctchk={ctchk}&ctid={ctid}&page={pg}")
            except Exception:
                break
            gmids = list(dict.fromkeys(re.findall(r"gmid=(\d+)", h)))
            added = 0
            for gmid in gmids:
                if gmid in seen:
                    continue
                seen.add(gmid)
                tasks.append({"ctchk": ctchk, "ctid": ctid, "gmid": gmid, "tournament": title})
                added += 1
                cnt += 1
            if added == 0:
                break
        print(f"[KSSBF 2026] {title}: {cnt}경기 발견", flush=True)
    print(f"[KSSBF 2026] 총 {len(tasks)}경기 수집 대상!", flush=True)
    return tasks


def fetch_one_kssbf(item: dict) -> dict | None:
    try:
        hv = fetch_text(
            f"http://www.kssbf.or.kr/game/contest.php?ctchk={item['ctchk']}&bmode=view&ctid={item['ctid']}&gmid={item['gmid']}",
            timeout=12,
        )
        pdfs = re.findall(r'href=["\']([^"\']*recfile_download[^"\']*)["\']', hv, re.I)
        if not pdfs:
            return None
        purl = "http://www.kssbf.or.kr" + pdfs[0] if pdfs[0].startswith("/") else pdfs[0]
        pb = fetch_bytes(purl, timeout=15)
        if pb[:4] != b"%PDF":
            return None
        parsed = parse_kssbf_pdf(pb)
        if not parsed:
            return None
        if not parsed["game_date"]:
            m = re.search(r"(202\d-\d{2}-\d{2})", hv)
            parsed["game_date"] = m.group(1) if m else "2026-01-01"
        # VOD 유튜브 링크가 있으면 함께 추출
        yt_m = re.search(r"(https?://(?:www\.)?(?:youtube\.com/watch\?v=|youtu\.be/)[A-Za-z0-9_-]{11})", hv)
        parsed["youtube_url"] = yt_m.group(1) if yt_m else ""
        parsed["youtube_id"] = parsed["youtube_url"][-11:] if parsed["youtube_url"] else ""
        parsed["tournament"] = item["tournament"]
        parsed["gmid"] = item["gmid"]
        return parsed
    except Exception:
        return None


def main():
    t0 = time.time()
    tasks = collect_kssbf_gmids()
    conn = psycopg2.connect(PG_DSN)
    with conn.cursor() as cur:
        cur.execute("SELECT game_date, team_a, team_b, COALESCE(scoresheet_memo, '') FROM games WHERE game_date LIKE '2026-%'")
        existing_keys = set()
        existing_gmids = set()
        for gd, ta, tb, memo in cur.fetchall():
            gd10 = str(gd or "")[:10]
            a, b = _norm_team(ta), _norm_team(tb)
            if gd10 and a and b:
                existing_keys.add((gd10, a, b))
                existing_keys.add((gd10, b, a))
            m = re.search(r"gmid=(\d+)", memo or "")
            if m:
                existing_gmids.add(m.group(1))

    todo = [t for t in tasks if t["gmid"] not in existing_gmids]
    print(f"[KSSBF 2026] 신규 파싱 대상: {len(todo)}경기", flush=True)

    inserted = skipped = failed = 0
    with ThreadPoolExecutor(max_workers=10) as ex:
        futs = [ex.submit(fetch_one_kssbf, t) for t in todo]
        for idx, fut in enumerate(as_completed(futs), 1):
            res = fut.result()
            if not res:
                failed += 1
            else:
                ta, tb, gd = res["team_a"], res["team_b"], res["game_date"]
                key = (gd[:10], _norm_team(ta), _norm_team(tb))
                if key in existing_keys:
                    skipped += 1
                else:
                    try:
                        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                        cat = res["category"]
                        with conn.cursor() as cur:
                            for tname in (ta, tb):
                                cur.execute(
                                    "INSERT INTO teams (team_name, category, region_sido, region_sigungu) VALUES (%s, %s, '전국', '미지정') ON CONFLICT (team_name) DO NOTHING",
                                    (tname, cat),
                                )
                            cur.execute(
                                """INSERT INTO games (tournament, game_date, category, team_a, team_b, youtube_url, youtube_id,
                                   created_at, host_region, score_a_official, score_b_official, scoresheet_memo)
                                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                                   RETURNING id""",
                                (
                                    res["tournament"], gd, cat, ta, tb,
                                    res["youtube_url"], res["youtube_id"], now,
                                    res.get("venue") or "전국", res["score_a"], res["score_b"],
                                    f"KSSBF 공식 경기기록지 자동 수집 (gmid={res['gmid']})",
                                ),
                            )
                            gid = cur.fetchone()[0]
                            all_ev = []
                            for tname, plist in ((ta, res["players_a"]), (tb, res["players_b"])):
                                for p in plist:
                                    cur.execute(
                                        "SELECT id, COALESCE(real_name,'') FROM players WHERE team_name=%s AND jersey_no=%s LIMIT 1",
                                        (tname, p["jersey_no"]),
                                    )
                                    prow = cur.fetchone()
                                    if prow:
                                        pid = prow[0]
                                        if not prow[1] or prow[1] == "미등록":
                                            cur.execute("UPDATE players SET real_name=%s, is_name_public=1 WHERE id=%s", (p["name"], pid))
                                    else:
                                        cur.execute(
                                            "INSERT INTO players (team_name, jersey_no, real_name, is_name_public) VALUES (%s, %s, %s, 1) RETURNING id",
                                            (tname, p["jersey_no"], p["name"]),
                                        )
                                        pid = cur.fetchone()[0]
                                    for _ in range(p["m2"]): all_ev.append((gid, pid, "2점", 2, 0, "KSSBF 공식 기록지", "KSSBF 공식기록지"))
                                    for _ in range(p["miss2"]): all_ev.append((gid, pid, "2점실패", 0, 0, "KSSBF 공식 기록지", "KSSBF 공식기록지"))
                                    for _ in range(p["m3"]): all_ev.append((gid, pid, "3점", 3, 0, "KSSBF 공식 기록지", "KSSBF 공식기록지"))
                                    for _ in range(p["miss3"]): all_ev.append((gid, pid, "3점실패", 0, 0, "KSSBF 공식 기록지", "KSSBF 공식기록지"))
                                    for _ in range(p["ftm"]): all_ev.append((gid, pid, "자유투", 1, 0, "KSSBF 공식 기록지", "KSSBF 공식기록지"))
                                    for _ in range(p["missft"]): all_ev.append((gid, pid, "자유투실패", 0, 0, "KSSBF 공식 기록지", "KSSBF 공식기록지"))
                                    for _ in range(p["reb"]): all_ev.append((gid, pid, "리바운드", 0, 0, "KSSBF 공식 기록지", "KSSBF 공식기록지"))
                                    for _ in range(p["ast"]): all_ev.append((gid, pid, "어시스트", 0, 0, "KSSBF 공식 기록지", "KSSBF 공식기록지"))
                                    for _ in range(p["stl"]): all_ev.append((gid, pid, "스틸", 0, 0, "KSSBF 공식 기록지", "KSSBF 공식기록지"))
                                    for _ in range(p["blk"]): all_ev.append((gid, pid, "블록", 0, 0, "KSSBF 공식 기록지", "KSSBF 공식기록지"))
                                    for _ in range(p["tov"]): all_ev.append((gid, pid, "턴오버", 0, 0, "KSSBF 공식 기록지", "KSSBF 공식기록지"))
                                    for _ in range(p["pf"]): all_ev.append((gid, pid, "파울", 0, 0, "KSSBF 공식 기록지", "KSSBF 공식기록지"))
                            if all_ev:
                                execute_values(
                                    cur,
                                    "INSERT INTO events (game_id, player_id, event_type, points, timestamp_sec, memo, source) VALUES %s",
                                    all_ev,
                                    page_size=500,
                                )
                        existing_keys.add(key)
                        existing_keys.add((gd[:10], _norm_team(tb), _norm_team(ta)))
                        inserted += 1
                    except Exception as e:
                        conn.rollback()
                        failed += 1
                        if failed <= 5:
                            print(f"  [ERR] gmid={res.get('gmid')}: {e}", flush=True)
            if idx % 50 == 0 or idx == len(todo):
                conn.commit()
                print(f"  진행 {idx}/{len(todo)} | 신규: +{inserted} | 스킵: {skipped} | 실패/PDF없음: {failed} | {time.time()-t0:.1f}초", flush=True)

    conn.commit()
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM games WHERE game_date LIKE '2026-%'")
        g26 = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM games")
        gall = cur.fetchone()[0]
    conn.close()
    print(f"\n=== KSSBF 2026 엘리트 수집 완료 ({time.time()-t0:.1f}초) ===", flush=True)
    print(f"신규 반영: +{inserted}경기 | 2026 누적: {g26:,}경기 | 전체 누적: {gall:,}경기", flush=True)


if __name__ == "__main__":
    main()
