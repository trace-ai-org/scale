"""Points put where they are drawn (tools/digitize.py): plots drawn here with known values, read a little wrong, measured."""

import pytest

np = pytest.importorskip("numpy")
fitz = pytest.importorskip("pymupdf")

from scale import digitize, rasterfigure  # noqa: E402

X0, X1, Y0, Y1 = 60, 260, 20, 170        # the plot's frame, in points: x 0..10, y 0..100


def at(x, y):
    return X0 + x * (X1 - X0) / 10, Y1 - y * (Y1 - Y0) / 100


def draw(paint):
    doc = fitz.open()
    p = doc.new_page(width=290, height=210)
    p.draw_rect(fitz.Rect(X0, Y0, X1, Y1), color=(0, 0, 0), width=1)
    for v in range(0, 11, 2):
        x, _ = at(v, 0)
        p.draw_line((x, Y1), (x, Y1 + 4), width=1)
        p.insert_text((x - 3 * len(str(v)), Y1 + 15), str(v), fontsize=9)
    for v in range(0, 101, 20):
        _, y = at(0, v)
        p.draw_line((X0 - 4, y), (X0, y), width=1)
        p.insert_text((X0 - 8 - 5 * len(str(v)), y + 3), str(v), fontsize=9)
    paint(p)
    pm = p.get_pixmap(dpi=300)
    return np.frombuffer(pm.samples, np.uint8).reshape(pm.height, pm.width, 3)


AXES = 'axes x="t (h)" y="FE (%)" xticks="0 2 4 6 8 10" yticks="0 20 40 60 80 100" at="55% 45%"\n'


def refine(img, lines):
    return digitize.refine(img, rasterfigure.parse(AXES + lines))


def test_markers_are_measured_to_a_fraction_of_a_percent():
    true = [(1, 23.4), (3, 41.7), (5, 58.2), (7, 66.6), (9, 71.3)]

    def paint(p):
        for x, y in true:
            p.draw_circle(at(x, y), 3, color=(0.8, 0.1, 0.1), fill=(0.8, 0.1, 0.1))
    pts, how = refine(draw(paint), 'series s1 "Cu" marker left #cc1a1a\ns1: 1 25; 3 40; 5 60; 7 65; 9 73\n')
    assert how[""]["measured"] == 5
    assert [p["x"] for p in pts] == [1, 3, 5, 7, 9]
    assert all(abs(p["y"] - y) < 0.5 and p["measured"] for p, (_, y) in zip(pts, true))


def test_a_curve_is_followed_and_bars_are_measured():
    def curve(p):
        p.draw_polyline([at(x / 10, 10 + 0.8 * (x / 10) ** 2) for x in range(5, 96)], color=(0, 0, 0.8), width=1.2)
    pts, _ = refine(draw(curve), 'series s1 "Cu" curve left #0000cc\ns1: 0.5 11; 3 18; 5 31; 7 48; 9.5 81\n')
    assert len(pts) >= 20 and all(abs(p["y"] - (10 + 0.8 * p["x"] ** 2)) < 1 for p in pts)

    def bars(p):
        for x, y in ((2, 33.3), (5, 77.7), (8, 12.1)):
            a, b = at(x - 0.6, y), at(x + 0.6, 0)
            p.draw_rect(fitz.Rect(*a, *b), color=(0.1, 0.6, 0.3), fill=(0.1, 0.6, 0.3))
    pts, _ = refine(draw(bars), 'series s1 "FE" bar left #1a994d\ns1: "Cu" 35; "Ag" 75; "Au" 12\n')
    assert [p["x"] for p in pts] == ["Cu", "Ag", "Au"]
    assert all(abs(p["y"] - y) < 1 for p, y in zip(pts, (33.3, 77.7, 12.1)))


def test_what_cannot_be_measured_keeps_the_value_the_model_read():
    blank = np.full((400, 500, 3), 255, np.uint8)
    pts, how = refine(blank, 'series s1 "Cu" marker left #cc1a1a\ns1: 1 25; 3 40\n')
    assert [(p["x"], p["y"]) for p in pts] == [(1, 25), (3, 40)] and not how[""]["calibrated"]

    def far(p):                                          # the colour is there, far from what was read
        for x in (1, 3, 5, 7, 9):
            p.draw_circle(at(x, 90), 3, color=(0.8, 0.1, 0.1), fill=(0.8, 0.1, 0.1))
    pts, _ = refine(draw(far), 'series s1 "Cu" marker left #cc1a1a\ns1: 1 10; 3 12; 5 14; 7 16; 9 18\n')
    assert [p["y"] for p in pts] == [10, 12, 14, 16, 18]


def test_numbers_listed_from_the_wrong_end_are_turned_round():
    def paint(p):
        for x, y in ((1, 20), (3, 35), (5, 50), (7, 80), (9, 95)):
            p.draw_circle(at(x, y), 3, color=(0.8, 0.1, 0.1), fill=(0.8, 0.1, 0.1))
    img = draw(paint)
    r = rasterfigure.parse(AXES.replace("0 2 4 6 8 10", "10 8 6 4 2 0") + 'series s1 "Cu" marker left #cc1a1a\ns1: 1 20; 3 35; 5 50; 7 80; 9 95\n')
    pts, _ = digitize.refine(img, r)
    assert all(abs(p["y"] - y) < 1 for p, y in zip(sorted(pts, key=lambda p: p["x"]), (20, 35, 50, 80, 95)))


@pytest.mark.parametrize("kind", ["marker", "curve"])
def test_an_axis_whose_numbers_fall_is_measured_as_it_is_printed(kind):
    true = [(1, 10), (2, 12), (3, 80), (4, 30), (6, 20), (9, 15)]
    doc = fitz.open()
    p = doc.new_page(width=290, height=210)
    p.draw_rect(fitz.Rect(X0, Y0, X1, Y1), color=(0, 0, 0), width=1)
    for v in range(0, 11, 2):
        x, _ = at(10 - v, 0)
        p.draw_line((x, Y1), (x, Y1 + 4), width=1)
        p.insert_text((x - 3 * len(str(v)), Y1 + 15), str(v), fontsize=9)
    for v in range(0, 101, 20):
        _, y = at(0, v)
        p.draw_line((X0 - 4, y), (X0, y), width=1)
        p.insert_text((X0 - 8 - 5 * len(str(v)), y + 3), str(v), fontsize=9)
    spots = [at(10 - x, y) for x, y in true]
    if kind == "marker":
        for s in spots:
            p.draw_circle(s, 3, color=(0.8, 0.1, 0.1), fill=(0.8, 0.1, 0.1))
    else:
        p.draw_polyline(spots, color=(0.8, 0.1, 0.1), width=1.2)
    pm = p.get_pixmap(dpi=300)
    img = np.frombuffer(pm.samples, np.uint8).reshape(pm.height, pm.width, 3)
    said = "; ".join(f"{x} {y + 1}" for x, y in true)
    for ticks in ("10 8 6 4 2 0", "0 2 4 6 8 10"):                          # listed as printed, or from the wrong end
        r = rasterfigure.parse(AXES.replace("0 2 4 6 8 10", ticks) + f'series s1 "Cu" {kind} left #cc1a1a\ns1: {said}\n')
        pts, how = digitize.refine(img, r)
        assert (how[""]["measured"] >= len(true)) == (ticks[0] == "1")       # listed the other way round: left as read
        assert abs(max(pts, key=lambda q: q["y"])["x"] - 3) < 0.15
        assert all(abs(q["y"] - np.interp(q["x"], *zip(*true))) < 3 for q in pts)


def test_numbers_listed_falling_with_points_that_fit_both_ways_stay_as_read():
    def paint(p):
        for x, y in ((1, 20), (3, 50), (5, 80), (7, 50), (9, 20)):
            p.draw_circle(at(x, y), 3, color=(0.8, 0.1, 0.1), fill=(0.8, 0.1, 0.1))
    r = rasterfigure.parse(AXES.replace("0 2 4 6 8 10", "10 8 6 4 2 0") + 'series s1 "Cu" marker left #cc1a1a\ns1: 1 21; 3 51; 5 81; 7 51; 9 21\n')
    pts, how = digitize.refine(draw(paint), r)
    assert how[""]["measured"] == 0 and [q["y"] for q in pts] == [21, 51, 81, 51, 21]
