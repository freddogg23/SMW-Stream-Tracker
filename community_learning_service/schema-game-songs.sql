-- Match receipts expire after five minutes. Store only digests of bearer
-- tokens and sequence-scoped client identifiers, never recordings or ROMs.
CREATE TABLE IF NOT EXISTS game_song_receipts (
    receipt_hash TEXT PRIMARY KEY,
    track_key TEXT NOT NULL,
    expires_ms INTEGER NOT NULL,
    redeemed_by TEXT
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS game_song_receipts_expiry ON game_song_receipts(expires_ms);

CREATE TABLE IF NOT EXISTS game_song_votes (
    sequence_key TEXT NOT NULL,
    client_hash TEXT NOT NULL,
    track_key TEXT NOT NULL,
    PRIMARY KEY(sequence_key, client_hash)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS game_song_votes_lookup ON game_song_votes(sequence_key, track_key);
