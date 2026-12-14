#!/opt/homebrew/Cellar/openai-whisper/20250625_8/libexec/bin/python
"""Local app for the match video workflow. It listens on 127.0.0.1 only.

  server.py [--port 8765]

The app page (ui/index.html) lists the folders, groups multi-day matches, and takes a
PractiScore match (URL and data) for each group from the Chrome extension. When every
group has data or is skipped, the Process button runs the pipeline in the background.

Every /api call needs the token. The token is in edited/_app/token and is put in the app page,
and the extension reads it from that page.
"""
import argparse
import os
import signal
import datetime as dt
import json
import plistlib
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import grouping  # noqa: E402
import pipeline  # noqa: E402
import review  # noqa: E402
import settings  # noqa: E402
import youtube  # noqa: E402

CFG = settings.CFG
SCRIPTS = HERE.parent
BY_DATE = Path(CFG["paths"]["by_date"])
EDITED = Path(CFG["paths"]["edited"])
APP_DIR = EDITED / "_app"
QUEUE_FILE = APP_DIR / "queue.json"
TOKEN_FILE = APP_DIR / "token"
PYTHON = sys.executable
LOCK = threading.RLock()
PROGRESS = {"running": False, "lines": [], "current": "", "match_no": 0, "matches_total": 0, "phase": "", "step_done": 0, "step_total": 0, "mode": "", "steps": 3}
CAPTURE = {"text": "", "kind": "info", "at": 0, "pending": "", "problems": [], "detail": None}   # last message from the extension


# ---------------------------------------------------------------- queue file
def load_queue():
    try:
        q = json.load(open(QUEUE_FILE))
    except (OSError, ValueError):
        q = {}
    q.setdefault("matches", [])
    q.setdefault("adhoc", [])       # [{"name":..., "path":...}] folders outside by_date
    q.setdefault("next_id", 1)
    q.setdefault("active", "")      # the match the extension fills next
    return q


def save_queue(q):
    APP_DIR.mkdir(parents=True, exist_ok=True)
    tmp = QUEUE_FILE.with_suffix(".tmp")
    json.dump(q, open(tmp, "w"), indent=1)
    tmp.replace(QUEUE_FILE)


def folder_path(q, name):
    for a in q["adhoc"]:
        if a["name"] == name:
            return Path(a["path"])
    return BY_DATE / name


def all_folders(q):
    names = grouping.list_folders(BY_DATE) if BY_DATE.exists() else []
    names += [a["name"] for a in q["adhoc"] if a["name"] not in names]
    return names


def count_clips(path):
    return len(list(Path(path).glob("PRO_VID_*.mp4")))


def sync_matches(q):
    """Add a match (a suggested group) for every folder that is not in any match yet."""
    known = {f for m in q["matches"] for f in m["folders"]}
    new = [n for n in all_folders(q) if n not in known]
    changed = False
    for g in grouping.suggest_groups(new):
        q["matches"].append({"id": f"m{q['next_id']}", "title": grouping.group_title(g), "folders": g,
                             "url": "", "state": "needs_data", "message": ""})
        q["next_id"] += 1
        changed = True
    # a match is only ready while its data files exist (you may have deleted them)
    for m in q["matches"]:
        if m["state"] in ("ready", "review", "done", "error") and not all(has_data(f) for f in m["folders"]):
            m["state"], m["message"], changed = "needs_data", "The match data is gone. Capture it again.", True
    # forget folders that no longer exist
    for m in q["matches"]:
        keep = [f for f in m["folders"] if folder_path(q, f).exists()]
        if keep != m["folders"]:
            m["folders"], changed = keep, True
    before = len(q["matches"])
    q["matches"] = [m for m in q["matches"] if m["folders"]]
    return changed or before != len(q["matches"])


def find_match(q, mid):
    for m in q["matches"]:
        if m["id"] == mid:
            return m
    raise KeyError(mid)


def match_data_dir(folder):
    return EDITED / folder / "match_data"


def has_data(folder):
    d = match_data_dir(folder)
    return bool(list(d.glob("*_match_def.json")) and list(d.glob("*_match_scores.json")) and (d / "results.json").exists())


_STATE_CACHE = {}   # state.json path -> (mtime, stages found)


def stages_found(folder):
    """Stage numbers that have a stage video in a folder (read from its state.json)."""
    p = pipeline.meta_dir(EDITED / folder) / "state.json"
    try:
        mt = p.stat().st_mtime
    except OSError:
        return []
    if _STATE_CACHE.get(str(p), (0, 0))[0] != mt:
        st = pipeline.read_json(p, {})
        found = sorted({c["analysis"]["stage"] for c in st.get("clips", {}).values()
                        if c.get("analysis", {}).get("status", "").startswith("ok") and c["analysis"].get("stage") is not None})
        _STATE_CACHE[str(p)] = (mt, found)
    return _STATE_CACHE[str(p)][1]


def stage_summary(m):
    """For the card: how many of your stages have a video, and which do not."""
    found, per = set(), {}
    for f in m["folders"]:
        s = stages_found(f)
        per[f] = len(s)
        found |= set(s)
    total, chrono = set(), set()
    for f in m["folders"]:
        res = pipeline.read_json(match_data_dir(f) / "results.json", {})
        total |= {int(k) for k in (res.get("stages") or {})}
        for dfile in match_data_dir(f).glob("*_match_def.json"):
            for st in pipeline.read_json(dfile, {}).get("match_stages", []):
                if str(st.get("stage_scoretype", "")).lower() == "chrono":
                    chrono.add(int(st["stage_number"]))
    total -= chrono          # a chrono stage has no shots and no video
    # Clips that are not used: how many you have looked at (marked not a stage run, or given a stage)
    unused = reviewed = 0
    for f in m["folders"]:
        meta = pipeline.meta_dir(EDITED / f)
        st = pipeline.read_json(meta / "state.json", {})
        ov = pipeline.read_json(meta / "overrides.json", {})
        for name, c in st.get("clips", {}).items():
            a = c.get("analysis", {})
            if a.get("status", "").startswith("ok") and "stage" not in ov.get(name, {}):
                continue
            if a.get("status", "").startswith("skipped"):
                continue
            unused += 1
            o = ov.get(name, {})
            if o.get("not_stage") or "stage" in o or a.get("black") or a.get("status", "").startswith("not a stage run"):
                reviewed += 1
    return {"found": len(found & total) if total else len(found), "total": len(total),
            "missing": sorted(total - found), "chrono": sorted(chrono), "per_folder": per,
            "unused": unused, "unused_reviewed": reviewed}


def public_state(q):
    out = []
    for m in q["matches"]:
        folders = [{"name": f, "clips": count_clips(folder_path(q, f)), "has_data": has_data(f),
                    "adhoc": any(a["name"] == f for a in q["adhoc"])} for f in m["folders"]]
        summ = stage_summary(m) if m["state"] in ("review", "done", "error") else None
        if summ:
            for f in folders:
                f["stage_videos"] = summ["per_folder"].get(f["name"], 0)
        loc = youtube.location_for(m["title"]) if m.get("youtube") else None
        out.append({**m, "folders": folders, "combined": len(m["folders"]) > 1, "place": loc["name"] if loc else "",
                    "suggest": suggest_for(q, m) if m["state"] == "needs_data" else None,
                    "stages": {k: v for k, v in summ.items() if k != "per_folder"} if summ else None})
    return {"matches": out, "progress": PROGRESS, "shooter": CFG["shooter"], "active": q.get("active", ""), "capture": CAPTURE,
            "youtube": {"connected": youtube.connected(), "client_file": youtube.SECRET_FILE.exists(), "privacy": youtube.Y["privacy"]}}


# ---------------------------------------------------------------- review editor
def match_of_folder(q, folder):
    for m in q["matches"]:
        if folder in m["folders"]:
            return m
    raise KeyError(folder)


def _raw_length(folder, clip):
    try:
        with LOCK:
            q = load_queue()
        return round(pipeline.probe_duration(folder_path(q, folder) / clip), 1)
    except Exception:
        return None


def learning_log(record):
    """Keep what you decided about a clip, with what the tool saw. Used later to tune the matching."""
    try:
        with open(APP_DIR / "learning.jsonl", "a") as fh:
            fh.write(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%S"), **record}) + "\n")
    except OSError:
        pass


def review_state(q, mid):
    m = find_match(q, mid)
    busy = m["state"] == "processing"   # the files change while the match is processed
    folders = [{"name": f, **review.list_clips(EDITED, f, busy, folder_path(q, f))} for f in m["folders"]]
    return {"match": m["id"], "title": m["title"], "state": m["state"], "pending": m.get("pending", []), "folders": folders}


def send_file(handler, path, ctype):
    """Send a file. Support one Range request, so that a video can jump to a time."""
    size = path.stat().st_size
    start, end, code = 0, size - 1, 200
    rng = handler.headers.get("Range", "")
    mm = re.match(r"bytes=(\d*)-(\d*)$", rng)
    if mm:
        if mm.group(1):
            start = int(mm.group(1))
            end = int(mm.group(2)) if mm.group(2) else size - 1
        elif mm.group(2):
            start = max(0, size - int(mm.group(2)))
        end = min(end, size - 1)
        code = 206 if start <= end else 416
    if code == 416:
        handler.send_response(416)
        handler.send_header("Content-Range", f"bytes */{size}")
        handler.end_headers()
        return
    handler.send_response(code)
    handler.send_header("Content-Type", ctype)
    handler.send_header("Accept-Ranges", "bytes")
    handler.send_header("Content-Length", str(end - start + 1))
    handler.send_header("X-Content-Type-Options", "nosniff")
    if code == 206:
        handler.send_header("Content-Range", f"bytes {start}-{end}/{size}")
    handler.end_headers()
    try:
        with open(path, "rb") as fh:
            fh.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = fh.read(min(1 << 20, left))
                if not chunk:
                    break
                handler.wfile.write(chunk)
                left -= len(chunk)
    except (BrokenPipeError, ConnectionResetError):
        pass


# ---------------------------------------------------------------- checks on a capture
PENDING = {}   # match id -> captured data that waits for your confirmation


def clip_dates(q, folders):
    """Dates (date objects) of the clips in the folders, read from the PRO_VID_YYYYMMDD file names."""
    out = set()
    for f in folders:
        for p in folder_path(q, f).glob("PRO_VID_*.mp4"):
            mm = re.match(r"PRO_VID_(\d{8})_", p.name)
            if mm:
                out.add(dt.datetime.strptime(mm.group(1), "%Y%m%d").date())
    return out


def my_score_dates(defn, scores, results):
    """Local dates of your own score records. PractiScore stores the time in UTC."""
    me = [x["sh_uuid"] for x in defn.get("match_shooters", [])
          if (CFG["shooter"].get("member_number") and x.get("sh_id") == CFG["shooter"]["member_number"])
          or f"{x.get('sh_fn', '')} {x.get('sh_ln', '')}".strip().lower() == CFG["shooter"].get("name", "").lower()]
    out = set()
    for st in scores.get("match_scores", []):
        for sc in st.get("stage_stagescores", []):
            if sc.get("shtr") in me and sc.get("mod"):
                try:
                    t = dt.datetime.strptime(sc["mod"][:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=dt.timezone.utc)
                except ValueError:
                    continue
                out.add(t.astimezone().date())
    return out


# ---------------------------------------------------------------- match list from your profile
PROFILE = []   # [{"id", "date", "name"}] from your PractiScore profile page
GENERIC = {"the", "of", "and", "at", "a", "in", "match", "presented", "by", "uspsa", "ipsc", "cc01", "cc02", "cc03", "cc05", "2026", "usa"}


def words(s):
    return {w for w in re.findall(r"[a-z0-9]+", s.lower()) if w not in GENERIC and len(w) > 2}


def suggest_for(q, m):
    """Pick the PractiScore match for a folder group, from its clip dates and its title.

    The match starts on or before the first clip date (staff and other days come earlier).
    A match that starts on the same day fits by date alone. An earlier start needs a shared word in the name.
    """
    dates = clip_dates(q, m["folders"])
    if not dates or not PROFILE:
        return None
    first = min(dates)
    best = None
    for p in PROFILE:
        try:
            start = dt.date.fromisoformat(p["date"])
        except ValueError:
            continue
        gap = (first - start).days
        if gap < 0 or gap > CFG["matching"].get("max_match_days", 7):
            continue
        shared = len(words(m["title"]) & words(p["name"])) + (1 if re.sub(r"\W", "", m["title"].lower().split(" (")[0]) in re.sub(r"\W", "", p["name"].lower()) else 0)
        if gap > 0 and not shared:
            continue
        score = (-gap, shared)
        if best is None or score > best[0]:
            best = (score, p)
    return {"id": best[1]["id"], "name": best[1]["name"], "date": best[1]["date"]} if best else None


def capture_detail(body):
    """The facts about a capture, for the banner."""
    d, r = body["match_def"], body["results"]
    ov = (r.get("match") or {}).get("overall") or ["?", "?", "?"]
    return {"name": d.get("match_name", "?"), "date": str(d.get("match_date", ""))[:10], "stages": len(d.get("match_stages", [])),
            "division": r.get("division_name", "?"), "place": ov[0], "total": ov[2]}


def check_capture(q, m, body):
    """Return (summary, problems). A problem means the captured match may be the wrong one."""
    defn, results = body["match_def"], body["results"]
    name, mdate = defn.get("match_name", "?"), str(defn.get("match_date", ""))[:10]
    stages = len(defn.get("match_stages", []))
    summary = (f"{name} ({mdate}), {stages} stages. You: {results.get('division_name', '?')}, "
               f"overall {((results.get('match') or {}).get('overall') or ['?'])[0]} of {((results.get('match') or {}).get('overall') or ['?', '?', '?'])[2]}.")
    problems = []
    shown = lambda d: d.strftime("%b %-d, %Y")
    dates = clip_dates(q, m["folders"])
    mine = my_score_dates(defn, body["match_scores"], results)
    if not dates:
        return summary, problems
    if mine:
        # The date of each of your own scores is the best proof. It also works when staff start early.
        lo, hi = min(mine) - dt.timedelta(days=1), max(mine) + dt.timedelta(days=1)
        off = sorted(d for d in dates if not lo <= d <= hi)
        if off:
            problems.append(f"Your scores in this match are from {shown(min(mine))}" +
                            (f" to {shown(max(mine))}" if max(mine) != min(mine) else "") +
                            f", but the clips are from {shown(min(dates))}" + (f" to {shown(max(dates))}" if max(dates) != min(dates) else "") + ".")
    else:
        try:
            md = dt.date.fromisoformat(str(defn.get("match_date", ""))[:10])
        except ValueError:
            return summary, ["PractiScore gave no match date and you have no scores here, so the date could not be checked."]
        if min(dates) < md or max(dates) > md + dt.timedelta(days=CFG["matching"].get("max_match_days", 7) - 1):
            problems.append(f"The match starts {shown(md)} and you have no scores in it. The clips are from {shown(min(dates))}.")
    return summary, problems


# ---------------------------------------------------------------- saving match data from the extension
def safe_name(s):
    return re.sub(r"[^\w .,()+\-]+", "_", s).strip() or "match"


def save_match_data(q, m, body):
    """Write match_def, match_scores, results.json and a .webloc link into each folder of the match."""
    defn, scores, results = body["match_def"], body["match_scores"], body["results"]
    found = UUID_RE.search(body.get("url", ""))
    mid = body.get("match_id") or (found.group(0) if found else "")
    if not UUID_RE.fullmatch(str(mid)):
        raise ValueError("The match id is not a valid UUID")
    for f in m["folders"]:
        d = match_data_dir(f)
        d.mkdir(parents=True, exist_ok=True)
        for old in list(d.glob("*_match_def.json")) + list(d.glob("*_match_scores.json")) + list(d.glob("*.webloc")):
            old.unlink()
        json.dump(defn, open(d / f"{mid}_match_def.json", "w"))
        json.dump(scores, open(d / f"{mid}_match_scores.json", "w"))
        json.dump(results, open(d / "results.json", "w"), indent=1)
        title = safe_name(body.get("title") or defn.get("match_name", "PractiScore"))
        (d / f"{title}.webloc").write_bytes(plistlib.dumps({"URL": body["url"]}, fmt=plistlib.FMT_XML))
    m["url"] = body["url"]
    m["state"] = "ready"
    m["message"] = f"Data saved for {len(m['folders'])} folder(s)"


# ---------------------------------------------------------------- processing
def log(line):
    stamped = f"{time.strftime('%H:%M:%S')} {line}"
    with LOCK:
        PROGRESS["lines"].append(stamped)
        del PROGRESS["lines"][:-300]
    try:   # keep every line, so a failure can be found later
        with open(APP_DIR / "run.log", "a") as fh:
            fh.write(f"{time.strftime('%Y-%m-%d')} {stamped}\n")
    except OSError:
        pass


def notify(title, text):
    # Pass the text as arguments. Never put it in the AppleScript source.
    subprocess.run(["osascript", "-e", "on run argv", "-e", "display notification (item 1 of argv) with title (item 2 of argv)",
                    "-e", "end run", str(text)[:200], str(title)[:100]], check=False)


def track(line, clip_count):
    """Update the progress counters from one output line of cut_reframe.py."""
    with LOCK:
        if line.startswith("Analyzing "):
            if PROGRESS["phase"] != "check":
                PROGRESS.update(phase="check", step_done=0, step_total=clip_count)
            PROGRESS["step_done"] += 1
        elif line.startswith("Stage videos to make:"):
            PROGRESS.update(phase="render", step_done=0, step_total=int(line.split(":")[1]))
        elif line.startswith("Rendering "):
            pass
        elif line.endswith("is up to date") or line.startswith("  done:") or line.startswith("  FAILED"):
            PROGRESS["step_done"] += 1


LAST_ERROR = {"text": ""}
STOP = threading.Event()      # set when you press Stop
CURRENT = {"proc": None}      # the command that runs now


def run_cmd(cmd, clip_count=0):
    """Run a command and log each line of its output. Return the exit code."""
    # A new session, so that Stop can end the command and every process that it started (Gyroflow, ffmpeg).
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
    CURRENT["proc"] = p
    for line in p.stdout:
        line = line.rstrip()
        if re.search(r"Error|FAILED|Traceback|error:", line):
            LAST_ERROR["text"] = line.strip()[:160]
        track(line, clip_count)
        if line and "warn" not in line.lower():
            log(line[:200])
    code = p.wait()
    CURRENT["proc"] = None
    return code


def stop_run():
    """End the run that is going now: the command, its renders and every Gyroflow and ffmpeg process of them."""
    p = CURRENT["proc"]
    STOP.set()
    if p is not None:
        try:
            pg = os.getpgid(p.pid)
            os.killpg(pg, signal.SIGTERM)
            threading.Timer(4.0, lambda: _kill_group(pg)).start()   # a process that does not end gets SIGKILL
        except ProcessLookupError:
            pass


def _kill_group(pg):
    try:
        os.killpg(pg, signal.SIGKILL)
    except ProcessLookupError:
        pass


def post_to_youtube(m):
    """Upload the horizontal match video as a Private video. Save the result in the match. Return an error text or ""."""
    PROGRESS.update(phase="upload", step_done=0, step_total=0)

    def prog(done, total):
        PROGRESS.update(step_done=int(done / 1e6), step_total=int(total / 1e6))
    try:
        rec = youtube.post_match(m["title"], m["folders"], m.get("url", ""), safe_name, prog, STOP, log)
    except (youtube.YouTubeError, OSError) as e:
        m["youtube_error"] = str(e)
        log(f"YouTube failed: {e}")
        return str(e)
    m["youtube"] = rec
    m.pop("youtube_error", None)
    return ""


def post_only(mid):
    """Upload the match video of a finished match. Used by the Post to YouTube button."""
    STOP.clear()
    with LOCK:
        PROGRESS.update(running=True, current="", match_no=1, matches_total=1, phase="upload", step_done=0, step_total=0, mode="post", steps=1)
    try:
        q = load_queue()
        m = find_match(q, mid)
        PROGRESS.update(current=m["title"])
        err = post_to_youtube(m)
        m["message"] = f"YouTube failed: {err}" if err else "On YouTube as a private video."
        save_queue(q)
        notify("YouTube", f"{m['title']}: {'failed' if err else 'uploaded (private)'}")
    finally:
        with LOCK:
            PROGRESS.update(running=False, current="", phase="", step_done=0, step_total=0, mode="")


def process_all(force=False):
    """Process every match that has a mode in m["process"].

    "first": the first pass. Make the horizontal stage videos only. The match then waits for your review.
    "final": make the vertical stage videos and the match videos (horizontal and vertical).
    """
    STOP.clear()
    q = load_queue()
    todo = [m["id"] for m in q["matches"] if m["state"] in ("ready", "review", "done", "error") and m.get("process") in ("first", "final")]
    with LOCK:
        PROGRESS.update(running=True, current="", match_no=0, matches_total=len(todo), phase="", step_done=0, step_total=0)
    try:
        for mid in todo:
            if STOP.is_set():
                break
            PROGRESS["match_no"] += 1
            q = load_queue()
            m = find_match(q, mid)
            mode = m["process"]
            first = mode == "first"
            m["state"], m["message"], m["process"] = "processing", "", False
            m.pop("mode", None)
            save_queue(q)
            PROGRESS.update(current=m["title"], mode=mode, steps=2 if first else (4 if m.get("post_youtube") else 3))
            log(f"=== {m['title']} ({'first pass: horizontal videos' if first else 'final: vertical videos and match videos'})")
            ok = True
            outs = []
            for f in m["folders"]:
                if STOP.is_set():
                    break
                out = EDITED / f
                log(f"Stage videos for {f}")
                PROGRESS.update(phase="", step_done=0, step_total=0)
                cmd = [str(SCRIPTS / "cut_reframe.py"), str(folder_path(q, f)), "--out", str(out)]
                cmd += ["--orientation", "horizontal"] if first else []
                cmd += ["--force"] if force else []
                if run_cmd(cmd, count_clips(folder_path(q, f))) != 0:
                    ok = False
                outs.append(str(out))
            if ok and not first and not STOP.is_set():
                log("Building the match video")
                PROGRESS.update(phase="build", step_done=0, step_total=0)
                cmd = [str(SCRIPTS / "build_match.py")] + outs
                if len(outs) > 1:
                    cmd += ["--combined-dir", str(EDITED / safe_name(m["title"]))]
                if run_cmd(cmd) != 0:
                    ok = False
            q = load_queue()
            m = find_match(q, mid)
            when = time.strftime("%Y-%m-%d %H:%M")
            if STOP.is_set():
                m["state"], m["message"], m["mode"] = "ready", f"Stopped by you at {time.strftime('%H:%M')}. Press Process to start it again.", mode
                for other in q["matches"]:
                    other["process"] = False       # the matches that had not started stay as they were
                save_queue(q)
                log("Stopped by you")
                break
            if not ok:
                m["state"], m["message"] = "error", "Failed: " + (LAST_ERROR["text"] or "see edited/_app/run.log")
            elif first:
                m["state"], m["message"], m["finalized"] = "review", f"Horizontal videos ready {when}. Review them, then press Finalize.", False
            else:
                m["state"], m["message"], m["finalized"] = "done", f"Finished {when}", True
            if ok and not first and not STOP.is_set() and m.pop("post_youtube", False):
                err = post_to_youtube(m)
                m["message"] = f"Finished {when}. " + (f"YouTube failed: {err}" if err else "On YouTube as a private video.")
            m.pop("post_youtube", None)
            save_queue(q)
            notify("Match video", f"{m['title']}: {'ready to review' if ok and first else 'done' if ok else 'failed'}")
    finally:
        with LOCK:
            PROGRESS.update(running=False, current="", phase="", step_done=0, step_total=0, mode="")
        log("All done")


# ---------------------------------------------------------------- folder picker
def pick_folder():
    r = subprocess.run(["osascript", "-e", 'POSIX path of (choose folder with prompt "Choose a folder of clips")'],
                       capture_output=True, text=True)
    return r.stdout.strip().rstrip("/") if r.returncode == 0 else ""


# ---------------------------------------------------------------- http
def extension_origin():
    """Origin of our own extension. Its ID comes from the pinned "key" in extension/manifest.json."""
    import base64
    import hashlib
    key = json.load(open(HERE / "extension" / "manifest.json")).get("key", "")
    digest = hashlib.sha256(base64.b64decode(key)).hexdigest()[:32]
    return "chrome-extension://" + "".join(chr(ord("a") + int(c, 16)) for c in digest)


EXT_ORIGIN = extension_origin()
UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


def _live(ov):
    """The overrides that change a video: a zero shift changes nothing."""
    return {k: v for k, v in ov.items() if v not in (0, 0.0, None, False, "")}


class Handler(BaseHTTPRequestHandler):
    server_version = "matchapp"

    def log_message(self, fmt, *args):
        pass

    # -- helpers
    def _origin_ok(self):
        origin = self.headers.get("Origin", "")
        return origin == EXT_ORIGIN or origin.startswith("http://127.0.0.1")

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        if ctype.startswith("text/html"):
            # Only our extension (side panel) may frame the app. Blocks clickjacking.
            self.send_header("Content-Security-Policy", f"frame-ancestors 'self' {EXT_ORIGIN}")
        origin = self.headers.get("Origin", "")
        if origin == EXT_ORIGIN:
            self.send_header("Access-Control-Allow-Origin", origin)
        self.end_headers()
        self.wfile.write(data)

    def _host_ok(self):
        """Accept only the exact host names 127.0.0.1 and localhost (blocks DNS rebinding)."""
        host = self.headers.get("Host", "").rsplit(":", 1)[0].lower()
        return host in ("127.0.0.1", "localhost")

    def _auth(self):
        if not self._host_ok():
            return False
        tok = self.headers.get("X-Token") or parse_qs(urlparse(self.path).query).get("t", [""])[0]
        return secrets.compare_digest(tok, self.server.token)

    def do_OPTIONS(self):
        origin = self.headers.get("Origin", "")
        self.send_response(204)
        if origin == EXT_ORIGIN:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Token")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()

    def do_GET(self):
        path = urlparse(self.path).path
        if (path in ("/", "/index.html") or path.startswith("/ui/")) and not self._host_ok():
            return self._send(403, {"error": "bad host"})
        if path in ("/", "/index.html"):
            html = (HERE / "ui" / "index.html").read_text().replace("__TOKEN__", self.server.token).replace("__EXT__", EXT_ORIGIN)
            return self._send(200, html.encode(), "text/html; charset=utf-8")
        if path.startswith("/ui/"):
            f = (HERE / path.lstrip("/")).resolve()
            if f.is_file() and HERE in f.parents:
                ctype = "text/css" if f.suffix == ".css" else "application/javascript" if f.suffix == ".js" else "text/plain"
                return self._send(200, f.read_bytes(), ctype)
            return self._send(404, {"error": "not found"})
        if path == "/proxy":
            if not self._auth():
                return self._send(403, {"error": "bad token"})
            qs = parse_qs(urlparse(self.path).query)
            folder, name = qs.get("folder", [""])[0], qs.get("file", [""])[0]
            with LOCK:
                q = load_queue()
            if folder not in all_folders(q) or "/" in name or not re.fullmatch(r"PRO_VID_[\w]+\.mp4", name):
                return self._send(404, {"error": "not found"})
            audio = qs.get("kind", [""])[0] == "audio"
            f = review.proxy_path(APP_DIR, folder, name)
            if audio:
                f = f.with_suffix(".m4a")
            return send_file(self, f, "audio/mp4" if audio else "video/mp4") if f.is_file() else self._send(404, {"error": "no preview yet"})
        if path in ("/media", "/thumb"):
            if not self._auth():
                return self._send(403, {"error": "bad token"})
            qs = parse_qs(urlparse(self.path).query)
            folder, name = qs.get("folder", [""])[0], qs.get("file", [""])[0]
            with LOCK:
                q = load_queue()
            if folder not in all_folders(q) or "/" in name or not name.endswith(".mp4"):
                return self._send(404, {"error": "not found"})
            if path == "/thumb":
                f = review.thumb_path(APP_DIR, EDITED, folder, name)
                return send_file(self, f, "image/jpeg") if f else self._send(404, {"error": "no picture"})
            f = EDITED / folder / name
            return send_file(self, f, "video/mp4") if f.is_file() else self._send(404, {"error": "not found"})
        if not path.startswith("/api/"):
            return self._send(404, {"error": "not found"})
        if not self._auth():
            return self._send(403, {"error": "bad token"})
        with LOCK:
            q = load_queue()
            if sync_matches(q):
                save_queue(q)
            if path == "/api/review":
                try:
                    return self._send(200, review_state(q, parse_qs(urlparse(self.path).query).get("match", [""])[0]))
                except KeyError:
                    return self._send(404, {"error": "unknown match"})
            if path == "/api/state":
                return self._send(200, public_state(q))
            if path == "/api/config":
                return self._send(200, {"shooter": CFG["shooter"]})
        return self._send(404, {"error": "unknown call"})

    def do_POST(self):
        path = urlparse(self.path).path
        if not self._auth():
            return self._send(403, {"error": "bad token"})
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self._send(400, {"error": "bad json"})
        if path in ("/api/review/proxy", "/api/review/stage", "/api/review/open"):   # slow: do not hold the lock
            try:
                with LOCK:
                    q = load_queue()
                    match_of_folder(q, body["folder"])
                    raw_dir = folder_path(q, body["folder"])
                clip = body["clip"]
                if "/" in clip or not re.fullmatch(r"PRO_VID_[\w]+\.mp4", clip) or not (raw_dir / clip).is_file():
                    raise ValueError("unknown clip")
                if path == "/api/review/open":
                    # Open the raw clip in QuickTime Player. The Mac plays it with its video chip, so it starts at once.
                    subprocess.run(["open", "-a", "QuickTime Player", str(raw_dir / clip)], check=False)
                    return self._send(200, {"ok": True})
                if path == "/api/review/proxy":
                    if body.get("kind") == "video":
                        review.make_proxy(APP_DIR, raw_dir / clip, body["folder"], clip)
                    else:
                        review.make_audio_proxy(APP_DIR, raw_dir / clip, body["folder"], clip)
                    return self._send(200, {"ok": True})
                meta = pipeline.meta_dir(EDITED / body["folder"])
                files = pipeline.find_match_files(meta)
                shooter, _ = pipeline.resolve_shooter(files[0], CFG["shooter"]["member_number"], CFG["shooter"]["name"])
                stages = pipeline.load_stages(files[1], shooter)
                state = pipeline.read_json(meta / "state.json", {})
                used = {c["analysis"]["stage"] for n, c in state.get("clips", {}).items()
                        if n != clip and c.get("analysis", {}).get("status", "").startswith("ok")}
                # The clips before and after this one (by camera time) that have a stage: this clip lies between them.
                by_stage = {r_["stage"]: r_ for r_ in stages}
                ok = sorted((c.get("recorded", ""), c["analysis"]["stage"]) for n, c in state.get("clips", {}).items()
                            if n != clip and c.get("analysis", {}).get("status", "").startswith("ok") and c["analysis"].get("stage") in by_stage)
                mine = state.get("clips", {}).get(clip, {}).get("recorded", "")
                before = [st_ for rec_, st_ in ok if rec_ < mine]
                after = [st_ for rec_, st_ in ok if rec_ > mine]
                between = None
                if before or after:
                    between = (by_stage[before[-1]]["at"] if before else None, by_stage[after[0]]["at"] if after else None)
                res = review.suggest_stage(raw_dir / clip, float(body["beep"]), stages, float(state.get("clock_offset_s", 0) or 0), used, between)
                res["between"] = [before[-1] if before else None, after[0] if after else None]
                return self._send(200, {"ok": True, **res})
            except (KeyError, StopIteration):
                return self._send(404, {"error": "unknown clip"})
            except (ValueError, OSError, subprocess.SubprocessError) as e:
                return self._send(400, {"error": str(e)})
        if path == "/api/review/suggest":   # slow (Claude): do not hold the lock
            try:
                with LOCK:
                    q = load_queue()
                    match_of_folder(q, body["folder"])
                items = review.list_clips(EDITED, body["folder"])
                item = next(i for i in items["used"] + items["other"] if i["clip"] == body["clip"])
                changes, why = review.suggest(item, str(body["text"])[:500])
                return self._send(200, {"ok": True, "changes": changes, "explanation": why})
            except (KeyError, StopIteration):
                return self._send(404, {"error": "unknown clip"})
            except (ValueError, OSError, subprocess.SubprocessError) as e:
                return self._send(400, {"error": str(e)})
        try:
            with LOCK:
                q = load_queue()
                sync_matches(q)
                res = self.handle_post(path, body, q)
                save_queue(q)
            return self._send(200, res)
        except KeyError as e:
            return self._send(404, {"error": f"not found: {e}"})
        except (ValueError, OSError) as e:
            return self._send(400, {"error": str(e)})

    def handle_post(self, path, body, q):
        parts = path.strip("/").split("/")          # api, match, <id>, <action>
        if path == "/api/active":
            find_match(q, body["match"])
            q["active"] = body["match"]
            return {"ok": True}
        if path == "/api/review/override":
            m = match_of_folder(q, body["folder"])
            clip = body["clip"]
            if "/" in clip or not clip.endswith(".mp4"):
                raise ValueError("bad clip name")
            before = review.read_overrides(EDITED, body["folder"]).get(clip, {})
            cur = review.apply_changes(EDITED, body["folder"], clip, body["changes"])
            pend = m.setdefault("pending", [])
            if set(body["changes"]) <= {"not_stage", "note"}:
                # A verdict does not change any video. Keep what you decided and what the tool saw.
                st = pipeline.read_json(pipeline.meta_dir(EDITED / body["folder"]) / "state.json", {})
                a = st.get("clips", {}).get(clip, {}).get("analysis", {})
                learning_log({"folder": body["folder"], "clip": clip, "verdict": "not a stage run" if cur.get("not_stage") else "cleared",
                              "note": cur.get("note", ""), "tool_status": a.get("status"), "beeps": a.get("beeps"),
                              "tool_note": a.get("note"), "clip_length": a.get("clip_length") or _raw_length(body["folder"], clip), "clock_shift_s": st.get("clock_offset_s")})
            else:
                key = f"{body['folder']}|{clip}"
                base = m.setdefault("pending_base", {})
                if key not in pend:
                    pend.append(key)
                    base[key] = before      # the overrides of the last render
                elif _live(cur) == _live(base.get(key, {})):
                    pend.remove(key)        # undone: the clip is as it was at the last render
                    base.pop(key, None)
            return {"ok": True, "overrides": cur, "text": review.describe(cur), "pending": len(pend)}
        if path == "/api/review/apply":
            m = find_match(q, body["match"])
            if PROGRESS["running"]:
                raise ValueError("Processing is already running")
            if m["state"] not in ("review", "done", "error", "ready") or not all(has_data(f) for f in m["folders"]):
                raise ValueError("This match cannot be processed now")
            for other in q["matches"]:
                other["process"] = False
            # Before Finalize only the horizontal videos change. After it, both orientations and the match videos.
            m["state"], m["process"], m["pending"] = "ready", ("final" if m.get("finalized", m["state"] == "done") else "first"), []
            save_queue(q)
            threading.Thread(target=process_all, args=(False,), daemon=True).start()
            return {"ok": True}
        if path == "/api/profile":
            PROFILE[:] = [{"id": str(p["id"]), "date": str(p["date"]), "name": str(p.get("name", ""))[:200]}
                          for p in body.get("matches", []) if UUID_RE.fullmatch(str(p.get("id", "")))]
            matched = sum(1 for m in q["matches"] if m["state"] == "needs_data" and suggest_for(q, m))
            return {"ok": True, "matched": matched}
        if path == "/api/status":
            CAPTURE.update(text=str(body.get("text", ""))[:300], kind=str(body.get("kind", "info"))[:10], at=time.time(), pending="", problems=[], detail=None)
            return {"ok": True}
        if path == "/api/match/data":
            m = find_match(q, body["match"])
            summary, problems = check_capture(q, m, body)
            if problems:
                PENDING[m["id"]] = body
                CAPTURE.update(text="", problems=problems, detail=capture_detail(body), kind="warn", at=time.time(), pending=m["id"])
                return {"ok": False, "needs_confirm": True}
            save_match_data(q, m, body)
            CAPTURE.update(text="Saved", problems=[], detail=capture_detail(body), kind="ok", at=time.time(), pending="")
            return {"ok": True, "message": m["message"]}
        if len(parts) == 4 and parts[1] == "match" and parts[3] in ("confirm", "cancel"):
            m = find_match(q, parts[2])
            body = PENDING.pop(m["id"], None)
            if body is None:
                raise ValueError("Nothing is waiting for confirmation")
            if parts[3] == "confirm":
                save_match_data(q, m, body)
                CAPTURE.update(text="Saved", problems=[], detail=capture_detail(body), kind="ok", at=time.time(), pending="")
            else:
                CAPTURE.update(text="Capture cancelled. Nothing was saved.", kind="info", at=time.time(), pending="")
            return {"ok": True}
        if len(parts) == 4 and parts[1] == "match":
            m = find_match(q, parts[2])
            act = parts[3]
            if act == "skip":
                m["state"] = "skipped"
            elif act == "unskip":
                m["state"] = "ready" if all(has_data(f) for f in m["folders"]) else "needs_data"
            elif act == "title":
                m["title"] = re.sub(r"[\x00-\x1f\x7f]", " ", str(body["title"]))[:150]
            elif act == "url":
                m["url"] = body["url"]
            elif act == "forget":
                # Remove the captured PractiScore data (not the clips, not the rendered videos).
                for f in m["folders"]:
                    d = match_data_dir(f)
                    for pat in ("*_match_def.json", "*_match_scores.json", "*.webloc", "results.json"):
                        for old in d.glob(pat):
                            old.unlink()
                m["state"], m["url"], m["message"] = "needs_data", "", "Data removed. Capture it again."
                if q.get("active") == m["id"]:
                    q["active"] = ""
            elif act == "reprocess":
                if PROGRESS["running"]:
                    raise ValueError("Processing is already running")
                if not all(has_data(f) for f in m["folders"]):
                    raise ValueError("This match has no data yet")
                m["state"] = "ready"
                m["mode"] = "final" if m.get("finalized", m["state"] == "done") else "first"
            elif act == "finalize":
                if m["state"] not in ("review", "done", "error") or not all(has_data(f) for f in m["folders"]):
                    raise ValueError("This match cannot be finalized now")
                if PROGRESS["running"]:
                    raise ValueError("Processing is already running")
                m["state"], m["pending"] = "ready", []
                for other in q["matches"]:
                    other["process"] = False
                m["process"] = "final"
                m["post_youtube"] = bool(body.get("post"))
                if m["post_youtube"]:
                    youtube.access_token()      # refuse now, before a long render, when YouTube is not connected
                save_queue(q)
                threading.Thread(target=process_all, args=(False,), daemon=True).start()
            elif act == "youtube":
                if PROGRESS["running"]:
                    raise ValueError("Processing is already running")
                if m["state"] != "done":
                    raise ValueError("Finalize this match first")
                youtube.access_token()
                if m.get("youtube") and not body.get("again"):
                    raise ValueError("This match is already on YouTube")
                save_queue(q)
                threading.Thread(target=post_only, args=(m["id"],), daemon=True).start()
            elif act == "placedone":
                # You set the place in Studio. The API cannot set it, so the card asked you to do it.
                if not m.get("youtube"):
                    raise ValueError("This match is not on YouTube")
                m["youtube"]["place_done"] = True
            elif act == "split":
                folder = body["folder"]
                m["folders"].remove(folder)
                q["matches"].append({"id": f"m{q['next_id']}", "title": grouping.group_title([folder]), "folders": [folder],
                                     "url": "", "state": "needs_data", "message": ""})
                q["next_id"] += 1
            else:
                raise KeyError(act)
            return {"ok": True}
        if path == "/api/match/merge":
            first = find_match(q, body["ids"][0])
            for mid in body["ids"][1:]:
                other = find_match(q, mid)
                first["folders"] += other["folders"]
                q["matches"].remove(other)
            first["folders"].sort()
            first["title"] = grouping.group_title(first["folders"])
            first["state"] = "needs_data"
            return {"ok": True}
        if path == "/api/folder/add":
            p = body.get("path") or (pick_folder() if body.get("pick") else "")
            if not p:
                return {"ok": False, "message": "No folder chosen"}
            p = Path(p).expanduser()
            if not p.is_dir():
                raise ValueError(f"Not a folder: {p}")
            if not list(p.glob("PRO_VID_*.mp4")):
                raise ValueError("No PRO_VID_*.mp4 clips in that folder")
            name = p.name
            if not (BY_DATE / name).exists() and not any(a["name"] == name for a in q["adhoc"]):
                q["adhoc"].append({"name": name, "path": str(p)})
            if not any(name in m["folders"] for m in q["matches"]):
                q["matches"].append({"id": f"m{q['next_id']}", "title": grouping.group_title([name]), "folders": [name],
                                     "url": "", "state": "needs_data", "message": ""})
                q["next_id"] += 1
            return {"ok": True, "message": f"Added {name}"}
        if path == "/api/finalize_all":
            # One run for every match that is Ready to review. The matches run one after another.
            if PROGRESS["running"]:
                raise ValueError("Processing is already running")
            todo = [m for m in q["matches"] if m["state"] == "review" and all(has_data(f) for f in m["folders"])]
            if not todo:
                raise ValueError("No match is ready to finalize")
            if body.get("post"):
                youtube.access_token()          # refuse now, before a long render, when YouTube is not connected
            for other in q["matches"]:
                other["process"] = False
            for m in todo:
                m["state"], m["pending"], m["process"] = "ready", [], "final"
                m["post_youtube"] = bool(body.get("post"))
            save_queue(q)
            threading.Thread(target=process_all, args=(False,), daemon=True).start()
            return {"ok": True, "matches": len(todo)}
        if path == "/api/youtube/connect":
            url, _t = youtube.authorize()
            return {"ok": True, "url": url}
        if path == "/api/stop":
            if not PROGRESS["running"]:
                raise ValueError("Nothing is running")
            stop_run()
            return {"ok": True}
        if path == "/api/process":
            if PROGRESS["running"]:
                raise ValueError("Processing is already running")
            ready = [m for m in q["matches"] if m["state"] == "ready"]
            if not ready:
                raise ValueError("No match is ready. Capture the data for at least one match first.")
            for m in ready:
                m["process"] = m.get("mode") or "first"
            save_queue(q)
            threading.Thread(target=process_all, args=(bool(body.get("force")),), daemon=True).start()
            return {"ok": True}
        raise KeyError(path)


class Server(ThreadingHTTPServer):
    allow_reuse_address = True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    APP_DIR.mkdir(parents=True, exist_ok=True)
    if not TOKEN_FILE.exists():
        TOKEN_FILE.write_text(secrets.token_urlsafe(24))
        TOKEN_FILE.chmod(0o600)
    srv = Server(("127.0.0.1", a.port), Handler)
    srv.token = TOKEN_FILE.read_text().strip()
    print(f"Match app on http://127.0.0.1:{a.port}/", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
