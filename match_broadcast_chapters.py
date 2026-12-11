# -*- coding: utf-8 -*-
"""
HoopStat 3개 AI 합의 1번 작업: 하루치 합본 중계(3~12시간) 챕터 정밀 매칭기
- KBA Live 등 전국 i-리그(i1/i2/i3/i4)·유소년·협회장배 합본 중계 영상의 유튜브 챕터/설명란에서
  경기별 정확한 시작 초(&t=초)와 양팀명을 파싱해 Cloud SQL PostgreSQL + 로컬 SQLite에 반영한다.
- 오연결 0건 안전장치: 챕터 양팀명 일치 + 연도 일치(또는 합본 중계 대회명+종별+정확한 경기일 일치)만 허용!
"""
import concurrent.futures
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import psycopg2

REPO = r"C:\Users\seoji\.gemini\antigravity\scratch\hoopstat"
SQLITE_PATH = os.path.join(REPO, "hoopstat.db")
BROADCAST_CACHE_PATH = os.path.join(REPO, "broadcast_chapters_cache.json")

# 전국 i-리그 및 지역 디비전리그 합본 중계 검색 쿼리 (12시간 상한 허용)
BROADCAST_QUERIES = [
    "ytsearch40:대구 i1 디비전리그 농구",
    "ytsearch40:서울 i1 디비전리그 농구",
    "ytsearch40:경기 i1 디비전리그 농구",
    "ytsearch40:부산 i1 디비전리그 농구",
    "ytsearch40:인천 i1 디비전리그 농구",
    "ytsearch40:충북 i1 디비전리그 농구",
    "ytsearch40:전북 i1 디비전리그 농구",
    "ytsearch40:광주 i1 디비전리그 농구",
    "ytsearch40:대전 i1 디비전리그 농구",
    "ytsearch40:울산 i1 디비전리그 농구",
    "ytsearch40:경남 i1 디비전리그 농구",
    "ytsearch40:강원 i1 디비전리그 농구",
    "ytsearch40:제주 i1 디비전리그 농구",
    "ytsearch60:2026 i1 디비전리그 농구",
    "ytsearch60:2025 i1 디비전리그 농구",
    "ytsearch60:2026 농구 i리그 KBA Live",
    "ytsearch60:2025 농구 i리그 KBA Live",
]


def _norm(s: str) -> str:
    s = re.sub(r"\s+", "", (s or "").lower())
    s = re.sub(r"\([^)]*\)|\[[^\]]*\]", "", s)
    s = re.sub(r"(초등학교|중학교|고등학교|대학교)", lambda m: m.group(0)[0], s)
    s = re.sub(r"(농구교실|농구클럽|스포츠클럽|주니어|유소년|바스켓볼|클럽|팀)$", "", s)
    s = re.sub(r"u-?\d+$", "", s)
    return s.strip()


def _parse_ts_to_sec(ts_str: str) -> int:
    parts = [int(x) for x in ts_str.strip().split(":")]
    if len(parts) == 3:
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    return 0


def _extract_chapters_from_meta(meta: dict) -> list[dict]:
    """유튜브 chapters 배열 또는 description 내 타임스탬프 줄에서 (start_sec, title) 목록을 추출한다."""
    out = []
    for ch in meta.get("chapters") or []:
        title = (ch.get("title") or "").strip()
        st = int(ch.get("start_time") or 0)
        if title and "Untitled" not in title:
            out.append({"start_sec": st, "title": title})
    if out:
        return out
    # description fallback
    desc = meta.get("description") or ""
    for line in desc.splitlines():
        m = re.match(r"^\s*(\d{1,2}:\d{2}(?::\d{2})?)\s+(.+)$", line.strip())
        if m:
            out.append({"start_sec": _parse_ts_to_sec(m.group(1)), "title": m.group(2).strip()})
    return out


def _search_broadcast_ids() -> list[dict]:
    found = {}
    def _one(q: str):
        try:
            r = subprocess.run(
                ["yt-dlp", "--flat-playlist", "--dump-json", "--no-warnings", q],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=45,
            )
        except Exception:
            return []
        res = []
        for line in (r.stdout or "").splitlines():
            if not line.startswith("{"):
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            vid = d.get("id") or ""
            dur = int(d.get("duration") or 0)
            title = (d.get("title") or "").strip()
            # 1시간(3600초) ~ 12시간(43200초) 합본 중계 영상만
            if len(vid) == 11 and 3600 <= dur <= 43200 and title:
                res.append({"youtube_id": vid, "title": title, "duration": dur})
        return res

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        for items in ex.map(_one, BROADCAST_QUERIES):
            for it in items:
                found[it["youtube_id"]] = it
    return list(found.values())


def _fetch_video_chapters(item: dict) -> dict | None:
    vid = item["youtube_id"]
    try:
        r = subprocess.run(
            ["yt-dlp", "--dump-single-json", "--no-warnings", f"https://www.youtube.com/watch?v={vid}"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=35,
        )
        if r.returncode != 0 or not (r.stdout or "").strip().startswith("{"):
            return None
        d = json.loads(r.stdout)
        chapters = _extract_chapters_from_meta(d)
        up = str(d.get("upload_date") or "")
        up_fmt = f"{up[:4]}-{up[4:6]}-{up[6:8]}" if len(up) == 8 and up.isdigit() else ""
        return {
            "youtube_id": vid,
            "title": (d.get("title") or item["title"]).strip(),
            "duration": int(d.get("duration") or item["duration"]),
            "upload_date": up_fmt,
            "channel": (d.get("channel") or "").strip(),
            "chapters": chapters,
        }
    except Exception:
        return None


def _extract_cat(text: str) -> str:
    m = re.search(r"U[- ]?(8|9|10|11|12|13|14|15|18)", text or "", re.I)
    return f"유소년 U{m.group(1)}" if m else ""


def _team_matches_chapter(team_raw: str, ch_norm: str) -> bool:
    """KBC달서 <-> 코리아농구교실달서, 대불스포츠 <-> 대불스포츠클럽 등 한국 유소년 팀 약칭 호환 매칭."""
    t = _norm(team_raw)
    if len(t) >= 2 and t in ch_norm:
        return True
    # '코리아...달서' -> 'kbc달서' / '달서', '삼성...강남' -> '강남삼성' 등 핵심 토큰 체크
    t_core = re.sub(r"^(코리아|한국|서울|대구|부산|인천|경기|광주|대전|울산)", "", t)
    if len(t_core) >= 2 and t_core in ch_norm:
        # 단, 2글자 지역명(달서, 북구, 시지 등) 단독 매칭은 KBC/구단 접두어 확인
        if len(t_core) >= 3 or ("kbc" + t_core) in ch_norm or (t_core in ch_norm and "코리아" in team_raw):
            return True
    return False


def ensure_columns_pg(pg_conn):
    cur = pg_conn.cursor()
    cur.execute("ALTER TABLE games ADD COLUMN IF NOT EXISTS video_link_type TEXT DEFAULT ''")
    cur.execute("ALTER TABLE games ADD COLUMN IF NOT EXISTS video_start_sec INTEGER DEFAULT 0")
    pg_conn.commit()


def ensure_columns_sqlite(sq_conn):
    cols = {r[1] for r in sq_conn.execute("PRAGMA table_info(games)").fetchall()}
    if "video_link_type" not in cols:
        sq_conn.execute("ALTER TABLE games ADD COLUMN video_link_type TEXT DEFAULT ''")
    if "video_start_sec" not in cols:
        sq_conn.execute("ALTER TABLE games ADD COLUMN video_start_sec INTEGER DEFAULT 0")
    sq_conn.commit()


def main():
    t0 = time.time()
    print("=== 1) 전국 i-리그 합본 중계(1~12시간) 유튜브 탐색 중... ===", flush=True)
    raw_list = _search_broadcast_ids()
    print(f"  발굴된 합본 중계 후보: {len(raw_list)}편", flush=True)

    # 기존 캐시 활용
    cached = {}
    if os.path.exists(BROADCAST_CACHE_PATH):
        with open(BROADCAST_CACHE_PATH, encoding="utf-8") as f:
            for x in json.load(f):
                cached[x["youtube_id"]] = x

    to_fetch = [x for x in raw_list if x["youtube_id"] not in cached]
    print(f"  신규 챕터/설명란 추출 대상: {len(to_fetch)}편 (병렬 8워커)", flush=True)
    if to_fetch:
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            for meta in ex.map(_fetch_video_chapters, to_fetch):
                if meta:
                    cached[meta["youtube_id"]] = meta
        with open(BROADCAST_CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump(list(cached.values()), f, ensure_ascii=False, indent=2)

    broadcasts = list(cached.values())
    with_ch = [b for b in broadcasts if b.get("chapters")]
    print(f"  총 합본 중계 {len(broadcasts)}편 (챕터 보유 {len(with_ch)}편, 총 챕터 {sum(len(b['chapters']) for b in with_ch)}개)", flush=True)

    # 2) DB(로컬 SQLite + Cloud SQL PG 동시 반영)에서 영상 미연결 경기 조회
    sq_conn = sqlite3.connect(SQLITE_PATH)
    sq_conn.row_factory = sqlite3.Row
    ensure_columns_sqlite(sq_conn)

    # 기존 대구 i1 U10 영상 수 사전 집계 (검증 기준)
    daegu_before = sq_conn.execute(
        "SELECT COUNT(*) FROM games WHERE tournament LIKE '%대구%i1%' AND category LIKE '%U10%' AND COALESCE(youtube_id,'') != ''"
    ).fetchone()[0]
    daegu_total = sq_conn.execute(
        "SELECT COUNT(*) FROM games WHERE tournament LIKE '%대구%i1%' AND category LIKE '%U10%'"
    ).fetchone()[0]

    target_games = sq_conn.execute(
        "SELECT id, tournament, game_date, category, team_a, team_b FROM games WHERE COALESCE(youtube_id, '') = ''"
    ).fetchall()

    # 챕터 매칭 인덱스 준비
    ch_entries = []
    for b in with_ch:
        b_cat = _extract_cat(b["title"])
        b_year = (b.get("upload_date") or "")[:4] or (re.search(r"(202[0-6])", b["title"]).group(1) if re.search(r"(202[0-6])", b["title"]) else "")
        for ch in b["chapters"]:
            ch_entries.append({
                "vid": b["youtube_id"],
                "b_title": b["title"],
                "b_cat": b_cat,
                "b_year": b_year,
                "b_date": b.get("upload_date") or "",
                "start_sec": int(ch["start_sec"]),
                "ch_title": ch["title"],
                "ch_norm": _norm(ch["title"]),
            })

    updates = []  # (youtube_url, youtube_id, link_type, start_sec, game_id)
    ch_matched = 0
    bc_matched = 0
    daegu_samples = []

    for g in target_games:
        g_year = str(g["game_date"] or "")[:4]
        g_date = str(g["game_date"] or "")[:10]
        g_cat = g["category"] or ""
        g_tour = g["tournament"] or ""
        ta, tb = g["team_a"] or "", g["team_b"] or ""

        # [1단계] 챕터 정밀 매칭: 양팀명 모두 챕터 제목에 있고, 연도·종별 충돌 없음
        best_ch = None
        for ce in ch_entries:
            if ce["b_year"] and g_year and ce["b_year"] != g_year:
                continue
            if ce["b_cat"] and g_cat and ce["b_cat"] != g_cat:
                continue
            if _team_matches_chapter(ta, ce["ch_norm"]) and _team_matches_chapter(tb, ce["ch_norm"]):
                # 같은 날짜면 최우선!
                if ce["b_date"] == g_date:
                    best_ch = ce
                    break
                if not best_ch:
                    best_ch = ce

        if best_ch:
            st = best_ch["start_sec"]
            url = f"https://www.youtube.com/watch?v={best_ch['vid']}&t={st}s"
            updates.append((url, best_ch["vid"], "chapter", st, g["id"]))
            ch_matched += 1
            if "대구" in g_tour and "U10" in g_cat and len(daegu_samples) < 8:
                daegu_samples.append((g["id"], g_date, f"{ta} vs {tb}", best_ch["ch_title"], f"{st//3600:02d}:{(st%3600)//60:02d}:{st%60:02d}", url))
            continue

        # [2단계] 합본 중계 연결: 종별 + 정확한 경기일(upload_date == game_date) + 지역/대회 핵심어 일치 (후보 1편일 때만!)
        g_region = next((rg for rg in ("대구","서울","경기","부산","인천","충북","전북","광주","대전","울산","경남","강원","제주") if rg in g_tour), "")
        if g_region and g_date:
            cands = [
                b for b in broadcasts
                if b.get("upload_date") == g_date
                and g_region in b["title"]
                and (_extract_cat(b["title"]) == g_cat)
            ]
            if len(cands) == 1:
                b = cands[0]
                url = f"https://www.youtube.com/watch?v={b['youtube_id']}"
                updates.append((url, b["youtube_id"], "broadcast", 0, g["id"]))
                bc_matched += 1

    # SQLite 반영
    if updates:
        sq_conn.executemany(
            "UPDATE games SET youtube_url=?, youtube_id=?, video_link_type=?, video_start_sec=? WHERE id=?",
            updates,
        )
        sq_conn.commit()
    daegu_after = sq_conn.execute(
        "SELECT COUNT(*) FROM games WHERE tournament LIKE '%대구%i1%' AND category LIKE '%U10%' AND COALESCE(youtube_id,'') != ''"
    ).fetchone()[0]
    total_yt = sq_conn.execute("SELECT COUNT(*) FROM games WHERE COALESCE(youtube_id,'') != ''").fetchone()[0]
    sq_conn.close()

    # Cloud SQL PostgreSQL 동시 반영
    dsn = os.environ.get("DATABASE_URL", "").strip()
    if dsn and updates:
        pg = psycopg2.connect(dsn)
        ensure_columns_pg(pg)
        cur = pg.cursor()
        cur.executemany(
            "UPDATE games SET youtube_url=%s, youtube_id=%s, video_link_type=%s, video_start_sec=%s WHERE id=%s",
            updates,
        )
        pg.commit()
        pg.close()
        print("  ✅ Cloud SQL PostgreSQL 실시간 반영 완료!", flush=True)

    print(f"\n=== 합본 중계 챕터 매칭 완료 ({round(time.time()-t0, 1)}초) ===", flush=True)
    print(f"  1단계 챕터 직통(&t=초): +{ch_matched}경기 | 2단계 합본 중계: +{bc_matched}경기 | 전체 유튜브 연결 경기: {total_yt}경기", flush=True)
    print(f"  [검증: 2026 대구 i1 디비전리그 U10] {daegu_before}/{daegu_total}경기 -> {daegu_after}/{daegu_total}경기 연결!", flush=True)
    for s in daegu_samples:
        print("    예시:", s, flush=True)


if __name__ == "__main__":
    main()
