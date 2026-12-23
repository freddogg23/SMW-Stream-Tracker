// Opt-in Twitch channel snapshots. No client timestamps or channel claims.
const FRESH_MS = 55_000;
const HISTORY_MS = 120_000 + FRESH_MS;
const MAX_BYTES = 4096;
const LOGIN = /^[a-z0-9_]{1,25}$/i;
const STOCK_PREFIX = "Super Mario World - ";
const identities = new Map();

function fields(value, ...keys) {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    && Object.keys(value).length === keys.length
    && keys.every((key) => Object.hasOwn(value, key));
}

function label(value) {
  if (typeof value !== "string" || !value.trim() || [...value].length > 160) return false;
  // Allow song names like Gold/Silver, never clickable URLs or file references.
  return !/[\p{Cc}\p{Cf}\\]|(?:^|\s)(?:\.{0,2}|~|[a-z]:)\/|\/\/|www\.|\b\w+\.(?:com|net|org|tv|gg|io|co|sfc|smc|zip|spc)\b|(?:https?|file|mailto|data|javascript):/iu.test(value);
}

function integer(value, max) {
  return Number.isSafeInteger(value) && value >= 0 && value <= max;
}

function validSong(song) {
  if (song === null) return true;
  if (fields(song, "title", "stock")) {
    return song.stock === true && label(song.title) && song.title.startsWith(STOCK_PREFIX)
      && song.title.slice(STOCK_PREFIX.length).trim().length > 0;
  }
  return fields(song, "title", "submission_id") && label(song.title)
    && typeof song.submission_id === "string" && /^[1-9]\d{0,11}$/.test(song.submission_id);
}

function valid(document) {
  const paused = fields(document, "session", "sequence", "state", "pause")
    && document.pause === true && document.state === null;
  if ((!paused && !fields(document, "session", "sequence", "state"))
      || typeof document.session !== "string" || !/^[a-f0-9]{32}$/i.test(document.session)
      || !integer(document.sequence, Number.MAX_SAFE_INTEGER)) return false;
  const state = document.state;
  if (state === null) return true;
  const keys = ["hack", "rom", "level", "room", "slot", "song"];
  // Only one screen flag may be present. The exact field check also
  // rejects false or non-boolean flags and any unrelated metadata.
  if (state.overworld === true) keys.push("overworld");
  else if (state.title_screen === true) keys.push("title_screen");
  if (!fields(state, ...keys)) return false;
  const { hack, rom, level, room, slot, song } = state;
  return label(hack) && typeof rom === "string" && /^[a-f0-9]{16}$/i.test(rom)
    && integer(level, 511) && integer(room, 65535) && integer(slot, 255)
    && (!(state.overworld || state.title_screen)
        || (level === 0 && room === 0 && slot >= 1 && slot <= 254))
    && validSong(song);
}

async function readPublish(request) {
  if (!request.body || Number(request.headers.get("content-length")) > MAX_BYTES) return null;
  const reader = request.body.getReader();
  const bytes = new Uint8Array(MAX_BYTES);
  let length = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    if (length + value.length > MAX_BYTES) {
      await reader.cancel();
      return null;
    }
    bytes.set(value, length);
    length += value.length;
  }
  try {
    const doc = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes.subarray(0, length)));
    return valid(doc) ? doc : null;
  } catch {
    return null;
  }
}

async function twitchLogin(request, clientId) {
  const auth = request.headers.get("authorization") || "";
  if (!/^Bearer [a-z0-9._~-]{1,512}$/i.test(auth)) return null;
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(auth));
  const key = clientId + ":" + Array.from(new Uint8Array(digest)).join(".");
  const cached = identities.get(key);
  if (cached?.until > Date.now()) return cached.login;
  identities.delete(key);
  const response = await fetch("https://id.twitch.tv/oauth2/validate", {
    headers: { Authorization: auth }, redirect: "error", signal: AbortSignal.timeout(5000),
  });
  if (response.status === 401) return null;
  if (!response.ok) throw new Error("Twitch validation unavailable.");
  const data = await response.json();
  if (data.client_id !== clientId || typeof data.login !== "string" || !LOGIN.test(data.login)
      || typeof data.user_id !== "string" || !/^[1-9]\d*$/.test(data.user_id)
      || !Number.isInteger(data.expires_in) || data.expires_in <= 0) return null;
  const login = data.login.toLowerCase();
  if (identities.size >= 512) identities.delete(identities.keys().next().value);
  identities.set(key, { login, until: Date.now() + 1000 * Math.min(data.expires_in, 60) });
  return login;
}

async function publish(db, channel, doc) {
  const now = Date.now();
  const session = doc.session.toLowerCase();
  const active = doc.state === null && !doc.pause ? 0 : 1;
  // One atomic D1 batch. A previously seen session cannot replace its
  // successor. A stop arriving before its first heartbeat leaves a marker.
  // A stop retry after a lost response is safe if the channel is still off.
  const statements = [
    db.prepare(
      "UPDATE live_sessions SET active=0, updated_ms=? WHERE channel=? AND active=1 AND ?=1 " +
      "AND NOT EXISTS (SELECT 1 FROM live_sessions WHERE channel=? AND session=?)"
    ).bind(now, channel, active, channel, session),
    db.prepare(
      "DELETE FROM live_samples WHERE channel=? AND (sampled_ms < ? OR NOT EXISTS " +
      "(SELECT 1 FROM live_sessions WHERE channel=? AND active=1 AND updated_ms > ?))"
    ).bind(channel, now - HISTORY_MS, channel, now - FRESH_MS),
    db.prepare(
      "INSERT INTO live_sessions(channel,session,sequence,updated_ms,active) VALUES(?,?,?,?,?) " +
      "ON CONFLICT(channel,session) DO UPDATE SET sequence=excluded.sequence, " +
      "updated_ms=MAX(updated_ms,excluded.updated_ms), active=excluded.active " +
      "WHERE (active=1 AND excluded.sequence > sequence) OR " +
      "(active=0 AND excluded.active=0 AND excluded.sequence >= sequence AND NOT EXISTS " +
      "(SELECT 1 FROM live_sessions WHERE channel=? AND active=1)) RETURNING sequence"
    ).bind(channel, session, doc.sequence, now, active, channel),
  ];
  if (active) {
    statements.push(db.prepare(
      "INSERT OR IGNORE INTO live_samples(channel,session,sampled_ms,sequence,state) " +
      "SELECT channel,session,updated_ms,sequence,? FROM live_sessions " +
      "WHERE channel=? AND session=? AND active=1 AND sequence=?"
    ).bind(JSON.stringify(doc.state), channel, session, doc.sequence));
  } else {
    statements.push(db.prepare(
      "DELETE FROM live_samples WHERE channel=? AND session=? AND NOT EXISTS " +
      "(SELECT 1 FROM live_sessions WHERE channel=? AND active=1)"
    ).bind(channel, session, channel));
  }
  const results = await db.batch(statements);
  return results[2].results.length > 0;
}

export async function pruneLive(db) {
  const now = Date.now();
  await db.batch([
    db.prepare("DELETE FROM live_samples WHERE sampled_ms < ?").bind(now - HISTORY_MS),
    db.prepare("DELETE FROM live_sessions WHERE updated_ms < ?").bind(now - 86_400_000),
  ]);
}

async function readChannel(db, channel, delay) {
  const now = Date.now();
  const sample = await db.prepare(
    "SELECT s.sampled_ms,s.state FROM live_sessions a JOIN live_samples s " +
    "ON a.channel=s.channel AND a.session=s.session " +
    "WHERE a.channel=? AND a.active=1 AND a.updated_ms > ? " +
    "AND s.sampled_ms <= ? AND s.sampled_ms > ? " +
    "ORDER BY s.sampled_ms DESC,s.sequence DESC LIMIT 1"
  ).bind(channel, now - FRESH_MS, now - delay, now - delay - FRESH_MS).first();
  return {
    ok: true, channel,
    state: sample ? JSON.parse(sample.state) : null,
    age_seconds: sample ? Math.floor((now - sample.sampled_ms) / 1000) : 0,
  };
}

export async function handleLive(request, url, env, json) {
  const fail = (status, error) => json({ ok: false, error }, status);
  const clientId = env.TWITCH_CLIENT_ID?.trim();
  if (!clientId) return fail(503, "Live sharing is disabled.");
  const ip = request.headers.get("cf-connecting-ip") || "unknown";
  const limited = () => fail(429, "Too many live requests.");
  if (request.method === "GET") {
    if (!(await env.LIVE_READ_LIMITER.limit({ key: ip })).success) return limited();
    if (url.pathname === "/v1/live/config") return json({ client_id: clientId });
    const channel = url.pathname.match(/^\/v1\/live\/channel\/([a-z0-9_]{1,25})$/i)?.[1];
    if (!channel) return fail(404, "Channel route not found.");
    const delay = url.searchParams.get("delay") ?? "0";
    if (!/^\d{1,3}$/.test(delay) || Number(delay) > 120) return fail(400, "Invalid delay.");
    return json(await readChannel(env.DB, channel.toLowerCase(), Number(delay) * 1000));
  }
  if (request.method !== "POST" || url.pathname !== "/v1/live/publish") {
    return fail(404, "Live route not found.");
  }
  const allow = async (key) => (await env.LEARNING_RATE_LIMITER.limit({ key })).success;
  const doc = await readPublish(request);
  const kind = doc?.state === null && !doc.pause ? "stop" : "publish";
  if (!await allow("live:" + kind + ":ip:" + ip)) return limited();
  if (!doc) return fail(400, "Invalid live snapshot.");
  let channel;
  try {
    channel = await twitchLogin(request, clientId);
  } catch {
    return fail(503, "Twitch validation unavailable.");
  }
  if (!channel) return fail(401, "Twitch sign-in required.");
  if (!await allow("live:" + kind + ":channel:" + channel)) return limited();
  if (!await publish(env.DB, channel, doc)) return fail(409, "Stale live session or sequence.");
  return json({ ok: true, channel });
}
