# Fixed music banks

The desktop reader matches the active entry in a validated bank. A slot
number alone can refer to different songs on the map, in a room and on
the title screen. Some rooms reload the whole bank. When that selector
is uncertain the reader leaves the title unknown.

## What gets stored

* The download worker builds a disposable, versioned local index under
  `%LOCALAPPDATA%\SMWStreamTracker\MusicIndex`. It contains selectors,
  fingerprints and file integrity information. No game bytes, recordings
  or catalog responses go into this index. A changed game or invalid
  index is parsed directly. A failed index write does not fail a download.
* The shared asset contains just a schema version, key type and pairs of
  display titles and hexadecimal fingerprints. The client downloads the
  whole small table when a relevant game opens and compares locally.
  Downloading a game does not submit its fingerprints to the service.
* The table is kept in memory. Successful fetches are reused for an hour,
  with refresh deferred while a known song is held. Failures retry after
  a minute without discarding a valid result in the current session.
  The existing community audio feature is separate.

## Reviewing titles

The initial review covered 320 existing fingerprints and 37 additional
entries. It assigned 310 existing and 32 additional fingerprints to 77
display titles. Several arrangements have the same name. The 15 remaining
entries have no published guess. Counts describe fingerprints, not unique
compositions or a playthrough of each game.

Reference checks used the local bank layout, multiple independent matching
segments, channel patterns, game credits and editor song lists. Changed or
shortened arrangements were reviewed separately. A match to a game's
soundtrack alone is insufficient to choose a track. Do not infer a listening
link from a title. The documented track IDs used for naming include
[SMB1](https://github.com/Yoshifanatic1/SMW-SMAS-SMASW-Disassembly/blob/main/SMB1/SPC700/SMB1_MusicBank.asm), [SMB2](https://github.com/Yoshifanatic1/SMW-SMAS-SMASW-Disassembly/blob/main/SMB2U/SPC700/SMB2U_MusicBank.asm),
[SMB3 levels](https://github.com/Yoshifanatic1/SMW-SMAS-SMASW-Disassembly/blob/main/SMB3/SPC700/SMB3_Level_MusicBank.asm), [SMB3 maps](https://github.com/Yoshifanatic1/SMW-SMAS-SMASW-Disassembly/blob/main/SMB3/SPC700/SMB3_Overworld_MusicBank.asm)
and [All-Stars](https://github.com/Yoshifanatic1/SMW-SMAS-SMASW-Disassembly/blob/main/SMAS/SPC700/SMAS_MusicBank.asm).

## Updating the catalog

Add a reviewed bank and entry fingerprint to the matching title in
`release_tools/fixed_bank_titles.json`. Use the exact key from the reader.
Never merge by slot, filename, or game title. A new bank digest needs
its own verification even when the displayed title is familiar.

Run `python release_tools/build_fixed_bank_titles.py build/catalog` and
`python -m unittest tests.test_bank_titles`. The packager validates the
entire document with the desktop reader and reports the SHA-256 digest.
After approval, the only asset for this table is
`SMWFixedBankTitles-v1.json.gz` on the `music-index-latest` release.
Verify the public download against the generated digest before announcing
new coverage. The daily SMW Central submission refresh is independent.
