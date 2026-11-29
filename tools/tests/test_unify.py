"""Copies of one thing kept by several sources made one shared record (scale graph unify; tools/unify.py): which
records are one thing and which are kept apart, every reference and every source's evidence kept, the graph valid,
and a second run changing nothing."""

import json

from conftest import REPO
from scale import graphparts, pgraph, unify
from scale.cli import main
from scale.util import load_doc

AREAS = REPO / "domain/examples/scale-catal/area-examples/catalysis-areas.json"


def sp(name, formula=None, **props):
    return {"id": f"x/{name}", "label": "ChemicalSpecies",
            "props": {"name": name, **({"formula": formula} if formula else {}), **props}}


def test_the_same_formula_with_names_that_agree_is_one_thing():
    assert unify._why_apart(sp("carbon monoxide", "CO"), sp("Carbon monoxide", "CO")) is None
    assert unify._why_apart(sp("CO", "CO"), sp("carbon monoxide", "CO")) is None          # a name that is the formula
    assert unify._why_apart(sp("CO"), sp("carbon monoxide", "CO")) is None                # named only by its formula
    assert unify._why_apart(sp("Ar (control atmosphere)", "Ar"), sp("argon", "Ar")) is None
    assert unify._why_apart(sp("ethanol", "C2H5OH"), sp("ethanol", "C2H6O")) is None      # one compound, two writings
    assert unify._why_apart(sp("e−", "e−"), sp("e-", "e-")) is None             # a typographic minus


def test_what_tells_two_records_apart_keeps_them_apart():
    assert unify._why_apart(sp("ethanol", "C2H6O"), sp("dimethyl ether", "C2H6O")) == "same formula, other names"
    assert unify._why_apart(sp("CO", "CO"), sp("Co", "Co")) == "formulas differ"           # carbon monoxide, cobalt
    assert unify._why_apart(sp("*CO", "CO"), sp("carbon monoxide", "CO")) == "adsorbed on one only"
    assert unify._why_apart(sp("CO", "CO", isotopic_label="13C"), sp("CO", "CO")) == "isotopic labels differ"
    assert unify._why_apart(sp("13CO2", "13CO2"), sp("CO2", "CO2")) == "formulas differ"
    assert unify._why_apart(sp("CO2", "CO2", charge=-1), sp("CO2", "CO2", charge=0)) == "charge differs"
    assert unify._why_apart(sp("Ar", "Ar", species_kind="atom"), sp("Ar", "Ar", species_kind="molecule")) == "species_kind differs"
    assert unify._why_apart(sp("H2", "H2", properties={"purity": 99.99}), sp("hydrogen", "H2")) == "states its own properties"
    assert unify._why_apart(sp("CO", "CO", inchikey="UGFAIRIUMAVXCW"), sp("CO", "CO", inchikey="OTHER")) == "identifiers differ"


def _copies(tmp_path):
    """catalysis-areas kept as parts, each source given its own copy of carbon monoxide, hydrogen and carbon dioxide
    (one of them named "carbon monoxide"), as a source curated on its own keeps them, and one adsorbed *CO that must
    stay apart; returns the folder and the number of copies."""
    doc = load_doc(AREAS)
    parts = graphparts.split(doc)
    shared = {n["id"].rsplit("/", 1)[1]: n for n in parts["shared"]["nodes"] if n["label"] == "ChemicalSpecies"}
    made = 0
    for k, (slug, part) in enumerate(sorted(parts["sources"].items())):
        ns = part["source"].split("/source/")[0]
        for key in ("co", "h2", "co2"):
            props = {p: v for p, v in shared[key]["props"].items() if p != "evidence"}
            if key == "co" and k == 0:
                props["name"] = "carbon monoxide"
            part["nodes"].append({"id": f"{ns}/{slug}/species/{key}", "label": "ChemicalSpecies", "props": props})
            made += 1
        if k == 1:
            part["nodes"].append({"id": f"{ns}/{slug}/species/co-ads", "label": "ChemicalSpecies",
                                  "props": {**{p: v for p, v in shared["co"]["props"].items() if p != "evidence"},
                                            "name": "*CO"}})
    folder = tmp_path / "copies"
    graphparts.write_parts(parts, folder)
    return folder, made


def test_each_sources_copy_becomes_one_shared_record_and_nothing_is_lost(tmp_path):
    folder, made = _copies(tmp_path)
    before = graphparts.build_folder(folder)
    copies = sum(1 for n in before["nodes"] if n["label"] == "ChemicalSpecies")
    res = unify.plan(folder, REPO)
    r = res["report"]
    assert len(r["groups"]) == 3 and r["validation"]["errors"] == 0           # CO, H2, CO2
    assert r["records_after"]["ChemicalSpecies"] == copies - made             # every copy joined the held record
    assert any(x["why"] == "adsorbed on one only" for k in r["kept_apart"] for x in k["records"])
    unify.write(res, folder)
    after = graphparts.build_folder(folder)
    spec = pgraph.load_spec(pgraph.spec_for(REPO, after["graph"]["schema_version"], None, after))
    assert not pgraph.validate(after, spec).errors
    ev = lambda d: {json.dumps({k: v for k, v in e.items() if k != "id"}, sort_keys=True)
                    for x in d["nodes"] + d["links"] for e in (x.get("props") or {}).get("evidence") or []}
    assert ev(before) == ev(after)                                   # every evidence statement kept
    assert {g["id"] for g in r["groups"]} == {"ex:ca/species/co", "ex:ca/species/h2", "ex:ca/species/co2"}
    assert any(n["props"].get("name") == "*CO" for n in after["nodes"])        # the adsorbed form kept apart
    assert len(before["links"]) == len(after["links"])


def test_a_second_run_changes_nothing(tmp_path):
    folder, _ = _copies(tmp_path)
    unify.write(unify.plan(folder, REPO), folder)
    again = unify.plan(folder, REPO)
    assert again["files"] == {} and again["report"]["groups"] == []


def test_the_command_reports_and_writes_only_with_write(tmp_path, capsys):
    folder, _ = _copies(tmp_path)
    rep = tmp_path / "report"
    assert main(["--repo", str(REPO), "graph", "unify", str(folder), "--report-dir", str(rep)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["groups"] and out["would_write"] and out["validation_errors"] == 0
    assert (rep / "unify-report.md").read_text().startswith("# Copies made one shared record")
    held = graphparts.build_folder(folder)
    assert sum(1 for n in held["nodes"] if n["label"] == "ChemicalSpecies") == out["before"]["ChemicalSpecies"]
    assert main(["--repo", str(REPO), "graph", "unify", str(folder), "--report-dir", str(rep), "--write"]) == 0
    assert json.loads(capsys.readouterr().out)["written"]
