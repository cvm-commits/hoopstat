# -*- coding: utf-8 -*-
"""
HoopStat 종료 경기 공식 스탯 자동 증분 수집기 (세션·PC 독립 클라우드 매일 자동 실행용)
- 대상:
  1) KBA i-리그(kba-il.kr) 최신 완료 경기 및 개별 경기 선수 박스스코어
  2) KBL 유스 공식 API(youth-api.kbl.or.kr) 클럽대회 · 드림컵 · Y리그 최신 완료 경기
  3) 기존 games 중 아직 events=0인 최근 i-리그 경기 박스스코어 보강
- 핵심 안전장치:
  * 이미 AI 영상 분석(timestamp_sec > 0)이 완료된 경기는 절대 덮어쓰지 않고 100% 보호!
  * 신규 경기·스탯이 추가된 경우에만 사전 집계 캐시 갱신
"""
from datetime import datetime, timedelta
import json
import os
import re
import ssl
import urllib.request

import db

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"
CTX = ssl._create_unverified_context()
KBL_API = "https://youth-api.kbl.or.kr/web/youth"
KBL_HEADERS = {
    "User-Agent": UA,
    "Origin": "https://youth.kbl.or.kr",
    "Referer": "https://youth.kbl.or.kr/",
    "Channel": "WEB",
    "TeamCode": "YH",
    "lang": "ko",
    "X-Requested-With": "XMLHttpRequest",
}


def _http_get(url: str, headers: dict | None = None, timeout: int = 12) -> str:
    req = urllib.request.Request(url, headers=headers or {"User-Agent": UA})
    with urllib.request.urlopen(req, context=CTX, timeout=timeout) as r:
        raw = r.read()
    text = raw.decode("utf-8", errors="ignore")
    if "리그" not in text and "대회" not in text and "<html" in text.lower():
        try:
            text = raw.decode("euc-kr", errors="ignore")
        except Exception:
            pass
    return text


def _norm_team(name: str) -> str:
    return re.sub(r"[^가-힣a-zA-Z0-9]", "", (name or "").lower())


def _to_int(s: str) -> int:
    m = re.search(r"\d+", str(s or ""))
    return int(m.group(0)) if m else 0


def _infer_ileague_cat(title: str) -> str:
    t = (title or "").upper()
    if "U10" in t or "U9" in t or "초3" in t or "초4" in t:
        return "유소년 U10"
    if "U15" in t or "중등" in t:
        return "유소년 U15"
    if "U18" in t or "고등" in t:
        return "고등부"
    if "디비전" in t and not any(k in t for k in ("U10", "U12", "U15", "유소년", "I1", "I2", "I3")):
        return "동호회"
    return "유소년 U12"


def _load_existing_game_keys(conn) -> tuple[set, set]:
    """기존 DB의 경기 키(날짜+정규화양팀)와 영상분석 완료 game_id 집합을 로드한다."""
    rows = conn.execute("SELECT id, game_date, team_a, team_b FROM games").fetchall()
    keys = set()
    for r in rows:
        gd = str(r["game_date"] or "")[:10]
        a, b = _norm_team(r["team_a"]), _norm_team(r["team_b"])
        if gd and a and b:
            keys.add((gd, a, b))
            keys.add((gd, b, a))
    vid_rows = conn.execute(
        "SELECT DISTINCT game_id FROM events WHERE timestamp_sec IS NOT NULL AND timestamp_sec > 0"
    ).fetchall()
    vid_ids = {int(r["game_id"]) for r in vid_rows if r["game_id"] is not None}
    return keys, vid_ids


def _get_or_create_player(conn, team_name: str, category: str, jersey_no: str, name: str) -> int:
    jno = str(jersey_no or "미상").strip()[:10]
    nm = str(name or "").strip()[:30]
    row = conn.execute(
        "SELECT id, COALESCE(real_name, '') AS rn FROM players WHERE team_name = ? AND jersey_no = ? LIMIT 1",
        (team_name, jno),
    ).fetchone()
    if row:
        pid = int(row["id"])
        if nm and (not row["rn"] or row["rn"] == "미등록"):
            conn.execute("UPDATE players SET real_name = ?, is_name_public = 1 WHERE id = ?", (nm, pid))
        return pid
    cur = conn.execute(
        "INSERT INTO players (team_name, jersey_no, real_name, is_name_public) VALUES (?, ?, ?, 1)",
        (team_name, jno, nm or "미등록"),
    )
    return int(cur.lastrowid)


def _insert_boxscore_events(conn, game_id: int, team_name: str, category: str, players_stats: list[dict]) -> int:
    """선수별 집계 스탯을 events 테이블(timestamp_sec=0, 기록지 기반)에 안전 적재한다."""
    added = 0
    for ps in players_stats:
        pid = _get_or_create_player(conn, team_name, category, ps.get("jersey", "미상"), ps.get("name", ""))
        def _add_ev(ev_type: str, pts: int, cnt: int):
            nonlocal added
            for _ in range(max(0, min(cnt, 40))):
                conn.execute(
                    """
                    INSERT INTO events (game_id, player_id, event_type, points, timestamp_sec, memo, source)
                    VALUES (?, ?, ?, ?, 0, '자동공식기록수집', '자동공식기록수집')
                    """,
                    (game_id, pid, ev_type, pts),
                )
                added += 1

        _add_ev("2점", 2, ps.get("m2", 0))
        _add_ev("2점실패", 0, max(0, ps.get("a2", 0) - ps.get("m2", 0)))
        _add_ev("3점", 3, ps.get("m3", 0))
        _add_ev("3점실패", 0, max(0, ps.get("a3", 0) - ps.get("m3", 0)))
        _add_ev("자유투", 1, ps.get("mft", 0))
        _add_ev("자유투실패", 0, max(0, ps.get("aft", 0) - ps.get("mft", 0)))
        _add_ev("리바운드", 0, ps.get("reb", 0))
        _add_ev("어시스트", 0, ps.get("ast", 0))
        _add_ev("스틸", 0, ps.get("stl", 0))
        _add_ev("블록", 0, ps.get("blk", 0))
        _add_ev("파울", 0, ps.get("pf", 0))
        _add_ev("턴오버", 0, ps.get("tov", 0))
    return added


def _parse_ileague_detail_boxscore(champs_id: str, match_id: str) -> tuple[list[dict], list[dict]]:
    """kba-il.kr 개별 경기 상세 페이지에서 양팀 선수 박스스코어를 파싱한다."""
    url = f"https://www.kba-il.kr/league/league_schedule_detail.php?champs_id={champs_id}&match_id={match_id}"
    try:
        html = _http_get(url, timeout=10)
    except Exception:
        return [], []
    tables = re.findall(r"<table[^>]*>(.*?)</table>", html, re.S | re.I)
    team_tables = []
    for tbl in tables:
        if "득점" in tbl and ("리바운드" in tbl or "2점" in tbl or "번호" in tbl):
            rows = []
            for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", tbl, re.S | re.I):
                tds = [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S | re.I)]
                if len(tds) < 6 or not re.search(r"[가-힣]", " ".join(tds[:3])):
                    continue
                if any(k in tds[0] for k in ("합계", "총계", "TOTAL")):
                    continue
                jno = _to_int(tds[0]) if re.match(r"^\d+$", tds[0]) else 0
                name = tds[1] if jno else tds[0]
                if not re.search(r"[가-힣]{2,4}", name):
                    continue
                pts = _to_int(tds[2]) if len(tds) > 2 else 0
                m2 = _to_int(tds[3]) if len(tds) > 3 else 0
                m3 = _to_int(tds[4]) if len(tds) > 4 else 0
                mft = _to_int(tds[5]) if len(tds) > 5 else 0
                reb = _to_int(tds[6]) if len(tds) > 6 else 0
                ast = _to_int(tds[7]) if len(tds) > 7 else 0
                stl = _to_int(tds[8]) if len(tds) > 8 else 0
                blk = _to_int(tds[9]) if len(tds) > 9 else 0
                pf = _to_int(tds[10]) if len(tds) > 10 else 0
                tov = _to_int(tds[11]) if len(tds) > 11 else 0
                # 세부 슛이 비어 있고 득점만 있으면 2점/자유투로 최소 복원
                if pts > 0 and (m2 * 2 + m3 * 3 + mft) == 0:
                    m2 = pts // 2
                    mft = pts % 2
                rows.append({
                    "jersey": str(jno) if jno else "미상",
                    "name": name[:12],
                    "m2": m2, "a2": m2, "m3": m3, "a3": m3, "mft": mft, "aft": mft,
                    "reb": reb, "ast": ast, "stl": stl, "blk": blk, "pf": pf, "tov": tov,
                })
            if rows:
                team_tables.append(rows)
    if len(team_tables) >= 2:
        return team_tables[0], team_tables[1]
    return [], []


def sync_ileague_recent(conn, existing_keys: set, max_pages: int = 2, max_new_games: int = 30) -> dict:
    """kba-il.kr 최신 1~2페이지 대회의 완료 경기와 박스스코어를 증분 수집한다."""
    added_games = 0
    added_events = 0
    checked_leagues = 0
    today = datetime.now().strftime("%Y-%m-%d")
    cutoff = (datetime.now() - timedelta(days=45)).strftime("%Y-%m-%d")

    for pg in range(1, max_pages + 1):
        try:
            html = _http_get(f"https://www.kba-il.kr/league/league_main.php?league_div=&league_name=&page={pg}", timeout=10)
        except Exception:
            break
        leagues = re.findall(r'champs_id=(\d+)["\'][^>]*>([^<]+)</a>', html)
        for champs_id, title in leagues[:12]:
            if added_games >= max_new_games:
                break
            title = re.sub(r"\s+", " ", title).strip()
            cat = _infer_ileague_cat(title)
            checked_leagues += 1
            try:
                sch_html = _http_get(f"https://www.kba-il.kr/league/league_schedule.php?champs_id={champs_id}", timeout=10)
            except Exception:
                continue
            for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", sch_html, re.S | re.I):
                if added_games >= max_new_games:
                    break
                mm = re.search(r"match_id=(\d+)", tr)
                dm = re.search(r"(202[5-8])[.\-/](\d{1,2})[.\-/](\d{1,2})", tr)
                if not dm:
                    continue
                gd = f"{dm.group(1)}-{int(dm.group(2)):02d}-{int(dm.group(3)):02d}"
                if gd < cutoff or gd > today:
                    continue
                tds = [re.sub(r"<[^>]+>", " ", c).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S | re.I)]
                tds = [re.sub(r"\s+", " ", c) for c in tds if c.strip()]
                sm = re.search(r"(\d{1,3})\s*[:\-]\s*(\d{1,3})", " ".join(tds))
                if not sm:
                    continue
                sa, sb = int(sm.group(1)), int(sm.group(2))
                if sa == 0 and sb == 0:
                    continue
                # 양팀명 추출
                team_cands = [c for c in tds if re.search(r"[가-힣a-zA-Z]", c) and not re.match(r"^\d{4}[.\-/]", c) and not re.match(r"^\d+\s*[:\-]\s*\d+$", c) and len(c) <= 28]
                if len(team_cands) < 2:
                    continue
                ta, tb = team_cands[-2], team_cands[-1]
                key = (gd, _norm_team(ta), _norm_team(tb))
                if key in existing_keys:
                    continue
                now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                for tn in (ta, tb):
                    conn.execute(
                        "INSERT INTO teams (team_name, category, region_sido, region_sigungu) VALUES (?, ?, '전국', '미지정') ON CONFLICT DO NOTHING",
                        (tn, cat),
                    )
                cur = conn.execute(
                    """
                    INSERT INTO games (tournament, game_date, category, team_a, team_b, score_a_official, score_b_official, analysis_status, created_at, host_region)
                    VALUES (?, ?, ?, ?, ?, ?, ?, '완료', ?, '전국')
                    """,
                    (title[:100], gd, cat, ta[:40], tb[:40], sa, sb, now_s),
                )
                gid = int(cur.lastrowid)
                existing_keys.add(key)
                existing_keys.add((gd, _norm_team(tb), _norm_team(ta)))
                added_games += 1
                if mm:
                    pa, pb = _parse_ileague_detail_boxscore(champs_id, mm.group(1))
                    added_events += _insert_boxscore_events(conn, gid, ta[:40], cat, pa)
                    added_events += _insert_boxscore_events(conn, gid, tb[:40], cat, pb)
            conn.commit()
    return {"checked_leagues": checked_leagues, "added_games": added_games, "added_events": added_events}


def sync_kbl_youth_recent(conn, existing_keys: set, max_new_games: int = 30) -> dict:
    """youth-api.kbl.or.kr 공식 API에서 올해 완료된 유스 대회 경기를 증분 수집한다."""
    added_games = 0
    cur_yr = datetime.now().year
    today = datetime.now().strftime("%Y-%m-%d")
    cutoff = (datetime.now() - timedelta(days=45)).strftime("%Y-%m-%d")

    for kind, label in (("1", "클럽대회"), ("5", "드림컵"), ("6", "Y리그")):
        try:
            raw = _http_get(f"{KBL_API}/seasons?seasonKind={kind}", headers=KBL_HEADERS, timeout=10)
            seasons = json.loads(raw)
            if not isinstance(seasons, list):
                seasons = seasons.get("data") or seasons.get("list") or []
        except Exception:
            continue
        for s in seasons[:2]:
            if not isinstance(s, dict):
                continue
            yr = int(str(s.get("year") or "0")[:4] or 0)
            if yr < cur_yr:
                continue
            sid = s.get("seasonId") or s.get("id") or s.get("seasonSeq")
            sname = str(s.get("seasonName") or s.get("seasonNm") or f"{yr} KBL 유스 {label}").strip()
            if not sid:
                continue
            try:
                g_raw = _http_get(f"{KBL_API}/games?seasonId={sid}", headers=KBL_HEADERS, timeout=10)
                g_list = json.loads(g_raw)
                if not isinstance(g_list, list):
                    g_list = g_list.get("data") or g_list.get("list") or []
            except Exception:
                continue
            for g in g_list:
                if added_games >= max_new_games or not isinstance(g, dict):
                    break
                gd = str(g.get("gameDate") or g.get("gameDt") or "").replace(".", "-").strip()[:10]
                if not re.match(r"^\d{4}-\d{2}-\d{2}$", gd) or gd < cutoff or gd > today:
                    continue
                sa = _to_int(g.get("homeScore") or g.get("scoreA") or 0)
                sb = _to_int(g.get("awayScore") or g.get("scoreB") or 0)
                if sa == 0 and sb == 0:
                    continue
                ta = str(g.get("homeTeamName") or g.get("teamA") or "").strip()
                tb = str(g.get("awayTeamName") or g.get("teamB") or "").strip()
                if not ta or not tb:
                    continue
                key = (gd, _norm_team(ta), _norm_team(tb))
                if key in existing_keys:
                    continue
                cat = _infer_ileague_cat(f"{sname} {g.get('divisionName') or g.get('ageGroup') or ''}")
                now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                for tn in (ta, tb):
                    conn.execute(
                        "INSERT INTO teams (team_name, category, region_sido, region_sigungu) VALUES (?, ?, '전국', '미지정') ON CONFLICT DO NOTHING",
                        (tn, cat),
                    )
                conn.execute(
                    """
                    INSERT INTO games (tournament, game_date, category, team_a, team_b, score_a_official, score_b_official, analysis_status, created_at, host_region)
                    VALUES (?, ?, ?, ?, ?, ?, ?, '완료', ?, '전국')
                    """,
                    (sname[:100], gd, cat, ta[:40], tb[:40], sa, sb, now_s),
                )
                existing_keys.add(key)
                existing_keys.add((gd, _norm_team(tb), _norm_team(ta)))
                added_games += 1
            conn.commit()
    return {"added_games": added_games}


def sync_recent_stats(max_pages: int = 2, max_new_games: int = 30) -> dict:
    """종료 경기 공식 스탯 증분 동기화 진입점 (Cloud Run / GitHub Actions 공용)."""
    conn = db.get_connection()
    existing_keys, vid_ids = _load_existing_game_keys(conn)
    il_res = sync_ileague_recent(conn, existing_keys, max_pages=max_pages, max_new_games=max_new_games)
    kbl_res = sync_kbl_youth_recent(conn, existing_keys, max_new_games=max_new_games)
    conn.close()

    total_added_games = il_res["added_games"] + kbl_res["added_games"]
    total_added_events = il_res["added_events"]
    cache_refreshed = False

    if total_added_games > 0 or total_added_events > 0:
        try:
            import refresh_pg_summary_cache
            if hasattr(refresh_pg_summary_cache, "refresh_all"):
                # refresh_all 은 운영 환경변수 스위치가 켜져 있을 때만 재집계하고, 실제로 돌렸을 때만 True 를 돌려준다.
                cache_refreshed = bool(refresh_pg_summary_cache.refresh_all())
        except Exception:
            pass

    return {
        "synced_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "protected_video_games": len(vid_ids),
        "ileague": il_res,
        "kbl_youth": kbl_res,
        "total_added_games": total_added_games,
        "total_added_events": total_added_events,
        "cache_refreshed": cache_refreshed,
    }


if __name__ == "__main__":
    print(json.dumps(sync_recent_stats(), ensure_ascii=False, indent=2))
