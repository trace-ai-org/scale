"""fixgraph.py: each repair on a small hand-made document with the check's own messages, and one folder run through
`scale source check`.

    python -m pytest tools/tests/test_fixgraph.py

SCALE_CMD overrides the scale command (default: this Python's `-m scale.cli --repo <checkout>`).
"""
import importlib.util
import json
import os
import shlex
import subprocess
import sys

import pytest

from conftest import REPO

SCRIPT = REPO / "skills" / "curate-corpus" / "scripts" / "fixgraph.py"
SCALE = os.environ.get("SCALE_CMD") or f"{shlex.quote(sys.executable)} -m scale.cli --repo {shlex.quote(str(REPO))}"
ALLOWED = "['not_stated_in_source', 'not_curated', 'ambiguous_in_source', 'withheld', 'not_extractable']"


def _module():
    spec = importlib.util.spec_from_file_location("fixgraph", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


fixgraph = _module()


def node(rid, label, **props):
    return {"id": rid, "label": label, "props": props}


def err(rid, message):
    return {"record": rid, "message": message}


def test_two_values_under_one_id_each_get_their_own():
    doc = {"nodes": [node("t", "CatalyticTest", result_values=[
        {"id": "fe_co", "status": "present", "value": 61, "unit": "%"},
        {"id": "fe_co", "status": "present", "value": 12, "unit": "%"},
        {"id": "fe_co_2", "status": "present", "value": 3, "unit": "%"}])], "links": []}
    fixes = fixgraph.repair(doc, [err("t", "id 'fe_co' names 2 values of the record (result_values.fe_co, "
                                          "result_values.fe_co): an id names one value")])
    assert [v["id"] for v in doc["nodes"][0]["props"]["result_values"]] == ["fe_co", "fe_co_3", "fe_co_2"]
    assert [v["value"] for v in doc["nodes"][0]["props"]["result_values"]] == [61, 12, 3]   # the numbers stay
    assert len(fixes) == 1


def test_a_link_joining_a_record_to_itself_is_dropped():
    doc = {"nodes": [node("a", "Catalyst")], "links": [
        {"id": "l1", "type": "VARIANT_OF", "source": "a", "target": "a", "props": {}},
        {"id": "l2", "type": "VARIANT_OF", "source": "a", "target": "b", "props": {}}]}
    fixgraph.repair(doc, [err("l1", "a VARIANT_OF link joins a record to itself")])
    assert [x["id"] for x in doc["links"]] == ["l2"]


def test_a_property_the_label_fixes_takes_the_labels_value():
    doc = {"nodes": [node("s", "XRD", technique="xps")], "links": []}
    fixgraph.repair(doc, [err("s", "XRD fixes technique = 'xrd'; got 'xps'")])
    assert doc["nodes"][0]["props"]["technique"] == "xrd"


def test_an_enum_given_as_a_value_object_becomes_its_word_only_when_allowed():
    doc = {"nodes": [node("c", "Catalyst", catalyst_family={"status": "present", "text_value": "mixed oxide"},
                          morphology=[{"status": "present", "text_value": "rod, sheet"}, "sphere"]),
                     node("d", "Catalyst", catalyst_family={"status": "present", "text_value": "zeolite-like"})],
           "links": []}
    fixgraph.repair(doc, [
        err("c", "catalyst_family: {'status': 'present', 'text_value': 'mixed oxide'} is not one of "
                 "['metal', 'mixed_oxide', 'other']"),
        err("c", "morphology[0]: {'status': 'present', 'text_value': 'rod, sheet'} is not one of "
                 "['rod', 'sheet', 'sphere']"),
        err("d", "catalyst_family: {'status': 'present', 'text_value': 'zeolite-like'} is not one of "
                 "['metal', 'mixed_oxide', 'other']")])
    c, d = doc["nodes"]
    assert c["props"]["catalyst_family"] == "mixed_oxide"
    assert c["props"]["morphology"] == ["rod", "sheet", "sphere"]
    assert d["props"]["catalyst_family"] == {"status": "present", "text_value": "zeolite-like"}   # no guess at other


def test_a_number_written_as_text_or_a_whole_float_becomes_the_number_and_nothing_else_does():
    doc = {"nodes": [node("p", "ProcedureStep", order=3.0, replicates={"status": "present", "value": 4},
                          cycles="ten", temperature_k="573.5")], "links": []}
    fixgraph.repair(doc, [err("p", "order: expected an integer"), err("p", "replicates: expected an integer"),
                          err("p", "cycles: expected an integer"), err("p", "temperature_k: expected a number")])
    props = doc["nodes"][0]["props"]
    assert (props["order"], props["replicates"], props["cycles"], props["temperature_k"]) == (3, 4, "ten", 573.5)
    assert isinstance(props["order"], int)


def test_a_missing_reason_off_the_enum_is_not_stated_in_source_with_the_text_in_the_note():
    link = {"id": "l1", "type": "HAS_COMPONENT", "source": "c", "target": "m",
            "props": {"fraction": {"status": "not_reported", "missing_reason": "mol %"}}}
    doc = {"nodes": [], "links": [link]}
    fixgraph.repair(doc, [err("l1", f"fraction.missing_reason: 'mol %' is not one of {ALLOWED}")])
    assert link["props"]["fraction"] == {"status": "not_reported", "missing_reason": "not_stated_in_source",
                                         "note": "missing reason given as 'mol %'"}


def test_a_bare_word_in_a_list_of_values_and_an_undeclared_property_move_to_unmodeled():
    doc = {"nodes": [node("t", "CatalyticTest", result_values=[{"id": "x", "status": "present", "value": 1},
                                                                "stable for 10 h"], colour="black")], "links": []}
    fixgraph.repair(doc, [err("t", "result_values[1]: expected an object"),
                          err("t", "property 'colour' is not declared for this type")])
    props = doc["nodes"][0]["props"]
    assert props["result_values"] == [{"id": "x", "status": "present", "value": 1}]
    assert props["unmodeled"] == ["result_values: stable for 10 h", "colour: black"]
    assert "colour" not in props


def test_an_error_without_a_rule_is_left_alone():
    doc = {"nodes": [node("t", "CatalyticTest", note="x")], "links": []}
    before = json.dumps(doc)
    assert fixgraph.repair(doc, [err("t", "missing required property 'reaction'"),
                                 err("nope", "a VARIANT_OF link joins a record to itself")]) == []
    assert json.dumps(doc) == before


def test_a_folder_is_checked_repaired_and_checked_again(tmp_path):
    fitz = pytest.importorskip("fitz")
    pdf = tmp_path / "p.pdf"
    d = fitz.open()
    d.new_page().insert_text((72, 72), "The catalysts were prepared from the oxides of copper and zinc.")
    d.save(str(pdf))
    folder = tmp_path / "w"
    r = subprocess.run([*shlex.split(SCALE), "source", "start", "--pdf", str(pdf), "--out", str(folder)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-800:]
    graph = next(folder.glob("*.graph.json"))
    doc = json.loads(graph.read_text())
    src = next(n["id"] for n in doc["nodes"] if n["label"] == "Source")
    base = src.rsplit("/source/", 1)[0] + "/" + src.rsplit("/", 1)[1]
    ev = [{"id": "e1", "kind": "text", "locator": "p. 1", "source": src,
           "quote": "The catalysts were prepared from the oxides of copper and zinc."}]
    cat, cu = f"{base}/catalyst/cu-zno", f"{base}/material/cu"
    doc["nodes"] += [node(cat, "Catalyst", name="cu zno", evidence=ev, colour="black"),
                     node(cu, "Material", name="copper", evidence=ev)]
    doc["links"] += [{"id": f"{base}/link/1", "type": "HAS_COMPONENT", "source": cat, "target": cu,
                      "props": {"evidence": ev, "role": "active_component",
                                "fraction": {"status": "not_reported", "missing_reason": "mol %"}}}]
    doc["links"] += [{"id": f"{base}/link/{k + 2}", "type": "REPORTED_IN", "source": x, "target": src, "props": {}}
                     for k, x in enumerate((cat, cu))]
    graph.write_text(json.dumps(doc))
    r = subprocess.run([sys.executable, "-I", str(SCRIPT), str(folder), "--scale", SCALE], capture_output=True,
                       text=True)
    out = json.loads(r.stdout)
    assert out["errors_before"] == 2 and out["errors_after"] == 0 and out["ok"], out
    assert r.returncode == 0
    log = json.loads((folder / "work" / "fixgraph.json").read_text())
    assert len(log[0]["fixes"]) == 2
