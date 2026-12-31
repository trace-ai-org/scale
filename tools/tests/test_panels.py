"""A figure cut into its panels, and the readings of the pieces put together (scale.panels, scale.rasterfigure)."""
import json
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")

from conftest import REPO  # noqa: E402
from scale import curate, factrecord, panels, rasterfigure  # noqa: E402
from scale.factrecord import added  # noqa: E402
from scale.figurerows import point, read_figures  # noqa: E402
from scale.lines import FIGPOINT  # noqa: E402


def sheet(w=1200, h=900):
    return np.full((h, w, 3), 255, np.uint8)


def plot(a, x0, y0, x1, y1):
    """Two axis lines, a block of tick labels left of them and a title below."""
    a[y0:y1, x0:x0 + 3] = 0
    a[y1 - 3:y1, x0:x1] = 0
    a[y0 + 40:y1 - 40, x0 + 60:x1 - 40] = 120
    a[y0 + 10:y1 - 10:40, x0 - 30:x0 - 12] = 60
    a[y1 + 20:y1 + 32, (x0 + x1) // 2 - 60:(x0 + x1) // 2 + 60] = 60


def inside(box, x0, y0, x1, y1):
    return box[0] <= x0 and box[1] <= y0 and box[2] >= x1 and box[3] >= y1


def test_four_plots_become_four_pieces_in_reading_order_each_with_its_labels():
    a = sheet()
    spots = [(100, 40, 540, 380), (700, 40, 1140, 380), (100, 490, 540, 830), (700, 490, 1140, 830)]
    for s in spots:
        plot(a, *s)
    got = panels.cut(a)
    assert len(got) == 4
    for b, (x0, y0, x1, y1) in zip(got, spots):
        assert inside(b, x0 - 30, y0, x1, y1 + 32)


def test_plots_whose_gutters_a_label_closes_are_parted_by_their_axes():
    a = sheet()
    plot(a, 100, 40, 560, 800)
    plot(a, 660, 40, 1140, 800)
    a[400:420, 500:700] = 0                                       # a label drawn across the gutter
    got = panels.cut(a)
    assert len(got) == 2 and inside(got[0], 70, 40, 560, 800) and inside(got[1], 660, 40, 1140, 800)


def test_one_plot_and_an_empty_image_stay_whole():
    a = sheet()
    plot(a, 100, 60, 1140, 800)
    assert panels.cut(a) == [(0, 0, 1200, 900)] and panels.cut(sheet()) == [(0, 0, 1200, 900)]


def test_a_piece_without_a_letter_takes_the_one_its_place_leaves_open():
    got = rasterfigure.lettered(["panel a\ns1: 1 2", "panel -\ns1: 1 3", "panel (c)\ns1: 1 4"])
    assert [t.splitlines()[0] for t in got] == ["panel a", "panel b", "panel (c)"]
    assert rasterfigure.lettered(["panel -\ns1: 1 2"]) == ["s1: 1 2"]


def test_a_second_plot_in_a_panel_does_not_overwrite_the_first():
    r = rasterfigure.parse('panel e\naxes x="" y="size"\nseries s1 "size" marker left\ns1: 1 8.1\n'
                           'axes x="size" y="frequency"\nseries s1 "frequency" bar left\ns1: 4.5 0.025')
    assert [(p["panel"], p["legend"], p["y"]) for p in r["points"]] == [("e", "size", 8.1), ("e2", "frequency", 0.025)]
    assert r["panel_axes"]["e2"]["y"] == "frequency"


def two_plots(tmp_path):
    """A source whose one figure is an image of two plots, side by side."""
    fitz = pytest.importorskip("pymupdf")
    a = sheet()
    plot(a, 100, 60, 540, 800)
    plot(a, 700, 60, 1140, 800)
    doc = fitz.open()
    p = doc.new_page()
    p.insert_text((72, 60), "The rate rises with the temperature over both catalysts.", fontsize=10)
    p.insert_image(fitz.Rect(100, 100, 500, 400), pixmap=fitz.Pixmap(fitz.csRGB, 1200, 900, a.tobytes(), False))
    p.insert_text((72, 430), "Figure 1. Rate against temperature.", fontsize=8)
    doc.save(tmp_path / "p.pdf")
    curate.start(tmp_path / "w", pdf=tmp_path / "p.pdf", repo=REPO)


@pytest.mark.parametrize("reads", [1, 2])
def test_an_image_of_two_plots_is_read_one_plot_at_a_time_beside_the_whole(tmp_path, reads):
    two_plots(tmp_path)
    readings = read_figures(tmp_path / "w")
    job, = rasterfigure.jobs(tmp_path / "w", readings)
    assert len(job["pieces"]) == 2
    asked = []

    def reader(messages):
        asked.append([c["type"] for c in messages[0]["content"]])
        n = (len(asked) - 1) % 2
        return f'```\npanel {"ab"[n]}\naxes x="T (K)" y="rate"\nseries s1 "Cu" marker left #000000\ns1: 300 {n + 1}; 400 {n + 5}\n```'
    rasterfigure.read(tmp_path / "w", reader, reads=reads, workers=1)
    assert asked == [["image", "image", "text"]] * (2 * reads)
    rasterfigure.merge(tmp_path / "w", readings)
    places = [x["region"] for x in readings["fig1"]["panels"]]          # each panel's own place, not the figure's
    assert places == job["places"] and places[0][2] < places[1][2] and readings["fig1"]["panels"][1]["read"]["evidence"]["region"] == places[1]
    assert [(x["panel"], [m["y"] for m in x["read"]["series"][0]["markers"]]) for x in readings["fig1"]["panels"]] == [("a", [1, 5]), ("b", [2, 6])]


def test_a_second_plot_of_an_unlettered_figure_is_cited_apart_from_figure_twelve():
    r = rasterfigure.parse('axes x="t" y="size"\nseries s1 "size" marker left\ns1: 1 8.1\n'
                           'axes x="size" y="frequency"\nseries s1 "frequency" bar left\ns1: 4.5 0.025')
    assert [p["panel"] for p in r["points"]] == ["", "a2"]
    readings = {"fig1": {"label": "Figure 1", "page": "1", "panels": [
        {"panel": L, "read": rasterfigure.reading_of({"pdf_page": 1, "region": [0, 0, 1, 1]}, [p for p in r["points"] if p["panel"] == L], {}, [], 1)}
        for L in ("", "a2")]}}
    assert point(readings, "fig1a2:s1.m1")["y"] == 0.025 and point(readings, "fig1:s1.m1")["y"] == 8.1
    assert FIGPOINT.match("fig1a2:s1.m1") and FIGPOINT.match("figS3k:s1.c1@0.5")


def test_two_series_with_one_number_in_a_panel_stay_two():
    r = rasterfigure.parse('panel a\nseries s1 "Cu" marker left\ns1: 1 2\npanel a\nseries s1 "Ag" marker left\ns1: 1 9')
    assert [(p["series"], p["legend"], p["y"]) for p in r["points"]] == [("s1", "Cu", 2), ("s2", "Ag", 9)]


def test_two_readings_are_compared_on_their_own_panels_scale():
    text = 'panel a\nseries s1 "Cu" marker left\ns1: 1 {}\npanel b\nseries s1 "T" marker left\ns1: 1 100; 2 5000'
    got, off = rasterfigure.consensus(*(rasterfigure.parse(text.format(y)) for y in (0.2, 0.9)))
    assert len(off) == 1 and off[0].startswith("a s1") and all(p["panel"] == "b" for p in got)


def test_a_point_line_that_is_not_x_y_is_listed_and_an_apostrophe_is_a_letter():
    r = rasterfigure.parse("series s1 \"Cu\" marker left\ns1: -0.8 45.2 0.5; \u22120.9, 46; 1,200 3; Cu foil 7; 5' 8")
    assert [(p["x"], p["y"]) for p in r["points"]] == [(-0.9, 46), (1200, 3), ("Cu foil", 7), ("5'", 8)]
    assert len(r["problems"]) == 1 and "-0.8 45.2 0.5" in r["problems"][0]


def test_a_second_readings_series_are_told_by_name_not_by_number():
    one = rasterfigure.parse('panel a\nseries s1 "Cu" marker left\ns1: 1 2; 2 90')
    two = rasterfigure.parse('panel a\nseries s1 "CuZn" marker left\ns1: 1 30; 5 31\nseries s2 "Cu" marker left\ns2: 1 2; 2 40; 1.5 2')
    got, off = rasterfigure.consensus(one, two)
    assert {(p["series"], p["legend"]) for p in got} == {("s1", "Cu"), ("s2", "CuZn")}
    assert len(off) >= 2 and all(u.startswith("a s") for u in off)


def test_two_parts_of_one_letter_stay_two_and_a_new_reading_is_measured_again(tmp_path):
    fitz = pytest.importorskip("pymupdf")
    png = tmp_path / "fig1.png"
    fitz.Pixmap(fitz.csRGB, 1200, 900, sheet().tobytes(), False).save(png)
    parts = ['panel a\naxes x="t" y="j"\nseries s1 "Cu" marker left\ns1: 1 2', 'panel a\naxes x="size" y="count"\nseries s1 "n" bar left\ns1: 4 500']
    text = rasterfigure._joined(png, [png, png], [[0, 0, .5, 1], [.5, 0, 1, 1]], parts, True)
    r = rasterfigure.parse(text)
    kept = rasterfigure._kept(png, r)
    assert [(p["panel"], p["legend"], p["y"]) for p in kept["points"]] == [("a", "Cu", 2), ("a2", "n", 500)]
    assert kept["places"] == {"a": [0, 0, .5, 1], "a2": [.5, 0, 1, 1]}
    again = rasterfigure.parse(text.replace("1 2", "1 3"))
    assert [p["y"] for p in rasterfigure.measured_points(png, again)] == [3, 500]


def test_panels_named_by_a_word_or_a_number_are_told_apart():
    plot_ = 'axes x="E" y="j"\nseries s1 "Ar" curve left\ns1: 0 {}\n'
    r = rasterfigure.parse("panel 1\n" + plot_.format(1) + "panel 2\n" + plot_.format(2))
    assert [(p["panel"], p["y"]) for p in r["points"]] == [("a", 1), ("b", 2)] and not r["problems"]
    for head in ("panel top", "panel: single", "panel -"):
        r = rasterfigure.parse(head + "\n" + plot_.format(1))
        assert [p["panel"] for p in r["points"]] == [""] and not r["problems"]


def test_one_plot_lettered_in_one_reading_only_is_one_plot():
    text = '{}axes x="E" y="j"\nseries s1 "Cu" marker left\ns1: 1 2; 2 4\naxes x="t" y="q"\nseries s1 "in" marker left\ns1: 1 7'
    one, two = rasterfigure.parse(text.format("")), rasterfigure.parse(text.format("panel a\n"))
    for a, b, first in ((one, two, ""), (two, one, "a")):
        got, off = rasterfigure.consensus(a, rasterfigure._alike(a, b))
        assert [(p["panel"], p["y"], p["reads"]) for p in got] == [(first, 2, 2), (first, 4, 2), ("a2", 7, 2)] and not off
    lettered = rasterfigure.parse(text.format("panel top\n").replace('axes x="t"', 'panel bottom\naxes x="t"'))      # a and b to the first
    got, off = rasterfigure.consensus(lettered, rasterfigure._alike(lettered, two))
    assert [(p["panel"], p["reads"]) for p in got] == [("a", 2), ("a", 2), ("b", 2)] and not off


FIRST = 'panel a\naxes x="E" y="j"\nseries s1 "Cu" marker left\ns1: 1 2; 2 3; 3 4\na | O | Cu | rises | - | - | -'


def test_a_second_look_adds_what_is_new_and_changes_nothing():
    more = ('panel a\naxes x="E" y="j"\nseries s2 "Ag" marker left\ns2: 1 5; 2 6\nseries s3 "Cu" marker left\ns3: 1 9; 2 9; 3 9\n'
            "a | O | Cu | rises | - | - | -\na | O | Ag | lies above Cu | - | - | -")
    got = added(FIRST, more)
    assert got.startswith(FIRST) and got.count("lies above Cu") == 1 and got.count("rises") == 1 and "s3:" not in got
    pts = rasterfigure.parse("\n".join(x for x in got.splitlines() if " | " not in x))["points"]
    assert [(p["panel"], p["legend"], p["y"]) for p in pts][3:] == [("a", "Ag", 5.0), ("a", "Ag", 6.0)]
    assert added(FIRST, "complete") == FIRST


def test_a_second_look_can_add_an_inset():
    got = added(FIRST, 'panel a\naxes x="t" y="q"\nseries s2 "inset" curve left\ns2: 0 1; 5 2')
    pts = rasterfigure.parse("\n".join(x for x in got.splitlines() if " | " not in x))["points"]
    assert {p["panel"] for p in pts} == {"a", "a2"}


def test_a_proof_reading_replaces_the_series_it_writes_again_and_adds_the_rest():
    first = ('panel b\naxes x="t (h)" y="Yield (%)"\nseries s1 "A" curve left #000000\ns1: 0 1; 1 2\n'
             'series s2 "B" curve left #ff0000\ns2: 0 5; 1 6')
    proof = ('panel b\nseries s2 "C" curve left #ff0000\ns2: 0 7; 1 9; 2 11\n'
             'series s3 "D" marker left #00ff00\ns3: 0 3\nb | O | A | flat after 1 h | - | - | -')
    got = factrecord.corrected(first, proof)
    pts = rasterfigure.parse("\n".join(x for x in got.splitlines() if not factrecord.picture_line(x)))["points"]
    assert [(p["legend"], p["y"]) for p in pts] == [("A", 1), ("A", 2), ("C", 7), ("C", 9), ("C", 11), ("D", 3)]
    assert "flat after 1 h" in got
    assert factrecord.corrected(first, "complete") == first
    unnamed = factrecord.corrected(first, "panel b\nseries s2\ns2: 0 7; 1 9")      # the name read first stays
    assert [(p["legend"], p["y"]) for p in rasterfigure.parse(unnamed)["points"]] == [("A", 1), ("A", 2), ("B", 7), ("B", 9)]
    assert factrecord.corrected(first, 'panel b\nseries s2 "C" curve left #ff0000\ns2: not readable') .count("s2: 0 5; 1 6") == 1


def test_the_looks_are_set_before_the_figures_are_read(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr(factrecord.figurestore, "keep", lambda folder: {})
    monkeypatch.setattr(factrecord.Recorder, "read_panels", lambda self, *a: seen.update(looks=self.looks, proof=self.proof))
    monkeypatch.setattr(factrecord, "inventory", lambda folder, *a: {"index": None, "sentences": [], "references": set(), "tables": {}, "figures": {}})
    closer = object()
    factrecord.Recorder(tmp_path, lambda m: "", figure_reader=lambda m: "", looks=2, proof=closer)
    assert seen == {"looks": 2, "proof": closer}


def test_the_record_keeps_each_panels_place_and_measures_its_points_once(tmp_path):
    two_plots(tmp_path)
    asked = []

    def reader(messages):
        asked.append(1)
        name = ("top", "2")[(len(asked) - 1) % 2]        # named, not lettered: the pieces' places give the letters
        return (f'panel {name}\naxes x="T (K)" y="rate"\nseries s1 "Cu" marker left #000000\ns1: 300 {len(asked)}; 400 {len(asked) + 4}\n'
                "- | O | Cu | rises with temperature | - | - | -")
    r = factrecord.Recorder(tmp_path / "w", lambda m: "", figure_reader=reader, workers=1)
    d = tmp_path / "w" / "work" / "figures" / "raster"
    job, = json.loads((d / "jobs.json").read_text())
    kept = rasterfigure._kept(Path(job["png"]), rasterfigure.parse((d / f"{job['job']}.r1.txt").read_text()))
    assert len(asked) == 2 and sorted(kept["places"]) == ["a", "b"] and [p["y"] for p in kept["points"]] == [1, 5, 2, 6]
    assert [p["region"] for p in r.inv["figures"]["fig1"]["panels"]] == job["places"]
    assert [f["picture"][:5] for f in r.pictures] == ["fig1a", "fig1b"]
