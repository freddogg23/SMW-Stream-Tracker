# SMW Stream Tracker Community Learning Service

This Cloudflare Worker provides the shared SMW Central music-recognition
catalog and accepts **explicitly confirmed** learning fingerprints. The music
endpoints do not need Twitch credentials. Optional live sharing uses a
separate set of routes and tables. No feature uploads raw audio.

## Community game music

Game clients look up a SHA-256 key derived from the full, pointer-normalized
AddmusicK sequence, falling back to the exact sequence when necessary.
Different games can share results even when their slot numbers differ.
The desktop setting **Share new game matches** defaults to on when no
preference is saved. Existing choices are preserved. Turning it off stops
new contributions while leaving lookups, automatic listening, manual
fingerprint confirmations and Twitch sharing unchanged.

When automatic listening gets an inconclusive result, the desktop waits
briefly before sampling again while the same game music plays.
**Stop Listening** cancels retries for that song.

- `POST /v1/game-music/lookup` takes only `sequence_key`. A title requires
  two distinct client tags and at least two thirds of active votes.
  Only current, unrevoked catalog records supply song metadata.
- When game match sharing is enabled, `POST /v1/music/match` can include
  `want_game_receipt: true`.
  The top result can include a random single-use `game_receipt` for five
  minutes if confidence is at least 85, distance at most 0.15 and at least
  40 frames match. Normal recognition works if receipt storage fails.
- After checking the game and audio source again, the app posts
  `sequence_key`, `client_tag`, `track_key` and `receipt` to
  `/v1/game-music/contribute`. A client has one vote per song.
  A fresh receipt can correct it. Retries cannot revive withdrawn votes.
- `POST /v1/game-music/forget` uses the same fields except the receipt.
  It removes only that client's vote for the specified track.

All fields on the game-music routes are 64 lowercase hexadecimal characters.
Only digests of receipts and sequence-specific client tags are stored.
These tags deduplicate installations. They do not authenticate people.
The receipt verifies a catalog audio match. It cannot prove which game
was playing on the PC. Personal audio matches and ROM matches take priority.

For an existing D1 database apply the additive `schema-game-songs.sql`
before activating the routes. Fresh databases can use `schema.sql`.
Keep both rate limit bindings and the five-minute cleanup schedule.
No Twitch client ID is needed for these routes.

## Opt-in live channel sharing

Live sharing stays disabled until an operator configures the Worker. Apply
the updated `schema.sql` to the existing D1 database before enabling it.
Register a public Twitch desktop app that uses the device authorization flow.
Set the Worker environment variable `TWITCH_CLIENT_ID` to that app's public
client ID. Never put a Twitch client secret or user token into Wrangler
configuration. Deploy with the rate limit bindings and cleanup schedule in
`wrangler.jsonc`. Test staging first with `node --test` on Node 24. The
tests use SQLite in memory and a simulated Twitch endpoint.

- `GET /v1/live/config` returns `{"client_id":"..."}`. Live routes return 503
  when the client ID is absent.
- `POST /v1/live/publish` takes a Twitch user access token in
  `Authorization: Bearer <token>` over HTTPS. The Worker checks the app and
  user through [Twitch token validation](https://dev.twitch.tv/docs/authentication/validate-tokens/).
  Only the verified login determines the channel. Successful validations are
  cached in memory by token digest for at most 60 seconds, bounded by token
  expiry. Never log Authorization headers, request bodies or token responses.
- `GET /v1/live/channel/player_1?delay=20` is public. Delay is an integer
  from 0 through 120 seconds, default 0. The result includes `ok`, `channel`,
  `state` and `age_seconds` since the returned sample. Missing, stopped,
  expired or insufficient history returns null state and age 0. Render labels
  as plain text. Build SMW Central links only from the numeric submission ID.

Example publish body

```json
{
  "session": "1852f72094ad411494ddbe4a50c00211",
  "sequence": 1,
  "state": {
    "hack": "Sample World",
    "rom": "c1c0a2b3456789de",
    "level": 42,
    "room": 53,
    "slot": 7,
    "song": {"title": "Example song", "submission_id": "12345"}
  }
}
```

Use a fresh random 32-hex session ID each time sharing starts. Increase
`sequence` with every update. Send new state on change and every 20 seconds
while sharing. Use null for an unknown song. To pause during a room transition,
send `state: null` with `pause: true` on the same session. This records an
empty sample so delayed playback keeps its timeline. Heartbeat during long
pauses to retain delayed viewing. Send `state: null` without `pause` to stop.
This immediately deletes the session's samples, including delayed playback.
Successful writes return `{"ok":true,"channel":"player_1"}`. Stale writes
return 409. A new session supersedes the last session on that channel.

State is public while sharing, including the 16-hex ROM fingerprint. No
ROM files, filesystem paths, arbitrary URL fields or access tokens belong
in the body. Both labels are limited to 160 characters. Level, room and
slot are nonnegative integers up to 511, 65535 and 255 respectively.
Publication and stop requests have separate quotas of 20 per minute per
IP and channel. Reads have their own quota of 180 per minute per IP.

After 55 seconds without a heartbeat, even delayed viewers see no state.
The Worker keeps up to 175 seconds of snapshots during publishing. Every
five minutes a cleanup job removes older snapshots and session markers
older than a day. Keep cleanup enabled for a final sweep before removing
the Worker configuration. D1 stores the channel, session ID, sequence,
server time and snapshot data, never the OAuth token.

## Music recognition

`POST /v1/music/match` accepts a short sequence of non-reconstructive
Chromaprint values. The service selects rare fingerprint landmarks with an
inverted index, votes for a consistent time offset, then verifies the best
candidates across one continuous timeline. This is the same core architecture
used by Shazam-style recognition: compact landmarks, fast lookup, and temporal
alignment instead of comparing uploaded recordings.

The production catalog contains every rendered SPC preview in the published
SMW Central index. `release_tools/build_cloud_music_catalog.py` turns that
index into a D1 import containing only fingerprints and metadata. The Windows
app keeps the complete local index as an offline fallback and checks for new
or changed submissions every 30 minutes while open.

The scheduled index workflow also calls the authenticated incremental catalog
endpoint after it finds new, changed, or deleted submissions. Only those
tracks' fingerprints and public SMW Central metadata are sent, so routine
cloud refreshes do not rebuild or re-upload the complete catalog.

## Safety model

- Contributions below 78% local confidence are rejected.
- A track is not published until three independent anonymous installations
  confirm it.
- Uploads are rate limited and deduplicated.
- A private admin endpoint can revoke a poisoned or incorrect track.
- The Windows app keeps its local matcher and full SMW Central index as an
  offline fallback.
- Music-match requests contain only unsigned 32-bit fingerprint values; raw
  audio remains on the user's computer.

## Deployment

1. Create a Cloudflare D1 database named
   `smw-stream-tracker-community-learning`.
2. Put its database ID in `wrangler.jsonc`.
3. Apply `schema.sql` to the remote database.
4. Export the published index with `release_tools/build_cloud_music_catalog.py`
   and import the generated SQL into D1.
5. Add strong `ADMIN_TOKEN` and `MUSIC_CATALOG_UPDATE_TOKEN` Worker secrets.
6. Deploy the Worker and copy its HTTPS URL into the Windows app's recognition
   endpoint constant.

Use the same `MUSIC_CATALOG_UPDATE_TOKEN` in GitHub Actions. Existing databases
only need the additive `schema-music-refresh.sql` migration before deploying the
updated Worker. The desktop app does not need any administrative credentials.

## Shared music checks

The app reads `GET /v1/music/catalog` at startup and during identification.
Only **Check Cloud Catalog** sends `POST /v1/music/catalog/refresh` with an
empty JSON object. D1 combines requests into one queue entry and ignores clicks
during a scan or within six hours of its completion.

GitHub Actions checks the queue on a 15-minute schedule. A delayed runner can
start later. Only a successful claim via `POST /v1/admin/music/refresh` starts
the SMW Central job, either for a queued request or 24 hours after the previous
start. Both triggers share one lock. Run the whole workflow when retrying.
The runner reports success even when the scan finds no changes. The service
tracks the last successful check separately from the last catalog change.
If the runner disappears, its lease expires after two hours. The six-hour
cooldown still applies.
