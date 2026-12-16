# -*- coding: utf-8 -*-
"""
Meta Muse AI 수집본 (muse_2026_tournaments.csv, 430행) Cloud SQL 반영기
1) 날짜가 확인된 모든 2026년 지역·지자체·민간 유소년 대회를 schedules 테이블(홈 달력)에 안전 적재
2) '팀A vs 팀B' + 실제 스코어(예: 41-20, 34:31)가 모두 확인된 경기 행은 games 테이블에도 중복 체크 후 적재
"""
import csv
import io
import os
import re
import ssl
import urllib.request
from datetime import datetime
import psycopg2

PG_DSN = os.environ.get(
    "DATABASE_URL",
    "postgresql://postgres:HoopStat2026!PgSql@8.230.7.212:5432/postgres?sslmode=require",
)
CSV_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "muse_2026_tournaments.csv")
DEFAULT_MUSE_GDRIVE_ID = "1GkcJFOABz0l10AkNpHhjHI4W36lLSt38"


def _norm_team(name: str) -> str:
    return re.sub(r"[^가-힣a-zA-Z0-9]", "", (name or "").lower())


def _infer_cat(raw_cat: str, title: str) -> str:
    t = f"{raw_cat} {title}".upper()
    for u in ("U8", "U9", "U10", "U11", "U12", "U13", "U14", "U15"):
        if re.search(rf"\b{u}\b|{u.replace('U', 'U-')}", t):
            return f"유소년 {u}"
    if "초등" in t or "초5" in t or "초6" in t:
        return "초등부"
    if "중등" in t or "중학" in t:
        return "중등부"
    if "고등" in t or "U18" in t:
        return "고등부"
    if "3X3" in t or "3대3" in t:
        return "3x3"
    if "생활체육" in t or "동호회" in t or "일반부" in t:
        return "동호회"
    return "유소년 U12"


def _parse_dates(raw: str) -> tuple[str, str]:
    ds = re.findall(r"(2026)[.\-/](\d{1,2})[.\-/](\d{1,2})", raw or "")
    if not ds:
        return "", ""
    s = f"2026-{int(ds[0][1]):02d}-{int(ds[0][2]):02d}"
    e = f"2026-{int(ds[-1][1]):02d}-{int(ds[-1][2]):02d}"
    return s, e


def _parse_matchup(raw_vs: str) -> tuple[str, str]:
    m = re.match(r"^\s*(.+?)\s+(?:vs\.?|VS\.?|Vs\.?)\s+(.+?)\s*$", raw_vs or "")
    if not m:
        return "", ""
    ta = re.sub(r"\s+", " ", m.group(1)).strip()[:40]
    tb = re.sub(r"\s+", " ", m.group(2)).strip()[:40]
    if len(ta) < 2 or len(tb) < 2 or _norm_team(ta) == _norm_team(tb):
        return "", ""
    if any(k in ta or k in tb for k in ("미상", "미확인", "미정", "다수", "전체")):
        return "", ""
    return ta, tb


def _parse_score(raw_score: str) -> tuple[int, int] | None:
    m = re.search(r"(\d{1,3})\s*[-:]\s*(\d{1,3})", raw_score or "")
    if not m:
        return None
    sa, sb = int(m.group(1)), int(m.group(2))
    if (sa == 0 and sb == 0) or sa > 180 or sb > 180:
        return None
    return sa, sb


def import_rows_to_pg(rows: list[dict]) -> dict:
    conn = psycopg2.connect(PG_DSN)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    today = datetime.now().strftime("%Y-%m-%d")

    with conn.cursor() as cur:
        cur.execute("SELECT game_date, team_a, team_b FROM games WHERE game_date LIKE '2026-%'")
        existing_games = set()
        for gd, ta, tb in cur.fetchall():
            gd10 = str(gd or "")[:10]
            a, b = _norm_team(ta), _norm_team(tb)
            if gd10 and a and b:
                existing_games.add((gd10, a, b))
                existing_games.add((gd10, b, a))

        sched_added = 0
        games_added = 0
        notices_added = 0
        seen_sched = set()

        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS tournament_notices (
                id SERIAL PRIMARY KEY,
                title TEXT NOT NULL,
                organizer TEXT DEFAULT '',
                region TEXT DEFAULT '전국',
                category TEXT DEFAULT '유소년 전체',
                event_date TEXT DEFAULT '',
                deadline_date TEXT DEFAULT '',
                fee_info TEXT DEFAULT '',
                apply_url TEXT DEFAULT '',
                allow_direct_apply INTEGER DEFAULT 1,
                description TEXT DEFAULT '',
                source TEXT DEFAULT '직접등록',
                user_id INTEGER DEFAULT NULL,
                status TEXT DEFAULT '모집중',
                created_at TEXT NOT NULL
            )
            """
        )
        cur.execute("SELECT title, event_date FROM tournament_notices")
        existing_notices = {(r[0], r[1]) for r in cur.fetchall()}

        for r in rows:
            tourn = (r.get("대회명") or "").strip()[:115]
            if not tourn:
                continue
            sdate, edate = _parse_dates(r.get("날짜") or "")
            if not sdate:
                continue
            region = (r.get("지역") or "전국").strip()[:75]
            cat = _infer_cat(r.get("종별") or "", tourn)
            ta, tb = _parse_matchup(r.get("팀A vs 팀B") or "")
            raw_info = (r.get("점수(또는 우승/준우승)") or "").strip()
            score = _parse_score(raw_info)
            link = (r.get("출처링크") or "").strip()[:200]
            status = "예정" if (edate or sdate) >= today else "종료"

            # 0) 모집 공고 또는 다가오는 예정 대회 -> tournament_notices 자동 중개 등록
            is_recruit = any(k in raw_info for k in ("모집", "접수", "신청", "예정")) or (edate or sdate) >= today
            if is_recruit:
                ev_range = f"{sdate}~{edate}" if edate and edate != sdate else sdate
                if (tourn, ev_range) not in existing_notices:
                    dl_m = re.search(r"(202[6-7]-\d{2}-\d{2})", raw_info)
                    deadline = dl_m.group(1) if dl_m else ""
                    n_status = "모집중" if any(k in raw_info for k in ("모집", "접수", "신청")) else "예정"
                    cur.execute(
                        """INSERT INTO tournament_notices (
                               title, organizer, region, category, event_date, deadline_date,
                               fee_info, apply_url, allow_direct_apply, description, source, status, created_at
                           ) VALUES (%s, %s, %s, %s, %s, %s, '', %s, 1, %s, 'Meta Muse 수집', %s, %s)""",
                        (tourn, region[:40], region, cat, ev_range, deadline, link, raw_info[:400], n_status, now),
                    )
                    existing_notices.add((tourn, ev_range))
                    notices_added += 1

            s_key = ("MetaMuse", tourn, sdate, ta, tb)
            if s_key not in seen_sched:
                seen_sched.add(s_key)
                cur.execute(
                    """INSERT INTO schedules (
                           source, tournament, category, start_date, end_date, game_date,
                           team_a, team_b, venue, youtube_url, status, confidence, updated_at
                       ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, '', %s, 'SNS·공지', %s)
                       ON CONFLICT (source, tournament, game_date, team_a, team_b) DO NOTHING""",
                    ("MetaMuse", tourn, cat, sdate, edate or sdate, sdate, ta, tb, region, status, now),
                )
                if cur.rowcount > 0:
                    sched_added += 1

            if ta and tb and score:
                sa, sb = score
                gdate = edate or sdate
                gkey = (gdate, _norm_team(ta), _norm_team(tb))
                if gkey not in existing_games:
                    for tn in (ta, tb):
                        cur.execute(
                            "INSERT INTO teams (team_name, category, region_sido, region_sigungu) VALUES (%s, %s, %s, '미지정') ON CONFLICT (team_name) DO NOTHING",
                            (tn, cat, region[:20]),
                        )
                    memo = f"Meta Muse SNS·공지 수집 | {(r.get('점수(또는 우승/준우승)') or '')[:80]} | {link}"
                    cur.execute(
                        """INSERT INTO games (tournament, game_date, category, team_a, team_b, youtube_url, youtube_id,
                           created_at, host_region, score_a_official, score_b_official, scoresheet_memo, analysis_status)
                           VALUES (%s, %s, %s, %s, %s, '', '', %s, %s, %s, %s, %s, '완료')""",
                        (tourn[:100], gdate, cat, ta, tb, now, region[:40], sa, sb, memo[:240]),
                    )
                    existing_games.add(gkey)
                    existing_games.add((gdate, _norm_team(tb), _norm_team(ta)))
                    games_added += 1

    conn.commit()
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM schedules")
        tot_s = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM games")
        tot_g = cur.fetchone()[0]
    conn.close()
    return {
        "ok": True,
        "rows_read": len(rows),
        "schedules_added": sched_added,
        "games_added": games_added,
        "total_schedules": tot_s,
        "total_games": tot_g,
    }


def sync_from_gdrive(file_id: str = DEFAULT_MUSE_GDRIVE_ID) -> dict:
    """Google Drive 누적 마스터 CSV(HoopStat_Muse_Weekly.csv)를 받아 Cloud SQL에 증분 반영."""
    url = f"https://drive.google.com/uc?export=download&id={file_id}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    raw = urllib.request.urlopen(req, context=ssl._create_unverified_context(), timeout=20).read()
    text = raw.decode("utf-8-sig", errors="ignore")
    if "<html" in text[:400].lower() or "대회명" not in text[:300]:
        return {
            "ok": False,
            "error": "Google Drive 파일이 비공개 상태입니다. HoopStat_Muse_Weekly.csv 공유 설정을 '링크가 있는 모든 사용자(뷰어)'로 변경해 주세요.",
        }
    rows = list(csv.DictReader(io.StringIO(text)))
    return import_rows_to_pg(rows)


def main():
    with open(CSV_PATH, "r", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    print(f"[Muse CSV] 총 {len(rows)}행 로드", flush=True)
    res = import_rows_to_pg(rows)
    print(f"=== Meta Muse 2026 반영 완료: schedules +{res['schedules_added']}건 (총 {res['total_schedules']:,}) | games +{res['games_added']}경기 (총 {res['total_games']:,}) ===", flush=True)


if __name__ == "__main__":
    main()
