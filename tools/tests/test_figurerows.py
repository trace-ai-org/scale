"""Vector figures read for curation by lines (tools/figurerows.py): a folder started from a PDF with a drawn plot of
known points, its figure read from the drawing, its points recorded as values with the point as evidence."""

import json

import pytest

from conftest import REPO
from scale import curate
from scale.build import Builder
from scale.figurerows import point, read_figures, summary
from scale.lines import compile_lines
from scale.util import ScaleError
from test_vector_figure import RED, axes, shape

fitz = pytest.importorskip("pymupdf")

POINTS = {200: 12.0, 250: 31.5, 300: 54.0}           # temperature (°C) -> conversion (%)


@pytest.fixture()
def folder(tmp_path):
    doc = fitz.open()
    p = doc.new_page()
    p.insert_text((72, 60), "The conversion over Cu/ZnO rises with the temperature.", fontsize=10)
    fx, fy = axes(p, [200, 250, 300], [0, 20, 40, 60])
    for x, y in POINTS.items():
        shape(p, lambda sh: sh.draw_circle((fx(x), fy(y)), 2.5), color=RED, fill=RED)
    p.insert_text((72, 340), "Figure 1. Conversion versus temperature over the Cu/ZnO catalyst.", fontsize=8)
    p.insert_text((72, 380), "The catalyst was reduced before the test.", fontsize=10)
    doc.save(tmp_path / "p.pdf")
    curate.start(tmp_path / "w", pdf=tmp_path / "p.pdf", repo=REPO)
    return tmp_path / "w"


def _series(readings):
    rd = readings["fig1"]["panels"][0]["read"]
    return next(s for s in rd["series"] if s["kind"] == "markers")


def test_a_vector_figure_is_read_and_its_points_are_named_for_the_model(folder):
    readings = read_figures(folder)
    s = _series(readings)
    assert [round(m["y"], 1) for m in s["markers"]] == [12.0, 31.5, 54.0]
    text = summary(readings)
    assert "### fig1: Figure 1" in text and f"{s['id']} markers" in text and "m2 (250, 31.5)" in text
    got = point(readings, f"fig1:{s['id']}.m2")
    assert round(got["y"], 1) == 31.5 and got["u_y"] > 0
    assert got["evidence"]["kind"] == "figure" and got["evidence"]["locator"].startswith("Figure 1")
    assert got["evidence"]["transcription"].startswith(f"{s['id']}.m2: x = 250")
    with pytest.raises(ScaleError, match="no point"):
        point(readings, f"fig1:{s['id']}.m9")
    assert (folder / "work" / "figures" / "fig1.json").is_file()


def test_a_value_cites_a_figure_point_and_its_number_must_be_the_one_read_there(folder):
    readings = read_figures(folder)
    sid = _series(readings)["id"]
    b = Builder(folder, REPO)
    ix = b.tools.index()
    s = next(x for p in ix.order for x in ix.ids(p) if "rises" in ix.get(x))
    lines = f"""test/t1 CatalyticTest @{s} | name="t1"; test_kind=activity
.conditions.conversion_250 = 31.5 % @fig1:{sid}.m2
.conditions.conversion_300 = 45 % @fig1:{sid}.m3
.conditions.conversion_200 = 12 % @fig1:s9.m1
cat/x Catalyst @fig1:{sid}.m1 | name="x"
"""
    problems = compile_lines(b, lines, readings)
    assert [p.split(":")[0] for p in problems] == ["line 3", "line 4", "line 5"], problems
    assert "45 is not the value read at" in problems[0] and "no series s9" in problems[1]
    assert "evidence for a value only" in problems[2]
    v = b.nodes[b.rid("test/t1")]["props"]["conditions"]["conversion_250"]
    assert (v["value"], v["qualifier"], v["uncertainty_kind"]) == (31.5, "approximate", "standard_uncertainty")
    b2 = Builder(folder, REPO)
    assert compile_lines(b2, "\n".join(lines.splitlines()[:2]), readings) == []
    b2.write()
    doc = json.loads(next(folder.glob("*.graph.json")).read_text())
    t = next(n for n in doc["nodes"] if n["id"].endswith("/test/t1"))
    ev = {e["id"]: e for e in t["props"]["evidence"]}
    fig = ev[t["props"]["conditions"]["conversion_250"]["evidence_ids"][0]]
    assert fig["kind"] == "figure" and fig["locator"].startswith("Figure 1") and "m2" in fig["transcription"]
    assert curate.check(folder, REPO, derive_links=True)["errors"] == []


def test_an_axis_with_two_labels_is_left_to_a_reading_by_eye(tmp_path):
    doc = fitz.open()
    p = doc.new_page()
    p.insert_text((72, 60), "The conversion over Cu/ZnO rises with the temperature.", fontsize=10)
    fx, fy = axes(p, [200, 300], [0, 20, 40, 60])
    for x, y in POINTS.items():
        shape(p, lambda sh: sh.draw_circle((fx(x), fy(y)), 2.5), color=RED, fill=RED)
    p.insert_text((72, 340), "Figure 1. Conversion versus temperature over the Cu/ZnO catalyst.", fontsize=8)
    doc.save(tmp_path / "p.pdf")
    curate.start(tmp_path / "w", pdf=tmp_path / "p.pdf", repo=REPO)
    panel = read_figures(tmp_path / "w")["fig1"]["panels"][0]
    assert "read" not in panel and "two tick labels" in panel["refused"] and "x axis" in panel["refused"]


def test_a_panel_missing_from_a_drawing_is_read_by_eye_beside_the_traced_one(folder, monkeypatch):
    from scale import figurerows, rasterfigure
    monkeypatch.setattr(figurerows, "panel_regions", lambda region, letters: [("b", region)])       # no a was found
    readings = read_figures(folder)
    traced, gone = readings["fig1"]["panels"]
    assert "read" in traced and gone["panel"] == "" and "panel a was not found" in gone["refused"]
    job, = rasterfigure.jobs(folder, readings)
    text = "".join(f'panel {c}\naxes x="T" y="X"\nseries s1 "Cu" marker left #ff0000\ns1: 200 {y}\n' for c, y in (("a", 5), ("b", 12)))
    (folder / "work" / "figures" / "raster" / f"{job['job']}.r1.txt").write_text(text)
    got = {p["panel"]: p["read"] for p in rasterfigure.merge(folder, readings)["fig1"]["panels"]}
    assert set(got) == {"a", "b", "b2"} and got["b"] is traced["read"]     # the tracing names no series: the reading stands beside it
    assert got["a"]["series"][0]["markers"][0]["y"] == 5
    for legend, beside in ((["Cu"], False), (["-1.1 V"], True)):           # named as read: once; by a stray label: both
        readings["fig1"]["panels"] = [traced, dict(gone)]
        for s in traced["read"]["series"]:
            s["legend"] = legend
        assert ("b2" in {p["panel"] for p in rasterfigure.merge(folder, readings)["fig1"]["panels"]}) == beside
