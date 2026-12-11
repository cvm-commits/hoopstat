# -*- coding: utf-8 -*-
"""
HoopStat Antigravity Swarm (Opus 5.5 네이티브 비전) 전용 경기 분석 헬퍼
- claude.cmd CLI 및 유료 API 일절 미사용!
- 워커가 `claim` 실행 -> D:\hoopstat_tmp_sprint\<yt_id>\ 에 3x3 HD 시트 생성 후 MP4 즉시 삭제
- 워커가 자체 read_file(Opus 5.5 비전)로 시트 판독 -> JSON 저장 -> `commit` 실행 시 Cloud SQL PostgreSQL에 즉시 적재 & 시트 삭제
"""
import argparse
import json
import os
import shutil
import sys
import time
from datetime import datetime

REPO = r"C:\Users\seoji\.gemini\antigravity\scratch\hoopstat"
sys.path.insert(0, REPO)

# Cloud SQL PostgreSQL 직결 기본값
PG_DSN = os.environ.get(
    "DATABASE_URL",
    "postgresql://postgres:HoopStat2026!PgSql@8.230.7.212:5432/postgres?sslmode=require",
)
os.environ["DATABASE_URL"] = PG_DSN

import db
import claude_sprint_analyzer as csa

CLAIM_LOCK_PATH = os.path.join(REPO, "swarm_claimed_ids.json")
TMP_ROOT = r"D:\hoopstat_tmp_sprint" if os.path.exists("D:\\") else os.path.join(REPO, "tmp_sprint")


def _load_claimed() -> set[str]:
    if os.path.exists(CLAIM_LOCK_PATH):
        try:
            with open(CLAIM_LOCK_PATH, encoding="utf-8") as f:
                return set(json.load(f))
        except Exception:
            pass
    return set()


def _save_claimed(s: set[str]):
    with open(CLAIM_LOCK_PATH, "w", encoding="utf-8") as f:
        json.dump(sorted(s), f, ensure_ascii=False)


def _acquire_claim_lock():
    lock_path = CLAIM_LOCK_PATH + ".lock"
    for _ in range(40):
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(fd)
            return lock_path
        except FileExistsError:
            time.sleep(0.25)
    # stale lock fallback
    try:
        os.remove(lock_path)
    except Exception:
        pass
    fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    os.close(fd)
    return lock_path


def _extract_hd_2x2_sheets(video_path: str, out_dir: str, interval_sec: int = 8) -> list[dict]:
    """2x2 대형 타일(각 타일 960x540, 전체 1920x1080)로 점수판과 등번호가 선명하게 읽히는 시트를 생성한다."""
    import cv2
    from PIL import Image, ImageDraw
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
        im = Image.fromarray(rgb).resize((720, 405), Image.Resampling.BILINEAR)
        d = ImageDraw.Draw(im)
        mm, ss = divmod(sec, 60)
        label = f"{mm:02d}:{ss:02d} ({sec}s)"
        d.rectangle([5, 5, 155, 27], fill=(0, 0, 0))
        d.text((10, 9), label, fill=(255, 230, 0))
        tiles.append((sec, im))
    cap.release()

    sheets = []
    per_sheet = 4  # 2x2 = 1440x810 (각 타일 720x405, 선명도 유지 + 용량 75% 절감!)
    for s_idx in range(0, len(tiles), per_sheet):
        batch = tiles[s_idx : s_idx + per_sheet]
        canvas = Image.new("RGB", (1440, 810), (15, 15, 15))
        for i, (_, im) in enumerate(batch):
            r_i, c_i = divmod(i, 2)
            canvas.paste(im, (c_i * 720, r_i * 405))
        spath = os.path.join(out_dir, f"sheet_{s_idx // per_sheet + 1:02d}.jpg")
        canvas.save(spath, quality=68, optimize=True)
        sheets.append({
            "path": spath,
            "start_sec": batch[0][0],
            "end_sec": batch[-1][0],
        })
    return sheets


def cmd_claim(worker_name: str):
    conn = db.get_connection()
    db_done = {r[0] for r in conn.execute("SELECT youtube_id FROM games WHERE COALESCE(youtube_id,'') != ''").fetchall()}
    conn.close()

    os.makedirs(TMP_ROOT, exist_ok=True)
    for _ in range(15):
        lock_path = _acquire_claim_lock()
        try:
            claimed = _load_claimed()
            skip = db_done | claimed
            queue = csa.build_interleaved_queue(skip)
            if not queue:
                print(json.dumps({"status": "EMPTY", "message": "남은 미분석 경기가 없습니다."}, ensure_ascii=False))
                return
            meta = queue[0]
            yt_id = meta["youtube_id"]
            claimed.add(yt_id)
            _save_claimed(claimed)
        finally:
            try:
                os.remove(lock_path)
            except Exception:
                pass

        work_dir = os.path.join(TMP_ROOT, f"{worker_name}_{yt_id}")
        mp4 = csa._download_mp4(meta["youtube_url"], work_dir)
        if not mp4:
            shutil.rmtree(work_dir, ignore_errors=True)
            continue

        # 2x2 초선명 타일(960x540) 최대 ~14장(56프레임) 기준 간격 자동 조절
        dur = max(300, int(meta["duration"]))
        interval = max(10, dur // 56)
        if meta["category"] == "3x3" or dur < 900:
            interval = max(6, dur // 48)
        sheets = _extract_hd_2x2_sheets(mp4, work_dir, interval_sec=interval)
        try:
            os.remove(mp4)
        except Exception:
            pass

        if len(sheets) < 2:
            shutil.rmtree(work_dir, ignore_errors=True)
            continue

        meta_path = os.path.join(work_dir, "meta.json")
        out = {
            "status": "READY",
            "worker": worker_name,
            "work_dir": work_dir,
            "meta_path": meta_path,
            "meta": meta,
            "sheets": sheets,
        }
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
        print(json.dumps(out, ensure_ascii=False))
        return

    print(json.dumps({"status": "EMPTY", "message": "다운로드 가능한 경기를 찾지 못했습니다."}, ensure_ascii=False))


def cmd_skip(meta_path: str, reason: str = "unreadable"):
    if os.path.exists(meta_path):
        with open(meta_path, encoding="utf-8") as f:
            info = json.load(f)
        shutil.rmtree(info.get("work_dir", ""), ignore_errors=True)
    print(json.dumps({"status": "SKIPPED", "reason": reason}, ensure_ascii=False))


def cmd_commit(meta_path: str, events_path: str):
    with open(meta_path, encoding="utf-8") as f:
        info = json.load(f)
    meta = info["meta"]
    work_dir = info["work_dir"]

    with open(events_path, encoding="utf-8") as f:
        ev_data = json.load(f)
    raw_evs = ev_data.get("events", ev_data) if isinstance(ev_data, dict) else ev_data

    merged = []
    seen = set()
    for ev in raw_evs:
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
        shutil.rmtree(work_dir, ignore_errors=True)
        print(json.dumps({"status": "SKIPPED_LOW", "events": len(merged)}, ensure_ascii=False))
        return

    pts_map = {"1점": 1, "2점": 2, "3점": 3, "자유투": 1}
    conn = db.get_connection()
    cur = conn.cursor()
    if cur.execute("SELECT id FROM games WHERE youtube_id=?", (meta["youtube_id"],)).fetchone():
        conn.close()
        shutil.rmtree(work_dir, ignore_errors=True)
        print(json.dumps({"status": "DUPLICATE"}, ensure_ascii=False))
        return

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
            "INSERT INTO events (game_id, player_id, event_type, points, timestamp_sec, memo, source) VALUES (?, ?, ?, ?, ?, ?, 'Opus 5.5 정밀분석')",
            (gid, pid, et, pts_map.get(et, 0), ts, memo),
        )
    conn.commit()
    conn.close()
    shutil.rmtree(work_dir, ignore_errors=True)
    print(json.dumps({
        "status": "COMMITTED",
        "game_id": gid,
        "match": f"{meta['team_a']} vs {meta['team_b']}",
        "category": meta["category"],
        "score": f"{score_a}:{score_b}",
        "events": len(merged),
    }, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p1 = sub.add_parser("claim")
    p1.add_argument("--worker", required=True)
    p2 = sub.add_parser("commit")
    p2.add_argument("--meta", required=True)
    p2.add_argument("--events", required=True)
    p3 = sub.add_parser("skip")
    p3.add_argument("--meta", required=True)
    p3.add_argument("--reason", default="unreadable")
    args = ap.parse_args()
    if args.cmd == "claim":
        cmd_claim(args.worker)
    elif args.cmd == "commit":
        cmd_commit(args.meta, args.events)
    elif args.cmd == "skip":
        cmd_skip(args.meta, args.reason)


if __name__ == "__main__":
    main()
