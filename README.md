# Insta360 scripts

Scripts for Insta360 Go 3 footage on macOS. They do two jobs:

1. **Ingest.** Copy the footage from the camera to `by_date` and to the Media drive and NAS.
2. **Match videos.** Turn USPSA match clips into stabilized stage videos and one match video, using your PractiScore data.

Only this `scripts` folder is in git. Log files are not.

## Requirements

- macOS, Google Chrome, Gyroflow (`/Applications/Gyroflow.app`), ffmpeg, Homebrew rsync 3.x.
- The Python of the `openai-whisper` install. It has numpy, Pillow and whisper. The scripts name its path at the top of each file.
- A PractiScore account that you can sign in to in Chrome.

## Folders

| Folder | What it holds |
|---|---|
| `~/Movies/Insta360/by_date/<date> - <label>` | The raw clips. Never changed by the match tools. |
| `~/Movies/Insta360/edited/<folder>` | The stage videos and match videos of one by_date folder. |
| `edited/<folder>/match_data` | The PractiScore data, the match link, and the data files of the tools (see below). |
| `edited/_app` | The queue of the app, its token, the picture cache. |

## 1. Ingest

`com.local.insta360-ingest.plist` is a LaunchAgent. It runs `on-mount.sh` each time a volume mounts. When an Insta360 camera mounts, `on-mount.sh` opens `ingest.sh` in a Terminal window.

`ingest.sh` does these steps:

1. Copies new files to `by_date/<date> - <label>`. It asks for a label for each new date.
2. Syncs `by_date` to the Media drive and to the NAS. Put your NAS name in `ingest.local.sh` (see below). Without it the NAS sync is skipped.
3. Offers to remove old folders from the Mac. Answer **N** unless you want that.
4. Asks "Open the match video app?". Answer **Y** to start step 2 of this document.

Set the NAS in `ingest.local.sh`, next to `ingest.sh`. Git ignores this file:

```sh
NAS_HOST="nas.example.com"
NAS_SHARE="MediaArchive"
```

Install the LaunchAgent. First replace `/PATH/TO/scripts` in the copy with the real path of this folder:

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

## 2. Match videos

### Set up once

1. In Chrome, open `chrome://extensions`, turn on **Developer mode**, press **Load unpacked**, and pick `scripts/matchapp/extension`. The extension has a fixed ID (`onnpfckngiabdiaekhfeebakkllmkdgb`). Reload it after a change of its files.
2. Sign in to PractiScore in Chrome.

### The steps

1. `launch.sh` starts the app on `http://127.0.0.1:8765` and opens PractiScore in Chrome. `ingest.sh` runs it for you. Click the **M** icon in Chrome to open the app in the side panel. Chrome does not let a script open the panel.
2. **Scan my profile** reads your match list from PractiScore. The app matches each folder to a match from the clip dates and the title. It runs by itself when the panel opens.
3. **Capture** (or **Capture all**) reads the match data and your places from PractiScore. The app checks the dates of your own scores against the clip dates. A mismatch holds the capture until you press **Save anyway** or **Cancel**.
4. **Process** is the first pass. It makes the horizontal stage videos only. Each match then shows **Ready to review**.
5. **Review clips** shows every clip with a preview. Change the start or the end with the `− value +` steppers (0.25 s steps), type a fix in words and press **Suggest**, or remove a clip. Press **Apply** to render only the clips that changed. The card of a match shows "Stage videos: N of M stages" and how many unused clips you have reviewed.
6. **Finalize** makes the vertical stage videos and the match videos (horizontal and vertical). A multi-day match also gets one combined video. Output: `edited/<folder>/Match - horizontal.mp4` and `Match - vertical.mp4`.

**Skip** removes a folder from the run. **Start over** removes the captured data of a match. **Process again** runs a finished match again.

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
| `matching` | The camera time zone, the speech model, the time gaps, the end-call prompt. |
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
./cut_reframe.py "by_date/<folder>" [--orientation horizontal|vertical|both] [--only CLIP.mp4] [--force] [--dry-run]
./build_match.py "edited/<folder>" [more folders] [--combined-dir DIR]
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
- **The side panel is empty or says the app is not running:** run `scripts/launch.sh`.
- **A button does nothing:** reload the extension at `chrome://extensions`, then reload the page.
- **A clip will not play in the review screen:** the match was being rendered. Wait until it is done and reload the page.
