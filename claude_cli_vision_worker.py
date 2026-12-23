# -*- coding: utf-8 -*-
"""
HoopStat Claude CLI (claude.cmd) 비전 병렬 영상 분석 워커
- swarm_video_helper.py와 동일한 원자적 락(swarm_claimed_ids.json)으로 중복 없이 경기를 가져옴
- D:\\hoopstat_tmp_sprint\\<yt_id>\\ 시트를 claude.cmd -p --no-session-persistence --allowedTools Read로 판독 후 Cloud SQL PostgreSQL에 적재
- 유료 API 비용 0원, 점수판 없는 경기도 코트 장면 직접 판독, 비농구 영상 자동 스킵
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.abspath(__file__))
HELPER = os.path.join(REPO, "swarm_video_helper.py")


def _run_helper(args: list[str]) -> dict:
    try:
        r = subprocess.run(
            [sys.executable, HELPER] + args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=REPO,
            timeout=300,
        )
    except subprocess.TimeoutExpired:
        return {"status": "TIMEOUT", "raw": "helper timed out after 300s"}
    out = (r.stdout or "").strip()
    for line in reversed(out.splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                return json.loads(line)
            except Exception:
                pass
    return {"status": "ERROR", "raw": (out + " " + (r.stderr or ""))[-400:]}


def _analyze_batch_claude(meta: dict, sheet_paths: list[dict]) -> tuple[bool, list[dict]]:
    rule_note = (
        "3x3 농구: 외곽 2점, 2점선 안쪽 1점, 자유투 1점"
        if "3x3" in str(meta.get("category", ""))
        else "5대5 농구: 2점, 3점, 자유투"
    )
    paths_txt = "\n".join(
        f"- {s['path']} ({s['start_sec']}s ~ {s['end_sec']}s)" for s in sheet_paths
    )
    prompt = (
        f"아래 농구 경기 프레임 시트 이미지들을 Read 도구로 직접 읽고 주요 이벤트를 JSON으로 추출해줘.\n"
        f"- 대회: {meta['tournament']} | 종별: {meta['category']} | {rule_note}\n"
        f"- 팀 A: {meta['team_a']} / 팀 B: {meta['team_b']}\n"
        f"- 시트 목록:\n{paths_txt}\n"
        f"- 만약 농구 경기가 아닌 영상(배구/족구/축구/풋살/피구/인터뷰 등)이면 {{\"non_basketball\": true, \"events\": []}} 만 출력.\n"
        f"- 중요: 전광판·방송 점수판 오버레이가 없는 일반 캠코더 촬영 농구 경기라도 절대 스킵하지 말고, 코트 위 실제 슛·득점·리바운드·어시스트·스틸·블록·파울 장면을 직접 판독해 빠짐없이 기록할 것.\n"
        f"- team은 반드시 \"{meta['team_a']}\" 또는 \"{meta['team_b']}\"만 사용, jersey_no는 숫자 문자열(안 보이면 \"미상\"), timestamp_sec는 타일 좌상단의 정수 초.\n"
        f"- event_type: 2점, 2점실패, 3점, 3점실패, 자유투, 자유투실패, 리바운드, 어시스트, 스틸, 블록, 턴오버, 파울 (3x3는 1점, 2점, 자유투).\n"
        f"- 다른 설명 없이 아래 JSON 객체 하나만 출력:\n"
        f'{{"non_basketball":false,"events":[{{"timestamp_sec":120,"team":"{meta["team_a"]}","jersey_no":"10","event_type":"2점","memo":"골밑 레이업"}}]}}'
    )
    cmd = ["claude.cmd", "-p", "--no-session-persistence", "--allowedTools", "Read"]
    try:
        r = subprocess.run(
            cmd,
            input=prompt,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=REPO,
            timeout=240,
        )
    except subprocess.TimeoutExpired:
        return False, []
    raw = (r.stdout or "").strip()
    m = re.search(r"\{[\s\S]*\"events\"[\s\S]*\}", raw)
    if not m:
        return False, []
    try:
        obj = json.loads(m.group(0))
        if isinstance(obj, dict):
            return bool(obj.get("non_basketball")), obj.get("events", [])
    except Exception:
        pass
    return False, []


def _zoom_pass2_claude(meta: dict, zoom_path: str, items: list[dict]) -> dict[str, str]:
    """2차 4x4 확대 선명화 시트에서 미상 이벤트의 선수 등번호만 정밀 판독한다."""
    items_txt = "\n".join(
        f"- #{it['slot']} ({it['team']} / {it['event_type']} / {it.get('memo','')[:30]})"
        for it in items
    )
    prompt = (
        f"아래 4x4 확대·선명화 시트 이미지({zoom_path})를 Read 도구로 읽고, 각 칸(#0~#{len(items)-1})에서 "
        f"해당 플레이를 수행한 선수의 유니폼 등번호(숫자)만 정밀 판독해줘.\n"
        f"- 팀 A: {meta['team_a']} / 팀 B: {meta['team_b']}\n"
        f"- 판독 대상:\n{items_txt}\n"
        f"- 확실히 보이는 숫자만 적고, 여전히 안 보이면 \"미상\"으로 유지(추측 금지).\n"
        f"- 다른 설명 없이 아래 JSON 객체 하나만 출력:\n"
        f'{{"jerseys":{{"0":"10","1":"미상"}}}}'
    )
    cmd = ["claude.cmd", "-p", "--no-session-persistence", "--allowedTools", "Read"]
    try:
        r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=REPO, timeout=180)
    except subprocess.TimeoutExpired:
        return {}
    raw = (r.stdout or "").strip()
    m = re.search(r"\{[\s\S]*\"jerseys\"[\s\S]*\}", raw)
    if not m:
        return {}
    try:
        obj = json.loads(m.group(0))
        return obj.get("jerseys", {}) if isinstance(obj, dict) else {}
    except Exception:
        return {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--worker", default="claude-cli-1")
    ap.add_argument("--max-games", type=int, default=80)
    ap.add_argument("--sleep-sec", type=int, default=20)
    args = ap.parse_args()

    print(f"=== [{args.worker}] Claude CLI 비전 병렬 워커 시작 (최대 {args.max_games}경기) ===", flush=True)
    done = 0
    for _ in range(args.max_games):
        res = _run_helper(["claim", "--worker", args.worker])
        st = res.get("status")
        if st == "EMPTY":
            print(f"[{args.worker}] 대기 큐 소진 -> 정상 종료", flush=True)
            break
        if st not in ("READY", "CLAIMED"):
            raw = str(res.get("raw") or res)
            print(f"[{args.worker}] claim 실패({st}): {raw[:200]}", flush=True)
            time.sleep(args.sleep_sec)
            continue

        meta_path = res["meta_path"]
        meta = res["meta"]
        sheets = res.get("sheets") or []
        print(f"[{args.worker}] 분석 시작: {meta['team_a']} vs {meta['team_b']} ({meta['category']}, 시트 {len(sheets)}장)", flush=True)

        all_events = []
        is_non_bb = False
        for b in range(0, len(sheets), 4):
            batch = sheets[b : b + 4]
            non_bb, evs = _analyze_batch_claude(meta, batch)
            if non_bb and b == 0:
                is_non_bb = True
                break
            all_events.extend(evs)

        if is_non_bb:
            _run_helper(["skip", "--meta", meta_path, "--reason", "non_basketball"])
            print(f"  ⏭️ [{args.worker}] 비농구 영상 스킵: {meta['team_a']} vs {meta['team_b']}", flush=True)
            time.sleep(10)
            continue

        ev_path = os.path.join(os.path.dirname(meta_path), "claude_cli_events.json")
        with open(ev_path, "w", encoding="utf-8") as f:
            json.dump({"events": all_events}, f, ensure_ascii=False)

        # 2차 등번호 확대 판독 (1차에서 '미상'이 2건 이상이면 4x4 확대 시트 1장으로 등번호 복구)
        zres = _run_helper(["zoom_pass2", "--meta", meta_path, "--events", ev_path])
        if zres.get("status") == "OK" and zres.get("count", 0) >= 2:
            jmap = _zoom_pass2_claude(meta, zres["zoom_path"], zres.get("items") or [])
            recovered = 0
            for it in zres.get("items") or []:
                new_j = str(jmap.get(str(it["slot"])) or "").strip()
                if re.fullmatch(r"\d{1,2}", new_j):
                    all_events[it["event_idx"]]["jersey_no"] = new_j
                    recovered += 1
            if recovered > 0:
                with open(ev_path, "w", encoding="utf-8") as f:
                    json.dump({"events": all_events}, f, ensure_ascii=False)
                print(f"  🔍 [{args.worker}] 2차 등번호 확대 판독: 미상 {zres['count']}건 중 {recovered}건 복구!", flush=True)

        cres = _run_helper(["commit", "--meta", meta_path, "--events", ev_path, "--source", "HoopStat AI 영상분석"])
        if cres.get("status") == "COMMITTED":
            done += 1
            print(f"  ✅ [{args.worker} #{done}] game#{cres['game_id']} {cres['match']} ({cres['category']}) | {cres['score']} | {cres['events']}건", flush=True)
        else:
            print(f"  ⚠️ [{args.worker}] commit 결과: {cres}", flush=True)

        time.sleep(args.sleep_sec)

    print(f"=== [{args.worker}] 종료: 총 {done}경기 Cloud SQL 적재 완료 ===", flush=True)


if __name__ == "__main__":
    main()
