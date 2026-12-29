"""A by-eye reading of a plot image made precise by measuring the image (needs numpy, the ``search`` extra).

    points, how = refine(rgb, reading)     # rgb: height x width x 3; reading: scale.rasterfigure.parse's, with tick labels

A vision model names well (panels, legends, which marker is which) and measures less well. Here code measures: it finds
each plot's axes and tick marks, fits the tick labels the model read to them, and moves each point the model read to the
marker, bar end or curve of its series' colour that is drawn there. Nothing is invented: a point keeps the model's value

- when its panel has no axes that fit the labels read (every label must fall on a tick, on a linear or log scale);
- when nothing of the series' colour is drawn within reach (:data:`REACH` of the axis) of where the model saw it.

A measured point has ``measured: True`` and the measurement's own uncertainty.
"""
from __future__ import annotations

import math
from itertools import combinations

REACH = 0.045          # share of the axis a point may move from where the model saw it
DARK = 120             # the brightest channel of an axis line's pixel


def _groups(on) -> list[tuple[int, int]]:
    """(first, last) of each run of True."""
    import numpy as np
    d = np.flatnonzero(np.diff(np.concatenate(([False], np.asarray(on, bool), [False])).astype(np.int8)))
    return list(zip(d[::2].tolist(), (d[1::2] - 1).tolist()))


def _long_runs(np, dark, least: int) -> list[tuple[int, int, int, int]]:
    """Straight dark lines along rows: (first row, last row, first column, last column), neighbouring rows joined."""
    runs = []
    for r in np.flatnonzero(dark.sum(1) >= least):
        d = np.diff(np.concatenate(([0], dark[r].astype(np.int8), [0])))
        a, z = np.flatnonzero(d == 1), np.flatnonzero(d == -1) - 1
        runs += [[r, r, int(i), int(j)] for i, j in zip(a, z) if j - i + 1 >= least]
    out: list[list[int]] = []
    for q in runs:
        for o in out:
            if q[0] - o[1] <= 1 and min(q[3], o[3]) - max(q[2], o[2]) > 0.8 * (o[3] - o[2]):
                o[1], o[2], o[3] = q[0], min(o[2], q[2]), max(o[3], q[3])
                break
        else:
            out.append(list(q))
    return [tuple(int(v) for v in o) for o in out if o[1] - o[0] <= 12]


def frames(np, dark) -> list[dict]:
    """The plots of an image: a left axis and a bottom axis that meet. {"x0", "x1", "y0", "y1"} the axis lines' pixels."""
    H, W = dark.shape
    rows = _long_runs(np, dark, max(60, W // 12))
    cols = _long_runs(np, dark.T, max(60, H // 12))
    near = 6
    found = []
    for cx0, cx1, cy0, cy1 in cols:
        for ry0, ry1, rx0, rx1 in rows:
            if -45 <= rx0 - cx0 <= near and -near <= cy1 - ry1 <= 45 and cx1 - cx0 <= 8 and ry1 - ry0 <= 8:
                found.append({"x0": (cx0 + cx1) / 2, "x1": rx1, "y0": cy0, "y1": (ry0 + ry1) / 2, "w": max(1, cx1 - cx0 + 1)})
    for a0, a1, ay0, ay1 in cols:                        # a frame whose bottom line is drawn over: its two sides
        for b0, b1, by0, by1 in cols:
            if b0 - a1 > W // 12 and abs(ay0 - by0) <= 3 and abs(ay1 - by1) <= 3 and ay1 - ay0 > H // 6 \
                    and any(abs(q[0] - ay0) <= 3 and q[2] <= a1 + 3 and q[3] >= b0 - 3 for q in rows):
                w = max(1, a1 - a0 + 1)
                found.append({"x0": (a0 + a1) / 2, "x1": b1, "y0": ay0, "y1": ay1 - w / 2 + 0.5, "w": w})
    found.sort(key=lambda f: -(f["x1"] - f["x0"]) * (f["y1"] - f["y0"]))
    out: list[dict] = []
    for f in found:                                      # an inset or a box drawn inside a plot is not another plot
        if not any(o["x0"] - 9 <= f["x0"] and f["x1"] <= o["x1"] + 9 and o["y0"] - 9 <= f["y0"] and f["y1"] <= o["y1"] + 9 for o in out):
            out.append(f)
    rows_: list[list[dict]] = []
    for f in sorted(out, key=lambda f: f["y1"]):
        if rows_ and abs(f["y1"] - rows_[-1][0]["y1"]) < 0.35 * (f["y1"] - f["y0"]):
            rows_[-1].append(f)
        else:
            rows_.append([f])
    return [f for r in rows_ for f in sorted(r, key=lambda f: f["x0"])]


def _ticks(np, dark, f: dict, axis: str) -> list[list[tuple[float, int]]]:
    """Tick marks of an axis, those outside the frame and those inside: (position, length)."""
    H, W = dark.shape
    best: list[list[tuple[float, int]]] = []
    for side in (-1, 1):
        at = f["x1"] - f["w"] / 2 + 0.5 if axis == "y2" else f["x0"] if axis == "y" else f["y1"]
        lo, hi = (f["y0"], f["y1"]) if axis != "x" else (f["x0"], f["x1"])
        first = int(round(at + (side if axis == "y" else -side) * (f["w"] / 2 + 2)))
        step = side if axis == "y" else -side
        a, z = max(0, int(lo) - 3), int(hi) + 4
        line = [dark[a:z, c] if axis != "x" else dark[c, a:z] for c in range(first, first + step * 40, step)
                if 0 <= c < (W if axis != "x" else H)]
        got: list[tuple[float, int]] = []
        best.append(got)
        if len(line) < 3:
            continue
        for i, j in _groups(line[0] & line[1] & line[2]):
            if j - i <= 9:
                m = (i + j) // 2
                n = next((k for k, q in enumerate(line) if not q[m]), len(line))
                if n < 38:
                    got.append((a + (i + j) / 2, n))
    return best


def _label_centres(np, ink, f: dict, axis: str, skip: int) -> list[float]:
    """Centres of the tick labels printed beside an axis."""
    H, W = ink.shape
    if axis == "y2":                                     # the right axis, read as a left one in the mirror
        g = dict(f, x0=W - 1 - (f["x1"] - f["w"] / 2 + 0.5))
        return _label_centres(np, ink[:, ::-1], g, "y", skip)
    if axis == "y":
        z = max(1, int(f["x0"] - f["w"] / 2 - skip - 2))
        size = max(8, int((f["y1"] - f["y0"]) * 0.02))
        a = max(0, z - 6 * size)
        cols = [c for c in range(z - 1, a, -1) if ink[max(0, int(f["y0"]) - 8):int(f["y1"]) + 9, c].any()]
        if not cols:
            return []
        edge = cols[0]
        top = max(0, int(f["y0"]) - 12)
        on = ink[top:min(H, int(f["y1"]) + 13), max(0, edge - 2 * size):edge + 1].any(1)
        return [top + (i + j) / 2 for i, j in _groups(on) if j - i >= 4]
    top = min(H - 1, int(f["y1"] + f["w"] / 2 + skip + 2))
    left = max(0, int(f["x0"]) - 40)
    band = ink[top:min(H, top + int(0.3 * (f["y1"] - f["y0"])) + 20), left:min(W, int(f["x1"]) + 41)]
    lines = [g for g in _groups(band.any(1)) if g[1] - g[0] >= 5]
    if not lines:
        return []
    i, j = lines[0]
    gap = max(4, int(0.75 * (j - i + 1)))
    words: list[list[int]] = []
    for a, z in _groups(band[i:j + 1].any(0)):
        if words and a - words[-1][1] <= gap:
            words[-1][1] = z
        else:
            words.append([a, z])
    return [left + (a + z) / 2 for a, z in words]


def calibrate(np, dark, ink, f: dict, axis: str, labels: list[float], falls: bool = False) -> dict | None:
    """The scale of an axis from its tick labels: {"a", "b", "log", "res"} with position = a*v + b. ``falls``: the numbers
    fall from left to right, or from the bottom up (a binding energy, a wavenumber)."""
    vals = sorted(set(labels))
    if len(vals) < 2:
        return None
    outside, inside = _ticks(np, dark, f, axis)
    skip = max((n for _, n in outside if n < 24), default=0)
    centres = _label_centres(np, ink, f, axis, skip)
    ends = (f["y0"] + f["w"] / 2, f["y1"]) if axis != "x" else (f["x0"], f["x1"] - f["w"] / 2)
    even = _even(vals)
    sets = []
    for side in (outside, inside):
        lengths = [n for _, n in side]                   # major ticks: the longest length two of them share
        longest = max((n for n in lengths if sum(abs(n - q) <= 1 for q in lengths) >= 2), default=max(lengths, default=0))
        if side:
            sets += [[p for p, n in side if n >= 0.8 * longest], [p for p, _ in side]]
    fits = [got for pos in sets if (got := _fit(vals, _with(pos, ends), centres, axis, f, even, falls))]
    if not fits:                                         # no tick marks that fit: the labels' own centres
        got = _fit(vals, centres, centres, axis, f, even, falls) if len(centres) == len(vals) else None
        return got and dict(got, res=got["res"] + 1.0)
    return min(fits, key=lambda g: g["key"])


def _with(pos: list[float], ends: tuple[float, float]) -> list[float]:
    """The ticks and the axis' own ends: a label there often has no mark of its own."""
    return sorted([p for p in pos if all(abs(p - e) > 4 for e in ends)] + list(ends))


def _even(vals: list[float]) -> str | None:
    """"log" or "linear" when the labels' own spacing says so."""
    if len(vals) < 3:
        return "log" if vals[0] > 0 and vals[-1] / vals[0] >= 10 and all(abs(math.log10(v) - round(math.log10(v))) < 1e-9 for v in vals) else None
    d = [b - a for a, b in zip(vals, vals[1:])]
    if max(d) - min(d) <= 0.02 * max(d):
        return "linear"
    if vals[0] > 0:
        q = [math.log10(b / a) for a, b in zip(vals, vals[1:])]
        if max(q) - min(q) <= 0.05 * max(q):
            return "log"
    return None


def _fit(vals, pos, centres, axis: str, f: dict, even: str | None, falls: bool = False) -> dict | None:
    """The best linear or logarithmic scale that puts every label on a tick beside its own print."""
    span = (f["y1"] - f["y0"]) if axis != "x" else (f["x1"] - f["x0"])
    best = None
    for log in (False, True):
        if (log and vals[0] <= 0) or (even == "log" and not log) or (even == "linear" and log):
            continue
        v = [math.log10(x) if log else x for x in vals]
        for i, j in combinations(range(len(pos)), 2):
            lo, hi = (pos[j], pos[i]) if (axis != "x") != falls else (pos[i], pos[j])
            if abs(hi - lo) < 0.15 * span:               # labels span an axis, not a corner of it
                continue
            a = (hi - lo) / (v[-1] - v[0])
            b = lo - a * v[0]
            at = [a * x + b for x in v]
            miss = max(min(abs(p - q) for q in pos) for p in at)
            if miss > max(2.5, 0.006 * span):
                continue
            off = sum(min((abs(p - c) for c in centres), default=99) for p in at) / len(at)
            if off > max(7, 0.015 * span):                # the labels are printed at their ticks
                continue
            extra = abs(len(centres) - len(v))
            key = (off + 3 * miss + (0 if len(v) > 2 else 4) + min(extra, 5) * 0.5, log)
            if best is None or key < best[0]:
                best = (key, a, b, log, miss)
    if best is None:
        return None
    _, a, b, log, miss = best
    if len(vals) == 2 and len(centres) not in (2, 3):
        return None
    return {"a": a, "b": b, "log": log, "res": miss, "key": best[0]}


def _to(c: dict, v: float) -> float | None:
    if c["log"]:
        return c["a"] * math.log10(v) + c["b"] if v > 0 else None
    return c["a"] * v + c["b"]


def _back(c: dict, p: float) -> float:
    v = (p - c["b"]) / c["a"]
    return 10 ** v if c["log"] else v


def _mask(np, rgb, colour):
    d = np.abs(rgb.astype(np.int16) - np.array(colour, np.int16)).max(2)
    return d <= 42


def _palette(np, rgb, f: dict, least: int = 50) -> list[tuple[tuple, int]]:
    """The colours a plot is drawn in, with their pixels: no paper white, and no faded edge of a stronger colour."""
    y0, y1, x0, x1 = int(f["y0"] + f["w"]) + 1, int(f["y1"] - f["w"]), int(f["x0"] + f["w"]) + 1, int(f["x1"] - f["w"])
    px = rgb[y0:y1, x0:x1].reshape(-1, 3)
    px = px[px.min(1) < 216]
    if not len(px):
        return []
    q, n = np.unique(px // 12, axis=0, return_counts=True)
    order = np.argsort(-n, kind="stable")
    out: list[list] = []
    for i in order:
        c = q[i].astype(float) * 12 + 6
        for o in out:
            if np.abs(c - o[0]).max() <= 30:
                o[1] += int(n[i])
                break
        else:
            if n[i] >= 8:
                out.append([c, int(n[i])])
    kept = []
    for c, k in out:
        faded = False
        for o, m in out:
            if o is c or m < 0.7 * k:
                continue
            t = float(np.dot(255 - c, 255 - o) / max(1.0, np.dot(255 - o, 255 - o)))      # c = white + t (o - white)
            if 0.05 < t < 0.93 and np.abs((255 - c) - t * (255 - o)).max() <= 22 and k < 0.8 * m:
                faded = True
        if not faded and k >= least:
            kept.append((tuple(int(v) for v in c), k))
    return kept[:24]


def _hue_gap(a, b) -> float:
    """How different two colours look: their hue and greyness count more than their lightness."""
    ma, mb = sum(a) / 3, sum(b) / 3
    return math.sqrt(sum(((x - ma) - (y - mb)) ** 2 for x, y in zip(a, b))) + 0.35 * abs(ma - mb)


def _rgb(text) -> tuple | None:
    return tuple(int(text[i:i + 2], 16) for i in (1, 3, 5)) if isinstance(text, str) and len(text) == 7 else None


def _colours(np, rgb, f: dict, seeds: dict[str, list[tuple[float, float]]], said: dict[str, tuple | None] | None = None) -> dict[str, tuple]:
    """The colour each series is drawn in: of the plot's palette, the one that is there at its points and not at the
    others', and closest to the colour the model named."""
    said = said or {}
    r = max(6, int(0.03 * (f["y1"] - f["y0"])))
    H, W, _ = rgb.shape
    palette = [c for c, _ in _palette(np, rgb, f)]
    if not palette:
        return {}
    spots: dict[str, list[list[int]]] = {}
    for s, pts in seeds.items():
        for x, y in pts:
            x, y = int(round(x)), int(round(y))
            w = rgb[max(0, y - r):min(H, y + r + 1), max(0, x - r):min(W, x + r + 1)].reshape(-1, 3).astype(np.int16)
            spots.setdefault(s, []).append([int((np.abs(w - np.array(c, np.int16)).max(1) <= 30).sum()) for c in palette])
    ranked = []
    for s, here in spots.items():
        rest = [p for t, ps in spots.items() if t != s for p in ps]
        for k, c in enumerate(palette):
            share = sum(p[k] >= 6 for p in here) / len(here)
            mine = sum(min(p[k], 60) for p in here) / (60 * len(here))
            theirs = sum(p[k] >= 6 for p in rest) / len(rest) if rest else 0
            like = min(_hue_gap(c, said[s]) / 90, 1.5) if said.get(s) else 0.5
            if share >= 0.25 and like < 1.3:
                ranked.append((share + 0.6 * mine - 0.5 * theirs - 1.4 * like - (0.15 if max(c) - min(c) <= 14 and not said.get(s) else 0), s, k))
    out: dict[str, tuple] = {}
    taken: dict[int, str] = {}
    for _, s, k in sorted(ranked, reverse=True):
        if s in out:
            continue
        if k in taken and said.get(s) and said.get(taken[k]) and _hue_gap(said[s], said[taken[k]]) > 60:
            continue                                     # two series named in different colours do not share one
        out[s] = palette[k]
        taken[k] = s
    return out


def _box_sum(np, m, k: int):
    c = np.pad(m.astype(np.int32).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    H, W = m.shape
    h = k // 2
    y0, y1 = np.clip(np.arange(H) - h, 0, H), np.clip(np.arange(H) + h + 1, 0, H)
    x0, x1 = np.clip(np.arange(W) - h, 0, W), np.clip(np.arange(W) + h + 1, 0, W)
    return c[y1][:, x1] - c[y0][:, x1] - c[y1][:, x0] + c[y0][:, x0]


def _marker_size(np, m, seeds, height: float, width: float) -> tuple[int | None, list]:
    """The side of a square that fits inside the series' markers, and the markers it finds; (None, []) for a bare line.
    The largest size that finds at least half as many markers along the points as the model read."""
    path = sorted(seeds)
    lengths = [z - a + 1 for c in range(0, m.shape[1], 3) for a, z in _groups(m[:, c])]
    thick = sorted(lengths)[len(lengths) // 2] if lengths else 0
    near = lambda k: [q for q in find_markers(np, m, k) if _near_path(path, q, 0.09 * height, 0.06 * width)]
    for k in (31, 25, 21, 17, 15, 13, 11, 9, 7):
        if k < 1.6 * thick and len(lengths) > 0.15 * m.shape[1]:
            break
        got = near(k)
        if len(got) >= max(2, 0.5 * len(path)):
            less = max(7, int(0.8 * k) | 1)              # a marker partly drawn over still holds a smaller square
            more = near(less) if less >= 1.6 * thick or len(lengths) <= 0.15 * m.shape[1] else got
            return (less, more) if len(more) <= 1.6 * len(got) else (k, got)
    return None, []


def _snap_marker(np, s, x: float, y: float, rx: int, ry: int, least: float):
    """The centre of the best filled square near (x, y): nearer is better among equals."""
    y0, x0 = max(0, int(y) - ry), max(0, int(x) - rx)
    w = s[y0:int(y) + ry + 1, x0:int(x) + rx + 1]
    if not w.size or w.max() < least:
        return None
    yy, xx = np.mgrid[y0:y0 + w.shape[0], x0:x0 + w.shape[1]]
    d = np.hypot((yy - y) / max(ry, 1), (xx - x) / max(rx, 1))
    v = w / w.max() - 0.35 * d
    i = np.unravel_index(v.argmax(), v.shape)
    top = w[i]
    near = (w >= 0.97 * top) & (np.hypot(yy - yy[i], xx - xx[i]) <= 7)
    return float(xx[near].mean()), float(yy[near].mean())


def _filled(np, m, most: int = 34):
    """The mask with small holes closed: an open marker becomes a full one."""
    out = m.copy()
    H, W = m.shape
    for y0, y1, x0, x1, n, runs in _parts4(np, ~m):
        if y1 - y0 < most and x1 - x0 < most and n >= 6 and y0 > 0 and x0 > 0 and y1 < H - 1 and x1 < W - 1:
            for y, a, z in runs:
                out[y, a:z + 1] = True
    return out


def _parts4(np, m):
    """:func:`_parts` without diagonal steps: a background does not leak through the corner of an outline."""
    wide = np.zeros((m.shape[0], 2 * m.shape[1] + 1), bool)          # doubled columns: a diagonal is two apart
    wide[:, 1::2] = m
    wide[:, 2:-1:2] = m[:, 1:] & m[:, :-1]
    return [(a, b, c // 2, (d - 1) // 2, n, [(y, p // 2, (q - 1) // 2) for y, p, q in runs]) for a, b, c, d, n, runs in _parts_strict(np, wide)]


def _parts_strict(np, m):
    parent: list[int] = []
    runs: list[tuple[int, int, int]] = []

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    last: list[int] = []
    d = np.diff(np.pad(m.astype(np.int8), ((0, 0), (1, 1))), axis=1)
    for y in range(m.shape[0]):
        now = []
        for a, z in zip(np.flatnonzero(d[y] == 1).tolist(), (np.flatnonzero(d[y] == -1) - 1).tolist()):
            i = len(runs)
            runs.append((y, a, z))
            parent.append(i)
            for j in last:
                if runs[j][1] <= z and a <= runs[j][2]:
                    parent[root(j)] = root(i)
            now.append(i)
        last = now
    out: dict[int, list] = {}
    for i, (y, a, z) in enumerate(runs):
        o = out.setdefault(root(i), [y, y, a, z, 0, []])
        o[1], o[2], o[3], o[4] = y, min(o[2], a), max(o[3], z), o[4] + z - a + 1
        o[5].append((y, a, z))
    return [tuple(o) for o in out.values()]


def find_markers(np, m, k: int) -> list[tuple[float, float]]:
    """Every marker of a colour's mask: the places a square of side ``k`` is nearly full, each at its symbol's middle."""
    s = _box_sum(np, m, k)
    least = 0.8 * k * k
    out = []
    while True:
        i = int(s.argmax())
        y, x = divmod(i, s.shape[1])
        top = s[y, x]
        if top < least or len(out) >= 200:
            return out
        a, b = max(0, y - k // 2), max(0, x - k // 2)
        w = s[a:y + k // 2 + 1, b:x + k // 2 + 1] >= 0.985 * top
        yy, xx = np.nonzero(w)
        cx, cy = b + float(xx.mean()), a + float(yy.mean())
        up = next((r for r in _groups(m[:, int(round(cx))]) if r[0] <= cy <= r[1]), None)
        if up and up[1] - up[0] <= 3.2 * k and abs((up[0] + up[1]) / 2 - cy) <= 0.4 * k:
            cy = (up[0] + up[1]) / 2                     # a triangle's middle is not where a square fits best
        out.append((cx, cy))
        q = int(1.1 * k)
        s[max(0, y - q):y + q + 1, max(0, x - q):x + q + 1] = 0


def _runs_at(m, col: int) -> list[tuple[int, int]]:
    return _groups(m[:, col])


def _drawn_bars(np, m, f: dict) -> list[tuple[float, float]]:
    """The bars of one colour from left to right: (top row, bottom row)."""
    y1 = int(f["y1"] - f["w"] / 2)
    spans: list[list] = []                               # columns whose colour runs agree: [x first, x last, tops, bottoms]
    for x in range(int(f["x0"]) + 3, int(f["x1"]) - 1):
        got = [r for r in _groups(_close(np, m[int(f["y0"]):y1 + 1, x])) if r[1] - r[0] >= 2]
        if not got:
            continue
        a, z = max(got, key=lambda r: r[1] - r[0])
        a, z = a + int(f["y0"]), z + int(f["y0"])
        if spans and x - spans[-1][1] <= 2 and abs(a - spans[-1][2][-1]) <= 2 and abs(z - spans[-1][3][-1]) <= 2:
            spans[-1][1] = x
            spans[-1][2].append(a)
            spans[-1][3].append(z)
        else:
            spans.append([x, x, [a], [z]])
    wide = [s for s in spans if s[1] - s[0] >= 6]
    if not wide:
        return []
    typical = sorted(s[1] - s[0] for s in wide)[len(wide) // 2]
    return [(sorted(s[2])[len(s[2]) // 2], sorted(s[3])[len(s[3]) // 2]) for s in wide if s[1] - s[0] >= 0.6 * typical]


def _bars(bars: list[tuple[float, float]], f: dict, vals: list[tuple[int, float]], cal: dict, reach: float,
          kind: str | None = None) -> dict[int, float]:
    """For each (order, value) read, the measured value of its bar, bars and values taken left to right."""
    if not bars:
        return {}
    base = _to(cal, 0) if not cal["log"] else None
    read = []
    for top, bottom in bars:
        whole = _back(cal, top - 0.5)
        part = (bottom - top + 1.5) / abs(cal["a"]) if base is not None else whole
        read.append((whole, part))
    def fit(which: int):
        """Values matched to bars in order, a bar or a value skipped where they disagree."""
        n, k = len(vals), len(read)
        lim = reach * (f["y1"] - f["y0"])
        cost = [[(0.0, [])] * (k + 1) for _ in range(n + 1)]
        for i in range(n + 1):
            for j in range(k + 1):
                if i == j == 0:
                    continue
                opts = []
                if i:
                    c, p = cost[i - 1][j]
                    opts.append((c + 1.0, p))
                if j:
                    c, p = cost[i][j - 1]
                    opts.append((c + 0.3, p))
                if i and j:
                    a, b = _to(cal, vals[i - 1][1]), _to(cal, read[j - 1][which])
                    if a is not None and b is not None and abs(a - b) <= lim:
                        c, p = cost[i - 1][j - 1]
                        opts.append((c + abs(a - b) / lim * 0.8, p + [(vals[i - 1][0], read[j - 1][which])]))
                cost[i][j] = min(opts, key=lambda o: o[0])
        return cost[n][k]
    return dict(min((fit(0), fit(1)), key=lambda o: o[0])[1]) if kind is None else dict(fit(1 if kind == "stack" else 0)[1])


def _close(np, line):
    """A column's colour with gaps of up to 3 pixels (a grid line, an error bar's cap) closed."""
    on = line.copy()
    g = _groups(~line)
    for a, z in g:
        if z - a <= 2 and a > 0 and z < len(line) - 1:
            on[a:z + 1] = True
    return on


def refine(rgb, reading: dict) -> tuple[list[dict], dict]:
    """The reading's points with those code could measure put where they are drawn (module docstring), and per panel
    what was done: {panel: {"calibrated": bool, "measured": n, "of": n}}."""
    import numpy as np
    H, W, _ = rgb.shape
    dark = rgb.max(2) < DARK
    ink = rgb.min(2) < 160
    plots = frames(np, dark)
    panels: dict[str, list[dict]] = {}
    for p in reading["points"]:
        panels.setdefault(p.get("panel") or "", []).append(p)
    axes = reading.get("panel_axes") or {}
    fits: dict[str, list[tuple[float, int, dict, dict | None]]] = {}
    names = [n for n in axes if n in panels] + [n for n in panels if n not in axes]
    for name in names:
        ax = axes.get(name) or {}
        ys, xs = _values(ax.get("yticks")), _values(ax.get("xticks"))
        for k, f in enumerate(plots):
            cy = calibrate(np, dark, ink, f, "y", ys)
            if cy is None:
                continue
            words = all(isinstance(p["x"], str) or p.get("kind") in ("bar", "stack") for p in panels[name])
            cx = None if words else calibrate(np, dark, ink, f, "x", xs)
            if cx is None and not words:
                continue
            place = _place(ax.get("at"))
            far = math.hypot(place[0] * W - (f["x0"] + f["x1"]) / 2, place[1] * H - (f["y0"] + f["y1"]) / 2) / math.hypot(W, H) if place else 0.0
            fits.setdefault(name, []).append((far, k, cy, cx))
    how, out, taken = {}, [], set()
    order = sorted(names, key=lambda n: min((t[0] for t in fits.get(n, [])), default=9))
    chosen: dict[str, tuple] = {}
    for name in order:
        rank = sorted(names).index(name)
        free = [t for t in fits.get(name, []) if t[1] not in taken]
        if len(names) == len(plots) and any(t[1] == rank for t in free):
            free = [t for t in free if t[1] == rank]     # as many plots as panels: letters run in reading order
        elif not _place((axes.get(name) or {}).get("at")) and len(free) > 1:
            free = []                                    # several plots fit and nothing says which
        free = [t for t in free if t[0] <= 0.25]
        if free:
            chosen[name] = min(free, key=lambda t: t[0])
            taken.add(chosen[name][1])
    for name in names:
        pts = panels[name]
        if name not in chosen:
            out += pts
            how[name] = {"calibrated": False, "measured": 0, "of": len(pts)}
            continue
        _, k, cy, cx = chosen[name]
        y2 = _values((axes.get(name) or {}).get("y2ticks"))
        cr = calibrate(np, dark, ink, plots[k], "y2", y2) if any(p.get("side") == "right" for p in pts) else None
        listed = {n: _values((axes.get(name) or {}).get(f"{n}ticks")) for n in ("x", "y")}
        if cx:                                           # which way the numbers run: what is drawn decides
            ways = [(_drawn_at(np, rgb, plots[k], pts, x, y), fx, fy, x, y)
                    for fx, x in ((False, cx), (True, calibrate(np, dark, ink, plots[k], "x", listed["x"], falls=True))) if x
                    for fy, y in ((False, cy), (True, calibrate(np, dark, ink, plots[k], "y", listed["y"], falls=True))) if y]
            ways.sort(key=lambda t: (-t[0], t[1] + t[2]))
            falling = any(v[0] > v[-1] for v in listed.values() if v)
            rising = next(t[0] for t in ways if not t[1] and not t[2])
            unsure = len(ways) > 1 and ways[0][0] < ways[1][0] + 0.25 if falling else ways[0][0] >= rising + 0.25
            if unsure:                                   # listed falling and the points read fit either way, or listed
                out += pts                               # rising and they fit only the other way: as read
                how[name] = {"calibrated": False, "measured": 0, "of": len(pts)}
                continue
            if falling:
                cx, cy = ways[0][3:]
        got = _panel(np, rgb, plots[k], pts, {"left": cy, "right": cr}, cx)
        out += got
        how[name] = {"calibrated": True, "measured": sum(bool(p.get("measured")) for p in got), "of": len(pts)}
    return out, how


def _drawn_at(np, rgb, f: dict, pts: list[dict], cx: dict, cy: dict) -> float:
    """The share of the points read that fall on something drawn."""
    r, on, n = max(4, int(0.02 * (f["y1"] - f["y0"]))), 0, 0
    for p in pts:
        if isinstance(p["x"], str) or p.get("side") == "right":
            continue
        x, y = _to(cx, p["x"]), _to(cy, p["y"])
        n += 1
        if x is None or y is None or not (f["x0"] < x < f["x1"] and f["y0"] < y < f["y1"]):
            continue
        w = rgb[max(0, int(y) - r):int(y) + r + 1, max(0, int(x) - r):int(x) + r + 1]
        on += bool(w.size) and int((w.min(2) < 200).sum()) >= 6
    return on / n if n else 0.0


def _doubtful(read: list[dict], got: list[dict], cx: dict, cy: dict, height: float, kind: str) -> bool:
    """Whether what was measured is not the series the model read: far from it as a whole, two values at one x, or
    most of its markers not found. The model's own reading is then kept."""
    path = sorted((_to(cx, p["x"]), _to(cy, p["y"])) for p in read
                  if not isinstance(p["x"], str) and None not in (_to(cx, p["x"]), _to(cy, p["y"])))
    if len(path) < 2:
        return False
    at = sorted((_to(cx, p["x"]), _to(cy, p["y"])) for p in got if p.get("measured") and None not in (_to(cx, p["x"]), _to(cy, p["y"])))
    if not at:
        return False
    off = []
    for x, y in at:
        x = min(max(x, path[0][0]), path[-1][0])
        for (a, b), (c, d) in zip(path, path[1:]):
            if a <= x <= c:
                off.append(abs((b + (d - b) * (x - a) / (c - a) if c > a else (b + d) / 2) - y))
                break
    if off and sorted(off)[len(off) // 2] > 0.06 * height:
        return True
    if kind == "curve":
        return False
    twice = sum(q[0] - p[0] < 2 and abs(q[1] - p[1]) > 5 for p, q in zip(at, at[1:]))
    alike = sum(q[0] - p[0] < 2 for p, q in zip(path, path[1:]))
    return twice > alike + 0.2 * len(at) or (len(path) >= 5 and len(got) < 0.5 * len(path))


def _no_frame(np, m):
    """The colour without the frame's own lines: rows near its edges that the colour fills from side to side."""
    m, h = m.copy(), m.shape[0]
    edge = max(3, int(0.02 * h))
    for y in list(range(edge)) + list(range(h - edge, h)):
        if 0 <= y < h and m[y].mean() > 0.8:
            m[y] = False
    return m


def _values(text) -> list[float]:
    out = []
    for t in str(text or "").replace("−", "-").replace("–", "-").replace(",", " ").replace("%", " ").split():
        try:
            out.append(float(t.replace("10^", "1e")))
        except ValueError:
            pass
    return out


def _place(text) -> tuple[float, float] | None:
    v = _values(text)
    return (v[0] / 100, v[1] / 100) if len(v) == 2 and all(0 <= t <= 100 for t in v) else None


def _panel(np, rgb, f: dict, pts: list[dict], cal: dict, cx: dict | None) -> list[dict]:
    """The panel's points, its bars and its lines each measured in its own way."""
    series: dict[str, list[dict]] = {}
    for p in pts:
        series.setdefault(p["series"], []).append(p)
    out: list[dict] = []
    for side in ("left", "right"):
        cy = cal.get(side)
        mine = {s: ps for s, ps in series.items() if (ps[0].get("side") or "left") == side}
        if cy is None:
            out += [p for ps in mine.values() for p in ps]
            continue
        bars = {s: ps for s, ps in mine.items() if ps[0].get("kind") in ("bar", "stack") or any(isinstance(p["x"], str) for p in ps)}
        lines = {s: ps for s, ps in mine.items() if s not in bars}
        if bars:
            fills = _bar_colours(np, rgb, f, bars, cy)
            for s, ps in bars.items():
                got = _bars(_drawn_bars(np, _mask(np, rgb, fills[s]), f), f, [(i, p["y"]) for i, p in enumerate(ps)], cy, 1.4 * REACH, ps[0].get("kind")) if s in fills else {}
                out += [dict(p, y=_sig(got[i]), u_y=_unit(cy, got[i]), measured=True) if i in got else p for i, p in enumerate(ps)]
        if lines:
            got = _lines(np, rgb, f, dict(lines), cy, cx) if cx else []
            for s, ps in lines.items():
                mine = [p for p in got if p["series"] == s]
                out += ps if not mine or _doubtful(ps, mine, cx, cy, f["y1"] - f["y0"], ps[0].get("kind")) else mine
    return out


def _unit(cal: dict, y: float) -> float | None:
    """One pixel at y, in the axis' unit."""
    at = _to(cal, y)
    return _sig(abs(_back(cal, at + 1.0) - y), 2) if at is not None else None


def _trace(np, m, path: list[tuple[float, float]], height: float, n: int = 40) -> list[tuple[float, float]]:
    """A bare curve sampled at regular x between the ends the model read: the middle of its colour, followed from its last
    place, near the way the model saw it go."""
    path = sorted(path)
    a, z = max(1, path[0][0]), min(m.shape[1] - 2, path[-1][0])
    if z - a < 20:
        return []
    xs, ys = [p[0] for p in path], [p[1] for p in path]
    out, last, middle = [], None, []
    want = {int(round(a + (z - a) * i / (n - 1))) for i in range(n)} | {int(round(min(max(x, a), z))) for x in xs}
    for x in range(int(round(a)), int(round(z)) + 1):
        runs = _groups(m[:, x])
        guess = float(np.interp(x, xs, ys))
        near = [r for r in runs if min(abs(r[0] - guess), abs(r[1] - guess), abs((r[0] + r[1]) / 2 - guess)) <= 0.12 * height]
        if last is not None:
            near = [r for r in runs if r[0] - 4 <= last[1] and r[1] + 4 >= last[0]] or near
        if not near:
            last = None
            continue
        r = min(near, key=lambda r: abs((r[0] + r[1]) / 2 - (sum(last) / 2 if last else guess)))
        last = r
        middle.append((float(x), (r[0] + r[1]) / 2))
        if x in want:
            out.append(middle[-1])
    for k in range(6, len(middle) - 6):                  # every peak and dip, where it is
        near = [y for _, y in middle[k - 6:k + 7]]
        y = middle[k][1]
        if y in (min(near), max(near)) and max(near) - min(near) > 0.02 * height and middle[k] not in out \
                and all(abs(middle[k][0] - q[0]) > 3 for q in out[-3:] if abs(q[1] - y) < 1):
            out.append(middle[k])
    return sorted(out)


def _lines(np, rgb, f: dict, series: dict[str, list[dict]], cy: dict, cx: dict) -> list[dict]:
    """Markers and curves (module docstring)."""
    height, width = f["y1"] - f["y0"], f["x1"] - f["x0"]
    ry, rx = max(4, int(REACH * height)), max(4, int(0.02 * width))
    unit = lambda y: _unit(cy, y)
    out: list[dict] = []
    seeds = {}
    for s, ps in series.items():
        seeds[s] = [(_to(cx, p["x"]), _to(cy, p["y"])) if not isinstance(p["x"], str) else (None, None) for p in ps]
    clean = {s: [q for q in v if None not in q and f["x0"] - 9 <= q[0] <= f["x1"] + 9 and f["y0"] - 9 <= q[1] <= f["y1"] + 9] for s, v in seeds.items()}
    colours = _colours(np, rgb, f, {s: v for s, v in clean.items() if v}, {s: _rgb(ps[0].get("colour")) for s, ps in series.items()})
    left, top = int(f["x0"] + f["w"] / 2 + 1), max(0, int(f["y0"]) + 1)
    area = rgb[top:int(f["y1"] - f["w"] / 2), left:int(f["x1"])]
    masks, sizes, marks = {}, {}, {}
    for s in list(series):
        if s not in colours:
            continue
        here = [(x - left, y - top) for x, y in clean[s]]
        if series[s][0].get("kind") == "curve":
            got = _trace(np, _no_frame(np, _mask(np, area, colours[s])), here, height)
            if len(got) >= 12:
                p = series.pop(s)[0]
                out += [dict(p, x=_sig(_back(cx, x + left)), y=_sig(_back(cy, y + top)), u_y=unit(_back(cy, y + top)), measured=True) for x, y in got]
                continue
        m = _filled(np, _no_frame(np, _mask(np, area, colours[s])))
        sizes[s], found = _marker_size(np, m, here, height, width)
        masks[s] = m
        alone = all(t == s or max(abs(a - b) for a, b in zip(colours[s], c)) > 60 for t, c in colours.items())
        if sizes[s] and alone:
            marks[s] = found
    columns = _columns([q[0] for v in marks.values() for q in v], max(3.0, 0.006 * width))
    for s, ps in series.items():
        if s in marks:
            out += _from_marks(np, marks, s, ps, seeds[s], columns, masks[s], sizes[s], left, top, cx, cy, unit, height, width)
            continue
        if s not in masks:
            out += ps
            continue
        m, size = masks[s], sizes[s]
        total = _box_sum(np, m, size + 2) if size else None
        used: list[tuple[float, float]] = []
        for p, (x, y) in zip(ps, seeds[s]):
            if x is None or y is None or not (0 <= x - left < m.shape[1] and 0 <= y - top < m.shape[0]):
                out.append(p)
                continue
            x, y = x - left, y - top
            hit = _snap_marker(np, total, x, y, rx, ry, 0.55 * size * size) if size else None
            if hit is None:                              # a curve: the middle of the colour drawn at that x
                runs = [r for r in _runs_at(m, min(int(round(x)), m.shape[1] - 1)) if abs((r[0] + r[1]) / 2 - y) <= ry and r[1] - r[0] <= 0.12 * height]
                if runs and not size:
                    a, z = min(runs, key=lambda r: abs((r[0] + r[1]) / 2 - y))
                    hit = (x, (a + z) / 2)
            if hit is None or any(math.hypot(hit[0] - u[0], hit[1] - u[1]) < 3 for u in used):
                out.append(p)
                continue
            used.append(hit)
            x_new = p["x"] if abs(hit[0] - x) <= 2.5 else _sig(_back(cx, hit[0] + left))
            y_new = _back(cy, hit[1] + top)
            out.append(dict(p, x=x_new, y=_sig(y_new), u_y=unit(y_new), measured=True))
    return out


def _sig(v: float, n: int = 4) -> float:
    return float(f"{v:.{n}g}")


def _near_path(path, q, reach_y: float, reach_x: float) -> bool:
    """Whether a marker lies along the points the model read: a legend's swatch does not."""
    x, y = q
    if not path or x < path[0][0] - reach_x or x > path[-1][0] + reach_x:
        return False
    if any(abs(x - a) <= reach_x and abs(y - b) <= reach_y for a, b in path):
        return True
    for (a, b), (c, d) in zip(path, path[1:]):
        if a <= x <= c and c > a and abs(b + (d - b) * (x - a) / (c - a) - y) <= reach_y:
            return True
    return False


def _columns(xs: list[float], gap: float) -> list[float]:
    """The x positions several series share."""
    out: list[list[float]] = []
    for x in sorted(xs):
        if out and x - out[-1][-1] <= gap:
            out[-1].append(x)
        else:
            out.append([x])
    return [sum(g) / len(g) for g in out]


def _from_marks(np, marks, s, ps, seeds, columns, m, size, left, top, cx, cy, unit, height, width) -> list[dict]:
    """A series' points from the markers found in its colour, and the few hidden behind another series' markers."""
    found = sorted(marks[s])
    first, last = ps[0], []
    for x, y in found:
        c = min(columns, key=lambda c: abs(c - x))
        v = _back(cy, y + top)
        last.append(dict(first, x=_nice(_back(cx, c + left), ps, 0.004 * width / abs(cx["a"]) if not cx["log"] else 0), y=_sig(v), u_y=unit(v), measured=True))
    total = _box_sum(np, m, size)
    path = sorted((a - left, b - top) for a, b in seeds if a is not None and b is not None)
    for c in columns:                                    # drawn over at an x other series have: look for what still shows
        if any(abs(c - x) <= max(4, 0.01 * width) for x, _ in found) or not path or not (path[0][0] - 0.01 * width <= c <= path[-1][0] + 0.01 * width):
            continue
        near = [q for q in ps if (at := _to(cx, q["x"])) is not None and abs(at - left - c) <= 0.02 * width] if not isinstance(first["x"], str) else []
        if not near:
            continue
        y = _to(cy, near[0]["y"])
        hit = _snap_marker(np, total, c, y - top, 4, int(REACH * height), 0.35 * size * size) if y is not None else None
        if hit:
            v = _back(cy, hit[1] + top)
            last.append(dict(near[0], x=_nice(_back(cx, c + left), ps, 0), y=_sig(v), u_y=2 * unit(v), measured=True))
        else:
            last.append(dict(near[0]))
    return sorted(last, key=lambda p: p["x"])


def _nice(v: float, ps: list[dict], within: float) -> float:
    """The x the model read when the marker is there within the measurement, else the measured one."""
    c = min((p["x"] for p in ps if not isinstance(p["x"], str)), key=lambda x: abs(x - v), default=None)
    return c if c is not None and abs(c - v) <= within else _sig(v)


def _bar_colours(np, rgb, f: dict, series: dict[str, list[dict]], cy: dict) -> dict[str, tuple]:
    """The fill of each series of bars: the plot's fills matched to the series by how well their bars fit the values."""
    fills = [c for c, n in _palette(np, rgb, f, int(0.002 * (f["y1"] - f["y0"]) * (f["x1"] - f["x0"])))][:12]
    fits = []
    for k, c in enumerate(fills):
        drawn = _drawn_bars(np, _mask(np, rgb, c), f)
        for s, ps in series.items():
            got = _bars(drawn, f, [(i, p["y"]) for i, p in enumerate(ps)], cy, 1.4 * REACH, ps[0].get("kind"))
            if got:
                miss = sum(abs(_to(cy, got[i]) - _to(cy, ps[i]["y"])) for i in got) / len(got) / (f["y1"] - f["y0"])
                said = _rgb(ps[0].get("colour"))
                fits.append((len(got) / len(ps) - 6 * miss - (min(_hue_gap(c, said) / 120, 1) if said else 0), s, k))
    out, used = {}, set()
    for score, s, k in sorted(fits, reverse=True):
        if s not in out and k not in used and score > 0.15:
            out[s] = tuple(int(v) for v in fills[k])
            used.add(k)
    return out
