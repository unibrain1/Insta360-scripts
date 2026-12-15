# Insta360 scripts

Scripts for Insta360 Go 3 footage on macOS. The repo holds two apps. Each app has its own folder and its own README.

| App | Folder | What it does |
|---|---|---|
| **Ingest** | [`ingest/`](ingest/README.md) | Copies the footage from the camera to `by_date`, the Media drive and the NAS. |
| **Match videos** | [`match-videos/`](match-videos/README.md) | Turns USPSA match clips into stabilized stage videos and one match video, using your PractiScore data. |

The two apps share no code. The ingest app can start the Match videos app when it is done.

Only this repo folder is in git. Log files and your local settings (`match-videos/config.json`, `ingest/ingest.local.sh`) are not.

## Requirements

- macOS and Google Chrome.
- Ingest app: Homebrew rsync 3.x.
- Match videos app: [Gyroflow](https://gyroflow.xyz) (stabilization and framing), ffmpeg, the Python of the `openai-whisper` install, and a PractiScore account. See [match-videos/README.md](match-videos/README.md).

## Where the repo goes

Put the repo folder inside your Insta360 folder, for example `~/Movies/Insta360/scripts`. Both apps find `by_date` and `edited` in the folder above the repo.

## Folders

| Folder | What it holds |
|---|---|
| `~/Movies/Insta360/by_date/<date> - <label>` | The raw clips. Never changed by the match tools. |
| `~/Movies/Insta360/edited/<folder>` | The stage videos and match videos of one by_date folder. |
| `edited/<folder>/match_data` | The PractiScore data, the match link, and the data files of the tools (see below). |
| `edited/_app` | The queue of the app, its token, the picture cache. |
