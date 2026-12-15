#!/usr/bin/env python3
"""Build the complete match video from the stage videos.

Usage:
  build_match.py DAY_DIR [DAY_DIR ...] [--combined-dir DIR] [--orientation both|horizontal|vertical]
                 [--match-data DIR]

Each DAY_DIR is an output folder (edited/<name>) that cut_reframe.py filled. The script
makes "Match - horizontal.mp4" and "Match - vertical.mp4" in each DAY_DIR.
With --combined-dir (a multi-day match), it also makes one video in DIR from the stages of
all the days, in the order they were shot.

The video: title card, the stage videos in the order shot, closing card.
Each stage video already ends with its stage card. Between stages the picture fades to
black and fades back in. The whole video fades in from black and out to black.
Timing, colors and card text come from config.json.
Run it with ./py build_match.py. The py script finds the Python of the openai-whisper install (it has Pillow).
"""
import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cards  # noqa: E402
import pipeline  # noqa: E402
import settings  # noqa: E402

CFG = settings.CFG
V = CFG["video"]
T = CFG["timing"]
FPS = V["fps"]
if V.get("build_encoder") == "videotoolbox":   # the Mac video chip: much faster, set by bitrate
    VENC = ["-c:v", "h264_videotoolbox", "-b:v", f"{V.get('build_bitrate_mbps', 30)}M", "-profile:v", "high",
            "-pix_fmt", "yuv420p", "-r", str(FPS)]
else:
    VENC = ["-c:v", "libx264", "-crf", str(V["crf"]), "-preset", V.get("build_preset", V["preset"]), "-pix_fmt", "yuv420p", "-r", str(FPS)]
AENC = ["-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2"]


def run(cmd):
    subprocess.run(cmd, check=True)


def card_segment(png, seconds, out):
    """Still card with a fade in and a fade out, and silent audio."""
    fade = T["fade_s"]
    run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-framerate", str(FPS), "-t", str(seconds), "-i", str(png),
         "-f", "lavfi", "-t", str(seconds), "-i", "anullsrc=r=48000:cl=stereo",
         "-vf", f"fade=t=in:st=0:d={fade},fade=t=out:st={seconds - fade}:d={fade},format=yuv420p",
         *VENC, *AENC, "-shortest", str(out)])


def stage_segment(src, out):
    """Stage video with a fade in, and a fade to black after its card."""
    fade = T["fade_s"]
    d = pipeline.probe_duration(src)
    run(["ffmpeg", "-v", "error", "-y", "-i", str(src),
         "-vf", f"fade=t=in:st=0:d={fade},tpad=stop_mode=clone:stop_duration={fade},"
                f"fade=t=out:st={d:.3f}:d={fade},format=yuv420p",
         "-af", f"afade=t=in:st=0:d={fade},apad=pad_dur={fade}",
         *VENC, *AENC, "-t", f"{d + fade:.3f}", str(out)])


def stage_list(day_dirs, orient):
    """Return [(recorded, stage, file)] in the order shot, one clip per stage (the later clip wins)."""
    rows = []
    for d in day_dirs:
        state = pipeline.read_json(pipeline.meta_dir(d) / "state.json", {})
        for name, c in state.get("clips", {}).items():
            a = c.get("analysis", {})
            f = Path(d) / f"{c.get('label', '')} - {orient}.mp4"
            if a.get("status", "").startswith("ok") and c.get("label") and f.exists():
                rows.append((c["recorded"], a["stage"], f))
    rows.sort()
    latest = {}
    for rec, stage, f in rows:
        latest[stage] = (rec, stage, f)
    return sorted(latest.values())


def dates_of(day_dirs):
    ds = []
    for d in day_dirs:
        state = pipeline.read_json(pipeline.meta_dir(d) / "state.json", {})
        for c in state.get("clips", {}).values():
            if c.get("analysis", {}).get("status", "").startswith("ok"):
                r = c["recorded"]
                ds.append(f"{r[:4]}-{r[4:6]}-{r[6:8]}")
    return min(ds) if ds else "", max(ds) if ds else ""


def build(day_dirs, dest_dir, orient, info, label="", closing=True):
    w, h = V[orient]["width"], V[orient]["height"]
    stages = stage_list(day_dirs, orient)
    if not stages:
        print(f"{dest_dir.name}: no stage videos ({orient}), nothing to build", flush=True)
        return None
    first, last = dates_of(day_dirs)
    res = info["results"]
    division, shooter = res.get("division_name", ""), res.get("shooter", CFG["shooter"]["name"])
    m = res.get("match", {})
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        parts = []
        cards.title_card(w, h, info["name"], cards.pretty_date(first, last), division, shooter) \
            .convert("RGB").save(tmp / "title.png")
        card_segment(tmp / "title.png", T["title_card_s"], tmp / "p000.mp4")
        parts.append(tmp / "p000.mp4")
        for i, (_, stage, f) in enumerate(stages, 1):
            out = tmp / f"p{i:03d}.mp4"
            stage_segment(f, out)
            parts.append(out)
        if closing:   # a day video of a multi-day match has no closing card: only the combined video has it
            cards.closing_card(w, h, division, m.get("division"), m.get("overall"), shooter) \
                .convert("RGB").save(tmp / "close.png")
            card_segment(tmp / "close.png", T["closing_card_s"], tmp / "p999.mp4")
            parts.append(tmp / "p999.mp4")
        listing = tmp / "list.txt"
        listing.write_text("".join(f"file '{p}'\n" for p in parts))
        dest = Path(dest_dir) / f"Match - {orient}.mp4"
        dest.parent.mkdir(parents=True, exist_ok=True)
        run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing),
             "-c", "copy", "-movflags", "+faststart", str(dest)])
    print(f"{label}{dest}: {pipeline.probe_duration(dest):.1f} s, stages {[s[1] for s in stages]}", flush=True)
    return dest


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("day_dirs", nargs="+")
    ap.add_argument("--combined-dir")
    ap.add_argument("--match-data")
    ap.add_argument("--orientation", choices=["both", "horizontal", "vertical"], default="both")
    a = ap.parse_args()
    day_dirs = [Path(d) for d in a.day_dirs]
    orients = list(pipeline.ORIENTATIONS) if a.orientation == "both" else [a.orientation]
    match_data = Path(a.match_data) if a.match_data else day_dirs[0] / "match_data"
    files = pipeline.find_match_files(match_data)
    if not files:
        sys.exit(f"No match files in {match_data}")
    info = pipeline.load_info(files[0], match_data / "results.json")
    def one(orient):
        for d in day_dirs:
            build([d], d, orient, info, "day: ", closing=not a.combined_dir)
        if a.combined_dir:
            build(day_dirs, Path(a.combined_dir), orient, info, "combined: ")

    if V.get("build_parallel") and len(orients) > 1:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(len(orients)) as ex:
            list(ex.map(one, orients))   # list() raises an error from a worker
    else:
        for orient in orients:
            one(orient)


if __name__ == "__main__":
    main()
