# Match videos app

Turns USPSA match clips into stabilized stage videos and one match video, using your PractiScore data. It has a web app, a Chrome extension, and command line tools.

Needs macOS, Google Chrome, [Gyroflow](https://gyroflow.xyz), ffmpeg, a PractiScore account, and the `openai-whisper` Homebrew package. See "Install" below.

This app is for USPSA shooters. It reads your scores from PractiScore and finds the stage in each clip from the start beep and the range officer's "If you are finished…" call. It expects Insta360 Go 3 clips named `PRO_VID_*.mp4`.

## Install

### 1. Clone the repo

Put the repo folder inside your Insta360 folder. The tools read clips from `by_date` and write to `edited`. Both folders are next to the repo folder.

```sh
cd ~/Movies/Insta360
git clone https://github.com/unibrain1/Insta360-scripts.git scripts
```

### 2. Install the tools

```sh
brew install ffmpeg openai-whisper
brew install --cask gyroflow
cd ~/Movies/Insta360/scripts/match-videos
cp config.example.json config.json
```

- `openai-whisper` is a speech model that runs on your Mac. It needs no account and no API key. It downloads its model (a few hundred MB) the first time that a clip is checked. Its Python also has numpy and Pillow, which the tools need.
- `./py` finds that Python. Run every tool with it, for example `./py cut_reframe.py`. If you installed whisper another way, set `WHISPER_PYTHON` to the path of a Python that has numpy, Pillow and whisper.
- Edit `config.json`: set your member number and name, and set `matching.camera_time_zone` to the time zone of your camera (see Settings below). The default is `America/Los_Angeles`. A wrong time zone stops the clips from matching your scores. Git ignores this file.
- Each folder in `by_date` is named `<date> - <label>`. The ingest app makes them. You can also make them by hand.
- Optional: install Claude Code for the **Suggest** box in the review screen. It turns a request in words ("end 3 seconds later") into clip settings. It runs the `claude` command (model `claude-haiku-5-5`). Without Claude Code, the box shows an error. Everything else works without it. You can set the same values with the steppers or in `overrides.json`.

### 3. Chrome setup

1. In Chrome, open `chrome://extensions`.
2. Turn on **Developer mode**.
3. Press **Load unpacked** and pick `match-videos/matchapp/extension`.

The extension has a fixed ID (`onnpfckngiabdiaekhfeebakkllmkdgb`). Reload it at `chrome://extensions` after a change of its files.

## Run

1. Start the app: `match-videos/launch.sh`. It starts the app on `http://127.0.0.1:8765` and opens PractiScore in Chrome. The ingest app (`ingest/ingest.sh`) can start it for you. To stop the app, run `launch.sh --stop`.
2. In Chrome, sign in to PractiScore.
3. Click the **M** icon in Chrome to open the app in the side panel. Chrome does not let a script open the panel.

![The Match videos side panel, with example data](docs/side-panel.png)

The picture uses made-up data. It shows a match that is ready to review, a match that needs data, and a finished match that is on YouTube.

Then, for each match:

4. **Scan my profile** reads your match list from PractiScore. The app matches each folder to a match from the clip dates and the title. It runs by itself when the panel opens.
5. **Capture** (or **Capture all**) reads the match data and your results from PractiScore. The app checks the dates of your own scores against the clip dates. A mismatch holds the capture until you press **Save anyway** or **Cancel**.
6. **Process** is the first pass. It makes the horizontal stage videos only. Each match then shows **Ready to review**.
7. **Review clips** shows every clip with a preview. Change the start or the end with the `− value +` steppers (0.25 s steps), type a fix in words and press **Suggest** (optional, needs Claude Code), or remove a clip. Press **Apply** to render only the clips that changed. The card of a match shows "Stage videos: N of M stages" and how many unused clips you have reviewed.
8. **Finalize** makes the vertical stage videos and the match videos (horizontal and vertical). A multi-day match also gets one combined video. Output: `edited/<folder>/Match - horizontal.mp4` and `Match - vertical.mp4`.

**Skip** removes a folder from the run. **Start over** removes the captured data of a match. **Process again** runs a finished match again.

## How it works

For each match, the tools do these steps:

1. **Group.** `matchapp/grouping.py` puts the `by_date` folders of one match together, by date and by title. The Chrome extension reads your match list and your scores from PractiScore. The app matches each folder to a match.
2. **Find the stage.** For each clip, `pipeline.py` finds the start beep in the sound. It matches the clip to a stage with the clip time and the shot sounds, checked against your PractiScore scores. It finds the end call ("If you are finished…") with Whisper, and uses it to set the end of the cut.
3. **Cut and stabilize.** `cut_reframe.py` cuts from 1 second before the beep to just before the end call. Gyroflow stabilizes and levels the clip.
4. **Add the overlay.** The tools draw the timer and the shot overlay from your shot times. They add a stage card and freeze the last frame. `cards.py` draws the cards.
5. **Build.** `build_match.py` joins the stage videos with the title card and the closing card into the match video. A multi-day match also gets one combined video.
6. **Upload (optional).** `youtube.py` uploads the match video as a private video.

You can check and fix each clip in the review screen before the last build. `matchapp/server.py` is the web app, and `matchapp/review.py` is the review screen. `settings.py` reads `config.json`.

### Stabilization and framing: Gyroflow

[Gyroflow](https://gyroflow.xyz) is a free app. It stabilizes the video and sets the framing. It was installed in "Install" above, and the app was tested with Gyroflow 1.7.1. You do not need to open it. The tools run it from the command line. It is expected in `/Applications`. If it is somewhere else, set `paths.gyroflow` in `config.json` to the `gyroflow` file inside the app (`Contents/MacOS/gyroflow`).

For each clip, Gyroflow reads the gyro data that the camera records in the video file. It writes a project file, and the tools change these settings in it: the smoothing, the horizon lock, the field of view, and the look-down tilt. Gyroflow then renders the stabilized video for the horizontal or the vertical picture. The tools draw the timer overlay and the cards after that, with ffmpeg.

The `framing` and `video` sections of `config.json` set the result (see Settings below). Use `look_down` in `overrides.json` to change the tilt of one clip.

### Clips that are not used

All unused clips of all days are in one collapsed section at the top of the review. For each clip:

1. **▶ Open in QuickTime** plays the raw clip in the Mac player (it starts at once). Find the start beep and note the time.
2. Type the time in "The beep is at about … s" and press **Find the stage**. The tool looks for a beep tone near your time, compares the sound with the shot times of each of your stages, and lists the best four. Clips are shot in the order the scores are saved, so a stage that fits the order of the clips before and after this one, and that has no video yet, comes first. **Use** sets the stage and the exact beep.
3. If the clip is not a stage run (for example, the camera was in a bag), press **Not a stage run**. You can add a note. The mark is kept in `overrides.json` (so a new run keeps it), and the check skips the clip. **Clear this** removes it.

A clip with no beep or no stage match is also checked for a black picture. A clip that is black in 5 frames across the clip is marked "not a stage run" by itself.

Each mark is also written to `edited/_app/learning.jsonl` with what the tool saw. The file is only a record to tune the matching rules later.

A **chrono** stage has no shots and no video. It is not counted as missing.

### Any folder

`run_match.sh "/path/to/folder"` adds a folder that is not in `by_date`. You can also use **Add folder…** in the app.

### Settings: `config.json`

Copy `config.example.json` to `config.json` and change the values. Git ignores `config.json`. A key that you remove uses its default from `settings.py`.

| Section | What it controls |
|---|---|
| `shooter` | Your member number and name. |
| `paths` | by_date, edited, Gyroflow and the font. |
| `matching` | The camera time zone (change it), the speech model (`small.en` is English only), the time gaps, the end-call prompt. |
| `timing` | Seconds kept before the beep, after the last shot, fades, card lengths. |
| `framing` | Gyroflow smoothing, horizon lock, look-down angle. |
| `video` | Frame rate, sizes, and the speed settings below. |
| `overlay` | The timer box: size, position, fonts, colors, text. |
| `cards` | The title, stage and closing cards: text templates and colors. |

Speed settings in `video`:

- `stage_encoder` and `build_encoder`: `videotoolbox` (the Mac video chip, fast) or `x264` (slower, a little sharper).
- `stage_bitrate_mbps`, `build_bitrate_mbps`: bitrate of the video chip encoder.
- `render_jobs`: clips rendered at the same time. 3 is the fastest on a 10-core Mac.
- `build_preset`: x264 speed when the encoder is `x264`.

A different config file for a test: set `MATCH_CONFIG=/path/to/config.json`.

### Fix one clip: `overrides.json`

The review screen writes `edited/<folder>/match_data/overrides.json` for you. You can also edit it. Each key is a clip file name:

```json
{
  "PRO_VID_20261010_105641_00_023.mp4": {
    "end_pad": 2.0,
    "start_pad": -1.0
  }
}
```

| Field | Meaning |
|---|---|
| `skip` | `true` removes the clip from the match video. |
| `stage` | Use this stage number for the clip. |
| `beep` | The time of the start beep in the raw clip (seconds). |
| `start`, `end` | Set the cut times in the raw clip. |
| `start_pad`, `end_pad` | Move the automatic start or end. A negative `start_pad` starts earlier. A positive `end_pad` ends later. |
| `look_down` | Tilt of the view in degrees. |

A change renders again only that clip. `"_folder": {"clock_offset_hours": -1}` sets the clock correction of the whole folder.

### Rules the tools follow

- The video starts 1 s before the beep. It ends 1 s after your last shot at the earliest, and just before "If you are finished" when the RO says it. With no end call, it ends 3 s after the last shot.
- The error of the camera clock (the Go can shift by hours and minutes when it is not synced to the phone) is found for each day by itself. The tool tries every shift from −6 to +6 hours in 30 s steps and keeps the one that places the most clips next to your scores. A beep that does not fit the end call is replaced by another beep of the clip. The beep time is also tried 0.25 s earlier and later, because the sound fit is sharp.
- A clip whose raw footage ends before your last shot gets a warning. No setting can add footage.
- A clip with no beep, or with no stage that fits, is left out. The review screen lists it under "Not used".

### Data files in `match_data`

| File | What it holds |
|---|---|
| `<id>_match_def.json`, `<id>_match_scores.json` | The PractiScore data (shot times). |
| `results.json` | Your places: match, each stage, division and overall. |
| `state.json` | What the tools found and rendered for each clip, and the saved end-call words. |
| `overrides.json` | Your fixes. |
| `cut_log.csv` | `state.json` as a table. |

The app also keeps `edited/_app/run.log` (every line of every run) and `edited/_app/learning.jsonl` (your decisions about unused clips).
| `*.webloc` | A link to the match page. |

### Command line

```sh
./py cut_reframe.py "by_date/<folder>" [--orientation horizontal|vertical|both] [--only CLIP.mp4] [--force] [--dry-run]
./py build_match.py "edited/<folder>" [more folders] [--combined-dir DIR]
```

`cut_reframe.py` makes the stage videos. `build_match.py` joins them into the match videos.

### YouTube

Finalize has a second button: **Finalize and post to YouTube**. After the match videos are built, it uploads the horizontal match video as a **private** video. A private video is the draft: the API cannot make a Studio draft. Open it in YouTube Studio, check it, then set it to Public. A done match also has a **Post to YouTube** button. The vertical videos are not uploaded.

What the upload sets (from the way the channel is used):

- Title: `2026-09-12 Club A` for one day. `2026 Racegun Nationals` for a multi-day match (the combined video).
- Description: your division and overall result, a link to the PractiScore results, then the hashtags.
- Playlist `Shooting`. Not made for kids. Category Sports.
- A multi-day match posts the combined video only.

Set up once:

1. In Google Cloud, make a project. Enable **YouTube Data API v3**.
2. Make an OAuth consent screen (External). Add yourself as a test user.
3. Make an OAuth client of type **Desktop app**. Download its JSON file.
4. Save the file as `edited/_app/youtube_client_secret.json`.
5. In the app, press **Connect YouTube** and sign in. The token is saved in `edited/_app/youtube_token.json` (only you can read it). A project in Testing mode makes the token expire after 7 days. Press Connect YouTube again then.

The upload sets the recording date, the language, paid promotion No and AI use No.

Settings are in the `youtube` block of `config.json`: `privacy`, `playlist`, `category_id`, `language`, `audio_language`, `hashtags`, `ipsc_hashtags`, `division_hashtags`, `ai_content`, `paid_promotion`. Command line: `youtube.py preview <folder>` prints the title and description. `youtube.py upload <folder>` uploads a one-day match.

### Security

The app listens on `127.0.0.1` only. Each call needs a token. Only the pinned extension can call it from a browser. The page cannot be shown in a frame of another site.

### If something fails

- **"PractiScore shows its bot check"** (403): finish the check in the PractiScore tab, sign in, and press **Capture** again.
- **The side panel is empty or says the app is not running:** run `match-videos/launch.sh`.
- **A button does nothing:** reload the extension at `chrome://extensions`, then reload the page.
- **A clip will not play in the review screen:** the match was being rendered. Wait until it is done and reload the page.
