import test from "node:test";
import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import { readFileSync } from "node:fs";
import worker from "../src/index.js";
import { attachGameReceipt } from "../src/game-songs.js";

const sequence_key = "a".repeat(64);
const trackA = "b".repeat(64);
const trackB = "c".repeat(64);
const frames = Array.from({ length: 64 }, (_, i) => ((i * 2654435761) ^ (i << 11)) >>> 0);
const fingerprint = { schema_version: 1, catalog: "smwcentral", fingerprint_values: frames };

function setup(t) {
  const sql = new DatabaseSync(":memory:");
  t.after(() => sql.close());
  sql.exec(readFileSync(new URL("../schema.sql", import.meta.url), "utf8"));
  let lookupPlan;
  function prepare(text, args = []) {
    return {
      bind: (...values) => prepare(text, values),
      first() {
        if (text.includes("game_song_votes")) {
          lookupPlan = sql.prepare("EXPLAIN QUERY PLAN " + text).all(...args).map((row) => row.detail);
        }
        return sql.prepare(text).get(...args);
      },
      all: () => ({ results: sql.prepare(text).all(...args) }),
    };
  }
  const DB = {
    prepare,
    batch(statements) {
      sql.exec("BEGIN");
      try {
        const results = statements.map((s) => s.all());
        sql.exec("COMMIT");
        return results;
      } catch (error) {
        sql.exec("ROLLBACK");
        throw error;
      }
    },
  };
  const allow = () => ({ success: true });
  const env = {
    DB, LEARNING_RATE_LIMITER: { limit: allow }, LIVE_READ_LIMITER: { limit: allow },
  };
  for (const [id, key] of [[1, trackA], [2, trackB]]) {
    sql.prepare(`INSERT INTO music_reference_tracks
      (track_id, track_key, submission_id, title, artist, value_count, fingerprint)
      VALUES (?, ?, ?, ?, 'Porter', ?, X'')`)
      .run(id, key, String(100 + id), "Song " + id, frames.length);
  }
  sql.prepare("INSERT INTO music_reference_fingerprint_chunks VALUES (1, 0, ?)")
    .run(new Uint8Array(Uint32Array.from(frames).buffer));
  frames.forEach((frame, i) => sql.prepare("INSERT INTO music_token_overlay_entries VALUES (?, 1, ?)")
    .run(frame >>> 20, i));
  const call = (route, body, method = "POST") => worker.fetch(new Request("https://test.invalid/v1/" + route, {
    method, body: typeof body === "string" ? body : JSON.stringify(body),
  }), env);
  const post = (action, doc, method) => call("game-music/" + action, doc, method);
  const match = async (extra) => (await (await call("music/match", { ...fingerprint, ...extra })).json()).matches;
  const lookup = async () => (await post("lookup", { sequence_key })).json();
  const issue = async (track_key = trackA, changes = {}) => {
    const result = { track_key, confidence: 85, audio_distance: 0.15, matching_frames: 40, ...changes };
    await attachGameReceipt(DB, result);
    return result.game_receipt;
  };
  const vote = async (digit, track_key = trackA) => {
    const doc = { sequence_key, client_tag: digit.repeat(64), track_key, receipt: await issue(track_key) };
    assert.deepEqual(await (await post("contribute", doc)).json(), { ok: true });
    return doc;
  };
  const count = (table) => sql.prepare("SELECT COUNT(*) AS n FROM " + table).get().n;
  return { sql, env, post, match, lookup, issue, vote, count, plan: () => lookupPlan };
}

test("only strong opted-in matches issue random receipts and failed issuance preserves matching", async (t) => {
  const { sql, match, issue, count } = setup(t);
  const plain = await match();
  assert.equal(plain[0].track_key, trackA);
  assert.equal(plain[0].game_receipt, undefined);
  assert.deepEqual(await match({ want_game_receipt: "true" }), plain);
  assert.deepEqual(await match({ want_game_receipt: false }), plain);
  for (const changes of [{ confidence: 84.9 }, { audio_distance: 0.1501 }, { matching_frames: 39 }]) {
    assert.equal(await issue(trackA, changes), undefined);
  }
  assert.equal(count("game_song_receipts"), 0);
  const opted = { want_game_receipt: true };
  const first = (await match(opted))[0].game_receipt;
  assert.match(first, /^[a-f0-9]{64}$/);
  assert.notEqual((await match(opted))[0].game_receipt, first);
  assert.equal(count("game_song_receipts"), 2);
  assert.equal(sql.prepare("SELECT 1 FROM game_song_receipts WHERE receipt_hash = ?").get(first), undefined);
  sql.exec("DROP TABLE game_song_receipts");
  assert.deepEqual(await match(opted), plain);
});

test("single-use receipts allow retries, prevent cross-client and cross-sequence replay, and expire", async (t) => {
  const { env, post, count, match, issue } = setup(t);
  let now = 1710000000000;
  t.mock.method(Date, "now", () => now);
  const receipt = (await match({ want_game_receipt: true }))[0].game_receipt;
  const doc = { sequence_key, client_tag: "1".repeat(64), track_key: trackA, receipt };
  assert.equal((await post("contribute", { ...doc, track_key: trackB })).status, 409);
  const race = await Promise.all([doc, { ...doc, client_tag: "2".repeat(64) }]
    .map((payload) => post("contribute", payload)));
  assert.deepEqual(race.map((r) => r.status).sort(), [200, 409]);
  const owner = race[0].ok ? doc : { ...doc, client_tag: "2".repeat(64) };
  assert.equal((await post("contribute", owner)).status, 200);
  assert.equal((await post("contribute", { ...owner, sequence_key: "f".repeat(64) })).status, 409);
  assert.equal(count("game_song_votes"), 1);
  const fresh = await issue();
  now += 300000;
  assert.equal((await post("contribute", { ...doc, receipt: fresh })).status, 409);
  await worker.scheduled({}, env);
  assert.equal(count("game_song_receipts"), 0);
  assert.equal(count("game_song_votes"), 1);
});

test("lookup needs two clients and two-thirds agreement, follows the current catalog, and scopes withdrawals", async (t) => {
  const { vote, lookup, sql, count, post, issue } = setup(t);
  const none = { ok: true, song: null };
  const song = { track_key: trackA, submission_id: "101", title: "Song 1", artist: "Porter" };
  const first = await vote("1");
  await vote("1");
  assert.equal(count("game_song_votes"), 1);
  assert.deepEqual(await lookup(), none);
  assert.notEqual(sql.prepare("SELECT client_hash FROM game_song_votes").get().client_hash, first.client_tag);
  await vote("2");
  await vote("3", trackB);
  assert.deepEqual(await lookup(), { ok: true, song });
  await vote("4", trackB);
  assert.deepEqual(await lookup(), none);
  await vote("1", trackB);
  assert.equal((await post("contribute", first)).status, 200);
  assert.equal((await lookup()).song.track_key, trackB);
  const { receipt, ...forget } = first;
  assert.deepEqual(await (await post("forget", forget)).json(), { ok: true });
  assert.equal(count("game_song_votes"), 4); // old withdrawal cannot remove a corrected vote
  const corrected = await vote("1");
  for (let i = 0; i < 2; i++) assert.equal((await post("forget", forget)).status, 200);
  assert.equal((await post("contribute", corrected)).status, 200);
  assert.equal(count("game_song_votes"), 3);
  await vote("1");
  const pending = await issue(trackB);
  sql.prepare("INSERT INTO revoked_tracks(track_key, revoked_at) VALUES (?, 'today')").run(trackB);
  assert.equal(await issue(trackB), undefined);
  assert.equal((await post("contribute", { ...first, receipt: pending, track_key: trackB })).status, 409);
  sql.exec("UPDATE music_reference_tracks SET title = 'New' WHERE track_id = 1");
  assert.deepEqual(await lookup(), { ok: true, song: { ...song, title: "New" } });
  sql.exec("DELETE FROM music_reference_tracks WHERE track_id = 1");
  assert.deepEqual(await lookup(), none);
});

test("a failed receipt claim rolls back the vote and permits a retry", async (t) => {
  const { sql, count, post, issue } = setup(t);
  const doc = { sequence_key, client_tag: "1".repeat(64), track_key: trackA, receipt: await issue() };
  sql.exec(`CREATE TRIGGER fail_claim BEFORE UPDATE ON game_song_receipts
    BEGIN SELECT RAISE(ABORT, 'test'); END;`);
  assert.equal((await post("contribute", doc)).status, 503);
  assert.equal(count("game_song_votes"), 0);
  sql.exec("DROP TRIGGER fail_claim");
  assert.equal((await post("contribute", doc)).status, 200);
  assert.equal(count("game_song_votes"), 1);
});

test("routes reject noncanonical fields, excess data, and over-limit requests", async (t) => {
  const { post, env } = setup(t);
  const valid = { sequence_key, track_key: trackA, client_tag: "1".repeat(64), receipt: "0".repeat(64) };
  for (const key of Object.keys(valid)) {
    for (const value of [undefined, null, "a".repeat(63), "A".repeat(64), "z".repeat(64), [sequence_key]]) {
      assert.equal((await post("contribute", { ...valid, [key]: value })).status, 400);
    }
  }
  assert.equal((await post("contribute", { ...valid, title: "Injected" })).status, 400);
  assert.equal((await post("forget", valid)).status, 400);
  assert.equal((await post("lookup", { sequence_key, user: "private" })).status, 400);
  assert.equal((await post("lookup", " ".repeat(1025))).status, 413);
  assert.equal((await post("lookup", "{")).status, 400);
  assert.equal((await post("lookup", undefined, "GET")).status, 405);
  assert.equal((await post("other", {})).status, 404);
  env.LEARNING_RATE_LIMITER.limit = env.LIVE_READ_LIMITER.limit = () => ({ success: false });
  for (const route of ["lookup", "contribute", "forget"]) {
    assert.equal((await post(route, {})).status, 429);
  }
});

test("the additive migration is repeatable and a lookup miss uses indexed searches", async (t) => {
  const { sql, lookup, plan } = setup(t);
  const migration = readFileSync(new URL("../schema-game-songs.sql", import.meta.url), "utf8");
  const schema = readFileSync(new URL("../schema.sql", import.meta.url), "utf8");
  assert.ok(schema.replaceAll("\r", "").includes(migration.trim().replaceAll("\r", "")));
  sql.exec("DROP TABLE game_song_receipts; DROP TABLE game_song_votes;");
  sql.exec(migration);
  sql.exec(migration);
  assert.deepEqual(await lookup(), { ok: true, song: null });
  const searches = plan().join("\n");
  assert.match(searches, /SEARCH v .*sequence_key=\?/);
  assert.match(searches, /SEARCH t .*track_key=\?/);
  assert.doesNotMatch(searches, /SCAN [vt]\b/);
});
