# -*- coding: utf-8 -*-
"""
HoopStat PostgreSQL(Google Cloud SQL) 호환 어댑터
- DATABASE_URL 환경변수가 설정되면 db.py의 모든 SQLite 문법(?, INSERT OR IGNORE, PRAGMA 등)을
  PostgreSQL(psycopg2 ThreadedConnectionPool)로 투명하게 변환 실행합니다.
- psycopg2.extras.DictRow를 사용해 row["col"] 및 row[0] 양쪽 접근을 모두 100% 호환합니다.
"""
import os
import re
import threading
import psycopg2
import psycopg2.extras
from psycopg2.pool import ThreadedConnectionPool

_POOL = None
_POOL_LOCK = threading.Lock()


def _get_pool() -> ThreadedConnectionPool:
    global _POOL
    if _POOL is None:
        with _POOL_LOCK:
            if _POOL is None:
                dsn = os.environ["DATABASE_URL"].strip()
                _POOL = ThreadedConnectionPool(1, 15, dsn=dsn)
    return _POOL


def _translate_sql(sql: str) -> str:
    s = sql.strip()
    if s.upper().startswith("PRAGMA"):
        return "SELECT 1"
    # INSERT OR IGNORE INTO ... -> INSERT INTO ... ON CONFLICT DO NOTHING
    is_ignore = bool(re.match(r"^\s*INSERT\s+OR\s+IGNORE\s+INTO\s+", s, re.I))
    if is_ignore:
        s = re.sub(r"^\s*INSERT\s+OR\s+IGNORE\s+INTO\s+", "INSERT INTO ", s, count=1, flags=re.I)
        if "ON CONFLICT" not in s.upper():
            s = s.rstrip(";") + " ON CONFLICT DO NOTHING"
    # INSERT OR REPLACE INTO player_summary_cache / team_summary_cache
    if re.match(r"^\s*INSERT\s+OR\s+REPLACE\s+INTO\s+", s, re.I):
        s = re.sub(r"^\s*INSERT\s+OR\s+REPLACE\s+INTO\s+", "INSERT INTO ", s, count=1, flags=re.I)
        if "ON CONFLICT" not in s.upper():
            s = s.rstrip(";") + " ON CONFLICT DO NOTHING"
    # SQLite ? 플레이스홀더 -> PostgreSQL %s, 문자열 리터럴 내부 % -> %% 이스케이프
    out = []
    in_single = False
    for ch in s:
        if ch == "'":
            in_single = not in_single
            out.append(ch)
        elif ch == "%" and in_single:
            out.append("%%")
        elif ch == "?" and not in_single:
            out.append("%s")
        else:
            out.append(ch)
    s = "".join(out)
    # SQLite GROUP_CONCAT(DISTINCT col) -> STRING_AGG(DISTINCT col, ',')
    s = re.sub(r"GROUP_CONCAT\s*\(\s*DISTINCT\s+([^)]+)\)", r"STRING_AGG(DISTINCT \1, ',')", s, flags=re.I)
    s = re.sub(r"GROUP_CONCAT\s*\(\s*([^,)]+)\s*\)", r"STRING_AGG(\1, ',')", s, flags=re.I)
    return s


class _PgCursorProxy:
    def __init__(self, raw_cur):
        self._cur = raw_cur
        self.lastrowid = None

    @property
    def rowcount(self):
        return self._cur.rowcount

    @property
    def description(self):
        return self._cur.description

    def execute(self, sql: str, params=()):
        tsql = _translate_sql(sql)
        # INSERT 문이면 lastrowid 확보를 위해 RETURNING id 자동 부착(단, ON CONFLICT DO NOTHING 제외 시 안전 처리)
        want_id = (
            re.match(r"^\s*INSERT\s+INTO\s+", tsql, re.I)
            and "RETURNING" not in tsql.upper()
            and "summary_cache" not in tsql.lower()
        )
        if want_id:
            tsql_ret = tsql.rstrip(";") + " RETURNING id"
            try:
                self._cur.execute(tsql_ret, params or ())
                row = self._cur.fetchone()
                self.lastrowid = row[0] if row else None
                return self
            except Exception:
                self._cur.connection.rollback()
                # id 컬럼이 없는 테이블이면 일반 실행
        self._cur.execute(tsql, params or ())
        return self

    def executemany(self, sql: str, seq_of_params):
        tsql = _translate_sql(sql)
        self._cur.executemany(tsql, seq_of_params)
        return self

    def fetchone(self):
        return self._cur.fetchone()

    def fetchall(self):
        return self._cur.fetchall()

    def __iter__(self):
        return iter(self._cur)


class PgCompatConnection:
    def __init__(self):
        self._pool = _get_pool()
        self._conn = self._pool.getconn()

    def cursor(self):
        return _PgCursorProxy(self._conn.cursor(cursor_factory=psycopg2.extras.DictCursor))

    def execute(self, sql: str, params=()):
        cur = self.cursor()
        cur.execute(sql, params)
        return cur

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        if self._conn is not None:
            try:
                self._conn.rollback()
            except Exception:
                pass
            self._pool.putconn(self._conn)
            self._conn = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type:
            self.rollback()
        self.close()
