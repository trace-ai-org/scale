"""Graph computations with GRAPH (graph-runtime-sci, pinned exactly) on scale-catal documents: the pin, the projection
(types with their schema ancestors, link types with their specializations), witnesses mapped back to records with
their evidence, GRAPH's own status for what it does not provide, access, and determinism."""

import copy
import json
import re
from importlib.metadata import version

import pytest

from conftest import EXAMPLES, REPO
from scale import graphcompute, pgraph
from scale.api import ScaleToolkit
from scale.cli import main
from scale.util import load_doc

EXAMPLE = EXAMPLES / "scale-catal/example.json"
TEST = "ex:exmpl/thermo/test/zno-run-1"
SAMPLE = "ex:exmpl/thermo/catalyst-sample/zno-40cc"
CATALYST = "ex:exmpl/thermo/catalyst/zno"
REACTION = "ex:exmpl/thermo/reaction/meoh"
METHANOL = "ex:exmpl/thermo/species/meoh"
QUOTE = "a short verbatim excerpt (invented)"


def _doc() -> dict:
    """The worked example, with a quote on the test's evidence (as a curated document holds one)."""
    doc = copy.deepcopy(load_doc(EXAMPLE))
    node = next(n for n in doc["nodes"] if n["id"] == TEST)
    node["props"]["evidence"][0]["quote"] = QUOTE
    return doc


def _spec(doc: dict) -> dict:
    return pgraph.load_spec(pgraph.spec_for(REPO, doc["graph"]["schema_version"], None, doc))


def _every(doc: dict) -> list[list[str]]:
    return [[t, d] for t in sorted({e["type"] for e in doc["links"]}) for d in ("forward", "reverse")]


def _shortest(doc: dict, source: str, target: str) -> dict:
    scope = _every(doc)
    return {"sources": [source], "targets": [target], "scope": scope,
            "costs": {"by_relation": {t: 1 for t, _ in scope}}}


@pytest.fixture()
def tk(tmp_path):
    return ScaleToolkit(workspace=tmp_path / "ws", repo=REPO)


def test_graph_runtime_is_pinned_exactly_and_installed_at_that_version():
    text = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    deps = re.search(r"^dependencies = \[(.*?)\]", text, re.M | re.S).group(1)
    pins = re.findall(r'"graph-runtime-sci([^"]*)"', deps)
    assert pins == ["==0.2.0"], "graph-runtime-sci is a regular dependency pinned to exactly 0.2.0"
    assert graphcompute.PINNED == "0.2.0" == version("graph-runtime-sci")
    import graph_runtime
    assert graph_runtime.__version__ == graphcompute.PINNED and graph_runtime.CONTRACT == "graph-runtime/v0.2"


def test_the_projection_types_records_with_their_schema_ancestors_and_link_specializations():
    doc = _doc()
    spec = _spec(doc)
    prep = graphcompute.prepare(doc, spec)
    types = {n["id"]: n["types"] for n in prep.nodes}
    assert types[SAMPLE] == ["CatalystSample", "Sample", "ObjectOfStudy"]
    assert types[TEST][0] == "CatalyticTest" and "Experiment" in types[TEST]
    assert prep.type_parents["CatalystSample"] == ["Sample"] and prep.relation_parents["USES_CATALYST"] == ["EXAMINES"]
    assert prep.projection.node_count == len(doc["nodes"]) and prep.projection.edge_count == len(doc["links"])
    b = prep.projection.bindings
    from scale.passages import graph_sha256
    assert b["graph_sha256"] == graph_sha256(doc) and b["schema_version"] == doc["graph"]["schema_version"]
    assert b["spec_sha256"] == pgraph.spec_sha256(spec) and b["access"] == "public"
    # a type constraint on Sample matches the CatalystSample; a scope on EXAMINES follows USES_CATALYST and OF_REACTION
    res = graphcompute.compute(prep, "pattern", {"match": {"var": "x", "node_types": ["Sample"]}})
    assert [r["nodes"]["x"] for r in res["graph"]["answer"]["rows"]] == [SAMPLE]
    res = graphcompute.compute(prep, "reachability", {"sources": [TEST], "scope": [["EXAMINES", "forward"]]})
    assert {w["id"] for w in res["witnesses"] if w["record"] == "node"} == {TEST, SAMPLE, REACTION}
    assert {w["type"] for w in res["witnesses"] if w["record"] == "link"} == {"USES_CATALYST", "OF_REACTION"}


def test_a_shortest_path_names_real_records_with_their_evidence(tk):
    doc = _doc()
    res = tk.call("graph_compute", {"document": doc, "op": "shortest_path", "params": _shortest(doc, TEST, METHANOL)})
    assert res["status"] == "completed" and res["graph"]["answer"]["found"] and res["graph"]["answer"]["cost"] == 2
    assert res["verified"] == [] and res["access"]["level"] == "public"
    hops = res["graph"]["answer"]["witness"]["hops"]
    assert [h["edge"] for h in hops] == ["ex:exmpl/thermo/link/6", "ex:exmpl/thermo/link/9"]
    nodes = {n["id"]: n for n in doc["nodes"]}
    links = {e["id"]: e for e in doc["links"]}
    by_id = {w["id"]: w for w in res["witnesses"]}
    assert set(by_id) == {TEST, REACTION, METHANOL, "ex:exmpl/thermo/link/6", "ex:exmpl/thermo/link/9"}
    for rid, w in by_id.items():
        rec = nodes.get(rid) or links[rid]
        assert w.get("label", w.get("type")) == rec.get("label", rec.get("type"))
        assert w["name"] == rec["props"].get("name")
        assert w["evidence"] == [{k: it[k] for k in graphcompute.EVIDENCE_FIELDS if k in it}
                                 for it in rec["props"].get("evidence") or []]
    ev = by_id[TEST]["evidence"][0]
    assert ev["quote"] == QUOTE and ev["source"] == "ex:exmpl/thermo/source/invented-paper" and ev["locator"]
    link = by_id["ex:exmpl/thermo/link/6"]
    assert (link["source"], link["target"], link["type"]) == (TEST, REACTION, "OF_REACTION")


def test_an_operation_graph_does_not_provide_is_unsupported_with_its_message(tk):
    res = tk.call("graph_compute", {"document": _doc(), "op": "betweenness_centrality", "params": {}})
    assert "error" not in res and res["status"] == "unsupported" and res["witnesses"] == []
    err = res["graph"]["error"]
    assert err["code"] == "unsupported_operation"
    assert "'betweenness_centrality' is not part of graph-runtime/v0.2" in err["message"]
    # a malformed request is GRAPH's failed result; SCALE's own refusals are errors
    assert tk.call("graph_compute", {"document": _doc(), "op": "reachability", "params": {}})["status"] == "failed"
    assert "projection" in tk.call("graph_compute", {"document": _doc(), "op": "reachability",
                                                     "params": {"projection": "sha256:" + "0" * 64}})["error"]
    assert "one document" in tk.call("graph_compute", {"graphs": [{"alias": "a", "path": "x.json"}],
                                                       "op": "components"})["error"]


def test_a_record_hidden_by_access_never_appears(tk):
    doc = _doc()
    cat = next(n for n in doc["nodes"] if n["id"] == CATALYST)
    cat["props"]["stewardship"] = {"access": "institution", "contributed_by": ["ex:exmpl/org/example-lab"]}
    hidden_links = {e["id"] for e in doc["links"] if CATALYST in (e["source"], e["target"])}
    # the whole document: the catalyst is there, and the result goes only where the whole document may go
    whole = tk.call("graph_compute", {"document": doc, "op": "shortest_path", "params": _shortest(doc, SAMPLE, REACTION)})
    assert CATALYST in {w["id"] for w in whole["witnesses"]} and whole["access"]["level"] == "institution"
    assert any("Access institution" in x for x in whole["limitations"])
    # the public's view: no witness, answer, binding or count names the catalyst or its links
    for op, params in (("shortest_path", _shortest(doc, SAMPLE, REACTION)),
                       ("reachability", {"sources": [SAMPLE], "scope": _every(doc)}),
                       ("components", {"scope": _every(doc)}),
                       ("personalized_pagerank", {"sources": [SAMPLE], "scope": _every(doc)})):
        res = tk.call("graph_compute", {"document": doc, "op": op, "params": params, "viewer": []})
        assert res["status"] == "completed", res
        text = json.dumps(res)
        assert CATALYST not in text and not any(f'"{i}"' in text for i in hidden_links), op
        assert res["access"]["level"] == "public" and res["view"].startswith("viewer public on ")
    res = tk.call("graph_compute", {"document": doc, "op": "shortest_path", "params": _shortest(doc, SAMPLE, REACTION),
                                    "viewer": []})
    hops = res["graph"]["answer"]["witness"]["hops"]                    # around the catalyst, through the test
    assert [(h["from"], h["to"]) for h in hops] == [(SAMPLE, TEST), (TEST, REACTION)]
    # the institution sees it
    res = tk.call("graph_compute", {"document": doc, "op": "shortest_path", "params": _shortest(doc, SAMPLE, REACTION),
                                    "viewer": ["ex:exmpl/org/example-lab"]})
    assert CATALYST in {w["id"] for w in res["witnesses"]}


def test_the_same_input_gives_the_same_output(tk, tmp_path):
    doc = _doc()
    args = {"op": "shortest_path", "params": _shortest(doc, TEST, METHANOL)}
    path = tmp_path / "ws" / "example.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(doc), encoding="utf-8")
    first = tk.call("graph_compute", {"document": doc, **args})
    again = tk.call("graph_compute", {"document": doc, **args})          # from the cached projection
    other = ScaleToolkit(workspace=tmp_path / "ws", repo=REPO).call("graph_compute", {"path": "example.json", **args})
    cached = tk.call("graph_compute", {"path": "example.json", **args})
    tk.call("graph_compute", {"path": "example.json", **args})
    assert json.dumps(first, sort_keys=True) == json.dumps(again, sort_keys=True) == json.dumps(other, sort_keys=True) \
        == json.dumps(cached, sort_keys=True)
    assert first["graph"]["result_id"].startswith("sha256:")
    assert len(tk._load("example.json")["projections"]) == 1 and len(tk._projections) == 1
    # a changed document is a new projection, with a new identity
    doc["nodes"][0]["props"]["name"] = "Invented paper, revised"
    changed = tk.call("graph_compute", {"document": doc, **args})
    assert changed["projection"]["identity"] != first["projection"]["identity"]


def test_scale_graph_compute_on_the_command_line(tmp_path, capsys):
    doc = _doc()
    g = tmp_path / "g.json"
    g.write_text(json.dumps(doc), encoding="utf-8")
    params = json.dumps(_shortest(doc, TEST, METHANOL))
    assert main(["--repo", str(REPO), "graph", "compute", str(g), "--op", "shortest_path", "--params", params]) == 0
    res = json.loads(capsys.readouterr().out)
    assert res["status"] == "completed" and METHANOL in {w["id"] for w in res["witnesses"]}
    assert main(["--repo", str(REPO), "graph", "compute", str(g), "--op", "shortest_path", "--params", params,
                 "--format", "summary", "--public"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "completed" and out["witnesses"]["count"] == 5 and out["access"] == "public"
    assert main(["--repo", str(REPO), "graph", "compute", str(g), "--op", "no_such_op"]) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "unsupported"
    assert main(["--repo", str(REPO), "graph", "compute", "a.json", "--op", "components", "--graph", f"a={g}"]) != 0
    assert "runs on one graph" in capsys.readouterr().err


def test_witnesses_on_a_curated_graph_carry_the_evidence_it_holds():
    """Two sources of a curated graph kept as parts: a record's path to its source names records that exist, each with
    the evidence items the graph holds (its quotes withheld under the folder's rights, its locators kept)."""
    from scale import graphparts as gp
    folder = REPO / "graphs/methanol-synthesis-pre1966"
    parts = gp.read_parts(folder)
    doc = gp.build(gp.subset(parts, sorted(parts["sources"])[:2]))
    spec = _spec(doc)
    link = next(e for e in sorted(doc["links"], key=lambda e: e["id"]) if e["type"] == "REPORTED_IN")
    prep = graphcompute.prepare(doc, spec)
    res = graphcompute.compute(prep, "shortest_path", _shortest(doc, link["source"], link["target"]))
    assert res["status"] == "completed" and res["verified"] == [] and res["graph"]["answer"]["cost"] == 1
    nodes = {n["id"]: n for n in doc["nodes"]}
    named = {w["id"]: w for w in res["witnesses"] if w["record"] == "node"}
    assert set(named) == {link["source"], link["target"]}
    start = named[link["source"]]
    assert start["label"] == nodes[link["source"]]["label"] and start["evidence"]
    assert all(it["source"] == link["target"] and it["locator"] for it in start["evidence"])
