# Ingest app

Copies the footage from an Insta360 camera to `by_date`, then to the Media drive and the NAS. A LaunchAgent starts it when a camera mounts.

Needs macOS and Homebrew rsync 3.x. Files in this folder: `ingest.sh`, `on-mount.sh`, `com.local.insta360-ingest.plist`.

`com.local.insta360-ingest.plist` (in this folder) is a LaunchAgent. It runs `on-mount.sh` each time a volume mounts. When an Insta360 camera mounts, `on-mount.sh` opens `ingest.sh` in a Terminal window.

`ingest.sh` does these steps:

1. Copies new files to `by_date/<date> - <label>`. It asks for a label for each new date.
2. Syncs `by_date` to the Media drive and to the NAS. Put your NAS name in `ingest.local.sh` (see below). Without it the NAS sync is skipped.
3. Offers to remove old folders from the Mac. Answer **N** unless you want that.
4. Asks "Open the match video app?". Answer **Y** to start the [Match videos app](../match-videos/README.md).

Set the NAS in `ingest.local.sh`, next to `ingest.sh`. Git ignores this file:

```sh
NAS_HOST="nas.example.com"
NAS_SHARE="MediaArchive"
```

Install the LaunchAgent. First replace `/PATH/TO/Insta360-scripts` in the copy with the real path of this repo:

```sh
cp com.local.insta360-ingest.plist ~/Library/LaunchAgents/
open -e ~/Library/LaunchAgents/com.local.insta360-ingest.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.local.insta360-ingest.plist
```

Remove it:

```sh
launchctl bootout gui/$(id -u)/com.local.insta360-ingest
rm ~/Library/LaunchAgents/com.local.insta360-ingest.plist
```
