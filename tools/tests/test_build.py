"""The build API (tools/build.py) over a folder started from a small PDF made here: a sentence of prose and a ruled
table, one column of which prints a power of ten in its header."""

import json

import pytest

from conftest import REPO
from scale import curate
from scale.build import Builder
from test_document_map import grid

pymupdf = pytest.importorskip("pymupdf")

PROSE = "The Cu/ZnO catalyst was tested at 250 °C and 50 bar in a fixed-bed reactor."


@pytest.fixture()
def folder(tmp_path):
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((72, 72), PROSE, fontsize=10)
    p.insert_text((72, 110), "Table 1. Rates over the catalysts.", fontsize=8)
    grid(p, 120, [["Sample", "Conversion (%)", "k (x10-3 s-1)"], ["Cu", "12.5", "4.1"], ["CuZn", "8.1", "2.5"]])
    doc.save(tmp_path / "p.pdf")
    curate.start(tmp_path / "w", pdf=tmp_path / "p.pdf", repo=REPO)
    return tmp_path / "w"


def _sentence(b, text):
    ix = b.tools.index()
    return next(sid for p in ix.order for sid in ix.ids(p) if text in ix.get(sid))


def test_records_values_and_links_are_written_with_quotes_from_the_cited_sentences(folder):
    b = Builder(folder, REPO)
    s = _sentence(b, "250 °C")
    cat = b.N("catalyst/cu-zno", "Catalyst", s, name="Cu/ZnO")
    test = b.N("test/t1", "CatalyticTest", s, name="test at 250 °C", test_kind="activity",
               conditions={"temperature": b.V(250, "°C", s), "pressure": b.V(50, "bar", s)})
    b.L("EXAMINES", test, cat, s)
    assert b.problems == []
    res = b.write()
    assert res["nodes"] >= 2 and res["links"] >= 1
    doc = json.loads(next(folder.glob("*.graph.json")).read_text())
    t = next(n for n in doc["nodes"] if n["id"] == test)
    temp = t["props"]["conditions"]["temperature"]
    assert (temp["value"], temp["unit"]) == (250, "°C")
    cited = {e["id"]: e for e in t["props"]["evidence"]}
    assert "250" in cited[temp["evidence_ids"][0]]["quote"] and cited[temp["evidence_ids"][0]]["locator"] == "p. 1"
    assert test.startswith("ex:pub/") and "/test/t1" in test
    res = curate.check(folder, REPO, derive_links=True)                  # REPORTED_IN links derived
    assert res["errors"] == [], res["errors"]


def test_a_table_cell_is_read_from_the_document_map_with_the_headers_power_of_ten(folder):
    b = Builder(folder, REPO)
    conv = b.C("tab1", 1, "Conversion")
    k = b.C("tab1", 2, 2, "s-1")
    assert (conv["value"], conv["unit"]) == (12.5, "%") and "as_reported" not in conv
    assert k["value"] == pytest.approx(2.5e-3) and k["as_reported"] == "2.5" and "x 0.001" in k["note"]
    ev = conv["_evidence"][0]
    assert (ev["kind"], ev["locator"]) == ("table", "p. 1, Table 1")
    assert b.problems == []


def test_nothing_is_guessed_every_mistake_is_a_problem_and_nothing_is_written(folder):
    b = Builder(folder, REPO)
    s = _sentence(b, "250 °C")
    b.N("catalyst/x", "Catalist", s)                       # no such label
    b.N("catalyst/y", "Catalyst", "99.1", colour="black")  # no such sentence, no such property
    b.L("TESTED_BY", "catalyst/y", "catalyst/x")           # no such link type; no record catalyst/x
    b.L("USES_CATALYST", "catalyst/y", "catalyst/y")       # a Catalyst is no CatalyticTest, nor a CatalystSample
    b.C("tab1", 9, "Conversion")                           # no such row
    b.C("tab1", 1, "Sample")                               # not a number
    b.V("250", "°C", s)                                     # a number given as text
    assert len(b.problems) == 10, b.problems
    graph = next(folder.glob("*.graph.json"))
    before = graph.read_text()
    with pytest.raises(ValueError, match="nothing was written"):
        b.write()
    assert graph.read_text() == before


def test_a_record_written_twice_gains_new_properties_and_a_conflict_is_a_problem(folder):
    b = Builder(folder, REPO)
    s = _sentence(b, "250 °C")
    b.N("test/t1", "CatalyticTest", s, conditions={"temperature": b.V(250, "°C", s)})
    b.SET("test/t1", "name", "test at 250 °C")
    b.N("test/t1", "CatalyticTest", s, name="another name")
    t = b.nodes[b.rid("test/t1")]
    assert t["props"]["name"] == "test at 250 °C"
    assert [e["id"] for e in t["props"]["evidence"]] == ["e1", "e2", "e3"]
    assert t["props"]["conditions"]["temperature"]["evidence_ids"] == ["e2"]
    assert b.problems == [f"{b.rid('test/t1')}: name written twice with two values"]
