# -*- coding: utf-8 -*-
"""
1) KBA i-리그(kba-il.kr) 189개 유소년 리그의 실제 개별 경기 일정·스코어(리그 + 토너먼트) 전량 수집
   - 기존 1경기짜리 임시 요약 경기('KBA i-리그 공식집계') 대신 실제 개별 경기를 games 테이블에 반영
2) 클럽 유소년 대회('하늘내린인제', '종별 농구대잔치', 'i-League 챔피언십' 등)의 초등부 오분류를 유소년 U12로 교정
3) '양주삼성' <-> '양주 삼성' 띄어쓰기 중복 병합
"""
import os
import re
import sqlite3
import ssl
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hoopstat.db")
CTX = ssl._create_unverified_context()
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}


def http_get(url: str, timeout: int = 15) -> str:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, context=CTX, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")


def _norm_youth_cat(title: str) -> str:
    t = title.upper()
    for u in ("U8", "U9", "U10", "U11", "U12", "U15"):
        if u in t or u.replace("U", "U-") in t:
            return f"유소년 {u}"
    if "U13" in t or "U14" in t or "U18" in t or "중등" in title:
        return "유소년 U15"
    return "유소년 U12"


def _extract_sido(title: str) -> str:
    for s, full in [
        ("서울", "서울특별시"), ("경기", "경기도"), ("인천", "인천광역시"),
        ("부산", "부산광역시"), ("대구", "대구광역시"), ("대전", "대전광역시"),
        ("광주", "광주광역시"), ("울산", "울산광역시"), ("세종", "세종특별자치시"),
        ("강원", "강원도"), ("충북", "충청북도"), ("충남", "충청남도"),
        ("전북", "전라북도"), ("전남", "전라남도"), ("경북", "경상북도"),
        ("경남", "경상남도"), ("제주", "제주특별자치도"),
    ]:
        if s in title:
            return full
    return "전국"


def _clean_team(name: str) -> str:
    s = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", name or "")).strip()
    if s == "양주삼성":
        return "양주 삼성"
    return s


def fetch_league_matches(cid: str, title: str) -> list[dict]:
    """단일 i-리그의 리그(LL) + 토너먼트(TT) 실제 개별 경기 전량 추출."""
    matches = []
    seen_mid = set()
    cat = _norm_youth_cat(title)
    sido = _extract_sido(title)

    for suffix in ("", "&mode=TT"):
        url = f"https://www.kba-il.kr/league/league_schedule.php?champs_id={cid}{suffix}"
        try:
            html = http_get(url, timeout=12)
        except Exception:
            continue
        # match_id 블록 단위로 파싱
        blocks = re.split(r'league_schedule_detail\.php\?champs_id=\d+&(?:amp;)?match_id=(\d+)', html)
        for i in range(1, len(blocks) - 1, 2):
            mid = blocks[i]
            if mid in seen_mid:
                continue
            chunk = blocks[i + 1][:2000]
            m_blk = re.search(
                r'class="left-team">(.*?)<div class="score">\s*(\d+)\s*:\s*(\d+)\s*</div>\s*<div class="right-team">(.*?)</div>\s*</div>',
                chunk,
                re.S,
            )
            m_d = re.search(r'(\d{4}-\d{2}-\d{2})', chunk)
            if not (m_blk and m_d):
                continue
            ta = _clean_team(m_blk.group(1))
            sa, sb = int(m_blk.group(2)), int(m_blk.group(3))
            tb = _clean_team(m_blk.group(4))
            if not ta or not tb or (sa == 0 and sb == 0):
                continue
            seen_mid.add(mid)
            matches.append({
                "match_id": mid,
                "tournament": title,
                "game_date": m_d.group(1),
                "category": cat,
                "host_region": sido,
                "team_a": ta,
                "team_b": tb,
                "score_a": sa,
                "score_b": sb,
            })
    return matches


def fix_elite_vs_youth_classification(conn: sqlite3.Connection):
    """클럽 유소년 대회가 초등부(엘리트)로 들어간 오분류 교정."""
    cur = conn.cursor()
    # 1) 대회명이 명확히 유소년/클럽 대회인 경우
    cur.execute(
        """UPDATE games SET category='유소년 U12'
           WHERE category='초등부' AND (
               tournament LIKE '%유소년%' OR tournament LIKE '%i-League%'
               OR tournament LIKE '%종별 농구대잔치%' OR tournament LIKE '%클럽%'
           )"""
    )
    cnt1 = cur.rowcount
    # 2) 양팀 모두 '초'로 끝나지 않는 클럽팀 경기가 초등부에 있으면 유소년 U12로 교정
    cur.execute(
        """UPDATE games SET category='유소년 U12'
           WHERE category='초등부'
             AND team_a NOT LIKE '%초' AND team_b NOT LIKE '%초'"""
    )
    cnt2 = cur.rowcount
    # teams 테이블도 클럽팀이 초등부로 돼 있으면 유소년 U12로 교정
    cur.execute(
        """UPDATE teams SET category='유소년 U12'
           WHERE category='초등부' AND team_name NOT LIKE '%초'"""
    )
    # 3) '양주삼성' -> '양주 삼성' 통일
    cur.execute("UPDATE games SET team_a='양주 삼성' WHERE team_a='양주삼성'")
    cur.execute("UPDATE games SET team_b='양주 삼성' WHERE team_b='양주삼성'")
    cur.execute("UPDATE official_records SET team_name='양주 삼성' WHERE team_name='양주삼성'")
    conn.commit()
    print(f"[분류 교정] 클럽 유소년 경기 {cnt1 + cnt2}건 초등부 -> 유소년 U12 교정 완료", flush=True)


def main():
    t0 = time.time()
    conn = sqlite3.connect(DB_PATH)
    fix_elite_vs_youth_classification(conn)

    # 1. kba-il.kr 2024~2026 전체 유소년 리그 목록 수집
    leagues = []
    seen = set()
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
            if not m:
                continue
            cid, title = m.group(1), m.group(2).strip()
            if cid not in seen:
                seen.add(cid)
                leagues.append((cid, title))
                added += 1
        if added == 0 and pg > 10:
            break

    print(f"[i-리그 실제 경기 수집] {len(leagues)}개 리그 개별 경기 추출 시작...", flush=True)
    all_matches = []
    with ThreadPoolExecutor(max_workers=12) as ex:
        futs = [ex.submit(fetch_league_matches, cid, title) for cid, title in leagues]
        for idx, fut in enumerate(as_completed(futs), 1):
            all_matches.extend(fut.result())
            if idx % 40 == 0 or idx == len(leagues):
                print(f"  진행 {idx}/{len(leagues)} | 추출된 실제 유소년 경기: {len(all_matches):,}경기", flush=True)

    # 2. DB 반영 (중복 날짜+양팀 스킵)
    cur = conn.cursor()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    inserted = 0
    for m in all_matches:
        ta, tb, gd = m["team_a"], m["team_b"], m["game_date"]
        ex = cur.execute(
            "SELECT id FROM games WHERE game_date=? AND ((team_a=? AND team_b=?) OR (team_a=? AND team_b=?))",
            (gd, ta, tb, tb, ta),
        ).fetchone()
        if ex:
            continue
        for tn in (ta, tb):
            cur.execute(
                "INSERT OR IGNORE INTO teams (team_name, category, region_sido, region_sigungu) VALUES (?, ?, ?, '미지정')",
                (tn, m["category"], m["host_region"]),
            )
        cur.execute(
            """INSERT INTO games (tournament, game_date, category, team_a, team_b, youtube_url, youtube_id,
               created_at, host_region, score_a_official, score_b_official, scoresheet_memo)
               VALUES (?, ?, ?, ?, ?, '', '', ?, ?, ?, ?, ?)""",
            (
                m["tournament"], gd, m["category"], ta, tb, now,
                m["host_region"], m["score_a"], m["score_b"],
                f"KBA i-리그 공식 경기 기록 (match_id={m['match_id']})",
            ),
        )
        inserted += 1

    conn.commit()
    conn.execute("VACUUM")
    tot_g = conn.execute("SELECT COUNT(*) FROM games").fetchone()[0]
    by_cat = conn.execute("SELECT category, COUNT(*) FROM games GROUP BY category ORDER BY COUNT(*) DESC").fetchall()
    yj = conn.execute("SELECT category, COUNT(*) FROM games WHERE team_a='양주 삼성' OR team_b='양주 삼성' GROUP BY category").fetchall()
    conn.close()
    print(f"\n=== 완료 ({time.time()-t0:.1f}초, API 비용 0원) ===", flush=True)
    print(f"신규 실제 유소년 개별 경기 +{inserted:,}경기 반영 -> 전체 {tot_g:,}경기", flush=True)
    print("종별 경기 현황:", by_cat, flush=True)
    print("양주 삼성 종별 경기 수:", yj, flush=True)


if __name__ == "__main__":
    main()
