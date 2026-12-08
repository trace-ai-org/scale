"""Values of a figure panel drawn as vector paths, read from the paths themselves (``scale pages vector``).

    scale pages vector PDF PAGE --region X0,Y0,X1,Y1 [--sample-x V,...] [--x-scale auto|linear|log]
                                [--y-scale auto|linear|log] [--max-points N]

Many publisher PDFs draw plots as paths (lines, Bézier curves, filled shapes) rather than embedding an image. For such
a panel the positions of its markers, bar ends, error-bar ends and curves are in the file, and reading them is more
precise and more repeatable than reading the page image by eye. This module reads one panel (``region``: page
fractions, origin top left, the axes and their tick labels included, as ``scale pages region`` takes it):

1. **Calibrates each axis on its tick labels.** The numeric labels of a column (y) and of a row (x) are fitted to
   their positions, linear or logarithmic (``10`` with a raised exponent reads as a power of ten); each label is
   placed on its tick mark or grid line when one is drawn beside it, else at its centre. At least two labels per axis
   are needed, and labels that do not lie on one linear or logarithmic scale are refused: give one panel.
2. **Reads the drawn marks in data coordinates**, grouped into series by how they are drawn (colour, marker shape,
   fill, size, line width and dash): markers (their centres), bars (both ends, and the value end when the bars share
   a baseline), error bars (attached to the marker or bar at their x, with their ends), other segments, and curves
   (each sub-path in its drawing order, so a hysteresis loop or a cyclic voltammogram keeps its branches; the
   vertices are the on-curve points, never Bézier control points). A legend entry (a swatch with a label beside it)
   names the series drawn alike and is not read as data.
3. **Samples curves** at given x values (``sample_x``): every crossing of the curve with that x, in path order with
   its direction, found in page coordinates on the drawn segment or Bézier curve and only then converted to data
   units (on a log axis the midpoint between 1 and 100 is 10). A sample between vertices is marked ``interpolated``.

Every number carries a standard uncertainty from the calibration (``u_x``, ``u_y``): a half-width ``a`` in points
(the largest misfit of the tick labels, and at least 0.25 pt on tick marks or 1 pt on label centres) as a/√3, in data
units at that value (relative on a log axis). It covers the calibration, not whether a mark was assigned to the right
series. Values keep six significant figures, so 1e-6 stays 1e-6.

A panel whose region is mostly an embedded image is refused: read it by eye on the page image (``scale pages
region``; the curate-corpus recipe "Digitizing a figure"). The tool never decides which series is which material or
condition, and never writes records: the agent records the values it chooses with ``kind: figure`` evidence (the
``evidence`` block of the result). Needs PyMuPDF (the ``pdf`` extra). Deterministic for the same PDF and arguments.
"""

from __future__ import annotations

import math
import re
from collections import Counter

from . import __version__, sourcetext
from .util import ScaleError

MARKER_MAX = 12.0          # pt: the largest side of a marker symbol
TICK_MAX = 8.0             # pt: the longest tick mark
SNAP = 3.0                 # pt: a tick mark or grid line this close to a label's centre is its tick
AXIS_FRAC = 0.5            # a grey straight line spanning half the plot or more is an axis, frame or grid line
ON_MARK, ON_LABEL = 0.25, 1.0   # pt: the least half-width of a tick placed on its mark, or at its label's centre
RASTER_FRAC = 0.4          # an embedded image covering this share of the region makes it a raster panel
SIG, SIG_U = 6, 2          # significant figures of values and of uncertainties
_MINUS = str.maketrans({"−": "-", "–": "-", "‒": "-", "‐": "-", "×": "x"})
_NUM = re.compile(r"^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?%?$")
_TEN = re.compile(r"^(?:([+-]?\d+(?:\.\d+)?)?x)?10$")
_INT = re.compile(r"^[+-]?\d+$")


def _sig(v: float, n: int = SIG) -> float:
    return float(f"{v:.{n}g}")


def _hex(c) -> str | None:
    if c is None:
        return None
    if len(c) == 1:                                  # grey
        c = (c[0], c[0], c[0])
    if len(c) == 4:                                  # CMYK
        k = c[3]
        c = ((1 - c[0]) * (1 - k), (1 - c[1]) * (1 - k), (1 - c[2]) * (1 - k))
    return "#%02x%02x%02x" % tuple(int(round(max(0.0, min(1.0, x)) * 255)) for x in c[:3])


def _grey(h: str | None) -> bool:
    return h is None or h[1:3] == h[3:5] == h[5:7]


# ------------------------------------------------------------------------------------------ geometry
def _bez(s, t: float) -> tuple[float, float]:
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = s[1], s[2], s[3], s[4]
    m = 1 - t
    a, b, c, d = m * m * m, 3 * m * m * t, 3 * m * t * t, t * t * t
    return a * x0 + b * x1 + c * x2 + d * x3, a * y0 + b * y1 + c * y2 + d * y3


def _bez_dx(s, t: float) -> float:
    x0, x1, x2, x3 = s[1][0], s[2][0], s[3][0], s[4][0]
    m = 1 - t
    return 3 * m * m * (x1 - x0) + 6 * m * t * (x2 - x1) + 3 * t * t * (x3 - x2)


def _start(s):
    return s[1]


def _end(s):
    return s[-1]


def _points(sp: list) -> list[tuple[float, float]]:
    """Points along a sub-path for its extent: line ends and Bézier curves evaluated (never their control points)."""
    out = [_start(sp[0])]
    for s in sp:
        if s[0] == "c":
            out.extend(_bez(s, k / 8) for k in range(1, 9))
        else:
            out.append(s[2])
    return out


def _box(pts) -> tuple[float, float, float, float]:
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _subpaths(items) -> list[list]:
    """The items of a drawing as sub-paths of segments ``("l", p0, p1)`` / ``("c", p0, c1, c2, p1)``: a segment
    that does not start where the previous ended starts a new sub-path; a rectangle or quad is one of its own."""
    out: list[list] = []
    for it in items:
        k = it[0]
        if k in ("re", "qu"):
            if k == "re":
                r = it[1]
                cs = [(r.x0, r.y0), (r.x1, r.y0), (r.x1, r.y1), (r.x0, r.y1)]
            else:
                q = it[1]
                cs = [(q.ul.x, q.ul.y), (q.ur.x, q.ur.y), (q.lr.x, q.lr.y), (q.ll.x, q.ll.y)]
            out.append([("l", cs[i], cs[(i + 1) % 4]) for i in range(4)])
            continue
        if k == "l":
            seg = ("l", (it[1].x, it[1].y), (it[2].x, it[2].y))
        elif k == "c":
            seg = ("c", (it[1].x, it[1].y), (it[2].x, it[2].y), (it[3].x, it[3].y), (it[4].x, it[4].y))
        else:
            continue
        if seg[0] == "l" and math.dist(seg[1], seg[2]) < 1e-6:
            continue
        if out and out[-1] and math.dist(_end(out[-1][-1]), _start(seg)) < 0.01:
            out[-1].append(seg)
        else:
            out.append([seg])
    return [sp for sp in out if sp]


def _closed(sp: list) -> bool:
    return len(sp) >= 2 and math.dist(_start(sp[0]), _end(sp[-1])) < 0.05


def _axis_aligned(s) -> str | None:
    if s[0] != "l":
        return None
    (x0, y0), (x1, y1) = s[1], s[2]
    if abs(y1 - y0) < 0.05 and abs(x1 - x0) >= 0.05:
        return "h"
    if abs(x1 - x0) < 0.05 and abs(y1 - y0) >= 0.05:
        return "v"
    return None


def _shape(sps: list[list]) -> str:
    """A marker's shape, from its outline: circle, square, diamond, triangle_up/down, plus, x, polygon_N."""
    if any(s[0] == "c" for sp in sps for s in sp):
        return "circle"
    if len(sps) > 1 and all(len(sp) == 1 for sp in sps):
        kinds = {_axis_aligned(sp[0]) for sp in sps}
        if len(sps) == 2:
            return "plus" if kinds == {"h", "v"} else "x"
        return f"lines_{len(sps)}"
    verts = []
    for sp in sps:
        for s in sp:
            p = (round(s[1][0], 2), round(s[1][1], 2))
            if p not in verts:
                verts.append(p)
    n = len(verts)
    x0, y0, x1, y1 = _box(verts)
    if n == 3:
        ys = sorted(p[1] for p in verts)
        if abs(ys[1] - ys[2]) < 0.1:
            return "triangle_up"           # the apex has the smallest page y: it points up
        if abs(ys[0] - ys[1]) < 0.1:
            return "triangle_down"
        return "triangle"
    if n == 4:
        if all(_axis_aligned(s) for sp in sps for s in sp):
            return "square"
        mid = {(round((x0 + x1) / 2, 1), round(y0, 1)), (round((x0 + x1) / 2, 1), round(y1, 1)),
               (round(x0, 1), round((y0 + y1) / 2, 1)), (round(x1, 1), round((y0 + y1) / 2, 1))}
        if {(round(p[0], 1), round(p[1], 1)) for p in verts} == mid:
            return "diamond"
    return f"polygon_{n}"


def _ebox(e: dict) -> tuple[float, float, float, float]:
    if e["type"] == "seg":
        return _box([e["p0"], e["p1"]])
    return e["box"]


def _rect_like(sp: list) -> bool:
    return len(sp) == 4 and _closed(sp) and all(_axis_aligned(s) for s in sp)


# ------------------------------------------------------------------------------------------ the page
def _elements(page, R) -> tuple[list[dict], list[str]]:
    """The drawn marks of the region as elements: markers, bars, straight segments and curves (sub-paths)."""
    els: list[dict] = []
    notes: list[str] = []
    areas = 0
    for d in page.get_drawings():
        r = d["rect"]
        if r.x1 < R.x0 or r.x0 > R.x1 or r.y1 < R.y0 or r.y0 > R.y1:      # (a lone stroke's rect has no area)
            continue
        typ = d.get("type") or ""
        stroke = _hex(d.get("color")) if "s" in typ else None
        fill = _hex(d.get("fill")) if "f" in typ else None
        if stroke is None and fill in (None, "#ffffff"):
            continue                                   # background or invisible
        sps = _subpaths(d["items"])
        if not sps:
            continue
        width = round(float(d.get("width") or 0), 2)
        dashes = d.get("dashes") or ""
        dashes = "" if dashes.replace(" ", "") in ("[]0", "") else dashes
        style = {"stroke": stroke, "fill": fill, "width": width, "dashes": dashes}
        lone_line = len(sps) == 1 and len(sps[0]) == 1 and sps[0][0][0] == "l"
        strokes = all(len(sp) == 1 and sp[0][0] == "l" for sp in sps)
        # a symbol: closed or filled outlines, or strokes crossing at one centre (plus, x); never an error bar with caps
        symbol = (fill is not None or all(_closed(sp) for sp in sps)) if not strokes else (
            len(sps) >= 2 and max(math.dist(((sp[0][1][0] + sp[0][2][0]) / 2, (sp[0][1][1] + sp[0][2][1]) / 2),
                                            ((sps[0][0][1][0] + sps[0][0][2][0]) / 2, (sps[0][0][1][1] + sps[0][0][2][1]) / 2))
                                  for sp in sps) < 0.5)
        if r.width <= MARKER_MAX and r.height <= MARKER_MAX and not lone_line and symbol and sum(map(len, sps)) >= 2:
            x0, y0, x1, y1 = _box([p for sp in sps for p in _points(sp)])
            if all(_rect_like(sp) for sp in sps) and len(sps) > 1:
                pass                                   # several small rects in one path: handled one by one below
            else:
                els.append({"type": "marker", "x": (x0 + x1) / 2, "y": (y0 + y1) / 2, "box": (x0, y0, x1, y1),
                            "shape": _shape(sps), **style})
                continue
        for sp in sps:
            pts = _points(sp)
            x0, y0, x1, y1 = _box(pts)
            if len(sp) == 1 and sp[0][0] == "l" and not _axis_aligned(sp[0]) and stroke:
                # one slanted stroke: a curve of two vertices (a line between two data points)
                els.append({"type": "curve", "segs": sp, "box": (x0, y0, x1, y1), **style})
            elif len(sp) == 1 and sp[0][0] == "l":
                els.append({"type": "seg", "p0": sp[0][1], "p1": sp[0][2], "dir": _axis_aligned(sp[0]), **style})
            elif x1 - x0 <= MARKER_MAX and y1 - y0 <= MARKER_MAX and (_closed(sp) or fill):
                els.append({"type": "marker", "x": (x0 + x1) / 2, "y": (y0 + y1) / 2, "box": (x0, y0, x1, y1),
                            "shape": _shape([sp]), **style})
            elif _rect_like(sp) and fill and fill != "#ffffff":
                els.append({"type": "bar", "box": (x0, y0, x1, y1), **style})
            elif _rect_like(sp):                       # an unfilled frame: its sides are lines
                els.extend({"type": "seg", "p0": s[1], "p1": s[2], "dir": _axis_aligned(s), **style} for s in sp)
            elif stroke is None:
                areas += 1                             # a filled area (a band, a shaded region)
            elif _grey(stroke) and all(_axis_aligned(sg) for sg in sp):
                # axes drawn as one stroke (an L or a frame): its sides are lines (a grey step plot stays as segments)
                els.extend({"type": "seg", "p0": sg[1], "p1": sg[2], "dir": _axis_aligned(sg), **style} for sg in sp)
            else:
                els.append({"type": "curve", "segs": sp, "box": (x0, y0, x1, y1), **style})
    if areas:
        notes.append(f"{areas} filled area(s) (bands, shading) are not read")
    return els, notes


def _tokens(page, R) -> tuple[list[dict], list[dict]]:
    """Numeric tokens (tick-label candidates: text, value, box, size) and text lines with letters (legend labels)."""
    nums: list[dict] = []
    labels: list[dict] = []
    raw = []
    for b in page.get_text("rawdict", clip=R).get("blocks", []):
        for ln in b.get("lines", []):
            horizontal = abs(ln.get("dir", (1, 0))[1]) < 1e-3
            text = "".join(ch["c"] for sp in ln["spans"] for ch in sp["chars"]).strip()
            if horizontal and re.search(r"[A-Za-z]", text):
                labels.append({"text": text, "box": tuple(ln["bbox"])})
            if not horizontal:
                continue
            for sp in ln["spans"]:
                cur: list = []
                for ch in sp["chars"] + [None]:
                    gap = ch is not None and cur and ch["bbox"][0] - cur[-1]["bbox"][2] > 0.4 * sp["size"]
                    if ch is None or ch["c"].isspace() or gap:
                        if cur:
                            bx = (min(c["bbox"][0] for c in cur), min(c["bbox"][1] for c in cur),
                                  max(c["bbox"][2] for c in cur), max(c["bbox"][3] for c in cur))
                            raw.append({"text": "".join(c["c"] for c in cur), "box": bx, "size": sp["size"]})
                        cur = [] if ch is None or ch["c"].isspace() else [ch]
                    else:
                        cur.append(ch)
    used = set()
    for i, t in enumerate(raw):                        # "10" with a raised, smaller exponent: a power of ten
        m = _TEN.match(t["text"].translate(_MINUS))
        if not m:
            continue
        for j, e in enumerate(raw):
            et = e["text"].translate(_MINUS)
            if j == i or j in used or not _INT.match(et) or e["size"] > 0.85 * t["size"]:
                continue
            ec, tc = (e["box"][1] + e["box"][3]) / 2, (t["box"][1] + t["box"][3]) / 2
            if -0.5 <= e["box"][0] - t["box"][2] <= 2.0 and t["box"][1] - 2 <= ec < tc:     # raised, beside the 10
                mant = float(m.group(1)) if m.group(1) else 1.0
                box = (t["box"][0], min(t["box"][1], e["box"][1]), e["box"][2], t["box"][3])
                nums.append({"text": f"{t['text']}^{e['text']}", "value": mant * 10.0 ** int(et), "box": box,
                             "base": t["box"], "power": True,
                             "multiplier": t["text"].translate(_MINUS).startswith("x")})
                used |= {i, j}
                break
    for i, t in enumerate(raw):
        s = t["text"].translate(_MINUS)
        if i not in used and _NUM.match(s):
            nums.append({"text": t["text"], "value": float(s.rstrip("%")), "box": t["box"], "base": t["box"],
                         "power": False})
    return nums, labels


# ------------------------------------------------------------------------------------------ calibration
def _cluster(items: list, key, tol: float) -> list[list]:
    groups: list[list] = []
    for it in sorted(items, key=key):
        if groups and abs(key(it) - key(groups[-1][-1])) <= tol:
            groups[-1].append(it)
        else:
            groups.append([it])
    return groups


def _lsq(ps: list[tuple[float, float]]):
    n = len(ps)
    mx, my = sum(p for p, _ in ps) / n, sum(v for _, v in ps) / n
    sxx = sum((p - mx) ** 2 for p, _ in ps)
    if sxx == 0:
        return None
    a = sum((p - mx) * (v - my) for p, v in ps) / sxx
    if a == 0:
        return None
    return a, my - a * mx


def _fit(ticks: list[dict], scale: str):
    """``t = a * position + b`` with t the value (linear) or its log10 (log); the largest misfit in points."""
    if scale == "log" and any(t["value"] <= 0 for t in ticks):
        return None
    tf = (lambda v: math.log10(v)) if scale == "log" else (lambda v: v)
    ab = _lsq([(t["pos"], tf(t["value"])) for t in ticks])
    if ab is None:
        return None
    a, b = ab
    res = max(abs(t["pos"] - (tf(t["value"]) - b) / a) for t in ticks)
    return {"scale": scale, "a": a, "b": b, "residual_pt": res}


def _powers_of_ten(vals) -> bool:
    return all(v > 0 and abs(math.log10(v) - round(math.log10(v))) < 1e-9 for v in vals)


def _choose_scale(ticks: list[dict], want: str):
    vals = [t["value"] for t in ticks]
    if want in ("linear", "log"):
        f = _fit(ticks, want)
        return (f, f"{want}, as asked") if f else (None, f"cannot fit a {want} scale")
    lin, log = _fit(ticks, "linear"), _fit(ticks, "log")
    if log is None:
        return lin, "linear (a label is zero or negative)"
    if any(t["power"] for t in ticks):
        return log, "log (labels written as powers of ten)"
    if len(ticks) >= 3:
        if log["residual_pt"] < lin["residual_pt"]:
            return log, "log (the labels fit a log scale better than a linear one)"
        return lin, "linear (the labels fit a linear scale better than a log one)"
    if _powers_of_ten(vals) and max(vals) / min(vals) >= 100:
        return log, "log, assumed from two labels that are powers of ten two or more decades apart (give the scale if not)"
    return lin, "linear, assumed from two labels (give the scale if not)"


def _axis(nums: list[dict], segs: list[dict], axis: str, want: str):
    """The tick labels of one axis (a column for y, a row for x), placed on their marks, and the scale they fit."""
    nums = [t for t in nums if not t.get("multiplier")]          # "×10^-3": an axis multiplier, not a tick
    if axis == "y":
        groups = _cluster(nums, lambda t: t["box"][2], 2.0)
        center = lambda t: (t["base"][1] + t["base"][3]) / 2      # noqa: E731
    else:
        groups = _cluster(nums, lambda t: (t["base"][1] + t["base"][3]) / 2, 2.0)
        center = lambda t: (t["base"][0] + t["base"][2]) / 2      # noqa: E731
    found = []
    for g in groups:
        if any(t["power"] for t in g) and not all(t["power"] for t in g):
            g = [t for t in g if not t["power"]]                 # a power of ten among plain labels: a multiplier
        by_pos: dict[float, dict] = {}
        for t in g:
            by_pos.setdefault(round(center(t), 1), t)
        g = sorted(by_pos.values(), key=center)
        if len(g) < 2 or len({t["value"] for t in g}) < len(g):
            continue
        ticks = []
        for t in g:
            c, mark = center(t), None
            if axis == "y":
                cand = [s for s in segs if s["dir"] == "h" and abs(s["p0"][1] - c) <= SNAP
                        and (t["box"][0] + t["box"][2]) / 2 <= min(s["p0"][0], s["p1"][0]) <= t["box"][2] + 25]
                if cand:
                    mark = min(cand, key=lambda s: abs(s["p0"][1] - c))
                pos = mark["p0"][1] if mark else c
            else:
                cand = [s for s in segs if s["dir"] == "v" and abs(s["p0"][0] - c) <= SNAP
                        and t["box"][1] - 25 <= max(s["p0"][1], s["p1"][1]) <= (t["box"][1] + t["box"][3]) / 2]
                if cand:
                    mark = min(cand, key=lambda s: abs(s["p0"][0] - c))
                pos = mark["p0"][0] if mark else c
            ticks.append({"label": t["text"], "value": t["value"], "pos": pos, "mark": mark, "power": t["power"],
                          "box": t["box"]})
        fit, basis = _choose_scale(ticks, want)
        if fit is None:
            continue
        span = abs(ticks[-1]["pos"] - ticks[0]["pos"])
        ok = fit["residual_pt"] <= max(1.5, 0.01 * span)
        found.append((ok, len(ticks), ticks, fit, basis))
    if not found:
        n = max((len(g) for g in groups), default=0)
        raise ScaleError(f"cannot calibrate the {axis} axis: found {n} numeric tick label(s) in a "
                         f"{'column' if axis == 'y' else 'row'} (at least 2 are needed, on one linear or log scale). "
                         "Give a region that holds one panel with its tick labels, or read the panel by eye on the page "
                         "image (`scale pages region`)")
    good = [f for f in found if f[0]]
    if not good:
        worst = min(found, key=lambda f: f[3]["residual_pt"])
        raise ScaleError(f"cannot calibrate the {axis} axis: its tick labels "
                         f"{[t['label'] for t in worst[2]]} do not lie on one linear or log scale (misfit "
                         f"{worst[3]['residual_pt']:.2g} pt). The region may hold more than one panel: give one panel")
    # the most labels; then the leftmost column (y) or the lowest row (x)
    pick = max(good, key=lambda f: (f[1], -f[2][0]["box"][2] if axis == "y" else f[2][0]["box"][1]))
    _, _, ticks, fit, basis = pick
    on_marks = all(t["mark"] for t in ticks)
    half = max(fit["residual_pt"], ON_MARK if on_marks else ON_LABEL)
    return {"ticks": ticks, "fit": fit, "basis": basis, "half_width_pt": half, "on_marks": on_marks}


class _Axis:
    def __init__(self, cal: dict):
        self.cal, f = cal, cal["fit"]
        self.log, self.a, self.b, self.half = f["scale"] == "log", f["a"], f["b"], cal["half_width_pt"]

    def data(self, p: float) -> float:
        t = self.a * p + self.b
        return 10.0 ** t if self.log else t

    def page(self, v: float) -> float | None:
        if self.log and v <= 0:
            return None
        return ((math.log10(v) if self.log else v) - self.b) / self.a

    def u(self, v: float) -> float:
        """The standard uncertainty of a value at ``v`` from the calibration's half-width, a/√3 in data units."""
        dvdp = abs(v) * math.log(10) * abs(self.a) if self.log else abs(self.a)
        return _sig(dvdp * self.half / math.sqrt(3), SIG_U)

    def describe(self) -> dict:
        c = self.cal
        return {"scale": c["fit"]["scale"], "basis": c["basis"],
                "ticks": [{"label": t["label"], "value": _sig(t["value"]), "position_pt": round(t["pos"], 3),
                           "on": "tick mark" if t["mark"] else "label centre"} for t in c["ticks"]],
                "misfit_pt": _sig(c["fit"]["residual_pt"], 3) if len(c["ticks"]) > 2 else None,
                "half_width_pt": _sig(self.half, 3),
                ("pt_per_decade" if self.log else "pt_per_unit"): _sig(1 / abs(self.a), 4)}


# ------------------------------------------------------------------------------------------ curves
def _crossings(seg, X: float, last: bool) -> list[float]:
    """The parameters t in [0, 1) (and 1 on a sub-path's last segment) at which a segment's x equals X."""
    if seg[0] == "l":
        x0, x1 = seg[1][0], seg[2][0]
        if x0 == x1:
            return []
        t = (X - x0) / (x1 - x0)
        return [t] if 0 <= t < 1 or (last and t == 1) else []
    f = lambda t: _bez(seg, t)[0] - X        # noqa: E731
    out: list[float] = []
    n = 64
    for k in range(n):
        ta, tb = k / n, (k + 1) / n
        fa, fb = f(ta), f(tb)
        if fa == 0:
            out.append(ta)
        elif fa * fb < 0:
            for _ in range(60):
                tm = (ta + tb) / 2
                if f(ta) * f(tm) <= 0:
                    tb = tm
                else:
                    ta = tm
            out.append((ta + tb) / 2)
    if last and f(1.0) == 0:
        out.append(1.0)
    return out


def _sample(segs: list, X: float, xa: _Axis, ya: _Axis) -> list[dict]:
    px = xa.page(X)
    if px is None:
        return []
    out = []
    for i, s in enumerate(segs):
        for t in _crossings(s, px, i == len(segs) - 1):
            if s[0] == "l":
                (x0, y0), (x1, y1) = s[1], s[2]
                py, dx = y0 + t * (y1 - y0), x1 - x0
            else:
                py, dx = _bez(s, t)[1], _bez_dx(s, t)
            y = ya.data(py)
            vertex = t < 1e-6 or t > 1 - 1e-6                # on a drawn vertex, not between two
            out.append({"y": _sig(y), "u_y": ya.u(y), "segment": i,
                        "direction": "x increasing" if dx * xa.a > 0 else "x decreasing",
                        "interpolated": not vertex, **({"along": "bezier"} if s[0] == "c" and not vertex else {})})
    return out


# ------------------------------------------------------------------------------------------ the reading
def _key(e: dict) -> tuple:
    if e["type"] == "marker":
        colour = e["fill"] if e["fill"] not in (None, "#ffffff") else e["stroke"]
        size = max(e["box"][2] - e["box"][0], e["box"][3] - e["box"][1])
        return ("markers", colour, e["shape"], e["fill"] not in (None, "#ffffff"), round(size * 2) / 2)
    if e["type"] == "bar":
        return ("bars", e["fill"])
    if e["type"] in ("curve", "line"):
        return ("line", e["stroke"], e["width"], e["dashes"])
    return ("segments", e["stroke"] or e["fill"])


def _series_fields(key: tuple) -> dict:
    kind = key[0]
    if kind == "markers":
        return {"kind": "markers", "colour": key[1], "shape": key[2], "filled": key[3], "size_pt": key[4]}
    if kind == "line":
        return {"kind": "line", "colour": key[1], "width_pt": key[2], **({"dashes": key[3]} if key[3] else {})}
    return {"kind": kind, "colour": key[1]}


def read_panel(pdf, page_no: int, region: list[float], sample_x: list[float] | None = None,
               x_scale: str = "auto", y_scale: str = "auto", max_points: int = 200) -> dict:
    """The values drawn in one vector figure panel, by series, with the axis calibration used (module docstring)."""
    from . import pagereading
    if not pagereading.valid_region(list(region)):
        raise ScaleError("a region is x0,y0,x1,y1: page fractions, origin top left, with x0 < x1 and y0 < y1")
    if x_scale not in ("auto", "linear", "log") or y_scale not in ("auto", "linear", "log"):
        raise ScaleError("an axis scale is auto, linear or log")
    fitz = sourcetext._fitz()
    doc = fitz.open(str(pdf))
    if not 1 <= page_no <= len(doc):
        raise ScaleError(f"{pdf} has pages 1-{len(doc)}; asked for {page_no}")
    page = doc[page_no - 1]
    if page.rotation:
        raise ScaleError(f"p. {page_no} is rotated: read its figures by eye on the page image (`scale pages region`)")
    W, H = page.rect.width, page.rect.height
    R = fitz.Rect(region[0] * W, region[1] * H, region[2] * W, region[3] * H)
    notes: list[str] = []
    img = 0.0
    for info in page.get_image_info():
        ib = fitz.Rect(info["bbox"]) & R
        if not ib.is_empty:
            img += ib.width * ib.height
    if img > RASTER_FRAC * R.width * R.height:
        raise ScaleError(f"p. {page_no} region {list(region)} is an embedded image (raster), not drawn paths: read it "
                         "by eye on the page image (`scale pages region`, then the curate-corpus recipe \"Digitizing a "
                         "figure\")")
    if img:
        notes.append(f"an embedded image covers {100 * img / (R.width * R.height):.0f} % of the region; what it shows is "
                     "not read")
    els, more = _elements(page, R)
    notes += more
    nums, labels = _tokens(page, R)
    segs = [e for e in els if e["type"] == "seg" and e["dir"]]
    ycal, xcal = _axis(nums, segs, "y", y_scale), _axis(nums, segs, "x", x_scale)
    xa, ya = _Axis(xcal), _Axis(ycal)
    used = {id(t["mark"]) for c in (xcal, ycal) for t in c["ticks"] if t["mark"]}
    on_axes = {t["box"] for c in (xcal, ycal) for t in c["ticks"]}
    apart = [n["text"] for n in nums if n["box"] not in on_axes and (n["power"] or "e" in n["text"].lower())]
    if apart:
        notes.append(f"a power of ten printed apart from the tick labels ({', '.join(apart)}) is not applied: if it is "
                     "an axis multiplier, multiply that axis's values by it")

    # the plot area: right of the y labels, above the x labels, moved onto the axis lines when they are drawn
    left = max(t["box"][2] for t in ycal["ticks"])
    bottom = min(t["box"][1] for t in xcal["ticks"])
    right, top = R.x1, R.y0
    long_v = [s for s in segs if s["dir"] == "v" and _grey(s["stroke"] or s["fill"])
              and abs(s["p1"][1] - s["p0"][1]) >= AXIS_FRAC * (bottom - top)]
    long_h = [s for s in segs if s["dir"] == "h" and _grey(s["stroke"] or s["fill"])
              and abs(s["p1"][0] - s["p0"][0]) >= AXIS_FRAC * (right - left)]
    near = [s["p0"][0] for s in long_v if left - 1 <= s["p0"][0] <= left + 30]
    left = min(near) if near else left
    near = [s["p0"][1] for s in long_h if bottom - 30 <= s["p0"][1] <= bottom + 1]
    bottom = max(near) if near else bottom
    axis_x = {round(s["p0"][0], 1) for s in long_v}
    axis_y = {round(s["p0"][1], 1) for s in long_h}
    used |= {id(s) for s in long_v + long_h}
    for s in segs:            # tick marks: short grey strokes touching an axis line
        if id(s) in used or not _grey(s["stroke"] or s["fill"]):
            continue
        length = math.dist(s["p0"], s["p1"])
        if length <= TICK_MAX:
            ends = (s["p0"][1], s["p1"][1]) if s["dir"] == "v" else (s["p0"][0], s["p1"][0])
            lines = axis_y if s["dir"] == "v" else axis_x
            if any(abs(e - a) <= 1.0 for e in ends for a in lines):
                used.add(id(s))

    def inside(x, y):
        return left - 0.5 <= x <= right + 0.5 and top - 0.5 <= y <= bottom + 0.5

    data = [e for e in els if id(e) not in used]
    # legend entries: a swatch (marker, short line, small patch) with a text label just right of it
    legend: list[dict] = []
    taken: set[int] = set()
    for lb in sorted(labels, key=lambda b: (b["box"][1], b["box"][0])):
        x0, y0, x1, y1 = lb["box"]
        sw = []
        for e in data:          # everything drawn in the swatch's place: a short line, a marker, a patch, a bar's cap
            bx = _ebox(e)
            if (id(e) not in taken and x0 - 32 <= bx[0] and bx[2] <= x0 + 0.5 and bx[3] - bx[1] <= y1 - y0 + 6
                    and y0 - 2 <= (bx[1] + bx[3]) / 2 <= y1 + 2):
                sw.append(e)
        keys = []
        for e in sw:
            bx = _ebox(e)
            if e["type"] in ("seg", "curve") and bx[3] - bx[1] < 0.5:        # a short horizontal line
                keys.append(("line", e["stroke"], e["width"], e["dashes"]))
            elif e["type"] in ("marker", "bar"):
                keys.append(_key(e))
                if e["type"] == "bar" or e["shape"] == "square":
                    keys.append(("bars", e["fill"]))
        if keys:
            taken |= {id(e) for e in sw}
            legend.append({"label": lb["text"], "keys": keys, "box": lb["box"]})
    # the legend's frame: a closed outline around a legend label
    for e in data:
        if e["type"] == "curve" and _closed(e["segs"]) and any(
                e["box"][0] <= lg["box"][0] and lg["box"][2] <= e["box"][2] and e["box"][1] <= lg["box"][1]
                and lg["box"][3] <= e["box"][3] for lg in legend):
            taken.add(id(e))
    data = [e for e in data if id(e) not in taken]

    markers = [e for e in data if e["type"] == "marker" and inside(e["x"], e["y"])]
    bars = [e for e in data if e["type"] == "bar" and inside((e["box"][0] + e["box"][2]) / 2, e["box"][1])]
    curves = [e for e in data if e["type"] == "curve" and inside((e["box"][0] + e["box"][2]) / 2, (e["box"][1] + e["box"][3]) / 2)]
    lines = [e for e in data if e["type"] == "seg" and inside(*e["p0"]) and inside(*e["p1"])]
    # bars: the value end is the end away from the baseline the bars share (or the zero line)
    base = None
    if bars:
        edges = Counter(round(v, 1) for b in bars for v in (b["box"][1], b["box"][3]))
        common = [v for v, n in edges.most_common() if n >= 2]
        zero = ya.page(0.0)
        if common and (len(bars) > 1):
            on = [v for b in bars for v in (b["box"][1], b["box"][3]) if round(v, 1) == common[0]]
            base = sum(on) / len(on)
        elif zero is not None and any(abs(zero - v) < 0.2 for v in edges):
            base = zero
    anchors = [(m, m["x"], m["y"]) for m in markers]
    for b in bars:
        y0, y1 = b["box"][1], b["box"][3]
        b["value_y"] = None if base is None else (y0 if abs(y1 - base) < 0.2 else y1 if abs(y0 - base) < 0.2 else None)
        anchors.append((b, (b["box"][0] + b["box"][2]) / 2, b["value_y"] if b["value_y"] is not None else y0))
    # error bars: vertical strokes through a marker's centre or a bar's value end, at its x; caps at their ends
    errs: dict[int, list] = {}
    loose = []
    for s in [s for s in lines if s["dir"] == "v"]:
        x, lo, hi = s["p0"][0], min(s["p0"][1], s["p1"][1]), max(s["p0"][1], s["p1"][1])
        cand = [(a, ax, ay) for a, ax, ay in anchors if abs(ax - x) <= 0.75 and lo - 1 <= ay <= hi + 1]
        if not cand:
            loose.append(s)
            continue
        col = s["stroke"] or s["fill"]
        a = min(cand, key=lambda c: (_key(c[0])[1] != col, abs((lo + hi) / 2 - c[2])))[0]
        errs.setdefault(id(a), []).append(s)
    ends = {(round(s["p0"][0], 1), round(y, 1)) for v in errs.values() for s in v for y in (s["p0"][1], s["p1"][1])}
    caps = [s for s in lines if s["dir"] == "h" and math.dist(s["p0"], s["p1"]) <= 1.5 * MARKER_MAX
            and (round((s["p0"][0] + s["p1"][0]) / 2, 1), round(s["p0"][1], 1)) in ends]
    capped = {(round((s["p0"][0] + s["p1"][0]) / 2, 1), round(s["p0"][1], 1)) for s in caps}
    loose += [s for s in lines if s["dir"] != "v" and s not in caps]

    def err(a) -> dict | None:
        v = errs.get(id(a))
        if not v:
            return None
        ys = [y for s in v for y in (s["p0"][1], s["p1"][1])]
        x = v[0]["p0"][0]
        lo, hi = sorted((ya.data(max(ys)), ya.data(min(ys))))
        return {"low": _sig(lo), "high": _sig(hi), "u_low": ya.u(lo), "u_high": ya.u(hi),
                "caps": all((round(x, 1), round(y, 1)) in capped for y in (max(ys), min(ys)))}

    groups: dict[tuple, list] = {}
    for e in markers + bars + curves + loose:
        groups.setdefault(_key(e), []).append(e)
    series = []
    for n, key in enumerate(sorted(groups, key=lambda k: tuple(str(x) for x in k)), 1):
        items = groups[key]
        sid = f"s{n}"
        s = {"id": sid, **_series_fields(key)}
        if key[0] == "markers":
            pts, seen = [], set()
            for m in sorted(items, key=lambda m: (m["x"], m["y"])):
                if (round(m["x"], 2), round(m["y"], 2)) in seen:
                    continue                           # a marker drawn twice (fill, then outline)
                seen.add((round(m["x"], 2), round(m["y"], 2)))
                x, y = xa.data(m["x"]), ya.data(m["y"])
                p = {"id": f"{sid}.m{len(pts) + 1}", "x": _sig(x), "y": _sig(y), "u_x": xa.u(x), "u_y": ya.u(y)}
                if err(m):
                    p["error_bar"] = err(m)
                pts.append(p)
            s["markers"] = pts
        elif key[0] == "bars":
            out = []
            for b in sorted(items, key=lambda b: b["box"][0]):
                x0, y0, x1, y1 = b["box"]
                lo, hi = sorted((ya.data(y0), ya.data(y1)))
                xc = xa.data((x0 + x1) / 2)
                bar = {"id": f"{sid}.b{len(out) + 1}", "x": _sig(xc), "u_x": xa.u(xc),
                       "x_from": _sig(xa.data(x0)), "x_to": _sig(xa.data(x1)), "y_low": _sig(lo), "y_high": _sig(hi)}
                if b["value_y"] is not None:
                    v = ya.data(b["value_y"])
                    bar.update(value=_sig(v), u_value=ya.u(v), baseline=_sig(ya.data(base)))
                if err(b):
                    bar["error_bar"] = err(b)
                out.append(bar)
            s["bars"] = out
        elif key[0] == "line":
            cs = []
            for c in items:
                verts = [_start(c["segs"][0])] + [_end(sg) for sg in c["segs"]]
                xs = [v[0] for v in verts]
                rev = sum(1 for a, b, d in zip(xs, xs[1:], xs[2:]) if (b - a) * (d - b) < 0)
                step = max(1, math.ceil(len(verts) / max_points))
                shown = verts[::step] if step == 1 or verts[::step][-1] == verts[-1] else verts[::step] + [verts[-1]]
                cv = {"id": f"{sid}.c{len(cs) + 1}", "n_vertices": len(verts),
                      "vertices": [[_sig(xa.data(px)), _sig(ya.data(py))] for px, py in shown],
                      "bezier": any(sg[0] == "c" for sg in c["segs"]), "closed": _closed(c["segs"]),
                      "x_reversals": rev}
                if step > 1:
                    cv["vertices_shown"] = f"every {step}th of {len(verts)} (with the last); use --max-points for all"
                if sample_x:
                    cv["samples"] = [{"x": _sig(X), "crossings": _sample(c["segs"], X, xa, ya)} for X in sample_x]
                cs.append(cv)
            s["curves"] = cs
        else:
            out = []
            for sg in items:
                (x0, y0), (x1, y1) = sg["p0"], sg["p1"]
                out.append({"from": [_sig(xa.data(x0)), _sig(ya.data(y0))], "to": [_sig(xa.data(x1)), _sig(ya.data(y1))]})
            s["segments"] = out
        series.append(s)

    # legend labels, and what cannot be told apart
    ambiguous: list[str] = []
    by_key = {}
    for s, key in zip(series, sorted(groups, key=lambda k: tuple(str(x) for x in k))):
        by_key[key] = s
    for lg in legend:
        hit = [by_key[k] for k in lg["keys"] if k in by_key]
        lg["series"] = sorted({s["id"] for s in hit})
        for s in hit:
            s.setdefault("legend", [])
            if lg["label"] not in s["legend"]:
                s["legend"].append(lg["label"])
        if not hit:
            notes.append(f"legend entry {lg['label']!r}: no data drawn in its style in the region (read it by eye)")
    for s in series:
        if len(s.get("legend", [])) > 1:
            ambiguous.append(f"{s['id']} is drawn like the legend entries {s['legend']}: they cannot be told apart here")
    by_colour: dict[tuple, list] = {}
    for s in series:
        if s["kind"] in ("markers", "line", "bars"):
            by_colour.setdefault((s["kind"], s["colour"]), []).append(s)
    for (kind, colour), ss in sorted(by_colour.items(), key=lambda kv: str(kv[0])):
        if len(ss) < 2:
            continue
        ids = [s["id"] for s in ss]
        for s in ss:
            s["shares_colour_with"] = [i for i in ids if i != s["id"]]
        how = ("marker shape, fill or size" if kind == "markers" else "line width or dash" if kind == "line" else "")
        if not all(len(s.get("legend", [])) == 1 for s in ss):
            ambiguous.append(f"{', '.join(ids)} share the colour {colour} and differ only by {how or 'position'}; no "
                             "legend label tells each apart: assign them from the caption or the legend by eye")

    fmt_ticks = lambda a: ", ".join(t["label"] for t in a.cal["ticks"])     # noqa: E731
    note = (f"read from the PDF's drawn paths by `scale pages vector` (scale-catal {__version__}); x axis "
            f"{xa.cal['fit']['scale']}, ticks {fmt_ticks(xa)}; y axis {ya.cal['fit']['scale']}, ticks {fmt_ticks(ya)}; "
            f"standard uncertainty a/√3 with a = {_sig(xa.half, 2)} pt (x), {_sig(ya.half, 2)} pt (y)")
    return {
        "pdf_page": page_no, "region": list(region), "read_from": "drawn paths (vector)",
        "calibration": {"x": xa.describe(), "y": ya.describe()},
        "series": series,
        "legend": [{"label": lg["label"], "series": lg["series"]} for lg in legend],
        "ambiguous": ambiguous,
        "notes": notes,
        "evidence": {"kind": "figure", "reading": "vision", "region": [round(v, 4) for v in region], "note": note},
        "how_to_record": "Choose the series and points the source's figure means (the tool does not say which material "
                         "or condition a series is); record each value with qualifier approximate, its u as uncertainty "
                         "(standard_uncertainty, type_b), and figure evidence: the evidence block above with a locator "
                         "naming the figure and panel and a transcription naming the series and point read (e.g. "
                         "'s2.m3: x = 2, y = 0.531'). A value between curve vertices is interpolated: say so in the note.",
    }
