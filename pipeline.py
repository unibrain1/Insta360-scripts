"""Core of the match video tools: analyze clips, render stage videos.

An input folder holds raw clips (PRO_VID_*.mp4). Nothing in it is changed.
The output folder (edited/<name>) gets:
  Stage N - horizontal.mp4 / Stage N - vertical.mp4   the stage videos
  match_data/                                        everything else:
    match_def.json, match_scores.json, results.json    the PractiScore data
    state.json                                       what was found and rendered for each clip
    overrides.json                                   your changes: skip, stage, beep, start, end, look_down
    cut_log.csv                                      the same as state.json, as a table

All settings are in config.json (see settings.py).
"""
import bisect
import csv
import datetime as dt
import hashlib
import json
import re
import subprocess
import tempfile
import threading
import wave
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import cards
import settings

CFG = settings.CFG
SR = 16000
FPS = CFG["video"]["fps"]
TZ = ZoneInfo(CFG["matching"]["camera_time_zone"])
ORIENTATIONS = ("horizontal", "vertical")


# ---------------------------------------------------------------- small helpers
def sha(obj):
    return hashlib.sha1(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:16]


def fingerprint(path):
    st = Path(path).stat()
    return f"{st.st_size}-{int(st.st_mtime)}"


def probe_duration(path):
    return float(subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)]))


def clip_start_utc(path):
    m = re.search(r"(\d{8})_(\d{6})", Path(path).name)
    local = dt.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S").replace(tzinfo=TZ)
    return local.astimezone(dt.timezone.utc)


# ---------------------------------------------------------------- audio
def extract_audio(src, wav, start=0.0, duration=None):
    """The sound of a clip as a wav file, from start for duration seconds (to the end when duration is None)."""
    cmd = ["ffmpeg", "-v", "error", "-y", "-ss", str(start), "-i", str(src)]
    if duration is not None:
        cmd += ["-t", f"{duration:.2f}"]
    subprocess.run(cmd + ["-vn", "-ac", "1", "-ar", str(SR), str(wav)], check=True)


def read_wav(path):
    with wave.open(str(path)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(float)


def find_beeps(x):
    """Return start times of steady tones between 2 and 4.5 kHz (at least 0.25 s)."""
    n = int(0.05 * SR)
    f = np.fft.rfftfreq(n, 1 / SR)
    band = (f > 2000) & (f < 4500)
    win = np.hanning(n)
    hits = []
    for i in range(0, len(x) - n, n):
        s = np.abs(np.fft.rfft(x[i:i + n] * win))
        b = s[band]
        k = b.argmax()
        hits.append((f[band][k], b[k] / (np.median(b) + 1e-9) > 6))
    beeps, run = [], []
    for idx, (freq, ok) in enumerate(hits + [(0, False)]):
        if ok and (not run or abs(freq - hits[run[-1]][0]) < 41):
            run.append(idx)
            continue
        if len(run) >= 5:
            beeps.append(run[0] * 0.05)
        run = [idx] if ok else []
    return beeps


def find_end_call(model, wav, offset):
    """Return (time just before "If you are finished", the last words heard, the last words with times)."""
    result = model.transcribe(
        str(wav), language="en", word_timestamps=True,
        initial_prompt=CFG["matching"]["end_call_prompt"], condition_on_previous_text=False, fp16=False)
    words = [w for seg in result["segments"] for w in seg.get("words", [])]
    text = "".join(x["word"] for x in words)[-100:]
    heard = [[x["word"].strip(), round(offset + x["start"], 2)] for x in words][-25:]
    margin = CFG["timing"]["stop_before_end_call_s"]
    for i, w in enumerate(words):
        if "unload" in w["word"].lower():
            start = w["start"]
            for back in words[max(0, i - 6):i]:  # find the word "If" before it
                if re.fullmatch(r"\W*if\W*", back["word"].lower()):
                    start = back["start"]
                    break
            else:
                start = w["start"] - 1.5
            return offset + start - margin, text, heard
    return None, text, heard


def onset_envelope(x):
    d = np.diff(x, prepend=0)
    n = int(0.005 * SR)
    e = np.sqrt((d[:len(d) // n * n].reshape(-1, n) ** 2).mean(axis=1))
    return e, n / SR


def best_audio_score(e, step, beep, shots, span=0.25):
    """The audio score of a beep time, tried a little earlier and later. Return (score, beep time).

    The beep tone is found within about 0.1 s, but the sound fit is sharp: a shift of 0.1 s can change it a lot.
    """
    best = (audio_score(e, step, beep, shots), beep)
    for i in range(-int(span / 0.05), int(span / 0.05) + 1):
        b = beep + i * 0.05
        if b <= 0 or i == 0:
            continue
        s = audio_score(e, step, b, shots)
        if s > best[0]:
            best = (s, b)
    return best


def audio_score(e, step, beep, shots):
    """How well loud onsets fit beep + shot times. About 1.5 to 2.5 is chance."""
    vals = []
    for t in shots:
        i = int(round((beep + t) / step))
        lo, hi = max(i - 5, 4), min(i + 6, len(e) - 1)
        if hi <= lo:
            continue
        vals.append(max((e[j] + 1) / (e[max(j - 4, 0):j].mean() + 1) for j in range(lo, hi)))
    return float(np.mean(vals)) if vals else 0.0


# ---------------------------------------------------------------- match data
def load_stages(scores_path, shooter):
    """Return the stage records of one shooter: stage, time, shot times, record time."""
    data = json.load(open(scores_path))
    out = []
    for st in data["match_scores"]:
        for s in st["stage_stagescores"]:
            if s["shtr"] != shooter:
                continue
            meta = next((m for m in s.get("meta", []) if m.get("k") == "string0"), None)
            if not s.get("str") and not meta:
                continue                  # no timer data: a chrono stage or a stage not shot. It has no video.
            shots = []
            if meta and ";" in meta["v"]:
                shots = [float(v) for v in meta["v"].split(";")[0].split(",") if v]
            stamp = (meta or {}).get("t") or s.get("mod")
            out.append({
                "stage": int(st["stage_number"]),
                "time": float(s["str"][0]) if s.get("str") else (shots[-1] if shots else 0.0),
                "shots": shots,
                "at": dt.datetime.strptime(stamp[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=dt.timezone.utc),
            })
    return out


def resolve_shooter(match_def, member, name):
    """Find the shooter id by member number. If that fails, find it by name."""
    shooters = json.load(open(match_def))["match_shooters"]
    found = [x for x in shooters
             if member and str(x.get("sh_id", "")).strip().upper() == str(member).upper()]
    how = f"member {member}"
    if not found and name:
        want = " ".join(name.lower().split())
        found = [x for x in shooters
                 if " ".join(f"{x.get('sh_fn', '')} {x.get('sh_ln', '')}".lower().split()) == want]
        how = f"name {name}"
    if len(found) != 1:
        raise ValueError(f"{how}: found {len(found)} shooters in {match_def}")
    return found[0]["sh_uuid"], how


def find_match_files(match_data):
    d = Path(match_data)
    defs = sorted(d.glob("*_match_def.json"))
    scores = sorted(d.glob("*_match_scores.json"))
    if len(defs) == 1 and len(scores) == 1:
        return defs[0], scores[0]
    return None


def load_info(match_def_path, results_path):
    defn = json.load(open(match_def_path))
    res = json.load(open(results_path)) if Path(results_path).exists() else {}
    return {
        "name": cards.clean_match_name(defn.get("match_name", "")),
        "date": defn.get("match_date", ""),
        "stage_names": {int(s["stage_number"]): s.get("stage_name", "") for s in defn.get("match_stages", [])},
        "results": res,
    }


def match_beep_stage(stages, beeps, clip_start, x, forced_stage=None, forced_beep=None):
    """Pick the (beep, stage). Return (beep, rec, gap, score, note), or None parts.

    For each beep take the score record nearest in time (within the maximum gap).
    Score each candidate by how well the audio fits the shot list. Take the best.
    """
    m = CFG["matching"]
    e, step = onset_envelope(x)
    cands = []
    for b in ([forced_beep] if forced_beep is not None else beeps):
        beep_utc = clip_start + dt.timedelta(seconds=b)
        near = None
        for rec in stages:
            if forced_stage is not None and rec["stage"] != forced_stage:
                continue
            gap = (rec["at"] - (beep_utc + dt.timedelta(seconds=rec["time"]))).total_seconds()
            if (abs(gap) <= m["max_time_gap_s"] or forced_stage is not None) and \
                    (near is None or abs(gap) < abs(near[0])):
                near = (gap, rec)
        if near:
            if forced_beep is not None:
                score, b2 = audio_score(e, step, b, near[1]["shots"]), b       # your beep time is used as it is
            else:
                score, b2 = best_audio_score(e, step, b, near[1]["shots"])
            cands.append((score, -abs(near[0]), b2, near[1], near[0]))
    note = "; ".join(f"beep {c[2]:.1f} stage {c[3]['stage']} gap {c[4]:.0f}s audio {c[0]:.1f}" for c in cands)
    if cands:
        score, _, b, rec, gap = max(cands, key=lambda c: (c[0], c[1]))
        return b, rec, gap, score, note
    return None, None, None, None, note


# ---------------------------------------------------------------- overlay and Gyroflow
def make_overlay_frames(rec, beep_in_clip, clip_len, box):
    """Yield one RGBA frame (bytes) of the shot overlay for each video frame."""
    o = CFG["overlay"]
    bw, bh = box
    big = ImageFont.truetype(CFG["paths"]["font"], o["timer_font_px"])
    small = ImageFont.truetype(CFG["paths"]["font"], o["line_font_px"])
    label = ImageFont.truetype(CFG["paths"]["font"], o["label_font_px"])
    txt = o["text"]
    shots = rec["shots"] if rec else []
    total = rec["time"] if rec else None
    bg = settings.tuple_color(o["background"])
    c_timer, c_label, c_shot = (settings.tuple_color(o[k]) for k in ("timer_color", "label_color", "shot_color"))
    for i in range(int(clip_len * FPS)):
        t = max(0.0, i / FPS - beep_in_clip)  # seconds since the beep, 0.00 before it
        if total is not None:
            t = min(t, total)
        n = bisect.bisect_right(shots, t + 1e-6)
        img = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((0, 0, bw - 1, bh - 1), o["corner_radius"], fill=bg)
        d.text((24, 6), f"{t:.2f}", font=big, fill=c_timer)
        d.text((bw - 24, 62), txt["time"], font=label, fill=c_label, anchor="ra")
        if rec and shots:
            if n:
                split = shots[n - 1] - (shots[n - 2] if n > 1 else 0.0)
                line = f"{txt['shot']} {n}   {txt['split']} {split:.2f}"
            else:
                line = txt["no_shot_yet"]
            d.text((24, 112), line, font=small, fill=c_shot)
        yield img.tobytes()


def make_project(src, tmp):
    """Let Gyroflow read the clip and write a project file. Return the project as a dict."""
    link = Path(tmp) / "clip.mp4"
    link.symlink_to(Path(src).resolve())
    r = subprocess.run([CFG["paths"]["gyroflow"], "--export-project", "2", "-f", str(link)],
                       capture_output=True, text=True, timeout=600)
    proj = Path(tmp) / "clip.gyroflow"
    if not proj.exists():
        raise RuntimeError("Gyroflow could not read the clip: " + (r.stderr or r.stdout)[-300:])
    return json.load(open(proj))


def stage_video_encoder(v):
    """ffmpeg video encoder arguments for the stage video: x264, or the Mac video chip (much faster)."""
    if v.get("stage_encoder") == "videotoolbox":
        return ["-c:v", "h264_videotoolbox", "-b:v", f"{v.get('stage_bitrate_mbps', 30)}M", "-profile:v", "high", "-pix_fmt", "yuv420p"]
    return ["-c:v", "libx264", "-crf", str(v["crf"]), "-preset", v["preset"], "-pix_fmt", "yuv420p"]


def render_orientation(base, tmp, dest, start, end, beep, rec, orient, card_img, look_down):
    v = CFG["video"]
    g = v[orient]
    fr = CFG["framing"]
    box = CFG["overlay"]["box"][orient]
    d = json.loads(json.dumps(base))
    st = d["stabilization"]
    st["horizon_lock_amount"] = float(fr["horizon_lock_percent"])
    st["horizon_lock_roll"] = 0.0
    st["fov"] = g["fov"]
    st["additional_rotation"] = [float(look_down), 0.0, 0.0]
    for p in st["smoothing_params"]:
        if p["name"].startswith("smoothness"):
            p["value"] = fr["smoothness"]
    d["trim_ranges_ms"] = [[start * 1000.0, end * 1000.0]]
    d["output"].update(codec="H.264/AVC", output_width=g["width"], output_height=g["height"],
                       bitrate=float(fr["intermediate_mbps"]), output_folder=Path(tmp).resolve().as_uri(),
                       output_filename=f"{orient}_stab.mp4")
    proj = Path(tmp) / f"{orient}.gyroflow"
    json.dump(d, open(proj, "w"))
    r = subprocess.run([CFG["paths"]["gyroflow"], "-f", str(proj)], capture_output=True, text=True, timeout=3600)
    stab = Path(tmp) / f"{orient}_stab.mp4"
    if r.returncode or not stab.exists():
        raise RuntimeError("Gyroflow render failed: " + (r.stderr or r.stdout)[-300:])

    # shot overlay, then freeze the last frame with the stage card on it
    card_s = CFG["timing"]["stage_card_s"]
    dur = probe_duration(stab)
    card_png = Path(tmp) / f"{orient}_card.png"
    card_img.save(card_png)
    x, y = box["x"], g["height"] - box["y_from_bottom"]
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(stab),
           "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{box['width']}x{box['height']}", "-r", str(FPS), "-i", "-",
           "-framerate", str(FPS), "-loop", "1", "-i", str(card_png),
           "-filter_complex",
           f"[0:v]tpad=stop_mode=clone:stop_duration={card_s}[a];"
           f"[a][1:v]overlay={x}:{y}:eof_action=pass[b];"
           f"[b][2:v]overlay=0:0:enable='gte(t,{dur:.3f})'[o];"
           f"[0:a]apad=pad_dur={card_s}[aa]",
           "-map", "[o]", "-map", "[aa]", "-t", f"{dur + card_s:.3f}", "-r", str(FPS),
           *stage_video_encoder(v), "-c:a", "aac", "-b:a", "160k", str(dest)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    def feed():
        try:
            for frame in make_overlay_frames(rec, beep - start, end - start, (box["width"], box["height"])):
                proc.stdin.write(frame)
        except BrokenPipeError:
            pass
        finally:
            try:
                proc.stdin.close()
            except BrokenPipeError:
                pass

    th = threading.Thread(target=feed)
    th.start()
    code = proc.wait()
    th.join()
    if code:
        raise RuntimeError("ffmpeg failed while drawing the overlay")


# ---------------------------------------------------------------- state files
def read_json(path, default):
    try:
        return json.load(open(path))
    except (OSError, ValueError):
        return default


def write_json(path, obj):
    tmp = Path(str(path) + ".tmp")
    json.dump(obj, open(tmp, "w"), indent=1, default=str)
    tmp.replace(path)


# ---------------------------------------------------------------- analysis
def estimate_clock_offset(paths, stages, max_hours=6, step_s=30, tol_s=120):
    """Find the error of the camera clock. Return the seconds to add to the clip times.

    A clip lies in the right place when a score of yours was saved while it ran (give or take tol_s).
    Try every shift from -max_hours to +max_hours. Keep the shift that places the most clips.
    The error can be a whole number of hours and some minutes, so the shift is not rounded to hours.
    A shift of 0 wins when it is as good as the best one. Of several equal shifts, the one nearest to 0 wins.
    """
    spans = []
    for p in paths:
        try:
            spans.append((clip_start_utc(p), probe_duration(p)))
        except (OSError, ValueError, subprocess.CalledProcessError):
            continue
    if not spans or not stages:
        return 0.0
    stamps = sorted(s["at"] for s in stages)

    def fits(shift):
        n = 0
        for start, length in spans:
            lo = start + dt.timedelta(seconds=shift - tol_s)
            hi = start + dt.timedelta(seconds=shift + length + tol_s)
            n += any(lo <= t <= hi for t in stamps)
        return n

    shifts = list(range(-max_hours * 3600, max_hours * 3600 + 1, step_s))
    counts = {k: fits(k) for k in shifts}
    best = max(counts.values())
    if counts[0] == best:
        return 0.0
    plateaus, cur = [], []                      # runs of neighbouring shifts that place the best number of clips
    for k in shifts:
        if counts[k] == best:
            cur.append(k)
        elif cur:
            plateaus.append(cur)
            cur = []
    if cur:
        plateaus.append(cur)
    middle = min(plateaus, key=lambda pl: abs((pl[0] + pl[-1]) / 2))
    return float(round((middle[0] + middle[-1]) / 2 / 10) * 10)


def is_black_clip(src, samples=5):
    """True when the picture is black in every one of a few frames (the camera was in a bag).

    Look at frames spread over the clip. A frame is black when its mean brightness is below 14 of 255 and
    its brightest point is below 30. (A black picture is about 6 to 8: the black level is not 0.)
    """
    try:
        length = probe_duration(src)
    except (OSError, ValueError, subprocess.CalledProcessError):
        return False
    seen = 0
    for i in range(samples):
        t = length * (0.1 + 0.8 * i / max(1, samples - 1))
        raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", str(src), "-frames:v", "1",
                              "-vf", "scale=64:64,format=gray", "-f", "rawvideo", "-"], capture_output=True).stdout
        if len(raw) < 64 * 64:
            continue
        a = np.frombuffer(raw, dtype=np.uint8)
        seen += 1
        if a.mean() >= 14 or a.max() >= 30:
            return False
    return seen >= 2


def mark_black(a, src):
    """Change the status of an unmatched clip to 'not a stage run' when its picture is black."""
    if is_black_clip(src):
        a["status"] = "not a stage run (all black: the camera was in a bag?)"
        a["black"] = True
    return a


def analyze_clip(model_getter, src, stages, ov, cache, offset_s=0.0):
    """Find the beep, the stage and the end of one clip. Return a dict.

    ov holds your changes for this clip (skip, stage, beep, start, end, start_pad, end_pad).
    cache is a dict (stored in state.json) that keeps the end call of a clip by its start time.
    """
    t = CFG["timing"]
    a = {"status": "", "beeps": [], "note": "", "text": ""}
    if ov.get("skip"):
        a["status"] = "skipped by you"
        return a
    if ov.get("not_stage"):
        a["status"] = "not a stage run (confirmed by you)"
        return a
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "a.wav"
        extract_audio(src, wav)
        x = read_wav(wav)
        beeps = find_beeps(x)
        a["beeps"] = [round(b, 2) for b in beeps]
        forced_beep = ov.get("beep")
        if not beeps and forced_beep is None:
            a["status"] = "no beep"
            return mark_black(a, src)
        beep, rec, gap, score, note = match_beep_stage(
            stages, beeps, clip_start_utc(src) + dt.timedelta(seconds=offset_s), x,
            forced_stage=ov.get("stage"), forced_beep=forced_beep)
        a["note"] = note
        if rec is None:
            a["status"] = "no stage match"
            return mark_black(a, src)
        m = CFG["matching"]
        forced = ov.get("stage") is not None or forced_beep is not None
        a.update(beep=round(beep, 2), stage=rec["stage"], gap_s=round(gap), audio=round(score, 1),
                 time=rec["time"], shots=len(rec["shots"]))
        if not forced and abs(gap) > m["close_time_gap_s"] and score < m["min_audio_score"]:
            a["status"] = "no stage match (weak: large time gap and the audio does not fit)"
            return mark_black(a, src)
        start = max(0.0, beep - t["keep_before_beep_s"])
        last_shot = beep + (max(rec["shots"]) if rec["shots"] else rec["time"])
        if ov.get("start") is not None:
            start = float(ov["start"])
        a["start"] = round(start, 2)
        length = probe_duration(src)
        a["clip_length"] = round(length, 2)
        if ov.get("end") is not None:
            end, tail = float(ov["end"]), " (end set by you)"
        else:
            fp = fingerprint(src)
            key = f"{fp}@{start:.2f}"
            if key not in cache:
                # The end call does not depend on the exact start. Reuse a saved result for a start within 3 s.
                for k in cache:
                    if k.startswith(fp + "@") and abs(float(k.split("@")[1]) - start) < 3.0:
                        key = k
                        break
            if key not in cache:
                wav2 = Path(tmp) / "b.wav"
                # The RO calls "If you are finished" soon after your last shot. A clip can run for 5 minutes
                # (the camera is left on), so listen only to the part that can hold the call.
                window = t.get("end_call_window_s")
                # A later beep (within 60 s) could be the real start, so the window reaches its run too.
                latest = max([last_shot] + [b + rec["time"] for b in beeps if 0 < b - beep <= 60 and b + rec["time"] <= length])
                upto = min(length, latest + float(window)) if window else length
                extract_audio(src, wav2, start, max(1.0, upto - start))
                end_call, text, heard = find_end_call(model_getter(), wav2, start)
                cache[key] = {"end": end_call, "text": text, "words": heard}
            end, a["text"] = cache[key]["end"], cache[key]["text"]
            a["end_words"] = cache[key].get("words")
            tail = ""
            moved = None
            if not forced and end is not None and len(beeps) > 1:
                # The RO calls "If you are finished" a few seconds after your last shot. If that call is
                # far later than this beep plus your time, another beep of the clip is the real start.
                call, delay = end + t["stop_before_end_call_s"], t["max_end_call_delay_s"]
                if call - (beep + rec["time"]) > delay:
                    fits = [b for b in beeps if abs(b - beep) > 0.5 and 0 <= call - (b + rec["time"]) <= delay]
                    if fits:
                        moved = min(fits, key=lambda b: call - (b + rec["time"]))
            if moved is not None:
                old = beep
                beep = moved
                a["beep"] = round(beep, 2)
                a["gap_s"] = round((rec["at"] - (clip_start_utc(src) + dt.timedelta(seconds=offset_s + beep + rec["time"])))
                                   .total_seconds())
                a["note"] += f"; beep moved from {old:.1f} to {beep:.1f}: the end call fits better"
                if ov.get("start") is None:
                    start = max(0.0, beep - t["keep_before_beep_s"])
                    a["start"] = round(start, 2)
                last_shot = beep + (max(rec["shots"]) if rec["shots"] else rec["time"])
                tail = " (beep changed: end call fits better)"
            reason = f"end call heard at {end + t['stop_before_end_call_s']:.1f} s" if end is not None else ""
            if end is None:  # no end call is fine: stop a little after the last shot
                end = min(length, last_shot + t["tail_without_end_call_s"])
                tail, reason = " (no end call)", f"no end call: last shot + {t['tail_without_end_call_s']:g} s"
            elif end < last_shot + t["min_after_last_shot_s"]:
                # The end call time is wrong or too close to the last shot. Keep the last shot on screen.
                end = last_shot + t["min_after_last_shot_s"]
                tail, reason = " (end moved: after the last shot)", f"end call time was before the last shot: last shot + {t['min_after_last_shot_s']:g} s"
        if ov.get("end") is not None:
            reason = "end set by you"
        if ov.get("start_pad") is not None:
            start = max(0.0, start + float(ov["start_pad"]))
            a["start"] = round(start, 2)
        if ov.get("end_pad") is not None:
            end += float(ov["end_pad"])
            reason += f", {float(ov['end_pad']):+g} s by you"
        end = min(end, length)
        if last_shot > length + 0.05:
            # The camera stopped before the run ended. No setting can fix this.
            a["warning"] = f"Footage ends {last_shot - length:.1f} s before your last shot"
        a["last_shot"] = round(last_shot, 2)
        a["end_reason"] = reason
        a["end"] = round(end, 2)
        a["status"] = "ok" + tail
        a["rec"] = {"stage": rec["stage"], "time": rec["time"], "shots": rec["shots"]}
    return a


def assign_labels(clips):
    """Give each ok clip a label: 'Stage N', or 'Stage N (2)' for a later clip of the same stage."""
    ok = sorted((c for c in clips.values() if c["analysis"].get("status", "").startswith("ok")),
                key=lambda c: c["recorded"])
    used = {}
    for c in clips.values():
        c["label"] = ""
    for c in ok:
        stage = c["analysis"]["stage"]
        used[stage] = used.get(stage, 0) + 1
        c["label"] = f"Stage {stage}" + (f" ({used[stage]})" if used[stage] > 1 else "")


# ---------------------------------------------------------------- folder run
def stage_card_for(info, rec, w, h):
    res = info["results"]
    st = (res.get("stages") or {}).get(str(rec["stage"]), {})
    return cards.stage_card(w, h, rec["stage"], info["stage_names"].get(rec["stage"], ""),
                            rec["time"], res.get("division_name", ""), st.get("division"), st.get("overall"))


def render_clip_job(job):
    """Render one clip in each orientation of job["todo"]. Run in a worker process. Return None or an error text."""
    try:
        with tempfile.TemporaryDirectory() as tmp:
            base = make_project(job["src"], tmp)
            for o in job["todo"]:
                g = CFG["video"][o]
                render_orientation(base, tmp, job["outs"][o], job["start"], job["end"], job["beep"], job["rec"], o,
                                   stage_card_for(job["info"], job["rec"], g["width"], g["height"]), job["look_down"])
        return None
    except Exception as e:  # report it to the main process
        return str(e)


def run_jobs(jobs, clips, state, state_path, progress, workers):
    """Render the clips, several at the same time. The Gyroflow step does not use the whole Mac, so 3 at once is faster."""
    def finish(job, err):
        c = clips[job["name"]]
        if err is None:
            for o in job["todo"]:
                c.setdefault("render_keys", {})[o] = job["key"]
            c["outputs"] = {**c.get("outputs", {}), **{o: Path(f).name for o, f in job["outs"].items()}}
            progress(f"  done: {job['label']}")
        else:
            c["analysis"]["status"] = f"error: {err}"
            progress(f"  FAILED: {err}")
        write_json(state_path, state)

    if workers <= 1 or len(jobs) <= 1:
        for job in jobs:
            progress(f"Rendering {job['name']} as {job['label']}")
            finish(job, render_clip_job(job))
        return
    from concurrent.futures import ProcessPoolExecutor, as_completed
    with ProcessPoolExecutor(min(workers, len(jobs))) as ex:
        futures = {}
        for job in jobs:
            progress(f"Rendering {job['name']} as {job['label']}")
            futures[ex.submit(render_clip_job, job)] = job
        for fut in as_completed(futures):
            finish(futures[fut], fut.result())


def run_folder(input_dir, out_dir, match_data=None, orientations=ORIENTATIONS, progress=print,
               force=False, dry_run=False, only=None):
    """Analyze every clip in input_dir and render its stage videos into out_dir.

    Raw clips are not changed. Clips that are already rendered with the same settings are skipped.
    only: a list of clip file names to handle, or None for all of them.
    Return the clips dict that is stored in state.json.
    """
    input_dir, out_dir = Path(input_dir), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    match_data = Path(match_data) if match_data else out_dir / "match_data"
    files = find_match_files(match_data)
    if not files:
        raise FileNotFoundError(f"No match_def/match_scores JSON files in {match_data}")
    shooter, how = resolve_shooter(files[0], CFG["shooter"]["member_number"], CFG["shooter"]["name"])
    progress(f"Shooter found by {how}")
    stages = load_stages(files[1], shooter)
    info = load_info(files[0], match_data / "results.json")

    meta = meta_dir(out_dir)
    state_path, ov_path = meta / "state.json", meta / "overrides.json"
    state = read_json(state_path, {"version": 1, "clips": {}, "end_cache": {}})
    overrides = read_json(ov_path, {})
    clips = state.setdefault("clips", {})
    cache = state.setdefault("end_cache", {})

    paths = sorted(p for p in input_dir.glob("PRO_VID_*.mp4"))
    if only:
        paths = [p for p in paths if p.name in only]
    model_holder = {}

    def model_getter():
        if "m" not in model_holder:
            import whisper
            progress("Loading the speech model")
            model_holder["m"] = whisper.load_model(CFG["matching"]["whisper_model"])
        return model_holder["m"]

    fixed_h = overrides.get("_folder", {}).get("clock_offset_hours", CFG["matching"].get("clock_offset_hours"))
    if fixed_h is None:
        offset_s = estimate_clock_offset(paths, stages)
        if offset_s:
            m_, sec = divmod(abs(int(offset_s)) // 60, 60)
            progress(f"The camera clock is {m_}h {sec:02d}min {'behind' if offset_s > 0 else 'ahead'}. Clip times are corrected.")
    else:
        offset_s = float(fixed_h) * 3600.0
    state["clock_offset_s"] = offset_s
    state.pop("clock_offset_h", None)

    for p in paths:  # pass 1: analysis
        c = clips.setdefault(p.name, {})
        c.update(src=str(p), recorded=re.search(r"\d{8}_\d{6}", p.name).group(0), fp=fingerprint(p))
        progress(f"Analyzing {p.name}")
        try:
            c["analysis"] = analyze_clip(model_getter, p, stages, overrides.get(p.name, {}), cache, offset_s)
        except Exception as e:  # keep going with the other clips
            c["analysis"] = {"status": f"error: {e}"}
        progress(f"  {p.name}: {c['analysis'].get('status')}")
        write_json(state_path, state)

    assign_labels(clips)
    write_json(state_path, state)

    if not dry_run:  # pass 2: render
        progress(f"Stage videos to make: {sum(1 for c in clips.values() if c['analysis'].get('status', '').startswith('ok'))}")
        cfg_key = sha({k: CFG[k] for k in ("framing", "video", "overlay", "cards", "timing")})
        jobs = []
        for p in paths:
            c = clips[p.name]
            a = c["analysis"]
            if not a.get("status", "").startswith("ok"):
                continue
            ov = overrides.get(p.name, {})
            look_down = float(ov.get("look_down", CFG["framing"]["look_down_deg"]))
            key = sha([cfg_key, a["start"], a["end"], a["beep"], a["rec"], c["fp"], look_down,
                       info["results"].get("stages", {}).get(str(a["stage"])), info["results"].get("division_name"),
                       info["stage_names"].get(a["stage"])])
            outs = {o: out_dir / f"{c['label']} - {o}.mp4" for o in orientations}
            keys = c.setdefault("render_keys", {})
            c.pop("render_key", None)   # the old single key (both orientations)
            # Each orientation has its own key, so a later run can add the other one and keep this one.
            todo = [o for o in orientations if force or keys.get(o) != key or not outs[o].exists()]
            if not todo:
                progress(f"{p.name}: {c['label']} is up to date")
                c["outputs"] = {**c.get("outputs", {}), **{o: f.name for o, f in outs.items()}}
                continue
            jobs.append({"name": p.name, "src": str(p), "label": c["label"], "start": a["start"], "end": a["end"],
                         "beep": a["beep"], "rec": dict(a["rec"]), "todo": todo, "outs": {o: str(outs[o]) for o in orientations},
                         "look_down": look_down, "info": info, "key": key})
        run_jobs(jobs, clips, state, state_path, progress, int(CFG["video"].get("render_jobs", 1)))

    # drop outputs of labels that no longer exist (a clip was re-assigned or skipped)
    wanted = {f"{c['label']} - {o}.mp4" for c in clips.values() if c.get("label") for o in ORIENTATIONS}
    if not dry_run:
        for f in out_dir.glob("Stage * - *.mp4"):
            if f.name not in wanted:
                f.unlink()
    write_log(out_dir, clips)
    write_json(state_path, state)
    return clips


META_FILES = ("state.json", "overrides.json", "cut_log.csv")


def meta_dir(out_dir):
    """The folder for the data files of an output folder: out_dir/match_data. Move old files there."""
    d = Path(out_dir) / "match_data"
    for name in META_FILES:
        old = Path(out_dir) / name
        if old.is_file() and not (d / name).exists():
            d.mkdir(parents=True, exist_ok=True)
            old.rename(d / name)
    return d


def write_log(out_dir, clips):
    fields = ["clip", "label", "status", "warning", "stage", "beep", "start", "end", "gap_s", "audio", "shots", "note"]
    with open(meta_dir(out_dir) / "cut_log.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fields)
        w.writeheader()
        for name, c in sorted(clips.items()):
            a = c.get("analysis", {})
            w.writerow({"clip": name, "label": c.get("label", ""), "status": a.get("status", ""), "warning": a.get("warning", ""),
                        "stage": a.get("stage", ""), "beep": a.get("beep", ""), "start": a.get("start", ""),
                        "end": a.get("end", ""), "gap_s": a.get("gap_s", ""), "audio": a.get("audio", ""),
                        "shots": a.get("shots", ""), "note": a.get("note", "")})
