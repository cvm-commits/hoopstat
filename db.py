# -*- coding: utf-8 -*-
"""
농구 전적 검색 앱(HoopStat) 데이터베이스 모듈
- 경기, 팀(지역/종별 포함), 선수(등번호+이름), 스탯 이벤트, 수정 제안 관리
- 선수별 / 팀별 / 지역별 랭킹 집계 쿼리 제공
"""

import json
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hoopstat.db")


def get_connection():
    """DATABASE_URL이 있으면 Google Cloud SQL(PostgreSQL), 없으면 로컬 SQLite 연결을 반환한다."""
    if os.environ.get("DATABASE_URL", "").strip():
        import pg_adapter
        return pg_adapter.PgCompatConnection()
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA cache_size = -64000")
    conn.execute("PRAGMA mmap_size = 134217728")
    conn.execute("PRAGMA temp_store = MEMORY")
    return conn


def extract_youtube_id(url: str) -> str:
    """유튜브 URL에서 11자리 영상 ID를 추출한다."""
    patterns = [
        r"(?:v=)([0-9A-Za-z_-]{11})",
        r"(?:youtu\.be/)([0-9A-Za-z_-]{11})",
        r"(?:youtube\.com/live/)([0-9A-Za-z_-]{11})",
        r"(?:youtube\.com/embed/)([0-9A-Za-z_-]{11})",
    ]
    for pattern in patterns:
        match = re.search(pattern, url or "")
        if match:
            return match.group(1)
    return ""


# ---- W1: 영상 주소 엄격 검증 (회원이 입력한 글자를 그대로 저장·출력하지 않는다 → 스크립트 삽입 차단) ----
_YT_ID_RE = re.compile(r"^[0-9A-Za-z_-]{11}$")
_YT_HOSTS = frozenset({
    "youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
    "youtu.be", "www.youtu.be", "youtube-nocookie.com", "www.youtube-nocookie.com",
})
_YT_PATH_ID_RE = re.compile(r"^/(?:live|embed|shorts|v)/([0-9A-Za-z_-]{11})/?$")
_YT_SHORT_PATH_RE = re.compile(r"^/([0-9A-Za-z_-]{11})/?$")
_URL_UNSAFE_RE = re.compile(r"[\s\x00-\x1f\x7f\"'<>`\\{}|^]")
VIDEO_QUALITY_CHOICES = (360, 480, 720, 1080, 1440, 2160)


def is_valid_youtube_id(value) -> bool:
    """유튜브 영상 ID 형식(영문·숫자·_·- 11자)인지."""
    return isinstance(value, str) and bool(_YT_ID_RE.match(value))


def canonical_youtube_url(youtube_id) -> str:
    """검증된 11자 ID로만 조립한 표준 주소. ID가 형식에 맞지 않으면 빈 문자열."""
    return f"https://www.youtube.com/watch?v={youtube_id}" if is_valid_youtube_id(youtube_id) else ""


def parse_youtube_url(url) -> str:
    """http:// 또는 https:// 로 시작하는 유튜브 주소일 때만 11자 영상 ID를 돌려준다.
    javascript:·data: 같은 다른 스킴, 유튜브가 아닌 호스트, 따옴표·꺾쇠·공백·제어문자가 섞인 문자열은 모두 '' 로 거절한다.
    (주소창에서 복사하다 스킴이 빠진 'youtu.be/…', 'www.youtube.com/…' 는 https:// 를 붙여 같은 검사를 거친다.)"""
    from urllib.parse import parse_qs, urlsplit

    s = str(url or "").strip()
    if not s or len(s) > 300 or _URL_UNSAFE_RE.search(s):
        return ""
    if not re.match(r"^https?://", s, re.I):
        if re.match(r"^(?:www\.|m\.|music\.)?(?:youtube\.com|youtu\.be|youtube-nocookie\.com)/", s, re.I):
            s = "https://" + s
        else:
            return ""
    try:
        parts = urlsplit(s)
        host = (parts.hostname or "").lower()
        if parts.scheme.lower() not in ("http", "https") or parts.username or parts.password or host not in _YT_HOSTS:
            return ""
        if parts.port not in (None, 80, 443):
            return ""
    except ValueError:
        return ""
    path = parts.path or "/"
    if host.endswith("youtu.be"):
        m = _YT_SHORT_PATH_RE.match(path)
        return m.group(1) if m else ""
    m = _YT_PATH_ID_RE.match(path)
    if m:
        return m.group(1)
    if path.rstrip("/") == "/watch":
        vid = (parse_qs(parts.query).get("v") or [""])[0]
        return vid if is_valid_youtube_id(vid) else ""
    return ""


def safe_youtube_url(url, youtube_id="") -> str:
    """공개 응답에 실어도 안전한 영상 주소. 저장된 값이 엄격 검사를 통과하면(ID가 주어지면 그 ID와도 같으면) 그대로,
    아니면 youtube_id 로 표준 주소를 다시 조립한다. 둘 다 안 되면 빈 문자열(= 화면이 링크를 그리지 않는다)."""
    vid = youtube_id if is_valid_youtube_id(youtube_id) else ""
    s = str(url or "").strip()
    parsed = parse_youtube_url(s)
    if parsed and (not vid or parsed == vid) and re.match(r"^https?://", s, re.I):
        return s
    return canonical_youtube_url(vid or parsed)


# 팀 전적 집계 규칙 판 번호. 2 = 점수 없는 경기(0:0 분석 대기)를 전적에서 뺀 판.
# get_team_rankings 가 각 행에 rec_v 로 싣는다 → 서버가 사전 집계 테이블(team_summary_cache)의 옛 판 행을 알아보고 쓰지 않는다.
TEAM_RECORD_VERSION = 2


def is_unscored_game(score_a_official, score_b_official, event_pts_a, event_pts_b) -> bool:
    """점수가 아직 없는 경기(분석 대기·일정만 등록)인지. 화면에 보여 줄 점수(resolve_display_score)가 0:0 이면 True.
    - 양 팀 이벤트 득점 합이 모두 0이고, 공식 점수가 한 칸이라도 비어 있거나(null) 0:0 자리표시값일 때다.
    - 실제 동점(36:36, 8:8)이나 공식 점수만 있는 경기는 False → 전적(승·패·무)에 그대로 들어간다.
    농구에 0:0 경기는 없으므로 이런 경기는 전적·경기 수·평균 득점·참가 대회 수에 넣지 않는다(가짜 무승부 방지)."""
    return resolve_display_score(event_pts_a, event_pts_b, score_a_official, score_b_official) == (0, 0)


def init_db():
    """테이블 생성 및 기존 DB 자동 마이그레이션(PostgreSQL 운영 모드에서는 사전 생성 스키마 사용)."""
    if os.environ.get("DATABASE_URL", "").strip():
        return
    conn = get_connection()
    try:
        cur = conn.cursor()

        # 1. 팀 정보 테이블 (지역·종별 랭킹용)
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS teams (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                team_name TEXT NOT NULL UNIQUE,
                region_sido TEXT NOT NULL DEFAULT '경기도',
                region_sigungu TEXT NOT NULL DEFAULT '미지정',
                category TEXT NOT NULL DEFAULT '유소년 U11'
            )
            """
        )

        # 2. 경기 정보 테이블
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS games (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tournament TEXT NOT NULL,
                game_date TEXT NOT NULL,
                category TEXT NOT NULL,
                team_a TEXT NOT NULL,
                team_b TEXT NOT NULL,
                youtube_url TEXT NOT NULL,
                youtube_id TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )

        # 3. 선수 테이블
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS players (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                team_name TEXT NOT NULL,
                jersey_no TEXT NOT NULL,
                real_name TEXT DEFAULT '',
                is_name_public INTEGER DEFAULT 1,
                UNIQUE(team_name, jersey_no)
            )
            """
        )

        # 4. 스탯 이벤트 테이블
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                game_id INTEGER NOT NULL,
                player_id INTEGER NOT NULL,
                event_type TEXT NOT NULL,
                points INTEGER DEFAULT 0,
                timestamp_sec INTEGER NOT NULL,
                memo TEXT DEFAULT '',
                source TEXT DEFAULT 'AI 자동분석',
                FOREIGN KEY (game_id) REFERENCES games(id),
                FOREIGN KEY (player_id) REFERENCES players(id)
            )
            """
        )

        # 5. 학부모·코치 수정 제안 테이블
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS corrections (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id INTEGER NOT NULL,
                suggested_jersey_no TEXT NOT NULL,
                reason TEXT DEFAULT '',
                status TEXT DEFAULT '대기',
                created_at TEXT NOT NULL,
                FOREIGN KEY (event_id) REFERENCES events(id)
            )
            """
        )

        # 6. 협회 공식 기록 비교 테이블 (KBA i-리그 등)
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS official_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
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
            )
            """
        )

        # 7. 감독·코치 1:1 영상 장면 피드백 테이블
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS coach_feedbacks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id INTEGER NOT NULL,
                coach_name TEXT DEFAULT '감독',
                tag TEXT DEFAULT '👍 굿플레이',
                comment TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (event_id) REFERENCES events(id)
            )
            """
        )

        cur.execute("""
            CREATE TABLE IF NOT EXISTS player_affiliations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                player_id INTEGER NOT NULL REFERENCES players(id),
                team_name TEXT NOT NULL,
                category TEXT DEFAULT '',
                status TEXT DEFAULT 'active' CHECK (status IN ('active', 'former', 'hidden')),
                is_primary INTEGER DEFAULT 0,
                updated_at TEXT,
                UNIQUE(player_id, team_name)
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS player_merge_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                primary_player_id INTEGER NOT NULL REFERENCES players(id),
                secondary_player_id INTEGER NOT NULL REFERENCES players(id),
                action_type TEXT DEFAULT 'merge' CHECK (action_type IN ('merge', 'transfer')),
                requester_note TEXT DEFAULT '',
                status TEXT DEFAULT '대기' CHECK (status IN ('대기', '승인', '거절', '되돌림')),
                backup_event_ids TEXT DEFAULT '[]',
                created_at TEXT,
                processed_at TEXT,
                backup_affiliations TEXT DEFAULT '{}'
            )
        """)

        # games/players/teams 테이블 확장 컬럼 마이그레이션
        for col_sql in [
            "ALTER TABLE games ADD COLUMN analysis_status TEXT DEFAULT '완료'",
            "ALTER TABLE games ADD COLUMN score_a_official INTEGER DEFAULT NULL",
            "ALTER TABLE games ADD COLUMN score_b_official INTEGER DEFAULT NULL",
            "ALTER TABLE games ADD COLUMN round_label TEXT DEFAULT ''",
            "ALTER TABLE games ADD COLUMN host_region TEXT DEFAULT ''",
            "ALTER TABLE games ADD COLUMN scoresheet_path TEXT DEFAULT ''",
            "ALTER TABLE games ADD COLUMN scoresheet_memo TEXT DEFAULT ''",
            "ALTER TABLE games ADD COLUMN submitted_by TEXT DEFAULT ''",
            "ALTER TABLE players ADD COLUMN birth_year INTEGER DEFAULT NULL",
            "ALTER TABLE events ADD COLUMN original_player_id INTEGER REFERENCES players(id)",
            "ALTER TABLE teams ADD COLUMN team_type TEXT DEFAULT '유소년클럽'",
            "ALTER TABLE teams ADD COLUMN gender TEXT DEFAULT '혼성'",
            "ALTER TABLE teams ADD COLUMN address TEXT DEFAULT ''",
            "ALTER TABLE teams ADD COLUMN lat REAL DEFAULT NULL",
            "ALTER TABLE teams ADD COLUMN lng REAL DEFAULT NULL",
            "ALTER TABLE teams ADD COLUMN inquiry_info TEXT DEFAULT ''",
            # 운영(PostgreSQL) 스키마·개별 수집 스크립트에만 있던 컬럼: 새로 만든 로컬/테스트 SQLite에서도
            # 선수 요약·경기 일지 쿼리가 그대로 돌도록 맞춘다(이미 있으면 아래 except로 건너뜀).
            "ALTER TABLE players ADD COLUMN home_category TEXT DEFAULT ''",
            "ALTER TABLE players ADD COLUMN age_confidence TEXT DEFAULT ''",
            "ALTER TABLE players ADD COLUMN kbl_player_no INTEGER DEFAULT NULL",
            "ALTER TABLE players ADD COLUMN height_cm INTEGER DEFAULT NULL",
            "ALTER TABLE players ADD COLUMN position_name TEXT DEFAULT ''",
            "ALTER TABLE players ADD COLUMN profile_source TEXT DEFAULT ''",
            "ALTER TABLE games ADD COLUMN video_link_type TEXT DEFAULT ''",
            "ALTER TABLE games ADD COLUMN video_start_sec INTEGER DEFAULT 0",
        ]:
            try:
                cur.execute(col_sql)
            except sqlite3.OperationalError:
                pass

        # 기본 팀 지역/종별 시드 (없으면 자동 등록)
        default_teams = [
            ("양주 삼성", "경기도", "양주시", "유소년 U10"),
            ("부산 더그릿", "부산광역시", "해운대구", "유소년 U10"),
        ]
        for tname, sido, sigungu, cat in default_teams:
            cur.execute(
                "INSERT OR IGNORE INTO teams (team_name, region_sido, region_sigungu, category) VALUES (?, ?, ?, ?)",
                (tname, sido, sigungu, cat),
            )

        # 8. 1경기 다중 영상 (멀티앵글 & 화질 업그레이드 백업 보존) 테이블
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS game_videos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                game_id INTEGER NOT NULL,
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
                created_at TEXT NOT NULL,
                FOREIGN KEY (game_id) REFERENCES games(id)
            )
            """
        )

        # 기존 games에 등록된 기본 영상을 game_videos로 1회 자동 동기화
        cur.execute(
            """
            INSERT INTO game_videos (
                game_id, youtube_url, youtube_id, camera_angle, quality_score,
                time_offset_sec, best_for_team, best_for_half, is_primary, source_type, created_at
            )
            SELECT
                g.id, g.youtube_url, g.youtube_id, '중앙 풀코트', 720,
                0, '전체', '전체', 1, '유튜브링크', COALESCE(g.created_at, datetime('now'))
            FROM games g
            WHERE g.youtube_id IS NOT NULL AND g.youtube_id != ''
              AND NOT EXISTS (SELECT 1 FROM game_videos gv WHERE gv.game_id = g.id)
            """
        )

        # fp7: 선수 상세 조회 가속 인덱스 (Cloud SQL 에도 같은 이름으로 만들어 둔다 — migrate_sqlite_to_pg.PG_INDEXES)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_game_videos_game_id ON game_videos(game_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_coach_feedbacks_event_id ON coach_feedbacks(event_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_official_records_player_name ON official_records(player_name)")

        conn.commit()
    finally:
        conn.close()


class PlayerMergeConflict(ValueError):
    """요청 처리 후 기록이 달라져 작업을 안전하게 계속할 수 없다."""


def _player_affiliations(conn, player_id):
    return [dict(row) for row in conn.execute(
        """SELECT * FROM player_affiliations WHERE player_id = ?
           ORDER BY is_primary DESC, id""",
        (player_id,),
    )]


def _default_affiliation(conn, player_id):
    row = conn.execute(
        """SELECT NULL AS id, p.id AS player_id, p.team_name, COALESCE(t.category, '') AS category,
                  'active' AS status, 1 AS is_primary, NULL AS updated_at
           FROM players p LEFT JOIN teams t ON t.team_name = p.team_name
           WHERE p.id = ?""",
        (player_id,),
    ).fetchone()
    if row is None:
        raise LookupError("선수를 찾을 수 없습니다.")
    return dict(row)


def get_player_affiliations(player_id, conn=None):
    """등록한 소속을 반환하고, 등록 전에는 기존 팀을 기본 소속으로 표시한다. conn 을 넘기면 그 연결을 재사용한다."""
    if conn is not None:
        rows = _player_affiliations(conn, player_id)
        return rows or [_default_affiliation(conn, player_id)]
    with closing(get_connection()) as conn, conn:
        conn.execute("BEGIN")
        rows = _player_affiliations(conn, player_id)
        return rows or [_default_affiliation(conn, player_id)]


def _save_affiliation(conn, label, status, is_primary):
    conn.execute(
        """INSERT INTO player_affiliations
               (player_id, team_name, category, status, is_primary, updated_at)
           VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT(player_id, team_name) DO UPDATE SET
               status = excluded.status, is_primary = excluded.is_primary,
               updated_at = excluded.updated_at
           WHERE player_affiliations.status IS NOT excluded.status
              OR player_affiliations.is_primary IS NOT excluded.is_primary""",
        (label["player_id"], label["team_name"], label["category"], status, is_primary,
         datetime.now().isoformat(timespec="microseconds")),
    )


def _ensure_default_affiliation(conn, label):
    if not _player_affiliations(conn, label["player_id"]):
        _save_affiliation(conn, label, "active", 1)


def set_player_affiliation_status(player_id, team_name, status):
    """팀 라벨을 추가하거나 현재·이전·숨김 상태로 바꾼다."""
    team_name = team_name.strip()
    if not team_name or status not in ("active", "former", "hidden"):
        raise ValueError("팀명과 올바른 소속 상태를 입력하세요.")
    with closing(get_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        default = _default_affiliation(conn, player_id)
        _ensure_default_affiliation(conn, default)
        labels = {row["team_name"]: row for row in _player_affiliations(conn, player_id)}
        label = labels.get(team_name)
        if label is None:
            team = conn.execute("SELECT category FROM teams WHERE team_name = ?", (team_name,)).fetchone()
            label = dict(default, team_name=team_name, category=team["category"] if team else "", is_primary=0)
        _save_affiliation(conn, label, status, label["is_primary"])


def _name_key(name) -> str:
    """이름 비교용 키: 모든 공백 문자(띄어쓰기·탭·줄바꿈·전각 공백 등)를 뺀 실명."""
    return "".join(str(name or "").split())


def _flag_on(value) -> bool:
    """is_name_public 같은 플래그를 DB 종류(INTEGER·BOOLEAN·TEXT)와 무관하게 파이썬에서 해석한다."""
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "t", "y", "yes")
    return bool(value)


def _is_real_name_entry(real_name, jersey_no) -> bool:
    """실제 이름이 등록된 선수인지(자리표시값 '팀명 #번호', 미상·벤치 등번호는 제외)."""
    rn = str(real_name or "").strip()
    return bool(rn) and "#" not in rn and str(jersey_no or "") not in ("미상", "벤치")


def _in_chunks(values, size=400):
    values = list(values)
    for i in range(0, len(values), size):
        yield values[i:i + size]


def find_similar_players(player_id, limit=12, include_private=False):
    """실명의 공백을 빼고 비교해 일치하는 선수의 출전·득점 기록을 반환한다.

    SQLite·PostgreSQL 어느 쪽에서도 같은 SQL로 돈다(사용자 정의 함수·정수 불리언 CASE·GROUP BY 확장을 쓰지 않는다).
    - 이름 키는 파이썬에서 만든다. SQL 은 "글자가 같은 순서로 들어 있는 이름"까지만 넓게 고르고, 정확한 비교는 파이썬이 한다.
    - is_name_public 은 SQL 에서 비교하지 않고 파이썬에서 해석한다(운영 DB 컬럼 타입과 무관).
    - include_private=True(사이트의 "등록된 실명은 모두 노출" 규칙)면 공개 플래그와 무관하게 같은 이름의 선수를 모두 후보로 준다.
      False 면 공개 선수만 후보이고, 기준 선수가 비공개면 빈 목록이다.
    """
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        limit = 12
    with closing(get_connection()) as conn:
        base = conn.execute(
            "SELECT real_name, jersey_no, is_name_public FROM players WHERE id = ?", (player_id,)
        ).fetchone()
        if base is None:
            raise LookupError("선수를 찾을 수 없습니다.")
        key = _name_key(base["real_name"])
        if not key or limit <= 0 or not _is_real_name_entry(base["real_name"], base["jersey_no"]):
            return []
        if not include_private and not _flag_on(base["is_name_public"]):
            return []
        like = "%" + "%".join(("!" + ch) if ch in "!%_" else ch for ch in key) + "%"
        rows = conn.execute(
            """SELECT p.id AS player_id, p.team_name, p.jersey_no, p.real_name, p.is_name_public
               FROM players p
               WHERE p.id != ? AND p.real_name LIKE ? ESCAPE '!'
                 AND NOT EXISTS (SELECT 1 FROM player_merge_requests m
                                 WHERE m.secondary_player_id = p.id AND m.status = '승인')""",
            (player_id, like),
        ).fetchall()
        cands = {}
        for row in rows:
            if _name_key(row["real_name"]) != key or not _is_real_name_entry(row["real_name"], row["jersey_no"]):
                continue
            if not include_private and not _flag_on(row["is_name_public"]):
                continue
            pid = int(row["player_id"])
            cands[pid] = {
                "player_id": pid,
                "team_name": row["team_name"],
                "jersey_no": row["jersey_no"],
                "real_name": str(row["real_name"] or "").strip(),
                "category": "",
                "games_played": 0,
                "total_pts": 0,
            }
        if not cands:
            return []
        for chunk in _in_chunks(cands):
            marks = ",".join("?" * len(chunk))
            for row in conn.execute(
                f"""SELECT player_id, COUNT(DISTINCT game_id) AS games_played, COALESCE(SUM(points), 0) AS total_pts
                    FROM events WHERE player_id IN ({marks}) GROUP BY player_id""",
                tuple(chunk),
            ).fetchall():
                item = cands.get(int(row["player_id"]))
                if item is not None:
                    item["games_played"] = int(row["games_played"] or 0)
                    item["total_pts"] = int(row["total_pts"] or 0)
        team_cat = {}
        for chunk in _in_chunks(sorted({c["team_name"] for c in cands.values() if c["team_name"]})):
            marks = ",".join("?" * len(chunk))
            for row in conn.execute(
                f"SELECT team_name, category FROM teams WHERE team_name IN ({marks})", tuple(chunk)
            ).fetchall():
                if row["category"] and not team_cat.get(row["team_name"]):
                    team_cat[row["team_name"]] = row["category"]
        for item in cands.values():
            item["category"] = team_cat.get(item["team_name"], "")
        out = sorted(cands.values(), key=lambda c: (-c["games_played"], -c["total_pts"], c["player_id"]))
        return out[:limit]


def create_merge_request(primary_pid, secondary_pid, action_type="merge", note=""):
    """같은 선수 쌍의 중복 대기 요청을 방지하고 새 요청 번호를 반환한다."""
    if primary_pid == secondary_pid or action_type not in ("merge", "transfer"):
        raise ValueError("서로 다른 선수와 올바른 요청 유형을 선택하세요.")
    with closing(get_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        _default_affiliation(conn, primary_pid)
        _default_affiliation(conn, secondary_pid)
        if conn.execute(
            """SELECT 1 FROM player_merge_requests WHERE status = '대기'
               AND ((primary_player_id = ? AND secondary_player_id = ?)
                 OR (primary_player_id = ? AND secondary_player_id = ?))""",
            (primary_pid, secondary_pid, secondary_pid, primary_pid),
        ).fetchone():
            raise PlayerMergeConflict("같은 선수 쌍의 대기 요청이 있습니다.")
        _check_merge_players(conn, primary_pid, secondary_pid)
        return conn.execute(
            """INSERT INTO player_merge_requests
                   (primary_player_id, secondary_player_id, action_type, requester_note, created_at)
               VALUES (?, ?, ?, ?, datetime('now'))""",
            (primary_pid, secondary_pid, action_type, note.strip()),
        ).lastrowid


def list_merge_requests(status="대기"):
    """관리자 검수에 필요한 양쪽 선수 정보와 요청을 반환한다."""
    with closing(get_connection()) as conn:
        rows = conn.execute(
            """SELECT m.id, m.primary_player_id, m.secondary_player_id, m.action_type,
                      m.requester_note, m.status, m.created_at, m.processed_at,
                      p.real_name AS primary_real_name, p.team_name AS primary_team_name,
                      p.jersey_no AS primary_jersey_no, COALESCE(pt.category, '') AS primary_category,
                      (SELECT COALESCE(SUM(points), 0) FROM events WHERE player_id = p.id) AS primary_total_pts,
                      s.real_name AS secondary_real_name, s.team_name AS secondary_team_name,
                      s.jersey_no AS secondary_jersey_no, COALESCE(st.category, '') AS secondary_category,
                      (SELECT COALESCE(SUM(points), 0) FROM events WHERE player_id = s.id) AS secondary_total_pts
               FROM player_merge_requests m
               JOIN players p ON p.id = m.primary_player_id JOIN players s ON s.id = m.secondary_player_id
               LEFT JOIN teams pt ON pt.team_name = p.team_name LEFT JOIN teams st ON st.team_name = s.team_name
               WHERE m.status = ? ORDER BY m.id DESC""",
            (status,),
        )
        return [dict(row) for row in rows]


def _merge_request(conn, req_id, expected_status):
    row = conn.execute("SELECT * FROM player_merge_requests WHERE id = ?", (req_id,)).fetchone()
    if row is None:
        raise LookupError("병합 요청을 찾을 수 없습니다.")
    if row["status"] != expected_status:
        raise PlayerMergeConflict(f"'{expected_status}' 상태의 요청만 처리할 수 있습니다.")
    return row


def _check_merge_players(conn, primary_pid, secondary_pid):
    # 승인된 병합의 대상 선수를 다시 흡수하면 기존 되돌리기 기록이 모호해진다.
    if conn.execute(
        """SELECT 1 FROM player_merge_requests WHERE status = '승인'
           AND (secondary_player_id IN (?, ?) OR primary_player_id = ?)""",
        (primary_pid, secondary_pid, secondary_pid),
    ).fetchone():
        raise PlayerMergeConflict("이미 승인된 병합에 연결된 선수입니다.")


def approve_merge_request(req_id):
    """경기 이벤트 이관과 소속 변경을 한 번에 저장한다."""
    with closing(get_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        request = _merge_request(conn, req_id, "대기")
        primary_pid, secondary_pid = request["primary_player_id"], request["secondary_player_id"]
        _check_merge_players(conn, primary_pid, secondary_pid)
        primary = _default_affiliation(conn, primary_pid)
        secondary = _default_affiliation(conn, secondary_pid)
        before = _player_affiliations(conn, primary_pid)
        _ensure_default_affiliation(conn, primary)
        if request["action_type"] == "transfer" or primary["team_name"] == secondary["team_name"]:
            _save_affiliation(conn, primary, "active", 1)
        if primary["team_name"] != secondary["team_name"]:
            status = "former" if request["action_type"] == "transfer" else "active"
            _save_affiliation(conn, dict(secondary, player_id=primary_pid), status, 0)
        after = _player_affiliations(conn, primary_pid)
        event_ids = [row["id"] for row in conn.execute(
            "SELECT id FROM events WHERE player_id = ? ORDER BY id", (secondary_pid,),
        )]
        conn.execute(
            """UPDATE events SET player_id = ?, original_player_id = player_id WHERE player_id = ?""",
            (primary_pid, secondary_pid),
        )
        conn.execute(
            """UPDATE player_merge_requests SET status = '승인', processed_at = datetime('now'),
                   backup_event_ids = ?, backup_affiliations = ? WHERE id = ?""",
            (json.dumps(event_ids), json.dumps({"before": before, "after": after}, ensure_ascii=False), req_id),
        )
        return True


def revert_merge_request(req_id):
    """승인 시 옮긴 이벤트와 바꾼 소속만 원래대로 복구한다."""
    with closing(get_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        request = _merge_request(conn, req_id, "승인")
        primary_pid, secondary_pid = request["primary_player_id"], request["secondary_player_id"]
        snapshot = json.loads(request["backup_affiliations"])
        before = {row["team_name"]: row for row in snapshot["before"]}
        after = {row["team_name"]: row for row in snapshot["after"]}
        current = {row["team_name"]: row for row in _player_affiliations(conn, primary_pid)}
        changed = [team for team in after if after[team] != before.get(team)]
        if any(current.get(team) != after[team] for team in changed):
            raise PlayerMergeConflict("승인 후 변경된 소속 라벨이 있어 되돌릴 수 없습니다.")
        moved = conn.execute(
            """UPDATE events SET player_id = ?, original_player_id = NULL
               WHERE id IN (SELECT value FROM json_each(?))
                 AND player_id = ? AND original_player_id = ?""",
            (secondary_pid, request["backup_event_ids"], primary_pid, secondary_pid),
        ).rowcount
        if moved != len(json.loads(request["backup_event_ids"])):
            raise PlayerMergeConflict("승인 후 변경되거나 삭제된 경기 기록이 있어 되돌릴 수 없습니다.")
        for team in changed:
            if team in before:
                row = before[team]
                conn.execute(
                    """UPDATE player_affiliations SET status = ?, is_primary = ?, updated_at = ? WHERE id = ?""",
                    (row["status"], row["is_primary"], row["updated_at"], row["id"]),
                )
            elif after[team]["is_primary"] and set(current) - set(changed):
                # 다른 소속이 남으면 기본 소속도 유지해야 한다.
                continue
            else:
                conn.execute("DELETE FROM player_affiliations WHERE id = ?", (after[team]["id"],))
        conn.execute(
            "UPDATE player_merge_requests SET status = '되돌림', processed_at = datetime('now') WHERE id = ?",
            (req_id,),
        )
        return True


def reject_merge_request(req_id):
    """대기 중인 요청을 거절한다."""
    with closing(get_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        _merge_request(conn, req_id, "대기")
        conn.execute(
            "UPDATE player_merge_requests SET status = '거절', processed_at = datetime('now') WHERE id = ?",
            (req_id,),
        )
        return True


def get_play_up_games(game_log):
    """같은 시즌의 가장 낮은 U 연령부를 기준으로 상위 연령부 경기 ID를 반환한다."""
    appearances = []
    home_age = {}
    for game in game_log:
        season = (game.get("game_date") or "")[:4]
        category = re.search(r"U\s*(\d{1,2})(?!\d)", game.get("category") or "", re.IGNORECASE)
        if not season.isdigit() or not category:
            continue
        age = int(category[1])
        home_age[season] = min(home_age.get(season, age), age)
        appearances.append((game["game_id"], season, age))
    return list(dict.fromkeys(game_id for game_id, season, age in appearances if age > home_age[season]))


_NON_REGION_SIDOS = {"", "전국", "미지정", "대한민국", "기타", "해외"}
_MALFORMED_TEAM_RE = re.compile(
    r"(^결승_|_결승_|준결승|일반부\d+강|공식집계|횡성한우컵|금천구대회|함양군수배|농구대회_|장배농구대회|-\d+경기$)"
)
_TEAM_NOISE_SUFFIX_RE = re.compile(
    r"(\s*(?:충북|충남|전북|전남|경북|경남|경기|서울|부산|대구|인천|광주|대전|울산|세종|강원|제주)?\s*(?:i[1-4]\s*리그|아이리그|디비전\s*리그|리그)(?:\s*\([남여]\))?|\s*_(?:초|중|고)등부_[가-힣()0-9]+|\s*(?:남|여|남초|여초)\(\)\s*$|\s*__[가-힣]+$)",
    re.IGNORECASE,
)


def normalize_region_sido(sido: str) -> str:
    """법정 시·도명을 통일하고 비지역 값(전국·대한민국·미지정)은 '미지정'으로 정규화한다."""
    s = (sido or "").strip()
    if s in ("전라북도", "전북"):
        return "전북특별자치도"
    if s in ("강원도", "강원"):
        return "강원특별자치도"
    if s in _NON_REGION_SIDOS:
        return "미지정"
    return s


def is_malformed_tournament_team(team_name: str) -> bool:
    """경기명·대회명 자체가 팀명으로 잘못 들어간 오염 행인지 판별한다(경기고·경기성남초 등 정식 학교명 보호)."""
    return bool(_MALFORMED_TEAM_RE.search((team_name or "").strip()))


_TEAM_AGE_LEAGUE_SUFFIX_RE = re.compile(
    r"(?:\s*\(\s*(?:i[1-4]\s*)?u[-]?\d{1,2}\s*\)|\s*\(\s*(?:남초|여초|남중|여중|남고|여고|초등|중등|고등)\s*\)|\s+(?:i[1-4]\s+)?u[-]?\d{1,2}(?:부)?|\s*u[-]?\d{1,2}(?:부)?(?=\s*$)|\s+i[1-4](?=\s*$))",
    re.IGNORECASE,
)


def clean_team_display_name(team_name: str) -> str:
    """팀명 뒤에 붙은 리그·연령(U10/U12/U15/i1)·부서 노이즈만 안전하게 걷어낸 순수 모클럽명을 반환한다.
    (A/B팀 구분은 보존하고, 정식 팀명이 2글자 미만으로 깨지지 않게 보호한다.)"""
    raw = (team_name or "").strip()
    if not raw:
        return raw
    cleaned = _TEAM_NOISE_SUFFIX_RE.sub("", raw).strip(" _-")
    for _ in range(2):
        nxt = _TEAM_AGE_LEAGUE_SUFFIX_RE.sub("", cleaned).strip(" _-()")
        if nxt == cleaned:
            break
        cleaned = nxt
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned if len(cleaned) >= 2 else raw


def format_player_label(team_name: str, jersey_no: str, real_name: str, is_name_public: int) -> str:
    """등번호와 이름(등록 시)을 함께 표시한다. 자리표시값('팀명 #번호') 중복은 차단한다."""
    if jersey_no in ("미상", "벤치"):
        return f"{team_name} #{jersey_no}"
    rn = (real_name or "").strip()
    if is_name_public and rn and "#" not in rn:
        return f"#{jersey_no} {rn}"
    return f"#{jersey_no} (이름 미등록)"


def format_mmss(sec: int) -> str:
    """초 단위를 MM:SS 형식으로 변환한다."""
    m, s = divmod(max(0, int(sec)), 60)
    return f"{m:02d}:{s:02d}"


def upsert_team(team_name: str, region_sido: str, region_sigungu: str, category: str):
    """팀 지역·종별 정보를 등록하거나 업데이트한다."""
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO teams (team_name, region_sido, region_sigungu, category)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(team_name) DO UPDATE SET
                region_sido = excluded.region_sido,
                region_sigungu = excluded.region_sigungu,
                category = excluded.category
            """,
            (team_name.strip(), region_sido.strip(), region_sigungu.strip(), category.strip()),
        )
        conn.commit()
    finally:
        conn.close()


def get_or_create_player(team_name: str, jersey_no: str, real_name: str = "") -> int:
    """팀명+등번호로 선수를 찾고, 없으면 새로 만든다."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT id FROM players WHERE team_name = ? AND jersey_no = ?",
            (team_name.strip(), str(jersey_no).strip()),
        )
        row = cur.fetchone()
        if row:
            pid = row["id"]
        else:
            cur.execute(
                "INSERT INTO players (team_name, jersey_no, real_name, is_name_public) VALUES (?, ?, ?, 0)",
                (team_name.strip(), str(jersey_no).strip(), real_name.strip()),
            )
            pid = cur.lastrowid
            conn.commit()
    finally:
        conn.close()
    return pid


def get_all_games():
    """등록된 모든 경기 목록을 최신순으로 반환한다."""
    conn = get_connection()
    try:
        rows = conn.execute("SELECT * FROM games ORDER BY game_date DESC, id DESC").fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def get_all_teams():
    """등록된 팀 메타데이터(지역/종별/유형/좌표 포함) 목록을 반환한다."""
    conn = get_connection()
    try:
        rows = conn.execute("SELECT * FROM teams ORDER BY region_sido, region_sigungu, team_name").fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def get_teams_directory(
    team_type: str = "전체",
    sido: str = "전체",
    category: str = "전체",
    query: str = "",
    teams=None,
    rankings=None,
):
    """전국 팀 마스터 디렉토리(좌표·유형·문의정보)와 HoopStat 실제 경기 전적을 결합해 반환한다.
    teams·rankings 에 미리 읽어 둔 팀 목록(get_all_teams)·전체 팀 전적(get_team_rankings, 필터 전)을 넘기면
    DB를 다시 집계하지 않는다(W1: 요청마다 전체 경기·이벤트를 다시 훑던 4.8초 집계 제거). 넘긴 목록은 바꾸지 않는다."""
    if teams is None:
        teams = get_all_teams()
    if rankings is None:
        rankings = get_team_rankings(category_filter="전체", sido_filter="전체")

    # 팀명별 전체 전적 + 실제 출전 종별 집합(다연령 클럽의 U10/U12/U15 검색 지원)
    rec_map = {}
    team_cats_map = {}
    for r in rankings:
        t = r["team_name"]
        if r.get("category"):
            team_cats_map.setdefault(t, set()).add(r["category"])
        entry = rec_map.setdefault(
            t,
            {"games": 0, "wins": 0, "losses": 0, "draws": 0, "pts_for": 0, "pts_against": 0},
        )
        entry["games"] += r["games"]
        entry["wins"] += r["wins"]
        entry["losses"] += r["losses"]
        entry["draws"] += r["draws"]
        entry["pts_for"] += r["pts_for"]
        entry["pts_against"] += r["pts_against"]

    q = (query or "").strip().lower()
    out = []
    for t in teams:
        ttype = (t.get("team_type") or "유소년클럽").strip()
        tsido = (t.get("region_sido") or "미지정").strip()
        tsig = (t.get("region_sigungu") or "").strip()
        tcat = (t.get("category") or "").strip()
        played_cats = team_cats_map.get(t["team_name"], set()) | ({tcat} if tcat else set())
        if team_type != "전체":
            if team_type == "엘리트 (학교운동부·전문클럽)":
                if ttype not in ("학교운동부", "전문클럽"):
                    continue
            elif ttype != team_type:
                continue
        if sido != "전체" and tsido != sido:
            continue
        if category != "전체" and category not in played_cats:
            continue
        reg_full = f"{tsido} {tsig}".strip() if tsig and tsig != "미지정" else tsido
        if q:
            hay = f"{t['team_name']} {ttype} {tcat} {reg_full} {t.get('address','')} {t.get('inquiry_info','')}".lower()
            if q not in hay:
                continue

        rec = rec_map.get(t["team_name"])
        if rec and rec["games"] > 0:
            gcnt = rec["games"]
            w, l, d = rec["wins"], rec["losses"], rec["draws"]
            win_rate = round((w / gcnt) * 100, 1)
            avg_pts = round(rec["pts_for"] / gcnt, 1)
            record_str = f"{w}승 {l}패" + (f" {d}무" if d else "") + f" ({win_rate}%)"
        else:
            gcnt, w, l, win_rate, avg_pts = 0, 0, 0, -1.0, 0.0
            record_str = "경기 수집 대기"

        out.append(
            {
                "team_name": t["team_name"],
                "team_type": ttype,
                "category": tcat,
                "gender": t.get("gender") or "혼성",
                "region_sido": tsido,
                "region_sigungu": tsig or "-",
                "region_full": reg_full,
                "address": t.get("address") or reg_full,
                "lat": t.get("lat"),
                "lng": t.get("lng"),
                "inquiry_info": t.get("inquiry_info") or "협회·구단 공식 채널 문의",
                "games": gcnt,
                "wins": w,
                "losses": l,
                "win_rate": win_rate,
                "avg_pts": avg_pts,
                "record_str": record_str,
            }
        )

    # 전적이 있는 팀 우선(승률순) -> 엘리트/유소년/지역순
    out.sort(key=lambda x: (0 if x["games"] > 0 else 1, -x["win_rate"], -x["games"], x["region_sido"], x["team_name"]))
    return out


def _calc_pct(made: int, att: int) -> str:
    """성공률 문자열을 반환한다 (시도가 없으면 '-')."""
    if att <= 0:
        return "-"
    return f"{round((made / att) * 100, 1)}%"


def _enrich_kbl_stats(r: dict):
    """KBL 공식 박스스코어 수준의 세부 지표(FG%, 2P%, 3P%, FT%, OR/DR, BLK, TO, EFF)를 계산한다."""
    fg2 = int(r.get("fg2") or 0)
    fg2_m = int(r.get("fg2_miss") or 0)
    fg3 = int(r.get("fg3") or 0)
    fg3_m = int(r.get("fg3_miss") or 0)
    ft = int(r.get("ft") or 0)
    ft_m = int(r.get("ft_miss") or 0)
    reb = int(r.get("reb") or 0)
    oreb = int(r.get("oreb") or 0)
    dreb = max(0, reb - oreb)
    ast = int(r.get("ast") or 0)
    stl = int(r.get("stl") or 0)
    blk = int(r.get("blk") or 0)
    tov = int(r.get("tov") or 0)
    pts = int(r.get("total_pts") or 0)

    fg2_att = fg2 + fg2_m
    fg3_att = fg3 + fg3_m
    fg_made = fg2 + fg3
    fg_att = fg2_att + fg3_att
    ft_att = ft + ft_m

    r["fg2_att"] = fg2_att
    r["fg3_att"] = fg3_att
    r["fg_made"] = fg_made
    r["fg_att"] = fg_att
    r["ft_att"] = ft_att

    # 영상 AI 분석 여부 판정: 타임스탬프가 있는 영상 이벤트가 있거나, 실패 슛(2점실패/3점실패/자유투실패)이 기록된 경우만 실제 성공률(%) 계산
    video_ev_cnt = int(r.get("video_ev_cnt") or 0)
    has_miss_data = (fg2_m + fg3_m + ft_m) > 0
    has_video_stats = (video_ev_cnt > 0) or has_miss_data
    r["has_video_stats"] = has_video_stats

    if has_video_stats:
        r["fg2_str"] = f"{fg2}/{fg2_att} ({_calc_pct(fg2, fg2_att)})" if fg2_att > 0 else "-"
        r["fg3_str"] = f"{fg3}/{fg3_att} ({_calc_pct(fg3, fg3_att)})" if fg3_att > 0 else "-"
        r["fg_str"] = f"{fg_made}/{fg_att} ({_calc_pct(fg_made, fg_att)})" if fg_att > 0 else "-"
        r["ft_str"] = f"{ft}/{ft_att} ({_calc_pct(ft, ft_att)})" if ft_att > 0 else "-"
        r["fg_pct_val"] = round((fg_made / fg_att) * 100, 1) if fg_att > 0 else 0.0
        r["fg3_pct_val"] = round((fg3 / fg3_att) * 100, 1) if fg3_att > 0 else 0.0
        r["ft_pct_val"] = round((ft / ft_att) * 100, 1) if ft_att > 0 else 0.0
    else:
        # 공식 기록지에는 성공 횟수만 있고 실패 슛(시도 수)이 없어 100% 왜곡이 생기므로 '분석중' 명시
        r["fg2_str"] = f"{fg2}성공 (분석중)" if fg2 > 0 else "(분석중)"
        r["fg3_str"] = f"{fg3}성공 (분석중)" if fg3 > 0 else "(분석중)"
        r["fg_str"] = f"{fg_made}성공 (분석중)" if fg_made > 0 else "(분석중)"
        r["ft_str"] = f"{ft}성공 (분석중)" if ft > 0 else "(분석중)"
        r["fg_pct_val"] = 0.0
        r["fg3_pct_val"] = 0.0
        r["ft_pct_val"] = 0.0

    r["oreb"] = oreb
    r["dreb"] = dreb
    r["blk"] = blk
    r["tov"] = tov
    # KBL/NBA 표준 효율지수(EFF): (득점+리바+어시+스틸+블록) - (야투실패+자유투실패+턴오버)
    r["eff"] = (pts + reb + ast + stl + blk) - (fg2_m + fg3_m + ft_m + tov)


def sort_categories(categories) -> list:
    """종별 목록을 유소년(U연령순) → 동호회 → 3x3 → 초등부 → 중등부 → 고등부 → 대학부 순으로 정렬한다."""
    def _cat_key(c: str):
        c_str = str(c or "").strip()
        if "유소년" in c_str or re.match(r"^U\d+", c_str, re.IGNORECASE):
            m = re.search(r"(\d+)", c_str)
            age = int(m.group(1)) if m else 99
            return (0, age, c_str)
        if any(k in c_str for k in ("동호회", "사회인", "일반부", "D3", "D4", "D5", "D6")):
            return (1, 0, c_str)
        if "3x3" in c_str.lower() or "3대3" in c_str:
            return (2, 0, c_str)
        if "초등" in c_str:
            return (3, 0, c_str)
        if "중등" in c_str or "중학" in c_str:
            return (4, 0, c_str)
        if "고등" in c_str:
            return (5, 0, c_str)
        if "대학" in c_str:
            return (6, 0, c_str)
        return (9, 0, c_str)

    return sorted(list(set(categories)), key=_cat_key)


def get_available_seasons():
    """DB에 등록된 시즌(연도) 목록을 최신순으로 반환한다."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT DISTINCT substr(game_date, 1, 4) AS yr FROM games WHERE length(game_date) >= 4 ORDER BY yr DESC"
        ).fetchall()
    finally:
        conn.close()
    return ["전체"] + [r["yr"] for r in rows if r["yr"]]


def get_player_stats_summary(
    team_filter: str = "전체",
    search_text: str = "",
    category_filter: str = "전체",
    region_filter: str = "전체",
    sido_filter: str = "전체",
    sigungu_filter: str = "전체",
    include_unknown: bool = True,
    sort_by: str = "득점순",
    rank_mode: str = "평균",
    min_games: int = 0,
    season_filter: str = "전체",
    game_category_filter: str = "전체",
    date_from: str = "",
    date_to: str = "",
):
    """선수별 통산·평균 스탯 요약 표를 조건·정렬(시즌·경기종별 포함)에 맞춰 반환한다.
    date_from/date_to('YYYY-MM-DD', 양끝 포함)를 주면 그 기간의 경기만 집계한다(최근 30일 순위용)."""
    conn = get_connection()
    try:
        where_clauses = []
        params = []
        if date_from:
            where_clauses.append("substr(g.game_date, 1, 10) >= ?")
            params.append(date_from)
        if date_to:
            where_clauses.append("substr(g.game_date, 1, 10) <= ?")
            params.append(date_to)
        if season_filter != "전체":
            where_clauses.append("substr(g.game_date, 1, 4) = ?")
            params.append(season_filter)
        if game_category_filter and game_category_filter != "전체":
            where_clauses.append("g.category = ?")
            params.append(game_category_filter)

        if where_clauses:
            cond_sql = " AND ".join(where_clauses)
            query = f"""
                SELECT
                    p.id AS player_id,
                    p.team_name,
                    p.jersey_no,
                    COALESCE(p.real_name, '') AS real_name,
                    p.is_name_public,
                    p.birth_year,
                    COALESCE(p.age_confidence, '') AS age_confidence,
                    COALESCE(MAX(t.region_sido), '미지정') AS region_sido,
                    COALESCE(MAX(t.region_sigungu), '미지정') AS region_sigungu,
                    COALESCE(NULLIF(p.home_category, ''), NULLIF(MAX(t.category), ''), MAX(g.category), '유소년 U12') AS category,
                    COUNT(DISTINCT g.id) AS games_played,
                    COALESCE(SUM(e.points), 0) AS total_pts,
                    SUM(CASE WHEN e.event_type = '2점' THEN 1 ELSE 0 END) AS fg2,
                    SUM(CASE WHEN e.event_type = '2점실패' THEN 1 ELSE 0 END) AS fg2_miss,
                    SUM(CASE WHEN e.event_type = '3점' THEN 1 ELSE 0 END) AS fg3,
                    SUM(CASE WHEN e.event_type = '3점실패' THEN 1 ELSE 0 END) AS fg3_miss,
                    SUM(CASE WHEN e.event_type = '자유투' THEN 1 ELSE 0 END) AS ft,
                    SUM(CASE WHEN e.event_type = '자유투실패' THEN 1 ELSE 0 END) AS ft_miss,
                    SUM(CASE WHEN e.event_type IN ('리바운드', '공격리바운드', '수비리바운드') THEN 1 ELSE 0 END) AS reb,
                    SUM(CASE WHEN e.event_type = '공격리바운드' OR (e.event_type = '리바운드' AND e.memo LIKE '%공격%') THEN 1 ELSE 0 END) AS oreb,
                    SUM(CASE WHEN e.event_type = '어시스트' THEN 1 ELSE 0 END) AS ast,
                    SUM(CASE WHEN e.event_type = '스틸' THEN 1 ELSE 0 END) AS stl,
                    SUM(CASE WHEN e.event_type = '블록' THEN 1 ELSE 0 END) AS blk,
                    SUM(CASE WHEN e.event_type = '턴오버' THEN 1 ELSE 0 END) AS tov,
                    SUM(CASE WHEN e.event_type = '파울' THEN 1 ELSE 0 END) AS pf,
                    SUM(CASE WHEN e.event_type = '파울유도' THEN 1 ELSE 0 END) AS fd,
                    SUM(CASE WHEN e.timestamp_sec > 0 THEN 1 ELSE 0 END) AS video_ev_cnt
                FROM players p
                LEFT JOIN teams t ON p.team_name = t.team_name
                JOIN events e ON p.id = e.player_id
                JOIN games g ON e.game_id = g.id AND {cond_sql}
                GROUP BY p.id
            """
            rows = [dict(r) for r in conn.execute(query, params).fetchall()]
        else:
            query = """
                SELECT
                    p.id AS player_id,
                    p.team_name,
                    p.jersey_no,
                    COALESCE(p.real_name, '') AS real_name,
                    p.is_name_public,
                    p.birth_year,
                    COALESCE(p.age_confidence, '') AS age_confidence,
                    COALESCE(MAX(t.region_sido), '미지정') AS region_sido,
                    COALESCE(MAX(t.region_sigungu), '미지정') AS region_sigungu,
                    COALESCE(NULLIF(p.home_category, ''), NULLIF(MAX(t.category), ''), MAX(g.category), '유소년 U12') AS category,
                    COUNT(DISTINCT e.game_id) AS games_played,
                    COALESCE(SUM(e.points), 0) AS total_pts,
                    SUM(CASE WHEN e.event_type = '2점' THEN 1 ELSE 0 END) AS fg2,
                    SUM(CASE WHEN e.event_type = '2점실패' THEN 1 ELSE 0 END) AS fg2_miss,
                    SUM(CASE WHEN e.event_type = '3점' THEN 1 ELSE 0 END) AS fg3,
                    SUM(CASE WHEN e.event_type = '3점실패' THEN 1 ELSE 0 END) AS fg3_miss,
                    SUM(CASE WHEN e.event_type = '자유투' THEN 1 ELSE 0 END) AS ft,
                    SUM(CASE WHEN e.event_type = '자유투실패' THEN 1 ELSE 0 END) AS ft_miss,
                    SUM(CASE WHEN e.event_type IN ('리바운드', '공격리바운드', '수비리바운드') THEN 1 ELSE 0 END) AS reb,
                    SUM(CASE WHEN e.event_type = '공격리바운드' OR (e.event_type = '리바운드' AND e.memo LIKE '%공격%') THEN 1 ELSE 0 END) AS oreb,
                    SUM(CASE WHEN e.event_type = '어시스트' THEN 1 ELSE 0 END) AS ast,
                    SUM(CASE WHEN e.event_type = '스틸' THEN 1 ELSE 0 END) AS stl,
                    SUM(CASE WHEN e.event_type = '블록' THEN 1 ELSE 0 END) AS blk,
                    SUM(CASE WHEN e.event_type = '턴오버' THEN 1 ELSE 0 END) AS tov,
                    SUM(CASE WHEN e.event_type = '파울' THEN 1 ELSE 0 END) AS pf,
                    SUM(CASE WHEN e.event_type = '파울유도' THEN 1 ELSE 0 END) AS fd,
                    SUM(CASE WHEN e.timestamp_sec > 0 THEN 1 ELSE 0 END) AS video_ev_cnt
                FROM players p
                LEFT JOIN teams t ON p.team_name = t.team_name
                LEFT JOIN events e ON p.id = e.player_id
                LEFT JOIN games g ON e.game_id = g.id
                GROUP BY p.id
            """
            rows = [dict(r) for r in conn.execute(query).fetchall()]
    finally:
        conn.close()

    filtered = []
    for r in rows:
        if not include_unknown and r["jersey_no"] in ("미상", "벤치"):
            continue
        if team_filter != "전체" and r["team_name"] != team_filter:
            continue
        if category_filter != "전체" and r["category"] != category_filter:
            continue
        r["region_sido"] = normalize_region_sido(r["region_sido"])
        region_full = f"{r['region_sido']} {r['region_sigungu']}"
        r["region_full"] = region_full
        if region_filter != "전체" and region_filter not in (r["region_sido"], region_full):
            continue
        if sido_filter != "전체" and r["region_sido"] != normalize_region_sido(sido_filter):
            continue
        if sigungu_filter != "전체" and r["region_sigungu"] != sigungu_filter:
            continue

        # 실제 개인 이벤트가 기록된 경기 수만 반영 (팀 전체 경기 수 덮어쓰기 폴백 제거)
        gp = int(r["games_played"] or 0)
        r["games_played"] = gp
        if gp < min_games:
            continue
        _enrich_kbl_stats(r)
        denom = max(1, gp)
        r["ppg"] = round(r["total_pts"] / denom, 1)
        r["rpg"] = round(r["reb"] / denom, 1)
        r["apg"] = round(r["ast"] / denom, 1)
        r["spg"] = round(r["stl"] / denom, 1)
        r["bpg"] = round(r["blk"] / denom, 1)
        r["tpg"] = round(r["tov"] / denom, 1)
        r["fg3_pg"] = round(r["fg3"] / denom, 1)
        r["fd_pg"] = round(r["fd"] / denom, 1)
        r["eff_pg"] = round(r["eff"] / denom, 1)

        r["player_label"] = format_player_label(
            r["team_name"], r["jersey_no"], r["real_name"], r["is_name_public"]
        )
        r["display_name"] = f"{r['team_name']} {r['player_label']}"
        rn_clean = r["real_name"].strip()
        r["name_display"] = (
            rn_clean
            if (r["is_name_public"] and rn_clean and "#" not in rn_clean)
            else ("-" if r["jersey_no"] in ("미상", "벤치") else "미등록")
        )

        if search_text.strip():
            q = search_text.strip().lower()
            searchable_name = r["real_name"] if r["is_name_public"] else ""
            haystack = f"{r['team_name']} #{r['jersey_no']} {r['jersey_no']} {searchable_name} {region_full}".lower()
            if q not in haystack:
                continue
        filtered.append(r)

    # 정렬 기준 적용 (#미상/#벤치는 항상 맨 아래 배치)
    use_avg = (rank_mode == "평균")

    def sort_key(r):
        is_special = 1 if r["jersey_no"] in ("미상", "벤치") else 0
        jnum = int(r["jersey_no"]) if str(r["jersey_no"]).isdigit() else 999
        pts_v = r["ppg"] if use_avg else r["total_pts"]
        reb_v = r["rpg"] if use_avg else r["reb"]
        ast_v = r["apg"] if use_avg else r["ast"]
        stl_v = r["spg"] if use_avg else r["stl"]
        blk_v = r["bpg"] if use_avg else r["blk"]
        fg3_v = r["fg3_pg"] if use_avg else r["fg3"]
        fd_v = r["fd_pg"] if use_avg else r["fd"]
        eff_v = r["eff_pg"] if use_avg else r["eff"]

        if sort_by == "등번호순":
            return (is_special, jnum, -pts_v)
        if sort_by == "공헌도(EFF)순":
            return (is_special, -eff_v, -pts_v, jnum)
        if sort_by == "야투율순":
            min_att_flag = 0 if r["fg_att"] >= 3 else 1
            return (is_special, min_att_flag, -r["fg_pct_val"], -r["fg_made"], jnum)
        if sort_by == "리바운드순":
            return (is_special, -reb_v, -pts_v, jnum)
        if sort_by == "어시스트순":
            return (is_special, -ast_v, -pts_v, jnum)
        if sort_by == "스틸순":
            return (is_special, -stl_v, -pts_v, jnum)
        if sort_by == "블록순":
            return (is_special, -blk_v, -pts_v, jnum)
        if sort_by == "3점슛순":
            return (is_special, -fg3_v, -pts_v, jnum)
        if sort_by == "파울유도순":
            return (is_special, -fd_v, -pts_v, jnum)
        # 기본: 득점순
        return (is_special, -pts_v, -eff_v, -reb_v, jnum)

    filtered.sort(key=sort_key)
    return filtered


def get_tournaments_summary():
    """등록된 대회 목록을 날짜 최신순으로 요약 반환한다."""
    conn = get_connection()
    try:
        games = [dict(r) for r in conn.execute("SELECT * FROM games ORDER BY game_date DESC, id DESC").fetchall()]
        teams_meta = {r["team_name"]: dict(r) for r in conn.execute("SELECT * FROM teams").fetchall()}
        ev_cnt = {
            r["game_id"]: r["cnt"]
            for r in conn.execute("SELECT game_id, COUNT(*) AS cnt FROM events GROUP BY game_id").fetchall()
        }
    finally:
        conn.close()

    t_map = {}
    for g in games:
        tname = g["tournament"]
        entry = t_map.setdefault(
            tname,
            {
                "tournament": tname,
                "start_date": g["game_date"],
                "end_date": g["game_date"],
                "categories": set(),
                "teams": set(),
                "regions": set(),
                "host_region": (g.get("host_region") or "").strip(),
                "game_count": 0,
                "event_count": 0,
            },
        )
        if not entry["host_region"] and (g.get("host_region") or "").strip():
            entry["host_region"] = g["host_region"].strip()
        entry["start_date"] = min(entry["start_date"], g["game_date"])
        entry["end_date"] = max(entry["end_date"], g["game_date"])
        entry["categories"].add(g["category"])
        entry["teams"].add(g["team_a"])
        entry["teams"].add(g["team_b"])
        for tn in (g["team_a"], g["team_b"]):
            if tn in teams_meta:
                entry["regions"].add(teams_meta[tn]["region_sido"])
        entry["game_count"] += 1
        entry["event_count"] += ev_cnt.get(g["id"], 0)

    out = []
    for entry in t_map.values():
        entry["categories_str"] = ", ".join(sorted(entry["categories"]))
        entry["team_count"] = len(entry["teams"])
        entry["regions_str"] = ", ".join(sorted(entry["regions"])) if entry["regions"] else "-"
        entry["host_region"] = entry["host_region"] or entry["regions_str"]
        out.append(entry)
    out.sort(key=lambda x: x["end_date"], reverse=True)
    return out


def get_games_by_tournament(tournament_name: str):
    """특정 대회에 속한 경기 일정·결과(양 팀 스코어 포함)를 반환한다."""
    conn = get_connection()
    try:
        games = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM games WHERE tournament = ? ORDER BY game_date ASC, id ASC",
                (tournament_name,),
            ).fetchall()
        ]
        pts_rows = conn.execute(
            """
            SELECT e.game_id, p.team_name, COALESCE(SUM(e.points), 0) AS pts, COUNT(e.id) AS ev_cnt
            FROM events e JOIN players p ON COALESCE(e.original_player_id, e.player_id) = p.id
            GROUP BY e.game_id, p.team_name
            """
        ).fetchall()
    finally:
        conn.close()

    score_map = {(r["game_id"], r["team_name"]): (r["pts"], r["ev_cnt"]) for r in pts_rows}
    for g in games:
        sa, ca = score_map.get((g["id"], g["team_a"]), (0, 0))
        sb, cb = score_map.get((g["id"], g["team_b"]), (0, 0))
        # AI 이벤트가 아직 없는 '분석중' 경기는 협회 공식 스코어를 우선 표시
        sa, sb = resolve_display_score(sa, sb, g.get("score_a_official"), g.get("score_b_official"))
        g["score_a"] = sa
        g["score_b"] = sb
        g["event_count"] = ca + cb
        g["analysis_status"] = g.get("analysis_status") or "완료"
        g["round_label"] = g.get("round_label") or ""
        if sa > sb:
            g["winner"] = g["team_a"]
        elif sb > sa:
            g["winner"] = g["team_b"]
        else:
            # W1: 점수가 아직 없는 0:0 경기는 무승부가 아니다(결과 미정) → 빈 값
            g["winner"] = "무승부" if (sa or sb) else ""
    return games


def resolve_display_score(ev_a, ev_b, official_a, official_b):
    """화면에 보여 줄 스코어를 정한다.
    이벤트(영상 분석) 득점 합이 공식 스코어보다 적으면 부분 분석으로 보고 공식 스코어를 우선한다.
    공식 스코어가 없거나 0:0 자리표시값이면 이벤트 합을 그대로 쓴다."""
    ev_a, ev_b = int(ev_a or 0), int(ev_b or 0)
    if official_a is None or official_b is None:
        return ev_a, ev_b
    try:
        oa, ob = int(official_a), int(official_b)
    except (TypeError, ValueError):
        return ev_a, ev_b
    if oa + ob <= 0:
        return ev_a, ev_b
    if (ev_a == 0 and ev_b == 0) or ev_a < oa or ev_b < ob:
        return oa, ob
    return ev_a, ev_b


def get_filtered_games(sido: str = "전체", category: str = "전체", query: str = "", date_str: str = None):
    """지역(시·도)·종별·팀명/선수명/대회명 검색·날짜 조건으로 전체 경기를 필터링해 최신순 반환한다."""
    conn = get_connection()
    try:
        games = [
            dict(r)
            for r in conn.execute("SELECT * FROM games ORDER BY game_date DESC, id DESC").fetchall()
        ]
        teams_meta = {r["team_name"]: dict(r) for r in conn.execute("SELECT * FROM teams").fetchall()}
        pts_rows = conn.execute(
            """
            SELECT e.game_id, p.team_name, COALESCE(SUM(e.points), 0) AS pts, COUNT(e.id) AS ev_cnt
            FROM events e JOIN players p ON COALESCE(e.original_player_id, e.player_id) = p.id
            GROUP BY e.game_id, p.team_name
            """
        ).fetchall()
        # 각 경기에 출전(또는 소속팀에 등록)된 선수명·등번호 매핑 (공개 선수만 실명 검색 허용)
        game_players_rows = conn.execute(
            """
            SELECT DISTINCT e.game_id, p.real_name, p.jersey_no, p.is_name_public
            FROM events e JOIN players p ON COALESCE(e.original_player_id, e.player_id) = p.id
            WHERE p.jersey_no NOT IN ('미상', '벤치')
            """
        ).fetchall()
        team_players_rows = conn.execute(
            "SELECT team_name, real_name, jersey_no, is_name_public FROM players WHERE jersey_no NOT IN ('미상', '벤치')"
        ).fetchall()
    finally:
        conn.close()

    score_map = {(r["game_id"], r["team_name"]): (r["pts"], r["ev_cnt"]) for r in pts_rows}
    g_player_map = {}
    for r in game_players_rows:
        rname = (r["real_name"] or "") if r["is_name_public"] else ""
        g_player_map.setdefault(r["game_id"], []).append(f"{rname} #{r['jersey_no']}")
    t_player_map = {}
    for r in team_players_rows:
        rname = (r["real_name"] or "") if r["is_name_public"] else ""
        t_player_map.setdefault(r["team_name"], []).append(f"{rname} #{r['jersey_no']}")

    q = (query or "").strip().lower()
    out = []
    for g in games:
        if date_str and g["game_date"] != date_str:
            continue
        if category != "전체" and g["category"] != category:
            continue

        host_reg = (g.get("host_region") or "").strip()
        reg_sidos = set()
        reg_fulls = set()
        if host_reg:
            reg_fulls.add(host_reg)
            # '경기도 수원시' -> '경기도', '서울특별시' -> '서울특별시', '충청북도 제천시' -> '충청북도'
            reg_sidos.add(host_reg.split()[0])
        for tn in (g["team_a"], g["team_b"]):
            if tn in teams_meta:
                reg_sidos.add(teams_meta[tn]["region_sido"])
                reg_fulls.add(f"{teams_meta[tn]['region_sido']} {teams_meta[tn]['region_sigungu']}")

        if sido != "전체" and sido not in reg_sidos:
            continue

        # 검색어(팀명·선수명·대회명·지역) 매칭
        p_tokens = g_player_map.get(g["id"], [])
        if not p_tokens:
            p_tokens = t_player_map.get(g["team_a"], []) + t_player_map.get(g["team_b"], [])
        search_blob = " ".join(
            [
                g["tournament"],
                g["category"],
                g.get("round_label") or "",
                g["team_a"],
                g["team_b"],
                host_reg,
                " ".join(reg_fulls),
                " ".join(p_tokens),
            ]
        ).lower()
        if q and q not in search_blob:
            continue

        sa, ca = score_map.get((g["id"], g["team_a"]), (0, 0))
        sb, cb = score_map.get((g["id"], g["team_b"]), (0, 0))
        sa, sb = resolve_display_score(sa, sb, g.get("score_a_official"), g.get("score_b_official"))
        g["score_a"] = sa
        g["score_b"] = sb
        g["event_count"] = ca + cb
        g["analysis_status"] = g.get("analysis_status") or "완료"
        g["round_label"] = g.get("round_label") or ""
        g["regions_str"] = ", ".join(sorted(reg_sidos)) if reg_sidos else "-"
        g["host_region"] = host_reg or g["regions_str"]
        if sa > sb:
            g["winner"] = g["team_a"]
        elif sb > sa:
            g["winner"] = g["team_b"]
        else:
            # W1: 점수가 아직 없는 0:0 경기는 무승부가 아니다(결과 미정) → 빈 값
            g["winner"] = "무승부" if (sa or sb) else ""
        out.append(g)
    return out


def get_game_player_stats(game_id: int, include_unknown: bool = False, sort_by: str = "득점순"):
    """특정 1경기의 양 팀 실제 출전(이벤트 기록) 선수별 박스스코어를 반환한다.
    - 타 종별(U10/U12/U15) 미출전 선수가 섞이는 현상을 차단하고,
      올려치기 출전 선수(예: U10 선수가 U12 경기에 실제 출전)는 이벤트 존재 기준으로 100% 보존한다.
    """
    conn = get_connection()
    try:
        game = conn.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
        if not game:
            return None, []
        game = dict(game)
        g_cat = game.get("category") or "유소년 U12"
        rows = conn.execute(
            """
            SELECT
                e.player_id AS player_id,
                p.team_name,
                p.jersey_no,
                COALESCE(p.real_name, '') AS real_name,
                p.is_name_public,
                COALESCE(MAX(t.region_sido), '미지정') AS region_sido,
                COALESCE(MAX(t.region_sigungu), '미지정') AS region_sigungu,
                1 AS games_played,
                COALESCE(SUM(e.points), 0) AS total_pts,
                SUM(CASE WHEN e.event_type = '2점' THEN 1 ELSE 0 END) AS fg2,
                SUM(CASE WHEN e.event_type = '2점실패' THEN 1 ELSE 0 END) AS fg2_miss,
                SUM(CASE WHEN e.event_type = '3점' THEN 1 ELSE 0 END) AS fg3,
                SUM(CASE WHEN e.event_type = '3점실패' THEN 1 ELSE 0 END) AS fg3_miss,
                SUM(CASE WHEN e.event_type = '자유투' THEN 1 ELSE 0 END) AS ft,
                SUM(CASE WHEN e.event_type = '자유투실패' THEN 1 ELSE 0 END) AS ft_miss,
                SUM(CASE WHEN e.event_type IN ('리바운드', '공격리바운드', '수비리바운드') THEN 1 ELSE 0 END) AS reb,
                SUM(CASE WHEN e.event_type = '공격리바운드' OR (e.event_type = '리바운드' AND e.memo LIKE '%공격%') THEN 1 ELSE 0 END) AS oreb,
                SUM(CASE WHEN e.event_type = '어시스트' THEN 1 ELSE 0 END) AS ast,
                SUM(CASE WHEN e.event_type = '스틸' THEN 1 ELSE 0 END) AS stl,
                SUM(CASE WHEN e.event_type = '블록' THEN 1 ELSE 0 END) AS blk,
                SUM(CASE WHEN e.event_type = '턴오버' THEN 1 ELSE 0 END) AS tov,
                SUM(CASE WHEN e.event_type = '파울' THEN 1 ELSE 0 END) AS pf,
                SUM(CASE WHEN e.event_type = '파울유도' THEN 1 ELSE 0 END) AS fd,
                SUM(CASE WHEN e.timestamp_sec > 0 THEN 1 ELSE 0 END) AS video_ev_cnt
            FROM events e
            JOIN players p ON p.id = COALESCE(e.original_player_id, e.player_id)
            LEFT JOIN teams t ON p.team_name = t.team_name
            WHERE e.game_id = ? AND p.team_name IN (?, ?)
            GROUP BY p.id, e.player_id
            """,
            (game_id, game["team_a"], game["team_b"]),
        ).fetchall()
    finally:
        conn.close()

    out = []
    for row in rows:
        r = dict(row)
        if not include_unknown and r["jersey_no"] in ("미상", "벤치"):
            continue
        r["category"] = g_cat
        r["region_sido"] = normalize_region_sido(r["region_sido"])
        r["region_full"] = f"{r['region_sido']} {r['region_sigungu']}"
        r["player_label"] = format_player_label(r["team_name"], r["jersey_no"], r["real_name"], r["is_name_public"])
        rn_clean = r["real_name"].strip()
        r["name_display"] = (
            rn_clean
            if (r["is_name_public"] and rn_clean and "#" not in rn_clean)
            else ("-" if r["jersey_no"] in ("미상", "벤치") else "미등록")
        )
        _enrich_kbl_stats(r)
        r["ppg"] = float(r["total_pts"])
        r["rpg"] = float(r["reb"])
        r["apg"] = float(r["ast"])
        r["spg"] = float(r["stl"])
        r["bpg"] = float(r["blk"])
        r["tpg"] = float(r["tov"])
        r["fg3_pg"] = float(r["fg3"])
        r["fd_pg"] = float(r["fd"])
        r["eff_pg"] = float(r["eff"])
        out.append(r)

    def sk(r):
        is_sp = 1 if r["jersey_no"] in ("미상", "벤치") else 0
        jn = int(r["jersey_no"]) if str(r["jersey_no"]).isdigit() else 999
        if sort_by == "등번호순":
            return (is_sp, jn, -r["total_pts"])
        if sort_by == "공헌도(EFF)순":
            return (is_sp, -r["eff"], -r["total_pts"], jn)
        if sort_by == "야투율순":
            return (is_sp, -r["fg_pct_val"], -r["fg_made"], jn)
        if sort_by == "리바운드순":
            return (is_sp, -r["reb"], -r["total_pts"], jn)
        if sort_by == "어시스트순":
            return (is_sp, -r["ast"], -r["total_pts"], jn)
        if sort_by == "스틸순":
            return (is_sp, -r["stl"], -r["total_pts"], jn)
        if sort_by == "블록순":
            return (is_sp, -r["blk"], -r["total_pts"], jn)
        if sort_by == "3점슛순":
            return (is_sp, -r["fg3"], -r["total_pts"], jn)
        return (is_sp, -r["total_pts"], -r["eff"], -r["reb"], jn)

    out.sort(key=sk)
    return game, out


def get_team_rankings(
    category_filter: str = "전체",
    region_filter: str = "전체",
    sido_filter: str = "전체",
    sigungu_filter: str = "전체",
):
    """팀별 순위(경기수, 승/패, 평균득점, 리바운드, 어시스트, 스틸)를 집계한다."""
    conn = get_connection()
    try:
        games = [dict(r) for r in conn.execute("SELECT * FROM games").fetchall()]
        teams_meta = {
            r["team_name"]: dict(r)
            for r in conn.execute("SELECT * FROM teams").fetchall()
        }

        # 경기별·팀별 득점 및 스탯 집계
        stats_rows = conn.execute(
            """
            SELECT
                e.game_id,
                p.team_name,
                COALESCE(SUM(e.points), 0) AS pts,
                SUM(CASE WHEN e.event_type IN ('리바운드', '공격리바운드', '수비리바운드') THEN 1 ELSE 0 END) AS reb,
                SUM(CASE WHEN e.event_type = '어시스트' THEN 1 ELSE 0 END) AS ast,
                SUM(CASE WHEN e.event_type = '스틸' THEN 1 ELSE 0 END) AS stl,
                SUM(CASE WHEN e.event_type = '3점' THEN 1 ELSE 0 END) AS fg3
            FROM events e
            JOIN players p ON COALESCE(e.original_player_id, e.player_id) = p.id
            GROUP BY e.game_id, p.team_name
            """
        ).fetchall()
    finally:
        conn.close()

    game_team_stats = {}
    for r in stats_rows:
        game_team_stats[(r["game_id"], r["team_name"])] = dict(r)

    team_agg = {}
    for g in games:
        g_cat = g["category"]
        # W1: 점수가 아직 없는 경기(분석 대기 0:0)는 팀 반복문에 들어가기 전에 건너뛴다.
        #     → 경기 수·무승부·평균 득점·참가 대회 수 어디에도 들어가지 않는다(예전에는 0승 0패 N무로 집계됐다).
        if is_unscored_game(
            g.get("score_a_official"),
            g.get("score_b_official"),
            game_team_stats.get((g["id"], g["team_a"]), {}).get("pts"),
            game_team_stats.get((g["id"], g["team_b"]), {}).get("pts"),
        ):
            continue
        for tname, opp in ((g["team_a"], g["team_b"]), (g["team_b"], g["team_a"])):
            meta = teams_meta.get(
                tname,
                {"region_sido": "미지정", "region_sigungu": "미지정", "category": g_cat},
            )
            # 다종별 학원(U10/U12/U15)의 전적이 한 종별로 뭉치지 않도록 경기 종별(g.category)로 분리 집계
            t_cat = g_cat or meta.get("category") or "유소년 U12"
            if category_filter != "전체" and t_cat != category_filter:
                continue
            r_sido = normalize_region_sido(meta.get("region_sido", ""))
            r_sigungu = (meta.get("region_sigungu") or "미지정").strip()
            region_full = f"{r_sido} {r_sigungu}"
            if region_filter != "전체" and region_filter not in (r_sido, region_full):
                continue
            if sido_filter != "전체" and r_sido != normalize_region_sido(sido_filter):
                continue
            if sigungu_filter != "전체" and r_sigungu != sigungu_filter:
                continue

            canon_name = clean_team_display_name(tname)
            agg_key = (canon_name, t_cat)
            entry = team_agg.setdefault(
                agg_key,
                {
                    "team_name": canon_name,
                    "display_team_name": canon_name,
                    "category": t_cat,
                    "region_sido": r_sido,
                    "region_sigungu": r_sigungu,
                    "region_full": region_full,
                    "games": 0,
                    "wins": 0,
                    "losses": 0,
                    "draws": 0,
                    "pts_for": 0,
                    "pts_against": 0,
                    "reb": 0,
                    "ast": 0,
                    "stl": 0,
                    "fg3": 0,
                    "_game_ids": set(),
                    "_tournaments": set(),
                },
            )
            if g["id"] in entry["_game_ids"]:
                continue
            entry["_game_ids"].add(g["id"])
            tour_norm = re.sub(r"\s*(?:\d+차|예선|결선|결승|준결승|본선|\d+R|\d+경기).*$", "", str(g.get("tournament") or "").strip())
            if tour_norm:
                entry["_tournaments"].add(tour_norm)
            if entry["region_sido"] in ("미지정", "전국", "") and r_sido not in ("미지정", "전국", ""):
                entry["region_sido"] = r_sido
                entry["region_sigungu"] = r_sigungu
                entry["region_full"] = region_full
            my_s = game_team_stats.get((g["id"], tname), {"pts": 0, "reb": 0, "ast": 0, "stl": 0, "fg3": 0})
            op_s = game_team_stats.get((g["id"], opp), {"pts": 0})
            my_pts = my_s["pts"]
            op_pts = op_s["pts"]
            has_official = (g.get("score_a_official") is not None and g.get("score_b_official") is not None)
            if has_official and (g.get("analysis_status") == "분석중" or (my_pts == 0 and op_pts == 0)):
                my_pts = int(g["score_a_official"]) if tname == g["team_a"] else int(g["score_b_official"])
                op_pts = int(g["score_b_official"]) if tname == g["team_a"] else int(g["score_a_official"])
            entry["games"] += 1
            entry["pts_for"] += my_pts
            entry["pts_against"] += op_pts
            entry["reb"] += my_s["reb"]
            entry["ast"] += my_s["ast"]
            entry["stl"] += my_s["stl"]
            entry["fg3"] += my_s["fg3"]
            if my_pts > op_pts:
                entry["wins"] += 1
            elif my_pts < op_pts:
                entry["losses"] += 1
            else:
                entry["draws"] += 1

    result = []
    for entry in team_agg.values():
        gcnt = max(1, entry["games"])
        tcnt = max(1, len(entry.pop("_tournaments", set())))
        entry.pop("_game_ids", None)
        entry["rec_v"] = TEAM_RECORD_VERSION
        entry["tournaments"] = tcnt
        entry["win_rate"] = round((entry["wins"] / gcnt) * 100, 1)
        # 베이지안 보정승률((승+2)/(경기+4)): 소표본·단일대회 전승팀의 100% 왜곡 방지
        entry["power_win_rate"] = round(((entry["wins"] + 2) / (gcnt + 4)) * 100, 1)
        entry["avg_pts"] = round(entry["pts_for"] / gcnt, 1)
        entry["avg_allowed"] = round(entry["pts_against"] / gcnt, 1)
        entry["pt_diff"] = round((entry["pts_for"] - entry["pts_against"]) / gcnt, 1)
        result.append(entry)

    result.sort(key=lambda x: (-x["power_win_rate"], -x["tournaments"], -x["games"], -x["pt_diff"], -x["avg_pts"]))
    return result


def get_region_rankings(
    category_filter: str = "전체",
    sido_filter: str = "전체",
    level: str = "시·군·구별",
    team_rows=None,
    players=None,
):
    """지역별(시·도별 또는 시·군·구별) 팀 수, 승률, 평균 득점, 지역 최다 득점 선수를 집계한다.
    team_rows·players 에 미리 읽어 둔 전체 팀 전적(get_team_rankings)·선수 요약(get_player_stats_summary, 필터 전)을
    넘기면 DB를 다시 집계하지 않고 같은 규칙(종별·시도 필터, 정렬)으로 계산한다
    (W1: 요청마다 전체 경기·이벤트를 두 번 훑던 10초대 집계를 메모리 계산으로 바꾼다). 넘긴 목록·행은 바꾸지 않는다."""
    want_sido = normalize_region_sido(sido_filter) if sido_filter != "전체" else ""
    if team_rows is None:
        team_rows = get_team_rankings(category_filter=category_filter, sido_filter=sido_filter)
    else:
        team_rows = [
            t for t in team_rows
            if (category_filter == "전체" or t.get("category") == category_filter)
            and (not want_sido or normalize_region_sido(t.get("region_sido", "")) == want_sido)
        ]
        # get_team_rankings 와 같은 순서(보정승률 → 대회 수 → 경기 수 → 득실차 → 평균득점) = 지역 "대표 팀" 선정 기준
        team_rows.sort(key=lambda x: (
            -float(x.get("power_win_rate") or 0), -int(x.get("tournaments") or 0), -int(x.get("games") or 0),
            -float(x.get("pt_diff") or 0), -float(x.get("avg_pts") or 0),
        ))
    if players is None:
        players = get_player_stats_summary(
            category_filter=category_filter,
            sido_filter=sido_filter,
            include_unknown=False,
            sort_by="득점순",
            rank_mode="평균",
        )
    else:
        players = [
            p for p in players
            if p.get("jersey_no") not in ("미상", "벤치")
            and (category_filter == "전체" or p.get("category") == category_filter)
            and (not want_sido or normalize_region_sido(p.get("region_sido", "")) == want_sido)
        ]
        # get_player_stats_summary(sort_by="득점순", rank_mode="평균") 와 같은 순서 = 지역 "최다 득점자" 선정 기준
        players.sort(key=lambda p: (
            -float(p.get("ppg") or 0), -float(p.get("eff_pg") or 0), -float(p.get("rpg") or 0),
            int(p["jersey_no"]) if str(p.get("jersey_no")).isdigit() else 999,
        ))

    region_mvp = {}
    for p in players:
        if int(p.get("games_played") or 0) <= 0:
            continue
        if is_malformed_tournament_team(p.get("team_name", "")):
            continue
        r_sido = normalize_region_sido(p.get("region_sido", ""))
        if r_sido == "미지정":
            continue
        key = r_sido if level == "시·도별" else f"{r_sido} {p.get('region_sigungu', '미지정')}"
        if level != "시·도별" and p.get("region_sigungu", "미지정") == "미지정":
            continue
        if key not in region_mvp:
            clean_tn = clean_team_display_name(p.get("team_name") or "")
            # 미리 읽어 둔 선수 요약에는 player_label 이 없는 행(사전 집계 전 신규 선수를 실시간으로 계산한 행)도 섞일 수 있다
            # → 없으면 같은 형식("#등번호 이름")으로 만들어 쓴다. (없는 키를 바로 읽으면 지역 순위 전체가 500 이 된다)
            label = p.get("player_label")
            if not label:
                nm = str(p.get("name_display") or "").strip()
                no = p.get("jersey_no")
                no = ("" if no is None else str(no).strip()) or "미상"      # 등번호가 비어 있어도 "#None" 으로 찍히지 않게(등번호 0 은 그대로)
                label = f"#{no} {nm}" if nm and nm != "미등록" else f"#{no} (이름 미등록)"
            region_mvp[key] = f"{clean_tn} {label} (평균 {p.get('ppg') or 0}점)"

    reg_agg = {}
    for t in team_rows:
        if is_malformed_tournament_team(t.get("team_name", "")):
            continue
        r_sido = normalize_region_sido(t.get("region_sido", ""))
        if r_sido == "미지정":
            continue
        if level != "시·도별" and t.get("region_sigungu", "미지정") == "미지정":
            continue
        key = r_sido if level == "시·도별" else f"{r_sido} {t['region_sigungu']}"
        clean_tn = t.get("display_team_name") or clean_team_display_name(t["team_name"])
        entry = reg_agg.setdefault(
            key,
            {
                "region_full": key,
                "region_sido": r_sido,
                "region_sigungu": "-" if level == "시·도별" else t["region_sigungu"],
                "team_count": 0,
                "total_games": 0,
                "total_wins": 0,
                "total_pts": 0,
                "top_team": clean_tn,
                "region_mvp": region_mvp.get(key, "-"),
            },
        )
        entry["team_count"] += 1
        entry["total_games"] += t["games"]
        entry["total_wins"] += t["wins"]
        entry["total_pts"] += t["pts_for"]

    out = []
    for entry in reg_agg.values():
        g = max(1, entry["total_games"])
        entry["win_rate"] = round((entry["total_wins"] / g) * 100, 1)
        entry["avg_pts"] = round(entry["total_pts"] / g, 1)
        out.append(entry)

    out.sort(key=lambda x: (-x["win_rate"], -x["avg_pts"], -x["team_count"]))
    return out


def get_player_events(player_id: int, conn=None):
    """특정 선수의 모든 스탯 이벤트(유튜브 링크 포함)를 반환한다. conn 을 넘기면 그 연결을 재사용한다."""
    if conn is None:   # 연결을 넘겨받지 않았으면 직접 열고 반드시 닫는다(넘겨받은 연결은 호출자가 닫는다)
        conn = get_connection()
        try:
            return get_player_events(player_id, conn=conn)
        finally:
            conn.close()
    rows = conn.execute(
        """
        SELECT
            e.*,
            g.tournament, g.game_date, g.category, g.team_a, g.team_b, g.youtube_id, g.youtube_url,
            p.team_name, p.jersey_no, COALESCE(p.real_name, '') AS real_name, p.is_name_public
        FROM events e
        JOIN games g ON e.game_id = g.id
        JOIN players p ON COALESCE(e.original_player_id, e.player_id) = p.id
        WHERE e.player_id = ?
        ORDER BY g.game_date DESC, e.timestamp_sec ASC
        """,
        (player_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def get_player_season_history(player_id: int, conn=None):
    """선수의 시즌(연도)·종별(U10→U11→U12...) 성장 이력 스탯을 시간순으로 반환한다. conn 을 넘기면 그 연결을 재사용한다."""
    if conn is None:   # 연결을 넘겨받지 않았으면 직접 열고 반드시 닫는다(넘겨받은 연결은 호출자가 닫는다)
        conn = get_connection()
        try:
            return get_player_season_history(player_id, conn=conn)
        finally:
            conn.close()
    # (쓰지 않던 SELECT * FROM players 선조회 제거 — 없는 선수는 아래 집계가 빈 결과를 낸다)
    # 상단 요약·경기일지·샷차트가 모두 동일한 단일 player_id 기준으로 일치하도록 통일
    # (승인된 병합은 merge_requests가 events.player_id를 이미 통합함)
    pids = [player_id]

    placeholders = ",".join("?" for _ in pids)
    rows = conn.execute(
        f"""
        SELECT
            substr(g.game_date, 1, 4) AS season_year,
            g.category AS category,
            p.team_name AS team_name,
            MAX(p.jersey_no) AS jersey_no,
            COUNT(DISTINCT g.id) AS games_played,
            COALESCE(SUM(e.points), 0) AS total_pts,
            SUM(CASE WHEN e.event_type = '2점' THEN 1 ELSE 0 END) AS fg2,
            SUM(CASE WHEN e.event_type = '2점실패' THEN 1 ELSE 0 END) AS fg2_miss,
            SUM(CASE WHEN e.event_type = '3점' THEN 1 ELSE 0 END) AS fg3,
            SUM(CASE WHEN e.event_type = '3점실패' THEN 1 ELSE 0 END) AS fg3_miss,
            SUM(CASE WHEN e.event_type = '자유투' THEN 1 ELSE 0 END) AS ft,
            SUM(CASE WHEN e.event_type = '자유투실패' THEN 1 ELSE 0 END) AS ft_miss,
            SUM(CASE WHEN e.event_type IN ('리바운드', '공격리바운드', '수비리바운드') THEN 1 ELSE 0 END) AS reb,
            SUM(CASE WHEN e.event_type = '공격리바운드' OR (e.event_type = '리바운드' AND e.memo LIKE '%공격%') THEN 1 ELSE 0 END) AS oreb,
            SUM(CASE WHEN e.event_type = '어시스트' THEN 1 ELSE 0 END) AS ast,
            SUM(CASE WHEN e.event_type = '스틸' THEN 1 ELSE 0 END) AS stl,
            SUM(CASE WHEN e.event_type = '블록' THEN 1 ELSE 0 END) AS blk,
            SUM(CASE WHEN e.event_type = '턴오버' THEN 1 ELSE 0 END) AS tov,
            SUM(CASE WHEN e.event_type = '파울' THEN 1 ELSE 0 END) AS pf,
            SUM(CASE WHEN e.event_type = '파울유도' THEN 1 ELSE 0 END) AS fd
        FROM events e
        JOIN games g ON e.game_id = g.id
        JOIN players p ON COALESCE(e.original_player_id, e.player_id) = p.id
        WHERE e.player_id IN ({placeholders})
        GROUP BY substr(g.game_date, 1, 4), g.category, p.team_name
        ORDER BY season_year DESC, g.category DESC
        """,
        pids,
    ).fetchall()

    out = []
    for row in rows:
        r = dict(row)
        _enrich_kbl_stats(r)
        gp = max(1, r["games_played"])
        r["ppg"] = round(r["total_pts"] / gp, 1)
        r["rpg"] = round(r["reb"] / gp, 1)
        r["apg"] = round(r["ast"] / gp, 1)
        r["spg"] = round(r["stl"] / gp, 1)
        r["eff_pg"] = round(r["eff"] / gp, 1)
        out.append(r)
    return out


def get_game_quarter_points(game_id: int, team_a: str, team_b: str, conn=None):
    """W2-3: 경기 1개의 쿼터별·팀별 득점(조회 1회). 쿼터 전용 컬럼이 없어 장면 메모의 '1Q'·'1쿼터'·'연장' 표시로 나눈다
    (pick_best_video_for_event 와 같은 규칙). 표시가 없는 득점은 quarter=None 으로 따로 센다. 연장은 5."""
    if conn is None:
        conn = get_connection()
        try:
            return get_game_quarter_points(game_id, team_a, team_b, conn=conn)
        finally:
            conn.close()
    rows = conn.execute(
        """
        SELECT p.team_name AS team_name,
               CASE
                   WHEN e.memo LIKE '%연장%' THEN 5
                   WHEN e.memo LIKE '%1Q%' OR e.memo LIKE '%1쿼터%' THEN 1
                   WHEN e.memo LIKE '%2Q%' OR e.memo LIKE '%2쿼터%' THEN 2
                   WHEN e.memo LIKE '%3Q%' OR e.memo LIKE '%3쿼터%' THEN 3
                   WHEN e.memo LIKE '%4Q%' OR e.memo LIKE '%4쿼터%' THEN 4
                   ELSE NULL
               END AS quarter,
               COALESCE(SUM(e.points), 0) AS pts
        FROM events e
        JOIN players p ON p.id = COALESCE(e.original_player_id, e.player_id)
        WHERE e.game_id = ? AND e.points > 0 AND p.team_name IN (?, ?)
        GROUP BY 1, 2
        """,
        (game_id, team_a, team_b),
    ).fetchall()
    return [dict(r) for r in rows]


def get_player_game_log(player_id: int, conn=None):
    """특정 선수의 경기별 기록지(Game Log)를 최신순으로 반환한다. conn 을 넘기면 그 연결을 재사용한다."""
    if conn is None:   # 연결을 넘겨받지 않았으면 직접 열고 반드시 닫는다(넘겨받은 연결은 호출자가 닫는다)
        conn = get_connection()
        try:
            return get_player_game_log(player_id, conn=conn)
        finally:
            conn.close()
    # (쓰지 않던 SELECT * FROM players 선조회 제거 — 없는 선수는 아래 집계가 빈 결과를 낸다)
    # 상단 요약(games_played)과 하단 경기별 기록지(game_log)가 항상 100% 일치하도록 동일 player_id 기준 사용
    pids = [player_id]

    placeholders = ",".join("?" for _ in pids)
    rows = conn.execute(
        f"""
        SELECT
            g.id AS game_id,
            g.game_date,
            g.tournament,
            g.category,
            g.round_label,
            g.team_a,
            g.team_b,
            g.score_a_official,
            g.score_b_official,
            COALESCE(g.youtube_id, '') AS youtube_id,
            COALESCE(g.youtube_url, '') AS youtube_url,
            COALESCE(g.video_link_type, '') AS video_link_type,
            COALESCE(g.video_start_sec, 0) AS video_start_sec,
            MAX(p.team_name) AS my_team,
            COALESCE(SUM(e.points), 0) AS total_pts,
            SUM(CASE WHEN e.event_type = '2점' THEN 1 ELSE 0 END) AS fg2,
            SUM(CASE WHEN e.event_type = '2점실패' THEN 1 ELSE 0 END) AS fg2_miss,
            SUM(CASE WHEN e.event_type = '3점' THEN 1 ELSE 0 END) AS fg3,
            SUM(CASE WHEN e.event_type = '3점실패' THEN 1 ELSE 0 END) AS fg3_miss,
            SUM(CASE WHEN e.event_type = '자유투' THEN 1 ELSE 0 END) AS ft,
            SUM(CASE WHEN e.event_type = '자유투실패' THEN 1 ELSE 0 END) AS ft_miss,
            SUM(CASE WHEN e.event_type IN ('리바운드', '공격리바운드', '수비리바운드') THEN 1 ELSE 0 END) AS reb,
            SUM(CASE WHEN e.event_type = '공격리바운드' OR (e.event_type = '리바운드' AND e.memo LIKE '%공격%') THEN 1 ELSE 0 END) AS oreb,
            SUM(CASE WHEN e.event_type = '어시스트' THEN 1 ELSE 0 END) AS ast,
            SUM(CASE WHEN e.event_type = '스틸' THEN 1 ELSE 0 END) AS stl,
            SUM(CASE WHEN e.event_type = '블록' THEN 1 ELSE 0 END) AS blk,
            SUM(CASE WHEN e.event_type = '턴오버' THEN 1 ELSE 0 END) AS tov,
            SUM(CASE WHEN e.event_type = '파울' THEN 1 ELSE 0 END) AS pf,
            SUM(CASE WHEN e.event_type = '파울유도' THEN 1 ELSE 0 END) AS fd
        FROM events e
        JOIN games g ON e.game_id = g.id
        JOIN players p ON COALESCE(e.original_player_id, e.player_id) = p.id
        WHERE e.player_id IN ({placeholders})
        GROUP BY g.id
        ORDER BY g.game_date DESC, g.id DESC
        """,
        pids,
    ).fetchall()

    gids = [r["game_id"] for r in rows]
    if gids:
        g_ph = ",".join("?" for _ in gids)
        pts_rows = conn.execute(
            f"""
            SELECT e.game_id, p.team_name, COALESCE(SUM(e.points), 0) AS pts
            FROM events e JOIN players p ON COALESCE(e.original_player_id, e.player_id) = p.id
            WHERE e.game_id IN ({g_ph})
            GROUP BY e.game_id, p.team_name
            """,
            gids,
        ).fetchall()
    else:
        pts_rows = []

    score_map = {(r["game_id"], r["team_name"]): r["pts"] for r in pts_rows}
    out = []
    for row in rows:
        r = dict(row)
        _enrich_kbl_stats(r)
        sa = score_map.get((r["game_id"], r["team_a"]), 0)
        sb = score_map.get((r["game_id"], r["team_b"]), 0)
        if sa == 0 and sb == 0 and r.get("score_a_official") is not None and r.get("score_b_official") is not None:
            sa, sb = int(r["score_a_official"]), int(r["score_b_official"])
        if r["my_team"] == r["team_a"]:
            opp, my_s, opp_s = r["team_b"], sa, sb
        else:
            opp, my_s, opp_s = r["team_a"], sb, sa
        r["opponent"] = opp
        if my_s == 0 and opp_s == 0:
            # W1: 양 팀 점수가 아직 없는 경기(득점 장면 미집계)는 "무 (0:0)" 가짜 무승부로 쓰지 않는다.
            r["result_str"] = "결과 미집계"
        else:
            wl = "승" if my_s > opp_s else ("패" if my_s < opp_s else "무")
            r["result_str"] = f"{wl} ({my_s}:{opp_s})"
        out.append(r)
    return out


def get_game_events(game_id: int):
    """특정 경기의 전체 타임라인 이벤트를 시간순으로 반환한다."""
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT
                e.*,
                p.team_name, p.jersey_no, COALESCE(p.real_name, '') AS real_name, p.is_name_public
            FROM events e
            JOIN players p ON COALESCE(e.original_player_id, e.player_id) = p.id
            WHERE e.game_id = ?
            ORDER BY e.timestamp_sec ASC
            """,
            (game_id,),
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def add_game(
    tournament,
    game_date,
    category,
    team_a,
    team_b,
    youtube_url,
    region_a=("", ""),
    region_b=("", ""),
    host_region="",
    scoresheet_path="",
    scoresheet_memo="",
    submitted_by="",
    analysis_status="분석중",
) -> int:
    """새 경기와 팀 지역 메타데이터·첨부 기록지 정보를 DB에 추가한다.
    W1: 영상 주소는 http(s) 유튜브 주소만 받고, 받은 글자가 아니라 영상 ID로 다시 조립한 표준 주소를 저장한다."""
    yt_id = parse_youtube_url(youtube_url)
    if not yt_id:
        raise ValueError("올바른 유튜브 URL이 아닙니다.")
    youtube_url = canonical_youtube_url(yt_id)

    # 시·도가 입력된 경우에만 팀 지역을 업데이트하고, 비어있으면 기존 팀 정보를 보존한다.
    conn = get_connection()
    try:
        cur = conn.cursor()
        for tname, reg in [(team_a.strip(), region_a), (team_b.strip(), region_b)]:
            sido = (reg[0] or "").strip() if reg else ""
            sigungu = (reg[1] or "").strip() if reg else ""
            existing = cur.execute("SELECT id FROM teams WHERE team_name = ?", (tname,)).fetchone()
            if existing:
                if sido:
                    cur.execute(
                        "UPDATE teams SET region_sido = ?, region_sigungu = ? WHERE team_name = ?",
                        (sido, sigungu or "미지정", tname),
                    )
            else:
                cur.execute(
                    "INSERT INTO teams (team_name, region_sido, region_sigungu, category) VALUES (?, ?, ?, ?)",
                    (tname, sido or "미지정", sigungu or "미지정", category.strip()),
                )

        cur.execute(
            """
            INSERT INTO games (
                tournament, game_date, category, team_a, team_b, youtube_url, youtube_id,
                created_at, analysis_status, host_region, scoresheet_path, scoresheet_memo, submitted_by
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                tournament.strip(),
                game_date,
                category,
                team_a.strip(),
                team_b.strip(),
                youtube_url.strip(),
                yt_id,
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                analysis_status,
                (host_region or "").strip(),
                (scoresheet_path or "").strip(),
                (scoresheet_memo or "").strip(),
                (submitted_by or "").strip(),
            ),
        )
        gid = cur.lastrowid
        conn.commit()
    finally:
        conn.close()
    return gid


def update_game_scoresheet(game_id: int, scoresheet_path: str = "", scoresheet_memo: str = ""):
    """기존 등록 경기에 공식 기록지 파일 경로와 메모를 첨부한다."""
    conn = get_connection()
    try:
        if scoresheet_path:
            conn.execute(
                "UPDATE games SET scoresheet_path = ?, scoresheet_memo = CASE WHEN ? != '' THEN ? ELSE scoresheet_memo END WHERE id = ?",
                (scoresheet_path.strip(), scoresheet_memo.strip(), scoresheet_memo.strip(), game_id),
            )
        elif scoresheet_memo.strip():
            conn.execute(
                "UPDATE games SET scoresheet_memo = ? WHERE id = ?",
                (scoresheet_memo.strip(), game_id),
            )
        conn.commit()
    finally:
        conn.close()


def add_event(game_id: int, team_name: str, jersey_no: str, event_type: str, timestamp_sec: int, memo: str = "", source: str = "직접입력"):
    """스탯 이벤트 1건을 추가한다. (5대5 및 3x3 1점/2점 모두 지원)"""
    pts_map = {"1점": 1, "2점": 2, "3점": 3, "자유투": 1}
    points = pts_map.get(event_type, 0)
    player_id = get_or_create_player(team_name, jersey_no)
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO events (game_id, player_id, event_type, points, timestamp_sec, memo, source)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (game_id, player_id, event_type, points, int(timestamp_sec), memo.strip(), source),
        )
        conn.commit()
    finally:
        conn.close()


def submit_correction(event_id: int, suggested_jersey_no: str, reason: str):
    """학부모·코치가 등번호 수정 제안을 등록한다."""
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO corrections (event_id, suggested_jersey_no, reason, status, created_at)
            VALUES (?, ?, ?, '대기', ?)
            """,
            (event_id, str(suggested_jersey_no).strip(), reason.strip(), datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
        conn.commit()
    finally:
        conn.close()


def get_pending_corrections():
    """승인 대기 중인 수정 제안 목록을 반환한다."""
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT
                c.*,
                e.event_type, e.timestamp_sec, e.memo,
                p.team_name, p.jersey_no AS current_jersey_no,
                g.tournament, g.youtube_id
            FROM corrections c
            JOIN events e ON c.event_id = e.id
            JOIN players p ON COALESCE(e.original_player_id, e.player_id) = p.id
            JOIN games g ON e.game_id = g.id
            WHERE c.status = '대기'
            ORDER BY c.id DESC
            """
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def approve_correction(correction_id: int):
    """수정 제안을 승인하고 해당 이벤트의 선수를 새 등번호로 즉시 변경한다."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("BEGIN IMMEDIATE")
        row = cur.execute(
            """
            SELECT c.event_id, c.suggested_jersey_no, p.team_name
            FROM corrections c
            JOIN events e ON c.event_id = e.id
            JOIN players p ON COALESCE(e.original_player_id, e.player_id) = p.id
            WHERE c.id = ? AND c.status = '대기'
            """,
            (correction_id,),
        ).fetchone()
        if not row:
            return False
        player_key = (row["team_name"].strip(), row["suggested_jersey_no"].strip())
        cur.execute("INSERT OR IGNORE INTO players (team_name, jersey_no) VALUES (?, ?)", player_key)
        new_pid = cur.execute(
            "SELECT id FROM players WHERE team_name = ? AND jersey_no = ?", player_key
        ).fetchone()["id"]
        cur.execute(
            "UPDATE events SET player_id = ?, original_player_id = NULL, source = '검수완료' WHERE id = ?",
            (new_pid, row["event_id"]),
        )
        cur.execute("UPDATE corrections SET status = '승인' WHERE id = ?", (correction_id,))
        conn.commit()
    finally:
        conn.close()
    return True


def reject_correction(correction_id: int):
    """대기 중인 제안만 거절 처리한다."""
    conn = get_connection()
    try:
        result = conn.execute(
            "UPDATE corrections SET status = '거절' WHERE id = ? AND status = '대기'",
            (correction_id,),
        )
        conn.commit()
    finally:
        conn.close()
    return result.rowcount == 1


def update_player_consent(player_id: int, real_name: str | None, is_name_public: bool, birth_year=None):
    """법정대리인(부모)·감독·본인 동의 시 실명 공개 여부 및 출생연도를 업데이트한다."""
    conn = get_connection()
    try:
        name_value = real_name.strip() if real_name is not None else None
        if birth_year is not None:
            conn.execute(
                "UPDATE players SET real_name = COALESCE(?, real_name), is_name_public = ?, birth_year = ? WHERE id = ?",
                (name_value, 1 if is_name_public else 0, birth_year, player_id),
            )
        else:
            conn.execute(
                "UPDATE players SET real_name = COALESCE(?, real_name), is_name_public = ? WHERE id = ?",
                (name_value, 1 if is_name_public else 0, player_id),
            )
        conn.commit()
    finally:
        conn.close()


def get_official_records(team_filter: str = "전체", player_name: str = "", conn=None):
    """KBA i-리그 등 협회 공식 기록 테이블을 조회한다.
    팀·선수 이름 조건은 SQL WHERE 로 건다(선수 상세가 13,000여 행 전체를 읽어 파이썬에서 거르던 풀스캔 제거)."""
    where, params = [], []
    if team_filter != "전체":
        where.append("team_name = ?")
        params.append(team_filter)
    pname = (player_name or "").strip()
    if pname:
        where.append("player_name = ?")
        params.append(pname)
    sql = "SELECT * FROM official_records"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY team_name, pts DESC"
    if conn is None:   # 연결을 넘겨받지 않았으면 직접 열고 반드시 닫는다(넘겨받은 연결은 호출자가 닫는다)
        conn = get_connection()
        try:
            return get_official_records(team_filter, player_name, conn=conn)
        finally:
            conn.close()
    rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    out = []
    for r in rows:
        g = max(1, r["games"])
        r["ppg"] = round(r["pts"] / g, 1)
        r["rpg"] = round(r["reb"] / g, 1)
        r["apg"] = round(r["ast"] / g, 1)
        r["spg"] = round(r["stl"] / g, 1)
        out.append(r)
    return out


OFFICIAL_LIST_COLUMNS = (
    "id", "team_name", "jersey_no", "player_name", "league_name", "category",
    "games", "pts", "reb", "ast", "stl", "blk", "ppg", "rpg", "apg", "spg",
)


def get_official_record_rows(conn=None) -> list:
    """공식 기록 목록 화면용 경량 행 전체(OFFICIAL_LIST_COLUMNS 순서의 튜플).
    - 화면에 쓰는 열만 읽는다(출처 주소·비고 등은 싣지 않는다).
    - 정렬은 팀명 → 득점 내림차순 → id 로 고정한다(같은 득점이 많아도 페이지 경계에서 행이 겹치거나 빠지지 않게).
    - 팀명·리그명처럼 반복되는 문자열은 한 객체를 함께 쓰게 해 서버 메모리를 아낀다."""
    if conn is None:   # 연결을 넘겨받지 않았으면 직접 열고 반드시 닫는다
        conn = get_connection()
        try:
            return get_official_record_rows(conn=conn)
        finally:
            conn.close()
    rows = conn.execute(
        "SELECT id, team_name, jersey_no, player_name, league_name, category, games, pts, reb, ast, stl, blk"
        " FROM official_records ORDER BY team_name, pts DESC, id"
    ).fetchall()
    pool: dict = {}
    out = []
    for r in rows:
        games, pts, reb, ast, stl, blk = (int(r[k] or 0) for k in ("games", "pts", "reb", "ast", "stl", "blk"))
        g = max(1, games)
        texts = [str(r[k] if r[k] is not None else "") for k in ("team_name", "jersey_no", "player_name", "league_name", "category")]
        team, jersey, pname, league, cat = (pool.setdefault(s, s) for s in texts)
        out.append((
            int(r["id"]), team, jersey, pname, league, cat, games, pts, reb, ast, stl, blk,
            round(pts / g, 1), round(reb / g, 1), round(ast / g, 1), round(stl / g, 1),
        ))
    return out


def add_coach_feedback(event_id: int, comment: str, tag: str = "👍 굿플레이", coach_name: str = "감독"):
    """특정 타임라인 장면에 감독·코치 1:1 피드백 메모를 저장한다."""
    if not (comment or "").strip():
        return
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO coach_feedbacks (event_id, coach_name, tag, comment, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (event_id, coach_name.strip() or "감독", tag, comment.strip(), datetime.now().strftime("%Y-%m-%d %H:%M")),
        )
        conn.commit()
    finally:
        conn.close()


def get_feedbacks_for_events(event_ids: list, conn=None) -> dict:
    """여러 이벤트 ID에 대한 코치 피드백 목록을 {event_id: [dict, ...]} 형태로 반환한다."""
    if not event_ids:
        return {}
    if conn is None:   # 연결을 넘겨받지 않았으면 직접 열고 반드시 닫는다(넘겨받은 연결은 호출자가 닫는다)
        conn = get_connection()
        try:
            return get_feedbacks_for_events(event_ids, conn=conn)
        finally:
            conn.close()
    placeholders = ",".join("?" for _ in event_ids)
    rows = conn.execute(
        f"SELECT * FROM coach_feedbacks WHERE event_id IN ({placeholders}) ORDER BY id DESC",
        event_ids,
    ).fetchall()
    res = {}
    for r in rows:
        res.setdefault(r["event_id"], []).append(dict(r))
    return res


def get_feedbacks_for_player(player_id: int, conn=None) -> dict:
    """선수 1명의 모든 장면에 달린 코치 피드백을 JOIN 단일 쿼리로 {event_id: [dict, ...]} 형태로 반환한다.
    (선수 상세 전용: 이벤트 ID 수백 개를 IN 절로 넘기지 않는다. idx_coach_feedbacks_event_id 사용)"""
    if conn is None:   # 연결을 넘겨받지 않았으면 직접 열고 반드시 닫는다(넘겨받은 연결은 호출자가 닫는다)
        conn = get_connection()
        try:
            return get_feedbacks_for_player(player_id, conn=conn)
        finally:
            conn.close()
    rows = conn.execute(
        "SELECT cf.* FROM coach_feedbacks cf JOIN events e ON e.id = cf.event_id "
        "WHERE e.player_id = ? ORDER BY cf.id DESC",
        (player_id,),
    ).fetchall()
    res = {}
    for r in rows:
        res.setdefault(r["event_id"], []).append(dict(r))
    return res


def get_event_player_ids(event_id: int) -> list:
    """이벤트 1건에 연결된 선수 ID(현재·원래 선수)를 돌려준다. 선수 상세 캐시 무효화용."""
    with closing(get_connection()) as conn:
        row = conn.execute("SELECT player_id, original_player_id FROM events WHERE id = ?", (event_id,)).fetchone()
    if not row:
        return []
    return [int(v) for v in {row["player_id"], row["original_player_id"]} if v is not None]


def delete_coach_feedback(feedback_id: int):
    """코치 피드백 1건을 삭제한다."""
    conn = get_connection()
    try:
        conn.execute("DELETE FROM coach_feedbacks WHERE id = ?", (feedback_id,))
        conn.commit()
    finally:
        conn.close()


def register_game_video(
    game_id: int,
    youtube_url: str,
    camera_angle: str = "중앙 풀코트",
    quality_score: int = 1080,
    time_offset_sec: int = 0,
    best_for_team: str = "전체",
    best_for_half: str = "전체",
    source_type: str = "유튜브링크",
    uploader_name: str = "",
) -> dict:
    """
    동일 경기에 새 영상을 등록한다.
    1) 같은 각도(camera_angle)에 기존 영상이 있을 때:
       - 더 좋은 화질(quality_score > 기존)이면 새 영상을 해당 각도 대표(is_primary=1)로 교체하고,
         기존 영상은 삭제하지 않고 백업(is_primary=0)으로 보존한다.
       - 화질이 같거나 낮으면 백업(is_primary=0)으로 보관한다.
    2) 다른 각도이면 해당 각도의 대표(is_primary=1) 멀티앵글 영상으로 추가 등록한다.
    W1: 영상 주소는 http(s) 유튜브 주소만 받고, 받은 글자가 아니라 영상 ID로 다시 조립한 표준 주소를 저장한다.
        화질 값은 144~4320 범위로 묶는다(터무니없이 큰 값으로 대표 영상 자리를 영구히 차지하지 못하게).
    """
    yt_id = parse_youtube_url(youtube_url)
    if not yt_id:
        raise ValueError("올바른 유튜브 URL이 아닙니다.")
    youtube_url = canonical_youtube_url(yt_id)
    try:
        quality_score = max(144, min(4320, int(quality_score)))
    except (TypeError, ValueError):
        raise ValueError("화질 값이 올바르지 않습니다.")
    try:
        time_offset_sec = max(-86400, min(86400, int(time_offset_sec or 0)))
    except (TypeError, ValueError):
        time_offset_sec = 0
    camera_angle = (str(camera_angle or "").strip() or "중앙 풀코트")[:30]

    conn = get_connection()
    try:
        cur = conn.cursor()
        if not cur.execute("SELECT id FROM games WHERE id = ?", (game_id,)).fetchone():
            raise ValueError("경기를 찾을 수 없습니다.")   # 없는 경기에 영상 행만 따로 남지 않게
        existing_same_angle = cur.execute(
            "SELECT id, quality_score, youtube_id FROM game_videos WHERE game_id = ? AND camera_angle = ? AND is_primary = 1",
            (game_id, camera_angle),
        ).fetchone()

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        action_code = "multi_angle_added"
        action_msg = f"새 각도({camera_angle}) 멀티앵글 영상으로 추가 등록되었습니다."

        if existing_same_angle:
            old_q = int(existing_same_angle["quality_score"] or 720)
            if int(quality_score) > old_q:
                cur.execute("UPDATE game_videos SET is_primary = 0 WHERE id = ?", (existing_same_angle["id"],))
                is_primary = 1
                if camera_angle == "중앙 풀코트":
                    cur.execute(
                        "UPDATE games SET youtube_url = ?, youtube_id = ? WHERE id = ?",
                        (youtube_url.strip(), yt_id, game_id),
                    )
                action_code = "upgraded_primary"
                action_msg = (
                    f"같은 각도({camera_angle})에서 더 높은 화질({old_q}p → {quality_score}p)이 확인되어 "
                    "사이트 기본 연결 영상을 자동 교체했습니다. (기존 유튜브 영상은 삭제 없이 백업 보관)"
                )
            else:
                is_primary = 0
                action_code = "saved_backup"
                action_msg = (
                    f"같은 각도({camera_angle})에 기존 고화질 영상({old_q}p)이 이미 있어 "
                    f"새 영상({quality_score}p)은 백업 영상으로 안전 보관했습니다."
                )
        else:
            is_primary = 1

        cur.execute(
            """
            INSERT INTO game_videos (
                game_id, youtube_url, youtube_id, camera_angle, quality_score,
                time_offset_sec, best_for_team, best_for_half, is_primary, source_type, uploader_name, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                game_id,
                youtube_url.strip(),
                yt_id,
                camera_angle,
                int(quality_score),
                int(time_offset_sec),
                best_for_team or "전체",
                best_for_half or "전체",
                is_primary,
                source_type,
                (uploader_name or "").strip(),
                now_str,
            ),
        )
        vid_pk = cur.lastrowid
        conn.commit()
    finally:
        conn.close()
    return {"video_id": vid_pk, "action": action_code, "message": action_msg, "is_primary": bool(is_primary)}


def get_game_videos(game_id: int, primary_only: bool = False) -> list:
    """특정 경기에 등록된 멀티앵글·백업 영상 목록을 반환한다."""
    conn = get_connection()
    try:
        sql = "SELECT * FROM game_videos WHERE game_id = ?"
        if primary_only:
            sql += " AND is_primary = 1"
        sql += " ORDER BY is_primary DESC, CASE camera_angle WHEN '중앙 풀코트' THEN 0 WHEN '왼쪽 코트' THEN 1 WHEN '오른쪽 코트' THEN 2 ELSE 3 END, quality_score DESC"
        rows = [dict(r) for r in conn.execute(sql, (game_id,)).fetchall()]
    finally:
        conn.close()
    return rows


_VIDEO_ORDER_SQL = (
    "is_primary DESC, CASE camera_angle WHEN '중앙 풀코트' THEN 0 WHEN '왼쪽 코트' THEN 1 "
    "WHEN '오른쪽 코트' THEN 2 ELSE 3 END, quality_score DESC"
)


def get_game_videos_batch(game_ids, primary_only: bool = False, conn=None) -> dict:
    """여러 경기의 영상 목록을 IN 절 단일 쿼리로 한 번에 조회해 {game_id: [영상 dict, ...]}로 반환한다.
    (선수 상세에서 이벤트마다 get_game_videos를 부르던 N+1 호출 제거용. 경기별 정렬은 get_game_videos와 같다.)"""
    ids = sorted({int(g) for g in (game_ids or []) if g is not None})
    out = {gid: [] for gid in ids}
    if not ids:
        return out
    if conn is None:   # 연결을 넘겨받지 않았으면 직접 열고 반드시 닫는다(넘겨받은 연결은 호출자가 닫는다)
        conn = get_connection()
        try:
            return get_game_videos_batch(game_ids, primary_only, conn=conn)
        finally:
            conn.close()
    for i in range(0, len(ids), 900):  # SQLite 바인드 변수 상한(999) 대비 청크
        chunk = ids[i:i + 900]
        sql = f"SELECT * FROM game_videos WHERE game_id IN ({','.join('?' for _ in chunk)})"
        if primary_only:
            sql += " AND is_primary = 1"
        sql += f" ORDER BY game_id, {_VIDEO_ORDER_SQL}"
        for r in conn.execute(sql, chunk).fetchall():
            out.setdefault(int(r["game_id"]), []).append(dict(r))
    return out


def pick_best_video_for_event(
    game_id: int,
    team_name: str,
    memo: str,
    default_yt_id: str,
    timestamp_sec: int,
    videos: list | None = None,
) -> dict:
    """
    멀티앵글 영상이 여러 개 등록된 경기에서 해당 이벤트(공격 방향·쿼터·팀)에 가장 잘 보이는 카메라 각도 영상을 자동 선택한다.
    예: 전반(1~2Q) 왼쪽 공격이면 '왼쪽 코트' 캠, 후반(3~4Q) 오른쪽 공격이면 '오른쪽 코트' 캠 우선 선택.
    videos에 미리 조회한 대표 영상 목록(get_game_videos_batch 결과)을 넘기면 DB를 다시 조회하지 않는다.
    """
    if videos is None:
        videos = get_game_videos(game_id, primary_only=True)
    if not videos:
        return {
            "youtube_id": default_yt_id,
            "timestamp_sec": timestamp_sec,
            "camera_angle": "기본 영상",
            "reason": "",
            "videos": [],
        }

    if len(videos) == 1:
        v = videos[0]
        return {
            "youtube_id": v["youtube_id"],
            "timestamp_sec": max(0, int(timestamp_sec) + int(v.get("time_offset_sec") or 0)),
            "camera_angle": v["camera_angle"],
            "reason": "",
            "videos": videos,
        }

    m = (memo or "").strip()
    is_left = ("왼쪽" in m) or ("좌측" in m)
    is_right = ("오른쪽" in m) or ("우측" in m)
    is_first_half = ("1Q" in m) or ("2Q" in m) or ("1쿼터" in m) or ("2쿼터" in m)
    is_second_half = ("3Q" in m) or ("4Q" in m) or ("3쿼터" in m) or ("4쿼터" in m) or ("연장" in m)

    def _score_video(v):
        score = 0
        angle = v["camera_angle"]
        if is_left and angle == "왼쪽 코트":
            score += 50
        elif is_right and angle == "오른쪽 코트":
            score += 50
        bh = v.get("best_for_half") or "전체"
        bt = v.get("best_for_team") or "전체"
        if is_first_half and bh == "전반(1~2Q)":
            score += 30
        elif is_second_half and bh == "후반(3~4Q)":
            score += 30
        if bt != "전체" and bt == team_name:
            score += 20
        if angle == "중앙 풀코트":
            score += 5
        return (score, int(v.get("quality_score") or 720))

    best = max(videos, key=_score_video)
    reason = ""
    if best["camera_angle"] in ("왼쪽 코트", "오른쪽 코트"):
        if is_left or is_right:
            reason = f"공격 방향({'왼쪽' if is_left else '오른쪽'})에 맞춰 '{best['camera_angle']}' 캠 자동 선택"
        elif is_first_half or is_second_half:
            reason = f"{'전반(1~2Q)' if is_first_half else '후반(3~4Q)'} 공격 코트에 맞춰 '{best['camera_angle']}' 캠 자동 선택"
    return {
        "youtube_id": best["youtube_id"],
        "timestamp_sec": max(0, int(timestamp_sec) + int(best.get("time_offset_sec") or 0)),
        "camera_angle": best["camera_angle"],
        "reason": reason,
        "videos": videos,
    }
