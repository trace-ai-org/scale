"""Values read from a figure panel's drawn paths (``scale pages vector``, ``scale.vectorfigure``), on synthetic PDFs
drawn with PyMuPDF from known data: the calibration, markers, bars and error bars, a log axis, Bézier curves, a
hysteresis loop, tiny values, series told apart by marker shape, and the panels the tool refuses."""

import json
import math

import pytest

from scale import vectorfigure
from scale.cli import main
from scale.util import ScaleError

fitz = pytest.importorskip("pymupdf")

BOX = (100.0, 100.0, 400.0, 300.0)           # the plot area in page points: left, top, right, bottom
REGION = [0.05, 0.05, 0.9, 0.5]              # the panel, labels included, as page fractions (a 612 x 792 page)
RED, BLUE, BLACK = (0.84, 0.15, 0.16), (0.12, 0.47, 0.71), (0, 0, 0)


def scale_fn(lo, hi, a, b, log=False):
    """data -> page along one axis: lo..hi onto page a..b."""
    if log:
        return lambda v: a + (math.log10(v) - math.log10(lo)) / (math.log10(hi) - math.log10(lo)) * (b - a)
    return lambda v: a + (v - lo) / (hi - lo) * (b - a)


def axes(page, xticks, yticks, xlog=False, ylog=False, ylabels=None, xlabels=None, size=7):
    """Draw the left and bottom axes with outward tick marks and labels; return data -> page for x and y."""
    L, T, R, B = BOX
    fx = scale_fn(xticks[0], xticks[-1], L, R, xlog)
    fy = scale_fn(yticks[0], yticks[-1], B, T, ylog)
    sh = page.new_shape()
    sh.draw_line((L, T), (L, B))
    sh.draw_line((L, B), (R, B))
    for v in xticks:
        sh.draw_line((fx(v), B), (fx(v), B + 4))
    for v in yticks:
        sh.draw_line((L - 4, fy(v)), (L, fy(v)))
    sh.finish(color=BLACK, width=0.8, closePath=False)
    sh.commit()
    for v, t in zip(xticks, xlabels or [f"{v:g}" for v in xticks]):
        w = fitz.get_text_length(t, fontname="helv", fontsize=size)
        page.insert_text((fx(v) - w / 2, B + 6 + size), t, fontsize=size)
    for v, t in zip(yticks, ylabels or [f"{v:g}" for v in yticks]):
        if t is None:                                # a tick without a label
            continue
        if isinstance(t, tuple):                     # 10 with a raised exponent
            base, exp = t
            w = fitz.get_text_length(base, fontname="helv", fontsize=size) + fitz.get_text_length(exp, fontname="helv", fontsize=5)
            page.insert_text((L - 6 - w, fy(v) + size * 0.35), base, fontsize=size)
            page.insert_text((L - 6 - w + fitz.get_text_length(base, fontname="helv", fontsize=size) + 0.3,
                              fy(v) + size * 0.35 - 3), exp, fontsize=5)
        else:
            w = fitz.get_text_length(t, fontname="helv", fontsize=size)
            page.insert_text((L - 6 - w, fy(v) + size * 0.35), t, fontsize=size)
    return fx, fy


def shape(page, draw, color=None, fill=None, width=1.0):
    sh = page.new_shape()
    draw(sh)
    sh.finish(color=color, fill=fill, width=width, closePath=False)
    sh.commit()


def save(doc, tmp_path, name="fig.pdf"):
    p = tmp_path / name
    doc.save(p)
    return p


def close(a, b, rel=1e-4):
    return math.isclose(a, b, rel_tol=rel, abs_tol=1e-12)


def by_kind(res, kind):
    return [s for s in res["series"] if s["kind"] == kind]


# ------------------------------------------------------------------------------------------ linear axes
def bar_and_marker_figure(tmp_path):
    doc = fitz.open()
    page = doc.new_page()
    fx, fy = axes(page, [0, 1, 2, 3, 4], [0, 2, 4, 6, 8])
    bars = {1: (3.2, 0.4), 2: (5.0, 0.6), 3: (4.1, 0.3)}
    for x, (h, e) in bars.items():
        shape(page, lambda sh: sh.draw_rect(fitz.Rect(fx(x) - 15, fy(h), fx(x) + 15, fy(0))), fill=BLUE)
        shape(page, lambda sh: sh.draw_line((fx(x), fy(h - e)), (fx(x), fy(h + e))), color=BLACK, width=0.8)
        for y in (h - e, h + e):
            shape(page, lambda sh: sh.draw_line((fx(x) - 3, fy(y)), (fx(x) + 3, fy(y))), color=BLACK, width=0.8)
    pts = {0.5: (2.5, 0.25), 1.5: (6.25, 0.5), 3.5: (1.75, 0.2)}
    for x, (y, e) in pts.items():
        shape(page, lambda sh: sh.draw_line((fx(x), fy(y - e)), (fx(x), fy(y + e))), color=RED, width=0.8)
        shape(page, lambda sh: sh.draw_circle((fx(x), fy(y)), 2.5), color=RED, fill=RED)
    # the legend, inside the plot's top right corner
    shape(page, lambda sh: sh.draw_rect(fitz.Rect(300, 110, 310, 117)), fill=BLUE)
    page.insert_text((314, 116.5), "Cu/ZnO", fontsize=7)
    shape(page, lambda sh: sh.draw_circle((305, 127), 2.5), color=RED, fill=RED)
    page.insert_text((314, 129.5), "Cu", fontsize=7)
    return save(doc, tmp_path), bars, pts


def test_markers_bars_and_error_bars_are_read_in_data_units(tmp_path):
    pdf, bars, pts = bar_and_marker_figure(tmp_path)
    res = vectorfigure.read_panel(pdf, 1, REGION)
    cal = res["calibration"]
    assert cal["x"]["scale"] == cal["y"]["scale"] == "linear"
    assert [t["value"] for t in cal["y"]["ticks"]] == [8, 6, 4, 2, 0] or sorted(t["value"] for t in cal["y"]["ticks"]) == [0, 2, 4, 6, 8]
    assert all(t["on"] == "tick mark" for t in cal["x"]["ticks"] + cal["y"]["ticks"])
    (b,) = by_kind(res, "bars")
    assert b["legend"] == ["Cu/ZnO"] and b["colour"] == "#1f78b5"
    assert len(b["bars"]) == 3
    for got, (x, (h, e)) in zip(b["bars"], sorted(bars.items())):
        assert close(got["x"], x) and close(got["value"], h) and got["baseline"] == 0
        assert close(got["error_bar"]["low"], h - e) and close(got["error_bar"]["high"], h + e) and got["error_bar"]["caps"]
        assert 0 < got["u_value"] < 0.05                  # a quarter point on an axis of 25 pt per unit
    (m,) = by_kind(res, "markers")
    assert m["legend"] == ["Cu"] and m["shape"] == "circle" and m["filled"]
    assert len(m["markers"]) == 3                          # the legend's swatch is not a data point
    for got, (x, (y, e)) in zip(m["markers"], sorted(pts.items())):
        assert close(got["x"], x) and close(got["y"], y)
        assert close(got["error_bar"]["low"], y - e) and close(got["error_bar"]["high"], y + e)
        assert not got["error_bar"]["caps"]
    assert res["ambiguous"] == [] and res["evidence"]["kind"] == "figure" and "ticks 0, 1, 2, 3, 4" in res["evidence"]["note"]


def test_the_uncertainty_comes_from_the_calibration(tmp_path):
    pdf, _, _ = bar_and_marker_figure(tmp_path)
    res = vectorfigure.read_panel(pdf, 1, REGION)
    y = res["calibration"]["y"]
    assert y["half_width_pt"] == 0.25 and y["pt_per_unit"] == 25
    (m,) = by_kind(res, "markers")
    assert m["markers"][0]["u_y"] == pytest.approx(0.25 / 25 / math.sqrt(3), rel=0.05)


# ------------------------------------------------------------------------------------------ log axes
def test_a_log_axis_is_interpolated_in_page_coordinates_then_transformed(tmp_path):
    doc = fitz.open()
    page = doc.new_page()
    fx, fy = axes(page, [0, 5, 10], [1, 10, 100, 1000], ylog=True)
    # a straight drawn line from (0, 1) to (10, 100): at x = 5 the page midpoint, which on this axis is 10, not 50.5
    shape(page, lambda sh: sh.draw_polyline([(fx(0), fy(1)), (fx(10), fy(100))]), color=RED)
    shape(page, lambda sh: sh.draw_polyline([(fx(0), fy(2)), (fx(4), fy(300)), (fx(10), fy(20))]), color=BLUE)
    shape(page, lambda sh: sh.draw_circle((fx(7.5), fy(31.6)), 2.5), color=BLACK, fill=BLACK)
    res = vectorfigure.read_panel(save(doc, tmp_path), 1, REGION, sample_x=[5, 2])
    assert res["calibration"]["y"]["scale"] == "log" and res["calibration"]["x"]["scale"] == "linear"
    lines = {s["colour"]: s for s in by_kind(res, "line")}
    red = lines["#d62629"]["curves"][0]
    (c5,) = red["samples"][0]["crossings"]
    assert close(c5["y"], 10.0) and c5["interpolated"] and c5["direction"] == "x increasing"
    (c2,) = red["samples"][1]["crossings"]
    assert close(c2["y"], 10 ** 0.4)                       # 2.512, not 1 + 0.2 * 99
    assert c5["u_y"] == pytest.approx(10 * math.log(10) * 0.25 / 66.6667 / math.sqrt(3), rel=0.05)   # relative on a log axis
    assert [close(v[1], w) for v, w in zip(red["vertices"], (1, 100))] == [True, True]
    (m,) = by_kind(res, "markers")
    assert close(m["markers"][0]["y"], 31.6)


def test_tiny_values_keep_their_significant_figures(tmp_path):
    doc = fitz.open()
    page = doc.new_page()
    fx, fy = axes(page, [0, 10, 20], [1e-7, 1e-6, 1e-5], ylog=True, ylabels=[("10", "-7"), ("10", "-6"), ("10", "-5")])
    for x, y in ((5, 1.5e-6), (15, 3.2e-7)):
        shape(page, lambda sh: sh.draw_circle((fx(x), fy(y)), 2.5), color=BLUE, fill=BLUE)
    res = vectorfigure.read_panel(save(doc, tmp_path), 1, REGION)
    y = res["calibration"]["y"]
    assert y["scale"] == "log" and "powers of ten" in y["basis"] and [t["label"] for t in y["ticks"]][0].startswith("10^")
    (m,) = by_kind(res, "markers")
    got = [(p["x"], p["y"]) for p in m["markers"]]
    assert close(got[0][1], 1.5e-6) and close(got[1][1], 3.2e-7) and got[1][1] != 0
    assert 0 < m["markers"][0]["u_y"] < 1e-7


def test_an_axis_multiplier_is_named_not_applied_nor_taken_for_a_tick(tmp_path):
    doc = fitz.open()
    page = doc.new_page()
    fx, fy = axes(page, [0, 10, 20], [0, 2, 4])
    page.insert_text((80, 95), "10", fontsize=7)                 # "10^-3" above the y labels: the axis multiplier
    page.insert_text((88.1, 92), "-3", fontsize=5)
    shape(page, lambda sh: sh.draw_circle((fx(5), fy(1.5)), 2.5), color=BLUE, fill=BLUE)
    res = vectorfigure.read_panel(save(doc, tmp_path), 1, REGION)
    assert [t["label"] for t in res["calibration"]["y"]["ticks"]] == ["4", "2", "0"]
    assert close(by_kind(res, "markers")[0]["markers"][0]["y"], 1.5)
    assert any("10^-3" in n and "multiplier" in n for n in res["notes"])


# ------------------------------------------------------------------------------------------ curves
def test_a_bezier_curve_is_evaluated_not_its_control_points(tmp_path):
    doc = fitz.open()
    page = doc.new_page()
    fx, fy = axes(page, [0, 5, 10], [0, 5, 10])
    p0, p3 = (fx(0), fy(0)), (fx(10), fy(10))
    # controls at a third and two thirds of x: x(t) is linear in t, so the curve's y at any x is known in closed form
    c1, c2 = (fx(10 / 3), fy(10)), (fx(20 / 3), fy(0))
    shape(page, lambda sh: sh.draw_bezier(p0, c1, c2, p3), color=RED)
    res = vectorfigure.read_panel(save(doc, tmp_path), 1, REGION, sample_x=[2.5, 5])
    (s,) = by_kind(res, "line")
    (c,) = s["curves"]
    assert c["bezier"] and c["n_vertices"] == 2                # the ends only: control points are not data
    assert [[round(v, 6) for v in p] for p in c["vertices"]] == [[0, 0], [10, 10]]

    def y_at(t):        # in data units: y(t) of the Bézier with control y 0, 10, 0, 10
        return 3 * (1 - t) ** 2 * t * 10 + t ** 3 * 10
    for samp, x in zip(c["samples"], (2.5, 5)):
        (cr,) = samp["crossings"]
        assert close(cr["y"], y_at(x / 10), rel=1e-6) and cr["along"] == "bezier"
    assert not close(c["samples"][0]["crossings"][0]["y"], 2.5)   # a chord between the ends would give 2.5


def test_a_hysteresis_loop_keeps_both_branches_in_path_order(tmp_path):
    doc = fitz.open()
    page = doc.new_page()
    fx, fy = axes(page, [-1, 0, 1], [-1, 0, 1])
    xs = [i / 10 for i in range(-10, 11)]
    up = [(x, math.tanh(3 * (x - 0.3))) for x in xs]           # the increasing branch
    down = [(x, math.tanh(3 * (x + 0.3))) for x in reversed(xs)]
    shape(page, lambda sh: sh.draw_polyline([(fx(x), fy(y)) for x, y in up + down[1:]]), color=BLUE)
    res = vectorfigure.read_panel(save(doc, tmp_path), 1, REGION, sample_x=[0.0, 0.25])
    (c,) = by_kind(res, "line")[0]["curves"]
    assert c["x_reversals"] == 1 and c["n_vertices"] == 41
    first, second = c["samples"][0]["crossings"]
    assert first["direction"] == "x increasing" and close(first["y"], math.tanh(-0.9), rel=1e-6)
    assert second["direction"] == "x decreasing" and close(second["y"], math.tanh(0.9), rel=1e-6)
    lo, hi = c["samples"][1]["crossings"]
    assert lo["interpolated"] and hi["interpolated"] and lo["y"] < hi["y"]


# ------------------------------------------------------------------------------------------ series
def same_colour_figure(tmp_path, with_legend):
    doc = fitz.open()
    page = doc.new_page()
    fx, fy = axes(page, [0, 5, 10], [0, 50, 100])
    for x, y in ((2, 30), (6, 55)):
        shape(page, lambda sh: sh.draw_circle((fx(x), fy(y)), 2.5), color=RED, fill=RED)
    for x, y in ((3, 70), (8, 20)):
        shape(page, lambda sh: sh.draw_rect(fitz.Rect(fx(x) - 2.5, fy(y) - 2.5, fx(x) + 2.5, fy(y) + 2.5)), color=RED, fill=RED)
    if with_legend:
        shape(page, lambda sh: sh.draw_circle((305, 115), 2.5), color=RED, fill=RED)
        page.insert_text((314, 117.5), "fresh", fontsize=7)
        shape(page, lambda sh: sh.draw_rect(fitz.Rect(302.5, 124.5, 307.5, 129.5)), color=RED, fill=RED)
        page.insert_text((314, 129.5), "spent", fontsize=7)
    return save(doc, tmp_path, f"same{with_legend}.pdf")


def test_series_of_one_colour_are_told_apart_by_marker_shape(tmp_path):
    res = vectorfigure.read_panel(same_colour_figure(tmp_path, True), 1, REGION)
    ms = {s["shape"]: s for s in by_kind(res, "markers")}
    assert set(ms) == {"circle", "square"}
    assert ms["circle"]["legend"] == ["fresh"] and ms["square"]["legend"] == ["spent"]
    assert [(p["x"], p["y"]) for p in ms["circle"]["markers"]] == [(2, 30), (6, 55)]
    assert [(p["x"], p["y"]) for p in ms["square"]["markers"]] == [(3, 70), (8, 20)]
    assert ms["circle"]["shares_colour_with"] == [ms["square"]["id"]] and res["ambiguous"] == []


def test_series_of_one_colour_without_a_legend_are_reported_as_ambiguous(tmp_path):
    res = vectorfigure.read_panel(same_colour_figure(tmp_path, False), 1, REGION)
    assert len(by_kind(res, "markers")) == 2
    (amb,) = res["ambiguous"]
    assert "share the colour #d62629" in amb and "marker shape" in amb


# ------------------------------------------------------------------------------------------ refusals
def test_a_raster_panel_is_refused_with_the_eye_reading_path(tmp_path):
    doc = fitz.open()
    page = doc.new_page()
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 60, 40), False)
    pix.clear_with(200)
    page.insert_image(fitz.Rect(60, 60, 500, 360), pixmap=pix)
    with pytest.raises(ScaleError, match=r"embedded image \(raster\).*scale pages region.*Digitizing a figure"):
        vectorfigure.read_panel(save(doc, tmp_path), 1, REGION)


def test_a_panel_without_two_ticks_on_an_axis_is_refused(tmp_path):
    doc = fitz.open()
    page = doc.new_page()
    fx, fy = axes(page, [0, 5, 10], [0, 100], ylabels=["0", None])
    shape(page, lambda sh: sh.draw_circle((fx(3), 200), 2.5), color=RED, fill=RED)
    with pytest.raises(ScaleError, match=r"cannot calibrate the y axis: found 1 numeric tick label"):
        vectorfigure.read_panel(save(doc, tmp_path), 1, REGION)


def test_labels_off_one_scale_are_refused(tmp_path):
    doc = fitz.open()
    page = doc.new_page()
    axes(page, [0, 5, 10], [0, 50, 100], ylabels=["0", "50", "7"])       # not linear, and 0 rules out a log scale
    with pytest.raises(ScaleError, match=r"cannot calibrate the y axis: its tick labels .* do not lie on one"):
        vectorfigure.read_panel(save(doc, tmp_path), 1, REGION)


def test_the_command_prints_the_reading(tmp_path, capsys):
    pdf, _, _ = bar_and_marker_figure(tmp_path)
    assert main(["pages", "vector", str(pdf), "1", "--region", ",".join(map(str, REGION)), "--sample-x=-0.5,1"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["read_from"] == "drawn paths (vector)" and {s["kind"] for s in out["series"]} == {"bars", "markers"}
    assert main(["pages", "vector", str(pdf), "1", "--region", "0.5,0.5,0.4,0.6"]) == 2
