# -*- coding: utf-8 -*-
"""
KBA 공식 기록지(PDF) + NextBounce 공식 로스터 자동 동기화 스크립트
- 대한농구협회(koreabasketball.or.kr) 2025~2026 엘리트 대회 공식 경기기록지 PDF에서
  팀별 등번호 -> 실명 매핑을 자동 추출하여 hoopstat.db에 반영합니다.
- NextBounce(nextbounce.co.kr) 중고농구 공식 로스터도 함께 보조 매칭합니다.
"""
import json
import os
import re
import sqlite3
import ssl
import urllib.parse
import urllib.request
from collections import defaultdict
import pymupdf

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hoopstat.db")
CTX = ssl._create_unverified_context()
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer": "https://www.koreabasketball.or.kr/",
}

# DB 팀명 <-> KBA 공식 기록지 표기 별칭 매핑
TEAM_ALIASES = {
    "용산고": ["용산고", "용산고등학교", "용산고교"],
    "경복고": ["경복고", "경복고등학교", "경복고교"],
    "청주여고": ["청주여고", "청주여자고", "청주여자고등학교"],
    "마산여고": ["마산여고", "마산여자고", "마산여자고등학교"],
    "수원여고": ["수원여고", "수원여자고", "수원여자고등학교"],
    "효성여고": ["효성여고", "효성여자고", "효성여자고등학교"],
    "화봉여고": ["화봉여고", "화봉고", "화봉고등학교", "울산화봉고"],
    "순천고": ["순천고", "순천고등학교"],
    "관양고": ["관양고", "관양고등학교"],
    "서울삼광초": ["서울삼광초", "삼광초", "서울삼광초등학교", "삼광초등학교"],
    "서울삼선초": ["서울삼선초", "삼선초", "서울삼선초등학교", "삼선초등학교"],
    "온양동신초": ["온양동신초", "동신초", "온양동신초등학교", "동신초등학교"],
    "성남수정초": ["성남수정초", "수정초", "성남수정초등학교", "수정초등학교"],
    "인천송림초": ["인천송림초", "송림초", "인천송림초등학교", "송림초등학교"],
    "김해동광초": ["김해동광초", "동광초", "김해동광초등학교", "동광초등학교"],
    "대구율금초": ["대구율금초", "율금초", "대구율금초등학교", "율금초등학교"],
    "사직초": ["사직초", "부산사직초", "사직초등학교", "부산사직초등학교"],
    "국원초": ["국원초", "충주국원초", "국원초등학교", "충주국원초등학교"],
    "상영초": ["상영초", "상주상영초", "상영초등학교", "상주상영초등학교"],
    "중앙초": ["중앙초", "중앙초등학교", "청주중앙초", "대구중앙초", "인천중앙초", "전주중앙초"],
    "연암초": ["연암초", "울산연암초", "연암초등학교", "울산연암초등학교"],
    "선일초": ["선일초", "서울선일초", "선일초등학교", "서울선일초등학교"],
    "방림A": ["광주방림클럽", "방림클럽", "방림초", "광주방림초", "방림A"],
    "노일중": ["노일중", "노일중학교"],
    "번동중": ["번동중", "번동중학교"],
}


def http_get(url: str, timeout: int = 18) -> bytes:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, context=CTX, timeout=timeout) as r:
        return r.read()


def norm_team(name: str) -> str:
    s = re.sub(r"\s+", "", name or "")
    for suf in ("초등학교", "중학교", "고등학교", "고교"):
        if s.endswith(suf):
            s = s[:-len(suf)] + suf[0]
    return s


def match_db_team(kba_team: str, target_teams: list[str]) -> str | None:
    kn = norm_team(kba_team)
    for db_t in target_teams:
        aliases = TEAM_ALIASES.get(db_t, [db_t])
        for a in aliases:
            an = norm_team(a)
            if kn == an or (len(an) >= 3 and (an in kn or kn in an)):
                return db_t
    return None


def parse_kba_boxscore_pdf(pdf_bytes: bytes) -> dict[str, dict[str, str]]:
    """
    KBA 공식 한경기종합기록 PDF에서 팀별 {등번호: 선수명} 딕셔너리를 추출합니다.
    """
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    full_text = "\n".join(page.get_text() for page in doc)
    lines = [ln.strip() for ln in full_text.splitlines() if ln.strip()]

    # FOULS / BS / REB 다음에 팀명이 나오고, 그 뒤 POINTS / TOT 다음부터 선수명 + (* )등번호 반복
    rosters: dict[str, dict[str, str]] = {}
    current_team = None
    i = 0
    while i < len(lines):
        ln = lines[i]
        # 팀 블록 시작 감지: REB 바로 다음 줄이 팀명 (FT가 바로 안 나오면 팀명)
        if ln == "REB" and i + 1 < len(lines):
            cand = lines[i + 1]
            if cand not in ("FT", "3 P", "2 P", "POINTS", "TOTAL") and re.search(r"[가-힣]{2,}", cand):
                current_team = cand
                rosters.setdefault(current_team, {})
                i += 2
                continue
        if current_team:
            # 감독/코치/TOTAL 만나면 선수 목록 종료
            if ln in ("감독", "TOTAL", "Time Outs"):
                current_team = None
                i += 1
                continue
            # 한글 이름(2~4글자) 바로 다음 줄이 "* 11" 또는 "11" 형태
            if re.fullmatch(r"[가-힣]{2,4}", ln) and ln not in ("심판", "기록", "계시", "감독", "코치", "합계"):
                if i + 1 < len(lines):
                    nxt = lines[i + 1]
                    m = re.fullmatch(r"\*?\s*(\d{1,2})", nxt)
                    if m:
                        jersey = str(int(m.group(1)))
                        rosters[current_team][jersey] = ln
                        i += 2
                        continue
        i += 1
    return rosters


def clean_hygiene(conn: sqlite3.Connection):
    """중복 팀명 병합 및 엘리트 오분류 교정."""
    cur = conn.cursor()
    # 1. '성남 수정초' -> '성남수정초' 병합
    if cur.execute("SELECT COUNT(*) FROM players WHERE team_name='성남 수정초'").fetchone()[0] > 0:
        cur.execute("UPDATE games SET team_a='성남수정초' WHERE team_a='성남 수정초'")
        cur.execute("UPDATE games SET team_b='성남수정초' WHERE team_b='성남 수정초'")
        # 기존 선수가 겹치면 이벤트 이관 후 삭제, 아니면 팀명 변경
        for pid, jno in cur.execute("SELECT id, jersey_no FROM players WHERE team_name='성남 수정초'").fetchall():
            existing = cur.execute(
                "SELECT id FROM players WHERE team_name='성남수정초' AND jersey_no=?", (jno,)
            ).fetchone()
            if existing:
                cur.execute("UPDATE events SET player_id=? WHERE player_id=?", (existing[0], pid))
                cur.execute("DELETE FROM players WHERE id=?", (pid,))
            else:
                cur.execute("UPDATE players SET team_name='성남수정초' WHERE id=?", (pid,))
        cur.execute("DELETE FROM teams WHERE team_name='성남 수정초'")
        print("[HYGIENE] '성남 수정초' -> '성남수정초' 병합 완료")

    # 2. 대학 동호회 오분류 교정 (경희대 ZONE, 한국외대 피버스 -> 동호회)
    for t in ("경희대 ZONE", "한국외대 피버스"):
        cur.execute("UPDATE teams SET category='동호회' WHERE team_name=?", (t,))
        cur.execute("UPDATE games SET category='동호회' WHERE team_a=? OR team_b=?", (t, t))
    conn.commit()


def fetch_nextbounce_rosters(target_teams: list[str]) -> dict[str, dict[str, str]]:
    """NextBounce 남녀 고등부 공식 로스터 추출."""
    result: dict[str, dict[str, str]] = {}
    nb_boys = {"용산고": "용산고", "경복고": "경복고"}
    for db_t, slug in nb_boys.items():
        if db_t not in target_teams:
            continue
        url = "https://www.nextbounce.co.kr/team/" + urllib.parse.quote(slug)
        try:
            html = http_get(url).decode("utf-8", "ignore")
            pairs = re.findall(r'title="([가-힣]{2,4})\s+#(\d{1,2})"', html)
            if pairs:
                result[db_t] = {str(int(num)): name for name, num in pairs}
                print(f"[NextBounce 남고] {db_t}: {len(result[db_t])}명 추출")
        except Exception as e:
            print(f"[NextBounce 남고] {db_t} 실패: {e}")

    nb_girls = {
        "청주여고": "청주여자고",
        "마산여고": "마산여자고",
        "수원여고": "수원여자고",
        "효성여고": "효성여자고",
        "화봉여고": "화봉고",
    }
    for db_t, slug in nb_girls.items():
        if db_t not in target_teams:
            continue
        url = "https://www.nextbounce.co.kr/girls/team/" + urllib.parse.quote(slug)
        try:
            html = http_get(url).decode("utf-8", "ignore")
            links = list(dict.fromkeys(re.findall(r'href="(/girls/player/[^"]+)"', html)))
            jmap = {}
            for lk in links[:20]:
                try:
                    phtml = http_get("https://www.nextbounce.co.kr" + lk).decode("utf-8", "ignore")
                    m = re.search(r'#(\d{1,2})"\s+aria-label="([가-힣]{2,4})\s+등번호', phtml)
                    if not m:
                        m2 = re.search(r'aria-label="([가-힣]{2,4})\s+등번호\s+(\d{1,2})"', phtml)
                        if m2:
                            jmap[str(int(m2.group(2)))] = m2.group(1)
                    else:
                        jmap[str(int(m.group(1)))] = m.group(2)
                except Exception:
                    continue
            if jmap:
                result[db_t] = jmap
                print(f"[NextBounce 여고] {db_t}: {len(jmap)}명 추출")
        except Exception as e:
            print(f"[NextBounce 여고] {db_t} 실패: {e}")
    return result


def fetch_kba_rosters(target_teams: list[str]) -> dict[str, dict[str, str]]:
    """KBA 2026~2025 엘리트 대회 공식 경기기록지 PDF에서 팀별 로스터 추출."""
    rosters: dict[str, dict[str, str]] = defaultdict(dict)
    matched_pdf_count: dict[str, int] = defaultdict(int)

    # 1. 2026, 2025 국내대회 game_idx 수집 (초·중·고·대 전체 포함)
    game_idxs = []
    for yr in (2026, 2025):
        for pg in (1, 2, 3):
            u = f"https://www.koreabasketball.or.kr/game/dom_schedule.php?sch_game_year={yr}&page_current={pg}"
            try:
                h = http_get(u).decode("utf-8", "ignore")
            except Exception:
                break
            found = re.findall(r"dom_schedule_view\.php\?idx=(\d+)", h)
            new_ones = [x for x in dict.fromkeys(found) if x not in game_idxs]
            if not new_ones:
                break
            game_idxs.extend(new_ones)

    print(f"[KBA] 총 {len(game_idxs)}개 국내대회 발견, 부별 기록지 탐색 시작...")

    # 2. 각 대회의 부별(초·중·고 남녀) 경기 목록에서 타겟 팀 PDF 2건씩 파싱
    for gidx in game_idxs:
        remaining = [t for t in target_teams if matched_pdf_count[t] < 2]
        if not remaining:
            break

        for div_code in ("", "01", "02", "05", "06"):
            remaining = [t for t in target_teams if matched_pdf_count[t] < 2]
            if not remaining:
                break
            div_qs = f"&sch_div={div_code}" if div_code else ""
            try:
                h_rec = http_get(
                    f"https://www.koreabasketball.or.kr/game/dom_schedule_record_list.php?game_idx={gidx}{div_qs}&page_current=1"
                ).decode("utf-8", "ignore")
            except Exception:
                continue

            rows = re.findall(
                r'txt_team1["\']>([^<]+)</span>.*?txt_team2["\']>([^<]+)</span>.*?data-idx="(\d+)"',
                h_rec,
                re.S,
            )
            if not rows:
                continue

            for t1, t2, rec_idx in rows:
                m1 = match_db_team(t1.strip(), remaining)
                m2 = match_db_team(t2.strip(), remaining)
                if not m1 and not m2:
                    continue
                need = (m1 and matched_pdf_count[m1] < 2) or (m2 and matched_pdf_count[m2] < 2)
                if not need:
                    continue

                try:
                    meta = json.loads(
                        http_get(f"https://www.koreabasketball.or.kr/game/dom_file_list.php?idx={rec_idx}").decode(
                            "utf-8", "ignore"
                        )
                    )
                except Exception:
                    continue

                server_file = meta.get("attach4_file_server_nm") or ""
                if not server_file:
                    continue

                qs = urllib.parse.urlencode(
                    {"path": "game", "attach_path": meta.get("attach4_path") or "", "server_file": server_file, "filename": "box.pdf"}
                )
                try:
                    pdf_bytes = http_get(f"https://www.koreabasketball.or.kr/function/download.php?{qs}")
                    if pdf_bytes[:4] != b"%PDF":
                        continue
                    parsed = parse_kba_boxscore_pdf(pdf_bytes)
                except Exception:
                    continue

                for kba_t, jmap in parsed.items():
                    if not jmap:
                        continue
                    db_t = match_db_team(kba_t, target_teams)
                    if db_t:
                        before = len(rosters[db_t])
                        rosters[db_t].update(jmap)
                        matched_pdf_count[db_t] += 1
                        print(f"  [KBA PDF idx={rec_idx}] {kba_t} -> {db_t}: +{len(rosters[db_t]) - before}명 (총 {len(rosters[db_t])}명)")

    return dict(rosters)


def apply_rosters_to_db(conn: sqlite3.Connection, rosters: dict[str, dict[str, str]]) -> int:
    cur = conn.cursor()
    updated = 0
    for db_team, jmap in rosters.items():
        rows = cur.execute(
            "SELECT id, jersey_no, COALESCE(real_name,'') FROM players WHERE team_name=?",
            (db_team,),
        ).fetchall()
        for pid, jno, cur_name in rows:
            jno_norm = str(int(jno)) if jno.isdigit() else jno
            if jno_norm in jmap and (not cur_name or cur_name == "미등록"):
                cur.execute(
                    "UPDATE players SET real_name=?, is_name_public=1 WHERE id=?",
                    (jmap[jno_norm], pid),
                )
                updated += 1
    conn.commit()
    return updated


def main():
    conn = sqlite3.connect(DB_PATH)
    clean_hygiene(conn)

    cur = conn.cursor()
    target_teams = [
        r[0]
        for r in cur.execute(
            """
            SELECT DISTINCT p.team_name
            FROM players p
            JOIN teams t ON p.team_name = t.team_name
            WHERE t.category IN ('초등부', '중등부', '고등부', '대학부')
              AND p.jersey_no NOT IN ('미상', '벤치', '팀')
              AND (COALESCE(p.real_name, '') = '' OR p.real_name = '미등록')
            """
        ).fetchall()
    ]
    print(f"미등록 선수가 있는 엘리트 팀 ({len(target_teams)}개): {target_teams}")

    combined: dict[str, dict[str, str]] = defaultdict(dict)
    # 1. NextBounce
    for t, jm in fetch_nextbounce_rosters(target_teams).items():
        combined[t].update(jm)
    # 2. KBA 공식 기록지 PDF
    for t, jm in fetch_kba_rosters(target_teams).items():
        for k, v in jm.items():
            combined[t].setdefault(k, v)

    updated = apply_rosters_to_db(conn, combined)
    print(f"\n=== 완료: 총 {updated}명 엘리트 선수 실명 자동 매칭 반영 ===")

    # 최종 현황 출력
    print("\n--- 엘리트 팀별 매칭 결과 ---")
    for r in cur.execute(
        """
        SELECT t.category, p.team_name, COUNT(*) total,
               SUM(CASE WHEN COALESCE(p.real_name,'')!='' AND p.real_name!='미등록' THEN 1 ELSE 0 END) named
        FROM players p
        JOIN teams t ON p.team_name = t.team_name
        WHERE t.category IN ('초등부','중등부','고등부','대학부')
          AND p.jersey_no NOT IN ('미상','벤치','팀')
        GROUP BY t.category, p.team_name
        ORDER BY t.category, p.team_name
        """
    ).fetchall():
        print(f"  [{r[0]}] {r[1]}: {r[3]}/{r[2]}명 실명 매칭")
    conn.close()


if __name__ == "__main__":
    main()
