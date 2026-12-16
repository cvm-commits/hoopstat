# -*- coding: utf-8 -*-
"""
HoopStat 이상치 자동 추출 + 타 AI 선별 교차검수(Cross-AI QA) 병렬 워커
- 메인 3-AI 신규 분석 워커들과 완전히 독립적으로 백그라운드 병렬 동작
- Cloud SQL에서 이상치 경기 자동 추출:
  1) 5대5 경기인데 양팀 합계 15점 미만(0:0, 5:0 등) 또는 3x3 합계 4점 미만
  2) 팀명에 대회/라운드/학년/숫자 노이즈(1경기, 4강, Final, 3학년, ddd 등)가 섞인 경기
- 원 분석 AI와 반드시 '다른 AI'(Codex <-> Claude CLI)로 시트를 재판독해 점수·이벤트·실제 팀명을 정밀 보정
- 모든 검수 이력은 qa_audit_log.json에 기록(중복 검수 방지)
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, REPO)

PG_DSN = os.environ.get(
    "DATABASE_URL",
    "postgresql://postgres:HoopStat2026!PgSql@8.230.7.212:5432/postgres?sslmode=require",
)
os.environ["DATABASE_URL"] = PG_DSN

import db
import claude_sprint_analyzer as csa
import swarm_video_helper as svh

QA_LOG_PATH = os.path.join(REPO, "qa_audit_log.json")
TMP_ROOT = r"D:\hoopstat_tmp_qa" if os.path.exists("D:\\") else os.path.join(REPO, "tmp_qa")

MALFORMED_PATTERNS = [
    r"\d+경기", r"\d+강", r"\d+게임", r"^\d+학년$", r"^\d+위$", r"^[AB]조$",
    r"결승", r"준결승", r"예선", r"Final", r"Prelim", r"School", r"^ddd$",
    r"_\d{6}$", r"^New$", r"^An$", r"^on$",
]


def _is_malformed_team(name: str) -> bool:
    s = (name or "").strip()
    if len(s) <= 1:
        return True
    for pat in MALFORMED_PATTERNS:
        if re.search(pat, s, re.IGNORECASE):
            return True
    return False


def _load_qa_log() -> dict:
    if os.path.exists(QA_LOG_PATH):
        try:
            with open(QA_LOG_PATH, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"audited_game_ids": [], "fixed": [], "skipped": []}


def _save_qa_log(data: dict):
    with open(QA_LOG_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def find_anomalies(audited_ids: set[int], limit: int = 30) -> list[dict]:
    conn = db.get_connection()
    rows = conn.execute(
        """
        SELECT g.id, g.tournament, g.game_date, g.category, g.team_a, g.team_b,
               g.youtube_url, g.youtube_id,
               COALESCE(g.score_a_official, 0), COALESCE(g.score_b_official, 0),
               (SELECT COALESCE(MAX(e.source), '') FROM events e WHERE e.game_id = g.id) AS src,
               (SELECT COUNT(*) FROM events e WHERE e.game_id = g.id) AS ev_cnt
        FROM games g
        WHERE COALESCE(g.youtube_id, '') != ''
        ORDER BY g.id DESC
        LIMIT 600
        """
    ).fetchall()
    conn.close()

    out = []
    for r in rows:
        gid = int(r[0])
        if gid in audited_ids:
            continue
        cat = str(r[3] or "")
        ta, tb = str(r[4] or ""), str(r[5] or "")
        sa, sb = int(r[8] or 0), int(r[9] or 0)
        src = str(r[10] or "")
        ev_cnt = int(r[11] or 0)
        if "교차검수" in src:
            continue

        reasons = []
        tot = sa + sb
        if cat == "3x3":
            if tot < 4 or ev_cnt < 6:
                reasons.append(f"low_score_3x3({sa}:{sb})")
        else:
            if tot < 15 or ev_cnt < 10:
                reasons.append(f"low_score_5v5({sa}:{sb})")
        if _is_malformed_team(ta) or _is_malformed_team(tb):
            reasons.append(f"malformed_team({ta} vs {tb})")

        if reasons:
            out.append({
                "game_id": gid,
                "tournament": r[1],
                "game_date": r[2],
                "category": cat,
                "team_a": ta,
                "team_b": tb,
                "youtube_url": r[6],
                "youtube_id": r[7],
                "score_a": sa,
                "score_b": sb,
                "orig_source": src,
                "ev_cnt": ev_cnt,
                "reasons": reasons,
            })
            if len(out) >= limit:
                break
    return out


def _cross_analyze_claude(game: dict, sheets: list[dict]) -> dict | None:
    paths_txt = "\n".join(f"- {s['path']} ({s['start_sec']}s ~ {s['end_sec']}s)" for s in sheets)
    rule_note = "3x3 농구: 외곽 2점, 안쪽 1점, 자유투 1점" if game["category"] == "3x3" else "5대5 농구: 2점, 3점, 자유투"
    prompt = (
        f"너는 HoopStat 교차검수(Cross-AI QA) 전담 분석관이다.\n"
        f"기존 AI({game['orig_source']}) 분석에서 이상치({', '.join(game['reasons'])})가 감지된 경기다.\n"
        f"아래 프레임 시트를 Read 도구로 직접 정밀 판독하라.\n"
        f"- 대회: {game['tournament']} | 종별: {game['category']} | {rule_note}\n"
        f"- 기존 팀명: A=\"{game['team_a']}\" / B=\"{game['team_b']}\"\n"
        f"- 시트 목록:\n{paths_txt}\n"
        f"[지침]\n"
        f"1. 화면의 점수판/유니폼/배너에서 실제 팀명이 확인되면 clean_team_a, clean_team_b에 깔끔한 실제 팀명을 적어라(확인 불가 시 기존 팀명 유지).\n"
        f"2. 전광판·점수판이 없는 일반 촬영 경기라도 스킵하지 말고 코트 위 실제 슛·득점·리바운드·어시스트·스틸·블록·파울을 촘촘히 직접 판독하라.\n"
        f"3. team 필드는 반드시 clean_team_a 또는 clean_team_b와 정확히 일치시켜라.\n"
        f"4. 다른 설명 없이 아래 JSON 객체 하나만 출력:\n"
        f'{{"clean_team_a":"{game["team_a"]}","clean_team_b":"{game["team_b"]}","events":[{{"timestamp_sec":120,"team":"{game["team_a"]}","jersey_no":"10","event_type":"2점","memo":"레이업"}}]}}'
    )
    try:
        r = subprocess.run(
            ["claude.cmd", "-p", "--no-session-persistence", "--allowedTools", "Read"],
            input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace",
            cwd=REPO, timeout=240,
        )
    except subprocess.TimeoutExpired:
        return None
    raw = (r.stdout or "").strip()
    m = re.search(r"\{[\s\S]*\"events\"[\s\S]*\}", raw)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


def _cross_analyze_codex(game: dict, sheets: list[dict], model: str = "gpt-6.3-astra") -> dict | None:
    rule_note = "3x3 농구: 외곽 2점, 안쪽 1점, 자유투 1점" if game["category"] == "3x3" else "5대5 농구: 2점, 3점, 자유투"
    prompt = (
        f"너는 HoopStat 교차검수(Cross-AI QA) 전담 분석관이다.\n"
        f"기존 AI({game['orig_source']}) 분석에서 이상치({', '.join(game['reasons'])})가 감지된 경기다.\n"
        f"- 대회: {game['tournament']} | 종별: {game['category']} | {rule_note}\n"
        f"- 기존 팀명: A=\"{game['team_a']}\" / B=\"{game['team_b']}\"\n"
        f"1. 화면의 점수판/유니폼에서 실제 팀명이 확인되면 clean_team_a, clean_team_b에 깔끔한 실제 팀명을 적어라.\n"
        f"2. 점수판 없는 경기라도 코트 위 실제 슛·득점·리바운드·어시스트·스틸·파울을 직접 판독하라.\n"
        f"3. team 필드는 반드시 clean_team_a 또는 clean_team_b와 정확히 일치시켜라.\n"
        f"4. 다른 설명 없이 아래 JSON 객체 하나만 출력:\n"
        f'{{"clean_team_a":"{game["team_a"]}","clean_team_b":"{game["team_b"]}","events":[{{"timestamp_sec":120,"team":"{game["team_a"]}","jersey_no":"10","event_type":"2점","memo":"레이업"}}]}}'
    )
    cmd = ["codex.cmd", "exec", "-m", model, "-s", "read-only", "-C", REPO]
    for sp in sheets:
        cmd.extend(["-i", sp["path"]])
    cmd.append("-")
    try:
        r = subprocess.run(
            cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=240,
        )
    except subprocess.TimeoutExpired:
        return None
    raw = (r.stdout or "").strip()
    if "usage limit" in (raw + " " + (r.stderr or "")).lower():
        return None
    m = re.search(r"\{[\s\S]*\"events\"[\s\S]*\}", raw)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


def _apply_qa_update(game: dict, clean_a: str, clean_b: str, events: list[dict], qa_source: str) -> tuple[int, int, int]:
    pts_map = {"1점": 1, "2점": 2, "3점": 3, "자유투": 1}
    merged = []
    seen = set()
    for ev in events:
        if not isinstance(ev, dict):
            continue
        ts = int(ev.get("timestamp_sec") or 0)
        tm = str(ev.get("team") or clean_a).strip()
        if tm not in (clean_a, clean_b):
            if tm == game["team_a"]:
                tm = clean_a
            elif tm == game["team_b"]:
                tm = clean_b
            else:
                tm = clean_a
        jno = str(ev.get("jersey_no") or "미상").strip()
        et = str(ev.get("event_type") or "").strip()
        if not et:
            continue
        key = (ts // 4, tm, jno, et)
        if key in seen:
            continue
        seen.add(key)
        merged.append((tm, jno, et, ts, str(ev.get("memo") or "")[:80]))

    score_a = sum(pts_map.get(et, 0) for tm, _, et, _, _ in merged if tm == clean_a)
    score_b = sum(pts_map.get(et, 0) for tm, _, et, _, _ in merged if tm == clean_b)
    old_tot = game["score_a"] + game["score_b"]
    new_tot = score_a + score_b
    team_changed = (clean_a != game["team_a"] or clean_b != game["team_b"])

    # 기존보다 점수가 확실히 개선되었거나, 팀명이 정정된 경우에만 DB 업데이트
    if new_tot <= old_tot and not team_changed:
        return old_tot, game["ev_cnt"], 0

    conn = db.get_connection()
    cur = conn.cursor()
    for tname in (clean_a, clean_b):
        cur.execute(
            "INSERT OR IGNORE INTO teams (team_name, category, region_sido, region_sigungu) VALUES (?, ?, '전국', '미지정')",
            (tname, game["category"]),
        )
    if new_tot > old_tot and len(merged) >= 6:
        cur.execute("DELETE FROM events WHERE game_id=?", (game["game_id"],))
        for tm, jno, et, ts, memo in merged:
            cur.execute(
                "INSERT OR IGNORE INTO players (team_name, jersey_no, real_name, is_name_public) VALUES (?, ?, '', 1)",
                (tm, jno),
            )
            pid = cur.execute("SELECT id FROM players WHERE team_name=? AND jersey_no=?", (tm, jno)).fetchone()[0]
            cur.execute(
                "INSERT INTO events (game_id, player_id, event_type, points, timestamp_sec, memo, source) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (game["game_id"], pid, et, pts_map.get(et, 0), ts, memo, qa_source),
            )
        cur.execute(
            "UPDATE games SET team_a=?, team_b=?, score_a_official=?, score_b_official=? WHERE id=?",
            (clean_a, clean_b, score_a, score_b, game["game_id"]),
        )
    elif team_changed:
        cur.execute(
            "UPDATE games SET team_a=?, team_b=? WHERE id=?",
            (clean_a, clean_b, game["game_id"]),
        )
    conn.commit()
    conn.close()
    return score_a, score_b, len(merged)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-games", type=int, default=20)
    ap.add_argument("--sleep-sec", type=int, default=45)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    qlog = _load_qa_log()
    audited = set(qlog.get("audited_game_ids", []))
    anomalies = find_anomalies(audited, limit=args.max_games)
    print(f"=== [Cross-AI QA] 이상치 탐지: {len(anomalies)}경기 (기검수 {len(audited)}경기 제외) ===", flush=True)
    if args.dry_run:
        for g in anomalies[:15]:
            print(f"  game#{g['game_id']} | {g['team_a']} vs {g['team_b']} ({g['category']}) | {g['score_a']}:{g['score_b']} ({g['ev_cnt']}건) | orig={g['orig_source']} | {g['reasons']}")
        return

    os.makedirs(TMP_ROOT, exist_ok=True)
    fixed_cnt = 0
    for g in anomalies:
        gid = g["game_id"]
        orig = (g["orig_source"] or "").lower()
        # 원 분석 AI와 반드시 다른 AI 선택!
        use_claude = ("codex" in orig) or ("gpt" in orig)
        qa_ai = "Claude CLI 교차검수" if use_claude else "Codex GPT-6.3-Astra 교차검수"
        print(f"[QA] game#{gid} {g['team_a']} vs {g['team_b']} ({g['score_a']}:{g['score_b']}, orig={g['orig_source']}) -> {qa_ai}", flush=True)

        work_dir = os.path.join(TMP_ROOT, f"qa_{gid}_{g['youtube_id']}")
        mp4 = csa._download_mp4(g["youtube_url"], work_dir)
        if not mp4:
            shutil.rmtree(work_dir, ignore_errors=True)
            print(f"  ⚠️ [QA] game#{gid} 다운로드 실패 -> 보류", flush=True)
            time.sleep(args.sleep_sec)
            continue

        sheets = svh._extract_hd_2x2_sheets(mp4, work_dir, interval_sec=12)
        try:
            os.remove(mp4)
        except Exception:
            pass
        if len(sheets) < 2:
            shutil.rmtree(work_dir, ignore_errors=True)
            audited.add(gid)
            qlog["audited_game_ids"] = sorted(audited)
            _save_qa_log(qlog)
            continue

        all_events = []
        clean_a, clean_b = g["team_a"], g["team_b"]
        for b in range(0, min(len(sheets), 16), 4):
            batch = sheets[b : b + 4]
            res = _cross_analyze_claude(g, batch) if use_claude else _cross_analyze_codex(g, batch)
            if not res and not use_claude:
                # Codex 한도 시 Claude CLI로 폴백
                res = _cross_analyze_claude(g, batch)
                qa_ai = "Claude CLI 교차검수"
            if isinstance(res, dict):
                ca = str(res.get("clean_team_a") or "").strip()
                cb = str(res.get("clean_team_b") or "").strip()
                if ca and not _is_malformed_team(ca):
                    clean_a = ca
                if cb and not _is_malformed_team(cb):
                    clean_b = cb
                all_events.extend(res.get("events") or [])

        shutil.rmtree(work_dir, ignore_errors=True)
        sa, sb, ev_n = _apply_qa_update(g, clean_a, clean_b, all_events, "HoopStat AI 영상분석")
        audited.add(gid)
        qlog["audited_game_ids"] = sorted(audited)
        if ev_n > 0 or clean_a != g["team_a"] or clean_b != g["team_b"]:
            fixed_cnt += 1
            qlog["fixed"].append({
                "game_id": gid, "old": f"{g['team_a']} vs {g['team_b']} ({g['score_a']}:{g['score_b']})",
                "new": f"{clean_a} vs {clean_b} ({sa}:{sb}, {ev_n}건)", "qa_ai": qa_ai,
            })
            print(f"  ✅ [QA 보정 #{fixed_cnt}] game#{gid} {clean_a} vs {clean_b} | {g['score_a']}:{g['score_b']} -> {sa}:{sb} ({ev_n}건)", flush=True)
        else:
            qlog["skipped"].append({"game_id": gid, "reason": "no_improvement"})
            print(f"  ℹ️ [QA 유지] game#{gid} 기존 데이터 유지", flush=True)
        _save_qa_log(qlog)
        time.sleep(args.sleep_sec)

    print(f"=== [Cross-AI QA] 완료: 총 {fixed_cnt}경기 보정 ===", flush=True)


if __name__ == "__main__":
    main()
