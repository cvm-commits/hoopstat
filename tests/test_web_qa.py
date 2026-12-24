# -*- coding: utf-8 -*-
"""
HoopStat 웹 영구 회귀 QA 스위트 (Phase 1~5 + Batch B + Batch C + Batch D + ep6 + fp7 + 관리자 PIN 변경)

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
        self.assertTrue(m.group(1).endswith(("p5", "p6", "p7")), m.group(1))  # Batch C·D 는 …cp5/…dp5, ep6 → …ep6, fp7 → …fp7 (TestEp6Frontend 에서 정확한 값 검증)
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
        self.assertIn(versions.pop()[-3:], ("cp5", "dp5", "ep6", "fp7"))  # 현재 배포 버전은 …fp7 (TestEp6Frontend 에서 정확한 값 검증)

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
        self.assertEqual(versions, {"20261224fp7"})  # ep6·fp7 에서 index.html 의 app.js·styles.css 버전만 올렸다(전용 페이지 자산은 …dp5 유지)
        for needle in ('href="/terms"', 'href="/privacy"', 'href="/request-removal"', "이용약관", "개인정보처리방침",
                       "정보 정정·삭제 요청", 'id="btn-signup-top" href="/signup"', 'href="/login?tab=reset"',
                       'class="btn-ghost mobile-more-link" data-guest-only href="/signup"', 'onclick="openAuthModal()"'):
            self.assertIn(needle, html)
        home = client.get("/").text
        for needle in ("20261224fp7", 'href="/request-removal"', 'href="/signup"'):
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
        self.assertEqual(set(re.findall(r'/static/(?:app\.js|styles\.css)\?v=([0-9A-Za-z]+)', html)), {"20261224fp7"})
        home = client.get("/").text
        self.assertIn("app.js?v=20261224fp7", home)
        self.assertIn("styles.css?v=20261224fp7", home)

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
        chart = js.split("function playerTrendSeries")[1]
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

    def _run(self, expect_version="20261224fp7"):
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
                       "HOOPSTAT_AUTH_SECRET", "--update-env-vars", "python verify_live_deploy.py", "update-traffic", "20261224fp7"):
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
        self.assertEqual(set(re.findall(r'/static/(?:app\.js|styles\.css)\?v=([0-9A-Za-z]+)', html)), {"20261224fp7"})
        self.assertIn("app.js?v=20261224fp7", client.get("/").text)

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


if __name__ == "__main__":
    unittest.main(verbosity=2)
