"""A graph from a fact record in a few calls (tools/factgraph.py), with scripted answers in place of a model."""

import json
import re

import pytest

from conftest import REPO
from scale import curate_lines, factgraph, factplace, factrecord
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


def test_every_value_says_what_its_fact_says(short):
    short.numeric = list(short.ids)
    at = {short.ids[s]["statement"]: k for k, s in enumerate(short.numeric, 1)}
    f = short.ids[short.numeric[at["copper loading"] - 1]]
    got = short.values(RECORDS.split("CLAIM")[0].strip("`\n"), [f"{at['copper loading']} test/t1 conditions setting = 1.5 mg cm-2",
                                                               f"{at['temperature']} test/t1 temperature -"])
    lines = [x for x in got.splitlines() if x.startswith(".")]
    assert len(lines) == 2 and all('note="' in x for x in lines) and f["statement"] in lines[0] and "temperature" in lines[1]


def test_the_points_of_a_figure_need_no_pdf_reader(tmp_path, monkeypatch):
    from scale import docmap, sourcetext

    def gone():
        raise AssertionError("the PDF reader was asked for")
    monkeypatch.setattr(docmap, "available", lambda: False)
    monkeypatch.setattr(docmap, "_fitz", gone)
    monkeypatch.setattr(sourcetext, "_fitz", gone)
    s = factgraph.Short(as_folder(REC, tmp_path / "w", REPO), REC, None, REPO)
    s.model = s.fixer = lambda m: RECORDS.split("CLAIM")[0] + "```"
    s.placer = lambda m: "2,3 test/t1 result_values faradaic_efficiency" if "# The facts" in m[-1]["content"] else "fig2a:s1 test/t1 result_values faradaic_efficiency"
    s.run()
    b = json.loads(next(s.folder.glob("*.graph.json")).read_text())
    test = next(n for n in b["nodes"] if n["label"] == "CatalyticTest")
    assert {40.0, 43.5} <= {v.get("value") for v in test["props"].get("result_values", [])}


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


@pytest.mark.parametrize("subject, moved", [("the electrode", True), ("Cu-1", False)])      # not away from the sample the fact names
def test_the_review_moves_renames_and_drops_values(short, subject, moved):
    seen = []
    for f in short.ids.values():
        f["subject"] = subject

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
    assert seen and any("Cu-9" in n["props"]["name"] and bool(n["props"].get("result_values")) for n in tests) is moved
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


BASE = "\n".join(x for x in RECORDS.split("CLAIM")[0].strip("`\n").splitlines() if "nobody" not in x).replace("@9.99", "@1.2")


def placed(tmp_path, facts, answer, records=BASE):
    """(the values of each record as (value, unit) by its id, the run) after one scripted assignment."""
    rec = dict(REC, facts=[REC["facts"][0], *facts])
    s = factgraph.Short(as_folder(rec, tmp_path / "w", REPO), rec, None, REPO)
    s.numeric, s.dropped, s.told = [i for i, f in s.ids.items() if re.search(r"\d", f"{f['value'] or ''} {f['context']}")], [], {}
    b = factgraph.Builder(s.folder, REPO)
    text = s.drop(records + "\n" + s.values(records, [answer]))
    assert not factgraph.compile_lines(b, text, s.figures)
    out = {}
    for rid, n in b.nodes.items():
        for prop, v in n["props"].items():
            for x in v if isinstance(v, list) else v.values() if isinstance(v, dict) and "value" not in v else [v]:
                if isinstance(x, dict) and ("value" in x or "lower" in x):
                    out.setdefault(rid.rsplit("/", 1)[-1], []).append((x.get("value", (x.get("lower"), x.get("upper"))), x["unit"], prop))
    return out, s


FE = "result_values faradaic_efficiency species/co"


@pytest.mark.parametrize("value, unit, context, line, want", [
    ("52.7", "%", "", f"2 test/t1 {FE} = 52.7", (52.7, "%")), ("52.7", "%", "", f"2 test/t1 {FE} = 52.7 mA", (52.7, "%")),
    ("CO 47, H2 13", "%", "", f"2 test/t1 {FE}", (47, "%")), ("3–25", "%", "", f"2 test/t1 {FE} = 25 %", ((3, 25), "%")),
    ("43", "%", "in 0.1 M KHCO3", "2 test/t1 conditions electrolyte_concentration = 0.1", (0.1, "M")),
    ("1.2 × 10^-3", "cm2 s-1", "", "2 test/t1 result_values diffusion_coefficient = 1.2 × 10^-3 cm2 s-1", (0.0012, "cm2 s-1"))])
def test_a_named_number_keeps_the_unit_its_fact_gives_it(tmp_path, value, unit, context, line, want):
    got, s = placed(tmp_path, [fact("result", "Cu-1", "CO faradaic efficiency", value, unit, context)], line)
    assert [(tuple(v) if isinstance(v, (tuple, list)) else v, u) for v, u, _ in got["t1"]] == [want] and not s.unprinted


def test_a_unit_printed_nowhere_in_the_fact_is_refused_and_listed(tmp_path):
    got, s = placed(tmp_path, [fact("result", "Cu-1", "rate", "52.7", None)], "2 test/t1 result_values rate = 52.7 mA")
    assert "t1" not in got and len(s.unprinted) == 1


def test_a_table_keeps_each_cells_unit_and_no_other_works_row(tmp_path):
    cell = lambda i, who, v, u, **k: {**fact("result", who, "Current density", v, u, table=f"tab1:{i}:1"), **k}  # noqa: E731
    cells = [cell(1, "Cu-1", "5", "mA cm-2"), cell(2, "Cu-1", "0.7", "A cm-2"), cell(3, "Au foil", "88", "mA cm-2", cited=True),
             cell(4, "Cu-1", "9", "mA cm-2")]
    got, s = placed(tmp_path, cells, "tab1:1..3:1 test/t1 result_values current_density")
    assert sorted(x[:2] for v in got.values() for x in v if x[2] == "result_values") == [(0.7, "A cm-2"), (5, "mA cm-2")]
    assert s.cells == {"tab1:1:1", "tab1:2:1"}                                         # the others are listed as not assigned


def test_a_spaced_list_of_facts_and_a_list_of_rows_stay_on_their_own_line(tmp_path):
    facts = [fact("result", "Cu-1", "CO faradaic efficiency", v, "%", context=c) for v, c in (("43", "a"), ("61", "b"))]
    second = BASE + '\ntest/t2 CatalyticTest @1.2 | name="Stability of Cu-1"; test_kind=stability'
    got, _ = placed(tmp_path / "a", facts, f"1 catalyst/cu-1 properties loading\n2, 3 test/t2 {FE}", second)
    assert sorted(x[0] for x in got["t2"]) == [43, 61]
    cells = [fact("result", "Cu-1", "Current density", str(10 + i), "mA cm-2", table=f"tab1:{i}:1") for i in (1, 2, 3)]
    got, s = placed(tmp_path / "b", cells, "tab1:1,3:1 test/t1 result_values current_density")
    assert sorted(x[0] for x in got["t1"]) == [11, 13] and s.cells == {"tab1:1:1", "tab1:3:1"}


def test_what_one_fact_of_a_line_changes_is_not_the_next_ones(tmp_path):
    facts = [fact("result", "Cu-1", "scale bar", "5", "nm"), fact("result", "Cu-1", "particle size", "12", "nm")]
    got, _ = placed(tmp_path / "a", facts, "2,3 test/t1 result_values particle_size")
    assert (12, "nm", "result_values") in got["t1"] and (5, "nm", "conditions") in got["t1"]
    facts = [fact("result", "Cu-1", "products", "CO 47 %, H2 13 %", None), fact("result", "Cu-1", "CO faradaic efficiency", "61", "%")]
    got, s = placed(tmp_path / "b", facts, f"2,3 test/t1 {FE}")
    assert sorted(x[0] for x in got["t1"]) == [47, 61]
    assert ["13"] in s.unplaced(s.numeric).values()                                    # the other number of a placed fact


@pytest.mark.parametrize("value, want", [("5 to 7", ("5 to 7", None)), ("3e-5", ("3e-5", None)), ("1.2 x 10^-3", ("1.2 x 10^-3", None)),
                                         ("up to 13 %", ("up to 13", "%"))])
def test_a_number_is_not_cut_into_a_number_and_a_unit(value, want):
    f = factgraph._unit_apart(fact("result", "Cu", "x", value))
    assert (f["value"], f["unit"]) == want


def test_at_least_and_a_raised_power_of_ten():
    assert factgraph._num("at least 90") == (">=90", True) and factgraph._num("1.2 × 10⁻³") == ("1.2e-3", True)


def test_a_failed_call_and_an_untaken_column_are_said(tmp_path):
    rec = dict(REC, facts=[*REC["facts"][:4], fact("result", "Cu-1", "Overpotential", "0.51", "V", table="tab1:1:1")])
    s = factgraph.Short(as_folder(rec, tmp_path / "w", REPO), rec, None, REPO)

    def model(m):
        if "# The items" in m[-1]["content"]:
            raise RuntimeError("busy")
        return f"2 test/t1 {FE}" if "# Now the lines" in m[-1]["content"] else f"```\n{BASE}\n```"
    s.model = s.fixer = s.placer = model
    s.reviewer = model
    out = s.run()
    assert out["written"] and any(k.startswith("review") for k in out["failed"]) and out["reviewed"] == 0
    assert "tab1:1:1" in out["not_assigned"]


def test_a_changed_condition_leaves_the_sample_and_the_molecule_alone():
    assert factplace._at("CO oxidation on Cu-300 at 300 K", ("300", "350")) == "CO oxidation on Cu-300 at 350 K"
    assert factplace._at("CO2 electrolysis at 2 V", ("2", "3")) == "CO2 electrolysis at 3 V"


def test_a_label_written_before_the_id_or_as_its_kind_is_still_a_record(short):
    text = short.tidy("""Preparation prep/cu-sputter @1.2 | name="Sputtering of Cu"
ChemicalSpecies/ethylene Ethylene (C2H4) @1.2 | name="ethylene"; species_kind=molecule
Material/foil Material @1.2 | name="Cu foil"
sample/cu-1 CatalystSample @1.2 | name="Cu-1"
> USES ChemicalSpecies/ethylene @1.2
> USES_CATALYST prep/cu-sputter @1.2""")
    assert [x.split(" @")[0] for x in text.splitlines()][:4] == ["prep/cu-sputter Preparation", "species/ethylene ChemicalSpecies",
                                                                 "material/foil Material", "sample/cu-1 CatalystSample"]


def test_a_record_is_not_linked_to_itself():
    text = "material/a Material @1.2\n> HAS_PART material/a @1.2\n> HAS_PART material/b @1.2\nL HAS_PART material/b material/b @1.2"
    assert factgraph.Short.apart(text).splitlines() == ["material/a Material @1.2", "> HAS_PART material/b @1.2"]


def test_a_record_without_a_label_the_schema_has_gets_the_one_its_id_says(short):
    text = short.tidy("""char/xrd @1.2 | name="XRD of Cu-1"; technique=XRD
cell/flow Electrochemical cell @1.2 | name="flow cell"
test/t9 CatalystTest placeholder @1.2 | name="a test"
analysis/tafel Cu-1 Analysis @1.2 | name="Tafel analysis"
odd/x @1.2 | name="nobody knows"
test/t1 CatalyticTest @1.2 | name="t"
test/t1 > USES_CATALYST sample/cu-1 @1.2""")
    assert [x.split(" @")[0] for x in text.splitlines()] == [
        "char/xrd Characterization", "cell/flow ElectrochemicalCell", "test/t9 CatalyticTest", "analysis/tafel Analysis", "odd/x",
        "test/t1 CatalyticTest", "L USES_CATALYST test/t1 sample/cu-1"]


def test_a_value_of_a_group_goes_to_the_sample_its_line_names(tmp_path):
    records = BASE + '\ncatalyst/au Catalyst @1.2 | name="Au foil"\ntest/t1 > USES_CATALYST catalyst/cu-1 @1.2'
    got, s = placed(tmp_path, [fact("result", "controls", "maximum CO faradaic efficiency", "85", "%")],
                    "2 test/t1 result_values faradaic_efficiency catalyst/au", records)
    assert "t1" not in got and [v[0][:2] for v in got.values()] == [(85, "%")]


def test_an_unnamed_record_is_named_by_its_technique_and_sample():
    got = factgraph.Short.name_runs("""catalyst/cu Catalyst @1.2 | name="Cu foil"
char/ca-cu Characterization @1.2 | technique="contact angle"
char/tpr-bimetallic Characterization @1.2 | technique=H2-TPR
char/xrd Characterization @1.2 | name="XRD"; technique=XRD""").splitlines()
    assert [x.partition('name=')[2].split('"')[1] for x in got] == ["Cu foil", "contact angle, Cu foil", "H2-TPR", "XRD"]


@pytest.mark.parametrize("value, unit, context, line, want", [
    ("43.5", "%", "at 3 bar", "conditions pressure = 3 bar", (3, "bar")),              # the 3 of 43.5 is not this 3
    ("5", "%", "for 5 h", "conditions time = 5 h", (5, "h")),
    ("43", "%", "after 5 h at 5 bar", "conditions pressure = 5 bar", (5, "bar")),
    ("43", "%", "pH 7 at 300 K", "conditions ph = 7", (7, "1")),
    ("43", "%", "after 5 h at 5 bar", "conditions pressure = 5", None),
    ("43", "%", "pH 7 in 0.1 M KHCO3", "conditions ph = 7", (7, "1")),
    ("43", "%", "at -0.9 V vs RHE", "conditions potential = -0.9 V", (-0.9, "V vs RHE")),
    ("43", "%", "at -1.1 V vs SCE (-0.9 V vs RHE)", "conditions potential = -1.1 V vs RHE", (-1.1, "V vs SCE")),
    ("43", "%", "0.5 in KOH", "conditions concentration = 0.5 M", None),
    ("43", "%", "T = 300; other at 25 °C", "conditions temperature = 300 °C", None),
    ("43", "%", "at 200, 250 and 300 °C", "conditions temperature = 200 °C", (200, "°C"))])
def test_a_conditions_unit_is_the_one_printed_after_that_very_number(tmp_path, value, unit, context, line, want):
    got, s = placed(tmp_path, [fact("result", "Cu-1", "CO faradaic efficiency", value, unit, context)], f"2 test/t1 {line}")
    values = [(v, u or "1") for v, u, _ in got.get("t1", [])]
    assert values == ([want] if want else []) and bool(s.unprinted) == (want is None)


def test_a_condition_placed_first_does_not_take_the_place_of_the_value(tmp_path):
    said = "2 test/t1 conditions temperature = 300 K"
    one = [fact("result", "Cu-1", "CO faradaic efficiency", "43", "%", "at 300 K")]
    got, _ = placed(tmp_path / "a", one, f"{said}\n2 test/t1 {FE}")
    assert sorted(v for v, _, _ in got["t1"]) == [43, 300]
    _, s = placed(tmp_path / "b", one, said)
    assert "300" not in str(s.main) and not s.main and s.taken                          # listed: its own value has no place


@pytest.mark.parametrize("value, want", [("13 %", ("13", "%")), ("5 and 7 nm", None), ("5 nm to 7 nm", None), ("111 facet", None), ("2p3/2", None),
                                         ("2.5 mL min-1", ("2.5", "mL min-1"))])
def test_a_value_is_parted_from_its_unit_only_when_the_rest_is_one(value, want):
    got = factgraph._unit_apart(fact("result", "x", "y", value, None))
    assert (got["value"], got["unit"]) == (want or (value, None))


def test_two_names_never_share_one_id(short):
    ids = [x.split()[0] for x in short.tidy("""Material/α-Al2O3 @1.2 | name="a"
Material/β-Al2O3 @1.2 | name="b"
ChemicalSpecies/CO @1.2 | name="CO"
ChemicalSpecies/Co @1.2 | name="Co"
ChemicalSpecies/H+ @1.2 | name="H+"
ChemicalSpecies/H @1.2 | name="H"
Material/{Au,Ag} Material @1.2 | name="{Au,Ag}\"""").splitlines()]
    assert len(set(ids)) == 7 and ids[-1] == "material/{au,ag}" and ids[2] == "species/co"


def test_the_review_reads_table_rows_and_series_too(tmp_path):
    cell = lambda i, who: fact("result", who, "Current density", str(i), "mA cm-2", table=f"tab1:{i}:1")  # noqa: E731
    cells, line = [cell(1, "work of A"), cell(2, "work of B")], "tab1:1..2:1 test/t1 result_values current_density"
    got, s = placed(tmp_path / "a", cells, line)
    assert len(got["t1"]) == 2 and len(s.put) == 2 and all("PUT ON: test/t1" in x for x in s.put.values())
    s.told = {k: "none" for k, x in s.put.items() if "work of B" in x}
    text = s.values(BASE, [line])
    assert "TABLE tab1:1 -> test/t1.result_values" in text and s.cells == {"tab1:1:1"}      # the other is listed as not assigned


def test_a_link_to_several_samples_at_once_keeps_them_all(short):
    text = ('catalyst/{a,b} Catalyst @1.2 | name="{1}"\nsample/{a,b} CatalystSample @1.2 | name="{1}"; sample_kind=batch\n'
            '> HAS_FORMULATION catalyst/{a,b} @1.2\nchar/x-{a,b} Characterization @1.2 | name="XRD of {1}"; technique=XRD\n'
            '> CHARACTERIZES sample/{a,b} @1.2\nchar/y Characterization @1.2 | name="BET"; technique=BET\n> CHARACTERIZES sample/a, sample/b @1.2')
    got = short.mend(short.tidy(text)).splitlines()
    links = {" ".join(x.split()[1:4]) for x in got if x.startswith("L ")}
    assert {"CHARACTERIZES char/x-a sample/a", "CHARACTERIZES char/x-b sample/b", "HAS_FORMULATION sample/a catalyst/a",
            "CHARACTERIZES char/y sample/a", "CHARACTERIZES char/y sample/b"} <= links
    assert "CHARACTERIZES char/x-a sample/b" not in links


def test_a_run_without_its_sample_is_linked_by_its_name_or_asked_about(short):
    asked = []

    def model(messages):
        asked.append(messages[-1]["content"])
        return "```\nL USES_CATALYST test/two sample/cu-1 @1.2\nL USES_CATALYST test/two sample/nobody @1.2\n```"
    short.model = model
    text = ('sample/cu-1 CatalystSample @1.2 | name="Cu-1"; sample_kind=electrode\n'
            'test/one CatalyticTest @1.2 | name="CO2 electrolysis on Cu-1"; test_kind=activity\n'
            'test/two CatalyticTest @1.2 | name="long run"; test_kind=stability')
    got = short.linked(text)
    assert "L USES_CATALYST test/one sample/cu-1 @1.2" in got and "L USES_CATALYST test/two sample/cu-1 @1.2" in got
    assert len(asked) == 1 and "nobody" not in got
    assert "test/two" in asked[0].split("# All records")[0] and "test/one" not in asked[0].split("# All records")[0].split("# The records without")[1]


def test_the_runs_of_a_long_source_are_asked_about_in_parts_with_the_facts_they_cite(short, monkeypatch):
    monkeypatch.setattr(factgraph, "LONG", 10)
    monkeypatch.setattr(factgraph, "ASKED", 1)
    asked = {}

    def ask(label, task, context=None, **k):
        asked[label] = (task, context)
        if label == "links2":
            raise factgraph.CallFailed("links2: no answer")
        return "L USES_CATALYST test/two sample/cu-1 @1.2"
    monkeypatch.setattr(short, "ask", ask)
    got = short.linked('sample/cu-1 CatalystSample @1.2 | name="Cu-1"; sample_kind=electrode\n'
                       'test/two CatalyticTest @1.2 | name="long run"; test_kind=stability\n'
                       'test/three CatalyticTest @1.1 | name="short run"; test_kind=activity')
    assert "L USES_CATALYST test/two sample/cu-1 @1.2" in got and set(asked) == {"links1", "links2"}
    assert set(short.failures) == {"links2"}
    task, context = asked["links1"]
    assert "test/three" not in task.split("# All records")[0] and re.search(r"(?m)^1\.2 ", context) and len(context) < len(short.context)


@pytest.mark.parametrize("names, text, said", [
    (["CO2"], "Raman peak (νsCO2-)", False), (["CO2"], "1540 cm-1 band", False), (["ethylene (C2H4)"], "C2H4 FE", True),
    (["CO"], "*CO coverage", False), (["*CO"], "*CO coverage", True), (["CO", "co"], "Co loading", False),
    (["CO2"], "CO2RR rate", True), (["CO"], "CO2-to-CO conversion", True), (["HCOOH"], "FE of HCOO-", True), (["H2"], "CO2 conversion", False),
    (["CO"], "Cu-1 | jCO", True), (["CO"], "FECO", True), (["C2H4"], "FEC2H4", True), (["H2"], "jH2", True), (["alcohol"], "alcohols", True),
    (["olefins"], "olefin yield", True), (["C2+ products"], "multicarbon FE", True), (["n-propanol"], "n-PrOH rate", True), (["CO"], "jCo", False)])
def test_a_value_is_of_a_species_its_fact_names(names, text, said):
    assert factplace.about_said(names, text, {}) is said


@pytest.mark.parametrize("text, number, step", [
    ("Fe | phases | 17 wt% | after calcination at 500 °C, 4 h", "500", "calcination"),
    ("spent A | FeCo | 6 % | crystallite size 24 nm; reached 515 °C", "515", "reaction"),
    ("Cu | FE | 40 % | at -0.9 V vs RHE", "-0.9", None),
    ("Cu | crystallite size | 17 nm | calcined at 500 °C; XRD at 25 °C", "25", None),
    ("pretreated Cu-1 | reaction temperature | 523 K", "523", None), ("Cu | rate | 3 | over activated carbon at 300 °C", "300", None),
    ("Cu | activation energy at 300 °C | 50 kJ/mol", "300", None), ("spent Cu | XRD | 3 | measured at 25 °C", "25", None),
    ("Cu | rate | 3 | calcined at 300 °C; reaction at 300 °C", "300", None)])
def test_the_setting_of_an_earlier_step_is_told_from_the_measurements_own(text, number, step):
    assert factplace.earlier_step(text, number) == step


def test_a_call_that_failed_is_asked_again_in_halves(short, monkeypatch):
    monkeypatch.setattr(factgraph, "REVIEWED", 2)
    asked = []

    def model(messages):
        said = messages[-1]["content"]
        asked.append(said)
        if "# Your task" in said:
            return RECORDS.replace("CLAIMFACT", "1.1")
        if "# The facts" in said:
            if "\n2 " in said and "\n4 " in said:
                raise RuntimeError("no text")
            return "\n".join(f"{n} test/t1 {p}" for n, p in ((2, "result_values faradaic_efficiency species/co"), (4, "temperature -")) if f"\n{n} " in said)
        if "# The items" in said and "\n\n2. " in said:
            raise RuntimeError("no text")
        return "none"
    short.model = short.fixer = short.placer = model
    out = short.run()
    assert out["written"] and not out["failed"] and out["reviewed"] == len(short.put) >= 2
    assert {"assign1a", "assign1b"} <= {c["label"] for c in out["calls"]}


def test_a_line_for_several_records_names_each(short):
    got = short.mend('test/t-{a,b} CatalyticTest @1.2 | name="CO2RR on {Cu-A,Cu-B} at pH 7"; test_kind=activity')
    assert 'test/t-a CatalyticTest @1.2 | name="CO2RR on Cu-A at pH 7"; test_kind=activity' in got
    assert 'test/t-b CatalyticTest @1.2 | name="CO2RR on Cu-B at pH 7"; test_kind=activity' in got


def test_a_material_is_what_a_value_is_about_whatever_its_id_says(short):
    n = short.numeric = list(short.ids)
    k = next(i for i, s in enumerate(n, 1) if short.ids[s]["statement"] == "copper loading")
    text = ('mat/copper Material @1.2 | name="Cu-1 copper"\nsample/cu-1 CatalystSample @1.2 | name="Cu-1"; sample_kind=electrode\n'
            'char/x Characterization @1.2 | name="XRF of Cu-1"; technique=XRF\nL CHARACTERIZES char/x sample/cu-1 @1.2')
    got = short.values(text, [f"{k} char/x result_values loading mat/copper"])
    assert "USE char/x" in got and "target=mat/copper" in got


def test_a_potential_on_an_annealed_sample_is_the_tests_own():
    assert factplace.earlier_step("Cu-1 | CO FE | 43 % | annealed Cu-1 at -0.9 V vs RHE", "-0.9", True) is None
    assert factplace.earlier_step("ECSA pre-treatment | CO2 electroreduction | -1.2 V", "-1.2", True) == "pretreatment"


@pytest.mark.parametrize("statement, key", [("CO faradaic efficiency (error bars from three runs)", "CO faradaic efficiency"), ("error bar half-length", "error bar")])
def test_only_the_size_of_an_error_bar_is_one(short, statement, key):
    n = short.numeric = list(short.ids)
    k = next(i for i, s in enumerate(n, 1) if short.ids[s]["statement"] == "CO faradaic efficiency")
    short.ids[n[k - 1]]["statement"] = statement
    got = short.values(RECORDS.split("CLAIM")[0].strip("`\n"), [f"{k} test/t1 result_values faradaic_efficiency species/co"])
    assert ("[error_bar]" in got) is (key == "error bar")


TWO_RUNS = ('species/co ChemicalSpecies @1.2 | name="CO"; formula="CO"; species_kind=molecule\n'
            'sample/cu-1 CatalystSample @1.2 | name="Cu-1"; sample_kind=electrode\n'
            'test/t1 CatalyticTest @1.2 | name="CO2 electrolysis on Cu-1"; test_kind=activity\nL USES_CATALYST test/t1 sample/cu-1 @1.2\n'
            'test/t2 CatalyticTest @1.2 | name="long run on Cu-1"; test_kind=stability\nL USES_CATALYST test/t2 sample/cu-1 @1.2')


def test_the_review_can_move_a_value_between_runs_of_one_sample(short):
    n = short.numeric = list(short.ids)
    k = next(i for i, s in enumerate(n, 1) if short.ids[s]["statement"] == "CO faradaic efficiency")
    line = f"{k} test/t1 result_values faradaic_efficiency species/co"
    short.told = {(line, n[k - 1]): "test/t2"}
    assert "USE test/t2" in short.values(TWO_RUNS, [line])


def test_names_that_are_no_sample_of_a_run_are_not_linked_to_it(short):
    short.model = lambda m: "none"
    got = short.linked('catalyst/co Catalyst @1.2 | name="Co"\ncatalyst/cu Catalyst @1.2 | name="Cu nanowires"\n'
                       'material/nafion Material @1.2 | name="Nafion"\n'
                       'test/a CatalyticTest @1.2 | name="CO electrolysis, long run"; test_kind=activity\n'
                       'test/b CatalyticTest @1.2 | name="CO reduction on Cu nanowires with Nafion binder"; test_kind=activity')
    assert [x for x in got.splitlines() if x.startswith("L ")] == ["L EXAMINES test/b catalyst/cu @1.2"]


def test_brace_lists_of_different_things_are_joined_all_to_all(short):
    got = short.mend('sample/{a,b} CatalystSample @1.2 | name="{1}"; sample_kind=batch\n'
                     'char/{xrd,tem} Characterization @1.2 | name="{1}"; technique=XRD\n> CHARACTERIZES sample/{a,b} @1.2')
    assert sum(x.startswith("L CHARACTERIZES") for x in got.splitlines()) == 4



@pytest.mark.parametrize("context, number, unit", [
    ("WHSV 11.5 L CO2 gcat-1 h-1, 1 bar", "11.5", "L CO2 gcat-1 h-1"), ("30 mL min-1 of gas", "30", "mL min-1"), ("5 % H2/Ar", "5", "%"),
    ("held 1 h generates metal", "1", "h"), ("1 M KOH at -1.2 V", "1", "M"), ("rate 3 mol h⁻¹ gcat⁻¹", "3", "mol h-1 gcat-1"),
    ("50 mL ZSM-5", "50", "mL"), ("5 % H2 /Ar", "5", "%"), ("20 % Pt /C", "20", "%"), ("1 M KOH Cu-1", "1", "M"), ("3 h Cu-2", "3", "h"),
    ("0 V-1 V", "1", "V"), ("1 h-3 h", "3", "h")])
def test_a_unit_is_taken_whole(context, number, unit):
    f = {"subject": "Cu", "statement": "conditions", "value": "47 mT", "unit": None, "context": context}
    real = lambda u: u in ("L", "mL min-1", "mL", "%", "h", "M", "V", "mol h-1", "mol", "bar")  # noqa: E731
    assert factgraph.own_unit(f, number, unit.split()[0], real) == unit


def test_an_exponent_is_no_number_and_a_number_no_unit():
    assert not factgraph.prints("50 L gcat-1 h-1", "1")
    assert factgraph.prints("held 1 h", "1") and factgraph.prints("at -1 V", "-1")
    f = {"subject": "R", "statement": "highest value at -0.9 V", "value": "~93.5", "unit": "%", "context": ""}
    assert factgraph.own_unit(f, "-0.9", "~93.5", lambda u: u == "V") == "V"


@pytest.mark.parametrize("value, out", [("1 to about 4", "1..4"), ("below 10", "<10"), ("above 90", ">90"), ("at least 3", ">=3"), ("4", "4"),
                                         ("no more than 11", "<=11"), ("not less than 12", ">=12"), ("below -0.5", "<-0.5"), ("below about 10", "<10")])
def test_bounds_and_ranges_stay_what_they_are(value, out):
    assert factgraph._num(value) == (out, True)
    assert len(factgraph.several(value)) == 1


@pytest.mark.parametrize("statement, context, n, out", [
    ("pressure", "300 °C, under 30 bar", "30 bar", "= 30 bar"), ("conversion no more than 11 %", "", "11 %", "= <=11 %"),
    ("conversion not less than 12 %", "", "12 %", "= >=12 %"), ("stays below 7 mbar", "", "7 mbar", "= <7 mbar"),
    ("yield 6 %", "stable above 6 bar", "6 %", "= 6 %")])
def test_only_a_number_said_to_be_a_bound_is_one(short, statement, context, n, out):
    m = short.numeric = list(short.ids)
    k = next(i for i, s in enumerate(m, 1) if short.ids[s]["statement"] == "CO faradaic efficiency")
    short.ids[m[k - 1]].update(statement=statement, context=context, value=None, unit=None)
    assert out in short.values(RECORDS.split("CLAIM")[0].strip("`\n"), [f"{k} test/t1 result_values quantity = {n}"])


def test_a_power_of_ten_can_open_a_unit():
    f = {"subject": "Cu", "statement": "rate (10^-6 mol s-1)", "value": "3.2", "unit": None, "context": ""}
    assert factgraph.own_unit(f, "3.2", "10^-6 mol s-1", lambda u: False) == "10^-6 mol s-1"


@pytest.mark.parametrize("statement, number, sign", [
    ("stays below 7 mbar", "7", "<"), ("conversion no more than 11 %", "11", "<="), ("held at least 5 h", "5", ">="),
    ("did not drop below 90 %", "90", ""), ("stays without falling below 90 %", "90", ""), ("never more than 5 %", "5", ""), ("no loss of more than 5 %", "5", ""),
    ("61 %, above 43 % for bare Cu", "43", ""), ("50 mV above 1.23 V vs RHE", "1.23", ""), ("30 mV less than 80 mV on Pt/C", "80", ""),
    ("stable for at least 3 to 5 h", "3", ""), ("under 30 bar", "30", "")])
def test_a_bound_is_read_only_where_it_is_plain(statement, number, sign):
    assert factgraph.bounded({"value": None, "statement": statement, "context": ""}, number) == sign


def test_the_end_of_a_range_in_another_unit_is_a_number():
    assert factgraph.prints("aged 30 min-2 h", "2") and factgraph.prints("300 K-3 h", "3")
    assert not factgraph.prints("5 mol min-1 h", "1") and not factgraph.prints("20 J mol-1 K-1", "1")


def test_a_raised_power_of_ten_stays_one():
    f = {"subject": "Cu", "statement": "turnover frequency (10³ h⁻¹)", "value": "3.2", "unit": None, "context": ""}
    assert factgraph.own_unit(f, "3.2", "10³ h⁻¹", lambda u: False) == "10^3 h-1"
    f = {"subject": "map", "statement": "CO2", "value": "0 to 10", "unit": "×10⁻¹¹ mol/m³", "context": ""}
    assert factgraph.own_unit(f, "0 to 10", None, lambda u: False) == "×10⁻¹¹ mol/m³"


@pytest.mark.parametrize("value, out", [("at least about 3", ">=3"), ("no more than about 11", "<=11"), ("greater than 90", ">90"), ("between 5 and 10", "5..10"),
                                        ("up to about 61", "<=61")])
def test_a_value_in_words_is_a_number(value, out):
    assert factgraph._num(value) == (out, True)


def test_only_an_error_bar_is_one():
    import inspect
    rule = re.search(r're\.search\(r"(\^\(\?:.*?error bars.*?)", f\["statement"\]', inspect.getsource(factgraph)).group(1)
    for text, is_one in (("error bar: half-length", 1), ("FE error bars", 1), ("half-length (FE error bar)", 1), ("half-length (error bars)", 1), ("half-length (C2H4 FE error bar)", 1), ("FE (size of the error bar)", 1),
                         ("mean rate (with error bars)", 0), ("rate (no error bar)", 0), ("rate without error bars", 0)):
        assert bool(re.search(rule, text, re.I)) == bool(is_one), text


@pytest.mark.parametrize("value, unit, context, line, want", [
    ("18−20", "nm", "", "2 test/t1 result_values size = 18 nm", ((18, 20), "nm")), ("≤2", "%", "at 500−600 °C", "2 test/t1 conditions temperature = 500 °C", ((500, 600), "°C")),
    ("138 mA cm⁻² from 10⁻⁷ to about 10⁻³ $ mg⁻¹", None, "", "2 test/t1 conditions catalyst_cost = 10⁻³ $ mg⁻¹", (0.001, None)),
    ("4 / 8", "cm-1 / -", "", "2 test/t1 conditions spectral_resolution = 4", (4, "cm-1")), ("100 / 5 × 5", "µL / mm2", "100 µL of 1 M KOH", "2 test/t1 conditions volume = 100", (100, "µL")),
    ("5 / 1e-2..1e-5", "mV / Hz", "5 mV amplitude", "2 test/t1 conditions amplitude = 5", (5, "mV")),
    ("~140-165", "cm-1", "", "2 test/t1 result_values wavenumber = 140 cm-1", ((140, 165), "cm-1")),
    ("0.24", "V / µm", "", "2 test/t1 result_values ratio = 0.24", (0.24, "V / µm"))])
def test_a_range_a_power_and_a_pair_of_units_are_taken_whole(tmp_path, value, unit, context, line, want):
    got, s = placed(tmp_path, [fact("result", "Cu-1", "a result", value, unit, context)], line)
    v, u, _ = got["t1"][0]
    assert len(got["t1"]) == 1 and v == want[0] and want[1] in (None, u), (got, s.unprinted)


def test_a_price_keeps_its_currency():
    f = fact("condition", "", "all calculations assumed CE = $0.12 kWh-1")
    assert factgraph.own_unit(f, "0.12", "kWh-1", lambda u: u in ("kWh-1", "$ kWh-1")) == "$ kWh-1"
    assert factgraph.own_unit(fact("condition", "", "x", "0.12", "$ kWh-1"), "0.12", "$ kWh-1", lambda u: "kWh" in u) == "$ kWh-1"
    assert factgraph.own_unit(fact("result", "", "x", "23.8-53.7", "%"), "23.8-53.7", None, lambda u: u == "%") == "%"
    assert factgraph.own_unit(fact("result", "Cu-7C", "x", "26.5", "%"), "7", "C", lambda u: True) != "$ C"
    assert not factgraph.prints("Cu-7C and Cu-12C", "7") and factgraph.prints("Cu-7 and 7 C", "7") and factgraph.prints("pH-7 cell", "7")


def test_a_number_of_a_list_says_what_the_list_is(short):
    short.numeric = list(short.ids)
    f = short.ids[short.numeric[1]]
    f.update(statement="faradaic efficiency increases, then falls", value="56, 62, 78", unit="%", context="at contact angles 43, 95, 110°")
    got = short.values(BASE, ["2 test/t1 result_values faradaic_efficiency = 62 %"])
    line = next(x for x in got.splitlines() if x.startswith("."))
    assert "one of: 56, 62, 78 %" in line and "at contact angles 43, 95, 110" in line and "increase]" not in line and "variable=var/faradaic-efficiency" in line


@pytest.mark.parametrize("statement, value, said, want", [
    ("scale bar", "5", None, True), ("HRTEM scale bar and layer", "10", None, True), ("SEM image, scale bar 20 µm", "20", None, True), ("20 µm scale bar", None, "20 µm", True),
    ("simulation with a white scale bar", "CA:156", "156 °", False), ("z-axis decay distance", "1.16", None, False), ("scale bar", "5", "0.1", False), ("scale bar 5 µm (film, 5 min)", "5 µm", "5 min", False)])
def test_only_the_length_of_a_scale_bar_is_one(statement, value, said, want):
    assert factgraph.of_scale_bar(fact("result", "Cu", statement, value, context="0.1 M KOH; scale bar 10 nm" if "white" in statement else ""), said) is want


def test_a_group_named_with_the_forms_own_dots_gets_the_names_its_ids_give(short):
    got = short.tidy('species/{co2,ch4,ar} ChemicalSpecies @1.2 | name="{...}"\ncatalyst/{cu-1,cu-2} CatalystBatch @1.2 | name="{…}"')
    assert 'name="{CO2,CH4,Ar}"' in got and 'name="{cu-1,cu-2}"' in got


def test_the_end_of_a_curve_is_no_quantity():
    assert factgraph.at_quantity("stays constant then ticks up at end") is None and factgraph.at_quantity("highest mineralization at RH") == "RH"


@pytest.mark.parametrize("text, number, want", [
    ("at 500−600 °C", "500", "500–600"), ("at 5 to 7 h", "7", "5 to 7"), ("heated at 5 °C min−1 to 500 °C", "500", ""), ("at 100 mA cm−2 to 300 mA cm−2", "300", ""),
    ("ratio 1:1 to 3:1", "3", ""), ("Cu-1 to 5 mg", "5", ""), ("cooled from 500 to 25 °C", "25", ""), ("flow reduced from 40 to 3 sccm", "3", ""), ("rises from 12 to 45 %", "45", ""),
    ("on 2024-05-12", "5", ""), ("falls from 50.23 % at 200 mA cm-2 to 39.11 %", "39.11", "")])
def test_only_a_range_is_taken_for_one(text, number, want):
    assert factgraph.within_range(text, number) == want


def test_a_unit_with_a_slash_and_a_currency_word_are_left_whole():
    u = lambda v, unit, n, c="": factgraph.own_unit(fact("result", "Cu", "x", v, unit, c), n, None, lambda x: x in ("mol", "cm2", "nm", "kWh-1"))  # noqa: E731
    assert u("5 / 10", "mol CO / mol Cu", "10") == "mol CO / mol Cu" and u("0.5 / 1.0", "mg Pt / cm2", "1.0") == "mg Pt / cm2"
    assert u("$300", "USD t-1", "300") == "USD t-1" and "$" not in u("$\\sim$5", "nm", "5")
    assert u("$0.12–0.20", "kWh-1", "0.20") == "$ kWh-1" and u("€0.12", "kWh-1", "0.12") == "€ kWh-1" and u("low", None, "0.02", "power at $0.02/kWh") == "$/kWh"


def test_a_number_beside_a_letter_is_still_one():
    assert factgraph.prints("0.5V-1.2V vs RHE", "1.2") and factgraph.prints("RT-500K", "500") and factgraph.prints("GDE-5M KOH", "5")
    assert factgraph.several("10−30 bar") == [(0, 5)]


@pytest.mark.parametrize("subject, statement", [("scale bar", "length"), ("SEM", "scale bar of the SEM image"), ("Cu", "scale bar (TEM image)"), ("Cu", "scale bar in Fig. 2a")])
def test_a_scale_bar_named_in_other_words(subject, statement):
    assert factgraph.of_scale_bar(fact("result", subject, statement, "20", "nm"), None)
    assert not factgraph.of_scale_bar(fact("result", subject, "field width estimated from scale bar", "20", "nm"), None)


def test_many_curves_are_assigned_in_parts_and_what_is_left_out_is_asked_again(short):
    first = next(iter(short.series))
    fig, base = first.split(":")[0], short.series[first]
    short.series = {f"{fig}:s{n}": dict(base) for n in range(1, factgraph.CURVES + 6)}
    asked = []

    def model(messages):
        text = messages[-1]["content"]
        asked.append(text)
        keys = re.findall(r"(?m)^(\S+:s\d+) ", text)
        return "\n".join(f"{k} test/t1 result_values faradaic_efficiency species/co" for k in (keys if "Not placed" in text else keys[1:]))
    short.model = short.fixer = short.placer = model
    answers = short.assign(BASE)
    plots = [x for x in asked if "series and tables" in x and "# Plotted" in x and "Not placed" not in x]
    assert len(plots) == 2 and all(len(re.findall(r"(?m)^\S+:s\d+ ", x)) <= factgraph.CURVES for x in plots)
    assert sum("# Tables" in x for x in plots) == 1
    short.values(BASE, answers)
    assert set(short.series) <= short.taken              # the one each part left out came back


def test_an_id_of_three_parts_is_one_record_everywhere(tmp_path):
    text = """test/cpe/{cu-1,cu-2} CatalyticTest @1.1 | name="run of {Cu-1, Cu-2}"
L USES_CATALYST test/cpe/cu-1 sample/s/cu-1
sample/s/cu-1 Sample @1.1 | name="Pt/C/test/cpe"
char/a Characterization @1.1 | name="x"; note="see test/cpe"
"""
    got = factgraph.two_parts(text)
    assert "test/cpe-{cu-1,cu-2} CatalyticTest" in got and "L USES_CATALYST test/cpe-cu-1 sample/s-cu-1" in got
    assert 'name="Pt/C/test/cpe"' in got and factgraph.two_parts(got) == got
    assert factgraph.two_parts('-test/cpe/cu-1 CatalyticTest @1.2 | name="x"').startswith("-test/cpe-cu-1 ")


def test_a_range_of_series_is_all_of_them_and_an_unknown_record_is_reported(short):
    assert factgraph.series_named("fig2:s1,fig2:s3..s5,fig2:s7-s8,fig4b:s2..fig4b:s3") == [
        "fig2:s1", "fig2:s3", "fig2:s4", "fig2:s5", "fig2:s7", "fig2:s8", "fig4b:s2", "fig4b:s3"]
    assert factgraph.series_named("fig2:s5..s2") == ["fig2:s5"] and factgraph.series_named("1,2-4") == []
    assert factgraph.series_named("fig2a:s1;fig2a:s2") == ["fig2a:s1", "fig2a:s2"] == factgraph.series_named("fig2a:s1..fig2a:s2")
    assert factgraph.series_named("fig2a:s1:") == ["fig2a:s1"] and factgraph.series_named("tab1:1:2,fig2a:s1") == ["fig2a:s1"]
    short.numeric = list(short.ids)
    short.values(BASE, ["2 test/nobody result_values faradaic_efficiency"])
    assert short.unknown == ["2 test/nobody result_values faradaic_efficiency"]


@pytest.mark.parametrize("told, want", [(None, "0.48"), ("as half-wave potential", "half_wave_potential")])
def test_the_review_can_name_a_number_beside_the_value(short, told, want):
    short.numeric = list(short.ids)
    one = short.numeric[1]
    short.ids[one].update(statement="Overpotential for CO", value="0.48", unit="V", context="KCl; -0.4 V vs RHE")
    line = "2 test/t1 result_values overpotential = -0.4 V vs RHE"
    short.told = {(line, one): told} if told else {}
    got = next(x for x in short.values(BASE, [line]).splitlines() if x.startswith("."))
    assert ("applied_potential" if told is None else want) in got


def test_the_value_of_the_sample_compared_with_keeps_its_name(tmp_path):
    got, _ = placed(tmp_path, [fact("result", "Cu-1", "CO faradaic efficiency", "43", "%", "higher than Cu-1 (30 %)")],
                    "2 test/t1 result_values faradaic_efficiency = 30 %")
    assert len(got["t1"]) == 1 and got["t1"][0][0] == 30


def test_the_records_are_asked_for_again_when_the_answer_ran_out(short, monkeypatch):
    asked, short.dropped = [], []

    def ask(label, task, *a, **k):
        asked.append(task)
        if label == "records" and len(asked) == 1:
            raise factgraph.CallFailed("records: gave no text (finish_reason length)")
        return RECORDS.strip("`\n") if label == "records" else ""
    monkeypatch.setattr(short, "ask", ask)
    assert "test/t1 CatalyticTest" in short.records() and "at once" in asked[1] and "at once" not in asked[0]


FIRST = """sample/a CatalystSample @1.1 | name="Cu a"
sample/b CatalystSample @1.1 | name="Cu b"
test/t1 CatalyticTest @1.1 | name="test of Cu a"
> USES_CATALYST sample/a @1.1
test/t2 CatalyticTest @1.1 | name="test of Cu b"; test_kind=activity"""


@pytest.mark.parametrize("long", [True, False])
def test_records_too_long_for_one_answer_are_written_in_stretches(short, monkeypatch, long):
    asked = []
    claim = next(sid for sid, f in short.ids.items() if f["type"] == "claim")
    monkeypatch.setattr(factgraph, "STRETCH", 200)
    if long:
        monkeypatch.setattr(factgraph, "LONG", 10)
    later = 'test/t3 CatalyticTest @1.1 | name="third"\n> USES_CATALYST sample/a @1.1\nCLAIM 1.1 finding'

    def ask(label, task, context=None, **k):
        asked.append((label, task, context))
        if label in ("records", "records3"):
            raise factgraph.CallFailed(f"{label}: gave no whole answer")
        return {"records1": FIRST, "records2": later, "claims": f"1. CLAIM {claim} mechanism test/t3"}.get(label, "none")
    monkeypatch.setattr(short, "ask", ask)
    parts = short.stretches()
    lines = [x for x in (short.facts_text(lambda f: True) + "\n" + short.plotted()).splitlines() if re.match(r"(?:\d+\.\d+|\S+:s\d+) ", x)]
    assert len(parts) >= 3 and all(any(x in p.splitlines() for p in parts) for x in lines)      # no fact is left out
    text = short.records()
    assert sum(a[0] == "records" for a in asked) == (0 if long else 2)
    assert "L USES_CATALYST test/t3 sample/a" in text and "L USES_CATALYST test/t1 sample/a" in text
    assert text.count(" Claim @") == 1 and "SUPPORTS test/t3 claim/c1" in text
    second = next(a for a in asked if a[0] == "records2")
    assert "sample/a CatalystSample | Cu a" in second[1] and "Name: Cu-1 | oxide-derived copper\n" in second[2]      # not the source's sentence
    assert set(short.failures) >= {"records3"} and "claims" not in short.failures
    monkeypatch.setattr(short, "ask", lambda label, *a, **k: (_ for _ in ()).throw(factgraph.CallFailed(label)))
    with pytest.raises(factgraph.CallFailed):
        short.records()


@pytest.mark.parametrize("said, line", [
    ("USE test/t1\n> USES_CATALYST sample/b @1.1", "L USES_CATALYST test/t1 sample/b @1.1"),
    ("test/t1:\n> USES_CATALYST sample/b @1.1", "L USES_CATALYST test/t1 sample/b @1.1"),
    ("USE sample/b\n< USES_CATALYST test/t1 @1.1", "L USES_CATALYST test/t1 sample/b @1.1"),
    ("test/t1 CatalyticTest @1.1 | name=\"test of Cu a\"\n> USES_CATALYST sample/b @1.1", "L USES_CATALYST test/t1 sample/b @1.1"),
    ("**test/t1**\n> USES_CATALYST sample/b @1.1", "L USES_CATALYST test/t1 sample/b @1.1"),
    ("test/t1 USES_CATALYST sample/b @1.1", "L USES_CATALYST test/t1 sample/b @1.1"),
    ("test/t1 USES_CATALYST sample/b", "L USES_CATALYST test/t1 sample/b @"),
    ("USE test/t1\n> USES_CATALYST Cu b @1.1".replace("Cu b", "sample/b"), "L USES_CATALYST test/t1 sample/b @1.1"),
    ("USE test/t1\nUSE test/nobody\n> USES_CATALYST sample/b @1.1", None),
    ("USE test/t1\n> USES_CATALYST sample/b,sample/nobody @1.1", "L USES_CATALYST test/t1 sample/b @1.1"),
    ("L USES_CATALYST test/t1 sample/nobody @1.1", None),
    ("> USES_CATALYST sample/b @1.1", None)])
def test_a_later_stretch_links_the_record_it_names(short, said, line):
    got = short.mend(short.next_stretch(FIRST, said)).splitlines()
    links = [x for x in got if "sample/b" in x and x.startswith("L ")]
    assert len(links) == bool(line) and all(x.startswith(line) for x in links)
    assert bool(short.dropped) is (line is None or "nobody" in said)         # a link of nobody is listed, not given to the record before


def test_another_thing_under_a_taken_id_gets_its_own(short):
    text = short.next_stretch("", 'Co ChemicalSpecies @1.2 | name="Co"\n' + FIRST)
    text = short.next_stretch(text, 'CO ChemicalSpecies @1.2 | name="CO"\ntest/t1 CatalyticTest @1.1 | name="long run of Cu b"\n'
                              '> USES_CATALYST sample/b @1.1\n> DETECTS species/co @1.1\nsample/a Material @1.1 | name="alumina"\n'
                              'test/t2 CatalyticTest @1.1 | name="test of Cu b"; test_kind=stability; duration_class="long"')
    have = short.listed(text)
    assert have["species/co"][1]["name"] == "Co" and have["species/co-2"][1]["name"] == "CO"
    assert have["test/t1"][1]["name"] == "test of Cu a" and have["test/t1-2"][1]["name"] == "long run of Cu b"
    assert have["sample/a"][0] == "CatalystSample" and have["sample/a-2"][0] == "Material"
    assert "L USES_CATALYST test/t1-2 sample/b" in short.mend(text) and "test/t1 sample/b" not in short.mend(text)
    again = [x for x in text.splitlines() if x.startswith("test/t2 ")][1]
    assert "duration_class" in again and "name=" not in again and "test_kind" not in again      # what it adds, not what it repeats
    same = short.next_stretch(FIRST, 'test/t1 CatalyticTest @1.1 | name="the test of Cu a"')
    assert "test/t1-2" not in same


def test_ids_in_braces_are_told_from_the_taken_ones_too(short):
    said = """sample/{a,c} CatalystSample @1.1 | name="Ni {a,c}"; sample_kind=powder
test/{run-a,run-c} CatalyticTest @1.1 | name="run of {a,c}"
> USES_CATALYST sample/{a,c} @1.1
USE test/{t1,t2}
> USES_CATALYST sample/c @1.1"""
    text = short.next_stretch(FIRST, said)
    have = short.listed(text)
    assert have["sample/a"][1]["name"] == "Cu a" and have["sample/a-2"][1]["name"] == "Ni a" and have["sample/c"][1]["name"] == "Ni c"
    got = {tuple(x.split()[2:4]) for x in short.mend(text).splitlines() if x.startswith("L ")}
    assert got == {("test/t1", "sample/a"), ("test/run-a", "sample/a-2"), ("test/run-c", "sample/c"), ("test/t1", "sample/c"), ("test/t2", "sample/c")}
    text = short.next_stretch(FIRST, 'sample/{b,d} CatalystSample @1.1 | name="Cu {b,d}"\n< USES_CATALYST test/t1 @1.1')
    assert short.listed(text)["sample/d"][1]["name"] == "Cu d" and "sample/b-2" not in text
    got = {tuple(x.split()[2:4]) for x in short.mend(text).splitlines() if x.startswith("L ")}
    assert got == {("test/t1", "sample/a"), ("test/t1", "sample/b"), ("test/t1", "sample/d")}


def test_a_name_a_later_stretch_uses_is_the_listed_record_and_two_new_species_stay_two(short):
    text = short.next_stretch(FIRST, 'CO ChemicalSpecies @1.2 | name="CO"; formula="CO"')
    more = short.next_stretch(text, 'Co ChemicalSpecies @1.2 | name="Co"; formula="Co"\nCO ChemicalSpecies @1.2 | name="CO"; formula="CO"\nUSE test/t2\n> DETECTS CO @1.2')
    names = [props["name"] for i, (_, props) in short.listed(more).items() if i.startswith("species/")]
    assert sorted(names) == ["CO", "Co"] and "species/co" in short.listed(more)
    third = short.next_stretch(more, 'Co ChemicalSpecies @1.2 | name="Co"; formula="Co"')
    assert sorted(i for i in short.listed(third) if i.startswith("species/")) == sorted(i for i in short.listed(more) if i.startswith("species/"))


@pytest.mark.parametrize("line, kept", [("CLAIM [{}] mechanism test/t1", 1), ("CLAIM fact {} mechanism test/t1", 1), ("CLAIM **{}** mechanism", 1),
                                        ("CLAIM Grain boundaries set the activity, from the rates of Cu-1", 1), ("CLAIM 77.7 finding", 0), ("CLAIM nothing", 0)])
def test_a_claim_line_is_a_claim_or_is_listed(short, line, kept):
    claim = next(sid for sid, f in short.ids.items() if f["type"] == "claim")
    got = short.claims(line.format(claim))
    assert got.count(" Claim @") == kept and len(short.dropped) == 1 - kept


@pytest.mark.parametrize("line, links", [
    ("test/{a,b} > USES_CATALYST sample/{a,b} @1.1", {"test/a sample/a", "test/b sample/b"}),
    ("L USES_CATALYST test/{a,b} sample/{a,b} @1.1", {"test/a sample/a", "test/b sample/b"}),
    ("L USES_CATALYST test/{a,b} sample/a @1.1", {"test/a sample/a", "test/b sample/a"}),
    ("L USES_CATALYST test/a sample/{a,b} @1.1", {"test/a sample/a", "test/a sample/b"}),
    ("USE test/b\n> USES_CATALYST test/b sample/a @1.1", {"test/b sample/a"}),
    ("USE test/{a,b}\n> USES_CATALYST sample/{a,b} @6b", {"test/a sample/a", "test/b sample/b"}),
    ("USE sample/{a,b}\n< USES_CATALYST test/{a,b}", {"test/a sample/a", "test/b sample/b"})])
def test_a_link_line_for_several_records_goes_item_by_item(short, line, links):
    text = short.tidy('sample/{a,b} CatalystSample @1.1 | name="Cu {a,b}"\ntest/{a,b} CatalyticTest @1.1 | name="run {a,b}"\n' + line)
    got = [x for x in short.mend(text).splitlines() if x.startswith("L ")]
    assert {" ".join(x.split()[2:4]) for x in got} == links and not short.dropped
    assert all(re.fullmatch(r"L \S+ \S+ \S+ @[\d.,]+", x) for x in got)      # one citation, of a fact there is


def test_a_claim_told_twice_keeps_all_its_supports_and_an_unknown_link_is_listed(short):
    claim = next(sid for sid, f in short.ids.items() if f["type"] == "claim")
    base = 'test/{a,b,c} CatalyticTest @1.1 | name="run {a,b,c}"\n'
    got = short.mend(short.claims(base + f"> CLAIM {claim} finding test/{{a,b}}\nCLAIM {claim} mechanism test/c\n> MADE_UP test/a @1.1"))
    assert got.count(" Claim @") == 1 and len(short.dropped) == 1 and "MADE_UP" in short.dropped[0]
    assert {x.split()[2] for x in got.splitlines() if x.startswith("L SUPPORTS")} == {"test/a", "test/b", "test/c"}


def test_what_a_renamed_brace_id_is_called(short):
    text = short.next_stretch(FIRST, 'sample/{a,c} CatalystSample @1.1 | name="Ni {1}"; sample_kind=powder')
    assert {i: p["name"] for i, (_, p) in short.listed(text).items() if p["name"].startswith("Ni")} == {"sample/a-2": "Ni a", "sample/c": "Ni c"}
    text = short.next_stretch('material/chitosan Material @1.1 | name="chitosan"', 'binder/{chitosan,pvdf} Material @1.1 | name="{chitosan,PVDF}"')
    assert set(short.listed(text)) == {"material/chitosan", "binder/pvdf"} and not short.dropped


def test_a_table_in_two_stretches_keeps_its_name_and_columns(short, monkeypatch):
    rows = [f"  row {i}: Cu-{i}" for i in range(1, 9)]
    monkeypatch.setattr(short, "plotted", lambda *a, **k: "\n".join(["# Plotted series (id)", "fig1:s1 Cu", "# Tables (rows)", "tab1: [1] conv (%)", *rows]))
    monkeypatch.setattr(factgraph, "STRETCH", 80)
    parts = [p for p in short.stretches() if "  row " in p]
    assert len(parts) > 1 and all("# Tables (rows)\ntab1: [1] conv (%)\n" in p for p in parts)
    assert [x for p in parts for x in p.splitlines() if x.startswith("  row ")] == rows


def test_plots_whose_answer_was_cut_are_asked_for_in_halves_and_the_tables_apart(short):
    first = next(iter(short.series))
    base = short.series[first]
    short.series = {f"fig2a:s{n}": dict(base) for n in range(1, 5)}
    asked = []

    def ask(label, *a, messages=None, **k):
        asked.append((label, messages[-1]["content"]))
        if label == "assign_plots":
            raise factgraph.CallFailed("assign_plots: gave no whole answer")
        return ""
    short.ask = ask
    short.assign(BASE)
    got = {k: re.findall(r"(?m)^(fig2a:s\d) ", v) for k, v in asked if re.fullmatch(r"assign_plots[ab]", k)}
    assert got == {"assign_plotsa": ["fig2a:s1", "fig2a:s2"], "assign_plotsb": ["fig2a:s3", "fig2a:s4"]} and not short.failures


def test_a_fix_no_call_gave_is_named(short, monkeypatch):
    def ask(label, *a, **k):
        if "fix" in label:
            raise factgraph.CallFailed(f"{label}: gave no whole answer")
        return "\n".join(f'test/x{n} CatalyticTest @1.1 | name="run {n}"' for n in range(5)) if label == "records" else ""
    monkeypatch.setattr(short, "ask", ask)
    short.records()
    assert list(short.failures) == ["records.fix1"]


def test_the_scale_bar_of_a_picture_named_after_its_sample_is_no_property_of_it():
    f = fact("observation", "Cu-300", "length (scale bar)", "5", "nm", "TEM")
    assert factgraph.of_scale_bar(f, None) and factgraph.of_scale_bar(dict(f, statement="scale bar length (scale bar)"), "5 nm")
    assert not factgraph.of_scale_bar(dict(f, statement="particle size"), None)


def test_an_answer_cut_short_is_an_error(monkeypatch, tmp_path):
    made = []
    monkeypatch.setattr(factrecord, "client", lambda *a: made.append(a[1]) or (lambda m: ""))
    out = tmp_path / "rec"
    (out / "work" / "facts").mkdir(parents=True)
    (out / "work" / "facts" / "record.json").write_text(json.dumps(REC), encoding="utf-8")
    monkeypatch.setattr(factgraph.Short, "run", lambda self: {"written": True, "failed": {}})
    assert factgraph.main([str(out), "--out", str(tmp_path / "g"), "--model", "m", "--review-model", "r", "--base-url", "http://x/v1"]) == 0
    assert made == ["m", "m", "r"]


def test_the_client_takes_no_cut_answer(monkeypatch):
    said = {}
    monkeypatch.setattr(curate_lines, "chat_client", lambda *a, **k: said.update(k))
    factrecord.client("http://x/v1", "m", None, {})
    assert said["whole"] is True


TWO = """sample/{cu-1,cu-2} CatalystSample @1.1 | name="{Cu one,Cu two}"
test/{cu-1,cu-2} CatalyticTest @1.1 | name="{run one,run two}"; test_kind=activity"""


def linked_lines(text):
    return [x.rsplit(" @", 1)[0] for x in text.splitlines() if x.startswith("L ")]


def test_brace_lists_in_another_order_pair_the_same_names(short):
    got = linked_lines(short.mend(TWO + "\nL USES_CATALYST test/{cu-1,cu-2} sample/{cu-2,cu-1} @1.1"))
    assert sorted(got) == ["L USES_CATALYST test/cu-1 sample/cu-1", "L USES_CATALYST test/cu-2 sample/cu-2"]


@pytest.mark.parametrize("said, want", [("@1.1, 1.2", "@1.1,1.2"), ("@1.1 1.2", "@1.1,1.2"), ("@1.1;1.2", "@1.1,1.2"), ("@1.2.", "@1.2"), ("@1.1,", "@1.1")])
def test_a_citation_is_read_however_it_is_punctuated(short, said, want):
    got = short.mend(f'sample/z CatalystSample {said} | name="Z"\n' + TWO + f"\nL USES_CATALYST test/cu-1 sample/z {said}").splitlines()
    assert got[0] == f'sample/z CatalystSample {want} | name="Z"' and got[-1] == f"L USES_CATALYST test/cu-1 sample/z {want}"


@pytest.mark.parametrize("by", ["test/cu-1, test/cu-2", "test/cu-1,test/cu-2", "test/{cu-1,cu-2}", "test/cu-1 test/cu-2."])
def test_the_records_of_a_claim_line_may_have_commas(short, by):
    claim = next(sid for sid, f in short.ids.items() if f["type"] == "claim")
    got = linked_lines(short.mend(short.claims(TWO + f"\nCLAIM {claim} finding {by}")))
    assert got == ["L SUPPORTS test/cu-1 claim/c1", "L SUPPORTS test/cu-2 claim/c1"]


def test_the_supports_of_a_claim_left_out_go_to_no_other(short):
    short.dropped = []
    claim = next(sid for sid, f in short.ids.items() if f["type"] == "claim")
    text = short.mend(short.claims(TWO + f"\nCLAIM {claim} finding test/cu-1\nCLAIM 9.9 finding\n< SUPPORTS test/cu-2 @1.1"))
    assert linked_lines(text) == ["L SUPPORTS test/cu-1 claim/c1"] and "USE" not in text
    assert sum("SUPPORTS test/cu-2" in x for x in short.dropped) == 1
    text = short.mend(short.claims(TWO + f"\nCLAIM {claim} finding test/cu-1\nCLAIM {claim} finding\n< SUPPORTS test/cu-2 @1.1"))
    assert "L SUPPORTS test/cu-2 claim/c1" in linked_lines(text)


def test_what_a_claim_is_about_goes_for_every_item(short):
    claim = next(sid for sid, f in short.ids.items() if f["type"] == "claim")
    text = short.claims(TWO + f"\nCLAIM {claim} finding") + "\nL SUPPORTS sample/{cu-1,cu-2} claim/c1 @1.1"
    assert [x.split()[1] for x in linked_lines(short.mend(text))] == ["ABOUT", "ABOUT"]


@pytest.mark.parametrize("line", ["> EXAMINES species/{co,h2} @1.1", "L EXAMINES probe/{co,h2} species/{co,h2} @1.1"])
def test_a_listed_species_under_another_id_keeps_brace_lists_in_step(short, line):
    have = 'gas/co ChemicalSpecies @1.1 | name="CO"; formula="CO"'
    said = 'species/{co,h2} ChemicalSpecies @1.1 | name="{CO,H2}"; formula="{CO,H2}"\nprobe/{co,h2} Characterization @1.1 | name="{CO,H2} TPD"\n' + line
    got = linked_lines(short.next_stretch(have, said))
    assert got == ["L EXAMINES probe/co gas/co", "L EXAMINES probe/h2 species/h2"]


def test_an_ion_is_not_the_molecule_its_id_starts_with(short):
    text = ('species/co2 ChemicalSpecies @1.1 | name="CO2"\nspecies/co2- ChemicalSpecies @1.1 | name="CO2-"\n'
            'probe/a Characterization @1.1 | name="EPR"\n> EXAMINES species/co2- @1.1')
    assert linked_lines(short.mend(text)) == ["L EXAMINES probe/a species/co2-"]


@pytest.mark.parametrize("ids, n", [("{cu,ag}-{1,2}", 4), ("cu-{1..3}", 3), ("{a,b}-300", 2)])
def test_ids_with_several_braces_or_a_range_go_item_by_item(short, ids, n):
    text = f'sample/{ids} CatalystSample @1.1 | name="s"\ntest/{ids} CatalyticTest @1.1 | name="t"; test_kind=activity\n> USES_CATALYST sample/{ids} @1.1'
    got = [x.split()[2:] for x in linked_lines(short.mend(text))]
    assert len(got) == n and all(a.split("/")[1] == b.split("/")[1] for a, b in got)


@pytest.mark.parametrize("line", ["> USES_CATALYST sample/cu-1. @1.1", "L USES_CATALYST test/z sample/cu-1, @1.1", "> USES_CATALYST sample/cu-1 @1.1"])
def test_an_id_before_a_comma_or_stop_gets_its_new_id_too(short, line):
    have = 'sample/cu-1 CatalystSample @1.1 | name="copper foil"'
    said = 'sample/cu-1 CatalystSample @1.1 | name="silver mesh"\ntest/z CatalyticTest @1.1 | name="run z"; test_kind=activity\n' + line
    assert linked_lines(short.mend(short.next_stretch(have, said))) == ["L USES_CATALYST test/z sample/cu-1-2"]


def test_links_under_a_renamed_heading_are_of_its_records(short):
    have = ('sample/{a,b}-300 CatalystSample @1.1 | name="{copper foil,zinc foil}"\n'
            'test/{a,b}-300 CatalyticTest @1.1 | name="{copper run,zinc run}"; test_kind=activity')
    said = ('sample/{a,b}-300 CatalystSample @1.1 | name="{silver mesh,gold mesh}"\n'
            'test/{a,b}-300 CatalyticTest @1.1 | name="{silver trial,gold trial}"; test_kind=activity\n'
            'test/x CatalyticTest @1.1 | name="other"; test_kind=activity\nUSE test/{a,b}-300\n> USES_CATALYST sample/{a,b}-300 @1.1')
    assert linked_lines(short.mend(short.next_stretch(have, said))) == [
        "L USES_CATALYST test/a-300-2 sample/a-300-2", "L USES_CATALYST test/b-300-2 sample/b-300-2"]


@pytest.mark.parametrize("line", ["USE test/{cu-1,cu-2", "USE test/{cu-{1,9}}", "USE test/-", "USE test/."])
def test_a_heading_that_is_no_id_stops_nothing(short, line):
    got = short.mend(short.next_stretch(TWO, 'sample/new CatalystSample @1.1 | name="silver mesh"\n' + line + "\n> USES_CATALYST sample/new @1.1"))
    assert "sample/new CatalystSample" in got and not linked_lines(got)


@pytest.mark.parametrize("line", ["L USES_CATALYST test/cu-1 sample/cu-1,cu-2 @1.1", "USE test/cu-1\n> USES_CATALYST sample/cu-1,cu-2 @1.1",
                                  "USE test/cu-1\n> USES_CATALYST sample/cu-1, cu-2 @1.1"])
def test_a_list_that_gives_its_kind_once_is_all_linked(short, line):
    assert linked_lines(short.mend(short.tidy(TWO + "\n" + line))) == ["L USES_CATALYST test/cu-1 sample/cu-1", "L USES_CATALYST test/cu-1 sample/cu-2"]
    assert linked_lines(short.mend(short.next_stretch(TWO, line))) == ["L USES_CATALYST test/cu-1 sample/cu-1", "L USES_CATALYST test/cu-1 sample/cu-2"]


def test_an_id_with_two_slashes_is_one_id_in_records_links_and_claims(short):
    claim = next(sid for sid, f in short.ids.items() if f["type"] == "claim")
    text = ('sample/cu-{1..2}/foil CatalystSample @1.1 | name="Cu-{1}/foil"\ntest/cpe/cu-{1..2} CatalyticTest @1.1 | name="run {1}"; test_kind=activity\n'
            f'> USES_CATALYST sample/cu-{{1..2}}/foil @1.1\nCLAIM {claim} finding test/cpe/cu-1')
    got = short.mend(short.claims(short.tidy(text)))
    assert linked_lines(got) == ["L USES_CATALYST test/cpe-cu-1 sample/cu-1-foil", "L USES_CATALYST test/cpe-cu-2 sample/cu-2-foil",
                                 "L SUPPORTS test/cpe-cu-1 claim/c1"]
    assert 'name="Cu-1/foil"' in got.replace("{1}", "1")


@pytest.mark.parametrize("lines", ["> USES_CATALYST test/cu-1 sample/cu-1 @1.1\n> USES_CATALYST test/cu-2 sample/cu-2 @1.1",
                                   "< USES_CATALYST test/cu-1 sample/cu-1 @1.1\n< USES_CATALYST test/cu-2 sample/cu-2 @1.1"])
def test_a_link_that_names_one_record_of_its_heading_is_of_that_one(short, lines):
    got = short.mend(short.next_stretch(TWO, "USE test/{cu-1,cu-2}\n" + lines))
    assert linked_lines(got) == ["L USES_CATALYST test/cu-1 sample/cu-1", "L USES_CATALYST test/cu-2 sample/cu-2"]


def test_a_name_after_a_comma_keeps_its_own_kind(short):
    have = TWO + '\nspecies/co ChemicalSpecies @1.1 | name="CO"\nsample/co CatalystSample @1.1 | name="cobalt foil"'
    said = 'probe/p Characterization @1.1 | name="TPD"\n> EXAMINES species/co, CO @1.1\n> CHARACTERIZES sample/cu-1, CO @1.1'
    assert "L CHARACTERIZES probe/p sample/co" not in linked_lines(short.mend(short.next_stretch(have, said)))


@pytest.mark.parametrize("text, ids", [
    ("supports=test/cu-1,test/cu-2", ["test/cu-1", "test/cu-2"]), ("supported by:test/cu-1", ["test/cu-1"]), ("[test/cu-1, test/cu-2]", ["test/cu-1", "test/cu-2"]),
    ("<test/cu-1>", ["test/cu-1"]), ("test/cu-1->sample/cu-1", ["test/cu-1", "sample/cu-1"]), ("test/cu-1+test/cu-2", ["test/cu-1", "test/cu-2"]),
    ("test/cu-1 and cu-2", ["test/cu-1", "test/cu-2"]), ("test/cu-1, finding", ["test/cu-1"]), ("test/a, and test/b", ["test/a", "test/b"]),
    ("species/ag+ species/co2-, species/{h2,co}.", ["species/ag+", "species/co2-", "species/{h2,co}"]), ("sample/a CO", ["sample/a"]),
    ("(test/cu-1), (test/a,test/b)", ["test/cu-1", "test/a", "test/b"]), ("sample/cu(111) species/co*", ["sample/cu(111)", "species/co*"])])
def test_the_ids_of_a_line_are_read_without_the_marks_around_them(text, ids):
    assert factgraph.refs(text) == ids


@pytest.mark.parametrize("tail", ["@1.2 (Fig. 2)", "@1.2, Fig. 2", '@1.2 | note="x"', "@1.2.", "(@1.2)"])
@pytest.mark.parametrize("stretch", [True, False])
def test_a_citation_with_words_after_it_stays(short, tail, stretch):
    line = f"L USES_CATALYST test/cu-1 sample/cu-1 {tail}"
    got = short.mend(short.next_stretch(TWO, line) if stretch else TWO + "\n" + line)
    assert got.splitlines()[-1] == "L USES_CATALYST test/cu-1 sample/cu-1 @1.2"


def test_each_target_may_have_its_own_citation(short):
    got = short.mend(short.next_stretch(TWO, "USE test/cu-1\n> USES_CATALYST sample/cu-1 @1.2, sample/cu-2 @1.2"))
    assert got.splitlines()[-2:] == ["L USES_CATALYST test/cu-1 sample/cu-1 @1.2", "L USES_CATALYST test/cu-1 sample/cu-2 @1.2"]


@pytest.mark.parametrize("line, n, listed", [
    ("> USES_CATALYST sample/{cu-1,cu-2}, and sample/cu-3", 3, False), ("> USES_CATALYST sample/cu-1, cu-2 and cu-3", 3, False),
    ("> USES_CATALYST sample/cu-1, CO", 1, True), ("L USES_CATALYST test/z sample/cu-1, Nobody", 1, True),
    ("L USES_CATALYST test/z sample/cu(111)", 0, True), ("L USES_CATALYST test/z->sample/cu-1", 1, False), ("> USES_CATALYST sample/cu-1 | @1.2", 1, False)])
@pytest.mark.parametrize("stretch", [True, False])
def test_every_item_of_a_link_is_linked_or_listed(short, line, n, listed, stretch):
    short.dropped = []
    have = ('sample/{cu,cu-1,cu-2,cu-3} CatalystSample @1.1 | name="{Cu,Cu one,Cu two,Cu three}"\n'
            'test/z CatalyticTest @1.1 | name="run"; test_kind=activity')
    line += "" if "@" in line else " @1.2"
    got = short.mend(short.next_stretch(have, "USE test/z\n" + line) if stretch else short.tidy(have + "\n" + line))
    links = [x for x in got.splitlines() if x.startswith("L ")]
    assert len(links) == n and all(x.endswith(" @1.2") and not x.startswith("L USES_CATALYST test/z sample/cu @") for x in links)
    assert bool(short.dropped) is listed


@pytest.mark.parametrize("said, kept, left", [
    ("prep/x Preparation @1.1 | preparation_methods=list(coating)", "preparation_methods=[coating]", 0),
    ("prep/x Preparation @1.1 | preparation_methods=coating", "preparation_methods=[coating]", 0),
    ('prep/x Preparation @1.1 | preparation_methods="spray_drying,coating"', "preparation_methods=[spray_drying, coating]", 0),
    ('prep/x Preparation @1.1 | preparation_methods=["coating", "coating"]', "preparation_methods=[coating]", 0),
    ("prep/x Preparation @1.1 | preparation_methods=[Sol-gel, spray drying]", "preparation_methods=[sol_gel, spray_drying]", 0),
    ("prep/x Preparation @1.1 | preparation_methods=sol_gel and coating", "preparation_methods=[sol_gel, coating]", 0),
    ('prep/x Preparation @1.1 | preparation_methods=coating | name="ink"', 'preparation_methods=[coating]; name="ink"', 0),
    ("test/x CatalyticTest @1.1 | driving_forces=list(electro)", "driving_forces=[electro]", 0),
    ("test/x CatalyticTest @1.1 | driving_forces=[magic]", "driving_forces=[other]", 1),
    ("state/x CatalystState @1.1 | exposed_facets=list(111, 100)", 'exposed_facets=["111", "100"]', 0),
    ('sp/x ChemicalSpecies @1.1 | name="CO"; properties={"role": "intermediate"}', 'name="CO"', 1),
    ('sp/x ChemicalSpecies @1.1 | name="CO"; properties={"t": {"value": 1, "unit": "K"}}', 'name="CO"', 1),
    ('feed/x Feed @1.1 | name="CO2"; ratios={CO2: 1, H2: 3}', 'name="CO2"', 1),
    ('sp/x ChemicalSpecies @1.1 | name="a | b; c"', 'name="a | b; c"', 0),
])
def test_a_list_or_named_values_are_written_as_the_schema_takes_them(short, said, kept, left):
    """A list keeps its allowed words however it was written; what the lines cannot hold is left out, and listed."""
    assert short.enums(said) == f"{said.split(' | ')[0]} | {kept}"
    assert len(short.dropped) == left


@pytest.mark.parametrize("said, technique", [
    ('char/x Characterization @1.1 | name="water ATR-SEIRAS"', ['"water ATR-SEIRAS"']),
    ('char/x Characterization @1.1 | name = "Cu XPS"', ['"Cu XPS"']),
    ('char/x Characterization @1.1 | name="Cu surface"; technique = XPS', ["XPS"]),
    ('char/x Characterization @1.1 | name="Cu surface"\nchar/x Characterization @1.2 | technique=XPS', ["XPS"]),
    ('char/{a,b} Characterization @1.2 | name="{XPS,XRD} of Cu"', ['"XPS of Cu"', '"XRD of Cu"']),
    ("char/x Characterization @1.1", ['"not stated"']),
])
def test_a_characterization_without_a_technique_takes_it_from_its_name(short, said, technique):
    got = short.mend(short.name_runs(short.tidy(said)))
    assert re.findall(r'technique\s*=\s*("[^"]*"|[^\s;]+)', got) == technique


@pytest.mark.parametrize("records, target, linked", [
    (['sample/cu+zno/al2o3 CatalystSample @1.1 | name="a"', 'sample/cu CatalystSample @1.1 | name="b"'], "sample/cu+zno/al2o3", "sample/cu+zno-al2o3"),
    (['Cu and n-doped carbon CatalystSample @1.1 | name="a"', 'Cu CatalystSample @1.1 | name="b"'], "Cu and n-doped carbon", "catalyst-sample/cu-and-n-doped-carbon"),
])
def test_a_link_finds_the_record_whose_id_or_name_holds_a_separator(short, records, target, linked):
    got = short.mend(short.tidy("\n".join([*records, 'test/z CatalyticTest @1.1 | name="r"; test_kind=activity', f"> USES_CATALYST {target} @1.2"])))
    assert got.splitlines()[-1] == f"L USES_CATALYST test/z {linked} @1.2"
