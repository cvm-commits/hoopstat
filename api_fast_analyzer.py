"""
HoopStat Gemini API (YouTube URL 직통 · 3구간 병렬) 초고속·고정밀 경기 분석기
- 로컬 영상 다운로드 0초: 유튜브 URL + start_offset/end_offset으로 3구간 동시 병렬 직통 호출
- $10(또는 지정 예산) 하드 리밋 안전장치 + 경기당 소요시간·토큰·원화 비용 자동 계산 및 기록
"""
import concurrent.futures
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from google import genai
from google.genai import types

sys.path.insert(0, r"C:\Users\seoji\.gemini\antigravity\scratch\hoopstat")
import db

PRICE_INPUT_PER_M = 0.30
PRICE_OUTPUT_PER_M = 2.50
LOG_PATH = r"C:\Users\seoji\.gemini\antigravity\scratch\hoopstat\api_usage_log.json"


def _get_api_key() -> str:
    key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not key and os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                key, _ = winreg.QueryValueEx(k, "GEMINI_API_KEY")
        except Exception:
            pass
    if not key:
        raise RuntimeError("GEMINI_API_KEY 환경변수가 설정되지 않았습니다.")
    return key


def _get_yt_duration(youtube_url: str) -> int:
    """다운로드 0바이트로 유튜브 영상 전체 길이(초)만 조회한다."""
    try:
        r = subprocess.run(
            ["yt-dlp", "--print", "duration", youtube_url],
            capture_output=True,
            text=True,
            timeout=25,
        )
        val = (r.stdout or "").strip().splitlines()[0]
        return int(float(val))
    except Exception:
        return 2700


def _load_usage_log() -> dict:
    if os.path.exists(LOG_PATH):
        with open(LOG_PATH, encoding="utf-8") as f:
            return json.load(f)
    return {"total_usd": 0.0, "total_games": 0, "runs": []}


def _save_usage_log(data: dict):
    with open(LOG_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _analyze_chunk(
    api_key: str,
    youtube_url: str,
    team_a: str,
    team_b: str,
    category: str,
    start_sec: int,
    end_sec: int,
    part_idx: int,
    total_parts: int,
    model_name: str = "gemini-3.8-flash",
    fps: float = 1.0,
) -> dict:
    """유튜브 URL의 특정 시간 구간(start_sec ~ end_sec)만 직통 분석한다."""
    client = genai.Client(api_key=api_key)
    is_3x3 = ("3x3" in category.lower())
    rule_note = (
        "이 경기는 **3x3 농구**입니다! 안쪽(아크 내) 득점은 '1점', 바깥(외곽) 득점은 '2점', 자유투는 '자유투'(1점)로 기록하세요."
        if is_3x3
        else "이 경기는 5대5 농구입니다. 2점, 3점, 자유투(1점)로 기록하세요."
    )
    prompt = f"""이 농구 경기 유튜브 영상의 Part {part_idx}/{total_parts} ({start_sec}초 ~ {end_sec}초 구간)를 정밀 분석해 주세요.
- 종별: {category}
- 팀 A: {team_a} / 팀 B: {team_b}
- 득점 규칙: {rule_note}

[중요 규칙]
1. 중계 점수판의 좌/우 팀 배치를 반드시 확인하고, 이 구간 시작 점수(`start_score_a`, `start_score_b`)와 구간 종료 시점 점수(`end_score_a`, `end_score_b`)를 정확히 적으세요.
2. 이 구간에서 일어난 **모든 득점(2점, 3점, 자유투)**을 절대 빠뜨리지 말고 기록하세요. 득점 합계가 구간 점수 증가분과 일치해야 합니다.
3. 주요 비득점 플레이(2점실패, 3점실패, 자유투실패, 리바운드, 어시스트, 스틸, 블록, 턴오버, 파울)도 기록하세요.
4. `timestamp_sec`는 **원본 전체 영상 기준 초(정수)**로 기록하세요 (반드시 {start_sec} ~ {end_sec} 사이, 실제 슛/플레이 순간).
5. `team`은 반드시 "{team_a}" 또는 "{team_b}"만 사용하세요. `jersey_no`는 숫자 문자열(안 보이면 "미상").

반드시 아래 JSON만 출력하세요:
{{
  "start_score_a": 0, "start_score_b": 0,
  "end_score_a": 0, "end_score_b": 0,
  "events": [
    {{"timestamp_sec": {start_sec + 30}, "team": "{team_a}", "jersey_no": "10", "event_type": "2점", "memo": "1Q 오른쪽 돌파 레이업"}}
  ]
}}"""

    resp = client.models.generate_content(
        model=model_name,
        contents=types.Content(
            parts=[
                types.Part(
                    file_data=types.FileData(file_uri=youtube_url),
                    video_metadata=types.VideoMetadata(
                        start_offset=f"{start_sec}s",
                        end_offset=f"{end_sec}s",
                        fps=fps,
                    ),
                ),
                types.Part(text=prompt),
            ]
        ),
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.1,
        ),
    )
    usage = resp.usage_metadata
    in_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
    out_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
    raw = (resp.text or "").strip()
    m = re.search(r"\{.*\}", raw, re.S)
    parsed = json.loads(m.group(0) if m else raw)

    # 혹시 로컬 초(0~chunk_len)로 반환된 경우 start_sec 자동 보정
    evs = parsed.get("events", [])
    chunk_len = end_sec - start_sec
    if start_sec > 60 and evs:
        max_ts = max(int(e.get("timestamp_sec", 0) or 0) for e in evs)
        if max_ts <= chunk_len + 30:
            for e in evs:
                e["timestamp_sec"] = int(e.get("timestamp_sec", 0) or 0) + start_sec

    return {
        "part_idx": part_idx,
        "in_tok": in_tok,
        "out_tok": out_tok,
        "parsed": parsed,
    }


def analyze_game_parallel(
    game_id: int,
    model_name: str = "gemini-3.8-flash",
    fps: float = 1.0,
    n_parts: int = 4,
) -> dict:
    """1경기를 3구간 동시 병렬 직통 분석하고 hoopstat.db에 적재한다."""
    api_key = _get_api_key()
    conn = db.get_connection()
    g = conn.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
    conn.close()
    if not g:
        raise ValueError(f"Game #{game_id} not found")

    url = g["youtube_url"]
    ta, tb, cat = g["team_a"], g["team_b"], g["category"]
    t0 = time.time()
    dur = _get_yt_duration(url)
    step = (dur // n_parts) + 1
    ranges = [(i * step, min(dur, (i + 1) * step), i + 1) for i in range(n_parts) if i * step < dur - 15]

    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(ranges)) as ex:
        futs = [
            ex.submit(_analyze_chunk, api_key, url, ta, tb, cat, ss, ee, idx, len(ranges), model_name, fps)
            for ss, ee, idx in ranges
        ]
        for f in concurrent.futures.as_completed(futs):
            results.append(f.result())

    results.sort(key=lambda x: x["part_idx"])
    elapsed = round(time.time() - t0, 1)
    in_tok = sum(r["in_tok"] for r in results)
    out_tok = sum(r["out_tok"] for r in results)
    cost_usd = round((in_tok / 1_000_000) * PRICE_INPUT_PER_M + (out_tok / 1_000_000) * PRICE_OUTPUT_PER_M, 4)
    cost_krw = int(round(cost_usd * 1400))

    last_p = results[-1]["parsed"]
    sa = int(last_p.get("end_score_a", 0) or 0)
    sb = int(last_p.get("end_score_b", 0) or 0)

    # 모든 구간 이벤트 병합 & 중복 제거
    merged = []
    seen = set()
    valid_teams = {ta, tb}
    for r in results:
        for ev in r["parsed"].get("events", []):
            tname = str(ev.get("team", "")).strip()
            if tname not in valid_teams:
                continue
            ts = int(ev.get("timestamp_sec", 0) or 0)
            etype = str(ev.get("event_type", "2점")).strip()
            jno = str(ev.get("jersey_no") or "미상").strip()
            if jno in ("", "?"):
                jno = "미상"
            sig = (ts, tname, jno, etype)
            if sig in seen:
                continue
            seen.add(sig)
            merged.append((ts, tname, jno, etype, str(ev.get("memo", ""))))

    merged.sort(key=lambda x: x[0])

    # DB 적재
    conn = db.get_connection()
    conn.execute("DELETE FROM events WHERE game_id = ?", (game_id,))
    conn.execute(
        "UPDATE games SET analysis_status = '완료', score_a_official = ?, score_b_official = ? WHERE id = ?",
        (sa, sb, game_id),
    )
    conn.commit()
    conn.close()

    for ts, tname, jno, etype, memo in merged:
        db.add_event(game_id, tname, jno, etype, ts, memo, source="Gemini API 3구간 병렬분석")

    # 실제 DB 합계 확인
    conn = db.get_connection()
    srows = conn.execute(
        "SELECT p.team_name, COALESCE(SUM(e.points),0) FROM events e JOIN players p ON e.player_id=p.id WHERE e.game_id=? GROUP BY p.team_name",
        (game_id,),
    ).fetchall()
    conn.close()
    smap = {r[0]: r[1] for r in srows}
    got_a, got_b = smap.get(ta, 0), smap.get(tb, 0)

    # 사용량 로그 누적
    log = _load_usage_log()
    log["total_usd"] = round(log["total_usd"] + cost_usd, 4)
    log["total_games"] += 1
    log["runs"].append({
        "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "game_id": game_id,
        "match": f"{ta} {sa}:{sb} {tb}",
        "db_sum": f"{got_a}:{got_b}",
        "elapsed_sec": elapsed,
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "cost_usd": cost_usd,
        "cost_krw": cost_krw,
        "events": len(merged),
    })
    _save_usage_log(log)

    return {
        "game_id": game_id,
        "match": f"{ta} vs {tb}",
        "category": cat,
        "official": f"{sa}:{sb}",
        "db_sum": f"{got_a}:{got_b}",
        "events": len(merged),
        "elapsed_sec": elapsed,
        "cost_usd": cost_usd,
        "cost_krw": cost_krw,
    }


if __name__ == "__main__":
    gids = [int(x) for x in sys.argv[1:]]
    budget = 9.9
    spent = 0.0
    for gid in gids:
        if spent >= budget:
            print(f"[STOP] 예산 ${budget:.2f} 도달")
            break
        print(f"Running Game #{gid}...")
        out = analyze_game_parallel(gid)
        spent += out["cost_usd"]
        print(
            f"  ✅ #{out['game_id']} {out['match']} ({out['category']}) | {out['elapsed_sec']}초 | "
            f"공식 {out['official']} / DB합계 {out['db_sum']} | {out['events']}건 | "
            f"${out['cost_usd']:.4f} ({out['cost_krw']}원) | 세션누적 ${spent:.4f}"
        )
    # 분석 종료 후 공식 KBA/NextBounce 엘리트 로스터 자동 매칭 실행
    try:
        import sync_elite_rosters
        sync_elite_rosters.main()
    except Exception as e:
        print(f"[WARN] 엘리트 로스터 자동 매칭 스킵: {e}")
