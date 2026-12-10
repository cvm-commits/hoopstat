# -*- coding: utf-8 -*-
"""
KBA 나머지 전체 종별 (일반부·생활체육·디비전·대학2부) + KBA i-리그 전국 유소년(U8~U18) 무료 일괄 수집기 (0원)
- Part 1: koreabasketball.or.kr 2024~2026 일반부/생활체육/대학2부/미지정 부별 공식 PDF 기록지 수집
- Part 2: kba-il.kr 2024~2026 전국 유소년 i-리그 (U8~U18) 공식 팀·선수·기록 일괄 수집
"""
import json
import os
import re
import sqlite3
import ssl
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

from import_kba_official_boxscores import (
    DB_PATH,
    http_get,
    fetch_one_game_pdf,
    upsert_into_db,
)

EXTRA_KBA_DIVS = {
    "09": "동호회",
    "11": "동호회",
    "12": "동호회",
    "10": "대학부",
    "": "동호회",
}


def import_remaining_kba_divisions(conn: sqlite3.Connection, years=(2026, 2025, 2024)):
    tasks = []
    seen_rec = set()
    for yr in years:
        game_idxs = []
        for pg in (1, 2, 3, 4, 5):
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

        for gidx in game_idxs:
            for div_code, cat_name in EXTRA_KBA_DIVS.items():
                div_qs = f"&sch_div={div_code}" if div_code else ""
                try:
                    hr = http_get(
                        f"https://www.koreabasketball.or.kr/game/dom_schedule_record_list.php?game_idx={gidx}{div_qs}&page_current=1",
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
                    # 제목에 3x3 있으면 3x3, 초등/중등/고등/대학 있으면 해당 종별
                    t_cat = cat_name
                    if "3x3" in title.lower() or "3대3" in title:
                        t_cat = "3x3"
                    elif "초등" in title:
                        t_cat = "초등부"
                    elif "중등" in title or "중학" in title:
                        t_cat = "중등부"
                    elif "고등" in title or "중고" in title:
                        t_cat = "고등부"
                    elif "대학" in title:
                        t_cat = "대학부"
                    tasks.append({
                        "rec_idx": rec_idx,
                        "tournament": title.strip(),
                        "game_date": gdate,
                        "category": t_cat,
                    })

    print(f"[Part 1: KBA 추가 종별] {len(tasks)}개 경기 탐색 완료, PDF 파싱 시작...", flush=True)
    inserted = 0
    with ThreadPoolExecutor(max_workers=12) as ex:
        futs = [ex.submit(fetch_one_game_pdf, t) for t in tasks]
        for idx, fut in enumerate(as_completed(futs), 1):
            res = fut.result()
            if res and upsert_into_db(conn, res):
                inserted += 1
            if idx % 200 == 0 or idx == len(tasks):
                conn.commit()
    conn.commit()
    print(f"[Part 1 완료] KBA 추가 종별 신규 +{inserted}경기 반영!", flush=True)
    return inserted


def _norm_youth_cat(group_label: str, league_title: str) -> str:
    txt = f"{group_label} {league_title}".upper()
    for u in ("U8", "U9", "U10", "U11", "U12", "U13", "U14", "U15", "U18"):
        if u in txt or u.replace("U", "U-") in txt:
            if u in ("U13", "U14"):
                return "유소년 U15"
            if u == "U18":
                return "유소년 U15"
            return f"유소년 {u}"
    if "초등" in txt or "초" in group_label:
        return "유소년 U12"
    if "중등" in txt or "중" in group_label:
        return "유소년 U15"
    return "유소년 U12"


def _extract_sido(league_title: str) -> str:
    for s, full in [
        ("서울", "서울특별시"), ("경기", "경기도"), ("인천", "인천광역시"),
        ("부산", "부산광역시"), ("대구", "대구광역시"), ("대전", "대전광역시"),
        ("광주", "광주광역시"), ("울산", "울산광역시"), ("세종", "세종특별자치시"),
        ("강원", "강원도"), ("충북", "충청북도"), ("충남", "충청남도"),
        ("전북", "전라북도"), ("전남", "전라남도"), ("경북", "경상북도"),
        ("경남", "경상남도"), ("제주", "제주특별자치도"),
    ]:
        if s in league_title:
            return full
    return "전국"


def fetch_one_ileague(champs_id: str, title: str, year: str) -> list[dict]:
    """kba-il.kr 단일 리그의 모든 그룹(U8~U15) 선수 공식 기록을 수집."""
    out = []
    try:
        hr = http_get(f"https://www.kba-il.kr/league/league_record.php?champs_id={champs_id}", timeout=12).decode("utf-8", "ignore")
    except Exception:
        return out

    # 그룹 옵션 추출 (예: ('058504', 'U15'))
    group_opts = re.findall(r'<option[^>]*value="(\d{4,})"[^>]*>([^<]+)</option>', hr)
    if not group_opts:
        group_opts = [("", "U12")]

    sido = _extract_sido(title)
    for gcode, glabel in group_opts:
        cat = _norm_youth_cat(glabel, title)
        for pg in range(1, 6):
            qs = urllib.parse.urlencode({
                "gubun": "player_ranking_list",
                "champs_id": champs_id,
                "group": gcode,
                "match_mode": "LL",
                "page": pg,
                "sort": "Goals",
                "asc": "DESC",
            })
            try:
                j = json.loads(http_get(f"https://www.kba-il.kr/league/ajax.league_record.php?{qs}", timeout=12).decode("utf-8", "ignore"))
            except Exception:
                break
            html = j.get("list_info") or ""
            if not html or len(html) < 40:
                break
            # 각 행(tr)에서 이름(등번호), 팀명, 경기수, 득점, 어시, 리바, 스틸, 블록 추출
            trs = re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S)
            if not trs:
                break
            for tr in trs:
                tds = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", td)).strip() for td in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
                if len(tds) < 7:
                    continue
                # tds[1] 예: "구민환 (4) 신현중학교" 또는 "김서후 (4) 우아한스포츠 송파 U15"
                m = re.match(r"([가-힣A-Za-z0-9]{2,10})\s*\((\d+)\)\s*(.+)", tds[1])
                if not m:
                    continue
                pname, jno, tname = m.group(1).strip(), str(int(m.group(2))), m.group(3).strip()
                try:
                    gp = int(re.sub(r"\D", "", tds[2]) or 0)
                    pts = int(re.sub(r"\D", "", tds[3]) or 0)
                    ast = int(re.sub(r"\D", "", tds[4]) or 0)
                    reb = int(re.sub(r"\D", "", tds[5]) or 0)
                    stl = int(re.sub(r"\D", "", tds[6]) or 0)
                    blk = int(re.sub(r"\D", "", tds[7]) or 0) if len(tds) > 7 else 0
                except Exception:
                    continue
                if gp <= 0 and pts <= 0:
                    continue
                out.append({
                    "league_name": title,
                    "year": year,
                    "category": cat,
                    "sido": sido,
                    "team_name": tname,
                    "player_name": pname,
                    "jersey_no": jno,
                    "games": max(1, gp),
                    "pts": pts,
                    "ast": ast,
                    "reb": reb,
                    "stl": stl,
                    "blk": blk,
                })
            if not j.get("next_page"):
                break
    return out


def import_kba_ileague_youth(conn: sqlite3.Connection, max_pages: int = 35):
    """kba-il.kr 2024~2026 전국 유소년 i-리그 공식 기록 일괄 수집."""
    leagues = []
    seen = set()
    for pg in range(1, max_pages + 1):
        try:
            h = http_get(f"https://www.kba-il.kr/league/league_main.php?league_div=&league_name=&page={pg}", timeout=12).decode("utf-8", "ignore")
        except Exception:
            break
        dds = re.findall(r"<dd[^>]*>(.*?)</dd>", h, re.S)
        if not dds:
            break
        added_pg = 0
        for dd in dds:
            m_id = re.search(r'champs_id=(\d+)["\'][^>]*>([^<]+)</a>', dd)
            if not m_id:
                continue
            cid, title = m_id.group(1), m_id.group(2).strip()
            m_yr = re.search(r"(202[4-6])", dd)
            yr = m_yr.group(1) if m_yr else "2026"
            if yr not in ("2026", "2025", "2024"):
                continue
            if cid not in seen:
                seen.add(cid)
                leagues.append((cid, title, yr))
                added_pg += 1
        if added_pg == 0 and pg > 10:
            break

    print(f"[Part 2: KBA i-리그 유소년] 2024~2026 총 {len(leagues)}개 유소년 리그 발견, 기록 수집 시작...", flush=True)
    all_records = []
    with ThreadPoolExecutor(max_workers=12) as ex:
        futs = [ex.submit(fetch_one_ileague, cid, title, yr) for cid, title, yr in leagues]
        for idx, fut in enumerate(as_completed(futs), 1):
            recs = fut.result()
            if recs:
                all_records.extend(recs)
            if idx % 30 == 0 or idx == len(leagues):
                print(f"  i-리그 진행 {idx}/{len(leagues)} | 누적 유소년 선수 기록: {len(all_records):,}건", flush=True)

    # DB 반영: official_records + teams + players + 요약 이벤트(리그별 공식 집계 경기 1건으로 등록해 순위/검색/레이더에 즉시 반영)
    cur = conn.cursor()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    inserted_off = 0
    inserted_players = 0

    # 리그별 대표 기록지 경기 1건 생성 (중복 방지)
    league_game_id: dict[tuple[str, str], int] = {}
    for r in all_records:
        # 1) official_records 테이블 등록
        exists_off = cur.execute(
            "SELECT id FROM official_records WHERE league_name=? AND team_name=? AND player_name=?",
            (r["league_name"], r["team_name"], r["player_name"]),
        ).fetchone()
        if not exists_off:
            cur.execute(
                """INSERT INTO official_records (source, league_name, stage, category, team_name, jersey_no, player_name, games, pts, reb, ast, stl, blk, note, source_url)
                   VALUES ('KBA i-리그 공식', ?, '리그', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'KBA i-리그 자동수집', 'https://www.kba-il.kr')""",
                (r["league_name"], r["category"], r["team_name"], r["jersey_no"], r["player_name"], r["games"], r["pts"], r["reb"], r["ast"], r["stl"], r["blk"]),
            )
            inserted_off += 1

        # 2) teams & players 등록
        cur.execute(
            "INSERT OR IGNORE INTO teams (team_name, category, region_sido, region_sigungu) VALUES (?, ?, ?, '미지정')",
            (r["team_name"], r["category"], r["sido"]),
        )
        cur.execute(
            "INSERT OR IGNORE INTO players (team_name, jersey_no, real_name, is_name_public) VALUES (?, ?, ?, 1)",
            (r["team_name"], r["jersey_no"], r["player_name"]),
        )
        prow = cur.execute(
            "SELECT id, COALESCE(real_name,'') FROM players WHERE team_name=? AND jersey_no=?",
            (r["team_name"], r["jersey_no"]),
        ).fetchone()
        pid = prow[0]
        if not prow[1] or prow[1] == "미등록":
            cur.execute("UPDATE players SET real_name=?, is_name_public=1 WHERE id=?", (r["player_name"], pid))
            inserted_players += 1

        # 3) 해당 선수가 아직 events가 0건이면 i-리그 공식 기록을 요약 경기 이벤트로 반영해 전국 순위/검색/레이더에 바로 노출!
        ev_cnt = cur.execute("SELECT COUNT(*) FROM events WHERE player_id=?", (pid,)).fetchone()[0]
        if ev_cnt == 0 and r["pts"] > 0:
            lg_key = (r["league_name"], r["category"])
            if lg_key not in league_game_id:
                existing_g = cur.execute(
                    "SELECT id FROM games WHERE tournament=? AND team_a=? AND category=?",
                    (r["league_name"], f"{r['league_name']} 공식기록", r["category"]),
                ).fetchone()
                if existing_g:
                    league_game_id[lg_key] = existing_g[0]
                else:
                    cur.execute(
                        """INSERT INTO games (tournament, game_date, category, team_a, team_b, youtube_url, youtube_id,
                           created_at, host_region, scoresheet_memo)
                           VALUES (?, ?, ?, ?, 'KBA i-리그 공식집계', '', '', ?, ?, 'KBA i-리그(kba-il.kr) 공식 유소년 개인 기록 자동 수집')""",
                        (r["league_name"], f"{r['year']}-10-01", r["category"], f"{r['league_name']} 공식기록", now, r["sido"]),
                    )
                    league_game_id[lg_key] = cur.lastrowid
            gid = league_game_id[lg_key]
            # 경기당 평균 득점/스탯 기준으로 대표 1경기 이벤트 생성 (합산 왜곡 방지)
            avg_pts = max(1, round(r["pts"] / max(1, r["games"])))
            fg2 = avg_pts // 2
            ft = avg_pts % 2
            ev_rows = [(gid, pid, "2점", 2, 0, f"KBA i-리그 공식 ({r['games']}경기 총 {r['pts']}점)", "KBA i-리그 공식") for _ in range(fg2)]
            if ft:
                ev_rows.append((gid, pid, "자유투", 1, 0, f"KBA i-리그 공식 ({r['games']}경기 총 {r['pts']}점)", "KBA i-리그 공식"))
            for _ in range(round(r["reb"] / max(1, r["games"]))):
                ev_rows.append((gid, pid, "리바운드", 0, 0, "KBA i-리그 공식", "KBA i-리그 공식"))
            for _ in range(round(r["ast"] / max(1, r["games"]))):
                ev_rows.append((gid, pid, "어시스트", 0, 0, "KBA i-리그 공식", "KBA i-리그 공식"))
            for _ in range(round(r["stl"] / max(1, r["games"]))):
                ev_rows.append((gid, pid, "스틸", 0, 0, "KBA i-리그 공식", "KBA i-리그 공식"))
            for _ in range(round(r["blk"] / max(1, r["games"]))):
                ev_rows.append((gid, pid, "블록", 0, 0, "KBA i-리그 공식", "KBA i-리그 공식"))
            if ev_rows:
                cur.executemany(
                    "INSERT INTO events (game_id, player_id, event_type, points, timestamp_sec, memo, source) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    ev_rows,
                )

    conn.commit()
    print(f"[Part 2 완료] KBA i-리그 공식 기록 +{inserted_off:,}건, 유소년 선수 실명 반영 완료!", flush=True)


def main():
    t0 = time.time()
    conn = sqlite3.connect(DB_PATH)
    import_kba_ileague_youth(conn, max_pages=80)
    conn.execute("VACUUM")
    tot_g = conn.execute("SELECT COUNT(*) FROM games").fetchone()[0]
    tot_p = conn.execute("SELECT COUNT(*) FROM players WHERE jersey_no NOT IN ('미상','벤치','팀')").fetchone()[0]
    tot_o = conn.execute("SELECT COUNT(*) FROM official_records").fetchone()[0]
    tot_e = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    by_cat = conn.execute("SELECT category, COUNT(*) FROM games GROUP BY category ORDER BY COUNT(*) DESC").fetchall()
    conn.close()
    print(f"\n=== 전체 통합 수집 완료 ({time.time()-t0:.1f}초, API 비용 0원) ===", flush=True)
    print(f"DB 규모: {tot_g:,}경기 · 선수 {tot_p:,}명 · 공식기록 {tot_o:,}건 · 이벤트 {tot_e:,}건", flush=True)
    print("종별 경기 현황:", by_cat, flush=True)


if __name__ == "__main__":
    main()
