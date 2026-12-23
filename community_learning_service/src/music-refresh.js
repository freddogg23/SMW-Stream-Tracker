// One queue entry for the entire catalog. Only the authenticated updater can
// claim a scan. A button click cannot select an upstream URL, task or schedule.
const HOUR = 3600;
const COOLDOWN = 6 * HOUR;
const DAY = 24 * HOUR;
const LEASE = 2 * HOUR; // Longer than the maximum duration of the build job.
const seconds = () => Math.floor(Date.now() / 1000);
const iso = (value) => value ? new Date(value * 1000).toISOString() : "";

export async function refreshStatus(db, now = seconds()) {
  const row = await db.prepare(
    "SELECT requested, started, finished, succeeded, result FROM music_refresh WHERE id=1",
  ).first();
  if (!row) throw new Error("Missing shared music check state.");
  const anchor = Math.max(row.started, row.finished);
  const manual = anchor ? anchor + COOLDOWN : 0;
  const automatic = row.started ? row.started + DAY : now;
  let state = "idle";
  if (row.requested) state = "queued";
  else if (row.result === "running" && now < row.started + LEASE) state = "running";
  else if (row.result === "failed" || row.result === "running") state = "failed";
  else if (now < manual) state = "cooldown";
  return {
    refresh_state: state,
    last_checked_at: iso(row.succeeded),
    next_check_at: iso(automatic),
    manual_available_at: iso(manual),
  };
}

export async function requestRefresh(db, now = seconds()) {
  // Atomic compare-and-set. Clicks during cooldown never schedule extra work
  // for later. The six-hour limit also covers crashes and unchanged results.
  await db.prepare(
    `UPDATE music_refresh SET requested = ?
       WHERE id=1 AND requested=0 AND max(started, finished) <= ?`,
  ).bind(now, now - COOLDOWN).run();
}

export async function updateRefresh(db, document, json, now = seconds()) {
  const run = document?.run_id;
  if (typeof run !== "string" || !/^\d{1,24}-\d{1,8}$/.test(run)) {
    return json({ ok: false, error: "Invalid update run." }, 400);
  }
  if (document.operation === "claim") {
    // Scheduler wake-ups take no action unless a manual request is pending or
    // a day has elapsed since the last scan. One winner across all runners.
    const result = await db.prepare(
      `UPDATE music_refresh
          SET requested=0, started=?, run_id=?, result='running'
        WHERE id=1 AND run_id<>? AND max(started, finished) <= ?
          AND (requested>0 OR started <= ?)`,
    ).bind(now, run, run, now - COOLDOWN, now - DAY).run();
    return json({ ok: true, claimed: result.meta.changes === 1 });
  }
  if (document.operation === "finish" && typeof document.success === "boolean") {
    // Never let a delayed callback overwrite another run's result. A retry
    // after a lost reply is safe and must not move the cooldown forward.
    const outcome = document.success ? "ok" : "failed";
    const result = await db.prepare(
      `UPDATE music_refresh
          SET finished=?, result=?, succeeded=CASE WHEN ?='ok' THEN ? ELSE succeeded END
        WHERE id=1 AND run_id=? AND result='running' AND started>?`,
    ).bind(now, outcome, outcome, now, run, now - LEASE).run();
    if (result.meta.changes !== 1) {
      const same = await db.prepare(
        "SELECT id FROM music_refresh WHERE id=1 AND run_id=? AND result=?",
      ).bind(run, outcome).first();
      if (!same) return json({ ok: false, error: "Update run is no longer active." }, 409);
    }
    return json({ ok: true });
  }
  return json({ ok: false, error: "Unknown update operation or outcome." }, 400);
}
