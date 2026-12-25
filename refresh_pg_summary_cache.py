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

    # W1: TRUNCATE 대신 DELETE 를 쓴다. TRUNCATE 는 테이블 전체 잠금을 잡아, 재집계가 끝날 때까지 순위 조회가 멈추고
    #     중간에 끊기면 사이트가 빈 순위표를 본다. DELETE + COPY 는 한 트랜잭션이라 커밋 순간까지 방문자는 옛 집계를 그대로 본다.
    cur.execute("DELETE FROM player_summary_cache")
    cur.execute("DELETE FROM team_summary_cache")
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


def refresh_all() -> bool:
    """자동 수집(auto_stats_sync.sync_all) 뒤에 불리는 재집계 진입점. 실제로 재집계를 돌렸으면 True.

    안전장치 두 가지를 모두 통과해야 돈다(둘 중 하나라도 아니면 아무것도 하지 않고 False):
      1) DATABASE_URL 환경변수가 설정돼 있다 — 로컬·테스트 실행이 main() 의 기본 접속 주소로 운영 DB에 붙지 않게 한다.
      2) HOOPSTAT_AUTO_REFRESH_SUMMARY=1 — 웹 서버 프로세스 안에서 전체 재집계(수십 초, 메모리 수백 MB)를 돌려도 되는지는
         운영 환경(인스턴스 메모리, 프록시 60초 제한)에 달려 있어 기본값은 꺼 둔다.
    꺼져 있을 때는 지금까지처럼 이 스크립트를 직접 실행해 갱신한다:  python refresh_pg_summary_cache.py
    """
    if not os.environ.get("DATABASE_URL", "").strip():
        return False
    if os.environ.get("HOOPSTAT_AUTO_REFRESH_SUMMARY", "").strip() != "1":
        return False
    main()
    return True


if __name__ == "__main__":
    main()
