"""Curation as lines (tools/lines.py) compiled into the build API, over a folder started from a small PDF made here:
prose with a date, a reference and a stated range among its numbers, and a ruled table whose header prints a power
of ten."""

import json

import pytest

from conftest import REPO
from scale import curate
from scale.build import Builder
from scale.lines import compile_lines, run
from test_document_map import grid

pymupdf = pytest.importorskip("pymupdf")

PROSE = ["The Cu/ZnO catalyst was tested at 250 °C and 50 bar in a fixed-bed reactor.",
         "The work was presented at the meeting of September 10 to 14 and appears in vol. 20 of the series.",
         "Catalysts from 0 to 100 mol % ZnO were prepared by coprecipitation."]


@pytest.fixture()
def folder(tmp_path):
    doc = pymupdf.open()
    p = doc.new_page()
    for k, text in enumerate(PROSE):
        p.insert_text((72, 72 + 14 * k), text, fontsize=9)
    p.insert_text((72, 130), "Table 1. Rates over the catalysts.", fontsize=8)
    grid(p, 140, [["Sample", "Conversion (%)", "k (x10-3 s-1)"], ["Cu", "12.5", "4.1"], ["CuZn", "8.1", "2.5"]])
    doc.save(tmp_path / "p.pdf")
    curate.start(tmp_path / "w", pdf=tmp_path / "p.pdf", repo=REPO)
    return tmp_path / "w"


def _sid(folder, text):
    ix = Builder(folder, REPO).tools.index()
    return next(sid for p in ix.order for sid in ix.ids(p) if text in ix.get(sid))


def test_lines_write_records_values_links_and_table_cells_that_pass_the_check(folder):
    s = _sid(folder, "250 °C")
    lines = f"""
# the catalysts and their tests
DEFAULT CatalyticTest | test_kind=activity
catalyst/{{cu,cuzn}} Catalyst @{s} | name="{{1}}"
test/run-{{cu,cuzn}} CatalyticTest @{s} | name="run over {{1}}"
.conditions.temperature = 250 °C @{s}
.conditions.pressure = 50 bar @{s}
> EXAMINES catalyst/{{cu,cuzn}} @{s}
USE test/run-cuzn
.conditions.rate_constant = tab1:2:2 s-1
"""
    res = run(folder, lines, REPO)
    assert res["problems"] == [] and res["written"], res
    assert (res["records"], res["links"]) == (4, 2)
    doc = json.loads(next(folder.glob("*.graph.json")).read_text())
    by = {n["id"].rsplit("/", 2)[-2] + "/" + n["id"].rsplit("/", 1)[-1]: n for n in doc["nodes"]}
    cu, cuzn = by["test/run-cu"], by["test/run-cuzn"]
    assert cu["props"]["test_kind"] == "activity" and cu["props"]["name"] == "run over cu"
    temp = cu["props"]["conditions"]["temperature"]
    quote = {e["id"]: e for e in cu["props"]["evidence"]}[temp["evidence_ids"][0]]["quote"]
    assert (temp["value"], temp["unit"]) == (250, "°C") and "250" in quote
    k = cuzn["props"]["conditions"]["rate_constant"]
    assert (k["value"], k["unit"], k["as_reported"]) == (2.5e-3, "s-1", "2.5")
    links = {(lk["source"].rsplit("/", 1)[-1], lk["target"].rsplit("/", 1)[-1]) for lk in doc["links"]
             if lk["type"] == "EXAMINES"}
    assert links == {("run-cu", "cu"), ("run-cuzn", "cuzn")}         # paired, not every pair
    assert curate.check(folder, REPO, derive_links=True)["errors"] == []


def test_a_number_printed_only_in_a_date_or_a_reference_or_not_at_all_is_not_a_value(folder):
    s, meeting, ranged = _sid(folder, "250 °C"), _sid(folder, "September"), _sid(folder, "0 to 100")
    lines = f"""
test/t1 CatalyticTest @{s} | name="t1"; test_kind=activity
.conditions.temperature = 250 °C @{s}
.conditions.duration = 14 h @{meeting}
.conditions.pressure = 20 bar @{meeting}
.conditions.flow = 25 mL/min @{ranged}
.conditions.space_velocity = 15000 1/h @{s} | as="15,000"
.conditions.feed_fraction = 0..100 mol% @{ranged}
"""
    b = Builder(folder, REPO)
    problems = compile_lines(b, lines)
    assert [p.split(":")[0] for p in problems] == ["line 4", "line 5", "line 6", "line 7"], problems
    assert "only as part of a date or a reference" in problems[0] and "only as part" in problems[1]
    assert "25 is not printed in sentence" in problems[2]
    assert "15,000 is not printed" in problems[3]                    # as= must be the text printed there
    assert not any(p.startswith("line 8") for p in problems)          # the stated range itself is printed


def test_every_line_that_cannot_be_compiled_is_a_problem_naming_its_line_and_nothing_is_written(folder):
    s = _sid(folder, "250 °C")
    before = next(folder.glob("*.graph.json")).read_text()
    lines = f"""
.conditions.temperature = 250 °C @{s}
catalyst/x Catalist @{s}
catalyst/x
catalyst/y Catalyst @fig3 | name="y"
.colour = "red"
test/t1 CatalyticTest @{s} | name="t1"; test_kind=activity
.conditions.pressure = 50 @{s}
> EXAMINES catalyst/nowhere @{s}
USE test/none
DEFAULT CatalyticTest
"""
    res = run(folder, lines, REPO)
    assert not res["written"]
    lines_named = sorted({int(p.split(":")[0].split()[1]) for p in res["problems"]})
    assert lines_named == [2, 3, 4, 5, 6, 8, 9, 10, 11], res["problems"]
    assert next(folder.glob("*.graph.json")).read_text() == before
