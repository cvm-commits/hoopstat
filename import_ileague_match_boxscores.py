# -*- coding: utf-8 -*-
"""
KBA i-리그(kba-il.kr) 개별 경기(match_id) 선수별 공식 박스스코어 무료 일괄 수집기 (API 비용 0원)
- games 테이블에 이미 등록된 4,104개 i-리그 개별 경기 중 events=0인 경기를 대상으로
  league_schedule_detail.php?champs_id=...&match_id=... 에서 양팀 선수별
  득점·2점·3점·자유투·리바운드·어시스트·스틸·블록·파울·턴오버를 전량 추출해 events에 반영합니다.
"""
import os
import re
import sqlite3
import ssl
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hoopstat.db")
CTX = ssl._create_unverified_context()
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}


def http_get(url: str, timeout: int = 12) -> str:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, context=CTX, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")


def _to_int(s: str) -> int:
    m = re.search(r"\d+", s or "")
    return int(m.group(0)) if m else 0


def build_title_to_champs_map() -> dict[str, str]:
    mapping = {}
    for pg in range(1, 70):
        try:
            h = http_get(f"https://www.kba-il.kr/league/league_main.php?league_div=&league_name=&page={pg}", timeout=12)
        except Exception:
            break
        dds = re.findall(r"<dd[^>]*>(.*?)</dd>", h, re.S)
        if not dds:
            break
        added = 0
        for dd in dds:
            m = re.search(r'champs_id=(\d+)["\'][^>]*>([^<]+)</a>', dd)
            if m and m.group(2).strip() not in mapping:
                mapping[m.group(2).strip()] = m.group(1)
                added += 1
        if added == 0 and pg > 10:
            break
    return mapping


def parse_match_boxscore(gid: int, cid: str, mid: str, ta: str, tb: str) -> tuple[int, list[dict], list[dict]] | None:
    try:
        html = http_get(f"https://www.kba-il.kr/league/league_schedule_detail.php?champs_id={cid}&match_id={mid}", timeout=12)
    except Exception:
        return None

    # HTML 주석 제거하지 않고 턴오버 div까지 포함되도록 주석 마커만 제거
    clean_html = html.replace("<!--", "").replace("-->", "")
    # 두 개의 <dl> 선수 기록표 추출 ('자유투율' 헤더를 포함한 <dl>)
    dls = [dl for dl in re.findall(r"<dl[^>]*>(.*?)</dl>", clean_html, re.S) if "자유투율" in dl]
    if not dls:
        return None

    def parse_dl(dl_html: str) -> list[dict]:
        rows = []
        for dd in re.findall(r'<dd[^>]*class="flex align-center"[^>]*>(.*?)</dd>', dl_html, re.S):
            cols = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", c)).strip() for c in re.findall(r'<div[^>]*class="col-1[^"]*"[^>]*>(.*?)</div>', dd, re.S)]
            if len(cols) < 11:
                continue
            m_p = re.match(r"([가-힣A-Za-z0-9]{2,10})\(([^)]*)\)", cols[0])
            if not m_p:
                continue
            pname = m_p.group(1).strip()
            raw_jno = re.sub(r"\D", "", m_p.group(2))
            jno = str(int(raw_jno)) if raw_jno else "0"
            pts = _to_int(cols[1])
            ast = _to_int(cols[2])
            reb = _to_int(cols[3])
            stl = _to_int(cols[4])
            blk = _to_int(cols[5])
            fg2 = _to_int(cols[6])
            fg3 = _to_int(cols[7])
            ft = _to_int(cols[8])
            pf = _to_int(cols[10])
            tov = _to_int(cols[11]) if len(cols) > 11 else 0
            if (pts + ast + reb + stl + blk + fg2 + fg3 + ft + pf + tov) == 0:
                continue
            rows.append({
                "name": pname, "jersey_no": jno,
                "pts": pts, "ast": ast, "reb": reb, "stl": stl, "blk": blk,
                "fg2": fg2, "fg3": fg3, "ft": ft, "pf": pf, "tov": tov,
            })
        return rows

    pa = parse_dl(dls[0]) if len(dls) >= 1 else []
    pb = parse_dl(dls[1]) if len(dls) >= 2 else []
    if not pa and not pb:
        return None
    return (gid, pa, pb)


def main():
    t0 = time.time()
    title_to_cid = build_title_to_champs_map()
    print(f"[i-리그 박스스코어] 리그 매핑 {len(title_to_cid)}개 확보", flush=True)

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    targets = []
    for gid, tour, ta, tb, memo in cur.execute("""
        SELECT g.id, g.tournament, g.team_a, g.team_b, COALESCE(g.scoresheet_memo,'')
        FROM games g
        WHERE g.scoresheet_memo LIKE '%match_id=%'
          AND NOT EXISTS (SELECT 1 FROM events e WHERE e.game_id = g.id)
    """).fetchall():
        m = re.search(r"match_id=(\d+)", memo)
        cid = title_to_cid.get(tour.strip())
        if m and cid:
            targets.append((gid, cid, m.group(1), ta, tb))

    print(f"[i-리그 박스스코어] 수집 대상 {len(targets):,}경기 (20 워커 병렬 시작)...", flush=True)
    done_games = 0
    total_ev = 0

    with ThreadPoolExecutor(max_workers=20) as ex:
        futs = {ex.submit(parse_match_boxscore, gid, cid, mid, ta, tb): (gid, ta, tb) for gid, cid, mid, ta, tb in targets}
        for idx, fut in enumerate(as_completed(futs), 1):
            gid, ta, tb = futs[fut]
            res = fut.result()
            if res:
                _, pa, pb = res
                ev_batch = []
                for tname, plist in ((ta, pa), (tb, pb)):
                    for p in plist:
                        cur.execute(
                            "INSERT OR IGNORE INTO players (team_name, jersey_no, real_name, is_name_public) VALUES (?, ?, ?, 1)",
                            (tname, p["jersey_no"], p["name"]),
                        )
                        row = cur.execute("SELECT id, COALESCE(real_name,'') FROM players WHERE team_name=? AND jersey_no=?", (tname, p["jersey_no"])).fetchone()
                        pid = row[0]
                        if not row[1] or row[1] == "미등록":
                            cur.execute("UPDATE players SET real_name=?, is_name_public=1 WHERE id=?", (p["name"], pid))
                        for _ in range(p["fg2"]):
                            ev_batch.append((gid, pid, "2점", 2, 0, "KBA i-리그 공식 기록지", "KBA i-리그 공식"))
                        for _ in range(p["fg3"]):
                            ev_batch.append((gid, pid, "3점", 3, 0, "KBA i-리그 공식 기록지", "KBA i-리그 공식"))
                        for _ in range(p["ft"]):
                            ev_batch.append((gid, pid, "자유투", 1, 0, "KBA i-리그 공식 기록지", "KBA i-리그 공식"))
                        for _ in range(p["reb"]):
                            ev_batch.append((gid, pid, "리바운드", 0, 0, "KBA i-리그 공식 기록지", "KBA i-리그 공식"))
                        for _ in range(p["ast"]):
                            ev_batch.append((gid, pid, "어시스트", 0, 0, "KBA i-리그 공식 기록지", "KBA i-리그 공식"))
                        for _ in range(p["stl"]):
                            ev_batch.append((gid, pid, "스틸", 0, 0, "KBA i-리그 공식 기록지", "KBA i-리그 공식"))
                        for _ in range(p["blk"]):
                            ev_batch.append((gid, pid, "블록", 0, 0, "KBA i-리그 공식 기록지", "KBA i-리그 공식"))
                        for _ in range(p["pf"]):
                            ev_batch.append((gid, pid, "파울", 0, 0, "KBA i-리그 공식 기록지", "KBA i-리그 공식"))
                        for _ in range(p["tov"]):
                            ev_batch.append((gid, pid, "턴오버", 0, 0, "KBA i-리그 공식 기록지", "KBA i-리그 공식"))
                if ev_batch:
                    cur.executemany(
                        "INSERT INTO events (game_id, player_id, event_type, points, timestamp_sec, memo, source) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        ev_batch,
                    )
                    done_games += 1
                    total_ev += len(ev_batch)
            if idx % 250 == 0 or idx == len(targets):
                conn.commit()
                print(f"  진행 {idx:,}/{len(targets):,} | 박스스코어 확보: {done_games:,}경기 | 신규 이벤트: {total_ev:,}건 | {time.time()-t0:.1f}초", flush=True)

    conn.commit()
    conn.execute("VACUUM")
    tot_e = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    conn.close()
    print(f"\n=== i-리그 개별 박스스코어 수집 완료 ({time.time()-t0:.1f}초, API 비용 0원) ===", flush=True)
    print(f"신규 박스스코어 {done_games:,}경기 (+{total_ev:,}건) -> 총 이벤트 {tot_e:,}건", flush=True)


if __name__ == "__main__":
    main()
