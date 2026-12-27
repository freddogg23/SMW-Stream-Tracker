# Music credits for a specific game revision

The tracker uses a game's credits only to distinguish between close musical matches. It needs a verified score, two or more strong contenders for the same work and one credited submission among them. It leaves unrelated songs and generic soundtrack collections unresolved. A listening link can point to a different arrangement of the same work.

## New downloads

After applying a patch, the download worker can read short text documents in the original ZIP. It checks links to SMW Central submissions and never follows them. It skips archives with multiple patches or no BPS target checksum. The patch checksum, expected target length and target checksum must agree with the completed game.

The local cache holds a SHA-256 digest of the game without any copier header and candidate submission numbers. Music links are checked against the active song catalog when used. Renaming a file leaves its credits intact. Changing the game data requires a fresh match. Missing or unusable credits do not prevent a download.

## Refreshing the bundled table

Use a local patch ZIP cache, its matching game library and the compressed game music catalog. Repeat the archives argument for additional caches.

```powershell
python release_tools/build_music_credits.py --archives .\downloads --library .\games --catalog .\titles.json.gz --output music_index/credits-v1.json.gz
python -m unittest tests.test_music_credits
```

The builder drops unverified submission numbers and conflicting revisions. The output includes only normalized game digests and catalog IDs. It contains no game data, credit text, filenames, user information or recordings. Rebuilding uses no network connection.
