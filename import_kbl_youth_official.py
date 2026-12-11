# -*- coding: utf-8 -*-
"""
HoopStat 3개 AI 합의 2번 작업: KBL 유스(youth-api.kbl.or.kr) 공식 프로필 수집 & 3개 AI 안전 매칭기
- 대상: 2024~2026 KBL 유스 클럽대회(양구, seasonKind=1) + KBL 드림컵(제천, seasonKind=5) 전 10개 구단
- 수집: 공식 고유 ID(playerNo), 실명, 출생연도(14세 미만 보호를 위해 연도만 저장), 신장/체중, 포지션, 출신학교, 대회별 등번호·U부
- 3개 AI 안전 매칭: 모구단(10개 구단 지점 매핑) + 실명 + 연령대 단독 1명 일치 시만 자동 연결 (동명이인 자동 차단!)
"""
import concurrent.futures
import json
import os
import re
import sqlite3
import time
import urllib.request
from collections import defaultdict
from datetime import datetime
import psycopg2

REPO = r"C:\Users\seoji\.gemini\antigravity\scratch\hoopstat"
SQLITE_PATH = os.path.join(REPO, "hoopstat.db")
CACHE_PATH = os.path.join(REPO, "kbl_youth_profiles_cache.json")
REVIEW_PATH = os.path.join(REPO, "kbl_match_review.json")

API_BASE = "https://youth-api.kbl.or.kr/web/youth"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
    "Origin": "https://youth.kbl.or.kr",
    "Referer": "https://youth.kbl.or.kr/",
    "Channel": "WEB",
    "TeamCode": "YH",
    "lang": "ko",
    "X-Requested-With": "XMLHttpRequest",
}

FRANCHISE_MAP = {
    "16": ("DB", ["db", "프로미", "원주db"]),
    "35": ("삼성", ["삼성", "썬더스", "리틀썬더스"]),
    "55": ("SK", ["sk", "나이츠"]),
    "50": ("LG", ["lg", "세이커스"]),
    "66": ("소노", ["소노", "스카이거너스", "캐롯", "데이원"]),
    "64": ("한국가스공사", ["가스공사", "페가수스"]),
    "60": ("KCC", ["kcc", "이지스"]),
    "70": ("정관장", ["정관장", "kgc", "레드부스터스"]),
    "06": ("KT", ["kt", "소닉붐"]),
    "10": ("현대모비스", ["모비스", "피버스"]),
}

POS_MAP = {"1": "가드", "2": "포워드", "3": "센터", "G": "가드", "F": "포워드", "C": "센터"}


def _get_json(path: str):
    req = urllib.request.Request(API_BASE + path, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))


def _detect_franchise(team_name: str) -> str:
    tl = re.sub(r"\s+", "", (team_name or "").lower())
    for code, (fname, kws) in FRANCHISE_MAP.items():
        if any(k in tl for k in kws):
            return fname
    return ""


def _parse_u_num(text: str) -> int | None:
    m = re.search(r"U[- ]?(8|9|10|11|12|13|14|15|18)", text or "", re.I)
    return int(m.group(1)) if m else None


def harvest_kbl_youth() -> list[dict]:
    """2024~2026 클럽대회(양구) + 드림컵(제천) 전 구단 로스터 및 개인 프로필 수집."""
    roster_records = defaultdict(list)  # playerNo -> list of tournament appearances
    player_meta_seed = {}

    for skind, kind_label in [(1, "KBL 유스컵(클럽대회)"), (5, "KBL 드림컵"), (2, "KBL 유스 Y리그")]:
        try:
            seasons = _get_json(f"/seasons?seasonKind={skind}")
        except Exception as e:
            print(f"  [WARN] seasons({skind}) 실패: {e}", flush=True)
            continue
        # 2024~2026 시즌만 대상
        recent = [s for s in seasons if int(str(s.get("year") or "0")[:4] or 0) >= 2024][:6]
        for s in recent:
            scode = s["seasonCode"]
            stitle = (s.get("shortTitle") or s.get("title") or kind_label).strip()
            syear = int(str(s.get("year") or "2026")[:4])
            try:
                teams = _get_json(f"/matches/teams?seasonKind={skind}&seasonCode={scode}")
            except Exception:
                continue
            for tm in teams:
                ccode = str(tm.get("code") or "")
                if not ccode:
                    continue
                fname = FRANCHISE_MAP.get(ccode, (tm.get("sname") or tm.get("name") or "", []))[0]
                try:
                    groups = _get_json(f"/matches/teams/players?seasonKind={skind}&seasonCode={scode}&clubCode={ccode}")
                except Exception:
                    continue
                for grp in groups:
                    u_label = (grp.get("titleLong") or "").strip()
                    team_title = (grp.get("title") or tm.get("name") or "").strip()
                    for pl in grp.get("playerList") or []:
                        pno = int(pl.get("playerNo") or 0)
                        if not pno:
                            continue
                        roster_records[pno].append({
                            "season_year": syear,
                            "tournament": stitle,
                            "u_label": u_label,
                            "team_title": team_title,
                            "franchise": fname,
                            "jersey_no": str(pl.get("num") if pl.get("num") is not None else ""),
                        })
                        if pno not in player_meta_seed:
                            player_meta_seed[pno] = {
                                "playerNo": pno,
                                "name": (pl.get("name") or "").strip(),
                                "franchise_code": ccode,
                                "franchise_name": fname,
                                "position": POS_MAP.get(str(pl.get("position") or ""), ""),
                            }
            print(f"  수집: {stitle} ({len(teams)}팀) -> 누적 고유 선수 {len(player_meta_seed):,d}명", flush=True)

    # 기존 캐시에 있는 프로필은 재사용해 속도 단축
    cached_bios = {}
    if os.path.exists(CACHE_PATH):
        with open(CACHE_PATH, encoding="utf-8") as f:
            for item in json.load(f):
                cached_bios[int(item["kbl_player_no"])] = item

    to_fetch = [pno for pno in player_meta_seed if pno not in cached_bios]
    print(f"  신규 공식 프로필(/players/ID) 조회: {len(to_fetch):,d}명 (병렬 12워커)", flush=True)

    def _fetch_bio(pno: int):
        try:
            bio = _get_json(f"/players/{pno}")
            bstr = str(bio.get("birth") or "")
            byear = int(bstr[:4]) if len(bstr) >= 4 and bstr[:4].isdigit() else None
            h_raw = str(bio.get("height") or "").strip()
            w_raw = str(bio.get("weight") or "").strip()
            return pno, {
                "birth_year": byear,
                "height_cm": int(float(h_raw)) if h_raw.replace(".", "", 1).isdigit() and float(h_raw) > 80 else None,
                "weight_kg": int(float(w_raw)) if w_raw.replace(".", "", 1).isdigit() and float(w_raw) > 15 else None,
                "position_name": POS_MAP.get(str(bio.get("position") or ""), ""),
                "school": (bio.get("school") or "").strip(),
                "club_name": (bio.get("clubName") or "").strip(),
            }
        except Exception:
            return pno, {}

    fetched_map = {}
    if to_fetch:
        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex:
            for pno, info in ex.map(_fetch_bio, to_fetch):
                fetched_map[pno] = info

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    profiles = []
    for pno, seed in player_meta_seed.items():
        bio = fetched_map.get(pno) or cached_bios.get(pno) or {}
        apps = roster_records[pno]
        # 최신 대회 기준 대표팀 라벨 정리
        apps_sorted = sorted(apps, key=lambda x: (-x["season_year"], x["tournament"]))
        profiles.append({
            "kbl_player_no": pno,
            "real_name": seed["name"],
            "birth_year": bio.get("birth_year"),
            "height_cm": bio.get("height_cm"),
            "weight_kg": bio.get("weight_kg"),
            "position_name": bio.get("position_name") or seed["position"],
            "school": bio.get("school") or "",
            "franchise_code": seed["franchise_code"],
            "franchise_name": seed["franchise_name"],
            "club_name": bio.get("club_name") or (apps_sorted[0]["team_title"] if apps_sorted else ""),
            "latest_season": apps_sorted[0]["season_year"] if apps_sorted else 2026,
            "latest_u": apps_sorted[0]["u_label"] if apps_sorted else "",
            "latest_jersey": apps_sorted[0]["jersey_no"] if apps_sorted else "",
            "appearances": apps_sorted,
            "updated_at": now_str,
        })

    with open(CACHE_PATH, "w", encoding="utf-8") as f:
        json.dump(profiles, f, ensure_ascii=False, indent=2)
    return profiles


def apply_safe_matching(profiles: list[dict]):
    """3개 AI 합의 안전 매칭 규칙으로 SQLite + Cloud SQL PostgreSQL에 프로필·소속 라벨을 반영한다."""
    # (franchise, real_name) 인덱스 구축
    by_fn = defaultdict(list)
    for pr in profiles:
        if pr["franchise_name"] and pr["real_name"]:
            by_fn[(pr["franchise_name"], pr["real_name"])].append(pr)

    sq = sqlite3.connect(SQLITE_PATH)
    sq.row_factory = sqlite3.Row
    sq.execute(
        """
        CREATE TABLE IF NOT EXISTS kbl_youth_profiles (
            kbl_player_no INTEGER PRIMARY KEY,
            real_name TEXT NOT NULL,
            birth_year INTEGER,
            height_cm INTEGER,
            weight_kg INTEGER,
            position_name TEXT DEFAULT '',
            school TEXT DEFAULT '',
            franchise_code TEXT DEFAULT '',
            franchise_name TEXT DEFAULT '',
            club_name TEXT DEFAULT '',
            latest_season INTEGER DEFAULT 2026,
            latest_u TEXT DEFAULT '',
            latest_jersey TEXT DEFAULT '',
            appearances_json TEXT DEFAULT '[]',
            updated_at TEXT
        )
        """
    )
    # players에 공식 프로필 보조 컬럼 확보
    pcols = {r[1] for r in sq.execute("PRAGMA table_info(players)").fetchall()}
    for col, ddl in [
        ("kbl_player_no", "INTEGER DEFAULT NULL"),
        ("height_cm", "INTEGER DEFAULT NULL"),
        ("position_name", "TEXT DEFAULT ''"),
        ("profile_source", "TEXT DEFAULT ''"),
    ]:
        if col not in pcols:
            sq.execute(f"ALTER TABLE players ADD COLUMN {col} {ddl}")

    sq.executemany(
        """INSERT OR REPLACE INTO kbl_youth_profiles
           (kbl_player_no, real_name, birth_year, height_cm, weight_kg, position_name, school,
            franchise_code, franchise_name, club_name, latest_season, latest_u, latest_jersey, appearances_json, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        [
            (
                p["kbl_player_no"], p["real_name"], p["birth_year"], p["height_cm"], p["weight_kg"],
                p["position_name"], p["school"], p["franchise_code"], p["franchise_name"], p["club_name"],
                p["latest_season"], p["latest_u"], p["latest_jersey"],
                json.dumps(p["appearances"], ensure_ascii=False), p["updated_at"],
            )
            for p in profiles
        ],
    )

    # 기존 HoopStat 선수 조회
    hp_rows = sq.execute(
        "SELECT id, team_name, jersey_no, real_name, birth_year, home_category FROM players WHERE COALESCE(real_name,'') != ''"
    ).fetchall()

    # HoopStat 내부 동명이인 카운트: (franchise, real_name)별 그룹
    hp_groups = defaultdict(list)
    for r in hp_rows:
        fr = _detect_franchise(r["team_name"])
        rn = (r["real_name"] or "").strip()
        if fr and rn:
            hp_groups[(fr, rn)].append(dict(r))

    matched_updates = []   # (birth_year, age_conf, kbl_no, height_cm, pos, source, pid)
    aff_inserts = []       # (pid, team_label, cat, status, is_primary, now)
    review_items = []
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    for (fr, rn), hlist in hp_groups.items():
        klist = by_fn.get((fr, rn)) or []
        if not klist:
            continue
        # [3개 AI 핵심 안전장치] 같은 모구단 + 같은 실명 후보가 양쪽 모두 단독 1명일 때만 자동 매칭!
        if len(klist) == 1 and len(hlist) == 1:
            hp = hlist[0]
            kp = klist[0]
            # 출생연도 충돌 검사
            if hp.get("birth_year") and kp.get("birth_year") and int(hp["birth_year"]) != int(kp["birth_year"]):
                review_items.append({"reason": "출생연도 충돌", "franchise": fr, "name": rn, "hp": hp, "kp_no": kp["kbl_player_no"]})
                continue
            # U부 연령대 충돌 검사 (±2년 초과 시 보류)
            hp_u = _parse_u_num(hp.get("home_category") or hp.get("team_name") or "")
            kp_u = _parse_u_num(kp.get("latest_u") or "")
            if hp_u and kp_u and abs(hp_u - kp_u) > 2:
                review_items.append({"reason": "연령대(U부) 큰 차이", "franchise": fr, "name": rn, "hp_u": hp_u, "kp_u": kp_u})
                continue

            byear = hp.get("birth_year") or kp.get("birth_year")
            src = f"{kp['latest_season']} KBL 유스 공식 프로필"
            matched_updates.append((byear, "KBL유스공식", kp["kbl_player_no"], kp["height_cm"], kp["position_name"], src, hp["id"]))
            # KBL 유스컵 대표 소속 라벨 추가 (등번호 별도 표기!)
            jno_tag = f" #{kp['latest_jersey']}" if kp.get("latest_jersey") else ""
            rep_team = f"🏅 {fr} {kp['latest_u']} KBL 유스컵 대표{jno_tag}".strip()
            cat_str = f"유소년 {kp['latest_u']}" if kp.get("latest_u") else (hp.get("home_category") or "유소년")
            aff_inserts.append((hp["id"], rep_team, cat_str, "active", 0, now_str))
        else:
            # 동명이인 또는 복수 지점 후보 -> 자동 병합 금지! 검토 큐로 분리
            review_items.append({
                "reason": f"동명이인/복수후보 (HoopStat {len(hlist)}명 vs KBL유스 {len(klist)}명)",
                "franchise": fr,
                "name": rn,
                "hp_ids": [h["id"] for h in hlist],
                "kp_nos": [k["kbl_player_no"] for k in klist],
            })

    if matched_updates:
        sq.executemany(
            """UPDATE players
               SET birth_year = COALESCE(?, birth_year),
                   age_confidence = ?,
                   kbl_player_no = ?,
                   height_cm = COALESCE(?, height_cm),
                   position_name = CASE WHEN ? != '' THEN ? ELSE position_name END,
                   profile_source = ?
               WHERE id = ?""",
            [(b, ac, kno, h, pos, pos, src, pid) for b, ac, kno, h, pos, src, pid in matched_updates],
        )
    if aff_inserts:
        sq.executemany(
            """INSERT OR IGNORE INTO player_affiliations (player_id, team_name, category, status, is_primary, updated_at)
               VALUES (?,?,?,?,?,?)""",
            aff_inserts,
        )
    sq.commit()
    sq.close()

    with open(REVIEW_PATH, "w", encoding="utf-8") as f:
        json.dump(review_items, f, ensure_ascii=False, indent=2)

    # Cloud SQL PostgreSQL 동시 반영
    dsn = os.environ.get("DATABASE_URL", "").strip()
    if dsn:
        pg = psycopg2.connect(dsn)
        cur = pg.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS kbl_youth_profiles (
                kbl_player_no INTEGER PRIMARY KEY,
                real_name TEXT NOT NULL,
                birth_year INTEGER,
                height_cm INTEGER,
                weight_kg INTEGER,
                position_name TEXT DEFAULT '',
                school TEXT DEFAULT '',
                franchise_code TEXT DEFAULT '',
                franchise_name TEXT DEFAULT '',
                club_name TEXT DEFAULT '',
                latest_season INTEGER DEFAULT 2026,
                latest_u TEXT DEFAULT '',
                latest_jersey TEXT DEFAULT '',
                appearances_json TEXT DEFAULT '[]',
                updated_at TEXT
            )
            """
        )
        cur.execute("ALTER TABLE players ADD COLUMN IF NOT EXISTS kbl_player_no INTEGER DEFAULT NULL")
        cur.execute("ALTER TABLE players ADD COLUMN IF NOT EXISTS height_cm INTEGER DEFAULT NULL")
        cur.execute("ALTER TABLE players ADD COLUMN IF NOT EXISTS position_name TEXT DEFAULT ''")
        cur.execute("ALTER TABLE players ADD COLUMN IF NOT EXISTS profile_source TEXT DEFAULT ''")
        cur.executemany(
            """INSERT INTO kbl_youth_profiles
               (kbl_player_no, real_name, birth_year, height_cm, weight_kg, position_name, school,
                franchise_code, franchise_name, club_name, latest_season, latest_u, latest_jersey, appearances_json, updated_at)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (kbl_player_no) DO UPDATE SET
                 birth_year=EXCLUDED.birth_year, height_cm=EXCLUDED.height_cm, weight_kg=EXCLUDED.weight_kg,
                 position_name=EXCLUDED.position_name, latest_season=EXCLUDED.latest_season,
                 latest_u=EXCLUDED.latest_u, latest_jersey=EXCLUDED.latest_jersey,
                 appearances_json=EXCLUDED.appearances_json, updated_at=EXCLUDED.updated_at""",
            [
                (
                    p["kbl_player_no"], p["real_name"], p["birth_year"], p["height_cm"], p["weight_kg"],
                    p["position_name"], p["school"], p["franchise_code"], p["franchise_name"], p["club_name"],
                    p["latest_season"], p["latest_u"], p["latest_jersey"],
                    json.dumps(p["appearances"], ensure_ascii=False), p["updated_at"],
                )
                for p in profiles
            ],
        )
        if matched_updates:
            cur.executemany(
                """UPDATE players
                   SET birth_year = COALESCE(%s, birth_year),
                       age_confidence = %s,
                       kbl_player_no = %s,
                       height_cm = COALESCE(%s, height_cm),
                       position_name = CASE WHEN %s != '' THEN %s ELSE position_name END,
                       profile_source = %s
                   WHERE id = %s""",
                [(b, ac, kno, h, pos, pos, src, pid) for b, ac, kno, h, pos, src, pid in matched_updates],
            )
        if aff_inserts:
            cur.executemany(
                """INSERT INTO player_affiliations (player_id, team_name, category, status, is_primary, updated_at)
                   VALUES (%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (player_id, team_name) DO NOTHING""",
                aff_inserts,
            )
        pg.commit()
        pg.close()
        print("  ✅ Cloud SQL PostgreSQL 실시간 반영 완료!", flush=True)

    print(f"\n=== KBL 유스 공식 프로필 수집·매칭 완료 ===", flush=True)
    print(f"  수집된 공식 프로필: {len(profiles):,d}명", flush=True)
    print(f"  3개 AI 안전 자동 매칭(단독 일치): {len(matched_updates):,d}명 (🏅 KBL 유스컵 대표 라벨 + 신장/포지션/출생연도 연동)", flush=True)
    print(f"  동명이인/복수후보 자동 차단(검토 큐 분리): {len(review_items):,d}건 -> {REVIEW_PATH}", flush=True)


def main():
    t0 = time.time()
    print("=== KBL 유스(youth-api.kbl.or.kr) 공식 프로필 수집 시작 ===", flush=True)
    profiles = harvest_kbl_youth()
    apply_safe_matching(profiles)
    print(f"총 소요 시간: {round(time.time()-t0, 1)}초", flush=True)


if __name__ == "__main__":
    main()
