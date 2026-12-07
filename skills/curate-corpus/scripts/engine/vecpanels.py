"""Vector figure panels -> compact, model-readable summaries (code does all the geometry).

For each figure of the document map, panel regions are derived from the panel-letter positions; vec_fig.py runs
on each panel (in parallel); legend swatches are matched to their labels; curves are sampled at the x ticks and
half-ticks. The summary lists, per colour (legend label when found), bar tops, error bars, markers and curve values.
"""
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

try:
    import pymupdf
except ImportError:      # the [pdf] extra: needed to read figures, not to import the engine (its tests run without it)
    pymupdf = None

PY = sys.executable
VEC = str(Path(__file__).resolve().parent / "vec_fig.py")


def panel_regions(fig: dict) -> list[tuple[str, list[float]]]:
    x0, y0, x1, y1 = fig["region"]
    if fig.get("caption_at") and fig["caption_at"] > y1:      # the drawn region can stop above the last tick labels
        y1 = round(fig["caption_at"] - 0.005, 3)
    ps = fig.get("panels") or []
    if not ps:
        return [("", [x0, y0, x1, y1])]
    rows: list[list[dict]] = []
    for p in sorted(ps, key=lambda p: (p["at"][1], p["at"][0])):
        if rows and abs(rows[-1][0]["at"][1] - p["at"][1]) < 0.03:
            rows[-1].append(p)
        else:
            rows.append([p])
    out = []
    for ri, row in enumerate(rows):
        row.sort(key=lambda p: p["at"][0])
        ya = min(p["at"][1] for p in row) - 0.004
        yb = (min(p["at"][1] for p in rows[ri + 1]) - 0.004) if ri + 1 < len(rows) else y1
        for k, p in enumerate(row):
            xa = p["at"][0] - 0.012
            xb = (row[k + 1]["at"][0] - 0.004) if k + 1 < len(row) else x1
            out.append((p["panel"], [round(max(x0 - 0.01, xa), 3), round(ya, 3), round(min(xb, x1 + 0.01), 3), round(yb, 3)]))
    return out


def point_labels(pdf: str, page: int, region: list[float], axes: dict) -> list:
    """Short text labels inside the plot (Au, Cu(100)) placed in data units: the axes are calibrated on the tick
    labels' positions. [label, x of its left edge, y of its centre]."""
    import statistics
    pg = pymupdf.open(pdf)[page - 1]
    W, H = pg.rect.width, pg.rect.height
    R = pymupdf.Rect(region[0] * W, region[1] * H, region[2] * W, region[3] * H)
    nums, labs = [], []
    for b in pg.get_text("dict", clip=R)["blocks"]:
        for ln in b.get("lines", []):
            t = "".join(sp["text"] for sp in ln["spans"]).strip()
            bb = pymupdf.Rect(ln["bbox"])
            try:
                nums.append((float(t.replace("\u2212", "-")), bb))
            except ValueError:
                if t and any(c.isalpha() for c in t) and len(t) <= 12:
                    labs.append((t, bb))

    def fit(ticks, coord, group):
        best = []
        for v, bb in nums:
            if v not in ticks:
                continue
            row = [(w, b) for w, b in nums if w in ticks and abs(group(b) - group(bb)) < 3]
            if len({w for w, _ in row}) > len({w for w, _ in best}):
                best = row
        pts = {w: coord(b) for w, b in best}
        if len(pts) < 2:
            return None
        ws, cs = list(pts), list(pts.values())
        mc, mw = statistics.fmean(cs), statistics.fmean(ws)
        den = sum((c - mc) ** 2 for c in cs)
        if not den:
            return None
        a = sum((c - mc) * (w - mw) for c, w in zip(cs, ws)) / den
        return lambda c: mw + a * (c - mc)
    fx = fit(axes.get("x_ticks") or [], lambda b: (b.x0 + b.x1) / 2, lambda b: (b.y0 + b.y1) / 2)
    fy = fit(axes.get("y_ticks") or [], lambda b: (b.y0 + b.y1) / 2, lambda b: b.x1)
    if not fx or not fy or axes.get("x_log") or axes.get("y_log"):
        return []
    return [[t, float(f"{fx(bb.x0):.4g}"), float(f"{fy((bb.y0 + bb.y1) / 2):.4g}")] for t, bb in labs]


def axis_titles(pdf: str, page: int, region: list[float], axes: dict) -> dict:
    """The x title (words below the x tick labels, left to right) and the y title (words left of the y tick labels,
    bottom to top for rotated text), subscripts kept in place: {"x": "ΔE *NO3 (eV)", "y": "ΔE *N (eV)"}."""
    pg = pymupdf.open(pdf)[page - 1]
    W, H = pg.rect.width, pg.rect.height
    R = pymupdf.Rect(max(0, region[0] - 0.03) * W, region[1] * H, region[2] * W, min(1, region[3] + 0.03) * H)
    words = [(pymupdf.Rect(w[:4]), w[4]) for w in pg.get_text("words", clip=R)]

    def num(t):
        try:
            return float(t.replace("\u2212", "-"))
        except ValueError:
            return None
    xt, yt = set(axes.get("x_ticks") or []), set(axes.get("y_ticks") or [])
    xw = [b for b, t in words if num(t) in xt]
    yw = [b for b, t in words if num(t) in yt]
    text = [(b, t) for b, t in words if num(t) is None and not re.fullmatch(r"[a-z]", t)]
    out = {}
    if xw:
        base = max(b.y1 for b in xw)
        tw = sorted([(b, t) for b, t in text if base - 1 <= b.y0 <= base + 16
                     and min(x.x0 for x in xw) - 20 <= b.x0 <= max(x.x1 for x in xw) + 20], key=lambda bt: bt[0].x0)
        out["x"] = " ".join(t for _, t in tw)[:80]
    if yw:
        base = min(b.x0 for b in yw)
        tw = sorted([(b, t) for b, t in text if base - 16 <= b.x1 <= base + 1
                     and min(y.y0 for y in yw) - 20 <= b.y0 <= max(y.y1 for y in yw) + 20], key=lambda bt: -bt[0].y1)
        out["y"] = " ".join(t for _, t in tw)[:80]
    return out


def legend(pdf: str, page: int, region: list[float]) -> dict:
    """colour -> label: short coloured strokes or small filled shapes with a text span just right of them."""
    doc = pymupdf.open(pdf)
    pg = doc[page - 1]
    W, H = pg.rect.width, pg.rect.height
    R = pymupdf.Rect(region[0] * W, region[1] * H, region[2] * W, region[3] * H)
    spans = []
    for b in pg.get_text("dict", clip=R)["blocks"]:
        for ln in b.get("lines", []):
            t = " ".join(s["text"] for s in ln["spans"]).strip()
            if t and any(c.isalpha() for c in t):
                spans.append((pymupdf.Rect(ln["bbox"]), t))
    out = {}
    for dr in pg.get_drawings():
        r = dr["rect"]
        if not R.contains(r) or r.width > 30 or r.height > 12 or (r.width < 3 and r.height < 3):
            continue
        col = dr.get("color") or dr.get("fill")
        if not col:
            continue
        hexc = "#%02x%02x%02x" % tuple(int(round(c * 255)) for c in col[:3])
        if hexc == "#000000" or hexc in out:
            continue
        cy = (r.y0 + r.y1) / 2
        best = None
        for sr, t in spans:
            if 0 <= sr.x0 - r.x1 < 14 and sr.y0 - 3 <= cy <= sr.y1 + 3:
                if best is None or sr.x0 < best[0]:
                    best = (sr.x0, t)
        if best:
            out[hexc] = best[1][:40]
    return out


def _try(pdf, page, region, j):
    base = [PY, VEC, pdf, str(page), f"--region={','.join(map(str, region))}", "--json", str(j)]
    Path(j).unlink(missing_ok=True)
    r = subprocess.run(base, capture_output=True, text=True)
    try:                                       # the file holds the full result; stdout is cut for large panels
        res = json.loads(Path(j).read_text()) if Path(j).exists() else \
            json.loads(r.stdout.split(" ... (full output")[0]) if r.stdout.strip().startswith("{") else {}
    except ValueError:
        res = {}
    return base, res


def run_panel(pdf, page, fid, panel, region, outdir: Path) -> dict:
    j = outdir / f"{fid}{panel}.json"
    base, res = _try(pdf, page, region, j)
    if not res.get("ok") and res.get("kind") == "vector":
        # tick labels cut off: widen the panel downwards and to the left, then a little more
        for dx, dy in ((0.015, 0.02), (0.03, 0.035), (0.06, 0.035), (0.09, 0.0), (0.09, 0.04)):
            reg2 = [round(max(0, region[0] - dx), 3), region[1], region[2], round(min(1, region[3] + dy), 3)]
            b2, r2 = _try(pdf, page, reg2, j)
            if r2.get("ok"):
                base, res, region = b2, r2, reg2
                break
    if res.get("ok") and j.exists() and n_points(json.loads(j.read_text())) < 3:
        # a colour map's colorbar on the right can take the y calibration (fig1c: ticks 0-1.4 instead of -6..-1):
        # trim the right edge and keep the first trim that gives marker points
        for dx in (0.08, 0.1, 0.12):
            reg2 = [region[0], region[1], round(region[2] - dx * (region[2] - region[0]) / 0.45, 3), region[3]]
            j2 = outdir / f"{fid}{panel}.trim.json"
            b2, r2 = _try(pdf, page, reg2, j2)
            t2 = json.loads(j2.read_text()) if j2.exists() else {}
            j2.unlink(missing_ok=True)
            if t2.get("ok") and n_marks(t2) >= 3:
                j.write_text(json.dumps(t2))
                base, res, region = b2[:-1] + [str(j)], t2, reg2
                break
    if res.get("ok") and j.exists():
        res = json.loads(j.read_text())
        ax = res["axes"]
        xt = ax.get("x_ticks") or []
        if len(xt) >= 2 and any(s.get("curves") for s in res["series"].values()):
            xs = sorted(set(xt + [(a + b) / 2 for a, b in zip(xt, xt[1:])]))
            # a trace that ends on the last tick (a 12 h test read at 12 h) can stop a hair short of it in the
            # drawing: sample just inside both end ticks too, and file that reading under the tick
            eps = 1e-3 * (xt[-1] - xt[0])
            ends = {round(xt[0] + eps, 6): xt[0], round(xt[-1] - eps, 6): xt[-1]}
            r2 = subprocess.run(base + [f"--sample-x={','.join(f'{x:g}' for x in xs + list(ends))}"],
                                capture_output=True, text=True)
            if j.exists():
                res = json.loads(j.read_text())
                for ser in res["series"].values():
                    for c in ser.get("curves") or []:
                        at = c.get("at_x") or {}
                        for k in list(at):
                            tick = next((t for e, t in ends.items() if abs(float(k) - e) < 1e-9), None)
                            if tick is not None:
                                y = at.pop(k)
                                at.setdefault(str(float(tick)), y)
                        c["at_x"] = dict(sorted(at.items(), key=lambda kv: float(kv[0])))
    res.update(fig=fid, panel=panel, region=region, pdf_page=page)
    if res.get("ok"):
        try:
            res["legend"] = legend(pdf, page, region)
        except Exception:  # noqa: BLE001
            res["legend"] = {}
        try:
            res["axis_titles"] = axis_titles(pdf, page, region, res["axes"])
        except Exception:  # noqa: BLE001
            res["axis_titles"] = {}
        if n_marks(res) >= 3:
            try:
                res["labels"] = point_labels(pdf, page, region, res["axes"])
            except Exception:  # noqa: BLE001
                res["labels"] = []
    j.write_text(json.dumps(res, indent=1))
    return res


def r3(v):
    return float(f"{v:.5g}")      # 5 digits: two readings 0.05 apart (-337.09, -337.14) stay distinct


def summarize(res: dict, max_items: int = 40) -> str:
    """One panel in a few lines (numbers in data units)."""
    head = f"### {res['fig']}{res['panel']} (PDF p. {res['pdf_page']}, region {res['region']})"
    if not res.get("ok") or not res.get("series"):
        return head + f"\n not extractable: {res.get('kind', '?')} ({res.get('why', '')})"
    ax = res["axes"]
    at = res.get("axis_titles") or {}
    lines = [head, f" axes: x ticks {ax.get('x_ticks')}{' log' if ax.get('x_log') else ''}"
                   + (f" (x title: {at['x']})" if at.get("x") else "")
                   + f"; y ticks {ax.get('y_ticks')}{' log' if ax.get('y_log') else ''}"
                   + (f" (y title: {at['y']})" if at.get("y") else "")]
    leg = res.get("legend") or {}
    contour = sum(1 for c, s in res["series"].items() if c not in leg and c != "#000000" and s.get("curves")) > 10
    if contour:
        lines.append(" (colour map: contour levels and colour-bar swatches omitted. The black symbols are the data: their y is"
                     " the y-axis quantity and their x the x-axis quantity, never the colour-bar quantity)")
    for col, s in res["series"].items():
        if leg and col not in leg and col != "#000000" and set(s) <= {"markers"}:
            continue                                  # gradient shading of legend-coloured markers
        if contour and col not in leg and col != "#000000":
            continue
        name = f"{col}" + (f" (legend: {leg[col]})" if col in leg else "")
        parts = []
        if s.get("hsegs"):
            parts.append("hsegs [x,y,w]: " + json.dumps([[r3(a), r3(b), r3(c)] for a, b, c in s["hsegs"][:max_items]]))
        if s.get("vsegs"):
            parts.append("vsegs [x,ylo,yhi]: " + json.dumps([[r3(a), r3(b), r3(c)] for a, b, c in s["vsegs"][:max_items]]))
        if s.get("markers"):
            pts = points(res, col, "markers")
            parts.append(f"markers ({len(pts)}) [x,y" + (",label]: " if res.get("labels") else "]: ")
                         + json.dumps([[r3(a), r3(b)] + ([t] if res.get("labels") else []) for a, b, t in pts[:max_items]]))
        if s.get("rects"):
            # a rect only a few % of the y range tall is a square marker symbol, not a bar: give its centre
            yt = ax.get("y_ticks") or [0, 1]
            span = abs(yt[-1] - yt[0]) or 1
            sq = [r for r in s["rects"] if abs(r[1] - r[2]) < 0.06 * span and not ax.get("y_log")]
            bars = [r for r in s["rects"] if r not in sq]
            if sq:
                pts = points(res, col, "squares")
                parts.append(f"square markers ({len(pts)}) [x,y" + (",label]: " if res.get("labels") else "]: ")
                             + json.dumps([[r3(a), r3(b)] + ([t] if res.get("labels") else []) for a, b, t in pts[:max_items]]))
            if bars:
                parts.append("rects [x,ytop,ybot]: " + json.dumps([[r3(a), r3(b), r3(c)] for a, b, c in bars[:max_items]]))
        curves = merged_curves(res, col)
        for ci, c in enumerate(curves[:6], 1):
            tag = f"curve {ci} " if len(curves) > 1 else "curve "
            if c.get("at_x"):
                parts.append(f"{tag}x {c['x_range']}: y at x " + json.dumps({k: r3(v) for k, v in c["at_x"].items()}))
            else:
                parts.append(f"{tag}x {c['x_range']}: points " + json.dumps([[r3(a), r3(b)] for a, b in c.get("points", [])]))
        lines.append(f" {name}: " + "; ".join(parts))
    if n_marks(res) >= 3 and at.get("y"):
        lines.append(f" -> the symbols' value (var=) is the y title's quantity, {at['y']}"
                     + (f"; their x (xvar=) is the x title's quantity, {at['x']}" if at.get("x") else "")
                     + ". Use these over any other quantity the plan names for this panel.")
    return "\n".join(lines)


def extract(doc_map: dict, pdfs: dict, outdir: Path, figs=None, workers: int = 8) -> list[dict]:
    """Run every panel of every vector/mixed figure (or of `figs`). pdfs: {"article": path, "si": path}."""
    outdir.mkdir(parents=True, exist_ok=True)
    jobs = []
    for f in doc_map["figures"]:
        if f["kind"] not in ("vector", "mixed") or (figs and f["id"] not in figs):
            continue
        si = str(f["page"]).startswith("S")
        page = int(str(f["page"]).lstrip("S"))
        pdf = pdfs["si" if si else "article"]
        for panel, reg in panel_regions(f):
            jobs.append((pdf, page, f["id"], panel, reg, outdir))
    with ThreadPoolExecutor(workers) as ex:
        return list(ex.map(lambda a: run_panel(*a), jobs))


def _symbols(res: dict, colour: str, kind: str) -> list:
    s = (res.get("series") or {}).get(colour) or {}
    yt = (res.get("axes") or {}).get("y_ticks") or [0, 1]
    ys = abs(yt[-1] - yt[0]) or 1
    if kind == "squares":
        pts = [(r[0], (r[1] + r[2]) / 2) for r in s.get("rects") or [] if abs(r[1] - r[2]) < 0.06 * ys]
    else:
        pts = [tuple(m) for m in s.get("markers") or []]
    seen, out = set(), []
    for x, y in pts:
        if (round(x, 4), round(y, 4)) not in seen:      # a marker drawn twice (fill + outline)
            seen.add((round(x, 4), round(y, 4)))
            out.append((x, y))
    return out


def label_map(res: dict) -> dict:
    """(x, y) of each symbol -> its printed label: one label per symbol, best pairs first (label just right of the
    symbol, within 8 % of the x span and 5 % of the y span)."""
    yt = (res.get("axes") or {}).get("y_ticks") or [0, 1]
    xt = (res.get("axes") or {}).get("x_ticks") or [0, 1]
    ys, xs = abs(yt[-1] - yt[0]) or 1, abs(xt[-1] - xt[0]) or 1
    syms = [p for c in (res.get("series") or {}) for k in ("markers", "squares") for p in _symbols(res, c, k)]
    pairs = []
    for i, (x, y) in enumerate(syms):
        for j, (t, lx, ly) in enumerate(res.get("labels") or []):
            dx, dy = (lx - x) / xs, abs(ly - y) / ys
            if -0.01 <= dx <= 0.08 and dy <= 0.05:
                pairs.append((dx + 2 * dy, i, j, t))
    out, used_s, used_l = {}, set(), set()
    for _, i, j, t in sorted(pairs):
        if i not in used_s and j not in used_l:
            used_s.add(i), used_l.add(j)
            out[(round(syms[i][0], 4), round(syms[i][1], 4))] = t
    return out


def merged_curves(res: dict, colour: str) -> list:
    """The curves of one colour, with pieces of one line that abut (one ends where the next starts) joined into one
    curve with one y-at-x map: a reading held by a short first piece (fig5g's t = 0) is not lost."""
    ax = res.get("axes") or {}
    xt = ax.get("x_ticks") or [0, 1]
    xspan = abs(xt[-1] - xt[0]) or 1
    out = []
    for c in ((res.get("series") or {}).get(colour) or {}).get("curves", []):
        prev = out[-1] if out else None
        if (prev and prev.get("at_x") and c.get("at_x") and prev.get("x_range") and c.get("x_range")
                and abs(prev["x_range"][1] - c["x_range"][0]) < 0.01 * xspan):
            prev["x_range"] = [prev["x_range"][0], c["x_range"][1]]
            prev["at_x"] = {**prev["at_x"], **c["at_x"]}
        else:
            out.append({**c, "at_x": dict(c["at_x"])} if c.get("at_x") else dict(c))
    return out


def points(res: dict, colour: str, kind: str) -> list:
    """[(x, y, label)] for the marker ('markers') or square-marker ('squares') symbols of one colour."""
    lm = label_map(res) if res.get("labels") else {}
    return [(x, y, lm.get((round(x, 4), round(y, 4)), "")) for x, y in _symbols(res, colour, kind)]


def n_marks(res: dict) -> int:
    """Marker and square-marker symbols (not curves, not bars)."""
    yt = (res.get("axes") or {}).get("y_ticks") or [0, 1]
    span = abs(yt[-1] - yt[0]) or 1
    return sum(len(s.get("markers") or []) + sum(1 for r in s.get("rects") or [] if abs(r[1] - r[2]) < 0.06 * span)
               for s in (res.get("series") or {}).values())


def n_points(res: dict) -> int:
    n = 0
    for ser in (res.get("series") or {}).values():
        for k, x in ser.items():
            if k == "curves":
                n += sum(len(c.get("at_x") or {}) for c in x)
            elif isinstance(x, list):
                n += len(x)
    return n


def extractable(res: dict) -> bool:
    """Vector data good enough to transcribe: at least 3 readable points (a panel whose markers are text or an image
    yields 0-2 stray segments; those panels go to the raster reader)."""
    if not (res.get("ok") and res.get("series")) or n_points(res) < 3:
        return False
    # every legend entry needs data beyond its own legend stroke (S25: the Pd curve is not in the drawing data);
    # otherwise the panel goes to the raster reader, which sees all series
    for col in (res.get("legend") or {}):
        s = res["series"].get(col) or {}
        data = sum(len(c.get("at_x") or {}) + len(c.get("points") or []) for c in s.get("curves") or []) \
            + len(s.get("markers") or []) + max(0, len(s.get("hsegs") or []) - 1) + len(s.get("rects") or []) \
            + len(s.get("vsegs") or [])
        if data == 0:
            return False
    return True
