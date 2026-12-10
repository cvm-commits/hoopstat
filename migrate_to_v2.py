"""원본 HoopStat DB를 읽어 3층 v2 DB를 다시 만든다."""

import json
import os
import re
import sqlite3
import tempfile
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from shutil import copy2


ROOT = Path(__file__).resolve().parent
LEGACY = ROOT / "hoopstat.db"
TARGET = ROOT / "hoopstat_v2.db"
LEAGUE = re.compile(r"i[\W_]*(?:league|leauge|리그)|아이\s*리그|디비전\s*리그|\bi[12]\b", re.I)
AGE = re.compile(r"u\s*[-–]?\s*(\d{1,2})(?!\d)", re.I)
AGE_SUFFIX = re.compile(r"\s*[-–]?\s*\(?u\s*[-–]?\s*\d{1,2}\)?(?:\s*대표팀)?\s*$", re.I)
SCHOOL = re.compile(r"(초등학교|중학교|고등학교|대학교|여고|여중|초|중|고|대)$")
SCHOOL_LEVELS = {"초등부": "초등", "중등부": "중등", "고등부": "고등", "대학부": "대학"}
SCHOOL_SUFFIX_LEVELS = {
    "초": "초등", "초등학교": "초등", "중": "중등", "중학교": "중등", "여중": "중등",
    "고": "고등", "고등학교": "고등", "여고": "고등", "대": "대학", "대학교": "대학",
}
CLUB = re.compile(r"클럽|아카데미|스포츠센터|academy|club|유소년|주니어|리틀", re.I)
PRO = re.compile(
    r"삼성(?:썬더스)?|썬더스|나이츠|이지스|프로미|세이커스|모비스|피버스|소닉붐|"
    r"소노|정관장|한국가스공사|아산\s*우리(?:은행)?|SK|KCC|DB|LG|KT",
    re.I,
)
CLUB_TYPES = {"프로구단유스", "유소년클럽", "동호회", "3x3"}
UNKNOWN = {"", "미지정", "미확인", "미등록", "전국", "-", "—"}
RANKING_TEAM = "KBA 3x3 공식등록"


def clean(value):
    return str(value).strip() if value is not None else ""


def known(value):
    value = clean(value)
    return value if value not in UNKNOWN else None


def age(value):
    found = AGE.search(clean(value))
    return f"U{int(found[1])}" if found else None


def year(value):
    found = re.search(r"(?<!\d)(20\d{2})(?!\d)", clean(value))
    return found[1] if found else None


def org_name(raw):
    raw = " ".join(clean(raw).split())
    return AGE_SUFFIX.sub("", raw).strip() or raw


def classify_division(tournament, label):
    if "3x3" in f"{tournament} {label}".lower().replace(" ", ""):
        return "3x3"
    if LEAGUE.search(tournament or "") or age(label) or "유소년" in (label or ""):
        return "유소년"
    if label in SCHOOL_LEVELS:
        return "엘리트"
    if label == "동호회":
        return "동호회"
    return "미확인"


def classify_org(name, rows, contexts):
    types = {row["team_type"] for row in rows}
    youth = "유소년" in contexts or any(age(row["category"]) for row in rows)
    school = SCHOOL.search(name)
    school_hint = school and (len(school[1]) > 1 or "엘리트" in contexts)
    if "학교운동부" in types:
        return "엘리트학교", "hoopstat.db:teams.team_type", 1
    if school_hint and not CLUB.search(name) and "학교스포츠클럽" not in types and not PRO.search(name):
        return "엘리트학교", "학교명", 0
    if youth and PRO.search(name):
        return "프로구단유스", "구단명·유소년 부문", 0
    if "동호회" in types or contexts == {"동호회"}:
        return "동호회", "hoopstat.db:teams.team_type" if "동호회" in types else "동호회 출전 부문", 0
    if "3x3" in name.lower().replace(" ", "") or contexts == {"3x3"}:
        return "3x3", "팀명·출전 부문", 0
    if (
        "전문클럽" in types
        or "학교스포츠클럽" in types and youth
        or youth and (CLUB.search(name) or types == {"유소년클럽"} and contexts == {"유소년"})
    ):
        return "유소년클럽", "클럽명·팀 디렉터리·출전 부문", 0
    return "미확인", None, 0


def school_level(name, rows):
    match = SCHOOL.search(name)
    if match:
        return SCHOOL_SUFFIX_LEVELS[match[1]]
    levels = {SCHOOL_LEVELS[row["category"]] for row in rows if row["category"] in SCHOOL_LEVELS}
    return next(iter(levels)) if len(levels) == 1 else None


def supported_region(row):
    sido, district = known(row["region_sido"]), known(row["region_sigungu"])
    return (sido, district) if sido and district else None


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


class Store:
    def __init__(self, db):
        self.db = db
        self.cache = defaultdict(dict)

    def add(self, table, **values):
        columns = ", ".join(values)
        placeholders = ", ".join("?" for _ in values)
        return self.db.execute(
            f"INSERT INTO {table} ({columns}) VALUES ({placeholders})", tuple(values.values())
        ).lastrowid

    def get(self, table, key, **values):
        cache = self.cache[table]
        if key not in cache:
            cache[key] = self.add(table, **values)
        return cache[key]

    def evidence(self, source, kind, object_id, row):
        self.add("source_evidence", source=source, object_type=kind,
                 object_id=object_id, raw_value=encode(dict(row)))

    def review(self, kind, object_id, reason, **details):
        self.get("review_queue", (kind, object_id, reason), object_type=kind,
                 object_id=object_id, reason=reason, raw_info=encode(details), status="대기")


@dataclass(frozen=True)
class Team:
    org_id: int
    org_type: str


def make_orgs(store, directory, games, records, players):
    rows_by_name = defaultdict(list)
    contexts = defaultdict(set)
    for row in directory:
        rows_by_name[org_name(row["team_name"])].append(row)
    for row in games:
        for raw in (row["team_a"], row["team_b"]):
            contexts[org_name(raw)].add(classify_division(row["tournament"], row["category"]))
    for row in records:
        if row["team_name"] != RANKING_TEAM:
            contexts[org_name(row["team_name"])].add(classify_division(row["league_name"], row["category"]))
    names = rows_by_name.keys() | contexts.keys() | {org_name(row["team_name"]) for row in players}
    orgs = {}
    for name in sorted(names - {"", RANKING_TEAM}):
        rows = rows_by_name[name]
        org_type, source, verified = classify_org(name, rows, contexts[name])
        regions = {region for row in rows if (region := supported_region(row))}
        sido, district = next(iter(regions)) if len(regions) == 1 else (None, None)
        org_id = store.add(
            "orgs", name=name, org_type=org_type, type_source=source, type_verified=verified,
            school_level=school_level(name, rows) if org_type == "엘리트학교" else None,
            region_sido=sido, region_sigungu=district,
        )
        orgs[name] = Team(org_id, org_type)
        for row in rows:
            store.evidence("hoopstat.db:teams", "org", org_id, row)
            alias(store, "hoopstat.db:teams", row["team_name"], org_id, None)
        if org_type == "미확인":
            store.review("org", org_id, "팀 유형 미확인", team=name, divisions=sorted(contexts[name]))
        if len(regions) > 1 or not regions and any(known(row["region_sido"]) for row in rows):
            store.review("org", org_id, "지역 근거 부족 또는 충돌", team=name)
    return orgs


def alias(store, source, raw, org_id, squad_id):
    store.get("team_aliases", (source, raw, org_id, squad_id), source=source,
              raw_name=raw, org_id=org_id, squad_id=squad_id, confirmed_by=None)


def squad(store, team, season, age_group, raw, source):
    squad_id = store.get("squads", (team.org_id, season, age_group),
                         org_id=team.org_id, season=season, age_group=age_group,
                         gender=None, raw_name=raw)
    alias(store, source, raw, team.org_id, squad_id)
    return squad_id


def make_games(store, rows, orgs):
    games = {}
    for row in rows:
        game_id = row["id"]
        tournament, label = row["tournament"], row["category"]
        season = year(tournament) or year(row["game_date"])
        division_type = classify_division(tournament, label)
        title_ages = {age(match[0]) for match in AGE.finditer(tournament or "")}
        label_age = age(label)
        title_age = next(iter(title_ages)) if len(title_ages) == 1 else None
        division_age = title_age or label_age
        competition_id = store.get("competitions", (tournament, season), name=known(tournament),
                                   organizer=None, source="hoopstat.db:games", season=season)
        division_id = store.get(
            "divisions", (competition_id, label, division_age), competition_id=competition_id,
            format="3x3" if division_type == "3x3" else "5x5" if division_type != "미확인" else None,
            division_type=division_type, level_label=division_age or known(label),
            age_cap=int(division_age[1:]) if division_age else None, gender=None, raw_label=label,
        )
        entries = []
        for side, raw in (("home", row["team_a"]), ("away", row["team_b"])):
            team = orgs.get(org_name(raw))
            if team is None:
                store.review("game", game_id, f"{side} 팀 미확인", raw_name=raw)
                continue
            team_age = age(raw) or division_age or (label if label in SCHOOL_LEVELS else None)
            squad_id = squad(store, team, season, team_age, raw, "hoopstat.db:games")
            invited = (
                division_type == "엘리트" and team.org_type in CLUB_TYPES
                or division_type == "유소년" and team.org_type == "엘리트학교"
            )
            entries.append((side, raw, team, squad_id, team_age, "초청" if invited else "정규"))
        sides = {side: squad_id for side, _, _, squad_id, _, _ in entries}
        store.add("games", id=game_id, legacy_game_id=game_id, division_id=division_id,
                  home_squad_id=sides.get("home"), away_squad_id=sides.get("away"),
                  game_date=known(row["game_date"]), score_home=row["score_a_official"],
                  score_away=row["score_b_official"], youtube_url=known(row["youtube_url"]),
                  youtube_id=known(row["youtube_id"]), source="hoopstat.db:games", source_game_id=str(game_id))
        store.evidence("hoopstat.db:games", "game", game_id, row)
        if title_age and label_age and title_age != label_age:
            store.review("game", game_id, "대회명과 원본 종별 연령 불일치", tournament=tournament, label=label)
        if sides.get("home") is not None and sides.get("home") == sides.get("away"):
            store.review("game", game_id, "홈·원정 원본 팀 식별자 동일", home=row["team_a"], away=row["team_b"])
        if division_type == "미확인":
            store.review("game", game_id, "경기 종별 미확인", label=label)
        teams = {}
        for side, raw, team, squad_id, team_age, entry_type in entries:
            teams[raw] = team, squad_id, team_age
            store.add("game_entries", game_id=game_id, squad_id=squad_id, side=side, entry_type=entry_type)
        games[game_id] = season, division_age, teams
    return games


class People:
    def __init__(self, store):
        self.store = store
        self.birth_years = defaultdict(set)
        self.links = set()

    def get(self, team, squad_id, name, number, source, row_id):
        if team and name:
            key = ("named", team.org_id, name)
        elif squad_id is not None and number is not None:
            key = ("anonymous", squad_id, number)
        else:
            key = ("unlinked", source, row_id)
        person_id = self.store.get("persons", key, name=name)
        if not name:
            self.store.review("person", person_id, "선수 이름 미등록", squad_id=squad_id, jersey_no=number)
        return person_id

    def legacy(self, team, squad_id, row):
        name, number = known(row["real_name"]), known(row["jersey_no"])
        person_id = self.get(team, squad_id, name, number, "players", row["id"])
        link = (person_id, row["id"])
        if link not in self.links:
            self.links.add(link)
            self.store.evidence("hoopstat.db:players", "person", person_id, row)
            if row["birth_year"]:
                self.birth_years[person_id].add(row["birth_year"])
        return person_id

    def finalize(self):
        for person_id, years in self.birth_years.items():
            if len(years) == 1:
                self.store.db.execute(
                    "UPDATE persons SET birth_year=?, birth_year_source=? WHERE id=?",
                    (next(iter(years)), "hoopstat.db:players.birth_year", person_id),
                )
            else:
                self.store.review("person", person_id, "출생연도 충돌", years=sorted(years))


def make_events(store, legacy, games, orgs, players, people):
    roster_rows = set()
    played_ages = {}
    used = set()
    for row in legacy.execute("SELECT * FROM events ORDER BY id"):
        game_id, player_id = row["game_id"], row["player_id"]
        season, division_age, teams = games[game_id]
        player = players.get(player_id)
        entry = teams.get(player["team_name"]) if player else None
        appearance_id = None
        if entry:
            team, squad_id, team_age = entry
            person_id = people.legacy(team, squad_id, player)
            number = known(player["jersey_no"])
            appearance_id = store.get(
                "appearances", (game_id, person_id, squad_id, number), game_id=game_id,
                person_id=person_id, squad_id=squad_id, jersey_no=number, play_up=None,
            )
            roster_rows.add((person_id, squad_id, season, number))
            used.add(player_id)
            if season and division_age:
                played_ages[appearance_id] = person_id, season, int(division_age[1:])
        else:
            store.review("event", row["id"], "출전 팀 또는 선수 연결 불가", player_id=player_id)
        store.add("events", id=row["id"], game_id=game_id, appearance_id=appearance_id,
                  event_type=row["event_type"], points=row["points"], timestamp_sec=row["timestamp_sec"],
                  memo=row["memo"], source=row["source"])
    for player_id in sorted(players.keys() - used):
        row = players[player_id]
        people.legacy(orgs.get(org_name(row["team_name"])), None, row)
    return roster_rows, played_ages


def make_records(store, records, orgs, people, roster_rows):
    for row in records:
        raw = row["team_name"]
        team = orgs.get(org_name(raw))
        season = year(row["league_name"])
        age_group = age(raw) or age(row["category"])
        if row["category"] in SCHOOL_LEVELS:
            age_group = row["category"]
        squad_id = squad(store, team, season, age_group, raw, row["source"]) if team else None
        number, name = known(row["jersey_no"]), known(row["player_name"])
        person_id = people.get(team, squad_id, name, number, "official_records", row["id"])
        if squad_id:
            roster_rows.add((person_id, squad_id, season, number))
        record_id = store.add(
            "official_records", id=row["id"], source=row["source"], league_name=row["league_name"],
            division_label=row["category"], org_id=team.org_id if team else None,
            squad_id=squad_id, person_id=person_id,
            games=row["games"], pts=row["pts"], reb=row["reb"], ast=row["ast"], stl=row["stl"], blk=row["blk"],
        )
        store.evidence("hoopstat.db:official_records", "official_record", record_id, row)


def make_rosters(store, rows, played_ages):
    ages = defaultdict(set)
    for person_id, season, cap in played_ages.values():
        ages[person_id, season].add(cap)
    home_caps = {key: min(caps) for key, caps in ages.items() if len(caps) > 1}
    for person_id, squad_id, season, number in sorted(rows, key=lambda row: (row[0], row[1], row[3] or "")):
        cap = home_caps.get((person_id, season))
        store.add("rosters", person_id=person_id, squad_id=squad_id, season=season,
                  jersey_no=number, home_age_band=f"U{cap}" if cap is not None else None,
                  home_age_band_source="추정" if cap is not None else None)
    store.db.executemany(
        "UPDATE appearances SET play_up=? WHERE id=?",
        [(int(cap > min(ages[person_id, season])), appearance_id)
         for appearance_id, (person_id, season, cap) in played_ages.items()],
    )


def migrate(legacy, target):
    legacy.row_factory = sqlite3.Row
    legacy.execute("PRAGMA query_only = ON")
    legacy.execute("BEGIN")
    target.executescript((ROOT / "hoopstat_v2_schema.sql").read_text(encoding="utf-8"))
    store = Store(target)
    tables = {row[0] for row in legacy.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    directory = list(legacy.execute("SELECT * FROM teams_directory" if "teams_directory" in tables else "SELECT * FROM teams"))
    games = list(legacy.execute("SELECT * FROM games ORDER BY id"))
    records = list(legacy.execute("SELECT * FROM official_records ORDER BY id"))
    players = {row["id"]: row for row in legacy.execute("SELECT * FROM players ORDER BY id")}
    orgs = make_orgs(store, directory, games, records, players.values())
    game_map = make_games(store, games, orgs)
    people = People(store)
    roster_rows, played_ages = make_events(store, legacy, game_map, orgs, players, people)
    make_records(store, records, orgs, people, roster_rows)
    make_rosters(store, roster_rows, played_ages)
    people.finalize()
    if "game_videos" in tables:
        for row in legacy.execute("SELECT * FROM game_videos ORDER BY id"):
            store.evidence("hoopstat.db:game_videos", "game", row["game_id"], row)
    for table in ("games", "events", "official_records"):
        original = legacy.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        migrated = target.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        if original != migrated:
            raise RuntimeError(f"{table} 이관 건수 불일치: {original} → {migrated}")
        print(f"{table}: {migrated:,}건")
    if target.execute("PRAGMA foreign_key_check").fetchone():
        raise RuntimeError("외래 키 검사 실패")
    if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise RuntimeError("DB 무결성 검사 실패")


def main():
    # 임시 DB의 이관 및 검사가 끝나야 최종 파일을 교체한다.
    fd, temp_name = tempfile.mkstemp(prefix=".hoopstat_v2_", suffix=".db", dir=ROOT)
    os.close(fd)
    temp_db = Path(temp_name)
    try:
        with closing(sqlite3.connect(LEGACY.as_uri() + "?mode=ro", uri=True)) as legacy:
            with closing(sqlite3.connect(temp_db)) as target, target:
                migrate(legacy, target)
        if TARGET.exists():
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            copy2(TARGET, ROOT / f"hoopstat_v2_backup_{stamp}.db")
        temp_db.replace(TARGET)
        print(f"이관 완료: {TARGET.name}")
    finally:
        temp_db.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
