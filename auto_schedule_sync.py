# -*- coding: utf-8 -*-
"""
HoopStat 무인 경기일정 자동 수집기 (세션·PC 독립 클라우드 예약 실행용)
- 1) KBA(대한민국농구협회) 공식 국내대회 캘린더
- 2) KBL 유스 공식 API (youth-api.kbl.or.kr) 클럽대회 · 드림컵 · Y리그
- 3) 공식 유튜브 중계 채널 예정 라이브(UPCOMING) 감지 (경량 HTML 조회, yt-dlp 미사용 -> 봇 제한 0)
"""
from datetime import datetime, timedelta, timezone
import json
import os
import re
import urllib.request
import urllib.parse

import db

# 일정의 "오늘"·연도는 서버 타임존(UTC)이 아닌 한국시간(KST, UTC+9) 기준으로 계산한다.
_KST = timezone(timedelta(hours=9))


def _now_kst() -> datetime:
    return datetime.now(_KST).replace(tzinfo=None)

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"

KBL_API = "https://youth-api.kbl.or.kr/web/youth"
KBL_HEADERS = {
    "User-Agent": UA,
    "Origin": "https://youth.kbl.or.kr",
    "Referer": "https://youth.kbl.or.kr/",
    "Channel": "WEB",
    "TeamCode": "YH",
    "lang": "ko",
    "X-Requested-With": "XMLHttpRequest",
}

YT_OFFICIAL_CHANNELS = [
    ("KBA Live", "https://www.youtube.com/@KBALive/streams", "유소년 U12"),
    ("한국중고농구연맹", "https://www.youtube.com/@KSSBF/streams", "고등부"),
    ("한국초등농구연맹", "https://www.youtube.com/@kebf_basketball/streams", "초등부"),
    ("KUSF SPORT", "https://www.youtube.com/@KUSFSPORT/streams", "대학부"),
]


def ensure_schedules_table():
    """schedules 테이블이 없으면 생성한다 (SQLite / PostgreSQL 공용)."""
    conn = db.get_connection()
    is_pg = bool(os.environ.get("DATABASE_URL", "").strip())
    pk = "SERIAL PRIMARY KEY" if is_pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS schedules (
            id {pk},
            source TEXT NOT NULL,
            tournament TEXT NOT NULL,
            category TEXT DEFAULT '전체',
            start_date TEXT DEFAULT '',
            end_date TEXT DEFAULT '',
            game_date TEXT DEFAULT '',
            team_a TEXT DEFAULT '',
            team_b TEXT DEFAULT '',
            venue TEXT DEFAULT '',
            youtube_url TEXT DEFAULT '',
            status TEXT DEFAULT '예정',
            confidence TEXT DEFAULT '공식공지',
            updated_at TEXT DEFAULT '',
            UNIQUE(source, tournament, game_date, team_a, team_b)
        )
        """
    )
    conn.commit()
    conn.close()


def _upsert_schedule(conn, row: dict):
    now_str = _now_kst().strftime("%Y-%m-%d %H:%M:%S")
    is_pg = bool(os.environ.get("DATABASE_URL", "").strip())
    sql = """
        INSERT INTO schedules (
            source, tournament, category, start_date, end_date, game_date,
            team_a, team_b, venue, youtube_url, status, confidence, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(source, tournament, game_date, team_a, team_b) DO UPDATE SET
            category = excluded.category,
            start_date = excluded.start_date,
            end_date = excluded.end_date,
            venue = CASE WHEN excluded.venue != '' THEN excluded.venue ELSE schedules.venue END,
            youtube_url = CASE WHEN excluded.youtube_url != '' THEN excluded.youtube_url ELSE schedules.youtube_url END,
            status = excluded.status,
            confidence = excluded.confidence,
            updated_at = excluded.updated_at
    """
    conn.execute(
        sql,
        (
            row.get("source", "KBA"),
            (row.get("tournament") or "").strip()[:120],
            (row.get("category") or "전체").strip()[:40],
            (row.get("start_date") or "").strip()[:16],
            (row.get("end_date") or "").strip()[:16],
            (row.get("game_date") or row.get("start_date") or "").strip()[:16],
            (row.get("team_a") or "").strip()[:60],
            (row.get("team_b") or "").strip()[:60],
            (row.get("venue") or "").strip()[:80],
            (row.get("youtube_url") or "").strip()[:200],
            (row.get("status") or "예정").strip()[:20],
            (row.get("confidence") or "공식공지").strip()[:20],
            now_str,
        ),
    )


def _infer_category(text: str, default: str = "전체") -> str:
    t = text or ""
    if "3x3" in t.lower() or "3대3" in t:
        return "3x3"
    if "초등" in t:
        return "초등부"
    if "중고" in t or "고등" in t:
        return "고등부"
    if "중등" in t or "중학" in t:
        return "중등부"
    if "대학" in t or "KUSF" in t or "U-리그" in t:
        return "대학부"
    if "디비전" in t or "생활체육" in t or "동호회" in t:
        return "동호회"
    if "i-League" in t or "i리그" in t or "아이리그" in t or "유소년" in t or "유스" in t:
        return "유소년 U12"
    return default


def fetch_kba_calendar() -> list[dict]:
    """KBA 공식 국내대회 일정 페이지에서 올해·내년 대회 일정을 파싱한다."""
    out = []
    today = _now_kst().strftime("%Y-%m-%d")
    for yr in (_now_kst().year, _now_kst().year + 1):
        url = f"https://www.koreabasketball.or.kr/game/dom_schedule.php?s_year={yr}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=12) as r:
                raw = r.read()
            html = raw.decode("utf-8", errors="ignore")
            if "대회" not in html:
                html = raw.decode("euc-kr", errors="ignore")
            # 테이블 행 파싱
            for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S | re.I):
                tds = [re.sub(r"<[^>]+>", " ", c).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S | re.I)]
                tds = [re.sub(r"\s+", " ", c) for c in tds if c.strip()]
                if len(tds) < 2:
                    continue
                joined = " ".join(tds)
                dm = re.search(r"(202[5-8])[.\-/](\d{1,2})[.\-/](\d{1,2})\s*[~-]\s*(?:(202[5-8])[.\-/])?(\d{1,2})[.\-/](\d{1,2})", joined)
                if not dm:
                    continue
                s_date = f"{dm.group(1)}-{int(dm.group(2)):02d}-{int(dm.group(3)):02d}"
                e_yr = dm.group(4) or dm.group(1)
                e_date = f"{e_yr}-{int(dm.group(5)):02d}-{int(dm.group(6)):02d}"
                # 가장 긴 한글 텍스트를 대회명으로 채택
                title_cands = [c for c in tds if not re.match(r"^\d{4}[.\-/]", c) and len(c) >= 4]
                if not title_cands:
                    continue
                title = max(title_cands, key=len)
                venue = next((c for c in tds if c != title and any(k in c for k in ("체육관", "시", "군", "구", "도"))), "")
                status = "진행중" if (s_date <= today <= e_date) else ("예정" if s_date > today else "종료")
                if status == "종료":
                    continue
                out.append({
                    "source": "KBA공식",
                    "tournament": title,
                    "category": _infer_category(title),
                    "start_date": s_date,
                    "end_date": e_date,
                    "game_date": s_date,
                    "venue": venue,
                    "status": status,
                    "confidence": "공식공지",
                })
        except Exception:
            continue
    return out


def fetch_kbl_youth_schedules() -> list[dict]:
    """youth-api.kbl.or.kr 공식 API(/seasons?seasonKind=1,5,6)에서 최신/예정 유스 대회 일정을 수집한다."""
    out = []
    today = _now_kst().strftime("%Y-%m-%d")
    cur_yr = _now_kst().year
    for kind, label in (("1", "클럽대회"), ("5", "드림컵"), ("6", "Y리그")):
        try:
            req = urllib.request.Request(f"{KBL_API}/seasons?seasonKind={kind}", headers=KBL_HEADERS)
            with urllib.request.urlopen(req, timeout=12) as r:
                items = json.loads(r.read().decode("utf-8"))
            if not isinstance(items, list):
                items = items.get("data") or items.get("list") or []
            for it in items[:4]:
                if not isinstance(it, dict):
                    continue
                yr_val = int(str(it.get("year") or "0")[:4] or 0)
                if yr_val < cur_yr:
                    continue
                name = str(it.get("seasonName") or it.get("seasonNm") or it.get("title") or f"{yr_val} KBL 유스 {label}").strip()
                sd = str(it.get("startDate") or it.get("startDt") or f"{yr_val}-01-01").replace(".", "-").strip()[:10]
                ed = str(it.get("endDate") or it.get("endDt") or sd).replace(".", "-").strip()[:10]
                status = "진행중" if sd <= today <= ed else ("예정" if sd > today else "종료")
                out.append({
                    "source": "KBL유스API",
                    "tournament": name,
                    "category": "유소년 U12",
                    "start_date": sd,
                    "end_date": ed,
                    "game_date": sd,
                    "venue": str(it.get("place") or "").strip(),
                    "status": status,
                    "confidence": "공식API",
                })
        except Exception:
            continue
    return out


def fetch_youtube_upcoming_streams() -> list[dict]:
    """공식 농구 중계 채널의 예정 라이브(UPCOMING)를 경량 HTML 조회로 감지한다."""
    out = []
    today = _now_kst().strftime("%Y-%m-%d")
    for ch_name, url, default_cat in YT_OFFICIAL_CHANNELS:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ko-KR,ko;q=0.9"})
            with urllib.request.urlopen(req, timeout=12) as r:
                html = r.read().decode("utf-8", errors="ignore")
            m = re.search(r"var ytInitialData\s*=\s*(\{.*?\});</script>", html, re.S)
            if not m:
                continue
            blob = m.group(1)
            # upcomingEventData가 있는 예정 중계 블록만 추출
            for vm in re.finditer(r'"videoId":"([A-Za-z0-9_-]{11})".{0,1800}?"upcomingEventData":\{"startTime":"(\d+)"', blob, re.S):
                vid, epoch_s = vm.group(1), int(vm.group(2))
                dt_str = datetime.fromtimestamp(epoch_s, _KST).strftime("%Y-%m-%d")
                if dt_str < today:
                    continue
                # 근접 title 텍스트 추출
                chunk = blob[vm.start():min(len(blob), vm.start() + 1200)]
                tm = re.search(r'"title":\{"runs":\[\{"text":"([^"]+)"', chunk)
                title = tm.group(1) if tm else f"{ch_name} 예정 중계"
                out.append({
                    "source": f"YT:{ch_name}",
                    "tournament": title,
                    "category": _infer_category(title, default_cat),
                    "start_date": dt_str,
                    "end_date": dt_str,
                    "game_date": dt_str,
                    "youtube_url": f"https://www.youtube.com/watch?v={vid}",
                    "status": "예정",
                    "confidence": "유튜브예정",
                })
        except Exception:
            continue
    return out


def get_upcoming_schedules_for_api(limit: int = 8) -> list[dict]:
    """홈 화면 '다가오는 일정' 스트립용 최신 예정/진행중 일정을 반환한다."""
    ensure_schedules_table()
    today = _now_kst().strftime("%Y-%m-%d")
    conn = db.get_connection()
    rows = conn.execute(
        """
        SELECT tournament, category, start_date, end_date, game_date, venue, youtube_url, status, source
        FROM schedules
        WHERE COALESCE(NULLIF(end_date, ''), game_date) >= ?
        ORDER BY game_date ASC, id ASC
        LIMIT ?
        """,
        (today, limit),
    ).fetchall()
    conn.close()
    out = []
    for r in rows:
        rd = dict(r)
        sd = rd.get("start_date") or rd.get("game_date") or ""
        ed = rd.get("end_date") or ""
        date_disp = f"{sd} ~ {ed[5:]}" if (ed and ed != sd and len(ed) >= 10) else sd
        out.append({
            "date": date_disp,
            "tournament": rd["tournament"],
            "category": rd.get("category") or "전체",
            "status": rd.get("status") or "예정",
            "youtube_url": rd.get("youtube_url") or "",
            "source": rd.get("source") or "",
        })
    return out


def sync_all(mode: str = "full") -> dict:
    """mode='full'(매일 06시: KBA+KBL+YT) 또는 mode='upcoming'(3시간마다: YT 예정중계)."""
    ensure_schedules_table()
    collected = []
    counts = {"kba": 0, "kbl": 0, "youtube_upcoming": 0}
    if mode == "full":
        kba_rows = fetch_kba_calendar()
        counts["kba"] = len(kba_rows)
        collected.extend(kba_rows)

        kbl_rows = fetch_kbl_youth_schedules()
        counts["kbl"] = len(kbl_rows)
        collected.extend(kbl_rows)

    yt_rows = fetch_youtube_upcoming_streams()
    counts["youtube_upcoming"] = len(yt_rows)
    collected.extend(yt_rows)

    conn = db.get_connection()
    for row in collected:
        _upsert_schedule(conn, row)
    conn.commit()
    total_active = conn.execute(
        "SELECT COUNT(*) FROM schedules WHERE COALESCE(NULLIF(end_date, ''), game_date) >= ?",
        (_now_kst().strftime("%Y-%m-%d"),),
    ).fetchone()[0]
    conn.close()
    return {"mode": mode, "fetched": counts, "upserted": len(collected), "active_upcoming_total": int(total_active)}


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["full", "upcoming"], default="full")
    args = ap.parse_args()
    res = sync_all(mode=args.mode)
    print(json.dumps(res, ensure_ascii=False, indent=2))
