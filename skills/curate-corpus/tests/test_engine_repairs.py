"""The engine's mechanical repairs, offline (no endpoint): code the model writes and rows a figure reader writes are
repaired the same way every time, so each repair is checked here on a small case.

Run from a checkout of trace-ai-org/scale with the package installed (pip install -e ".[pdf]"):
    python -m pytest skills/curate-corpus/tests/test_engine_repairs.py
SCALE_CMD overrides the scale command (default: this Python's `-m scale.cli --repo <checkout>`).
"""
import ast
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
ENGINE = SCRIPTS / "engine"
REPO = HERE.parents[2]
SCALE = os.environ.get("SCALE_CMD") or f"{shlex.quote(sys.executable)} -m scale.cli --repo {shlex.quote(str(REPO))}"
os.environ.setdefault("SCALE_CMD", SCALE)            # the engine's modules call scale through this
sys.path.insert(0, str(ENGINE))

import api as api_mod  # noqa: E402
import curate  # noqa: E402
import dsl  # noqa: E402
import fixgraph  # noqa: E402
import textidx  # noqa: E402


# ------------------------------------------------------------------ code the model writes
def test_kw_last_moves_positional_arguments_before_keyword_ones():
    bad = 'L("TESTS", "test/a", "claim/b", outcome="supports", "4.8")\n'
    with pytest.raises(SyntaxError):
        ast.parse(bad)
    fixed = curate.kw_last(bad)
    call = ast.parse(fixed).body[0].value
    assert [a.value for a in call.args] == ["TESTS", "test/a", "claim/b", "4.8"]        # own order kept
    assert [(k.arg, k.value.value) for k in call.keywords] == [("outcome", "supports")]


def test_kw_last_respects_nested_calls_strings_and_leaves_good_code_alone():
    bad = 'N("test/a", "CatalyticTest", name=f(x, "a, b"), V(1, "V", "2.1"), conditions={"k": V(2, "V", "2.1")})\n'
    call = ast.parse(curate.kw_last(bad)).body[0].value
    assert ast.unparse(call.args[2]) == "V(1, 'V', '2.1')"
    assert [k.arg for k in call.keywords] == ["name", "conditions"]
    assert ast.unparse(call.keywords[0].value) == "f(x, 'a, b')"
    good = 'L("TESTS", "test/a", "claim/b", "4.8", outcome="supports")\nx = [1, 2]\n'
    assert curate.kw_last(good) == good


# ------------------------------------------------------------------ rows a figure reader writes
def test_fe_to_ca_moves_fe_rows_read_on_an_lsv_record_to_the_ca_record_of_their_potential():
    rows = "\n".join([
        'panel 5b axes="x: E (V vs RHE); y: FE (%)"',
        "defaults prop=faradaic_efficiency unit=%",
        "test/lsv-cupd x=-0.2 y=31.5",
        "test/lsv-cupd x=-0.5 y=92.5",
        "test/lsv-cupd x=-0.5 y=-12.0 prop=current_density unit=mA cm-2 var=var/current",
        'panel 5c axes="x: time (h); y: FE (%)"',
        "test/lsv-cupd x=2 y=90.1",
    ])
    out, n = curate.fe_to_ca(rows)
    lines = out.splitlines()
    assert n == 2
    assert lines[2].startswith("test/ca-cupd-m0p2 ") and lines[3].startswith("test/ca-cupd-m0p5 ")
    assert lines[4].startswith("test/lsv-cupd ")                 # a current stays on the sweep
    assert lines[6].startswith("test/lsv-cupd ")                 # x is not a potential: left as written


# ------------------------------------------------------------------ the line format sections write, compiled
def _code(text, **kw):
    code, problems = dsl.to_code(text, **kw)[:2]
    assert not problems, problems
    return code.splitlines()


def test_dsl_records_values_and_links_compile_to_build_calls():
    lines = _code("test/ca-1 CatalyticTest @3.2 | test_kind=activity\n"
                  ".faradaic_efficiency[fe_co] = 86 % @3.4 | target=species/co\n"
                  "> TESTS sample/cu @3.2", lists={"faradaic_efficiency"})
    assert lines[0].startswith("N('test/ca-1', 'CatalyticTest', '3.2'") and "test_kind='activity'" in lines[0]
    assert lines[1].startswith("ADD('test/ca-1', 'faradaic_efficiency', V(86")
    assert "id='fe_co'" in lines[1]
    assert lines[2].startswith("L('TESTS', 'test/ca-1', 'sample/cu', '3.2'")


def test_dsl_pairs_a_brace_expanded_link_target_with_its_records_in_order():
    lines = _code("test/lsv-{a,b,c} CatalyticTest @1.1\n> IN_ELECTROLYTE electrolyte/x-{a,b,c} @1.2")
    links = [x for x in "; ".join(lines).split("; ") if x.startswith("L(")]
    assert links == [f"L('IN_ELECTROLYTE', 'test/lsv-{k}', 'electrolyte/x-{k}', '1.2')" for k in "abc"]


def test_dsl_a_list_of_enum_words_is_a_plain_list_not_a_text_value():
    lines = _code("state/s CatalystState @1.3\n.particle_shape = [irregular, rod] @1.3\n"
                  "state/t CatalystState @1.3\n.particle_shape = plate",
                  lists={"particle_shape"}, plain_lists={"particle_shape"})
    assert "ADD('state/s', 'particle_shape', 'irregular', 'rod')" in lines
    assert "ADD('state/t', 'particle_shape', 'plate')" in lines


def test_dsl_a_line_it_cannot_read_is_reported_not_dropped():
    problems = dsl.to_code("test/a CatalyticTest @1.1\nthis is not a line of the format")[1]
    assert problems


# ------------------------------------------------------------------ powers of ten, ranges, compositions
def test_a_power_of_ten_in_a_unit_or_a_column_header_scales_the_printed_number():
    assert api_mod.unit_power("10-5 mA/cm2") == (1e-05, "mA/cm2")
    assert api_mod.unit_power("×10^3 s-1") == (1000.0, "s-1")
    assert api_mod.unit_power("mA cm-2") == (1, "mA cm-2")
    assert textidx._power("i0 (*10-5 mA/cm2)") == 1e-05 and textidx.header_unit("i0 (*10-5 mA/cm2)") == "mA/cm2"
    assert textidx._power("σ2×103 (Å2)") == 1e-03 and textidx.header_unit("FE (%)") == "%"
    assert textidx._power("FE (%)") == 1


def test_a_two_part_composition_is_not_read_as_a_range():
    s = "The feed was Ar/CO2 at 92–8% v/v and the loading 25–28 wt%."
    assert textidx.range_at(s, s.index("92")) is None and textidx.range_at(s, s.index("8%")) is None
    assert textidx.range_at(s, s.index("25")) == (25.0, 28.0)


# ------------------------------------------------------------------ the check's errors fixed by code
def test_fixgraph_drops_a_link_that_joins_a_record_to_itself(tmp_path):
    g = {"nodes": [{"id": "ex:pub/x/sample/a", "label": "CatalystSample", "props": {}},
                   {"id": "ex:pub/x/sample/b", "label": "CatalystSample", "props": {}}],
         "links": [{"id": "ex:pub/x/l1", "type": "VARIANT_OF", "source": "ex:pub/x/sample/a", "target": "ex:pub/x/sample/a"},
                   {"id": "ex:pub/x/l2", "type": "VARIANT_OF", "source": "ex:pub/x/sample/a", "target": "ex:pub/x/sample/b"}]}
    gpath = tmp_path / "x.graph.json"
    gpath.write_text(json.dumps(g))
    fixes = fixgraph.fix(gpath, [{"record": "ex:pub/x/l1", "message": "a VARIANT_OF link joins a record to itself"}])
    assert len(fixes) == 1
    assert [x["id"] for x in json.loads(gpath.read_text())["links"]] == ["ex:pub/x/l2"]


def test_fixgraph_makes_the_record_of_a_species_a_value_names_with_the_values_evidence(tmp_path):
    ev = [{"id": "e1", "kind": "text", "quote": "a"}, {"id": "e2", "kind": "figure", "quote": "Fig. 1 b"}]
    g = {"nodes": [{"id": "ex:pub/x/comp/a", "label": "Computation",
                    "props": {"evidence": ev, "result_values": [{"value": -2.5, "unit": "eV", "evidence_ids": ["e2"],
                                                                 "target": "ex:pub/x/species/nh2oh"}]}}],
         "links": []}
    gpath = tmp_path / "x.graph.json"
    gpath.write_text(json.dumps(g))
    msg = "result_values[0].target: reference 'ex:pub/x/species/nh2oh' does not resolve"
    assert len(fixgraph.fix(gpath, [{"record": "ex:pub/x/comp/a", "message": msg}])) == 1
    sp = next(n for n in json.loads(gpath.read_text())["nodes"] if n["id"] == "ex:pub/x/species/nh2oh")
    assert sp["label"] == "ChemicalSpecies" and sp["props"]["name"] == "nh2oh"
    assert [(e["id"], e["quote"]) for e in sp["props"]["evidence"]] == [("e1", "Fig. 1 b")]


def test_fixgraph_gives_each_of_two_values_under_one_id_its_own_id(tmp_path):
    v = lambda x: {"status": "present", "id": "j", "value": x, "unit": "mA cm-2", "evidence_ids": ["e1"]}
    g = {"nodes": [{"id": "ex:pub/x/test/a", "label": "CatalyticTest",
                    "props": {"conditions": {"current_density_4": v(100), "current_density_5": v(200)}}}], "links": []}
    gpath = tmp_path / "x.graph.json"
    gpath.write_text(json.dumps(g))
    msg = ("id 'j' names 2 values of the record (conditions.current_density_4, conditions.current_density_5): "
           "an id names one value")
    assert len(fixgraph.fix(gpath, [{"record": "ex:pub/x/test/a", "message": msg}])) == 1
    cond = json.loads(gpath.read_text())["nodes"][0]["props"]["conditions"]
    assert [cond[k]["id"] for k in ("current_density_4", "current_density_5")] == ["j", "j_2"]


def test_fixgraph_turns_enum_words_stored_as_a_text_value_into_the_words(tmp_path):
    g = {"nodes": [{"id": "ex:pub/x/state/a", "label": "CatalystState", "props": {"particle_shape": [
        {"status": "present", "evidence_ids": ["e2"], "text_value": "[irregular, rod]"}]}}], "links": []}
    gpath = tmp_path / "x.graph.json"
    gpath.write_text(json.dumps(g))
    msg = ("particle_shape[0]: {'status': 'present', 'evidence_ids': ['e2'], 'text_value': '[irregular, rod]'} "
           "is not one of ['sphere', 'rod', 'irregular', 'other', 'not_reported']")
    assert len(fixgraph.fix(gpath, [{"record": "ex:pub/x/state/a", "message": msg}])) == 1
    assert json.loads(gpath.read_text())["nodes"][0]["props"]["particle_shape"] == ["irregular", "rod"]


def test_fixgraph_moves_a_percent_efficiency_out_of_energy_yield_to_the_results(tmp_path):
    ee = {"status": "present", "id": "ee", "value": 10.2, "unit": "%", "evidence_ids": ["e1"]}
    g = {"nodes": [{"id": "ex:pub/x/test/a", "label": "CatalyticTest", "props": {"energy_yield": [ee]}}], "links": []}
    gpath = tmp_path / "x.graph.json"
    gpath.write_text(json.dumps(g))
    msg = ("energy_yield.ee: unit '%' is dimensionless (1), not a dimension of energy_yield (mass_per_energy "
           "(L-2 T2)): the energy_yield contract")
    assert len(fixgraph.fix(gpath, [{"record": "ex:pub/x/test/a", "message": msg}])) == 1
    props = json.loads(gpath.read_text())["nodes"][0]["props"]
    assert "energy_yield" not in props and props["result_values"][0]["value"] == 10.2
    assert "recorded as energy_yield" in props["result_values"][0]["note"]


# ------------------------------------------------------------------ the build API, on a prepared source
@pytest.fixture(scope="module")
def api(tmp_path_factory):
    """An Api over a prepared one-source folder: page 1 and page 2 hold one sentence each ('1.1', '2.1')."""
    fitz = pytest.importorskip("fitz")              # the [pdf] extra makes the source's PDF
    t = tmp_path_factory.mktemp("engine")
    (t / "files").mkdir()
    doc = fitz.open()
    for text in ("Cu foil reduces CO2 to formate at -0.9 V vs RHE.", "The Faradaic efficiency to formate was 61 %."):
        doc.new_page().insert_text((72, 72), text)
    doc.save(str(t / "files" / "7.pdf"))
    (t / "corpus").mkdir()
    (t / "corpus" / "sources.json").write_text(json.dumps({
        "corpus": "a test corpus", "frozen_at": "2026-10-19", "counts": {"in_scope": 1}, "included_status": "in_scope",
        "sources": [{"slug": "7", "status": "in_scope", "source_id": 7, "title": "Formate on Cu", "year": 2025,
                     "pdf": "../files/7.pdf", "licence": "cc-by"}]}), encoding="utf-8")
    r = subprocess.run([sys.executable, "-I", str(SCRIPTS / "curate_run.py"), "prepare", "--corpus",
                        str(t / "corpus" / "sources.json"), "--run", str(t / "run"), "--scale", SCALE,
                        "--curator", "opus", "--reviewer", "sonnet"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-800:]
    import cur
    f = t / "run" / "sources" / "7"
    d = cur.Doc(str(f))
    ix = textidx.Index(next((f / "work" / "texts").glob("*.txt")))
    assert ix.sent == {"1.1": "Cu foil reduces CO2 to formate at -0.9 V vs RHE.",
                       "2.1": "The Faradaic efficiency to formate was 61 %."}
    a = api_mod.Api(d, ix)
    return a, a.namespace()


def _evidence_ids(rec):
    return {e["id"] for e in rec["props"].get("evidence", [])}


def test_a_value_given_to_two_records_gets_each_records_own_evidence_id(api):
    a, ns = api
    cond = {"potential": ns["V"](-0.9, "V vs RHE", "1.1")}               # one dict, two records
    ns["N"]("test/dc-a", "CatalyticTest", "2.1", test_kind="activity", conditions=cond)
    ns["N"]("test/dc-b", "CatalyticTest", "1.1", test_kind="activity", conditions=cond)
    for rid in ("test/dc-a", "test/dc-b"):
        rec = a.d.nodes[a.d.rid(rid)]
        ids = rec["props"]["conditions"]["potential"]["evidence_ids"]
        assert ids and set(ids) <= _evidence_ids(rec)
    assert "evidence_ids" not in cond["potential"]                      # the caller's dict is not changed


def test_set_and_add_copy_a_shared_value(api):
    a, ns = api
    ns["N"]("test/sa-a", "CatalyticTest", "2.1", test_kind="activity")
    ns["N"]("test/sa-b", "CatalyticTest", "1.1", test_kind="activity")
    v = ns["V"](-0.9, "V vs RHE", "1.1")
    ns["SET"]("test/sa-a", "electrode_potential", v)
    ns["SET"]("test/sa-b", "electrode_potential", v)
    for rid in ("test/sa-a", "test/sa-b"):
        rec = a.d.nodes[a.d.rid(rid)]
        assert set(rec["props"]["electrode_potential"]["evidence_ids"]) <= _evidence_ids(rec)


def test_a_short_text_not_in_the_paper_becomes_the_description_not_a_quote(api):
    a, ns = api
    ns["N"]("test/vb-a", "CatalyticTest", "1 M KOH electrolyte", "1.1", test_kind="activity")
    rec = a.d.nodes[a.d.rid("test/vb-a")]
    assert rec["props"]["description"] == "1 M KOH electrolyte"
    assert [e["quote"] for e in rec["props"]["evidence"]] == ["Cu foil reduces CO2 to formate at -0.9 V vs RHE."]
    assert "test/vb-a: positional text -> description" in a.fixes
    ns["N"]("test/vb-b", "CatalyticTest", "Cu foil", "2.1", test_kind="activity")         # verbatim: kept as a quote
    rec = a.d.nodes[a.d.rid("test/vb-b")]
    assert "description" not in rec["props"] and "Cu foil" in [e["quote"] for e in rec["props"]["evidence"]]


def test_a_value_whose_unit_carries_a_power_of_ten_is_the_printed_number_times_it(api):
    a, ns = api
    v = ns["V"](61, "10-3 A", "2.1")
    assert v["unit"] == "A" and abs(v["value"] - 0.061) < 1e-12 and v["as_reported"] == "61"


def test_two_lines_of_a_word_list_extend_it_as_words(api):
    a, ns = api
    ns["N"]("state/wl-a", "CatalystState", "1.1")
    code = dsl.to_code("USE state/wl-a\n.unmodeled = [first note]\n.unmodeled = [second note]",
                       lists={"unmodeled"}, plain_lists={"unmodeled"})[0]
    exec(code, ns)
    assert a.d.nodes[a.d.rid("state/wl-a")]["props"]["unmodeled"] == ["first note", "second note"]
