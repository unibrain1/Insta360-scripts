"""List the folders in by_date and suggest which ones are one match (a multi-day match)."""
import datetime as dt
import difflib
import re
from pathlib import Path

NAME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\s*-\s*(.*)$")
MAX_GAP_DAYS = 1            # days apart that still count as the next day of the same match
SIMILAR = 0.85              # how alike two titles must be, 0 to 1


def split_name(name):
    """'2026-10-02 - IPSC Nationals' becomes ('2026-10-02', 'IPSC Nationals')."""
    m = NAME_RE.match(name)
    return (m.group(1), m.group(2).strip()) if m else (None, name.strip())


def normalize(title):
    """Lower case, no punctuation, one space between words, no 'day 2' words."""
    t = re.sub(r"\bday\s*\d+\b", " ", title.lower())
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    return " ".join(t.split())


def similar(a, b):
    na, nb = normalize(a), normalize(b)
    if not na or not nb:
        return False
    return na == nb or difflib.SequenceMatcher(None, na, nb).ratio() >= SIMILAR


def list_folders(by_date):
    """Return the folder names in by_date, oldest first."""
    base = Path(by_date)
    names = [p.name for p in base.iterdir() if p.is_dir() and not p.name.startswith(".")]
    return sorted(names)


def suggest_groups(names):
    """Group folders on the same or the next day whose titles are alike.

    Return a list of groups, each a list of folder names in date order.
    """
    dated = []
    for n in names:
        d, title = split_name(n)
        dated.append((d, title, n))
    dated.sort(key=lambda x: (x[0] or "9999", x[2]))
    groups = []
    for d, title, n in dated:
        placed = False
        if d and groups:
            last = groups[-1]
            ld, ltitle, _ = last[-1]
            if ld:
                gap = (dt.date.fromisoformat(d) - dt.date.fromisoformat(ld)).days
                if 0 <= gap <= MAX_GAP_DAYS and similar(title, ltitle):
                    last.append((d, title, n))
                    placed = True
        if not placed:
            groups.append([(d, title, n)])
    return [[x[2] for x in g] for g in groups]


def group_title(folders):
    """A short name for a group: the title of its first folder, and the dates."""
    first = split_name(folders[0])
    last = split_name(folders[-1])
    title = first[1]
    if len(folders) > 1 and first[0] and last[0]:
        return f"{title} ({first[0]} to {last[0]})"
    return f"{title} ({first[0]})" if first[0] else title
