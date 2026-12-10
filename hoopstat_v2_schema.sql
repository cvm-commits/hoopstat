PRAGMA foreign_keys = ON;

CREATE TABLE competitions (
    id INTEGER PRIMARY KEY, name TEXT, organizer TEXT, source TEXT, season TEXT
);
CREATE TABLE divisions (
    id INTEGER PRIMARY KEY, competition_id INTEGER NOT NULL REFERENCES competitions(id),
    format TEXT, division_type TEXT, level_label TEXT, age_cap INTEGER, gender TEXT, raw_label TEXT
);
CREATE TABLE orgs (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, org_type TEXT, school_level TEXT,
    region_sido TEXT, region_sigungu TEXT, type_source TEXT,
    type_verified INTEGER NOT NULL CHECK (type_verified IN (0, 1))
);
CREATE TABLE squads (
    id INTEGER PRIMARY KEY, org_id INTEGER NOT NULL REFERENCES orgs(id),
    season TEXT, age_group TEXT, gender TEXT, raw_name TEXT NOT NULL,
    UNIQUE (org_id, season, age_group, gender)
);
-- SQLite에서는 NULL끼리 UNIQUE 충돌로 보지 않으므로 별도로 중복을 막는다.
CREATE UNIQUE INDEX squads_identity ON squads (org_id, COALESCE(season, ''), COALESCE(age_group, ''));
CREATE TABLE team_aliases (
    id INTEGER PRIMARY KEY, source TEXT NOT NULL, raw_name TEXT NOT NULL,
    org_id INTEGER NOT NULL REFERENCES orgs(id), squad_id INTEGER REFERENCES squads(id), confirmed_by TEXT
);
CREATE TABLE games (
    id INTEGER PRIMARY KEY, legacy_game_id INTEGER UNIQUE, division_id INTEGER NOT NULL REFERENCES divisions(id),
    home_squad_id INTEGER REFERENCES squads(id), away_squad_id INTEGER REFERENCES squads(id),
    game_date TEXT, score_home INTEGER, score_away INTEGER, youtube_url TEXT, youtube_id TEXT,
    source TEXT, source_game_id TEXT
);
CREATE TABLE game_entries (
    id INTEGER PRIMARY KEY, game_id INTEGER NOT NULL REFERENCES games(id),
    squad_id INTEGER NOT NULL REFERENCES squads(id),
    side TEXT NOT NULL CHECK (side IN ('home', 'away')),
    entry_type TEXT NOT NULL CHECK (entry_type IN ('초청', '정규')),
    UNIQUE (game_id, side)
);
CREATE TABLE persons (
    id INTEGER PRIMARY KEY, name TEXT, birth_year INTEGER, birth_year_source TEXT, gender TEXT
);
CREATE TABLE age_rules (
    id INTEGER PRIMARY KEY, season TEXT, age_group TEXT,
    min_birth_year INTEGER, max_birth_year INTEGER, source_doc TEXT
);
CREATE TABLE rosters (
    id INTEGER PRIMARY KEY, person_id INTEGER NOT NULL REFERENCES persons(id),
    squad_id INTEGER NOT NULL REFERENCES squads(id), season TEXT,
    home_age_band TEXT, jersey_no TEXT, home_age_band_source TEXT,
    UNIQUE (person_id, squad_id, jersey_no)
);
CREATE TABLE appearances (
    id INTEGER PRIMARY KEY, game_id INTEGER NOT NULL REFERENCES games(id),
    person_id INTEGER NOT NULL REFERENCES persons(id), squad_id INTEGER NOT NULL REFERENCES squads(id),
    jersey_no TEXT, play_up INTEGER CHECK (play_up IN (0, 1))
);
CREATE TABLE events (
    id INTEGER PRIMARY KEY, game_id INTEGER NOT NULL REFERENCES games(id),
    appearance_id INTEGER REFERENCES appearances(id), event_type TEXT, points INTEGER,
    timestamp_sec REAL, memo TEXT, source TEXT
);
CREATE TABLE official_records (
    id INTEGER PRIMARY KEY, source TEXT, league_name TEXT, division_label TEXT,
    org_id INTEGER REFERENCES orgs(id), squad_id INTEGER REFERENCES squads(id),
    person_id INTEGER REFERENCES persons(id), games INTEGER,
    pts INTEGER, reb INTEGER, ast INTEGER, stl INTEGER, blk INTEGER
);
CREATE TABLE source_evidence (
    id INTEGER PRIMARY KEY, source TEXT NOT NULL, object_type TEXT NOT NULL,
    object_id INTEGER NOT NULL, raw_value TEXT NOT NULL
);
CREATE TABLE review_queue (
    id INTEGER PRIMARY KEY, object_type TEXT NOT NULL, object_id INTEGER NOT NULL,
    reason TEXT NOT NULL, raw_info TEXT, status TEXT NOT NULL
);
CREATE INDEX events_game ON events(game_id);
CREATE INDEX events_appearance ON events(appearance_id);
CREATE INDEX appearances_game ON appearances(game_id);
CREATE INDEX appearances_person ON appearances(person_id);
CREATE INDEX evidence_object ON source_evidence(object_type, object_id, source);
