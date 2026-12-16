# Ingest app

Copies the footage from an Insta360 camera to `by_date`, then to the Media drive and the NAS. A LaunchAgent starts it when a camera mounts.

Needs macOS and rsync 3.x (`brew install rsync`). Files in this folder: `ingest.sh`, `on-mount.sh`, `com.local.insta360-ingest.plist`.

`com.local.insta360-ingest.plist` (in this folder) is a LaunchAgent. It runs `on-mount.sh` each time a volume mounts. When an Insta360 camera mounts, `on-mount.sh` opens `ingest.sh` in a Terminal window.

`ingest.sh` does these steps:

1. Copies new files to `by_date/<date> - <label>`. It asks for a label for each new date.
2. Syncs `by_date` to the Media drive and to the NAS. Set them in `ingest.local.sh` (see below). A sync that is not set is skipped.
3. Offers to remove old folders from the Mac. Answer **N** unless you want that.
4. Asks "Open the match video app?". Answer **Y** to start the [Match videos app](../match-videos/README.md).

### Settings: `ingest.local.sh`

The defaults are at the top of `ingest.sh`. To change them, copy `ingest.local.example.sh` to `ingest.local.sh` and edit it. Git ignores `ingest.local.sh`.

| Setting | What it does | Default |
|---|---|---|
| `MEDIA_VOLUME` | The drive for the second copy, for example `/Volumes/Media`. The copy goes to `<drive>/Insta360/by_date`. | Empty: no Media sync. |
| `NAS_HOST`, `NAS_SHARE` | The NAS name and share. | Empty: no NAS sync. |
| `CAMERAS` | The volume names of your cameras when they are connected. | `INSTA360X4`, `Insta360GO3`, `Insta360GO2` |
| `SUBTITLE_OPTIONS` | The labels that the script offers for a new date. Keep `Other` last. | `Match`, `Practice`, `Other` |
| `RSYNC_BIN` | The path of rsync 3.x. | Found in Homebrew or in `PATH`. |

The script reads the clips from `DCIM/Camera01` on the camera volume. It needs rsync 3.x (`brew install rsync`). The rsync of macOS is too old.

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
