# -*- coding: utf-8 -*-
"""
미분석 기록지 경기(youtube_id가 비어있는 경기)에 campaign_video_queue.json의
실제 유튜브 풀영상 링크를 팀명+연도 매칭으로 자동 연결한다 (비용 0원).
"""
import json
import os
import re
import sqlite3
import sys

REPO = r"C:\Users\seoji\.gemini\antigravity\scratch\hoopstat"
sys.path.insert(0, REPO)
import claude_sprint_analyzer as csa

DB_PATH = os.path.join(REPO, "hoopstat.db")
QUEUE_PATH = os.path.join(REPO, "campaign_video_queue.json")


def _norm(name: str) -> str:
    s = re.sub(r"\s+", "", (name or "").lower())
    s = re.sub(r"(초등학교|중학교|고등학교|대학교)", lambda m: m.group(0)[0], s)
    s = re.sub(r"\([^)]*\)|\[[^\]]*\]", "", s)
    s = re.sub(r"(농구교실|농구클럽|스포츠클럽|주니어|유소년|바스켓볼|클럽|팀)$", "", s)
    return s.strip()


def main():
    with open(QUEUE_PATH, encoding="utf-8") as f:
        q = json.load(f)

    # 1) 큐에서 (norm_a, norm_b) 쌍 및 제목 인덱스 구축
    pair_map: dict[frozenset[str], list[dict]] = {}
    parsed_items = []
    for x in q:
        m = csa.parse_match_meta_clean(x)
        if not m:
            continue
        na, nb = _norm(m["team_a"]), _norm(m["team_b"])
        if len(na) < 2 or len(nb) < 2 or na == nb:
            continue
        key = frozenset([na, nb])
        pair_map.setdefault(key, []).append(m)
        parsed_items.append((na, nb, m))

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    rows = cur.execute(
        "SELECT id, tournament, game_date, category, team_a, team_b FROM games WHERE COALESCE(youtube_id, '') = ''"
    ).fetchall()

    matched = 0
    for r in rows:
        na, nb = _norm(r["team_a"]), _norm(r["team_b"])
        if len(na) < 2 or len(nb) < 2:
            continue
        g_year = str(r["game_date"] or "")[:4]
        cands = pair_map.get(frozenset([na, nb])) or []
        best = None
        for c in cands:
            if str(c["game_date"])[:4] == g_year:
                best = c
                break
        if not best and cands:
            best = cands[0]
        if best:
            cur.execute(
                "UPDATE games SET youtube_url=?, youtube_id=? WHERE id=?",
                (best["youtube_url"], best["youtube_id"], r["id"]),
            )
            matched += 1

    conn.commit()
    total_with_yt = cur.execute("SELECT COUNT(*) FROM games WHERE COALESCE(youtube_id, '') != ''").fetchone()[0]
    conn.close()
    print(f"신규 유튜브 링크 자동 연결: +{matched}경기 | 전체 유튜브 연결 경기: {total_with_yt}경기")


if __name__ == "__main__":
    main()
