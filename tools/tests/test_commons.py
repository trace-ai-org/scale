"""A one-source graph contributed to catal-commons (scale graph contribute; tools/commons.py): refused when its source
is there already, its ids moved into the commons namespace, its quotes capped under the commons rights, and the parts
it writes build into a graph that validates."""

import json
import shutil
import subprocess

import pytest
import yaml

from conftest import REPO
from scale import commons, curate, graphparts, pgraph, rights
from scale.cli import main
from scale.util import ScaleError, dump_canonical, dump_yaml, load_doc, load_yaml, write_canonical

TEXT = "[page 1]\nThe copper catalyst gave methanol at 250 °C.\n\n[page 2]\nWe conclude that copper is the active phase.\n"
LICENSED = {"message": {"title": ["Copper catalysts for methanol synthesis"], "issued": {"date-parts": [[2026]]},
                        "type": "journal-article", "license": [{"URL": "https://creativecommons.org/licenses/by/4.0/"}]}}


def one_source(tmp_path, name, doi=None, licensed=False, title=None):
    (tmp_path / f"{name}.txt").write_text(TEXT, encoding="utf-8")
    meta = json.loads(json.dumps(LICENSED))
    if title:
        meta["message"]["title"] = [title]
    if not licensed:
        meta["message"]["license"] = []
    def get(url, h):
        return json.dumps(meta).encode()
    version = load_doc(REPO / "graphs" / "catal-commons" / "header.json")["graph"]["schema_version"]
    res = curate.start(tmp_path / name, text=tmp_path / f"{name}.txt", doi=doi, repo=REPO, get=get, version=version)
    w = tmp_path / name
    g = w / res["graph"]
    doc = load_doc(g)
    sid = res["source_id"]
    prefix = sid.replace("/source/", "/")
    def ev(q):
        return [{"source": sid, "locator": "p. 2", "kind": "text", "quote": q}]
    doc["nodes"] += [
        {"id": f"{prefix}/claim/1", "label": "Claim",
         "props": {"name": "copper active", "statement": "Copper is the active phase.", "claim_kind": "finding",
                   "claim_status": "proposed", "origin": "reported", "evidence": ev("copper is the active phase")}},
        {"id": "ex:pub/species/copper", "label": "ChemicalSpecies",
         "props": {"name": "copper", "formula": "Cu", "origin": "reported", "evidence": ev("copper is the active phase")}},
    ]
    write_canonical(g, doc)
    assert curate.check(w, REPO, derive_links=True)["ok"]
    return w, g, sid


@pytest.fixture
def folder(tmp_path):
    """catal-commons as it started (its steward and project only), whatever sources it holds by now."""
    d = tmp_path / "catal-commons"
    shutil.copytree(REPO / "graphs" / "catal-commons", d)
    for name in ("sources", "rights", "contributors"):
        shutil.rmtree(d / name, ignore_errors=True)
    s = d / "shared.json"                         # the shared records of contributed sources go with them
    sh = json.loads(s.read_text(encoding="utf-8"))
    sh["nodes"] = [n for n in sh["nodes"] if not n["id"].startswith("scale:commons/")]
    keep = {n["id"] for n in sh["nodes"]}
    sh["links"] = [lk for lk in sh["links"] if lk["source"] in keep and lk["target"] in keep]
    write_canonical(s, sh)
    (d / "contributors.yaml").unlink(missing_ok=True)
    text = (d / "rights.yaml").read_text(encoding="utf-8")
    (d / "rights.yaml").write_text(text[: text.index("\nsources:") + 1] + "sources: {}\n", encoding="utf-8")
    return d


def test_a_source_joins_the_commons_in_its_namespace_with_no_quote_of_a_source_in_copyright(tmp_path, folder):
    w, g, sid = one_source(tmp_path, "a", doi="10.9999/a.1")
    entry = rights.load_rights(w / "rights.yaml")[sid]
    res = commons.contribute(load_doc(g), folder, entry, REPO)
    slug = "10.9999-a.1"
    assert res["source"] == f"scale:commons/source/{slug}" and res["class"] == "in_copyright"
    assert set(res["files"]) == {f"sources/{slug}.json", "shared.json", f"rights/{slug}.yaml"}
    assert res["shared_added"] == ["scale:commons/species/copper"] and res["quotes"]["kept"] == 0
    commons.write(res, folder)
    built = graphparts.build_folder(folder)
    ids = {n["id"] for n in built["nodes"]}
    assert f"scale:commons/{slug}/claim/1" in ids and not any(i.startswith("ex:pub") for i in ids)
    assert "ex:pub/project/" + slug not in json.dumps(built)                # the one-source steward and project stay out
    quotes = [ev for _, _, _, ev in rights.items(built)]
    assert quotes and all("quote" not in ev and rights.withheld(ev) for ev in quotes)    # sha256 and length kept
    spec = pgraph.load_spec(pgraph.spec_for(REPO, built["graph"]["schema_version"], None, built))
    assert not pgraph.validate(built, spec).errors
    text = (folder / "rights.yaml").read_text(encoding="utf-8")
    assert text.startswith("# Rights of the sources of catal-commons") and "quote_chars: 0" in text
    assert load_yaml(folder / f"rights/{slug}.yaml")["sources"][res["source"]]["class"] == "in_copyright"
    assert rights.load_rights(folder / "rights.yaml")[res["source"]]["quote_chars"] == 0       # under the folder's limits
    assert rights.report(built, rights.load_rights(folder / "rights.yaml"))["ok"]


def test_the_files_are_named_in_the_folders_layout(tmp_path, folder):
    """The commons keeps its parts in its folder; a folder of the older layout keeps them in parts/."""
    w, g, sid = one_source(tmp_path, "a", doi="10.9999/a.1")
    entry = rights.load_rights(w / "rights.yaml")[sid]
    assert (folder / "header.json").is_file() and not (folder / "parts").exists()
    flat = commons.contribute(load_doc(g), folder, entry, REPO)
    assert set(flat["files"]) == {"sources/10.9999-a.1.json", "shared.json", "rights/10.9999-a.1.yaml"}
    nested = tmp_path / "nested"
    shutil.copytree(folder, nested)
    (nested / "parts").mkdir()
    for name in ("header.json", "shared.json"):
        (nested / name).rename(nested / "parts" / name)
    older = commons.contribute(load_doc(g), nested, entry, REPO)
    assert set(older["files"]) == {"parts/sources/10.9999-a.1.json", "parts/shared.json", "rights/10.9999-a.1.yaml"}
    assert older["files"]["rights/10.9999-a.1.yaml"] == flat["files"]["rights/10.9999-a.1.yaml"]
    commons.write(flat, folder)
    assert commons.contribute(load_doc(g), folder, {}, REPO)["already"][0]["file"] == "sources/10.9999-a.1.json"
    commons.write(older, nested)
    assert commons.contribute(load_doc(g), nested, {}, REPO)["already"][0]["file"] == "parts/sources/10.9999-a.1.json"
    assert dump_canonical(graphparts.build_folder(folder)) == dump_canonical(graphparts.build_folder(nested))


def test_a_source_already_in_the_commons_is_found_by_doi_or_by_title_and_year(tmp_path, folder):
    w, g, sid = one_source(tmp_path, "a", doi="10.9999/a.1", licensed=True)
    commons.write(commons.contribute(load_doc(g), folder, rights.load_rights(w / "rights.yaml")[sid], REPO), folder)
    again = commons.contribute(load_doc(g), folder, {}, REPO)
    assert again["files"] == {} and again["already"][0]["by"] == ["doi", "title_year"]
    w2, g2, sid2 = one_source(tmp_path, "b")                                  # the same paper as a PDF, no DOI
    doc2 = load_doc(g2)
    src = next(n for n in doc2["nodes"] if n["id"] == sid2)
    src["props"].update(title="Copper Catalysts for Methanol Synthesis.", year=2026)
    assert commons.find(doc2, graphparts.read_parts(folder))[0]["by"] == ["title_year"]


def test_an_open_source_keeps_its_quotes_and_a_shared_record_gains_the_new_evidence(tmp_path, folder):
    w, g, sid = one_source(tmp_path, "a", doi="10.9999/a.1", licensed=True)
    res = commons.contribute(load_doc(g), folder, rights.load_rights(w / "rights.yaml")[sid], REPO)
    assert res["class"] == "open" and res["quotes"]["withheld"] == 0
    commons.write(res, folder)
    w2, g2, sid2 = one_source(tmp_path, "b", doi="10.9999/b.2", licensed=True, title="Another copper paper on methanol")
    res2 = commons.contribute(load_doc(g2), folder, rights.load_rights(w2 / "rights.yaml")[sid2], REPO)
    assert res2["shared_added"] == [] and res2["shared_with_new_evidence"] == ["scale:commons/species/copper"]
    commons.write(res2, folder)
    cu = next(n for n in graphparts.read_parts(folder)["shared"]["nodes"] if n["id"] == "scale:commons/species/copper")
    assert sorted(e["source"] for e in cu["props"]["evidence"]) == ["scale:commons/source/10.9999-a.1",
                                                                     "scale:commons/source/10.9999-b.2"]


def test_a_graph_of_several_sources_or_without_rights_is_refused(tmp_path, folder):
    w, g, sid = one_source(tmp_path, "a", doi="10.9999/a.1")
    with pytest.raises(ScaleError, match="rights entry"):
        commons.contribute(load_doc(g), folder, {}, REPO)
    with pytest.raises(ScaleError, match="one Source record"):
        commons.contribute(load_doc(REPO / "graphs" / "methanol-synthesis-pre1966"), folder, {}, REPO)


def test_a_graph_pinning_a_newer_schema_than_the_commons_is_refused(tmp_path, folder):
    w, g, sid = one_source(tmp_path, "a", doi="10.9999/a.1")
    doc = load_doc(g)
    doc["graph"]["schema_version"] = "99.0.0"
    with pytest.raises(ScaleError, match="the folder moves to 99.0.0 first"):
        commons.contribute(doc, folder, rights.load_rights(w / "rights.yaml")[sid], REPO)


def test_the_command_reports_writes_and_refuses_a_second_time(tmp_path, folder, capsys):
    w, g, sid = one_source(tmp_path, "a", doi="10.9999/a.1")
    assert main(["graph", "contribute", str(g), "--to", str(folder)]) == 0
    assert "dry run" in capsys.readouterr().out and not (folder / "sources/10.9999-a.1.json").exists()
    assert main(["graph", "contribute", str(g), "--to", str(folder), "--write"]) == 0
    assert (folder / "sources/10.9999-a.1.json").is_file()
    capsys.readouterr()
    assert main(["graph", "contribute", str(g), "--to", str(folder)]) == 1
    assert "already in" in capsys.readouterr().out


def test_the_command_line_holds_a_source_to_the_commons_licence_rule(tmp_path, folder, capsys):
    """scale graph contribute (and the web service, with its receipt) bring a source with the rights entry its curation
    recorded, which classes every Creative Commons licence as open. The commons holds it to the rule the explorer and
    the intake follow (rights.commons_rights): under CC BY it keeps its quotes; under NonCommercial or NoDerivatives
    terms it is taken as in copyright and keeps none, its basis saying why."""
    w, g, sid = one_source(tmp_path, "a", doi="10.9999/a.1", licensed=True)
    entry = rights.load_rights(w / "rights.yaml")[sid]
    assert entry["class"] == "open" and commons.contribute(load_doc(g), folder, entry, REPO)["quotes"]["withheld"] == 0
    nd = {**entry, "licence": "https://creativecommons.org/licenses/by-nc-nd/4.0/"}
    assert curate.rights_class([nd["licence"]]) == "open"                  # the reader's own folder keeps its quotes
    res = commons.contribute(load_doc(g), folder, nd, REPO)
    assert res["class"] == "in_copyright" and res["quotes"]["kept"] == 0 and res["quotes"]["withheld"] > 0
    held = rights.parse_rights(yaml.safe_load(res["files"][f"rights/{res['slug']}.yaml"]), "rights.yaml")[res["source"]]
    assert held["class"] == "in_copyright" and held["licence"] == nd["licence"] and "CC-BY-4.0" in held["basis"]
    (w / "rights.yaml").write_text(dump_yaml({"sources": {sid: nd}}), encoding="utf-8")
    assert main(["graph", "contribute", str(g), "--to", str(folder)]) == 0
    assert "quotes kept 0" in capsys.readouterr().out


def test_a_credited_contribution_joins_the_ledger_and_the_leaderboard_ranks_it(tmp_path, folder):
    """Credit is a file the pull request adds, contributors/<slug>.yaml: who, which source, the day and the counts;
    the leaderboard ranks by the points of the papers added, then by login."""
    assert commons.contributions(folder) == [] and commons.leaderboard(folder) == []
    for name, doi, who, day in (("a", "10.9999/a.1", "Ada", "2026-10-20"), ("b", "10.9999/b.2", "bob", "2026-10-21"),
                                ("c", "10.9999/c.3", "ada", "2026-10-25")):
        w, g, sid = one_source(tmp_path, name, doi=doi, title=f"Copper catalysts for methanol synthesis, part {name}")
        entry = {"class": "in_copyright", "licence": "not verified", "basis": "a subscription journal"}
        res = commons.contribute(load_doc(g), folder, entry, REPO, contributor=who, on=day)
        assert f"contributors/{res['slug']}.yaml" in res["files"] and "contributors.yaml" not in res["files"]
        commons.write(res, folder)
    rows = commons.contributions(folder)
    assert [(r["github"], r["source"], r["added"]) for r in rows] == [
        ("Ada", "10.9999-a.1", "2026-10-20"), ("bob", "10.9999-b.2", "2026-10-21"), ("ada", "10.9999-c.3", "2026-10-25")]
    assert all(r["records"] > 0 and r["links"] >= 0 and r["props"] > r["records"] for r in rows)
    for r in rows:                                              # props: every property key of the part it adds
        part = json.loads((folder / graphparts.part_path(folder, f"sources/{r['source']}.json")).read_text())
        assert r["props"] == commons.props_count(part["nodes"], part["links"])
    board = commons.leaderboard(folder)
    assert [(b["rank"], b["github"], b["first"], b["last"]) for b in board] == [
        (1, "Ada", "2026-10-20", "2026-10-25"), (2, "bob", "2026-10-21", "2026-10-21")]
    assert board[0]["props"] == rows[0]["props"] + rows[2]["props"] and "sources" not in board[0]
    assert {c["source"]: (c["title"], c["ref"], c["url"]) for c in board[0]["contributions"]} == {   # named by its paper
        f"10.9999-{x}": (f"Copper catalysts for methanol synthesis, part {x[0]}", f"10.9999/{x}", f"https://doi.org/10.9999/{x}")
        for x in ("a.1", "c.3")}
    assert commons._names(folder, "no-such-part") == {"title": "no-such-part"}
    assert [b["score"] for b in board] == [round(sum(commons.points(r["triples"], r["completeness"]) for r in rows
                                                     if r["github"].lower() == b["github"].lower()), 4) for b in board]
    own = folder / "rights/10.9999-b.2.yaml"                    # an open access source is credited, never counted
    bob = next(iter(load_yaml(own)["sources"]))
    for free in ({"class": "open", "licence": "CC BY 4.0"}, {"class": "public_domain", "licence": "a US patent"},
                 {"class": "in_copyright", "licence": "https://creativecommons.org/licenses/by-nc-nd/4.0"},
                 {"class": "in_copyright", "licence": "not verified", "basis": "not verified (Crossref records "
                  "https://creativecommons.org/licenses/by-nc/4.0 for its published text, not the public domain or CC BY)"}):
        text = own.read_text()
        own.write_text(dump_yaml({"sources": {bob: {"basis": "test", **free}}}))
        assert [b["github"] for b in commons.leaderboard(folder)] == ["Ada"] and len(commons.contributions(folder)) == 3
        own.write_text(text)
    ledger = folder / "contributors/10.9999-b.2.yaml"                       # one rich paper outranks two thin ones
    data = load_yaml(ledger)
    data["contributions"][0].update(triples=90000)
    ledger.write_text(dump_yaml(data))
    assert [b["github"] for b in commons.leaderboard(folder)] == ["bob", "Ada"]
    w, g, sid = one_source(tmp_path, "d", doi="10.9999/d.4", title="Copper catalysts for methanol synthesis, part d")
    entry = rights.load_rights(w / "rights.yaml")[sid]
    with pytest.raises(ScaleError, match="not a GitHub login"):
        commons.contribute(load_doc(g), folder, entry, REPO, contributor="ada; rm -rf", on="2026-10-25")
    with pytest.raises(ScaleError, match="give the day"):
        commons.contribute(load_doc(g), folder, entry, REPO, contributor="ada")
    assert not any(f.startswith("contributors") for f in commons.contribute(load_doc(g), folder, entry, REPO)["files"])   # uncredited


def test_two_open_contributions_merge_in_either_order_without_a_conflict(tmp_path, folder):
    """Two contributions made from the same commons each add files of their own, so git merges both whichever comes
    first, and the folder then holds both rights entries and both credits, beside those of the older lists."""
    def git(*args):
        r = subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@example.org", *args],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr
    old = "scale:commons/source/old"                                   # the lists as they were before
    (folder / "rights.yaml").write_text(dump_yaml({"limits": {"quote_chars": 0, "source_chars": 0}, "sources": {
        old: {"class": "in_copyright", "licence": "x", "basis": "y"}}}), encoding="utf-8")
    (folder / "contributors.yaml").write_text(dump_yaml({"contributions": [
        {"github": "eve", "source": "old", "added": "2026-01-01", "records": 1, "links": 0}]}), encoding="utf-8")
    entry = {"class": "in_copyright", "licence": "not verified", "basis": "a subscription journal"}
    # neither paper names a shared record here: one that both extend, in shared.json, is the one place they can still meet
    git("init", "-q", "-b", "main")
    git("add", ".")
    git("commit", "-qm", "base")
    for name, doi, who in (("a", "10.9999/a.1", "ada"), ("b", "10.9999/b.2", "bob")):
        w, g, sid = one_source(tmp_path, name, doi=doi, title=f"Copper catalysts for methanol synthesis, part {name}")
        doc = load_doc(g)
        cu = "ex:pub/species/copper"
        doc["nodes"] = [n for n in doc["nodes"] if n["id"] != cu]
        doc["links"] = [lk for lk in doc["links"] if cu not in (lk["source"], lk["target"])]
        res = commons.contribute(doc, folder, entry, REPO, contributor=who, on="2026-12-23")
        assert not {"rights.yaml", "contributors.yaml"} & set(res["files"])
        git("switch", "-qc", name, "main")
        commons.write(res, folder)
        git("add", ".")
        git("commit", "-qm", name)
        git("switch", "-q", "main")
    for first, second in (("a", "b"), ("b", "a")):
        git("switch", "-qc", first + second, "main")
        git("merge", "-q", "--no-edit", first)
        git("merge", "-q", "--no-edit", second)
        assert set(rights.load_rights(folder / "rights.yaml")) == {
            old, "scale:commons/source/10.9999-a.1", "scale:commons/source/10.9999-b.2"}
        assert [c["github"] for c in commons.contributions(folder)] == ["eve", "ada", "bob"]
        built = graphparts.build_folder(folder)
        assert rights.report(built, rights.load_rights(folder / "rights.yaml"))["ok"]


def test_triples_count_evidence_backed_statements_not_bookkeeping():
    """A triple is a link between two records (not REPORTED_IN) or a value stated on a record or a link, counted only
    when that link or record cites evidence; evidence, provenance, notes, a value not reported and a Source's
    bibliography are not counted."""
    ev = [{"quote": "q"}]
    nodes = [{"id": "s", "label": "Source", "props": {"title": "A paper", "year": 2020, "evidence": ev}},
             {"id": "t", "label": "CatalyticTest", "props": {
                 "temperature": {"status": "reported", "value": 523, "unit": "K"},
                 "pressure": {"status": "not_reported", "missing_reason": "not_stated_in_source"},
                 "test_kind": "activity", "evidence": ev, "origin": "reported", "note": "n"}},
             {"id": "c", "label": "Catalyst", "props": {"name": "Cu/ZnO", "description": ""}}]        # no evidence
    links = [{"type": "REPORTED_IN", "source": "t", "target": "s", "props": {"status": "asserted", "evidence": ev}},
             {"type": "USES_CATALYST", "source": "t", "target": "c", "props": {"role": "main", "evidence": ev}},
             {"type": "FED_WITH", "source": "t", "target": "c", "props": {}}]                            # no evidence
    assert commons.triples(nodes, links) == 2 + 2      # temperature, test_kind; USES_CATALYST and its role


def test_the_score_adds_up_each_papers_points_and_the_boards_show_the_last_90_days(tmp_path):
    """A paper's points = 1 (from 25 facts on) + √facts / 10 + completeness, and a score is their sum: nobody else's
    contribution changes it, and two papers earn more than one with the facts of both. Nodes, rels and props are shown,
    not scored; ties are ranked by login. A row written before the ledger kept props or triples has them counted from its
    part; one whose part is missing counts none."""
    assert commons.points(225, 0.4) == 2.9 and commons.points(100, None) == 2 and commons.points(0, None) == 0
    assert commons.points(24, 0) < 0.5 and commons.points(25, 0) == 1.5
    assert 2 * commons.points(200, 0.5) > commons.points(400, 0.5)
    ev = [{"quote": "q"}]
    part = {"nodes": [{"id": "n1", "props": {"a": 1, "evidence": ev}}, {"id": "n2"}],
            "links": [{"id": "l1", "type": "ABOUT", "props": {"c": 3, "evidence": ev}}]}
    (tmp_path / "sources").mkdir(parents=True)
    (tmp_path / "sources/old.json").write_text(json.dumps(part))
    ada = {"github": "ada", "source": "big", "added": "2026-01-02", "records": 50, "links": 200, "props": 800,
           "triples": 900, "completeness": 0.5}
    bob = [{"github": "bob", "source": "new", "added": "2026-10-01", "records": 40, "links": 150, "props": 700,
            "triples": 400, "completeness": 1.0},
           {"github": "bob", "source": "old", "added": "2025-01-01", "records": 2, "links": 1}]
    (tmp_path / "contributors.yaml").write_text(dump_yaml({"contributions": [
        ada, *bob, {"github": "cy", "source": "gone", "added": "2026-10-02", "records": 1, "links": 0},
        {"github": "Ab", "source": "tie", "added": "2026-10-03", "records": 1, "links": 0, "props": 0, "triples": 0}]}))
    board = commons.boards(tmp_path, today="2026-10-25")
    top = board["contributors"]
    assert [(b["github"], b["score"], b["nodes"], b["rels"], b["props"]) for b in top] == [
        ("ada", 4.5, 50, 200, 800), ("bob", 4.1732, 42, 151, 704), ("Ab", 0, 1, 0, 0), ("cy", 0, 1, 0, 0)]   # a tie: by login
    old = top[1]["contributions"][1]
    assert {k: old[k] for k in ("source", "props", "facts", "completeness", "score")} == {
        "source": "old", "props": 4, "facts": 3, "completeness": None, "score": 0.1732}   # counted from its part
    # the last 90 days is its own board, of the same points
    assert [(b["github"], b["score"]) for b in board["recent"]] == [("bob", 4), ("Ab", 0), ("cy", 0)]
    assert not {"level", "sources", "reach"} & set(top[1])
    assert board["scoring"] is commons.SCORING and board["formula"] == commons.FORMULA
    assert set(board) == {"scoring", "formula", "contributors", "recent"}
    (tmp_path / "contributors.yaml").write_text(dump_yaml({"contributions": bob}))      # without ada, bob's is the same
    assert commons.leaderboard(tmp_path)[0]["score"] == 4.1732


def test_repeats_of_what_the_commons_holds_are_discarded_on_merge_and_never_counted(tmp_path, folder):
    """A shared record the commons holds under another id (the same name, no other formula) is not added again: the
    contribution points to the held record, which gains its evidence; a value equal to the held one is a repeat, and a
    link stated twice is merged into one. Repeats are reported and add no triple."""
    w, g, sid = one_source(tmp_path, "a", doi="10.9999/a.1", title="Copper catalysts for methanol synthesis, part a")
    first = commons.contribute(load_doc(g), folder, rights.load_rights(w / "rights.yaml")[sid], REPO)
    commons.write(first, folder)
    w, g, sid = one_source(tmp_path, "b", doi="10.9999/b.2", title="Copper catalysts for methanol synthesis, part b")
    doc = json.loads(json.dumps(load_doc(g)).replace("ex:pub/species/copper", "ex:pub/species/cu-metal"))   # another id
    claim = next(n["id"] for n in doc["nodes"] if n["label"] == "Claim")
    ev = [{"source": sid, "locator": "p. 2", "kind": "text", "quote": "copper is the active phase"}]
    doc["links"] += [{"id": f"{claim}/about/{i}", "type": "ABOUT", "source": claim, "target": "ex:pub/species/cu-metal",
                      "props": {"evidence": ev}} for i in (1, 2)]             # one link, stated twice
    res = commons.contribute(doc, folder, rights.load_rights(w / "rights.yaml")[sid], REPO)
    assert res["repeats"]["records"] == [{"given": "scale:commons/species/cu-metal", "held": "scale:commons/species/copper"}]
    assert res["repeats"]["links"] == 1 and res["repeats"]["values"] == 2 and res["conflicts"] == []
    assert res["shared_added"] == [] and "scale:commons/species/copper" in res["shared_with_new_evidence"]
    part = json.loads(res["files"][f"sources/{res['slug']}.json"])
    about = [lk for lk in part["links"] if lk["type"] == "ABOUT"]
    assert [lk["target"] for lk in about] == ["scale:commons/species/copper"]
    shared = json.loads(res["files"]["shared.json"])
    ends = {x for lk in part["links"] + shared["links"] for x in (lk["source"], lk["target"])}
    assert not any("cu-metal" in x for x in ends | {n["id"] for n in part["nodes"] + shared["nodes"]})
    assert res["records"]["triples"] == first["records"]["triples"] - 2 + 1   # not the species again; the link once


def test_sibling_patents_of_one_title_and_year_are_different_sources():
    """commons.find: the same title and year is no match when both state a patent number, or a DOI, that differs."""
    def src(sid, pat=None, doi=None):
        props = {"title": "Catalyst for synthetic-methanol production", "year": 1927}
        if pat:
            props["identifiers"] = {"patent": pat}
        if doi:
            props["doi"] = doi
        return {"nodes": [{"id": sid, "label": "Source", "props": props}], "links": []}
    held = {"sources": {"us1625924a": src("ex:c/source/us1625924a", pat="US1625924A")}}
    assert commons.find(src("ex:n/source/us1625925a", pat="US1625925A"), held) == []
    assert commons.find(src("ex:n/source/x", pat="US1625924A"), held)[0]["by"] == ["identifier:patent", "title_year"]
    assert commons.find(src("ex:n/source/y"), held)[0]["by"] == ["title_year"]            # no identifier to tell
    assert commons.find(src("ex:n/source/z", doi="10.1/a"), held)[0]["by"] == ["title_year"]   # another kind



def test_two_links_of_the_same_ends_and_type_that_state_different_things_are_both_kept(tmp_path, folder):
    """A link stated twice is one link (its evidence merged); two links of the same ends and type that state different
    things (different notes) are two statements, and neither is dropped as a repeat."""
    w, g, sid = one_source(tmp_path, "a", doi="10.9999/a.1")
    doc = load_doc(g)
    claim = next(n["id"] for n in doc["nodes"] if n["label"] == "Claim")
    ev = [{"source": sid, "locator": "p. 2", "kind": "text", "quote": "copper is the active phase"}]
    doc["links"] += [{"id": f"{claim}/about/{i}", "type": "ABOUT", "source": claim, "target": "ex:pub/species/copper",
                      "props": {"note": note, "evidence": ev}}
                     for i, note in ((1, "the copper is metallic"), (2, "the copper is oxidised at the surface"))]
    res = commons.contribute(doc, folder, rights.load_rights(w / "rights.yaml")[sid], REPO)
    assert res["repeats"]["links"] == 0
    part = json.loads(res["files"][f"sources/{res['slug']}.json"])
    notes = sorted(lk["props"]["note"] for lk in part["links"] if lk["type"] == "ABOUT")
    assert notes == ["the copper is metallic", "the copper is oxidised at the surface"]


def test_a_graph_of_several_sources_is_contributed_one_file_per_source():
    """The explorer's Contribute on a private graph of up to ten sources: the intake takes one source per file, so the
    graph goes as one graph per source, each with the shared records of its own namespace it reaches; a data file's
    records that belong to no source are left out and counted, never folded in as shared records."""
    parts = graphparts.read_parts(REPO / "graphs/methanol-synthesis-pre1966")
    two = sorted(parts["sources"])[:2]
    doc = graphparts.build({**parts, "sources": {s: parts["sources"][s] for s in two}})
    sid = commons.sources_of(doc)[0]["id"]
    doc["nodes"].append({"id": "lab:data/run1-0000000000/dataset", "label": "Dataset", "props": {"name": "a data file"}})
    doc["links"].append({"id": "lab:data/run1-0000000000/reported-in", "type": "REPORTED_IN",
                         "source": "lab:data/run1-0000000000/dataset", "target": sid, "props": {}})
    res = commons.contribution_files(doc)
    assert [f["slug"] for f in res["files"]] == two
    for f in res["files"]:
        d = f["doc"]
        assert len(commons.sources_of(d)) == 1
        ids = {n["id"] for n in d["nodes"]}
        assert all(e["source"] in ids and e["target"] in ids for e in d["links"])      # no dangling link
        assert not any(i.startswith("lab:") for i in ids)
    assert res["left_out"]["labels"].get("Dataset") == 1


def test_sources_contributed_one_after_another_fold_with_their_shared_records_and_slugs_made_file_names(folder):
    """A graph of several sources goes as one file per source and is folded one source after another into one folder
    (the intake): a shared record a value names (a yield's target) goes with the source, a shared record carries the
    file's own source's evidence only and gains the next one's, a source whose slug is no file name (a DOI's
    parentheses) gets one, its records following it, and the folder validates with all of them."""
    parts = graphparts.read_parts(REPO / "graphs/methanol-synthesis-pre1966")
    some = ["10.1016-0021-9517(65)90002-3", "10.1021-ie50232a005", "10.1246-bcsj.29.587"]
    doc = graphparts.build(graphparts.subset(parts, some))
    done = []
    for f in commons.contribution_files(doc)["files"]:
        held = {n["id"] for n in f["doc"]["nodes"]}
        assert all(ev["source"] in held for _, _, _, ev in rights.items(f["doc"]) if ev.get("source"))
        named = graphparts._strings([{k: v for k, v in (n.get("props") or {}).items() if k != "evidence"}
                                     for n in f["doc"]["nodes"]])
        assert not {i for i in named if i.startswith("ex:msyn/species/")} - held      # a value's target goes with it
        res = commons.contribute(f["doc"], folder, {"class": "in_copyright", "licence": "x", "basis": "y"}, REPO,
                                 contributor="reader", on="2026-11-30")
        commons.write(res, folder)
        done.append(res["slug"])
    assert "10.1016-0021-9517-65-90002-3" in done and (folder / "sources/10.1016-0021-9517-65-90002-3.json").is_file()
    built = graphparts.build_folder(folder)
    assert not any("(65)" in n["id"] for n in built["nodes"])
    spec = pgraph.load_spec(pgraph.spec_for(REPO, built["graph"]["schema_version"], None, built))
    assert not pgraph.validate(built, spec).errors
    shared = graphparts.read_parts(folder)["shared"]["nodes"]
    keys = [k for n in shared for k in set(commons._identity(n))]
    assert len(keys) == len(set(keys))                                                  # each shared record once
    assert len(commons.contributions(folder)) == len(some)


def test_the_explorer_keeps_quotes_of_a_source_crossref_records_under_cc_by_and_withholds_the_rest(tmp_path):
    """The explorer's Contribute asks Crossref for each source's DOI (the page has the network; the worker gets the
    answers): a source Crossref records under CC BY for its published text keeps its quotes, and its Source states the
    licence, which the commons intake reads again. Under another licence, with no answer, with an answer for another
    DOI, or with no DOI, every quote is withheld, and the file says why."""
    w, g, sid = one_source(tmp_path, "a", doi="10.9999/a.1")
    doc = load_doc(g)
    quotes = sum(1 for _, _, _, ev in rights.items(doc) if ev.get("quote"))
    def answer(url, doi="10.9999/a.1", version="vor"):
        return json.dumps({"message": {"DOI": doi.upper(), "license": [{"URL": url, "content-version": version}]}})
    cc_by = "https://creativecommons.org/licenses/by/4.0/"
    out = commons.contribution(doc, {"10.9999/a.1": answer(cc_by)}, today="2026-12-21")["files"][0]
    # the contributor's project and lab stay with them: neither their ids nor their records are sent
    kept = json.loads(json.dumps(doc))
    kept["graph"]["stewardship"] = {"access": "public", "project": "lab:project/secret", "contributed_by": ["lab:org/secret"]}
    kept["nodes"] += [{"id": "lab:project/secret", "label": "Project", "props": {"name": "secret"}}]
    kept["nodes"][0].setdefault("props", {})["stewardship"] = {"access": "public", "project": "lab:project/secret"}
    sent = commons.contribution(kept, {"10.9999/a.1": answer(cc_by)}, today="2026-12-21")["files"][0]
    assert "secret" not in json.dumps(sent["doc"]) and sent["doc"]["graph"]["stewardship"] == {"access": "public"}
    assert out["licence"] == cc_by and out["kept"] == quotes > 0 and out["withheld"] == 0 and "why" not in out
    src = commons.sources_of(out["doc"])[0]
    assert src["props"]["licence"] == cc_by and rights.claimed_rights(src)["class"] == "open"
    assert all(ev.get("quote") for _, _, _, ev in rights.items(out["doc"]))
    for registry, why in (({"10.9999/a.1": answer("https://creativecommons.org/licenses/by-nc-nd/4.0")}, "not the public domain or CC BY"),
                          ({"10.9999/a.1": answer(cc_by, version="am")}, "no licence of its published text"),
                          ({"10.9999/a.1": answer(cc_by, doi="10.9999/other")}, "did not answer"),
                          ({"10.9999/a.1": "<html>blocked</html>"}, "did not answer"),
                          ({}, "did not answer"), (None, "did not answer")):
        out = commons.contribution(doc, registry, today="2026-12-21")["files"][0]
        assert "licence" not in out and why in out["why"] and out["kept"] == 0 and out["withheld"] == quotes, registry
        assert not any(ev.get("quote") for _, _, _, ev in rights.items(out["doc"]))
    w2, g2, _ = one_source(tmp_path, "b", licensed=True)                     # no DOI: nothing to ask Crossref for
    out = commons.contribution(load_doc(g2), {"10.9999/a.1": answer(cc_by)})["files"][0]
    assert out["why"] == "the source names no DOI" and out["kept"] == 0


def test_a_source_named_only_by_its_file_is_flagged_as_not_recognizable():
    """commons.unidentified: a Source with no DOI, identifier or file digest, and no title with a year beyond its id's
    slug, could not be matched by find() if it came again; contribution() says so for the explorer's Contribute."""
    from scale import commons
    def doc(props):
        return {"graph": {}, "nodes": [{"id": "ex:pub/source/pillai-et-al-2023-design", "label": "Source", "props": props}], "links": []}
    slug = {"name": "pillai-et-al-2023-design", "title": "pillai-et-al-2023-design", "kind": "article"}
    assert commons.unidentified(doc(slug)) == ["ex:pub/source/pillai-et-al-2023-design"]
    assert commons.unidentified(doc({**slug, "year": 2023})) == ["ex:pub/source/pillai-et-al-2023-design"]
    for known in ({"doi": "10.1038/s41467-023-36322-5"}, {"text_sha256": "ab" * 32}, {"identifiers": {"patent": "US1"}},
                  {"title": "Interpretable design of Ir-free trimetallic electrocatalysts", "year": 2023}):
        assert commons.unidentified(doc({**slug, **known})) == [], known
    assert commons.contribution(doc(slug))["unidentified"] == ["ex:pub/source/pillai-et-al-2023-design"]
