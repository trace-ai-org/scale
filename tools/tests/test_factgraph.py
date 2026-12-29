"""A graph from a fact record in a few calls (tools/factgraph.py), with scripted answers in place of a model."""

import json
import re

import pytest

from conftest import REPO
from scale import factgraph
from scale.factrecord import as_folder


def fact(kind, subject, statement, value=None, unit=None, context="", page="1", **more):
    return {"type": kind, "cited": False, "subject": subject, "statement": statement, "value": value, "unit": unit,
            "context": context, "sentences": [f"{page}.1"], "page": page, **more}


REC = {"title": "A test", "names": ["Cu-1 | oxide-derived copper | 1.1"], "facts": [
    fact("material", "Cu-1", "copper loading", "1.5", "mg cm-2"),
    fact("result", "Cu-1", "CO faradaic efficiency", "43", "%", "at -0.9 V vs RHE"),
    fact("result", "Cu-1", "CO faradaic efficiency", "up to 61 %", None, "at -1.1 V vs RHE"),
    fact("condition", "Cu-1", "temperature", "298", "K"),
    fact("claim", "Cu-1", "Grain boundaries set the activity", None, None, "suggested; from the rates"),
    fact("result", "Cu-1", "CO faradaic efficiency", None, "%", "", x="potential", x_unit="V vs RHE",
         points=[[-0.8, 40.0], [-0.9, 43.5]], figure="fig2a:s1", read="by eye")]}
RECORDS = """```
species/co ChemicalSpecies @1.2 | name="CO"; formula="CO"; species_kind=molecule
catalyst/cu-1 Catalyst @1.2 | name="Cu-1"
sample/cu-1 CatalystSample @1.2 | name="Cu-1"; sample_kind=electrode
test/t1 CatalyticTest @9.99 | name="CO2 electrolysis on Cu-1"; test_kind=activity
< USES_CATALYST sample/cu-1 @1.2
> USES_CATALYST sample/nobody-wrote-this @1.2
CLAIM CLAIMFACT mechanism test/t1 sample/cu-1
```"""


@pytest.fixture()
def short(tmp_path):
    out = as_folder(REC, tmp_path / "w", REPO)
    s = factgraph.Short(out, REC, None, REPO)
    return s


def test_the_assignment_gets_its_numbers_units_and_evidence_from_the_facts(short):
    claim = next(sid for sid, f in short.ids.items() if f["type"] == "claim")
    asked = []

    def model(messages):
        asked.append(messages[-1]["content"])
        if len(asked) == 1:
            return RECORDS.replace("CLAIMFACT", claim)
        if "# The facts" in messages[-1]["content"]:
            return "```\n2,3 test/t1 result_values faradaic_efficiency species/co\n4 test/t1 temperature -\n```"
        return "fig2a:s1 test/t1 result_values faradaic_efficiency species/co"
    short.model = short.fixer = short.placer = model
    out = short.run()
    assert out["written"] and len(asked) == 4 and "# The items" in asked[3] and out["check_errors"] == []
    b = json.loads(next(short.folder.glob("*.graph.json")).read_text())
    test = next(n for n in b["nodes"] if n["label"] == "CatalyticTest")
    vals = test["props"]["result_values"]
    assert sorted(v.get("value", v.get("upper")) for v in vals) == [40.0, 43, 43.5, 61]
    assert all(v["target"].endswith("species/co") for v in vals)
    assert test["props"]["temperature"]["value"] == 298
    assert next(n for n in b["nodes"] if n["label"] == "Claim")["props"]["claim_kind"] == "mechanism"
    var = next(n for n in b["nodes"] if n["label"] == "Variable")
    assert var["props"]["quantity_kind"] == "faradaic_efficiency"
    kinds = {(e["type"], e["source"].rsplit("/", 2)[-2], e["target"].rsplit("/", 2)[-2]) for e in b["links"]}
    assert ("USES_CATALYST", "test", "sample") in kinds and ("SUPPORTS", "test", "claim") in kinds
    assert ("ABOUT", "claim", "sample") in kinds                 # a sample does not support a claim: the claim is about it
    assert out["not_assigned"] and len(out["not_assigned"]) == 1  # the loading, which no line took, is listed


def test_a_unit_a_quantity_cannot_have_leaves_that_quantity_kind_off(short):
    model = iter([RECORDS.split("CLAIM")[0] + "```"])
    short.model = short.fixer = lambda m: next(model)
    short.placer = lambda m: "2 test/t1 result_values hydrodynamic_size\n" if "# The facts" in m[-1]["content"] else "no series"
    out = short.run()
    b = json.loads(next(short.folder.glob("*.graph.json")).read_text())
    var = next(n for n in b["nodes"] if n["label"] == "Variable")
    assert out["check_errors"] == [] and var["props"]["quantity_kind"] != "hydrodynamic_size"


@pytest.mark.parametrize("text, want", [("197 559", "197559"), ("up to 0.49", "<=0.49"), ("1,200", "1200"), ("5–7", "5..7"),
                                        ("3.2 ± 0.1", "3.2 ± 0.1"), ("1.2 × 10^-3", "1.2e-3"), ("~258", "~258")])
def test_a_printed_number_as_the_lines_write_it(text, want):
    assert factgraph._num(text) == (want, True)


def test_a_record_named_without_its_kind_and_a_link_naming_its_record_are_put_right(short):
    got = short.tidy('Cu 1 CatalystSample @1.2 | name="Cu-1"\n- test/t1 CatalyticTest @1.3 | name="t"\n'
                     "test/t1 > USES_CATALYST Cu 1 @1.3\n> EXAMINES Cu 1").splitlines()
    rid = got[0].split()[0]
    assert "/" in rid and got[1].startswith("test/t1 CatalyticTest")
    assert got[2] == f"L USES_CATALYST test/t1 {rid} @1.3" and got[3] == f"> EXAMINES {rid}"


def test_the_numbers_no_line_placed_are_listed_once_without_labels(short):
    ids = [sid for sid, f in short.ids.items() if f["type"] != "claim"]
    short.numeric, short.unprinted, short.taken, short.placed = ids, [], set(), ["43"]
    got = [n for ns in short.unplaced(ids).values() for n in ns]
    assert not any("43" in n for n in got)
    assert any("298" in n for n in got) and any("61" in n for n in got)


@pytest.mark.parametrize("value, name, want", [
    ("Methane (37.5 %) and CO (48.3 %)", "CO", "48.3 %"), ("Methane (37.5 %) and CO (48.3 %)", "methane", "37.5 %"),
    ("48.3 % CO, 13 % HCOOH", "CO", "48.3 %"), ("Methane (37.5 %)", "ethylene", None)])
def test_a_cell_with_several_products_gives_each_its_own_number(value, name, want):
    assert factgraph.beside(value, [name]) == want


def test_a_label_the_unit_contradicts_is_replaced_and_a_quantity_is_named_by_its_key(short):
    model = iter([RECORDS.split("CLAIM")[0] + "```"])
    short.model = short.fixer = lambda m: next(model, "none")
    short.placer = lambda m: ("2 test/t1 result_values faradaic_efficiency\n4 test/t1 conditions flow_rate\n"
                              if "# The facts" in m[-1]["content"] else "no series")
    short.run()
    b = json.loads(next(short.folder.glob("*.graph.json")).read_text())
    test = next(n for n in b["nodes"] if n["label"] == "CatalyticTest")
    assert "flow_rate" not in test["props"]["conditions"] and "temperature" in test["props"]["conditions"]
    assert next(n for n in b["nodes"] if n["label"] == "Variable")["props"]["name"] == "faradaic efficiency"


def test_a_value_says_its_sample_a_range_stays_whole_and_a_cited_value_stays_off_this_works_records(tmp_path):
    rec = dict(REC, facts=REC["facts"][:4] + [
        fact("result", "Cu-1", "share of cost", "3–25", "%", "electricity"),
        dict(fact("result", "Au foil of ref 9", "CO faradaic efficiency", "88", "%"), cited=True)])
    s = factgraph.Short(as_folder(rec, tmp_path / "w", REPO), rec, None, REPO)
    s.model = s.fixer = lambda m: RECORDS.split("CLAIM")[0].replace("@9.99", "@1.2") + "```"
    s.placer = lambda m: ("2 test/t1 result_values faradaic_efficiency\n5 test/t1 result_values cost_share = 3 %\n"
                          "6 test/t1 result_values faradaic_efficiency\n" if "# The facts" in m[-1]["content"] else "no series")
    s.run()
    b = json.loads(next(s.folder.glob("*.graph.json")).read_text())
    vals = next(n for n in b["nodes"] if n["label"] == "CatalyticTest")["props"]["result_values"]
    assert not any(v.get("value") == 88 for v in vals)
    assert any("Cu-1" in v.get("note", "") for v in vals)
    assert any(v.get("lower") == 3 and v.get("upper") == 25 for v in vals)


@pytest.mark.parametrize("value, n", [("15.3 ± 0.8", 1), ("3–25", 1), ("0.5..18", 1), ("1, 1.5, 2 wt.%", 3), ("CH4 (47%), C2H4 (13%)", 2)])
def test_a_range_or_a_tolerance_is_one_number(value, n):
    assert len(factgraph.several(value)) == n


def test_a_range_written_with_dots_is_one_number():
    from scale.factgraph import several
    assert several("85..105") == [(0, 7)] and len(several("CO 47, H2 13")) == 2


def test_the_review_moves_renames_and_drops_values(short):
    seen = []

    def model(m):
        if "# The items" not in m[-1]["content"]:
            return RECORDS.split("CLAIM")[0] + "```"
        seen.append(m[-1]["content"])
        n = {k: next(i for i, x in enumerate(re.findall(r"(?m)^\d+\. FACT: .*\n.*", seen[0]), 1) if k in x.split("PUT ON")[1]) for k in ("faradaic", "temperature")}
        return f"{n['faradaic']} -> new Cu-9\n{n['temperature']} -> none"
    short.model = short.fixer = model
    short.placer = lambda m: ("2 test/t1 result_values faradaic_efficiency\n4 test/t1 conditions temperature\n"
                              if "# The facts" in m[-1]["content"] else "no series")
    short.run()
    tests = [n for n in json.loads(next(short.folder.glob("*.graph.json")).read_text())["nodes"] if n["label"] == "CatalyticTest"]
    assert seen and any("Cu-9" in n["props"]["name"] and n["props"].get("result_values") for n in tests)
    assert not any("temperature" in (n["props"].get("conditions") or {}) for n in tests)


def test_a_tables_cells_are_addressed_as_the_rebuilt_table_numbers_them():
    cells = [{"table": f"tab2:{i}:{j}"} for i in (2, 3, 7) for j in (2, 3, 5)] + [{"statement": "no cell"}]
    got = [f.get("table") for f in factgraph.as_rebuilt(cells)]
    assert got[:3] == ["tab2:1:1", "tab2:1:2", "tab2:1:3"] and got[8] == "tab2:3:3" and got[9] is None
    assert cells[0]["table"] == "tab2:2:2"                                          # the record itself is not changed


@pytest.mark.parametrize("value, number, units, said, want", [
    ("15% FeCo, 41 (600 °C)", "41", "wt%, nm", "wt%", "nm"), ("15% FeCo, 41 (600 °C)", "15", "wt%, nm", None, "wt%"),
    ("Fe3O4, 35 (515 °C)", "35", "wt%, nm", "wt%", ""), ("15% FeCo, 41 (600 °C)", "600", "wt%, nm", "°C", "°C"),
    ("15% FeCo, 41 (600 °C)", "600", "wt%, nm", "nm", ""), ("43", "43", "%", "%", "%"), ("5 and 7", "7", "h", "h", "h")])
def test_a_number_takes_its_own_unit_of_a_cell_that_holds_two(value, number, units, said, want):
    assert factgraph.unit_of(value, number, units, said) == want


def test_a_table_without_its_first_column_puts_each_cell_under_its_own_quantity(tmp_path):
    cell = lambda i, j, what, value, unit: fact("result", f"Cu-{i}", what, value, unit, table=f"tab2:{i}:{j}")  # noqa: E731
    rec = dict(REC, facts=[
        REC["facts"][0], cell(2, 2, "Products", "CO (60%), H2 (31%)", None), cell(2, 3, "Current density", "12", "mA cm-2"),
        cell(2, 4, "Overpotential", "0.51", "V"), cell(4, 3, "Current density", "17", "mA cm-2"), cell(4, 4, "Overpotential", "0.62", "V"),
        fact("result", "Cu-1", "CO faradaic efficiency", "43", "%")])
    s = factgraph.Short(as_folder(rec, tmp_path / "w", REPO), rec, None, REPO)
    assert [f["value"] for f in s.ids.values()][-1] == "43"                         # matched by text, cell addresses and all
    lines = s.values(RECORDS.split("CLAIM")[0].strip("`\n"), ["tab2:1..2:2 test/t1 result_values current_density\ntab2:1..2:3 test/t1 result_values overpotential"])
    tables = [x for x in lines.splitlines() if x.startswith("TABLE")]
    assert tables and all(("2=var/current-density" in x) != ("3=var/overpotential" in x) for x in tables), lines
