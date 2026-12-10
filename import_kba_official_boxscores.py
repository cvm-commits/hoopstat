# -*- coding: utf-8 -*-
"""
대한농구협회(KBA) 2024~2026 공식 경기기록지(PDF) 무료 일괄 수집기 (API 비용 0원)
- koreabasketball.or.kr 엘리트(초·중·고·대) 및 초등클럽부 공식 한경기종합기록 PDF를
  좌표 기반으로 정밀 파싱하여 hoopstat.db (games / teams / players / events)에 반영합니다.
- 기존 영상 분석 완료 경기(동일 날짜·팀)는 덮어쓰지 않고 건너뜁니다.
"""
import json
import os
import re
import sqlite3
import ssl
import sys
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import pymupdf

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hoopstat.db")
CTX = ssl._create_unverified_context()
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer": "https://www.koreabasketball.or.kr/",
}

DIV_TO_CATEGORY = {
    "01": "초등부",
    "02": "초등부",
    "03": "중등부",
    "04": "중등부",
    "05": "고등부",
    "06": "고등부",
    "07": "대학부",
    "08": "대학부",
    "13": "유소년 U12",
    "14": "유소년 U12",
}


def http_get(url: str, timeout: int = 18) -> bytes:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, context=CTX, timeout=timeout) as r:
        return r.read()


def clean_team_name(name: str) -> str:
    s = re.sub(r"\s+", "", name or "").strip()
    # 꼬리 성별 표기 정리 (예: 선일초등학교여 -> 선일초)
    if s.endswith("초등학교여") or s.endswith("초등학교남"):
        s = s[:-5] + "초"
    elif s.endswith("초등학교"):
        s = s[:-4] + "초"
    elif s.endswith("중학교여") or s.endswith("중학교남"):
        s = s[:-4] + "중"
    elif s.endswith("중학교"):
        s = s[:-3] + "중"
    elif s.endswith("여자고등학교"):
        s = s[:-6] + "여고"
    elif s.endswith("고등학교"):
        s = s[:-4] + "고"
    elif s.endswith("대학교"):
        s = s[:-3] + "대"
    return s


def parse_kba_pdf_boxscore(pdf_bytes: bytes) -> dict | None:
    """KBA 한경기종합기록 PDF를 x/y 좌표로 정밀 파싱."""
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        words = doc[0].get_text("words")
    except Exception:
        return None

    # y좌표 6px 단위로 행 그룹화
    rows_by_y: dict[int, list[tuple[float, str]]] = defaultdict(list)
    for x0, y0, x1, y1, w, *_ in words:
        rows_by_y[round(y0 / 6) * 6].append((x0, w))

    sorted_ys = sorted(rows_by_y.keys())
    team_headers = []  # (y, team_name)
    for y in sorted_ys:
        row = sorted(rows_by_y[y])
        # 팀 헤더 줄은 'MIN' 과 'REB' 가 함께 존재
        texts = [w for _, w in row]
        if "MIN" in texts and "REB" in texts:
            tname_parts = [w for x, w in row if x < 240 and w not in ("POINTS", "TOT")]
            tname = "".join(tname_parts).strip()
            if tname:
                team_headers.append((y, clean_team_name(tname)))

    if len(team_headers) < 2:
        return None

    def extract_team_players(y_start: int, y_end: int) -> tuple[list[dict], int]:
        players = []
        team_tot = 0
        # 먼저 행별 파싱 (이름이 위아래 1~4px 어긋날 수 있으므로 근접 y 병합)
        cand_rows = [y for y in sorted_ys if y_start + 10 < y < y_end]
        i = 0
        while i < len(cand_rows):
            y = cand_rows[i]
            row = sorted(rows_by_y[y])
            # TOTAL 줄 만나면 합계 점수 읽고 종료
            if any(w == "TOTAL" for _, w in row):
                for x, w in row:
                    if 235 <= x <= 265 and w.isdigit():
                        team_tot = int(w)
                break
            if any(w in ("감독", "코치", "Time") for _, w in row):
                break

            # 다음 줄이 4~6px 이내이고 이름만 따로 떨어져 있으면 병합
            if i + 1 < len(cand_rows) and cand_rows[i + 1] - y <= 6:
                nxt_row = sorted(rows_by_y[cand_rows[i + 1]])
                has_name_cur = any(x < 78 and re.fullmatch(r"[가-힣]{2,4}", w) for x, w in row)
                has_name_nxt = any(x < 78 and re.fullmatch(r"[가-힣]{2,4}", w) for x, w in nxt_row)
                has_jno_cur = any(82 <= x <= 108 and w.isdigit() for x, w in row)
                has_jno_nxt = any(82 <= x <= 108 and w.isdigit() for x, w in nxt_row)
                if (has_jno_cur and not has_name_cur and has_name_nxt and not has_jno_nxt) or (
                    has_name_cur and not has_jno_cur and has_jno_nxt and not has_name_nxt
                ):
                    row = sorted(row + nxt_row)
                    i += 1

            name = ""
            jno = ""
            pts = fg2 = fg3 = ft = reb = ast = stl = blk = pf = 0
            mins = ""
            for x, w in row:
                if x < 78 and re.fullmatch(r"[가-힣]{2,4}", w):
                    name = w
                elif 82 <= x <= 108 and w.isdigit():
                    jno = str(int(w))
                elif 235 <= x <= 264 and w.isdigit():
                    pts = int(w)
                elif 264 < x <= 298 and ":" in w:
                    mins = w
                elif 299 <= x <= 327 and w.isdigit():
                    fg2 = int(w)
                elif 328 <= x <= 356 and w.isdigit():
                    fg3 = int(w)
                elif 357 <= x <= 384 and w.isdigit():
                    ft = int(w)
                elif 385 <= x <= 413 and w.isdigit():
                    reb = int(w)
                elif 414 <= x <= 442 and w.isdigit():
                    ast = int(w)
                elif 443 <= x <= 470 and w.isdigit():
                    stl = int(w)
                elif 497 <= x <= 525 and w.isdigit():
                    blk = int(w)
                elif 642 <= x <= 670 and w.isdigit():
                    pf = int(w)

            if name and jno:
                # 출전시간 0:00이고 모든 스탯 0이면 미출전(DNP)이므로 스킵
                if mins != "0:00" or (pts + fg2 + fg3 + ft + reb + ast + stl + blk + pf) > 0:
                    players.append({
                        "name": name, "jersey_no": jno,
                        "pts": pts, "fg2": fg2, "fg3": fg3, "ft": ft,
                        "reb": reb, "ast": ast, "stl": stl, "blk": blk, "pf": pf,
                    })
            i += 1
        return players, team_tot

    y1, team_a = team_headers[0]
    y2, team_b = team_headers[1]
    pa, tot_a = extract_team_players(y1, y2 - 12)
    pb, tot_b = extract_team_players(y2, max(sorted_ys) + 20)
    if not pa and not pb:
        return None
    if tot_a == 0:
        tot_a = sum(p["pts"] for p in pa)
    if tot_b == 0:
        tot_b = sum(p["pts"] for p in pb)
    return {
        "team_a": team_a, "team_b": team_b,
        "score_a": tot_a, "score_b": tot_b,
        "players_a": pa, "players_b": pb,
    }


def fetch_one_game_pdf(item: dict) -> dict | None:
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
        pdf_url = f"https://www.koreabasketball.or.kr/function/download.php?{qs}"
        pdf_bytes = http_get(pdf_url, timeout=15)
        if pdf_bytes[:4] != b"%PDF":
            return None
        parsed = parse_kba_pdf_boxscore(pdf_bytes)
        if not parsed:
            return None
        parsed["game_date"] = item["game_date"]
        parsed["tournament"] = item["tournament"]
        parsed["category"] = item["category"]
        parsed["pdf_url"] = pdf_url
        parsed["rec_idx"] = item["rec_idx"]
        return parsed
    except Exception:
        return None


def collect_game_tasks(years=(2026, 2025, 2024)) -> list[dict]:
    tasks = []
    seen_rec = set()
    for yr in years:
        game_idxs = []
        for pg in (1, 2, 3, 4):
            u = f"https://www.koreabasketball.or.kr/game/dom_schedule.php?sch_game_year={yr}&page_current={pg}"
            try:
                h = http_get(u, timeout=12).decode("utf-8", "ignore")
            except Exception:
                break
            found = list(dict.fromkeys(re.findall(r"dom_schedule_view\.php\?idx=(\d+)", h)))
            new_ones = [x for x in found if x not in game_idxs]
            if not new_ones:
                break
            game_idxs.extend(new_ones)
        print(f"[KBA {yr}] 대회 {len(game_idxs)}개 탐색...")

        for gidx in game_idxs:
            for div_code, cat_name in DIV_TO_CATEGORY.items():
                try:
                    hr = http_get(
                        f"https://www.koreabasketball.or.kr/game/dom_schedule_record_list.php?game_idx={gidx}&sch_div={div_code}&page_current=1",
                        timeout=12,
                    ).decode("utf-8", "ignore")
                except Exception:
                    continue
                matches = re.findall(
                    r'data-idx="(\d+)"\s+data-title="([^"]+)"\s+data-game-date="(\d{4}-\d{2}-\d{2})"',
                    hr,
                )
                for rec_idx, title, gdate in matches:
                    if rec_idx in seen_rec:
                        continue
                    seen_rec.add(rec_idx)
                    tasks.append({
                        "rec_idx": rec_idx,
                        "tournament": title.strip(),
                        "game_date": gdate,
                        "category": cat_name,
                    })
    print(f"[KBA] 총 {len(tasks)}개 공식 기록지 경기 수집 대상 발견 (2024~2026)")
    return tasks


def upsert_into_db(conn: sqlite3.Connection, parsed: dict) -> bool:
    cur = conn.cursor()
    ta, tb, gdate = parsed["team_a"], parsed["team_b"], parsed["game_date"]
    # 기존 경기 중복 확인 (날짜 + 양팀 조합)
    exists = cur.execute(
        """SELECT id FROM games WHERE game_date=? AND ((team_a=? AND team_b=?) OR (team_a=? AND team_b=?))""",
        (gdate, ta, tb, tb, ta),
    ).fetchone()
    if exists:
        return False

    cat = parsed["category"]
    for tname in (ta, tb):
        cur.execute(
            "INSERT OR IGNORE INTO teams (team_name, category, region_sido, region_sigungu) VALUES (?, ?, '전국', '미지정')",
            (tname, cat),
        )

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cur.execute(
        """INSERT INTO games (tournament, game_date, category, team_a, team_b, youtube_url, youtube_id,
           created_at, host_region, score_a_official, score_b_official, scoresheet_memo)
           VALUES (?, ?, ?, ?, ?, '', '', ?, '전국', ?, ?, ?)""",
        (
            parsed["tournament"], gdate, cat, ta, tb, now,
            parsed["score_a"], parsed["score_b"],
            f"KBA 공식 경기기록지 자동 수집 (idx={parsed['rec_idx']})",
        ),
    )
    gid = cur.lastrowid

    def insert_team_events(tname: str, plist: list[dict]):
        for p in plist:
            cur.execute(
                "INSERT OR IGNORE INTO players (team_name, jersey_no, real_name, is_name_public) VALUES (?, ?, ?, 1)",
                (tname, p["jersey_no"], p["name"]),
            )
            row = cur.execute("SELECT id, COALESCE(real_name,'') FROM players WHERE team_name=? AND jersey_no=?", (tname, p["jersey_no"])).fetchone()
            pid = row[0]
            if not row[1] or row[1] == "미등록":
                cur.execute("UPDATE players SET real_name=?, is_name_public=1 WHERE id=?", (p["name"], pid))

            ev_rows = []
            for _ in range(p["fg2"]):
                ev_rows.append((gid, pid, "2점", 2, 0, "KBA 공식 기록지", "KBA 공식기록지"))
            for _ in range(p["fg3"]):
                ev_rows.append((gid, pid, "3점", 3, 0, "KBA 공식 기록지", "KBA 공식기록지"))
            for _ in range(p["ft"]):
                ev_rows.append((gid, pid, "자유투", 1, 0, "KBA 공식 기록지", "KBA 공식기록지"))
            for _ in range(p["reb"]):
                ev_rows.append((gid, pid, "리바운드", 0, 0, "KBA 공식 기록지", "KBA 공식기록지"))
            for _ in range(p["ast"]):
                ev_rows.append((gid, pid, "어시스트", 0, 0, "KBA 공식 기록지", "KBA 공식기록지"))
            for _ in range(p["stl"]):
                ev_rows.append((gid, pid, "스틸", 0, 0, "KBA 공식 기록지", "KBA 공식기록지"))
            for _ in range(p["blk"]):
                ev_rows.append((gid, pid, "블록", 0, 0, "KBA 공식 기록지", "KBA 공식기록지"))
            for _ in range(p["pf"]):
                ev_rows.append((gid, pid, "파울", 0, 0, "KBA 공식 기록지", "KBA 공식기록지"))
            if ev_rows:
                cur.executemany(
                    "INSERT INTO events (game_id, player_id, event_type, points, timestamp_sec, memo, source) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    ev_rows,
                )

    insert_team_events(ta, parsed["players_a"])
    insert_team_events(tb, parsed["players_b"])
    return True


def main():
    years = tuple(int(y) for y in sys.argv[1:]) if len(sys.argv) > 1 else (2026, 2025, 2024)
    t0 = time.time()
    tasks = collect_game_tasks(years=years)
    if not tasks:
        print("수집 대상 없음")
        return

    conn = sqlite3.connect(DB_PATH)
    inserted = 0
    skipped = 0
    failed = 0

    with ThreadPoolExecutor(max_workers=12) as ex:
        futs = [ex.submit(fetch_one_game_pdf, t) for t in tasks]
        for idx, fut in enumerate(as_completed(futs), 1):
            res = fut.result()
            if not res:
                failed += 1
            else:
                if upsert_into_db(conn, res):
                    inserted += 1
                else:
                    skipped += 1
            if idx % 100 == 0 or idx == len(tasks):
                conn.commit()
                print(f"  진행 {idx}/{len(tasks)} | 신규 반영: {inserted}경기 | 중복 스킵: {skipped} | PDF없음/실패: {failed} | {time.time()-t0:.1f}초")

    conn.commit()
    tot_g = conn.execute("SELECT COUNT(*) FROM games").fetchone()[0]
    tot_p = conn.execute("SELECT COUNT(*) FROM players WHERE jersey_no NOT IN ('미상','벤치','팀')").fetchone()[0]
    tot_e = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    conn.close()
    print(f"\n=== KBA 공식 기록지 일괄 수집 완료 ({time.time()-t0:.1f}초, API 비용 0원) ===")
    print(f"현재 DB 규모: 전체 {tot_g:,}경기 · 선수 {tot_p:,}명 · 스탯 이벤트 {tot_e:,}건")


if __name__ == "__main__":
    main()
