# -*- coding: utf-8 -*-
"""
HoopStat 1단계 구조 개선: 사전 집계(Pre-Aggregated) 요약 테이블 생성기
- 53만 건 events를 매번 GROUP BY 하지 않고, player_summary_cache / team_summary_cache 테이블에
  시즌별(all, 2026, 2025, 2024) 통계를 미리 계산해 저장합니다.
"""
import json
import os
import sys
import time

REPO = r"C:\Users\seoji\.gemini\antigravity\scratch\hoopstat"
sys.path.insert(0, REPO)
import db


def rebuild_all():
    t0 = time.time()
    # 1) GitHub 100MB 제한 준수(2단계 Cloud SQL 이전 전까지)를 위해 핵심 all + 2026만 초경량 JSON으로 사전 집계
    period_batches = {}
    for period, s_filter in [("all", "전체"), ("2026", "2026")]:
        rows = db.get_player_stats_summary(
            include_unknown=True,
            sort_by="득점순",
            rank_mode="평균",
            season_filter=s_filter,
        )
        period_batches[period] = [
            (
                period,
                int(r["player_id"]),
                r.get("category") or "",
                r.get("region_sido") or "",
                r.get("team_name") or "",
                r.get("name_display") or "",
                int(r.get("games_played") or 0),
                int(r.get("total_pts") or 0),
                float(r.get("ppg") or 0),
                int(r.get("reb") or 0),
                float(r.get("rpg") or 0),
                int(r.get("ast") or 0),
                float(r.get("apg") or 0),
                int(r.get("stl") or 0),
                float(r.get("spg") or 0),
                float(r.get("eff") or 0),
                float(r.get("eff_pg") or 0),
                json.dumps(r, ensure_ascii=False, separators=(",", ":")),
            )
            for r in rows
        ]
        print(f"  [계산 완료] period={period}: {len(rows):,d}명", flush=True)

    t_rows = db.get_team_rankings()
    t_batch = [
        (
            t["team_name"],
            t.get("category") or "",
            t.get("region_sido") or "",
            int(t.get("games") or 0),
            int(t.get("wins") or 0),
            float(t.get("win_rate") or 0),
            json.dumps(t, ensure_ascii=False),
        )
        for t in t_rows
    ]
    print(f"  [계산 완료] team_summary_cache: {len(t_batch):,d}팀", flush=True)

    # 2) 단일 빠른 트랜잭션으로 일괄 저장
    conn = db.get_connection()
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS player_summary_cache (
            period TEXT NOT NULL,
            player_id INTEGER NOT NULL,
            category TEXT,
            region_sido TEXT,
            team_name TEXT,
            name_display TEXT,
            games_played INTEGER DEFAULT 0,
            total_pts INTEGER DEFAULT 0,
            ppg REAL DEFAULT 0,
            reb INTEGER DEFAULT 0,
            rpg REAL DEFAULT 0,
            ast INTEGER DEFAULT 0,
            apg REAL DEFAULT 0,
            stl INTEGER DEFAULT 0,
            spg REAL DEFAULT 0,
            eff REAL DEFAULT 0,
            eff_pg REAL DEFAULT 0,
            payload_json TEXT NOT NULL,
            PRIMARY KEY (period, player_id)
        )
        """
    )
    cur.execute("CREATE INDEX IF NOT EXISTS idx_psc_period_cat ON player_summary_cache(period, category)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_psc_period_ppg ON player_summary_cache(period, ppg DESC)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_psc_period_pts ON player_summary_cache(period, total_pts DESC)")

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS team_summary_cache (
            team_name TEXT PRIMARY KEY,
            category TEXT,
            region_sido TEXT,
            games INTEGER DEFAULT 0,
            wins INTEGER DEFAULT 0,
            win_rate REAL DEFAULT 0,
            payload_json TEXT NOT NULL
        )
        """
    )
    cur.execute("CREATE INDEX IF NOT EXISTS idx_tsc_cat ON team_summary_cache(category, win_rate DESC)")

    cur.execute("DELETE FROM player_summary_cache")
    total_p = 0
    for period, batch in period_batches.items():
        cur.executemany(
            """INSERT OR REPLACE INTO player_summary_cache
               (period, player_id, category, region_sido, team_name, name_display,
                games_played, total_pts, ppg, reb, rpg, ast, apg, stl, spg, eff, eff_pg, payload_json)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            batch,
        )
        total_p += len(batch)

    cur.execute("DELETE FROM team_summary_cache")
    cur.executemany(
        """INSERT OR REPLACE INTO team_summary_cache
           (team_name, category, region_sido, games, wins, win_rate, payload_json)
           VALUES (?,?,?,?,?,?,?)""",
        t_batch,
    )
    cur.execute("ANALYZE")
    conn.commit()
    conn.execute("VACUUM")
    conn.close()
    sz = round(os.path.getsize(db.DB_PATH) / 1048576, 2)
    print(f"=== 사전 집계 완료 ({round(time.time()-t0, 2)}초) | 총 선수행 {total_p:,d} | DB 크기 {sz} MB ===", flush=True)


if __name__ == "__main__":
    rebuild_all()
