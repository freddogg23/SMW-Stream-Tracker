// Game clients send only opaque sequence and client keys. Every published
// title comes from a current catalog row backed by independent match receipts.
const RECEIPT_LIFETIME_MS = 5 * 60 * 1000;
const MAX_BODY_BYTES = 1024;
const fields = {
  lookup: ["sequence_key"],
  contribute: ["sequence_key", "client_tag", "track_key", "receipt"],
  forget: ["sequence_key", "client_tag", "track_key"],
};
const validKey = (value) => typeof value === "string" && /^[0-9a-f]{64}$/.test(value);
const hex = (bytes) => Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");

async function digest(text) {
  const bytes = new TextEncoder().encode(text);
  return hex(new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)));
}

export async function attachGameReceipt(db, match) {
  if (!(match.confidence >= 85 && match.audio_distance <= 0.15 && match.matching_frames >= 40)
      || !validKey(match.track_key)) return;
  try {
    const receipt = hex(crypto.getRandomValues(new Uint8Array(32)));
    const hash = await digest("game-receipt:" + receipt);
    const inserted = await db.prepare(`
      INSERT INTO game_song_receipts(receipt_hash, track_key, expires_ms)
      SELECT ?, t.track_key, ? FROM music_reference_tracks t
      WHERE t.track_key = ?
        AND NOT EXISTS (SELECT 1 FROM revoked_tracks r WHERE r.track_key = t.track_key)
      RETURNING 1 AS issued`).bind(hash, Date.now() + RECEIPT_LIFETIME_MS, match.track_key).all();
    if (inserted.results?.length) match.game_receipt = receipt;
  } catch {
    // Receipt storage is optional. A failed write must never hide a match.
  }
}

export async function pruneGameReceipts(db) {
  await db.prepare("DELETE FROM game_song_receipts WHERE expires_ms <= ?").bind(Date.now()).all();
}

async function parseBody(request, required) {
  if (Number(request.headers.get("content-length")) > MAX_BODY_BYTES) throw new RangeError();
  const reader = request.body.getReader();
  const bytes = new Uint8Array(MAX_BODY_BYTES);
  let length = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    if (length + value.length > MAX_BODY_BYTES) {
      await reader.cancel();
      throw new RangeError();
    }
    bytes.set(value, length);
    length += value.length;
  }
  const doc = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes.subarray(0, length)));
  if (!doc || typeof doc !== "object" || Array.isArray(doc)
      || Object.keys(doc).length !== required.length
      || !required.every((field) => Object.hasOwn(doc, field) && validKey(doc[field]))) {
    throw new SyntaxError();
  }
  return doc;
}

async function lookup(db, sequenceKey) {
  // Start with the indexed sequence, so a miss never scans the catalog.
  // Votes for retired or revoked music don't count toward either threshold.
  const song = await db.prepare(`
    WITH counts AS (
      SELECT v.track_key, COUNT(*) AS votes FROM game_song_votes v
      WHERE v.sequence_key = ?
        AND EXISTS (SELECT 1 FROM music_reference_tracks t WHERE t.track_key = v.track_key)
        AND NOT EXISTS (SELECT 1 FROM revoked_tracks r WHERE r.track_key = v.track_key)
      GROUP BY v.track_key
    )
    SELECT t.track_key, t.submission_id, t.title, t.artist
    FROM counts c JOIN music_reference_tracks t ON t.track_key = c.track_key
    WHERE c.votes >= 2 AND 3 * c.votes >= 2 * (SELECT SUM(votes) FROM counts)
    LIMIT 1`).bind(sequenceKey).first();
  return song ?? null;
}

async function contribute(db, doc, clientHash) {
  const hash = await digest("game-receipt:" + doc.receipt);
  const params = [hash, Date.now(), doc.track_key];
  const eligible = `receipt_hash = ? AND expires_ms > ? AND track_key = ?
    AND EXISTS (SELECT 1 FROM music_reference_tracks t WHERE t.track_key = game_song_receipts.track_key)
    AND NOT EXISTS (SELECT 1 FROM revoked_tracks r WHERE r.track_key = game_song_receipts.track_key)`;
  // D1 runs a batch in one transaction. Only an unused receipt can write
  // a vote. A lost response can be retried by its original owner without
  // undoing any later correction or withdrawal.
  const [, accepted] = await db.batch([
    db.prepare(`
      INSERT INTO game_song_votes(sequence_key, client_hash, track_key)
      SELECT ?, ?, track_key FROM game_song_receipts
      WHERE ${eligible} AND redeemed_by IS NULL
      ON CONFLICT(sequence_key, client_hash) DO UPDATE SET track_key = excluded.track_key`)
      .bind(doc.sequence_key, clientHash, ...params),
    db.prepare(`
      UPDATE game_song_receipts SET redeemed_by = ?
      WHERE ${eligible} AND (redeemed_by IS NULL OR redeemed_by = ?)
      RETURNING 1 AS accepted`).bind(clientHash, ...params, clientHash),
  ]);
  return accepted.results?.length === 1;
}

export async function handleGameSongs(request, url, env, json) {
  const fail = (status, error) => json({ ok: false, error }, status);
  const action = url.pathname.slice("/v1/game-music/".length);
  if (!Object.hasOwn(fields, action)) return fail(404, "Unknown game music route.");
  if (request.method !== "POST") return fail(405, "POST required.");
  if (url.search) return fail(400, "Use a JSON request body.");
  try {
    const ip = request.headers.get("cf-connecting-ip") || "unknown";
    const limiter = action === "lookup" ? env.LIVE_READ_LIMITER : env.LEARNING_RATE_LIMITER;
    if (!(await limiter.limit({ key: `game-music:${action}:${ip}` })).success) {
      return fail(429, "Too many game music requests.");
    }
    let doc;
    try {
      doc = await parseBody(request, fields[action]);
    } catch (error) {
      return fail(error instanceof RangeError ? 413 : 400, "Invalid game music request.");
    }
    if (action === "lookup") return json({ ok: true, song: await lookup(env.DB, doc.sequence_key) });
    const clientHash = await digest(`game-vote:${doc.sequence_key}:${doc.client_tag}`);
    if (action === "forget") {
      await env.DB.prepare(`DELETE FROM game_song_votes
        WHERE sequence_key = ? AND client_hash = ? AND track_key = ?`)
        .bind(doc.sequence_key, clientHash, doc.track_key).all();
    } else if (!await contribute(env.DB, doc, clientHash)) {
      return fail(409, "Invalid or expired match receipt.");
    }
    return json({ ok: true });
  } catch {
    // Never log client keys, receipts or bound database parameters.
    return fail(503, "Game music temporarily unavailable.");
  }
}
