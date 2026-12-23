# SMW Stream Tracker v2.3.0 for Windows

## Choose your download

- **SMWStreamTracker_Update_2.3.0.exe** updates an existing installation.
- **SMWStreamTracker_Setup_2.3.0.exe** installs the tracker for the first time.
- **SMWStreamTracker.exe** runs the standalone app.

The Windows executables are unsigned. The release also includes a source archive and SHA-256 checksums.

## Game music and Twitch

Open **Music Identifier & Radio → Game Music & Twitch**. The tracker can identify music from supported ROMs, including title screens and the overworld. It checks again after doors, pipes and area changes. A death retry in the same room can reuse the previous song.

To identify unknown songs, select your emulator or capture source, choose **Use for Game Audio**, then enable automatic listening. The tracker retries inconclusive samples and remembers strong matches. **Stop Listening** cancels retries for the current song. Music recognition requires an internet connection.

- **Share new game matches** is on by default and respects your saved choice. Two installations must agree before a community result appears for others. You can turn off contributions and still use community results.
- **Share Current Game and Music With Viewers** is off by default. When enabled, the feed is public even when you are off stream. The tracker remembers your choice and resumes sharing if your saved Twitch sign-in is valid. Viewers can enter a channel name without signing in.
- Streamer.bot song rewards use the current game and area. The radio loads when you press Play. If SMW Central asks for human verification, complete it in the radio window.

The cloud checks for music updates daily. A manual request can start an earlier shared check after a six-hour cooldown. The Game Library also reuses recent images and waits for a selection to settle before fetching previews.

## Tracking and layout

- MiSTer SRAM confirmations identify the game and save request. The tracker checks the save file before reporting success. Run **Find & Set Up MiSTer** on each supported console to update its tracker companion.
- Exit tracking can recover from a missed sample. Rapid deaths are handled more reliably. **Always Ask to Confirm Final Exit** lets you confirm completion.
- Settings, Game Library, My Tracker, Music Identifier and other panels adjust to smaller windows and higher display scales. Long messages scroll, and the ROM Builder keeps both import buttons accessible.

[Game music and Twitch setup guide](https://github.com/freddogg23/SMW-Stream-Tracker/blob/v2.3.0/release/GAME_MUSIC_SETUP.txt)
