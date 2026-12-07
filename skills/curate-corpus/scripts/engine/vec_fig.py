#!/usr/bin/env python3
"""Exact values from a VECTOR figure panel (drawn paths in the PDF). Raster panels (embedded images) are refused:
read those by eye as before. Use doc_map.json's `kind` to decide; this script checks again for the panel you give.

    vec_fig.py <pdf> <page 1-based> --region=x0,y0,x1,y1 [--sample-x=v,v,...] [--overlay out.png] [--json out.json]
    (write --sample-x=-0.6,-0.5 with "=": a value starting with "-" is otherwise read as an option)

region: the panel in page fractions (top-left origin), axes and tick labels included. The script
1. calibrates the axes from the numeric tick labels in the region (snapped to their tick marks; linear or log),
2. converts every drawn mark to data coordinates, grouped by colour:
   - curves: polylines of 4 or more points (LSV, CA, traces), with --sample-x their y at the given x (interpolated);
   - hsegs: short horizontal strokes (bar tops, error-bar caps, energy levels) as [x_centre, y, width];
   - vsegs: vertical strokes (error bars, bar sides) as [x, y_low, y_high];
   - markers: small closed shapes (points) as [x, y]; rects: filled rectangles as [x_centre, y_top, y_bottom];
3. draws what it found on a picture of the panel (--overlay) for you to confirm with one look.
Axis lines and tick marks are left out. Values are exact to the drawing (about 0.1 % of the axis span); say
`reading: vector` and `uncertainty` from the printed resolution, not a reading uncertainty.
"""
import argparse
import collections
import json
import math
import re
import sys
import warnings

warnings.filterwarnings("ignore")
import pymupdf  # noqa: E402

NUM = re.compile(r"^[−\-–]?\d+(\.\d+)?$")


def num(t):
    return float(t.replace("−", "-").replace("–", "-"))


def colour(c):
    if not c:
        return None
    return "#%02x%02x%02x" % tuple(int(round(x * 255)) for x in c[:3])


def fit(pairs):
    """value = a*pos + b by least squares; returns (a, b, max residual / span, log?)."""
    def lsq(ps):
        n = len(ps)
        mx = sum(p for p, _ in ps) / n
        my = sum(v for _, v in ps) / n
        sxx = sum((p - mx) ** 2 for p, _ in ps)
        a = sum((p - mx) * (v - my) for p, v in ps) / sxx
        b = my - a * mx
        span = max(v for _, v in ps) - min(v for _, v in ps) or 1
        return a, b, max(abs(a * p + b - v) for p, v in ps) / span
    a, b, r = lsq(pairs)
    if r > 0.01 and all(v > 0 for _, v in pairs):
        la, lb, lr = lsq([(p, math.log10(v)) for p, v in pairs])
        if lr < r:
            return la, lb, lr, True
    return a, b, r, False


def axes(page, R, segs):
    words = [w for w in page.get_text("words") if R.contains(pymupdf.Rect(w[:4])) and NUM.match(w[4])]
    ycl, xcl = collections.defaultdict(list), collections.defaultdict(list)
    for w in words:
        ycl[round(w[2] / 3)].append(w)            # same right edge: a y-axis column
        xcl[round((w[1] + w[3]) / 2 / 3)].append(w)  # same baseline: an x-axis row
    ycol = [c for c in ycl.values() if len({round(w[1]) for w in c}) >= 3]
    xrow = [c for c in xcl.values() if len({round(w[0]) for w in c}) >= 3]
    if not ycol or not xrow:
        return None, f"tick labels not found (y columns {len(ycol)}, x rows {len(xrow)})"
    def quality(c, horiz):
        """Prefer many labels, distinct, on a clean linear (or log) scale; then the left / bottom one."""
        pos = [((w[0] + w[2]) / 2) if horiz else ((w[1] + w[3]) / 2) for w in c]
        vals = [num(w[4]) for w in c]
        if len(set(vals)) < 3 or len(set(round(p) for p in pos)) < 3:
            return (0, 9, 0)
        r = fit(list(zip(pos, vals)))[2]
        return (1 if r < 0.02 else 0, len(c), -min(w[0] for w in c) if not horiz else max(w[1] for w in c))
    ycol = max(ycol, key=lambda c: quality(c, False))
    xrow = max(xrow, key=lambda c: quality(c, True))
    if quality(ycol, False)[0] == 0 or quality(xrow, True)[0] == 0:
        return None, "no clean linear or log axis among the tick labels: give a tighter region (one panel)"
    short = [s for s in segs if s["len"] < 7]

    def snap_y(w):
        yc = (w[1] + w[3]) / 2
        c = [s for s in short if s["h"] and abs(s["y0"] - yc) < 2.5 and w[2] - 1 < min(s["x0"], s["x1"]) < w[2] + 15]
        return min(c, key=lambda s: abs(s["y0"] - yc))["y0"] if c else yc

    def snap_x(w):
        xc = (w[0] + w[2]) / 2
        c = [s for s in short if s["v"] and abs(s["x0"] - xc) < 2.5 and w[1] - 15 < max(s["y0"], s["y1"]) < w[1] + 1]
        return min(c, key=lambda s: abs(s["x0"] - xc))["x0"] if c else xc

    yp = [(snap_y(w), num(w[4])) for w in ycol]
    xp = [(snap_x(w), num(w[4])) for w in xrow]
    ay, by, ry, ly = fit(yp)
    ax, bx, rx, lx = fit(xp)
    info = {"y_ticks": sorted(v for _, v in yp), "x_ticks": sorted(v for _, v in xp), "y_log": ly, "x_log": lx,
            "fit_residual": round(max(ry, rx), 5),
            "plot_left": max(w[2] for w in ycol), "plot_bottom": min(w[1] for w in xrow)}
    fx = (lambda p: 10 ** (ax * p + bx)) if lx else (lambda p: ax * p + bx)
    fy = (lambda p: 10 ** (ay * p + by)) if ly else (lambda p: ay * p + by)
    return (fx, fy, info), None


def primitives(page, R):
    segs, polys, rects, marks = [], [], [], []
    for d in page.get_drawings():
        r = d["rect"]
        if not (R.contains(r) or R.intersects(r) and r.width * r.height < R.width * R.height * 0.5):
            continue
        col = colour(d.get("color")) or colour(d.get("fill"))
        filled = d.get("fill") is not None
        pts = []
        is_curve = sum(1 for it in d["items"] if it[0] in ("l", "c")) >= 6
        for it in d["items"]:
            if it[0] == "l" and is_curve:
                p1, p2 = it[1], it[2]
                if not pts or (abs(pts[-1][0] - p1.x) > 0.01 or abs(pts[-1][1] - p1.y) > 0.01):
                    pts.append((p1.x, p1.y))
                pts.append((p2.x, p2.y))
            elif it[0] == "l":
                p1, p2 = it[1], it[2]
                s = {"x0": p1.x, "y0": p1.y, "x1": p2.x, "y1": p2.y, "col": col,
                     "len": math.hypot(p2.x - p1.x, p2.y - p1.y)}
                s["h"], s["v"] = abs(p2.y - p1.y) < 0.3, abs(p2.x - p1.x) < 0.3
                segs.append(s)
                if not pts or (abs(pts[-1][0] - p1.x) > 0.01 or abs(pts[-1][1] - p1.y) > 0.01):
                    pts.append((p1.x, p1.y))
                pts.append((p2.x, p2.y))
            elif it[0] == "c":
                pts.append((it[1].x, it[1].y))
                pts.append((it[4].x, it[4].y))
            elif it[0] == "re":
                q = it[1]
                if filled:
                    rects.append({"x": (q.x0 + q.x1) / 2, "top": q.y0, "bottom": q.y1, "w": q.width, "col": col})
        if r.width < 8 and r.height < 8 and len(d["items"]) >= 3:
            marks.append({"x": (r.x0 + r.x1) / 2, "y": (r.y0 + r.y1) / 2, "col": col})
        elif len(pts) >= 4:
            polys.append({"pts": pts, "col": col})
    return segs, polys, rects, marks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("page", type=int)
    ap.add_argument("--region", required=True)
    ap.add_argument("--sample-x", default="")
    ap.add_argument("--overlay")
    ap.add_argument("--json")
    a = ap.parse_args()
    doc = pymupdf.open(a.pdf)
    page = doc[a.page - 1]
    W, H = page.rect.width, page.rect.height
    f = [float(x) for x in a.region.split(",")]
    R = pymupdf.Rect(f[0] * W, f[1] * H, f[2] * W, f[3] * H)
    imgs = [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()]
    img_area = sum((r & R).get_area() for r in imgs if r.intersects(R))
    if img_area > 0.4 * R.get_area():
        print(json.dumps({"ok": False, "kind": "raster", "why": "the panel is an embedded image: read it by eye"}))
        sys.exit(2)
    segs, polys, rects, marks = primitives(page, R)
    ax, why = axes(page, R, segs)
    if ax is None:
        print(json.dumps({"ok": False, "kind": "vector", "why": why}))
        sys.exit(3)
    fx, fy, info = ax
    left, bottom = info["plot_left"], info["plot_bottom"]
    inside = lambda x, y: x > left + 1 and y < bottom - 1
    out = collections.defaultdict(lambda: {"curves": [], "hsegs": [], "vsegs": [], "markers": [], "rects": []})
    blk = lambda s: s["col"] in ("#000000", None)
    axis_lines = [s for s in segs if blk(s) and (s["h"] or s["v"]) and s["len"] > 0.5 * min(R.width, R.height)]

    def touches_axis(s):
        for a_ in axis_lines:
            if a_["h"] and s["v"] and min(abs(s["y0"] - a_["y0"]), abs(s["y1"] - a_["y0"])) < 0.6:
                return True
            if a_["v"] and s["h"] and min(abs(s["x0"] - a_["x0"]), abs(s["x1"] - a_["x0"])) < 0.6:
                return True
        return False

    black_axes = lambda s: blk(s) and (s["len"] > 0.5 * min(R.width, R.height) or (s["len"] < 6 and touches_axis(s)))
    for s in segs:
        if black_axes(s) or not inside(min(s["x0"], s["x1"]), max(s["y0"], s["y1"]) - 0.01) and s["len"] < 6:
            continue
        if s["h"] and 1.0 < s["len"] < 30:
            out[s["col"]]["hsegs"].append([round(fx((s["x0"] + s["x1"]) / 2), 4), round(fy(s["y0"]), 4),
                                           round(abs(fx(s["x1"]) - fx(s["x0"])), 4)])
        elif s["v"] and s["len"] > 0.5:
            lo, hi = sorted([fy(s["y0"]), fy(s["y1"])])
            out[s["col"]]["vsegs"].append([round(fx(s["x0"]), 4), round(lo, 4), round(hi, 4)])
    xs = [float(v) for v in a.sample_x.split(",") if v.strip()]
    for p in polys:
        pts = [(fx(x), fy(y)) for x, y in p["pts"] if inside(x, y)]
        if len(pts) < 4:
            continue
        c = {"n": len(pts), "x_range": [round(min(x for x, _ in pts), 4), round(max(x for x, _ in pts), 4)]}
        if xs:
            srt = sorted(pts)
            samp = {}
            for xv in xs:
                for (x1, y1), (x2, y2) in zip(srt, srt[1:]):
                    if x1 <= xv <= x2 and x2 > x1:
                        samp[str(xv)] = round(y1 + (y2 - y1) * (xv - x1) / (x2 - x1), 4)
                        break
            c["at_x"] = samp
        else:
            step = max(1, len(pts) // 12)
            c["points"] = [[round(x, 4), round(y, 4)] for x, y in pts[::step]]
        out[p["col"]]["curves"].append(c)
    for m in marks:
        if inside(m["x"], m["y"]):
            out[m["col"]]["markers"].append([round(fx(m["x"]), 4), round(fy(m["y"]), 4)])
    for r in rects:
        if inside(r["x"], r["bottom"] - 0.5):
            out[r["col"]]["rects"].append([round(fx(r["x"]), 4), round(fy(r["top"]), 4), round(fy(r["bottom"]), 4)])
    series = {}
    for col, d in out.items():
        d = {k: (sorted(v) if k != "curves" else v) for k, v in d.items() if v}
        if d:
            series[col] = d
    info = {k: v for k, v in info.items() if k not in ("plot_left", "plot_bottom")}
    res = {"ok": True, "kind": "vector", "page": a.page, "region": f, "axes": info, "series": series}
    if a.overlay:
        tmp = pymupdf.open()
        tmp.insert_pdf(doc, from_page=a.page - 1, to_page=a.page - 1)
        tp = tmp[0]
        inv_x = lambda v: None
        sh = tp.new_shape()
        for s in segs:
            if not black_axes(s) and (s["h"] and 1.0 < s["len"] < 30 or s["v"]):
                sh.draw_line((s["x0"], s["y0"]), (s["x1"], s["y1"]))
        sh.finish(color=(1, 0, 0), width=0.6)
        for p in polys:
            for x, y in p["pts"][::max(1, len(p["pts"]) // 40)]:
                sh.draw_circle((x, y), 0.8)
        for m in marks:
            sh.draw_circle((m["x"], m["y"]), 1.2)
        sh.finish(color=(1, 0, 0), width=0.5)
        sh.commit()
        tp.get_pixmap(clip=R, dpi=200).save(a.overlay)
        res["overlay"] = a.overlay
    text = json.dumps(res)
    if a.json:
        open(a.json, "w").write(json.dumps(res, indent=1))
    print(text if len(text) < 6000 else text[:6000] + " ... (full output in --json)")


if __name__ == "__main__":
    main()
