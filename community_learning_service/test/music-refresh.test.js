import test from "node:test";
import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import { readFileSync } from "node:fs";
import worker from "../src/index.js";
import { refreshStatus, requestRefresh, updateRefresh } from "../src/music-refresh.js";

const HOUR = 3600;
const start = 1742101200;
const iso = t => new Date(1000 * t).toISOString();
function database(t) {
  const sql = new DatabaseSync(":memory:");
  t.after(() => sql.close());
  sql.exec(readFileSync(new URL("../schema.sql", import.meta.url), "utf8"));
  const migrate = () => sql.exec(readFileSync(new URL("../schema-music-refresh.sql", import.meta.url), "utf8"));
  migrate();
  function prepare(text, args = []) {
    return {
      bind: (...values) => prepare(text, values),
      first: async () => sql.prepare(text).get(...args),
      run: async () => ({ meta: sql.prepare(text).run(...args) }),
      all: async () => ({ results: sql.prepare(text).all(...args) }),
    };
  }
  const db = { prepare };
  const send = (doc, now) => updateRefresh(db, doc, (body, code = 200) => ({...body, code}), now);
  const claim = (id, now) => send({ operation: "claim", run_id: id + "-1" }, now);
  const finish = (id, now, success = true) => send({ operation: "finish", run_id: id + "-1", success }, now);
  return { db, sql, migrate, claim, finish };
}

test("automatic check after a day, including scans with no new submissions", async t => {
  const { db, migrate, claim, finish } = database(t);
  assert.equal((await claim(101, start)).claimed, true);
  assert.equal((await refreshStatus(db, start + 30)).refresh_state, "running");
  await finish(101, start + 90);
  migrate();
  const status = await refreshStatus(db, start + 100);
  assert.equal(status.last_checked_at, iso(start + 90));
  assert.equal(status.next_check_at, iso(start + 24 * HOUR));
  assert.equal(status.manual_available_at, iso(start + 90 + 6 * HOUR));
  assert.equal(status.refresh_state, "cooldown");
  assert.equal((await claim(102, start + 24 * HOUR - 1)).claimed, false);
  assert.equal((await claim(103, start + 24 * HOUR)).claimed, true);
  assert.equal((await claim(103, start + 24 * HOUR)).claimed, false);
});

test("concurrent requests and runners share one slot, including the exact cooldown boundary", async t => {
  const { db, sql, claim, finish } = database(t);
  await claim(1, start);
  await finish(1, start + 60);
  const eligible = start + 60 + 6 * HOUR;
  await requestRefresh(db, eligible - 1);
  assert.equal((await claim(2, eligible)).claimed, false);
  await Promise.all(Array.from({length: 50}, () => requestRefresh(db, eligible)));
  assert.equal((await refreshStatus(db, eligible)).refresh_state, "queued");
  const attempts = await Promise.all(Array.from({length: 30}, (_, i) => claim(10+i, eligible+5)));
  assert.equal(attempts.filter(x => x.claimed).length, 1);
  const winning = attempts.findIndex(x => x.claimed) + 10;
  await requestRefresh(db, eligible + 7);
  assert.equal(sql.prepare("SELECT requested FROM music_refresh").get().requested, 0);
  assert.equal((await finish(1, eligible+10)).code, 409);
  assert.equal((await finish(winning, eligible+30)).code, 200);
  assert.equal((await finish(winning, eligible+40)).code, 200);
  assert.equal((await refreshStatus(db, eligible+45)).last_checked_at, iso(eligible+30));
  assert.equal((await claim(501, start + 24 * HOUR)).claimed, false);
});

test("a failure or lost runner cannot mark the catalog current or hold the queue forever", async t => {
  const { db, claim, finish } = database(t);
  await claim(1, start);
  await finish(1, start + 120);
  const later = start + 24 * HOUR;
  await claim(2, later);
  await finish(2, later + 60, false);
  const failed = await refreshStatus(db, later + 100);
  assert.equal(failed.refresh_state, "failed");
  assert.equal(failed.last_checked_at, iso(start + 120));
  await requestRefresh(db, later + 500);
  assert.equal((await claim(3, later + 600)).claimed, false);
  assert.equal((await claim(4, later + 24 * HOUR)).claimed, true);
  assert.equal((await refreshStatus(db, later + 27 * HOUR)).refresh_state, "failed");
  assert.equal((await finish(4, later + 27 * HOUR)).code, 409);
  await requestRefresh(db, later + 31 * HOUR);
  assert.equal((await claim(5, later + 31 * HOUR)).claimed, true);
});

test("desktop reads cannot queue a scan and users cannot control the scheduler", async t => {
  const { db, sql } = database(t);
  sql.exec("INSERT INTO music_catalog_metadata VALUES('track_count','123'),('index_version','20260102030405')");
  const env = { DB: db, MUSIC_CATALOG_UPDATE_TOKEN: "test-only" };
  function call(path, body, admin = false) {
    const headers = { "content-type": "application/json" };
    if (admin) headers.authorization = "Bearer test-only";
    return worker.fetch(new Request("https://test.invalid/v1/" + path, {
      method: body ? "POST" : "GET", headers, body: body ? JSON.stringify(body) : undefined,
    }), env);
  }
  const read = () => call("music/catalog").then(r => r.json());
  const click = body => call("music/catalog/refresh", body);
  const claim = { operation: "claim", run_id: "2345-1" };
  const control = "admin/music/refresh";
  assert.equal((await read()).refresh_state, "idle");
  assert.equal((await call(control, claim)).status, 401);
  assert.equal((await click(claim)).status, 400);
  assert.equal((await click({url:"x".repeat(600)})).status, 413);
  assert.equal((await read()).refresh_state, "idle");
  const queued = await (await click({})).json();
  assert.equal(queued.track_count, "123");
  assert.equal(queued.refresh_state, "queued");
  assert.equal((await call(control, {operation: "claim"}, true)).status, 400);
  assert.equal((await (await call(control, claim, true)).json()).claimed, true);
  assert.equal((await read()).refresh_state, "running");
  assert.equal((await call(control, {...claim, operation:"finish",success:true},true)).status, 200);
  const checked = await (await click({})).json();
  assert.equal(checked.refresh_state, "cooldown");
  assert.ok(checked.last_checked_at);
  assert.equal(checked.cloud_updated_at, "2026-01-02T03:04:05Z");
  assert.equal("run_id" in checked, false);
  env.LEARNING_RATE_LIMITER = {limit: () => ({success:false})};
  assert.equal((await click({})).status, 429);
  assert.equal((await read()).refresh_state, "cooldown");
});
