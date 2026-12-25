# -*- coding: utf-8 -*-
"""
HoopStat 웹 영구 회귀 QA 스위트 (Phase 1~5 + Batch B + Batch C + Batch D + ep6 + fp7 + 관리자 PIN 변경 + Wave 1)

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
        web_server._player_detail_cache_clear()  # fp7: 응답 자체가 2분 캐시되므로, DB 조회 횟수를 재려면 선수 상세 캐시만 비운다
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
        self.assertTrue(m.group(1).endswith(("p5", "p6", "p7", "w1", "w2")), m.group(1))  # Batch C·D 는 …cp5/…dp5, ep6 → …ep6, fp7 → …fp7, Wave 1 → …w1, Wave 2 → …w2 (TestEp6Frontend 에서 정확한 값 검증)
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


class TestBatchBOgImage(QABase):
    """Batch B: 카톡 공유 og:image PNG 자동 생성."""

    def _png(self, url):
        r = client.get(url)
        self.assertEqual(r.status_code, 200, url)
        self.assertEqual(r.headers["content-type"], "image/png")
        self.assertEqual(r.content[:8], b"\x89PNG\r\n\x1a\n")
        return r, (int.from_bytes(r.content[16:20], "big"), int.from_bytes(r.content[20:24], "big"))

    def test_public_kakao_config_allowlist(self):
        for key in ("", "  public-js  "):
            with mock.patch.dict(os.environ, HOOPSTAT_KAKAO_JS_KEY=key, HOOPSTAT_AUTH_SECRET="never-expose"):
                r = client.get("/api/config/public")
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.json(), {"kakao_js_key": key.strip()})
                self.assertIn("public", r.headers["cache-control"])
                self.assertNotIn("never-expose", r.text)

    def test_cards_are_1200x630_png(self):
        default, size = self._png("/api/og/default.png")
        self.assertEqual(size, (1200, 630))
        self.assertIn("s-maxage=86400", default.headers["cache-control"])
        for url in (f"/api/og/player/{IDS['scorer']}.png", f"/api/og/player/{IDS['eff']}.png", f"/api/og/game/{IDS['games'][0]}.png"):
            r, size = self._png(url)
            self.assertEqual(size, (1200, 630), url)
            self.assertNotEqual(r.content, default.content, url)
            self.assertIn("public", r.headers["cache-control"])
            self.assertIn("s-maxage=600", r.headers["cache-control"])

    def test_korean_font_available(self):
        self._png("/api/og/default.png")
        self.assertTrue(web_server._OG_FONT_PATHS["bold"], "한글 폰트(NanumGothic/Malgun Gothic/NotoSansCJK)를 찾지 못했습니다")

    def test_unknown_and_honeypot_ids_fall_back_to_default(self):
        default, _ = self._png("/api/og/default.png")
        before = len(web_server._OG_CACHE)
        for url in ("/api/og/player/99999999.png", "/api/og/player/990001.png", "/api/og/player/abc.png",
                    "/api/og/game/99999999.png", "/api/og/game/990001.png"):
            r, _size = self._png(url)
            self.assertEqual(r.content, default.content, url)
            self.assertIn("max-age=60", r.headers["cache-control"])
        self.assertEqual(len(web_server._OG_CACHE), before, "폴백 응답이 ID별로 캐시에 쌓이면 안 된다")

    def test_player_card_is_memory_cached(self):
        url = f"/api/og/player/{IDS['scorer']}.png"
        self._png(url)
        with mock.patch.object(web_server, "_og_render_player", wraps=web_server._og_render_player) as render:
            self._png(url)
        self.assertEqual(render.call_count, 0)

    def test_icons(self):
        for n in (192, 512):
            _r, size = self._png(f"/api/og/icon-{n}.png")
            self.assertEqual(size, (n, n))

    def test_home_injects_og_image_meta(self):
        def head(**params):
            return client.get("/", params=params or None).text.split("</head>")[0]

        def meta(h, attr, key):
            m = re.search(rf'<meta\s+{attr}="{re.escape(key)}"\s+content="([^"]*)"', h)
            return m.group(1) if m else None

        pid, gid = IDS["eff"], IDS["games"][0]
        for params, want in (
            ({}, "https://hoopstat.web.app/api/og/default.png"),
            ({"player_id": pid}, f"https://hoopstat.web.app/api/og/player/{pid}.png"),
            ({"game_id": gid}, f"https://hoopstat.web.app/api/og/game/{gid}.png"),
            ({"player_id": "99999999"}, "https://hoopstat.web.app/api/og/default.png"),
        ):
            h = head(**params)
            self.assertEqual(meta(h, "property", "og:image"), want, params)
            self.assertEqual(meta(h, "name", "twitter:image"), want, params)
            self.assertEqual(meta(h, "property", "og:image:width"), "1200")
            self.assertEqual(meta(h, "property", "og:image:height"), "630")
            self.assertEqual(h.count('property="og:image"'), 1)


class TestBatchBFavoritesPwa(QABase):
    """Batch B: 내 선수·내 팀 즐겨찾기 + PWA 앱 설치."""

    def _read(self, name):
        with open(os.path.join(ROOT, "web_static", name), encoding="utf-8") as f:
            return f.read()

    def test_players_brief_real_names_and_no_honeypot(self):
        data = self.get_json("/api/players/brief", ids=f"{IDS['scorer']},{IDS['eff']},990001,abc,99999999")
        got = {p["player_id"]: p for p in data["players"]}
        self.assertEqual(set(got), {IDS["scorer"], IDS["eff"]})
        self.assertEqual(got[IDS["scorer"]]["name_display"], "김득점")
        self.assertEqual(got[IDS["eff"]]["name_display"], "이공헌")  # 비공개 플래그여도 실명(Phase 3)
        self.assertEqual(got[IDS["scorer"]]["team_name"], TEAM_A)
        self.assertEqual(self.get_json("/api/players/brief")["players"], [])

    def test_players_brief_makes_no_db_query(self):
        self.get_json("/api/players/brief", ids=str(IDS["scorer"]))  # 캐시 예열
        with mock.patch.object(db, "get_connection", wraps=db.get_connection) as conns:
            self.get_json("/api/players/brief", ids=f"{IDS['scorer']},{IDS['eff']}")
        self.assertEqual(conns.call_count, 0)

    def test_manifest(self):
        r = client.get("/manifest.json")
        self.assertEqual(r.status_code, 200)
        self.assertIn("application/manifest+json", r.headers["content-type"])
        m = r.json()
        self.assertEqual(m["name"], "HoopStat 훕스탯")
        self.assertEqual(m["display"], "standalone")
        self.assertEqual(m["theme_color"], "#0b1220")
        srcs = {i["src"] for i in m["icons"]}
        self.assertLessEqual({"/api/og/icon-192.png", "/api/og/icon-512.png"}, srcs)
        self.assertTrue(any(i["type"] == "image/svg+xml" for i in m["icons"]))
        for src in srcs:
            self.assertEqual(client.get(src).status_code, 200, src)

    def test_service_worker_never_caches_api(self):
        r = client.get("/sw.js")
        self.assertEqual(r.status_code, 200)
        self.assertIn("javascript", r.headers["content-type"])
        self.assertIn("no-cache", r.headers["cache-control"])
        self.assertIn("if (url.pathname.startsWith('/api/')) return;", r.text)
        guard = r.text.index("if (url.pathname.startsWith('/api/')) return;")
        self.assertLess(guard, r.text.index("event.respondWith("), "API 통과 검사가 respondWith 보다 먼저 와야 한다")
        self.assertNotIn("'/api", r.text.split("self.addEventListener('fetch'")[0].split("*/", 1)[1])  # 사전 캐시 목록에 API 없음

    def test_auth_api_stays_no_store(self):
        r = client.get("/api/auth/me")
        self.assertEqual(r.headers.get("cache-control"), "private, no-store")

    def test_frontend_wiring(self):
        html, js = self._read("index.html"), self._read("app.js")
        for needle in ('<link rel="manifest" href="/manifest.json">', '<meta name="theme-color" content="#0b1220">',
                       '<meta name="apple-mobile-web-app-capable" content="yes">', 'id="fav-quick"', "⭐ 내 선수 · 내 팀 빠른 보기",
                       "data-pwa-install", "앱으로 설치", 'id="btn-fav-player"'):
            self.assertIn(needle, html)
        for needle in ("hs_fav_v1", "beforeinstallprompt", "appinstalled", "serviceWorker.register('/sw.js'",
                       "⭐ 내 선수 찜하기", "⭐ 내 팀 찜하기", "/api/players/brief"):
            self.assertIn(needle, js)


class TestBatchCTeamProfile(QABase):
    """Batch C: 팀 전용 페이지 API + 팀 공유 메타/OG 이미지."""

    def _png(self, **params):
        r = client.get("/api/og/team.png", params=params or None)
        self.assertEqual(r.status_code, 200, params)
        self.assertEqual(r.headers["content-type"], "image/png")
        self.assertEqual(r.content[:8], b"\x89PNG\r\n\x1a\n")
        return r, (int.from_bytes(r.content[16:20], "big"), int.from_bytes(r.content[20:24], "big"))

    def test_profile_record_and_identity(self):
        data = self.get_json("/api/teams/profile", team=TEAM_A, category=CAT)
        self.assertEqual(data["team_name"], TEAM_A)
        self.assertEqual(data["category"], CAT)
        self.assertIn(CAT, data["categories"])
        rec = data["record"]
        # 1~3차전 30:25, 4차전 12:8, 친선전 4:0 → 5전 전승, 106득점 83실점
        self.assertEqual((rec["games"], rec["wins"], rec["losses"], rec["draws"]), (5, 5, 0, 0))
        self.assertEqual(rec["win_rate"], 100.0)
        self.assertEqual(rec["avg_pts"], 21.2)
        self.assertEqual(rec["avg_allowed"], 16.6)
        loser = self.get_json("/api/teams/profile", team=TEAM_B, category=CAT)["record"]
        self.assertEqual((loser["games"], loser["wins"], loser["losses"]), (5, 0, 5))
        self.assertEqual(loser["win_rate"], 0.0)

    def test_profile_roster_real_names_and_leaders(self):
        data = self.get_json("/api/teams/profile", team=TEAM_A, category=CAT)
        roster = {p["player_id"]: p for p in data["roster"]}
        self.assertEqual(data["roster_total"], 7)  # 김득점·이공헌·필러 4명·정신입 (등번호 미상 제외)
        self.assertNotIn(IDS["unknown"], roster)
        self.assertNotIn(IDS["fg"], roster)  # 상대 팀 선수
        self.assertEqual(roster[IDS["scorer"]]["name_display"], "김득점")
        self.assertEqual(roster[IDS["eff"]]["name_display"], "이공헌")  # 비공개 플래그여도 실명(Phase 3 규칙)
        self.assertEqual(roster[IDS["scorer"]]["jersey_no"], "1")
        self.assertEqual(roster[IDS["scorer"]]["games_played"], 4)
        self.assertEqual(roster[IDS["scorer"]]["ppg"], 12.0)
        self.assertEqual(roster[IDS["eff"]]["rpg"], 5.0)
        self.assertEqual(roster[IDS["eff"]]["apg"], 4.0)
        self.assertEqual(roster[IDS["eff"]]["eff_pg"], 17.0)
        self.assertEqual(data["roster"][0]["player_id"], IDS["scorer"])  # 평균 득점순
        leaders = data["leaders"]
        self.assertEqual((leaders["pts"]["player_id"], leaders["pts"]["value"], leaders["pts"]["title"]), (IDS["scorer"], 12.0, "득점왕"))
        self.assertEqual((leaders["reb"]["player_id"], leaders["reb"]["value"]), (IDS["eff"], 5.0))
        self.assertEqual((leaders["ast"]["player_id"], leaders["ast"]["name_display"]), (IDS["eff"], "이공헌"))
        self.assertNotIn("Gemini", json.dumps(data, ensure_ascii=False))

    def test_profile_recent_games_with_youtube(self):
        data = self.get_json("/api/teams/profile", team=TEAM_A, category=CAT)
        games = data["recent_games"]
        self.assertEqual([g["id"] for g in games], [IDS["friendly"]] + IDS["games"][::-1])  # 최신순
        first = next(g for g in games if g["id"] == IDS["games"][0])
        self.assertEqual(first["youtube_url"], "https://youtu.be/dQw4w9WgXcQ")
        self.assertTrue(first["has_video"])
        self.assertEqual((first["opponent"], first["my_score"], first["opp_score"], first["result"]), (TEAM_B, 30, 25, "승"))
        self.assertEqual(next(g for g in games if g["id"] == IDS["games"][1])["youtube_url"], "")
        away = self.get_json("/api/teams/profile", team=TEAM_B)["recent_games"]
        self.assertEqual({g["result"] for g in away}, {"패"})
        self.assertEqual(away[-1]["my_score"], 25)

    def test_profile_category_optional_and_errors(self):
        both = self.get_json("/api/teams/profile", team=TEAM_A)  # 종별 생략
        self.assertEqual(both["record"]["games"], 5)
        self.assertFalse(both["category_filtered"])
        self.assertEqual(both["category"], CAT)  # 종별이 하나뿐이면 그 종별로 표시
        self.assertEqual(self.get_json("/api/teams/profile", team=TEAM_A, category="전체")["record"]["games"], 5)
        for params, code in (
            ({"team": "없는 팀 FC"}, 404), ({"team": TEAM_A, "category": BULK_CAT}, 404),
            ({"team": "26.08.29횡성한우컵-1경기"}, 404), ({}, 400), ({"team": "   "}, 400),
        ):
            r = client.get("/api/teams/profile", params=params)
            self.assertEqual(r.status_code, code, params)
            self.assertEqual(r.headers.get("cache-control"), "private, no-store", params)

    def test_profile_roster_is_capped(self):
        data = self.get_json("/api/teams/profile", team="QA 벌크", category=BULK_CAT)
        self.assertEqual(data["roster_total"], BULK_N)
        self.assertEqual(len(data["roster"]), 100)
        self.assertEqual(len(data["recent_games"]), 20)
        self.assertEqual(data["record"]["total_games"], BULK_N)

    def test_profile_ten_minute_cache_and_no_db_query(self):
        first = self.get_json("/api/teams/profile", team=TEAM_A, category=CAT)
        key = ("team_profile", TEAM_A, CAT)
        self.assertEqual(web_server._API_CACHE[key][2], 600.0)
        with mock.patch.object(web_server, "_get_team_index", wraps=web_server._get_team_index) as index:
            self.assertEqual(self.get_json("/api/teams/profile", team=TEAM_A, category=CAT), first)
        self.assertEqual(index.call_count, 0, "10분 캐시 히트 시 다시 집계하면 안 된다")
        with web_server._CACHE_LOCK:
            web_server._API_CACHE.pop(key, None)
        with mock.patch.object(db, "get_connection", wraps=db.get_connection) as conns:
            again = self.get_json("/api/teams/profile", team=TEAM_A, category=CAT)
        self.assertEqual(conns.call_count, 0, "팀 프로필은 캐시된 경기·선수 요약만 써야 한다")
        self.assertEqual(again["record"], first["record"])
        self.assertIn("public", client.get("/api/teams/profile", params={"team": TEAM_A}).headers["cache-control"])

    def test_team_share_og_meta(self):
        import html as html_mod
        from urllib.parse import quote

        def head(**params):
            return client.get("/", params=params or None).text.split("</head>")[0]

        def meta(h, attr, key):
            m = re.search(rf'<meta\s+{attr}="{re.escape(key)}"\s+content="([^"]*)"', h)
            return html_mod.unescape(m.group(1)) if m else None

        qs = f"team={quote(TEAM_A, safe='')}&category={quote(CAT, safe='')}"
        h = head(team=TEAM_A, category=CAT)
        title = meta(h, "property", "og:title")
        self.assertIn(TEAM_A, title)
        self.assertIn(CAT, title)
        self.assertIn("5승 0패", title)
        self.assertIn(TEAM_A, re.search(r"<title>(.*?)</title>", h, re.S).group(1))
        desc = meta(h, "property", "og:description")
        self.assertIn("평균 21.2득점", desc)
        self.assertIn("득점왕 김득점", desc)
        self.assertEqual(meta(h, "property", "og:url"), f"https://hoopstat.web.app/?{qs}")
        self.assertEqual(meta(h, "property", "og:image"), f"https://hoopstat.web.app/api/og/team.png?{qs}")
        self.assertEqual(meta(h, "name", "twitter:image"), f"https://hoopstat.web.app/api/og/team.png?{qs}")
        self.assertEqual(h.count('property="og:image"'), 1)
        # 종별 생략 링크
        h2 = head(team=TEAM_A)
        self.assertEqual(meta(h2, "property", "og:image"), f"https://hoopstat.web.app/api/og/team.png?team={quote(TEAM_A, safe='')}")
        self.assertIn(TEAM_A, meta(h2, "property", "og:title"))
        # 없는 팀·악성 입력은 기본 메타, 선수·경기 공유 링크가 우선
        default_title = meta(head(), "property", "og:title")
        for params in ({"team": "없는 팀 FC"}, {"team": '"><script>alert(1)</script>'}, {"team": TEAM_A, "category": BULK_CAT}):
            hx = head(**params)
            self.assertEqual(meta(hx, "property", "og:title"), default_title, params)
            self.assertEqual(meta(hx, "property", "og:image"), "https://hoopstat.web.app/api/og/default.png", params)
            self.assertNotIn("<script>alert", hx)
        self.assertIn("김득점", meta(head(player_id=IDS["scorer"], team=TEAM_B), "property", "og:title"))

    def test_team_og_png(self):
        default = client.get("/api/og/default.png")
        r, size = self._png(team=TEAM_A, category=CAT)
        self.assertEqual(size, (1200, 630))
        self.assertNotEqual(r.content, default.content)
        self.assertIn("s-maxage=600", r.headers["cache-control"])
        other, _ = self._png(team=TEAM_B, category=CAT)
        self.assertNotEqual(other.content, r.content)
        with mock.patch.object(web_server, "_og_render_team", wraps=web_server._og_render_team) as render:
            again, _ = self._png(team=TEAM_A, category=CAT)
        self.assertEqual(render.call_count, 0, "팀 카드는 메모리 캐시에서 내려가야 한다")
        self.assertEqual(again.content, r.content)
        before = len(web_server._OG_CACHE)
        for params in ({"team": "없는 팀 FC"}, {}, {"team": TEAM_A, "category": BULK_CAT}, {"team": "x" * 500}):
            fb, fb_size = self._png(**params)
            self.assertEqual(fb.content, default.content, params)
            self.assertEqual(fb_size, (1200, 630))
            self.assertIn("max-age=60", fb.headers["cache-control"])
        self.assertEqual(len(web_server._OG_CACHE), before, "폴백 응답이 팀명별로 캐시에 쌓이면 안 된다")


class TestBatchCStatRanks(QABase):
    """Batch C: 선수 상세 stat_ranks + 부문별 6관왕 정렬."""

    RANK_KEYS = ("ppg_rank", "rpg_rank", "apg_rank", "spg_rank", "bpg_rank", "tpm_rank")

    def test_stat_ranks_values(self):
        def ranks(key):
            return self.get_json(f"/api/players/{IDS[key]}")["stat_ranks"]

        scorer, eff, three, fg = ranks("scorer"), ranks("eff"), ranks("three"), ranks("fg")
        for sr in (scorer, eff, three, fg):
            self.assertLessEqual(set(self.RANK_KEYS), set(sr))
            self.assertEqual(sr["category"], CAT)
            self.assertEqual(sr["pool_count"], 12)
            self.assertTrue(sr["qualified"])
        self.assertEqual([scorer["ppg_rank"], three["ppg_rank"], fg["ppg_rank"], eff["ppg_rank"]], [1, 2, 3, 4])
        self.assertEqual((eff["rpg_rank"], eff["apg_rank"], eff["spg_rank"]), (1, 1, 1))
        self.assertEqual(three["tpm_rank"], 1)
        # 기록이 0인 부문은 순위를 매기지 않는다
        self.assertIsNone(eff["bpg_rank"])
        self.assertIsNone(eff["tpm_rank"])
        self.assertIsNone(scorer["apg_rank"])
        self.assertEqual(scorer["labels"]["tpm_rank"], "3점슛")
        self.assertEqual(scorer["sort_keys"]["rpg_rank"], "rpg")

    def test_stat_ranks_match_ranking_table_order(self):
        table = self.rank(sort_by="ppg", min_games=3)["players"]
        for pos, row in enumerate(table[:4], start=1):
            self.assertEqual(self.get_json(f"/api/players/{row['player_id']}")["stat_ranks"]["ppg_rank"], pos)

    def test_small_sample_and_unknown_jersey(self):
        rookie = self.get_json(f"/api/players/{IDS['rookie']}")["stat_ranks"]  # 1경기 출전
        self.assertFalse(rookie["qualified"])
        self.assertTrue(all(rookie[k] is None for k in self.RANK_KEYS))
        self.assertIsNone(self.get_json(f"/api/players/{IDS['unknown']}")["stat_ranks"])

    def test_other_category_ranked_separately(self):
        bulk = self.get_json("/api/rankings/players", period="all", category=BULK_CAT, limit=1)["players"][0]
        sr = self.get_json(f"/api/players/{bulk['player_id']}")["stat_ranks"]
        self.assertEqual(sr["category"], BULK_CAT)
        self.assertEqual(sr["pool_count"], BULK_N)
        self.assertEqual(sr["ppg_rank"], 1)  # 520명 전원 동률 → 공동 1위

    def test_no_extra_db_query(self):
        player = self.get_json(f"/api/players/{IDS['eff']}")["player"]  # 선수 맵·순위 인덱스 예열
        with mock.patch.object(db, "get_connection", wraps=db.get_connection) as conns:
            sr = web_server._stat_ranks(player)
        self.assertEqual(conns.call_count, 0, "stat_ranks 는 캐시된 랭킹 데이터만 써야 한다")
        self.assertEqual(sr["rpg_rank"], 1)

    def test_six_stat_sorts(self):
        cases = (
            ("ppg", "득점순", "ppg", "김득점"), ("rpg", "리바운드순", "rpg", "이공헌"), ("apg", "어시스트순", "apg", "이공헌"),
            ("spg", "스틸순", "spg", "이공헌"), ("bpg", "블록순", "bpg", None), ("tpm", "3점슛순", "fg3_pg", "최삼점"),
        )
        for alias, korean, field, leader in cases:
            by_alias = self.rank(sort_by=alias)
            by_name = self.rank(sort_by=korean)
            self.assertEqual(by_alias["sort_by"], korean, alias)
            self.assertEqual(by_alias["stat"], alias)
            self.assertEqual([p["player_id"] for p in by_alias["players"]], [p["player_id"] for p in by_name["players"]], alias)
            vals = [p[field] for p in by_alias["players"]]
            self.assertEqual(vals, sorted(vals, reverse=True), alias)
            self.assertEqual(len(vals), 13, alias)  # 유소년 U10 등번호 정상 선수 전원
            if leader:
                self.assertEqual(by_alias["players"][0]["name_display"], leader, alias)
                self.assertGreater(vals[0], vals[1], alias)
        self.assertEqual(self.rank(sort_by="RPG")["sort_by"], "리바운드순")  # 대소문자 무관
        fallback = self.rank(sort_by="없는정렬")
        self.assertEqual(fallback["sort_by"], "득점순")
        self.assertEqual(fallback["players"][0]["name_display"], "김득점")

    def test_six_stat_sorts_total_mode(self):
        for alias, field, leader in (("rpg", "reb", "이공헌"), ("tpm", "fg3", "최삼점"), ("spg", "stl", "이공헌")):
            players = self.rank(sort_by=alias, rank_mode="합산")["players"]
            vals = [p[field] for p in players]
            self.assertEqual(vals, sorted(vals, reverse=True), alias)
            self.assertEqual(players[0]["name_display"], leader, alias)


class TestBatchCFrontend(QABase):
    def _read(self, name):
        with open(os.path.join(ROOT, "web_static", name), encoding="utf-8") as f:
            return f.read()

    def test_index_cache_version_batch_c(self):
        html = self._read("index.html")
        versions = set(re.findall(r'/static/(?:app\.js|styles\.css)\?v=([0-9A-Za-z]+)', html))
        self.assertEqual(len(versions), 1, versions)
        self.assertIn(versions.pop()[-3:], ("cp5", "dp5", "ep6", "fp7", "5w1", "5w2"))  # 현재 배포 버전은 …25w2 (TestEp6Frontend 에서 정확한 값 검증)

    def test_team_view_and_stat_tabs_markup(self):
        html = self._read("index.html")
        for needle in ('id="view-team"', 'id="team-profile-mount"', 'id="btn-fav-team"', "⭐ 내 팀 찜하기", "📤 팀 페이지 공유하기",
                       'data-hs-act="teamShare"', 'id="rp-stat-tabs"', "부문별 6관왕"):
            self.assertIn(needle, html)
        tabs = re.findall(r'data-hs-act="rankStat" data-sort="([^"]+)" data-stat="([^"]+)">([^<]+)<', html)
        self.assertEqual(tabs, [("득점순", "ppg", "득점"), ("리바운드순", "rpg", "리바운드"), ("어시스트순", "apg", "어시스트"),
                                ("스틸순", "spg", "스틸"), ("블록순", "bpg", "블록"), ("3점슛순", "tpm", "3점슛")])
        options = set(re.findall(r'<option value="([^"]+)"', html.split('id="rp-sort"')[1].split("</select>")[0]))
        self.assertLessEqual({t[0] for t in tabs}, options)  # 탭이 가리키는 정렬 값이 셀렉트에 모두 있어야 한다
        self.assertLessEqual({t[0] for t in tabs}, set(web_server.RANK_SORT_OPTIONS))

    def test_app_js_wiring(self):
        js, css = self._read("app.js"), self._read("styles.css")
        for needle in ("/api/teams/profile?team=", "openTeamProfile", "renderTeamProfile", "shareTeamPage", "navigator.share",
                       "copyTextSafe(url)", "teamPagePath", "/?team=${encodeURIComponent(name)}", "&category=${encodeURIComponent(cat)}",
                       "urlParams.get('team')", "data.stat_ranks", "statRankBadgeHtml", "🏅", "전국", "setRankStat", "syncRankStatTabs",
                       'data-hs-act="teamPage"', 'data-hs-act="openPlayer"', 'data-hs-act="openGame"', "st.view === 'team'"):
            self.assertIn(needle, js)
        self.assertNotIn('data-hs-act="teamGames" data-team="${esc(t.team_name)}"><strong>', js)  # 팀 순위표는 팀 페이지로 연결
        for needle in (".team-leaders", ".team-game-row", ".stat-rank-badge", ".rank-stat-tabs"):
            self.assertIn(needle, css)
        self.assertIn("openTeamProfile", client.get("/static/app.js").text)


class BatchDBase(QABase):
    """Batch D 공통: 관리자 PIN 헤더, 공개 폼·PIN 실패 호출 제한 초기화, 회원 가입 도우미."""

    def setUp(self):
        super().setUp()
        with web_server._RL_LOCK:
            web_server._RL_FORM.clear()
            web_server._RL_PIN_FAIL.clear()

    @property
    def admin(self):
        return {"X-Admin-Pin": web_server.ADMIN_PIN}

    def _read(self, name):
        with open(os.path.join(ROOT, "web_static", name), encoding="utf-8") as f:
            return f.read()

    def _register(self, email, password="qa-pass-1234", name="QA회원", role="학부모", **extra):
        body = {"email": email, "password": password, "name": name, "role": role, "agree_terms": True}
        body.update(extra)
        r = client.post("/api/auth/register", json=body)
        self.assertEqual(r.status_code, 200, r.text[:200])
        return r.json()

    def _rows(self, sql, params=()):
        conn = db.get_connection()
        try:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()

    def admin_json(self, url, **params):
        r = client.get(url, params=params or None, headers=self.admin)
        self.assertEqual(r.status_code, 200, f"{url} {params} → {r.status_code} {r.text[:300]}")
        return r.json()


class TestBatchDPages(BatchDBase):
    PRIVATE = ("/admin", "/login", "/signup")
    PUBLIC = ("/privacy", "/terms", "/request-removal")
    NEW_HTML = ("admin.html", "auth.html", "privacy.html", "terms.html", "request_removal.html")

    def test_all_pages_return_200_html(self):
        markers = {
            "/admin": "HoopStat 관리자", "/login": 'id="panel-login"', "/signup": 'id="panel-signup"',
            "/privacy": "개인정보처리방침", "/terms": "서비스 이용약관", "/request-removal": 'id="rr-form"',
        }
        for path, marker in markers.items():
            r = client.get(path)
            self.assertEqual(r.status_code, 200, path)
            self.assertIn("text/html", r.headers["content-type"], path)
            self.assertIn(marker, r.text, path)
            self.assertIn("script-src 'self'", r.headers.get("content-security-policy", ""), path)
            self.assertIn("frame-ancestors 'none'", r.headers.get("content-security-policy", ""), path)

    def test_private_pages_are_no_store_and_noindex(self):
        for path in self.PRIVATE:
            r = client.get(path)
            self.assertEqual(r.headers.get("cache-control"), "private, no-store", path)
            self.assertIn("noindex, nofollow", r.headers.get("x-robots-tag", ""), path)
            self.assertIn('<meta name="robots" content="noindex, nofollow', r.text, path)

    def test_private_pages_stay_noindex_when_site_is_indexable(self):
        with mock.patch.object(web_server, "_ALLOW_INDEX", True):
            for path in self.PRIVATE:
                self.assertIn("noindex, nofollow", client.get(path).headers.get("x-robots-tag", ""), path)
            for path in self.PUBLIC:
                r = client.get(path)
                self.assertNotIn("noindex", r.headers.get("x-robots-tag", ""), path)
                self.assertIn("public", r.headers.get("cache-control", ""), path)

    def test_login_and_signup_share_one_page_with_three_tabs(self):
        login, signup = client.get("/login").text, client.get("/signup").text
        self.assertEqual(login, signup)
        for needle in ('data-tab="login"', 'data-tab="signup"', 'data-tab="reset"', 'id="su-pw2"', 'id="su-role"',
                       'id="su-agree-terms"', 'id="su-agree-privacy"', 'href="/terms"', 'href="/privacy"',
                       'id="form-reset-request"', 'id="form-reset-confirm"', "/static/auth.js?v=20261223dp5"):
            self.assertIn(needle, login)
        roles = re.findall(r'<option value="([^"]+)"', login.split('id="su-role"')[1].split("</select>")[0])
        self.assertEqual(roles, ["학부모", "선수", "감독·코치", "동호인", "기타"])
        self.assertLessEqual(set(roles), web_server._ALLOWED_ROLES)

    def test_new_pages_have_no_inline_script_or_handlers(self):
        for name in self.NEW_HTML:
            html = self._read(name)
            self.assertEqual(re.findall(r"<script(?![^>]*\bsrc=)[^>]*>", html), [], name)
            self.assertIsNone(re.search(r"\son[a-z]+\s*=", html), name)

    def test_static_assets_served(self):
        for path in ("/static/admin.js", "/static/auth.js", "/static/request_removal.js", "/static/pages.css"):
            self.assertEqual(client.get(path).status_code, 200, path)

    def test_admin_js_keeps_pin_out_of_url_and_local_storage(self):
        js = self._read("admin.js")
        for needle in ("sessionStorage.setItem(PIN_KEY", "sessionStorage.removeItem(PIN_KEY", "'X-Admin-Pin'",
                       "/api/admin/overview", "/api/admin/cache/refresh", "/api/admin/schedules/sync", "/api/admin/players?q=",
                       "/api/admin/removal-requests", "/api/admin/users", "/api/admin/password-resets"):
            self.assertIn(needle, js)
        self.assertNotIn("localStorage", js)
        self.assertNotIn("innerHTML", js)
        self.assertIsNone(re.search(r"[?&]pin=", js))
        html = self._read("admin.html")
        tabs = re.findall(r'role="tab" data-tab="([a-z]+)"', html)
        self.assertEqual(tabs, ["overview", "players", "inbox", "removal", "users"])
        for needle in ('id="btn-cache"', "라이브 캐시 즉시 갱신", 'id="btn-sync"', "일정 동기화", 'id="pin-input"'):
            self.assertIn(needle, html)

    def test_auth_js_wiring(self):
        js = self._read("auth.js")
        for needle in ("hs_auth_token", "/api/auth/login", "/api/auth/register", "agree_terms: true",
                       "/api/auth/password-reset/request", "/api/auth/password-reset/confirm", "location.replace(nextPath())"):
            self.assertIn(needle, js)

    def test_index_links_and_cache_version_batch_d(self):
        html = self._read("index.html")
        versions = set(re.findall(r'/static/(?:app\.js|styles\.css)\?v=([0-9A-Za-z]+)', html))
        self.assertEqual(versions, {"20261225w2"})  # ep6·fp7·Wave 1 에서 index.html 의 app.js·styles.css 버전을 올렸다(auth.js·request_removal.js 는 …dp5 유지)
        for needle in ('href="/terms"', 'href="/privacy"', 'href="/request-removal"', "이용약관", "개인정보처리방침",
                       "정보 정정·삭제 요청", 'id="btn-signup-top" href="/signup"', 'href="/login?tab=reset"',
                       'class="btn-ghost mobile-more-link" data-guest-only href="/signup"', 'onclick="openAuthModal()"'):
            self.assertIn(needle, html)
        home = client.get("/").text
        for needle in ("20261225w2", 'href="/request-removal"', 'href="/signup"'):
            self.assertIn(needle, home)
        self.assertIn("agree_terms: true", self._read("app.js"))

    def test_service_worker_leaves_new_pages_alone(self):
        sw = client.get("/sw.js").text
        self.assertIn("if (url.pathname === '/') event.respondWith(hsNavigate(request, url));", sw)


class TestBatchDAdminApi(BatchDBase):
    ADMIN_GETS = ("/api/admin/overview", "/api/admin/applications", "/api/admin/inquiries",
                  "/api/admin/removal-requests", "/api/admin/users", "/api/admin/password-resets", "/api/admin/players")

    @classmethod
    def setUpClass(cls):
        # 등번호·실명 수정 검증용 선수 2명(기록 없음). 다른 테스트에 섞이지 않게 클래스가 끝나면 지운다.
        conn = db.get_connection()
        try:
            cur = conn.cursor()
            ids = []
            for jersey, name in (("31", "어드민수정"), ("32", "어드민충돌")):
                cur.execute(
                    "INSERT INTO players (team_name, jersey_no, real_name, is_name_public, home_category) VALUES (?, ?, ?, 1, ?)",
                    ("QA 어드민팀", jersey, name, CAT),
                )
                ids.append(cur.lastrowid)
            conn.commit()
        finally:
            conn.close()
        cls.edit_pid, cls.clash_pid = ids

    @classmethod
    def tearDownClass(cls):
        conn = db.get_connection()
        try:
            conn.execute("DELETE FROM players WHERE team_name = 'QA 어드민팀'")
            conn.commit()
        finally:
            conn.close()
        web_server._cache_clear()

    def test_admin_apis_reject_missing_or_wrong_pin(self):
        for path in self.ADMIN_GETS:
            r = client.get(path)
            self.assertIn(r.status_code, (401, 403), path)
            self.assertEqual(r.headers.get("cache-control"), "private, no-store", path)
            self.assertIn(client.get(path, headers={"X-Admin-Pin": "wrong-pin"}).status_code, (401, 403), path)
        posts = ("/api/admin/cache/refresh", "/api/admin/inquiries/1/reply", "/api/admin/applications/1/status",
                 "/api/admin/removal-requests/1/status", "/api/admin/password-resets/1/issue")
        for path in posts:
            r = client.post(path, json={"status": "접수", "admin_reply": "x"})
            self.assertIn(r.status_code, (401, 403), path)

    def test_admin_apis_accept_valid_pin(self):
        for path in self.ADMIN_GETS:
            r = client.get(path, headers=self.admin)
            self.assertEqual(r.status_code, 200, f"{path} {r.text[:200]}")
            self.assertEqual(r.headers.get("cache-control"), "private, no-store", path)

    def test_pin_in_query_string_is_not_needed_and_header_wins(self):
        r = client.get("/api/admin/overview", headers=self.admin)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(client.get("/api/admin/overview", params={"pin": web_server.ADMIN_PIN}).status_code, 403)

    def test_overview_counts(self):
        self._register("qa-d-overview@example.com")
        d = self.admin_json("/api/admin/overview")
        for key in ("games", "players", "events", "users", "pending_applications", "pending_inquiries",
                    "pending_removal_requests", "pending_password_resets"):
            self.assertIsInstance(d[key], int, key)
        web_server._cache_clear()
        d = self.admin_json("/api/admin/overview")
        self.assertEqual(d["games"], self._rows("SELECT COUNT(*) AS n FROM games")[0]["n"])
        self.assertEqual(d["players"], self._rows("SELECT COUNT(*) AS n FROM players")[0]["n"])
        self.assertEqual(d["events"], self._rows("SELECT COUNT(*) AS n FROM events")[0]["n"])
        self.assertEqual(d["users"], self._rows("SELECT COUNT(*) AS n FROM users")[0]["n"])
        self.assertGreaterEqual(d["users"], 1)
        self.assertFalse(d["mail_configured"])
        self.assertFalse(d["pii_locked"])

    def test_cache_refresh_clears_and_rewarms(self):
        self.get_json("/api/games")
        self.assertGreater(len(web_server._API_CACHE), 0)
        seen = {}

        def fake_refresh():
            seen["keys_when_called"] = len(web_server._API_CACHE)

        with mock.patch.object(web_server, "_refresh_core_caches", side_effect=fake_refresh) as refresh:
            r = client.post("/api/admin/cache/refresh", json={}, headers=self.admin)
        self.assertEqual(r.status_code, 200, r.text[:200])
        self.assertTrue(r.json()["ok"])
        self.assertTrue(r.json()["warmed"])
        refresh.assert_called_once()
        self.assertEqual(seen["keys_when_called"], 0, "예열 전에 캐시가 비워져야 한다")
        # 실제 예열 함수도 임시 DB에서 오류 없이 돌고 핵심 캐시를 채운다
        r = client.post("/api/admin/cache/refresh", json={}, headers=self.admin)
        self.assertTrue(r.json()["warmed"], r.text[:200])
        self.assertIn("overview", web_server._API_CACHE)

    def test_schedule_sync_button_endpoint(self):
        fake = {"mode": "full", "fetched": {"kba": 1}, "upserted": 1, "active_upcoming_total": 1}
        with mock.patch.object(web_server.auto_schedule_sync, "sync_all", return_value=fake) as sync:
            self.assertEqual(client.post("/api/admin/schedules/sync", json={}).status_code, 403)
            r = client.post("/api/admin/schedules/sync", json={}, headers=self.admin)
        self.assertEqual(r.status_code, 200, r.text[:200])
        self.assertEqual(r.json()["upserted"], 1)
        sync.assert_called_once_with(mode="full")

    def test_player_search_by_name_and_team(self):
        got = self.admin_json("/api/admin/players", q="김득점")["players"]
        self.assertEqual([p["player_id"] for p in got], [IDS["scorer"]])
        self.assertEqual(got[0]["team_name"], TEAM_A)
        self.assertEqual(got[0]["jersey_no"], "1")
        private = self.admin_json("/api/admin/players", q="이공헌")["players"]
        self.assertEqual(private[0]["real_name"], "이공헌")
        both = self.admin_json("/api/admin/players", q="썬더스 김")["players"]
        self.assertEqual([p["player_id"] for p in both], [IDS["scorer"]])
        self.assertEqual(self.admin_json("/api/admin/players", q="   ")["players"], [])
        self.assertLessEqual(len(self.admin_json("/api/admin/players", q="QA")["players"]), 50)

    def test_player_name_and_jersey_update(self):
        pid = self.edit_pid
        r = client.post(f"/api/admin/players/{pid}", json={"real_name": "어드민개명", "is_name_public": True, "jersey_no": "77"},
                        headers=self.admin)
        self.assertEqual(r.status_code, 200, r.text[:200])
        self.assertTrue(r.json()["jersey_changed"])
        row = self.admin_json(f"/api/admin/players/{pid}")
        self.assertEqual((row["real_name"], row["jersey_no"]), ("어드민개명", "77"))
        found = self.admin_json("/api/admin/players", q="어드민개명")["players"]
        self.assertEqual([(p["player_id"], p["jersey_no"]) for p in found], [(pid, "77")])
        # 같은 팀·종별에서 이미 쓰는 번호로는 바꿀 수 없다
        r = client.post(f"/api/admin/players/{pid}", json={"real_name": "어드민개명", "is_name_public": True, "jersey_no": "32"},
                        headers=self.admin)
        self.assertEqual(r.status_code, 409, r.text[:200])
        r = client.post(f"/api/admin/players/{pid}", json={"real_name": "어드민개명", "is_name_public": True, "jersey_no": "7번"},
                        headers=self.admin)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.admin_json(f"/api/admin/players/{pid}")["jersey_no"], "77")
        # 등번호를 보내지 않는 기존 호출(메인 화면 관리자 모달)은 그대로 동작한다
        r = client.post(f"/api/admin/players/{pid}", json={"real_name": "어드민원복", "is_name_public": True}, headers=self.admin)
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.json()["jersey_changed"])
        self.assertEqual(self.admin_json(f"/api/admin/players/{pid}")["jersey_no"], "77")
        self.assertEqual(client.post(f"/api/admin/players/{pid}", json={"jersey_no": "5"}).status_code, 403)
        self.assertEqual(client.post("/api/admin/players/99999999", json={"jersey_no": "5"}, headers=self.admin).status_code, 404)

    def test_player_update_invalidates_live_cache(self):
        before = self.get_json(f"/api/players/{IDS['rookie']}")
        self.assertGreater(len(web_server._API_CACHE), 0)
        r = client.post(f"/api/admin/players/{IDS['rookie']}", json={"real_name": "정신입", "is_name_public": True},
                        headers=self.admin)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(web_server._API_CACHE), 0)
        self.assertEqual(self.get_json(f"/api/players/{IDS['rookie']}")["player"], before["player"])

    def test_applications_and_inquiries_flow(self):
        token = self._register("qa-d-coach@example.com", name="QA코치", role="코치·감독")["token"]
        auth = {"X-HS-Token": token}
        notice = client.post("/api/tournaments/recruit", json={"title": "QA 어드민컵", "event_date": "2027-01-10"}, headers=auth)
        self.assertEqual(notice.status_code, 200, notice.text[:200])
        applied = client.post(f"/api/tournaments/recruit/{notice.json()['id']}/apply", headers=auth, json={
            "team_name": "QA 신청팀", "category": CAT, "contact_name": "QA코치", "contact_phone": "010-1234-5678"})
        self.assertEqual(applied.status_code, 200, applied.text[:200])
        post = client.post("/api/board", json={"prefix": "문의", "title": "QA 어드민 문의", "content": "답변 부탁드립니다."}, headers=auth)
        self.assertEqual(post.status_code, 200, post.text[:200])
        post_id = post.json()["id"]

        before = self.admin_json("/api/admin/overview")
        apps = self.admin_json("/api/admin/applications")["applications"]
        mine = next(a for a in apps if a["team_name"] == "QA 신청팀")
        self.assertEqual((mine["notice_title"], mine["status"], mine["contact_phone"], mine["user_email"]),
                         ("QA 어드민컵", "접수", "010-1234-5678", "qa-d-coach@example.com"))
        r = client.post(f"/api/admin/applications/{mine['id']}/status", json={"status": "승인"}, headers=self.admin)
        self.assertEqual(r.status_code, 200, r.text[:200])
        self.assertEqual(client.post(f"/api/admin/applications/{mine['id']}/status", json={"status": "엉뚱"},
                                     headers=self.admin).status_code, 400)
        self.assertEqual(client.post("/api/admin/applications/99999999/status", json={"status": "승인"},
                                     headers=self.admin).status_code, 404)
        approved = self.admin_json("/api/admin/applications", status="승인")["applications"]
        self.assertIn(mine["id"], [a["id"] for a in approved])
        self.assertNotIn(mine["id"], [a["id"] for a in self.admin_json("/api/admin/applications", status="접수")["applications"]])

        inquiries = self.admin_json("/api/admin/inquiries", status="미처리")["inquiries"]
        self.assertIn(post_id, [p["id"] for p in inquiries])
        r = client.post(f"/api/admin/inquiries/{post_id}/reply", json={"admin_reply": "확인했습니다. <b>감사합니다</b>", "status": "답변완료"},
                        headers=self.admin)
        self.assertEqual(r.status_code, 200, r.text[:200])
        self.assertNotIn(post_id, [p["id"] for p in self.admin_json("/api/admin/inquiries", status="미처리")["inquiries"]])
        public = next(p for p in self.get_json("/api/board", q="QA 어드민 문의")["posts"] if p["id"] == post_id)
        self.assertEqual((public["status"], public["admin_reply"]), ("답변완료", "확인했습니다. <b>감사합니다</b>"))
        self.assertEqual(client.post("/api/admin/inquiries/99999999/reply", json={"admin_reply": "x"},
                                     headers=self.admin).status_code, 404)
        self.assertEqual(client.post(f"/api/admin/inquiries/{post_id}/reply", json={"admin_reply": "x", "status": "엉뚱"},
                                     headers=self.admin).status_code, 400)
        after = self.admin_json("/api/admin/overview")
        self.assertEqual(after["pending_applications"], before["pending_applications"] - 1)
        self.assertEqual(after["pending_inquiries"], before["pending_inquiries"] - 1)

    def test_users_list_never_exposes_password_hash(self):
        self._register("qa-d-list@example.com", name="QA동호인", role="동호인", org_name="QA 동호회")
        d = self.admin_json("/api/admin/users")
        self.assertEqual(d["total"], self._rows("SELECT COUNT(*) AS n FROM users")[0]["n"])
        ids = [u["id"] for u in d["users"]]
        self.assertEqual(ids, sorted(ids, reverse=True), "최근 가입 순")
        me = next(u for u in d["users"] if u["email"] == "qa-d-list@example.com")
        self.assertEqual((me["name"], me["role"], me["org_name"]), ("QA동호인", "동호인", "QA 동호회"))
        self.assertTrue(me["created_at"])
        self.assertTrue(me["terms_agreed_at"])
        for u in d["users"]:
            self.assertNotIn("password_hash", u)
            self.assertNotIn("token_version", u)
        self.assertNotIn("pbkdf2$", json.dumps(d, ensure_ascii=False))
        only = self.admin_json("/api/admin/users", q="qa-d-list")["users"]
        self.assertEqual([u["email"] for u in only], ["qa-d-list@example.com"])

    def test_default_pin_cannot_open_personal_data_on_cloud_run(self):
        with mock.patch.object(web_server, "_ADMIN_PIN_IS_DEFAULT", True), mock.patch.object(web_server, "_ON_CLOUD_RUN", True):
            for path in ("/api/admin/users", "/api/admin/applications", "/api/admin/removal-requests", "/api/admin/password-resets"):
                self.assertEqual(client.get(path, headers=self.admin).status_code, 409, path)
            overview = client.get("/api/admin/overview", headers=self.admin)
            self.assertEqual(overview.status_code, 200)
            self.assertTrue(overview.json()["pii_locked"])


class TestBatchDRemovalRequests(BatchDBase):
    def _body(self, **over):
        body = {
            "requester_type": "보호자(법정대리인)", "requester_name": "QA보호자", "contact": "010-2222-3333",
            "request_type": "비공개", "target_player": "이공헌", "target_team": TEAM_A,
            "target_url": "https://hoopstat.web.app/?player_id=2", "reason": "아이 이름이 보이지 않게 해 주세요.", "consent": True,
        }
        body.update(over)
        return body

    def test_submit_then_admin_list_then_status_change(self):
        before = self.admin_json("/api/admin/overview")["pending_removal_requests"]
        r = client.post("/api/removal-requests", json=self._body())
        self.assertEqual(r.status_code, 201, r.text[:200])
        self.assertEqual(r.headers.get("cache-control"), "private, no-store")
        rid = r.json()["id"]
        self.assertEqual(self.admin_json("/api/admin/overview")["pending_removal_requests"], before + 1)

        self.assertIn(client.get("/api/admin/removal-requests").status_code, (401, 403))
        self.assertEqual(client.get("/api/removal-requests").status_code, 405, "공개 조회 경로는 없어야 한다")
        listed = self.admin_json("/api/admin/removal-requests")
        self.assertEqual(listed["statuses"], ["접수", "처리완료", "반려"])
        row = next(x for x in listed["requests"] if x["id"] == rid)
        self.assertEqual((row["status"], row["requester_type"], row["contact"], row["request_type"], row["target_player"],
                          row["target_team"]), ("접수", "보호자(법정대리인)", "010-2222-3333", "비공개", "이공헌", TEAM_A))

        self.assertIn(client.post(f"/api/admin/removal-requests/{rid}/status", json={"status": "처리완료"}).status_code, (401, 403))
        r = client.post(f"/api/admin/removal-requests/{rid}/status", json={"status": "처리완료", "admin_memo": "보호자 통화 확인"},
                        headers=self.admin)
        self.assertEqual(r.status_code, 200, r.text[:200])
        done = self.admin_json("/api/admin/removal-requests", status="처리완료")["requests"]
        row = next(x for x in done if x["id"] == rid)
        self.assertEqual((row["status"], row["admin_memo"]), ("처리완료", "보호자 통화 확인"))
        self.assertNotIn(rid, [x["id"] for x in self.admin_json("/api/admin/removal-requests", status="접수")["requests"]])
        self.assertEqual(self.admin_json("/api/admin/overview")["pending_removal_requests"], before)

        r = client.post(f"/api/admin/removal-requests/{rid}/status", json={"status": "반려"}, headers=self.admin)
        self.assertEqual(r.status_code, 200)
        row = next(x for x in self.admin_json("/api/admin/removal-requests")["requests"] if x["id"] == rid)
        self.assertEqual((row["status"], row["admin_memo"]), ("반려", "보호자 통화 확인"), "메모를 안 보내면 기존 메모 유지")
        self.assertEqual(client.post(f"/api/admin/removal-requests/{rid}/status", json={"status": "삭제함"},
                                     headers=self.admin).status_code, 400)
        self.assertEqual(client.post("/api/admin/removal-requests/99999999/status", json={"status": "반려"},
                                     headers=self.admin).status_code, 404)

    def test_validation(self):
        bad = (
            {"consent": False}, {"requester_type": "지나가던 사람"}, {"request_type": "폭파"}, {"contact": "12"},
            {"target_player": "", "target_team": ""}, {"reason": "ㅇ"},
        )
        n_before = self._rows("SELECT COUNT(*) AS n FROM removal_requests")[0]["n"] if self._table_exists() else 0
        for over in bad:
            r = client.post("/api/removal-requests", json=self._body(**over))
            self.assertEqual(r.status_code, 400, f"{over} → {r.status_code}")
        self.assertEqual(client.post("/api/removal-requests", json=self._body(target_player="")).status_code, 201)
        self.assertEqual(self._rows("SELECT COUNT(*) AS n FROM removal_requests")[0]["n"], n_before + 1)

    def _table_exists(self):
        return bool(self._rows("SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'removal_requests'"))

    def test_honeypot_is_accepted_but_not_stored(self):
        client.post("/api/removal-requests", json=self._body())
        n_before = self._rows("SELECT COUNT(*) AS n FROM removal_requests")[0]["n"]
        r = client.post("/api/removal-requests", json=self._body(website="http://spam.example", target_player="허니팟"))
        self.assertEqual(r.status_code, 201)
        self.assertNotIn("id", r.json())
        self.assertEqual(self._rows("SELECT COUNT(*) AS n FROM removal_requests")[0]["n"], n_before)

    def test_rate_limit_per_ip(self):
        for i in range(5):
            self.assertEqual(client.post("/api/removal-requests", json=self._body(target_player=f"제한{i}")).status_code, 201, i)
        r = client.post("/api/removal-requests", json=self._body(target_player="제한초과"))
        self.assertEqual(r.status_code, 429)
        self.assertEqual(self._rows("SELECT COUNT(*) AS n FROM removal_requests WHERE target_player = '제한초과'")[0]["n"], 0)

    def test_long_input_is_clipped(self):
        r = client.post("/api/removal-requests", json=self._body(reason="가" * 5000, target_player="나" * 500))
        self.assertEqual(r.status_code, 201)
        row = self._rows("SELECT reason, target_player FROM removal_requests WHERE id = ?", (r.json()["id"],))[0]
        self.assertEqual((len(row["reason"]), len(row["target_player"])), (2000, 60))

    def test_form_page_wiring(self):
        html = client.get("/request-removal").text
        for needle in ('id="rr-who"', 'id="rr-contact"', 'id="rr-player"', 'id="rr-team"', 'id="rr-reason"', 'id="rr-agree"',
                       'value="보호자(법정대리인)"', "/static/request_removal.js?v=20261223dp5", 'href="/privacy"'):
            self.assertIn(needle, html)
        who = set(re.findall(r'<option value="([^"]+)"', html.split('id="rr-who"')[1].split("</select>")[0]))
        self.assertEqual(who, set(web_server._REMOVAL_REQUESTER_TYPES))
        kinds = set(re.findall(r'<option value="([^"]+)"', html.split('id="rr-type"')[1].split("</select>")[0]))
        self.assertEqual(kinds, set(web_server._REMOVAL_REQUEST_TYPES))
        self.assertIn("/api/removal-requests", self._read("request_removal.js"))
        for path in ("/privacy", "/terms"):
            self.assertIn('href="/request-removal"', client.get(path).text, path)


class TestBatchDSignupAndPasswordReset(BatchDBase):
    GENERIC_FAIL = web_server._PW_RESET_FAIL_MSG

    def _reset_rows(self, email):
        return self._rows("SELECT * FROM password_reset_codes WHERE email = ? ORDER BY id", (email,))

    def _request(self, email):
        r = client.post("/api/auth/password-reset/request", json={"email": email})
        self.assertEqual(r.status_code, 200, r.text[:200])
        self.assertEqual(r.headers.get("cache-control"), "private, no-store")
        return r.json()

    def _issue(self, email):
        """메일 서버가 없을 때의 흐름: 요청 → 관리자가 /admin 에서 코드 발급."""
        self._request(email)
        pending = [x for x in self.admin_json("/api/admin/password-resets")["requests"] if x["email"] == email]
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["state"], "발급 대기")
        r = client.post(f"/api/admin/password-resets/{pending[0]['id']}/issue", json={}, headers=self.admin)
        self.assertEqual(r.status_code, 200, r.text[:200])
        self.assertRegex(r.json()["code"], r"^\d{6}$")
        return pending[0]["id"], r.json()["code"]

    def _confirm(self, email, code, new_password="new-pass-5678"):
        return client.post("/api/auth/password-reset/confirm", json={"email": email, "code": code, "new_password": new_password})

    def _wrong(self, code):
        return f"{(int(code) + 1) % 1000000:06d}"

    def test_signup_roles_and_terms_consent(self):
        for role, saved in (("학부모", "학부모"), ("선수", "선수"), ("코치·감독", "감독·코치"), ("동호인", "동호인"), ("기타", "기타")):
            email = f"qa-d-role-{saved}@example.com".replace("·", "")
            res = self._register(email, role=role)
            self.assertEqual(res["user"]["role"], saved, role)
            me = client.get("/api/auth/me", headers={"X-HS-Token": res["token"]}).json()
            self.assertTrue(me["logged_in"])
            self.assertEqual(me["user"]["role"], saved)
            self.assertNotIn("token_version", me["user"])
            row = self._rows("SELECT role, terms_agreed_at, terms_version, token_version FROM users WHERE email = ?", (email,))[0]
            self.assertEqual(row["role"], saved)
            self.assertTrue(row["terms_agreed_at"])
            self.assertEqual(row["terms_version"], web_server._TERMS_VERSION)
            self.assertEqual(row["token_version"], 0)
        r = client.post("/api/auth/register", json={
            "email": "qa-d-noagree@example.com", "password": "qa-pass-1234", "name": "QA미동의", "role": "학부모", "agree_terms": False})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self._rows("SELECT COUNT(*) AS n FROM users WHERE email = 'qa-d-noagree@example.com'")[0]["n"], 0)
        for bad_email in ("not-an-email", "a@b", "two words@example.com", "pipe|x@example.com"):
            r = client.post("/api/auth/register", json={"email": bad_email, "password": "qa-pass-1234", "name": "QA", "agree_terms": True})
            self.assertEqual(r.status_code, 400, bad_email)
        r = client.post("/api/auth/register", json={"email": "qa-d-short@example.com", "password": "12345", "name": "QA짧음", "agree_terms": True})
        self.assertEqual(r.status_code, 400)

    def test_old_token_format_still_works(self):
        token = web_server._make_auth_token(7, "legacy@example.com", "선수")
        import base64
        raw = base64.urlsafe_b64decode(token.split(".")[0]).decode("utf-8")
        self.assertEqual(len(raw.split("|")), 4, "버전 0 토큰은 Batch D 이전 형식 그대로여야 한다")
        self.assertEqual(web_server._parse_auth_token(token)["token_version"], 0)
        self.assertEqual(web_server._parse_auth_token(web_server._make_auth_token(7, "legacy@example.com", "선수", 3))["token_version"], 3)
        self.assertIsNone(web_server._parse_auth_token(token[:-1] + ("0" if token[-1] != "0" else "1")))

    def test_request_gives_same_answer_for_unknown_email(self):
        self._register("qa-d-known@example.com")
        known = self._request("qa-d-known@example.com")
        unknown = self._request("qa-d-nobody@example.com")
        self.assertEqual(known, unknown)
        self.assertFalse(known["mail_configured"])
        self.assertIn("운영팀", known["message"])
        self.assertEqual(len(self._reset_rows("qa-d-known@example.com")), 1)
        self.assertEqual(self._reset_rows("qa-d-nobody@example.com"), [])
        self.assertEqual(client.post("/api/auth/password-reset/request", json={"email": "엉망"}).status_code, 400)

    def test_full_reset_flow_with_admin_issued_code(self):
        email = "qa-d-reset@example.com"
        old_token = self._register(email, password="old-pass-1234")["token"]
        self.assertTrue(client.get("/api/auth/me", headers={"X-HS-Token": old_token}).json()["logged_in"])
        self._request(email)
        # 코드가 발급되기 전에는 어떤 코드도 통하지 않는다
        r = self._confirm(email, "000000")
        self.assertEqual((r.status_code, r.json()["detail"]), (400, self.GENERIC_FAIL))
        self.assertGreaterEqual(self.admin_json("/api/admin/overview")["pending_password_resets"], 1)
        with web_server._RL_LOCK:
            web_server._RL_FORM.clear()
        rid, code = self._issue(email)

        # DB에는 평문 코드가 남지 않는다(해시만 저장)
        row = self._rows("SELECT * FROM password_reset_codes WHERE id = ?", (rid,))[0]
        self.assertEqual(len(row["code_hash"]), 64)
        self.assertNotIn(code, [str(v) for v in row.values()])
        self.assertEqual(row["issued_by"], "admin")
        listed = next(x for x in self.admin_json("/api/admin/password-resets")["requests"] if x["id"] == rid)
        self.assertNotIn("code_hash", listed)
        self.assertNotIn("code", listed)

        r = self._confirm(email, self._wrong(code))
        self.assertEqual((r.status_code, r.json()["detail"]), (400, self.GENERIC_FAIL))
        self.assertEqual(self._confirm(email, code, new_password="12345").status_code, 400)
        self.assertEqual(self._confirm("qa-d-other@example.com", code).status_code, 400)
        self.assertEqual(client.post("/api/auth/login", json={"email": email, "password": "old-pass-1234"}).status_code, 200)

        r = self._confirm(email, code)
        self.assertEqual(r.status_code, 200, r.text[:200])
        self.assertEqual(r.headers.get("cache-control"), "private, no-store")
        # 기존 로그인 토큰·기존 비밀번호는 더 이상 통하지 않고, 새 비밀번호로만 로그인된다
        self.assertFalse(client.get("/api/auth/me", headers={"X-HS-Token": old_token}).json()["logged_in"])
        self.assertEqual(client.post("/api/auth/login", json={"email": email, "password": "old-pass-1234"}).status_code, 401)
        login = client.post("/api/auth/login", json={"email": email, "password": "new-pass-5678"})
        self.assertEqual(login.status_code, 200, login.text[:200])
        me = client.get("/api/auth/me", headers={"X-HS-Token": login.json()["token"]}).json()
        self.assertTrue(me["logged_in"])
        self.assertEqual(me["user"]["email"], email)
        # 한 번 쓴 코드는 다시 쓸 수 없다
        r = self._confirm(email, code, new_password="again-pass-9999")
        self.assertEqual((r.status_code, r.json()["detail"]), (400, self.GENERIC_FAIL))
        self.assertEqual(client.post("/api/auth/login", json={"email": email, "password": "new-pass-5678"}).status_code, 200)
        self.assertEqual(client.post(f"/api/admin/password-resets/{rid}/issue", json={}, headers=self.admin).status_code, 404)

    def test_code_locks_after_five_wrong_attempts(self):
        email = "qa-d-brute@example.com"
        self._register(email, password="old-pass-1234")
        rid, code = self._issue(email)
        for i in range(web_server._PW_RESET_MAX_ATTEMPTS):
            self.assertEqual(self._confirm(email, self._wrong(code)).status_code, 400, i)
        self.assertEqual(self._rows("SELECT attempts FROM password_reset_codes WHERE id = ?", (rid,))[0]["attempts"], 5)
        r = self._confirm(email, code)
        self.assertEqual((r.status_code, r.json()["detail"]), (400, self.GENERIC_FAIL), "5번 틀리면 맞는 코드도 통하지 않아야 한다")
        self.assertEqual(client.post("/api/auth/login", json={"email": email, "password": "old-pass-1234"}).status_code, 200)
        self.assertEqual(client.post(f"/api/admin/password-resets/{rid}/issue", json={}, headers=self.admin).status_code, 409)

    def test_confirm_failures_are_rate_limited_per_ip(self):
        for i in range(10):
            self.assertEqual(self._confirm("qa-d-nobody2@example.com", "123456").status_code, 400, i)
        self.assertEqual(self._confirm("qa-d-nobody2@example.com", "123456").status_code, 429)

    def test_request_rate_limits(self):
        email = "qa-d-flood@example.com"
        self._register(email)
        for _ in range(4):
            self._request(email)
        self.assertEqual(len(self._reset_rows(email)), web_server._PW_RESET_MAX_REQUESTS_HOUR, "회원당 1시간 3건까지만 기록")
        active = [x for x in self._reset_rows(email) if x["expires_at"] > 0]
        self.assertEqual(len(active), 1, "새 요청이 오면 이전 요청은 폐기")
        self._request(email)
        self.assertEqual(client.post("/api/auth/password-reset/request", json={"email": email}).status_code, 429)

    def test_new_request_invalidates_previous_code(self):
        email = "qa-d-supersede@example.com"
        self._register(email, password="old-pass-1234")
        _rid, old_code = self._issue(email)
        self._request(email)
        self.assertEqual(self._confirm(email, old_code).status_code, 400)
        self.assertEqual(client.post("/api/auth/login", json={"email": email, "password": "old-pass-1234"}).status_code, 200)

    def test_mail_flow_sends_code_and_blocks_admin_issue(self):
        email = "qa-d-mail@example.com"
        self._register(email, password="old-pass-1234")
        cfg = {"host": "smtp.example.com", "port": 587, "user": "u", "password": "p", "sender": "no-reply@example.com"}
        with mock.patch.object(web_server, "_smtp_config", return_value=cfg), \
                mock.patch.object(web_server, "_send_reset_mail_async") as send:
            res = self._request(email)
            self.assertTrue(res["mail_configured"])
            self.assertEqual(self._request("qa-d-nobody3@example.com"), res)
            send.assert_called_once()
            _cfg, to, code, rid = send.call_args[0]
            self.assertEqual(to, email)
            self.assertRegex(code, r"^\d{6}$")
            self.assertEqual(self._reset_rows(email)[-1]["issued_by"], "mail")
            self.assertEqual(client.post(f"/api/admin/password-resets/{rid}/issue", json={}, headers=self.admin).status_code, 409)
            self.assertEqual(self._confirm(email, code).status_code, 200)
        self.assertEqual(client.post("/api/auth/login", json={"email": email, "password": "new-pass-5678"}).status_code, 200)

    def test_reset_code_issue_requires_admin(self):
        email = "qa-d-noadmin@example.com"
        self._register(email)
        self._request(email)
        rid = self._reset_rows(email)[-1]["id"]
        self.assertIn(client.post(f"/api/admin/password-resets/{rid}/issue", json={}).status_code, (401, 403))
        self.assertIn(client.get("/api/admin/password-resets").status_code, (401, 403))
        self.assertEqual(self._reset_rows(email)[-1]["code_hash"], "")


# ==================== ep6: 데이터 가드 · 즐겨찾기 서버 동기화 · 팀 맞대결(H2H) · 팀 사이트맵 · 단톡방 요약/iOS 배너/성장 차트 ====================
def _unguarded_connections(path, opener):
    """소스에서 `conn = <opener>` 바로 다음 문장이 try/finally(conn.close()) 가 아닌 곳의 줄 번호 목록."""
    import ast
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    missing = []
    for node in ast.walk(tree):
        for field in ("body", "orelse", "finalbody"):
            body = getattr(node, field, None)
            if not isinstance(body, list):
                continue
            for i, stmt in enumerate(body):
                if isinstance(stmt, ast.Assign) and ast.unparse(stmt) == f"conn = {opener}":
                    nxt = body[i + 1] if i + 1 < len(body) else None
                    if not (isinstance(nxt, ast.Try) and any(ast.unparse(x) == "conn.close()" for x in nxt.finalbody)):
                        missing.append(stmt.lineno)
    return missing


class TestEp6DataGuards(QABase):
    """묶음 1: db.py 연결 반납 안전화 + swarm_video_helper 적재 가드 + 수집기 제외 키워드."""

    def _read(self, name):
        with open(os.path.join(ROOT, name), encoding="utf-8") as f:
            return f.read()

    def test_every_db_connection_is_closed_in_finally(self):
        src = self._read("db.py")
        self.assertGreaterEqual(src.count("conn = get_connection()"), 30)
        self.assertEqual(_unguarded_connections(os.path.join(ROOT, "db.py"), "get_connection()"), [])
        # with closing(get_connection()) 를 쓰는 곳을 빼면 맨몸으로 여는 곳이 없어야 한다
        bare = [ln for ln in src.splitlines() if "get_connection()" in ln and "def get_connection" not in ln
                and "conn = get_connection()" not in ln and "closing(get_connection())" not in ln]
        self.assertEqual(bare, [])

    def test_db_connection_is_returned_when_query_raises(self):
        real_conn = db.get_connection()
        closed = []

        class Boom:
            def execute(self, *a, **k):
                raise RuntimeError("boom")

            def cursor(self):
                return self

            def close(self):
                closed.append(1)
                real_conn.close()

        with mock.patch.object(db, "get_connection", return_value=Boom()):
            with self.assertRaises(RuntimeError):
                db.get_all_games()
        self.assertEqual(closed, [1], "쿼리가 실패해도 연결은 finally 에서 반납되어야 한다")

    def test_swarm_helper_guards_are_wired(self):
        # swarm_video_helper 는 import 시 운영 DATABASE_URL 을 잡으므로 테스트에서는 import 하지 않고 소스만 검사한다.
        self.assertNotIn("swarm_video_helper", sys.modules)
        src = self._read("swarm_video_helper.py")
        self.assertEqual(_unguarded_connections(os.path.join(ROOT, "swarm_video_helper.py"), "db.get_connection()"), [])
        for needle in ("def normalize_team_name", "def team_name_key", "def resolve_canonical_team", "def find_official_event_sources",
                       "def is_official_source", "def is_non_basketball_text", "BLOCKED_OFFICIAL", "SKIPPED_NON_BASKETBALL",
                       "--force-official", "_SQL_NO_OFFICIAL_EVENTS", "load_video_denylist()", "족구", "배구",
                       "resolve_canonical_team(conn, meta[f\"team_{sd}\"], meta[\"category\"])",
                       "official = find_official_event_sources(conn, gid)"):
            self.assertIn(needle, src)
        # 두 큐(SQL) 모두 공식기록 경기를 분석 대상에서 뺀다
        self.assertEqual(src.count('""" + _SQL_NO_OFFICIAL_EVENTS + """'), 2)

    def test_swarm_guard_pure_functions(self):
        # 가드의 순수 함수만 소스에서 떼어 실행한다(모듈 import 없이 → 운영 DB 접속 없음)
        import ast
        src = self._read("swarm_video_helper.py")
        tree = ast.parse(src)
        wanted_funcs = {"is_non_basketball_text", "is_official_source", "normalize_team_name", "team_name_key"}
        wanted_vars = {"_NON_BASKETBALL_RE", "_BASKETBALL_WORD_RE", "_OFFICIAL_SOURCE_RE", "_AI_SOURCE_RE", "_ZERO_WIDTH_RE"}
        picked = [n for n in tree.body
                  if (isinstance(n, ast.FunctionDef) and n.name in wanted_funcs)
                  or (isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") in wanted_vars)]
        self.assertEqual(len(picked), len(wanted_funcs) + len(wanted_vars))
        ns = {"re": re}
        exec(compile(ast.Module(body=picked, type_ignores=[]), "swarm_guards", "exec"), ns)
        self.assertTrue(ns["is_non_basketball_text"]("2025 협회장배 여중부 배구 결승"))
        self.assertTrue(ns["is_non_basketball_text"]("직장인 족구대회", "A", "B"))
        self.assertFalse(ns["is_non_basketball_text"]("협회장배구리시농구대회"))
        self.assertFalse(ns["is_non_basketball_text"]("가족구성원 한마당"))
        self.assertFalse(ns["is_non_basketball_text"](TOUR, TEAM_A, TEAM_B))
        for official in ("KBA 공식기록지", "KSSBF 공식기록지", "KBA i-리그 공식", "KBA공식기록(분석중)"):
            self.assertTrue(ns["is_official_source"](official), official)
        for not_official in ("HoopStat AI 영상분석", "KBA공식+AI매칭", "KBA Live 풀스캔", "", None):
            self.assertFalse(ns["is_official_source"](not_official), not_official)
        self.assertEqual(ns["normalize_team_name"]("  QA　 썬더스​ "), "QA 썬더스")
        self.assertEqual(ns["team_name_key"]("QA 썬더스"), ns["team_name_key"](" QA썬더스 "))
        self.assertNotEqual(ns["team_name_key"](TEAM_A), ns["team_name_key"](TEAM_B))

    def test_collectors_exclude_volleyball_and_jokgu(self):
        for name in ("harvest_wave2_queue.py", "harvest_wave3_queue.py", "harvest_wave4_queue.py", "claude_sprint_analyzer.py",
                     "sync_youtube_api_discovery.py"):
            src = self._read(name)
            self.assertIn("족구", src, name)
            self.assertIn("배구", src, name)
        self.assertIsNotNone(web_server._NOISE_TOUR_RE.search("제3회 직장인 족구대회"))
        self.assertIsNotNone(web_server._NOISE_TOUR_RE.search("도민체전 배구"))
        self.assertIsNone(web_server._NOISE_TOUR_RE.search(TOUR))
        deny = json.loads(self._read("swarm_video_denylist.json"))
        self.assertIn("YfSn3TMQU8A", [d["youtube_id"] for d in deny["youtube_ids"]])


class TestEp6FavoritesSync(BatchDBase):
    """묶음 2: 로그인 회원 즐겨찾기 서버 동기화 API."""

    def _auth(self, email):
        return {"X-HS-Token": self._register(email)["token"]}

    def _put(self, headers, **body):
        return client.put("/api/user/favorites", json=body, headers=headers)

    def test_requires_login(self):
        for r in (client.get("/api/user/favorites"), client.put("/api/user/favorites", json={"players": [1], "teams": []}),
                  client.get("/api/user/favorites", headers={"X-HS-Token": "bad.token"})):
            self.assertEqual(r.status_code, 401)
            self.assertEqual(r.headers.get("cache-control"), "private, no-store")

    def test_empty_then_save_and_load(self):
        h = self._auth("qa-fav-1@example.com")
        r = client.get("/api/user/favorites", headers=h)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers.get("cache-control"), "private, no-store")
        self.assertEqual(r.json(), {"ok": True, "exists": False, "favorites": {"players": [], "teams": []}, "rev": 0, "updated_at": "", "max": 30})
        saved = self._put(h, players=[{"id": IDS["scorer"], "ts": 1700000000000}, IDS["fg"]], teams=[{"name": TEAM_A, "cat": CAT}], base_rev=0)
        self.assertEqual(saved.status_code, 200, saved.text[:200])
        self.assertEqual(saved.headers.get("cache-control"), "private, no-store")
        self.assertEqual(saved.json()["rev"], 1)
        got = client.get("/api/user/favorites", headers=h).json()
        self.assertTrue(got["exists"])
        self.assertEqual(got["rev"], 1)
        self.assertEqual(got["favorites"]["players"], [{"id": IDS["scorer"], "ts": 1700000000000}, {"id": IDS["fg"], "ts": 0}])
        self.assertEqual(got["favorites"]["teams"], [{"name": TEAM_A, "cat": CAT, "ts": 0}])
        self.assertRegex(got["updated_at"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
        # 서버에는 선수 ID·팀명만 저장된다(이름·스탯 스냅샷 없음)
        row = self._rows("SELECT payload FROM user_favorites")[-1]["payload"]
        self.assertNotIn("김득점", row)
        self.assertEqual(set(json.loads(row)), {"players", "teams"})

    def test_payload_is_validated_deduped_and_capped(self):
        h = self._auth("qa-fav-2@example.com")
        dirty_players = [IDS["scorer"], IDS["scorer"], True, False, -5, 0, 2**40, "7", None, {"id": "x"}, {"id": IDS["fg"], "ts": "bad"}, 3.5]
        dirty_teams = [{"name": f"  {TEAM_A}\n "}, {"name": TEAM_A}, {"name": ""}, {"name": 5}, "팀", None,
                       {"name": "가" * 200, "cat": "나" * 200}, {"name": "<script>alert(1)</script>", "cat": 7}]
        r = self._put(h, players=dirty_players, teams=dirty_teams)
        self.assertEqual(r.status_code, 200, r.text[:200])
        fav = r.json()["favorites"]
        self.assertEqual(fav["players"], [{"id": IDS["scorer"], "ts": 0}, {"id": IDS["fg"], "ts": 0}])
        self.assertEqual([t["name"] for t in fav["teams"]], [TEAM_A, "가" * 80, "<script>alert(1)</script>"])
        self.assertEqual(fav["teams"][1]["cat"], "나" * 40)
        self.assertEqual(fav["teams"][2]["cat"], "")
        many = self._put(h, players=list(range(1, 500)), teams=[{"name": f"팀{i}"} for i in range(500)])
        self.assertEqual(many.status_code, 200)
        self.assertEqual((len(many.json()["favorites"]["players"]), len(many.json()["favorites"]["teams"])), (30, 30))
        for bad in ({"players": "all"}, {"teams": {"name": "x"}}, {"players": [], "teams": [], "base_rev": "x"}):
            self.assertEqual(client.put("/api/user/favorites", json=bad, headers=h).status_code, 422, bad)
        huge = client.put("/api/user/favorites", content=json.dumps({"players": [], "teams": [], "pad": "x" * 20000}),
                          headers={**h, "Content-Type": "application/json"})
        self.assertEqual(huge.status_code, 413)

    def test_stale_revision_conflicts_and_returns_server_copy(self):
        h = self._auth("qa-fav-3@example.com")
        self.assertEqual(self._put(h, players=[IDS["scorer"]], teams=[], base_rev=0).json()["rev"], 1)
        self.assertEqual(self._put(h, players=[IDS["scorer"], IDS["fg"]], teams=[], base_rev=1).json()["rev"], 2)
        stale = self._put(h, players=[IDS["three"]], teams=[], base_rev=1)   # 다른 기기가 옛 rev 로 덮어쓰려는 상황
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.headers.get("cache-control"), "private, no-store")
        body = stale.json()
        self.assertFalse(body["ok"])
        self.assertEqual(body["rev"], 2)
        self.assertEqual([p["id"] for p in body["favorites"]["players"]], [IDS["scorer"], IDS["fg"]])
        self.assertEqual(client.get("/api/user/favorites", headers=h).json()["rev"], 2, "충돌한 저장은 반영되면 안 된다")
        # base_rev 없이 보내면 그대로 덮어쓴다(마지막 저장 우선)
        self.assertEqual(self._put(h, players=[], teams=[]).json()["rev"], 3)
        self.assertEqual(client.get("/api/user/favorites", headers=h).json()["favorites"], {"players": [], "teams": []})

    def test_each_member_has_own_list(self):
        a, b = self._auth("qa-fav-a@example.com"), self._auth("qa-fav-b@example.com")
        self._put(a, players=[IDS["scorer"]], teams=[{"name": TEAM_A}])
        self.assertEqual(client.get("/api/user/favorites", headers=b).json()["favorites"], {"players": [], "teams": []})
        self._put(b, players=[IDS["fg"]], teams=[])
        self.assertEqual([p["id"] for p in client.get("/api/user/favorites", headers=a).json()["favorites"]["players"]], [IDS["scorer"]])
        self.assertEqual(len(self._rows("SELECT user_id FROM user_favorites WHERE user_id IN (SELECT id FROM users WHERE email LIKE 'qa-fav-_@example.com')")), 2)

    def test_save_is_rate_limited_per_member(self):
        h = self._auth("qa-fav-rl@example.com")
        codes = [self._put(h, players=[i + 1], teams=[]).status_code for i in range(42)]
        self.assertEqual(codes[:40], [200] * 40)
        self.assertEqual(codes[40:], [429, 429])


class TestEp6TeamH2H(QABase):
    """묶음 3: 라이벌 팀 맞대결 전적 API + 팀 프로필 상대팀 후보."""

    def test_record_from_team_a_side(self):
        data = self.get_json("/api/teams/h2h", team_a=TEAM_A, team_b=TEAM_B, category=CAT)
        self.assertEqual((data["team_a"], data["team_b"], data["category"]), (TEAM_A, TEAM_B, CAT))
        rec = data["record"]
        # 1~3차전 30:25, 4차전 12:8, 친선전 4:0 → TEAM_A 5전 전승
        self.assertEqual((rec["games"], rec["wins"], rec["losses"], rec["draws"]), (5, 5, 0, 0))
        self.assertEqual((rec["record_str"], rec["win_rate"], rec["avg_pts"], rec["avg_allowed"], rec["pt_diff"]), ("5승 0패", 100.0, 21.2, 16.6, 4.6))
        self.assertEqual(data["last_meeting"], "2026-06-01")
        self.assertEqual(data["scorer_games"], 5)

    def test_reversed_side_mirrors_record(self):
        rec = self.get_json("/api/teams/h2h", team_a=TEAM_B, team_b=TEAM_A)["record"]
        self.assertEqual((rec["wins"], rec["losses"], rec["record_str"], rec["win_rate"]), (0, 5, "0승 5패", 0.0))
        self.assertEqual((rec["avg_pts"], rec["avg_allowed"], rec["pt_diff"]), (16.6, 21.2, -4.6))

    def test_recent_games_latest_first_with_youtube(self):
        games = self.get_json("/api/teams/h2h", team_a=TEAM_A, team_b=TEAM_B)["recent_games"]
        self.assertEqual([g["id"] for g in games], [IDS["friendly"]] + list(reversed(IDS["games"])))
        self.assertEqual(games[0]["game_date"], "2026-06-01")
        first = next(g for g in games if g["id"] == IDS["games"][0])
        self.assertEqual((first["opponent"], first["my_score"], first["opp_score"], first["result"]), (TEAM_B, 30, 25, "승"))
        self.assertEqual(first["youtube_id"], "dQw4w9WgXcQ")
        self.assertTrue(first["has_video"])

    def test_top_scorers_use_real_names_and_skip_unknown_jersey(self):
        ts = self.get_json("/api/teams/h2h", team_a=TEAM_A, team_b=TEAM_B)["top_scorers"]
        a, b = ts["team_a"], ts["team_b"]
        self.assertEqual((a[0]["player_id"], a[0]["name_display"], a[0]["pts"], a[0]["games"], a[0]["ppg"]), (IDS["scorer"], "김득점", 48, 4, 12.0))
        self.assertEqual((a[1]["player_id"], a[1]["name_display"], a[1]["pts"]), (IDS["eff"], "이공헌", 18))  # 비공개 플래그여도 실명(Phase 3)
        self.assertEqual((b[0]["player_id"], b[0]["name_display"], b[0]["pts"], b[0]["games"]), (IDS["fg"], "박야투", 32, 4))
        self.assertEqual((b[1]["player_id"], b[1]["name_display"], b[1]["pts"]), (IDS["three"], "최삼점", 27))
        self.assertLessEqual(len(a), 3)
        self.assertNotIn(IDS["unknown"], [p["player_id"] for p in a + b])
        self.assertNotIn(EXTERNAL_SOURCE, json.dumps(ts, ensure_ascii=False))

    def test_official_points_win_over_ai_duplicates_for_same_player(self):
        gid = IDS["games"][1]
        conn = db.get_connection()
        try:
            conn.executemany(
                "INSERT INTO events (game_id, player_id, event_type, points, timestamp_sec, memo, source) VALUES (?, ?, '2점', 2, ?, 'ep6-dup', 'HoopStat AI 영상분석')",
                [(gid, IDS["fg"], 100 + i) for i in range(4)],
            )
            conn.execute("UPDATE events SET source = 'KBA 공식기록지' WHERE game_id = ? AND player_id = ? AND memo <> 'ep6-dup'", (gid, IDS["fg"]))
            conn.commit()
        finally:
            conn.close()
        try:
            out = web_server._h2h_top_scorers(list(IDS["games"]), TEAM_A, TEAM_B)
            top_b = out["team_b"][0]
            self.assertEqual((top_b["player_id"], top_b["pts"]), (IDS["fg"], 32), "공식기록이 있는 선수의 AI 중복 득점은 세지 않는다")
        finally:
            conn = db.get_connection()
            try:
                conn.execute("DELETE FROM events WHERE memo = 'ep6-dup'")
                conn.execute("UPDATE events SET source = '기록지' WHERE game_id = ? AND player_id = ?", (gid, IDS["fg"]))
                conn.commit()
            finally:
                conn.close()

    def test_errors_and_category_filter(self):
        self.assertEqual(client.get("/api/teams/h2h").status_code, 400)
        self.assertEqual(client.get("/api/teams/h2h", params={"team_a": TEAM_A}).status_code, 400)
        self.assertEqual(client.get("/api/teams/h2h", params={"team_a": TEAM_A, "team_b": f" {TEAM_A} "}).status_code, 400)
        self.assertEqual(client.get("/api/teams/h2h", params={"team_a": TEAM_A, "team_b": "QA 없는팀"}).status_code, 404)
        self.assertEqual(client.get("/api/teams/h2h", params={"team_a": TEAM_A, "team_b": "결승_부천하이피"}).status_code, 404)
        other = self.get_json("/api/teams/h2h", team_a=TEAM_A, team_b=TEAM_B, category=BULK_CAT)   # 그 종별로 맞붙은 적 없음
        self.assertEqual((other["record"]["games"], other["recent_games"], other["top_scorers"]), (0, [], {"team_a": [], "team_b": []}))
        never = self.get_json("/api/teams/h2h", team_a=TEAM_A, team_b="QA 벌크")                      # 둘 다 있는 팀이지만 맞대결 없음
        self.assertEqual((never["record"]["games"], never["record"]["record_str"], never["last_meeting"]), (0, "0승 0패", ""))

    def test_ten_minute_cache_and_unknown_teams_are_not_cached(self):
        first = self.get_json("/api/teams/h2h", team_a=TEAM_A, team_b=TEAM_B, category=CAT)
        key = ("team_h2h", TEAM_A, TEAM_B, CAT)
        self.assertEqual(web_server._API_CACHE[key][2], 600.0)
        with mock.patch.object(db, "get_connection", wraps=db.get_connection) as conns:
            self.assertEqual(self.get_json("/api/teams/h2h", team_a=TEAM_A, team_b=TEAM_B, category=CAT), first)
        self.assertEqual(conns.call_count, 0, "10분 캐시 히트 시 DB를 다시 읽으면 안 된다")
        with web_server._CACHE_LOCK:
            web_server._API_CACHE.pop(key, None)
        with mock.patch.object(db, "get_connection", wraps=db.get_connection) as conns:
            self.get_json("/api/teams/h2h", team_a=TEAM_A, team_b=TEAM_B, category=CAT)
        self.assertEqual(conns.call_count, 1, "캐시 미스 시에도 득점자 집계 쿼리 1회만 쓴다")
        before = len(web_server._API_CACHE)
        for i in range(5):
            client.get("/api/teams/h2h", params={"team_a": TEAM_A, "team_b": f"QA 임의팀{i}"})
        self.assertEqual(len(web_server._API_CACHE), before, "없는 팀 조회가 캐시를 불리면 안 된다")
        self.assertIn("public", client.get("/api/teams/h2h", params={"team_a": TEAM_A, "team_b": TEAM_B}).headers["cache-control"])

    def test_profile_lists_opponents_for_dropdown(self):
        prof = self.get_json("/api/teams/profile", team=TEAM_A)
        self.assertEqual(prof["opponents"], [{"name": TEAM_B, "games": 5}])
        self.assertEqual(self.get_json("/api/teams/profile", team=TEAM_B, category=CAT)["opponents"], [{"name": TEAM_A, "games": 5}])
        bulk = self.get_json("/api/teams/profile", team="QA 벌크")["opponents"]
        self.assertEqual(bulk[0]["name"], "QA 벌크B")
        self.assertLessEqual(len(bulk), web_server._TEAM_OPPONENTS_MAX)


class TestEp6TeamSitemap(QABase):
    """묶음 2: /sitemap.xml 에 상위 활성 팀 전용 페이지 URL 포함."""

    def _locs(self):
        r = client.get("/sitemap.xml")
        self.assertEqual(r.status_code, 200)
        return r.text, re.findall(r"<loc>([^<]+)</loc>", r.text)

    def test_team_urls_are_listed_per_category_and_escaped(self):
        from urllib.parse import quote
        from xml.dom import minidom
        text, locs = self._locs()
        minidom.parseString(text.encode("utf-8"))   # & 가 &amp; 로 이스케이프된 올바른 XML 이어야 한다
        base = web_server._SITE_URL
        for team, cat in ((TEAM_A, CAT), (TEAM_B, CAT), ("QA 벌크", BULK_CAT)):
            self.assertIn(f"{base}/?team={quote(team, safe='')}&amp;category={quote(cat, safe='')}", locs, team)
        team_locs = [u for u in locs if "/?team=" in u]
        self.assertEqual(len(team_locs), len(set(team_locs)))
        self.assertLessEqual(len(team_locs), web_server._SITEMAP_MAX_TEAMS)
        self.assertNotIn(" ", "".join(team_locs))
        # 기존 URL(홈·경기·선수)은 그대로
        self.assertIn(f"{base}/?game_id={IDS['games'][0]}", locs)
        self.assertIn(f"{base}/?player_id={IDS['scorer']}", locs)

    def test_team_urls_resolve_to_team_pages(self):
        from html import unescape
        from urllib.parse import parse_qs, urlsplit
        _text, locs = self._locs()
        for loc in [u for u in locs if "/?team=" in u][:4]:
            qs = parse_qs(urlsplit(unescape(loc)).query)
            prof = self.get_json("/api/teams/profile", team=qs["team"][0], category=qs["category"][0])
            self.assertGreaterEqual(prof["record"]["games"], web_server._SITEMAP_TEAM_MIN_GAMES)

    def test_small_and_malformed_teams_are_excluded(self):
        games = web_server._get_all_games_base()
        fake = [
            {"id": 880001, "game_date": "2026-07-01", "category": CAT, "team_a": "QA 한경기팀", "team_b": TEAM_A, "score_a": 10, "score_b": 20},
            {"id": 880002, "game_date": "2026-07-02", "category": CAT, "team_a": "결승_부천하이피", "team_b": TEAM_A, "score_a": 10, "score_b": 20},
            {"id": 880003, "game_date": "2026-07-03", "category": CAT, "team_a": "결승_부천하이피", "team_b": TEAM_B, "score_a": 10, "score_b": 20},
            {"id": 880004, "game_date": "2026-07-04", "category": CAT, "team_a": "결승_부천하이피", "team_b": TEAM_B, "score_a": 10, "score_b": 20},
            {"id": 880005, "game_date": "2999-01-01", "category": CAT, "team_a": "QA 예정팀", "team_b": TEAM_B, "score_a": 0, "score_b": 0},
            {"id": 880006, "game_date": "2999-01-02", "category": CAT, "team_a": "QA 예정팀", "team_b": TEAM_B, "score_a": 0, "score_b": 0},
            {"id": 880007, "game_date": "2999-01-03", "category": CAT, "team_a": "QA 예정팀", "team_b": TEAM_B, "score_a": 0, "score_b": 0},
        ]
        with mock.patch.object(web_server, "_get_all_games_base", return_value=list(games) + fake):
            urls = [u[0] for u in web_server._sitemap_team_urls(web_server._kst_today_str())]
        with web_server._CACHE_LOCK:
            web_server._API_CACHE.pop("__team_index__", None)   # 가짜 경기가 섞인 팀 인덱스를 남기지 않는다
        joined = "\n".join(urls)
        self.assertIn("team=QA%20%EC%8D%AC%EB%8D%94%EC%8A%A4", joined)            # QA 썬더스
        for hidden in ("한경기팀", "부천하이피", "예정팀"):
            from urllib.parse import quote
            self.assertNotIn(quote(hidden, safe=""), joined, hidden)


class TestEp6Frontend(QABase):
    """묶음 2·3: 단톡방 요약 복사 · iOS 홈 화면 추가 배너 · 즐겨찾기 동기화 · 맞대결 UI · 성장 추이 차트 프론트 배선."""

    def _read(self, name):
        with open(os.path.join(ROOT, "web_static", name), encoding="utf-8") as f:
            return f.read()

    def test_index_cache_version_ep6(self):
        html = self._read("index.html")
        self.assertEqual(set(re.findall(r'/static/(?:app\.js|styles\.css)\?v=([0-9A-Za-z]+)', html)), {"20261225w2"})
        home = client.get("/").text
        self.assertIn("app.js?v=20261225w2", home)
        self.assertIn("styles.css?v=20261225w2", home)

    def test_index_markup(self):
        html = self._read("index.html")
        for needle in ('id="btn-copy-game-summary" data-hs-act="copyGameSummary"', 'id="btn-copy-player-summary" data-hs-act="copyPlayerSummary"',
                       "📋 단톡방 요약 복사", 'id="ios-a2hs-banner" hidden', "📲 홈 화면에 추가", "공유 버튼(□↑) → '홈 화면에 추가'",
                       'data-hs-act="iosA2hsNever"', "다시 보지 않기", 'data-hs-act="iosA2hsClose"',
                       'id="player-trend-card" hidden', 'id="player-trend-mount"', "최근 10경기 득점 · 공헌도(EFF) 성장 추이"):
            self.assertIn(needle, html)
        self.assertEqual(html.count("📋 단톡방 요약 복사"), 2)
        # 새 버튼은 인라인 onclick 없이 허용 목록(data-hs-act)으로만 동작한다
        for btn in re.findall(r'<button[^>]*data-hs-act="(?:copyGameSummary|copyPlayerSummary|iosA2hsNever|iosA2hsClose)"[^>]*>', html):
            self.assertNotIn("onclick", btn)

    def test_kakao_sheet_wiring(self):
        html, js = self._read("index.html"), self._read("app.js")
        for key in ("kakao-sheet", "kakao-preview", "kakao-link", "kakao-image", "kakao-text"):
            self.assertIn(f'id="{key}"', html)
            self.assertIn(f"getElementById('{key}')", js)
        for kind in ("game", "team", "player"):
            self.assertIn(f"openKakaoSheet('{kind}')", js)
            self.assertIn(f"/api/og/{kind}", js)
        for token in ("/api/config/public", "https://t1.kakaocdn.net/kakao_js_sdk/2.7.4/kakao.min.js",
                      "Kakao.Share.sendDefault", "imageWidth: 1200, imageHeight: 630", "영상·기록 바로 보기",
                      "copyTextSafe(url)", "files: [pngFile]", "navigator.share(payload)", "a.download = pngFile.name",
                      "_copyKakaoSummary(summary)", "카톡에 붙여넣으면 큰 이미지 링크카드로 표시돼요!"):
            self.assertIn(token, js)

    def test_kakao_summary_wiring(self):
        js = self._read("app.js")
        for needle in ("function buildGameKakaoSummary", "function buildPlayerKakaoSummary", "HS_ACTIONS.copyGameSummary", "HS_ACTIONS.copyPlayerSummary",
                       "STATE.currentGameData = data;", "▶ 영상 보기: https://${SHARE_SITE_HOST}/?game_id=${Number(g.id)}",
                       "▶ 영상 보기: https://${SHARE_SITE_HOST}/?player_id=${Number(p.player_id)}", "const SHARE_SITE_HOST = 'hoopstat.web.app';",
                       "copyTextSafe(text)", "단톡방 요약이 복사되었습니다", "⭐ 주요 선수"):
            self.assertIn(needle, js)
        # 요약은 순수 텍스트다: HTML 이스케이프(esc)를 거치면 &amp; 가 그대로 복사된다
        body = js.split("function buildGameKakaoSummary")[1].split("async function _copyKakaoSummary")[0]
        self.assertNotIn("esc(", body)

    def test_ios_banner_wiring(self):
        js, css = self._read("app.js"), self._read("styles.css")
        for needle in ("/iPhone|iPad|iPod/", "navigator.maxTouchPoints", "window.navigator.standalone === true", "(display-mode: standalone)",
                       "const IOS_A2HS_KEY = 'hs_ios_a2hs_hide';", "localStorage.setItem(IOS_A2HS_KEY, '1')", "function initIosA2hsBanner",
                       "HS_ACTIONS.iosA2hsClose", "HS_ACTIONS.iosA2hsNever", "KAKAOTALK", "Safari로 열기",
                       "!hsIsIosDevice() || hsIsStandalone() || hsIosA2hsHidden()"):
            self.assertIn(needle, js)
        for needle in (".ios-a2hs {", ".ios-a2hs[hidden] { display: none; }", "safe-area-inset-bottom"):
            self.assertIn(needle, css)

    def test_favorites_sync_wiring(self):
        js = self._read("app.js")
        for needle in ("'/api/user/favorites'", "method: 'PUT'", "'X-HS-Token': a.tok", "async function favSyncOnLogin", "function favPushNow",
                       "function favMergeLists", "function favMarkDirty", "function favOnLogout", "const FAV_OWNER_KEY = 'hs_fav_owner';",
                       "base_rev:", "r.status === 409", "keepalive: Boolean(opts.keepalive)", "window.addEventListener('pagehide'",
                       "if (owner && owner !== a.uid) next = _favFromServer(d.favorites, { players: [], teams: [] });"):
            self.assertIn(needle, js)
        self.assertGreaterEqual(js.count("favSyncOnLogin();"), 3)   # 세션 복원 · 로그인 · 회원가입
        self.assertIn("function logoutUser() {\n  favOnLogout();\n  localStorage.removeItem('hs_auth_token');", js.replace("\r\n", "\n"))
        self.assertIn("const saved = favSave();\n  favMarkDirty();", js.replace("\r\n", "\n"))
        # 서버로 보내는 것은 ID·팀명뿐(이름·스탯 스냅샷은 보내지 않는다)
        push = js.split("function favPushNow")[1].split("async function favSyncOnLogin")[0]
        self.assertIn("players: fav.players.map(x => ({ id: x.id, ts: Number(x.ts) || 0 }))", push)
        self.assertNotIn("x.ppg", push)

    def test_team_h2h_wiring(self):
        js, css = self._read("app.js"), self._read("styles.css")
        for needle in ("⚔️ 상대팀 맞대결 전적 비교", "function teamH2hCardHtml", "${teamH2hCardHtml(t)}", "async function loadTeamH2H",
                       "/api/teams/h2h?team_a=${encodeURIComponent(t.team_name)}&team_b=${encodeURIComponent(opp)}", 'id="h2h-select"',
                       'id="h2h-search"', '<datalist id="h2h-datalist">', 'data-hs-act="h2hSearch"', "HS_ACTIONS.h2hSearch",
                       "e.target.id !== 'h2h-select'", "맞대결 최다 득점", "function teamGameRowHtml",
                       '<option value="${esc(o.name)}">${esc(o.name)} (${nz(o.games)}경기)</option>'):
            self.assertIn(needle, js)
        for needle in (".h2h-controls", ".h2h-record", ".h2h-scorer-grid"):
            self.assertIn(needle, css)

    def test_player_trend_chart_wiring(self):
        js, css = self._read("app.js"), self._read("styles.css")
        for needle in ("function renderPlayerTrendChart", "function playerTrendSeries", "const TREND_MAX_GAMES = 10;",
                       "(gameLog || []).slice(0, TREND_MAX_GAMES).reverse()", "STATE.currentPlayerData.game_log", '<svg class="trend-svg" viewBox="0 0 ${W} ${H}"',
                       'preserveAspectRatio="xMidYMid meet"', "if (rows.length < 2) { card.hidden = true;", "window.innerWidth < 560",
                       'stroke-dasharray="6 4"', '<table class="sr-only">'):
            self.assertIn(needle, js)
        # 차트는 이미 받은 경기 로그만 쓴다(추가 API 호출 없음)
        chart = js.split("function playerTrendSeries")[1].split("/* ==================== Wave 2:")[0]   # 뒤에 붙은 Wave 2 구역(시즌 결산 API 호출)은 제외
        self.assertNotIn("apiGet(", chart)
        self.assertNotIn("fetch(", chart)
        self.assertIn("renderPlayerTrendChart();", js.split("function renderPlayerGameLog() {")[1][:200])
        for needle in (".trend-svg { display: block; width: 100%; height: auto;", ".trend-key.eff", ".sr-only"):
            self.assertIn(needle, css)
        # 차트에 쓰는 경기 로그 필드가 선수 상세 API 에 실제로 있다
        log = self.get_json(f"/api/players/{IDS['scorer']}")["game_log"]
        self.assertEqual(len(log), 4)
        self.assertEqual([g["game_date"] for g in log], sorted((g["game_date"] for g in log), reverse=True))   # 최신순 → 차트가 뒤집어 그린다
        for g in log:
            for field in ("game_date", "opponent", "result_str", "total_pts", "eff"):
                self.assertIn(field, g)
            self.assertIsInstance(g["total_pts"], (int, float))
            self.assertIsInstance(g["eff"], (int, float))


class TestEp6DeployVerifier(QABase):
    """묶음 4: verify_live_deploy.py 가 이 서버를 그대로 통과하는지(HTTP 대신 TestClient 로 연결) + 배포 프롬프트 문서."""

    def _run(self, expect_version="20261225w2"):
        import contextlib
        import io
        import verify_live_deploy as v

        def fake_fetch(base, path, timeout, retries=2):
            r = client.get(path, headers=v.HEADERS)
            return v.Resp(r.status_code, dict(r.headers.items()), r.content, 1)

        buf = io.StringIO()
        with mock.patch.object(v, "fetch", side_effect=fake_fetch), contextlib.redirect_stdout(buf):
            code = v.run("http://testserver", expect_version, 5.0, v._Color(False))
        return code, buf.getvalue()

    def test_passes_against_this_build(self):
        code, out = self._run()
        self.assertEqual(code, 0, out)
        self.assertNotIn("FAIL", out)
        self.assertNotIn("WARN", out)
        for needle in ("GET /  (홈)", "GET /admin", "GET /signup", "GET /login", "GET /privacy", "GET /terms", "GET /request-removal",
                       "GET /manifest.json", "GET /sw.js", "GET /sitemap.xml", "GET /api/og/default.png  (PNG 시그니처)",
                       "GET /api/rankings/players", "GET /api/rankings/teams", "GET /api/teams/profile", "GET /api/teams/h2h",
                       "GET /docs  (API 문서 비공개 → 404)", "/api/auth/me 응답 no-store", "GET /api/user/favorites  (비로그인 → 401)",
                       "배포 검증 통과"):
            self.assertIn(needle, out)

    def test_fails_on_wrong_cache_version(self):
        code, out = self._run(expect_version="19990101zz9")
        self.assertEqual(code, 1)
        self.assertIn("배포 검증 실패", out)
        self.assertIn("정적 자산 캐시 버전 19990101zz9", out)

    def test_deploy_prompt_document(self):
        with open(os.path.join(ROOT, "docs", "cloud_run_deploy_prompt.md"), encoding="utf-8") as f:
            doc = f.read()
        for needle in ("git pull origin main", "gcloud run deploy hoopstat-web --source .", "asia-northeast3", "pillow", "HOOPSTAT_ADMIN_PIN",
                       "HOOPSTAT_AUTH_SECRET", "--update-env-vars", "python verify_live_deploy.py", "update-traffic", "20261225w2"):
            self.assertIn(needle, doc)
        self.assertNotIn("postgresql://", doc)   # 접속 문자열·비밀값을 문서에 적지 않는다


# ==================== fp7: 선수 상세 0.1초화(서버 2분 캐시·DB 다이어트·경량 응답) · (중복백넘버) 표기 · 유튜브 지연 로딩 ====================
class TestFp7PlayerDetailCache(BatchDBase):
    """GET /api/players/{id}: 2분 TTL LRU 캐시 + 피드백/수정 시 무효화 + 연결 1개 + lite 경량 응답."""

    def setUp(self):
        super().setUp()
        web_server._player_detail_cache_clear()

    def _get(self, pid, **params):
        r = client.get(f"/api/players/{pid}", params=params or None)
        self.assertEqual(r.status_code, 200, r.text[:300])
        return r

    def test_second_call_is_cache_hit_without_db(self):
        pid = IDS["scorer"]
        first = self._get(pid)
        self.assertEqual(first.headers.get("x-hs-cache"), "MISS")
        with mock.patch.object(db, "get_connection", wraps=db.get_connection) as conns:
            second = self._get(pid)
        self.assertEqual(second.headers.get("x-hs-cache"), "HIT")
        self.assertEqual(conns.call_count, 0, "캐시 히트는 DB를 조회하지 않는다")
        self.assertEqual(second.content, first.content)
        self.assertIn("application/json", second.headers["content-type"])
        self.assertIn("public", second.headers.get("cache-control", ""))   # 공개 API CDN 헤더 유지
        self.assertEqual(web_server._PLAYER_DETAIL_TTL_SEC, 120.0)

    def test_miss_uses_at_most_two_connections(self):
        pid = IDS["scorer"]
        self._get(pid)  # 선수 요약 맵·또래 인덱스 예열
        web_server._player_detail_cache_clear()
        with mock.patch.object(db, "get_connection", wraps=db.get_connection) as conns:
            r = self._get(pid)
        self.assertEqual(r.headers.get("x-hs-cache"), "MISS")
        self.assertLessEqual(conns.call_count, 2, "선수 상세는 DB 연결 1~2개로 묶어 조회한다(예전 8개)")
        self.assertEqual(len(r.json()["game_log"]), 4)
        self.assertEqual(len(r.json()["season_history"]), 1)

    def test_ttl_expiry_and_lru_eviction(self):
        pid = IDS["scorer"]
        self._get(pid)
        with mock.patch.object(web_server, "_PLAYER_DETAIL_TTL_SEC", 0.0):
            self.assertEqual(self._get(pid).headers.get("x-hs-cache"), "MISS")   # 만료된 항목은 다시 계산
        with mock.patch.object(web_server, "_PLAYER_DETAIL_MAX_KEYS", 2):
            for key in ("scorer", "eff", "fg"):
                self._get(IDS[key])
            self.assertEqual(len(web_server._PLAYER_DETAIL_CACHE), 2)
            self.assertNotIn((IDS["scorer"], None, False), web_server._PLAYER_DETAIL_CACHE)   # 가장 오래 안 쓰인 선수부터 축출
        self.assertEqual(web_server._PLAYER_DETAIL_BYTES[0], sum(len(v[1]) for v in web_server._PLAYER_DETAIL_CACHE.values()))

    def test_honeypot_and_missing_player_are_not_cached(self):
        canary = next(iter(web_server._CANARY_PLAYER_IDS))
        self.assertEqual(client.get(f"/api/players/{canary}").status_code, 200)
        self.assertEqual(client.get("/api/players/99999999").status_code, 404)
        self.assertEqual(len(web_server._PLAYER_DETAIL_CACHE), 0)

    def test_lite_drops_duplicate_shot_events_and_legacy_is_unchanged(self):
        pid = IDS["scorer"]
        legacy = self._get(pid).json()
        lite_r = self._get(pid, lite=1)
        lite = lite_r.json()
        self.assertIn("all_events_for_shot", legacy)                 # 기존 클라이언트 호환
        self.assertEqual(len(legacy["all_events_for_shot"]), len(legacy["events"]))
        self.assertNotIn("has_location", legacy["events"][0])
        self.assertNotIn("all_events_for_shot", lite)                # 새 프론트: 중복 전송 제거
        self.assertEqual([e["id"] for e in lite["events"]], [e["id"] for e in legacy["events"]])
        self.assertEqual({e["id"]: e["has_location"] for e in lite["events"]},
                         {e["id"]: e["has_location"] for e in legacy["all_events_for_shot"]})
        self.assertTrue(any(e["has_location"] for e in lite["events"]))
        self.assertLess(len(lite_r.content), len(self._get(pid).content) * 0.7, "lite 응답이 충분히 가벼워야 한다")
        self.assertEqual(lite["player"], legacy["player"])
        # 경기 필터가 걸리면 events 가 일부뿐이므로 샷 차트용 전체 장면을 계속 내려준다
        one_game = self._get(pid, lite=1, game_id=IDS["games"][0]).json()
        self.assertEqual(len(one_game["events"]), 14)
        self.assertEqual(len(one_game["all_events_for_shot"]), 56)
        self.assertNotIn("gemini", lite_r.text.lower())               # 외부 AI 이름 정규화는 캐시된 응답에도 유지

    def test_feedback_invalidates_only_that_player(self):
        scorer, other = IDS["scorer"], IDS["fg"]
        ev_id = self._rows("SELECT MIN(id) AS i FROM events WHERE player_id = ? AND timestamp_sec > 0", (scorer,))[0]["i"]
        try:
            for pid in (scorer, other):
                self._get(pid); self._get(pid, lite=1)
            self._get(scorer, lite=1, game_id=IDS["games"][0])
            self.assertEqual(len(web_server._PLAYER_DETAIL_CACHE), 5)
            r = client.post(f"/api/events/{ev_id}/feedback", json={"comment": "fp7 무효화 확인", "tag": "👍 굿플레이"}, headers=self.admin)
            self.assertEqual(r.status_code, 200, r.text[:200])
            keys = set(web_server._PLAYER_DETAIL_CACHE)
            self.assertEqual({k[0] for k in keys}, {other}, "피드백이 달린 선수의 모든 변형 키만 지워진다")
            self.assertEqual(len(keys), 2)
            after = self._get(scorer, lite=1)
            self.assertEqual(after.headers.get("x-hs-cache"), "MISS")
            fbs = next(e for e in after.json()["events"] if e["id"] == ev_id)["feedbacks"]
            self.assertEqual([f["comment"] for f in fbs], ["fp7 무효화 확인"])
            self.assertEqual(self._get(other).headers.get("x-hs-cache"), "HIT")
        finally:
            conn = db.get_connection()
            try:
                conn.execute("DELETE FROM coach_feedbacks WHERE comment = 'fp7 무효화 확인'")
                conn.commit()
            finally:
                conn.close()
            web_server._player_detail_cache_clear()

    def test_admin_edits_and_cache_refresh_clear_detail_cache(self):
        pid = IDS["rookie"]
        self._get(pid)
        r = client.post(f"/api/admin/players/{pid}", json={"real_name": "정신입", "is_name_public": True}, headers=self.admin)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(web_server._PLAYER_DETAIL_CACHE), 0, "관리자 이름·등번호 수정은 선수 상세 캐시를 비운다")
        self.assertEqual(self._get(pid).headers.get("x-hs-cache"), "MISS")
        self.assertEqual(client.post("/api/admin/cache/refresh", headers=self.admin).status_code, 200)
        self.assertEqual(len(web_server._PLAYER_DETAIL_CACHE), 0, "관리자 '라이브 캐시 갱신'도 선수 상세 캐시를 비운다")
        self._get(pid)
        web_server._cache_clear()   # 등번호 정정 승인·병합 승인 등이 부르는 공용 무효화
        self.assertEqual(len(web_server._PLAYER_DETAIL_CACHE), 0)

    def test_stale_result_is_not_stored_after_invalidation(self):
        gen = web_server._player_detail_gen()
        web_server._player_detail_invalidate(IDS["scorer"])           # 계산 도중 무효화가 끼어든 상황
        self.assertFalse(web_server._player_detail_cache_set((IDS["scorer"], None, False), b"{}", gen))
        self.assertEqual(len(web_server._PLAYER_DETAIL_CACHE), 0)
        self.assertTrue(web_server._player_detail_cache_set((IDS["scorer"], None, False), b"{}", web_server._player_detail_gen()))
        web_server._player_detail_cache_clear()

    def test_fresh_param_bypasses_cache_read(self):
        pid = IDS["scorer"]
        self._get(pid, lite=1)
        self.assertEqual(self._get(pid, lite=1, fresh=1).headers.get("x-hs-cache"), "MISS")
        self.assertEqual(self._get(pid, lite=1).headers.get("x-hs-cache"), "HIT")

    def test_official_records_use_where_clause(self):
        conn = db.get_connection()
        try:
            conn.executemany(
                "INSERT INTO official_records (source, league_name, stage, category, team_name, jersey_no, player_name, games, pts, reb, ast, stl)"
                " VALUES ('fp7-qa', 'QA 공식리그', '예선', ?, ?, '1', ?, 2, 20, 6, 4, 2)",
                [(CAT, "QA썬더스", "김득점"), (CAT, "다른팀", "김득점"), (CAT, TEAM_A, "다른선수")],
            )
            conn.commit()
        finally:
            conn.close()
        try:
            with mock.patch.object(db, "get_official_records", wraps=db.get_official_records) as off:
                data = self._get(IDS["scorer"], lite=1).json()
            self.assertEqual(off.call_args.kwargs.get("player_name"), "김득점")
            self.assertEqual([(o["team_name"], o["pts"], o["ppg"]) for o in data["official_records"]], [("QA썬더스", 20, 10.0)])
            self.assertEqual(len(db.get_official_records(player_name="김득점")), 2)   # 이름 조건은 SQL WHERE
            self.assertEqual(len(db.get_official_records(team_filter=TEAM_A)), 1)
            self.assertEqual(len(db.get_official_records()), 3)
            with open(os.path.join(ROOT, "db.py"), encoding="utf-8") as f:
                src = f.read()
            self.assertNotIn('"SELECT * FROM official_records ORDER BY team_name, pts DESC"', src)   # 전체 풀스캔 제거
            self.assertEqual(src.count('SELECT * FROM players WHERE id = ?", (player_id,)).fetchone()'), 0)   # 안 쓰던 선조회 제거
        finally:
            conn = db.get_connection()
            try:
                conn.execute("DELETE FROM official_records WHERE source = 'fp7-qa'")
                conn.commit()
            finally:
                conn.close()
            web_server._player_detail_cache_clear()

    def test_indexes_defined_for_sqlite_and_cloud_sql(self):
        names = ("idx_game_videos_game_id", "idx_coach_feedbacks_event_id", "idx_official_records_player_name")
        have = {r["name"] for r in self._rows("SELECT name FROM sqlite_master WHERE type = 'index'")}
        with open(os.path.join(ROOT, "migrate_sqlite_to_pg.py"), encoding="utf-8") as f:
            mig = f.read()
        for n in names:
            self.assertIn(n, have)
            self.assertIn(f"CREATE INDEX IF NOT EXISTS {n} ON ", mig)

    def test_warm_loop_swaps_without_emptying_cache(self):
        self._get(IDS["scorer"])
        old_map = web_server._get_player_stats_map_base()
        old_games = web_server._get_all_games_base()
        seen_missing = []
        real_set = web_server._cache_set

        def spy_set(key, val, ttl=None):
            # 새 값이 들어오는 순간에도 옛 값이 캐시에 그대로 있어야 한다(= 먼저 비우지 않는다)
            if key in ("__base_player_map__", "__base_games__"):
                seen_missing.append(key not in web_server._API_CACHE)
            return real_set(key, val, ttl)

        with mock.patch.object(web_server, "_WARM_PLAYER_MAP_MAX_AGE_SEC", 10 ** 9), \
                mock.patch.object(web_server, "_WARM_CORE_MAX_AGE_SEC", 10 ** 9):
            self.assertEqual(web_server._soft_refresh_tick(), {"core": False, "player_map": False})
            self.assertIs(web_server._get_player_stats_map_base(), old_map)       # 아직 젊으면 건드리지 않는다
        with mock.patch.object(web_server, "_WARM_PLAYER_MAP_MAX_AGE_SEC", -1.0), \
                mock.patch.object(web_server, "_WARM_CORE_MAX_AGE_SEC", -1.0), \
                mock.patch.object(web_server, "_cache_set", side_effect=spy_set):
            self.assertEqual(web_server._soft_refresh_tick(), {"core": True, "player_map": True})
        self.assertEqual(seen_missing, [False, False], "교체 방식: 갱신 중에도 옛 값이 계속 서비스된다")
        new_map = web_server._get_player_stats_map_base()
        self.assertIsNot(new_map, old_map)
        self.assertIsNot(web_server._get_all_games_base(), old_games)
        self.assertEqual(set(new_map), set(old_map))
        self.assertIs(web_server._cache_get("__peer_index__")[0], new_map)        # 인덱스도 이어서 예열
        self.assertEqual(getattr(web_server._CACHE_TLS, "bypass", frozenset()), frozenset())
        self.assertLess(web_server._WARM_PLAYER_MAP_MAX_AGE_SEC + web_server._WARM_TICK_SEC, web_server._CACHE_TTL_SEC)   # 30분 만료 전에 반드시 갱신
        with open(os.path.join(ROOT, "web_server.py"), encoding="utf-8") as f:
            self.assertNotIn("_API_CACHE.pop(k, None)", f.read())


class TestFp7DupJersey(BatchDBase):
    """같은 팀·종별·등번호인데 실명이 다른 선수: DB는 두 번째 선수만 'N (중복백넘버)', 화면은 둘 다 '#N 이름 (중복백넘버)'."""

    TEAM = "QA 중복백넘버팀"
    OPP = "QA 중복상대팀"
    DCAT = "QA중복부"

    @classmethod
    def setUpClass(cls):
        conn = db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute("INSERT OR IGNORE INTO teams (team_name, region_sido, region_sigungu, category) VALUES (?, '서울특별시', '성북구', ?)", (cls.TEAM, cls.DCAT))

            def add_player(team, jersey, name):
                cur.execute("INSERT INTO players (team_name, jersey_no, real_name, is_name_public, home_category) VALUES (?, ?, ?, 1, ?)",
                            (team, jersey, name, cls.DCAT))
                return cur.lastrowid

            cls.first = add_player(cls.TEAM, "7", "홍길동")
            cls.second = add_player(cls.TEAM, "7 (중복백넘버)", "김철수")     # UNIQUE(team_name, home_category, jersey_no) 를 깨지 않는다
            cls.normal = add_player(cls.TEAM, "8", "보통이")
            cls.opp = add_player(cls.OPP, "7", "상대편")                     # 다른 팀의 같은 번호는 중복이 아니다
            cur.execute("INSERT INTO games (tournament, game_date, category, team_a, team_b, youtube_url, youtube_id, created_at) "
                        "VALUES ('QA 중복백넘버컵', '2026-08-01', ?, ?, ?, '', '', '2026-08-01 09:00:00')", (cls.DCAT, cls.TEAM, cls.OPP))
            cls.gid = cur.lastrowid
            for pid, n in ((cls.first, 5), (cls.second, 2), (cls.normal, 1), (cls.opp, 3)):
                cur.executemany("INSERT INTO events (game_id, player_id, event_type, points, timestamp_sec, memo, source) VALUES (?, ?, '2점', 2, 0, '', '기록지')",
                                [(cls.gid, pid)] * n)
            conn.commit()
        finally:
            conn.close()
        web_server._cache_clear()

    @classmethod
    def tearDownClass(cls):
        conn = db.get_connection()
        try:
            ids = (cls.first, cls.second, cls.normal, cls.opp)
            conn.execute("DELETE FROM events WHERE game_id = ?", (cls.gid,))
            conn.execute("DELETE FROM game_videos WHERE game_id = ?", (cls.gid,))
            conn.execute("DELETE FROM games WHERE id = ?", (cls.gid,))
            conn.execute(f"DELETE FROM player_affiliations WHERE player_id IN ({','.join('?' * 4)})", ids)
            conn.execute(f"DELETE FROM players WHERE id IN ({','.join('?' * 4)})", ids)
            conn.execute("DELETE FROM teams WHERE team_name IN (?, ?)", (cls.TEAM, cls.OPP))
            conn.commit()
        finally:
            conn.close()
        web_server._cache_clear()

    def test_split_helper(self):
        self.assertEqual(web_server._split_dup_jersey("1 (중복백넘버)"), ("1", True))
        self.assertEqual(web_server._split_dup_jersey("23(중복백넘버2)"), ("23", True))
        self.assertEqual(web_server._split_dup_jersey("1"), ("1", False))
        self.assertEqual(web_server._split_dup_jersey("미상"), ("미상", False))
        self.assertEqual(web_server._split_dup_jersey(None), ("", False))

    def test_db_keeps_both_players_and_unique_constraint(self):
        rows = self._rows("SELECT id, jersey_no, real_name FROM players WHERE team_name = ? ORDER BY id", (self.TEAM,))
        self.assertEqual([(r["jersey_no"], r["real_name"]) for r in rows], [("7", "홍길동"), ("7 (중복백넘버)", "김철수"), ("8", "보통이")])
        self.assertEqual(web_server._dup_jersey_player_ids(), frozenset({self.first, self.second}))
        conn = db.get_connection()
        try:
            with self.assertRaises(Exception):   # 같은 팀·종별·등번호를 그대로 한 명 더 넣는 것은 여전히 막힌다
                conn.execute("INSERT INTO players (team_name, jersey_no, real_name, is_name_public, home_category) VALUES (?, '7', '또다른', 1, ?)",
                             (self.TEAM, self.DCAT))
            conn.rollback()
        finally:
            conn.close()

    def test_player_detail_shows_both_with_marker_and_separate_stats(self):
        for pid, name, pts in ((self.first, "홍길동", 10), (self.second, "김철수", 4)):
            p = self.get_json(f"/api/players/{pid}", lite=1)["player"]
            self.assertEqual(p["jersey_no"], "7")
            self.assertTrue(p["jersey_dup"])
            self.assertEqual(p["name_display"], f"{name} (중복백넘버)")
            self.assertEqual(p["name_plain"], name)
            self.assertEqual(p["real_name"], name)          # 실명 원본은 건드리지 않는다
            self.assertEqual(p["total_pts"], pts)           # 두 선수 기록은 합쳐지지 않는다
        normal = self.get_json(f"/api/players/{self.normal}")["player"]
        self.assertEqual((normal["jersey_no"], normal["name_display"]), ("8", "보통이"))
        self.assertNotIn("jersey_dup", normal)
        opp = self.get_json(f"/api/players/{self.opp}")["player"]
        self.assertEqual((opp["jersey_no"], opp["name_display"]), ("7", "상대편"))
        self.assertNotIn("jersey_dup", opp)

    def test_box_score_and_roster_render_marker(self):
        box = self.get_json(f"/api/games/{self.gid}")
        by_id = {p["player_id"]: p for p in box["team_a_players"] + box["team_b_players"]}
        for pid, name in ((self.first, "홍길동"), (self.second, "김철수")):
            self.assertEqual(by_id[pid]["jersey_no"], "7")
            self.assertEqual(by_id[pid]["name_display"], f"{name} (중복백넘버)")
            self.assertEqual(by_id[pid]["player_label"], f"#7 {name} (중복백넘버)")
        self.assertEqual(by_id[self.normal]["player_label"], "#8 보통이")
        self.assertEqual(by_id[self.opp]["name_display"], "상대편")
        roster = self.get_json("/api/teams/roster", team_name=self.TEAM, category=self.DCAT)["players"]
        self.assertEqual(sorted((p["jersey_no"], p["name_display"]) for p in roster),
                         [("7", "김철수 (중복백넘버)"), ("7", "홍길동 (중복백넘버)"), ("8", "보통이")])

    def test_apply_is_idempotent(self):
        p = {"player_id": self.second, "team_name": self.TEAM, "jersey_no": "7 (중복백넘버)", "real_name": "김철수",
             "is_name_public": 1, "name_display": "김철수", "player_label": "#7 (중복백넘버) 김철수"}
        once = dict(web_server._apply_real_name(p))
        twice = dict(web_server._apply_real_name(p))
        self.assertEqual(once, twice)
        self.assertEqual((twice["jersey_no"], twice["name_display"], twice["player_label"]), ("7", "김철수 (중복백넘버)", "#7 김철수 (중복백넘버)"))

    def test_admin_can_edit_name_without_touching_marker_jersey(self):
        r = client.post(f"/api/admin/players/{self.second}", json={"jersey_no": "7 (중복백넘버)", "real_name": "김철수", "is_name_public": True},
                        headers=self.admin)
        self.assertEqual(r.status_code, 200, r.text[:200])
        self.assertFalse(r.json()["jersey_changed"])
        # 원번호로 되돌리려 하면 첫 번째 선수와 충돌(409), 임의 문자열은 여전히 400
        self.assertEqual(client.post(f"/api/admin/players/{self.second}", json={"jersey_no": "7"}, headers=self.admin).status_code, 409)
        self.assertEqual(client.post(f"/api/admin/players/{self.normal}", json={"jersey_no": "8 (중복백넘버)"}, headers=self.admin).status_code, 400)
        self.assertEqual(client.post(f"/api/admin/players/{self.normal}", json={"jersey_no": "abc"}, headers=self.admin).status_code, 400)
        self.assertEqual(self._rows("SELECT jersey_no FROM players WHERE id = ?", (self.second,))[0]["jersey_no"], "7 (중복백넘버)")


class TestFp7Frontend(QABase):
    """즉시 화면 전환 + 스켈레톤 + 메모리 캐시 + pointerdown 미리 받기 + 유튜브 썸네일 지연 로딩 + (중복백넘버) 프론트 배선."""

    def _read(self, name):
        with open(os.path.join(ROOT, "web_static", name), encoding="utf-8") as f:
            return f.read()

    def _fn(self, js, head):
        start = js.index(head)
        return js[start:js.index("\n}\n", start)]

    def test_index_cache_version_fp7(self):
        html = self._read("index.html")
        self.assertEqual(set(re.findall(r'/static/(?:app\.js|styles\.css)\?v=([0-9A-Za-z]+)', html)), {"20261225w2"})
        self.assertIn("app.js?v=20261225w2", client.get("/").text)

    def test_index_markup(self):
        html = self._read("index.html")
        for needle in ('<link rel="preconnect" href="https://i.ytimg.com">', 'id="player-skeleton"',
                       'id="yt-facade" class="yt-facade" data-hs-act="ytFacadePlay"', 'id="yt-facade-img"', 'class="yt-facade-play"'):
            self.assertIn(needle, html)
        self.assertIn('<iframe id="yt-iframe" allow="autoplay; encrypted-media" allowfullscreen></iframe>', html)   # src 없음 = 처음엔 유튜브를 안 부른다
        self.assertRegex(html, r'<button type="button" id="yt-facade"[^>]*\shidden>')

    def test_instant_view_switch_and_skeleton(self):
        js = self._read("app.js")
        body = self._fn(js, "async function openPlayerDetail(")
        self.assertLess(body.index("showPlayerSkeleton(playerId)"), body.index("await fetchPlayerDetail("), "응답을 기다리기 전에 화면부터 바꾼다")
        self.assertLess(body.index("switchView('player', { silent: true })"), body.index("await fetchPlayerDetail("))
        self.assertLess(body.index("playerCachePeek("), body.index("await fetchPlayerDetail("))
        self.assertIn("seq !== STATE._navSeq", body)
        self.assertNotIn("await apiGet(", body)
        for needle in ("function playerHeroQuickHtml(", "HS_PLAYER_BRIEF.get(Number(playerId))", "function renderPlayerDetail(",
                       "function showPlayerLoadError(", "playerRetry:"):
            self.assertIn(needle, js)
        css = self._read("styles.css")
        for needle in ("#view-player.pd-loading", ".pd-sk {", "@keyframes pdSkShimmer", "prefers-reduced-motion"):
            self.assertIn(needle, css)

    def test_memory_cache_dedupe_and_prefetch(self):
        js = self._read("app.js")
        for needle in ("const PLAYER_CACHE_TTL_MS = 120000;", "const HS_PLAYER_CACHE = new Map();", "const HS_PLAYER_INFLIGHT = new Map();",
                       "const pending = HS_PLAYER_INFLIGHT.get(url);", "document.addEventListener('pointerdown'", "function prefetchPlayer(",
                       "if (HS_PREFETCH_LOG.length >= 6) return;", "function invalidatePlayerCache(", "?lite=1", "&fresh=1&_=",
                       "openPlayerDetail(STATE.currentPlayerData.player.player_id, null, { fresh: true })",
                       "openPlayerDetail(p.player_id, null, { fresh: true })"):
            self.assertIn(needle, js)
        self.assertNotIn("apiGet(`/api/players/${pid}`)", js)             # 모든 선수 상세 호출이 같은 캐시를 탄다
        self.assertNotIn("apiGet(`/api/players/${playerId}", js)
        post = self._fn(js, "async function apiPostJson(")
        self.assertIn("invalidatePlayerCache();", post)                    # 쓰기 성공 → 클라이언트 캐시 무효화
        prefetch = self._fn(js, "function prefetchPlayer(")
        self.assertNotIn("querySelectorAll", prefetch)                     # 목록 전체 prefetch 금지(누른 1명만)

    def test_shot_chart_reuses_events(self):
        js = self._read("app.js")
        self.assertIn("return (data && (data.all_events_for_shot || data.events)) || [];", js)
        self.assertEqual(js.count(".all_events_for_shot"), 1)              # shotEventsOf 안에서만 참조
        self.assertGreaterEqual(js.count("shotEventsOf("), 5)

    def test_youtube_lazy_loading(self):
        js = self._read("app.js")
        body = self._fn(js, "function setYtIframe(")
        self.assertIn("if (!autoplay && showYtFacade(ytId)) {", body)
        self.assertLess(body.index("showYtFacade(ytId)"), body.index("document.getElementById('yt-iframe').src ="))
        self.assertIn("`https://i.ytimg.com/vi/${encodeURIComponent(String(ytId))}/hqdefault.jpg`", js)
        self.assertIn("ytFacadePlay: () => mountYtFromFacade(),", js)
        self.assertIn("setYtIframe(window._curYtId, window._curStartSec || 0, true)", js)
        self.assertIn("if (ev) playEventClip(ev, true);", js)             # 타임라인 '보기' = 즉시 재생으로 iframe 마운트
        self.assertIn("if (anyVidEv) playEventClip(anyVidEv, false);", js)  # 상세 진입 시에는 썸네일만
        clear = self._fn(js, "function clearYtPlayer(")
        self.assertIn("hideYtFacade();", clear)
        css = self._read("styles.css")
        for needle in (".yt-facade {", ".yt-facade[hidden] { display: none; }", ".yt-facade-play {"):
            self.assertIn(needle, css)

    def test_dup_jersey_frontend_rule(self):
        js = self._read("app.js")
        for needle in ("const HS_DUP_JERSEY_MARK = '(중복백넘버)';", "function hsSplitDupJersey(", "function hsNormalizeApi(",
                       "return hsNormalizeApi(await r.json());", "node.jersey_dup = true;", "node.name_display = hsWithDupMark(node.name_display);"):
            self.assertIn(needle, js)


# ==================== gp8: 관리자 첫 로그인 비밀번호(PIN) 변경 · DB 해시 저장 · 크론 호환 ====================
class TestAdminPinChange(BatchDBase):
    """초기 PIN(HOOPSTAT_ADMIN_PIN 명시 설정) → must_change_pin → POST /api/admin/pin/change → 구 PIN 거부·신 PIN 통과.
    크론 4개 엔드포인트는 PIN 을 바꾼 뒤에도 환경변수 PIN 을 계속 받는다."""

    ENV_PIN = "qwer1234"
    NEW_PIN = "Hoop!Stat-9471"
    CRON_PATHS = ("/api/admin/schedules/sync", "/api/admin/stats/sync", "/api/admin/youtube/team-rotation", "/api/admin/muse/sync")

    def setUp(self):
        super().setUp()
        self._reset_pin_store()
        self.addCleanup(self._reset_pin_store)   # 다른 테스트 클래스는 다시 기본 PIN·DB 해시 없음 상태로 돈다
        self._use_env_pin(self.ENV_PIN, False)

    def _use_env_pin(self, value, is_default):
        for name, val in (("ADMIN_PIN", value), ("_ADMIN_PIN_IS_DEFAULT", is_default)):
            patcher = mock.patch.object(web_server, name, val)
            patcher.start()
            self.addCleanup(patcher.stop)

    @staticmethod
    def _reset_pin_store():
        conn = db.get_connection()
        try:
            web_server._ensure_admin_settings_table(conn)
            conn.execute("DELETE FROM admin_settings")
            conn.commit()
        finally:
            conn.close()
        with web_server._ADMIN_PIN_LOCK:
            web_server._ADMIN_PIN_STATE.update({"hash": None, "ok_hash": "", "ok_digest": b""})

    def _fresh_limits(self):
        with web_server._RL_LOCK:
            web_server._RL_ADMIN.clear()
            web_server._RL_PIN_FAIL.clear()

    def _hdr(self, pin):
        return {"X-Admin-Pin": pin}

    def _change(self, current, new, header=None):
        return client.post("/api/admin/pin/change", json={"current_pin": current, "new_pin": new},
                           headers=self._hdr(current if header is None else header))

    def _stored(self):
        return self._rows("SELECT key, value, updated_at FROM admin_settings")

    def _cron_mocks(self):
        muse = mock.Mock()
        muse.sync_from_gdrive.return_value = {"ok": True, "schedules_added": 0, "games_added": 0}
        rotation = mock.Mock()
        rotation.run_team_rotation.return_value = {"ok": True, "games_added": 0}
        return (
            mock.patch.object(web_server.auto_schedule_sync, "sync_all", return_value={"mode": "full", "upserted": 0}),
            mock.patch.object(web_server.auto_stats_sync, "sync_recent_stats", return_value={"added": 0}),
            mock.patch.dict(sys.modules, {"import_muse_2026_pg": muse, "sync_youtube_team_rotation": rotation}),
        )

    def test_admin_settings_table_is_created_automatically(self):
        conn = db.get_connection()
        try:
            conn.execute("DROP TABLE IF EXISTS admin_settings")
            conn.commit()
        finally:
            conn.close()
        with mock.patch.object(web_server, "_ADMIN_SETTINGS_READY", False):
            r = client.post("/api/admin/auth/check", json={}, headers=self._hdr(self.ENV_PIN))
            self.assertEqual(r.status_code, 200, r.text[:200])
        cols = self._rows("PRAGMA table_info(admin_settings)")
        self.assertEqual([(c["name"], c["type"], c["pk"]) for c in cols],
                         [("key", "TEXT", 1), ("value", "TEXT", 0), ("updated_at", "TEXT", 0)])
        self.assertEqual(self._stored(), [])

    def test_initial_env_pin_opens_every_tab_and_asks_for_change(self):
        with mock.patch.object(web_server, "_ON_CLOUD_RUN", True):
            for path in ("/api/admin/auth/check", "/api/admin/verify"):
                r = client.post(path, json={}, headers=self._hdr(self.ENV_PIN))
                self.assertEqual(r.status_code, 200, path)
                self.assertEqual(r.json(), {"ok": True, "must_change_pin": True}, path)
                self.assertEqual(r.headers.get("cache-control"), "private, no-store", path)
            for path in TestBatchDAdminApi.ADMIN_GETS:   # 개인정보 탭(회원·신청·삭제요청·재설정)까지 모두 열린다
                self.assertEqual(client.get(path, headers=self._hdr(self.ENV_PIN)).status_code, 200, path)
            d = client.get("/api/admin/overview", headers=self._hdr(self.ENV_PIN)).json()
        self.assertTrue(d["must_change_pin"])
        self.assertFalse(d["pin_changed"])
        self.assertFalse(d["pin_is_default"])
        self.assertFalse(d["pii_locked"])
        self.assertEqual(client.post("/api/admin/auth/check", json={}, headers=self._hdr("2026")).status_code, 403)
        self.assertEqual(client.post("/api/admin/auth/check", json={}).status_code, 403)

    def test_public_default_pin_never_asks_and_cannot_claim_pin_on_cloud_run(self):
        self._use_env_pin("2026", True)
        r = client.post("/api/admin/auth/check", json={}, headers=self._hdr("2026"))
        self.assertEqual(r.json(), {"ok": True, "must_change_pin": False})
        d = client.get("/api/admin/overview", headers=self._hdr("2026")).json()
        self.assertEqual((d["must_change_pin"], d["pin_is_default"], d["pin_changed"]), (False, True, False))
        with mock.patch.object(web_server, "_ON_CLOUD_RUN", True):
            r = self._change("2026", self.NEW_PIN)
        self.assertEqual(r.status_code, 409, r.text[:200])
        self.assertEqual(self._stored(), [])

    def test_explicit_2026_env_value_counts_as_public_default(self):
        with open(os.path.join(ROOT, "web_server.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn('_ADMIN_PIN_ENV.strip() in ("", _DEFAULT_ADMIN_PIN)', src)

    def test_change_rejects_bad_input_without_saving(self):
        cases = (
            ("short", "Ab1!xyz", 400), ("same as current", self.ENV_PIN, 400), ("space inside", "abcd efgh12", 400),
            ("non-ascii", "비밀번호가여덟자이상", 400), ("too long", "a1" * 33, 400), ("repeated", "aaaaaaaa", 400),
            ("common", "Password1", 400), ("empty", "", 400),
        )
        for label, new, status in cases:
            r = self._change(self.ENV_PIN, new)
            self.assertEqual(r.status_code, status, f"{label}: {r.text[:200]}")
            self.assertTrue(r.json()["detail"], label)
        self._fresh_limits()
        self.assertEqual(self._change("wrong-current", self.NEW_PIN).status_code, 403)
        self.assertEqual(self._change("wrong-current", self.NEW_PIN, header=self.ENV_PIN).status_code, 403, "본문 current_pin 도 맞아야 한다")
        self.assertEqual(self._change(self.ENV_PIN, self.NEW_PIN, header="wrong-header").status_code, 403)
        r = client.post("/api/admin/pin/change", json={"current_pin": "", "new_pin": self.NEW_PIN})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self._stored(), [])
        self.assertEqual(client.get("/api/admin/overview", headers=self._hdr(self.ENV_PIN)).status_code, 200, "실패한 변경은 기존 PIN 을 건드리지 않는다")

    def test_change_stores_pbkdf2_hash_then_old_pin_fails_and_new_pin_passes(self):
        r = self._change(self.ENV_PIN, self.NEW_PIN)
        self.assertEqual(r.status_code, 200, r.text[:200])
        self.assertEqual((r.json()["ok"], r.json()["must_change_pin"]), (True, False))
        self.assertEqual(r.headers.get("cache-control"), "private, no-store")
        self.assertNotIn(self.NEW_PIN, r.text)
        rows = self._stored()
        self.assertEqual([x["key"] for x in rows], ["admin_pin_hash"])
        scheme, iters, salt, digest = rows[0]["value"].split("$")
        self.assertEqual((scheme, int(iters) >= 200_000, len(salt), len(digest)), ("pbkdf2", True, 32, 64))
        self.assertNotIn(self.NEW_PIN, rows[0]["value"])
        self.assertTrue(rows[0]["updated_at"])
        # 구 PIN 은 /admin 전체에서 거부
        self._fresh_limits()
        for path in ("/api/admin/overview", "/api/admin/users", "/api/admin/players"):
            self.assertEqual(client.get(path, headers=self._hdr(self.ENV_PIN)).status_code, 403, path)
        for path in ("/api/admin/auth/check", "/api/admin/verify", "/api/admin/cache/refresh"):
            self.assertEqual(client.post(path, json={}, headers=self._hdr(self.ENV_PIN)).status_code, 403, path)
        self.assertEqual(client.post("/api/admin/verify", json={"pin": self.ENV_PIN}).status_code, 403, "본문 pin 하위 호환 경로도 구 PIN 거부")
        self.assertEqual(self._change(self.ENV_PIN, "Another-Pin-55").status_code, 403, "구 PIN 으로는 다시 바꿀 수 없다")
        # 신 PIN 은 통과 (기억해 둔 인증 상태를 지워도 = 다른 인스턴스에서도 DB 해시로 통과)
        self._fresh_limits()
        with web_server._ADMIN_PIN_LOCK:
            web_server._ADMIN_PIN_STATE.update({"hash": None, "ok_hash": "", "ok_digest": b""})
        r = client.post("/api/admin/auth/check", json={}, headers=self._hdr(self.NEW_PIN))
        self.assertEqual(r.json(), {"ok": True, "must_change_pin": False})
        with mock.patch.object(web_server, "_ON_CLOUD_RUN", True):
            for path in TestBatchDAdminApi.ADMIN_GETS:
                self.assertEqual(client.get(path, headers=self._hdr(self.NEW_PIN)).status_code, 200, path)
            d = client.get("/api/admin/overview", headers=self._hdr(self.NEW_PIN)).json()
        self.assertEqual((d["must_change_pin"], d["pin_changed"], d["pin_is_default"], d["pii_locked"]), (False, True, False, False))
        self.assertNotIn("pbkdf2$", json.dumps(d))

    def test_pin_can_be_changed_again_any_time(self):
        self.assertEqual(self._change(self.ENV_PIN, self.NEW_PIN).status_code, 200)
        first_hash = self._stored()[0]["value"]
        self.assertEqual(self._change(self.NEW_PIN, self.ENV_PIN).status_code, 400, "초기 비밀번호로 되돌릴 수 없다")
        third = "Third-Pin_2027"
        self.assertEqual(self._change(self.NEW_PIN, third).status_code, 200)
        rows = self._stored()
        self.assertEqual(len(rows), 1)
        self.assertNotEqual(rows[0]["value"], first_hash)
        self._fresh_limits()
        self.assertEqual(client.get("/api/admin/overview", headers=self._hdr(self.NEW_PIN)).status_code, 403)
        self.assertEqual(client.get("/api/admin/overview", headers=self._hdr(third)).status_code, 200)

    def test_concurrent_change_only_one_wins(self):
        """검증과 저장 사이에 다른 곳에서 먼저 바꾸면(읽은 해시가 달라지면) 덮어쓰지 않고 409."""
        self.assertEqual(self._change(self.ENV_PIN, self.NEW_PIN).status_code, 200)
        real_read = web_server._read_admin_pin_hash
        other_hash = web_server._hash_password("Someone-Else-77")

        def read_then_lose_race(conn):
            stored = real_read(conn)
            conn.execute("UPDATE admin_settings SET value = ? WHERE key = 'admin_pin_hash'", (other_hash,))
            return stored

        with mock.patch.object(web_server, "_read_admin_pin_hash", side_effect=read_then_lose_race):
            r = self._change(self.NEW_PIN, "Loser-Pin-4242")
        self.assertEqual(r.status_code, 409, r.text[:200])
        self.assertEqual(self._stored()[0]["value"], other_hash)

    def test_cron_sync_endpoints_accept_env_pin_and_new_pin_after_change(self):
        self.assertEqual(self._change(self.ENV_PIN, self.NEW_PIN).status_code, 200)
        p1, p2, p3 = self._cron_mocks()
        with p1 as sync_all, p2 as stats_sync, p3:
            for path in self.CRON_PATHS:
                self._fresh_limits()
                # GitHub Actions 크론이 보내는 형태: 본문 {"pin": <HOOPSTAT_ADMIN_PIN 시크릿>}
                r = client.post(path, json={"pin": self.ENV_PIN, "api_key": ""})
                self.assertEqual(r.status_code, 200, f"{path} env body pin → {r.text[:200]}")
                self.assertEqual(client.post(path, json={}, headers=self._hdr(self.ENV_PIN)).status_code, 200, f"{path} env header")
                self.assertEqual(client.post(path, json={}, headers=self._hdr(self.NEW_PIN)).status_code, 200, f"{path} new header")
                self.assertEqual(client.post(path, json={"pin": self.NEW_PIN}).status_code, 200, f"{path} new body pin")
                self.assertEqual(client.post(path, json={"pin": "wrong-pin"}).status_code, 403, path)
                self.assertEqual(client.post(path, json={"pin": "2026"}).status_code, 403, path)
                self.assertEqual(client.post(path, json={}).status_code, 403, path)
            self.assertEqual(sync_all.call_count, 4)
            self.assertEqual(stats_sync.call_count, 4)
            self.assertEqual(sys.modules["import_muse_2026_pg"].sync_from_gdrive.call_count, 4)
            self.assertEqual(sys.modules["sync_youtube_team_rotation"].run_team_rotation.call_count, 4)
        # 환경변수 PIN 은 크론 4개 밖에서는 계속 거부된다
        self._fresh_limits()
        self.assertEqual(client.get("/api/admin/overview", headers=self._hdr(self.ENV_PIN)).status_code, 403)

    def test_cron_sync_never_accepts_public_default_after_change(self):
        self.assertEqual(self._change(self.ENV_PIN, self.NEW_PIN).status_code, 200)
        self._use_env_pin("2026", True)   # 환경변수를 지운(기본값) 서버: 2026 으로는 크론도 열리지 않는다
        p1, p2, p3 = self._cron_mocks()
        with p1 as sync_all, p2, p3:
            for path in self.CRON_PATHS:
                self._fresh_limits()
                self.assertEqual(client.post(path, json={"pin": "2026"}).status_code, 403, path)
                self.assertEqual(client.post(path, json={"pin": self.NEW_PIN}).status_code, 200, path)
            self.assertEqual(sync_all.call_count, 1)

    def test_unreadable_pin_store_fails_closed_except_cron_env_pin(self):
        p1, p2, p3 = self._cron_mocks()
        with mock.patch.object(web_server, "_load_admin_pin_hash", return_value=None), p1, p2, p3:
            for pin in (self.ENV_PIN, self.NEW_PIN):
                r = client.get("/api/admin/overview", headers=self._hdr(pin))
                self.assertEqual(r.status_code, 503, r.text[:200])
            self.assertEqual(client.post("/api/admin/auth/check", json={}, headers=self._hdr(self.ENV_PIN)).status_code, 503)
            self.assertEqual(client.post("/api/admin/schedules/sync", json={"pin": self.ENV_PIN}).status_code, 200)
            self.assertEqual(client.post("/api/admin/schedules/sync", json={"pin": "wrong-pin"}).status_code, 503)

    def test_wrong_pin_lockout_still_applies_with_db_pin(self):
        self.assertEqual(self._change(self.ENV_PIN, self.NEW_PIN).status_code, 200)
        self._fresh_limits()
        with mock.patch.object(web_server, "_PIN_FAIL_MAX_CLIENT", 3):
            for _ in range(3):
                self.assertEqual(client.get("/api/admin/overview", headers=self._hdr("guess-0000")).status_code, 403)
            self.assertEqual(client.get("/api/admin/overview", headers=self._hdr("guess-0000")).status_code, 429)
            self.assertEqual(client.get("/api/admin/overview", headers=self._hdr(self.NEW_PIN)).status_code, 429, "잠금 중에는 맞는 PIN 도 대기")

    def test_admin_page_has_change_modal_and_wiring(self):
        html = self._read("admin.html")
        for needle in ('id="pin-change-btn"', ">비밀번호 변경</button>", 'id="pin-modal"', 'role="dialog"', "🔐 첫 로그인 비밀번호 변경",
                       'id="pin-form"', 'id="pin-current"', 'id="pin-new"', 'id="pin-new2"', 'id="pin-save-btn"', 'id="pin-err"',
                       'id="pin-cancel-btn"', 'id="pin-logout-btn"', "/static/admin.js?v=20261224pin1"):
            self.assertIn(needle, html)
        self.assertIn('id="pin-modal" role="dialog" aria-modal="true" aria-labelledby="pin-modal-title" hidden', html, "처음에는 숨김")
        js = self._read("admin.js")
        for needle in ("'/api/admin/auth/check'", "'/api/admin/pin/change'", "must_change_pin", "openPinModal(true)", "openPinModal(false)",
                       "current_pin: cur, new_pin: next", "sessionStorage.setItem(PIN_KEY, next)", "pin = next;",
                       "🔐 첫 로그인 비밀번호 변경", "if (next !== next2)"):
            self.assertIn(needle, js)
        self.assertNotIn("localStorage", js)
        self.assertNotIn("innerHTML", js)
        self.assertNotIn(self.ENV_PIN, js + html)
        self.assertIn(self._read("admin.js")[:40], client.get("/static/admin.js").text)


# ==================== Wave 1 (2026-12-25): 감사 리포트 핵심 오류 · 느린 API · 글꼴 무게 · 앱 스토어 심사 필수 항목 ====================
class W1Base(BatchDBase):
    """Wave 1 공통 도우미: 임시 DB에 검증용 행을 넣고, 끝나면 지우고, 서버 캐시를 비운다(운영 DB는 건드리지 않는다)."""

    PREFIX = ""   # 이 접두어로 시작하는 팀·선수·경기를 tearDownClass 에서 지운다

    @staticmethod
    def _exec(sql, params=()):
        conn = db.get_connection()
        try:
            cur = conn.execute(sql, params)
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()

    @staticmethod
    def _execmany(sql, rows):
        conn = db.get_connection()
        try:
            conn.executemany(sql, rows)
            conn.commit()
        finally:
            conn.close()

    @classmethod
    def _add_team(cls, name, cat, sido="서울특별시", sigungu="강남구", lat=None, lng=None):
        return cls._exec(
            "INSERT INTO teams (team_name, region_sido, region_sigungu, category, lat, lng) VALUES (?, ?, ?, ?, ?, ?)",
            (name, sido, sigungu, cat, lat, lng),
        )

    @classmethod
    def _add_player(cls, team, jersey, real_name, public=1, cat=""):
        return cls._exec(
            "INSERT INTO players (team_name, jersey_no, real_name, is_name_public, home_category) VALUES (?, ?, ?, ?, ?)",
            (team, str(jersey), real_name, public, cat),
        )

    @classmethod
    def _add_game(cls, tour, date, cat, ta, tb, official=(None, None), status="완료", yt_url="", yt_id="", **cols):
        names = ["tournament", "game_date", "category", "team_a", "team_b", "youtube_url", "youtube_id", "created_at",
                 "analysis_status", "score_a_official", "score_b_official"]
        vals = [tour, date, cat, ta, tb, yt_url, yt_id, "2026-12-25 09:00:00", status, official[0], official[1]]
        for k, v in cols.items():
            names.append(k)
            vals.append(v)
        marks = ", ".join("?" for _ in names)
        return cls._exec(f"INSERT INTO games ({', '.join(names)}) VALUES ({marks})", tuple(vals))

    @classmethod
    def _add_events(cls, gid, pid, etype, n, ts=0):
        cls._execmany(
            "INSERT INTO events (game_id, player_id, event_type, points, timestamp_sec, memo, source) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(gid, pid, etype, POINTS.get(etype, 0), ts + i if ts else 0, "", "기록지") for i in range(n)],
        )

    @classmethod
    def _purge_prefix(cls, prefix):
        like = prefix + "%"
        conn = db.get_connection()
        try:
            games = "SELECT id FROM games WHERE team_a LIKE ? OR team_b LIKE ?"
            players = "SELECT id FROM players WHERE team_name LIKE ?"
            conn.execute(f"DELETE FROM events WHERE game_id IN ({games})", (like, like))
            conn.execute(f"DELETE FROM events WHERE player_id IN ({players})", (like,))
            conn.execute(f"DELETE FROM game_videos WHERE game_id IN ({games})", (like, like))
            conn.execute(
                f"DELETE FROM player_merge_requests WHERE primary_player_id IN ({players}) OR secondary_player_id IN ({players})",
                (like, like),
            )
            conn.execute("DELETE FROM games WHERE team_a LIKE ? OR team_b LIKE ?", (like, like))
            conn.execute("DELETE FROM players WHERE team_name LIKE ?", (like,))
            conn.execute("DELETE FROM teams WHERE team_name LIKE ?", (like,))
            conn.commit()
        finally:
            conn.close()
        web_server._cache_clear()

    @classmethod
    def tearDownClass(cls):
        if cls.PREFIX:
            cls._purge_prefix(cls.PREFIX)
        super().tearDownClass()

    @staticmethod
    def _js_fn(js, head):
        """app.js 에서 head 로 시작하는 최상위 함수 본문(다음 줄 머리의 닫는 중괄호까지)을 잘라 준다."""
        start = js.index(head)
        return js[start:js.index("\n}\n", start) + 3]


class _NoSqliteOnlyConn:
    """sqlite3 연결을 감싸 SQLite 전용 기능(create_function 등) 호출을 실패로 만들고, 실행한 SQL 을 기록한다.
    운영 PostgreSQL 연결(pg_adapter)에는 이 기능들이 없어 500 이 났다 → 같은 조건을 테스트에서 재현한다."""

    def __init__(self, real, log):
        self._real, self._log = real, log

    def execute(self, sql, params=()):
        self._log.append(sql)
        return self._real.execute(sql, params)

    def create_function(self, *a, **k):
        raise AssertionError("SQLite 전용 create_function 을 호출했습니다(PostgreSQL 에서는 500).")

    create_aggregate = create_collation = create_function

    def close(self):
        return self._real.close()

    def __getattr__(self, name):
        return getattr(self._real, name)


class TestW1SimilarPlayers(W1Base):
    """① /api/players/{id}/similar — 운영 PostgreSQL 500 수정(SQLite 전용 함수 제거) + 실명 전체 노출 규칙 유지."""

    PREFIX = "W1동명 "
    CATN = "W1 동명검증"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ta, tb, tc = cls.PREFIX + "에이", cls.PREFIX + "비", cls.PREFIX + "씨"
        cls.ta, cls.tb, cls.tc = ta, tb, tc
        for t in (ta, tb, tc):
            cls._add_team(t, cls.CATN)
        cls.spaced = cls._add_player(ta, 7, "김 득점", 1, cls.CATN)        # 띄어 쓴 같은 이름(공개)
        cls.private = cls._add_player(tb, 8, "김득점", 0, cls.CATN)        # 같은 이름(비공개 플래그)
        cls.longer = cls._add_player(ta, 9, "김득점왕", 1, cls.CATN)       # 다른 이름(글자가 더 붙음)
        cls.unknown = cls._add_player(ta, "미상", "김득점", 1, cls.CATN)   # 등번호 미상 → 후보 아님
        cls.merged = cls._add_player(tc, 10, "김득점", 1, cls.CATN)        # 이미 병합 승인된 기록 → 후보 아님
        cls.wild_base = cls._add_player(ta, 11, "가_나%다", 1, cls.CATN)   # LIKE 특수문자(_ · %)가 든 이름
        cls.wild_same = cls._add_player(tb, 12, "가_ 나%다", 1, cls.CATN)
        cls.wild_decoy = cls._add_player(tb, 13, "가X나YY다", 1, cls.CATN)  # 이스케이프가 없으면 LIKE 에 걸리는 이름
        cls.solo = cls._add_player(tc, 14, "더블유원유일", 1, cls.CATN)     # 같은 이름이 없는 선수
        cls.nameless = cls._add_player(tc, 15, "", 1, cls.CATN)             # 실명 미등록
        g1 = cls._add_game("W1 동명전", "2026-08-01", cls.CATN, ta, tb)
        g2 = cls._add_game("W1 동명전", "2026-08-02", cls.CATN, ta, tb)
        cls._add_events(g1, cls.spaced, "2점", 3)
        cls._add_events(g2, cls.spaced, "2점", 2)
        cls._add_events(g1, cls.private, "2점", 2)
        cls._add_events(g1, cls.merged, "3점", 5)
        cls._exec(
            "INSERT INTO player_merge_requests (primary_player_id, secondary_player_id, action_type, status, created_at)"
            " VALUES (?, ?, 'merge', '승인', '2026-12-25 09:00:00')",
            (IDS["scorer"], cls.merged),
        )
        web_server._cache_clear()

    def _similar(self, pid, **params):
        return client.get(f"/api/players/{pid}/similar", params=params or None)

    def test_returns_200_with_same_name_candidates(self):
        r = self._similar(IDS["scorer"])
        self.assertEqual(r.status_code, 200, r.text[:300])
        cands = r.json()["candidates"]
        self.assertEqual([c["player_id"] for c in cands], [self.spaced, self.private])   # 출전 경기 많은 순
        first = cands[0]
        self.assertEqual((first["team_name"], first["jersey_no"], first["real_name"]), (self.ta, "7", "김 득점"))
        self.assertEqual((first["category"], first["games_played"], first["total_pts"]), (self.CATN, 2, 10))
        self.assertEqual((cands[1]["games_played"], cands[1]["total_pts"]), (1, 4))
        for c in cands:
            self.assertEqual(set(c) - {"jersey_dup"}, {"player_id", "team_name", "jersey_no", "real_name", "category", "games_played", "total_pts"})

    def test_reverse_lookup_and_limit(self):
        ids = [c["player_id"] for c in self._similar(self.spaced).json()["candidates"]]
        self.assertEqual(ids, [IDS["scorer"], self.private])                 # 기준 선수 자신·미상·병합 승인 기록은 빠진다
        self.assertEqual(len(self._similar(IDS["scorer"], limit=1).json()["candidates"]), 1)
        self.assertEqual(self._similar(self.solo).json(), {"candidates": []})
        self.assertEqual(self._similar(self.nameless).json(), {"candidates": []})
        self.assertEqual(self._similar(self.longer).json(), {"candidates": []})

    def test_like_special_characters_are_escaped(self):
        ids = [c["player_id"] for c in self._similar(self.wild_base).json()["candidates"]]
        self.assertEqual(ids, [self.wild_same])
        self.assertNotIn(self.wild_decoy, ids)

    def test_runs_without_sqlite_only_features(self):
        """PostgreSQL 에 없는 기능(사용자 정의 함수)을 쓰지 않는다 → 운영 DB에서도 같은 SQL 로 돈다."""
        log = []
        real_get = db.get_connection
        with mock.patch.object(db, "get_connection", side_effect=lambda: _NoSqliteOnlyConn(real_get(), log)):
            out = db.find_similar_players(IDS["scorer"], 12, True)
            self.assertEqual([c["player_id"] for c in out], [self.spaced, self.private])
            r = self._similar(IDS["scorer"])
        self.assertEqual(r.status_code, 200, r.text[:300])
        self.assertGreaterEqual(len(log), 3)
        joined = "\n".join(log).lower()
        for banned in ("hs_name_key", "name_key(", "is_name_public = 1", "is_name_public=1", "group_concat", "ifnull(", "instr("):
            self.assertNotIn(banned, joined)
        import inspect
        src = inspect.getsource(db.find_similar_players)
        self.assertNotIn("create_function", src)
        # GROUP BY 는 집계하지 않는 열을 모두 적는다(PostgreSQL 은 빠진 열이 있으면 오류)
        for sql in log:
            if "group by" in sql.lower():
                self.assertRegex(" ".join(sql.lower().split()), r"select player_id, count\(distinct game_id\) as games_played, .* group by player_id$")

    def test_real_name_rule_all_names_shown_by_default(self):
        """선수 실명 전체 노출 규칙: 공개 플래그가 0 인 선수도 같은 이름 후보로 나오고, 비공개 선수 기준 조회도 된다."""
        self.assertTrue(web_server._SHOW_ALL_REAL_NAMES)
        by_private = [c["player_id"] for c in self._similar(self.private).json()["candidates"]]
        self.assertEqual(by_private, [IDS["scorer"], self.spaced])
        self.assertIn("김득점", json.dumps(self._similar(self.spaced).json(), ensure_ascii=False))
        with mock.patch.object(web_server, "_SHOW_ALL_REAL_NAMES", False):
            ids = [c["player_id"] for c in self._similar(IDS["scorer"]).json()["candidates"]]
            self.assertEqual(ids, [self.spaced])                              # 스위치를 끄면 공개 선수만
            self.assertEqual(self._similar(self.private).json(), {"candidates": []})

    def test_missing_and_out_of_range_ids(self):
        self.assertEqual(self._similar(98765432).status_code, 404)
        self.assertEqual(self._similar(98765432).json()["detail"], "선수를 찾을 수 없습니다.")
        for bad in (0, -3, 2147483648, 99999999999999999999):
            self.assertEqual(self._similar(bad).status_code, 404, bad)        # DB 정수 범위 밖 → 500 이 아니라 404
        self.assertEqual(self._similar("abc").status_code, 422)
        for bad_limit in (0, 101, "x"):
            self.assertEqual(self._similar(IDS["scorer"], limit=bad_limit).status_code, 422, bad_limit)

    def test_db_error_is_not_leaked(self):
        boom = RuntimeError('function hs_name_key(text) does not exist LINE 1: SELECT p.id FROM players')
        with mock.patch.object(db, "find_similar_players", side_effect=boom), mock.patch("builtins.print"):
            r = self._similar(IDS["scorer"])
        self.assertEqual(r.status_code, 503)
        self.assertNotIn("hs_name_key", r.text)
        self.assertNotIn("SELECT", r.text)
        self.assertIn("다시 시도", r.json()["detail"])

    def test_player_detail_page_wiring(self):
        js = self._read("app.js")
        self.assertIn("/similar", js)
        self.assertIn("candidates", js)


class TestW1TeamRecordNoFakeDraws(W1Base):
    """② 점수 없는 0:0(분석 대기) 경기를 무승부로 세지 않는다 — db.py · web_server.py · refresh_pg_summary_cache.py."""

    PREFIX = "W1무승부 "
    CATN = "W1 무승부검증"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        a, b, c = cls.PREFIX + "알파", cls.PREFIX + "베타", cls.PREFIX + "감마"
        cls.a, cls.b, cls.c = a, b, c
        cls._add_team(a, cls.CATN, "제주특별자치도", "제주시", 33.4996, 126.5312)
        cls._add_team(b, cls.CATN, "제주특별자치도", "서귀포시")
        cls._add_team(c, cls.CATN, "제주특별자치도", "제주시")
        cls.pa = cls._add_player(a, 4, "무승부알파일", 1, cls.CATN)
        cls.pb = cls._add_player(b, 5, "무승부베타일", 1, cls.CATN)
        tour = "W1 무승부컵"
        cls.g_win = cls._add_game(tour, "2026-09-01", cls.CATN, a, b)                                   # 10:6 알파 승
        cls._add_events(cls.g_win, cls.pa, "2점", 5)
        cls._add_events(cls.g_win, cls.pb, "2점", 3)
        cls.g_wait = cls._add_game(tour, "2026-09-02", cls.CATN, a, b, status="분석중")                 # 점수 없음(분석 대기)
        cls.g_zero = cls._add_game(tour, "2026-09-03", cls.CATN, a, b, official=(0, 0))                 # 0:0 자리표시값
        cls.g_tie = cls._add_game(tour, "2026-09-04", cls.CATN, a, b, official=(36, 36))                # 진짜 동점
        cls.g_half = cls._add_game(tour, "2026-09-05", cls.CATN, a, c, official=(None, 7))              # 공식 점수 한 칸만 → 미집계
        cls.g_nopts = cls._add_game(tour, "2026-09-06", cls.CATN, a, b)                                 # 리바운드만 기록(득점 0)
        cls._add_events(cls.g_nopts, cls.pa, "리바운드", 3)
        cls.g_only = cls._add_game(tour, "2026-09-07", cls.CATN, c, b, status="분석중")                 # 감마는 점수 없는 경기뿐
        web_server._cache_clear()

    def _team(self, rows, name):
        return next((r for r in rows if r["team_name"] == name), None)

    def test_is_unscored_game_rule(self):
        f = db.is_unscored_game
        for args in ((None, None, 0, 0), (0, 0, 0, 0), (None, 7, 0, 0), (0, 0, None, None), ("", "", 0, 0)):
            self.assertTrue(f(*args), args)
        for args in ((36, 36, 0, 0), (None, None, 8, 8), (0, 0, 2, 0), (10, 6, 0, 0), (None, None, 0, 2)):
            self.assertFalse(f(*args), args)
        self.assertEqual(db.TEAM_RECORD_VERSION, 2)

    def test_db_team_rankings_skip_unscored_games(self):
        rows = db.get_team_rankings(category_filter=self.CATN)
        a, b = self._team(rows, self.a), self._team(rows, self.b)
        self.assertEqual((a["games"], a["wins"], a["losses"], a["draws"]), (2, 1, 0, 1))
        self.assertEqual((b["games"], b["wins"], b["losses"], b["draws"]), (2, 0, 1, 1))
        self.assertEqual((a["pts_for"], a["pts_against"], a["avg_pts"]), (46, 42, 23.0))   # 10+36 / 6+36 — 0:0 경기는 평균에도 안 들어간다
        self.assertIsNone(self._team(rows, self.c), "점수 없는 경기만 있는 팀은 전적 행이 없어야 한다")
        self.assertTrue(all(r["rec_v"] == db.TEAM_RECORD_VERSION for r in rows))
        self.assertEqual(a["tournaments"], 1)

    def test_api_team_rankings(self):
        data = self.get_json("/api/rankings/teams", category=self.CATN, min_games=1, min_tournaments=1, per_cat_limit=50)
        teams = [t for g in data["groups"] for t in g["teams"]]
        self.assertEqual({t["team_name"] for t in teams}, {self.a, self.b})
        a = self._team(teams, self.a)
        self.assertEqual((a["games"], a["wins"], a["losses"], a["draws"]), (2, 1, 0, 1))
        self.assertEqual(sum(t["draws"] for t in teams), 2)                  # 진짜 동점 1경기 = 양 팀 1무씩

    def test_stale_summary_rows_without_version_are_ignored(self):
        """재집계 전의 사전 집계 행(가짜 무승부 포함, rec_v 없음)은 쓰지 않고 새 규칙으로 직접 계산한다."""
        self._exec("CREATE TABLE IF NOT EXISTS team_summary_cache (team_name TEXT, category TEXT, payload_json TEXT NOT NULL)")
        try:
            stale = {"team_name": self.a, "display_team_name": self.a, "category": self.CATN, "region_sido": "제주특별자치도",
                     "region_sigungu": "제주시", "region_full": "제주특별자치도 제주시", "games": 7, "wins": 1, "losses": 0, "draws": 6,
                     "pts_for": 46, "pts_against": 42, "reb": 0, "ast": 0, "stl": 0, "fg3": 0, "tournaments": 1, "win_rate": 14.3,
                     "power_win_rate": 27.3, "avg_pts": 6.6, "avg_allowed": 6.0, "pt_diff": 0.6}
            self._exec("INSERT INTO team_summary_cache (team_name, category, payload_json) VALUES (?, ?, ?)",
                       (self.a, self.CATN, json.dumps(stale, ensure_ascii=False)))
            web_server._cache_clear()
            a = self._team(web_server._get_team_summary_base(), self.a)
            self.assertEqual((a["games"], a["draws"]), (2, 1), "옛 판 행(무승부 6)이 그대로 쓰였다")
            # 새 규칙 판(rec_v=2)으로 다시 만든 사전 집계는 그대로 쓴다
            fresh = dict(stale, games=2, draws=1, rec_v=db.TEAM_RECORD_VERSION, avg_pts=99.9)
            self._exec("DELETE FROM team_summary_cache")
            self._exec("INSERT INTO team_summary_cache (team_name, category, payload_json) VALUES (?, ?, ?)",
                       (self.a, self.CATN, json.dumps(fresh, ensure_ascii=False)))
            web_server._cache_clear()
            rows = web_server._get_team_summary_base()
            self.assertEqual([(r["team_name"], r["avg_pts"]) for r in rows], [(self.a, 99.9)])
        finally:
            self._exec("DROP TABLE IF EXISTS team_summary_cache")
            web_server._cache_clear()

    def test_team_profile_and_h2h(self):
        prof = self.get_json("/api/teams/profile", team=self.a)
        rec = prof["record"]
        self.assertEqual((rec["games"], rec["wins"], rec["losses"], rec["draws"]), (2, 1, 0, 1))
        self.assertEqual(rec["record_str"], "1승 0패 1무")
        self.assertEqual(rec["total_games"], 6)
        by_id = {g["id"]: g for g in prof["recent_games"]}
        for gid in (self.g_wait, self.g_zero, self.g_half, self.g_nopts):
            self.assertEqual((by_id[gid]["has_score"], by_id[gid]["result"]), (False, ""), gid)
        self.assertEqual((by_id[self.g_tie]["has_score"], by_id[self.g_tie]["result"]), (True, "무"))
        self.assertEqual(by_id[self.g_win]["result"], "승")
        gamma = self.get_json("/api/teams/profile", team=self.c)["record"]
        self.assertEqual((gamma["games"], gamma["draws"], gamma["record_str"]), (0, 0, "0승 0패"))
        h2h = self.get_json("/api/teams/h2h", team_a=self.a, team_b=self.b)["record"]
        self.assertEqual((h2h["games"], h2h["wins"], h2h["losses"], h2h["draws"]), (2, 1, 0, 1))

    def test_games_list_winner_is_empty_for_unscored(self):
        games = {g["id"]: g for g in self.get_json("/api/games", query="W1 무승부컵", limit=50)["games"]}
        self.assertEqual(len(games), 7)
        for gid in (self.g_wait, self.g_zero, self.g_half, self.g_nopts, self.g_only):
            self.assertEqual((games[gid]["score_a"], games[gid]["score_b"], games[gid]["winner"]), (0, 0, ""), gid)
        self.assertEqual(games[self.g_tie]["winner"], "무승부")
        self.assertEqual(games[self.g_win]["winner"], self.a)

    def test_player_game_log_shows_pending_instead_of_fake_draw(self):
        log = {g["game_id"]: g["result_str"] for g in db.get_player_game_log(self.pa)}
        self.assertEqual(log, {self.g_win: "승 (10:6)", self.g_nopts: "결과 미집계"})
        data = self.get_json(f"/api/players/{self.pa}", lite=1, fresh=1)
        self.assertEqual({g["game_id"]: g["result_str"] for g in data["game_log"]}, log)
        self.assertNotIn("무 (0:0)", json.dumps(data, ensure_ascii=False))

    def test_region_rankings_shared_base_matches_direct_aggregation(self):
        """지역 순위(10.8초 → 메모리 계산): 미리 읽어 둔 전체 팀 전적·선수 요약으로 계산한 결과가 DB를 직접 집계한 결과와 같다."""
        all_teams = db.get_team_rankings()
        all_players = db.get_player_stats_summary(include_unknown=True)
        snapshot = json.dumps([all_teams, all_players], ensure_ascii=False, sort_keys=True, default=str)
        for level in ("시·도별", "시·군·구별"):
            for cat, sido in (("전체", "전체"), (self.CATN, "전체"), (CAT, "서울특별시"), ("전체", "제주특별자치도"), (BULK_CAT, "부산광역시")):
                direct = db.get_region_rankings(category_filter=cat, sido_filter=sido, level=level)
                shared = db.get_region_rankings(category_filter=cat, sido_filter=sido, level=level,
                                                team_rows=all_teams, players=all_players)
                self.assertEqual(shared, direct, (level, cat, sido))
        self.assertEqual(json.dumps([all_teams, all_players], ensure_ascii=False, sort_keys=True, default=str), snapshot, "넘긴 목록을 바꾸면 안 된다")

    def test_region_rankings_tolerate_live_rows_without_label(self):
        """사전 집계에 아직 없는 신규 선수는 실시간 계산 행(player_label 없음)으로 선수 요약에 섞인다 → 지역 순위가 500 이 되면 안 된다."""
        live = web_server._fetch_player_summary_live(self.pa)
        self.assertNotIn("player_label", live)
        rows = db.get_region_rankings(category_filter=self.CATN, level="시·군·구별", team_rows=db.get_team_rankings(), players=[live])
        mvp = {r["region_full"]: r["region_mvp"] for r in rows}
        self.assertEqual(mvp["제주특별자치도 제주시"], f"{self.a} #4 무승부알파일 (평균 5.0점)")
        nameless = dict(live, name_display="미등록", real_name="")
        rows = db.get_region_rankings(category_filter=self.CATN, level="시·도별", team_rows=db.get_team_rankings(), players=[nameless])
        self.assertEqual(rows[0]["region_mvp"], f"{self.a} #4 (이름 미등록) (평균 5.0점)")
        # 등번호가 비어 있는 행도 "#None" 으로 찍히지 않는다(등번호 0 은 그대로 보인다)
        for jersey, shown in ((None, "#미상"), ("", "#미상"), ("0", "#0"), (0, "#0")):
            rows = db.get_region_rankings(category_filter=self.CATN, level="시·도별", team_rows=db.get_team_rankings(),
                                          players=[dict(live, jersey_no=jersey)])
            self.assertEqual(rows[0]["region_mvp"], f"{self.a} {shown} 무승부알파일 (평균 5.0점)", repr(jersey))

    def test_region_rankings_api_uses_memory_bases_and_cache(self):
        web_server._cache_clear()
        self.get_json(f"/api/players/{self.pa}", lite=1)     # 신규 선수 상세를 먼저 열면 실시간 계산 행이 선수 요약 맵에 들어간다
        regions = self.get_json("/api/rankings/regions", level="시·군·구별", category=self.CATN)["regions"]
        got = {r["region_full"]: (r["team_count"], r["total_games"], r["total_wins"]) for r in regions}
        self.assertEqual(got, {"제주특별자치도 제주시": (1, 2, 1), "제주특별자치도 서귀포시": (1, 2, 0)})   # 전적 없는 감마는 안 들어간다
        self.assertEqual({r["region_full"]: r["region_mvp"] for r in regions}["제주특별자치도 제주시"],
                         f"{self.a} #4 무승부알파일 (평균 5.0점)")
        self.assertNotIn(self.c, json.dumps(regions, ensure_ascii=False))
        # 기본 행이 메모리에 있으면 다른 조건의 첫 요청도 DB 집계를 다시 돌리지 않는다
        with mock.patch.object(db, "get_team_rankings", wraps=db.get_team_rankings) as m_t, \
                mock.patch.object(db, "get_player_stats_summary", wraps=db.get_player_stats_summary) as m_p, \
                mock.patch.object(db, "get_region_rankings", wraps=db.get_region_rankings) as m_r:
            sido_rows = self.get_json("/api/rankings/regions", level="시·도별", category=self.CATN)["regions"]
            self.get_json("/api/rankings/regions", level="시·도별", category=self.CATN)             # 두 번째는 응답 캐시
        self.assertEqual(m_r.call_count, 1)
        m_t.assert_not_called()
        m_p.assert_not_called()
        self.assertEqual([(r["region_full"], r["team_count"], r["total_games"]) for r in sido_rows], [("제주특별자치도", 2, 4)])
        self.assertEqual(self.get_json("/api/rankings/regions", level="없는 단위")["regions"],
                         self.get_json("/api/rankings/regions", level="시·도별")["regions"])

    def test_team_directory_uses_the_same_record_rule(self):
        d = self.get_json("/api/teams/directory", query=self.PREFIX.strip())
        rows = {t["team_name"]: t for t in d["teams"]}
        self.assertEqual(set(rows), {self.a, self.b, self.c})
        self.assertEqual(rows[self.a]["record_str"], "1승 0패 1무 (50.0%)")
        self.assertEqual(rows[self.a]["games"], 2)
        self.assertNotIn("record_str", rows[self.c])                               # 기본값("경기 수집 대기")은 defaults 로 한 번만
        self.assertEqual(d["defaults"]["record_str"], "경기 수집 대기")
        self.assertEqual(rows[self.c]["games"], 0)

    def test_refresh_script_uses_the_same_aggregation_and_is_gated(self):
        with open(os.path.join(ROOT, "refresh_pg_summary_cache.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn("db.get_team_rankings()", src)                     # 팀 사전 집계 = db.get_team_rankings (rec_v 포함)
        self.assertNotIn('execute("TRUNCATE', src)
        self.assertIn('cur.execute("DELETE FROM team_summary_cache")', src)
        import refresh_pg_summary_cache as rps
        self.assertFalse(os.environ.get("DATABASE_URL"))
        with mock.patch.object(rps, "main", side_effect=AssertionError("테스트에서 재집계가 실행되면 안 된다")) as m:
            with mock.patch.dict(os.environ, {"HOOPSTAT_AUTO_REFRESH_SUMMARY": "1"}):
                self.assertIs(rps.refresh_all(), False)                  # DATABASE_URL 이 없으면 스위치가 켜져 있어도 돌지 않는다
            self.assertIs(rps.refresh_all(), False)
        m.assert_not_called()
        fn = src[src.index("def refresh_all()"):]
        self.assertLess(fn.index('os.environ.get("DATABASE_URL"'), fn.index("HOOPSTAT_AUTO_REFRESH_SUMMARY\", \"\")"))
        self.assertLess(fn.index("HOOPSTAT_AUTO_REFRESH_SUMMARY\", \"\")"), fn.index("    main()"))


class TestW1RankingSeasonFallback(W1Base):
    """④ 새해 초(2027-01-01) 빈 순위표 방지: 올해 시즌에 기준을 채운 선수가 3명 미만이면 직전 시즌 순위를 기본으로 보여 준다."""

    PREFIX = "W1시즌 "
    CATN = "W1 시즌검증"

    def setUp(self):
        super().setUp()
        web_server._cache_clear()

    def tearDown(self):
        self._purge_prefix(self.PREFIX)     # 캐시도 함께 비운다
        super().tearDown()

    @staticmethod
    def _at(y, m, d):
        import datetime
        return mock.patch.object(web_server, "_kst_now", return_value=datetime.datetime(y, m, d, 0, 30, 0))

    def _rank(self, **params):
        return self.get_json("/api/rankings/players", **params)

    def _seed_season(self, date, jerseys):
        ta, tb = self.PREFIX + "가", self.PREFIX + "나"
        for t in (ta, tb):
            self._exec("INSERT OR IGNORE INTO teams (team_name, region_sido, region_sigungu, category) VALUES (?, '서울특별시', '강남구', ?)", (t, self.CATN))
        gid = self._add_game("W1 새해컵", date, self.CATN, ta, tb)
        for j in jerseys:
            self._add_events(gid, self._add_player(ta, j, f"새해선수{j}", 1, self.CATN), "2점", 2)
        web_server._cache_clear()

    def test_new_year_falls_back_to_previous_season(self):
        with self._at(2027, 1, 1):
            d = self._rank()
            self.assertEqual((d["period"], d["requested_period"], d["fallback"], d["fallback_from"], d["season"]),
                             ("2026", "current", True, "2027", "2027"))
            self.assertGreaterEqual(d["total"], 3)
            names = [p["name_display"] for p in d["players"]]
            self.assertEqual(names[0], "김득점")
            self.assertIn("이공헌", names)                       # 선수 실명 전체 노출 규칙 유지(비공개 플래그 선수도 실명)
            self.assertNotIn("미등록", names)
            for alias in ("current", "season", " "):
                d2 = self._rank(period=alias)
                self.assertEqual((d2["period"], d2["fallback"], d2["fallback_from"]), ("2026", True, "2027"), alias)
            # 폴백한 시즌 기준으로 필터·페이징이 이어진다
            p1 = self._rank(category=CAT, limit=5)
            p2 = self._rank(category=CAT, limit=5, offset=5)
            self.assertEqual((p1["period"], p2["period"], p1["has_more"]), ("2026", "2026", True))
            self.assertFalse({p["player_id"] for p in p1["players"]} & {p["player_id"] for p in p2["players"]})

    def test_explicit_year_never_falls_back(self):
        with self._at(2027, 1, 1):
            d = self._rank(period="2027")
            self.assertEqual((d["period"], d["requested_period"], d["fallback"], d["fallback_from"], d["total"], d["players"]),
                             ("2027", "2027", False, "", 0, []))
            d = self._rank(period="2026")
            self.assertEqual((d["period"], d["fallback"], d["fallback_from"]), ("2026", False, ""))
            self.assertGreaterEqual(d["total"], 3)
            d = self._rank(period="all")
            self.assertEqual((d["period"], d["fallback"]), ("all", False))

    def test_no_fallback_during_the_season(self):
        with self._at(2026, 12, 25):
            d = self._rank()
            self.assertEqual((d["period"], d["requested_period"], d["fallback"], d["fallback_from"], d["season"]),
                             ("2026", "current", False, "", "2026"))
            self.assertGreaterEqual(d["total"], 3)

    def test_threshold_is_three_qualified_players(self):
        self._seed_season("2027-01-01", (41, 42))
        with self._at(2027, 1, 2):
            d = self._rank()
            self.assertEqual((d["period"], d["fallback"]), ("2026", True))        # 새 시즌 2명 → 아직 직전 시즌
        self._seed_season("2027-01-02", (43,))
        with self._at(2027, 1, 2):
            d = self._rank()
            self.assertEqual((d["period"], d["fallback"], d["fallback_from"], d["total"]), ("2027", False, "", 3))
            self.assertEqual({p["name_display"] for p in d["players"]}, {"새해선수41", "새해선수42", "새해선수43"})

    def test_empty_rows_do_not_count_as_a_started_season(self):
        rows = [{"jersey_no": "1", "games_played": 0}, {"jersey_no": "2", "games_played": 0}, {"jersey_no": "3", "games_played": 0},
                {"jersey_no": "4", "games_played": 2}, {"jersey_no": "미상", "games_played": 9}, {"jersey_no": "5", "games_played": 9, "pro_badge": "KBL"}]
        with mock.patch.object(web_server, "_psc_base_rows", return_value=rows):
            self.assertEqual(web_server._rank_qualified_count("2027", 0), 1)
            self.assertEqual(web_server._rank_qualified_count("2027", 1), 1)
            self.assertEqual(web_server._rank_qualified_count("2027", 3), 0)
        with self._at(2027, 1, 1):
            d = self._rank(min_games=0)
            self.assertEqual((d["period"], d["fallback"]), ("2026", True))

    def test_both_seasons_empty_keeps_current_year(self):
        with self._at(2031, 1, 1):
            d = self._rank()
            self.assertEqual((d["period"], d["fallback"], d["fallback_from"], d["total"], d["players"]), ("2031", False, "", 0, []))

    def test_frontend_shows_season_note(self):
        self.assertIn('id="rp-season-note"', self._read("index.html"))
        js = self._read("app.js")
        note = self._js_fn(js, "function syncRankSeasonNote(")
        for needle in ("data.fallback && data.fallback_from", "rp-season-note", "시즌 순위를 보여 드립니다", "note.hidden = false"):
            self.assertIn(needle, note)
        self.assertIn("rankPeriod: 'current'", js)
        self.assertIn("syncRankSeasonNote(", self._js_fn(js, "async function loadPlayerRankings("))
        self.assertIn(".season-fallback-note", self._read("styles.css"))


class TestW1OfficialRecordsPaging(W1Base):
    """⑥ 공식 기록(5.2MB · 16만 DOM) → 서버 페이징(limit/offset, 기본 100건) + 10분 캐시."""

    N_A, N_B = 150, 80

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        rows = [("w1-qa", "W1 공식리그", "예선", "W1 공식검증", "W1공식A", str(i % 100), f"공식선수A{i:03d}", 4, 400 - i, 8, 4, 2, 1,
                 "내부비고-w1", "https://example.com/w1-internal-source") for i in range(cls.N_A)]
        rows += [("w1-qa", "W1 공식리그 B조", "예선", "W1 공식검증", "W1공식B", str(i % 100), f"공식선수B{i:03d}", 2, 7, 3, 1, 0, 0, "", "")
                 for i in range(cls.N_B)]                                           # 득점이 모두 같은 80행(페이지 경계 안정성)
        cls._execmany(
            "INSERT INTO official_records (source, league_name, stage, category, team_name, jersey_no, player_name,"
            " games, pts, reb, ast, stl, blk, note, source_url) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            rows,
        )
        web_server._cache_clear()

    @classmethod
    def tearDownClass(cls):
        cls._exec("DELETE FROM official_records WHERE source = 'w1-qa'")
        web_server._cache_clear()
        super().tearDownClass()

    def _page(self, **params):
        return self.get_json("/api/official-records", **params)

    def test_default_page_is_100_rows_with_totals(self):
        total = self._rows("SELECT COUNT(*) AS n FROM official_records")[0]["n"]
        self.assertEqual(total, self.N_A + self.N_B)
        r = client.get("/api/official-records")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual((len(d["records"]), d["total"], d["limit"], d["offset"], d["has_more"]), (100, total, 100, 0, True))
        self.assertEqual(set(d), {"records", "total", "limit", "offset", "has_more"})
        first = d["records"][0]
        self.assertEqual(tuple(first), db.OFFICIAL_LIST_COLUMNS)                    # 화면에 쓰는 열만
        self.assertEqual((first["team_name"], first["player_name"], first["pts"], first["games"], first["ppg"], first["rpg"]),
                         ("W1공식A", "공식선수A000", 400, 4, 100.0, 2.0))
        for hidden in ("내부비고-w1", "w1-internal-source", '"note"', '"source_url"', '"stage"'):
            self.assertNotIn(hidden, r.text)
        self.assertLess(len(r.content), 40_000)                                    # 한 번에 5.2MB → 수십 KB

    def test_pages_are_stable_and_complete(self):
        seen, offset = [], 0
        while True:
            d = self._page(limit=100, offset=offset)
            seen += [rec["id"] for rec in d["records"]]
            if not d["has_more"]:
                break
            offset += 100
        self.assertEqual(offset, 200)
        expected = [r["id"] for r in self._rows("SELECT id FROM official_records ORDER BY team_name, pts DESC, id")]
        self.assertEqual(seen, expected)                                            # 겹치거나 빠지는 행 없이 전부
        self.assertEqual(len(set(seen)), self.N_A + self.N_B)

    def test_limit_and_offset_are_clamped(self):
        d = self._page(limit=500)
        self.assertEqual((d["limit"], len(d["records"]), d["has_more"]), (200, 200, True))
        for bad in (0, -9):
            d = self._page(limit=bad)
            self.assertEqual((d["limit"], len(d["records"])), (1, 1), bad)
        self.assertEqual(self._page(offset=-5)["offset"], 0)
        d = self._page(offset=999_999)
        self.assertEqual((d["records"], d["has_more"], d["total"]), ([], False, self.N_A + self.N_B))
        self.assertEqual(self._page(offset=10**12)["offset"], web_server._MAX_PAGE_OFFSET)
        for bad in ("abc", "1.5"):
            self.assertEqual(client.get("/api/official-records", params={"limit": bad}).status_code, 422, bad)

    def test_search_and_team_filter_count_the_whole_set(self):
        d = self._page(team="W1공식B")
        self.assertEqual((d["total"], len(d["records"]), d["has_more"]), (self.N_B, self.N_B, False))
        d = self._page(query="공식선수A01")
        self.assertEqual((d["total"], [r["player_name"] for r in d["records"]]), (10, [f"공식선수A01{k}" for k in range(10)]))
        d = self._page(query="b조", limit=50)                                        # 리그명 검색(대소문자 무시)
        self.assertEqual((d["total"], len(d["records"]), d["has_more"]), (self.N_B, 50, True))
        d = self._page(query="없는검색어zz")
        self.assertEqual((d["total"], d["records"], d["has_more"]), (0, [], False))

    def test_full_list_is_read_from_db_once(self):
        web_server._cache_clear()
        with mock.patch.object(db, "get_official_record_rows", wraps=db.get_official_record_rows) as m:
            for off in (0, 100, 200):
                self._page(offset=off)
            self._page(query="b조")
            self._page(team="W1공식A", limit=10)
        loads = [c for c in m.call_args_list if c.kwargs.get("conn") is None]   # 연결을 넘겨받은 안쪽 호출은 같은 적재의 일부
        self.assertEqual(len(loads), 1)

    def test_frontend_requests_pages_and_appends(self):
        js = self._read("app.js")
        self.assertIn("const OFFICIAL_PAGE_SIZE = 100;", js)
        fn = self._js_fn(js, "async function loadOfficialRecords(")
        for needle in ("limit=${OFFICIAL_PAGE_SIZE}&offset=${offset}", "data.has_more", "insertAdjacentHTML"):
            self.assertIn(needle, fn)
        self.assertIn('data-hs-act="officialMore"', js)
        self.assertIn("officialMore: () => loadOfficialRecords(true)", js)


class TestW1TeamDirectoryPaging(W1Base):
    """⑥ 전국 팀 지도(4.8초 · 2.1MB) → 메모리 계산 + 경량 필드 + 목록 페이징(지도 좌표는 첫 요청에만) + 10분 캐시."""

    PREFIX = "W1지도 "
    CATN = "W1 지도검증"
    N = 130
    SLIM_KEYS = {"team_name", "team_type", "category", "region_full", "games", "lat", "lng", "address", "gender", "inquiry_info", "record_str", "avg_pts"}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._execmany(
            "INSERT INTO teams (team_name, region_sido, region_sigungu, category, team_type, lat, lng, address, inquiry_info)"
            " VALUES (?, '강원특별자치도', '춘천시', ?, '유소년클럽', ?, ?, ?, ?)",
            [(f"{cls.PREFIX}{i:03d}", cls.CATN, (37.8 + i * 0.001) if i % 2 == 0 else None, (127.7 + i * 0.001) if i % 2 == 0 else None,
              "강원특별자치도 춘천시 체육관로 1" if i == 0 else "", "체육관 안내 데스크 문의" if i == 1 else "") for i in range(cls.N)],
        )
        web_server._cache_clear()

    def _dir(self, **params):
        return self.get_json("/api/teams/directory", **params)

    def test_first_page_shape_and_slim_rows(self):
        d = self._dir(category=self.CATN)
        self.assertEqual(set(d), {"total", "with_coords", "defaults", "teams", "limit", "offset", "has_more", "map_teams"})
        self.assertEqual((d["total"], d["with_coords"], d["limit"], d["offset"], d["has_more"], len(d["teams"]), len(d["map_teams"])),
                         (self.N, 65, 60, 0, True, 60, 65))
        self.assertEqual(d["defaults"], {"gender": "혼성", "inquiry_info": "협회·구단 공식 채널 문의", "record_str": "경기 수집 대기", "avg_pts": 0.0})
        for t in d["teams"] + d["map_teams"]:
            self.assertLessEqual(set(t), self.SLIM_KEYS)
            self.assertEqual(t["region_full"], "강원특별자치도 춘천시")
        self.assertTrue(all("lat" in t and "lng" in t for t in d["map_teams"]))
        rows = {t["team_name"]: t for t in d["teams"]}
        self.assertEqual(rows[self.PREFIX + "000"]["address"], "강원특별자치도 춘천시 체육관로 1")
        self.assertEqual(rows[self.PREFIX + "001"]["inquiry_info"], "체육관 안내 데스크 문의")
        self.assertEqual(set(rows[self.PREFIX + "003"]), {"team_name", "team_type", "category", "region_full", "games"})   # 기본값·빈 값은 생략

    def test_table_pages_continue_without_resending_map_points(self):
        names = []
        for off in (0, 60, 120):
            d = self._dir(category=self.CATN, offset=off)
            names += [t["team_name"] for t in d["teams"]]
            self.assertEqual("map_teams" in d, off == 0, off)
            self.assertEqual((d["offset"], d["has_more"], d["total"]), (off, off + 60 < self.N, self.N))
        self.assertEqual(names, [f"{self.PREFIX}{i:03d}" for i in range(self.N)])
        d = self._dir(category=self.CATN, limit=1000)
        self.assertEqual((d["limit"], len(d["teams"]), d["has_more"]), (200, self.N, False))
        self.assertEqual(self._dir(category=self.CATN, limit=0)["limit"], 1)
        self.assertEqual(self._dir(category=self.CATN, offset=-3)["offset"], 0)

    def test_same_result_as_direct_db_aggregation_but_smaller(self):
        direct_all = db.get_teams_directory()
        whole = self._dir(limit=200)
        self.assertEqual(whole["total"], len(direct_all))
        self.assertEqual([t["team_name"] for t in whole["teams"]], [t["team_name"] for t in direct_all[:200]])
        self.assertEqual({t["team_name"]: t["games"] for t in whole["teams"]}, {t["team_name"]: t["games"] for t in direct_all[:200]})
        direct = db.get_teams_directory(category=self.CATN, query="w1지도 00")
        api = self._dir(category=self.CATN, query="w1지도 00")
        self.assertEqual([t["team_name"] for t in api["teams"]], [t["team_name"] for t in direct])
        self.assertEqual(api["total"], 10)
        legacy = len(json.dumps(direct_all, ensure_ascii=False).encode("utf-8"))
        slim = len(client.get("/api/teams/directory").content)
        self.assertLess(slim, legacy * 0.7, (slim, legacy))

    def test_memory_bases_and_response_cache(self):
        self._dir(category=self.CATN)                                               # 기본 행(팀 마스터 · 팀 전적) 예열
        with mock.patch.object(db, "get_team_rankings", wraps=db.get_team_rankings) as m_t, \
                mock.patch.object(db, "get_all_teams", wraps=db.get_all_teams) as m_a, \
                mock.patch.object(db, "get_teams_directory", wraps=db.get_teams_directory) as m_d:
            self._dir(category=self.CATN, offset=60)
            self._dir(category=self.CATN, offset=60)                                # 같은 요청 → 응답 캐시
            self._dir(sido="강원특별자치도")
            self._dir(query="W1지도 00")
            self._dir(query="W1지도 00")                                             # 자유 검색어는 캐시하지 않는다(키 폭증 방지)
        m_t.assert_not_called()
        m_a.assert_not_called()
        self.assertEqual(m_d.call_count, 4)
        for kw in m_d.call_args_list:
            self.assertIsNotNone(kw.kwargs.get("teams"))
            self.assertIsNotNone(kw.kwargs.get("rankings"))

    def test_frontend_uses_map_points_and_paging(self):
        js = self._read("app.js")
        self.assertIn("const MAP_PAGE_SIZE = 60;", js)
        fn = self._js_fn(js, "async function loadTeamsMap(")
        for needle in ("limit=${MAP_PAGE_SIZE}", "data.map_teams", "data.defaults"):
            self.assertIn(needle, fn)
        self.assertIn('data-hs-act="mapMore"', js)
        self.assertIn("mapMore: () => loadTeamsMap(true)", js)


class TestW1AccountDeletion(W1Base):
    """⑦ 앱 내 회원 탈퇴: DELETE /api/auth/account(비밀번호 확인 → 계정 삭제, 게시글은 작성자 익명화) + /account-deletion 페이지."""

    PW = "qa-pass-1234"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        conn = db.get_connection()
        try:
            web_server._ensure_batch_d_tables(conn)
            web_server._ensure_favorites_table(conn)
        finally:
            conn.close()

    def _member(self, email, name="탈퇴검증회원"):
        reg = self._register(email, password=self.PW, name=name)
        return {"X-HS-Token": reg["token"]}, int(reg["user"]["id"])

    def _delete(self, headers=None, body=None, method="DELETE", url="/api/auth/account"):
        kw = {"headers": headers or {}}
        if body is not None:
            kw["json"] = body
        return client.request(method, url, **kw)

    def _user_exists(self, uid):
        return bool(self._rows("SELECT id FROM users WHERE id = ?", (uid,)))

    def _count(self, table, uid):
        return self._rows(f"SELECT COUNT(*) AS n FROM {table} WHERE user_id = ?", (uid,))[0]["n"]

    def test_page_is_public_and_script_safe(self):
        r = client.get("/account-deletion")
        self.assertEqual(r.status_code, 200)
        self.assertIn("text/html", r.headers["content-type"])
        csp = r.headers.get("content-security-policy", "")
        for needle in ("script-src 'self'", "frame-ancestors 'none'", "connect-src 'self'", "form-action 'self'"):
            self.assertIn(needle, csp)
        self.assertIn("public", r.headers.get("cache-control", ""))                 # 로그인 없이 열리는 안내 페이지(개인정보는 HTML 에 없다)
        for needle in ("<title>회원 탈퇴", 'id="del-form"', 'id="del-email"', 'id="del-pw"', 'id="del-agree"', 'id="del-submit"',
                       'id="del-done"', 'id="del-msg"', "탈퇴한 회원", 'href="/request-removal"', 'href="/privacy"',
                       "/static/account_deletion.js?v=20261225w2", "/static/pages.css?v=20261225w2"):
            self.assertIn(needle, r.text)
        html = self._read("account_deletion.html")
        self.assertEqual(re.findall(r"<script(?![^>]*\bsrc=)[^>]*>", html), [])
        self.assertIsNone(re.search(r"\son[a-z]+\s*=", html))
        js = client.get("/static/account_deletion.js")
        self.assertEqual(js.status_code, 200)
        for needle in ("call('DELETE', '/api/auth/account', { password: password }, token)", "call('POST', '/api/auth/account/delete'",
                       "'/api/auth/me'", "'/api/auth/login'", "headers['X-HS-Token'] = token", "localStorage.removeItem(TOKEN_KEY)"):
            self.assertIn(needle, js.text)
        self.assertNotIn("innerHTML", js.text)
        legacy = client.get("/account_deletion.html", follow_redirects=False)
        self.assertEqual((legacy.status_code, legacy.headers.get("location")), (301, "/account-deletion"))
        for old, new in (("/privacy.html", "/privacy"), ("/terms.html", "/terms"), ("/request_removal.html", "/request-removal")):
            rr = client.get(old, follow_redirects=False)
            self.assertEqual((rr.status_code, rr.headers.get("location")), (301, new), old)

    def test_entry_links_in_app_menus(self):
        index = self._read("index.html")
        self.assertEqual(index.count('href="/account-deletion"'), 3)                # 로그인 창(내 계정) · 모바일 더보기 · 하단
        for needle in ('<a href="/account-deletion" id="auth-delete-link">회원 탈퇴</a>',
                       'class="btn-ghost mobile-more-link" data-user-only href="/account-deletion"'):
            self.assertIn(needle, index)
        self.assertIn("[data-user-only]", self._read("app.js"))
        self.assertIn('<a href="/account-deletion">회원 탈퇴</a>', self._read("auth.html"))
        for page in ("privacy.html", "terms.html", "account_deletion.html"):
            self.assertIn('href="/account-deletion"', self._read(page), page)
        self.assertIn('href="/account-deletion"', client.get("/login").text)

    def test_legal_pages_describe_deletion_and_version_matches_signup_record(self):
        """약관·방침 문구를 고쳤으면(회원 탈퇴 안내 추가) 가입 때 기록하는 문서 판도 같은 값이어야 한다."""
        for page in ("privacy.html", "terms.html"):
            html = self._read(page)
            m = re.search(r"문서 판: (\d{4}-\d{2}-\d{2})", html)
            self.assertIsNotNone(m, page)
            self.assertEqual(m.group(1), web_server._TERMS_VERSION, page)
            self.assertIn("탈퇴한 회원", html, page)                              # 탈퇴 뒤 게시글 처리 방식을 알린다
        email = "w1-del-termsver@example.com"
        self._register(email, password=self.PW, name="문서판확인")
        row = self._rows("SELECT terms_version FROM users WHERE email = ?", (email,))[0]
        self.assertEqual(row["terms_version"], web_server._TERMS_VERSION)

    def test_requires_login(self):
        for headers in ({}, {"X-HS-Token": "bad.token"}):
            for method, url in (("DELETE", "/api/auth/account"), ("POST", "/api/auth/account/delete")):
                r = self._delete(headers, {"password": self.PW}, method, url)
                self.assertEqual(r.status_code, 401, (method, headers))
                self.assertEqual(r.headers.get("cache-control"), "private, no-store")
        self.assertEqual(client.get("/api/auth/account").status_code, 405)

    def test_requires_current_password(self):
        h, uid = self._member("w1-del-nopw@example.com")
        for body in (None, {}, {"password": ""}, {"password": 1234}, {"password": None}, {"pw": self.PW}, {"password": "x" * 201}):
            r = self._delete(h, body)
            self.assertEqual(r.status_code, 400, body)
            self.assertEqual(r.json()["code"], "password_required", body)
            self.assertEqual(r.headers.get("cache-control"), "private, no-store")
        r = client.request("DELETE", "/api/auth/account", headers=h, content=b"not-json")
        self.assertEqual((r.status_code, r.json()["code"]), (400, "password_required"))
        r = self._delete(h, {"password": "wrong-pass-0000"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json()["detail"], "비밀번호가 올바르지 않습니다.")
        self.assertTrue(self._user_exists(uid))
        self.assertTrue(client.get("/api/auth/me", headers=h).json()["logged_in"])

    def test_delete_removes_account_and_anonymizes_posts(self):
        email = "w1-del-main@example.com"
        h, uid = self._member(email, name="탈퇴예정자")
        other_h, other_uid = self._member("w1-del-other@example.com", name="남는회원")
        fav = {"players": [IDS["scorer"]], "teams": [{"name": TEAM_A, "cat": CAT}]}
        self.assertEqual(client.put("/api/user/favorites", json=fav, headers=h).status_code, 200)
        self.assertEqual(client.put("/api/user/favorites", json={"players": [IDS["fg"]], "teams": []}, headers=other_h).status_code, 200)
        post = client.post("/api/board", json={"prefix": "문의", "title": "W1 탈퇴 전 문의", "content": "기록 정정 부탁드립니다"}, headers=h).json()["id"]
        other_post = client.post("/api/board", json={"title": "W1 남는 글", "content": "남는 내용입니다"}, headers=other_h).json()["id"]
        notice_mine = client.post("/api/tournaments/recruit", json={"title": "W1 회원 주최 대회"}, headers=h).json()["id"]
        notice_org = client.post("/api/tournaments/recruit", json={"title": "W1 협회 주최 대회", "organizer": "QA 농구협회"}, headers=h).json()["id"]
        other_notice = client.post("/api/tournaments/recruit", json={"title": "W1 남는 회원 대회"}, headers=other_h).json()["id"]
        apply_body = {"team_name": "W1 신청팀", "contact_name": "담당자", "contact_phone": "010-1234-5678"}
        for hh in (h, other_h):
            r = client.post(f"/api/tournaments/recruit/{other_notice}/apply", json=apply_body, headers=hh)
            self.assertEqual(r.status_code, 200, r.text[:200])
        self._exec("INSERT INTO password_reset_codes (user_id, email, created_at) VALUES (?, ?, '2026-12-25 09:00:00')", (uid, email))
        self.assertEqual(self._rows("SELECT organizer FROM tournament_notices WHERE id = ?", (notice_mine,))[0]["organizer"], "탈퇴예정자")
        for table in ("user_favorites", "tournament_applications", "password_reset_codes"):
            self.assertEqual(self._count(table, uid), 1, table)

        r = self._delete(h, {"password": self.PW})
        self.assertEqual(r.status_code, 200, r.text[:300])
        self.assertEqual(r.headers.get("cache-control"), "private, no-store")
        body = r.json()
        self.assertEqual((body["ok"], body["deleted"]), (True, True))
        self.assertIn("탈퇴가 완료", body["message"])

        # 계정 · 찜 목록 · 참가 신청(연락처) · 재설정 기록은 즉시 삭제
        self.assertFalse(self._user_exists(uid))
        self.assertEqual(self._rows("SELECT COUNT(*) AS n FROM users WHERE email = ?", (email,))[0]["n"], 0)
        for table in ("user_favorites", "tournament_applications", "password_reset_codes"):
            self.assertEqual(self._count(table, uid), 0, table)
        # 게시글은 남기되 작성자를 익명화하고 회원 연결을 끊는다
        row = self._rows("SELECT author_name, author_role, user_id, title, content FROM board_posts WHERE id = ?", (post,))[0]
        self.assertEqual(row, {"author_name": "탈퇴한 회원", "author_role": "", "user_id": None, "title": "W1 탈퇴 전 문의", "content": "기록 정정 부탁드립니다"})
        notices = {n["id"]: n for n in self._rows("SELECT id, organizer, user_id FROM tournament_notices WHERE id IN (?, ?)", (notice_mine, notice_org))}
        self.assertEqual((notices[notice_mine]["organizer"], notices[notice_mine]["user_id"]), ("탈퇴한 회원", None))
        self.assertEqual((notices[notice_org]["organizer"], notices[notice_org]["user_id"]), ("QA 농구협회", None))   # 단체명은 공고 내용 → 유지
        public = client.get("/api/board").text + client.get("/api/tournaments/recruit").text
        self.assertNotIn("탈퇴예정자", public)
        self.assertIn("탈퇴한 회원", public)
        # 다른 회원의 정보는 그대로
        self.assertTrue(self._user_exists(other_uid))
        self.assertEqual((self._count("user_favorites", other_uid), self._count("tournament_applications", other_uid)), (1, 1))
        self.assertEqual(self._rows("SELECT author_name, user_id FROM board_posts WHERE id = ?", (other_post,))[0],
                         {"author_name": "남는회원", "user_id": other_uid})
        # 예전 로그인 토큰은 더 이상 통하지 않는다
        self.assertFalse(client.get("/api/auth/me", headers=h).json()["logged_in"])
        self.assertEqual(client.get("/api/user/favorites", headers=h).status_code, 401)
        self.assertEqual(client.post("/api/board", json={"title": "W1 탈퇴 후 글", "content": "쓰면 안 됩니다"}, headers=h).status_code, 401)
        self.assertEqual(self._delete(h, {"password": self.PW}).status_code, 401)   # 두 번 눌러도 안전
        self.assertEqual(client.post("/api/auth/login", json={"email": email, "password": self.PW}).status_code, 401)
        # 같은 이메일로 다시 가입할 수 있고, 새 계정에 예전 정보가 붙지 않는다
        again = self._register(email, password=self.PW, name="다시가입")
        self.assertNotEqual(int(again["user"]["id"]), uid)
        fav2 = client.get("/api/user/favorites", headers={"X-HS-Token": again["token"]}).json()
        self.assertEqual((fav2["exists"], fav2["favorites"]), (False, {"players": [], "teams": []}))
        self.assertFalse(client.get("/api/auth/me", headers=h).json()["logged_in"], "예전 토큰이 새 계정으로 살아나면 안 된다")

    def test_wrong_password_limit_and_post_alias(self):
        h, uid = self._member("w1-del-limit@example.com")
        for i in range(5):
            self.assertEqual(self._delete(h, {"password": f"wrong-{i}-0000"}).status_code, 403, i)
        r = self._delete(h, {"password": self.PW})
        self.assertEqual(r.status_code, 429)                                        # 5번 틀리면 맞는 비밀번호도 10분 대기
        self.assertTrue(r.headers.get("retry-after"))
        self.assertTrue(self._user_exists(uid))
        with web_server._RL_LOCK:
            web_server._RL_FORM.clear()
        r = self._delete(h, {"password": self.PW}, "POST", "/api/auth/account/delete")   # DELETE 본문이 막힌 환경용 POST 주소
        self.assertEqual(r.status_code, 200, r.text[:200])
        self.assertEqual(r.json()["deleted"], True)
        self.assertFalse(self._user_exists(uid))

    def test_failure_rolls_back_everything(self):
        h, uid = self._member("w1-del-rollback@example.com", name="롤백회원")
        self.assertEqual(client.put("/api/user/favorites", json={"players": [IDS["scorer"]], "teams": []}, headers=h).status_code, 200)
        post = client.post("/api/board", json={"title": "W1 롤백 검증 글", "content": "남아 있어야 합니다"}, headers=h).json()["id"]
        real = web_server._account_delete_statements

        def broken(u, name):
            stmts = real(u, name)
            return stmts[:-1] + [("DELETE FROM w1_no_such_table WHERE id = ?", (u,))] + stmts[-1:]

        with mock.patch.object(web_server, "_account_delete_statements", side_effect=broken), mock.patch("builtins.print"):
            r = self._delete(h, {"password": self.PW})
        self.assertEqual(r.status_code, 503)
        self.assertIn("지워진 정보는 없습니다", r.json()["detail"])
        self.assertNotIn("w1_no_such_table", r.text)
        self.assertTrue(self._user_exists(uid))
        self.assertEqual(self._count("user_favorites", uid), 1)
        self.assertEqual(self._rows("SELECT author_name, user_id FROM board_posts WHERE id = ?", (post,))[0], {"author_name": "롤백회원", "user_id": uid})
        self.assertTrue(client.get("/api/auth/me", headers=h).json()["logged_in"])
        self.assertEqual(self._delete(h, {"password": self.PW}).status_code, 200)   # 원인이 사라지면 정상 탈퇴

    def test_public_lists_do_not_expose_member_ids(self):
        h, _uid = self._member("w1-del-board@example.com", name="게시판회원")
        client.post("/api/board", json={"title": "W1 공개 목록 검증", "content": "회원 번호가 나가면 안 됩니다"}, headers=h)
        client.post("/api/tournaments/recruit", json={"title": "W1 공개 목록 대회"}, headers=h)
        posts = self.get_json("/api/board")["posts"]
        self.assertTrue(posts)
        for p in posts:
            self.assertEqual(set(p), {"id", "prefix", "title", "content", "author_name", "author_role", "status", "admin_reply", "created_at"})
        notices = self.get_json("/api/tournaments/recruit")["notices"]
        self.assertTrue(notices)
        for n in notices:
            self.assertNotIn("user_id", n)


class TestW1WellKnown(QABase):
    """⑦ App Links · Universal Links: 환경변수 미설정이어도 유효한 JSON, 설정하면 앱 서명·팀 ID가 들어간다."""

    FP = "14:6D:E9:83:C5:73:06:50:D8:EE:B9:95:2F:34:FC:64:16:A0:83:42:E6:1D:BE:A8:8A:04:96:B2:3F:CF:44:E5"
    EMPTY_AASA = {"applinks": {"apps": [], "details": []}}

    def _get(self, path):
        r = client.get(path, follow_redirects=False)
        self.assertEqual(r.status_code, 200, path)                                  # 리다이렉트 없이 바로 200
        self.assertTrue(r.headers["content-type"].startswith("application/json"), r.headers["content-type"])
        self.assertIn("public", r.headers.get("cache-control", ""))
        json.loads(r.content.decode("utf-8"))                                       # 유효한 JSON
        return r

    def test_valid_json_when_env_is_unset(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("HOOPSTAT_ANDROID_SHA256", None)
            os.environ.pop("HOOPSTAT_APPLE_TEAM_ID", None)
            self.assertEqual(self._get("/.well-known/assetlinks.json").json(), [])
            self.assertEqual(self._get("/.well-known/apple-app-site-association").json(), self.EMPTY_AASA)

    def test_android_asset_links_with_env(self):
        raw = f" {self.FP.lower()} , {self.FP.replace(':', '')},not-a-fingerprint; AA:BB "
        with mock.patch.dict(os.environ, {"HOOPSTAT_ANDROID_SHA256": raw}):
            data = self._get("/.well-known/assetlinks.json").json()
        self.assertEqual(data, [{
            "relation": ["delegate_permission/common.handle_all_urls"],
            "target": {"namespace": "android_app", "package_name": "app.hoopstat.mobile", "sha256_cert_fingerprints": [self.FP]},
        }])
        second = ":".join(["AB"] * 32)
        with mock.patch.dict(os.environ, {"HOOPSTAT_ANDROID_SHA256": f"{self.FP},{second}"}):   # Play 앱 서명 키 + 업로드 키
            fps = self._get("/.well-known/assetlinks.json").json()[0]["target"]["sha256_cert_fingerprints"]
        self.assertEqual(fps, [self.FP, second])
        for bad in ("<script>alert(1)</script>", "AA:BB:CC", "   ", ":".join(["ZZ"] * 32)):
            with mock.patch.dict(os.environ, {"HOOPSTAT_ANDROID_SHA256": bad}):
                self.assertEqual(self._get("/.well-known/assetlinks.json").json(), [], bad)

    def test_apple_app_site_association_with_env(self):
        with mock.patch.dict(os.environ, {"HOOPSTAT_APPLE_TEAM_ID": " abcde12345 "}):
            data = self._get("/.well-known/apple-app-site-association").json()
        details = data["applinks"]["details"]
        self.assertEqual(len(details), 1)
        self.assertEqual(details[0]["appIDs"], ["ABCDE12345.app.hoopstat.mobile"])
        comps = details[0]["components"]
        self.assertEqual(comps[-1], {"/": "*"})
        self.assertEqual([c["/"] for c in comps if c.get("exclude")], ["/api/*", "/static/*", "/admin*", "/.well-known/*"])
        for bad in ("TOO-SHORT", "ABCDE1234", "ABCDE123456", "abc de12345", '"><script>'):
            with mock.patch.dict(os.environ, {"HOOPSTAT_APPLE_TEAM_ID": bad}):
                self.assertEqual(self._get("/.well-known/apple-app-site-association").json(), self.EMPTY_AASA, bad)

    def test_package_id_matches_the_mobile_app_and_hosting_forwards_the_path(self):
        with open(os.path.join(ROOT, "mobile_app", "capacitor.config.ts"), encoding="utf-8") as f:
            self.assertIn(f"appId: '{web_server._APP_PACKAGE_ID}'", f.read())
        with open(os.path.join(ROOT, "firebase.json"), encoding="utf-8") as f:
            rewrites = json.load(f)["hosting"]["rewrites"]
        self.assertIn({"source": "**", "run": {"serviceId": "hoopstat-web", "region": "asia-northeast3"}}, rewrites)
        self.assertNotIn(".well-known", client.get("/sw.js").text)                  # 서비스 워커가 가로채지 않는다
        self.assertEqual(client.get("/.well-known/unknown-file.json").status_code, 404)


class TestW1VideoUrlSafety(W1Base):
    """⑤ 영상 URL: 저장할 때 http(s) 유튜브 주소만 받아 표준 주소로 바꾸고, 내보낼 때도 다시 검증한다(XSS 차단)."""

    PREFIX = "W1영상 "
    CATN = "W1 영상검증"
    GOOD_ID = "dQw4w9WgXcQ"
    CANON = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    BAD_URLS = (
        "javascript:alert(1)", "JaVaScRiPt:alert(document.cookie)", "data:text/html,<script>alert(1)</script>", "vbscript:msgbox(1)",
        "https://evil.example/watch?v=dQw4w9WgXcQ", "https://youtube.com.evil.example/watch?v=dQw4w9WgXcQ",
        "https://www.youtube.com@evil.example/watch?v=dQw4w9WgXcQ", "https://user:pw@www.youtube.com/watch?v=dQw4w9WgXcQ",
        'https://youtu.be/dQw4w9WgXcQ"><img src=x onerror=alert(1)>', "https://youtu.be/dQw4w9WgXcQ' onmouseover='alert(1)",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ\njavascript:alert(1)", "ftp://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://www.youtube.com:8443/watch?v=dQw4w9WgXcQ", "//www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://www.youtube.com/watch?v=short", "https://www.youtube.com/watch?v=dQw4w9WgXcQ<",
        "https://www.youtube.com/redirect?q=javascript:alert(1)", "dQw4w9WgXcQ", "https://www.youtube.com/watch?v=" + "A" * 400,
    )
    GOOD_URLS = (
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "http://youtube.com/watch?v=dQw4w9WgXcQ&t=30s", "https://youtu.be/dQw4w9WgXcQ",
        "https://youtu.be/dQw4w9WgXcQ?si=abcDEF123", "https://m.youtube.com/watch?feature=share&v=dQw4w9WgXcQ",
        "https://www.youtube.com/shorts/dQw4w9WgXcQ", "https://www.youtube.com/live/dQw4w9WgXcQ?feature=share",
        "https://www.youtube.com/embed/dQw4w9WgXcQ", "https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ",
        "youtu.be/dQw4w9WgXcQ", "www.youtube.com/watch?v=dQw4w9WgXcQ", "  https://youtu.be/dQw4w9WgXcQ  ",
        "HTTPS://WWW.YOUTUBE.COM/watch?v=dQw4w9WgXcQ",
    )
    DANGEROUS = ("javascript:", "onload=", "onmouseover", "onerror", "evil.example", "<svg", "<script", "data:text/html", "bad id here")

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ta, cls.tb = cls.PREFIX + "가", cls.PREFIX + "나"
        cls._add_team(cls.ta, cls.CATN)
        cls._add_team(cls.tb, cls.CATN)
        cls.pid = cls._add_player(cls.ta, 21, "영상검증선수", 1, cls.CATN)
        # 검증이 없던 시절에 저장된(오염된) 행을 DB에 직접 넣는다
        cls.g_js = cls._add_game("W1 오염컵", "2026-10-02", cls.CATN, cls.ta, cls.tb,
                                 yt_url="javascript:alert(document.cookie)", yt_id='"><svg onload=alert(1)>')
        cls.g_attr = cls._add_game("W1 오염컵", "2026-10-03", cls.CATN, cls.ta, cls.tb,
                                   yt_url='https://evil.example/x" onmouseover="alert(1)', yt_id=cls.GOOD_ID)
        cls.g_ok = cls._add_game("W1 오염컵", "2026-10-04", cls.CATN, cls.ta, cls.tb,
                                 yt_url="https://youtu.be/" + cls.GOOD_ID, yt_id=cls.GOOD_ID)
        for gid in (cls.g_js, cls.g_attr, cls.g_ok):
            cls._add_events(gid, cls.pid, "2점", 2, ts=100)
        cls._execmany(
            "INSERT INTO game_videos (game_id, youtube_url, youtube_id, camera_angle, quality_score, time_offset_sec, is_primary,"
            " source_type, uploader_name, created_at) VALUES (?, ?, ?, ?, ?, 0, 1, '유튜브링크', '', '2026-12-25 09:00:00')",
            [(cls.g_js, "javascript:alert(2)", "<script>x</script>", "중앙 풀코트", 1080),
             (cls.g_js, "data:text/html;base64,PHNjcmlwdD4=", "bad id here", "골대 뒤", 720),
             (cls.g_attr, 'https://evil.example/y" onerror="alert(3)', cls.GOOD_ID, "중앙 풀코트", 1080)],
        )
        web_server._cache_clear()

    def _create(self, **over):
        form = {"tournament": "W1 영상컵", "game_date": "2026-10-01", "category": self.CATN,
                "team_a": self.ta, "team_b": self.tb, "youtube_url": self.CANON}
        form.update(over)
        return client.post("/api/games", data=form, headers=self.admin)

    def _n_games(self):
        return self._rows("SELECT COUNT(*) AS n FROM games")[0]["n"]

    def test_parser_accepts_only_http_youtube_urls(self):
        for url in self.GOOD_URLS:
            self.assertEqual(db.parse_youtube_url(url), self.GOOD_ID, url)
        for url in self.BAD_URLS + ("", None, 12345, "   "):
            self.assertEqual(db.parse_youtube_url(url), "", url)
        self.assertTrue(db.is_valid_youtube_id(self.GOOD_ID))
        for bad in ("", None, 123, "short", self.GOOD_ID + "x", '"><svg/onload', "dQw4w9WgXc "):
            self.assertFalse(db.is_valid_youtube_id(bad), bad)
        self.assertEqual(db.canonical_youtube_url(self.GOOD_ID), self.CANON)
        self.assertEqual(db.canonical_youtube_url('"><svg onload=alert(1)>'), "")

    def test_safe_url_for_output(self):
        f = db.safe_youtube_url
        self.assertEqual(f("javascript:alert(1)", self.GOOD_ID), self.CANON)         # 주소가 위험하면 영상 ID로 다시 조립
        self.assertEqual(f("javascript:alert(1)", ""), "")
        self.assertEqual(f("javascript:alert(1)", '"><svg onload=alert(1)>'), "")
        self.assertEqual(f("https://youtu.be/" + self.GOOD_ID, ""), "https://youtu.be/" + self.GOOD_ID)   # 정상 주소는 그대로
        self.assertEqual(f("https://youtu.be/aaaaaaaaaaa", self.GOOD_ID), self.CANON)  # 주소와 ID가 다르면 ID 기준
        self.assertEqual(f("youtu.be/" + self.GOOD_ID, ""), self.CANON)               # 스킴이 빠진 옛 값 → 표준 주소
        self.assertEqual(f("", self.GOOD_ID), self.CANON)
        self.assertEqual(f(None, None), "")
        for url in self.BAD_URLS:
            out = f(url, "")
            self.assertIn(out, ("", self.CANON), url)
            self.assertNotIn("alert", out)

    def test_create_game_stores_canonical_url_only(self):
        r = self._create(youtube_url="https://m.youtube.com/watch?feature=share&v=abcDEF12345&t=77s")
        self.assertEqual(r.status_code, 200, r.text[:300])
        row = self._rows("SELECT youtube_url, youtube_id FROM games WHERE id = ?", (r.json()["game_id"],))[0]
        self.assertEqual(row, {"youtube_url": "https://www.youtube.com/watch?v=abcDEF12345", "youtube_id": "abcDEF12345"})
        r2 = self._create(youtube_url="youtu.be/abcDEF12345", game_date="2026-10-06")   # 주소창에서 스킴 없이 복사한 값
        self.assertEqual(r2.status_code, 200, r2.text[:300])
        self.assertEqual(self._rows("SELECT youtube_url FROM games WHERE id = ?", (r2.json()["game_id"],))[0]["youtube_url"],
                         "https://www.youtube.com/watch?v=abcDEF12345")
        with self.assertRaises(ValueError):
            db.add_game("W1 영상컵", "2026-10-07", self.CATN, self.ta, self.tb, "javascript:alert(1)")
        with self.assertRaises(ValueError):
            db.register_game_video(self.g_ok, "https://evil.example/watch?v=" + self.GOOD_ID)

    def test_create_game_rejects_unsafe_urls_and_bad_input(self):
        n0 = self._n_games()
        for bad in self.BAD_URLS:
            r = self._create(youtube_url=bad)
            self.assertEqual(r.status_code, 400, bad)
            self.assertNotIn("alert", r.text)
        for bad_date in ("2026-13-45", "26.10.01", "1999-12-31", "2099-01-01", "<script>", "2026-10-01T00:00"):
            self.assertEqual(self._create(game_date=bad_date).status_code, 400, bad_date)
        self.assertEqual(self._create(youtube_url="   ").status_code, 400)             # 영상 주소 없이 등록 불가
        self.assertEqual(self._create(team_a="가" * 61).status_code, 400)
        self.assertEqual(self._create(tournament="   ").status_code, 400)
        self.assertEqual(self._n_games(), n0)

    def test_direct_file_only_registration_is_rejected_before_saving(self):
        upload_dir = os.path.join(_TMP_DIR, "w1_uploads")
        os.makedirs(upload_dir, exist_ok=True)
        n0 = self._n_games()
        form = {"tournament": "W1 영상컵", "game_date": "2026-10-01", "category": self.CATN, "team_a": self.ta, "team_b": self.tb}
        with mock.patch.object(web_server, "UPLOAD_DIR", upload_dir):
            r = client.post("/api/games", data=form, headers=self.admin,
                            files={"video_file": ("clip.mp4", b"\x00\x00\x00\x18ftypmp42" + b"0" * 256, "video/mp4")})
            self.assertEqual(r.status_code, 400, r.text[:200])
            self.assertIn("유튜브", r.json()["detail"])
            r = client.post("/api/games", data=dict(form, youtube_url="javascript:alert(1)"), headers=self.admin,
                            files={"video_file": ("clip.mp4", b"\x00\x00\x00\x18ftypmp42" + b"0" * 256, "video/mp4")})
            self.assertEqual(r.status_code, 400)
        self.assertEqual(os.listdir(upload_dir), [])                                 # 거절된 요청은 서버 디스크에 파일을 남기지 않는다
        self.assertEqual(self._n_games(), n0)

    def test_add_video_validates_url_and_quality(self):
        url = f"/api/games/{self.g_ok}/videos"
        for bad in ("javascript:alert(1)", "https://evil.example/watch?v=dQw4w9WgXcQ", 'https://youtu.be/dQw4w9WgXcQ"><script>', "", "dQw4w9WgXcQ"):
            self.assertEqual(client.post(url, json={"youtube_url": bad}, headers=self.admin).status_code, 400, bad)
        for bad_q in (0, 99999, 1081, -720):
            r = client.post(url, json={"youtube_url": self.CANON, "quality_score": bad_q}, headers=self.admin)
            self.assertEqual(r.status_code, 400, bad_q)
        self.assertEqual(self._rows("SELECT COUNT(*) AS n FROM game_videos WHERE game_id = ?", (self.g_ok,))[0]["n"], 0)
        body = {"youtube_url": "https://youtu.be/ZYXwvu98765?t=5", "camera_angle": "골대 뒤", "quality_score": 1440, "uploader_name": "W1업로더"}
        r = client.post(url, json=body, headers=self.admin)
        self.assertEqual(r.status_code, 200, r.text[:300])
        row = self._rows("SELECT youtube_url, youtube_id, quality_score FROM game_videos WHERE game_id = ?", (self.g_ok,))[0]
        self.assertEqual(row, {"youtube_url": "https://www.youtube.com/watch?v=ZYXwvu98765", "youtube_id": "ZYXwvu98765", "quality_score": 1440})
        self.assertEqual(client.post("/api/games/987654321/videos", json={"youtube_url": self.CANON}, headers=self.admin).status_code, 400)
        self.assertEqual(client.post(url, json={"youtube_url": self.CANON}).status_code, 401)   # 비로그인 차단 유지
        vids = self.get_json(f"/api/games/{self.g_ok}")["videos"]
        self.assertEqual([(v["youtube_id"], v["youtube_url"]) for v in vids], [("ZYXwvu98765", "https://www.youtube.com/watch?v=ZYXwvu98765")])
        self.assertNotIn("uploader_name", vids[0])                                   # 등록자 이름은 공개 응답에 싣지 않는다
        self.assertNotIn("W1업로더", json.dumps(vids, ensure_ascii=False))

    def test_polluted_rows_are_sanitized_in_public_responses(self):
        d = self.get_json(f"/api/games/{self.g_js}")
        self.assertEqual((d["game"]["youtube_url"], d["game"]["youtube_id"]), ("", ""))
        self.assertEqual([(v["youtube_url"], v["youtube_id"]) for v in d["videos"]], [("", ""), ("", "")])
        d2 = self.get_json(f"/api/games/{self.g_attr}")
        self.assertEqual((d2["game"]["youtube_url"], d2["game"]["youtube_id"]), (self.CANON, self.GOOD_ID))
        self.assertEqual([(v["youtube_url"], v["youtube_id"]) for v in d2["videos"]], [(self.CANON, self.GOOD_ID)])
        self.assertEqual(self.get_json(f"/api/games/{self.g_ok}")["game"]["youtube_url"], "https://youtu.be/" + self.GOOD_ID)
        games = {g["id"]: g for g in self.get_json("/api/games", query="W1 오염컵", limit=50)["games"]}
        self.assertEqual((games[self.g_js]["youtube_url"], games[self.g_js]["youtube_id"]), ("", ""))
        self.assertEqual(games[self.g_attr]["youtube_url"], self.CANON)
        rows = {g["id"]: g for g in self.get_json("/api/teams/profile", team=self.ta)["recent_games"]}
        self.assertEqual((rows[self.g_js]["youtube_url"], rows[self.g_js]["youtube_id"], rows[self.g_js]["has_video"]), ("", "", False))
        self.assertEqual((rows[self.g_attr]["youtube_url"], rows[self.g_attr]["has_video"]), (self.CANON, True))
        texts = {
            "game detail": client.get(f"/api/games/{self.g_js}").text + client.get(f"/api/games/{self.g_attr}").text,
            "games list": client.get("/api/games", params={"query": "W1 오염컵", "limit": 50}).text,
            "overview": client.get("/api/overview").text,
            "bracket": client.get("/api/tournaments/bracket", params={"tournament": "W1 오염컵"}).text,
            "team profile": client.get("/api/teams/profile", params={"team": self.ta}).text,
            "team h2h": client.get("/api/teams/h2h", params={"team_a": self.ta, "team_b": self.tb}).text,
            "player detail": client.get(f"/api/players/{self.pid}", params={"lite": 1, "fresh": 1}).text,
            "player detail (legacy)": client.get(f"/api/players/{self.pid}", params={"fresh": 1}).text,
            "player detail (game)": client.get(f"/api/players/{self.pid}", params={"game_id": self.g_js, "lite": 1, "fresh": 1}).text,
        }
        for where, text in texts.items():
            low = text.lower()
            self.assertGreater(len(low), 50, where)
            for frag in self.DANGEROUS:
                self.assertNotIn(frag, low, f"{where}: {frag}")
        home = client.get("/", params={"game_id": self.g_js}).text + client.get("/", params={"player_id": self.pid}).text
        for frag in ("evil.example", "alert(document.cookie)", "<svg onload", "onmouseover="):
            self.assertNotIn(frag, home)

    def test_frontend_builds_links_from_validated_ids_only(self):
        js = self._read("app.js")
        self.assertIn("const HS_YT_ID_RE = /^[0-9A-Za-z_-]{11}$/;", js)
        self.assertIn("if (!HS_YT_ID_RE.test(id)) return '';", self._js_fn(js, "function hsYtWatchUrl("))
        self.assertIsNone(re.search(r'href="\$\{[^}"]*youtube_url', js), "서버가 준 주소를 그대로 href 에 넣으면 안 된다")
        self.assertIsNone(re.search(r'(?:href|src)="\$\{\s*(?:g|v|ev|row|game)\.youtube_', js))
        hrefs = re.findall(r'href="\$\{([^}]*(?:yt|Yt)[^}]*)\}"', js)
        self.assertGreaterEqual(len(hrefs), 3)
        for expr in hrefs:
            self.assertTrue(expr.strip().startswith("esc("), expr)                   # 유튜브 링크는 모두 esc() 를 거친다
        start = js.index("const ytCell = (g) => {")
        cell = js[start:js.index("\n  };\n", start)]
        self.assertIn("esc(hsYtWatchUrl(g.youtube_id, st))", cell)
        self.assertNotIn("youtube_url", cell)


class TestW1PublicPayloadPrivacy(W1Base):
    """⑤ 공개 API 에서 내부 메모(scoresheet_memo)·등록자·서버 파일 경로·영상 업로더 이름이 나가지 않는다."""

    PREFIX = "W1비공개 "
    CATN = "W1 비공개검증"
    SECRETS = ("내부메모-010-9999-8888", "등록자홍길동", "w1_secret_sheet", "업로더김철수", "direct_w1")
    BANNED_KEYS = ("scoresheet_memo", "scoresheet_path", "submitted_by", "uploader_name")

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ta, cls.tb = cls.PREFIX + "가", cls.PREFIX + "나"
        cls._add_team(cls.ta, cls.CATN)
        cls._add_team(cls.tb, cls.CATN)
        cls.pid = cls._add_player(cls.ta, 31, "비공개검증선수", 1, cls.CATN)
        cls.sheet = os.path.join(_TMP_DIR, "w1_secret_sheet.pdf")
        with open(cls.sheet, "wb") as f:
            f.write(b"%PDF-1.4 w1")
        cls.gid = cls._add_game(
            "W1 비공개컵", "2026-11-01", cls.CATN, cls.ta, cls.tb, yt_url="https://youtu.be/dQw4w9WgXcQ", yt_id="dQw4w9WgXcQ",
            scoresheet_memo="[직접촬영영상:direct_w1.mp4] 내부메모-010-9999-8888", submitted_by="등록자홍길동", scoresheet_path=cls.sheet)
        cls.gid2 = cls._add_game(
            "W1 비공개컵", "2026-11-02", cls.CATN, cls.ta, cls.tb, scoresheet_memo="내부메모-010-9999-8888", submitted_by="등록자홍길동",
            scoresheet_path=os.path.join(_TMP_DIR, "w1_secret_sheet_missing.pdf"))
        for gid in (cls.gid, cls.gid2):
            cls._add_events(gid, cls.pid, "2점", 3, ts=50)
        cls._exec(
            "INSERT INTO game_videos (game_id, youtube_url, youtube_id, camera_angle, quality_score, time_offset_sec, is_primary,"
            " source_type, uploader_name, created_at) VALUES (?, 'https://youtu.be/dQw4w9WgXcQ', 'dQw4w9WgXcQ', '중앙 풀코트', 1080, 0, 1,"
            " '유튜브링크', '업로더김철수', '2026-12-25 09:00:00')", (cls.gid,))
        web_server._cache_clear()

    def test_internal_fields_never_leave_the_server(self):
        texts = {
            "game detail": client.get(f"/api/games/{self.gid}").text,
            "game detail (no file)": client.get(f"/api/games/{self.gid2}").text,
            "games list": client.get("/api/games", params={"query": "W1 비공개컵", "limit": 50}).text,
            "overview": client.get("/api/overview").text,
            "bracket": client.get("/api/tournaments/bracket", params={"tournament": "W1 비공개컵"}).text,
            "team profile": client.get("/api/teams/profile", params={"team": self.ta}).text,
            "team h2h": client.get("/api/teams/h2h", params={"team_a": self.ta, "team_b": self.tb}).text,
            "player detail": client.get(f"/api/players/{self.pid}", params={"lite": 1, "fresh": 1}).text,
            "player detail (legacy)": client.get(f"/api/players/{self.pid}", params={"fresh": 1}).text,
            "home html": client.get("/", params={"game_id": self.gid}).text,
        }
        for where, text in texts.items():
            self.assertGreater(len(text), 50, where)
            if where != "home html":      # 홈 HTML 에는 영상 등록 폼의 입력 이름이 원래 있다 → 아래 값 누출 검사만 한다
                for key in self.BANNED_KEYS:
                    self.assertNotIn(f'"{key}"', text, f"{where}: {key}")
            for secret in self.SECRETS:
                self.assertNotIn(secret, text, f"{where}: {secret}")
        self.assertIn("W1 비공개컵", texts["games list"])                            # 검증 대상 경기가 실제로 응답에 들어 있다
        self.assertIn("W1 비공개컵", texts["game detail"])

    def test_game_payload_is_a_whitelist(self):
        d = self.get_json(f"/api/games/{self.gid}")
        self.assertLessEqual(set(d["game"]), set(web_server._PUBLIC_GAME_FIELDS))
        self.assertNotIn("created_at", d["game"])
        self.assertIs(d["game"]["has_scoresheet_file"], True)                        # 첨부 여부는 참/거짓으로만 알린다
        self.assertIs(self.get_json(f"/api/games/{self.gid2}")["game"]["has_scoresheet_file"], False)
        self.assertEqual(len(d["videos"]), 1)
        self.assertLessEqual(set(d["videos"][0]), set(web_server._PUBLIC_VIDEO_FIELDS))
        listed = [g for g in self.get_json("/api/games", query="W1 비공개컵", limit=50)["games"]]
        self.assertEqual(len(listed), 2)
        for g in listed + [g for g in web_server._get_all_games_base() if g["id"] in (self.gid, self.gid2)]:
            for key in self.BANNED_KEYS + ("created_at",):
                self.assertNotIn(key, g)
        # DB 원본은 그대로 보존된다(관리·정정용) — 응답 경계에서만 뺀다
        raw = self._rows("SELECT scoresheet_memo, submitted_by FROM games WHERE id = ?", (self.gid,))[0]
        self.assertEqual(raw["submitted_by"], "등록자홍길동")
        self.assertIn("내부메모", raw["scoresheet_memo"])

    def test_frontend_no_longer_renders_the_memo(self):
        js = self._read("app.js")
        self.assertNotIn("g.scoresheet_memo", js)
        self.assertNotIn("submitted_by}", js)
        self.assertIn("g.has_scoresheet_file", js)


class TestW1NotFoundAndErrors(W1Base):
    """④ 없는 경기·선수 → 404 JSON(500 아님), 화면은 안내 + 홈으로 돌아가기 · 초기 로딩 실패 → 다시 시도."""

    def test_missing_or_out_of_range_ids_return_404(self):
        cases = [(f"/api/games/{n}", "경기를 찾을 수 없습니다.") for n in (987654321, 2147483648, 99999999999999999999, 0, -1)]
        cases += [(f"/api/players/{n}", "선수를 찾을 수 없습니다.") for n in (987654321, 2147483648, 99999999999999999999, 0, -1)]
        for path, msg in cases:
            r = client.get(path)
            self.assertEqual(r.status_code, 404, path)
            self.assertEqual(r.json()["detail"], msg, path)
            self.assertIn("application/json", r.headers["content-type"])
        self.assertEqual(client.get("/api/games/abc").status_code, 422)
        self.assertEqual(client.get("/api/games/99999999999999999999/scoresheet/file").status_code, 404)
        # 선수 상세의 game_id 가 범위 밖이면 필터 없이 연다(오류 아님)
        r = client.get(f"/api/players/{IDS['scorer']}", params={"game_id": 99999999999999999999, "lite": 1})
        self.assertEqual(r.status_code, 200)

    def test_base_security_headers_everywhere(self):
        for path in ("/", "/api/games", "/api/overview", "/api/games/987654321", "/account-deletion", "/privacy",
                     "/.well-known/assetlinks.json", "/manifest.json"):
            r = client.get(path)
            self.assertEqual(r.headers.get("x-content-type-options"), "nosniff", path)
            self.assertTrue(r.headers.get("referrer-policy"), path)
            self.assertIn(r.headers.get("x-frame-options"), ("SAMEORIGIN", "DENY"), path)

    def test_frontend_error_and_retry_ui(self):
        js = self._read("app.js")
        nf = self._js_fn(js, "function renderGameLoadError(")
        for needle in ("경기를 찾을 수 없습니다", "홈으로 돌아가기", 'data-hs-act="goHome"', 'data-hs-act="gameRetry"', "다시 시도",
                       "[400, 404, 410, 422].includes(err.status)"):
            self.assertIn(needle, nf)
        home = self._js_fn(js, "function showHomeLoadError(")
        for needle in ("기록을 불러오지 못했습니다", 'data-hs-act="homeRetry"', "다시 시도", "로딩 중", "role', 'alert'"):
            self.assertIn(needle, home)
        load = self._js_fn(js, "function loadHomeData(")
        self.assertIn("Promise.allSettled([loadHomeOverview(), loadGames()])", load)
        self.assertIn("showHomeLoadError(failed.reason)", load)
        api = self._js_fn(js, "async function apiGet(")
        for needle in ("err.network = true", "r.status === 429 && retried !== true", "throw hsApiError(r.status, detail)",
                       "return hsNormalizeApi(await r.json());"):
            self.assertIn(needle, api)
        init = self._js_fn(js, "async function initApp(")
        self.assertIn("showGameNotFound()", init)
        self.assertLess(init.index("const homePromise = loadHomeData();"), init.index("await homePromise;"))
        reload_fn = self._js_fn(js, "async function reloadCurrentGame(")
        self.assertIn("renderGameLoadError(", reload_fn)
        # 안내 화면에서는 요약 복사·정렬 도구를 숨기고, 경기를 정상적으로 그리면 다시 보인다
        self.assertIn("classList.add('gd-error')", nf)
        self.assertIn("classList.remove('gd-error')", reload_fn)
        self.assertIn("#game-detail-stage.gd-error .sec-head > div:last-child { display: none !important; }", self._read("styles.css"))
        # 안내 화면 뒤에 다른 경기를 열면 지난 '찾을 수 없습니다' 안내 대신 불러오는 중 표시로 바꾼 뒤 불러온다
        open_fn = self._js_fn(js, "async function openGameDetail(")
        self.assertIn("if (stage.classList.contains('gd-error')) showGameLoading();", open_fn)
        self.assertLess(open_fn.index("showGameLoading();"), open_fn.index("await reloadCurrentGame(seq);"))
        loading_fn = self._js_fn(js, "function showGameLoading(")
        # 표시를 바꾸면 '그려진 경기 데이터'도 비운다 → 응답이 버려져도 다음에 돌아올 때 새로 불러온다(표시가 멈춰 남지 않는다)
        self.assertIn("STATE.currentGameData = null;", loading_fn)
        self.assertIn("classList.add('gd-error')", loading_fn)
        self.assertIn("경기 기록을 불러오는 중…", loading_fn)
        # 선수 화면에서 경기 상세로 돌아올 때, 그려진 내용이 그 경기가 아니면 새로 불러온다(다른 경기 내용·멈춘 표시가 남지 않게)
        cur_fn = self._js_fn(js, "function gameStageIsCurrent(")
        self.assertIn("String(d.game.id) === String(STATE.currentGameId)", cur_fn)
        self.assertIn("if (!gameStageIsCurrent()) { showGameLoading(); reloadCurrentGame(STATE._navSeq); }",
                      self._js_fn(js, "function goBackFromPlayer("))
        # 늦게 도착한 응답(이전 경기 · 이전 정렬 · 늦은 실패 안내)은 지금 화면에 반영하지 않는다 → 마지막 요청 · 현재 경기만 그린다
        self.assertIn("_gameReqNo: 0,", js)
        self.assertIn("const gameId = STATE.currentGameId;", reload_fn)
        self.assertIn("const reqNo = ++STATE._gameReqNo;", reload_fn)
        self.assertIn("reqNo !== STATE._gameReqNo || String(gameId) !== String(STATE.currentGameId)", reload_fn)
        self.assertIn("apiGet(`/api/games/${gameId}?sort_by=", reload_fn)
        self.assertEqual(reload_fn.count("if (isStale()) return;"), 2)
        self.assertLess(reload_fn.index("if (isStale()) return;"), reload_fn.index("renderGameLoadError(err);"))
        self.assertLess(reload_fn.rindex("if (isStale()) return;"), reload_fn.index("STATE.currentGameData = data;"))
        for act in ("homeRetry: el => retryHomeLoad(el)", "gameRetry: () => reloadCurrentGame()", "goHome: () => goHomeFromError()"):
            self.assertIn(act, js)
        self.assertIn("window.addEventListener('unhandledrejection'", js)
        self.assertIn(".hs-error-box", self._read("styles.css"))

    def test_home_reload_is_repeatable_and_go_home_cleans_url(self):
        """브라우저 실측으로 찾은 2건.
        ① 개요는 성공하고 경기 목록만 실패했을 때 '다시 시도'가 복구되지 않았다
           (첫 실행이 #ticker-count 요소를 지워, 두 번째 실행이 TypeError 로 죽고 안내 상자가 계속 남았다)
        ② '홈으로 돌아가기' 뒤에도 주소에 없는 경기 번호(?game_id=)가 남아 새로고침하면 다시 안내 화면이 떴다."""
        js = self._read("app.js")
        ov = self._js_fn(js, "async function loadHomeOverview(")
        self.assertNotIn("document.getElementById('ticker-count').textContent", ov)     # 없는 요소에 바로 쓰지 않는다
        self.assertIn("if (tickerCount) tickerCount.textContent", ov)
        self.assertIn('<span id="ticker-count">${ov.kpi.games}경기</span>', ov)          # 다시 그려도 id 유지
        self.assertIn("if (prev && Array.from(el.options).some(o => o.value === prev)) el.value = prev;", ov)   # 고른 필터 값 유지
        self.assertIn('id="ticker-count"', self._read("index.html"))
        home = self._js_fn(js, "function goHomeFromError(")
        self.assertIn("u.searchParams.delete('game_id')", home)
        self.assertIn("history.replaceState(history.state, '', u.pathname + u.search + u.hash)", home)
        self.assertLess(home.index("switchView('games')"), home.index("history.replaceState("))


class TestW1FrontendAssets(W1Base):
    """③⑥ 글꼴 경량화(4.6MB → 동적 서브셋) · 상단바 잘림 방지 · 앱 안 설치 배너 차단 · 캐시 버전."""

    VERSION = "20261225w2"
    FONT_RE = r"https://cdn\.jsdelivr\.net/gh/orioncactus/pretendard@v1\.3\.9/dist/web/(?:variable/pretendardvariable|static/pretendard)-dynamic-subset\.min\.css"
    PAGES = ("auth.html", "privacy.html", "terms.html", "request_removal.html", "account_deletion.html")

    def _font_tags(self, html):
        return re.findall(r"<link[^>]+pretendard[^>]*>", html, re.I)

    def test_cache_version_w1(self):
        html = self._read("index.html")
        self.assertEqual(set(re.findall(r'/static/(?:app\.js|styles\.css)\?v=([0-9A-Za-z]+)', html)), {self.VERSION})
        home = client.get("/").text
        self.assertIn(f"app.js?v={self.VERSION}", home)
        self.assertIn(f"styles.css?v={self.VERSION}", home)
        import verify_live_deploy
        self.assertEqual(verify_live_deploy.DEFAULT_VERSION, self.VERSION)
        for name in self.PAGES:
            self.assertIn(f"/static/pages.css?v={self.VERSION}", self._read(name), name)
        self.assertEqual(client.get("/static/app.js").text, self._read("app.js"))

    def test_index_uses_dynamic_subset_font(self):
        html = self._read("index.html")
        tags = self._font_tags(html)
        self.assertEqual(len(tags), 1, tags)
        self.assertRegex(tags[0], self.FONT_RE)
        self.assertRegex(tags[0], r'integrity="sha384-[A-Za-z0-9+/=]{64}"')
        self.assertIn('crossorigin="anonymous"', tags[0])
        self.assertNotRegex(html, r"pretendard(?:variable)?\.(?:min\.)?css")            # 4.6MB 전체 글꼴 스타일시트는 쓰지 않는다
        self.assertRegex(client.get("/").text, self.FONT_RE)
        css = self._read("styles.css")
        self.assertIn("font-family: 'Pretendard Variable', 'Pretendard', -apple-system", css)
        self.assertNotIn("@import", css)

    def test_standalone_pages_share_the_font_without_inline_handlers(self):
        for name in self.PAGES:
            html = self._read(name)
            tags = self._font_tags(html)
            self.assertEqual(len(tags), 1, name)
            self.assertRegex(tags[0], self.FONT_RE, name)
            self.assertRegex(tags[0], r'integrity="sha384-[A-Za-z0-9+/=]{64}"', name)
            self.assertNotIn("onload", tags[0], name)                                 # script-src 'self' 에서는 인라인 핸들러가 돌지 않는다
            self.assertLess(html.index("<body"), html.index(tags[0]), name)           # 본문 뒤에 두어 첫 화면을 막지 않는다
            self.assertEqual(re.findall(r"<script(?![^>]*\bsrc=)[^>]*>", html), [], name)
            self.assertIsNone(re.search(r"\son[a-z]+\s*=", html), name)
        self.assertEqual(self._font_tags(self._read("admin.html")), [])               # 관리자 페이지는 외부 요청 0 유지
        for path in ("/login", "/signup", "/privacy", "/terms", "/request-removal", "/account-deletion"):
            csp = client.get(path).headers.get("content-security-policy", "")
            self.assertIn("style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net;", csp, path)
            self.assertIn("font-src 'self' https://cdn.jsdelivr.net;", csp, path)
            self.assertIn("script-src 'self';", csp, path)
            self.assertIn("connect-src 'self';", csp, path)
        self.assertNotIn("jsdelivr", client.get("/admin").headers.get("content-security-policy", ""))
        pages_css = self._read("pages.css")
        self.assertIn("font-family: 'Pretendard Variable', 'Pretendard', -apple-system", pages_css)
        self.assertIn(".btn-danger", pages_css)

    def test_topbar_cannot_clip_the_upload_button(self):
        css = self._read("styles.css")
        for rule in (".brand, .top-actions { flex: 0 0 auto; }", ".nav-links { flex: 1 1 auto; min-width: 0; overflow-x: auto;",
                     ".top-upload-btn .tu-short { display: none; }", "html.hs-nav-tight .nav-links .nav-fold-b { display: none; }",
                     "@media (max-width: 1279px) {", "@media (max-width: 1099px) {", ".top-upload-btn .tu-short { display: inline; }"):
            self.assertIn(rule, css)
        html = self._read("index.html")
        for needle in ('class="tu-long"', 'class="tu-short"', 'id="nav-more-btn"', "nav-fold-a", "nav-fold-b", "top-upload-btn"):
            self.assertIn(needle, html)
        self.assertIn('aria-label="영상 등록">+<span class="tu-long"> 영상 등록</span><span class="tu-short"> 등록</span></button>', html)
        js = self._read("app.js")
        fit = self._js_fn(js, "function hsFitTopbar(")
        for needle in ("hs-nav-tight", "scrollWidth", "clientWidth"):
            self.assertIn(needle, fit)
        self.assertIn("window.addEventListener('resize', hsFitTopbarSoon", js)

    def test_narrow_screens_cannot_overflow_sideways(self):
        css = self._read("styles.css")
        sf = css[css.index(".sf-btn {"):css.index("}", css.index(".sf-btn {"))]
        for needle in ("min-width: 0", "white-space: normal", "overflow-wrap: anywhere"):
            self.assertIn(needle, sf)
        self.assertIn(".stat-filter-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); }", css)
        box = css[css.index(".modal-box {"):css.index("}", css.index(".modal-box {"))]
        self.assertIn("max-height: calc(100dvh - 32px)", box)
        self.assertIn("overflow-y: auto", box)
        # 375px 실측으로 찾은 실제 원인 ①: 화면낭독용 표는 width:1px 을 무시한다 → 반드시 잘라 주는 상자 안에 둔다
        js = self._read("app.js")
        self.assertGreaterEqual(js.count('<table class="sr-only">'), 1)
        self.assertEqual(js.count('<table class="sr-only">'), js.count('<div class="sr-only"><table class="sr-only">'))
        self.assertIn("</table></div>`;", self._js_fn(js, "function renderPlayerTrendChart("))
        sr = css[css.index(".sr-only {"):css.index("}", css.index(".sr-only {"))]
        for needle in ("position: absolute", "width: 1px", "height: 1px", "overflow: hidden"):
            self.assertIn(needle, sr)
        self.assertIn(".sr-only > table.sr-only { position: static; margin: 0; }", css)
        self.assertIn(":not(.sr-only) > table.sr-only { display: block; }", css)      # 상자 없이 쓴 표도 페이지를 밀지 못한다
        # 실제 원인 ②: 추천 선수 칩 · 샷 차트/레이더 검색 결과 칩은 한 줄로 버티지 않고 줄바꿈한다(글자가 화면 밖으로 나가 잘렸다)
        self.assertIn('<button class="chip chip-wrap"', js)
        head = ".chip.chip-wrap, #rsc-results .chip, #radar-search-results .chip {"
        chip = css[css.index(head):css.index("}", css.index(head))]
        for needle in ("height: auto", "min-width: 0", "max-width: 100%", "flex-shrink: 1", "white-space: normal"):
            self.assertIn(needle, chip)
        html = self._read("index.html")
        for box in ('id="rsc-results"', 'id="radar-search-results"'):
            self.assertIn(box, html)
        # 실제 원인 ③: 입력 칸 라벨은 모바일에서 줄바꿈(영상 등록 화면 라벨 끝이 잘렸다)
        self.assertRegex(css, r"@media \(max-width: 640px\) \{\s*\.field label \{ white-space: normal;")
        # 실제 원인 ④: 최소 폭이 고정된 격자는 화면이 더 좁으면 화면 폭에 맞춘다(320px 에서 대회 모집·찜 목록 카드가 잘렸다)
        self.assertIn("grid-template-columns:repeat(auto-fill,minmax(min(300px,100%),1fr))", html)
        self.assertIn(".fav-row { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(270px, 100%), 1fr)); gap: 8px; }", css)
        self.assertNotRegex(html + css, r"auto-fill,\s*minmax\((?:2[2-9]\d|[3-9]\d\d)px")      # 220px 넘는 고정 최소 폭 격자 금지

    def test_native_app_never_shows_web_install_prompts(self):
        js = self._read("app.js")
        native = self._js_fn(js, "function hsIsNativeApp(")
        for needle in ("window.Capacitor", "cap.isNativePlatform()", "window.HoopStatNative", "HoopStatApp", "navigator.userAgent"):
            self.assertIn(needle, native)
        banner = self._js_fn(js, "function initIosA2hsBanner(")
        guard = "if (hsIsNativeApp()) { box.hidden = true; return; }"
        self.assertIn(guard, banner)
        self.assertLess(banner.index(guard), banner.index("if (!hsIsIosDevice() || hsIsStandalone() || hsIosA2hsHidden())"))
        self.assertIn("const on = Boolean(show) && !hsIsNativeApp();", self._js_fn(js, "function hsSetInstallVisible("))
        evt = js[js.index("window.addEventListener('beforeinstallprompt'"):]
        self.assertLess(evt.index("if (hsIsNativeApp()) return;"), evt.index("_hsInstallEvt = e;"))
        with open(os.path.join(ROOT, "mobile_app", "capacitor.config.ts"), encoding="utf-8") as f:
            self.assertIn("appendUserAgent: 'HoopStatApp/", f.read())                 # 앱 웹뷰가 붙이는 표시(다음 앱 빌드부터 적용)

    def test_service_worker_unchanged_for_fonts(self):
        sw = client.get("/sw.js").text
        self.assertNotIn("jsdelivr", sw)                                             # 다른 출처 글꼴은 서비스 워커가 건드리지 않는다
        self.assertIn("if (url.pathname === '/') event.respondWith(hsNavigate(request, url));", sw)


class TestW1DeployVerifierAndWarmup(W1Base):
    """배포 검증기(verify_live_deploy.py)가 Wave 1 경로를 점검하고, 기동 예열이 느린 API 4종의 첫 요청을 채워 둔다."""

    def _run(self, fetch_override=None):
        import contextlib
        import io
        import verify_live_deploy as v

        def fake_fetch(base, path, timeout, retries=2):
            if fetch_override:
                hit = fetch_override(v, path)
                if hit is not None:
                    return hit
            r = client.get(path, headers=v.HEADERS)
            return v.Resp(r.status_code, dict(r.headers.items()), r.content, 1)

        buf = io.StringIO()
        with mock.patch.object(v, "fetch", side_effect=fake_fetch), contextlib.redirect_stdout(buf):
            code = v.run("http://testserver", v.DEFAULT_VERSION, 5.0, v._Color(False))
        return code, buf.getvalue()

    def test_verifier_checks_wave1_routes(self):
        code, out = self._run()
        self.assertEqual(code, 0, out)
        self.assertNotIn("FAIL", out)
        for needle in ("GET /account-deletion", "/similar", "GET /api/official-records  (서버 페이징 100건)",
                       "GET /api/teams/directory  (경량 응답)", "GET /.well-known/assetlinks.json",
                       "GET /.well-known/apple-app-site-association", "정적 자산 캐시 버전 20261225w2"):
            self.assertIn(needle, out)

    def test_verifier_fails_when_similar_endpoint_breaks(self):
        def broken(v, path):
            if path.endswith("/similar"):
                return v.Resp(500, {"content-type": "application/json"}, b'{"detail":"Internal Server Error"}', 1)
            return None

        code, out = self._run(broken)
        self.assertEqual(code, 1, out)
        fail_lines = [ln for ln in out.splitlines() if "FAIL" in ln]
        self.assertTrue(any("/similar" in ln and "HTTP 500" in ln for ln in fail_lines), out)

    def test_verifier_fails_on_unpaged_official_records(self):
        def legacy(v, path):
            if path == "/api/official-records":
                return v.Resp(200, {"content-type": "application/json"}, json.dumps({"records": [{"id": i} for i in range(101)]}).encode(), 1)
            return None

        code, out = self._run(legacy)
        self.assertEqual(code, 1, out)
        self.assertTrue(any("official-records" in ln for ln in out.splitlines() if "FAIL" in ln), out)

    def test_warmup_fills_slow_endpoints(self):
        web_server._cache_clear()
        self.assertEqual(web_server._warm_extra_caches(), 10)                        # 10단계 모두 성공
        boom = AssertionError("예열 뒤에는 DB 전체 집계를 다시 돌리지 않는다")
        with mock.patch.object(db, "get_team_rankings", side_effect=boom), \
                mock.patch.object(db, "get_official_record_rows", side_effect=boom), \
                mock.patch.object(db, "get_all_teams", side_effect=boom), \
                mock.patch.object(db, "get_player_stats_summary", side_effect=boom), \
                mock.patch.object(web_server, "_load_player_stats_map", side_effect=boom):
            for path, params in (("/api/rankings/players", {"min_games": 5}), ("/api/rankings/players", {"period": "all"}),
                                 ("/api/rankings/teams", None), ("/api/rankings/regions", None), ("/api/rankings/regions", {"level": "시·군·구별"}),
                                 ("/api/teams/directory", None), ("/api/teams/directory", {"offset": 60}),
                                 ("/api/official-records", None), ("/api/official-records", {"offset": 100, "query": "가"})):
                r = client.get(path, params=params)
                self.assertEqual(r.status_code, 200, (path, params, r.text[:200]))


if __name__ == "__main__":
    unittest.main(verbosity=2)


# ==================== Wave 2: 시즌 결산 · 커리어 하이/마일스톤 · 경기 POTG/스토리/쿼터 · 최근 폼 ====================
import hs_story  # noqa: E402  (DB 를 건드리지 않는 순수 함수 모듈)


class W2Base(W1Base):
    """Wave 2 시드: 한 선수(실명 비공개 플래그)의 2025·2026 시즌 5경기. 12/19(토)·12/20(일) 주말 연전, 12/19 경기는 장면 메모에 쿼터 표시."""

    PREFIX = "W2QA "
    CATN = "W2 중등부"

    @classmethod
    def _add_memo_events(cls, gid, pid, etype, n, memo):
        cls._execmany(
            "INSERT INTO events (game_id, player_id, event_type, points, timestamp_sec, memo, source) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(gid, pid, etype, POINTS.get(etype, 0), 1000 + i, memo, "AI 영상분석") for i in range(n)],
        )

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ta, cls.tb = cls.PREFIX + "이글스", cls.PREFIX + "팰컨스"
        for t in (cls.ta, cls.tb):
            cls._add_team(t, cls.CATN)
        cls.star = cls._add_player(cls.ta, 7, "한별", 0, cls.CATN)        # 비공개 플래그여도 실명 전체 노출 규칙으로 이름이 보여야 한다
        cls.opp = cls._add_player(cls.tb, 4, "강상대", 1, cls.CATN)
        add = lambda d: cls._add_game("W2 결산리그", d, cls.CATN, cls.ta, cls.tb)
        cls.g0, cls.g1, cls.g2, cls.g3, cls.g4 = (add(d) for d in ("2025-11-01", "2026-05-02", "2026-09-05", "2026-12-19", "2026-12-20"))
        cls.g_official = cls._add_game("W2 결산리그", "2026-10-10", cls.CATN, cls.ta, cls.tb, official=(30, 20))
        cls._add_events(cls.g0, cls.star, "2점", 15)                 # 30점 (2025 시즌 — 2026 결산에는 빠지고 커리어 하이에는 든다)
        cls._add_events(cls.g1, cls.star, "2점", 5)                  # 10점
        cls._add_events(cls.g2, cls.star, "2점", 8)                  # 16점 + 10리바 = 더블더블
        cls._add_events(cls.g2, cls.star, "리바운드", 10)
        cls._add_memo_events(cls.g3, cls.star, "3점", 3, "1Q 코너 3점")   # 22점 = 1Q 9 · 2Q 6 · 4Q 6 · 쿼터 표시 없음 1
        cls._add_memo_events(cls.g3, cls.star, "2점", 3, "2쿼터 레이업")
        cls._add_memo_events(cls.g3, cls.star, "2점", 3, "4Q 속공")
        cls._add_events(cls.g3, cls.star, "자유투", 1)
        cls._add_events(cls.g3, cls.star, "스틸", 3)
        cls._add_memo_events(cls.g3, cls.opp, "2점", 4, "3Q 골밑")       # 상대 10점 = 3Q 8 · 표시 없음 2
        cls._add_events(cls.g3, cls.opp, "2점", 1)
        cls._add_events(cls.g4, cls.star, "2점", 4)                  # 8점
        cls._add_events(cls.g4, cls.opp, "2점", 2)
        web_server._cache_clear()

    def wrapped(self, pid=None, **params):
        return self.get_json(f"/api/players/{pid or self.star}/season-wrapped", **params)

    def detail(self, pid=None, **params):
        return self.get_json(f"/api/players/{pid or self.star}", lite=1, **params)


class TestW2SeasonWrapped(W2Base):
    def test_wrapped_counts_only_season_games(self):
        w = self.wrapped(year=2026)
        self.assertEqual(w["year"], 2026)
        self.assertEqual(w["games"], 4)
        self.assertEqual(w["total_pts"], 56)          # 10 + 16 + 22 + 8 (2025년 30점 경기는 빠진다)
        self.assertEqual(w["ppg"], 14.0)
        self.assertEqual(w["rpg"], 2.5)
        self.assertEqual(w["spg"], 0.8)
        for key in ("year", "player_name", "team_name", "category", "jersey_no", "games", "total_pts", "ppg", "rpg",
                    "apg", "spg", "bpg", "eff", "best_game", "archetype", "peer_top_pct"):
            self.assertIn(key, w)
        self.assertIn("4경기 기준 (2026-05-02 ~ 2026-12-20)", w["basis"])
        self.assertFalse(w["compact"])

    def test_wrapped_keeps_full_real_name(self):
        w = self.wrapped(year=2026)
        self.assertEqual(w["player_name"], "한별")
        self.assertEqual(w["team_name"], self.ta)
        self.assertEqual(w["jersey_no"], "7")
        self.assertEqual(w["category"], self.CATN)

    def test_wrapped_best_game_and_archetype(self):
        w = self.wrapped(year=2026)
        self.assertEqual(w["best_game"]["game_id"], self.g3)
        self.assertEqual(w["best_game"]["pts"], 22)
        self.assertEqual(w["best_game"]["opponent"], self.tb)
        self.assertEqual(w["best_game"]["game_date"], "2026-12-19")
        self.assertTrue(w["best_game"]["result_str"].startswith("승"))
        self.assertIsNotNone(w["best_eff_game"])
        self.assertEqual(w["archetype"]["label"], "클러치 스코어러")
        self.assertIn("득점 14.0", w["archetype"]["basis"])
        self.assertIsNone(w["peer_top_pct"])           # 또래 표본 부족 → 숨김(잘못된 상위 % 를 만들지 않는다)

    def test_wrapped_omits_unrecorded_stats(self):
        w = self.wrapped(year=2026)
        self.assertNotIn("ast", w["recorded"])
        self.assertNotIn("ast", w["totals"])
        self.assertNotIn("blk", w["totals"])
        self.assertEqual(w["totals"]["reb"], 10)
        self.assertEqual({h["key"] for h in w["highs"]}, {"pts", "reb", "stl", "fg3"})

    def test_wrapped_compact_and_empty_seasons(self):
        w25 = self.wrapped(year=2025)
        self.assertEqual((w25["games"], w25["total_pts"], w25["compact"]), (1, 30, True))
        w24 = self.wrapped(year=2024)
        self.assertEqual(w24["games"], 0)
        self.assertIsNone(w24["archetype"])
        self.assertIsNone(w24["best_game"])

    def test_wrapped_default_year_and_validation(self):
        self.assertEqual(self.wrapped()["year"], web_server._season_year())
        self.assertEqual(client.get(f"/api/players/{self.star}/season-wrapped", params={"year": 1999}).status_code, 400)
        self.assertEqual(client.get("/api/players/990001/season-wrapped").status_code, 404)     # 허니팟 ID
        self.assertEqual(client.get("/api/players/987654321/season-wrapped").status_code, 404)

    def test_wrapped_is_cached_10_minutes(self):
        self.wrapped(year=2026)
        key = ("__wrapped__", self.star, 2026)
        self.assertIsNotNone(web_server._cache_get(key))
        with web_server._CACHE_LOCK:
            self.assertEqual(web_server._API_CACHE[key][2], 600.0)
        with mock.patch.object(db, "get_player_game_log", side_effect=AssertionError("캐시 히트인데 DB 조회")):
            self.assertEqual(self.wrapped(year=2026)["games"], 4)

    def test_pick_season_year_january_uses_previous_season(self):
        from datetime import date
        log = [{"game_date": "2026-12-20"}]
        self.assertEqual(hs_story.pick_season_year(log, date(2027, 1, 15)), 2026)
        self.assertEqual(hs_story.pick_season_year(log + [{"game_date": "2027-01-10"}], date(2027, 1, 15)), 2027)
        self.assertEqual(hs_story.pick_season_year(log, date(2027, 2, 1)), 2027)

    def test_archetypes_by_ratio(self):
        rec = ["pts", "reb", "ast", "stl", "blk"]
        self.assertEqual(hs_story.archetype_of({"ppg": 6, "rpg": 9}, rec)["label"], "보드 지배자")
        self.assertEqual(hs_story.archetype_of({"ppg": 4, "apg": 4.5}, rec)["label"], "코트 사령관")
        self.assertEqual(hs_story.archetype_of({"ppg": 3, "spg": 2, "bpg": 1.5}, rec)["label"], "수비 에이스")
        self.assertEqual(hs_story.archetype_of({"ppg": 3, "rpg": 1}, rec)["label"], "올라운더")
        self.assertEqual(hs_story.archetype_of({"ppg": 9, "rpg": 5, "apg": 3}, rec)["label"], "올라운더")
        self.assertEqual(hs_story.archetype_of({"ppg": 2, "rpg": 9}, ["pts"])["label"], "올라운더")   # 기록 안 한 리바운드로 판정하지 않는다


class TestW2CareerHighsMilestones(W2Base):
    def test_player_detail_includes_career_highs(self):
        d = self.detail()
        highs = {h["key"]: h for h in d["career_highs"]}
        self.assertEqual(set(highs), {"pts", "reb", "stl", "fg3"})          # 어시스트·블록은 기록이 없어 뺀다
        self.assertEqual((highs["pts"]["value"], highs["pts"]["game_date"], highs["pts"]["opponent"]), (30, "2025-11-01", self.tb))
        self.assertEqual((highs["reb"]["value"], highs["reb"]["game_id"]), (10, self.g2))
        self.assertEqual((highs["stl"]["value"], highs["fg3"]["value"]), (3, 3))

    def test_player_detail_includes_milestones_timeline(self):
        ms = self.detail()["milestones"]
        by = {m["key"]: m for m in ms}
        self.assertEqual(by["career_pts_50"]["label"], "통산 50득점")
        self.assertEqual(by["career_pts_50"]["game_date"], "2026-09-05")    # 30 + 10 + 16 = 56 에서 달성
        self.assertNotIn("career_pts_100", by)                              # 통산 86점
        self.assertEqual((by["game_15"]["count"], by["game_15"]["game_date"]), (3, "2025-11-01"))
        self.assertEqual(by["game_20"]["count"], 2)
        self.assertEqual((by["double_double"]["label"], by["double_double"]["game_id"]), ("더블더블", self.g2))
        self.assertEqual(by["sniper"]["label"], "3점 3개+ 스나이퍼")
        self.assertEqual(by["multi_steal"]["game_id"], self.g3)
        self.assertNotIn("multi_block", by)
        dates = [m["game_date"] for m in ms]
        self.assertEqual(dates, sorted(dates))                              # 달성 순서(타임라인)

    def test_player_detail_includes_recent_form_and_weekend(self):
        f = self.detail()["recent_form"]
        self.assertEqual(f["window"], 3)
        self.assertEqual(f["basis"], "2026 시즌 평균")
        pts = next(s for s in f["stats"] if s["key"] == "pts")
        self.assertEqual((pts["recent"], pts["season"], pts["dir"]), (15.3, 14.0, "up"))   # 최근 8·22·16 vs 시즌 10·16·22·8
        self.assertNotIn("ast", {s["key"] for s in f["stats"]})
        self.assertEqual(f["trend"], "상승세")
        self.assertIn("12/20 vs " + self.tb, f["last_game_line"])
        self.assertIn("8득점", f["last_game_line"])
        self.assertEqual(f["weekend"]["label"], "12/19~12/20 주말")
        self.assertEqual((f["weekend"]["games"], f["weekend"]["pts"], f["weekend"]["wins"]), (2, 30, 2))

    def test_player_story_adds_no_db_queries(self):
        game_log = db.get_player_game_log(self.star)
        with mock.patch.object(db, "get_connection", side_effect=AssertionError("DB 조회 금지")):
            story = web_server._player_story(game_log, self.star)
        self.assertEqual(set(story), {"career_highs", "milestones", "recent_form"})
        self.assertTrue(all(v is not None for v in story.values()))

    def test_player_detail_survives_story_failure(self):
        def boom(_log):
            raise RuntimeError("boom")
        fields = (("career_highs", boom),) + tuple(web_server._STORY_FIELDS[1:])
        with mock.patch.object(web_server, "_STORY_FIELDS", fields):
            d = self.detail(fresh=1)
        web_server._player_detail_cache_clear()
        self.assertIsNone(d["career_highs"])
        self.assertTrue(d["milestones"])
        self.assertIsNotNone(d["recent_form"])
        self.assertEqual(d["player"]["name_display"], "한별")

    def test_rookie_without_games_has_empty_story(self):
        self.assertEqual(hs_story.career_highs([]), [])
        self.assertEqual(hs_story.milestones([]), [])
        self.assertIsNone(hs_story.recent_form([]))
        one = hs_story.recent_form([{"game_id": 1, "game_date": "2026-12-23", "opponent": "상대", "total_pts": 4, "result_str": "결과 미집계"}])
        self.assertFalse(one["compare"])
        self.assertIsNone(one["trend"])
        self.assertNotIn("결과 미집계", one["last_game_line"])
        self.assertIsNone(one["weekend"])                                   # 12/23 은 수요일


class TestW2GameReport(W2Base):
    def game(self, gid):
        return self.get_json(f"/api/games/{gid}")

    def test_game_og_png_draws_potg_real_name(self):
        url = f"/api/og/game/{self.g3}.png"
        web_server._OG_CACHE.pop(url, None)
        with mock.patch.object(web_server, "_og_fit", wraps=web_server._og_fit) as fit:
            r = client.get(url)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.content[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual((int.from_bytes(r.content[16:20], "big"), int.from_bytes(r.content[20:24], "big")), (1200, 630))
        self.assertIn(f"한별  ·  {self.ta}", [call.args[1] for call in fit.call_args_list])

    def test_game_detail_potg_keeps_real_name(self):
        d = self.game(self.g3)
        p = d["potg"]
        self.assertEqual((p["player_id"], p["name_display"], p["jersey_no"], p["team_name"]), (self.star, "한별", "7", self.ta))
        self.assertEqual((p["pts"], p["stl"]), (22, 3))
        self.assertGreater(p["eff"], 0)

    def test_game_story_korean_sentences(self):
        story = self.game(self.g3)["game_story"]
        self.assertIn(f"{self.ta}가 {self.tb}를 22:10로 꺾었습니다.", story)
        self.assertIn("수훈선수는 " + self.ta + " #7 한별 — 22득점", story)
        self.assertIn("승부처는 1Q", story)
        self.assertLessEqual(story.count("다."), 3)

    def test_quarter_scores_from_event_memos(self):
        d = self.game(self.g3)
        flow = {q["label"]: (q["a"], q["b"]) for q in d["quarter_scores"]}
        self.assertEqual(flow, {"1Q": (9, 0), "2Q": (6, 0), "3Q": (0, 8), "4Q": (6, 0)})
        self.assertEqual(d["quarter_meta"]["tagged_pts"], 29)
        self.assertEqual(d["quarter_meta"]["event_pts"], 32)
        self.assertFalse(d["quarter_meta"]["complete"])
        self.assertIn("일부 득점은 쿼터 정보 없음", d["quarter_meta"]["basis"])

    def test_no_quarter_tags_means_null(self):
        d = self.game(self.g4)
        self.assertIsNone(d["quarter_scores"])
        self.assertEqual(d["potg"]["player_id"], self.star)
        self.assertNotIn("승부처", d["game_story"])

    def test_official_only_game_has_story_without_potg(self):
        d = self.game(self.g_official)
        self.assertIsNone(d["potg"])
        self.assertIsNone(d["quarter_scores"])
        self.assertIn("30:20", d["game_story"])

    def test_game_detail_survives_report_failure(self):
        with mock.patch.object(hs_story, "pick_potg", side_effect=RuntimeError("boom")), \
                mock.patch.object(db, "get_game_quarter_points", side_effect=RuntimeError("db down")):
            d = self.game(self.g3)
        self.assertIsNone(d["potg"])
        self.assertIsNone(d["quarter_scores"])
        self.assertTrue(d["team_a_players"])

    def test_josa(self):
        self.assertEqual(hs_story.josa("썬더스", "이", "가"), "썬더스가")
        self.assertEqual(hs_story.josa("드림팀", "이", "가"), "드림팀이")
        self.assertEqual(hs_story.josa("장평초", "을", "를"), "장평초를")
        self.assertEqual(hs_story.josa("KBL", "이", "가"), "KBL이(가)")

    def test_potg_skips_unknown_jersey(self):
        rows = [{"player_id": 1, "jersey_no": "미상", "total_pts": 40, "eff": 40},
                {"player_id": 2, "jersey_no": "5", "name_display": "가나", "team_name": "A", "total_pts": 6, "eff": 6}]
        self.assertEqual(hs_story.pick_potg(rows)["player_id"], 2)
        self.assertIsNone(hs_story.pick_potg([{"player_id": 3, "jersey_no": "9", "total_pts": 0, "eff": 0}]))


class TestW2FrontendWiring(W2Base):
    VERSION = "20261225w2"

    def test_index_mounts_and_version(self):
        html = self._read("index.html")
        for needle in ('id="btn-season-wrapped"', "openSeasonWrapped()", 'id="modal-season-wrapped"', 'id="wrapped-canvas"',
                       'width="1080" height="1350"', "downloadWrappedPng()", "shareWrapped()", 'id="player-story-mount"',
                       "🎁 시즌 결산 카드"):
            self.assertIn(needle, html)
        self.assertEqual(set(re.findall(r'/static/(?:app\.js|styles\.css)\?v=([0-9A-Za-z]+)', html)), {self.VERSION})
        import verify_live_deploy
        self.assertEqual(verify_live_deploy.DEFAULT_VERSION, self.VERSION)
        with open(os.path.join(ROOT, "docs", "cloud_run_deploy_prompt.md"), encoding="utf-8") as f:
            self.assertIn(f"기대 캐시 버전: {self.VERSION}", f.read())

    def test_app_js_wiring(self):
        js = self._read("app.js")
        for needle in ("/season-wrapped", "function renderPlayerStory(data)", "function gameReportHtml(data)",
                       "📅 최근 폼 · 주말 리포트", "🏆 커리어 하이", "🏅 수훈선수 (POTG) &amp; 경기 리포트",
                       "function drawSeasonWrappedCanvas(", "toDataURL('image/png')", "navigator.canShare", "▲ "):
            self.assertIn(needle, js)
        self.assertIn("renderPlayerStory(data);", self._js_fn(js, "function renderPlayerDetail("))
        self.assertIn("${gameReportHtml(data)}", self._js_fn(js, "async function reloadCurrentGame("))
        self.assertIn("storyMount.innerHTML = ''", self._js_fn(js, "function showPlayerSkeleton("))
        # 화면 카드는 응답에 실린 값만 쓴다(선수 화면에서 추가 요청 0회)
        self.assertNotIn("apiGet", self._js_fn(js, "function renderPlayerStory("))
        self.assertNotIn("err.message", self._js_fn(js, "async function openSeasonWrapped("))

    def test_styles_mobile_safe(self):
        css = self._read("styles.css")
        for needle in (".w2-grid {", ".w2-highs {", ".w2-ms {", ".w2-potg {", ".w2-qbar", ".wrapped-box {", ".btn-wrapped {"):
            self.assertIn(needle, css)
        w2 = css[css.index("Wave 2: 시즌 결산"):]
        self.assertIn("@media (max-width: 768px)", w2)
        self.assertNotRegex(w2, r"min-width:\s*[1-9]\d{2,}px")              # 375px 넘침을 만드는 고정 최소 폭 없음
        self.assertIn("calc(100vw - 24px)", w2)

    def test_dockerfile_ships_hs_story(self):
        with open(os.path.join(ROOT, "Dockerfile"), encoding="utf-8") as f:
            copy_line = next(l for l in f if l.startswith("COPY db.py"))
        self.assertIn("hs_story.py", copy_line.split())
