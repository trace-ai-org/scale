"""One image of a figure cut into its panels, so that each is read at a size where its marks can be told apart.

A figure of eight panels shown whole to a model leaves each a few hundred pixels: ticks, crossing lines and small
symbols run together. :func:`cut` finds the white gutters that part the panels (a recursive split at the widest
gutter, first the rows, then the columns), and gives each piece with a little of its surroundings. A gutter inside a
plot, between an axis and its title, is told from one between panels by what it would leave: a piece must be large
enough to be a panel, and a strip that is not (a title, a legend, a row of tick labels) stays with its nearest
neighbour. Where labels close the gutters, the plots' own axes part the panels (:func:`_by_axes`). A figure with neither
stays whole. Pure image work: no model, no text.
"""
from __future__ import annotations

from . import digitize

LEAST = 0.13          # a panel is at least this share of the figure's width and of its height
GUTTER = 0.006        # a gutter is at least this share of the figure's longer side
WHITE = 245
MOST = 16             # more pieces than this: tiles of a micrograph, not panels


def _blank_runs(on, least: int) -> list[tuple[int, int]]:
    """The runs of blank rows (or columns) strictly inside the content, at least ``least`` long."""
    out, start = [], None
    n = len(on)
    first = next((i for i in range(n) if on[i]), n)
    last = next((i for i in range(n - 1, -1, -1) if on[i]), -1)
    for i in range(first, last + 1):
        if not on[i] and start is None:
            start = i
        elif on[i] and start is not None:
            if i - start >= least:
                out.append((start, i))
            start = None
    return out


def _trim(np, ink, b):
    x0, y0, x1, y1 = b
    part = ink[y0:y1, x0:x1]
    r, c = np.flatnonzero(part.any(1)), np.flatnonzero(part.any(0))
    return (x0 + int(c[0]), y0 + int(r[0]), x0 + int(c[-1]) + 1, y0 + int(r[-1]) + 1) if len(r) else None


def _split(np, ink, b, W: int, H: int, depth: int = 0) -> list[tuple[int, int, int, int]]:
    b = _trim(np, ink, b)
    if b is None:
        return []
    x0, y0, x1, y1 = b
    if depth > 6:
        return [b]
    part, least = ink[y0:y1, x0:x1], max(4, int(GUTTER * max(W, H)))
    best = None
    for axis, on, size, need in (("y", part.any(1), y1 - y0, LEAST * H), ("x", part.any(0), x1 - x0, LEAST * W)):
        for a, c in _blank_runs(on, least):
            if a >= need and size - c >= need:           # both sides could be panels
                other = (x1 - x0) if axis == "y" else (y1 - y0)
                if best is None or (c - a) * other > best[0]:
                    best = ((c - a) * other, axis, (a + c) // 2)
    if best is None:
        return [b]
    _, axis, at = best
    halves = [(x0, y0, x1, y0 + at), (x0, y0 + at, x1, y1)] if axis == "y" else [(x0, y0, x0 + at, y1), (x0 + at, y0, x1, y1)]
    return [p for h in halves for p in _split(np, ink, h, W, H, depth + 1)]


def _by_axes(np, rgb, b) -> list[tuple[int, int, int, int]]:
    """A piece that still holds several plots, parted by their axes: each plot with everything up to the plots beside it."""
    x0, y0, x1, y1 = b
    plots = digitize.frames(np, rgb[y0:y1, x0:x1].max(2) < digitize.DARK)
    plots = [f for f in plots if f["x1"] - f["x0"] > 0.08 * (x1 - x0) and f["y1"] - f["y0"] > 0.08 * (y1 - y0)]
    if not 1 < len(plots) <= MOST:
        return [b]
    covered = sum((f["x1"] - f["x0"]) * (f["y1"] - f["y0"]) for f in plots) / ((x1 - x0) * (y1 - y0))
    if covered < 0.35:                                   # most of it is something else: a scheme, micrographs
        return [b]
    out = []
    for f in plots:
        w, h = f["x1"] - f["x0"], f["y1"] - f["y0"]
        beside = [g for g in plots if g is not f and min(f["y1"], g["y1"]) - max(f["y0"], g["y0"]) > 0.3 * min(h, g["y1"] - g["y0"])]
        above = [g for g in plots if g is not f and min(f["x1"], g["x1"]) - max(f["x0"], g["x0"]) > 0.3 * min(w, g["x1"] - g["x0"])]
        left = max([g["x1"] for g in beside if g["x1"] <= f["x0"] + 9], default=0)
        right = min([g["x0"] for g in beside if g["x0"] >= f["x1"] - 9], default=x1 - x0)
        top = max([g["y1"] for g in above if g["y1"] <= f["y0"] + 9], default=0)
        foot = min([g["y0"] for g in above if g["y0"] >= f["y1"] - 9], default=y1 - y0)
        out.append((x0 + int(left), y0 + int(top), x0 + int(right), y0 + int(foot)))
    return out


def cut(rgb) -> list[tuple[int, int, int, int]]:
    """The panels' boxes in pixels (x0, y0, x1, y1), in reading order; one box, the whole, when nothing parts them."""
    import numpy as np
    H, W, _ = rgb.shape
    ink = rgb.min(2) < WHITE
    if not ink.any():
        return [(0, 0, W, H)]
    got = _split(np, ink, (0, 0, W, H), W, H)
    got = [q for b in got for q in (_by_axes(np, rgb, b) if (b[2] - b[0]) * (b[3] - b[1]) > 0.2 * W * H else [b])]
    if not 1 < len(got) <= MOST:
        return [(0, 0, W, H)]
    pad = max(6, int(0.03 * max(W, H)))                  # an axis title left on the other side of the cut is still seen
    got = [(max(0, a - pad), max(0, b - pad), min(W, c + pad), min(H, d + pad)) for a, b, c, d in got]
    rows: list[list] = []
    for b in sorted(got, key=lambda b: b[1]):
        if rows and b[1] < (rows[-1][0][1] + rows[-1][0][3]) / 2:
            rows[-1].append(b)
        else:
            rows.append([b])
    return [b for r in rows for b in sorted(r)]
