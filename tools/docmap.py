"""The document map of one source: every figure and table its PDFs hold, found before an agent reads them.

    scale source map DIR [--si FILE ...]

Nothing else tells a curating agent, before it reads, which figures and tables a source has; an agent that reads the
page texts alone misses what is only drawn, and a figure it never opened is never digitized. The map is built from
the PDFs of a curation folder (``scale source start``), deterministically (PyMuPDF; no model):

- the article's PDF (``pdfs/<slug>.pdf``, the copy the page texts were read from: its sha256 is checked against
  ``source.json``), its pages labelled ``1``, ``2`` ... as the page texts head them;
- every supporting-information PDF the page texts hold (``work/si.json``, written when the SI was appended), found by
  its recorded sha256, never by its file name: at the path recorded with it, in ``pdfs/``, or among the files given
  with ``--si``; its pages labelled ``S<n>`` as the page texts head them (continuing from one SI file to the next).

For each page: every figure and table, found by its printed caption ("Figure 3.", "Fig. S2 |", "Supplementary Table
4", "Table 2 (continued)"), with the caption's first sentence and whether that sentence is verbatim in the page text.
A caption is a label opening a line, set in bold or smaller than the body text, or followed by a separator; when
several lines open with one number (a body sentence wrapping to "Fig. 2. The ..."), the set-apart one is the caption.

- a figure's region (``x0, y0, x1, y1``, fractions of the page, origin top left, as evidence regions are written) on
  the page it is drawn on (``page``), which is the caption's page (``caption_page``) unless a page break parts the two.
  It is found from the pictures on the page (:mod:`scale.pictures`: images and drawings, less running heads, rules and
  table grids), each given to the caption nearest it, with the labels beside it; whether the PDF sets its captions below or above its figures
  (``caption_at``: ``bottom`` or ``top``, read from where drawings are found beside the captions) decides the side
  looked at first; its ``kind``: ``vector`` (drawn as paths: values can be read from the drawing), ``raster`` (an embedded
  image: read by eye), ``mixed``, or ``unmapped`` (a caption with no drawing or image found beside it: its region is
  ``null``, and the page is read as a whole); on a scanned page (one image covering the page, with or without an OCR
  text layer) nothing is drawn apart from the page itself, so a figure above its caption is the space between the
  last body line above it, in the caption's column, and the caption (``kind`` ``raster``, ``scanned: true``);
- a table's segments: each grid found (PyMuPDF ``find_tables``) next to its caption and, when the table runs to the
  foot of its page, a grid opening the next page with no caption above it (or a repeated "Table 2 (continued)"
  caption), each with its region and its cells written to ``work/tables/<key>[-<n>].tsv``; a column whose header
  prints a power of ten is listed with the factor its cells need (``column_factors``: ``i0 (×10⁻⁵ mA cm⁻²)`` and
  ``k × 10³ (s⁻¹)`` both say the quantity is the printed cell × 10⁻⁵ or × 10⁻³). The map only says so: the cells
  stay as printed, and the curator records the quantity with the printed cell as reported. A caption whose grid is
  not found is listed with no segment (``mapped: false``); a grid no caption names is left out.

Figures and tables are keyed by their printed number (``fig3``, ``figS2``, ``tab1``, ``tabS4``; a number printed
without S in a supporting-information file reads as S); when two files print the same number (two SI files that both
start at Figure S1), the key adds the caption's page (``figS1@S9``). The map is written to ``work/doc_map.json``
with a short ``work/doc_map.md`` for the agent; both are local material, like the page texts. A layout the rules do
not read (a table without ruling, a caption printed in a form of its own) is listed as unmapped or not at all: the map says
where to look first, the curator still reads every page.

**Coverage.** :func:`coverage` reads a curated graph against the map: a figure or table is covered when a present
value's evidence names it in its locator ("p. 4, Table 2", "p. S3, Figure S5b": a plain number on an SI page reads as
S, and the page decides between two files that print the same number), when something that explains an absence
names it (a ``not_reported`` value's evidence or note, a record's ``gaps`` or ``unmodeled`` entries, a gap report in
``work/gaps/``), or when the curator's report (``work/curation.json``) lists it under ``no_values`` (a micrograph or
a scheme holds none). ``scale source check`` warns of every other one; the warnings never fail it, and a folder
without a map gets none.
"""

from __future__ import annotations

import collections
import re
from pathlib import Path

from . import layout, pictures
from .pictures import BODY_LINE, CAPTION
from .sourcetext import _SUPER_SUB
from .util import ScaleError, load_doc, match_text, sha256_file, write_canonical

FORMAT = "scale-docmap/1"
SEPARATOR = re.compile(r"^\s*([.:|—–]|\(\s*cont|$)", re.I)
CONTINUED = re.compile(r"^\s*[.:|]?\s*\(?\s*cont(?:inued|\.|'d)?\b", re.I)
PAGE_HEAD = re.compile(r"^\[page ([^\]]+)\]\s*$", re.M)
EDGE = 0.06            # the top and bottom bands of a page (running heads, folios): never part of a figure
SCANNED = 0.8          # images covering at least this fraction of a page make it a scanned page


def _fitz():
    try:
        import pymupdf
    except ImportError as exc:
        raise ScaleError(f"the document map needs PyMuPDF: pip install \"scale-catal[pdf]\" ({exc})") from None
    return pymupdf


def available() -> bool:
    """Whether PyMuPDF is installed (``scale source start`` maps the PDF only then)."""
    try:
        import pymupdf  # noqa: F401
    except ImportError:
        return False
    return True


# ---------------------------------------------------------------- boxes (x0, y0, x1, y1), in points
def _area(b):
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def _clip(b, c):
    return (max(b[0], c[0]), max(b[1], c[1]), min(b[2], c[2]), min(b[3], c[3]))


def _overlaps_x(a, b, pad=0.0):
    return a[0] < b[2] + pad and a[2] > b[0] - pad


def _frac(b, w, h):
    return [round(b[0] / w, 3), round(b[1] / h, 3), round(b[2] / w, 3), round(b[3] / h, 3)]


# ---------------------------------------------------------------- text
def _lines(page) -> list[dict]:
    """The page's text lines with their box, font size, boldness and the rest of their block (a caption's text)."""
    out = []
    for b in page.get_text("dict")["blocks"]:
        if b.get("type", 0) != 0:
            continue
        lines = [ln for ln in b.get("lines", []) if ln["spans"]]
        texts = ["".join(s["text"] for s in ln["spans"]).strip() for ln in lines]
        for i, ln in enumerate(lines):
            if texts[i]:
                out.append({"text": texts[i], "box": tuple(ln["bbox"]), "size": max(s["size"] for s in ln["spans"]),
                            "bold": any(s["flags"] & 16 for s in ln["spans"]) or _label_font(ln["spans"]),
                            "block": " ".join(t for t in texts[i:] if t)})
    return sorted(out, key=lambda ln: (round(ln["box"][1], 1), ln["box"][0]))


def _label_font(spans: list[dict]) -> bool:
    """Whether a line opens with a caption's label in a font that its text does not go on in: many journals' PDFs set the
    bold label in a font of its own that no flag calls bold ("Fig. 1" then "Decomposition of ...", without a full stop)."""
    text, k = "", 0
    while k < len(spans) and not re.fullmatch(LABEL, text.strip()):
        text += spans[k]["text"]
        k += 1
        if len(text) > 40:
            return False
    while k < len(spans) and not re.search(r"\w", spans[k]["text"]):
        k += 1
    if k >= len(spans) or not re.fullmatch(LABEL, text.strip()):
        return False
    label = {s["font"] for s in spans[:k] if re.search(r"\w", s["text"])}
    return len(label) == 1 and spans[k]["font"] not in label


LABEL = r"(?:Supplementary\s+)?(?:Fig(?:ure)?\.?|FIG(?:URE)?\.?|Table|TABLE|Scheme)\s*S?\d+[.:|]?"


def _body_size(doc) -> float:
    c: collections.Counter = collections.Counter()
    for page in doc:
        for ln in _lines(page):
            c[round(ln["size"], 1)] += len(ln["text"])
    return c.most_common(1)[0][0] if c else 10.0


def _first_sentence(text: str, n: int = 220) -> str:
    """The caption's label and title sentence ("Figure 3. Conversion versus temperature.")."""
    m = re.match(r"^((?:Supplementary\s+|Supp\.\s+)?(?:Fig(?:ure)?\.?|FIG(?:URE)?\.?|Table|TABLE)\s*S?(?:\d+|[IVXL]+)"
                 r"\s*[|.:—–]?\s*)(.*)$", text)
    label, rest = (m.group(1), m.group(2)) if m else ("", text)
    m2 = re.match(r"(.+?[^A-Z]\.)(\s|$)", rest[:n * 2])
    return " ".join((label + (m2.group(1) if m2 else rest)).split())[:n]


ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50}


def _number(n: str) -> int:
    """A printed figure or table number: 3, or a Roman numeral (III, XIV) as older papers number their tables."""
    if n.isdigit():
        return int(n)
    v = [ROMAN[c] for c in n.upper()]
    return sum(-a if i + 1 < len(v) and a < v[i + 1] else a for i, a in enumerate(v))


def _captions(lines, body, si: bool) -> list[dict]:
    """Caption candidates: a label at the start of a line, set apart (bold or smaller than the body text: ``styled``)
    or followed by a separator ("Figure 3.", "Table 2:", "Fig. 4 |", a label alone on its line): "Figure 3 shows" in
    the body is not one. A body sentence that wraps to open a line with "Fig. 2." still is: :func:`_chosen` prefers
    the styled candidate of each number."""
    out = []
    for ln in lines:
        m = CAPTION.match(ln["text"])
        if not m:
            continue
        styled = ln["bold"] or ln["size"] < body - 0.4
        if not (styled or SEPARATOR.match(m["rest"])):
            continue
        kind = "tab" if m["kind"].lower().startswith("tab") else "fig"
        supp = bool(m["supp"] or m["s"] or si)
        label = ln["text"][:m.start("rest")].strip()
        out.append({"kind": kind, "id": f"{kind}{'S' if supp else ''}{_number(m['n'])}", "label": label, "box": ln["box"],
                    "continued": bool(CONTINUED.match(m["rest"])), "styled": bool(styled), "text": ln["block"]})
    return out


def _chosen(candidates: list[list[dict]]) -> list[list[dict]]:
    """Each page's captions, one per number: of the candidates printing one number, the first styled one (else the
    first), and for a table also the later ones marked continued. A body line that opens with "Fig. 2." is dropped
    when the real, styled caption exists. A page of contents lists the captions before they come: its candidates give way
    to those printed again on a later page."""
    pages: dict[str, set[int]] = {}
    for pi, caps in enumerate(candidates):
        for c in caps:
            pages.setdefault(c["id"], set()).add(pi)
    candidates = [list(caps) for caps in candidates]
    for pi, caps in enumerate(candidates):
        again = [c for c in caps if max(pages[c["id"]]) > pi]
        if len(caps) >= 5 and len(again) >= 0.7 * len(caps):
            candidates[pi] = [c for c in caps if max(pages[c["id"]]) == pi]
    first: dict[str, tuple[int, int]] = {}
    for pi, caps in enumerate(candidates):
        for k, c in enumerate(caps):
            cur = first.get(c["id"])
            if c["continued"] and cur is not None:
                continue
            if cur is None or (c["styled"] and not candidates[cur[0]][cur[1]]["styled"]):
                first[c["id"]] = (pi, k)
    keep = set(first.values())
    return [[c for k, c in enumerate(caps) if (pi, k) in keep or (c["kind"] == "tab" and c["continued"])]
            for pi, caps in enumerate(candidates)]


def _page_texts(folder: Path, slug: str) -> dict[str, str]:
    f = folder / layout.SOURCE_TEXTS / f"{slug}.txt"
    if not f.is_file():
        return {}
    parts = PAGE_HEAD.split(f.read_text(encoding="utf-8", errors="ignore"))
    return {parts[i].strip(): match_text(parts[i + 1]) for i in range(1, len(parts) - 1, 2)}


def caption_text(folder: Path, fig: dict, most: int = 1800) -> str:
    """The whole caption of a figure, from its page's text: the map keeps the title sentence only, and which panel shows what
    comes after it. Up to the next caption, the end of the page or ``most`` characters, so words of the page can follow; for
    a model to read, never to store. The title where the page's text does not have it."""
    title = fig.get("caption") or ""
    if not title.split():
        return title

    def begin(caption: str) -> str:
        return r"\s+".join(map(re.escape, caption.split()[:7])) + r"(?!\w)"
    m = load(folder) or {}
    others = [begin(x["caption"]) for x in (m.get("figures") or []) + (m.get("tables") or []) if x.get("caption") and x["caption"] != title]
    label_ = r"(?:(?:Supplementary|Supp\.|Extended\s+Data)\s+)?(?:Fig(?:ure)?|FIG(?:URE)?|Table|TABLE|Scheme|SCHEME)\.?\s*S?(?:\d+|[IVXL]+)"
    stops = re.compile("|".join([rf"(?<!\bin)(?<!\bsee)(?<!\bof)(?<!\bfrom)(?<!\band)(?<!\bwith)(?<!\bas)(?<!\bto)(?<!\bby)(?<!\bthan)(?<![(,])\n\s*{label_}(?:\s*[|.:\n]|\s+[A-Z])", *(rf"\n\s*{x}" for x in others)]))
    for f in sorted((Path(folder) / layout.SOURCE_TEXTS).glob("*.txt")):
        parts = PAGE_HEAD.split(f.read_text(encoding="utf-8", errors="ignore"))
        for label, text in zip(parts[1::2], parts[2::2]):
            if label.strip() != str(fig.get("caption_page") or fig.get("page")):
                continue
            m = re.search(rf"(?m)^[ \t]*{begin(title)}", text) or (re.search(begin(title), text) if len(title.split()) > 3 else None)
            if m:
                rest = text[m.end():m.end() + most]
                stop = stops.search(rest)
                got = m.group() + (rest[:stop.start()] if stop else rest)
                got = re.sub(r"(\S+)-\n(?=[a-z])", lambda w: w[1] + ("-" if re.search(r"[A-Z\d]|^(?:as|non|pre|post|co|self|well|high|low)$", w[1]) else ""), got)
                return " ".join(got.split())
    return title


def _quotable(text: str, page_text: str | None) -> bool | None:
    return None if page_text is None else bool(text) and match_text(text) in page_text


# ---------------------------------------------------------------- figures
def _scanned(page) -> bool:
    """Whether the page is a scan: its images cover most of it (a photographed page, perhaps under an OCR text layer)."""
    w, h = page.rect.width, page.rect.height
    covered = sum(_area(_clip(tuple(i["bbox"]), (0, 0, w, h))) for i in page.get_image_info())
    return covered >= SCANNED * w * h


def _scanned_figure(page, caps: list[dict], k: int, lines) -> dict | None:
    """A figure above its caption on a scanned page: the space between the last body line or caption above the
    caption, in the caption's column (the full width when the caption runs across the middle of the page), and the
    caption; None when that space is too small to hold a figure. The page image is one picture, so no drawing bounds
    the figure: the region is read from where the text stops, and is a place to look, not an exact frame."""
    w, h = page.rect.width, page.rect.height
    cap_box = caps[k]["box"]
    if cap_box[0] < w / 2 < cap_box[2]:           # a caption across the middle: a figure set across the columns
        x0, x1 = 0.0, w

        def in_column(b):
            return _overlaps_x(b, cap_box)
    else:
        x0, x1 = (0.0, w / 2) if cap_box[2] <= w / 2 else (w / 2, w)

        def in_column(b):                           # a line of the other column may run past the middle
            return x0 <= (b[0] + b[2]) / 2 <= x1
    top = max([c["box"][3] for c in caps if c["box"][3] <= cap_box[1] and c is not caps[k] and in_column(c["box"])],
              default=0.0)
    start = max(top, EDGE * h)
    for ln in lines:
        b = ln["box"]
        if len(ln["text"]) >= BODY_LINE and b[3] <= cap_box[1] - 2 and b[3] > start and in_column(b):
            start = b[3]
    if cap_box[1] - start < 0.08 * h:
        return None
    return {"kind": "raster", "region": _frac((x0, start, x1, cap_box[1]), w, h), "drawing_items": 0, "images": 1,
            "image_fraction": 1.0, "scanned": True,
            "note": "a scanned page: the region is the space between the text above and the caption"}


# ---------------------------------------------------------------- tables
_SUPERSCRIPT = re.compile(r"[⁻⁺]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+")
# 10 with its exponent: 10^-5, 10^(−5), 10−5 (a superscript is read as ^ first). After a times sign, 10-15 and
# ×103 (a superscript lost in extraction) read as powers too; without one, a hyphen or en dash takes one digit only
# ("10-20 nm" is a range) and "(103 h)" is the number 103
_MARKED = r"10\s*\^?\s*\(?\s*([-−–+]?)\s*(\d{1,2})(?!\d)"
_BARE = r"10\s*(?:\^\s*\(?\s*([-−–+]?)\s*(\d{1,2})|(−)\s*(\d{1,2})|([-–])\s*(\d))(?![\d.])"
_UNIT_POWER = re.compile(r"[(\[/]\s*(?:[×xX*·]\s*" + _MARKED + "|" + _BARE + ")")   # (×10⁻⁵ mA cm⁻²), [10^-3 A]
_QUANTITY_POWER = re.compile(r"[×xX*·]\s*" + _MARKED)                                  # k × 10³, σ2×10^3


def _exponent(m: re.Match) -> int:
    g = m.groups()
    sign, digits = next((g[i], g[i + 1]) for i in range(0, len(g), 2) if g[i + 1])
    return int(digits) * (-1 if sign and sign != "+" else 1)


def column_factor(header: str) -> float | None:
    """The factor a table column's cells need when its header prints a power of ten, else None. With the unit, inside
    its parentheses or after a slash ("i0 (×10⁻⁵ mA cm⁻²)", "j / 10⁻³ A cm⁻²"), the unit is scaled: the quantity is
    the cell × 10^k. Beside the quantity ("k × 10³ (s⁻¹)"), the cell is the quantity × 10^k: the quantity is the cell
    × 10^-k."""
    h = _SUPERSCRIPT.sub(lambda m: "^" + m.group(0).translate(_SUPER_SUB), " ".join((header or "").split()))
    unit = _UNIT_POWER.search(h)
    if unit:
        return 10.0 ** _exponent(unit) if _exponent(unit) else None
    quantity = _QUANTITY_POWER.search(re.sub(r"[(\[][^)\]]*[)\]]", " ", h))
    if quantity:
        return 10.0 ** -_exponent(quantity) if _exponent(quantity) else None
    return None


_POWER_UNREAD = re.compile(r"[×xX*]\s*10(?!\s*\d)|[×xX*]\s*10\s*[-−–~⁻]\s*(?!\d)")


def unread_power(text: str) -> bool:
    """Whether ``text`` prints "× 10" with an exponent the text layer lost ("[X 10·]", "Kp[X 10-·]", as OCR reads a
    raised exponent): the factor is printed but cannot be read here, only on the page image."""
    t = " ".join((text or "").split())
    return column_factor(t) is None and bool(_POWER_UNREAD.search(t))


def _factors(rows: list[list[str]]) -> dict:
    """The powers of ten a table's headers print: a column header's (``column_factors``), a row's first cell's
    (``row_factors``: "Kp [× 10⁻⁵]" heading a row of values), and those whose exponent cannot be read
    (``powers_unread``)."""
    out: dict = {}
    cols = [{"column": j, "header": c, "factor": f} for j, c in enumerate(rows[0]) if (f := column_factor(c))]
    rws = [{"row": i, "header": r[0], "factor": f} for i, r in enumerate(rows[1:], 1) if r and (f := column_factor(r[0]))]
    unread = [{"column": j, "header": c} for j, c in enumerate(rows[0]) if unread_power(c)]
    unread += [{"row": i, "header": r[0]} for i, r in enumerate(rows[1:], 1) if r and unread_power(r[0])]
    if cols:
        out["column_factors"] = cols
    if rws:
        out["row_factors"] = rws
    if unread:
        out["powers_unread"] = unread
    return out


def _grid(table) -> list[list[str]]:
    """A found table's cells, whitespace collapsed, with the columns empty in every row dropped."""
    rows = [[" ".join(str(c or "").split()) for c in r] for r in table.extract()]
    width = max((len(r) for r in rows), default=0)
    rows = [r + [""] * (width - len(r)) for r in rows]
    used = [j for j in range(width) if any(r[j] for r in rows)]
    return [[r[j] for j in used] for r in rows if any(r[j] for j in used)]


def _segment(page, label: str, bbox, rows, page_text, pdf_page: int) -> dict:
    w, h = page.rect.width, page.rect.height
    quotable = None if page_text is None else sum(1 for r in rows if _quotable(" ".join(c for c in r if c), page_text))
    seg = {"page": label, "pdf_page": pdf_page, "region": _frac(tuple(bbox), w, h), "header": rows[0],
           "rows": len(rows), "columns": len(rows[0]), "quotable_rows": quotable, "cells": rows}
    seg.update(_factors(rows))
    return seg


# ---------------------------------------------------------------- a table on a scanned page, from its OCR text layer
MARKER = re.compile(r"^\(\s*[\dlIi]{1,2}\s*\)$")                 # a column number printed under its header: (1), (l)
NUMERIC = re.compile(r"^[(\[]?[-−+~<>±]?\d[\d.,·\s]*%?[)\]]?$")


def _ocr_rows(words: list, tol: float) -> list[list]:
    """The words of a region in lines: by the centre of each word, a line ending where the next word is ``tol`` below."""
    rows: list[list] = []
    for wd in sorted(words, key=lambda wd: (wd[1] + wd[3]) / 2):
        y = (wd[1] + wd[3]) / 2
        if rows and y - rows[-1][-1][0] <= tol:
            rows[-1].append((y, wd))
        else:
            rows.append([(y, wd)])
    return [sorted((wd for _, wd in r), key=lambda wd: wd[0]) for r in rows]


def _ocr_columns(rows: list[list]) -> list[float] | None:
    """Column centres: from a line of printed column numbers ((1), (2) ...), else from the numbers of the lines below
    the header (centres closer than a few points are one column), with a label column left of them."""
    for r in rows:
        marks = [wd for wd in r if MARKER.match(wd[4])]
        if len(marks) >= 3:
            return [(wd[0] + wd[2]) / 2 for wd in marks]
    xs = sorted((wd[0] + wd[2]) / 2 for r in rows for wd in r if NUMERIC.match(wd[4]))
    if len(xs) < 4:
        return None
    groups = [[xs[0]]]
    for x in xs[1:]:
        (groups[-1].append(x) if x - groups[-1][-1] < 9 else groups.append([x]))
    centres = [sum(g) / len(g) for g in groups if len(g) >= 2]
    left = min(wd[0] for r in rows for wd in r)
    if centres and left < centres[0] - 20:
        centres.insert(0, left + 10)
    return centres if len(centres) >= 2 else None


def ocr_table(page, cap: dict, caps: list[dict], body: float) -> tuple[tuple, list[list[str]]] | None:
    """A table under its caption on a scanned page, rebuilt from the page's OCR text layer: the lines below the caption,
    in its column, set smaller than the body text, down to the next caption or the first line of body text; its words
    in lines, its columns from the column numbers printed under the header or from where its numbers stand; the lines
    above the first line of values joined per column as the header, and a line with no value joined to the next as
    its label. Returns the region and the grid, or None."""
    w, h = page.rect.width, page.rect.height
    mid = w / 2
    x0, y0, x1, y1 = cap["box"]
    every = _lines(page)
    prose = [ln for ln in every if ln["size"] >= body - 0.9 and len(ln["text"]) >= 15]
    two = (sum(1 for ln in prose if ln["box"][2] < mid + 10) >= 5
           and sum(1 for ln in prose if ln["box"][0] > mid - 10) >= 5)       # body text set in two columns
    lo, hi = (0.0, w) if not two else ((mid - 15, w) if (x0 + x1) / 2 > mid else (0.0, mid + 15))
    nxt = min([c["box"][1] for c in caps if c["box"][1] > y1 + 1 and lo <= c["box"][0] <= hi], default=h)
    lines = [ln for ln in every if ln["box"][1] >= y1 - 1 and ln["box"][3] <= nxt + 1
             and lo <= (ln["box"][0] + ln["box"][2]) / 2 <= hi]
    title = " ".join(cap["text"].split())

    def caption_line(ln):                                       # the caption's own second line
        return ln["box"][1] > y1 + 1 and ln["box"][1] < y1 + 14 and len(ln["text"]) >= 12 and ln["text"] in title
    bottom, last = y1, y1
    for ln in lines:
        if caption_line(ln):
            last = bottom = max(bottom, ln["box"][3])
            continue
        if ln["box"][1] - last > 3 * body:
            break
        if ln["size"] >= body - 0.9 and len(ln["text"]) >= 15:   # body text again
            break
        bottom, last = max(bottom, ln["box"][3]), ln["box"][3]
    if bottom - y1 < 2 * body:
        return None
    top = y1 + 0.5
    for ln in lines:                                            # below the caption's own lines
        if caption_line(ln):
            top = max(top, ln["box"][3] + 0.5)
    words = [wd for wd in page.get_text("words") if top <= (wd[1] + wd[3]) / 2 <= bottom
             and lo <= (wd[0] + wd[2]) / 2 <= hi]
    if not words:
        return None
    heights = sorted(wd[3] - wd[1] for wd in words)
    rows = _ocr_rows(words, 0.45 * heights[len(heights) // 2])
    centres = _ocr_columns(rows)
    if not centres:
        return None
    grid: list[list[str]] = []
    for r in rows:
        cells = [[] for _ in centres]
        for wd in r:
            c = (wd[0] + wd[2]) / 2
            cells[min(range(len(centres)), key=lambda j: abs(centres[j] - c))].append(wd[4])
        grid.append([" ".join(c) for c in cells])
    def values(row):
        return sum(1 for c in row[1:] if c and NUMERIC.match(c) and not MARKER.match(c))
    marks = next((i for i, r in enumerate(grid) if sum(1 for c in r if MARKER.match(c)) >= 3), None)
    if marks is not None:                       # the header ends with its column numbers (and a line of units)
        first = next((i for i in range(marks + 1, len(grid)) if values(grid[i]) >= 1), None)
    else:
        first = next((i for i, r in enumerate(grid) if values(r) >= max(2, (len(centres) - 1) // 2)), None)
    if first is None:
        return None
    header = [" ".join(r[j] for r in grid[:first] if r[j]) for j in range(len(centres))]
    body_rows: list[list[str]] = []
    label = ""
    for r in grid[first:]:
        if not any(r[1:]):                                       # a label line with no values: the next row's label
            label = f"{label} {r[0]}".strip()
            continue
        if label:
            r = [f"{label} {r[0]}".strip(), *r[1:]]
            label = ""
        body_rows.append(r)
    if label:
        body_rows.append([label, *[""] * (len(centres) - 1)])
    out = [header, *body_rows]
    used = [j for j in range(len(centres)) if any(r[j] for r in out)]
    out = [[r[j] for j in used] for r in out]
    xs = [wd[0] for wd in words] + [wd[2] for wd in words]
    return (min(xs), top, max(xs), bottom), out


# ---------------------------------------------------------------- one PDF
CONTINUES = 0.7         # a table segment ending below this fraction of the page may continue on the next page,
OPENS = 0.3             # in a grid that starts above this fraction of it


def _map_pdf(path: Path, labels: list[str], texts: dict, si: bool, index: int) -> tuple[list, list]:
    fz = _fitz()
    figures: list[dict] = []
    tables: list[dict] = []
    by_table: dict[str, dict] = {}
    with fz.open(str(path)) as doc:
        body = _body_size(doc)
        pages = [(page, _lines(page)) for page in doc]
        captions = _chosen([_captions(lines, body, si) for _, lines in pages])
        table_boxes: list[list] = [[] for _ in pages]
        open_table = None             # the table whose last segment ran to the foot of the previous page
        for pi, (page, lines) in enumerate(pages):
            label, caps, h = labels[pi], captions[pi], page.rect.height
            page_text = texts.get(label)
            continuing, open_table = open_table, None
            scanned = _scanned(page)            # a scan: grids found in its OCR layer are not its ruling (below)
            if not scanned and (any(c["kind"] == "tab" for c in caps) or continuing is not None):
                used: set[int] = set()
                found = sorted(page.find_tables().tables, key=lambda t: t.bbox[1])
                for t in found:
                    rows = _grid(t)
                    if len(rows) < 2 or len(rows[0]) < 2:
                        continue
                    tb = tuple(t.bbox)
                    above = [k for k, c in enumerate(caps) if c["kind"] == "tab" and k not in used
                             and c["box"][3] <= tb[1] + 5]
                    below = [k for k, c in enumerate(caps) if c["kind"] == "tab" and k not in used
                             and tb[3] - 5 <= c["box"][1] <= tb[3] + 0.1 * h]
                    k = above[-1] if above else (below[0] if below else None)
                    if k is not None:
                        used.add(k)
                        c = caps[k]
                        item = by_table.get(c["id"])
                        if item is None:
                            item = by_table[c["id"]] = _table_item(c, label, page_text, index)
                            tables.append(item)
                    elif continuing is not None and tb[1] < OPENS * h and not any(
                            x["box"][3] <= tb[1] + 5 for x in caps):
                        item = continuing           # a grid opening the page after a table that ran to its foot
                    else:
                        continue                    # a grid no caption names (a ruled figure, a layout box)
                    table_boxes[pi].append(tb)
                    item["segments"].append(_segment(page, label, tb, rows, page_text, pi + 1))
                    open_table = item if tb[3] > CONTINUES * h else None
            for c in caps:                          # a table caption whose grid was not found
                if c["kind"] == "tab" and c["id"] not in by_table:
                    by_table[c["id"]] = _table_item(c, label, page_text, index)
                    tables.append(by_table[c["id"]])
                    got = ocr_table(page, c, caps, body) if scanned else None
                    if got is not None:             # a scanned page: the table from its OCR text layer
                        box, rows = got
                        table_boxes[pi].append(box)
                        seg = _segment(page, label, box, rows, page_text, pi + 1)
                        seg.update(ocr=True, note="rebuilt from the OCR text layer of a scanned page: check each "
                                                  "number against the page image")
                        by_table[c["id"]]["segments"].append(seg)
        found, side = pictures.locate(fz, doc, [lines for _, lines in pages], body,
                                      [[c for c in caps if c["kind"] == "fig"] for caps in captions], table_boxes)
        drawn = {i: (pi, box) for pi, p in enumerate(found) for i, box in p["figures"].items()}
        for pi, k in [(pi, k) for pi, caps in enumerate(captions) for k, c in enumerate(caps) if c["kind"] == "fig"]:
            page, lines = pages[pi]
            c = captions[pi][k]
            entry = {"id": c["id"], "label": c["label"], "caption": _first_sentence(c["text"]),
                     "caption_page": labels[pi], "pdf": index, "caption_at": "top" if side == "above" else "bottom"}
            entry["caption_quotable"] = _quotable(entry["caption"], texts.get(labels[pi]))
            at, box = drawn.get(c["id"], (pi, None))
            on = pages[at][0]
            got = None
            if box is not None:
                got = {**pictures.kind_of(fz, on, box), "region": _frac(tuple(box), on.rect.width, on.rect.height)}
            elif side == "below" and _scanned(page):
                got = _scanned_figure(page, captions[pi], k, lines)
            entry.update(page=labels[at], pdf_page=at + 1)
            entry.update(got or {"kind": "unmapped", "region": None, "drawing_items": 0, "images": 0,
                                 "image_fraction": 0.0,
                                 "note": "no drawing or image found beside its caption: read the page"})
            figures.append(entry)
    return figures, tables


def _table_item(c: dict, label: str, page_text, index: int) -> dict:
    caption = _first_sentence(c["text"])
    return {"id": c["id"], "label": c["label"], "caption": caption, "caption_quotable": _quotable(caption, page_text),
            "caption_page": label, "pdf": index, "segments": []}


# ---------------------------------------------------------------- the folder
def _si_range(pages: str) -> tuple[int, int] | None:
    m = re.fullmatch(r"S(\d+)(?:-S(\d+))?", str(pages or "").strip())
    return (int(m[1]), int(m[2] or m[1])) if m else None


def pdfs_of(folder: Path, si: list | tuple = ()) -> tuple[list[dict], list[dict]]:
    """The folder's PDFs with their page labels, and the files that are not mapped with the reason: (pdfs, not_mapped)."""
    folder = Path(folder)
    info = load_doc(folder / "source.json")
    slug = info["slug"]
    pdfs, skipped = [], []
    article = folder / "pdfs" / f"{slug}.pdf"
    if article.is_file():
        digest = sha256_file(article)
        expected = (info.get("read") or {}).get("pdf_sha256")
        if expected and expected != digest:
            skipped.append({"file": article.name, "reason": "not the copy the page texts were read from (its sha256 "
                                                             "differs from source.json)"})
        else:
            # without the digest (page texts given as text) the pages are taken to follow the PDF's: said, not checked
            pdfs.append({"role": "article", "file": article.name, "sha256": digest, "path": article, "first": 1,
                         "prefix": "", "page_texts_from": "this_pdf" if expected else "not_checked"})
    record = load_doc(folder / layout.SOURCE_SI) if (folder / layout.SOURCE_SI).is_file() else {}
    candidates = [Path(p) for p in si] + sorted(p for p in (folder / "pdfs").glob("*") if p.is_file() and p != article)
    digests: dict[Path, str] = {}

    def digest_of(p: Path) -> str | None:
        if p not in digests:
            digests[p] = sha256_file(p) if p.is_file() else None
        return digests[p]
    known = set()
    for e in record.get("files") or []:
        known.add(e.get("sha256"))
        name = e.get("file") or "?"
        span = _si_range(e.get("pages"))
        if e.get("left_out") or span is None:
            skipped.append({"file": name, "reason": f"not in the page texts ({e.get('left_out') or 'no pages'})"})
            continue
        if not name.lower().endswith(".pdf"):
            skipped.append({"file": name, "reason": "not a PDF: its pages are text only, with no figures to map"})
            continue
        path = next((p for p in ([Path(e["path"])] if e.get("path") else []) + candidates
                     if digest_of(p) == e.get("sha256")), None)
        if path is None:
            skipped.append({"file": name, "reason": f"no file with its sha256 ({str(e.get('sha256'))[:12]}...) at its "
                                                    "recorded path or in pdfs/: give it with --si"})
            continue
        pdfs.append({"role": "supporting_information", "file": name, "sha256": e["sha256"], "path": path,
                     "first": span[0], "last": span[1], "prefix": "S", "page_texts_from": "this_pdf"})
    for p in si:
        if digest_of(Path(p)) not in known:
            skipped.append({"file": Path(p).name, "reason": "not among the SI files the page texts hold "
                                                            f"({layout.SOURCE_SI}): append it to the page texts first"})
    return pdfs, skipped


def build(folder: Path, si: list | tuple = ()) -> dict:
    """The document map of a curation folder (see the module docstring), with each table segment's cells."""
    folder = Path(folder)
    if not (folder / "source.json").is_file():
        raise ScaleError(f"{folder}: not a curation folder (no source.json; start one with scale source start)")
    _fitz()
    slug = load_doc(folder / "source.json")["slug"]
    texts = _page_texts(folder, slug)
    pdfs, skipped = pdfs_of(folder, si)
    figures, tables, listed = [], [], []
    for i, p in enumerate(pdfs):
        with _fitz().open(str(p["path"])) as doc:
            n = doc.page_count
        if p["role"] == "supporting_information" and p["last"] - p["first"] + 1 != n:
            skipped.append({"file": p["file"], "reason": f"has {n} pages where the page texts hold "
                                                         f"S{p['first']}-S{p['last']}: not mapped"})
            continue
        labels = [f"{p['prefix']}{p['first'] + k}" for k in range(n)]
        f, t = _map_pdf(p["path"], labels, texts, p["prefix"] == "S", len(listed))
        figures += f
        tables += t
        listed.append({"role": p["role"], "file": p["file"], "sha256": p["sha256"], "pages": [labels[0], labels[-1]]
                       if labels else [], "page_texts_from": p["page_texts_from"]})
    for items in (figures, tables):
        count = collections.Counter(x["id"] for x in items)
        for x in items:
            first = x["caption_page"] or (x["segments"][0]["page"] if x.get("segments") else x.get("page"))
            x["key"] = x["id"] if count[x["id"]] == 1 else f"{x['id']}@{first}"
    for t in tables:
        t["mapped"] = bool(t["segments"])
        t["page"] = t["segments"][0]["page"] if t["segments"] else t["caption_page"]
        for k, s in enumerate(t["segments"]):
            s["tsv"] = f"{layout.SOURCE_TABLES}/{_file_key(t['key'])}{'' if k == 0 else f'-{k + 1}'}.tsv"
            s["continued"] = k > 0
    return {"format": FORMAT, "source": slug, "pdfs": listed, "not_mapped": skipped, "figures": figures,
            "tables": tables}


def _file_key(key: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", key)


def _tsv_cell(c: str) -> str:
    return " ".join(str(c).split())


def summary_markdown(m: dict) -> str:
    """The map, short, for the curator: what to read first and where it is."""
    out = [f"# Document map of {m['source']}", "",
           "Every figure and table found in the source's PDFs by its printed caption (`scale source map`). Read it "
           "before the page texts, and cite figures and tables by their printed label in each locator. A region is "
           "x0, y0, x1, y1 as page fractions (origin top left) on the PDF page given, for `scale pages region`. Kind: "
           "vector (drawn as paths), raster (an embedded image or a scanned page: read by eye), mixed, unmapped "
           "(caption found, region "
           "not: read the page). The map can miss a figure or table whose layout it does not read: read every page.",
           "", "## PDFs", ""]
    for p in m["pdfs"]:
        span = "-".join(dict.fromkeys(p["pages"]))
        out.append(f"- {'article' if p['role'] == 'article' else 'supporting information'}: pages {span} ({p['file']})"
                   + ("; the page texts were not read from this PDF: check that their pages follow it"
                      if p.get("page_texts_from") == "not_checked" else ""))
    for s in m["not_mapped"]:
        out.append(f"- not mapped: {s['file']}: {s['reason']}")
    out += ["", f"## Figures ({len(m['figures'])})", ""]
    for f in m["figures"]:
        where = f"p. {f['page']}" if f["page"] == f["caption_page"] else \
            f"drawn on p. {f['page']}, caption on p. {f['caption_page']}"
        region = f", region {f['region']} on PDF page {f['pdf_page']}" if f["region"] else ""
        out.append(f"- {f['key']} ({f['label']}), {where}, {f['kind']}{region}: {f['caption']}")
    out += ["", f"## Tables ({len(m['tables'])})", ""]
    for t in m["tables"]:
        head = f"- {t['key']} ({t['label'] or 'no caption found'}), p. {t['page']}"
        if not t["segments"]:
            out.append(f"{head}: no grid found, read the page: {t['caption'] or ''}")
            continue
        segs = "; ".join(f"p. {s['page']}: {s['tsv']} ({s['rows']} rows x {s['columns']} columns"
                         + (f", {s['quotable_rows']} rows verbatim in the page text" if s["quotable_rows"] is not None
                            else "") + ")" for s in t["segments"])
        out.append(f"{head}, {len(t['segments'])} segment{'s' if len(t['segments']) > 1 else ''}: {segs}"
                   + (f": {t['caption']}" if t["caption"] else ""))
        for c in dict((c["header"], c) for s in t["segments"] for c in s.get("column_factors", [])).values():
            out.append(f"  - column {c['header']!r} prints a power of ten: the quantity is the printed cell x "
                       f"{c['factor']:g}; record the printed cell as reported")
        for c in dict((c["header"], c) for s in t["segments"] for c in s.get("row_factors", [])).values():
            out.append(f"  - row {c['header']!r} prints a power of ten: the quantity is the printed cell x "
                       f"{c['factor']:g}; record the printed cell as reported")
        for c in dict((c["header"], c) for s in t["segments"] for c in s.get("powers_unread", [])).values():
            out.append(f"  - {'column' if 'column' in c else 'row'} {c['header']!r} prints a power of ten whose "
                       "exponent the text does not hold: read it on the page image")
        if any(s.get("ocr") for s in t["segments"]):
            out.append("  - rebuilt from the OCR text of a scanned page: check each number against the page image")
    return "\n".join(out) + "\n"


def write(folder: Path, si: list | tuple = ()) -> dict:
    """Build the map and write ``work/doc_map.json``, ``work/doc_map.md`` and the table segments as TSV; return a
    summary."""
    folder = Path(folder)
    m = build(folder, si)
    tdir = folder / layout.SOURCE_TABLES
    tdir.mkdir(parents=True, exist_ok=True)
    for old in tdir.glob("*.tsv"):                       # the previous map's segments
        old.unlink()
    for t in m["tables"]:
        for s in t["segments"]:
            cells = s.pop("cells")
            (folder / s["tsv"]).write_text("\n".join("\t".join(_tsv_cell(c) for c in r) for r in cells) + "\n",
                                           encoding="utf-8")
    write_canonical(folder / layout.SOURCE_MAP, m)
    (folder / layout.SOURCE_MAP_SUMMARY).write_text(summary_markdown(m), encoding="utf-8")
    kinds = collections.Counter(f["kind"] for f in m["figures"])
    return {"map": layout.SOURCE_MAP, "summary": layout.SOURCE_MAP_SUMMARY, "pdfs": len(m["pdfs"]),
            "figures": len(m["figures"]), "figure_kinds": dict(sorted(kinds.items())), "tables": len(m["tables"]),
            "table_segments": sum(len(t["segments"]) for t in m["tables"]), "not_mapped": m["not_mapped"]}


def load(folder: Path) -> dict | None:
    """The folder's document map, or None when it has none."""
    f = Path(folder) / layout.SOURCE_MAP
    return load_doc(f) if f.is_file() else None


# ---------------------------------------------------------------- coverage: what the curation cites of the map
# a figure or table number, or a panel letter, in a list after a label: it ends where the list does, so that "Fig. 2,
# 5 wt% Cu", "Table 1, 2nd row" and "Figure 3 and 4 h" name one figure or table each
_END = r"(?=\s*(?:$|[,;:)\]|]|and\b|&|–|—|-|to\b|\.(?!\d)))"
_ITEM = r"(?:S?\d+[a-z]?" + _END + r"|[a-z]" + _END + r")"
REF = re.compile(r"(?P<supp>\bSupplementary\s+|\bSupp\.?\s+|\bSI\s+|\bESI\s+)?\b(?P<kind>Fig(?:ure)?s?\.?|"
                 r"Tab(?:le)?s?\.?)\s*(?P<nums>S?\d+[a-z]?(?![a-z\d])(?:\s*(?:,|and|&|–|—|-|to)\s*" + _ITEM + r")*)",
                 re.I)
ROMAN_REF = re.compile(r"\b(?P<kind>(?i:Fig(?:ure)?s?\.?|Tab(?:le)?s?\.?))\s*(?P<nums>[IVXL]+\b(?:\s*(?:,|and|&)\s*"
                       r"[IVXL]+\b)*)(?![a-z])")
LOCATOR_PAGE = re.compile(r"(?P<si>\bSI\s+)?\bp(?:age|p)?\.?\s*(?P<page>S?\d+)\b", re.I)
NO_VALUES = "no_values"       # the curator's report (work/curation.json): figures and tables that hold no values


def refs(text: str) -> set[str]:
    """The figure and table ids a locator, a note or a gap names: "p. 4, Table 2" -> {"tab2"}, "Supplementary Figs.
    3-5" -> {"figS3", "figS4", "figS5"}; a plain number on a supporting-information page ("p. S5, Figure 3", "SI p. 3,
    Table 1") reads as S, as the map keys a figure printed without S in an SI file. A number after the list ("Fig. 2,
    5 wt% Cu") is not a figure."""
    text = str(text or "")
    page = _page_of(text)
    si_page = bool(page and page.startswith("S"))
    out: set[str] = set()
    for m in REF.finditer(text):
        kind = "tab" if m["kind"].lower().startswith("tab") else "fig"
        last, dash = None, False
        for tok in re.finditer(r"(S?)(\d+)|(–|—|-|\bto\b)|([a-z])", m["nums"], re.I):
            if tok[4]:                      # a panel letter: a dash after it ranges panels, not figures
                dash = False
                continue
            if tok[3]:
                dash = True
                continue
            supp = "S" if (tok[1] or m["supp"] or si_page) else ""
            n = int(tok[2])
            span = range(last + 1, n + 1) if dash and last is not None and 0 < n - last <= 50 else [n]
            out |= {f"{kind}{supp}{k}" for k in span}
            last, dash = n, False
    for m in ROMAN_REF.finditer(text):                  # "Table II", "Tables III and IV"
        kind = "tab" if m["kind"].lower().startswith("tab") else "fig"
        out |= {f"{kind}{'S' if si_page else ''}{_number(n)}" for n in re.findall(r"[IVXL]+", m["nums"])}
    return out


def _page_of(text: str) -> str | None:
    """The page a locator names ("p. 4" -> "4", "p. S3" and "SI p. 3" -> "S3"), or None."""
    m = LOCATOR_PAGE.search(str(text or ""))
    if not m:
        return None
    page = m["page"].upper()
    return f"S{page}" if m["si"] and not page.startswith("S") else page


def _in_pdf(page: str | None, pages: list) -> bool:
    """Whether a page label lies in a PDF's page span ([first, last] labels)."""
    if page is None or len(pages) != 2:
        return False
    num = lambda p: (p[:1] == "S", int(p.lstrip("S")))     # noqa: E731
    try:
        (s, n), (s0, a), (s1, b) = num(page), num(pages[0]), num(pages[1])
    except ValueError:
        return False
    return s == s0 == s1 and a <= n <= b


def _strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from _strings(v)
    elif isinstance(x, list):
        for v in x:
            yield from _strings(v)


def _citations(doc: dict) -> tuple[list[str], list[str], list[str]]:
    """The texts that cite figures and tables: (the locators of present values' evidence, what explains an absence:
    the evidence locators and notes of not_reported values, the records' gaps and unmodeled entries, every other
    evidence locator)."""
    values, absences, other = [], [], []
    for rec in doc.get("nodes", []) + doc.get("links", []):
        props = rec.get("props") or {}
        evd = {e.get("id"): e for e in props.get("evidence") or [] if isinstance(e, dict)}

        def walk(x):
            if isinstance(x, dict):
                status = x.get("status")
                if status in ("present", "not_reported"):
                    # a value without evidence_ids is tied to its record's evidence only when there is one item: a
                    # record citing several places does not say which one the value comes from
                    cited = [evd[i] for i in x.get("evidence_ids") or [] if i in evd] or (
                        list(evd.values()) if len(evd) == 1 else [])
                    locs = [str(e.get("locator") or "") for e in cited]
                    if status == "present":
                        values.extend(locs)
                    else:
                        absences.extend(locs + [str(x.get("note") or "")])
                for k, v in x.items():
                    if k != "evidence":
                        walk(v)
            elif isinstance(x, list):
                for v in x:
                    walk(v)
        walk({k: v for k, v in props.items() if k not in ("gaps", "unmodeled")})
        absences.extend(_strings(props.get("gaps")))
        absences.extend(_strings(props.get("unmodeled")))
        other.extend(str(e.get("locator") or "") for e in evd.values())
    return values, absences, other


def coverage(m: dict, doc: dict, gaps: list | tuple = (), no_values=None) -> dict:
    """Which figures and tables of the map ``m`` no present value cites and no gap explains: ``doc`` is the curated
    graph, ``gaps`` the gap reports written by hand (work/gaps/), ``no_values`` the curator's list of figures and
    tables that hold no values (a micrograph, a scheme), each a label ("Figure 2"), a key ("fig2") or a mapping of
    either to the reason. Advisory: a person decides; nothing is changed."""
    items = [("figure", x) for x in m.get("figures") or []] + [("table", x) for x in m.get("tables") or []]
    spans = [p.get("pages") or [] for p in m.get("pdfs") or []]
    values, absences, other = _citations(doc)
    absences += [s for g in gaps for s in _strings(g)]
    # {"Figure 2": "micrographs"}, ["Figure 2", ...] or [{"item": "Figure 2", "reason": "micrographs"}, ...]
    marked = [x.get("item") if isinstance(x, dict) else x for x in
              (list(no_values) if isinstance(no_values, dict) else no_values if isinstance(no_values, list) else [])]
    marked = [str(x) for x in marked if x]
    marked_keys = {s.strip() for s in marked}

    def hits(texts):
        out = collections.Counter()
        for t in texts:
            page = _page_of(t)
            for rid in refs(t):
                same = [x for _, x in items if x["id"] == rid]
                if len(same) > 1:                    # two files print the number: the locator's page decides
                    same = [x for x in same if _in_pdf(page, spans[x["pdf"]] if x["pdf"] < len(spans) else [])] or same
                out.update(x["key"] for x in same)
        return out
    by_value, by_gap, by_mark, cited = hits(values), hits(absences), hits(marked), hits(other)
    rows = {"values": 0, "gaps": 0, "no_values": 0}
    uncovered = []
    for kind, x in items:
        if by_value[x["key"]]:
            rows["values"] += 1
        elif by_gap[x["key"]]:
            rows["gaps"] += 1
        elif by_mark[x["key"]] or x["key"] in marked_keys or x["id"] in marked_keys:
            rows["no_values"] += 1
        else:
            uncovered.append({"key": x["key"], "label": x["label"], "kind": kind, "page": x["page"],
                              "drawn": x.get("kind") if kind == "figure" else ("grid" if x.get("segments") else
                                                                              "no grid found"),
                              "caption": x["caption"], "cited_otherwise": cited[x["key"]]})
    warnings = [f"{u['label'] or u['key']} (map {u['key']}, p. {u['page']}, {u['drawn']}): no value cites it and no gap "
                "explains it" + (f" (cited {u['cited_otherwise']} times as evidence of other statements)"
                                  if u["cited_otherwise"] else "")
                + f"; record its values, a gap for what cannot be read, or list it under {NO_VALUES} in "
                  f"{layout.SOURCE_REPORT} with the reason (a micrograph or a scheme holds none)" for u in uncovered]
    return {"items": len(items), "covered": rows, "uncovered": uncovered, "warnings": warnings}


def folder_coverage(folder: Path, doc: dict) -> dict | None:
    """:func:`coverage` of a curation folder's graph against its map, its gap reports and its curator's report; None
    when the folder has no map (then nothing is warned)."""
    folder = Path(folder)
    try:
        m = load(folder)
    except (ValueError, OSError):       # an unreadable map: as if there were none (scale source map makes it again)
        return None
    if m is None or not isinstance(m, dict):
        return None
    gdir = folder / layout.SOURCE_GAPS
    gaps = []
    for f in sorted(gdir.glob("*.json")) if gdir.is_dir() else []:
        try:
            gaps.append(load_doc(f))
        except (ValueError, OSError):
            continue
    report = folder / layout.SOURCE_REPORT
    try:
        marked = (load_doc(report) or {}).get(NO_VALUES) if report.is_file() else None
    except (ValueError, OSError):
        marked = None
    return coverage(m, doc, gaps, marked)
