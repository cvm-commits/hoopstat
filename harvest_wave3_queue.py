# -*- coding: utf-8 -*-
"""
Wave #3 신규 미분석 풀게임 유튜브 영상 대규모 발굴기 (Cloud SQL PostgreSQL 기준 중복 제거)
- 5개 워커가 끊김 없이 분석을 이어갈 수 있도록 전국 시도별·연맹별·연도별 미분석 농구 풀영상을 보충한다.
"""
import concurrent.futures
import json
import os
import subprocess
import psycopg2

REPO = os.path.dirname(os.path.abspath(__file__))
QUEUE_PATH = os.path.join(REPO, "campaign_video_queue.json")

WAVE3_QUERIES = [
    ("초등부", "ytsearch80:한국초등농구연맹 풀영상"),
    ("초등부", "ytsearch80:2026 초등 농구 경기 풀영상"),
    ("초등부", "ytsearch80:2023 초등 농구 경기 풀영상"),
    ("중등부", "ytsearch80:한국중고농구연맹 남중부 풀영상"),
    ("중등부", "ytsearch80:한국중고농구연맹 여중부 풀영상"),
    ("중등부", "ytsearch80:2026 중등부 농구 풀영상"),
    ("고등부", "ytsearch80:한국중고농구연맹 남고부 풀영상"),
    ("고등부", "ytsearch80:한국중고농구연맹 여고부 풀영상"),
    ("고등부", "ytsearch80:2026 고등부 농구 풀영상"),
    ("고등부", "ytsearch80:경기도농구협회 농구경기 풀영상"),
    ("대학부", "ytsearch80:한국대학농구연맹 U리그 풀영상"),
    ("대학부", "ytsearch80:2026 대학농구 U리그 풀영상"),
    ("대학부", "ytsearch80:MBC배 전국대학농구 풀영상"),
    ("유소년 U10", "ytsearch80:KBL 유소년 농구대회 U10 경기"),
    ("유소년 U11", "ytsearch80:KBL 유소년 농구대회 U11 경기"),
    ("유소년 U12", "ytsearch80:KBL 유소년 농구대회 U12 경기"),
    ("유소년 U15", "ytsearch80:KBL 유소년 농구대회 U15 경기"),
    ("유소년 U12", "ytsearch80:농구연구소 B-LAB 풀영상"),
    ("유소년 U11", "ytsearch80:2025 전국 유소년 농구대회 풀영상"),
    ("유소년 U12", "ytsearch80:2026 전국 유소년 농구대회 풀영상"),
    ("동호회", "ytsearch80:2026 동호회 농구대회 풀영상"),
    ("동호회", "ytsearch80:서울 동호회 농구대회 풀영상"),
    ("동호회", "ytsearch80:경기 동호회 농구대회 풀영상"),
    ("동호회", "ytsearch80:부산 동호회 농구대회 풀영상"),
    ("동호회", "ytsearch80:인천 동호회 농구대회 풀영상"),
    ("3x3", "ytsearch80:KXO 3x3 농구 풀영상"),
    ("3x3", "ytsearch80:2026 3x3 농구 대회 경기"),
    ("3x3", "ytsearch80:코리아투어 3x3 농구 경기"),
]

EXCLUDE = (
    "하이라이트", "highlight", "쇼츠", "shorts", "vlog", "브이로그",
    "인터뷰", "훈련", "드리블", "NBA", "KBL 정규", "프로농구", "모음",
    "리뷰", "배구", "족구", "발리볼", "volleyball", "축구", "soccer", "풋살", "futsal",
    "피구", "킨볼", "졸업식", "드래프트",
)


def _search_one(cat: str, q: str) -> list[dict]:
    try:
        r = subprocess.run(
            ["yt-dlp", "--flat-playlist", "--dump-json", "--no-warnings", "--sleep-requests", "0.8", q],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=85,
        )
    except Exception:
        return []
    out = []
    for line in (r.stdout or "").splitlines():
        if not line.startswith("{"):
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        vid = d.get("id") or ""
        title = (d.get("title") or "").strip()
        dur = int(d.get("duration") or 0)
        if len(vid) != 11 or not title:
            continue
        tl = title.lower()
        if any(w.lower() in tl for w in EXCLUDE):
            continue
        is_3x3 = cat == "3x3" or "3x3" in tl or "3대3" in tl
        if is_3x3:
            if not (360 <= dur <= 2400):
                continue
        else:
            if not (900 <= dur <= 5400):
                continue
        out.append({
            "youtube_id": vid,
            "youtube_url": f"https://www.youtube.com/watch?v={vid}",
            "title": title,
            "duration": dur,
            "channel": (d.get("channel") or d.get("uploader") or "").strip(),
            "upload_date": (d.get("upload_date") or "").strip(),
            "default_cat": "3x3" if is_3x3 else cat,
        })
    return out


def main():
    dsn = os.environ.get(
        "DATABASE_URL",
        "postgresql://postgres:HoopStat2026!PgSql@8.230.7.212:5432/postgres?sslmode=require",
    ).strip()
    pg = psycopg2.connect(dsn)
    cur = pg.cursor()
    cur.execute("SELECT youtube_id FROM games WHERE COALESCE(youtube_id,'') != ''")
    existing = {r[0] for r in cur.fetchall()}
    pg.close()

    seen = set(existing)
    if os.path.exists(QUEUE_PATH):
        with open(QUEUE_PATH, encoding="utf-8") as f:
            prev = [x for x in json.load(f) if x.get("youtube_id") not in existing]
    else:
        prev = []
    for x in prev:
        seen.add(x["youtube_id"])

    added = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(_search_one, c, q) for c, q in WAVE3_QUERIES]
        for fut in concurrent.futures.as_completed(futs):
            for it in fut.result() or []:
                if it["youtube_id"] not in seen:
                    seen.add(it["youtube_id"])
                    added.append(it)

    merged = prev + added
    with open(QUEUE_PATH, "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)
    print(f"=== Wave #3 신규 발굴: +{len(added)}개 | 전체 미분석 큐: {len(merged)}개 (기존 DB 영상 {len(existing)}개 제외) ===", flush=True)


if __name__ == "__main__":
    main()
