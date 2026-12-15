#!/usr/bin/env python3
"""Cut Insta360 Go 3 match clips, stabilize them with Gyroflow, and draw the shot overlay.

Usage:
  cut_reframe.py INPUT_FOLDER [--out DIR] [--match-data DIR] [--orientation both|horizontal|vertical]
                 [--only CLIP.mp4 ...] [--force] [--dry-run] [--member A12345] [--name "Your Name"]

INPUT_FOLDER holds the raw clips (for example by_date/2026-11-14 - Club A). It is
never changed. Output goes to --out (default: edited/<folder name>), with a match_data/
folder that holds match_def.json, match_scores.json and results.json.

Each clip: find the beep, match it to a stage of your score record, cut from 1 second before
the beep to just before "If you are finished", stabilize and level it with Gyroflow, draw the
timer and shot overlay, and freeze the last frame for 1 second with the stage card on it.
Clips with no beep or no stage match are listed in match_data/cut_log.csv and left out.
Run it again after a change. Clips that are already rendered with the same settings are kept.
Your changes for a clip go in OUT/match_data/overrides.json, for example
  {"PRO_VID_x.mp4": {"skip": true}}  {"PRO_VID_x.mp4": {"stage": 4, "beep": 12.3, "end": 40.0, "look_down": 8}}
  {"PRO_VID_x.mp4": {"end_pad": 3}}   (end 3 seconds later)   {"PRO_VID_x.mp4": {"start_pad": -1}}   (start 1 second earlier)

All timing, framing and overlay settings are in config.json.
Run it with ./py cut_reframe.py. The py script finds the Python of the openai-whisper install. It has numpy, Pillow and whisper.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pipeline  # noqa: E402
import settings  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", help="folder with the raw PRO_VID_*.mp4 clips")
    ap.add_argument("--out", help="output folder (default: edited/<folder name>)")
    ap.add_argument("--match-data", help="folder with the match JSON files (default: OUT/match_data)")
    ap.add_argument("--orientation", choices=["both", "horizontal", "vertical"], default="both")
    ap.add_argument("--only", nargs="*", help="handle only these clip file names")
    ap.add_argument("--force", action="store_true", help="render again even if up to date")
    ap.add_argument("--dry-run", action="store_true", help="analyze only, render nothing")
    ap.add_argument("--member")
    ap.add_argument("--name")
    a = ap.parse_args()

    if a.member:
        settings.CFG["shooter"]["member_number"] = a.member
    if a.name:
        settings.CFG["shooter"]["name"] = a.name
    folder = Path(a.folder)
    out = Path(a.out) if a.out else Path(settings.CFG["paths"]["edited"]) / folder.name
    orients = list(pipeline.ORIENTATIONS) if a.orientation == "both" else [a.orientation]
    try:
        clips = pipeline.run_folder(folder, out, a.match_data, orients, progress=lambda m: print(m, flush=True),
                                    force=a.force, dry_run=a.dry_run, only=a.only)
    except (FileNotFoundError, ValueError) as e:
        sys.exit(str(e))
    print("\nResult:")
    for name, c in sorted(clips.items()):
        an = c.get("analysis", {})
        print(f"  {name[14:27]}  {c.get('label') or '-':<12} {an.get('status', '')}")


if __name__ == "__main__":
    main()
