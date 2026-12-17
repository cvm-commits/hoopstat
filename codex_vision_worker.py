# -*- coding: utf-8 -*-
"""
HoopStat Codex (GPT-6.3-Astra) 비전 병렬 영상 분석 워커
- swarm_video_helper.py와 동일한 원자적 락(swarm_claimed_ids.json)으로 중복 없이 경기를 가져옴
- D:\hoopstat_tmp_sprint\<yt_id>\ 시트를 codex.cmd exec -m gpt-6.3-astra -i <시트>로 판독 후 Cloud SQL PostgreSQL에 적재
- 경기 완료 즉시 임시 시트 삭제 (C드라이브 사용 0바이트), 봇 제한 방지를 위해 경기당 20초 간격 유지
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


def _analyze_batch_codex(meta: dict, sheet_paths: list[str], model: str) -> list[dict]:
    rule_note = "3x3 농구: 외곽 2점, 2점선 안쪽 1점, 자유투 1점" if "3x3" in str(meta.get("category", "")) else "5대5 농구: 2점, 3점, 자유투"
    prompt = (
        f"첨부된 농구 경기 프레임 시트(타일 좌상단에 MM:SS (초s) 표기)를 보고 주요 이벤트를 JSON으로 추출해줘.\n"
        f"- 대회: {meta['tournament']} | 종별: {meta['category']} | {rule_note}\n"
        f"- 팀 A: {meta['team_a']} / 팀 B: {meta['team_b']}\n"
        f"- 중요: 전광판·방송 점수판 오버레이가 없는 일반 캠코더 촬영 경기라도 절대 스킵하지 말고, 코트 위 실제 슛·득점·리바운드·어시스트·스틸·블록·파울 장면을 직접 판독해 빠짐없이 기록할 것.\n"
        f"- team은 반드시 \"{meta['team_a']}\" 또는 \"{meta['team_b']}\"만 사용, jersey_no는 숫자 문자열(안 보이면 \"미상\").\n"
        f"- event_type: 2점, 2점실패, 3점, 3점실패, 자유투, 자유투실패, 리바운드, 어시스트, 스틸, 블록, 턴오버, 파울 (3x3는 1점, 2점, 자유투).\n"
        f"- 다른 설명 없이 아래 JSON 객체 하나만 출력:\n"
        f'{{"events":[{{"timestamp_sec":120,"team":"{meta["team_a"]}","jersey_no":"10","event_type":"2점","memo":"골밑 레이업"}}]}}'
    )
    cmd = ["codex.cmd", "exec", "-m", model, "-s", "read-only", "-C", REPO]
    for sp in sheet_paths:
        p = sp["path"] if isinstance(sp, dict) else str(sp)
        cmd.extend(["-i", p])
    cmd.append("-")

    r = subprocess.run(
        cmd,
        input=prompt,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=240,
    )
    raw = (r.stdout or "").strip()
    err = (r.stderr or "").strip()
    if "usage limit" in (raw + " " + err).lower():
        raise RuntimeError("CODEX_USAGE_LIMIT: " + (err or raw)[-200:])
    m = re.search(r"\{[\s\S]*\"events\"[\s\S]*\}", raw)
    if not m:
        return []
    try:
        obj = json.loads(m.group(0))
        return obj.get("events", []) if isinstance(obj, dict) else []
    except Exception:
        return []


def _zoom_pass2_codex(meta: dict, zoom_path: str, items: list[dict], model: str) -> dict[str, str]:
    """2차 4x4 확대 선명화 시트에서 미상 이벤트의 선수 등번호만 정밀 판독한다."""
    items_txt = "\n".join(
        f"- #{it['slot']} ({it['team']} / {it['event_type']} / {it.get('memo','')[:30]})"
        for it in items
    )
    prompt = (
        f"첨부된 4x4 확대·선명화 시트 이미지의 각 칸(#0~#{len(items)-1})에서 "
        f"해당 플레이를 수행한 선수의 유니폼 등번호(숫자)만 정밀 판독해줘.\n"
        f"- 팀 A: {meta['team_a']} / 팀 B: {meta['team_b']}\n"
        f"- 판독 대상:\n{items_txt}\n"
        f"- 확실히 보이는 숫자만 적고, 여전히 안 보이면 \"미상\"으로 유지(추측 금지).\n"
        f"- 다른 설명 없이 아래 JSON 객체 하나만 출력:\n"
        f'{{"jerseys":{{"0":"10","1":"미상"}}}}'
    )
    cmd = ["codex.cmd", "exec", "-m", model, "-s", "read-only", "-C", REPO, "-i", zoom_path, "-"]
    try:
        r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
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
    ap.add_argument("--worker", default="codex-63-1")
    ap.add_argument("--model", default="gpt-6.3-astra")
    ap.add_argument("--max-games", type=int, default=20)
    ap.add_argument("--sleep-sec", type=int, default=20)
    args = ap.parse_args()

    print(f"=== [{args.worker}] Codex {args.model} 비전 병렬 워커 시작 (최대 {args.max_games}경기) ===", flush=True)
    done = 0
    bot_blocks = 0
    for i in range(args.max_games):
        res = _run_helper(["claim", "--worker", args.worker])
        st = res.get("status")
        if st == "EMPTY":
            print(f"[{args.worker}] 대기 큐 소진 -> 정상 종료", flush=True)
            break
        if st not in ("READY", "CLAIMED"):
            raw = str(res.get("raw") or res)
            print(f"[{args.worker}] claim 실패({st}): {raw[:200]}", flush=True)
            if "bot" in raw.lower() or "429" in raw.lower():
                bot_blocks += 1
                if bot_blocks >= 2:
                    print(f"[{args.worker}] 유튜브 봇 제한 감지 -> 안전 중단", flush=True)
                    break
            time.sleep(args.sleep_sec)
            continue

        bot_blocks = 0
        meta_path = res["meta_path"]
        meta = res["meta"]
        sheets = res.get("sheets") or []
        print(f"[{args.worker}] 분석 시작: {meta['team_a']} vs {meta['team_b']} ({meta['category']}, 시트 {len(sheets)}장)", flush=True)

        all_events = []
        # 4장씩 배치로 Codex 비전에 전달 (5시간 사용량 한도 도달 시 리셋 시각까지 자동 대기 후 재개!)
        b = 0
        while b < len(sheets):
            batch = sheets[b : b + 4]
            try:
                evs = _analyze_batch_codex(meta, batch, args.model)
                all_events.extend(evs)
                b += 4
            except RuntimeError as e:
                if "CODEX_USAGE_LIMIT" in str(e):
                    wait_sec = 3600
                    m_t = re.search(r"try again at (\d{1,2}):(\d{2})\s*(AM|PM)", str(e), re.IGNORECASE)
                    if m_t:
                        from datetime import datetime, timedelta
                        hh, mm, apm = int(m_t.group(1)), int(m_t.group(2)), m_t.group(3).upper()
                        if apm == "PM" and hh != 12:
                            hh += 12
                        elif apm == "AM" and hh == 12:
                            hh = 0
                        now = datetime.now()
                        target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
                        if target <= now:
                            target += timedelta(days=1)
                        wait_sec = max(180, int((target - now).total_seconds()) + 180)
                    print(f"  ⏳ [{args.worker}] Codex 5시간 한도 감지 -> {wait_sec//60}분 자동 대기 후 이어서 재개합니다 ({e})", flush=True)
                    time.sleep(wait_sec)
                    continue
                raise

        ev_path = os.path.join(os.path.dirname(meta_path), "codex_events.json")
        with open(ev_path, "w", encoding="utf-8") as f:
            json.dump({"events": all_events}, f, ensure_ascii=False)

        # 2차 등번호 확대 판독 (1차에서 '미상'이 2건 이상이면 4x4 확대 시트 1장으로 등번호 복구)
        zres = _run_helper(["zoom_pass2", "--meta", meta_path, "--events", ev_path])
        if zres.get("status") == "OK" and zres.get("count", 0) >= 2:
            jmap = _zoom_pass2_codex(meta, zres["zoom_path"], zres.get("items") or [], args.model)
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
