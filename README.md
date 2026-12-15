# Insta360 scripts

Scripts for Insta360 Go 3 footage on macOS. The repo holds two apps. Each app has its own folder and its own README.

| App | Folder | What it does |
|---|---|---|
| **Ingest** | [`ingest/`](ingest/README.md) | Copies the footage from the camera to `by_date`, the Media drive and the NAS. |
| **Match videos** | [`match-videos/`](match-videos/README.md) | Turns USPSA match clips into stabilized stage videos and one match video, using your PractiScore data. |

The two apps share no code. The ingest app can start the Match videos app when it is done.

Only this repo folder is in git. Log files and your local settings (`match-videos/config.json`, `ingest/ingest.local.sh`) are not.

## Before you start

- This is a personal tool. It comes as is, under the [MIT license](LICENSE). It has no support.
- It is not made by or connected to Insta360, PractiScore, Gyroflow, USPSA or Anthropic.
- The Match videos app reads your scores from PractiScore through your own signed-in Chrome session. It does not use an official API. Check the PractiScore terms before you use it.
- It was tested on one Mac, with an Insta360 Go 3 and an X4, and with Gyroflow 1.7.1. Other setups may need changes.

### Known limits

- macOS only.
- USPSA matches only. The scores come from PractiScore.
- Clips must be named `PRO_VID_*.mp4` (the Go 3 naming).
- Speech recognition is English only (the `small.en` model, which you can change in `config.json`).
- The camera time zone is set to `America/Los_Angeles`. Change `matching.camera_time_zone` in `config.json`, or the clips will not match your scores.
- A Google project in Testing mode makes the YouTube sign-in expire after 7 days. Press **Connect YouTube** again then.

## Install and run

1. **Clone the repo** into your Insta360 folder. Both apps find `by_date` and `edited` next to the repo folder.

   ```sh
   cd ~/Movies/Insta360
   git clone https://github.com/unibrain1/Insta360-scripts.git scripts
   ```

2. **Install the tools.**

   ```sh
   brew install rsync ffmpeg openai-whisper
   brew install --cask gyroflow
   cp scripts/match-videos/config.example.json scripts/match-videos/config.json
   cp scripts/ingest/ingest.local.example.sh scripts/ingest/ingest.local.sh
   ```

   Edit both copies. They are not in git.
3. **Set up Chrome and the LaunchAgent.** The Chrome extension is for the Match videos app. The LaunchAgent is for the ingest app, and it is optional. See the README of each app.
4. **Run.** Plug in a camera to ingest the clips. Then start the Match videos app with `match-videos/launch.sh`. Open Chrome, sign in to PractiScore, and open the side panel.

The ingest app is optional. You can put clips in `by_date/<date> - <label>` by hand.

## Requirements

- macOS and Google Chrome.
- Ingest app: rsync 3.x.
- Match videos app: Gyroflow (stabilization and framing), ffmpeg, openai-whisper (a local speech model, no account), and a PractiScore account. USPSA shooters only.
- Optional: Claude Code, for the Suggest box in the review screen.
- No AI service, account or API key is needed to run the apps.

## Layout

```
Insta360/                 the folder that holds everything
├── by_date/              raw clips, one folder per day: "<date> - <label>"
├── edited/               stage videos, match videos, and the app data
└── scripts/              this repo
    ├── ingest/           the Ingest app (shell scripts, LaunchAgent)
    └── match-videos/     the Match videos app (Python tools, web app, Chrome extension)
```

## Where the repo goes

Put the repo folder inside your Insta360 folder, for example `~/Movies/Insta360/scripts`. Both apps find `by_date` and `edited` in the folder above the repo.

## Folders

| Folder | What it holds |
|---|---|
| `~/Movies/Insta360/by_date/<date> - <label>` | The raw clips. Never changed by the match tools. |
| `~/Movies/Insta360/edited/<folder>` | The stage videos and match videos of one by_date folder. |
| `edited/<folder>/match_data` | The PractiScore data, the match link, and the data files of the tools (see below). |
| `edited/_app` | The queue of the app, its token, the picture cache. |
