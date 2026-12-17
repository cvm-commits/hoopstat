# -*- coding: utf-8 -*-
"""
HoopStat 전국 팀별 OR 묶음 순환 YouTube Data API v3 자동 발굴기 (비용 0원 · 일일 무료 한도 안전 관리)
- DB의 전국 팀들을 4팀씩 OR 묶음 쿼리 `("팀A"|"팀B"|"팀C"|"팀D") 농구` + 기간 필터(publishedAfter)로 순환 검색!
- 기본 하루 60회 호출(6,000유닛 / 무료 한도 10,000유닛 중 60%)로 매일 240팀씩, 약 10일 주기로 전국 전 팀을 1바퀴 순회합니다.
- 한 번 발견된 팀/클럽 유튜브 채널은 youtube_channels에 영구 누적되어, 이후에는 100배 저렴한 playlistItems.list(1유닛)로 자동 수집합니다.
- 10분(600초) 미만 쇼츠/홍보 영상은 videos.list(1유닛/50개)로 자동 제외합니다.
"""
import json
import os
import re
import sys
from datetime import datetime
import psycopg2

from sync_youtube_api_discovery import (
    PG_DSN,
    _yt_get,
    _parse_iso_duration_sec,
    _norm_team,
    _infer_cat,
    parse_match,
    ensure_channels_table,
)


def ensure_team_scan_log(conn):
    with conn.cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS youtube_team_scan_log (
                team_name TEXT PRIMARY KEY,
                last_scanned_at TEXT NOT NULL,
                videos_found INTEGER DEFAULT 0,
                games_added INTEGER DEFAULT 0
            )
            """
        )
    conn.commit()


def _clean_query_team(name: str) -> str:
    s = re.sub(r"\([^)]*\)|\[[^\]]*\]", "", name or "").strip()
    s = re.sub(r"\s+U[- ]?\d{1,2}$", "", s, flags=re.I).strip()
    s = re.sub(r"\s+[A-Z]$", "", s).strip()
    if len(s) < 2 or len(s) > 14:
        return ""
    if any(k in s for k in ("미상", "미등록", "미정", "테스트", "팀A", "팀B")):
        return ""
    if not re.search(r"[가-힣]{2,}", s):
        return ""
    return s


def run_team_rotation(max_batches: int = 60, teams_per_batch: int = 4, published_after: str = "2026-01-01T00:00:00Z", min_duration_sec: int = 600, api_key: str = "") -> dict:
    # sync_youtube_api_discovery 모듈이 로드 시점의 env를 읽으므로 최신 env / 인자 / .env 반영
    import sync_youtube_api_discovery as yt_mod
    api_key = (api_key or "").strip() or os.environ.get("YOUTUBE_API_KEY", "").strip() or yt_mod.YT_API_KEY
    if not api_key:
        env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
        if os.path.exists(env_path):
            with open(env_path, "r", encoding="utf-8", errors="ignore") as ef:
                for line in ef:
                    if line.strip().startswith("YOUTUBE_API_KEY="):
                        api_key = line.strip().split("=", 1)[1].strip().strip('"').strip("'")
                        break
    if not api_key:
        return {"ok": False, "error": "YOUTUBE_API_KEY 환경변수가 설정되지 않았습니다."}
    yt_mod.YT_API_KEY = api_key

    conn = psycopg2.connect(PG_DSN)
    ensure_channels_table(conn)
    ensure_team_scan_log(conn)
    now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # 1) 아직 안 훑었거나 가장 오래전에 훑은 전국 팀 후보 선정
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT t.team_name, COALESCE(l.last_scanned_at, '') AS last_at
            FROM (
                SELECT DISTINCT team_name FROM teams
            ) t
            LEFT JOIN youtube_team_scan_log l ON l.team_name = t.team_name
            ORDER BY CASE WHEN l.last_scanned_at IS NULL THEN 0 ELSE 1 END,
                     l.last_scanned_at ASC,
                     t.team_name ASC
            """
        )
        raw_teams = cur.fetchall()

    selected: list[str] = []
    seen_q = set()
    need = max_batches * teams_per_batch
    for tname, _ in raw_teams:
        q = _clean_query_team(tname)
        if not q or q in seen_q:
            continue
        seen_q.add(q)
        selected.append(q)
        if len(selected) >= need:
            break

    if not selected:
        conn.close()
        return {"ok": True, "teams_scanned": 0, "games_added": 0, "units_used": 0}

    units_used = 0
    found_vids: dict[str, dict] = {}
    found_channels: dict[str, str] = {}
    scanned_teams: list[str] = []

    # 2) 4팀씩 OR 묶음 검색 (100유닛/회)
    for i in range(0, len(selected), teams_per_batch):
        batch_teams = selected[i:i + teams_per_batch]
        or_expr = " | ".join(f'"{t}"' for t in batch_teams)
        query = f"({or_expr}) 농구"
        try:
            data = _yt_get(
                "search",
                {
                    "part": "snippet",
                    "q": query,
                    "type": "video",
                    "order": "date",
                    "maxResults": 50,
                    "regionCode": "KR",
                    "relevanceLanguage": "ko",
                    "publishedAfter": published_after,
                },
            )
            units_used += 100
        except Exception as e:
            print(f"  [WARN] batch {i//teams_per_batch + 1}: {e}", flush=True)
            if "quotaExceeded" in str(e) or "403" in str(e):
                break
            continue

        scanned_teams.extend(batch_teams)
        for item in data.get("items") or []:
            vid = (item.get("id") or {}).get("videoId")
            sn = item.get("snippet") or {}
            if not vid:
                continue
            found_vids[vid] = {
                "title": sn.get("title") or "",
                "published_at": sn.get("publishedAt") or "",
                "channel_id": sn.get("channelId") or "",
                "channel_title": sn.get("channelTitle") or "",
            }
            if sn.get("channelId"):
                found_channels[sn["channelId"]] = sn.get("channelTitle") or ""

    # 3) 영상 길이 일괄 확인 (videos.list = 1유닛/50개) -> 10분 미만 자동 제외
    vid_list = list(found_vids.keys())
    durations: dict[str, int] = {}
    for i in range(0, len(vid_list), 50):
        batch = vid_list[i:i + 50]
        try:
            vd = _yt_get("videos", {"part": "contentDetails", "id": ",".join(batch)})
            units_used += 1
            for it in vd.get("items") or []:
                durations[it["id"]] = _parse_iso_duration_sec((it.get("contentDetails") or {}).get("duration") or "")
        except Exception:
            continue

    # 4) Cloud SQL games(대기) 중복 체크 후 적재 + 실제 농구 경기가 통과된 채널만 youtube_channels에 등록!
    new_channels = 0
    verified_channels: dict[str, str] = {}
    with conn.cursor() as cur:
        cur.execute("SELECT youtube_id, game_date, team_a, team_b FROM games")
        existing_vids = set()
        existing_keys = set()
        for yid, gd, ta, tb in cur.fetchall():
            if yid:
                existing_vids.add(yid)
            gd10 = str(gd or "")[:10]
            a, b = _norm_team(ta), _norm_team(tb)
            if gd10 and a and b:
                existing_keys.add((gd10, a, b))
                existing_keys.add((gd10, b, a))

        inserted = skipped = too_short = 0
        for vid, meta in found_vids.items():
            if vid in existing_vids:
                skipped += 1
                continue
            dur = durations.get(vid, 0)
            if dur < min_duration_sec:
                too_short += 1
                continue
            parsed = parse_match(meta["title"], meta["published_at"])
            if not parsed:
                continue
            tourn, ta, tb, gdate = parsed
            key = (gdate, _norm_team(ta), _norm_team(tb))
            if key in existing_keys:
                skipped += 1
                continue
            cat = _infer_cat(meta["title"])
            for tn in (ta, tb):
                cur.execute(
                    "INSERT INTO teams (team_name, category, region_sido, region_sigungu) VALUES (%s, %s, '전국', '미지정') ON CONFLICT (team_name) DO NOTHING",
                    (tn, cat),
                )
            cur.execute(
                """INSERT INTO games (tournament, game_date, category, team_a, team_b, youtube_url, youtube_id,
                   created_at, host_region, scoresheet_memo, analysis_status)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, '전국', %s, '대기')""",
                (
                    tourn, gdate, cat, ta, tb,
                    f"https://www.youtube.com/watch?v={vid}", vid,
                    now_s, f"YT 팀순환 자동발굴({dur//60}분) | {meta['channel_title'][:30]} | {meta['title'][:100]}",
                ),
            )
            existing_vids.add(vid)
            existing_keys.add(key)
            existing_keys.add((gdate, _norm_team(tb), _norm_team(ta)))
            if meta.get("channel_id"):
                verified_channels[meta["channel_id"]] = meta.get("channel_title") or ""
            inserted += 1

        # 5) 실제 10분+ 정상 농구 경기를 공급한 채널만 youtube_channels에 영구 누적
        for cid, ctitle in verified_channels.items():
            upl = ("UU" + cid[2:]) if cid.startswith("UC") else ""
            cur.execute(
                """INSERT INTO youtube_channels (channel_id, channel_title, uploads_playlist_id, discovered_at)
                   VALUES (%s, %s, %s, %s) ON CONFLICT (channel_id) DO NOTHING""",
                (cid, ctitle[:80], upl, now_s),
            )
            if cur.rowcount > 0:
                new_channels += 1

        # 6) 스캔 완료 팀 로그 업데이트
        for t in scanned_teams:
            cur.execute(
                """INSERT INTO youtube_team_scan_log (team_name, last_scanned_at, videos_found, games_added)
                   VALUES (%s, %s, %s, %s)
                   ON CONFLICT (team_name) DO UPDATE SET last_scanned_at = EXCLUDED.last_scanned_at""",
                (t, now_s, 0, 0),
            )

    conn.commit()
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM games")
        tot_g = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM youtube_channels")
        tot_ch = cur.fetchone()[0]
    conn.close()
    return {
        "ok": True,
        "teams_scanned": len(scanned_teams),
        "units_used": units_used,
        "new_channels_discovered": new_channels,
        "total_channels": tot_ch,
        "videos_scanned": len(found_vids),
        "too_short_filtered": too_short,
        "games_added": inserted,
        "skipped": skipped,
        "total_games": tot_g,
    }


if __name__ == "__main__":
    batches = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    start_d = sys.argv[2] if len(sys.argv) > 2 else "2026-01-01"
    res = run_team_rotation(max_batches=batches, published_after=f"{start_d}T00:00:00Z")
    print(json.dumps(res, ensure_ascii=False, indent=2))
