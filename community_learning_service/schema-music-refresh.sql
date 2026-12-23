-- One shared queue slot. Times are Unix seconds. No user or session identifiers.
CREATE TABLE IF NOT EXISTS music_refresh (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    requested INTEGER NOT NULL DEFAULT 0,
    started INTEGER NOT NULL DEFAULT 0,
    finished INTEGER NOT NULL DEFAULT 0,
    succeeded INTEGER NOT NULL DEFAULT 0,
    run_id TEXT NOT NULL DEFAULT '',
    result TEXT NOT NULL DEFAULT 'idle' CHECK (result IN ('idle','running','ok','failed'))
);
INSERT OR IGNORE INTO music_refresh(id) VALUES (1);
