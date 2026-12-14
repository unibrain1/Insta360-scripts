#!/usr/bin/env python3
"""Upload a match video to YouTube as a Private video (the draft).

The upload uses the YouTube Data API. The API cannot make a Studio draft. A Private video is
the closest. Open it in YouTube Studio, check it, then set it to Public.

One-time setup (see README, section "YouTube"):
  1. Make an OAuth client of type "Desktop app" in Google Cloud. Enable "YouTube Data API v3".
  2. Save its JSON file as edited/_app/youtube_client_secret.json.
  3. Run: youtube.py auth        (or press "Connect YouTube" in the app)

Commands:
  youtube.py auth                    sign in and save the token
  youtube.py upload <folder>...      upload "Match - horizontal.mp4" of a one-day match folder
  youtube.py preview <folder>...     print the title and description. No upload.
  A multi-day match is posted from the app (it knows the folders of the match).
"""
import base64
import csv
import datetime as dt
import hashlib
import http.client
import http.server
import json
import os
import re
import secrets
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
import zoneinfo
from pathlib import Path

import settings

CFG = settings.CFG
Y = CFG["youtube"]
EDITED = Path(CFG["paths"]["edited"])
APP_DIR = EDITED / "_app"
SECRET_FILE = APP_DIR / "youtube_client_secret.json"
TOKEN_FILE = APP_DIR / "youtube_token.json"
SCOPE = "https://www.googleapis.com/auth/youtube"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/youtube/v3"
CHUNK = 16 * 1024 * 1024        # must be a multiple of 256 KiB


class YouTubeError(ValueError):
    pass


# ---------------------------------------------------------------- sign in
def _client():
    try:
        raw = json.load(open(SECRET_FILE))
    except (OSError, ValueError):
        raise YouTubeError(f"The client file is missing: {SECRET_FILE}. See the README, section YouTube.")
    c = raw.get("installed") or raw.get("web")
    if not c or "client_id" not in c:
        raise YouTubeError("The client file is not an OAuth client of type Desktop app.")
    return c


def _post_form(url, fields):
    req = urllib.request.Request(url, urllib.parse.urlencode(fields).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise YouTubeError(f"Sign-in failed: {e.read().decode(errors='replace')[:300]}")


def _save_token(tok, old=None):
    keep = dict(old or {})
    keep.update(tok)
    keep["expires_at"] = time.time() + int(tok.get("expires_in", 3600)) - 60
    keep.pop("expires_in", None)
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(keep, fh)


def connected():
    try:
        return bool(json.load(open(TOKEN_FILE)).get("refresh_token"))
    except (OSError, ValueError):
        return False


def authorize(open_browser=True, timeout=300):
    """Sign in with a browser. A local port receives the answer. Return the sign-in address."""
    c = _client()
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    got = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if "code" in qs or "error" in qs:
                got.update({k: v[0] for k, v in qs.items()})
                body = b"<h3>Done. You can close this tab.</h3>" if "code" in qs else b"<h3>Sign-in was cancelled.</h3>"
            else:
                body = b""
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    redirect = f"http://127.0.0.1:{srv.server_port}"
    url = AUTH_URL + "?" + urllib.parse.urlencode({
        "client_id": c["client_id"], "redirect_uri": redirect, "response_type": "code", "scope": SCOPE,
        "access_type": "offline", "prompt": "consent", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256"})

    def serve():
        srv.timeout = 1
        end = time.time() + timeout
        while "code" not in got and "error" not in got and time.time() < end:
            srv.handle_request()
        srv.server_close()
        if got.get("code") and got.get("state") == state:
            fields = {"client_id": c["client_id"], "code": got["code"], "code_verifier": verifier,
                      "redirect_uri": redirect, "grant_type": "authorization_code"}
            if c.get("client_secret"):
                fields["client_secret"] = c["client_secret"]
            _save_token(_post_form(TOKEN_URL, fields))

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    if open_browser:
        webbrowser.open(url)
    return url, t


def access_token():
    try:
        tok = json.load(open(TOKEN_FILE))
    except (OSError, ValueError):
        raise YouTubeError("YouTube is not connected. Press Connect YouTube, or run youtube.py auth.")
    if time.time() < tok.get("expires_at", 0):
        return tok["access_token"]
    c = _client()
    fields = {"client_id": c["client_id"], "refresh_token": tok["refresh_token"], "grant_type": "refresh_token"}
    if c.get("client_secret"):
        fields["client_secret"] = c["client_secret"]
    new = _post_form(TOKEN_URL, fields)
    _save_token(new, tok)
    return new["access_token"]


# ---------------------------------------------------------------- API calls
def _api(method, path, params=None, body=None):
    url = f"{API}/{path}" + ("?" + urllib.parse.urlencode(params) if params else "")
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data, {"Authorization": f"Bearer {access_token()}", "Content-Type": "application/json"}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise YouTubeError(f"YouTube refused the request ({e.code}): {e.read().decode(errors='replace')[:300]}")


def set_language(video_id):
    """Set the language of a video that is already on YouTube. The update must send the title and the category too."""
    sn = _api("GET", "videos", {"part": "snippet", "id": video_id})["items"][0]["snippet"]
    new = {k: sn[k] for k in ("title", "description", "categoryId") if k in sn}
    new.update(defaultLanguage=Y["language"], defaultAudioLanguage=Y["audio_language"])
    if sn.get("tags"):
        new["tags"] = sn["tags"]
    _api("PUT", "videos", {"part": "snippet"}, {"id": video_id, "snippet": new})


def find_playlist(title):
    page = None
    while True:
        r = _api("GET", "playlists", {"part": "snippet", "mine": "true", "maxResults": 50, **({"pageToken": page} if page else {})})
        for p in r.get("items", []):
            if p["snippet"]["title"].strip().lower() == title.strip().lower():
                return p["id"]
        page = r.get("nextPageToken")
        if not page:
            return None


def add_to_playlist(video_id, playlist_id):
    _api("POST", "playlistItems", {"part": "snippet"},
         {"snippet": {"playlistId": playlist_id, "resourceId": {"kind": "youtube#video", "videoId": video_id}}})


def upload_file(path, snippet, status, progress=None, stop=None, recording=None, extra=None):
    """Upload one file with the resumable protocol. Return the video id."""
    path = Path(path)
    size = path.stat().st_size
    body = {"snippet": snippet, "status": status}
    if recording:
        body["recordingDetails"] = recording
    body.update(extra or {})
    meta = json.dumps(body).encode()
    conn = http.client.HTTPSConnection("www.googleapis.com", timeout=120)
    conn.request("POST", "/upload/youtube/v3/videos?uploadType=resumable&notifySubscribers=false&part=snippet,status,recordingDetails,paidProductPlacementDetails", meta, {
        "Authorization": f"Bearer {access_token()}", "Content-Type": "application/json; charset=UTF-8",
        "X-Upload-Content-Length": str(size), "X-Upload-Content-Type": "video/mp4"})
    r = conn.getresponse()
    body = r.read()
    if r.status != 200:
        raise YouTubeError(f"YouTube refused the upload ({r.status}): {body.decode(errors='replace')[:300]}")
    loc = urllib.parse.urlparse(r.getheader("Location"))
    target = loc.path + ("?" + loc.query if loc.query else "")
    sent, fails = 0, 0
    with open(path, "rb") as fh:
        while sent < size:
            if stop is not None and stop.is_set():
                raise YouTubeError("Stopped by you.")
            fh.seek(sent)
            data = fh.read(CHUNK)
            end = sent + len(data) - 1
            try:
                c = http.client.HTTPSConnection("www.googleapis.com", timeout=300)
                c.request("PUT", target, data, {"Content-Length": str(len(data)), "Content-Range": f"bytes {sent}-{end}/{size}"})
                resp = c.getresponse()
                out = resp.read()
            except (OSError, http.client.HTTPException):
                fails += 1
                if fails > 5:
                    raise YouTubeError("The network failed during the upload.")
                time.sleep(2 * fails)
                sent = _resume_point(target, size, sent)
                continue
            if resp.status in (200, 201):
                if progress:
                    progress(size, size)
                return json.loads(out)["id"]
            if resp.status == 308:
                rng = resp.getheader("Range")
                sent = int(rng.split("-")[1]) + 1 if rng else sent + len(data)
                fails = 0
                if progress:
                    progress(sent, size)
            elif resp.status >= 500:
                fails += 1
                if fails > 5:
                    raise YouTubeError(f"YouTube server error ({resp.status}).")
                time.sleep(2 * fails)
                sent = _resume_point(target, size, sent)
            else:
                raise YouTubeError(f"YouTube refused the upload ({resp.status}): {out.decode(errors='replace')[:300]}")
    raise YouTubeError("The upload ended before YouTube confirmed it.")


def _resume_point(target, size, fallback):
    """Ask YouTube how many bytes it has."""
    try:
        c = http.client.HTTPSConnection("www.googleapis.com", timeout=60)
        c.request("PUT", target, b"", {"Content-Length": "0", "Content-Range": f"bytes */{size}"})
        resp = c.getresponse()
        resp.read()
        if resp.status == 308:
            rng = resp.getheader("Range")
            return int(rng.split("-")[1]) + 1 if rng else 0
    except (OSError, http.client.HTTPException):
        pass
    return fallback


# ---------------------------------------------------------------- title and description
def match_dir(folders, title, safe_name):
    """The folder that holds "Match - horizontal.mp4": the combined folder for a multi-day match."""
    return EDITED / (safe_name(title) if len(folders) > 1 else folders[0])


def make_title(match_title):
    """Single day: "2026-09-12 Club A". Several days: "2026 Racegun Nationals"."""
    m = re.match(r"^(.*?)\s*\((\d{4})-(\d\d)-(\d\d)(?: to (\d{4})-\d\d-\d\d)?\)$", match_title.strip())
    if not m:
        return match_title.strip()
    name, y, mo, d, y2 = m.groups()
    return f"{y}-{mo}-{d} {name}" if not y2 else f"{y} {name}"


def recording_date(match_title, folders=None):
    """The recording date: the local day of the last stage video of the match, else the last date of the title.

    YouTube keeps the date only. It drops the time and reads the value as UTC. So the value is noon UTC
    of the local day. A time near midnight would move to the next day.
    """
    last = None
    for f in (folders or [])[-1:]:
        try:
            tz = zoneinfo.ZoneInfo(CFG["matching"]["camera_time_zone"])
            md = EDITED / f / "match_data"
            for row in csv.DictReader(open(md / "cut_log.csv")):
                if not row["status"].startswith("ok"):
                    continue
                m = re.search(r"(\d{8})_(\d{6})", row["clip"])
                t = dt.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S").replace(tzinfo=tz)
                last = t if last is None or t > last else last
        except (OSError, ValueError, KeyError, AttributeError):
            last = None
    if last:
        return last.strftime("%Y-%m-%dT12:00:00Z")
    dates = re.findall(r"\d{4}-\d\d-\d\d", match_title)
    return f"{dates[-1]}T12:00:00Z" if dates else None


def location_for(match_title):
    """The first entry of the locations table that fits the match title. None when there is none."""
    low = match_title.lower()
    for e in Y["locations"]:
        if e["match"].lower() in low:
            return e
    return None


def recording_details(match_title, folders=None):
    """The recordingDetails of a video: the date and, when the table has one, the place."""
    rd = {}
    date = recording_date(match_title, folders)
    if date:
        rd["recordingDate"] = date
    loc = location_for(match_title)
    if loc:
        rd["locationDescription"] = loc["name"]
        rd["location"] = {"latitude": loc["lat"], "longitude": loc["lon"]}
    return rd


def update_details(video_id, match_title, folders=None):
    """Set the recording details, the AI disclosure and the paid promotion of a video that is already on YouTube."""
    rd = recording_details(match_title, folders)
    if rd:
        _api("PUT", "videos", {"part": "recordingDetails"}, {"id": video_id, "recordingDetails": rd})
    # A status update replaces the whole status, so send the old values back.
    st = _api("GET", "videos", {"part": "status", "id": video_id})["items"][0]["status"]
    keep = {k: st[k] for k in ("privacyStatus", "license", "embeddable", "publicStatsViewable", "selfDeclaredMadeForKids", "publishAt") if k in st}
    keep["containsSyntheticMedia"] = bool(Y["ai_content"])
    _api("PUT", "videos", {"part": "status"}, {"id": video_id, "status": keep})
    _api("PUT", "videos", {"part": "paidProductPlacementDetails"},
         {"id": video_id, "paidProductPlacementDetails": {"hasPaidProductPlacement": bool(Y["paid_promotion"])}})
    return rd


def _entry(e):
    if not e or e[0] is None:
        return None
    place, pct, total = e
    return f"{place} of {total} ({pct:.2f}%)"


def make_hashtags(match_title, division_name):
    """The base tags, or the IPSC tags for an IPSC match, plus the tags of the division."""
    tags = list(Y["ipsc_hashtags"] if "ipsc" in match_title.lower() else Y["hashtags"])
    tags += Y["division_hashtags"].get(division_name or "", [])
    return " ".join(dict.fromkeys(tags))


def make_description(results, url, match_title=""):
    """A results line, the PractiScore link and the hashtags."""
    lines = []
    m = (results or {}).get("match") or {}
    div, overall = _entry(m.get("division")), _entry(m.get("overall"))
    name = (results or {}).get("division_name") or "Division"
    if div:
        lines.append(f"{name}: {div}.")
    if overall:
        lines.append(f"Overall: {overall}.")
    out = [" ".join(lines)] if lines else []
    link = url or (results or {}).get("source") or ""
    if link:
        out.append(f"PractiScore results: {link}")
    tags = make_hashtags(match_title, (results or {}).get("division_name"))
    if tags:
        out.append(tags)
    return "\n\n".join(out)


def build_metadata(match_title, folders, url, safe_name):
    d = match_dir(folders, match_title, safe_name)
    video = d / "Match - horizontal.mp4"
    try:
        results = json.load(open(EDITED / folders[0] / "match_data" / "results.json"))
    except (OSError, ValueError):
        results = {}
    return {"video": video, "title": make_title(match_title)[:100], "description": make_description(results, url or results.get("source", ""), match_title)}


def post_match(match_title, folders, url, safe_name, progress=None, stop=None, log=print):
    """Upload the match video as a Private video, and add it to the playlist. Return {id, url, privacy}."""
    md = build_metadata(match_title, folders, url, safe_name)
    if not md["video"].exists():
        raise YouTubeError(f"The match video is missing: {md['video']}")
    log(f"YouTube: uploading {md['video'].name} as \"{md['title']}\" ({Y['privacy']})")
    snippet = {"title": md["title"], "description": md["description"], "categoryId": str(Y["category_id"]),
               "defaultLanguage": Y["language"], "defaultAudioLanguage": Y["audio_language"]}
    status = {"privacyStatus": Y["privacy"], "selfDeclaredMadeForKids": False, "containsSyntheticMedia": bool(Y["ai_content"])}
    vid = upload_file(md["video"], snippet, status, progress, stop, recording_details(match_title, folders),
                      {"paidProductPlacementDetails": {"hasPaidProductPlacement": bool(Y["paid_promotion"])}})
    rec = {"id": vid, "url": f"https://youtu.be/{vid}", "studio": f"https://studio.youtube.com/video/{vid}/edit", "privacy": Y["privacy"],
           "title": md["title"], "at": time.strftime("%Y-%m-%d %H:%M")}
    if Y.get("playlist"):
        try:
            pid = find_playlist(Y["playlist"])
            if pid:
                add_to_playlist(vid, pid)
                rec["playlist"] = Y["playlist"]
            else:
                rec["warning"] = f"Playlist \"{Y['playlist']}\" was not found. Add the video by hand."
        except YouTubeError as e:
            rec["warning"] = f"Playlist not set: {e}"
    if not location_for(match_title):
        note = "No place in the locations table for this match. Add it to config.json (youtube, locations)."
        rec["warning"] = (rec.get("warning", "") + " " + note).strip()
    log(f"YouTube: done {rec['url']}" + (f" ({rec['warning']})" if rec.get("warning") else ""))
    return rec


# ---------------------------------------------------------------- command line
def _safe(s):
    return re.sub(r"[^\w .,()+\-]+", "_", s)


def main(argv):
    if len(argv) < 2 or argv[1] not in ("auth", "upload", "preview"):
        print(__doc__)
        return 2
    cmd = argv[1]
    try:
        if cmd == "auth":
            url, t = authorize()
            print("Sign in with the browser window. If none opened, open this address:\n" + url)
            t.join()
            print("Connected." if connected() else "Not connected.")
            return 0 if connected() else 1
        for d in argv[2:]:
            d = EDITED / d if not Path(d).is_absolute() else Path(d)
            folders = [d.name]
            md = build_metadata(d.name, folders, "", _safe)
            md["video"] = d / "Match - horizontal.mp4"
            print(f"Title: {md['title']}\nVideo: {md['video']}\nDescription:\n{md['description']}\n")
            if cmd == "upload":
                print(post_match(d.name, folders, "", _safe))
        return 0
    except YouTubeError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
