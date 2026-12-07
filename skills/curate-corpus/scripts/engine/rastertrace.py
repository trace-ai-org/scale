"""Snap eye-read trace readings to the drawn curve (raster figures).

A vision worker reads a CA or LSV trace by eye: it knows which curve is which (legend, colour, panel letter) but
its numbers carry a reading error of several pixels, often a shared bias. Code measures where the curve is drawn:

  1. plot frames: long dark horizontal/vertical lines (box or L axes);
  2. axis calibration: the numeric tick labels (tesseract) left of and below each frame, a robust linear fit
     (value -> pixel), accepted only when >= 3 labels fit within 2 px;
  3. panels: the frames in reading order (row-major) are the figure's panel letters a, b, c, ... when the counts
     agree; otherwise each panel takes the frame whose calibrated axes hold its readings (fit_frames); confirmed by
     the readings themselves (most readings must find a curve near them);
  4. per reading (a row with numeric x on a calibrated panel): the ink in the column at x is split into thin runs
     (lines and markers, not bar bodies); the run nearest the read value, of the colour the series uses at most of
     its points, is the curve; the reading becomes the run's centre, uncertainty = max(1 px, half the run's
     thickness) in axis units. A reading with no such run within tolerance, or with two runs of the series colour
     equally near (a crossing), keeps its eye-read value.

Only the value (y) is replaced; x stays the grid the worker read at.
"""
import re
import shlex
import subprocess
from pathlib import Path

import numpy as np

import env

UPSCALE = 3
DEBUG = False
TESS = env.tesseract()          # None: no OCR, calibration fails and eye values are kept


def load(png):
    import pymupdf
    pm = pymupdf.Pixmap(str(png))
    if pm.alpha:
        pm = pymupdf.Pixmap(pm, 0)
    a = np.frombuffer(pm.samples, dtype=np.uint8).reshape(pm.height, pm.width, pm.n)[..., :3]
    return a.astype(int)


def _runs(mask1d, minlen):
    out, start = [], None
    for i, v in enumerate(list(mask1d) + [False]):
        if v and start is None:
            start = i
        elif not v and start is not None:
            if i - start >= minlen:
                out.append((start, i - 1))
            start = None
    return out


def frames(a, minlen=150):
    """Plot boxes (left, right, top, bottom) from long dark lines: a horizontal axis line whose left end meets a
    vertical line (the y axis) that spans above it."""
    dark = a.max(axis=2) < 110
    H, W = dark.shape
    hl = []                                   # (y, x0, x1)
    for y in range(H):
        for x0, x1 in _runs(dark[y], minlen):
            hl.append((y, x0, x1))
    vl = []                                   # (x, y0, y1)
    for x in range(W):
        for y0, y1 in _runs(dark[:, x], minlen):
            vl.append((x, y0, y1))
    out = []
    for y, x0, x1 in hl:
        for x, y0, y1 in vl:
            if abs(x - x0) <= 12 and y0 < y - minlen // 2 and abs(y1 - y) <= 12:   # tick marks may stick out
                out.append((x, x1, y0, y))
    # one frame per axis pair: the tallest of those sharing the left and bottom lines (a curve crossing the y axis
    # breaks its line into shorter runs)
    res = []
    for f in sorted(out, key=lambda f: f[3] - f[2], reverse=True):
        if not any(abs(f[0] - g[0]) <= 8 and abs(f[3] - g[3]) <= 8 for g in res):
            res.append(f)
    return res


def ocr_numbers(png, psm="11"):
    """Numeric words with boxes: [(value, x0, y0, x1, y1, text)]."""
    r = subprocess.run([TESS, str(png), "-", "--psm", psm, "-c", "tessedit_char_whitelist=-.0123456789\u2212",
                        "tsv"], capture_output=True, text=True)
    out = []
    for ln in r.stdout.splitlines()[1:]:
        p = ln.split("\t")
        if len(p) < 12 or not p[11].strip():
            continue
        t = p[11].strip().replace("−", "-").replace("–", "-").replace("O", "0").replace("o", "0")
        m = re.fullmatch(r"[-]?\d+(?:[.,]\d+)?", t)
        if not m or re.match(r"-?0\d", t):          # "00", "05": a misread, never a tick label
            continue
        x, y, w, h = map(int, p[6:10])
        out.append((float(t.replace(",", ".")), x, y, x + w, y + h, t))
    return out


def ocr_many(jobs):
    """ocr_numbers on several (png, psm) at once: each call is a process of its own, so they run side by side."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(min(8, max(1, len(jobs)))) as ex:
        return list(ex.map(lambda j: ocr_numbers(j[0], psm=j[1]), jobs))


def _fit(pts, signs=(1,)):
    """Robust value->pixel line through (value, pixel) points: the pair-model with most inliers (<= 2 px).
    -> (a, b, inliers) with pixel = a + b * value, or None."""
    best = None
    for sg in signs:
        P = [(sg * v if sg < 0 and v > 0 else v, p) for v, p in pts]
        for i in range(len(P)):
            for j in range(i + 1, len(P)):
                (v1, p1), (v2, p2) = P[i], P[j]
                if v1 == v2:
                    continue
                b = (p2 - p1) / (v2 - v1)
                a = p1 - b * v1
                inl = [(v, p) for v, p in P if abs(a + b * v - p) <= 2.0]
                if best is None or len(inl) > len(best[2]):
                    best = (a, b, inl)
    if not best or len(best[2]) < 3:
        return None
    V = np.array([v for v, _ in best[2]]); Pp = np.array([p for _, p in best[2]])
    b, a = np.polyfit(V, Pp, 1)
    return a, b, best[2]


def _crop_png(a, x0, y0, x1, y1, path):
    import pymupdf
    H, W, _ = a.shape
    x0, y0, x1, y1 = max(0, int(x0)), max(0, int(y0)), min(W, int(x1)), min(H, int(y1))
    sub = a[y0:y1, x0:x1]
    ink = sub.max(axis=2) < 140                      # dark text only: coloured curves and grey grid drop out
    k = UPSCALE
    img = np.where(np.repeat(np.repeat(ink, k, 0), k, 1), 0, 255).astype(np.uint8)
    img = np.pad(img, 20, constant_values=255)
    rgb = np.ascontiguousarray(np.stack([img] * 3, axis=2))
    pm = pymupdf.Pixmap(pymupdf.csRGB, rgb.shape[1], rgb.shape[0], rgb.tobytes(), False)
    pm.save(str(path))
    return x0, y0


def _ticks(a, frame, ax):
    """Pixel centres of the tick marks on the left (y) or bottom (x) axis line: short dark runs that leave the
    line outwards or inwards (2-7 px from it)."""
    L, R, T, B = frame
    dark = a.max(axis=2) < 110
    H, W = dark.shape
    hits = []
    if ax == "y":
        for y in range(max(0, T - 3), min(H, B + 4)):
            out = dark[y, max(0, L - 7):L - 2].all() if L - 7 >= 0 else False
            inn = dark[y, L + 3:L + 8].all()
            if out or inn:
                hits.append(y)
    else:
        for x in range(max(0, L - 3), min(W, R + 4)):
            out = dark[B + 3:B + 8, x].all() if B + 8 <= H else False
            inn = dark[B - 7:B - 2, x].all()
            if out or inn:
                hits.append(x)
    cen, grp = [], []
    for h in hits:
        if grp and h - grp[-1] > 1:
            cen.append(sum(grp) / len(grp)); grp = []
        grp.append(h)
    if grp:
        cen.append(sum(grp) / len(grp))
    return cen


def _label_band(a, box, ax):
    """Trim a label strip to the tick labels next to the axis: from the axis side outwards, stop at the first
    blank gap (>= 6 px) after ink, so the axis title beyond it is left out."""
    x0, y0, x1, y1 = (max(0, int(v)) for v in box)
    ink = a[y0:y1, x0:x1].max(axis=2) < 140
    prof = ink.any(axis=0) if ax == "y" else ink.any(axis=1)
    idx = list(range(len(prof)))[::-1] if ax == "y" else list(range(len(prof)))
    seen, gap, end, first = False, 0, None, None
    for n, i in enumerate(idx):
        if prof[i]:
            seen, gap = True, 0
            first = n if first is None else first
        elif seen:
            gap += 1
            if gap >= 8 and n - first >= 28:    # labels are wider than a glyph gap: keep at least ~28 px
                end = i
                break
    if end is None:
        return (x0, y0, x1, y1)
    return (x0 + end, y0, x1, y1) if ax == "y" else (x0, y0, x1, y0 + end)


def _ylabels_by_row(a, frame, tmp):
    """Y tick labels one by one: their rows from the ink just left of the axis, each read on its own (psm 7) from
    a crop trimmed at the first blank gap away from the axis. -> [(value, y_centre, text)]"""
    global UPSCALE
    L, R, T, B = frame
    y0, y1 = max(0, T - 15), min(a.shape[0], B + 15)
    ink = a[y0:y1, max(0, L - 50):L - 8].max(axis=2) < 140
    rows = ink.any(axis=1)
    out, jobs = [], []
    for r0, r1 in _runs(rows, 5):
        if r1 - r0 > 45:
            continue
        top, bot = y0 + r0, y0 + r1
        band = _label_band(a, (L - 110, top - 2, L - 8, bot + 3), "y")
        for k in (3, 4):
            UPSCALE = k
            png = Path(tmp) / f"yl_{L}_{top}_{k}.png"
            _crop_png(a, *band, png)
            jobs.append(((top + bot) / 2, png))
    for (yc, _), words in zip(jobs, ocr_many([(png, "7") for _, png in jobs])):
        out += [(v, yc, t) for v, *_rest, t in words]
    return out


def calibrate(a, frame, tmp):
    """Axis maps for one frame from its tick labels, read (tesseract, several passes pooled) in strips left of and
    below the frame that stop short of the tick marks. -> {'y': (a, b), 'x': (a, b)} (pixel = a + b*value)."""
    global UPSCALE
    L, R, T, B = frame
    out = {}
    for ax, box in (("y", (L - 110, T - 15, L - 8, B + 15)), ("x", (L - 30, B + 8, R + 30, B + 50))):
        box = _label_band(a, box, ax)
        lab, crops = [], []
        for k in (3, 4):
            UPSCALE = k
            png = Path(tmp) / f"ax_{ax}_{L}_{T}_{k}.png"
            ox, oy = _crop_png(a, *box, png)
            crops += [(k, ox, oy, png, psm) for psm in ("6", "11")]
        for (k, ox, oy, _, _), words in zip(crops, ocr_many([(png, psm) for *_, png, psm in crops])):
            lab += [(v, (y0 + y1) / 2 / k - 20 / k + oy if ax == "y" else (x0 + x1) / 2 / k - 20 / k + ox, t)
                    for v, x0, y0, x1, y1, t in words]
        if ax == "y":
            lab += _ylabels_by_row(a, frame, tmp)
        # one label per position: the reading most passes agree on
        groups = []
        for v, p, t in sorted(lab, key=lambda z: z[1]):
            if groups and abs(groups[-1][-1][1] - p) <= 6:
                groups[-1].append((v, p, t))
            else:
                groups.append([(v, p, t)])
        pts, neg = [], False
        for g in groups:
            vs = [v for v, _, _ in g]
            v = max(set(vs), key=vs.count)
            pts.append((v, sum(p for _, p, _ in g) / len(g)))
            neg |= any(x < 0 for x in vs)
        ticks = _ticks(a, frame, ax)
        if ticks:                             # a label's centre sits a few px off its tick: use the tick
            pts = [(v, min(ticks, key=lambda t: abs(t - p))) if min(abs(t - p) for t in ticks) <= 9 else (v, p)
                   for v, p in pts]
        if DEBUG:
            print("calib", ax, frame, [(v, round(p, 1)) for v, p in pts], "ticks", ticks)
        f = _fit(pts, signs=(1, -1))
        if neg:                               # some minus signs lost: fit the magnitudes, all on the negative side
            g = _fit([(-abs(v), p) for v, p in pts])
            if g and (not f or len(g[2]) > len(f[2])):
                f = g
        if not f and ticks:
            f = _two_label_fit(pts, ticks)
        if f:
            out[ax] = f[:2]
            out[ax + "_labels"] = len(f[2])
    return out


def _two_label_fit(pts, ticks):
    """Two labels on two ticks of an evenly spaced tick row: the line through them, accepted only when it puts a
    round value (a multiple of the label step) on every tick between and around them."""
    on = {}
    for v, p in pts:
        t = min(ticks, key=lambda t: abs(t - p))
        if abs(t - p) <= 3:
            on.setdefault(t, []).append(v)
    on = {t: max(set(vs), key=vs.count) for t, vs in on.items()}
    best = None
    for (t1, v1), (t2, v2) in ((x, y) for x in on.items() for y in on.items() if x[0] < y[0] and x[1] != y[1]):
        b = (t2 - t1) / (v2 - v1)
        a = t1 - b * v1
        span = sorted(t for t in ticks if t1 - 1 <= t <= t2 + 1)
        steps = [round(q - p, 1) for p, q in zip(span, span[1:])]
        if not steps or max(steps) - min(steps) > 2:
            continue                                   # uneven ticks (minor ticks or a stray mark): no guess
        dv = abs(steps[0] / b)
        mant = dv / 10 ** np.floor(np.log10(dv))
        if not any(abs(mant - m) < 0.02 for m in (1, 2, 2.5, 5, 10)):
            continue                                   # tick steps are 1, 2, 2.5 or 5 x 10^n
        vals = [(t - a) / b for t in span]
        agree = sum(1 for t, v in on.items() if abs((t - a) / b - v) <= 0.02 * dv)
        if all(abs(v / dv - round(v / dv)) < 0.05 for v in vals):
            if best is None or (agree, t2 - t1) > best[3]:
                best = (a, b, [(v1, t1), (v2, t2)], (agree, t2 - t1))
    return best[:3] if best else None


def _colour(px):
    """Colour class of a pixel by hue, so a curve's anti-aliased tint falls in the class of its core:
    'k' (dark), None (white/grey), else which channels stand out after removing the grey part."""
    r, g, b = (int(x) for x in px)
    m, M = min(r, g, b), max(r, g, b)
    if M < 90:
        return "k"
    if M - m < 40:
        return "g" if M <= 215 else None      # a mid-grey curve; near-white is background
    d = M - m
    return (int(r - m > 0.5 * d), int(g - m > 0.5 * d), int(b - m > 0.5 * d))


def column_runs(a, x, top, bottom, halfw=2, maxthick=14):
    """Thin ink runs in the column band at pixel x: [(ycentre, halfthick_px, colour)]."""
    H, W, _ = a.shape
    xs = range(max(0, x - halfw), min(W, x + halfw + 1))
    ys = range(int(top) + 3, int(bottom) - 2)
    cols = []
    for y in ys:
        cs = [_colour(tuple(a[y, xx])) for xx in xs]
        cs = [c for c in cs if c is not None]
        cols.append(max(set(cs), key=cs.count) if cs else None)
    out, i = [], 0
    while i < len(cols):
        if cols[i] is None:
            i += 1
            continue
        j = i
        while j + 1 < len(cols) and cols[j + 1] == cols[i]:
            j += 1
        if j - i + 1 <= maxthick:
            out.append(((ys[i] + ys[j]) / 2, (j - i + 1) / 2, cols[i]))
        i = j + 1
    return out


def _toks(st):
    try:
        return shlex.split(st)
    except ValueError:
        return None


def plausible_x(xs_px, L, R):
    """Readings at >= 5 distinct x that land within a quarter of the frame width point to a wrong axis fit (an OCR
    misread label): a trace read across its axis spans much of the frame."""
    return len(set(round(q) for q in xs_px)) < 5 or max(xs_px) - min(xs_px) >= 0.25 * (R - L)


def fit_frames(parsed, letters, allp, fr, cal):
    """Panel -> frame when the frame count differs from the panel count (an inset, a merged axis pair, a panel drawn
    without a box): a frame fits a panel when its calibrated axes put every reading's x and most of its values inside
    the frame. A panel fitting one frame takes it; one fitting several takes the candidate nearest its place in reading
    order. Each frame serves one panel."""
    fits = {}
    for p in letters:
        rows = [r for r in parsed if r["panel"] == p]
        cand = []
        for k, (f, c) in enumerate(zip(fr, cal)):
            if "x" not in c or "y" not in c:
                continue
            L, R, T, B = f
            (ax, bx), (ay, by) = c["x"], c["y"]
            for sc in (1.0, 1 / 60, 60.0, 1e-3, 1e3):
                pxs = [ax + bx * r["x"] * sc for r in rows]
                if all(L - 3 <= q <= R + 3 for q in pxs) and plausible_x(pxs, L, R):
                    inside = sum(1 for r in rows if T - 3 <= ay + by * r["val"] <= B + 3)
                    if inside >= 0.8 * len(rows):
                        cand.append(k)
                    break
        fits[p] = cand
    fmap, used = {}, set()
    for p in sorted(letters, key=lambda q: len(fits[q])):
        cand = [k for k in fits[p] if k not in used]
        if not cand:
            continue
        want = allp.index(p) * (len(fr) - 1) / max(len(allp) - 1, 1) if p in allp else 0
        k = min(cand, key=lambda k: abs(k - want))
        fmap[p] = k
        used.add(k)
    return fmap


def snap_rows(text, png, panels_in_job, log=None):
    """Rows text -> (rows text with trace readings snapped to the drawn curve, report)."""
    a = load(png)
    fr = frames(a)
    fr = sorted(fr, key=lambda f: (round(f[2] / 40), f[0]))          # reading order (rows, then left to right)
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        cal = [calibrate(a, f, tmp) for f in fr]
    rep = {"frames": len(fr), "calibrated": sum(1 for c in cal if "x" in c and "y" in c), "snapped": 0, "kept": 0,
           "panels": {}}
    # panel letters of this figure in reading order
    lines = text.splitlines()
    parsed, panel, dflt = [], None, {}
    for i, ln in enumerate(lines):
        st = ln.strip()
        if st.startswith("panel "):
            m = re.match(r"^panel\s+fig(?:S)?\d+([a-z]?)", st)
            panel, dflt = (m.group(1) if m else None), {}
            continue
        if not st or st.startswith(("#", "gap ", "variable ")):
            continue
        t = _toks(st)
        if not t:
            continue
        if t[0] == "defaults":
            for kv in t[1:]:
                k, s, v = kv.partition("=")
                if s:
                    dflt[k] = v
            continue
        if len(t) < 3:
            continue
        try:
            val, unc = float(t[1]), float(t[2])
        except ValueError:
            continue
        kv = dict(x.partition("=")[::2] for x in t[3:] if "=" in x)
        try:
            x = float(kv.get("x"))
        except (TypeError, ValueError):
            continue
        parsed.append({"i": i, "panel": panel, "rec": t[0], "target": {**dflt, **kv}.get("target", ""), "x": x,
                       "val": val, "unc": unc, "toks": t})
    letters = sorted({p["panel"] for p in parsed if p["panel"] is not None})
    allp = sorted(set(panels_in_job)) if panels_in_job else letters
    if not parsed:
        rep["skip"] = f"{len(fr)} frames for panels {allp}"
        return text, rep
    if len(allp) == len(fr):
        fmap = {p: k for k, p in enumerate(allp)}
    else:
        fmap = fit_frames(parsed, letters, allp, fr, cal)
        rep["mapped_by_axes"] = {p: k for p, k in fmap.items()}
        if not fmap:
            rep["skip"] = f"{len(fr)} frames for panels {allp}, none placed by its axes"
            return text, rep

    def axis_scale(c, x_is_min_of_h=False):
        return c

    for p in letters:
        k = fmap.get(p)
        if k is None or "x" not in cal[k] or "y" not in cal[k]:
            rep["panels"][p] = "no calibration"
            continue
        (ax, bx), (ay, by) = cal[k]["x"], cal[k]["y"]
        L, R, T, B = fr[k]
        rows = [r for r in parsed if r["panel"] == p]
        # x in the worker's units may be minutes on an hour axis: pick the scale that puts the grid in the frame
        xs = [r["x"] for r in rows]
        scale = 1.0
        for sc in (1.0, 1 / 60, 60.0, 1e-3, 1e3):
            px = [ax + bx * x * sc for x in xs]
            if all(L - 3 <= q <= R + 3 for q in px):
                scale = sc
                break
        else:
            rep["panels"][p] = "x outside frame"
            continue
        if len(set(xs)) >= 5 and not plausible_x([ax + bx * x * scale for x in xs], L, R):
            rep["panels"][p] = "x calibration implausible"
            continue
        res = abs(1 / by)                              # one pixel in axis units
        span = abs((B - T) / by)

        def band(r):
            """Pixels in the column band at the reading's x, within the search window around the eye value,
            grouped by colour: {colour: [y, ...]}."""
            xp = int(round(ax + bx * r["x"] * scale))
            xp = min(max(xp, L + 4), R - 6)
            tol = max(3 * r["unc"], 0.06 * span)
            y_eye = ay + by * r["val"]
            lo, hi = sorted((ay + by * (r["val"] - tol), ay + by * (r["val"] + tol)))
            lo, hi = max(int(lo), T + 4), min(int(hi) + 1, B - 3)
            out = {}
            for y in range(lo, hi):
                for xx in range(xp - 2, xp + 3):
                    c = _colour(tuple(a[y, xx]))
                    if c is not None:
                        out.setdefault(c, []).append(y)
            return out, y_eye

        def cluster(ys, y_eye):
            """The pixel cluster (gaps <= 6 px join) nearest the eye value -> (ys, ambiguous)."""
            ys = sorted(ys)
            cl = [[ys[0]]]
            for y in ys[1:]:
                if y - cl[-1][-1] <= 6:
                    cl[-1].append(y)
                else:
                    cl.append([y])
            cl = [c for c in cl if len(c) >= 3]
            if not cl:
                return None, False
            cl.sort(key=lambda c: abs(np.mean(c) - y_eye))
            amb = len(cl) > 1 and len(cl[1]) >= 0.5 * len(cl[0]) and \
                abs(abs(np.mean(cl[1]) - y_eye) - abs(np.mean(cl[0]) - y_eye)) < 4
            return cl[0], amb

        bands = {id(r): band(r) for r in rows}
        series = {}
        for r in rows:
            series.setdefault((r["rec"], r["target"]), []).append(r)
        nsn = 0
        allvotes = {}
        for key, rs in series.items():
            # the series colour: at most of its readings, the colour drawn nearest the eye value
            votes = []
            for r in rs:
                bd, y_eye = bands[id(r)]
                best = None
                for c, ys in bd.items():
                    if c == "k" and len(bd) > 1 and len(ys) > 40:
                        continue                     # a black text/frame block inside the window
                    d = min(abs(y - y_eye) for y in ys)
                    if len(ys) >= 3 and (best is None or d < best[0]):
                        best = (d, c)
                if best:
                    votes.append(best[1])
            allvotes[key] = votes
            if DEBUG:
                print("votes", p, key, votes)
        # one colour per curve: series of one quantity (same target) get distinct colours, the clearest vote first
        def strength(k):
            v = allvotes[k]
            return max(v.count(c) for c in set(v)) / len(series[k]) if v else 0
        colours, taken = {}, {}
        for key in sorted(series, key=strength, reverse=True):
            rs, used = series[key], taken.setdefault(key[1], set())
            votes = [c for c in allvotes[key] if c not in used]
            if len(votes) < max(2, (len(rs) + 2) // 3):
                continue
            colour = max(set(votes), key=votes.count)
            if votes.count(colour) < 0.6 * len(votes):
                # a split vote (an eye read off the curve lands nearer an edge tint of another line): accept the
                # plurality when it is a clear one and that colour is drawn in the window of nearly every reading
                pres = sum(1 for r in rs if len(bands[id(r)][0].get(colour, [])) >= 3)
                if not (votes.count(colour) > 0.5 * len(votes) and pres >= 0.8 * len(rs)):
                    continue
            colours[key] = colour
            used.add(colour)
        for key, rs in series.items():
            colour = colours.get(key)
            if colour is None:
                rep["kept"] += len(rs)
                continue
            for r in rs:
                bd, y_eye = bands[id(r)]
                ys = bd.get(colour)
                cl, amb = cluster(ys, y_eye) if ys else (None, False)
                if cl is None or amb or len(set(cl)) > 25:     # a bar body, not a curve
                    rep["kept"] += 1
                    continue
                yc = float(np.mean(cl))
                v = (yc - ay) / by
                q = np.percentile(cl, [25, 75])
                u = max(res, (q[1] - q[0]) / 2 * res)
                dec = max(0, 1 - int(np.floor(np.log10(res))))
                t = list(r["toks"])
                t[1], t[2] = f"{v:.{dec}f}", f"{u:.{dec}f}"
                rest = [x if " " not in x else f'{x.partition("=")[0]}="{x.partition("=")[2]}"' for x in t[3:]]
                nt = [x for x in rest if x.startswith("note=")]
                rest = [x for x in rest if not x.startswith("note=")]
                note = (nt[0][5:].strip('"') + "; " if nt else "") + \
                    f"value measured on the drawn curve (eye read {r['toks'][1]})"
                lines[r["i"]] = " ".join(t[:3] + rest + [f'note="{note}"'])
                nsn += 1
        # bar charts: series no curve colour fits. Bars of one quantity (target) share a colour across categories;
        # a bar's value is the top of its filled block standing on the zero line.
        nbar = 0
        y0 = ay                                          # pixel of value 0
        xsv = sorted({r["x"] for r in rows})
        step = min((b - a_) for a_, b in zip(xsv, xsv[1:])) if len(xsv) > 1 else None
        if step and T + 3 < y0 <= B + 3:
            half = int(abs(bx * step * scale) * 0.48)
            def bars(r):
                """{colour: [(top_px, x0, x1)]} filled blocks on the zero line in the category window at x."""
                xc = int(round(ax + bx * r["x"] * scale))
                cols = {}
                for xx in range(max(L + 2, xc - half), min(R - 2, xc + half + 1)):
                    c0, h = None, 0
                    for y in range(int(y0) - 2, T + 2, -1):
                        c = _colour(tuple(a[y, xx]))
                        if c is None or c == "k" or (c0 is not None and c != c0):
                            break
                        c0, h = c, h + 1
                    if c0 is not None and h >= 2:
                        cols.setdefault(c0, []).append((xx, int(y0) - 2 - h + 1))
                out = {}
                for c, lst in cols.items():
                    grp = [[lst[0]]]
                    for q in lst[1:]:
                        (grp[-1].append(q) if q[0] - grp[-1][-1][0] <= 1 else grp.append([q]))
                    for g in grp:
                        if len(g) >= 5:                  # a bar is several px wide
                            tops = sorted(t for _, t in g)
                            core = tops[len(tops) // 4: len(tops) - len(tops) // 4] or tops
                            out.setdefault(c, []).append((float(np.median(core)), g[0][0], g[-1][0],
                                                          (core[-1] - core[0]) / 2))
                return out
            pend = [r for k, rs in series.items() if k not in colours for r in rs]
            bb = {id(r): bars(r) for r in pend}
            bytarget = {}
            for r in pend:
                bytarget.setdefault(r["target"], []).append(r)
            tcol, used = {}, set()
            votes_t = {}
            for tg, rs in bytarget.items():
                v = []
                for r in rs:
                    tol = max(3 * r["unc"], 0.04 * span)
                    near = [(abs((t - ay) / by - r["val"]), c) for c, blocks in bb[id(r)].items()
                            for t, *_ in blocks if abs((t - ay) / by - r["val"]) <= tol]
                    if near:
                        v.append(min(near)[1])
                votes_t[tg] = v
            for tg in sorted(votes_t, key=lambda t: -len(votes_t[t])):
                v = [c for c in votes_t[tg] if c not in used]
                if len(v) >= max(2, len(bytarget[tg]) // 2):
                    c = max(set(v), key=v.count)
                    if v.count(c) >= 0.7 * len(v):
                        tcol[tg] = c
                        used.add(c)
            for tg, c in tcol.items():
                for r in bytarget[tg]:
                    blocks = bb[id(r)].get(c, [])
                    tol = max(3 * r["unc"], 0.04 * span)
                    blocks = [b_ for b_ in blocks if abs((b_[0] - ay) / by - r["val"]) <= tol]
                    if len(blocks) != 1:
                        continue                         # none, or two bars of that colour: keep the eye value
                    top, _, _, sp = blocks[0]
                    v = (top - ay) / by
                    u = max(res, sp * res)
                    dec = max(0, 1 - int(np.floor(np.log10(res))))
                    t = list(r["toks"])
                    t[1], t[2] = f"{v:.{dec}f}", f"{u:.{dec}f}"
                    rest = [x if " " not in x else f'{x.partition("=")[0]}="{x.partition("=")[2]}"' for x in t[3:]]
                    nt = [x for x in rest if x.startswith("note=")]
                    rest = [x for x in rest if not x.startswith("note=")]
                    note = (nt[0][5:].strip('"') + "; " if nt else "") + \
                        f"bar height measured on the drawn bar (eye read {r['toks'][1]})"
                    lines[r["i"]] = " ".join(t[:3] + rest + [f'note="{note}"'])
                    nbar += 1
        nsn += nbar
        rep["snapped"] += nsn
        rep["panels"][p] = f"{nsn}/{len(rows)} snapped" + (f" ({nbar} bars)" if nbar else "")
    return "\n".join(lines) + ("\n" if text.endswith("\n") else ""), rep


if __name__ == "__main__":
    import sys, json
    t, r = snap_rows(Path(sys.argv[1]).read_text(), sys.argv[2], sys.argv[3].split(",") if len(sys.argv) > 3 and sys.argv[3] else None)
    print(json.dumps(r))
    if len(sys.argv) > 4:
        Path(sys.argv[4]).write_text(t)
