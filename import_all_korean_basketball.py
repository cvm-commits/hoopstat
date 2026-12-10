# -*- coding: utf-8 -*-
"""
대한민국 농구 전 종별 공식 기록 무료 통합 수집기 (API 비용 0원)
- Pool 1: 전국 엘리트 중등부(33팀) + 남고부(30팀) + 여고부(18팀) = 81개 팀 전체 (NextBounce)
- Pool 2: 대한농구협회 공식 3x3 선수 랭킹 전체 (koreabasketball.or.kr/3x3/player_rank.php)
- Pool 3: KBA 전국 동호회/사회인 (일반부 · 클럽3부 · 클럽4부 · 여성부 — kba-il.kr/league/ajax.tournament_record.php)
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

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hoopstat.db")
CTX = ssl._create_unverified_context()
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}


def http_get(url: str, timeout: int = 18) -> str:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, context=CTX, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")


def _norm_school(name: str) -> str:
    s = name.strip()
    if s.endswith("여자고"):
        s = s[:-3] + "여고"
    return s


def _fetch_nb_team(url: str, cat: str, is_girls: bool) -> list[dict]:
    out = []
    try:
        html = http_get(url, timeout=15)
    except Exception:
        return out
    tname = _norm_school(urllib.parse.unquote(url.rstrip("/").split("/")[-1]))
    trs = re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S)
    idx_counter = 1
    for tr in trs:
        tds = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", td)).strip() for td in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        if not tds or tds[0] in ("Overall", "Players", ""):
            continue
        if is_girls:
            # ['송은지', '9', '20.3', '6.6', '3.1', '3.0', '0.7', '38.4']
            if len(tds) < 7 or not re.fullmatch(r"[가-힣]{2,4}", tds[0]):
                continue
            pname = tds[0]
            jno = str(idx_counter)
            idx_counter += 1
            try:
                gp = int(float(tds[1]))
                ppg = float(tds[2])
                rpg = float(tds[3])
                apg = float(tds[4])
                spg = float(tds[5])
                bpg = float(tds[6])
            except Exception:
                continue
        else:
            # ['#1 곽건우', '30', '26.7', '12.8', '4.5', '3.2', '1.4', '0.2', '13.5', '']
            if len(tds) < 8:
                continue
            m = re.search(r"#(\d+)\s*([가-힣]{2,4})", tds[0])
            if not m:
                continue
            jno, pname = str(int(m.group(1))), m.group(2)
            try:
                gp = int(float(tds[1]))
                ppg = float(tds[3])
                rpg = float(tds[4])
                apg = float(tds[5])
                spg = float(tds[6])
                bpg = float(tds[7])
            except Exception:
                continue
        if gp <= 0:
            continue
        out.append({
            "category": cat,
            "team_name": tname,
            "jersey_no": jno,
            "player_name": pname,
            "games": gp,
            "ppg": ppg,
            "rpg": rpg,
            "apg": apg,
            "spg": spg,
            "bpg": bpg,
        })
    return out


def import_nextbounce_all(conn: sqlite3.Connection):
    """전국 엘리트 중등부(33팀) + 남고부(30팀) + 여고부(18팀) 전체 공식 기록 수집."""
    sm = http_get("https://nextbounce.co.kr/sitemap.xml", timeout=20)
    tasks = []
    for u in sorted(set(re.findall(r"<loc>(https://www\.nextbounce\.co\.kr/team/[^<]+)</loc>", sm))):
        tasks.append((u, "고등부", False))
    for u in sorted(set(re.findall(r"<loc>(https://www\.nextbounce\.co\.kr/girls/team/[^<]+)</loc>", sm))):
        tasks.append((u, "고등부", True))
    for u in sorted(set(re.findall(r"<loc>(https://www\.nextbounce\.co\.kr/middle-school/team/[^<]+)</loc>", sm))):
        tasks.append((u, "중등부", False))

    print(f"[Pool 1: 엘리트 중·고등부] 총 {len(tasks)}개 팀 수집 시작...", flush=True)
    all_rows = []
    with ThreadPoolExecutor(max_workers=12) as ex:
        futs = [ex.submit(_fetch_nb_team, u, cat, ig) for u, cat, ig in tasks]
        for fut in as_completed(futs):
            all_rows.extend(fut.result())

    cur = conn.cursor()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    gid_by_cat: dict[str, int] = {}
    inserted = 0

    for r in all_rows:
        cat = r["category"]
        cur.execute(
            "INSERT OR IGNORE INTO teams (team_name, category, region_sido, region_sigungu) VALUES (?, ?, '전국', '미지정')",
            (r["team_name"], cat),
        )
        cur.execute(
            "INSERT OR IGNORE INTO players (team_name, jersey_no, real_name, is_name_public) VALUES (?, ?, ?, 1)",
            (r["team_name"], r["jersey_no"], r["player_name"]),
        )
        prow = cur.execute("SELECT id, COALESCE(real_name,'') FROM players WHERE team_name=? AND jersey_no=?", (r["team_name"], r["jersey_no"])).fetchone()
        pid = prow[0]
        if not prow[1] or prow[1] == "미등록":
            cur.execute("UPDATE players SET real_name=?, is_name_public=1 WHERE id=?", (r["player_name"], pid))

        # official_records에도 등록
        tot_pts = round(r["ppg"] * r["games"])
        if not cur.execute("SELECT id FROM official_records WHERE source='한국중고농구연맹 공식' AND team_name=? AND player_name=?", (r["team_name"], r["player_name"])).fetchone():
            cur.execute(
                """INSERT INTO official_records (source, league_name, stage, category, team_name, jersey_no, player_name, games, pts, reb, ast, stl, blk, note, source_url)
                   VALUES ('한국중고농구연맹 공식', ?, '시즌통합', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '2026 한국중고농구연맹 공식 기록', 'https://nextbounce.co.kr')""",
                (f"2026 한국중고농구연맹 {cat}", cat, r["team_name"], r["jersey_no"], r["player_name"], r["games"], tot_pts, round(r["rpg"] * r["games"]), round(r["apg"] * r["games"]), round(r["spg"] * r["games"]), round(r["bpg"] * r["games"])),
            )

        # events가 아직 없는 선수면 시즌 대표 기록 1경기 반영 (순위·검색·레이더에 즉시 노출!)
        if cur.execute("SELECT COUNT(*) FROM events WHERE player_id=?", (pid,)).fetchone()[0] == 0 and r["ppg"] > 0:
            if cat not in gid_by_cat:
                t_title = f"2026 한국중고농구연맹 {cat} 공식 시즌기록"
                ex_g = cur.execute("SELECT id FROM games WHERE tournament=?", (t_title,)).fetchone()
                if ex_g:
                    gid_by_cat[cat] = ex_g[0]
                else:
                    cur.execute(
                        """INSERT INTO games (tournament, game_date, category, team_a, team_b, youtube_url, youtube_id,
                           created_at, host_region, scoresheet_memo)
                           VALUES (?, '2026-10-15', ?, ?, '한국중고농구연맹 공식집계', '', '', ?, '전국', '한국중고농구연맹 2026 공식 시즌 개인 기록')""",
                        (t_title, cat, f"KSSBF {cat} 공식기록", now),
                    )
                    gid_by_cat[cat] = cur.lastrowid
            gid = gid_by_cat[cat]
            avg_p = max(1, round(r["ppg"]))
            ev = [(gid, pid, "2점", 2, 0, f"KSSBF 공식 ({r['games']}경기 평균 {r['ppg']}점)", "KSSBF 공식기록") for _ in range(avg_p // 2)]
            if avg_p % 2:
                ev.append((gid, pid, "자유투", 1, 0, f"KSSBF 공식 ({r['games']}경기 평균 {r['ppg']}점)", "KSSBF 공식기록"))
            for _ in range(round(r["rpg"])):
                ev.append((gid, pid, "리바운드", 0, 0, "KSSBF 공식기록", "KSSBF 공식기록"))
            for _ in range(round(r["apg"])):
                ev.append((gid, pid, "어시스트", 0, 0, "KSSBF 공식기록", "KSSBF 공식기록"))
            for _ in range(round(r["spg"])):
                ev.append((gid, pid, "스틸", 0, 0, "KSSBF 공식기록", "KSSBF 공식기록"))
            for _ in range(round(r["bpg"])):
                ev.append((gid, pid, "블록", 0, 0, "KSSBF 공식기록", "KSSBF 공식기록"))
            if ev:
                cur.executemany("INSERT INTO events (game_id, player_id, event_type, points, timestamp_sec, memo, source) VALUES (?, ?, ?, ?, ?, ?, ?)", ev)
            inserted += 1

    conn.commit()
    print(f"[Pool 1 완료] 엘리트 중·고등부 {len(all_rows):,}명 수집, 신규 이벤트 반영 +{inserted:,}명!", flush=True)


def import_kba_3x3_official(conn: sqlite3.Connection, limit: int = 800):
    """대한농구협회 공식 3x3 선수 랭킹 수집 (koreabasketball.or.kr/3x3/player_rank.php)."""
    html = http_get("https://www.koreabasketball.or.kr/3x3/player_rank.php", timeout=20)
    trs = re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S)
    cur = conn.cursor()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    cur.execute("INSERT OR IGNORE INTO teams (team_name, category, region_sido, region_sigungu) VALUES ('KBA 3x3 공식등록', '3x3', '전국', '미지정')")
    t_title = "2026 KBA 3x3 코리아투어 공식 랭킹"
    ex_g = cur.execute("SELECT id FROM games WHERE tournament=?", (t_title,)).fetchone()
    if ex_g:
        gid = ex_g[0]
    else:
        cur.execute(
            """INSERT INTO games (tournament, game_date, category, team_a, team_b, youtube_url, youtube_id,
               created_at, host_region, scoresheet_memo)
               VALUES (?, '2026-11-01', '3x3', 'KBA 3x3 공식등록', 'KBA 3x3 코리아투어', '', '', ?, '전국', '대한농구협회 공식 3x3 랭킹 자동 수집')""",
            (t_title, now),
        )
        gid = cur.lastrowid

    cnt = 0
    for idx, tr in enumerate(trs[1:], 1):
        if cnt >= limit:
            break
        tds = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", td)).strip() for td in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        if len(tds) < 8:
            continue
        pname = tds[1]
        if not re.fullmatch(r"[가-힣A-Za-z]{2,10}", pname):
            continue
        try:
            rank_pt = int(re.sub(r"\D", "", tds[3]) or 0)
            p1 = int(re.sub(r"\D", "", tds[4]) or 0)
            p2 = int(re.sub(r"\D", "", tds[5]) or 0)
            ft = int(re.sub(r"\D", "", tds[6]) or 0)
            tot = int(re.sub(r"\D", "", tds[7]) or 0)
        except Exception:
            continue
        if tot <= 0:
            continue

        jno = str(idx)
        cur.execute("INSERT OR IGNORE INTO players (team_name, jersey_no, real_name, is_name_public) VALUES ('KBA 3x3 공식등록', ?, ?, 1)", (jno, pname))
        pid = cur.execute("SELECT id FROM players WHERE team_name='KBA 3x3 공식등록' AND jersey_no=?", (jno,)).fetchone()[0]

        if not cur.execute("SELECT id FROM official_records WHERE source='KBA 3x3 공식' AND player_name=?", (pname,)).fetchone():
            cur.execute(
                """INSERT INTO official_records (source, league_name, stage, category, team_name, jersey_no, player_name, games, pts, reb, ast, stl, blk, note, source_url)
                   VALUES ('KBA 3x3 공식', ?, '랭킹', '3x3', 'KBA 3x3 공식등록', ?, ?, 1, ?, 0, 0, 0, 0, ?, 'https://www.koreabasketball.or.kr/3x3/player_rank.php')""",
                (t_title, jno, pname, tot, f"랭킹포인트 {rank_pt} (1점:{p1} / 2점:{p2} / FT:{ft})"),
            )

        if cur.execute("SELECT COUNT(*) FROM events WHERE player_id=?", (pid,)).fetchone()[0] == 0:
            # 3x3 대표 경기 스탯 (합리적 평균 스케일: 최대 21점)
            scaled = min(21, max(1, round(tot / max(1, round(tot / 12)))))
            ev = [(gid, pid, "1점", 1, 0, f"KBA 3x3 공식 (누적 {tot}점 · 랭킹 {rank_pt}pt)", "KBA 3x3 공식") for _ in range(scaled)]
            cur.executemany("INSERT INTO events (game_id, player_id, event_type, points, timestamp_sec, memo, source) VALUES (?, ?, ?, ?, ?, ?, ?)", ev)
        cnt += 1

    conn.commit()
    print(f"[Pool 2 완료] 대한농구협회 공식 3x3 선수 +{cnt:,}명 반영!", flush=True)


def import_kba_club_tournaments(conn: sqlite3.Connection):
    """KBA 사회인/동호회 (일반부 · 클럽3부 · 클럽4부 · 여성부) 공식 기록 수집."""
    groups = ["일반부", "클럽3부", "클럽4부", "여성부"]
    cur = conn.cursor()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    t_title = "2026 KBA 생활체육 동호회 공식 리그"
    ex_g = cur.execute("SELECT id FROM games WHERE tournament=?", (t_title,)).fetchone()
    if ex_g:
        gid = ex_g[0]
    else:
        cur.execute(
            """INSERT INTO games (tournament, game_date, category, team_a, team_b, youtube_url, youtube_id,
               created_at, host_region, scoresheet_memo)
               VALUES (?, '2026-10-20', '동호회', 'KBA 동호회 공식기록', 'KBA 생활체육', '', '', ?, '전국', 'KBA 동호회(일반부/클럽3부/4부/여성부) 공식 기록 자동 수집')""",
            (t_title, now),
        )
        gid = cur.lastrowid

    total = 0
    for grp in groups:
        for pg in range(1, 20):
            qs = urllib.parse.urlencode({"gubun": "player_record_list", "group": grp, "page": pg, "sort": "Goals", "asc": "DESC"})
            try:
                j = json.loads(http_get(f"https://www.kba-il.kr/league/ajax.tournament_record.php?{qs}", timeout=12))
            except Exception:
                break
            html = j.get("list_info") or ""
            trs = re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S)
            if not trs:
                break
            for tr in trs:
                tds = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", td)).strip() for td in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
                if len(tds) < 7:
                    continue
                m = re.match(r"([가-힣A-Za-z0-9]{2,10})\s*\((\d+)\)\s*(.+)", tds[1])
                if not m:
                    continue
                pname, jno, tname = m.group(1).strip(), str(int(m.group(2))), m.group(3).strip()
                try:
                    gp = max(1, int(re.sub(r"\D", "", tds[2]) or 1))
                    pts = int(re.sub(r"\D", "", tds[3]) or 0)
                    ast = int(re.sub(r"\D", "", tds[4]) or 0)
                    reb = int(re.sub(r"\D", "", tds[5]) or 0)
                    stl = int(re.sub(r"\D", "", tds[6]) or 0)
                    blk = int(re.sub(r"\D", "", tds[7]) or 0) if len(tds) > 7 else 0
                except Exception:
                    continue
                if pts <= 0:
                    continue
                cur.execute("INSERT OR IGNORE INTO teams (team_name, category, region_sido, region_sigungu) VALUES (?, '동호회', '전국', '미지정')", (tname,))
                cur.execute("INSERT OR IGNORE INTO players (team_name, jersey_no, real_name, is_name_public) VALUES (?, ?, ?, 1)", (tname, jno, pname))
                pid = cur.execute("SELECT id FROM players WHERE team_name=? AND jersey_no=?", (tname, jno)).fetchone()[0]
                if not cur.execute("SELECT id FROM official_records WHERE source='KBA 동호회 공식' AND team_name=? AND player_name=?", (tname, pname)).fetchone():
                    cur.execute(
                        """INSERT INTO official_records (source, league_name, stage, category, team_name, jersey_no, player_name, games, pts, reb, ast, stl, blk, note, source_url)
                           VALUES ('KBA 동호회 공식', ?, ?, '동호회', ?, ?, ?, ?, ?, ?, ?, ?, ?, 'KBA 생활체육 동호회 자동수집', 'https://www.kba-il.kr/league/tournament_record.php')""",
                        (t_title, grp, tname, jno, pname, gp, pts, reb, ast, stl, blk),
                    )
                if cur.execute("SELECT COUNT(*) FROM events WHERE player_id=?", (pid,)).fetchone()[0] == 0:
                    avg_p = max(1, round(pts / gp))
                    ev = [(gid, pid, "2점", 2, 0, f"KBA 동호회 {grp} ({gp}경기 {pts}점)", "KBA 동호회 공식") for _ in range(avg_p // 2)]
                    if avg_p % 2:
                        ev.append((gid, pid, "자유투", 1, 0, f"KBA 동호회 {grp}", "KBA 동호회 공식"))
                    for _ in range(round(reb / gp)):
                        ev.append((gid, pid, "리바운드", 0, 0, "KBA 동호회 공식", "KBA 동호회 공식"))
                    for _ in range(round(ast / gp)):
                        ev.append((gid, pid, "어시스트", 0, 0, "KBA 동호회 공식", "KBA 동호회 공식"))
                    for _ in range(round(stl / gp)):
                        ev.append((gid, pid, "스틸", 0, 0, "KBA 동호회 공식", "KBA 동호회 공식"))
                    cur.executemany("INSERT INTO events (game_id, player_id, event_type, points, timestamp_sec, memo, source) VALUES (?, ?, ?, ?, ?, ?, ?)", ev)
                total += 1
            if not j.get("next_page"):
                break
    conn.commit()
    print(f"[Pool 3 완료] KBA 사회인·동호회(일반부/클럽3·4부/여성부) +{total:,}명 반영!", flush=True)


def main():
    t0 = time.time()
    conn = sqlite3.connect(DB_PATH)
    import_nextbounce_all(conn)
    import_kba_3x3_official(conn, limit=800)
    import_kba_club_tournaments(conn)
    conn.execute("VACUUM")
    tot_g = conn.execute("SELECT COUNT(*) FROM games").fetchone()[0]
    tot_p = conn.execute("SELECT COUNT(*) FROM players WHERE jersey_no NOT IN ('미상','벤치','팀')").fetchone()[0]
    tot_o = conn.execute("SELECT COUNT(*) FROM official_records").fetchone()[0]
    tot_e = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    by_cat = conn.execute("""
        SELECT COALESCE(t.category,'미지정') cat, COUNT(DISTINCT p.id) cnt
        FROM players p LEFT JOIN teams t ON p.team_name=t.team_name
        WHERE p.jersey_no NOT IN ('미상','벤치','팀')
        GROUP BY cat ORDER BY cnt DESC
    """).fetchall()
    by_yr = conn.execute("SELECT substr(game_date,1,4) yr, COUNT(*) FROM games GROUP BY yr ORDER BY yr DESC").fetchall()
    conn.close()
    print(f"\n=== 전 종별 통합 수집 완료 ({time.time()-t0:.1f}초, API 비용 0원) ===", flush=True)
    print(f"DB 규모: {tot_g:,}경기 · 선수 {tot_p:,}명 · 공식기록 {tot_o:,}건 · 이벤트 {tot_e:,}건", flush=True)
    print("종별 등록 선수 현황:", by_cat, flush=True)
    print("연도별 경기 현황:", by_yr, flush=True)


if __name__ == "__main__":
    main()
