"""Raster figures for curation by lines: each panel the drawing could not give (an embedded image, a scanned page, axes
that cannot be calibrated) cropped from the page image for a reader that looks at it, and what the reader reads made a
reading like a vector panel's, so the model cites its points the same way (``@fig2b:s1.m3``).

    python -m scale.rasterfigure jobs <folder>                    # the crops and one prompt per panel
    python -m scale.rasterfigure read <folder> --model <id> [--reads 2] [--base-url ... --key-env VAR]

**Jobs.** :func:`jobs` writes, for each such panel of :func:`scale.figurerows.read_figures`, the panel cropped from
the PDF page with a margin for its tick labels (``work/figures/raster/<job>.png``, ``<job>`` the figure key and
panel letter: ``fig2b``) and the prompt a reader answers (``<job>.md``: the caption, the panel and the reading
format), listed in ``work/figures/raster/jobs.json``. An image of several panels is also cut into them
(:mod:`scale.panels`; needs numpy, the ``search`` extra: without it the image is read whole), each part drawn afresh from the page at a size to read it by
(``<job>.p1.png``, listed as the job's ``pieces``). The crops reproduce part of the source's pages: like the page
images, they stay local.

**Readings.** A reader (a person, an agent or a vision-capable model through :func:`read`) writes
``<job>.r1.txt`` and, read again without seeing the first, ``<job>.r2.txt``: the axes with the numbers printed along
them, each series once with its legend label, its kind, its axis and its colour, and its points::

    axes x="Potential (V vs RHE)" y="Faradaic efficiency (%)" xticks="-1.0 -0.8 -0.6" yticks="0 20 40 60"
    series s1 "Cu" marker left #cc0000
    s1: -0.8 45.2; -0.9 52
    s2 "CuZn" "Cu foil" 12.0 0.5          # or one point a line: series, legend, x (a category quoted), y, its uncertainty
    panel b                               # an image holding lettered panels: each panel's points after its letter
    none "a micrograph: nothing plotted"

**Merge.** :func:`merge` turns the readings into panels of the readings dictionary. With two readings a point is
kept where both read it (the same series by legend, the same x or the other reading's series interpolated at its x,
y within twice :data:`scale.pagereading.FIGURE_TOLERANCE` or 3 % of the panel's span): its y the mean, its
uncertainty the larger of the two given and half their difference. A point only one reading has is kept as read
once; two readings that disagree beyond that are left out and listed in the panel's ``unconfirmed``. One reading alone is measured on the
image where its marks can be found (:mod:`scale.digitize`, needs numpy) and otherwise gives its points as read, the
evidence noting which. A line that could not be used is listed in the figure's ``unused_lines``. The evidence is ``kind: figure, reading: vision`` with the panel's region; the compiler checks
each value against it as it does a vector reading's.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shlex
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import docmap, figurerows, panels as cutter, sourcetext
from .pagereading import FIGURE_TOLERANCE

DPI = 300
MARGIN = (0.06, 0.01, 0.02, 0.03)        # page fractions added left, top, right, bottom: tick labels outside a region
PIECE = 1500                             # pixels of the longer side of a panel cut out to be read on its own
FINEST = 600                             # and never drawn finer than this many dots per inch
NUMBER = re.compile(r"^[-−+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?$")

PROMPT = """Read the plotted values of figure panel `{job}` from the image.

Caption, as the page prints it (words of the page can follow it; take names from it, never a value):
{caption}

Answer in lines of these forms only. For each plot in the image:

    panel <letter>
    axes x="<x axis title and unit as printed>" y="<y axis title and unit>" xticks="<the numbers printed along the x axis, in order>" yticks="<the numbers printed along the y axis, from the bottom up>" at="<the middle of this plot in the image: % from the left, % from the top>"
    series s1 "<its legend label, or the caption's name for it>" <marker|curve|bar|stack> <left|right> <its colour as #rrggbb>
    s1: <x> <y>; <x> <y>; <x> <y>

- The `panel` line only when the image holds several lettered panels. Read every panel that plots values.
- A second y axis on the right: add y2="<title and unit>" y2ticks="<its numbers, from the bottom up>" to the axes line; a series read on it is `right`, every other `left`.
- One series per colour or symbol, s1, s2 ... in each panel. `marker`: symbols, joined by a line or not: every symbol, also where they overlap. `curve`: a line without symbols: 12 to 25 points that show its shape: its ends, every peak, dip and shoulder, and the bends between them. `bar`: every bar. `stack`: the parts of stacked bars, each part's own value, not the running total.
- Every plotted thing is a series, however small or pale: a second curve under the first, a reference pattern (`bar`: every line at its position, with its height), a scatter's every symbol, a box plot's points. An energy or reaction diagram: a `marker` series per path, with every level in order, the step's printed name in quotes as its x (`"TS1" 1.24`).
- An inset, or a second plot in the same panel, is a plot of its own: its own axes line and its own series after it, under the same `panel` letter.
- Every point has both its x and its y, never y alone: `"2.8 V" 0.31`, not `0.31`. Bars in groups: a series per colour, x the group's label; when a group's bars have no label on the axis, x is what the legend or the figure says of each. When a plot is in blocks side by side (two samples, before and after), a series per colour and block, the block named in its label: `"Ag+, sample A"`.
- x and y as numbers read off the axes, tick numbers on a log axis as 0.1 1 10 100. A category on x in quotes, as printed.
- A point from other work (marked with a reference) is not read. What you cannot see is left out; never guess.
- If nothing is plotted (a micrograph, a photograph, a scheme), write one line: none "<what it shows>"
"""


MISSED = """

Someone has read this part already; the reading is below. Compare it with the enlarged image, axis by axis and colour by colour, and write what it lacks:

1. every plotted series, path, reference pattern, inset or second plot that is not in it, and every point missing from a series that is, in the same line forms (`panel`, `axes`, `series`, `s1: x y; x y`), read as carefully as if nobody had read it; begin with the `panel` line, repeat the `axes` line of the plot they belong to, and give new series numbers from {n} up;
2. then, in the bar form described above, what the image shows besides plotted points and the reading does not say or has wrong.

Do not repeat what the reading has. Write `complete` when it lacks nothing.

# The reading

{reading}"""
PROOF = """

Someone with weaker eyes has read this part already; the reading is below. Proof-read it against the enlarged image and write corrections only, in the same line forms:

1. Every series that is wrong: read as the wrong colour, symbol or legend entry, on the wrong axis, or with values off by more than about 2 % of the axis where you look closely. Test each one at its start, its end, its highest and lowest point, and in between where it is steep. Write the whole series again, right, under its own panel and its own number (`panel b`, then `series s2 ...`, then `s2: x y; x y`), a curve with as many points as its shape needs (more where it is steep or peaked).
2. Every plotted series, path, reference pattern, inset or second plot that the reading lacks, numbered on from {n}, with its `panel` and `axes` lines.
3. Then, in the bar form described above, what else the image shows that the reading does not say; and each note of the reading ([n1], [n2], ...) that the image contradicts, written again in full as it should be, with everything in it that is right, after its number: `[n2] b | O | ...`. Write what is so, never about the reading ("replaces", "not 5 as stated"): only the last form is kept.

4. One line `unsettled "<what, and why>"` for each part of a plot whose values even the enlarged image does not give: curves that lie on each other, marks too small or too many to tell apart. Not for what you read or corrected.

Say nothing of what is right. Write `complete` when nothing is wrong and nothing lacks.

# The reading

{reading}"""
PART = """

The first image is the whole figure, small: use it only for the legend, the panel letters and what the panels share. The second image is one part of it, enlarged: read this part only, and everything in it, except what is cut off at its edges and belongs to a neighbour. Begin with `panel <the letter printed for this part>`, or `panel -` when it has none; when the part holds several lettered panels, each after its own `panel` line."""


def _job_name(key: str, panel: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", f"{key}{panel}")


def jobs(folder: Path, readings: dict[str, dict]) -> list[dict]:
    """The panels to read by eye, each cropped and given its prompt (module docstring); the list kept in jobs.json."""
    folder = Path(folder)
    d = folder / "work" / "figures" / "raster"
    out = []
    drawn = {f.get("key"): f for f in (docmap.load(folder) or {}).get("figures") or []}
    for key, r in readings.items():
        panels = [p for p in r.get("panels") or [] if "refused" in p]
        read_before = any((d / f"{_job_name(key, p['panel'])}.r1.txt").is_file() for p in panels if p["panel"])
        whole_figure = bool(panels) and len(r["panels"]) > 1 and not read_before
        if whole_figure:                                 # the image parts the panels better than
            f = drawn.get(key) or {}                     # the letters' places do
            boxes = [p["region"] for p in r["panels"] if p.get("region")] or [p["region"] for p in panels]
            same = f.get("region") and f.get("pdf_page") == r.get("pdf_page")
            region = f["region"] if same else [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]
            panels = [{"panel": "", "region": list(region), "refused": panels[0]["refused"]}]
        if not panels or not r.get("pdf"):
            continue
        d.mkdir(parents=True, exist_ok=True)
        fitz = sourcetext._fitz()
        with fitz.open(r["pdf"]) as doc:
            page = doc[r["pdf_page"] - 1]
            W, H = page.rect.width, page.rect.height
            for p in panels:
                name = _job_name(key, p["panel"])
                x0, y0, x1, y1 = p["region"]
                box = (max(0.0, x0 - MARGIN[0]), max(0.0, y0 - MARGIN[1]), min(1.0, x1 + MARGIN[2]),
                       min(1.0, y1 + MARGIN[3]))
                png = d / f"{name}.png"
                clip = fitz.Rect(box[0] * W, box[1] * H, box[2] * W, box[3] * H)
                whole = page.get_pixmap(clip=clip, dpi=DPI)
                whole.save(png)
                pieces, places = _pieces(fitz, page, whole, clip, fitz.Rect(x0 * W, y0 * H, x1 * W, y1 * H), d / name)
                (d / f"{name}.md").write_text(PROMPT.format(job=name, caption=docmap.caption_text(folder, drawn.get(key) or r)), encoding="utf-8")
                out.append({"job": name, "figure": key, "panel": p["panel"], "page": r.get("page"),
                            "pdf_page": r["pdf_page"], "region": p["region"], "png": str(png), "why": p["refused"],
                            **({"pieces": pieces, "places": places} if pieces else {}), **({"whole": True} if whole_figure else {})})
    if out:
        (d / "jobs.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    return out


def _pieces(fitz, page, whole, clip, region, stem: Path) -> tuple[list[str], list[list[float]]]:
    """The panels of an image that the map could not split (:mod:`scale.panels`), each drawn afresh from the page at a size
    to read it by (an image of one panel is one piece), and their places as shares of the page; none without numpy."""
    try:
        import numpy as np
    except ImportError:
        return [], []
    z = DPI / 72
    pad = 5                                              # points kept around the region: a letter at its edge
    inner = fitz.Rect(region.x0 - pad, region.y0 - pad, region.x1 + pad, region.y1 + pad) & clip
    pm = page.get_pixmap(clip=inner, dpi=DPI)
    rgb = np.frombuffer(pm.samples, np.uint8).reshape(pm.height, pm.stride)[:, :pm.width * pm.n].reshape(pm.height, pm.width, pm.n)[:, :, :3]
    boxes = cutter.cut(rgb)
    out, places = [], []
    for n, (a, b, c, e) in enumerate(boxes, 1):
        box = fitz.Rect(inner.x0 + a / z, inner.y0 + b / z, inner.x0 + c / z, inner.y0 + e / z)
        zoom = min(FINEST / 72, PIECE / max(box.width, box.height))
        png = stem.with_name(f"{stem.name}.p{n}.png")
        page.get_pixmap(clip=box, matrix=fitz.Matrix(zoom, zoom)).save(png)
        out.append(str(png))
        places.append([round(v, 4) for v in (box.x0 / page.rect.width, box.y0 / page.rect.height,
                                             box.x1 / page.rect.width, box.y1 / page.rect.height)])
    return out, places


def lettered(texts: list[str]) -> list[str]:
    """The pieces' readings with a letter for each: the one read, or, for a piece that gave none, the one its place in
    the reading order leaves open."""
    first = [re.search(r"^\s*panel\s+\(?([A-Za-z-])\)?\s*$", t, re.M) for t in texts]
    have = [m.group(1).lower() if m and m.group(1) != "-" else None for m in first]
    if len(texts) == 1 and have[0] is None:              # a figure of one plot has no letter
        return [re.sub(r"^\s*panel\s+-\s*$\n?", "", texts[0], flags=re.M)]
    taken = {x.lower() for t in texts for x in re.findall(r"^\s*panel\s+\(?([A-Za-z])\)?\s*$", t, re.M)}
    out = []
    for n, (t, h) in enumerate(zip(texts, have)):
        if h is None:
            before = next((have[k] for k in range(n - 1, -1, -1) if have[k]), None)
            guess = chr(ord(before) + 1) if before else "a"
            h = guess if guess not in taken else next(c for c in "zyxwvutsrqponmlkjihgfedcba" if c not in taken)
            taken.add(h)
            have[n] = h
            t = re.sub(r"^\s*panel\s+-\s*$", "", t, flags=re.M)
            t = f"panel {h}\n{t.strip()}"
        out.append(t)
    return out


# ------------------------------------------------------------------------------------------ reading
def parse(text: str) -> dict:
    """A reading: {"axes": {...}, "panel_axes": {letter: {...}}, "points": [{"panel", "series", "legend", "x", "y",
    "u_y"}], "none": str | None, "problems": [...]}; a ``panel b`` line puts the points after it on panel b."""
    out: dict = {"axes": {}, "points": [], "none": None, "problems": []}
    panel = ""
    named_so = _letters(text)
    declared: dict[tuple[str, str], dict] = {}
    now: dict[tuple[str, str], str] = {}                 # the id a series goes by, where its own was taken
    for n, raw in enumerate(text.splitlines(), 1):
        line = _uncommented(raw).strip().strip("`")
        if not line:
            continue
        head = PANEL.match(line)
        if head:
            name = head[1].strip("() ").lower()
            panel = named_so.get(name, name)
            continue
        named = re.match(r'^(s\d+)\s+"([^"]*)"\s*:\s*(?=\S)', line)      # the legend given on the points' own line
        if named:
            declared.setdefault((panel, named[1]), {"legend": named[2], "kind": "marker", "side": "left", "colour": None})
            line = f"{named[1]}: {line[named.end():]}"
        try:
            tok = _words(line) if re.match(r"^s\d+:", line) else shlex.split(line)
        except ValueError:
            out["problems"].append(f"line {n}: unbalanced quotes")
            continue
        if tok[0] == "series" and len(tok) >= 3 and re.match(r"^s\d+$", tok[1]):
            sid = tok[1]
            if any(p["panel"] == panel and p["series"] == sid for p in out["points"]) and declared.get((panel, sid), {}).get("legend") != tok[2]:
                sid = next(f"s{k}" for k in range(2, 999) if (panel, f"s{k}") not in declared)     # another part of the panel, numbered from s1 again
            now[panel, tok[1]] = sid
            declared[panel, sid] = {"legend": tok[2], "kind": next((t for t in tok[3:] if t in KINDS), "marker"),
                                       "side": "right" if "right" in tok[3:] else "left",
                                       "colour": next((t.lower() for t in tok[3:] if re.match(r"^#[0-9A-Fa-f]{6}$", t)), None)}
        elif re.match(r"^s\d+:$", tok[0]):
            sid = now.get((panel, tok[0][:-1]), tok[0][:-1])
            d = declared.get((panel, sid)) or {"legend": sid, "kind": "marker", "side": "left", "colour": None}
            pairs = _pairs(line.split(":", 1)[1].replace("%", ""))
            ticks = _ticks((out.get("panel_axes", {}).get(panel) or {}).get("xticks", ""))
            if len(pairs) > 1 and len(pairs) == len(ticks) and all(len(t) == 1 for t in pairs):
                pairs = [[x, t[0]] for x, t in zip(ticks, pairs)]      # y alone, one for each printed x: they are in its order
            for t in pairs:
                if len(t) != 2 or not NUMBER.match(t[1]):
                    out["problems"].append(f"line {n}: {' '.join(t)!r} is not a point (x y)")
                    continue
                x = t[0]
                out["points"].append({"panel": panel, "series": sid, "legend": d["legend"], "kind": d["kind"], "side": d["side"],
                                      "colour": d["colour"],
                                      "x": float(x) if NUMBER.match(x) else t[0], "y": float(t[1]), "u_y": None})
        elif tok[0] == "axes":
            new, letter = dict(t.split("=", 1) for t in tok[1:] if "=" in t), panel.rstrip("0123456789")
            base = letter or "a"                         # an unlettered figure's second plot is a2: fig1a2, never fig12
            known = out.setdefault("panel_axes", {})
            if panel in known and any(p["panel"] == panel for p in out["points"]):
                def said(ax):                            # an axes line written again, or an inset's or a second plot's
                    return [re.sub(r"\W", "", str(ax.get(k, "")).lower()) for k in ("x", "y")]
                panel = next((n for n in known if n.rstrip("0123456789") in (letter, base) and said(known[n]) == said(new)),
                             next(f"{base}{k}" for k in range(2, 99) if f"{base}{k}" not in known))
            known.setdefault(panel, new)
            out["axes"] = out["panel_axes"].get("", {})
        elif tok[0] == "none":
            out["none"] = " ".join(tok[1:]) or "nothing plotted"
        elif re.match(r"^s\d+$", tok[0]) and len(tok) in (4, 5):
            legend, xs, ys = tok[1], tok[2], tok[3]
            u = tok[4] if len(tok) >= 5 else None
            if not NUMBER.match(ys.replace("−", "-")):
                out["problems"].append(f"line {n}: y {ys!r} is not a number")
                continue
            x = float(xs.replace("−", "-")) if NUMBER.match(xs.replace("−", "-")) else xs
            uy = float(u) if u is not None and NUMBER.match(u) else None
            out["points"].append({"panel": panel, "series": tok[0], "legend": legend, "x": x,
                                  "y": float(ys.replace("−", "-")), "u_y": uy})
        else:
            out["problems"].append(f"line {n}: not a point line (s1 \"label\" x y u)")
    return out


KINDS = ("marker", "curve", "bar", "stack")
PANEL = re.compile(r"^\s*`?panel\b:?\s*([^\s=\"`|:]{1,24}(?:\s[^\s=\"`|:]{1,24})?|(?!\(?[a-z]\)?\s)(?!.*\b(?:has|have|shows?|is|are|contains?|displays?|plots?)\b)[^\s=\"`|:]{2,24}(?:\s[^\s=\"`|:]{1,24}){2,3}|)\s*:?`?\s*$", re.I)
ANSWER = re.compile(r"\s*(?:panel\b|axes\b|series\b|stack\b|none\b|unsettled\b|s\d+\b.*?:|\W*\d+\s*[.:)]|\W*MISSING\b|.*\|)", re.I)


def unfenced(text: str) -> str:
    """An answer without the code fences a model may put around it or around its parts: what stands in every fence, and
    the lines between them that are in an answer's form (not the talk around them)."""
    if "```" not in text:
        return text
    out, inside = [], False
    for x in text.splitlines():
        if x.strip().startswith("```"):
            inside = not inside
            said = x.strip().strip("`").strip()          # an answer may start or end on the fence's own line
            if said and ANSWER.match(said):
                out.append(said)
        elif inside or ANSWER.match(x):
            out.append(x)
    return "\n".join(out) + "\n" if out else ""


def _letters(text: str) -> dict[str, str]:
    """The letters of the panels a reader named by a word or a number ("panel top", "panel 2"): the free ones in their
    order; none for the only panel."""
    heads = list(dict.fromkeys(m[1].strip("() ").lower() for m in map(PANEL.match, text.splitlines()) if m))
    free = [c for c in "abcdefghijklmnopqrstuvwxyz" if c not in heads]
    return {h: "" if len(heads) == 1 else c for h, c in zip([h for h in heads if not re.match(r"^[a-z]$", h)], free)}


def relettered(text: str) -> str:
    """A reading whose panels are named by letters only (:func:`_letters`), for what looks for them line by line."""
    to, out, lines = _letters(text), [], text.splitlines()
    for n, raw in enumerate(lines):
        m = PANEL.match(raw)
        said = None if m else re.match(r"\s*`?panel\s*:?\s+\(?([A-Za-z])\)?[\s:,.–-]+\S", raw, re.I)
        after = next((x for x in lines[n + 1:] if x.strip()), "")
        if said and re.match(r"\s*`?(?:axes\b|series\s+s\d|s\d+\b)", after):       # `panel (b) XRD of Cu`, and then its points
            out.append(f"panel {said[1].lower()}")
        name = m and m[1].strip("() ").lower()
        if m and name in to:
            raw = f"panel {to[name] or '-'}"
        elif m and re.fullmatch(r"[a-z]", name):         # `panel b:`, `panel: (b)`
            raw = f"panel {name}"
        out.append(raw)
    return "\n".join(out)


def _uncommented(raw: str) -> str:
    """The line without a trailing ``# comment``. A # inside quotes is part of a name (a site, "C#OH"; a card, "PDF #04"),
    and one before six hex digits is a colour."""
    quoted = False
    for k, c in enumerate(raw):
        if c == '"':
            quoted = not quoted
        elif c == "#" and not quoted and not re.match(r"#[0-9A-Fa-f]{6}\b", raw[k:]):
            return raw[:k]
    return raw


def _ticks(text: str) -> list[str]:
    """The labels of an axis line's ticks: quoted ones, else split at commas, else at spaces."""
    quoted = re.findall(r"""['"]([^'"]+)['"]""", text)
    return quoted or [t.strip() for t in (text.split(",") if "," in text else text.split()) if t.strip()]


def _pairs(text: str) -> list[list[str]]:
    """The points of a series' line: ``x y; x y``, a category on x quoted."""
    out = []
    for part in re.findall(r'(?:"[^"]*"|[^;"])+', text):
        t = [_plain(x) for x in _words(part)]
        if len(t) > 2 and not all(NUMBER.match(x) for x in t[:-1]):      # a category of several words, unquoted
            t = [" ".join(t[:-1]).strip("'"), t[-1]]
        if t:
            out.append(t)
    return out


def _words(text: str) -> list[str]:
    """The words of a line, quoted ones whole; an apostrophe is a letter like any other (5', Young's)."""
    lex = shlex.shlex(text, posix=True)
    lex.whitespace_split, lex.quotes, lex.escape, lex.commenters = True, '"', "", ""
    return list(lex)


def _plain(word: str) -> str:
    """A number as Python reads it: a true minus sign, a comma after it or between its thousands; any other word as it is."""
    n = word.replace("−", "-").rstrip(",")
    n = n.replace(",", "") if re.match(r"^-?\d{1,3}(?:,\d{3})+(?:\.\d+)?$", n) else n
    return n if NUMBER.match(n) else word


def _agree(a: float, b: float) -> bool:
    rel, ab = FIGURE_TOLERANCE
    return abs(a - b) <= max(rel * max(abs(a), abs(b)), ab) + 1e-9


def _same_x(a, b) -> bool:
    if isinstance(a, str) or isinstance(b, str):
        return str(a).strip().lower() == str(b).strip().lower()
    return _agree(a, b)


def _series_key(p: dict) -> tuple:
    return (p.get("panel") or "", (p.get("legend") or "").strip().lower() or p["series"])


def _interp(pts: list[dict], x: float) -> float | None:
    """y of a series at x by linear interpolation between its two nearest points around x, else None."""
    num = sorted((q["x"], q["y"]) for q in pts if isinstance(q["x"], (int, float)))
    for (x0, y0), (x1, y1) in zip(num, num[1:]):
        if x0 <= x <= x1 and x1 > x0:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return None


def consensus(r1: dict, r2: dict | None) -> tuple[list[dict], list[str]]:
    """The points of two independent readings made one (module docstring): a point both read (the same series by its
    legend, the same x; or the other reading's series interpolated at its x) within the tolerance is their mean; a
    point only one reading has is kept as read once; two readings further apart than three tolerances are left out
    and listed, as is a point one reading has where the other's series disagrees."""
    if r2 is None:
        return [dict(p, reads=1) for p in r1["points"]], []
    ys: dict[str, list[float]] = {}                      # each panel by its own axis: another's may run to thousands
    for p in r1["points"] + r2["points"]:
        ys.setdefault(p.get("panel") or "", []).append(p["y"])

    def tol(p: dict, a: float, b: float) -> float:
        rel, ab = FIGURE_TOLERANCE
        y = ys[p.get("panel") or ""]
        return max(rel * max(abs(a), abs(b)), ab, 0.03 * (max(y) - min(y)))
    by1: dict[tuple, list[dict]] = {}
    for p in r1["points"]:
        by1.setdefault(_series_key(p), []).append(p)
    by2: dict[tuple, list[dict]] = {}
    for q in r2["points"]:
        by2.setdefault(_series_key(q), []).append(q)
    named = {(p.get("panel") or "", p["series"]): _series_key(p) for p in r1["points"]}
    kept, unconfirmed, used = [], [], set()
    for p in r1["points"]:
        where = f"{p.get('panel') or ''}{' ' if p.get('panel') else ''}{p['series']} x={p['x']}"
        other = by2.get(_series_key(p)) or [q for q in r2["points"] if q.get("panel") == p.get("panel")
                                              and q["series"] == p["series"] and _series_key(q) not in by1]
        hit = next((q for q in other if id(q) not in used and _same_x(p["x"], q["x"])), None)
        y2 = hit["y"] if hit else (_interp(other, p["x"]) if isinstance(p["x"], (int, float)) else None)
        if hit:
            used.add(id(hit))
        if y2 is None:
            kept.append(dict(p, reads=1))
            continue
        d = abs(p["y"] - y2)
        if d > 2 * tol(p, p["y"], y2):
            unconfirmed.append(f"{where}: y read {p['y']:g} and {y2:g}")
            continue
        u = max(p["u_y"] or 0, (hit or {}).get("u_y") or 0, d / 2)
        kept.append(dict(p, y=(p["y"] + y2) / 2, u_y=u or None, reads=2))
    for q in r2["points"]:
        if id(q) in used:
            continue
        other = by1.get(_series_key(q)) or []
        y1 = _interp(other, q["x"]) if isinstance(q["x"], (int, float)) else None
        if y1 is not None and abs(q["y"] - y1) > 2 * tol(q, q["y"], y1):
            unconfirmed.append(f"{q.get('panel') or ''}{' ' if q.get('panel') else ''}{q['series']} x={q['x']}: y read {q['y']:g}, other reading "
                               f"{y1:g}")
            continue
        at, key = q.get("panel") or "", _series_key(q)
        series = other[0]["series"] if other else q["series"]
        if not other and named.get((at, series), key) != key and named[at, series] in by2:      # its number is another series' in r1
            series = next((s for (a, s), k in named.items() if a == at and k == key), None) or \
                next(f"s{k}" for k in range(1, 999) if (at, f"s{k}") not in named)
        named.setdefault((at, series), key)
        kept.append(dict(q, series=series, reads=2 if y1 is not None else 1,
                         y=(q["y"] + y1) / 2 if y1 is not None else q["y"]))
    return kept, unconfirmed


def reading_of(job: dict, points: list[dict], axes: dict, unconfirmed: list[str], reads: int) -> dict:
    """The points as a panel reading of :mod:`scale.figurerows` (series of markers by id)."""
    series: dict[str, dict] = {}
    for p in points:
        s = series.setdefault(p["series"], {"id": p["series"], "kind": "markers", "colour": None,
                                            "legend": p["legend"], "markers": []})
        s["markers"].append({"id": f"{p['series']}.m{len(s['markers']) + 1}", "x": p["x"], "y": p["y"],
                             "u_x": None, "u_y": p["u_y"], **({"measured": True} if p.get("measured") else {})})
    measured = sum(bool(p.get("measured")) for p in points)
    note = (f"{measured} of {len(points)} points measured on the page image, the rest read by eye" if measured else
            "read by eye from the page image" + ("; two independent readings agree" if reads == 2 else
                                                 "; read once, not confirmed by a second reading"))
    return {"pdf_page": job["pdf_page"], "region": job["region"], "raster": True, "axes": axes,
            "measured": measured, "series": list(series.values()), "unconfirmed": unconfirmed, "ambiguous": [],
            "evidence": {"kind": "figure", "reading": "vision", "region": job["region"], "note": note}}


def _stamp(png: Path, reading: dict) -> str:
    """What a measurement belongs to: the image and what was read of it."""
    said = json.dumps([reading["points"], reading.get("panel_axes")], sort_keys=True).encode()
    return hashlib.sha256(png.read_bytes() + said).hexdigest() if png.is_file() else ""


def _kept(png: Path, reading: dict) -> dict:
    """What is kept of the measurement of this reading of this image: its points and its panels' places; {} for another."""
    f = png.with_suffix(".points.json")
    got = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}
    return got if isinstance(got, dict) and got.get("of") == _stamp(png, reading) else {}


def _keep(png: Path, reading: dict, points: list[dict] | None, places: dict | None = None) -> None:
    png.with_suffix(".points.json").write_text(json.dumps({"of": _stamp(png, reading), "points": points, "places": places or {}}),
                                               encoding="utf-8")


def _joined(png: Path, pieces: list[Path], places: list, texts: list[str], measure: bool) -> str:
    """The parts' readings as one text; kept beside it, where each panel lies and, when wanted, its points measured on
    the part's own image, under the names the whole text gives them (a second part's panel a is a2 there)."""
    text = "\n".join(texts)
    whole, parts = parse(text), [parse(t) for t in texts]
    if [(p["x"], p["y"]) for r in parts for p in r["points"]] != [(p["x"], p["y"]) for p in whole["points"]]:
        _keep(png, whole, whole["points"])               # read otherwise as one: what is measured apart is not its points
        return text
    points, where, n = [], {}, 0
    for piece, place, r in zip(pieces, places, parts):
        same = whole["points"][n:n + len(r["points"])]
        n += len(same)
        name = {(p["panel"], p["series"]): (q["panel"], q["series"]) for p, q in zip(r["points"], same)}
        where.update({panel: place for panel, _ in name.values() if place})
        for p in measured_points(piece, r) if measure else []:
            panel, series = name[p["panel"], p["series"]]
            points.append(dict(p, panel=panel, series=series))
    _keep(png, whole, points if measure else None, where)
    return text


def measured_points(png: Path, reading: dict) -> list[dict]:
    """One reading's points measured on the crop (:mod:`scale.digitize`), kept beside it; the points as read when the
    image cannot be measured or numpy is not installed."""
    kept = _kept(png, reading)
    if kept.get("points") is not None:
        return kept["points"]
    try:
        import numpy as np

        from . import digitize
    except ImportError:
        return reading["points"]
    fitz = sourcetext._fitz()
    pm = fitz.Pixmap(str(png))
    pm = fitz.Pixmap(pm, 0) if pm.alpha else pm
    pm = fitz.Pixmap(fitz.csRGB, pm) if pm.n != 3 else pm
    rgb = np.frombuffer(pm.samples, np.uint8).reshape(pm.height, pm.stride)[:, :pm.width * 3].reshape(pm.height, pm.width, 3)
    try:
        points, _ = digitize.refine(rgb, reading)
    except (ValueError, IndexError, ZeroDivisionError, OverflowError) as e:   # an odd drawing never loses the reading
        reading["problems"].append(f"not measured: {type(e).__name__}")
        return reading["points"]
    _keep(png, reading, points, kept.get("places"))
    return points


def _alike(r1: dict, r2: dict) -> dict:
    """The second reading with its plots named as the first names them, when both saw the same plots in the same order
    (their axes' titles) and only the names differ: a figure without printed letters is "a" to one reader, "top" to another."""
    def plots(r):
        ax = r.get("panel_axes") or {}
        names = list(ax) + [p["panel"] for p in r["points"] if p["panel"] not in ax]
        return {n: [re.sub(r"\W", "", str((ax.get(n) or {}).get(k, "")).lower()) for k in ("x", "y")] for n in names}
    one, two = plots(r1), plots(r2)
    if set(one) == set(two) or len(one) != len(two) or len(one) > 1 and list(one.values()) != list(two.values()):
        return r2
    to = dict(zip(two, one))
    return dict(r2, points=[dict(p, panel=to[p["panel"]]) for p in r2["points"]],
                panel_axes={to[k]: v for k, v in (r2.get("panel_axes") or {}).items()})


def merge(folder: Path, readings: dict[str, dict]) -> dict[str, dict]:
    """Each job's readings (r1, and r2 when present) put on its panel in ``readings``; returns ``readings``."""
    d = Path(folder) / "work" / "figures" / "raster"
    listed = json.loads((d / "jobs.json").read_text()) if (d / "jobs.json").is_file() else []
    for job in listed:
        r1p, r2p = d / f"{job['job']}.r1.txt", d / f"{job['job']}.r2.txt"
        fig = readings.get(job["figure"])
        if fig and job.get("whole"):
            fig["panels"] = [p for p in fig["panels"] if "refused" not in p] + [{"panel": "", "region": job["region"], "refused": job["why"]}]
        panel = next((p for p in (fig or {}).get("panels") or [] if p["panel"] == job["panel"] and "refused" in p), None)
        if panel is None or not r1p.is_file():
            continue
        r1 = parse(r1p.read_text(encoding="utf-8"))
        r2 = parse(r2p.read_text(encoding="utf-8")) if r2p.is_file() else None
        if r1["none"] is not None and not r1["points"]:  # else only one panel of the image holds nothing
            panel["nothing_plotted"] = r1["none"]
            continue
        r2 = r2 and _alike(r1, r2)
        places = _kept(Path(job["png"]), r1).get("places") or {}
        if r2 is None and job.get("measure", True):
            r1 = dict(r1, points=measured_points(Path(job["png"]), r1))
        points, unconfirmed = consensus(r1, r2)
        reads = 2 if r2 is not None else 1
        unused = r1["problems"] + (r2 or {}).get("problems", [])
        if unused:                                       # what was written of the image and could not be used: never silent
            fig["unused_lines"] = fig.get("unused_lines", []) + unused
        problems = unconfirmed
        letters = sorted({p["panel"] for p in points} | {p["panel"] for p in r1["points"]})
        if job["panel"] and len(letters) > 1 and "" in letters:      # one lettered panel holding a second plot
            own = lambda L: job["panel"] + L.lstrip("a")
            points, letters = [dict(p, panel=own(p["panel"])) for p in points], sorted(map(own, letters))
            r1 = dict(r1, panel_axes={own(k): v for k, v in (r1.get("panel_axes") or {}).items()})
            r2 = r2 and dict(r2, panel_axes={own(k): v for k, v in (r2.get("panel_axes") or {}).items()})
            problems = [re.sub(r"^(?:a(\d+) )?", lambda m: f"{job['panel']}{m[1] or ''} ", u) for u in problems]
        elif job["panel"] or letters in ([], [""]):
            panel["read"] = reading_of(job, points, r1["axes"] or (r2 or {}).get("axes") or {}, problems, reads)
            panel["refused_before"] = panel.pop("refused", None)
            continue
        # one image holding lettered panels the map could not split: a panel entry per letter the reader named
        axes = {**((r2 or {}).get("panel_axes") or {}), **(r1.get("panel_axes") or {})}
        mine = lambda u, L: u.startswith(f"{L} ") if L else not any(u.startswith(f"{m} ") for m in letters if m)
        at = fig["panels"].index(panel)
        split = [{"panel": L, "region": places.get(L, panel["region"]), "refused_before": panel.get("refused"),
                  "read": reading_of(dict(job, region=places.get(L, job["region"])), [p for p in points if p["panel"] == L], axes.get(L, {}),
                                     [u for u in problems if mine(u, L)], reads)} for L in letters]
        names = lambda read: {re.sub(r"\W", "", str(x)).lower() for s in (read or {}).get("series") or ()
                              for x in (s["legend"] if isinstance(s.get("legend"), list) else [s.get("legend") or ""])} - {""}
        traced = {p["panel"]: names(p.get("read")) for p in fig["panels"] if p is not panel and p["panel"]}
        for p in split:                                  # a panel also traced from the drawing: the tracing is exact, but it can
            n = traced.get(p["panel"])                   # lack a series, or its name; then the reading stands beside it
            if n is not None and (names(p["read"]) - n or len(p["read"]["series"]) > len(n)):
                p["panel"] = next(f"{p['panel']}{k}" for k in range(2, 99) if f"{p['panel']}{k}" not in letters)
        fig["panels"][at:at + 1] = [p for p in split if p["panel"] not in traced]
    return readings


def shown(png: Path, most: int = 900) -> bytes:
    """The image, shrunk until its longer side is at most ``most`` pixels."""
    fitz = sourcetext._fitz()
    pm = fitz.Pixmap(str(png))
    while max(pm.width, pm.height) > 2 * most:
        pm.shrink(1)
    return pm.tobytes("png")


def part_content(prompt: str, whole: Path, piece: Path, openai: bool) -> list[dict]:
    """A panel cut out, with the whole figure beside it for what the panels share."""
    a, b = _content(prompt + PART, whole, openai), _content("", piece, openai)
    pic = "image_url" if openai else "image"
    first = next(c for c in a if c["type"] == pic)
    data = base64.b64encode(shown(whole)).decode()
    if openai:
        first["image_url"]["url"] = f"data:image/png;base64,{data}"
    else:
        first["source"]["data"] = data
    return [first, next(c for c in b if c["type"] == pic), next(c for c in a if c["type"] == "text")]


def _content(prompt: str, png: Path, openai: bool) -> list[dict]:
    data = base64.b64encode(png.read_bytes()).decode()
    if openai:
        return [{"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{data}"}}]
    return [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}},
            {"type": "text", "text": prompt}]


def read(folder: Path, model, reads: int = 2, openai: bool = False, workers: int = 4, apart: bool = True) -> list[str]:
    """Each job read ``reads`` times by ``model`` (messages -> text, with the panel image), each reading on its own
    (the second never sees the first); an image of several panels one panel at a time, each enlarged beside the whole
    figure (``apart`` False: ``model`` sees to the parts itself); a reading already written is kept. Returns the readings written."""
    d = Path(folder) / "work" / "figures" / "raster"
    listed = json.loads((d / "jobs.json").read_text()) if (d / "jobs.json").is_file() else []
    todo = [(j, k) for j in listed for k in range(1, reads + 1) if not (d / f"{j['job']}.r{k}.txt").is_file()]

    def ask(content: list[dict]) -> str:
        return unfenced(model([{"role": "user", "content": content}]))

    def one(item):
        j, k = item
        prompt, png = (d / f"{j['job']}.md").read_text(encoding="utf-8"), Path(j["png"])
        pieces = [Path(p) for p in j.get("pieces") or []]
        if apart and len(pieces) > 1:
            texts = lettered([ask(part_content(prompt, png, p, openai)) for p in pieces])
            text = _joined(png, pieces, j.get("places") or [None] * len(pieces), texts, reads == 1) if k == 1 else "\n".join(texts)
        else:
            text = ask(_content(prompt, png, openai))
        (d / f"{j['job']}.r{k}.txt").write_text(text, encoding="utf-8")
        return f"{j['job']}.r{k}"
    with ThreadPoolExecutor(max(1, workers)) as pool:
        return list(pool.map(one, todo))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m scale.rasterfigure", description=__doc__.split("\n\n")[0])
    ap.add_argument("action", choices=["jobs", "read"])
    ap.add_argument("folder", type=Path)
    ap.add_argument("--model", help="a vision-capable model: a Claude model id, or the endpoint's with --base-url")
    ap.add_argument("--base-url")
    ap.add_argument("--key-env")
    ap.add_argument("--reads", type=int, default=2)
    a = ap.parse_args(argv)
    listed = jobs(a.folder, figurerows.read_figures(a.folder))
    if a.action == "jobs":
        print(json.dumps([{k: j[k] for k in ("job", "png", "why")} for j in listed], indent=1))
        return 0
    if not a.model:
        ap.error("read needs --model")
    if a.base_url:
        from .curate_lines import chat_client
        model = chat_client(a.base_url, a.model, os.environ.get(a.key_env) if a.key_env else None)
    else:
        from .ask import messages_client
        model = messages_client(a.model)
    print("\n".join(read(a.folder, model, a.reads, openai=bool(a.base_url))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
