# -*- coding: utf-8 -*-
"""
2026년 대한민국농구협회(KBA) 전 종별·전 페이지 공식 PDF 기록지 Cloud SQL(PostgreSQL) 직결 수집기
- 3종 공식 PDF 양식(유소년 세로 A4 + 중고/소체 가로 A4 + 대학/일반/전국체전 가로 A4)을 자동 판별·파싱!
- 이미 DB에 존재하는 경기(같은 날짜 + 양팀 정규화 이름 일치)는 절대 덮어쓰지 않고 스킵합니다.
"""
import json
import os
import re
import time
import urllib.parse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import psycopg2
from psycopg2.extras import execute_values
import pymupdf

from import_kba_official_boxscores import (
    DIV_TO_CATEGORY,
    clean_team_name,
    http_get,
    parse_kba_pdf_boxscore,
)
from sync_2026_kssbf_pg import parse_kssbf_pdf

PG_DSN = os.environ.get(
    "DATABASE_URL",
    "postgresql://postgres:HoopStat2026!PgSql@8.230.7.212:5432/postgres?sslmode=require",
)

ALL_DIVS = list(DIV_TO_CATEGORY.items()) + [
    ("09", "동호회"),
    ("10", "대학부"),
    ("11", "동호회"),
    ("12", "동호회"),
    ("", "기타"),
]


def _norm_team(name: str) -> str:
    return re.sub(r"[^가-힣a-zA-Z0-9]", "", (name or "").lower())


def parse_kba_univ_pdf(pdf_bytes: bytes) -> dict | None:
    """대학연맹/전국체전/종별선수권 대학·일반부 가로 A4 PDF 파서."""
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        words = doc[0].get_text("words")
    except Exception:
        return None
    rows_by_y: dict[int, list[tuple[float, str]]] = defaultdict(list)
    for x0, y0, x1, y1, w, *_ in words:
        rows_by_y[round(y0 / 6) * 6].append((x0, w))
    sorted_ys = sorted(rows_by_y.keys())

    # SCORING 헤더 줄 바로 아래(+6)에 팀명
    team_headers = []
    for y in sorted_ys:
        row = sorted(rows_by_y[y])
        if any(w == "SCORING" for _, w in row):
            for ny in (y + 6, y + 12):
                if ny in rows_by_y:
                    tname = "".join(w for x, w in sorted(rows_by_y[ny]) if x < 180 and w not in ("MIN", "FG%")).strip()
                    if tname and not tname.startswith("1Q"):
                        team_headers.append((ny, clean_team_name(tname)))
                        break
    if len(team_headers) < 2:
        return None

    def extract_team(y_start: int, y_end: int):
        players = []
        tot_pts = 0
        for y in [yy for yy in sorted_ys if y_start + 8 < yy < y_end]:
            row = sorted(rows_by_y[y])
            joined = "".join(w for _, w in row)
            if "TOTAL" in joined or any(w == "200:00" for _, w in row):
                for x, w in row:
                    if 194 <= x <= 220 and w.isdigit():
                        tot_pts = int(w)
                break
            if any(w in ("1Q", "2Q", "OR", "DR", "SCORING") for _, w in row):
                continue
            jno = ""
            name_parts = []
            mins = ""
            pts = m2 = a2 = m3 = a3 = ftm = fta = reb = ast = stl = blk = tov = pf = 0
            for x, w in row:
                if 24 <= x <= 43 and w.isdigit():
                    jno = str(int(w))
                elif 44 <= x <= 112 and w != "*" and not w.isdigit():
                    name_parts.append(w)
                elif 194 <= x <= 222 and w.isdigit():
                    pts = int(w)
                elif 224 <= x <= 256 and ":" in w:
                    mins = w
                elif 258 <= x <= 275 and w.isdigit():
                    m2 = int(w)
                elif 276 <= x <= 292 and w.isdigit():
                    a2 = int(w)
                elif 312 <= x <= 328 and w.isdigit():
                    m3 = int(w)
                elif 329 <= x <= 345 and w.isdigit():
                    a3 = int(w)
                elif 388 <= x <= 407 and w.isdigit():
                    ftm = int(w)
                elif 408 <= x <= 424 and w.isdigit():
                    fta = int(w)
                elif 552 <= x <= 575 and w.isdigit():
                    reb = int(w)
                elif 578 <= x <= 598 and w.isdigit():
                    ast = int(w)
                elif 600 <= x <= 618 and w.isdigit():
                    stl = int(w)
                elif 640 <= x <= 660 and w.isdigit():
                    blk = int(w)
                elif 716 <= x <= 738 and w.isdigit():
                    pf = int(w)
                elif 764 <= x <= 786 and w.isdigit():
                    tov = int(w)
            name = " ".join(name_parts).strip()
            if name and jno and (mins or (pts + a2 + a3 + fta + reb + ast + stl + blk + tov + pf) > 0):
                players.append({
                    "name": name, "jersey_no": jno, "pts": pts,
                    "fg2": m2, "miss2": max(0, a2 - m2),
                    "fg3": m3, "miss3": max(0, a3 - m3),
                    "ft": ftm, "missft": max(0, fta - ftm),
                    "reb": reb, "ast": ast, "stl": stl, "blk": blk, "tov": tov, "pf": pf,
                })
        if tot_pts == 0:
            tot_pts = sum(p["pts"] for p in players)
        return players, tot_pts

    y1, ta = team_headers[0]
    y2, tb = team_headers[1]
    pa, sa = extract_team(y1, y2 - 10)
    pb, sb = extract_team(y2, max(sorted_ys) + 20)
    if not pa and not pb:
        return None
    return {"team_a": ta, "team_b": tb, "score_a": sa, "score_b": sb, "players_a": pa, "players_b": pb}


def fetch_kba_any_pdf(item: dict) -> dict | None:
    try:
        meta = json.loads(
            http_get(f"https://www.koreabasketball.or.kr/game/dom_file_list.php?idx={item['rec_idx']}", timeout=12).decode("utf-8", "ignore")
        )
        sf = meta.get("attach4_file_server_nm") or ""
        if not sf:
            return None
        qs = urllib.parse.urlencode({
            "path": "game",
            "attach_path": meta.get("attach4_path") or "",
            "server_file": sf,
            "filename": "box.pdf",
        })
        pb = http_get(f"https://www.koreabasketball.or.kr/function/download.php?{qs}", timeout=15)
        if pb[:4] != b"%PDF":
            return None
        parsed = parse_kba_pdf_boxscore(pb)
        if not parsed:
            p2 = parse_kssbf_pdf(pb)
            if p2:
                # normalize keys
                for k in ("players_a", "players_b"):
                    for p in p2[k]:
                        p["fg2"] = p.get("m2", 0)
                        p["fg3"] = p.get("m3", 0)
                        p["ft"] = p.get("ftm", 0)
                parsed = p2
        if not parsed:
            parsed = parse_kba_univ_pdf(pb)
        if not parsed:
            return None
        parsed["game_date"] = item["game_date"]
        parsed["tournament"] = item["tournament"]
        parsed["category"] = item["category"]
        parsed["rec_idx"] = item["rec_idx"]
        return parsed
    except Exception:
        return None


def _infer_cat(div_cat: str, title: str, team_a: str = "", team_b: str = "") -> str:
    if div_cat != "기타":
        return div_cat
    t = f"{title} {team_a} {team_b}"
    if "3x3" in t.lower() or "3대3" in t:
        return "3x3"
    if "초등" in t or (team_a.endswith("초") and team_b.endswith("초")):
        return "초등부"
    if "중등" in t or "중학" in t or (team_a.endswith("중") and team_b.endswith("중")):
        return "중등부"
    if "고등" in t or (team_a.endswith("고") and team_b.endswith("고")):
        return "고등부"
    if "대학" in t or (team_a.endswith("대") and team_b.endswith("대")):
        return "대학부"
    if any(k in t for k in ("유소년", "i-챔피언십", "i-리그", "HARMONY", "하모니")):
        return "유소년 U12"
    return "동호회"


def collect_2026_kba_tasks(year: int = 2026) -> list[dict]:
    game_idxs = []
    for pg in range(1, 8):
        u = f"https://www.koreabasketball.or.kr/game/dom_schedule.php?sch_game_year={year}&page_current={pg}"
        try:
            h = http_get(u, timeout=12).decode("utf-8", "ignore")
        except Exception:
            break
        found = list(dict.fromkeys(re.findall(r"dom_schedule_view\.php\?idx=(\d+)", h)))
        new_ones = [x for x in found if x not in game_idxs]
        if not new_ones:
            break
        game_idxs.extend(new_ones)
    print(f"[KBA {year}] 대회 {len(game_idxs)}개 발견, 전 종별·전 페이지 스캔 중...", flush=True)

    seen_rec: dict[str, dict] = {}

    def scan_one_tournament(gidx: str) -> list[dict]:
        local = []
        local_seen = set()
        for div_code, cat_name in ALL_DIVS:
            div_qs = f"&sch_div={div_code}" if div_code else ""
            prev_page_ids = set()
            for pg in range(1, 35):
                try:
                    hr = http_get(
                        f"https://www.koreabasketball.or.kr/game/dom_schedule_record_list.php?game_idx={gidx}{div_qs}&page_current={pg}",
                        timeout=12,
                    ).decode("utf-8", "ignore")
                except Exception:
                    break
                matches = re.findall(
                    r'data-idx="(\d+)"\s+data-title="([^"]+)"\s+data-game-date="(\d{4}-\d{2}-\d{2})"',
                    hr,
                )
                if not matches:
                    break
                cur_ids = {m[0] for m in matches}
                if cur_ids.issubset(prev_page_ids):
                    break
                prev_page_ids |= cur_ids
                for rec_idx, title, gdate in matches:
                    if rec_idx in local_seen:
                        continue
                    local_seen.add(rec_idx)
                    local.append({
                        "rec_idx": rec_idx,
                        "tournament": title.strip(),
                        "game_date": gdate,
                        "category": cat_name,
                    })
                if len(matches) < 10:
                    break
        return local

    with ThreadPoolExecutor(max_workers=8) as ex:
        for res in ex.map(scan_one_tournament, game_idxs):
            for item in res:
                ridx = item["rec_idx"]
                if ridx not in seen_rec or (seen_rec[ridx]["category"] == "기타" and item["category"] != "기타"):
                    seen_rec[ridx] = item

    tasks = list(seen_rec.values())
    print(f"[KBA {year}] 고유 공식 기록지 경기 총 {len(tasks)}개 발견!", flush=True)
    return tasks


def load_existing_pg_keys(conn) -> tuple[set, set]:
    with conn.cursor() as cur:
        cur.execute("SELECT game_date, team_a, team_b, COALESCE(scoresheet_memo, '') FROM games WHERE game_date LIKE '2026-%'")
        game_keys = set()
        rec_idxs = set()
        for gd, ta, tb, memo in cur.fetchall():
            gd10 = str(gd or "")[:10]
            a, b = _norm_team(ta), _norm_team(tb)
            if gd10 and a and b:
                game_keys.add((gd10, a, b))
                game_keys.add((gd10, b, a))
            m = re.search(r"idx=(\d+)", memo or "")
            if m:
                rec_idxs.add(m.group(1))
    return game_keys, rec_idxs


def upsert_pg(conn, parsed: dict, existing_keys: set) -> bool:
    ta, tb, gdate = parsed["team_a"], parsed["team_b"], parsed["game_date"]
    key = (gdate[:10], _norm_team(ta), _norm_team(tb))
    if key in existing_keys:
        return False

    cat = _infer_cat(parsed["category"], parsed["tournament"], ta, tb)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with conn.cursor() as cur:
        for tname in (ta, tb):
            cur.execute(
                "INSERT INTO teams (team_name, category, region_sido, region_sigungu) VALUES (%s, %s, '전국', '미지정') ON CONFLICT (team_name) DO NOTHING",
                (tname, cat),
            )
        cur.execute(
            """INSERT INTO games (tournament, game_date, category, team_a, team_b, youtube_url, youtube_id,
               created_at, host_region, score_a_official, score_b_official, scoresheet_memo)
               VALUES (%s, %s, %s, %s, %s, '', '', %s, '전국', %s, %s, %s)
               RETURNING id""",
            (
                parsed["tournament"], gdate, cat, ta, tb, now,
                parsed["score_a"], parsed["score_b"],
                f"KBA 공식 경기기록지 자동 수집 (idx={parsed['rec_idx']})",
            ),
        )
        gid = cur.fetchone()[0]

        all_ev = []
        for tname, plist in ((ta, parsed["players_a"]), (tb, parsed["players_b"])):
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

                for _ in range(p.get("fg2", 0)): all_ev.append((gid, pid, "2점", 2, 0, "KBA 공식 기록지", "KBA 공식기록지"))
                for _ in range(p.get("miss2", 0)): all_ev.append((gid, pid, "2점실패", 0, 0, "KBA 공식 기록지", "KBA 공식기록지"))
                for _ in range(p.get("fg3", 0)): all_ev.append((gid, pid, "3점", 3, 0, "KBA 공식 기록지", "KBA 공식기록지"))
                for _ in range(p.get("miss3", 0)): all_ev.append((gid, pid, "3점실패", 0, 0, "KBA 공식 기록지", "KBA 공식기록지"))
                for _ in range(p.get("ft", 0)): all_ev.append((gid, pid, "자유투", 1, 0, "KBA 공식 기록지", "KBA 공식기록지"))
                for _ in range(p.get("missft", 0)): all_ev.append((gid, pid, "자유투실패", 0, 0, "KBA 공식 기록지", "KBA 공식기록지"))
                for _ in range(p.get("reb", 0)): all_ev.append((gid, pid, "리바운드", 0, 0, "KBA 공식 기록지", "KBA 공식기록지"))
                for _ in range(p.get("ast", 0)): all_ev.append((gid, pid, "어시스트", 0, 0, "KBA 공식 기록지", "KBA 공식기록지"))
                for _ in range(p.get("stl", 0)): all_ev.append((gid, pid, "스틸", 0, 0, "KBA 공식 기록지", "KBA 공식기록지"))
                for _ in range(p.get("blk", 0)): all_ev.append((gid, pid, "블록", 0, 0, "KBA 공식 기록지", "KBA 공식기록지"))
                for _ in range(p.get("tov", 0)): all_ev.append((gid, pid, "턴오버", 0, 0, "KBA 공식 기록지", "KBA 공식기록지"))
                for _ in range(p.get("pf", 0)): all_ev.append((gid, pid, "파울", 0, 0, "KBA 공식 기록지", "KBA 공식기록지"))
        if all_ev:
            execute_values(
                cur,
                "INSERT INTO events (game_id, player_id, event_type, points, timestamp_sec, memo, source) VALUES %s",
                all_ev,
                page_size=500,
            )

    existing_keys.add(key)
    existing_keys.add((gdate[:10], _norm_team(tb), _norm_team(ta)))
    return True


def main():
    t0 = time.time()
    tasks = collect_2026_kba_tasks(2026)
    conn = psycopg2.connect(PG_DSN)
    existing_keys, existing_rec_idxs = load_existing_pg_keys(conn)
    todo = [t for t in tasks if t["rec_idx"] not in existing_rec_idxs]
    print(f"[KBA 2026] 신규 3종 PDF 파싱 대상: {len(todo)}개", flush=True)

    inserted = skipped = failed = 0
    with ThreadPoolExecutor(max_workers=12) as ex:
        futs = [ex.submit(fetch_kba_any_pdf, t) for t in todo]
        for idx, fut in enumerate(as_completed(futs), 1):
            res = fut.result()
            if not res:
                failed += 1
            else:
                try:
                    if upsert_pg(conn, res, existing_keys):
                        inserted += 1
                    else:
                        skipped += 1
                except Exception as e:
                    conn.rollback()
                    failed += 1
                    if failed <= 5:
                        print(f"  [ERR] {res.get('rec_idx')}: {e}", flush=True)
            if idx % 50 == 0 or idx == len(todo):
                conn.commit()
                print(f"  진행 {idx}/{len(todo)} | 신규: +{inserted} | 스킵: {skipped} | 실패/PNG: {failed} | {time.time()-t0:.1f}초", flush=True)

    conn.commit()
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM games WHERE game_date LIKE '2026-%'")
        g26 = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM games")
        gall = cur.fetchone()[0]
    conn.close()
    print(f"\n=== KBA 2026 3종 PDF 수집 완료 ({time.time()-t0:.1f}초) ===", flush=True)
    print(f"신규 반영: +{inserted}경기 | 2026 누적: {g26:,}경기 | 전체 누적: {gall:,}경기", flush=True)


if __name__ == "__main__":
    main()
