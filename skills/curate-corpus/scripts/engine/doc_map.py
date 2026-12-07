#!/usr/bin/env python3
"""Document map of one source: where everything is, before any agent reads it (deterministic, PyMuPDF).

    doc_map.py <source folder> [--si <SI pdf>]

Writes <folder>/work/doc_map.json, a short <folder>/work/doc_map.md for the curator, and every table found as
<folder>/work/tables/<id>.tsv. For each PDF page (article pages "N", SI pages "SN", as in the page texts):
- figures and tables: id ("fig5", "figS28", "tab1", "tabS3"), page, the caption's first sentence and a verbatim
  caption quote (checked against the page texts), the caption's position;
- figures: kind "vector" (drawn: values can be extracted exactly by vec_fig.py), "raster" (an embedded image: read by
  eye) or "mixed", the figure's region on the page (fractions, top-left origin) and, for vector figures, the panel
  letters with their positions;
- tables: the cell grid (PyMuPDF find_tables), its header row, and each row's text with `quotable` (its cells, joined,
  are verbatim in the page text, so `d.ev(row_text)` works);
- section headings (bold or larger lines that are not captions).
A figure or table whose caption cannot be found (an unusual layout) is simply missing: the curator still reads it.
"""
import argparse
import collections
import json
import re
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
import pymupdf  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import env  # noqa: E402

match_text = __import__(env.import_scale_tools() + ".util", fromlist=["match_text"]).match_text

CAP = re.compile(r"^(Supplementary\s+|SUPPLEMENTARY\s+)?(Fig\.?|Figure|FIGURE|FIG\.?|Table|TABLE)\s*(S?)(\d+)\b")


def spans_of(page):
    for b in page.get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            if ln["spans"]:
                yield b, ln


def body_size(doc):
    c = collections.Counter()
    for page in doc:
        for _, ln in spans_of(page):
            for s in ln["spans"]:
                c[round(s["size"], 1)] += len(s["text"])
    return c.most_common(1)[0][0]


NUM_TAIL = re.compile(r"^(.*?\S)\s+([−\-–<>~≈]?\d[\d.,]*(?:\s*[a-z])?|─|—|-|N/A)$")


def split_label_column(rows):
    """A grid whose first column merged the row labels with the first data column ("Full-cell voltage (V) 3.75",
    then "4.20" in column 1): split it, so column numbers and headers line up with the values (the header's first
    cell splits after its first word, "Metrics Neutral-MEA" -> "Metrics", "Neutral-MEA")."""
    body = [r for r in rows[1:] if r and r[0]]
    hits = [NUM_TAIL.match(r[0]) for r in body]
    numeric_rest = [r for r in body if len(r) > 1 and re.match(r"^[−\-–<>~≈]?\d", r[1] or "")]
    if not body or sum(1 for h in hits if h) < 0.6 * len(body) or len(numeric_rest) < 0.5 * len(body):
        return rows
    out = []
    for i, r in enumerate(rows):
        c0 = r[0] if r else ""
        if i == 0:
            parts = c0.split(None, 1)
            out.append([parts[0] if parts else "", parts[1] if len(parts) > 1 else ""] + r[1:])
            continue
        m = NUM_TAIL.match(c0)
        out.append(([m.group(1), m.group(2)] if m else [c0, ""]) + r[1:])
    return out


def page_texts(folder):
    t = next((folder / "work" / "texts").glob("*.txt")).read_text(errors="ignore")
    parts = re.split(r"^\[page ([^\]]+)\]\s*$", t, flags=re.M)
    return {parts[i]: match_text(parts[i + 1]) for i in range(1, len(parts) - 1, 2)}


def caption_block_text(page, ln_bbox):
    """The caption paragraph: the text block holding the caption line, from that line on."""
    for b in page.get_text("blocks"):
        x0, y0, x1, y1, text = b[:5]
        if y0 - 2 <= ln_bbox[1] <= y1 + 2 and x0 - 2 <= ln_bbox[0] <= x1 + 2:
            return " ".join(text.split())
    return ""


def first_sentence(text, n=220):
    """The caption's title sentence, after its label ("Fig. 5", "Supplementary Figure 28 |")."""
    m = re.match(r"^((?:Supplementary\s+)?(?:Fig\.?|Figure|Table)\s*S?\d+\s*[|.:]?\s*)(.*)$", text)
    label, rest = (m.group(1), m.group(2)) if m else ("", text)
    m2 = re.match(r"(.+?[^A-Z]\.)(\s|$)", rest[:n * 2])
    return (label + (m2.group(1) if m2 else rest))[:n]


def figure_region(page, cap_y0, prev_y1, drawings):
    """Union of drawings and images between the previous caption (or the page top) and this caption."""
    W, H = page.rect.width, page.rect.height
    rects, n_draw, img_area = [], 0, 0.0
    for r in drawings:
        if r.y1 <= cap_y0 + 3 and r.y0 >= prev_y1 - 3 and r.width < W * 0.98:
            rects.append(r)
            n_draw += 1
    for info in page.get_image_info():
        r = pymupdf.Rect(info["bbox"])
        if r.y1 <= cap_y0 + 3 and r.y0 >= prev_y1 - 3:
            rects.append(r)
            img_area += r.width * r.height
    if not rects:
        return None, 0, 0.0
    # drop what body text separates from the caption (page banners, header rules, a figure further up the column):
    # a body-text line (>= 40 characters) lying between the rect and the caption, overlapping it horizontally
    page_r = page.rect
    body_lines = []
    for _, ln in spans_of(page):
        txt = "".join(x["text"] for x in ln["spans"]).strip()
        lb = pymupdf.Rect(ln["bbox"])
        if len(txt) >= 40 and 0.06 * H < lb.y0 and lb.y1 < 0.94 * H:    # running headers/footers do not count
            body_lines.append(lb)
    def separated(r):
        return any(b.y0 >= r.y1 - 1 and b.y1 <= cap_y0 + 1 and b.x0 < r.x1 + 8 and b.x1 > r.x0 - 8 for b in body_lines)
    rects = [r & page_r for r in rects if not (r & page_r).is_empty]
    rects = [r for r in rects if not separated(r) and not (r.y1 < 0.06 * H or r.y0 > 0.94 * H)]   # header/footer art
    # a lone rule (a table border running down to the figure) is not part of it: thin rects that touch no solid one
    def rule(r):                                      # a long thin line: a table border or column rule
        return (r.width < 3 and r.height > 0.15 * H) or (r.height < 3 and r.width > 0.4 * W)
    others = [r for r in rects if not rule(r)]
    if others:
        rects = others + [r for r in rects if rule(r)
                          and any(r.intersects(pymupdf.Rect(q.x0 - 4, q.y0 - 4, q.x1 + 4, q.y1 + 4)) for q in others)]
    if not rects:
        return None, 0, 0.0
    u = pymupdf.Rect(rects[0])
    for r in rects[1:]:
        u |= r
    n_draw = min(n_draw, len(rects))
    img_area = sum(r.width * r.height for r in (pymupdf.Rect(i["bbox"]) & u for i in page.get_image_info())
                   if not r.is_empty)
    frac = min(1.0, img_area / max(u.width * u.height, 1))
    return u, n_draw, frac


def with_labels(page, region, prev_y1, cap_y0, body=9.5):
    """The figure's own text drawn as text (axis labels, panel letters, legends beside a raster image): short lines in
    a smaller font, or a lone panel letter, between the previous caption and this one, next to the region."""
    W, H = page.rect.width, page.rect.height
    u = pymupdf.Rect(region)
    for _ in range(2):
        for _, ln in spans_of(page):
            t = "".join(x["text"] for x in ln["spans"]).strip()
            r = pymupdf.Rect(ln["bbox"])
            if not t or len(t) > 40 or r.y0 < max(prev_y1 - 3, 0.06 * H) or r.y1 > cap_y0 + 1:
                continue
            small = max(x["size"] for x in ln["spans"]) < body - 0.8
            letter = len(t.strip("()")) == 1 and t.strip("()") in "abcdefghij"
            up = 0.03 * H if letter else 0.005 * H          # above the drawings only a panel letter (not a caption tail)
            near = r.y1 >= u.y0 - up and r.y0 <= u.y1 + 0.03 * H and r.x1 >= u.x0 - 0.15 * W and r.x0 <= u.x1 + 0.15 * W
            if (small or letter) and near:
                u |= r
    return u & page.rect


def side_figure(page, cap_bbox, drawings):
    """A figure to the left of its caption, starting near the caption's top: images and drawings that end left of the
    caption and overlap it vertically (from 3 % above its top down to the page's lower margin)."""
    W, H = page.rect.width, page.rect.height
    cx0, cy0 = cap_bbox[0], cap_bbox[1]
    if cx0 < 0.3 * W:
        return None
    rects, n_draw = [], 0
    for r in drawings:
        if r.x1 <= cx0 + 3 and r.y1 > cy0 - 0.03 * H and r.y0 < 0.94 * H and r.width < W * 0.98:
            rects.append(r & page.rect)
            n_draw += 1
    for info in page.get_image_info():
        r = pymupdf.Rect(info["bbox"])
        if r.x1 <= cx0 + 3 and r.y0 >= cy0 - 0.03 * H and r.y0 < 0.94 * H:
            rects.append(r & page.rect)
    rects = [r for r in rects if not r.is_empty and r.width >= 3 and r.height >= 3]
    if not rects:
        return None
    # only what starts within the caption's height band of the figure top: the figure, not body text art below it
    top = min(r.y0 for r in rects)
    if top > cy0 + 0.05 * H:
        return None
    u = pymupdf.Rect(rects[0])
    for r in rects[1:]:
        u |= r
    if u.width * u.height < 0.03 * W * H:
        return None
    img = sum(r.width * r.height for r in (pymupdf.Rect(i["bbox"]) & u for i in page.get_image_info()) if not r.is_empty)
    return u, n_draw, min(1.0, img / max(u.width * u.height, 1))


def panel_letters(page, region, body=9.5):
    """Single letters a-j inside the figure, bold or at least body-text size (axis labels are smaller)."""
    out = []
    for _, ln in spans_of(page):
        for s in ln["spans"]:
            t = s["text"].strip()
            line = "".join(x["text"] for x in ln["spans"]).strip().strip("()")
            # a panel label stands alone or heads a short title ("a  Mass balance"); a lone "a" inside a body-text
            # line is the article
            alone = line == t or (len(line) <= 40 and line.startswith(t) and not line[1:2].isalpha())
            if len(t) == 1 and t in "abcdefghij" and alone and (s["flags"] & 16 or s["size"] >= body - 0.6):
                x0, y0, x1, y1 = s["bbox"]
                if region.contains(pymupdf.Point(x0, y0)):
                    out.append({"panel": t, "at": [round(x0 / page.rect.width, 3), round(y0 / page.rect.height, 3)]})
    return sorted(out, key=lambda p: p["panel"])


def map_pdf(path, prefix, texts, out_tables):
    doc = pymupdf.open(path)
    body = body_size(doc)
    figs, tabs, heads = [], [], []
    last = None                      # the previous page, the bottom of its last caption, its label
    for i, page in enumerate(doc):
        pl = f"{prefix}{i + 1}"
        W, H = page.rect.width, page.rect.height
        caps = []
        for _, ln in spans_of(page):
            text = "".join(s["text"] for s in ln["spans"]).strip()
            s0 = ln["spans"][0]
            styled = s0["flags"] & 16 or s0["size"] < body - 0.4
            m = CAP.match(text)
            # an author manuscript's caption heading: the label alone on its line ("Figure 2"), in body text
            styled = styled or bool(m and re.fullmatch(r"(Supplementary\s+)?(Fig\.?|Figure|FIGURE|Table|TABLE)\s*S?\d+[.:|]?", text))
            if m and styled:
                kind = "tab" if m.group(2).lower().startswith("tab") else "fig"
                supp = "S" if (m.group(1) or m.group(3) or prefix == "S") else ""
                caps.append((ln["bbox"], f"{kind}{supp}{m.group(4)}", kind))
        prev = 0
        drawings = [d["rect"] for d in page.get_drawings()] if any(c[2] == "fig" for c in caps) else []
        for bbox, cid, kind in sorted(caps, key=lambda c: c[0][1]):
            cap_text = caption_block_text(page, bbox)
            quote = first_sentence(cap_text, 120)
            quotable = match_text(quote) in texts.get(pl, "")
            entry = {"id": cid, "page": pl, "caption": first_sentence(cap_text), "quote": quote,
                     "quotable": quotable, "caption_at": round(bbox[1] / H, 3)}
            if kind == "fig":
                region, n_draw, img_frac = figure_region(page, bbox[1], prev, drawings)
                if region is not None:
                    region = with_labels(page, region, prev, bbox[1], body)
                side = side_figure(page, bbox, drawings)
                if side is not None and (region is None or region.width * region.height < 0.25 * side[0].width * side[0].height):
                    region, n_draw, img_frac = side          # a caption beside its figure (Cell Press side legends)
                if region is None and bbox[1] < 0.2 * H and last is not None:
                    # nothing above a caption at the top of the page: its figure ends the previous page (an author
                    # manuscript: figure, then its label and caption, which run onto the next page)
                    pp, py1, ppl = last
                    region, n_draw, img_frac = figure_region(pp, pp.rect.height, py1,
                                                             [d["rect"] for d in pp.get_drawings()])
                    if region is not None:
                        entry["figure_page"] = ppl
                        W, H = pp.rect.width, pp.rect.height
                if region is not None:
                    entry["kind"] = "raster" if img_frac > 0.5 else ("vector" if n_draw > 40 and img_frac < 0.1 else "mixed")
                    entry["region"] = [round(region.x0 / W, 3), round(region.y0 / H, 3), round(region.x1 / W, 3),
                                       round(region.y1 / H, 3)]
                    entry["drawings"], entry["image_fraction"] = n_draw, round(img_frac, 2)
                    if entry["kind"] != "raster":
                        entry["panels"] = panel_letters(pp if entry.get("figure_page") else page, region, body)
                W, H = page.rect.width, page.rect.height
                figs.append(entry)
            prev = bbox[3]
        last = (page, max([c[0][3] for c in caps], default=0), pl)
        if not any(c[2] == "tab" for c in caps):
            continue
        for k, t in enumerate(page.find_tables().tables):
            rows = [[" ".join((c or "").split()) for c in r] for r in t.extract()]
            if len(rows) < 2 or max(len(r) for r in rows) < 2:
                continue
            rows = split_label_column(rows)
            # the table's caption on this page (tables have theirs above)
            near = [c for c in caps if c[2] == "tab" and c[0][1] < t.bbox[1] + 5]
            tid = near[-1][1] if near else f"table-p{pl}-{k + 1}"
            row_info = []
            for r in rows:
                rt = " ".join(c for c in r if c)
                row_info.append({"cells": r, "text": rt, "quotable": bool(rt) and match_text(rt) in texts.get(pl, "")})
            tsv = out_tables / f"{tid}.tsv"
            tsv.write_text("\n".join("\t".join(r) for r in rows) + "\n")
            cap = next((x for x in tabs if x["id"] == tid), None)
            tabs.append({"id": tid, "page": pl, "region": [round(t.bbox[0] / W, 3), round(t.bbox[1] / H, 3),
                                                           round(t.bbox[2] / W, 3), round(t.bbox[3] / H, 3)],
                         "header": rows[0], "n_rows": len(rows) - 1, "rows": row_info, "tsv": str(tsv)})
    return figs, tabs, heads


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--si", help="the SI PDF (default: from work/si.json, looked up in pdfs/ and the corpus)")
    a = ap.parse_args()
    folder = Path(a.folder).resolve()
    texts = page_texts(folder)
    out_tables = folder / "work" / "tables"
    out_tables.mkdir(parents=True, exist_ok=True)
    main_pdf = next((folder / "pdfs").glob("*.pdf"))
    pdfs = [(main_pdf, "")]
    si = Path(a.si) if a.si else None
    if si is None and (folder / "work" / "si.json").exists():
        for f in json.loads((folder / "work" / "si.json").read_text()).get("files", []):
            for cand in [folder / "pdfs" / f["file"], *(p / "corpus" / "pdfs" / f["file"] for p in folder.parents)]:
                if cand.exists():
                    si = cand
                    break
    if si:
        pdfs.append((si, "S"))
    figs, tabs, heads = [], [], []
    for path, prefix in pdfs:
        f, t, h = map_pdf(path, prefix, texts, out_tables)
        figs += f
        tabs += t
        heads += h
    for t in tabs:  # a table caption found on the page gives its caption sentence
        t["caption"] = next((x["caption"] for x in tabs if False), None)
    out = {"pdfs": [str(p) for p, _ in pdfs], "figures": figs, "tables": tabs, "headings": heads}
    (folder / "work" / "doc_map.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    md = ["# Document map (generated by doc_map.py; positions are page fractions, top-left origin)", "",
          "## Figures (kind: vector = values extractable exactly with vec_fig.py; raster = read by eye)"]
    for f in figs:
        md.append(f"- {f['id']} p. {f['page']} [{f.get('kind', '?')}] {f['caption'][:150]}"
                  + (f" | panels {''.join(p['panel'] for p in f.get('panels', []))}" if f.get("panels") else ""))
    md += ["", "## Tables (cell grids in work/tables/<id>.tsv; rows marked quotable can be cited as d.ev(row text))"]
    for t in tabs:
        q = sum(r["quotable"] for r in t["rows"])
        md.append(f"- {t['id']} p. {t['page']}: {t['n_rows']} rows x {len(t['header'])} cols, header "
                  f"{t['header']}, {q}/{len(t['rows'])} rows quotable -> {Path(t['tsv']).name}")
    (folder / "work" / "doc_map.md").write_text("\n".join(md) + "\n")
    print(json.dumps({"figures": len(figs), "vector": sum(f.get("kind") == "vector" for f in figs),
                      "raster": sum(f.get("kind") == "raster" for f in figs),
                      "mixed": sum(f.get("kind") == "mixed" for f in figs), "tables": len(tabs),
                      "quotable_rows": sum(r["quotable"] for t in tabs for r in t["rows"]),
                      "rows": sum(len(t["rows"]) for t in tabs), "headings": len(heads)}))


if __name__ == "__main__":
    main()
