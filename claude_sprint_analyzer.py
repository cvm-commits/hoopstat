# -*- coding: utf-8 -*-
"""
HoopStat 0원(API 비용 0원) Claude CLI 대규모 병렬 정밀 영상 분석기
- 기존 coin 계정 크레딧 및 유료 API 일절 미사용 (google.genai import 없음)
- yt-dlp(480p) -> OpenCV 초고속 키프레임 3x3 HD 시트(1920x1080) -> Claude CLI(--allowedTools Read) 구간 병렬 정밀 분석 -> 즉시 DB 커밋 & 임시파일 삭제
"""
import argparse
import concurrent.futures
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import defaultdict
from datetime import datetime, timedelta

import cv2
from PIL import Image, ImageDraw

REPO = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, REPO)
import db

QUEUE_PATH = os.path.join(REPO, "campaign_video_queue.json")
LOG_PATH = os.path.join(REPO, "claude_sprint_log.json")
TMP_ROOT = r"D:\hoopstat_tmp_sprint" if os.path.exists("D:\\") else os.path.join(REPO, "tmp_sprint")

_LOCK = threading.Lock()
_STOP_EVENT = threading.Event()

BAD_TEAM_TOKENS = {
    "전국", "대회", "결승", "준결승", "예선", "경기", "하이라이트", "풀영상",
    "남중", "여중", "남고", "여고", "남초", "여초", "남대", "여대",
    "유소년", "초등부", "중등부", "고등부", "대학부", "동호회", "농구", "중계",
}


def _load_log() -> dict:
    if os.path.exists(LOG_PATH):
        with open(LOG_PATH, encoding="utf-8") as f:
            return json.load(f)
    return {"total_games": 0, "done_yt_ids": [], "failed_yt_ids": [], "runs": []}


def _save_log(data: dict):
    with open(LOG_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _infer_category(title: str, ta: str, tb: str, default_cat: str) -> str:
    t_up = title.upper()
    if "3X3" in t_up or "3대3" in title:
        return "3x3"
    m_u = re.search(r"\bU[- ]?(8|9|10|11|12|13|14|15)\b", t_up)
    if m_u:
        return f"유소년 U{m_u.group(1)}"
    # 양팀명이 모두 학교급을 명확히 나타내는 경우 교정
    if (ta.endswith("초") or ta.endswith("초등학교")) and (tb.endswith("초") or tb.endswith("초등학교")):
        return "초등부"
    if (ta.endswith("중") or ta.endswith("중학교")) and (tb.endswith("중") or tb.endswith("중학교")):
        return "중등부"
    if (ta.endswith("고") or ta.endswith("고등학교")) and (tb.endswith("고") or tb.endswith("고등학교")):
        return "고등부"
    if (ta.endswith("대") or ta.endswith("대학교")) and (tb.endswith("대") or tb.endswith("대학교")):
        return "대학부"
    return default_cat


def parse_match_meta_clean(item: dict) -> dict | None:
    """유튜브 제목에서 양팀명·대회명·날짜·종별을 오분류 없이 정밀 추출한다."""
    title = item["title"]
    if any(k in title for k in ("하이라이트", "Highlight", "HIGHLIGHT", "쇼츠", "Shorts", "예고", "배구", "족구", "발리볼", "Volleyball", "축구", "Soccer", "풋살", "피구", "킨볼", "졸업식", "드래프트")):
        return None

    up = item.get("upload_date") or ""
    if len(up) == 8 and up.isdigit():
        gdate = f"{up[:4]}-{up[4:6]}-{up[6:8]}"
    else:
        m_d = re.search(r"(202[0-6])[.\-/](\d{1,2})[.\-/](\d{1,2})", title)
        if m_d:
            gdate = f"{m_d.group(1)}-{int(m_d.group(2)):02d}-{int(m_d.group(3)):02d}"
        else:
            m_y = re.search(r"(202[0-6])", title)
            gdate = f"{m_y.group(1)}-06-15" if m_y else "2025-06-15"

    cleaned = re.sub(r"\[[^\]]*\]|\([^)]*\)|【[^】]*】", " ", title)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    # '대'는 반드시 앞뒤 공백이 있을 때만 매칭 (대통령기, 대학농구 오분할 방지!)
    m_vs = re.search(
        r"([가-힣A-Za-z0-9&._-]{2,18})\s*(?:vs\.?|VS\.?|Vs\.?|\s+대\s+)\s*([가-힣A-Za-z0-9&._-]{2,18})",
        cleaned,
    )
    if not m_vs:
        # 경기도농구협회/초등농구연맹 등 "팀A : 팀B" 형식도 지원 (시간 표기 오매칭 방지를 위해 공백+문자 필수)
        m_vs = re.search(
            r"([가-힣A-Za-z][가-힣A-Za-z0-9&._-]{1,17})\s*:\s+([가-힣A-Za-z][가-힣A-Za-z0-9&._-]{1,17})",
            cleaned,
        )
    if not m_vs:
        return None
    ta = m_vs.group(1).strip(" -_|·:/")
    tb = m_vs.group(2).strip(" -_|·:/")
    # 날짜 꼬리 제거 (예: 창원LG_25.08.31 -> 창원LG)
    ta = re.sub(r"[_-]?\d{2,4}[.\-]\d{1,2}[.\-]\d{1,2}$", "", ta).strip()
    tb = re.sub(r"[_-]?\d{2,4}[.\-]\d{1,2}[.\-]\d{1,2}$", "", tb).strip()
    if not ta or not tb or ta == tb:
        return None
    if ta in BAD_TEAM_TOKENS or tb in BAD_TEAM_TOKENS or re.match(r"^제?\d+회?$", ta) or re.match(r"^제?\d+회?$", tb):
        return None

    cat = _infer_category(title, ta, tb, item["default_cat"])
    t_tour = re.sub(r"\s*(?:vs\.?|VS\.?|\s+대\s+).*$", "", title).strip(" -_|[]")
    if len(t_tour) < 4:
        t_tour = f"{gdate[:4]} {cat} 유튜브 중계"
    t_tour = t_tour[:60]

    return {
        "youtube_id": item["youtube_id"],
        "youtube_url": item["youtube_url"],
        "duration": int(item["duration"]),
        "tournament": t_tour,
        "game_date": gdate,
        "category": cat,
        "team_a": ta,
        "team_b": tb,
    }


def _download_mp4(youtube_url: str, out_dir: str) -> str | None:
    os.makedirs(out_dir, exist_ok=True)
    out_tpl = os.path.join(out_dir, "video.%(ext)s")
    cmd = [
        "yt-dlp",
        "-f", "bestvideo[height<=480][ext=mp4]/bestvideo[height<=720][ext=mp4]/best[height<=720]/worstvideo[ext=mp4]",
        "--no-playlist",
        "--sleep-requests", "2.0",
        "--socket-timeout", "20",
        "--retries", "2",
    ]
    cookies_txt = os.path.join(REPO, "youtube_cookies.txt")
    if os.path.exists(cookies_txt):
        cmd.extend(["--cookies", cookies_txt])
    cmd.extend(["-o", out_tpl, youtube_url])
    for attempt in range(3):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        except subprocess.TimeoutExpired:
            return None
        if r.returncode == 0:
            for fn in os.listdir(out_dir):
                if fn.startswith("video.") and fn.endswith((".mp4", ".mkv", ".webm")):
                    return os.path.join(out_dir, fn)
            return None
        err = ((r.stderr or "") + " " + (r.stdout or "")).lower()
        if "429" in err or "too many requests" in err or "not a bot" in err:
            print(f"  [YT-COOLDOWN] 유튜브 429 일시 제한 감지 -> 15분 대기 후 자동 재시도 ({attempt+1}/3)...", flush=True)
            time.sleep(900)
            continue
        return None
    return None


def _extract_contact_sheets(video_path: str, out_dir: str, interval_sec: int = 8) -> list[dict]:
    """OpenCV로 초고속 프레임 시킹 후 3x3 HD 시트(1920x1080)를 생성한다."""
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return []
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    dur = int(total_frames / fps) if fps > 0 else 0
    if dur < 120:
        cap.release()
        return []

    tiles = []
    for sec in range(0, dur, interval_sec):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(sec * fps))
        ok, frame = cap.read()
        if not ok or frame is None:
            continue
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        im = Image.fromarray(rgb).resize((640, 360), Image.Resampling.BILINEAR)
        d = ImageDraw.Draw(im)
        mm, ss = divmod(sec, 60)
        label = f"{mm:02d}:{ss:02d} ({sec}s)"
        d.rectangle([4, 4, 155, 26], fill=(0, 0, 0))
        d.text((10, 8), label, fill=(255, 230, 0))
        tiles.append((sec, im))
    cap.release()

    sheets = []
    per_sheet = 9  # 3x3 = 1920x1080
    for s_idx in range(0, len(tiles), per_sheet):
        batch = tiles[s_idx : s_idx + per_sheet]
        canvas = Image.new("RGB", (1920, 1080), (15, 15, 15))
        for i, (_, im) in enumerate(batch):
            r_i, c_i = divmod(i, 3)
            canvas.paste(im, (c_i * 640, r_i * 360))
        spath = os.path.join(out_dir, f"sheet_{s_idx // per_sheet + 1:02d}.jpg")
        canvas.save(spath, quality=82)
        sheets.append({
            "path": spath,
            "start_sec": batch[0][0],
            "end_sec": batch[-1][0],
        })
    return sheets


def _analyze_sheets_claude(
    sheets: list[dict],
    meta: dict,
    part_idx: int,
    total_parts: int,
    work_dir: str,
) -> list[dict]:
    """Claude CLI(--allowedTools Read)로 3x3 HD 시트 묶음을 읽고 경기 이벤트를 JSON으로 추출한다."""
    s_sec = sheets[0]["start_sec"]
    e_sec = sheets[-1]["end_sec"]
    paths_txt = "\n".join(f"- {s['path']} ({s['start_sec']}s ~ {s['end_sec']}s)" for s in sheets)
    is_3x3 = meta["category"] == "3x3"
    rule_note = (
        "3x3 농구: 아크 안쪽 득점='1점', 외곽 득점='2점', 자유투='자유투'(1점)"
        if is_3x3
        else "5대5 농구: 2점='2점', 3점='3점', 자유투='자유투'(1점)"
    )

    prompt = f"""너는 대한민국 농구 전문 경기 분석관이다.
아래 {len(sheets)}장의 3x3 농구 경기 연속 프레임 시트(각 타일 좌상단에 초 단위 타임스탬프 표기)를 Read 도구로 모두 읽고, Part {part_idx}/{total_parts} ({s_sec}s ~ {e_sec}s) 구간을 정밀 분석해 JSON만 출력하라.

- 종별: {meta['category']}
- 팀 A: {meta['team_a']} / 팀 B: {meta['team_b']}
- 득점 규칙: {rule_note}

[읽어야 할 시트 목록]
{paths_txt}

[정밀 분석 규칙]
1. 각 시트의 중계 점수판 변화와 코트 위 슛/리바운드/패스/스틸/블록/파울 장면을 꼼꼼히 확인하라.
2. 점수판이 올라간 모든 시점마다 득점 이벤트(2점, 3점, 자유투 / 3x3는 1점, 2점, 자유투)를 빠뜨리지 말고 기록하라.
3. 주요 비득점 이벤트(2점실패, 3점실패, 자유투실패, 리바운드, 어시스트, 스틸, 블록, 턴오버, 파울)도 함께 기록하라.
4. `timestamp_sec`는 반드시 타일 좌상단의 정수 초({s_sec} ~ {e_sec} 사이)를 사용하라.
5. `team`은 반드시 "{meta['team_a']}" 또는 "{meta['team_b']}"만 사용하라.
6. `jersey_no`는 화면에 보이는 등번호 숫자 문자열(안 보이면 "미상").

다른 설명 없이 아래 JSON 객체 하나만 출력하라:
{{"start_score_a": 0, "start_score_b": 0, "end_score_a": 0, "end_score_b": 0, "events": [{{"timestamp_sec": {s_sec + 10}, "team": "{meta['team_a']}", "jersey_no": "10", "event_type": "2점", "memo": "돌파 레이업"}}]}}"""

    r = subprocess.run(
        ["claude.cmd", "-p", "--no-session-persistence", "--allowedTools", "Read"],
        input=prompt,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=work_dir,
        timeout=240,
    )
    raw = (r.stdout or "").strip()
    err = (r.stderr or "").strip()
    combined_low = (raw + " " + err).lower()
    # 5시간 한도 / 레이트 리밋 감지 시 자동 15분 휴식 후 재시도 (퇴근 후 무인 장시간 주행용)
    if any(k in combined_low for k in ("rate limit", "usage limit", "hit your limit", "overloaded", "too many requests")):
        print(f"  [PAUSE] Claude 한도 감지 -> 15분 대기 후 자동 재개합니다...", flush=True)
        time.sleep(900)
        r = subprocess.run(
            ["claude.cmd", "-p", "--no-session-persistence", "--allowedTools", "Read"],
            input=prompt,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=work_dir,
            timeout=240,
        )
        raw = (r.stdout or "").strip()
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        return []
    try:
        parsed = json.loads(m.group(0))
        return parsed.get("events", []) if isinstance(parsed, dict) else []
    except Exception:
        return []


def analyze_one_game(meta: dict, shared_log: dict, deadline: datetime) -> dict | None:
    if _STOP_EVENT.is_set() or datetime.now() >= deadline:
        _STOP_EVENT.set()
        return None

    t0 = time.time()
    work_dir = os.path.join(TMP_ROOT, meta["youtube_id"])
    try:
        mp4 = _download_mp4(meta["youtube_url"], work_dir)
        if not mp4:
            print(f"  [SKIP-DL] {meta['youtube_id']} {meta['team_a']} vs {meta['team_b']}", flush=True)
            return None

        interval = 5 if (meta["category"] == "3x3" or meta["duration"] < 900) else 8
        sheets = _extract_contact_sheets(mp4, work_dir, interval_sec=interval)
        # MP4는 시트 추출 즉시 삭제해서 디스크 절약!
        try:
            os.remove(mp4)
        except Exception:
            pass

        if len(sheets) < 2:
            return None

        # 시트를 3~4개 구간으로 분할해 Claude CLI 병렬 실행
        n_chunks = 2 if len(sheets) <= 8 else (3 if len(sheets) <= 18 else 4)
        chunk_size = math.ceil(len(sheets) / n_chunks)
        sheet_groups = [sheets[i : i + chunk_size] for i in range(0, len(sheets), chunk_size)]

        all_evs = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(sheet_groups)) as ex:
            futs = [
                ex.submit(_analyze_sheets_claude, grp, meta, idx + 1, len(sheet_groups), work_dir)
                for idx, grp in enumerate(sheet_groups)
            ]
            for fut in futs:
                try:
                    all_evs.extend(fut.result() or [])
                except Exception as exc:
                    print(f"  [CHUNK-ERR] {meta['youtube_id']}: {str(exc)[:100]}", flush=True)

        merged = []
        seen = set()
        for ev in all_evs:
            if not isinstance(ev, dict):
                continue
            ts = int(ev.get("timestamp_sec") or 0)
            tm = ev.get("team") or meta["team_a"]
            if tm not in (meta["team_a"], meta["team_b"]):
                tm = meta["team_a"]
            jno = str(ev.get("jersey_no") or "미상").strip()
            et = str(ev.get("event_type") or "").strip()
            if not et:
                continue
            key = (ts // 4, tm, jno, et)
            if key in seen:
                continue
            seen.add(key)
            merged.append((tm, jno, et, ts, str(ev.get("memo") or "")[:80]))

        if len(merged) < 6:
            print(f"  [SKIP-LOW] {meta['youtube_id']} events={len(merged)}", flush=True)
            return None

        pts_map = {"1점": 1, "2점": 2, "3점": 3, "자유투": 1}
        with _LOCK:
            conn = db.get_connection()
            cur = conn.cursor()
            if cur.execute("SELECT id FROM games WHERE youtube_id=?", (meta["youtube_id"],)).fetchone():
                conn.close()
                return None

            for tname in (meta["team_a"], meta["team_b"]):
                cur.execute(
                    "INSERT OR IGNORE INTO teams (team_name, category, region_sido, region_sigungu) VALUES (?, ?, '전국', '미지정')",
                    (tname, meta["category"]),
                )
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            score_a = sum(pts_map.get(et, 0) for tm, _, et, _, _ in merged if tm == meta["team_a"])
            score_b = sum(pts_map.get(et, 0) for tm, _, et, _, _ in merged if tm == meta["team_b"])
            cur.execute(
                """INSERT INTO games (tournament, game_date, category, team_a, team_b, youtube_url, youtube_id,
                   created_at, host_region, score_a_official, score_b_official)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, '전국', ?, ?)""",
                (meta["tournament"], meta["game_date"], meta["category"], meta["team_a"], meta["team_b"],
                 meta["youtube_url"], meta["youtube_id"], now, score_a, score_b),
            )
            gid = cur.lastrowid

            for tm, jno, et, ts, memo in merged:
                cur.execute(
                    "INSERT OR IGNORE INTO players (team_name, jersey_no, real_name, is_name_public) VALUES (?, ?, '', 1)",
                    (tm, jno),
                )
                pid = cur.execute("SELECT id FROM players WHERE team_name=? AND jersey_no=?", (tm, jno)).fetchone()[0]
                cur.execute(
                    "INSERT INTO events (game_id, player_id, event_type, points, timestamp_sec, memo, source) VALUES (?, ?, ?, ?, ?, ?, 'Claude AI 정밀분석')",
                    (gid, pid, et, pts_map.get(et, 0), ts, memo),
                )
            conn.commit()
            conn.close()

            shared_log["total_games"] += 1
            shared_log["done_yt_ids"].append(meta["youtube_id"])
            shared_log["runs"].append({
                "at": now,
                "game_id": gid,
                "yt_id": meta["youtube_id"],
                "match": f"{meta['team_a']} vs {meta['team_b']}",
                "category": meta["category"],
                "score": f"{score_a}:{score_b}",
                "events": len(merged),
                "sheets": len(sheets),
                "elapsed_sec": round(time.time() - t0, 1),
            })
            _save_log(shared_log)

        return {
            "game_id": gid,
            "match": f"{meta['team_a']} vs {meta['team_b']}",
            "category": meta["category"],
            "score": f"{score_a}:{score_b}",
            "events": len(merged),
            "sheets": len(sheets),
            "elapsed": round(time.time() - t0, 1),
        }
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def build_interleaved_queue(done_ids: set[str]) -> list[dict]:
    with open(QUEUE_PATH, encoding="utf-8") as f:
        q = json.load(f)
    # 농구가 아닌 것으로 확인돼 DB에서 지운 영상(swarm_video_denylist.json)은 다시 큐에 올리지 않는다
    deny = set()
    try:
        with open(os.path.join(REPO, "swarm_video_denylist.json"), encoding="utf-8") as f:
            deny = {str(d.get("youtube_id") if isinstance(d, dict) else d) for d in (json.load(f).get("youtube_ids") or [])}
    except Exception:
        deny = set()
    by_cat = defaultdict(list)
    for x in q:
        if x["youtube_id"] in done_ids or x["youtube_id"] in deny:
            continue
        m = parse_match_meta_clean(x)
        if m and 300 <= m["duration"] <= 3600:
            by_cat[m["category"]].append(m)
    for cat in by_cat:
        by_cat[cat].sort(key=lambda r: r["duration"])
    out = []
    cats = sorted(by_cat.keys())
    idx = 0
    while True:
        added = False
        for cat in cats:
            if idx < len(by_cat[cat]):
                out.append(by_cat[cat][idx])
                added = True
        if not added:
            break
        idx += 1
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=2, help="동시 분석 경기 수 (각 경기당 2~4 Claude 워커)")
    ap.add_argument("--minutes", type=int, default=102, help="최대 실행 시간(분)")
    ap.add_argument("--limit", type=int, default=0, help="0이면 시간 한도까지 계속")
    args = ap.parse_args()

    os.makedirs(TMP_ROOT, exist_ok=True)
    conn = db.get_connection()
    db_done = {r[0] for r in conn.execute("SELECT youtube_id FROM games WHERE youtube_id IS NOT NULL").fetchall()}
    conn.close()

    shared_log = _load_log()
    done_ids = db_done | set(shared_log.get("done_yt_ids", []))
    queue = build_interleaved_queue(done_ids)
    if args.limit > 0:
        queue = queue[: args.limit]

    deadline = datetime.now() + timedelta(minutes=args.minutes)
    print(f"=== Claude CLI 0원 병렬 정밀 분석 스프린트 시작 ===", flush=True)
    print(f"대기 큐: {len(queue)}경기 | 동시 경기: {args.workers} | 종료 예정: {deadline.strftime('%H:%M:%S')} | API 비용: 0원", flush=True)

    done_this_run = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(analyze_one_game, m, shared_log, deadline) for m in queue]
        for fut in concurrent.futures.as_completed(futs):
            if _STOP_EVENT.is_set() or datetime.now() >= deadline:
                _STOP_EVENT.set()
                print(f"[TIME STOP] 목표 시간({args.minutes}분) 도달로 안전 종료!", flush=True)
                break
            res = fut.result()
            if res:
                done_this_run += 1
                print(
                    f"  ✅ [{done_this_run}경기 / 누적 {shared_log['total_games']}] #{res['game_id']} {res['match']} ({res['category']}) "
                    f"| {res['score']} | {res['events']}건 | 시트 {res['sheets']}장 | {res['elapsed']}초 | 비용 0원",
                    flush=True,
                )

    print(f"\n=== 스프린트 종료: 이번 세션 {done_this_run}경기 분석 완료 (누적 {shared_log['total_games']}경기 · API 비용 0원) ===", flush=True)
    if done_this_run > 0:
        try:
            import sync_elite_rosters
            sync_elite_rosters.main()
        except Exception as e:
            print(f"[WARN] 로스터 매칭 스킵: {e}", flush=True)


if __name__ == "__main__":
    main()
