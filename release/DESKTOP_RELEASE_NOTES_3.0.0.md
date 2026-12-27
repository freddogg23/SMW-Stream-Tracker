# SMW Stream Tracker v3.0.0 for Windows

The new Star Road dashboard puts the game, music, timers and next picks in one place. You can change the layout without leaving your session.

![Star Road dashboard showing an example session](https://raw.githubusercontent.com/freddogg23/SMW-Stream-Tracker/v3.0.0/docs/screenshots/main-dashboard.png)

## Choose your download

| If you want to… | Download |
| --- | --- |
| Update an existing installation | [Windows updater](https://github.com/freddogg23/SMW-Stream-Tracker/releases/download/v3.0.0/SMWStreamTracker_Update_3.0.0.exe) |
| Install for the first time | [Windows installer](https://github.com/freddogg23/SMW-Stream-Tracker/releases/download/v3.0.0/SMWStreamTracker_Setup_3.0.0.exe) |
| Run the app directly | [Standalone EXE](https://github.com/freddogg23/SMW-Stream-Tracker/releases/download/v3.0.0/SMWStreamTracker.exe) |

The Windows files are unsigned. You can check each download against **SHA256SUMS_3.0.0.txt** below. The release also includes the desktop source archive.

## Already on v3.0.0?

Run the [Windows updater](https://github.com/freddogg23/SMW-Stream-Tracker/releases/download/v3.0.0/SMWStreamTracker_Update_3.0.0.exe) once to get these fixes. The in-app update check only offers higher version numbers. If you use the standalone EXE, download it again.

## Make the dashboard yours

- Select **Customize** to move and resize widgets on the grid. Undo or redo a change, remove a widget with **×**, or use **Add widget** to put it back.
- Give individual game modes their own launch buttons. Keep **Up next** and **Recently Played** side by side with game thumbnails.
- Use **Layouts** to switch between saved arrangements or export one to another PC.
- Switch between light and dark themes. The new illustrated menus, startup screen, installer and updater share the Star Road design.

## Find a game or song

- Filter the Game Library by Standard, Kaizo, Puzzle, Tool-Assisted or Pit. Expand **Hack Details** for a larger view. The tracker reuses cached screenshots until the submission changes.
- **Game Music** can identify more title screen, overworld and level music directly from supported games. Use **Play** when a matching track is available. Automatic listening remains optional for unknown tracks.
- A title can appear without a listening link when the tracker recognizes the song but cannot confirm the specific arrangement.

## Tracking and saves

- Fast retries now count more reliably and avoid restarting music identification after a death.
- MiSTer shows **Saved** after verification. A failed save stays red and offers **Save now**. This retries writing SRAM to the card. If the game still shows more exits than its save, use the game’s own save menu first.
- For the supported revision of **Lurn 2 Shell**, standard MiSTer launches can use a separate copy that selects **Save and Continue** after each new Mario A exit. Enable automatic MiSTer SRAM saving and launch from the tracker. The original game stays intact and both copies use the same save. Back it up before switching. The new behavior was tested in two emulators. Physical console testing is pending.

- MiSTer detects the installed SNES core, checks pending saves before changing games and keeps each console’s backups separate. Verified SRAM saving still requires compatible MiSTer support.
- Local MiSTer backups retain up to 48 recovery points per game and console. Distinct saves that share a timestamp now get separate files.
- The tracker can recognize more games already running on MiSTer, FXPAK Pro and RetroArch. Level death tracking handles more quick retries.
- The ROM builder now accounts for the required IPS header on **Mario’s Treasure Hunt**. If you have a misaligned copy, back up its save and move the old game out of your library before rebuilding it.

[See the new screenshots](https://github.com/freddogg23/SMW-Stream-Tracker/tree/v3.0.0#screenshots) · [Read the setup guide](https://github.com/freddogg23/SMW-Stream-Tracker/tree/v3.0.0#table-of-contents)
