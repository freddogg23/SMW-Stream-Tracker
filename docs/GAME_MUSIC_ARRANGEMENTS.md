# Alternate arrangements in game music

The Windows app checks the active local game once in the background, alongside its regular catalog lookup. Preindexed games reuse their existing fingerprints. When necessary the worker revalidates the original music data in memory. There is no per-game download, folder-wide scan at startup, or extra network request. Switching ROMs invalidates the previous result. A changed online catalog also triggers a new check.

The app prefers exact matches, known SMW songs and verified legacy music banks. It skips ambiguous keys. Only a validated full score can reach the alternate-arrangement matcher. It compares sampled, unordered hashes of patterns across channels. The candidate needs at least two independent parts and a clear lead over other submissions. A link opens the available arrangement, which can have different instrumentation from the game. Alternate matches are estimates. They do not train the audio matcher. Unreadable scores and uncertain matches continue through normal audio identification if enabled.

## Refreshing the packaged search table

Run from the project root with a current compressed game music catalog and an authorized local archive cache. The optional local game library adds only full-score fingerprints already present under a unique submission in the catalog.

```powershell
python release_tools/build_arrangement_index.py --archives .\archive-cache --catalog .\titles.json.gz --library .\games --output music_index/arrangements-v1.bin
python release_tools/build_music_patterns.py --archives .\archive-cache --catalog .\titles.json.gz --library .\games --output music_index/patterns-v1.json.gz --review build/proposed-game-music.json
python -m unittest tests.test_music_arrangements tests.test_music_candidates tests.test_arrangement_routing
python -m unittest tests.test_music_patterns tests.test_music_verified tests.test_music_credits
```

The builder reads local files in place without downloading music or extracting archives to disk. The packaged table contains catalog keys, numeric submission IDs, channel counts and sampled hashes. It has no titles, game names, ROM paths, audio, or playable scores. The app obtains the title from the online catalog and checks that its submission ID still matches. New exact online matches can appear on catalog refresh. Adding new comparison references requires rebuilding the table for a later app build.

Compare against the previous release on a representative library. Also test known scores with their primary lookup bypassed, including close alternatives, and inspect cross-submission disagreements. Report coverage counts separately from recognition accuracy on unseen songs.

## Whole parts and credits

The second table uses whole-part hashes. It checks channel-independent transposition, then a version that tolerates timing changes. Distinct substantial parts are required. It also includes exact full-score fingerprints for original SMW themes. It stores original theme labels from the built-in SMW list and verifies custom song references against the current catalog. [Revision-specific credits](GAME_MUSIC_CREDITS.md) can narrow candidates when there is already substantial musical evidence.

Only the background reader processes additional setup commands. Its bounds come from the [AddmusicKFF command reference](https://github.com/KungFuFurby/AddMusicKFF/blob/master/readme_files/hex_command_reference.html#L748-L856) and [compiler parameter handling](https://github.com/KungFuFurby/AddMusicKFF/blob/master/src/AddmusicK/Music.cpp#L1745-L1835). The existing cache and the primary catalog keep their original fingerprint rules.

Compare the proposed game music file against the previous release before merging any entries into the [reviewed catalog](../release_tools/verified_music.md). Exclude already identified slots. The build tool omits approximate pattern guesses and pitch-effect skips from its proposals. Use only full scores confirmed across all observed copies. The reviewed file is a separate input so rebuilding comparison tables cannot silently publish candidates.
