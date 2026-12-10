"""읽기 전용으로 HoopStat v2의 5개 이관 조건을 검사한다."""

import re
import sqlite3
from contextlib import closing
from pathlib import Path


DB = Path(__file__).resolve().with_name("hoopstat_v2.db")
I_LEAGUE = re.compile(r"i[\W_]*(?:league|leauge|리그)|아이\s*리그|디비전\s*리그|\bi[12]\b", re.I)
FAKE_DEFAULTS = {"경기도", "미지정", "유소년 u11", "유소년클럽", "혼성"}


def count(db, query):
    return db.execute(query).fetchone()[0]


def report(number, passed, headline, detail):
    print(f"Gate {number} {'PASS' if passed else 'FAIL'} | {headline} | {detail}")
    return passed


def check_default_evidence(db):
    defaults = []
    for (table,) in db.execute("SELECT name FROM sqlite_schema WHERE type='table'"):
        for _, column, _, _, default, _ in db.execute("SELECT * FROM pragma_table_info(?)", (table,)):
            if default and default.strip(" ()'\"").casefold() in FAKE_DEFAULTS:
                defaults.append(f"{table}.{column}")
    unsupported_regions = count(db, """
        SELECT COUNT(*) FROM orgs o
        WHERE (o.region_sido IS NOT NULL OR o.region_sigungu IS NOT NULL)
          AND (o.region_sido IN ('미지정', '미확인', '전국', '')
            OR o.region_sigungu IN ('미지정', '미확인', '전국', '')
            OR NOT EXISTS (
                SELECT 1 FROM source_evidence e
                WHERE e.object_type='org' AND e.object_id=o.id
                  AND e.source='hoopstat.db:teams'
                  AND trim(json_extract(e.raw_value, '$.region_sido'))=o.region_sido
                  AND trim(json_extract(e.raw_value, '$.region_sigungu'))=o.region_sigungu
            ))
    """)
    unsupported_clubs = count(db, """
        SELECT COUNT(*) FROM orgs
        WHERE org_type='유소년클럽' AND COALESCE(trim(type_source), '')=''
    """)
    unsupported_u11 = count(db, """
        SELECT COUNT(*) FROM squads s
        WHERE age_group='U11'
          AND NOT EXISTS (
              SELECT 1 FROM team_aliases a WHERE a.squad_id=s.id
                AND lower(replace(replace(replace(a.raw_name, ' ', ''), '-', ''), '–', '')) LIKE '%u11%'
          )
          AND NOT EXISTS (
              SELECT 1 FROM game_entries ge JOIN games g ON g.id=ge.game_id
              JOIN divisions d ON d.id=g.division_id WHERE ge.squad_id=s.id AND d.age_cap=11
          )
          AND NOT EXISTS (
              SELECT 1 FROM official_records r WHERE r.squad_id=s.id
                AND lower(replace(replace(r.division_label, ' ', ''), '-', '')) LIKE '%u11%'
          )
    """)
    missing_reviews = count(db, """
        SELECT COUNT(*) FROM orgs o WHERE org_type='미확인'
          AND NOT EXISTS (
              SELECT 1 FROM review_queue r
              WHERE r.object_type='org' AND r.object_id=o.id AND r.reason='팀 유형 미확인'
          )
    """)
    passed = not any((defaults, unsupported_regions, unsupported_clubs, unsupported_u11, missing_reviews))
    reviews = count(db, "SELECT COUNT(*) FROM review_queue")
    result = report(5, passed, "가짜 기본값·검토 대기",
                    f"가짜 DEFAULT {len(defaults):,}개, 무근거 지역 {unsupported_regions:,}건, "
                    f"유소년클럽 {unsupported_clubs:,}건, U11 {unsupported_u11:,}건, "
                    f"미확인 팀 검토 누락 {missing_reviews:,}건, 검토 총 {reviews:,}건")
    for column in defaults:
        print(f"  기본값 정의: {column}")
    for reason, status, total in db.execute("""
        SELECT reason, status, COUNT(*) FROM review_queue
        GROUP BY reason, status ORDER BY COUNT(*) DESC, reason, status
    """):
        print(f"  {reason} [{status}] {total:,}건")
    return result


def verify(db):
    regular_clubs = count(db, """
        SELECT COUNT(*) FROM game_entries ge
        JOIN games g ON g.id=ge.game_id JOIN divisions d ON d.id=g.division_id
        JOIN squads s ON s.id=ge.squad_id JOIN orgs o ON o.id=s.org_id
        WHERE d.division_type='엘리트' AND ge.entry_type='정규'
          AND o.org_type IN ('프로구단유스', '유소년클럽', '동호회', '3x3')
    """)
    unclassified = count(db, """
        SELECT COUNT(*) FROM game_entries ge
        JOIN games g ON g.id=ge.game_id JOIN divisions d ON d.id=g.division_id
        JOIN squads s ON s.id=ge.squad_id JOIN orgs o ON o.id=s.org_id
        WHERE d.division_type='엘리트' AND o.org_type='미확인'
    """)
    results = [report(1, regular_clubs == 0, "엘리트 종별 클럽 정규 출전",
                      f"{regular_clubs:,}건 (유형 미확인 출전 {unclassified:,}건)")]
    elite_league = [
        game_id for game_id, title, source in db.execute("""
            SELECT g.id, c.name, g.source FROM games g
            JOIN divisions d ON d.id=g.division_id JOIN competitions c ON c.id=d.competition_id
            WHERE d.division_type='엘리트'
        """) if I_LEAGUE.search(f"{title or ''} {source or ''}")
    ]
    results.append(report(2, not elite_league, "i-리그·디비전리그 엘리트 오분류", f"{len(elite_league):,}건"))
    duplicate_groups = count(db, """
        SELECT COUNT(*) FROM (
            SELECT org_id, season, age_group FROM squads
            GROUP BY org_id, season, age_group HAVING COUNT(*) > 1
        )
    """)
    results.append(report(3, duplicate_groups == 0, "같은 팀·시즌·연령부 중복", f"{duplicate_groups:,}개 그룹"))
    yangju = db.execute("""
        SELECT g.id, s.org_id, s.season, s.age_group, s.id FROM games g
        JOIN game_entries ge ON ge.game_id=g.id
        JOIN squads s ON s.id=ge.squad_id JOIN orgs o ON o.id=s.org_id
        WHERE replace(o.name, ' ', '')='양주삼성' AND g.legacy_game_id IN (2, 3)
        ORDER BY g.legacy_game_id
    """).fetchall()
    separate = (
        len(yangju) == 2
        and yangju[0][1:3] == yangju[1][1:3]
        and yangju[0][3] == "U10" and yangju[1][3] == "U12"
        and yangju[0][4] != yangju[1][4]
    )
    squad_detail = ", ".join(f"{season} {age} (squad {sid})" for _, _, season, age, sid in yangju)
    results.append(report(4, separate, "양주 삼성 U10·U12 분리", squad_detail or "대상 출전 정보 없음"))
    results.append(check_default_evidence(db))
    print(f"종합: {sum(results)}/{len(results)} PASS")
    return all(results)


def main():
    try:
        with closing(sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True)) as db:
            return 0 if verify(db) else 1
    except sqlite3.Error as error:
        print(f"검사 실행 실패: {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
