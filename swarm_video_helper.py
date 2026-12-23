# -*- coding: utf-8 -*-
"""
HoopStat Antigravity Swarm / 3-AI 병렬 비전 전용 경기 분석 헬퍼
- 유료 API 일절 미사용!
- 종별 자동 보정(`classify_category`) 내장: 3x3 / 동호회 / 유소년 U10·U12·U15 / 초·중·고·대학부 (클럽팀 엘리트 오분류 방지)
- 5~9시간 합본 중계(Cloud SQL `video_start_sec > 0` 및 `broadcast_chapters_cache.json`) 구간 분할 다운로드(`--download-sections`) 지원
  * events.timestamp_sec에는 반드시 `start_sec + 로컬초`(원본 유튜브 실제 초)로 저장
  * 기존 game_id가 있으면 중복 생성 없이 이벤트 추가 + analysis_status='완료' 업데이트
- 챕터 없는 2시간 이상 장시간 영상은 4분 간격 저해상도 스캔으로 경기 전환 구간을 자동 분할
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime

REPO = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, REPO)

# Cloud SQL PostgreSQL 직결 기본값
PG_DSN = os.environ.get(
    "DATABASE_URL",
    "postgresql://postgres:HoopStat2026!PgSql@8.230.7.212:5432/postgres?sslmode=require",
)
os.environ["DATABASE_URL"] = PG_DSN

import db
import claude_sprint_analyzer as csa

CLAIM_LOCK_PATH = os.path.join(REPO, "swarm_claimed_ids.json")
BROADCAST_CACHE_PATH = os.path.join(REPO, "broadcast_chapters_cache.json")
TMP_ROOT = r"D:\hoopstat_tmp_sprint" if os.path.exists("D:\\") else os.path.join(REPO, "tmp_sprint")
VIDEO_DENYLIST_PATH = os.path.join(REPO, "swarm_video_denylist.json")

# ==================== 데이터 재발 방지 가드 (ep6) ====================
# (1) 비농구(배구·족구) 영상 차단  (2) 팀명 공백 표기 정규화  (3) 공식기록 경기에 AI 이벤트 중복 적재 차단
_NON_BASKETBALL_RE = re.compile(r"(배구|(?<!가)족구|발리볼|volleyball|V-?리그)", re.IGNORECASE)
_BASKETBALL_WORD_RE = re.compile(r"(농구|바스켓|basketball)", re.IGNORECASE)
_NON_BASKETBALL_EVENT_RE = re.compile(r"(랠리|배구|족구|서브\s*득점|스파이크)")
_OFFICIAL_SOURCE_RE = re.compile(r"(공식|기록지)")
_AI_SOURCE_RE = re.compile(r"(AI|풀스캔|영상분석)", re.IGNORECASE)
_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200d\u2060\ufeff]")
# 큐 SQL용: 공식기록(공식·기록지 계열, AI/풀스캔 제외) 이벤트가 이미 있는 경기는 AI 분석 대상에서 뺀다
_SQL_NO_OFFICIAL_EVENTS = """
          AND NOT EXISTS (
              SELECT 1 FROM events eo WHERE eo.game_id = g.id
                AND (eo.source LIKE '%공식%' OR eo.source LIKE '%기록지%')
                AND eo.source NOT LIKE '%AI%' AND eo.source NOT LIKE '%풀스캔%' AND eo.source NOT LIKE '%영상분석%'
          )"""


def is_non_basketball_text(*texts) -> bool:
    """대회명·제목·팀명에 배구/족구 표기가 있고 '농구' 표기는 없으면 True (예: '협회장배구리시농구대회'는 농구라 False)."""
    joined = " ".join(str(t or "") for t in texts)
    return bool(_NON_BASKETBALL_RE.search(joined)) and not _BASKETBALL_WORD_RE.search(joined)


def is_official_source(source) -> bool:
    """events.source 가 공식기록 계열(KBA 공식기록지 · KSSBF 공식기록지 · KBA i-리그 공식 등)이면 True. AI/풀스캔 계열은 False."""
    src = str(source or "")
    return bool(_OFFICIAL_SOURCE_RE.search(src)) and not _AI_SOURCE_RE.search(src)


def load_video_denylist() -> set[str]:
    """농구가 아닌 것으로 확인돼 DB에서 지운 유튜브 영상 ID 목록(재수집·재적재 방지)."""
    try:
        with open(VIDEO_DENYLIST_PATH, encoding="utf-8") as f:
            data = json.load(f)
        items = data.get("youtube_ids", []) if isinstance(data, dict) else data
        return {str(x.get("youtube_id") if isinstance(x, dict) else x).strip() for x in items if x}
    except Exception:
        return set()


def normalize_team_name(name) -> str:
    """팀명 표기 정리: 유니코드 NFKC(전각 공백 등) + 제로폭 문자 제거 + 앞뒤 공백 제거 + 연속 공백 1칸."""
    import unicodedata
    txt = unicodedata.normalize("NFKC", str(name or ""))
    txt = _ZERO_WIDTH_RE.sub("", txt)
    return re.sub(r"\s+", " ", txt).strip()


def team_name_key(name) -> str:
    """공백을 모두 지운 비교용 키 ('QA 썬더스' == 'QA썬더스')."""
    return re.sub(r"\s+", "", normalize_team_name(name)).casefold()


def resolve_canonical_team(conn, team_name, category) -> tuple[str, str]:
    """(표준 팀명, 사유)를 돌려준다. 같은 종별 안에 공백만 다른 기존 팀명이 있으면 그 표기를 쓴다.
    - exact: 정리한 표기가 이미 DB에 있음 / matched: 공백만 다른 기존 표기 1개(또는 경기 수가 가장 많은 표기)로 맞춤
    - new: 기존 팀 없음 / ambiguous: 후보가 여럿이고 경기 수가 같아 자동 치환 보류(정리한 표기 그대로 사용)"""
    norm = normalize_team_name(team_name)
    cat = str(category or "").strip()
    key = team_name_key(norm)
    if not norm or not cat or not key:
        return norm, "new"
    rows = conn.execute(
        """
        SELECT t.team_name AS team_name, SUM(t.n) AS n FROM (
            SELECT team_a AS team_name, COUNT(*) AS n FROM games WHERE category = ? GROUP BY team_a
            UNION ALL
            SELECT team_b AS team_name, COUNT(*) AS n FROM games WHERE category = ? GROUP BY team_b
            UNION ALL
            SELECT team_name AS team_name, 0 AS n FROM teams WHERE category = ?
        ) t GROUP BY t.team_name
        """,
        (cat, cat, cat),
    ).fetchall()
    cands: dict[str, int] = {}
    for r in rows:
        existing = str(r[0] or "")
        if existing and team_name_key(existing) == key and not db.is_malformed_tournament_team(existing):
            cands[existing] = cands.get(existing, 0) + int(r[1] or 0)
    if not cands:
        return norm, "new"
    if norm in cands:
        return norm, "exact"
    ranked = sorted(cands.items(), key=lambda kv: (-kv[1], kv[0]))
    if len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
        return norm, "ambiguous"
    return ranked[0][0], "matched"


def find_official_event_sources(conn, game_id: int) -> dict[str, int]:
    """해당 경기에 이미 들어 있는 공식기록 계열 이벤트의 {source: 건수}."""
    rows = conn.execute(
        "SELECT COALESCE(source, '') AS source, COUNT(*) AS n FROM events WHERE game_id = ? GROUP BY COALESCE(source, '')",
        (int(game_id),),
    ).fetchall()
    return {str(r[0]): int(r[1] or 0) for r in rows if is_official_source(r[0])}


def _is_blocked_video(meta: dict, denylist: set[str]) -> bool:
    return str(meta.get("youtube_id") or "") in denylist or is_non_basketball_text(
        meta.get("tournament"), meta.get("title"), meta.get("team_a"), meta.get("team_b")
    )

_CLUB_TEAM_HINTS = (
    "삼성", "썬더스", "SK", "LG", "세이커스", "KCC", "DB", "모비스", "소노",
    "정관장", "KGC", "KT", "가스공사", "한국가스", "오리온", "전자랜드",
    "농구교실", "스포츠클럽", "농구단", "아카데미", "바스켓볼", "주니어",
    "B-LAB", "TOP", "클러치", "퀀텀", "더그릿", "아울스", "업템포", "클럽",
    "동호회", "OB", "FC", "TEAM", "팀", "스킬", "유스",
)
_YOUTH_MARKERS = (
    "U8", "U9", "U10", "U11", "U12", "U13", "U14", "U15",
    "유소년", "초등", "중등", "고등", "I-리그", "I리그", "I1", "I2", "I3", "I4",
    "KBL유스", "KBL 유스", "초3", "초4", "초5", "초6", "중등클럽",
)


def _is_club_team(team_a: str, team_b: str) -> bool:
    both = f"{team_a} {team_b}".upper()
    if any(k.upper() in both for k in _CLUB_TEAM_HINTS):
        return True
    # 학교 접미사(초/중/고/대)가 양팀 모두에 없으면 클럽/동호회 가능성 높음
    school_re = r"(초|초등학교|중|중학교|고|고등학교|대|대학교)$"
    if not (re.search(school_re, (team_a or "").strip()) and re.search(school_re, (team_b or "").strip())):
        return True
    return False


def classify_category(
    tournament: str,
    team_a: str,
    team_b: str,
    title: str = "",
    fallback_cat: str = "동호회",
) -> str:
    """대회명·팀명·유튜브 제목 기준으로 종별을 자동 보정한다 (클럽팀 엘리트 오분류 방지)."""
    text = f"{tournament or ''} {title or ''} {team_a or ''} {team_b or ''}"
    t_up = text.upper()

    # 1. 3x3 최우선
    if "3X3" in t_up or "3대3" in text or "KXO" in t_up:
        return "3x3"

    has_youth = bool(re.search(r"U[- ]?(8|9|10|11|12|13|14|15)", t_up)) or any(
        m.upper() in t_up for m in _YOUTH_MARKERS
    )
    teams_str = f"{team_a or ''} {team_b or ''}"
    has_elem_school = bool(re.search(r"[가-힣]{2,}(?:초교|초등학교|초)(?:\s|$|\()", teams_str))

    # 2. 성인 동호회 / 생활체육 / 디비전3~6
    # 예외: 초등학교 팀(비봉초·국원초 등)이나 유소년 클럽이 '생활체육' 대회에 출전한 경우 동호회로 덮어쓰지 않음
    strict_adult_re = r"(디비전\s*[3456]|일반부|동호회|직장인|하늘배|성인|대학동아리)"
    lifestyle_re = r"(생활체육|생활\s*스포츠|동아리)"
    if re.search(strict_adult_re, text, re.IGNORECASE) and not has_elem_school:
        return "동호회"
    if re.search(lifestyle_re, text, re.IGNORECASE) and not has_elem_school and not has_youth:
        return "동호회"
    if ("클럽부" in text or "클럽리그" in text) and not has_youth and not has_elem_school:
        return "동호회"

    # 3. 유소년 세분화 (U10 / U12 / U15)
    if re.search(r"\bU[- ]?(9|10)\b|초\s*[34](?:학년)?", t_up):
        return "유소년 U10"
    if re.search(r"\bU[- ]?(11|12)\b|초\s*[56](?:학년)?", t_up):
        return "유소년 U12"
    if re.search(r"\bU[- ]?(13|14|15)\b|중등클럽", t_up):
        return "유소년 U15"

    # 3-b. 초등학교 팀이 포함된 경기(생활체육·지역대회 포함)는 초등부로 분류
    if has_elem_school:
        return "초등부"

    # 4. 대학부
    if re.search(r"(대학부|KUSF|U-?리그|MBC배\s*전국대학)", text, re.IGNORECASE):
        return "대학부"

    # 5. 학교 엘리트 (팀 정체성 원칙: 클럽팀은 엘리트 초/중/고로 넣지 않음)
    is_club = _is_club_team(team_a, team_b)
    if not is_club:
        if "초등부" in text or "초등연맹" in text:
            return "초등부"
        if "중등부" in text or "중학" in text:
            return "중등부"
        if "고등부" in text or "고교" in text:
            return "고등부"

    # 6. 폴백 보정: 클럽팀인데 fallback이 엘리트 초/중/고로 되어 있으면 유소년/동호회로 교정
    fb = (fallback_cat or "동호회").strip()
    if is_club and fb in ("초등부", "중등부", "고등부"):
        return "유소년 U12" if has_youth else "동호회"
    return fb


def _load_claimed() -> set[str]:
    if os.path.exists(CLAIM_LOCK_PATH):
        try:
            with open(CLAIM_LOCK_PATH, encoding="utf-8") as f:
                return set(json.load(f))
        except Exception:
            pass
    return set()


def _save_claimed(s: set[str]):
    with open(CLAIM_LOCK_PATH, "w", encoding="utf-8") as f:
        json.dump(sorted(s), f, ensure_ascii=False)


def _acquire_claim_lock():
    lock_path = CLAIM_LOCK_PATH + ".lock"
    for _ in range(40):
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(fd)
            return lock_path
        except FileExistsError:
            time.sleep(0.25)
    try:
        os.remove(lock_path)
    except Exception:
        pass
    fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    os.close(fd)
    return lock_path


def _extract_section_sheets_direct(
    youtube_url: str,
    out_dir: str,
    start_sec: int,
    end_sec: int,
    interval_sec: int = 30,
) -> list[dict]:
    """6시간 합본 중계에서 MP4 전체 다운로드 없이 yt-dlp -g 직결 URL + ffmpeg HTTP Range seek로 키프레임만 15~25초 만에 추출해 2x2 HD 시트를 만든다."""
    import concurrent.futures
    from PIL import Image, ImageDraw

    os.makedirs(out_dir, exist_ok=True)
    cmd = [
        "yt-dlp", "-g",
        "-f", "bestvideo[height<=480][ext=mp4]/best[height<=480]/bestvideo[height<=720][ext=mp4]",
        "--no-playlist",
        "--socket-timeout", "20",
    ]
    cookies_txt = os.path.join(REPO, "youtube_cookies.txt")
    if os.path.exists(cookies_txt):
        cmd.extend(["--cookies", cookies_txt])
    cmd.append(youtube_url)
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=35)
    except Exception:
        return []
    if r.returncode != 0:
        return []
    urls = [u.strip() for u in (r.stdout or "").splitlines() if u.strip().startswith("http")]
    if not urls:
        return []
    stream_url = urls[0]

    target_secs = list(range(int(start_sec), int(end_sec), max(10, int(interval_sec))))[:56]

    def _grab_one(sec: int):
        fpath = os.path.join(out_dir, f"f_{sec}.jpg")
        fcmd = [
            "ffmpeg", "-nostdin", "-loglevel", "error", "-y",
            "-ss", str(sec), "-i", stream_url,
            "-frames:v", "1", "-vf", "scale=720:405", "-q:v", "4", fpath,
        ]
        try:
            res = subprocess.run(fcmd, capture_output=True, timeout=20)
            if res.returncode == 0 and os.path.exists(fpath) and os.path.getsize(fpath) > 1000:
                return sec, fpath
        except Exception:
            pass
        return sec, None

    grabbed = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        for sec, fpath in ex.map(_grab_one, target_secs):
            if fpath:
                grabbed.append((sec, fpath))
    grabbed.sort(key=lambda x: x[0])

    tiles = []
    for sec, fpath in grabbed:
        try:
            im = Image.open(fpath).convert("RGB").resize((720, 405), Image.Resampling.BILINEAR)
            d = ImageDraw.Draw(im)
            rel = sec - int(start_sec)
            mm, ss = divmod(rel, 60)
            label = f"{mm:02d}:{ss:02d} ({sec}s)"
            d.rectangle([5, 5, 195, 27], fill=(0, 0, 0))
            d.text((10, 9), label, fill=(255, 230, 0))
            tiles.append((sec, im))
        except Exception:
            pass
        try:
            os.remove(fpath)
        except Exception:
            pass

    sheets = []
    per_sheet = 4
    for s_idx in range(0, len(tiles), per_sheet):
        batch = tiles[s_idx : s_idx + per_sheet]
        canvas = Image.new("RGB", (1440, 810), (15, 15, 15))
        for i, (_, im) in enumerate(batch):
            r_i, c_i = divmod(i, 2)
            canvas.paste(im, (c_i * 720, r_i * 405))
        spath = os.path.join(out_dir, f"sheet_{s_idx // per_sheet + 1:02d}.jpg")
        canvas.save(spath, quality=68, optimize=True)
        sheets.append({
            "path": spath,
            "start_sec": batch[0][0],
            "end_sec": batch[-1][0],
        })
    return sheets


def _download_section_mp4(youtube_url: str, out_dir: str, start_sec: int, end_sec: int) -> str | None:
    """5~9시간 합본 중계에서 특정 경기 구간(*start-end)만 잘라 내려받는다."""
    os.makedirs(out_dir, exist_ok=True)
    out_tpl = os.path.join(out_dir, "section.%(ext)s")
    section_spec = f"*{int(start_sec)}-{int(end_sec)}"
    cmd = [
        "yt-dlp",
        "-f", "bestvideo[height<=480][ext=mp4]/bestvideo[height<=720][ext=mp4]/best[height<=720]/worstvideo[ext=mp4]",
        "--no-playlist",
        "--download-sections", section_spec,
        "--sleep-requests", "2.0",
        "--socket-timeout", "25",
        "--retries", "2",
    ]
    cookies_txt = os.path.join(REPO, "youtube_cookies.txt")
    if os.path.exists(cookies_txt):
        cmd.extend(["--cookies", cookies_txt])
    cmd.extend(["-o", out_tpl, youtube_url])

    for attempt in range(2):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240)
        except subprocess.TimeoutExpired:
            return None
        if r.returncode == 0:
            for fn in os.listdir(out_dir):
                if fn.startswith("section.") and fn.endswith((".mp4", ".mkv", ".webm")):
                    return os.path.join(out_dir, fn)
            return None
        err = ((r.stderr or "") + " " + (r.stdout or "")).lower()
        if "429" in err or "not a bot" in err or "too many requests" in err:
            return None
    return None


def scan_long_video_segments(video_path: str, duration_sec: int, scan_interval_sec: int = 240) -> list[tuple[int, int]]:
    """챕터 없는 2시간+ 장시간 다경기 영상에서 4분 간격 저해상도 히스토그램 변화로 경기 전환 구간을 분할한다."""
    import cv2
    import numpy as np
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return [(0, min(duration_sec, 3000))]
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    prev_hist = None
    boundaries = [0]
    for sec in range(0, duration_sec, scan_interval_sec):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(sec * fps))
        ok, frame = cap.read()
        if not ok or frame is None:
            continue
        small = cv2.resize(frame, (160, 90))
        hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
        hist = cv2.calcHist([hsv], [0, 1], None, [16, 16], [0, 180, 0, 256])
        cv2.normalize(hist, hist)
        if prev_hist is not None:
            corr = float(cv2.compareHist(prev_hist, hist, cv2.HISTCMP_CORREL))
            # 최소 20분(1200초) 이상 지난 시점에서 큰 화면 전환(전광판/코트/팀 교체) 감지
            if corr < 0.55 and (sec - boundaries[-1]) >= 1200:
                boundaries.append(sec)
        prev_hist = hist
    cap.release()

    segments = []
    for i, st in enumerate(boundaries):
        en = boundaries[i + 1] if i + 1 < len(boundaries) else duration_sec
        en = min(en, st + 3300)
        if en - st >= 600:
            segments.append((st, en))
    return segments or [(0, min(duration_sec, 3000))]


def _extract_hd_2x2_sheets(
    video_path: str,
    out_dir: str,
    interval_sec: int = 8,
    base_offset_sec: int = 0,
) -> list[dict]:
    """2x2 대형 타일(각 타일 720x405, 전체 1440x810)로 점수판과 등번호가 선명하게 읽히는 시트를 생성한다."""
    import cv2
    from PIL import Image, ImageDraw
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return []
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    dur = int(total_frames / fps) if fps > 0 else 0
    if dur < 120:
        cap.release()
        return []

    tiles = []
    for sec in range(0, dur, interval_sec):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(sec * fps))
        ok, frame = cap.read()
        if not ok or frame is None:
            continue
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        im = Image.fromarray(rgb).resize((720, 405), Image.Resampling.BILINEAR)
        d = ImageDraw.Draw(im)
        actual_sec = base_offset_sec + sec
        mm, ss = divmod(sec, 60)
        label = f"{mm:02d}:{ss:02d} ({actual_sec}s)"
        d.rectangle([5, 5, 185, 27], fill=(0, 0, 0))
        d.text((10, 9), label, fill=(255, 230, 0))
        tiles.append((actual_sec, im))
    cap.release()

    sheets = []
    per_sheet = 4  # 2x2 = 1440x810
    for s_idx in range(0, len(tiles), per_sheet):
        batch = tiles[s_idx : s_idx + per_sheet]
        canvas = Image.new("RGB", (1440, 810), (15, 15, 15))
        for i, (_, im) in enumerate(batch):
            r_i, c_i = divmod(i, 2)
            canvas.paste(im, (c_i * 720, r_i * 405))
        spath = os.path.join(out_dir, f"sheet_{s_idx // per_sheet + 1:02d}.jpg")
        canvas.save(spath, quality=68, optimize=True)
        sheets.append({
            "path": spath,
            "start_sec": batch[0][0],
            "end_sec": batch[-1][0],
        })
    return sheets


def build_db_reverse_queue(claimed: set[str]) -> list[dict]:
    """
    [1순위] Cloud SQL games 중 youtube_url이 있고 아직 타임스탬프 이벤트(events.timestamp_sec > 0)가 없는 경기를
    오늘 날짜부터 최신 역순(game_date DESC, id DESC)으로 가져오되, 같은 날짜 안에서는 전 종별·전 팀이 골고루 섞이도록 라운드로빈 배정한다.
    (단경기 + 5~9시간 합본 중계 챕터 모두 지원, 매일 신규 수집되는 오늘 이후 경기 자동 최우선 배정!)
    """
    conn = db.get_connection()
    try:
        rows = conn.execute(
        """
        SELECT g.id, g.tournament, g.game_date, g.category, g.team_a, g.team_b,
               g.youtube_url, g.youtube_id, COALESCE(g.video_start_sec, 0) AS start_sec
        FROM games g
        WHERE COALESCE(g.youtube_id, '') != ''
          AND NOT EXISTS (
              SELECT 1 FROM events e WHERE e.game_id = g.id AND COALESCE(e.timestamp_sec, 0) > 0
          )""" + _SQL_NO_OFFICIAL_EVENTS + """
        ORDER BY g.game_date DESC, g.id DESC
        """
        ).fetchall()
    finally:
        conn.close()

    # 캐시된 챕터 종료 시각 맵
    cache_ends: dict[tuple[str, int], int] = {}
    if os.path.exists(BROADCAST_CACHE_PATH):
        try:
            with open(BROADCAST_CACHE_PATH, encoding="utf-8") as f:
                for b in json.load(f):
                    vid = b.get("youtube_id") or ""
                    dur = int(b.get("duration") or 0)
                    chs = sorted(b.get("chapters") or [], key=lambda x: int(x.get("start_sec") or 0))
                    for idx, ch in enumerate(chs):
                        st = int(ch.get("start_sec") or 0)
                        nxt = int(chs[idx + 1]["start_sec"]) if idx + 1 < len(chs) else dur
                        if nxt > st:
                            cache_ends[(vid, st)] = min(nxt, st + 3300)
        except Exception:
            pass

    # 합본 영상(video_start_sec > 0)별 다음 경기 시작 시각 인덱스
    by_vid: dict[str, list[int]] = {}
    for r in rows:
        if int(r[8]) > 0:
            by_vid.setdefault(str(r[7]), []).append(int(r[8]))
    for vid in by_vid:
        by_vid[vid] = sorted(set(by_vid[vid]))

    # 날짜별 그룹화 후 같은 날짜 내에서 종별/팀 라운드로빈으로 편중 방지
    from collections import defaultdict, deque
    # 챕터 시작 시각(video_start_sec)이 아직 매칭되지 않은 다경기 합본(동일 youtube_id에 start_sec=0이 2건 이상)은
    # 단경기 통다운로드 시 5~9시간 영상으로 타임아웃되므로 일반 단경기 대기열에서 제외
    zero_start_counts: dict[str, int] = defaultdict(int)
    for r in rows:
        if int(r[8]) == 0:
            zero_start_counts[str(r[7])] += 1

    by_date: dict[str, list[dict]] = defaultdict(list)
    seen_vid_start = set()
    for r in rows:
        gid = int(r[0])
        vid = str(r[7])
        st = int(r[8])
        if st == 0 and zero_start_counts[vid] > 1:
            continue
        claim_key = f"game:{gid}"
        if claim_key in claimed:
            continue
        if st > 0:
            if (vid, st) in seen_vid_start:
                continue
            seen_vid_start.add((vid, st))
            en = cache_ends.get((vid, st), 0)
            if en <= st:
                higher = [s for s in by_vid.get(vid, []) if s > st + 600]
                en = min(higher[0], st + 3300) if higher else (st + 3000)
            en = max(st + 1200, min(en, st + 3300))
            dur = en - st
        else:
            en = 0
            dur = 1800

        gdate = str(r[2] or "")[:10]
        by_date[gdate].append({
            "existing_game_id": gid,
            "claim_key": claim_key,
            "youtube_id": vid,
            "youtube_url": f"https://www.youtube.com/watch?v={vid}",
            "tournament": str(r[1] or ""),
            "game_date": gdate,
            "category": str(r[3] or "동호회"),
            "team_a": str(r[4] or ""),
            "team_b": str(r[5] or ""),
            "start_sec": st,
            "end_sec": en,
            "duration": dur,
        })

    out = []
    for gdate in sorted(by_date.keys(), reverse=True):
        day_items = by_date[gdate]
        # 같은 날짜 내에서는 (종별, 팀A) 버킷 라운드로빈으로 전국 전 종별·전 팀 골고루 분배
        cat_buckets: dict[str, deque] = defaultdict(deque)
        for it in day_items:
            cat_buckets[it["category"]].append(it)
        # 각 종별 버킷 내부도 같은 팀 연속 편중 방지
        for c in list(cat_buckets.keys()):
            items_c = list(cat_buckets[c])
            team_q: dict[str, deque] = defaultdict(deque)
            for it in items_c:
                team_q[it["team_a"]].append(it)
            spread = deque()
            while team_q:
                for tk in list(team_q.keys()):
                    spread.append(team_q[tk].popleft())
                    if not team_q[tk]:
                        del team_q[tk]
            cat_buckets[c] = spread
        while cat_buckets:
            for c in list(cat_buckets.keys()):
                out.append(cat_buckets[c].popleft())
                if not cat_buckets[c]:
                    del cat_buckets[c]
    return out


def build_chapter_queue(claimed: set[str]) -> list[dict]:
    """Cloud SQL에서 video_start_sec > 0 이고 타임스탬프 이벤트가 없는 합본 중계 경기 목록을 구성한다."""
    conn = db.get_connection()
    try:
        rows = conn.execute(
        """
        SELECT g.id, g.tournament, g.game_date, g.category, g.team_a, g.team_b,
               g.youtube_url, g.youtube_id, COALESCE(g.video_start_sec, 0) AS start_sec
        FROM games g
        WHERE COALESCE(g.video_start_sec, 0) > 0
          AND COALESCE(g.youtube_id, '') != ''
          AND NOT EXISTS (
              SELECT 1 FROM events e WHERE e.game_id = g.id AND COALESCE(e.timestamp_sec, 0) > 0
          )""" + _SQL_NO_OFFICIAL_EVENTS + """
        ORDER BY g.youtube_id, g.video_start_sec, g.id
        """
        ).fetchall()
    finally:
        conn.close()

    # 캐시된 챕터 종료 시각 맵 구성
    cache_ends: dict[tuple[str, int], int] = {}
    if os.path.exists(BROADCAST_CACHE_PATH):
        try:
            with open(BROADCAST_CACHE_PATH, encoding="utf-8") as f:
                for b in json.load(f):
                    vid = b.get("youtube_id") or ""
                    dur = int(b.get("duration") or 0)
                    chs = sorted(b.get("chapters") or [], key=lambda x: int(x.get("start_sec") or 0))
                    for idx, ch in enumerate(chs):
                        st = int(ch.get("start_sec") or 0)
                        nxt = int(chs[idx + 1]["start_sec"]) if idx + 1 < len(chs) else dur
                        if nxt > st:
                            cache_ends[(vid, st)] = min(nxt, st + 3300)
        except Exception:
            pass

    # 같은 youtube_id의 다음 경기 시작 시각으로도 end_sec 보완
    by_vid: dict[str, list[int]] = {}
    for r in rows:
        by_vid.setdefault(r[7], []).append(int(r[8]))
    for vid in by_vid:
        by_vid[vid] = sorted(set(by_vid[vid]))

    out = []
    seen_vid_start = set()
    for r in rows:
        gid = int(r[0])
        vid = str(r[7])
        st = int(r[8])
        claim_key = f"game:{gid}"
        if claim_key in claimed or (vid, st) in seen_vid_start:
            continue
        seen_vid_start.add((vid, st))

        en = cache_ends.get((vid, st), 0)
        if en <= st:
            starts = by_vid.get(vid, [])
            higher = [s for s in starts if s > st + 600]
            en = min(higher[0], st + 3300) if higher else (st + 3000)
        en = max(st + 1200, min(en, st + 3300))

        out.append({
            "existing_game_id": gid,
            "claim_key": claim_key,
            "youtube_id": vid,
            "youtube_url": f"https://www.youtube.com/watch?v={vid}",
            "tournament": str(r[1] or ""),
            "game_date": str(r[2] or ""),
            "category": str(r[3] or "유소년 U12"),
            "team_a": str(r[4] or ""),
            "team_b": str(r[5] or ""),
            "start_sec": st,
            "end_sec": en,
            "duration": en - st,
        })
    return out


def cmd_claim(worker_name: str, mode: str = "db_newest"):
    conn = db.get_connection()
    try:
        db_done = {r[0] for r in conn.execute("SELECT youtube_id FROM games WHERE COALESCE(youtube_id,'') != ''").fetchall()}
    finally:
        conn.close()
    denylist = load_video_denylist()

    os.makedirs(TMP_ROOT, exist_ok=True)
    for attempt in range(15):
        lock_path = _acquire_claim_lock()
        try:
            claimed = _load_claimed()
            skip = db_done | claimed | denylist
            if mode == "chapter":
                queue = build_chapter_queue(claimed)
            elif mode == "single":
                queue = sorted(csa.build_interleaved_queue(skip), key=lambda x: x.get("game_date", ""), reverse=True)
            else:
                # 1순위: DB 미분석 경기 (오늘 날짜 -> 과거 역순, 전 종별·전 팀 균형 배정, 오늘 이후 신규 경기 자동 최우선!)
                queue = build_db_reverse_queue(claimed)
                # 2순위: DB 미분석 경기가 모두 끝나면 campaign_video_queue.json 최신 역순
                if not queue:
                    queue = sorted(csa.build_interleaved_queue(skip), key=lambda x: x.get("game_date", ""), reverse=True)

            # 가드: 배구·족구 등 비농구 영상과 삭제 처리된 영상 ID는 분석 대상에서 뺀다
            queue = [q for q in queue if not _is_blocked_video(q, denylist)]
            if not queue:
                print(json.dumps({"status": "EMPTY", "message": "남은 미분석 경기가 없습니다."}, ensure_ascii=False))
                return
            meta = queue[0]
            yt_id = meta["youtube_id"]
            claim_key = meta.get("claim_key") or yt_id
            claimed.add(claim_key)
            _save_claimed(claimed)
        finally:
            try:
                os.remove(lock_path)
            except Exception:
                pass

        start_sec = int(meta.get("start_sec") or 0)
        end_sec = int(meta.get("end_sec") or 0)
        work_suffix = f"g{meta['existing_game_id']}" if meta.get("existing_game_id") else yt_id
        work_dir = os.path.join(TMP_ROOT, f"{worker_name}_{work_suffix}")

        if start_sec > 0 and end_sec > start_sec:
            dur = max(300, end_sec - start_sec)
            interval = max(12, dur // 52)
            sheets = _extract_section_sheets_direct(meta["youtube_url"], work_dir, start_sec, end_sec, interval_sec=interval)
            if len(sheets) < 2:
                mp4 = _download_section_mp4(meta["youtube_url"], work_dir, start_sec, end_sec)
                if not mp4:
                    shutil.rmtree(work_dir, ignore_errors=True)
                    continue
                sheets = _extract_hd_2x2_sheets(mp4, work_dir, interval_sec=interval, base_offset_sec=start_sec)
                try:
                    os.remove(mp4)
                except Exception:
                    pass
        else:
            mp4 = csa._download_mp4(meta["youtube_url"], work_dir)
            if not mp4:
                shutil.rmtree(work_dir, ignore_errors=True)
                continue

            # 챕터 없는 2시간+ 장시간 다경기 영상이면 자동 구간 분할 후 첫 구간 분석
            dur = max(300, int(meta.get("duration") or 1800))
            if start_sec == 0 and dur >= 7200:
                segs = scan_long_video_segments(mp4, dur)
                if len(segs) > 1:
                    meta["detected_segments"] = segs
                    start_sec, end_sec = segs[0]
                    meta["start_sec"] = start_sec
                    meta["end_sec"] = end_sec
                    dur = end_sec - start_sec

            interval = max(10, dur // 56)
            if meta["category"] == "3x3" or dur < 900:
                interval = max(6, dur // 48)
            sheets = _extract_hd_2x2_sheets(mp4, work_dir, interval_sec=interval, base_offset_sec=start_sec)
            try:
                os.remove(mp4)
            except Exception:
                pass

        if len(sheets) < 2:
            shutil.rmtree(work_dir, ignore_errors=True)
            continue

        meta_path = os.path.join(work_dir, "meta.json")
        out = {
            "status": "READY",
            "worker": worker_name,
            "work_dir": work_dir,
            "meta_path": meta_path,
            "meta": meta,
            "sheets": sheets,
        }
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
        print(json.dumps(out, ensure_ascii=False))
        return

    print(json.dumps({"status": "EMPTY", "message": "다운로드 가능한 경기를 찾지 못했습니다."}, ensure_ascii=False))


def cmd_skip(meta_path: str, reason: str = "unreadable"):
    if os.path.exists(meta_path):
        with open(meta_path, encoding="utf-8") as f:
            info = json.load(f)
        shutil.rmtree(info.get("work_dir", ""), ignore_errors=True)
    print(json.dumps({"status": "SKIPPED", "reason": reason}, ensure_ascii=False))


def cmd_commit(meta_path: str, events_path: str, source: str = "HoopStat AI 영상분석", force_official: bool = False):
    # 외부 AI 벤더/모델명 노출 금지: 항상 'HoopStat AI 영상분석'으로 통일 저장
    source = "HoopStat AI 영상분석"
    with open(meta_path, encoding="utf-8") as f:
        info = json.load(f)
    meta = info["meta"]
    work_dir = info["work_dir"]
    start_sec = int(meta.get("start_sec") or 0)
    existing_gid = meta.get("existing_game_id")

    # 가드 1: 배구·족구 등 비농구 영상 / 삭제 처리된 영상 ID는 적재하지 않는다
    if _is_blocked_video(meta, load_video_denylist()):
        shutil.rmtree(work_dir, ignore_errors=True)
        print(json.dumps({"status": "SKIPPED_NON_BASKETBALL", "reason": "배구·족구 등 비농구 영상 또는 차단 목록 영상",
                          "youtube_id": meta.get("youtube_id", "")}, ensure_ascii=False))
        return

    # 가드 2-a: 팀명 앞뒤 공백·연속 공백 정리 (이벤트의 팀 표기는 공백 제거 키로 비교)
    meta["team_a"] = normalize_team_name(meta.get("team_a"))
    meta["team_b"] = normalize_team_name(meta.get("team_b"))
    key_b = team_name_key(meta["team_b"])

    # DB 적재 직전 종별 자동 보정!
    corrected_cat = classify_category(
        meta.get("tournament", ""),
        meta.get("team_a", ""),
        meta.get("team_b", ""),
        title=meta.get("title", ""),
        fallback_cat=meta.get("category", "동호회"),
    )
    meta["category"] = corrected_cat

    with open(events_path, encoding="utf-8") as f:
        ev_data = json.load(f)
    raw_evs = ev_data.get("events", ev_data) if isinstance(ev_data, dict) else ev_data
    if isinstance(ev_data, dict) and ev_data.get("non_basketball"):
        shutil.rmtree(work_dir, ignore_errors=True)
        print(json.dumps({"status": "SKIPPED_NON_BASKETBALL", "reason": "분석 결과 non_basketball 표시"}, ensure_ascii=False))
        return

    merged = []   # (side 'a'|'b', 등번호, 이벤트 종류, 초, 메모)
    seen = set()
    non_bb_events = 0
    for ev in raw_evs:
        if not isinstance(ev, dict):
            continue
        ts = int(ev.get("timestamp_sec") or 0)
        # 합본 중계: 로컬초가 들어온 경우 반드시 start_sec + 로컬초(원본 영상 실제 초)로 보정!
        if start_sec > 0 and ts < start_sec:
            ts = start_sec + ts
        side = "b" if (key_b and team_name_key(ev.get("team")) == key_b) else "a"
        jno = str(ev.get("jersey_no") or "미상").strip()
        et = str(ev.get("event_type") or "").strip()
        if not et:
            continue
        if _NON_BASKETBALL_EVENT_RE.search(et):
            non_bb_events += 1
            continue
        et_norm = {
            "2PT_MAKE": "2점", "2점성공": "2점", "2점 성공": "2점", "2점슛 성공": "2점",
            "3PT_MAKE": "3점", "3점성공": "3점", "3점 성공": "3점", "3점슛 성공": "3점",
            "FT_MAKE": "자유투", "자유투성공": "자유투", "자유투 성공": "자유투",
            "1PT_MAKE": "1점", "1점성공": "1점", "1점 성공": "1점",
            "2PT_MISS": "2점실패", "2점 실패": "2점실패",
            "3PT_MISS": "3점실패", "3점 실패": "3점실패",
            "FT_MISS": "자유투실패", "자유투 실패": "자유투실패",
            "REB": "리바운드", "AST": "어시스트", "STL": "스틸",
            "BLK": "블록", "TOV": "턴오버", "PF": "파울",
        }.get(et, et)
        et = et_norm
        key = (ts // 4, side, jno, et)
        if key in seen:
            continue
        seen.add(key)
        merged.append((side, jno, et, ts, str(ev.get("memo") or "")[:80]))

    # 가드 1-b: 배구 랠리포인트 같은 비농구 이벤트가 섞여 있으면(3건 이상) 경기 전체를 적재하지 않는다
    if non_bb_events >= 3:
        shutil.rmtree(work_dir, ignore_errors=True)
        print(json.dumps({"status": "SKIPPED_NON_BASKETBALL", "reason": "배구·족구 이벤트 감지", "non_basketball_events": non_bb_events}, ensure_ascii=False))
        return

    if len(merged) < 6:
        shutil.rmtree(work_dir, ignore_errors=True)
        print(json.dumps({"status": "SKIPPED_LOW", "events": len(merged)}, ensure_ascii=False))
        return

    pts_map = {"1점": 1, "2점": 2, "3점": 3, "자유투": 1}
    score_a = sum(pts_map.get(et, 0) for sd, _, et, _, _ in merged if sd == "a")
    score_b = sum(pts_map.get(et, 0) for sd, _, et, _, _ in merged if sd == "b")
    team_fixes = []
    official_override = {}
    early = None   # 조기 종료 시 출력할 결과(연결은 finally 에서 반납)

    conn = db.get_connection()
    try:
        cur = conn.cursor()

        def _insert_events(gid: int, names: dict, hcat: str):
            for sd, jno, et, ts, memo in merged:
                tm = names[sd]
                cur.execute(
                    "INSERT OR IGNORE INTO players (team_name, home_category, jersey_no, real_name, is_name_public) VALUES (?, ?, ?, '', 1)",
                    (tm, hcat, jno),
                )
                pid = cur.execute("SELECT id FROM players WHERE team_name=? AND home_category=? AND jersey_no=?", (tm, hcat, jno)).fetchone()[0]
                cur.execute(
                    "INSERT INTO events (game_id, player_id, event_type, points, timestamp_sec, memo, source) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (gid, pid, et, pts_map.get(et, 0), ts, memo, source),
                )

        if existing_gid:
            gid = int(existing_gid)
            grow = cur.execute("SELECT team_a, team_b FROM games WHERE id=?", (gid,)).fetchone()
            if not grow:
                early = {"status": "MISSING_GAME", "game_id": gid, "reason": "games 행이 없어 적재하지 않았습니다(삭제된 경기)."}
            else:
                # 가드 2-b: 공식기록 이벤트가 이미 있는 경기에는 AI 영상분석 이벤트를 넣지 않는다(득점·박스스코어 이중 집계 방지)
                official = find_official_event_sources(conn, gid)
                if official and not force_official:
                    early = {
                        "status": "BLOCKED_OFFICIAL", "game_id": gid, "official_sources": official, "events": len(merged),
                        "reason": "공식기록 이벤트가 이미 있는 경기입니다. AI 영상분석 이벤트를 추가하면 득점이 이중 집계되어 적재를 차단했습니다. (--force-official 로만 우회)",
                    }
                else:
                    official_override = official
                    # 기존 games 행의 팀명이 정본이다(공백만 다른 표기는 정본에 맞춘다. A/B가 뒤바뀌어 들어와도 이름으로 맞춘다)
                    db_a, db_b = str(grow[0] or ""), str(grow[1] or "")
                    names = {"a": db_a, "b": db_b}
                    if team_name_key(meta["team_a"]) == team_name_key(db_b) and team_name_key(meta["team_b"]) == team_name_key(db_a):
                        names = {"a": db_b, "b": db_a}
                    for sd in ("a", "b"):
                        if names[sd] != meta[f"team_{sd}"]:
                            team_fixes.append({"from": meta[f"team_{sd}"], "to": names[sd], "reason": "existing_game"})
                    meta["team_a"], meta["team_b"] = names["a"], names["b"]
                    # 기존 합본 중계 games 행이 있으면 중복 생성 없이 이벤트 추가 + analysis_status='완료' 업데이트
                    _insert_events(gid, names, meta["category"] or "")
                    sc_db_a, sc_db_b = (score_a, score_b) if names["a"] == db_a else (score_b, score_a)
                    cur.execute(
                        """UPDATE games
                           SET analysis_status='완료',
                               score_a_official = CASE WHEN COALESCE(score_a_official, 0) = 0 THEN ? ELSE score_a_official END,
                               score_b_official = CASE WHEN COALESCE(score_b_official, 0) = 0 THEN ? ELSE score_b_official END
                           WHERE id=?""",
                        (sc_db_a, sc_db_b, gid),
                    )
        else:
            if cur.execute("SELECT id FROM games WHERE youtube_id=?", (meta["youtube_id"],)).fetchone():
                early = {"status": "DUPLICATE"}
            else:
                # 가드 2-a: 같은 종별에 공백만 다른 기존 팀명이 있으면 기존 표준 표기로 자동 매칭
                names = {}
                for sd in ("a", "b"):
                    canon, why = resolve_canonical_team(conn, meta[f"team_{sd}"], meta["category"])
                    names[sd] = canon or meta[f"team_{sd}"]
                    if why in ("matched", "ambiguous"):
                        team_fixes.append({"from": meta[f"team_{sd}"], "to": names[sd], "reason": why})
                if team_name_key(names["a"]) == team_name_key(names["b"]):
                    early = {"status": "SKIPPED_SAME_TEAM", "reason": "양 팀 이름이 같아 적재하지 않았습니다.", "team": names["a"]}
                else:
                    meta["team_a"], meta["team_b"] = names["a"], names["b"]
                    for tname in (meta["team_a"], meta["team_b"]):
                        cur.execute(
                            "INSERT OR IGNORE INTO teams (team_name, category, region_sido, region_sigungu) VALUES (?, ?, '전국', '미지정')",
                            (tname, meta["category"]),
                        )
                    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    cur.execute(
                        """INSERT INTO games (tournament, game_date, category, team_a, team_b, youtube_url, youtube_id,
                           created_at, host_region, score_a_official, score_b_official, analysis_status, video_start_sec)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, '전국', ?, ?, '완료', ?)""",
                        (meta["tournament"], meta["game_date"], meta["category"], meta["team_a"], meta["team_b"],
                         meta["youtube_url"], meta["youtube_id"], now, score_a, score_b, start_sec),
                    )
                    gid = cur.lastrowid
                    _insert_events(gid, names, meta["category"] or "")

        if early is None:
            conn.commit()
    finally:
        conn.close()   # 예외·조기 종료 시에도 반드시 반납(미커밋 쓰기는 rollback 된다)

    shutil.rmtree(work_dir, ignore_errors=True)
    if early is not None:
        if early.get("status") == "BLOCKED_OFFICIAL":
            print(f"[경고] game_id={early['game_id']} 공식기록 경기 → AI 이벤트 {early['events']}건 적재 차단: {early['official_sources']}", file=sys.stderr)
        print(json.dumps(early, ensure_ascii=False))
        return
    if official_override:
        print(f"[경고] --force-official: game_id={gid} 공식기록({official_override}) 위에 AI 이벤트 {len(merged)}건을 추가했습니다.", file=sys.stderr)
    for fx in team_fixes:
        print(f"[팀명 정규화] '{fx['from']}' → '{fx['to']}' ({fx['reason']})", file=sys.stderr)
    # 분석 커밋 직후 실서비스 Cloud Run 캐시 자동 무효화 (라이브 즉시 반영)
    try:
        import urllib.request as _ureq
        _req = _ureq.Request(
            "https://hoopstat.web.app/api/admin/schedules/sync",
            data=json.dumps({"pin": os.environ.get("HOOPSTAT_ADMIN_PIN", "2026")}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-HS-Client": "web-v4"},
            method="POST",
        )
        _ureq.urlopen(_req, timeout=8).read()
    except Exception:
        pass
    out = {
        "status": "COMMITTED",
        "game_id": gid,
        "chapter_mode": bool(existing_gid),
        "start_sec": start_sec,
        "match": f"{meta['team_a']} vs {meta['team_b']}",
        "category": meta["category"],
        "score": f"{score_a}:{score_b}",
        "events": len(merged),
    }
    if team_fixes:
        out["team_name_fixes"] = team_fixes
    if official_override:
        out["forced_over_official"] = official_override
    if non_bb_events:
        out["dropped_non_basketball_events"] = non_bb_events
    print(json.dumps(out, ensure_ascii=False))


def cmd_zoom_pass2(meta_path: str, events_path: str):
    """1차 분석에서 '미상'으로 남은 이벤트의 시트 타일만 중앙 크롭·2배 확대·선명화해 4x4 격자 이미지 1장(zoom_pass2.jpg)으로 만든다."""
    from PIL import Image, ImageDraw, ImageFilter

    try:
        with open(meta_path, "r", encoding="utf-8") as f:
            meta = json.load(f)
        with open(events_path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except Exception as e:
        print(json.dumps({"status": "ERROR", "reason": str(e)}, ensure_ascii=False))
        return

    events = raw.get("events", raw) if isinstance(raw, dict) else raw
    sheets = meta.get("sheets") or []
    if not isinstance(events, list) or not sheets:
        print(json.dumps({"status": "NONE", "count": 0}, ensure_ascii=False))
        return

    # '미상' 이벤트 추출 (득점/슛 이벤트 우선, 최대 16건)
    unknown_idxs = []
    for idx, ev in enumerate(events):
        if not isinstance(ev, dict):
            continue
        jno = str(ev.get("jersey_no") or "").strip()
        if not jno or jno in ("미상", "?", "unknown", "None", "null"):
            ev_t = str(ev.get("event_type") or "")
            prio = 0 if any(k in ev_t for k in ("2점", "3점", "1점", "자유투")) else 1
            unknown_idxs.append((prio, idx, ev))
    unknown_idxs.sort(key=lambda x: (x[0], x[1]))
    targets = unknown_idxs[:16]
    if len(targets) < 1:
        print(json.dumps({"status": "NONE", "count": 0}, ensure_ascii=False))
        return

    # 각 이벤트 timestamp_sec에 가장 가까운 시트와 2x2 타일 인덱스 찾기
    crops = []
    items_meta = []
    img_cache = {}
    for slot_i, (_, ev_idx, ev) in enumerate(targets):
        ts = int(ev.get("timestamp_sec") or 0)
        best_s = None
        best_dist = 10**9
        for s in sheets:
            sp = s.get("path") or ""
            if not sp or not os.path.exists(sp):
                continue
            s0, s1 = int(s.get("start_sec") or 0), int(s.get("end_sec") or 0)
            if s0 <= ts <= s1:
                best_s = s
                best_dist = 0
                break
            d = min(abs(ts - s0), abs(ts - s1))
            if d < best_dist:
                best_dist = d
                best_s = s
        if not best_s:
            continue
        sp = best_s["path"]
        if sp not in img_cache:
            try:
                img_cache[sp] = Image.open(sp).convert("RGB")
            except Exception:
                continue
        im = img_cache[sp]
        w, h = im.size
        # 2x2 시트 기준 4칸 중 timestamp 비율로 타일 선택
        s0, s1 = int(best_s.get("start_sec") or 0), int(best_s.get("end_sec") or 0)
        span = max(1, s1 - s0)
        tile_i = min(3, max(0, round((ts - s0) / span * 3)))
        r_i, c_i = divmod(tile_i, 2)
        tw, th = w // 2, h // 2
        tile = im.crop((c_i * tw, r_i * th, (c_i + 1) * tw, (r_i + 1) * th))
        # 상단 라벨/관중석 제외하고 코트 중앙 선수 영역 크롭 + 확대 + 샤프닝
        cw, ch = tile.size
        zoomed = tile.crop((int(cw * 0.08), int(ch * 0.12), int(cw * 0.92), int(ch * 0.92)))
        zoomed = zoomed.resize((480, 270), Image.Resampling.LANCZOS).filter(ImageFilter.SHARPEN)
        draw = ImageDraw.Draw(zoomed)
        mm, ss = divmod(max(0, ts), 60)
        lbl = f"#{slot_i} | {mm:02d}:{ss:02d} | {str(ev.get('team',''))[:10]} | {str(ev.get('event_type',''))[:6]}"
        draw.rectangle([4, 4, 340, 26], fill=(0, 0, 0))
        draw.text((8, 8), lbl, fill=(255, 235, 59))
        crops.append((slot_i, zoomed))
        items_meta.append({
            "slot": slot_i,
            "event_idx": ev_idx,
            "timestamp_sec": ts,
            "team": ev.get("team", ""),
            "event_type": ev.get("event_type", ""),
            "memo": ev.get("memo", ""),
        })

    if not crops:
        print(json.dumps({"status": "NONE", "count": 0}, ensure_ascii=False))
        return

    cols = 4
    rows_n = (len(crops) + cols - 1) // cols
    canvas = Image.new("RGB", (cols * 480, rows_n * 270), (15, 15, 15))
    for i, (_, cim) in enumerate(crops):
        r_i, c_i = divmod(i, cols)
        canvas.paste(cim, (c_i * 480, r_i * 270))

    zpath = os.path.join(os.path.dirname(meta_path), "zoom_pass2.jpg")
    canvas.save(zpath, quality=85, optimize=True)
    print(json.dumps({"status": "OK", "zoom_path": zpath, "count": len(items_meta), "items": items_meta}, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p1 = sub.add_parser("claim")
    p1.add_argument("--worker", required=True)
    p1.add_argument("--mode", choices=["db_newest", "mixed", "single", "chapter"], default="db_newest")
    p2 = sub.add_parser("commit")
    p2.add_argument("--meta", required=True)
    p2.add_argument("--events", required=True)
    p2.add_argument("--source", default="HoopStat AI 영상분석")
    p2.add_argument("--force-official", action="store_true", help="공식기록 이벤트가 있는 경기에도 AI 이벤트를 강제로 추가(이중 집계 위험, 기본 차단)")
    p3 = sub.add_parser("skip")
    p3.add_argument("--meta", required=True)
    p3.add_argument("--reason", default="unreadable")
    p4 = sub.add_parser("zoom_pass2")
    p4.add_argument("--meta", required=True)
    p4.add_argument("--events", required=True)
    args = ap.parse_args()
    if args.cmd == "claim":
        cmd_claim(args.worker, args.mode)
    elif args.cmd == "commit":
        cmd_commit(args.meta, args.events, args.source, force_official=args.force_official)
    elif args.cmd == "skip":
        cmd_skip(args.meta, args.reason)
    elif args.cmd == "zoom_pass2":
        cmd_zoom_pass2(args.meta, args.events)


if __name__ == "__main__":
    main()
