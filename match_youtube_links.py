# -*- coding: utf-8 -*-
"""
미분석 기록지 경기(youtube_id가 비어있는 경기)에 campaign_video_queue.json의
실제 유튜브 풀영상 직통 링크를 정밀 매칭(양팀명 + 연도 일치)으로 자동 연결한다 (비용 0원).
"""
import json
import os
import re
import sqlite3

REPO = r"C:\Users\seoji\.gemini\antigravity\scratch\hoopstat"
DB_PATH = os.path.join(REPO, "hoopstat.db")
QUEUE_PATH = os.path.join(REPO, "campaign_video_queue.json")


def _norm(name: str) -> str:
    s = re.sub(r"\s+", "", (name or "").lower())
    s = re.sub(r"(초등학교|중학교|고등학교|대학교)", lambda m: m.group(0)[0], s)
    s = re.sub(r"\([^)]*\)|\[[^\]]*\]", "", s)
    s = re.sub(r"(농구교실|농구클럽|스포츠클럽|주니어|유소년|바스켓볼|클럽|팀)$", "", s)
    s = re.sub(r"u\d+$", "", s)
    return s.strip()


def _extract_year(item: dict) -> str:
    up = str(item.get("upload_date") or "")
    if len(up) >= 4 and up[:4].isdigit():
        return up[:4]
    m = re.search(r"(202[0-6])", item.get("title") or "")
    return m.group(1) if m else ""


def main():
    with open(QUEUE_PATH, encoding="utf-8") as f:
        q = json.load(f)

    # 유튜브 영상 제목 정규화 인덱스 구축
    yt_entries = []
    for x in q:
        vid = (x.get("youtube_id") or "").strip()
        title = (x.get("title") or "").strip()
        if not vid or not title:
            continue
        tnorm = _norm(title)
        yt_entries.append({
            "youtube_id": vid,
            "youtube_url": x.get("youtube_url") or f"https://www.youtube.com/watch?v={vid}",
            "title": title,
            "tnorm": tnorm,
            "year": _extract_year(x),
            "cat": x.get("default_cat") or "",
        })

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    rows = cur.execute(
        "SELECT id, tournament, game_date, category, team_a, team_b FROM games WHERE COALESCE(youtube_id, '') = ''"
    ).fetchall()

    matched = 0
    samples = []
    for r in rows:
        na, nb = _norm(r["team_a"]), _norm(r["team_b"])
        # 오매칭 방지를 위해 양팀명 모두 3글자 이상(또는 2글자 학교명)만 허용
        if len(na) < 3 or len(nb) < 3 or na == nb:
            continue
        g_year = str(r["game_date"] or "")[:4]
        best = None
        for y in yt_entries:
            if na in y["tnorm"] and nb in y["tnorm"]:
                if y["year"] == g_year:
                    best = y
                    break
                if not best and not y["year"]:
                    best = y
        if best:
            cur.execute(
                "UPDATE games SET youtube_url=?, youtube_id=? WHERE id=?",
                (best["youtube_url"], best["youtube_id"], r["id"]),
            )
            matched += 1
            if len(samples) < 8:
                samples.append((r["id"], r["team_a"], r["team_b"], best["title"][:45], best["youtube_id"]))

    conn.commit()
    total_with_yt = cur.execute("SELECT COUNT(*) FROM games WHERE COALESCE(youtube_id, '') != ''").fetchone()[0]
    conn.close()
    print(f"정밀 제목 매칭으로 신규 직통 유튜브 링크 연결: +{matched}경기 | 전체 유튜브 직통 연결 경기: {total_with_yt}경기")
    for s in samples:
        print("  예시:", s)


if __name__ == "__main__":
    main()
