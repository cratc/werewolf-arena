CREATE TABLE IF NOT EXISTS games (
    id TEXT PRIMARY KEY NOT NULL,
    board_json TEXT NOT NULL CHECK (json_valid(board_json)),
    phase TEXT NOT NULL,
    round_no INTEGER NOT NULL CHECK (round_no >= 0),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS players (
    game_id TEXT NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    seat INTEGER NOT NULL CHECK (seat > 0),
    name TEXT NOT NULL,
    role TEXT,
    alive INTEGER NOT NULL DEFAULT 1 CHECK (alive IN (0, 1)),
    PRIMARY KEY (game_id, seat)
);

CREATE TABLE IF NOT EXISTS events (
    game_id TEXT NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL CHECK (seq > 0),
    round_no INTEGER NOT NULL CHECK (round_no >= 0),
    phase TEXT NOT NULL,
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL CHECK (json_valid(payload_json)),
    audience_json TEXT NOT NULL CHECK (json_valid(audience_json)),
    created_at TEXT NOT NULL,
    PRIMARY KEY (game_id, seq)
);

CREATE TABLE IF NOT EXISTS model_profiles (
    id TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL,
    base_url TEXT NOT NULL,
    api_key TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL,
    temperature REAL NOT NULL DEFAULT 0.8 CHECK (temperature BETWEEN 0 AND 2),
    max_tokens INTEGER NOT NULL DEFAULT 1024 CHECK (max_tokens > 0),
    timeout_seconds REAL NOT NULL DEFAULT 60 CHECK (timeout_seconds > 0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS seat_bindings (
    seat INTEGER PRIMARY KEY CHECK (seat BETWEEN 1 AND 12),
    profile_id TEXT REFERENCES model_profiles(id) ON DELETE SET NULL,
    persona TEXT DEFAULT ''
);

INSERT OR IGNORE INTO seat_bindings (seat) VALUES
    (1), (2), (3), (4), (5), (6), (7), (8), (9), (10), (11), (12);
