# SMW Stream Tracker v3.1.1 for Windows

This update addresses RetroArch launch crashes and cases where a game opens but the dashboard stays on **Waiting for connection**.

## Choose your download

| If you want to… | Download |
| --- | --- |
| Update an existing installation | [Windows updater](https://github.com/freddogg23/SMW-Stream-Tracker/releases/download/v3.1.1/SMWStreamTracker_Update_3.1.1.exe) |
| Install for the first time | [Windows installer](https://github.com/freddogg23/SMW-Stream-Tracker/releases/download/v3.1.1/SMWStreamTracker_Setup_3.1.1.exe) |
| Run the app directly | [Standalone EXE](https://github.com/freddogg23/SMW-Stream-Tracker/releases/download/v3.1.1/SMWStreamTracker.exe) |

**Already installed?** Save your game, close the tracker and run the updater. It keeps your settings and history. Then launch a game through the tracker.

## RetroArch changes

- The tracker uses **bsnes-mercury Performance** by default and offers to download it from Libretro if needed. To use your own core, turn off **Force bsnes-mercury Performance** in **Settings → Platform → RetroArch**.
- If you choose Balanced and it crashes, the tracker can switch to Performance. It retries the game once after a startup crash. After a later crash, the change takes effect on your next launch.
- The tracker starts an installed copy of **SNI** automatically. If a running game is missing from two consecutive device checks, the tracker can restart the local SNI service once and reconnect without closing RetroArch. It leaves shared connections alone.
- Save imports follow RetroArch’s portable paths and folder sorting. If RetroArch sorts saves by core, older saves may be in the previous core’s folder. The update leaves those files in place.

If tracking still waits, keep the game running and use **Settings → Help → Test Selected Platform**. Check that SNI is installed and RetroArch’s Network Commands are enabled. If you use SNI and QUsb2Snes is also running, exit QUsb2Snes and choose **Refresh**.

The Windows downloads are unsigned. [Verify the downloads with SHA-256](https://github.com/freddogg23/SMW-Stream-Tracker/releases/download/v3.1.1/SHA256SUMS_3.1.1.txt).

[Screenshots and setup guide](https://github.com/freddogg23/SMW-Stream-Tracker/tree/v3.1.1#screenshots)
