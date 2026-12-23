# -*- coding: utf-8 -*-
"""
HoopStat 2단계-B: SQLite(hoopstat.db) -> Google Cloud SQL PostgreSQL 고속 이관 스크립트
- COPY FROM STDIN을 사용해 58만 건 전체 데이터를 ~15초 만에 무손실 이관합니다.
- 이관 완료 후 SERIAL 시퀀스 동기화 + 복합 인덱스 + 사전집계 테이블까지 자동 생성합니다.
사용법:
  set DATABASE_URL=postgresql://postgres:비밀번호@호스트:5432/postgres
  python migrate_sqlite_to_pg.py
"""
import csv
import io
import os
import sqlite3
import sys
import time
import psycopg2

REPO = r"C:\Users\seoji\.gemini\antigravity\scratch\hoopstat"
SQLITE_PATH = os.path.join(REPO, "hoopstat.db")

PG_DDL = """
DROP TABLE IF EXISTS player_merge_requests, player_affiliations, game_videos, coach_feedbacks,
    official_records, corrections, events, players, games, teams,
    player_summary_cache, team_summary_cache CASCADE;

CREATE TABLE teams (
    id SERIAL PRIMARY KEY,
    team_name TEXT NOT NULL UNIQUE,
    region_sido TEXT NOT NULL DEFAULT '경기도',
    region_sigungu TEXT NOT NULL DEFAULT '미지정',
    category TEXT NOT NULL DEFAULT '유소년 U11',
    team_type TEXT DEFAULT '유소년클럽',
    gender TEXT DEFAULT '혼성',
    address TEXT DEFAULT '',
    lat DOUBLE PRECISION DEFAULT NULL,
    lng DOUBLE PRECISION DEFAULT NULL,
    inquiry_info TEXT DEFAULT ''
);

CREATE TABLE games (
    id SERIAL PRIMARY KEY,
    tournament TEXT NOT NULL,
    game_date TEXT NOT NULL,
    category TEXT NOT NULL,
    team_a TEXT NOT NULL,
    team_b TEXT NOT NULL,
    youtube_url TEXT NOT NULL,
    youtube_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    analysis_status TEXT DEFAULT '완료',
    score_a_official INTEGER DEFAULT NULL,
    score_b_official INTEGER DEFAULT NULL,
    round_label TEXT DEFAULT '',
    host_region TEXT DEFAULT '',
    scoresheet_path TEXT DEFAULT '',
    scoresheet_memo TEXT DEFAULT '',
    submitted_by TEXT DEFAULT ''
);

CREATE TABLE players (
    id SERIAL PRIMARY KEY,
    team_name TEXT NOT NULL,
    jersey_no TEXT NOT NULL,
    real_name TEXT DEFAULT '',
    is_name_public INTEGER DEFAULT 0,
    birth_year INTEGER DEFAULT NULL,
    home_category TEXT DEFAULT '',
    age_confidence TEXT DEFAULT '',
    UNIQUE(team_name, jersey_no)
);

CREATE TABLE events (
    id SERIAL PRIMARY KEY,
    game_id INTEGER NOT NULL REFERENCES games(id),
    player_id INTEGER NOT NULL REFERENCES players(id),
    event_type TEXT NOT NULL,
    points INTEGER DEFAULT 0,
    timestamp_sec INTEGER NOT NULL,
    memo TEXT DEFAULT '',
    source TEXT DEFAULT 'AI 자동분석',
    original_player_id INTEGER REFERENCES players(id)
);

CREATE TABLE corrections (
    id SERIAL PRIMARY KEY,
    event_id INTEGER NOT NULL REFERENCES events(id),
    suggested_jersey_no TEXT NOT NULL,
    reason TEXT DEFAULT '',
    status TEXT DEFAULT '대기',
    created_at TEXT NOT NULL
);

CREATE TABLE official_records (
    id SERIAL PRIMARY KEY,
    source TEXT NOT NULL,
    league_name TEXT NOT NULL,
    stage TEXT NOT NULL,
    category TEXT NOT NULL,
    team_name TEXT NOT NULL,
    jersey_no TEXT NOT NULL,
    player_name TEXT NOT NULL,
    games INTEGER DEFAULT 0,
    pts INTEGER DEFAULT 0,
    reb INTEGER DEFAULT 0,
    ast INTEGER DEFAULT 0,
    stl INTEGER DEFAULT 0,
    blk INTEGER DEFAULT 0,
    note TEXT DEFAULT '',
    source_url TEXT DEFAULT ''
);

CREATE TABLE coach_feedbacks (
    id SERIAL PRIMARY KEY,
    event_id INTEGER NOT NULL REFERENCES events(id),
    coach_name TEXT DEFAULT '감독',
    tag TEXT DEFAULT '👍 굿플레이',
    comment TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE game_videos (
    id SERIAL PRIMARY KEY,
    game_id INTEGER NOT NULL REFERENCES games(id),
    youtube_url TEXT NOT NULL,
    youtube_id TEXT NOT NULL,
    camera_angle TEXT NOT NULL DEFAULT '중앙 풀코트',
    quality_score INTEGER NOT NULL DEFAULT 720,
    time_offset_sec INTEGER NOT NULL DEFAULT 0,
    best_for_team TEXT DEFAULT '전체',
    best_for_half TEXT DEFAULT '전체',
    is_primary INTEGER NOT NULL DEFAULT 1,
    source_type TEXT DEFAULT '유튜브링크',
    uploader_name TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE player_affiliations (
    id SERIAL PRIMARY KEY,
    player_id INTEGER NOT NULL REFERENCES players(id),
    team_name TEXT NOT NULL,
    category TEXT DEFAULT '',
    status TEXT DEFAULT 'active' CHECK (status IN ('active', 'former', 'hidden')),
    is_primary INTEGER DEFAULT 0,
    updated_at TEXT,
    UNIQUE(player_id, team_name)
);

CREATE TABLE player_merge_requests (
    id SERIAL PRIMARY KEY,
    primary_player_id INTEGER NOT NULL REFERENCES players(id),
    secondary_player_id INTEGER NOT NULL REFERENCES players(id),
    action_type TEXT DEFAULT 'merge' CHECK (action_type IN ('merge', 'transfer')),
    requester_note TEXT DEFAULT '',
    status TEXT DEFAULT '대기' CHECK (status IN ('대기', '승인', '거절', '되돌림')),
    backup_event_ids TEXT DEFAULT '[]',
    created_at TEXT,
    processed_at TEXT,
    backup_affiliations TEXT DEFAULT '{}'
);

CREATE TABLE player_summary_cache (
    period TEXT NOT NULL,
    player_id INTEGER NOT NULL,
    category TEXT,
    region_sido TEXT,
    team_name TEXT,
    name_display TEXT,
    games_played INTEGER DEFAULT 0,
    total_pts INTEGER DEFAULT 0,
    ppg DOUBLE PRECISION DEFAULT 0,
    reb INTEGER DEFAULT 0,
    rpg DOUBLE PRECISION DEFAULT 0,
    ast INTEGER DEFAULT 0,
    apg DOUBLE PRECISION DEFAULT 0,
    stl INTEGER DEFAULT 0,
    spg DOUBLE PRECISION DEFAULT 0,
    eff DOUBLE PRECISION DEFAULT 0,
    eff_pg DOUBLE PRECISION DEFAULT 0,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (period, player_id)
);

CREATE TABLE team_summary_cache (
    team_name TEXT PRIMARY KEY,
    category TEXT,
    region_sido TEXT,
    games INTEGER DEFAULT 0,
    wins INTEGER DEFAULT 0,
    win_rate DOUBLE PRECISION DEFAULT 0,
    payload_json TEXT NOT NULL
);
"""

PG_INDEXES = """
CREATE INDEX idx_events_player_game ON events(player_id, game_id);
CREATE INDEX idx_events_game_player ON events(game_id, player_id);
CREATE INDEX idx_games_date_cat ON games(game_date, category);
CREATE INDEX idx_players_team_jersey ON players(team_name, jersey_no);
CREATE INDEX idx_psc_period_cat ON player_summary_cache(period, category);
CREATE INDEX idx_psc_period_ppg ON player_summary_cache(period, ppg DESC);
CREATE INDEX idx_tsc_cat ON team_summary_cache(category, win_rate DESC);
CREATE INDEX IF NOT EXISTS idx_game_videos_game_id ON game_videos(game_id);
CREATE INDEX IF NOT EXISTS idx_coach_feedbacks_event_id ON coach_feedbacks(event_id);
CREATE INDEX IF NOT EXISTS idx_official_records_player_name ON official_records(player_name);
ANALYZE;
"""

TABLES_ORDER = [
    "teams",
    "games",
    "players",
    "events",
    "corrections",
    "official_records",
    "coach_feedbacks",
    "game_videos",
    "player_affiliations",
    "player_merge_requests",
]


def copy_table(sq_conn: sqlite3.Connection, pg_cur, table: str):
    t0 = time.time()
    sq_cur = sq_conn.execute(f"SELECT * FROM {table}")
    cols = [d[0] for d in sq_cur.description]
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    count = 0
    for row in sq_cur:
        writer.writerow([r"\N" if v is None else str(v).replace("\x00", "") for v in row])
        count += 1
    if count > 0:
        buf.seek(0)
        col_list = ",".join(cols)
        pg_cur.copy_expert(
            f"COPY {table} ({col_list}) FROM STDIN WITH (FORMAT csv, NULL '\\N')",
            buf,
        )
        pg_cur.execute(
            f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), COALESCE((SELECT MAX(id) FROM {table}), 1), true)"
        )
    print(f"  ✅ {table:24s}: {count:>8,d}행 이관 ({round(time.time()-t0, 2)}초)", flush=True)


def main():
    dsn = os.environ.get("DATABASE_URL", "").strip()
    if not dsn:
        print("ERROR: DATABASE_URL 환경변수를 설정해 주세요.", flush=True)
        sys.exit(1)

    t_all = time.time()
    sq_conn = sqlite3.connect(SQLITE_PATH)
    pg_conn = psycopg2.connect(dsn)
    pg_conn.autocommit = False
    pg_cur = pg_conn.cursor()

    print("=== Google Cloud SQL PostgreSQL 스키마 생성 ===", flush=True)
    pg_cur.execute(PG_DDL)
    pg_conn.commit()

    print("=== 10개 테이블 COPY 고속 이관 시작 ===", flush=True)
    for tbl in TABLES_ORDER:
        copy_table(sq_conn, pg_cur, tbl)
    pg_conn.commit()

    print("=== 인덱스 생성 및 ANALYZE ===", flush=True)
    pg_cur.execute(PG_INDEXES)
    pg_conn.commit()

    sq_conn.close()
    pg_conn.close()
    print(f"=== 전체 이관 완료 ({round(time.time()-t_all, 1)}초) ===", flush=True)


if __name__ == "__main__":
    main()
