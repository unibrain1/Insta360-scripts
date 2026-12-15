"""Title, stage and closing cards for the match video. Draw them with Pillow.

Fonts, colors and text come from config.json (section "cards").
"""
import datetime as dt
import re

from PIL import Image, ImageDraw, ImageFont

import settings

CFG = settings.CFG
C = CFG["cards"]
T = C["text"]
FONT = CFG["paths"]["font"]


def _col(name):
    return settings.tuple_color(C[name])


def _scale(w, h):
    """Size factor from the 1920x1080 design. Vertical video is narrower, so it is bigger."""
    return w / 1920 if w >= h else w / 1080 * 0.9


def clean_match_name(name):
    """Remove a sponsor line and the date from a match name.

    The cards show the date on its own line.
    """
    name = name.split(" | ")[0]
    months = ("Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|"
              "Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?")
    name = re.sub(rf"\s*[-–—|:]*\s*({months})\s+\d{{1,2}}(st|nd|rd|th)?,?\s+\d{{4}}", "", name)
    return re.sub(r"\s{2,}", " ", name).strip(" -–—|:")


def _font(size):
    return ImageFont.truetype(FONT, int(size))


def entry_text(template_key, division, entry):
    """Format [place, percent, total] with a template from config.json."""
    if not entry or entry[0] is None:
        place, total, percent = "?", "?", "?"
        pct = "n/a"
        return T[template_key].format(division=division, place=place, total=total, percent=pct)
    place, pct, total = entry
    return T[template_key].format(division=division, place=place, total=total, percent=f"{pct:.2f}")


def _fit(d, lines, size, max_w):
    """A font of this size, made smaller when the longest line is wider than max_w."""
    f = _font(size)
    widest = max(d.textlength(t, font=f) for t in lines)
    return _font(size * max_w / widest) if widest > max_w else f


def _centered(d, w, y, text, font, fill):
    d.text((w / 2, y), text, font=font, fill=fill, anchor="ma")
    return y + font.size * 1.25


def _wrap(text, font, max_w, d):
    words, lines, cur = text.split(), [], ""
    for word in words:
        trial = (cur + " " + word).strip()
        if d.textlength(trial, font=font) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def pretty_date(iso, iso_end=None):
    """'2026-10-24' becomes 'October 24, 2026'. With an end date: 'October 2-4, 2026'."""
    try:
        a = dt.datetime.strptime(iso[:10], "%Y-%m-%d")
        if iso_end and iso_end[:10] != iso[:10]:
            b = dt.datetime.strptime(iso_end[:10], "%Y-%m-%d")
            if (a.year, a.month) == (b.year, b.month):
                return f"{a.strftime('%B')} {a.day}-{b.day}, {a.year}"
            return f"{a.strftime('%B %-d')} - {b.strftime('%B %-d, %Y')}"
        return a.strftime("%B %-d, %Y")
    except ValueError:
        return iso


def stage_card(w, h, stage, name, time_s, division, div_entry, all_entry):
    """Dimmed frame with a centered panel. Return an RGBA image of size w x h."""
    img = Image.new("RGBA", (w, h), (0, 0, 0, int(C["dim_alpha"])))
    d = ImageDraw.Draw(img)
    u = _scale(w, h)
    pw, ph = min(int(1400 * u), w - 80), int(560 * u)
    x0, y0 = (w - pw) // 2, (h - ph) // 2
    d.rounded_rectangle((x0, y0, x0 + pw, y0 + ph), int(36 * u), fill=_col("panel_color"))
    y = y0 + 36 * u
    y = _centered(d, w, y, T["stage"].format(stage=stage), _font(96 * u), _col("title_color"))
    if name and not name.strip().lower().startswith("stage"):
        nf = _font(44 * u)
        for ln in _wrap(name.strip(), nf, pw - 80 * u, d)[:2]:
            y = _centered(d, w, y, ln, nf, _col("muted_color"))
    y += 10 * u
    y = _centered(d, w, y, T["time"].format(time=f"{time_s:.2f}"), _font(60 * u), _col("highlight_color"))
    y += 14 * u
    f = _font(52 * u)
    if div_entry is not None or all_entry is not None:
        lines = [entry_text("division", division, div_entry), entry_text("overall", division, all_entry)]
        f = _fit(d, lines, 52 * u, pw - 60)
        y = _centered(d, w, y, lines[0], f, _col("text_color"))
        _centered(d, w, y, lines[1], f, _col("text_color"))
    return img


def title_card(w, h, match_name, date_text, division, shooter):
    img = Image.new("RGBA", (w, h), _col("background_color"))
    d = ImageDraw.Draw(img)
    u = _scale(w, h)
    nf = _font(84 * u)
    lines = _wrap(match_name, nf, w * 0.86, d)
    block = len(lines) * nf.size * 1.25 + 40 * u + 60 * 1.25 * u * 2 + 40 * u
    y = (h - block) / 2
    for ln in lines:
        y = _centered(d, w, y, ln, nf, _col("title_color"))
    y += 40 * u
    y = _centered(d, w, y, date_text, _font(60 * u), _col("highlight_color"))
    y = _centered(d, w, y, T["title_division"].format(division=division), _font(60 * u), _col("text_color"))
    y += 30 * u
    _centered(d, w, y, shooter, _font(48 * u), _col("muted_color"))
    return img


def closing_card(w, h, division, div_entry, all_entry, shooter):
    img = Image.new("RGBA", (w, h), _col("background_color"))
    d = ImageDraw.Draw(img)
    u = _scale(w, h)
    y = h / 2 - 260 * u
    y = _centered(d, w, y, T["closing_title"], _font(96 * u), _col("title_color"))
    y += 40 * u
    lines = [entry_text("division", division, div_entry), entry_text("overall", division, all_entry)]
    f = _fit(d, lines, 64 * u, w - 100)
    for ln in lines:
        y = _centered(d, w, y, ln, f, _col("highlight_color"))
    y += 40 * u
    _centered(d, w, y, shooter, _font(48 * u), _col("muted_color"))
    return img
