"""The original pictures of a source, each cut out of its PDF as a file of its own.

    python -m scale.figurestore DIR

Numbers and claims can be written down; a micrograph, the shape of a spectrum or a crowded plot cannot. This keeps each
picture of the paper's PDFs as a one-page PDF of its own in ``work/facts/figures/``, cut from the page: the image or the
drawing as the publisher stored it (an image that runs past the cut is stored again without loss; curves still curves, so :mod:`scale.vectorfigure` reads the same
values from it), with the page's text, images and links outside the picture removed from the file, not only hidden.

What is kept:

- every figure of the document map (:mod:`scale.docmap`), found as the map finds it (:mod:`scale.pictures`);
- every other picture on the pages, though no caption names it (schemes, an abstract's graphic).

What is left out is listed with the reason (``left_out``): page furniture, rules, table grids, boxes around text. Code
checks each file: it is drawn again and compared with the page (``same``), and searched for text from outside the
picture (``text_outside``). :func:`only` then keeps the parts a caller names (one panel of a figure, say) and removes
the other files, with the reason listed. ``problems`` lists every numbered figure with no picture, every PDF that was
not mapped and every file that failed a check: while it is not empty the paper is still needed. Captions are not kept: they are the paper's sentences.

The files are the publisher's content. They stay private with the page texts, and are never committed.
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import re
import sys
from pathlib import Path

from . import docmap, layout, pictures, sourcetext
from .util import ScaleError

CHECK_DPI = 144          # two pixels to a point: files are cut at whole points, so both drawings share their pixels
DIFFERENT = 0.004        # share of pixels that may differ between the page and the kept file


def _rect(fitz, page, region):
    w, h = page.rect.width, page.rect.height
    return fitz.Rect(region[0] * w, region[1] * h, region[2] * w, region[3] * h)


def _cut_words(fitz, box, lines) -> int:
    """The labels the edge of a picture runs through, not whole in the kept file; running text and captions beside it are none."""
    box = fitz.Rect((fitz.Rect(box) + (-2, -2, 2, 2)).round())
    return sum(0.15 < pictures.share(fitz.Rect(x["box"]), box) < 0.9 for x in lines
               if len(x["text"]) < docmap.BODY_LINE and len(x["block"]) < 2 * docmap.BODY_LINE and not docmap.CAPTION.match(x["text"]))


def remap(folder: Path, index: dict) -> int:
    """The document map's figures put where the kept pictures are, and the pictures no caption names added to it (``pic1``),
    so that the reading of the figures looks at the same pictures; how many entries changed. Pictures that are left
    unread: a journal's badges on the first page, and a row of small ones alike (portraits)."""
    path = Path(folder) / layout.SOURCE_MAP
    m = json.loads(path.read_text(encoding="utf-8"))
    kept = {f["key"]: f for f in index["figures"]}
    take = ("page", "pdf_page", "kind", "region", "drawing_items", "images", "image_fraction")
    changed = 0
    m["figures"] = [f for f in m["figures"] if not f.get("unnamed")]
    for f in m["figures"]:
        k = kept.get(f["key"])
        if k and f.get("region") != k["region"]:
            f.update({x: k[x] for x in take})
            f.pop("note", None)
            changed += 1
    size = lambda f: (round((f["region"][2] - f["region"][0]) * 50), round((f["region"][3] - f["region"][1]) * 50))
    free = [f for f in index["figures"] if not f["label"]]
    alike = collections.Counter(map(size, free))
    have = {f["key"] for f in m["figures"]}
    for f in free:
        if f["key"] in have or alike[size(f)] >= 4 or f["pdf_page"] == 1 and (f["region"][3] < 0.2 or f["region"][1] > 0.8):
            continue
        m["figures"].append({"id": f["key"], "key": f["key"], "label": f"Picture on p. {f['page']}", "caption": "", "unnamed": True,
                             "caption_page": f["page"], "caption_quotable": None, "pdf": f["pdf"], **{x: f[x] for x in take}})
        changed += 1
    path.write_text(json.dumps(m, indent=1, ensure_ascii=False), encoding="utf-8")
    return changed


def keep(folder: Path) -> dict | None:
    """Keep a folder's pictures and put its map right by them; for the fact record: what is kept, and what is wrong with it.
    None for a folder with no PDF of its own (page texts alone, or one made from a record)."""
    folder = Path(folder)
    if not docmap.available() or not docmap.load(folder) or not (folder / "source.json").is_file() or not docmap.pdfs_of(folder)[0]:
        return None
    index = save(folder)
    remap(folder, index)
    return {"kept": [{k: f[k] for k in ("key", "label", "page", "file", "sha256")} for f in index["figures"]],
            "bytes": index["bytes"], "problems": index["problems"]}


def only(folder: Path, wanted: list[dict], dropped: list[dict]) -> dict:
    """Of the pictures :func:`save` has just kept, only the parts ``wanted``: ``key`` and ``why``; for a part of a picture
    also its ``region`` on the page and a ``name`` for its file, and ``panel``. The files of the others are removed again,
    and the index says what was dropped and why."""
    folder = Path(folder)
    fitz = sourcetext._fitz()
    d = folder / "work" / "facts" / "figures"
    index = json.loads((d / "index.json").read_text(encoding="utf-8"))
    if "dropped" in index:                               # what is left of the pictures is parts already
        raise ScaleError(f"{folder}: only some of its pictures are kept; run save again first")
    whole = {f["key"]: f for f in index["figures"]}
    files = {p["file"]: p["path"] for p in docmap.pdfs_of(folder)[0]}      # by name: the map can skip one of them
    paths = {n: files.get(p.get("file")) for n, p in enumerate((docmap.load(folder) or {}).get("pdfs") or [])}
    figures, problems = [], [p for p in index["problems"] if re.split(r"[ :]", p)[0] not in whole]
    for w in wanted:
        f = whole[w["key"]]
        entry = {**f, "panel": w.get("panel") or "", "why": w["why"]}
        if w.get("region"):
            entry["file"] = f"{docmap._file_key(w['key'])}_{w['name']}.pdf"
            if any(x["file"] == entry["file"] for x in figures):
                raise ScaleError(f"{w['key']}: two parts are named {w['name']!r}")
            with fitz.open(str(paths[f["pdf"]])) as doc:
                page = doc[f["pdf_page"] - 1]
                box = _rect(fitz, page, w["region"])
                entry.update(cut(fitz, doc, f["pdf_page"] - 1, box, d / entry["file"]), region=list(w["region"]),
                             **pictures.kind_of(fitz, page, box))
            for k in ("crossed", "cut_words"):           # said of the whole picture's edge, not of a part's
                entry.pop(k, None)
            if not entry["same"]:
                problems.append(f"{w['key']} {w['name']}: the kept file is not drawn like the page")
            if entry["text_outside"]:
                problems.append(f"{w['key']} {w['name']}: the kept file still holds text from outside the picture")
        else:
            problems += [p for p in index["problems"] if re.split(r"[ :]", p)[0] == w["key"]]
        figures.append(entry)
    files = {f["file"] for f in figures}
    for f in index["figures"]:
        if f["file"] not in files:
            (d / f["file"]).unlink(missing_ok=True)
    index = {"figures": figures, "dropped": dropped, "left_out": index["left_out"], "problems": problems,
             "bytes": sum(f["bytes"] for f in figures)}
    (d / "index.json").write_text(json.dumps(index, indent=1), encoding="utf-8")
    return {"kept": [{k: f[k] for k in ("key", "panel", "label", "page", "file", "sha256", "why")} for f in figures],
            "dropped": dropped, "bytes": index["bytes"], "problems": problems}


def cut(fitz, doc, number: int, box, to: Path) -> dict:
    """One picture as a PDF of its own, and what the checks of that file say."""
    page = doc[number]
    box = fitz.Rect((fitz.Rect(box) + (-2, -2, 2, 2)).round()) & page.rect
    new = fitz.open()
    new.insert_pdf(doc, from_page=number, to_page=number, links=False, annots=False, widgets=False)
    p = new[0]
    inner, off, mb = (box * p.derotation_matrix).normalize(), p.cropbox, p.mediabox
    p.set_cropbox((mb.x0, 0, mb.x1, mb.height))          # the whole sheet: what a crop box hides is removed too
    keep = inner + (off.x0 - mb.x0, off.y0, off.x0 - mb.x0, off.y0)          # the picture on it, unrotated
    for r in ((0, 0, mb.width, keep.y0), (0, keep.y1, mb.width, mb.height),
              (0, keep.y0, keep.x0, keep.y1), (keep.x1, keep.y0, mb.width, keep.y1)):
        r = fitz.Rect(r)
        if r.width > 0.5 and r.height > 0.5:
            p.add_redact_annot(r, fill=False)
    p.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS, graphics=fitz.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED)
    p.set_cropbox(inner + (off.x0, off.y0, off.x0, off.y0))
    new.set_metadata({})
    new.del_xml_metadata()
    to.parent.mkdir(parents=True, exist_ok=True)
    new.save(str(to), garbage=4, deflate=True, clean=True)
    new.close()
    return {"bytes": to.stat().st_size, "sha256": hashlib.sha256(to.read_bytes()).hexdigest(), **checked(fitz, page, box, to)}


def checked(fitz, page, box, file: Path) -> dict:
    """The kept file against the page: drawn alike, and holding no text from outside the picture."""
    want = page.get_pixmap(clip=box, dpi=CHECK_DPI, colorspace=fitz.csGRAY, alpha=False, annots=False)
    with fitz.open(str(file)) as doc:
        p = doc[0]
        have = p.get_pixmap(dpi=CHECK_DPI, colorspace=fitz.csGRAY, alpha=False)
        words = len(p.get_text("words"))
        c, mb = p.cropbox, p.mediabox                    # looked for on the whole sheet, not only where the file shows it
        p.set_rotation(0)
        p.set_cropbox((mb.x0, 0, mb.x1, mb.height))
        seen = fitz.Rect(c.x0 - mb.x0, c.y0, c.x1 - mb.x0, c.y1) + (-3, -3, 3, 3)
        outside = sum(not seen.contains(pictures.centre(x[:4])) for x in p.get_text("words", clip=fitz.INFINITE_RECT()))
    w, h = min(want.width, have.width), min(want.height, have.height)
    if abs(want.width - have.width) > 2 or abs(want.height - have.height) > 2 or not w or not h:
        return {"same": False, "differs": 1.0, "text_outside": outside, "words": words}
    # the cut may fall between two pixels: a pixel is the same when it is within the range of its neighbours on the page
    a, b = want.samples, have.samples
    bad = 0
    for y in range(1, h - 1):
        rows = [a[k * want.stride:k * want.stride + w] for k in (y - 1, y, y + 1)]
        row = b[y * have.stride:y * have.stride + w]
        if rows[1] == row:
            continue
        for x in range(1, w - 1):
            v = row[x]
            if abs(v - rows[1][x]) > 24:
                near = [q for r in rows for q in r[x - 1:x + 2]]
                bad += not min(near) - 24 <= v <= max(near) + 24
    share = bad / (w * h)
    return {"same": share <= DIFFERENT, "differs": round(share, 5), "text_outside": outside, "words": words}


def save(folder: Path, out: Path | None = None) -> dict:
    """Every picture of a curation folder's PDFs kept under ``work/facts/figures`` (or ``out``); the index, also written there."""
    folder = Path(folder)
    fitz = sourcetext._fitz()
    m = docmap.load(folder) or docmap.build(folder)
    d = Path(out) if out else folder / "work" / "facts" / "figures"
    figures, left_out, unnamed = [], [], 0
    problems = [f"{x.get('file')}: not mapped, its figures are not kept ({x.get('reason')})" for x in m.get("not_mapped") or []]
    if (d / "index.json").is_file():                     # an earlier run's files, which this one replaces
        for f in json.loads((d / "index.json").read_text(encoding="utf-8")).get("figures") or []:
            (d / Path(f["file"]).name).unlink(missing_ok=True)
    files = {p["file"]: p for p in docmap.pdfs_of(folder)[0]}
    for index, listed in enumerate(m.get("pdfs") or []):
        path = files.get(listed.get("file"), {}).get("path")
        if not path:
            problems.append(f"{listed.get('file')}: not in the folder, its figures are not kept")
            continue
        first = str((listed.get("pages") or ["1"])[0])   # the map gives the first and the last page's label
        prefix, start = ("S", int(first[1:])) if first.startswith("S") else ("", int(first))
        with fitz.open(str(path)) as doc:
            body = docmap._body_size(doc)
            figs = {f["id"]: f for f in m["figures"] if f.get("pdf", 0) == index and not f.get("unnamed")}
            lines = [docmap._lines(page) for page in doc]
            tables = [[_rect(fitz, page, s["region"]) for t in m["tables"] if t.get("pdf", 0) == index
                       for s in t["segments"] if s.get("region") and s.get("pdf_page") == n + 1] for n, page in enumerate(doc)]
            chosen = docmap._chosen([docmap._captions(ln, body, bool(prefix)) for ln in lines])
            pages, _ = pictures.locate(fitz, doc, lines, body, [[c for c in caps if c["id"] in figs] for caps in chosen], tables)
            found = {i for p in pages for i in p["figures"]}
            for i, f in figs.items():
                n = (f.get("pdf_page") or 1) - 1
                if i not in found and f.get("scanned"):                              # a scan: the space above the caption
                    pages[n]["figures"][i] = _rect(fitz, doc[n], f["region"])
                elif i not in found:
                    problems.append(f"{f['key']} (p. {f.get('caption_page')}): no picture found for its caption")
            for n, p in enumerate(pages):
                page, w, h, label = doc[n], p["w"], p["h"], f"{prefix}{start + n}"
                left_out += [{"page": label, "region": list(pictures.place(b, w, h)), "why": why} for b, why in p["left_out"]]
                kept = [(figs[i], b) for i, b in p["figures"].items()] + [(None, b) for b in p["rest"]]
                g = pictures.grey(fitz, page) if kept else None
                for f, box in kept:
                    unnamed += f is None
                    key = f["key"] if f else f"pic{unnamed}"
                    name = f"{docmap._file_key(key)}.pdf"
                    r = cut(fitz, doc, n, box, d / name)
                    edge = pictures.crossed(g, fitz.Rect((box + (-2, -2, 2, 2)).round()))
                    figures.append({"key": key, "label": f["label"] if f else None, "page": label, "pdf_page": n + 1, "file": name,
                                    "region": [round(v, 4) for v in (box.x0 / w, box.y0 / h, box.x1 / w, box.y1 / h)],
                                    "map_region": f.get("region") if f else None, "pdf": index, "crossed": edge,
                                    "cut_words": _cut_words(fitz, box, lines[n]), **pictures.kind_of(fitz, page, box), **r})
                    if not r["same"]:
                        problems.append(f"{key}: the kept file is not drawn like the page")
                    if f and edge:
                        problems.append(f"{key}: something drawn runs past the edge of the kept file: look at it")
                    if r["text_outside"]:
                        problems.append(f"{key}: the kept file still holds text from outside the picture")
    inside = lambda x: any(f["page"] == x["page"] and f["region"][0] <= (x["region"][0] + x["region"][2]) / 2 <= f["region"][2]
                           and f["region"][1] <= (x["region"][1] + x["region"][3]) / 2 <= f["region"][3] for f in figures)
    left_out = [x for x in left_out if x["why"] != "a small mark" or not inside(x)]
    index = {"figures": figures, "left_out": left_out, "problems": problems, "bytes": sum(f["bytes"] for f in figures)}
    d.mkdir(parents=True, exist_ok=True)
    (d / "index.json").write_text(json.dumps(index, indent=1), encoding="utf-8")
    return index


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="scale.figurestore", description=__doc__.split("\n\n")[0])
    ap.add_argument("folder", type=Path)
    ap.add_argument("--out", type=Path, help="keep them here instead of work/facts/figures")
    a = ap.parse_args(argv)
    r = save(a.folder, a.out)
    print(json.dumps({"figures": len(r["figures"]), "bytes": r["bytes"], "problems": r["problems"]}, indent=1))
    return 1 if r["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
