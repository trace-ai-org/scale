"""Two independent raster readings of one figure -> one rows file (the mean of the two readings per point).

Eye-read traces (CA, LSV, profiles) carry a reading noise of a few pixels. One read per point lands on either side
of the curve at random; the mean of two independent reads halves the variance, and its uncertainty is the larger
of the stated reading resolution and half the spread of the two reads (the procedure the raster prompt states).

A point is the same point in both reads when panel, record, target and x agree and the units match (property
names may differ between reads; the first read's row is kept). Only series sampled on one grid of distinct x in
both reads are averaged; a second read never adds rows to a series the first read has. Rows only one read has are kept as they are (single reads); with
`known_records`, rows of the second read on a record the first read never uses are left out (offline tests that
pair reads made against different registries).
"""
import os
import re
import shlex


def _toks(st):
    try:
        return shlex.split(st)
    except ValueError:
        return shlex.split(re.sub(r"(?<=\w)'+|'(?=\s|$)", lambda m: "′" * len(m.group(0)), st))


def _kvs(tokens):
    out, last = {}, None
    for t in tokens:
        k, sep, v = t.partition("=")
        if sep and re.fullmatch(r"\w+", k):
            out[k], last = v, k
        elif last:
            out[last] += " " + t
    return out


def _num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def _dec(s):
    s = str(s)
    return len(s.split(".")[1]) if "." in s and "e" not in s.lower() else 0


def _fmt(x, dec):
    s = f"{x:.{dec}f}"
    return s.rstrip("0").rstrip(".") if "." in s else s


def _unit(u):
    u = re.sub(r"\s+", " ", str(u or "")).strip()
    m = re.fullmatch(r"(\S+)\s*/\s*(\w+?)(\d*)", u)            # mA/cm2 -> mA cm-2
    if m:
        u = f"{m.group(1)} {m.group(2)}-{m.group(3) or 1}"
    return u.replace("-1", "-1") if u else ""


def _step(xs):
    """The step of a regular grid of >= 3 sorted x values, else None."""
    if len(xs) < 3:
        return None
    d = [round(b - a, 9) for a, b in zip(xs, xs[1:])]
    return d[0] if d[0] > 0 and max(d) - min(d) <= 1e-6 * abs(d[0]) else None


def best_base(texts):
    """Index of the read that pairs with the most points of the other reads (the base of the merge)."""
    P = [parse(t) for t in texts]
    score = [sum(len(pair(P[i], P[j])) for j in range(len(P)) if j != i) for i in range(len(P))]
    return max(range(len(P)), key=lambda i: (score[i], -i))


def pair(A, B):
    """Pair the rows of two reads: per (panel, prop, target, record) group, only when both reads sampled the series
    on the same grid of distinct x (or the same grid in other units, a constant ratio); units must agree.
    Points whose x is itself a reading (scatter, labelled points) are never paired. -> {id(a_entry): b_entry}."""
    ga, gb = {}, {}
    for e in A:
        if e[0] == "row":
            ga.setdefault(e[2], []).append(e)
    for e in B:
        if e[0] == "row":
            gb.setdefault(e[2], []).append(e)
    out = {}
    for g, ra in ga.items():
        rb = gb.get(g)
        if not rb:
            continue
        xa, xb = [e[9] for e in ra], [e[9] for e in rb]
        if None in xa or None in xb or len(set(xa)) != len(xa) or len(set(xb)) != len(xb):
            continue                     # only series read on one grid of distinct x in both reads are paired
        sa, sb = sorted(xa), sorted(xb)
        if sa == sb:
            bx = {e[9]: e for e in rb}
            pairs = [(a, bx[a[9]]) for a in ra]
        elif _step(sa) and _step(sa) == _step(sb):   # one regular grid, different ranges: the shared x values
            bx = {round(e[9], 9): e for e in rb}
            pairs = [(a, bx[round(a[9], 9)]) for a in ra if round(a[9], 9) in bx]
        elif len(sa) == len(sb):         # the same grid in other units (min vs h): a constant ratio
            nz = [(u, v) for u, v in zip(sa, sb) if u or v]
            ratios = [u / v for u, v in nz if u and v]
            if len(ratios) != len(nz) or not ratios or max(ratios) - min(ratios) > 1e-6 * max(map(abs, ratios)):
                continue
            ka = sorted(ra, key=lambda e: e[9])
            kb = sorted(rb, key=lambda e: e[9])
            pairs = list(zip(ka, kb))
        else:
            continue
        for a, b in pairs:
            if a[10] == b[10]:
                out[id(a)] = b
    return out


def parse(text):
    """-> list of entries: ('line', raw) | ('row', raw, key, rec, val, unc, rest_tokens, panel, dflt)."""
    out, panel, dflt = [], None, {}
    for ln in text.splitlines():
        st = ln.strip()
        if st.startswith("panel "):
            m = re.match(r"^panel\s+(\S+)", st)
            panel, dflt = (m.group(1) if m else st), {}
            out.append(("line", ln))
            continue
        if not st or st.startswith(("#", "gap ", "variable ", "job ", "json ")):
            out.append(("line", ln))
            continue
        try:
            toks = _toks(st)
        except ValueError:
            out.append(("line", ln))
            continue
        if toks[0] == "defaults":
            dflt = {**dflt, **_kvs(toks[1:])}
            out.append(("line", ln))
            continue
        if len(toks) < 2 or _num(toks[1]) is None:
            out.append(("line", ln))
            continue
        unc = toks[2] if len(toks) >= 3 and _num(toks[2]) is not None else None
        rest = toks[3:] if unc is not None else toks[2:]
        kv = _kvs(rest)
        row = {**dflt, **kv}
        x = _num(row.get("x"))
        # a series: panel, record and target; the property name is not part of it (one read may call a CA reading
        # result_values, another current_density), the unit must agree when pairing
        grp = (panel, row.get("target", ""), toks[0])
        out.append(("row", ln, grp, toks[0], toks[1], unc, rest, panel, dict(dflt), x, _unit(row.get("unit", ""))))
    return out


REJECT = float(os.environ.get("CONSENSUS_REJECT", "0.04"))


def merge(text_a, *others, known_records=False, reject=None):
    """The first read's rows file with each point replaced by the mean of the reads that have it (see module doc).
    With `reject` (a fraction; default CONSENSUS_REJECT, 0 = off) a point whose reads differ by more than that fraction
    of its series' span and by more than twice their stated resolution is left out: two reads that disagree that much
    are on different curves or x positions, and their mean is on neither."""
    reject = REJECT if reject is None else reject
    A, Bs = parse(text_a), [parse(t) for t in others]
    pms = [pair(A, B) for B in Bs]
    lines, stats = [], {"both": 0, "only_first": 0, "only_second": 0, "dropped_second": 0, "disagree": 0, "rejected": 0}
    span = {}
    for e in A:
        if e[0] == "row" and _num(e[4]) is not None:
            lo, hi = span.get(e[2], (float(e[4]), float(e[4])))
            span[e[2]] = (min(lo, float(e[4])), max(hi, float(e[4])))
    recs_a = {e[3] for e in A if e[0] == "row"}
    groups_a = {e[2] for e in A if e[0] == "row"}
    # rows of a series the first read lacks, from the first other read that has it, emitted at the end of the panel
    extras, taken = {}, set()
    for B, pm in zip(Bs, pms):
        paired_b = {id(b) for b in pm.values()}
        new = set()
        for e in B:
            if e[0] != "row" or id(e) in paired_b:
                continue
            if e[2] in groups_a or e[2] in taken or (known_records and e[3] not in recs_a):
                stats["dropped_second"] += 1   # a series the first read has, sampled differently: keep the first
                continue
            extras.setdefault(e[7], []).append(e)
            new.add(e[2])
        taken |= new
    cur_panel, cur_dflt = None, {}

    def flush(panel, dflt):
        ex = extras.pop(panel, [])
        if not ex:
            return
        last = None
        for e in ex:
            if e[8] != last:
                lines.append("defaults " + " ".join(f"{k}={v}" for k, v in e[8].items()))
                last = e[8]
            lines.append(e[1])
            stats["only_second"] += 1
        if dflt:                                  # restore the first read's defaults for what follows
            lines.append("defaults " + " ".join(f"{k}={v}" for k, v in dflt.items()))

    for e in A:
        if e[0] == "line":
            st = e[1].strip()
            if st.startswith("panel "):
                flush(cur_panel, cur_dflt)
                cur_panel, cur_dflt = re.match(r"^panel\s+(\S+)", st).group(1), {}
            elif st.startswith("defaults "):
                cur_dflt = {**cur_dflt, **_kvs(_toks(st)[1:])}
            lines.append(e[1])
            continue
        reads = [e] + [pm[id(e)] for pm in pms if id(e) in pm]
        if len(reads) == 1:
            lines.append(e[1])
            stats["only_first"] += 1
            continue
        vals = [float(r[4]) for r in reads]
        uncs = [_num(r[5]) or 0.0 for r in reads]
        differ = len(set(vals)) > 1
        dec = max(_dec(r[4]) for r in reads) + (1 if differ else 0)
        mean, half = sum(vals) / len(vals), (max(vals) - min(vals)) / 2
        unc = max(uncs + [half])
        if half > max(uncs):
            stats["disagree"] += 1
            sp = span.get(e[2], (0, 0))
            if reject and 2 * half > reject * (sp[1] - sp[0]) and 2 * half > 2 * max(uncs) and sp[1] > sp[0]:
                stats["rejected"] += 1
                continue
        udec = max([_dec(r[5] or "0") for r in reads] + [dec if half > max(uncs) else 0])
        rest = [t if " " not in t else f'{t.partition("=")[0]}="{t.partition("=")[2]}"' for t in e[6]]
        notes = [t for t in rest if t.startswith("note=")]
        rest = [t for t in rest if not t.startswith("note=")]
        note = ((notes[0][5:].strip('"') + "; ") if notes else "") + \
            f"mean of {len(reads)} readings " + ", ".join(r[4] for r in reads)
        lines.append(" ".join([e[3], _fmt(mean, dec), _fmt(unc, udec)] + rest + [f'note="{note}"']))
        stats["both"] += 1
    flush(cur_panel, cur_dflt)
    for p in list(extras):
        if p:
            lines.append(f"panel {p}")
        flush(p, {})
    return "\n".join(lines) + "\n", stats


def drop_fitted(text, min_pts=5, tol=0.004):
    """Rows of a series that lie on one straight line to within `tol` of the series' span at >= `min_pts` distinct x
    are a line drawn between two readings (or a fit), not readings of the curve: they are left out, the two end
    points kept. -> (text, {series: rows dropped})."""
    E = parse(text)
    groups = {}
    for e in E:
        if e[0] == "row" and e[9] is not None and _num(e[4]) is not None:
            groups.setdefault(e[2], []).append(e)
    drop, rep = set(), {}
    for g, rs in groups.items():
        pts = sorted({e[9]: float(e[4]) for e in rs}.items())
        if len(pts) < min_pts or len(pts) != len(rs):
            continue
        (x0, y0), (x1, y1) = pts[0], pts[-1]
        ys = [y for _, y in pts]
        span = max(ys) - min(ys)
        if x1 == x0 or span == 0 or all(abs(y - x) <= 1e-9 * max(1, abs(x)) for x, y in pts):
            continue                     # value = x: positions read off the axis (XRD peaks), not a line
        slope = (y1 - y0) / (x1 - x0)
        if max(abs(y - (y0 + slope * (x - x0))) for x, y in pts) <= tol * span:
            ends = {x0, x1}
            for e in rs:
                if e[9] not in ends:
                    drop.add(id(e))
            rep[" ".join(str(t) for t in g if t)] = len(rs) - 2
    if not drop:
        return text, {}
    return "\n".join(e[1] for e in E if id(e) not in drop) + "\n", rep


def drop_series(text, panels, min_pts=4):
    """Rows of eye-read series (>= `min_pts` distinct x) on the given panels (letters; "*" = every panel) left out;
    single points, bars and labelled values stay. -> (text, rows dropped)."""
    E = parse(text)
    groups = {}
    for e in E:
        if e[0] == "row" and e[9] is not None:
            groups.setdefault(e[2], []).append(e)

    def hit(panel):
        return "*" in panels or (panel and re.sub(r"^fig\w*?\d+", "", str(panel)) in panels)
    drop = {id(e) for g, rs in groups.items() if len({e[9] for e in rs}) >= min_pts and hit(g[0]) for e in rs}
    if not drop:
        return text, 0
    return "\n".join(e[1] for e in E if id(e) not in drop) + "\n", len(drop)
