# SMW Stream Tracker v3.1.0 for Windows

Test ROM hacks, build music playlists from the dashboard and show the current song in OBS. This release also speeds up navigation from the dashboard.

## Choose your download

| If you want to… | Download |
| --- | --- |
| Update an existing installation | [Windows updater](https://github.com/freddogg23/SMW-Stream-Tracker/releases/download/v3.1.0/SMWStreamTracker_Update_3.1.0.exe) |
| Install for the first time | [Windows installer](https://github.com/freddogg23/SMW-Stream-Tracker/releases/download/v3.1.0/SMWStreamTracker_Setup_3.1.0.exe) |
| Run the app directly | [Standalone EXE](https://github.com/freddogg23/SMW-Stream-Tracker/releases/download/v3.1.0/SMWStreamTracker.exe) |

**Already installed?** Close the tracker and run the updater to keep your settings and history. A full uninstall removes local tracker data.

## Test a ROM hack

- Open **Game Library → ROM Testing** and import a playable `.smc` or `.sfc`. Launch a separate test copy on RetroArch, MiSTer or FXPAK Pro.
- Group builds by creator, compare versions or add the **ROM Testing** widget to the dashboard. Press **Ctrl+Shift+F9** during a tracked test to log an issue. Export feedback as text or HTML, with optional screenshots.
- Rename, replace or delete a test copy on the selected console. **Test Details → Versions & Saves** lets you back up saves or roll back to a previous build.

**Before changing a console build**, save in game, wait for the save to finish and return to the console menu. New revisions may be incompatible with older saves or states.

## Music and streaming

- Search in the dashboard music widget, queue songs and save playlists locally. **Shuffle** and **Repeat all** work together. Each playlist keeps one entry per submission. Playback requires an internet connection.
- The record and waveform animate more smoothly, and the waveform responds to audio levels.
- In **Settings → OBS**, copy the path to `now_playing.txt`. Point an OBS text source at the file to show what’s playing in the tracker. When playback stops, the file shows the identified game song if available.

## Navigation and library

- The tracker prepares Game Library, My Tracker and Settings during dashboard startup so the first visit is faster. This can add some time to startup.
- Collapse **Selected game** and **Hack Details** independently, including both at once. Choose **Open in New Page** to give the description and screenshots more room.

The Windows downloads are unsigned. Use [SHA256SUMS_3.1.0.txt](https://github.com/freddogg23/SMW-Stream-Tracker/releases/download/v3.1.0/SHA256SUMS_3.1.0.txt) to verify the files.

[See screenshots](https://github.com/freddogg23/SMW-Stream-Tracker/tree/v3.1.0#screenshots) · [Read the setup guide](https://github.com/freddogg23/SMW-Stream-Tracker/tree/v3.1.0#table-of-contents)
