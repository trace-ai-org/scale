"""Several graphs of different versions and scopes into one graph kept as parts (scale graph harmonize;
tools/harmonize.py): each brought to one version, folded in source by source, a source held twice kept once, shared
records merged without a differing value written, and the result valid."""

import json

from conftest import REPO
from scale import graphparts, harmonize, pgraph
from scale.cli import main
from scale.util import load_doc

E = REPO / "domain/examples/scale-catal"
SYNTH = E / "synthesis-examples/synthesis-strategies.json"      # 0.7.6, six sources
ENERGIES = E / "computation-examples/computed-energies.json"     # 0.7.1, four sources, cross-source references
AREAS = E / "area-examples/catalysis-areas.json"                 # 0.7.1, four sources


def _ids(folder):
    return {n["id"] for n in graphparts.build_folder(folder)["nodes"]}


def test_graphs_of_different_versions_join_one_new_folder_that_validates(tmp_path):
    into = tmp_path / "merged"
    res = harmonize.harmonize([SYNTH, ENERGIES, AREAS], into, REPO, title="Harmonized")
    r = res["report"]
    assert r["target"] == {"folder": str(into), "new": True, "schema_version": "0.7.6"}     # the highest pinned
    assert [i["status"] for i in r["inputs"]] == ["base of the new folder", "harmonized", "harmonized"]
    assert [i["upgrade"]["from"] if i["upgrade"] else None for i in r["inputs"]] == [None, "0.7.1", "0.7.1"]
    assert r["totals"]["sources_added"] == 14 and r["totals"]["failed"] == 0 and r["validation"]["errors"] == 0
    assert set(res["upgrades"]) == {str(ENERGIES), str(AREAS)}    # the upgrade-curation report of each
    assert not into.exists()                                     # a dry run writes nothing
    harmonize.write(res, into)
    built = graphparts.build_folder(into)
    assert built["graph"]["schema_version"] == "0.7.6" and built["graph"]["title"] == "Harmonized"
    assert len(list((into / "parts/sources").glob("*.json"))) == 14
    spec = pgraph.load_spec(pgraph.spec_for(REPO, "0.7.6", None, built))
    assert not pgraph.validate(built, spec).errors
    ns = built["graph"]["graph_id"].split("/graph/")[0]
    assert all(n["id"].startswith(ns + "/") for n in built["nodes"] if n["label"] == "Source")


def test_a_source_held_twice_is_kept_once_and_said(tmp_path):
    res = harmonize.harmonize([SYNTH, ENERGIES, ENERGIES], tmp_path / "m", REPO)
    held = [s for s in res["report"]["sources"] if s["status"] == "already held"]
    assert len(held) == 4 and all(s["graph"] == str(ENERGIES) and s["matches"] for s in held)
    assert res["report"]["inputs"][2]["added"] == 0 and res["report"]["totals"]["already_held"] == 4
    assert "Sources held already" in harmonize.render(res["report"])


def test_a_differing_value_of_a_shared_record_is_reported_never_written(tmp_path):
    res = harmonize.harmonize([SYNTH, ENERGIES, AREAS], tmp_path / "m", REPO)
    r = res["report"]
    values = [c for c in r["conflicts"] if c["property"] not in harmonize.NAMING]
    names = [c for c in r["conflicts"] if c["property"] in harmonize.NAMING]
    assert values and names and r["totals"]["conflicts"] == len(values) and r["totals"]["other_names"] == len(names)
    harmonize.write(res, tmp_path / "m")
    built = {n["id"]: n for n in graphparts.build_folder(tmp_path / "m")["nodes"]}
    for c in values:                                             # the held value stays
        assert built[c["record"]]["props"][c["property"]] == c["held"]
    text = harmonize.render(r)
    assert "Values that differ" in text and "Other names given" in text


def test_records_named_without_their_source_move_under_it_and_link_ids_never_collide():
    doc = load_doc(ENERGIES)
    moved, n = harmonize._owned(doc)
    assert n > 0
    ids = {x["id"] for x in moved["nodes"]}
    assert len(ids) == len(moved["nodes"])
    parts = graphparts.split(moved)                              # every link stays within one source or the shared
    slug = sorted(parts["sources"])[0]
    sid = parts["sources"][slug]["source"]
    one = harmonize._scoped(graphparts.build(harmonize._subset(parts, slug)), sid, slug)
    own = sid.split("/source/")[0] + "/" + slug + "/"
    assert one["links"] and all(lk["id"].startswith(own) for lk in one["links"])
    named = {s for r in one["nodes"] for s in graphparts._strings(r.get("props") or {})}
    shared = {x["id"] for x in parts["shared"]["nodes"]}
    assert named & shared <= {x["id"] for x in one["nodes"]}     # the shared records it names travel with it


def test_a_graph_newer_than_the_target_is_left_out_with_why(tmp_path):
    folder = tmp_path / "old"
    harmonize.write(harmonize.harmonize([AREAS], folder, REPO), folder)          # a folder at 0.7.1
    res = harmonize.harmonize([SYNTH], folder, REPO)
    row = res["report"]["inputs"][0]
    assert row["status"] == "left out" and "newer than the target" in row["why"]
    assert res["report"]["totals"]["graphs_left_out"] == 1 and res["files"] == {}


def test_a_synthetic_graph_never_joins_a_research_commons(tmp_path):
    res = harmonize.harmonize([AREAS], REPO / "graphs" / "catal-commons", REPO)
    r = res["report"]
    assert r["totals"]["sources_added"] == 0 and r["totals"]["failed"] == 4
    assert all("synthetic record inside a research document" in s["why"] for s in r["sources"])
    assert res["files"] == {}


def test_the_command_writes_the_reports_and_the_folder_only_with_write(tmp_path, capsys):
    into, rep = tmp_path / "merged", tmp_path / "report"
    assert main(["--repo", str(REPO), "graph", "harmonize", str(SYNTH), str(AREAS), "--into", str(into),
                 "--report-dir", str(rep)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["sources_added"] == 10 and out["validation_errors"] == 0 and out["would_write"] and not into.exists()
    assert (rep / "harmonize-report.md").is_file() and (rep / "harmonize-report.json").is_file()
    assert (rep / "upgrade-catalysis-areas-0.7.1-to-0.7.6.md").is_file()
    assert main(["--repo", str(REPO), "graph", "harmonize", str(SYNTH), str(AREAS), "--into", str(into),
                 "--report-dir", str(rep), "--write"]) == 0
    assert json.loads(capsys.readouterr().out)["written"] and len(_ids(into)) == out["records"]


def test_rights_given_for_a_source_are_used(tmp_path):
    sid = next(n["id"] for n in load_doc(AREAS)["nodes"] if n["label"] == "Source")
    rf = tmp_path / "rights.yaml"
    rf.write_text(f"sources:\n  {sid}:\n    class: synthetic\n    licence: CC-BY-4.0\n    basis: a synthetic example\n",
                  encoding="utf-8")
    res = harmonize.harmonize([AREAS], tmp_path / "m", REPO, rights_file=rf)
    rows = {s["source"]: s for s in res["report"]["sources"]}
    assert rows[sid]["rights"] == "given"
    assert sum(s["rights"].startswith("unknown") for s in rows.values()) == len(rows) - 1


def _other_papers(tmp_path, ns="ex:other"):
    """catalysis-areas again, in another namespace, its sources made other papers under the same slugs, its species
    under other ids with the same names."""
    doc = load_doc(AREAS)
    old = doc["graph"]["graph_id"].rsplit("/graph", 1)[0]
    raw = json.dumps(doc).replace(old + "/", ns + "/")
    for sp in {n["id"] for n in json.loads(raw)["nodes"] if "/species/" in n["id"]}:
        raw = raw.replace(f'"{sp}"', f'"{sp}-alt"')
    d = json.loads(raw)
    d["graph"]["graph_id"] = ns + "/graph"
    for n in d["nodes"]:
        if n["label"] == "Source":
            n["props"]["title"] = n["props"]["name"] = (n["props"].get("title") or n["props"].get("name")) + " (another study)"
            for k in ("doi", "identifiers", "text_sha256"):
                n["props"].pop(k, None)
    p = tmp_path / "other.json"
    p.write_text(json.dumps(d), encoding="utf-8")
    return p


def test_another_paper_under_a_taken_slug_takes_the_next_free_one_and_shared_records_merge_by_identity(tmp_path):
    res = harmonize.harmonize([AREAS, _other_papers(tmp_path)], tmp_path / "m", REPO)
    r = res["report"]
    renamed = [s for s in r["sources"] if s.get("slug_renamed")]
    assert len(renamed) == 4 and all(s["slug_renamed"].endswith(" -> " + s["slug_renamed"].split(" -> ")[0] + "-2") for s in renamed)
    assert r["totals"]["sources_added"] == 8 and r["totals"]["failed"] == 0 and r["totals"]["shared_merged_by_identity"]
    harmonize.write(res, tmp_path / "m")
    built = graphparts.build_folder(tmp_path / "m")
    species = [n for n in built["nodes"] if n["label"] == "ChemicalSpecies"]
    assert len(species) == sum(1 for n in load_doc(AREAS)["nodes"] if n["label"] == "ChemicalSpecies")   # none twice
    assert "given another slug" in harmonize.render(r)


def test_a_new_folder_is_named_after_its_folder_and_the_same_run_gives_the_same_files(tmp_path):
    a = harmonize.harmonize([AREAS, ENERGIES], tmp_path / "x" / "my-graph", REPO)["files"]
    b = harmonize.harmonize([AREAS, ENERGIES], tmp_path / "y" / "my-graph", REPO)["files"]
    assert a == b
    assert json.loads(a["parts/header.json"])["graph"]["graph_id"].endswith("/graph/my-graph")


def test_harmonizing_the_same_graphs_again_changes_nothing(tmp_path):
    into = tmp_path / "m"
    harmonize.write(harmonize.harmonize([AREAS, ENERGIES], into, REPO), into)
    again = harmonize.harmonize([AREAS, ENERGIES], into, REPO)
    assert again["files"] == {} and again["report"]["totals"]["sources_added"] == 0


def test_shared_records_no_source_reaches_are_carried_not_dropped(tmp_path):
    doc = load_doc(AREAS)
    ns = doc["graph"]["graph_id"].rsplit("/graph", 1)[0]
    doc["nodes"].append({"id": f"{ns}/species/lonely-xenon", "label": "ChemicalSpecies",
                         "props": {"name": "xenon", "formula": "Xe", "origin": "synthetic"}})
    p = tmp_path / "with-orphan.json"
    p.write_text(json.dumps(doc), encoding="utf-8")
    into = tmp_path / "m"
    harmonize.write(harmonize.harmonize([SYNTH], into, REPO), into)
    res = harmonize.harmonize([p], into, REPO)
    assert res["report"]["totals"]["orphans_carried"] == 1
    harmonize.write(res, into)
    assert any(n["props"].get("name") == "xenon" for n in graphparts.build_folder(into)["nodes"])


def test_harmonized_links_that_state_different_things_are_both_kept(tmp_path):
    doc = load_doc(AREAS)
    lk = next(x for x in doc["links"] if x["source"].split("/")[1] == x["target"].split("/")[1]
              and "/source/" not in x["target"])
    twin = {**lk, "id": lk["id"] + "-twin", "props": {**lk["props"], "note": "a second, different statement"}}
    doc["links"].append(twin)
    p = tmp_path / "twins.json"
    p.write_text(json.dumps(doc), encoding="utf-8")
    into = tmp_path / "m"
    harmonize.write(harmonize.harmonize([SYNTH, p], into, REPO), into)
    built = graphparts.build_folder(into)
    same = [x for x in built["links"] if x["type"] == lk["type"] and x["source"].endswith(lk["source"].split("/", 1)[1])
            and x["target"].endswith(lk["target"].split("/", 1)[1])]
    assert any((x["props"].get("note") == "a second, different statement") for x in same)
    assert any((x["props"].get("note") != "a second, different statement") for x in same)
