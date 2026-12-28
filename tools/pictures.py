"""The pictures on the pages of a PDF, and the captions they belong to (PyMuPDF; no model).

A figure is found from what is drawn, not from the space above its caption: a running head's rule or a journal's badge
lies in that space too, and a figure can stand beside its caption, below it or on the page before. So the images and the
clusters of drawings are found first, less page furniture, rules, table grids and boxes around text; many small pieces
close together (icons, a scheme's structures) are one picture. Each picture then goes to the caption nearest it with no
running text and no other caption in between, on the side the PDF's captions are set, else beside it, else on the other
side, else across a page break. Last, a picture takes in the labels beside it and moves its edge out where something
drawn runs across it. :mod:`scale.docmap` reads its figures here.
"""

from __future__ import annotations

import collections
import re

CAPTION = re.compile(r"^(?P<supp>(?:Supplementary|SUPPLEMENTARY|Supp\.)\s+)?(?P<kind>Fig(?:ure)?\.?|FIG(?:URE)?\.?|"
                     r"Table|TABLE)\s*(?P<s>S?)(?P<n>\d+|[IVXL]+(?=\s*(?:[.:|—–]|$)))\b(?P<rest>.*)$")
BODY_LINE = 40           # characters: a line at least this long in the body font is body text, which separates
LEAST = 0.004            # share of the page a picture covers; smaller ones are icons and symbols
THIN = 0.022             # share of the page's height or width under which a drawing is a rule or a band
TOP, FOOT = 0.075, 0.95  # what lies wholly above or below is the page's furniture
SCAN = 0.8              # images over this share of a page, with its text on them, are the page itself scanned
LOGO = 0.03              # the most a journal's logo covers: larger pictures in one place on several pages are figures
PIECES = 0.045           # small pieces this close (share of the page's height) make up one picture, when there are three or more
NEAR = 0.012             # pictures this close (share of the page) are parts of one


def area(r) -> float:
    return max(0.0, r.x1 - r.x0) * max(0.0, r.y1 - r.y0)


def share(a, b) -> float:
    """The share of ``a`` that lies in ``b``."""
    return area(a & b) / max(area(a), 1e-9) if a.intersects(b) else 0.0


def _prose(lines: list[dict], box, body: float) -> int:
    """The lines of running text inside a box."""
    return sum(len(x["text"]) >= BODY_LINE and x["size"] >= body - 1.6 and box.contains(centre(x["box"])) for x in lines)


def centre(b):
    return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)


def _band(b, w, h) -> bool:
    """A rule, a header's band, the side of a page's frame."""
    return b.height < THIN * h or b.width < THIN * w or (min(b.width, b.height) < 0.08 * max(b.width, b.height)
                                                         and max(b.width / w, b.height / h) > 0.3)


def pictures(fitz, page, lines: list[dict], body: float, tables: list, repeated: set) -> tuple[list, list]:
    """What is drawn on a page, as (boxes, [(box, why it is left out)])."""
    w, h = page.rect.width, page.rect.height
    got, out, small = [], [], []
    drawings = page.get_drawings()
    clusters = [r & page.rect for r in page.cluster_drawings(drawings=drawings)]
    images = [fitz.Rect(i["bbox"]) & page.rect for i in page.get_image_info()]
    if sum(map(area, images)) >= SCAN * w * h and 2 * sum(any(b.contains(centre(x["box"])) for b in images) for x in lines) >= len(lines):
        out, images = [(b, "a scanned page") for b in images], []      # the page itself, whole or in strips: its text lies on it
    for kind, b in [("image", b) for b in images] + [("drawing", b) for b in clusters]:
        if area(b) < LEAST * w * h:
            if min(b.width, b.height) >= 4 and TOP * h < b.y0 and b.y1 < FOOT * h and place(b, w, h) not in repeated \
                    and not any(share(b, t) > 0.6 for t in tables):
                small.append(b)
            continue
        if (place(b, w, h) in repeated and area(b) < LOGO * w * h) or b.y1 <= TOP * h or b.y0 >= FOOT * h:
            out.append((b, "page furniture"))
        elif _band(b, w, h):
            out.append((b, "a rule or a band"))
        elif kind == "image":
            out.append((b, "a scanned page")) if area(b) > 0.9 * w * h else got.append(b)
        elif any(share(b, t) > 0.6 for t in tables):
            out.append((b, "a table's grid"))
        elif _prose(lines, b, body) >= 3:                # a box around text: what is drawn inside it, if anything
            # (a curve's box runs past the frame that clips it, over the text below: the frame says where the plot is)
            inner = [d for d in drawings if b.contains(fitz.Rect(d["rect"])) and not _prose(lines, d["rect"], body)
                     and area(d["rect"]) < 0.5 * area(b) and d["rect"].width < 0.95 * b.width and min(d["rect"].width, d["rect"].height) < 0.6 * h]
            parts = [r for r in (page.cluster_drawings(drawings=inner) if inner else [])
                     if area(r) >= LEAST * w * h and not _band(r, w, h) and _prose(lines, r, body) < 3
                     and sum(len(d["items"]) for d in inner if r.contains(fitz.Rect(d["rect"]))) >= 12]
            got += parts
            out.append((b, "a box around text"))
        else:
            got.append(b)
    # a figure of many small pieces (icons, a scheme's structures): none is a picture, together they are
    text = [fitz.Rect(x["box"]) for x in lines if len(x["text"]) >= BODY_LINE and x["size"] >= body - 1.6]
    small = [b for b in small if not any(t.intersects(b) for t in text)]
    for g in grouped(fitz, small, PIECES * h / 2):
        parts = [b for b in small if g.contains(b)]
        if all(any(share(b, r) > 0.9 for r in got) for b in parts):
            continue
        if len(parts) >= 3 and area(g) >= LEAST * w * h and not any(t.intersects(g) for t in text):
            got.append(g)
        else:
            out += [(b, "a small mark") for b in parts]
    return got, out


def place(b, w, h) -> tuple:
    return tuple(round(v, 2) for v in (b.x0 / w, b.y0 / h, b.x1 / w, b.y1 / h))


def grouped(fitz, boxes: list, gap: float) -> list:
    """Boxes that touch or nearly touch, joined."""
    boxes = [fitz.Rect(b) for b in boxes]                # (``gap`` on either side: two boxes join within twice the gap)
    again = True
    while again:
        again = False
        for i, a in enumerate(boxes):
            for j in range(len(boxes) - 1, i, -1):
                if (a + (-gap, -gap, gap, gap)).intersects(boxes[j] + (-gap, -gap, gap, gap)):
                    a |= boxes.pop(j)
                    again = True
            boxes[i] = a
    return boxes


def labelled(fitz, box, lines, w, h, others, body: float, marks: list = ()):
    """A box with the short lines beside it (ticks, axis names, panel letters; ``marks``: those drawn as shapes, not text)
    and those its edge runs through, never into another picture, a caption or running text."""
    prose = [fitz.Rect(x["box"]) for x in lines if len(x["text"]) >= BODY_LINE and x["size"] >= body - 1.6]
    short = [fitz.Rect(x["box"]) for x in lines if len(x["text"]) < BODY_LINE and not CAPTION.match(x["text"])
             and (TOP * h < centre(x["box"])[1] < FOOT * h or box.contains(centre(x["box"])))]
    short += marks
    ends = lambda b: any(abs(q.x0 - b.x0) < 0.03 * w and 0 < b.y1 - q.y1 < 2.2 * q.height for q in prose)       # a paragraph's last line
    short = [b for b in short if not ends(b)]
    in_text = lambda r: sum((r + (3, 3, -3, -3)).intersects(q) for q in prose)       # touching a line is not taking it
    out, least = fitz.Rect(box), in_text(box)
    near = box + (-0.05 * w, -0.025 * h, 0.03 * w, 0.03 * h)
    for cut_through in (False, True):
        for b in short:
            if (0.15 < share(b, out) < 1 and b.width < 0.3 * w) if cut_through else (
                    near.contains(centre(b)) and b.width < 1.05 * box.width and not any(o.contains(centre(b)) for o in others)):
                if in_text(out | b) <= least:
                    out |= b
    return out


def crossed(g, box) -> dict:
    """The sides of a box something drawn runs across, with the share of the side that has ink just inside and just outside;
    ``g``: the page in grey, two pixels to a point."""
    s, st = g.samples, g.stride
    x0, y0, x1, y1 = max(3, int(box.x0 * 2)), max(3, int(box.y0 * 2)), min(g.width - 3, int(box.x1 * 2)), min(g.height - 3, int(box.y1 * 2))
    if x1 - x0 < 4 or y1 - y0 < 4:
        return {}
    ink = lambda x, y: s[y * st + x] < 200
    along = {"x0": sum(ink(x0 - 2, y) and ink(x0 + 1, y) for y in range(y0, y1)) / (y1 - y0),
             "x1": sum(ink(x1 - 2, y) and ink(x1 + 1, y) for y in range(y0, y1)) / (y1 - y0),
             "y0": sum(ink(x, y0 - 2) and ink(x, y0 + 1) for x in range(x0, x1)) / (x1 - x0),
             "y1": sum(ink(x, y1 - 2) and ink(x, y1 + 1) for x in range(x0, x1)) / (x1 - x0)}
    return {k: round(v, 3) for k, v in along.items() if v > 0.004}


def whole(fitz, g, box, page, lines, body: float):
    """A box moved out, side by side, until nothing drawn runs across its edge: at most 4 % of the page, never into running text."""
    prose = [fitz.Rect(x["box"]) for x in lines if len(x["text"]) >= BODY_LINE and x["size"] >= body - 1.6]
    in_text = lambda r: sum((r + (3, 3, -3, -3)).intersects(q) for q in prose)       # touching a line is not taking it
    box = fitz.Rect(box)
    least = in_text(box)
    for side, sign in (("x0", -1), ("x1", 1), ("y0", -1), ("y1", 1)):
        out = fitz.Rect(box)
        for _ in range(int(0.02 * (page.rect.width if side[0] == "x" else page.rect.height))):
            if side not in crossed(g, out + (-2, -2, 2, 2)):
                box = out
                break
            out = fitz.Rect(out)
            setattr(out, side, getattr(out, side) + 2 * sign)
            if in_text(out) > least or not page.rect.contains(out):
                break
    return box


def _between(lines, body: float, x, top: float, bottom: float) -> bool:
    """Whether running text lies between two heights, in the columns of ``x`` (x0, x1)."""
    return any(len(n["text"]) >= BODY_LINE and n["size"] >= body - 0.4 and n["box"][1] >= top - 2 and n["box"][3] <= bottom + 2
               and n["box"][0] < x[1] - 8 and n["box"][2] > x[0] + 8 for n in lines)


def _reach(box, cap: dict, caps: list[dict], lines, body: float, way: str) -> float | None:
    """How far a picture is from a caption ``below`` it, ``above`` it or at its ``side``; None when it is not that caption's."""
    c = cap["box"]
    if way == "side":
        level = box.y0 - 6 <= c[1] <= box.y1
        gap = max(box.x0 - c[2], c[0] - box.x1)
        return gap if level and gap > -4 and gap < 0.5 * box.width else None
    if not (box.x0 < c[2] - 2 and box.x1 > c[0] + 2):
        return None
    far, top, bottom = (c[1] - box.y1, box.y1, c[1]) if way == "below" else (box.y0 - c[3], c[3], box.y0)
    if far < -8 or _between(lines, body, (max(box.x0, c[0]), min(box.x1, c[2])), top, bottom):
        return None
    for o in caps:                                       # another caption in between has the better claim
        b = o["box"]
        if o is not cap and top - 2 <= b[1] and b[3] <= bottom + 2 and box.x0 < b[2] and box.x1 > b[0]:
            return None
    return max(far, 0.0)


def assign(fitz, pages: list[dict]) -> str:
    """Each page's pictures given to the captions they belong to: ``page["figures"]`` as {caption id: [boxes]}; what no
    caption takes stays in ``page["rest"]``. Which side of a figure its caption stands on (returned: ``below`` or
    ``above``) is read from the whole PDF."""
    votes = collections.Counter()
    for p in pages:
        for c in p["caps"]:
            for way in ("below", "above"):
                far = [r for b in p["got"] if (r := _reach(b, c, p["caps"], p["lines"], p["body"], way)) is not None]
                votes[way] += bool(far) and min(far) < 0.05 * p["h"]
    first = "above" if votes["above"] > votes["below"] else "below"
    for p in pages:
        p["figures"], p["rest"] = {}, list(p["got"])
        for way in (first, "side", "below" if first == "above" else "above"):
            free = [c for c in p["caps"] if way == first or c["id"] not in p["figures"]]
            for b in list(p["rest"]):
                near = [(r, c["id"]) for c in free if (r := _reach(b, c, p["caps"], p["lines"], p["body"], way)) is not None]
                if near and (way in (first, "side") or min(near)[0] < 0.1 * p["h"]):
                    p["figures"].setdefault(min(near)[1], []).append(b)
                    p["rest"].remove(b)
        for b in list(p["rest"]):                        # a panel beside its figure, past the end of a short caption
            for boxes in p["figures"].values():
                u = joined(fitz, boxes)
                if min(u.y1, b.y1) - max(u.y0, b.y0) > 0.5 * min(b.height, u.height) and max(b.x0 - u.x1, u.x0 - b.x1) < 0.1 * p["w"] \
                        and not _between(p["lines"], p["body"], (min(u.x1, b.x1), max(u.x0, b.x0)), u.y0, u.y1):
                    boxes.append(b)
                    p["rest"].remove(b)
                    break
    placed = {i for p in pages for i in p["figures"]}
    for before, p in zip(pages, pages[1:]):              # a caption that opens a page: its figure ends the page before
        for c in p["caps"]:
            opens = c["styled"] or not _between(p["lines"], p["body"], (0, p["w"]), 0, c["box"][1])
            low = [b for b in before["rest"] if not _between(before["lines"], before["body"], (b.x0, b.x1), b.y1, before["h"])]
            if c["id"] not in placed and opens and c["box"][1] < 0.25 * p["h"] and low:
                placed.add(c["id"])
                before["figures"][c["id"]] = low
                before["rest"] = [b for b in before["rest"] if b not in low]
    for p, after in zip(pages, pages[1:]):               # and one named at the foot of a page, drawn at the top of the next
        for c in p["caps"]:
            high = [b for b in after["rest"] if b.y0 < 0.2 * p["h"]]
            if c["id"] not in placed and c["styled"] and c["box"][3] > 0.75 * p["h"] and high:
                placed.add(c["id"])
                after["figures"][c["id"]] = high
                after["rest"] = [b for b in after["rest"] if b not in high]
    return first


def joined(fitz, boxes):
    u = fitz.Rect(boxes[0])
    for b in boxes[1:]:
        u |= b
    return u


def kind_of(fitz, page, box) -> dict:
    """Drawn, an image, or both: as the document map says it."""
    images = [fitz.Rect(i["bbox"]) & box for i in page.get_image_info() if box.intersects(i["bbox"])]
    items = sum(len(d["items"]) for d in page.get_drawings() if box.contains(fitz.Rect(d["rect"])))
    part = min(1.0, sum(map(area, images)) / max(area(box), 1.0))
    return {"kind": "raster" if images and part >= 0.5 and items < 20 else "vector" if part < 0.05 else "mixed",
            "drawing_items": items, "images": len(images), "image_fraction": round(part, 2)}

def _across(cap: dict, lines: list[dict]) -> dict:
    """A caption with the whole of its first line as its box: many PDFs hold the label ("Fig. 1") as a piece of its own."""
    x0, y0, x1, y1 = cap["box"]
    for b in sorted((x["box"] for x in lines), key=lambda b: b[0]):
        if min(y1, b[3]) - max(y0, b[1]) > 0.5 * min(y1 - y0, b[3] - b[1]) and x0 < b[0] < x1 + 10 and b[2] > x1:
            x1 = b[2]
    return {**cap, "box": (x0, y0, x1, y1)}


def locate(fitz, doc, lines: list[list[dict]], body: float, captions: list[list[dict]], tables: list[list]) -> tuple[list[dict], str]:
    """The pictures of a PDF and the figure captions they belong to. ``lines``, ``captions`` (figures' only) and ``tables``
    (boxes) are given page by page. Returns, for each page, ``figures`` as {caption id: box}, ``rest`` (boxes no caption
    names) and ``left_out`` [(box, why)], with the side of the figures the captions stand on (``below``, ``above``)."""
    seen: collections.Counter = collections.Counter()
    for page in doc:
        seen.update({place(fitz.Rect(i["bbox"]) & page.rect, page.rect.width, page.rect.height) for i in page.get_image_info()})
    repeated = {k for k, n in seen.items() if n >= 3}     # a journal's logo, on page after page
    pages = []
    for page, ln, caps, tabs in zip(doc, lines, captions, tables):
        got, out = pictures(fitz, page, ln, body, [fitz.Rect(t) for t in tabs], repeated)
        pages.append({"lines": ln, "got": grouped(fitz, got, 0.8), "caps": [_across(c, ln) for c in caps], "left_out": out,
                      "w": page.rect.width, "h": page.rect.height, "body": body})
    side = assign(fitz, pages)
    for page, p in zip(doc, pages):
        boxes = [(i, joined(fitz, b)) for i, b in p["figures"].items()]
        boxes += [(None, g) for g in grouped(fitz, p["rest"], NEAR * p["h"] / 2)]
        p["figures"], p["rest"] = {}, []
        g = grey(fitz, page) if boxes else None
        marks = [b for b, why in p["left_out"] if why == "a small mark"]
        for i, box in boxes:
            box = labelled(fitz, box, p["lines"], p["w"], p["h"], [x for _, x in boxes if x is not box], body, marks) & page.rect
            box = whole(fitz, g, box, page, p["lines"], body)
            if i is None:
                p["rest"].append(box)
            else:
                p["figures"][i] = box
    return pages, side


def grey(fitz, page):
    """A page drawn in grey, two pixels to a point (:func:`crossed`)."""
    return page.get_pixmap(dpi=144, colorspace=fitz.csGRAY, alpha=False)
