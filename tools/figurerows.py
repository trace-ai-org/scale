"""Vector figures of a curation folder read for curation by lines: panels found, each read from its drawn paths
(:func:`scale.vectorfigure.read_panel`), summarized for a model, and a point named by the model resolved to the value
read there.

    readings = read_figures(folder)              # {figure key: reading}; also work/figures/<key>.json
    text = summary(readings)                     # what the model sees: series, legend labels and points by id
    pt = point(readings, "fig2b:s1.m3")          # {"y", "u_y", "x", "evidence", ...} or a problem

A figure of the document map is read when its kind is ``vector`` or ``mixed`` and it has a region; its panels are
found from the panel letters drawn inside it (a lone a-j, bold or at body-text size), each panel the box from its
letter to the next letter to its right and the next row below. A figure the map could not place, a raster figure and
a panel ``read_panel`` refuses (no axis it can calibrate, an embedded image) are listed with the reason and not read:
they are for a reading by eye.

A point is named ``<figure key><panel>:<series>.<point>``: ``fig2b:s1.m3`` (a marker), ``fig3a:s2.b1`` (a bar's value
end), ``fig1:s1.c1@0.5`` (a curve sampled at x = 0.5). Its value is the reading's y, its uncertainty the calibration's
``u_y``, and its evidence the figure evidence ``read_panel`` gives, with a locator naming the figure and panel and a
transcription naming the point read.
"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import docmap, sourcetext, vectorfigure
from .util import ScaleError

POINT = re.compile(r"^(?P<fig>[A-Za-z]+S?\d+)(?P<panel>(?:[a-z]\d*)?):(?P<series>s\d+)\.(?P<kind>[mbc])(?P<n>\d+)"
                   r"(?:@(?P<at>[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?))?$")
MAX_SHOWN = 12            # points of one series shown to the model (a SERIES line takes them all)


TICKS = 3        # labels an axis needs before a panel is traced without a person looking on


def _letters(page, rect, body: float) -> list[dict]:
    """Panel letters a-j inside ``rect``: a lone letter (or one heading a short title), bold or at body size."""
    out = []
    for block in page.get_text("dict")["blocks"]:
        for ln in block.get("lines", []):
            line = "".join(s["text"] for s in ln["spans"]).strip().strip("()")
            for s in ln["spans"]:
                t = s["text"].strip().strip("()")
                alone = line == t or (len(line) <= 40 and line.startswith(t) and not line[1:2].isalpha())
                if len(t) == 1 and t in "abcdefghij" and alone and (s["flags"] & 16 or s["size"] >= body - 0.6):
                    x0, y0 = s["bbox"][:2]
                    if rect.x0 - 2 <= x0 <= rect.x1 and rect.y0 - 2 <= y0 <= rect.y1:
                        out.append({"panel": t, "at": [x0 / page.rect.width, y0 / page.rect.height]})
    seen, keep = set(), []
    for p in sorted(out, key=lambda p: (p["at"][1], p["at"][0])):
        if p["panel"] not in seen:
            seen.add(p["panel"])
            keep.append(p)
    return keep


def panel_regions(region: list[float], letters: list[dict]) -> list[tuple[str, list[float]]]:
    """The panels of a figure region from its letters: rows of letters at one height, each panel from its letter to
    the next letter on its right and the next row; no letters: the whole region as one panel."""
    x0, y0, x1, y1 = region
    if len(letters) < 2:
        return [("", list(region))]
    rows: list[list[dict]] = []
    for p in sorted(letters, key=lambda p: (p["at"][1], p["at"][0])):
        if rows and abs(rows[-1][0]["at"][1] - p["at"][1]) < 0.03:
            rows[-1].append(p)
        else:
            rows.append([p])
    out = []
    for ri, row in enumerate(rows):
        row.sort(key=lambda p: p["at"][0])
        top = min(p["at"][1] for p in row) - 0.004
        bottom = min(p["at"][1] for p in rows[ri + 1]) - 0.004 if ri + 1 < len(rows) else y1
        for k, p in enumerate(row):
            left = p["at"][0] - 0.012
            right = row[k + 1]["at"][0] - 0.004 if k + 1 < len(row) else x1
            out.append((p["panel"], [round(max(x0 - 0.01, left), 4), round(max(0.0, top), 4),
                                     round(min(right, x1 + 0.01, 1.0), 4), round(min(bottom, 1.0), 4)]))
    return out


def _pdf_path(folder: Path, m: dict, fig: dict) -> Path | None:
    listed = m.get("pdfs") or []
    if not isinstance(fig.get("pdf"), int) or fig["pdf"] >= len(listed):
        return None
    name = listed[fig["pdf"]].get("file")
    for p in docmap.pdfs_of(folder)[0]:
        if p.get("file") == name:
            return Path(p["path"])
    return None


def read_figure(folder: Path, m: dict, fig: dict, max_points: int = 200) -> dict:
    """One figure: its panels, each read or refused with the reason."""
    out = {"key": fig["key"], "label": fig.get("label"), "caption": fig.get("caption"), "page": fig.get("page"),
           "panels": []}
    if fig.get("given"):                            # a folder made from a fact record: its points, with no PDF to read
        return json.loads((folder / fig["given"]).read_text(encoding="utf-8"))
    if not fig.get("region"):
        out["not_read"] = "the document map found no region for it: read it by eye"
        return out
    raster = fig.get("kind") not in ("vector", "mixed")
    pdf = _pdf_path(folder, m, fig)
    if pdf is None:
        out["not_read"] = "its PDF is not in the folder"
        return out
    out["pdf"], out["pdf_page"] = str(pdf), fig["pdf_page"]
    fitz = sourcetext._fitz()
    with fitz.open(str(pdf)) as doc:
        page = doc[fig["pdf_page"] - 1]
        W, H = page.rect.width, page.rect.height
        x0, y0, x1, y1 = fig["region"]
        rect = fitz.Rect(x0 * W, y0 * H, x1 * W, y1 * H)
        sizes = [s["size"] for b in page.get_text("dict")["blocks"] for ln in b.get("lines", []) for s in ln["spans"]]
        body = sorted(sizes)[len(sizes) // 2] if sizes else 9.5
        letters = _letters(page, rect, body)
    for panel, region in panel_regions(fig["region"], letters):
        entry = {"panel": panel, "region": region}
        if raster:                                  # an embedded image or a scanned page: for a reading by eye
            entry["refused"] = f"a {fig.get('kind')} figure: an image, not drawn paths: read it by eye"
            out["panels"].append(entry)
            continue
        try:
            entry["read"] = vectorfigure.read_panel(pdf, fig["pdf_page"], region, max_points=max_points)
            few = [ax for ax in ("x", "y") if len(entry["read"]["calibration"][ax]["ticks"]) < TICKS]
            if few:                                 # two numbers always fit a line: another panel's label passes for a tick
                del entry["read"]
                entry["refused"] = f"only two tick labels to calibrate the {' and '.join(few)} axis: read it by eye"
        except ScaleError as e:
            entry["refused"] = str(e)
        out["panels"].append(entry)
    have = {p["panel"] for p in out["panels"] if p["panel"]}
    gone = [c for c in "abcdefghijklmnopqrstuvwxyz"[:ord(max(have)) - 96] if c not in have] if have else []
    if gone and not any("refused" in p for p in out["panels"]):      # letters start at a: a gap is a panel nobody would miss
        out["panels"].append({"panel": "", "region": list(fig["region"]),
                              "refused": f"panel {', '.join(gone)} was not found on the page: read the figure by eye"})
    return out


def read_figures(folder: Path, workers: int = 4) -> dict[str, dict]:
    """Every figure of the folder's document map, read where it can be (module docstring); kept in work/figures/."""
    folder = Path(folder)
    m = docmap.load(folder) or {}
    figs = [f for f in m.get("figures") or [] if f.get("key")]
    with ThreadPoolExecutor(max(1, workers)) as pool:
        got = list(pool.map(lambda f: read_figure(folder, m, f), figs))
    out = {r["key"]: r for r in got}
    d = folder / "work" / "figures"
    d.mkdir(parents=True, exist_ok=True)
    for k, r in out.items():
        (d / f"{re.sub(r'[^A-Za-z0-9._-]+', '_', k)}.json").write_text(json.dumps(r, indent=1), encoding="utf-8")
    return out


def _fmt(v) -> str:
    return f"{v:.4g}" if isinstance(v, (int, float)) else str(v)


def summary(readings: dict[str, dict]) -> str:
    """The readings as a model reads them: per panel its axes, then each series with its legend label and its points
    by id."""
    out = []
    for key, r in readings.items():
        head = f"### {key}: {r.get('label') or ''} — {r.get('caption') or ''}"
        if r.get("not_read"):
            out.append(head + f"\n(not read: {r['not_read']})")
            continue
        out.append(head)
        for p in r["panels"]:
            name = f"{key}{p['panel']}"
            if p.get("nothing_plotted"):
                out.append(f"panel {name}: nothing plotted ({p['nothing_plotted'][:120]})")
                continue
            if "refused" in p:
                out.append(f"panel {name}: not read ({p['refused'][:160]})")
                continue
            rd = p["read"]
            if rd.get("raster"):                         # read by eye (scale.rasterfigure)
                ax = rd.get("axes") or {}
                out.append(f"panel {name} ({rd['evidence']['note']}): x {ax.get('x', '?')}; y {ax.get('y', '?')}")
            else:
                cal = rd["calibration"]
                ticks = {a: ", ".join(t["label"] for t in cal[a]["ticks"]) for a in ("x", "y")}
                out.append(f"panel {name}: x ticks {ticks['x']} ({cal['x']['scale']}); "
                           f"y ticks {ticks['y']} ({cal['y']['scale']})")
            for s in rd["series"]:
                label = f" legend {s['legend']}" if s.get("legend") else ""
                pts = []
                for m in s.get("markers", [])[:MAX_SHOWN]:
                    pts.append(f"{m['id'].split('.')[-1]} ({_fmt(m['x'])}, {_fmt(m['y'])})")
                for b in s.get("bars", [])[:MAX_SHOWN]:
                    if "value" in b:
                        pts.append(f"{b['id'].split('.')[-1]} ({_fmt(b['x'])}, {_fmt(b['value'])})")
                for c in s.get("curves", [])[:4]:
                    v = c["vertices"]
                    pts.append(f"{c['id'].split('.')[-1]} curve x {_fmt(v[0][0])}..{_fmt(v[-1][0])}, "
                               f"y {_fmt(min(y for _, y in v))}..{_fmt(max(y for _, y in v))} (sample with @x)")
                more = len(s.get("markers", [])) + len(s.get("bars", [])) - MAX_SHOWN
                if more > 0:
                    pts.append(f"... {more} more points")
                if pts:
                    out.append(f"  {s['id']} {s['kind']} {s.get('colour') or ''}{label}: " + "; ".join(pts))
            for a in rd.get("ambiguous") or []:
                out.append(f"  note: {a}")
    return "\n".join(out) or "(no figures)"


def point(readings: dict[str, dict], ref: str) -> dict:
    """The value read at ``ref`` (module docstring): {"x", "y", "u_y", "evidence"}; raises ScaleError when the
    figure, panel, series or point is not in the readings."""
    m = POINT.match(ref.strip())
    if not m:
        raise ScaleError(f"{ref!r} is not a figure point (<figure><panel>:<series>.<m|b|c><n>, e.g. fig2b:s1.m3)")
    fig = readings.get(m["fig"])
    if fig is None:
        raise ScaleError(f"{ref}: no figure {m['fig']!r} was read (figures read: {sorted(readings)})")
    panel = next((p for p in fig.get("panels") or [] if p["panel"] == m["panel"] and "read" in p), None)
    if panel is None:
        have = [f"{m['fig']}{p['panel']}" for p in fig.get("panels") or [] if "read" in p]
        raise ScaleError(f"{ref}: panel {m['fig']}{m['panel']} was not read (panels read: {have})")
    rd = panel["read"]
    series = next((s for s in rd["series"] if s["id"] == m["series"]), None)
    if series is None:
        raise ScaleError(f"{ref}: the panel has no series {m['series']}")
    pid = f"{m['series']}.{m['kind']}{m['n']}"
    if m["kind"] == "m":
        hit = next((p for p in series.get("markers", []) if p["id"] == pid), None)
        got = hit and {"x": hit["x"], "y": hit["y"], "u_y": hit["u_y"]}
    elif m["kind"] == "b":
        hit = next((b for b in series.get("bars", []) if b["id"] == pid and "value" in b), None)
        got = hit and {"x": hit["x"], "y": hit["value"], "u_y": hit["u_value"]}
    else:
        curve = next((c for c in series.get("curves", []) if c["id"] == pid), None)
        got = None
        if curve is not None and m["at"] is not None:
            again = vectorfigure.read_panel(fig["pdf"], fig["pdf_page"], panel["region"], sample_x=[float(m["at"])])
            if again:
                c2 = next((c for s in again["series"] if s["id"] == m["series"] for c in s.get("curves", [])
                           if c["id"] == pid), None)
                cross = (c2 or {}).get("samples", [{}])[0].get("crossings") or []
                if cross:
                    got = {"x": float(m["at"]), "y": cross[0]["y"], "u_y": cross[0].get("u_y"),
                           "interpolated": cross[0].get("interpolated", False)}
    if not got:
        raise ScaleError(f"{ref}: no point {pid} in that series" + (" (a curve needs @x)" if m["kind"] == "c" else ""))
    ev = dict(rd["evidence"])
    ev["locator"] = f"{fig.get('label') or m['fig']}{m['panel']}, p. {fig.get('page')}"
    ev["transcription"] = f"{pid}: x = {_fmt(got['x'])}, y = {_fmt(got['y'])}"
    return {**got, "evidence": ev}
