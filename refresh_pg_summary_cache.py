# -*- coding: utf-8 -*-
"""
Cloud SQL PostgreSQL 직접 집계 갱신기
- 66시간 무인 분석기(task-3254)가 Cloud SQL PostgreSQL에 실시간 적재한 신규 경기들을
  player_summary_cache / team_summary_cache에 반영해 https://hoopstat.web.app 순위표에 즉시 노출한다.
"""
import csv
import io
import json
import os
import sys
import time
import psycopg2

REPO = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, REPO)
import db


def main():
    dsn = os.environ.get(
        "DATABASE_URL",
        "postgresql://postgres:HoopStat2026!PgSql@8.230.7.212:5432/postgres?sslmode=require",
    ).strip()
    os.environ["DATABASE_URL"] = dsn
    t0 = time.time()

    pg = psycopg2.connect(dsn)
    cur = pg.cursor()
    cur.execute("SELECT COUNT(*) FROM games")
    g_cnt = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM players")
    p_cnt = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM events")
    e_cnt = cur.fetchone()[0]
    print(f"=== Cloud SQL 현재 규모: {g_cnt:,d}경기 · {p_cnt:,d}명 · {e_cnt:,d}건 ===", flush=True)

    p_buf = io.StringIO()
    pw = csv.writer(p_buf, lineterminator="\n")
    tot_p = 0
    # 시즌 목록은 KST 올해부터 3개 연도를 자동으로 잡는다(2027년이 되면 2027 시즌 집계가 자동 생성).
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    _cur_yr = _dt.now(_tz(_td(hours=9))).year
    _seasons = [str(y) for y in range(_cur_yr, max(2024, _cur_yr - 3) - 1, -1)]  # 2026 → 2026·2025·2024
    for period, sf in [("all", "전체")] + [(y, y) for y in _seasons]:
        rows = db.get_player_stats_summary(include_unknown=True, sort_by="득점순", rank_mode="평균", season_filter=sf)
        for r in rows:
            pw.writerow([
                period, int(r["player_id"]), r.get("category") or "", r.get("region_sido") or "",
                r.get("team_name") or "", r.get("name_display") or "",
                int(r.get("games_played") or 0), int(r.get("total_pts") or 0), float(r.get("ppg") or 0),
                int(r.get("reb") or 0), float(r.get("rpg") or 0), int(r.get("ast") or 0), float(r.get("apg") or 0),
                int(r.get("stl") or 0), float(r.get("spg") or 0), float(r.get("eff") or 0), float(r.get("eff_pg") or 0),
                json.dumps(r, ensure_ascii=False, separators=(",", ":")),
            ])
            tot_p += 1
        print(f"  [PG 집계] period={period}: {len(rows):,d}명", flush=True)

    t_rows = db.get_team_rankings()
    t_buf = io.StringIO()
    tw = csv.writer(t_buf, lineterminator="\n")
    for t in t_rows:
        tw.writerow([
            t["team_name"], t.get("category") or "", t.get("region_sido") or "",
            int(t.get("games") or 0), int(t.get("wins") or 0), float(t.get("win_rate") or 0),
            json.dumps(t, ensure_ascii=False, separators=(",", ":")),
        ])

    cur.execute("TRUNCATE TABLE player_summary_cache, team_summary_cache")
    p_buf.seek(0)
    cur.copy_expert(
        "COPY player_summary_cache (period,player_id,category,region_sido,team_name,name_display,games_played,total_pts,ppg,reb,rpg,ast,apg,stl,spg,eff,eff_pg,payload_json) FROM STDIN WITH (FORMAT csv)",
        p_buf,
    )
    t_buf.seek(0)
    cur.copy_expert(
        "COPY team_summary_cache (team_name,category,region_sido,games,wins,win_rate,payload_json) FROM STDIN WITH (FORMAT csv)",
        t_buf,
    )
    cur.execute("ANALYZE player_summary_cache; ANALYZE team_summary_cache;")
    pg.commit()
    pg.close()
    print(f"=== Cloud SQL 사전 집계 갱신 완료: 선수 {tot_p:,d}행 · 팀 {len(t_rows):,d}행 ({round(time.time()-t0, 1)}초) ===", flush=True)


if __name__ == "__main__":
    main()
