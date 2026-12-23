# -*- coding: utf-8 -*-
"""
HoopStat 웹 영구 회귀 QA 스위트 (Phase 1~5)

실행:  python -m unittest -v tests/test_web_qa.py

- 표준 unittest + FastAPI TestClient 만 사용한다.
- 운영 DB를 절대 건드리지 않는다: web_server/db 를 import 하기 **전에** DATABASE_URL(Cloud SQL)을 지우고
  db.DB_PATH 를 임시 폴더의 SQLite 파일로 바꾼 뒤, 시드 데이터를 그 파일에만 넣는다.
- 서버 기동 이벤트(백그라운드 캐시 예열 스레드)는 띄우지 않는다(TestClient 를 with 없이 사용).
"""
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# ---- 격리: 운영 DB·환경 스위치 차단 (반드시 db / web_server import 보다 먼저) ----
if "web_server" in sys.modules or "db" in sys.modules:
    raise RuntimeError("tests/test_web_qa.py 는 web_server/db 가 import 되기 전에 먼저 로드되어야 합니다(운영 DB 보호).")
for _var in (
    "DATABASE_URL", "HOOPSTAT_ENABLE_DOCS", "HOOPSTAT_ALLOW_INDEX", "HOOPSTAT_SITE_URL",
    "HOOPSTAT_SHOW_ALL_REAL_NAMES", "HOOPSTAT_ADMIN_PIN", "HOOPSTAT_AUTH_SECRET", "HOOPSTAT_TRUST_XFF", "K_SERVICE",
):
    os.environ.pop(_var, None)

_TMP_DIR = tempfile.mkdtemp(prefix="hoopstat_qa_")
_TMP_DB = os.path.join(_TMP_DIR, "hoopstat_qa.db")

import db  # noqa: E402

db.DB_PATH = _TMP_DB

import web_server  # noqa: E402  (import 시 db.init_db() 가 임시 DB에 스키마를 만든다)
from fastapi.testclient import TestClient  # noqa: E402

CAT = "유소년 U10"
BULK_CAT = "동호회"
TOUR = "QA컵 유소년 농구대회"
BULK_TOUR = "QA 벌크리그"
TEAM_A = "QA 썬더스"
TEAM_B = "QA 드래곤즈"
BULK_N = 520
POINTS = {"2점": 2, "3점": 3, "자유투": 1}
EXTERNAL_SOURCE = "Gemini 2.5 Pro 영상분석"

IDS: dict = {}
client: TestClient = None  # setUpModule 에서 생성


def _seed():
    """임시 DB에 회귀 테스트용 데이터를 넣는다.

    유소년 U10 12명(팀당 6명, 1~3차전 전원 출전)의 경기당 기록:
      김득점(공개)   : 2점 6/14  → 12.0점, EFF  4.0   (4차전도 출전)
      이공헌(비공개) : 2점 3/3 + 5리바 4어시 2스틸 → 6.0점, EFF 17.0 (야투 시도 9개 = 규정 미달)
      박야투(공개)   : 2점 4/5  →  8.0점, EFF  7.0, 야투 80% (4차전도 출전)
      최삼점(비공개) : 3점 3/9  →  9.0점, EFF  3.0, 3점 3.0개
      필러 8명       : 2점 1/2 + 리바 0~2개 → 2.0점
    """
    conn = db.get_connection()
    assert os.path.abspath(db.DB_PATH) == os.path.abspath(_TMP_DB)
    cur = conn.cursor()

    for name, sido, sigungu, cat in (
        (TEAM_A, "서울특별시", "강남구", CAT),
        (TEAM_B, "경기도", "포천시", CAT),
        ("QA 벌크", "부산광역시", "해운대구", BULK_CAT),
        ("QA 벌크B", "부산광역시", "수영구", BULK_CAT),
    ):
        cur.execute(
            "INSERT OR IGNORE INTO teams (team_name, region_sido, region_sigungu, category) VALUES (?, ?, ?, ?)",
            (name, sido, sigungu, cat),
        )

    def add_player(team, jersey, real_name, public, cat):
        cur.execute(
            "INSERT INTO players (team_name, jersey_no, real_name, is_name_public, home_category) VALUES (?, ?, ?, ?, ?)",
            (team, str(jersey), real_name, public, cat),
        )
        return cur.lastrowid

    def add_game(tour, date, cat, ta, tb, yt_id=""):
        cur.execute(
            "INSERT INTO games (tournament, game_date, category, team_a, team_b, youtube_url, youtube_id, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (tour, date, cat, ta, tb, f"https://youtu.be/{yt_id}" if yt_id else "", yt_id, "2026-05-01 09:00:00"),
        )
        return cur.lastrowid

    def add_events(gid, pid, etype, n, source="기록지", ts=0):
        cur.executemany(
            "INSERT INTO events (game_id, player_id, event_type, points, timestamp_sec, memo, source) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(gid, pid, etype, POINTS.get(etype, 0), ts + i if ts else 0, "", source) for i in range(n)],
        )

    IDS["scorer"] = add_player(TEAM_A, 1, "김득점", 1, CAT)
    IDS["eff"] = add_player(TEAM_A, 2, "이공헌", 0, CAT)
    IDS["fg"] = add_player(TEAM_B, 1, "박야투", 1, CAT)
    IDS["three"] = add_player(TEAM_B, 2, "최삼점", 0, CAT)
    fillers = []
    for k in range(1, 9):
        team = TEAM_A if k <= 4 else TEAM_B
        fillers.append((k, add_player(team, 10 + k, f"필러{k}", k % 2, CAT)))
    IDS["fillers"] = [pid for _k, pid in fillers]
    IDS["rookie"] = add_player(TEAM_A, 9, "정신입", 1, CAT)
    IDS["unknown"] = add_player(TEAM_A, "미상", "", 1, CAT)

    games = [add_game(TOUR, f"2026-05-0{d}", CAT, TEAM_A, TEAM_B, "dQw4w9WgXcQ" if d == 1 else "") for d in (1, 2, 3, 4)]
    IDS["games"] = games
    for i, gid in enumerate(games):
        first = i == 0
        # 1차전 김득점 기록은 외부 AI 이름이 들어간 source + 영상 타임스탬프로 넣는다(Phase 1 정규화 검증용).
        add_events(gid, IDS["scorer"], "2점", 6, EXTERNAL_SOURCE if first else "기록지", 100 if first else 0)
        add_events(gid, IDS["scorer"], "2점실패", 8, EXTERNAL_SOURCE if first else "기록지", 300 if first else 0)
        add_events(gid, IDS["fg"], "2점", 4)
        add_events(gid, IDS["fg"], "2점실패", 1)
        if i >= 3:
            continue  # 4차전(결승)은 두 선수만 출전
        add_events(gid, IDS["eff"], "2점", 3)
        add_events(gid, IDS["eff"], "리바운드", 5)
        add_events(gid, IDS["eff"], "어시스트", 4)
        add_events(gid, IDS["eff"], "스틸", 2)
        add_events(gid, IDS["three"], "3점", 3)
        add_events(gid, IDS["three"], "3점실패", 6)
        for k, pid in fillers:
            add_events(gid, pid, "2점", 1)
            add_events(gid, pid, "2점실패", 1)
            add_events(gid, pid, "리바운드", k % 3)
        add_events(gid, IDS["unknown"], "2점", 2)  # 등번호 미상 득점: 순위·수상에서 빠져야 한다

    # 3경기 미만 신입 선수(또래 배지 미표시 검증) — 단판 친선전
    IDS["friendly"] = add_game("QA 친선전", "2026-06-01", CAT, TEAM_A, TEAM_B)
    add_events(IDS["friendly"], IDS["rookie"], "2점", 2)

    # 500건 초과 페이징용: 경기 520건 + 선수 520명(각 3경기 출전)
    bulk_games = [add_game(BULK_TOUR, "2025-03-01", BULK_CAT, "QA 벌크", "QA 벌크B") for _ in range(BULK_N)]
    IDS["bulk_games"] = bulk_games
    rows = []
    for n in range(1, BULK_N + 1):
        cur.execute(
            "INSERT INTO players (team_name, jersey_no, real_name, is_name_public, home_category) VALUES (?, ?, ?, ?, ?)",
            ("QA 벌크", str(n), f"벌크{n}", 1, BULK_CAT),
        )
        pid = cur.lastrowid
        for gid in bulk_games[:3]:
            rows.append((gid, pid, "2점", 2, 0, "", "기록지"))
    cur.executemany(
        "INSERT INTO events (game_id, player_id, event_type, points, timestamp_sec, memo, source) VALUES (?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    conn.commit()
    conn.close()

    # 운영과 같은 사전 집계 캐시 경로(player_summary_cache, period='all')를 만든다.
    # db 계층은 is_name_public=0 선수를 '미등록'으로 집계해 두므로, 서버가 응답 경계에서 실명으로 되돌리는지 검증된다.
    summary = db.get_player_stats_summary(include_unknown=True)
    conn = db.get_connection()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS player_summary_cache (
            period TEXT NOT NULL, player_id INTEGER NOT NULL, category TEXT, region_sido TEXT, team_name TEXT,
            name_display TEXT, games_played INTEGER DEFAULT 0, total_pts INTEGER DEFAULT 0, ppg REAL DEFAULT 0,
            reb INTEGER DEFAULT 0, rpg REAL DEFAULT 0, ast INTEGER DEFAULT 0, apg REAL DEFAULT 0,
            stl INTEGER DEFAULT 0, spg REAL DEFAULT 0, eff REAL DEFAULT 0, eff_pg REAL DEFAULT 0,
            payload_json TEXT NOT NULL, PRIMARY KEY (period, player_id)
        )
        """
    )
    conn.executemany(
        "INSERT INTO player_summary_cache (period, player_id, category, region_sido, team_name, name_display, games_played,"
        " total_pts, ppg, reb, rpg, ast, apg, stl, spg, eff, eff_pg, payload_json) VALUES ('all', ?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            (p["player_id"], p["category"], p["region_sido"], p["team_name"], p["name_display"], p["games_played"],
             p["total_pts"], p["ppg"], p["reb"], p["rpg"], p["ast"], p["apg"], p["stl"], p["spg"], p["eff"], p["eff_pg"],
             json.dumps(p, ensure_ascii=False))
            for p in summary
        ],
    )
    conn.commit()
    conn.close()
    IDS["cached_private_label"] = next(p["name_display"] for p in summary if p["player_id"] == IDS["eff"])


def setUpModule():
    global client
    # 운영 DB 보호 최종 확인
    assert not os.environ.get("DATABASE_URL"), "DATABASE_URL 이 설정된 상태로는 테스트를 실행하지 않습니다."
    assert os.path.abspath(db.DB_PATH) == os.path.abspath(_TMP_DB)
    assert os.path.abspath(db.DB_PATH).startswith(os.path.abspath(tempfile.gettempdir()))
    # 홈 접속 시 뜨는 방문자 기록 스레드는 끈다(임시 DB 파일 잠금·경합 방지)
    web_server._record_visitor_async = lambda *a, **k: None
    _seed()
    web_server._cache_clear()
    client = TestClient(web_server.app, headers={"X-HS-Client": "web-v4"})


def tearDownModule():
    web_server._cache_clear()
    shutil.rmtree(_TMP_DIR, ignore_errors=True)


def _real_db_file_state():
    path = os.path.join(ROOT, "hoopstat.db")
    return (os.path.getsize(path), os.path.getmtime(path)) if os.path.exists(path) else None


_REAL_DB_STATE_AT_START = _real_db_file_state()


class QABase(unittest.TestCase):
    def setUp(self):
        # 테스트끼리 호출 제한(분당 한도)에 걸리지 않게 매번 비운다. 데이터 캐시는 시드가 고정이라 그대로 둔다.
        with web_server._RL_LOCK:
            web_server._RL_GENERAL.clear()
            web_server._RL_DETAIL.clear()
            web_server._RL_ADMIN.clear()

    def get_json(self, url, **params):
        r = client.get(url, params=params or None)
        self.assertEqual(r.status_code, 200, f"{url} {params} → {r.status_code} {r.text[:300]}")
        return r.json()

    def rank(self, **params):
        base = {"period": "all", "category": CAT, "rank_mode": "평균", "limit": 50}
        base.update(params)
        return self.get_json("/api/rankings/players", **base)


class Test0Isolation(QABase):
    def test_uses_temp_sqlite_only(self):
        self.assertFalse(os.environ.get("DATABASE_URL"))
        self.assertEqual(os.path.abspath(db.DB_PATH), os.path.abspath(_TMP_DB))
        conn = db.get_connection()
        try:
            self.assertEqual(type(conn).__module__, "sqlite3")
            db_file = conn.execute("PRAGMA database_list").fetchone()[2]
        finally:
            conn.close()
        self.assertEqual(os.path.normcase(os.path.abspath(db_file)), os.path.normcase(os.path.abspath(_TMP_DB)))

    def test_real_db_file_untouched(self):
        self.assertEqual(_real_db_file_state(), _REAL_DB_STATE_AT_START)


class TestPhase1Security(QABase):
    def test_docs_hidden(self):
        for path in ("/docs", "/redoc", "/openapi.json"):
            self.assertEqual(client.get(path).status_code, 404, path)

    def test_auth_me_is_private_no_store(self):
        r = client.get("/api/auth/me")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers.get("cache-control"), "private, no-store")
        self.assertFalse(r.json()["logged_in"])

    def test_public_api_keeps_cdn_cache_header(self):
        r = client.get("/api/games")
        self.assertEqual(r.status_code, 200)
        self.assertIn("public", r.headers.get("cache-control", ""))

    def test_write_apis_require_login(self):
        ev_id = self._any_event_id()
        game_form = {
            "tournament": "무단 등록", "game_date": "2026-07-01", "category": CAT,
            "team_a": "A", "team_b": "B", "youtube_url": "https://youtu.be/dQw4w9WgXcQ",
        }
        calls = [
            ("feedback", lambda: client.post(f"/api/events/{ev_id}/feedback", json={"comment": "좋아요"})),
            ("correction", lambda: client.post(f"/api/events/{ev_id}/correction", json={"suggested_jersey_no": "7"})),
            ("merge-request", lambda: client.post(
                "/api/players/merge-request",
                json={"primary_player_id": IDS["scorer"], "secondary_player_id": IDS["eff"]})),
            ("game create", lambda: client.post("/api/games", data=game_form)),
            ("video add", lambda: client.post(
                f"/api/games/{IDS['games'][0]}/videos", json={"youtube_url": "https://youtu.be/dQw4w9WgXcQ"})),
            ("board", lambda: client.post("/api/board", json={"title": "제목입니다", "content": "내용입니다"})),
        ]
        for name, call in calls:
            r = call()
            self.assertEqual(r.status_code, 401, f"{name}: {r.status_code} {r.text[:200]}")
            self.assertEqual(r.headers.get("cache-control"), "private, no-store", name)
        conn = db.get_connection()
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM games WHERE tournament = '무단 등록'").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM coach_feedbacks").fetchone()[0], 0)
        finally:
            conn.close()

    def test_logged_in_member_can_write(self):
        reg = client.post("/api/auth/register", json={
            "email": "qa-parent@example.com", "password": "qa-pass-1234", "name": "QA학부모", "role": "학부모"})
        self.assertEqual(reg.status_code, 200, reg.text[:200])
        token = reg.json()["token"]
        me = client.get("/api/auth/me", headers={"X-HS-Token": token})
        self.assertTrue(me.json()["logged_in"])
        self.assertEqual(me.headers.get("cache-control"), "private, no-store")
        r = client.post("/api/events/%d/correction" % self._any_event_id(),
                        json={"suggested_jersey_no": "7", "reason": "QA"}, headers={"X-HS-Token": token})
        self.assertEqual(r.status_code, 200, r.text[:200])

    def test_external_ai_source_normalized(self):
        self.assertEqual(web_server._public_source("Gemini 2.5 Pro"), "HoopStat AI 영상분석")
        self.assertEqual(web_server._public_source("claude-cli vision"), "HoopStat AI 영상분석")
        self.assertEqual(web_server._public_source("기록지"), "기록지")
        # DB 원본에는 외부 AI 이름이 그대로 있어야(정규화는 응답 경계에서만) 검증이 의미가 있다.
        conn = db.get_connection()
        try:
            raw = conn.execute("SELECT COUNT(*) FROM events WHERE source = ?", (EXTERNAL_SOURCE,)).fetchone()[0]
        finally:
            conn.close()
        self.assertGreater(raw, 0)
        data = self.get_json(f"/api/players/{IDS['scorer']}")
        sources = {e["source"] for e in data["events"]} | {e["source"] for e in data["all_events_for_shot"]}
        self.assertIn("HoopStat AI 영상분석", sources)
        self.assertNotIn("gemini", json.dumps(data, ensure_ascii=False).lower())

    def _any_event_id(self):
        conn = db.get_connection()
        try:
            return int(conn.execute("SELECT MIN(id) FROM events").fetchone()[0])
        finally:
            conn.close()


class TestPhase2BugFixes(QABase):
    def test_sort_by_points_is_baseline(self):
        names = [p["name_display"] for p in self.rank(sort_by="득점순")["players"]]
        self.assertEqual(names[:4], ["김득점", "최삼점", "박야투", "이공헌"])

    def test_sort_by_eff(self):
        data = self.rank(sort_by="공헌도(EFF)순")
        self.assertEqual(data["sort_by"], "공헌도(EFF)순")
        players = data["players"]
        self.assertEqual(players[0]["name_display"], "이공헌")
        effs = [p["eff_pg"] for p in players]
        self.assertEqual(effs, sorted(effs, reverse=True))
        self.assertNotEqual(players[0]["player_id"], IDS["scorer"])  # 득점순과 다른 결과여야 한다

    def test_sort_by_fg_pct(self):
        players = self.rank(sort_by="야투율순")["players"]
        names = [p["name_display"] for p in players]
        # 야투 시도 10개 이상인 선수가 먼저, 그 안에서 성공률 순
        self.assertEqual(names[:3], ["박야투", "김득점", "최삼점"])
        qualified = [p for p in players if p["fg_att"] >= 10]
        self.assertEqual(players[:len(qualified)], qualified)
        pcts = [p["fg_pct_val"] for p in qualified]
        self.assertEqual(pcts, sorted(pcts, reverse=True))
        # 3/3 처럼 시도가 적은 선수는 규정 충족 선수보다 앞설 수 없다
        self.assertGreater(names.index("이공헌"), 2)

    def test_sort_by_three_pointers(self):
        players = self.rank(sort_by="3점슛순")["players"]
        self.assertEqual(players[0]["name_display"], "최삼점")
        self.assertEqual(players[0]["fg3_pg"], 3.0)
        threes = [p["fg3_pg"] for p in players]
        self.assertEqual(threes, sorted(threes, reverse=True))

    def test_unknown_jersey_excluded_from_rankings(self):
        ids = {p["player_id"] for p in self.rank(sort_by="득점순")["players"]}
        self.assertNotIn(IDS["unknown"], ids)

    def test_game_search_q_and_query(self):
        total_all = self.get_json("/api/games")["total_filtered"]
        self.assertEqual(total_all, 4 + 1 + BULK_N)
        by_q = self.get_json("/api/games", q="QA컵")
        by_query = self.get_json("/api/games", query="QA컵")
        self.assertEqual(by_q["total_filtered"], 4)
        self.assertEqual(by_query["total_filtered"], 4)
        self.assertEqual([g["id"] for g in by_q["games"]], [g["id"] for g in by_query["games"]])
        self.assertTrue(all(g["tournament"] == TOUR for g in by_q["games"]))
        self.assertEqual(self.get_json("/api/games", q="존재하지않는검색어")["total_filtered"], 0)

    def test_games_paging_beyond_500(self):
        p450 = self.get_json("/api/games", query="벌크리그", limit=50, offset=450)
        p500 = self.get_json("/api/games", query="벌크리그", limit=50, offset=500)
        self.assertEqual(p500["total_filtered"], BULK_N)
        self.assertEqual(p500["offset"], 500)
        self.assertEqual(len(p500["games"]), BULK_N - 500)
        self.assertFalse(p500["has_more"])
        self.assertTrue(p450["has_more"])
        self.assertFalse({g["id"] for g in p450["games"]} & {g["id"] for g in p500["games"]})
        p510 = self.get_json("/api/games", query="벌크리그", limit=50, offset=510)
        self.assertEqual(p510["offset"], 510)
        self.assertEqual(len(p510["games"]), BULK_N - 510)

    def test_rankings_paging_beyond_500(self):
        seen = set()
        for offset in (450, 500):
            page = self.rank(category=BULK_CAT, offset=offset)
            self.assertEqual(page["total"], BULK_N)
            self.assertEqual(page["offset"], offset)
            ids = {p["player_id"] for p in page["players"]}
            self.assertFalse(ids & seen, "500건 이후 페이지가 앞 페이지를 반복하면 안 된다")
            seen |= ids
        self.assertEqual(len(seen), 50 + (BULK_N - 500))
        self.assertFalse(self.rank(category=BULK_CAT, offset=500)["has_more"])


class TestPhase3RealNames(QABase):
    """is_name_public 값(0/1)과 무관하게 등록된 실명이 그대로 나와야 한다."""

    CASES = (("scorer", "김득점", 1), ("eff", "이공헌", 0), ("fg", "박야투", 1), ("three", "최삼점", 0))

    def test_seed_flags(self):
        conn = db.get_connection()
        try:
            for key, name, flag in self.CASES:
                row = conn.execute("SELECT real_name, is_name_public FROM players WHERE id = ?", (IDS[key],)).fetchone()
                self.assertEqual((row["real_name"], row["is_name_public"]), (name, flag))
        finally:
            conn.close()
        # 사전 집계 캐시 원본은 비공개 선수를 '미등록'으로 담고 있다 → 서버가 실명으로 되돌려야 통과한다.
        self.assertEqual(IDS["cached_private_label"], "미등록")

    def test_player_detail(self):
        for key, name, flag in self.CASES:
            p = self.get_json(f"/api/players/{IDS[key]}")["player"]
            self.assertEqual(p["name_display"], name, f"is_name_public={flag}")
            self.assertEqual(p["real_name"], name)
            self.assertEqual(p["is_name_public"], flag)

    def test_rankings_cached_and_live_paths(self):
        for period in ("all", "2026"):  # all = 사전 집계 캐시 경로, 2026 = 실시간 집계 폴백 경로
            by_id = {p["player_id"]: p for p in self.rank(period=period, sort_by="득점순")["players"]}
            for key, name, flag in self.CASES:
                self.assertEqual(by_id[IDS[key]]["name_display"], name, f"period={period} is_name_public={flag}")
            self.assertNotIn("미등록", [p["name_display"] for p in by_id.values()])

    def test_private_player_searchable_by_name(self):
        found = self.rank(query="이공헌")["players"]
        self.assertEqual([p["player_id"] for p in found], [IDS["eff"]])

    def test_game_box_score(self):
        data = self.get_json(f"/api/games/{IDS['games'][0]}")
        self.assertEqual((data["game"]["score_a"], data["game"]["score_b"]), (30, 25))
        by_id = {p["player_id"]: p for p in data["team_a_players"] + data["team_b_players"]}
        for key, name, flag in self.CASES:
            self.assertEqual(by_id[IDS[key]]["name_display"], name, f"is_name_public={flag}")
            self.assertIn(name, by_id[IDS[key]]["player_label"])


class TestPhase4PerfSeo(QABase):
    def test_player_detail_batches_video_lookup(self):
        pid = IDS["scorer"]
        self.get_json(f"/api/players/{pid}")  # 캐시 예열
        with mock.patch.object(db, "get_game_videos_batch", wraps=db.get_game_videos_batch) as batch, \
                mock.patch.object(db, "get_game_videos", wraps=db.get_game_videos) as single, \
                mock.patch.object(db, "get_connection", wraps=db.get_connection) as conns:
            data = self.get_json(f"/api/players/{pid}")
        self.assertEqual(len(data["events"]), 56)
        self.assertEqual(batch.call_count, 1)
        self.assertEqual(sorted(batch.call_args[0][0]), IDS["games"])
        self.assertEqual(single.call_count, 0, "이벤트마다 영상 목록을 조회하면 안 된다(N+1)")
        self.assertLessEqual(conns.call_count, 12, "DB 연결 수가 장면 수에 비례하면 안 된다")
        first_game = [e for e in data["events"] if e["game_id"] == IDS["games"][0]]
        self.assertEqual(len(first_game), 14)
        self.assertTrue(all(e["best_youtube_id"] == "dQw4w9WgXcQ" for e in first_game))

    def _head(self, **params):
        r = client.get("/", params=params or None)
        self.assertEqual(r.status_code, 200)
        self.assertIn("text/html", r.headers["content-type"])
        return r.text.split("</head>")[0]

    @staticmethod
    def _meta(head, attr, key):
        m = re.search(rf'<meta\s+{attr}="{re.escape(key)}"\s+content="([^"]*)"', head)
        return m.group(1) if m else None

    def test_default_home_meta(self):
        head = self._head()
        self.assertIn("HoopStat", self._meta(head, "property", "og:title") or "")
        self.assertNotIn("김득점", head)
        self.assertNotIn("player_id=", self._meta(head, "property", "og:url") or "")

    def test_player_share_og(self):
        for key, name in (("scorer", "김득점"), ("eff", "이공헌")):  # 공개/비공개 플래그 모두 실명
            pid = IDS[key]
            head = self._head(player_id=pid)
            title = self._meta(head, "property", "og:title")
            self.assertIn(name, title)
            self.assertIn(TEAM_A, title)
            self.assertIn(name, re.search(r"<title>(.*?)</title>", head, re.S).group(1))
            self.assertIn(name, self._meta(head, "property", "og:description"))
            self.assertTrue(self._meta(head, "property", "og:url").endswith(f"/?player_id={pid}"))
            self.assertIn(f'href="https://hoopstat.web.app/?player_id={pid}"', head)

    def test_game_share_og(self):
        gid = IDS["games"][0]
        head = self._head(game_id=gid)
        title = self._meta(head, "property", "og:title")
        self.assertIn(f"{TEAM_A} 30 : 25 {TEAM_B}", title)
        self.assertIn(TOUR, self._meta(head, "property", "og:description"))
        self.assertTrue(self._meta(head, "property", "og:url").endswith(f"/?game_id={gid}"))

    def test_bad_share_id_falls_back(self):
        default_title = self._meta(self._head(), "property", "og:title")
        for params in ({"player_id": "99999999"}, {"player_id": "abc"}, {"game_id": "-1"}, {"player_id": '"><script>'}):
            head = self._head(**params)
            self.assertEqual(self._meta(head, "property", "og:title"), default_title, params)
            self.assertNotIn("<script>alert", head)

    def test_sitemap(self):
        r = client.get("/sitemap.xml")
        self.assertEqual(r.status_code, 200)
        self.assertIn("xml", r.headers["content-type"])
        self.assertIn("<urlset", r.text)
        self.assertIn(f"/?game_id={IDS['games'][0]}</loc>", r.text)
        self.assertIn(f"/?player_id={IDS['scorer']}</loc>", r.text)
        self.assertNotIn(f"/?player_id={IDS['unknown']}</loc>", r.text)

    def test_tournament_bracket(self):
        data = self.get_json("/api/tournaments/bracket", tournament=TOUR)
        self.assertEqual(data["total_games"], 4)
        self.assertEqual(sum(len(rd["games"]) for rd in data["rounds"]), 4)
        self.assertTrue(all(rd["label"] for rd in data["rounds"]))
        only_cat = self.get_json("/api/tournaments/bracket", tournament=TOUR, category=CAT)
        self.assertEqual(only_cat["total_games"], 4)
        self.assertEqual(self.get_json("/api/tournaments/bracket", tournament=TOUR, category=BULK_CAT)["total_games"], 0)


class TestPhase5PeerPercentiles(QABase):
    def test_peer_percentiles_shape_and_values(self):
        pp = self.get_json(f"/api/players/{IDS['eff']}")["peer_percentiles"]
        self.assertEqual(pp["category"], CAT)
        self.assertEqual(pp["peer_count"], 12)  # 3경기 이상 뛴 U10 12명(신입·등번호 미상 제외)
        self.assertTrue(pp["reliable"])
        for field in ("top_pct", "values", "rank", "axis_max"):
            for k in ("ppg", "rpg", "apg", "spg", "eff"):
                self.assertIn(k, pp[field], f"{field}.{k}")
        self.assertEqual(pp["values"], {"ppg": 6.0, "rpg": 5.0, "apg": 4.0, "spg": 2.0, "eff": 17.0})
        self.assertEqual(pp["rank"]["eff"], 1)
        self.assertEqual(pp["top_pct"]["eff"], 9)    # ceil(1/12*100)
        self.assertEqual(pp["top_pct"]["ppg"], 34)   # 득점 4위: ceil(4/12*100)
        self.assertEqual(pp["badge"], "유소년 U10 또래 상위 9%")
        self.assertEqual(pp["best"]["top_pct"], 9)
        for v in pp["top_pct"].values():
            self.assertTrue(1 <= v <= 100)

    def test_axis_max_is_category_scaled(self):
        pp = self.get_json(f"/api/players/{IDS['scorer']}")["peer_percentiles"]
        ax = pp["axis_max"]
        self.assertEqual(ax["ppg"], 12.0)  # 종별 또래 기준(성인용 고정 축 35가 아니다)
        self.assertLess(ax["ppg"], 35)
        self.assertEqual(ax["eff_pg"], ax["eff"])
        self.assertEqual(ax["fg_pct_val"], 100.0)
        for k in ("ppg", "rpg", "apg", "spg", "eff"):
            self.assertGreater(ax[k], 0)
        self.assertEqual(pp["top_pct"]["ppg"], 9)
        # 같은 종별이면 축 최대치는 선수와 무관하게 같다
        other = self.get_json(f"/api/players/{IDS['fillers'][0]}")["peer_percentiles"]
        self.assertEqual(other["axis_max"], ax)
        self.assertEqual(other["top_pct"]["ppg"], 42)  # 동률(2.0점)은 같은 순위: 5위 → ceil(5/12*100)

    def test_other_category_has_own_pool(self):
        conn = db.get_connection()
        try:
            pid = conn.execute("SELECT id FROM players WHERE real_name = '벌크1'").fetchone()[0]
        finally:
            conn.close()
        pp = self.get_json(f"/api/players/{pid}")["peer_percentiles"]
        self.assertEqual(pp["category"], BULK_CAT)
        self.assertEqual(pp["peer_count"], BULK_N)
        self.assertEqual(pp["top_pct"]["ppg"], 1)  # 전원 동률 → 모두 공동 1위

    def test_small_sample_hides_badge(self):
        data = self.get_json(f"/api/players/{IDS['rookie']}")
        pp = data["peer_percentiles"]
        self.assertEqual(data["player"]["games_played"], 1)
        self.assertFalse(pp["reliable"])
        self.assertEqual(pp["badge"], "")
        self.assertEqual(pp["peer_count"], 13)  # 또래 12명 + 본인

    def test_unknown_jersey_has_no_percentiles(self):
        self.assertIsNone(self.get_json(f"/api/players/{IDS['unknown']}")["peer_percentiles"])

    def test_no_extra_db_query(self):
        player = self.get_json(f"/api/players/{IDS['eff']}")["player"]  # 선수 맵·또래 인덱스 예열
        with mock.patch.object(db, "get_connection", wraps=db.get_connection) as conns:
            pp = web_server._peer_percentiles(player)
        self.assertEqual(conns.call_count, 0, "또래 백분위는 캐시된 선수 요약만 써야 한다")
        self.assertEqual(pp["top_pct"]["eff"], 9)


class TestPhase5TournamentAwards(QABase):
    def awards(self, **params):
        return self.get_json("/api/tournaments/awards", **params)

    def test_mvp_and_best5(self):
        data = self.awards(tournament=TOUR)
        self.assertEqual(data["tournament"], TOUR)
        self.assertEqual(data["total_games"], 4)
        mvp, best5 = data["mvp"], data["best5"]
        self.assertEqual(len(best5), 5)
        self.assertEqual(mvp, best5[0])
        # 누적 EFF: 이공헌 51(17×3) > 박야투 28(7×4) > 김득점 16(4×4) > 최삼점 9(3×3, 동률 시 총득점 우선)
        self.assertEqual([p["name_display"] for p in best5[:4]], ["이공헌", "박야투", "김득점", "최삼점"])
        self.assertEqual([p["eff"] for p in best5], [51, 28, 16, 9, 9])
        self.assertEqual([p["rank"] for p in best5], [1, 2, 3, 4, 5])
        self.assertEqual(mvp["player_id"], IDS["eff"])
        self.assertEqual(
            {k: mvp[k] for k in ("team_name", "jersey_no", "games_played", "ppg", "rpg", "apg", "eff_pg")},
            {"team_name": TEAM_A, "jersey_no": "2", "games_played": 3, "ppg": 6.0, "rpg": 5.0, "apg": 4.0, "eff_pg": 17.0},
        )
        self.assertEqual(best5[1]["games_played"], 4)
        ids = {p["player_id"] for p in best5}
        self.assertNotIn(IDS["unknown"], ids)
        self.assertNotIn(IDS["rookie"], ids)  # 다른 대회(친선전) 기록은 섞이지 않는다

    def test_real_names_regardless_of_public_flag(self):
        by_id = {p["player_id"]: p for p in self.awards(tournament=TOUR)["best5"]}
        self.assertEqual(by_id[IDS["eff"]]["name_display"], "이공헌")    # is_name_public=0
        self.assertEqual(by_id[IDS["three"]]["name_display"], "최삼점")  # is_name_public=0
        self.assertEqual(by_id[IDS["scorer"]]["name_display"], "김득점")  # is_name_public=1
        self.assertNotIn("미등록", [p["name_display"] for p in by_id.values()])

    def test_category_filter(self):
        same = self.awards(tournament=TOUR, category=CAT)
        self.assertEqual(same["mvp"]["player_id"], IDS["eff"])
        empty = self.awards(tournament=TOUR, category=BULK_CAT)
        self.assertIsNone(empty["mvp"])
        self.assertEqual(empty["best5"], [])
        self.assertEqual(empty["total_games"], 0)

    def test_unknown_tournament_and_missing_param(self):
        with mock.patch.object(db, "get_connection", wraps=db.get_connection) as conns:
            data = self.awards(tournament="없는 대회 2099")
        self.assertIsNone(data["mvp"])
        self.assertEqual(data["best5"], [])
        self.assertEqual(conns.call_count, 0, "없는 대회명은 DB 조회 없이 끝나야 한다")
        self.assertEqual(client.get("/api/tournaments/awards").status_code, 422)

    def test_ten_minute_cache(self):
        first = self.awards(tournament=TOUR)
        entry = web_server._API_CACHE[("awards", TOUR, "전체")]
        self.assertEqual(entry[2], 600.0)
        with mock.patch.object(db, "get_connection", wraps=db.get_connection) as conns:
            second = self.awards(tournament=TOUR)
        self.assertEqual(conns.call_count, 0)
        self.assertEqual(first, second)

    def test_no_external_ai_name_leak(self):
        self.assertNotIn("gemini", json.dumps(self.awards(tournament=TOUR), ensure_ascii=False).lower())


class TestPhase5Frontend(QABase):
    def _read(self, name):
        with open(os.path.join(ROOT, "web_static", name), encoding="utf-8") as f:
            return f.read()

    def test_index_cache_version_p5(self):
        html = self._read("index.html")
        m = re.search(r'/static/app\.js\?v=([0-9A-Za-z]+)', html)
        self.assertIsNotNone(m)
        self.assertTrue(m.group(1).endswith("p5"), m.group(1))
        self.assertIn(m.group(1), client.get("/").text)

    def test_app_js_wires_new_features(self):
        js = self._read("app.js")
        for needle in ("peer_percentiles", "/api/tournaments/awards", "대회 MVP &amp; 베스트 5", "radarAxisScale", "또래 상위"):
            self.assertIn(needle, js)
        self.assertNotIn("max: 35 }", js)  # 레이더 고정 축(득점 35) 제거

    def test_static_app_js_served(self):
        r = client.get("/static/app.js")
        self.assertEqual(r.status_code, 200)
        self.assertIn("tournamentAwardsHtml", r.text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
