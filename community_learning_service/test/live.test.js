import test from "node:test";
import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import { readFileSync } from "node:fs";
import worker from "../src/index.js";

const state = {
  hack: "Test world", rom: "abcdef0123456789", level: 511, room: 65535, slot: 255,
  song: { title: "Pokémon Gold/Silver", submission_id: "1234" },
};
const initial = { session: "a".repeat(32), sequence: 1, state };

function setup(t) {
  const sql = new DatabaseSync(":memory:");
  t.after(() => sql.close());
  sql.exec(readFileSync(new URL("../schema.sql", import.meta.url), "utf8"));
  const DB = {
    prepare: (text) => ({
      bind: (...args) => ({
        first: () => sql.prepare(text).get(...args),
        all: () => ({ results: sql.prepare(text).all(...args) }),
      }),
    }),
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
    DB, TWITCH_CLIENT_ID: "myapp",
    LIVE_READ_LIMITER: { limit: allow }, LEARNING_RATE_LIMITER: { limit: allow },
  };
  const id = { client_id: "myapp", user_id: "17", login: "Player_1", expires_in: 3600 };
  const twitch = t.mock.method(globalThis, "fetch", async () => Response.json(id));
  let now = 1710000000000;
  t.mock.method(Date, "now", () => now);
  const advance = (seconds) => { now += seconds * 1000; };
  const call = (path, options) => worker.fetch(new Request("https://test.invalid/v1/live/" + path, options), env);
  const post = (changes = {}, token = "test-" + t.name.length + crypto.randomUUID()) => call("publish", {
    method: "POST", headers: { Authorization: "Bearer " + token },
    body: JSON.stringify({ ...initial, ...changes }),
  });
  const read = async (delay = 0) => (await call("channel/PLAYER_1?delay=" + delay)).json();
  return { env, call, post, read, advance, sql, twitch, id };
}

test("publishing requires the configured Twitch app and user identity", async (t) => {
  const { env, call, post, twitch, id } = setup(t);
  assert.deepEqual(await (await call("config")).json(), { client_id: "myapp" });
  assert.equal((await post({}, "")).status, 401);
  assert.equal((await post({ channel: "spoof" })).status, 400);
  assert.equal(twitch.mock.callCount(), 0);
  for (const bad of [{ client_id: "foreign" }, { user_id: undefined }, { login: "" }, { expires_in: 0 }]) {
    twitch.mock.mockImplementationOnce(async () => Response.json({ ...id, ...bad }));
    assert.equal((await post()).status, 401);
  }
  twitch.mock.mockImplementationOnce(async () => new Response(null, { status: 401 }));
  assert.equal((await post()).status, 401);
  twitch.mock.mockImplementationOnce(async () => new Response(null, { status: 503 }));
  assert.equal((await post()).status, 503);
  delete env.TWITCH_CLIENT_ID;
  assert.equal((await call("config")).status, 503);
  assert.equal((await post()).status, 503);
});

test("cached validation, heartbeat, delay and expiry use server time", async (t) => {
  const { post, read, advance, twitch } = setup(t);
  const send = (changes) => post(changes, "one-token");
  assert.deepEqual(await (await send({})).json(), { ok: true, channel: "player_1" });
  const [url, opts] = twitch.mock.calls[0].arguments;
  assert.equal(url, "https://id.twitch.tv/oauth2/validate");
  assert.equal(opts.headers.Authorization, "Bearer one-token");
  assert.equal((await read(1)).state, null);
  const next = { ...state, song: null };
  for (let i = 1; i <= 6; i++) {
    advance(20);
    assert.equal((await send({ sequence: i + 1, state: next })).status, 200);
  }
  assert.equal(twitch.mock.callCount(), 3);
  assert.deepEqual(await read(120), { ok: true, channel: "player_1", state, age_seconds: 120 });
  assert.deepEqual((await read()).state, next);
  advance(55);
  assert.deepEqual(await read(120), { ok: true, channel: "player_1", state: null, age_seconds: 0 });
  await send({ sequence: 8 });
  assert.equal((await read(120)).state, null);
});

test("map music stays distinct from level zero for current and delayed viewers", async (t) => {
  const { post, read, advance, twitch } = setup(t);
  const level = { ...state, level: 0, room: 0, slot: 1 };
  const map = { ...level, overworld: true };
  for (const change of [
    { overworld: false }, { overworld: 1 }, { overworld: "true" }, { room: 1 }, { level: 1 },
    { slot: 0 }, { slot: 255 }, { slot: "2" }, { path: "private" },
  ]) assert.equal((await post({ state: { ...map, ...change } })).status, 400);
  assert.equal(twitch.mock.callCount(), 0);
  assert.equal((await post({ state: level })).status, 200);
  advance(5);
  assert.equal((await post({ state: map, sequence: 2 })).status, 200);
  assert.deepEqual((await read()).state, map);
  assert.deepEqual((await read(5)).state, level);
  advance(5);
  const next = { ...map, slot: 254, song: null };
  assert.equal((await post({ state: next, sequence: 3 })).status, 200);
  assert.deepEqual((await read()).state, next);
  advance(5);
  assert.equal((await post({ sequence: 4 })).status, 200);
  assert.deepEqual((await read()).state, state);
  assert.deepEqual((await read(10)).state, map);
});

test("title screen music remains distinct from the map and level zero", async (t) => {
  const { post, read, advance, twitch } = setup(t);
  const level = { ...state, level: 0, room: 0, slot: 21 };
  const title = { ...level, title_screen: true };
  for (const change of [
    { title_screen: 1 }, { title_screen: false }, { title_screen: "true" },
    { overworld: true }, { overworld: false }, { level: 2 }, { room: 1 },
    { slot: 0 }, { slot: 255 }, { path: "private" },
  ]) assert.equal((await post({ state: { ...title, ...change } })).status, 400);
  assert.equal(twitch.mock.callCount(), 0);

  const timeline = [
    { ...title, song: null },
    { ...title, song: { title: "Super Mario World - Title", stock: true } },
    title,
    { ...level, overworld: true },
    level,
  ];
  for (const [index, snapshot] of timeline.entries()) {
    advance(5);
    assert.equal((await post({ state: snapshot, sequence: index + 1 })).status, 200);
    assert.deepEqual((await read()).state, snapshot);
    if (index > 0) assert.deepEqual((await read(5)).state, timeline[index - 1]);
  }
});

test("stock songs on levels and maps have a title without a submission ID", async (t) => {
  const { post, read, advance, twitch } = setup(t);
  const song = { title: "Super Mario World - Yoshi's Island", stock: true };
  const level = { ...state, slot: 12, song };
  const map = { ...level, level: 0, room: 0, overworld: true };
  for (const change of [
    { stock: false }, { stock: 1 }, { stock: "true" }, { stock: null }, { title: 1 },
    { submission_id: "123" }, { url: "link" }, { title: "Custom" },
    { title: "Super Mario World -   " }, { title: "Super Mario World -x" },
    { title: "Super Mario World - C:/private/file" }, { title: "Super Mario World - https://example.net" },
  ]) assert.equal((await post({ state: { ...level, song: { ...song, ...change } } })).status, 400);
  assert.equal(twitch.mock.callCount(), 0);
  assert.equal((await post({ state: level })).status, 200);
  advance(5);
  assert.equal((await post({ state: map, sequence: 2 })).status, 200);
  advance(5);
  assert.equal((await post({ sequence: 3 })).status, 200);
  assert.deepEqual((await read()).state, state);
  assert.deepEqual((await read(5)).state, map);
  assert.deepEqual((await read(10)).state, level);
});

test("a temporary pause preserves the delayed timeline until explicit stop", async (t) => {
  const { post, read, advance } = setup(t);
  assert.equal((await post({ pause: true })).status, 400);
  assert.equal((await post()).status, 200);
  advance(20);
  assert.equal((await post({ sequence: 2, state: null, pause: true })).status, 200);
  assert.equal((await read()).state, null);
  assert.deepEqual((await read(20)).state, state);
  advance(20);
  assert.equal((await post({ sequence: 3 })).status, 200);
  assert.deepEqual((await read()).state, state);
  assert.equal((await read(20)).state, null);
  assert.deepEqual((await read(40)).state, state);
  assert.equal((await post({ sequence: 4, state: null })).status, 200);
  assert.equal((await read(40)).state, null);
});

test("replays, stale stops and superseded sessions cannot change a channel", async (t) => {
  const { post, read, advance, sql } = setup(t);
  const newer = { session: "b".repeat(32), state: { ...state, level: 42 } };
  await post();
  advance(5);
  assert.equal((await post({ state: null })).status, 409);
  await post(newer);
  assert.equal((await read(5)).state, null);
  assert.equal((await post({ sequence: 100 })).status, 409);
  assert.equal((await post({ sequence: 101, state: null })).status, 409);
  assert.deepEqual((await read()).state, newer.state);
  advance(5);
  assert.equal((await post({ ...newer, state: null, sequence: 2 })).status, 200);
  assert.equal((await post({ ...newer, state: null, sequence: 3 })).status, 200);
  assert.equal(sql.prepare("SELECT count(*) n FROM live_samples").get().n, 0);
  assert.equal((await read(5)).state, null);
  assert.equal((await post({ ...newer, sequence: 4 })).status, 409);
});

test("stop before first publish and scheduled retention cleanup", async (t) => {
  const { post, advance, sql, env } = setup(t);
  await post({ state: null, sequence: 2 });
  assert.equal((await post()).status, 409);
  await post({ session: "b".repeat(32) });
  advance(180);
  await worker.scheduled({}, env);
  assert.equal(sql.prepare("SELECT count(*) n FROM live_samples").get().n, 0);
  assert.equal(sql.prepare("SELECT count(*) n FROM live_sessions").get().n, 2);
  advance(86400);
  await worker.scheduled({}, env);
  assert.equal(sql.prepare("SELECT count(*) n FROM live_sessions").get().n, 0);
});

test("rejects invalid fields and oversized requests before validating Twitch", async (t) => {
  const { call, post, twitch } = setup(t);
  for (const change of [
    { room: -1 }, { level: "1" }, { slot: 256 }, { rom: "short" }, { hack: "a".repeat(5000) },
    { hack: "C:\\games\\game.sfc" }, { hack: "/tmp/game" }, { hack: "https://example.net" },
    { song: { ...state.song, link: "bad" } }, { song: { ...state.song, submission_id: "x" } },
  ]) assert.equal((await post({ state: { ...state, ...change } })).status, 400);
  assert.equal((await post({ sequence: -1 })).status, 400);
  assert.equal((await post({ session: "not-hex" })).status, 400);
  assert.equal(twitch.mock.callCount(), 0);
  assert.equal((await call("channel/player?delay=121")).status, 400);
  assert.equal((await call("channel/player?delay=-1")).status, 400);
});

test("read, publish and stop budgets are separate", async (t) => {
  const { env, call, post } = setup(t);
  env.LIVE_READ_LIMITER.limit = () => ({ success: false });
  assert.equal((await call("channel/player")).status, 429);
  assert.equal((await post()).status, 200);
  env.LEARNING_RATE_LIMITER.limit = ({ key }) => ({ success: key.startsWith("live:stop:") });
  assert.equal((await post({ sequence: 2 })).status, 429);
  assert.equal((await post({ sequence: 3, state: null })).status, 200);
});
