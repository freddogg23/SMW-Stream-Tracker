# Reviewing and staging game music matches

The desktop uses the existing online `SMWCentralSequences.json.gz` download. Its optional `verified` field contains the reviewed game matches from `release_tools/verified_music.json`. Existing clients can continue reading the ordinary `tracks` field. A new game does not trigger a separate download for this feature.

## Approve a match

1. Confirm the title independently and verify that the first fingerprint in the game's sequence key tuple uniquely identifies that song. Check the level, overworld and title screen banks separately. Leave out guesses and conflicting evidence.
2. To share a title with no confirmed public port, add `[first_sha256, "Display title"]` to the `matches` list. To share a playable reference, add `[first_sha256, target_sha256, "submission_id"]`. The target must identify one unambiguous SMW Central submission in the current sequence index. Playback links come from that submission.
3. Keep the file in UTF-8, with `schema` set to `1`, and sort the rows by their unique first key. Both fingerprints must be 64 lowercase hexadecimal characters. Only include the reviewed metadata. Keep ROMs, audio, source paths, identifying information and credentials out of the file.
4. Submit that file for review with the evidence used to confirm the match. The updater reads the approved file on its next successful build. No tracker recording, automatic arrangement match or community suggestion enters this list automatically.

To withdraw a result, remove its row. Publishing an empty `matches` list withdraws all reviewed rows. Staging also omits rows if the first key has become a direct or ambiguous catalog key, or if the linked reference no longer points to the same unique submission. The desktop rechecks these conditions and suppresses the reviewed match if any sequence key has a direct result or ambiguity. When several submissions have the same specific title, the desktop can show that title without choosing a link.

## Stage locally

From the Windows project directory, supply a complete local copy of the existing sequence catalog. This command reads local metadata and writes a separate asset. It performs no downloads or uploads.

```powershell
python -m release_tools.stage_verified_music --input previous/SMWCentralSequences.json.gz --output staged/SMWCentralSequences.json.gz
python -m unittest tests.test_music_verified tests.test_game_music_publication
```

The standard cloud updater validates the same source, includes it in its change detection and stages approved matches in the ordinary sequence release. If the archive cache is incomplete, a metadata edit can use the last complete published asset. Its sequence data and extraction version stay unchanged. The next check resumes normal extraction.

Readers ignore malformed optional data while preserving direct matches. A test build can bundle the reviewed JSON at `music_preview/verified_music.json` inside the executable. It is used only alongside a valid online sequence catalog, or the existing preview catalog after an online service check. A published `verified` field takes precedence even when empty. Packaging does not publish any matches.
