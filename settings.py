"""Read config.json (next to this file) and fill in defaults for keys that are missing."""
import copy
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG_FILE = HERE / "config.json"

DEFAULTS = {
    "shooter": {"member_number": "", "name": ""},
    "paths": {
        "by_date": str(HERE.parent / "by_date"),
        "edited": str(HERE.parent / "edited"),
        "gyroflow": "/Applications/Gyroflow.app/Contents/MacOS/gyroflow",
        "font": "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    },
    "matching": {
        "camera_time_zone": "America/Los_Angeles", "whisper_model": "small.en",
        "clock_offset_hours": None, "max_time_gap_s": 720, "close_time_gap_s": 30, "min_audio_score": 3.0,
        "end_call_prompt": "If you are finished, unload and show clear. Standby. Range is clear.",
    },
    "timing": {
        "keep_before_beep_s": 1.0, "stop_before_end_call_s": 0.25, "tail_without_end_call_s": 3.0, "min_after_last_shot_s": 1.0, "max_end_call_delay_s": 10.0, "end_call_window_s": 25.0,
        "stage_card_s": 1.0, "title_card_s": 3.0, "closing_card_s": 3.0, "fade_s": 0.5,
    },
    "framing": {"look_down_deg": 6.0, "smoothness": 0.5, "horizon_lock_percent": 100, "intermediate_mbps": 60},
    "video": {
        "fps": 50, "crf": 18, "preset": "fast",
        "render_jobs": 1, "stage_encoder": "x264", "stage_bitrate_mbps": 30, "build_encoder": "x264", "build_preset": "fast", "build_bitrate_mbps": 30, "build_parallel": False,
        "horizontal": {"width": 1920, "height": 1080, "fov": 1.0},
        "vertical": {"width": 1080, "height": 1920, "fov": 1.0},
    },
    "overlay": {
        "box": {
            "horizontal": {"width": 760, "height": 190, "x": 40, "y_from_bottom": 230},
            "vertical": {"width": 760, "height": 190, "x": 40, "y_from_bottom": 330},
        },
        "timer_font_px": 88, "line_font_px": 44, "label_font_px": 44,
        "background": [0, 0, 0, 170], "corner_radius": 22,
        "timer_color": [255, 255, 255, 255], "label_color": [200, 200, 200, 255],
        "shot_color": [255, 214, 10, 255],
        "text": {"time": "TIME", "shot": "SHOT", "split": "SPLIT", "no_shot_yet": "SHOT 0   SPLIT --"},
    },
    "youtube": {
        "privacy": "private", "playlist": "Shooting", "category_id": 17, "language": "en", "audio_language": "en-US",
        "hashtags": ["#uspsa"], "ipsc_hashtags": ["#ipsc"],
        "division_hashtags": {"Open": ["#onlyshootopen", "#uspsaopen"]},
        "ai_content": False, "paid_promotion": False, "locations": [],
    },
    "cards": {
        "dim_alpha": 150, "panel_color": [10, 10, 10, 235], "background_color": [8, 8, 8, 255],
        "title_color": [255, 255, 255, 255], "text_color": [255, 255, 255, 255],
        "highlight_color": [255, 214, 10, 255], "muted_color": [200, 200, 200, 255],
        "text": {
            "stage": "STAGE {stage}", "time": "Time  {time}",
            "division": "Division ({division}):  {place} of {total}   {percent}%",
            "overall": "Overall:  {place} of {total}   {percent}%",
            "closing_title": "MATCH RESULTS", "title_division": "{division}",
        },
    },
}


def _merge(base, extra):
    out = copy.deepcopy(base)
    for k, v in (extra or {}).items():
        if k.startswith("_"):
            continue
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load(path=None):
    """Return the settings as a nested dict."""
    path = Path(path) if path else Path(os.environ.get("MATCH_CONFIG") or CONFIG_FILE)
    user = json.load(open(path)) if path.exists() else {}
    return _merge(DEFAULTS, user)


def tuple_color(c):
    return tuple(int(x) for x in c)


CFG = load()
