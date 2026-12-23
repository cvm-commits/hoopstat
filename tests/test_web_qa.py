# -*- coding: utf-8 -*-
"""
HoopStat 웹 영구 회귀 QA 스위트 (Phase 1~5 + Batch B + Batch C + Batch D)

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
        self.assertTrue(m.group(1).endswith("p5"), m.group(1))  # Batch C 이후 버전은 …cp5 (TestBatchCFrontend 에서 검증)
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
        self.assertIn(versions.pop()[-3:], ("cp5", "dp5"))  # Batch D 배포 버전은 …dp5 (TestBatchDPages 에서 정확한 값 검증)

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
        self.assertEqual(versions, {"20261223dp5"})
        for needle in ('href="/terms"', 'href="/privacy"', 'href="/request-removal"', "이용약관", "개인정보처리방침",
                       "정보 정정·삭제 요청", 'id="btn-signup-top" href="/signup"', 'href="/login?tab=reset"',
                       'class="btn-ghost mobile-more-link" data-guest-only href="/signup"', 'onclick="openAuthModal()"'):
            self.assertIn(needle, html)
        home = client.get("/").text
        for needle in ("20261223dp5", 'href="/request-removal"', 'href="/signup"'):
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
