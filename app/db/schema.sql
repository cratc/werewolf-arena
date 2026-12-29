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
