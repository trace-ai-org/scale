"""Raster figures for curation by lines (tools/rasterfigure.py): a figure that is an embedded image cropped for a
reader, two readings merged where they agree, and the agreed points cited as values like a vector figure's."""

import json

import pytest

from conftest import REPO
from scale import curate, rasterfigure
from scale.build import Builder
from scale.figurerows import point, read_figures, summary
from scale.lines import compile_lines

fitz = pytest.importorskip("pymupdf")

R1 = """axes x="Potential (V vs RHE)" y="FE (%)"
s1 "Cu" -0.8 45.0 1.0
s1 "Cu" -0.9 52.0 1.0
s2 "CuZn" -0.8 20.0 1.0
"""
R2 = """```
axes x="Potential (V vs RHE)" y="FE (%)"
s1 "Cu" -0.8 46.0 1.0
s1 "Cu" -0.9 60.0 1.0
s2 "CuZn" -0.8 20.4 0.5
s2 "CuZn" -0.9 31.0 1.0
```"""


@pytest.fixture()
def folder(tmp_path):
    doc = fitz.open()
    p = doc.new_page()
    p.insert_text((72, 60), "The faradaic efficiency to ethylene rises at more negative potentials.", fontsize=10)
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 60, 40), 0)
    pix.clear_with(200)
    p.insert_image(fitz.Rect(100, 100, 400, 300), pixmap=pix)
    p.insert_text((72, 330), "Figure 1. Faradaic efficiency to ethylene over Cu and CuZn.", fontsize=8)
    p.insert_text((72, 370), "The catalysts were reduced before the test.", fontsize=10)
    doc.save(tmp_path / "p.pdf")
    curate.start(tmp_path / "w", pdf=tmp_path / "p.pdf", repo=REPO)
    return tmp_path / "w"


def test_a_raster_panel_is_cropped_with_its_prompt(folder):
    readings = read_figures(folder)
    assert "refused" in readings["fig1"]["panels"][0]
    jobs = rasterfigure.jobs(folder, readings)
    assert [j["job"] for j in jobs] == ["fig1"]
    d = folder / "work" / "figures" / "raster"
    assert (d / "fig1.png").stat().st_size > 0 and "Figure 1. Faradaic efficiency" in (d / "fig1.md").read_text()
    assert json.loads((d / "jobs.json").read_text())[0]["region"] == readings["fig1"]["panels"][0]["region"]


def test_two_readings_keep_the_points_they_agree_on_and_one_reading_alone_and_list_disagreements(folder):
    readings = read_figures(folder)
    rasterfigure.jobs(folder, readings)
    d = folder / "work" / "figures" / "raster"
    (d / "fig1.r1.txt").write_text(R1)
    (d / "fig1.r2.txt").write_text(R2.split("\n", 1)[1].rsplit("```", 1)[0])
    rasterfigure.merge(folder, readings)
    rd = readings["fig1"]["panels"][0]["read"]
    s1, s2 = rd["series"]
    assert [(m["x"], m["y"]) for m in s1["markers"]] == [(-0.8, 45.5)] and s1["legend"] == "Cu"
    assert s1["markers"][0]["u_y"] == 1.0                       # the larger of the given and half the difference
    assert [(m["x"], m["y"]) for m in s2["markers"]] == [(-0.8, pytest.approx(20.2)), (-0.9, 31.0)]   # read once
    assert rd["unconfirmed"] == ["s1 x=-0.9: y read 52 and 60"]
    assert rd["evidence"]["reading"] == "vision" and "two independent readings agree" in rd["evidence"]["note"]
    text = summary(readings)
    assert "panel fig1 (read by eye" in text and "x Potential (V vs RHE)" in text and "m1 (-0.8, 45.5)" in text
    got = point(readings, "fig1:s1.m1")
    assert (got["y"], got["evidence"]["kind"], got["evidence"]["locator"]) == (45.5, "figure", "Figure 1, p. 1")


def test_an_agreed_point_is_cited_as_a_value_and_a_different_number_is_a_problem(folder):
    readings = read_figures(folder)
    rasterfigure.jobs(folder, readings)
    d = folder / "work" / "figures" / "raster"
    (d / "fig1.r1.txt").write_text(R1)
    (d / "fig1.r2.txt").write_text(R1)
    rasterfigure.merge(folder, readings)
    b = Builder(folder, REPO)
    ix = b.tools.index()
    s = next(x for p in ix.order for x in ix.ids(p) if "rises" in ix.get(x))
    lines = f"""test/t1 CatalyticTest @{s} | name="t1"; test_kind=activity
.conditions.fe_c2h4 = 52 % @fig1:s1.m2
.conditions.fe_c2h4_cuzn = 25 % @fig1:s2.m1
"""
    problems = compile_lines(b, lines, readings)
    assert [p.split(":")[0] for p in problems] == ["line 3"] and "25 is not the value read at" in problems[0]
    v = b.nodes[b.rid("test/t1")]["props"]["conditions"]["fe_c2h4"]
    assert (v["value"], v["qualifier"]) == (52.0, "approximate")


def test_a_reader_model_reads_each_panel_twice_on_its_own_and_nothing_plotted_is_kept(folder):
    readings = read_figures(folder)
    rasterfigure.jobs(folder, readings)
    asked = []

    def reader(messages):
        content = messages[0]["content"]
        asked.append([c["type"] for c in content])
        return 'none "a photograph of the cell"' if len(asked) == 1 else R1
    written = rasterfigure.read(folder, reader, reads=2, workers=1)
    assert sorted(written) == ["fig1.r1", "fig1.r2"] and asked[0] == ["image", "text"]
    rasterfigure.merge(folder, readings)
    assert readings["fig1"]["panels"][0]["nothing_plotted"] == "a photograph of the cell"
    assert "nothing plotted (a photograph of the cell)" in summary(readings)
    assert rasterfigure.read(folder, reader, reads=2) == []          # readings already written are kept


def test_one_image_holding_lettered_panels_is_split_by_the_panels_the_reader_names(folder):
    readings = read_figures(folder)
    rasterfigure.jobs(folder, readings)
    d = folder / "work" / "figures" / "raster"
    two = """panel a
axes x="Cell potential (V)" y="j (mA/cm2)"
s1 "3:1" 2.0 99 3
panel (b)
axes x="Cell potential (V)" y="COCE (%)"
s1 "3:1" 2.0 88 2
s2 "5:1" 2.0 91 2
"""
    (d / "fig1.r1.txt").write_text(two)
    (d / "fig1.r2.txt").write_text(two)
    rasterfigure.merge(folder, readings)
    panels = readings["fig1"]["panels"]
    assert [p["panel"] for p in panels] == ["a", "b"]
    assert panels[1]["read"]["axes"]["y"] == "COCE (%)" and len(panels[1]["read"]["series"]) == 2
    assert point(readings, "fig1b:s2.m1")["y"] == 91.0 and point(readings, "fig1a:s1.m1")["y"] == 99.0
    assert "panel fig1b (read by eye" in summary(readings)
    (d / "fig1.r1.txt").write_text(two + "panel c\nnone \"an equivalent circuit\"\n")      # one panel without a plot
    readings = rasterfigure.merge(folder, read_figures(folder))
    assert [p["panel"] for p in readings["fig1"]["panels"]] == ["a", "b"]


def test_the_driver_has_the_raster_panels_read_and_their_points_recorded(folder):
    from scale.curate_lines import curate_folder
    b = Builder(folder, REPO)
    ix = b.tools.index()
    s = next(x for p in ix.order for x in ix.ids(p) if "rises" in ix.get(x))

    def model(messages):
        task = messages[-1]["content"].split("# Your task", 1)[1]
        if "List every record" in task:
            return f"```\n## tests\ntest/t1 CatalyticTest @{s} | name=\"t1\"; test_kind=activity\n```"
        if "Section **figures**" in task:
            assert "panel fig1 (read by eye" in messages[-1]["content"]
            return "```\nUSE test/t1\n.conditions.fe_cu = 52 % @fig1:s1.m2\n```"
        return "```\n# nothing here\n```"
    reads = []

    def reader(messages):
        reads.append(1)
        return R1
    out = curate_folder(folder, model, REPO, workers=1, more_parts=0, figure_reader=reader)
    assert len(reads) == 2 and out["raster_panels"]["read"] == 1 and out["written"], out
    doc = json.loads(next(folder.glob("*.graph.json")).read_text())
    t = next(n for n in doc["nodes"] if n["id"].endswith("/test/t1"))
    v = t["props"]["conditions"]["fe_cu"]
    ev = {e["id"]: e for e in t["props"]["evidence"]}[v["evidence_ids"][0]]
    assert (v["value"], ev["kind"], ev["reading"]) == (52.0, "figure", "vision")


def test_a_hash_inside_a_name_is_kept_and_a_comment_or_colour_is_told_apart():
    r = rasterfigure.parse('axes x="Reaction coordinate" y="Energy (eV)"\n'
                           'series s1 "Card #04-0836" curve left #cc0000   # a comment\n'
                           's1: "*CO+#CO" 0; "O*C+C#OH" 1.24; "C2H4" -2.28  # and another')
    assert [(p["x"], p["y"]) for p in r["points"]] == [("*CO+#CO", 0), ("O*C+C#OH", 1.24), ("C2H4", -2.28)]
    assert r["points"][0]["legend"] == "Card #04-0836" and r["points"][0]["colour"] == "#cc0000" and not r["problems"]


def test_values_without_x_take_the_printed_labels_only_when_the_numbers_agree():
    head = 'axes x="Sample" y="Yield (%)" xticks="A, B, C" yticks="0 10"\nseries s1 "x" bar left #000000\n'
    assert [(p["x"], p["y"]) for p in rasterfigure.parse(head + "s1: 1; 2; 3")["points"]] == [("A", 1), ("B", 2), ("C", 3)]
    r = rasterfigure.parse(head + "s1: 1; 2")
    assert not r["points"] and len(r["problems"]) == 2


def test_a_legend_on_the_points_own_line_is_read():
    r = rasterfigure.parse('axes x="State" y="Share (%)"\ns1 "Metal": "start, A" 89; "end, A" 38.5')
    assert [(p["legend"], p["x"], p["y"]) for p in r["points"]] == [("Metal", "start, A", 89), ("Metal", "end, A", 38.5)]
