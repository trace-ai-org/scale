"""The graph explorer's private graphs (tools/pagelab.py, run in the browser by site/worker.js): any source added in the
page by the code of ``scale add-source``, kept as a folder its download carries, whose manifest rebuilds the graph on
the command line byte for byte. Offline: the tables are the public synthetic examples of the built-in mappings."""

import base64
import hashlib
import json
import re
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import EXAMPLES, REPO
from scale import curate, pagelab
from scale.cli import main
from scale.util import ScaleError, load_doc

X = EXAMPLES / "scale-catal/data-mapping-examples"
PROJECT, LAB = "lab:project/co2-demo", "lab:org/demo-lab"
WHEN = "2026-03-02T10:00:00Z"
ANSWERS = {
    "co2rr-fe-wide.xlsx": {"recorded_at": WHEN, "confirm": ["assumptions:co2rr-faradaic-efficiency"]},
    "thermal-tests.csv": {"recorded_at": WHEN, "confirm": ["assumptions:thermal-catalytic-test"]},
    "kinetics.csv": {"recorded_at": WHEN, "confirm": ["assumptions:kinetics-rates"]},
    "dft-energies.csv": {"confirm": ["assumptions:dft-adsorption-energy"]},
    "characterization.csv": {"recorded_at": WHEN, "confirm": ["assumptions:characterization-summary", "unit:Ni/Al (XPS)",
                                                              "unit:O/Ni (XPS)"]},
}


@pytest.fixture(autouse=True)
def _outside(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)


def b64(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode("ascii")


def test_a_table_is_read_asked_about_and_added_as_the_command_adds_it(tmp_path):
    base = tmp_path / "lab"
    made = pagelab.new(base, "g1", PROJECT, LAB, "project", "CO2RR lab data", repo=REPO)
    assert made["stewardship"]["access"] == "project" and (base / "g1/graph.json").is_file()
    st = pagelab.stage(base, "g1", "co2rr-fe-wide.xlsx", b64(X / "co2rr-fe-wide.xlsx"))
    assert st["file"] == "sources/co2rr-fe-wide.xlsx" and st["detected"]["route"] == "table" and len(st["sha256"]) == 64
    # first the questions, nothing written; the view's material: each role's column and unit, the wide columns, the
    # header, the sheets, the other kinds of table
    q = pagelab.table(base, "g1", st["file"], repo=REPO)
    before = (base / "g1/graph.json").read_bytes()
    assert q["status"] == "questions" and {x["id"] for x in q["questions"]} == {"recorded_at", "assumptions:co2rr-faradaic-efficiency"}
    assert q["roles"]["potential"] == {"column": "E (V vs RHE)", "unit": "V vs RHE", "unit_from_header": True, "score": 1.0, "by": "name"}
    assert [c["column"] for c in q["melt_columns"]["fe"]] == ["FE CO (%)", "FE H2 (%)", "FE HCOO- (%)"]
    assert [r["sheet"] for r in q["reading"]] == ["Notes", "FE", "GC calibration"] and "FE total (%)" in q["unmapped_columns"]
    assert q["template_roles"]["potential"]["required"] and {t["id"] for t in q["library"]} >= {"kinetics-rates"}
    assert q["command"].startswith("scale add-source sources/co2rr-fe-wide.xlsx --into graph.json")
    # a binding the reader changes is an option of the command, on the sheet it was read from (the page pins it)
    rebound = pagelab.table(base, "g1", st["file"], {"sheet": "FE", "bind": {"sample": "Run"}}, repo=REPO)
    assert rebound["roles"]["sample"]["by"] == "you" and "--sheet FE" in rebound["command"] and "--bind sample=Run" in rebound["command"]
    # answered: a dry run says what would be added, then the addition, recorded in the manifest
    dry = pagelab.table(base, "g1", st["file"], ANSWERS["co2rr-fe-wide.xlsx"], repo=REPO)
    assert (dry["status"], dry["records"], dry["results"], dry["verify"]["status"]) == ("dry_run", 3, 12, "verified")
    assert (base / "g1/graph.json").read_bytes() == before
    w = pagelab.table(base, "g1", st["file"], ANSWERS["co2rr-fe-wide.xlsx"], write=True, repo=REPO)
    assert w["status"] == "added" and w["mapping"] == "work/mappings/co2rr-fe-wide.co2rr-faradaic-efficiency.map.yaml"
    man = json.loads((base / "g1/manifest.json").read_text())
    step = man["steps"][-1]
    assert step["step"] == "table" and step["sha256"] == st["sha256"] and step["read"]["template"] == "co2rr-faradaic-efficiency"
    assert man["graph"]["sha256"] == pagelab.sha256((base / "g1/graph.json").read_bytes())
    assert man["schema"]["version"] and len(man["schema"]["spec_sha256"]) == 64 and man["tool"].startswith("scale-catal ")
    assert pagelab.verify(base, "g1")["datasets"][0]["status"] == "verified"


def test_the_download_rebuilds_the_graph_on_the_command_line_byte_for_byte(tmp_path, monkeypatch):
    base = tmp_path / "lab"
    pagelab.new(base, "g1", PROJECT, LAB, "project", "CO2RR lab data", repo=REPO)
    for name, opts in ANSWERS.items():
        st = pagelab.stage(base, "g1", name, b64(X / name))
        assert pagelab.table(base, "g1", st["file"], opts, write=True, repo=REPO)["status"] == "added", name
    files = pagelab.files(base, "g1")
    assert {"graph.json", "manifest.json", "rights.yaml"} <= set(files) and sum(k.startswith("work/mappings/") for k in files) == 5
    man = json.loads(base64.b64decode(files["manifest.json"]))
    # in an empty folder with sources/ copied, the manifest's commands write the same graph and mappings
    rebuilt = tmp_path / "rebuilt"
    rebuilt.mkdir()
    shutil.copytree(base / "g1/sources", rebuilt / "sources")
    monkeypatch.chdir(rebuilt)
    for cmd in man["reproduce"]["commands"]:
        args = shlex.split(cmd)
        assert args[0] == "scale"
        assert main(["--repo", str(REPO), *args[1:]]) in (0, None), cmd
    assert (rebuilt / "graph.json").read_bytes() == (base / "g1/graph.json").read_bytes()
    for m in (base / "g1/work/mappings").iterdir():
        assert (rebuilt / "work/mappings" / m.name).read_bytes() == m.read_bytes()
    # the working copy comes back whole, and nothing is written outside its folder
    pagelab.restore(base, "g2", files)
    assert (base / "g2/graph.json").read_bytes() == (base / "g1/graph.json").read_bytes()
    for bad in ("../evil.txt", "sources/..\\..\\evil.txt", "C:\\evil.txt", "/etc/evil", "a//b"):
        with pytest.raises(ScaleError, match="not a path inside"):
            pagelab.restore(base, "g3", {**files, bad: base64.b64encode(b"x").decode()})
    with pytest.raises(ScaleError, match="id"):
        pagelab.new(base, "../g", PROJECT, LAB, repo=REPO)


def test_what_a_file_is_is_read_by_the_router_and_names_stay_inside_sources(tmp_path):
    base = tmp_path / "lab"
    assert pagelab.detect(base, "t.csv", b64(X / "kinetics.csv"))["detected"] == {"route": "table", "format": "csv"}
    assert pagelab.detect(base, "g.json", b64(X / "seed.json"))["detected"]["route"] == "graph"
    assert pagelab.detect(base, "p.pdf", base64.b64encode(b"%PDF-1.4\n%%EOF\n").decode())["detected"]["route"] == "document"
    assert pagelab.detect(base, text="https://doi.org/10.1021/ABC.1")["detected"] == {"route": "document", "doi": "10.1021/abc.1", "format": "doi"}
    with pytest.raises(ScaleError, match="old.xls"):
        pagelab.detect(base, "old.xls", base64.b64encode(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1rest").decode())
    assert not (base / ".inbox").exists()
    pagelab.new(base, "g1", PROJECT, LAB, repo=REPO)
    st = pagelab.stage(base, "g1", "../../up/kinetics.csv", b64(X / "kinetics.csv"))
    assert st["file"] == "sources/kinetics.csv"
    other = pagelab.stage(base, "g1", "kinetics.csv", base64.b64encode(b"run,x\n1,2\n3,4\n5,6\n").decode())
    assert other["file"].startswith("sources/kinetics-") and other["file"] != st["file"]
    with pytest.raises(ScaleError, match="access"):
        pagelab.new(base, "g2", PROJECT, LAB, "everyone", repo=REPO)


def test_a_curated_publication_is_merged_and_a_table_links_to_it(tmp_path):
    base = tmp_path / "lab"
    pagelab.new(base, "g1", PROJECT, LAB, "project", "Paper and its data", repo=REPO)
    txt = tmp_path / "paper.txt"
    txt.write_text("[page 1]\nCO2 electroreduction on copper (a synthetic example text). Table 1 lists the DFT energies "
                   "of each adsorbate on Cu(111) and Cu(100), computed with one functional.\n")
    curate.start(tmp_path / "folder", text=txt, repo=REPO)
    doc = load_doc(next((tmp_path / "folder").glob("*.graph.json")) if not (tmp_path / "folder/graph.json").is_file()
                   else tmp_path / "folder/graph.json")
    rights_text = (tmp_path / "folder/rights.yaml").read_text() if (tmp_path / "folder/rights.yaml").is_file() else "sources: {}\n"
    res = pagelab.publication(base, "g1", "paper", doc, rights_text, {"file": "paper.txt", "model": "test"}, repo=REPO)
    assert res["status"] == "merged" and re.fullmatch(r"scale add-source sources/paper-[0-9a-f]{10}/graph\.json --into graph\.json --merge", res["command"])
    # a second curation of a file of the same name never replaces the first's (the manifest's step still replays)
    other = {**doc, "graph": {**doc["graph"], "title": "another reading"}}
    again = pagelab.publication(base, "g1", "paper", other, rights_text, {}, write=False, repo=REPO)
    assert again["command"] != res["command"] and (base / "g1" / res["command"].split()[2]).is_file()
    src = next(s["id"] for s in pagelab.sources_of(base, "g1"))
    st = pagelab.stage(base, "g1", "dft-energies.csv", b64(X / "dft-energies.csv"))
    opts = {**ANSWERS["dft-energies.csv"], "from_source": src, "locator": "Table 1", "data_rights": "in_copyright"}
    w = pagelab.table(base, "g1", st["file"], opts, write=True, repo=REPO)
    assert w["status"] == "added" and w["linked_to_source"] and f"--from-source {src}" in w["command"]
    g = load_doc(base / "g1/graph.json")
    assert any(e["type"] == "REPORTED_IN" and e["source"] == w["dataset"] and e["target"] == src for e in g["links"])
    man = json.loads((base / "g1/manifest.json").read_text())
    assert [s["step"] for s in man["steps"]] == ["new", "graph", "table"] and man["steps"][1]["publication"]["curated"]["file"] == "paper.txt"
    assert not any(p.suffix in (".txt", ".pdf") for p in (base / "g1").rglob("*"))     # the source's text is never kept


def test_without_processes_the_framework_is_still_found_by_its_git_folder(monkeypatch, tmp_path):
    """Pyodide runs no process (no git): the framework repository is then found by its .git, and a folder outside it
    is no framework."""
    from scale import datarepo

    def no_processes(*a, **k):
        raise OSError(138, "emscripten does not support processes")
    monkeypatch.setattr(datarepo.subprocess, "run", no_processes)
    assert datarepo.framework_root(REPO / "tools" / "pagelab.py") is not None
    assert datarepo.framework_root(tmp_path) is None
    with pytest.raises(ScaleError, match="framework repository"):
        pagelab.new(REPO / "work-test-lab", "g1", PROJECT, LAB, repo=REPO)
    assert not (REPO / "work-test-lab").exists()


def _rebuild(tmp_path, base, gid, monkeypatch):
    """The download's commands, run in an empty folder with sources/ copied: the graph they write, as bytes."""
    man = json.loads((base / gid / "manifest.json").read_text())
    rebuilt = tmp_path / f"rebuilt-{gid}"
    rebuilt.mkdir()
    shutil.copytree(base / gid / "sources", rebuilt / "sources")
    monkeypatch.chdir(rebuilt)
    for cmd in man["reproduce"]["commands"]:
        args = shlex.split(cmd)
        assert main(["--repo", str(REPO), *args[1:]]) in (0, None), cmd
    return (rebuilt / "graph.json").read_bytes()


def test_a_private_graph_is_renamed_and_its_download_still_rebuilds_byte_for_byte(tmp_path, monkeypatch):
    """The explorer's rename (the pencil on a private graph's card): the graph's title and its manifest's first command
    change together, so the download names the graph anew and its commands still write it byte for byte; its id,
    folder and records stay. An empty or overlong name, or a graph that is not there, is refused."""
    base = tmp_path / "lab"
    pagelab.new(base, "g1", PROJECT, LAB, "project", "CO2RR lab data", repo=REPO)
    st = pagelab.stage(base, "g1", "thermal-tests.csv", b64(X / "thermal-tests.csv"))
    pagelab.table(base, "g1", st["file"], ANSWERS["thermal-tests.csv"], write=True, repo=REPO)
    before = load_doc(base / "g1/graph.json")
    res = pagelab.rename(base, "g1", "  Thermal   tests, 2026 ", repo=REPO)
    after = load_doc(base / "g1/graph.json")
    assert res["title"] == after["graph"]["title"] == "Thermal tests, 2026" == res["manifest"]["graph"]["title"]
    assert after["nodes"] == before["nodes"] and after["graph"]["graph_id"] == before["graph"]["graph_id"]
    assert "'--title=Thermal tests, 2026'" in res["manifest"]["steps"][0]["command"]
    assert _rebuild(tmp_path, base, "g1", monkeypatch) == (base / "g1/graph.json").read_bytes()
    # a name with a quote, a non-ASCII letter or a leading dash still rebuilds: --title=NAME is one word
    monkeypatch.chdir(tmp_path)
    for name in ("Ni's tests – 2026", "-Ni/Al2O3, --draft"):
        cmd = pagelab.rename(base, "g1", name, repo=REPO)["manifest"]["steps"][0]["command"]
        assert cmd.count("--title") == 1 and load_doc(base / "g1/graph.json")["graph"]["title"] == name
        shutil.rmtree(tmp_path / "rebuilt-g1")
        assert _rebuild(tmp_path, base, "g1", monkeypatch) == (base / "g1/graph.json").read_bytes(), name
        monkeypatch.chdir(tmp_path)
    for bad, why in (("   ", "give the graph a name"), ("x" * 201, "at most 200")):
        with pytest.raises(ScaleError, match=why):
            pagelab.rename(base, "g1", bad, repo=REPO)
    with pytest.raises(ScaleError, match="no private graph"):
        pagelab.rename(base, "g9", "Anything", repo=REPO)
    # a manifest that does not start with scale data new could not name it anew: refused, the graph left as it was
    man = json.loads((base / "g1/manifest.json").read_text())
    (base / "g1/manifest.json").write_text(json.dumps({**man, "steps": man["steps"][1:]}))
    before = (base / "g1/graph.json").read_bytes()
    with pytest.raises(ScaleError, match="does not start with scale data new"):
        pagelab.rename(base, "g1", "Another", repo=REPO)
    assert (base / "g1/graph.json").read_bytes() == before


def test_a_batch_of_a_paper_two_tables_and_a_graph_rebuilds_byte_for_byte(tmp_path, monkeypatch):
    base = tmp_path / "lab"
    pagelab.new(base, "topic", PROJECT, LAB, "project", "A topic together", repo=REPO)
    # a graph made elsewhere (another run of the kinetics bench), merged first, as the explorer's batch does
    other = tmp_path / "other"
    other.mkdir()
    (other / "kinetics-run2.csv").write_text((X / "kinetics.csv").read_text().replace("K1,", "K4,").replace("K2,", "K5,")
                                              .replace("K3,", "K6,").replace("493", "523"))
    monkeypatch.chdir(other)
    assert main(["--repo", str(REPO), "data", "new", "merge-me.json", "--project", PROJECT, "--contributor", LAB]) in (0, None)
    assert main(["--repo", str(REPO), "add-source", "kinetics-run2.csv", "--into", "merge-me.json", "--recorded-at", WHEN,
                 "--confirm", "assumptions:kinetics-rates"]) in (0, None)
    st = pagelab.stage(base, "topic", "merge-me.json", b64(other / "merge-me.json"))
    assert pagelab.graph(base, "topic", st["file"], write=True, repo=REPO)["status"] == "merged"
    for name in ("thermal-tests.csv", "dft-energies.csv"):
        st = pagelab.stage(base, "topic", name, b64(X / name))
        assert pagelab.table(base, "topic", st["file"], ANSWERS[name], write=True, repo=REPO)["status"] == "added"
    txt = tmp_path / "paper.txt"
    txt.write_text("[page 1]\nCO2 methanation over nickel (a synthetic example text). The conversion was 46.2 % at 300 C "
                   "and 10 bar over Ni-Al2O3, with CH4 the main product in every run of the series.\n")
    curate.start(tmp_path / "folder", text=txt, repo=REPO)
    folder = tmp_path / "folder"
    res = pagelab.publication(base, "topic", "paper", load_doc(folder / "graph.json" if (folder / "graph.json").is_file() else next(folder.glob("*.graph.json"))),
                              (tmp_path / "folder/rights.yaml").read_text(), {"file": "paper.txt"}, repo=REPO)
    assert res["status"] == "merged"
    man = json.loads((base / "topic/manifest.json").read_text())
    assert [s["step"] for s in man["steps"]] == ["new", "graph", "table", "table", "graph"]
    assert _rebuild(tmp_path, base, "topic", monkeypatch) == (base / "topic/graph.json").read_bytes()


def test_the_command_takes_several_sources_into_one_document_up_to_ten(tmp_path, capsys):
    assert main(["--repo", str(REPO), "data", "new", "g.json", "--project", PROJECT, "--contributor", LAB]) in (0, None)
    for name in ("kinetics.csv", "dft-energies.csv"):
        shutil.copy(X / name, tmp_path / name)
    capsys.readouterr()
    # each source on its own: the tables ask (a recording time, the assumptions), nothing is guessed, the run says so
    code = main(["--repo", str(REPO), "add-source", "kinetics.csv", "dft-energies.csv", "--into", "g.json",
                 "--confirm", "assumptions:dft-adsorption-energy"])
    out = capsys.readouterr().out
    assert code == 1 and "1 of 2 sources added into g.json: PARTIAL" in out and "kinetics.csv: table" in out
    assert any(n["label"] == "Dataset" for n in load_doc(tmp_path / "g.json")["nodes"])     # the DFT table went in
    # a graph in the same run merges (as the explorer's batch does), while the tables keep their own options
    assert main(["--repo", str(REPO), "data", "new", "other.json", "--project", PROJECT, "--contributor", LAB]) in (0, None)
    assert main(["--repo", str(REPO), "add-source", "dft-energies.csv", "--into", "other.json", "--confirm",
                 "assumptions:dft-adsorption-energy"]) in (0, None)
    capsys.readouterr()
    assert main(["--repo", str(REPO), "data", "new", "h.json", "--project", PROJECT, "--contributor", LAB]) in (0, None)
    code = main(["--repo", str(REPO), "add-source", "other.json", "kinetics.csv", "--into", "h.json"])
    out = capsys.readouterr().out
    assert code == 1 and "1 of 2 sources added into h.json: PARTIAL" in out and "other.json: graph" in out
    assert main(["--repo", str(REPO), "add-source", *(["kinetics.csv"] * 6), "--into", "g.json"]) not in (0, None)
    assert "at most 5 files or DOIs" in "".join(capsys.readouterr())


def test_a_file_that_did_not_go_in_leaves_the_private_graph(tmp_path):
    base = tmp_path / "lab"
    pagelab.new(base, "g1", PROJECT, LAB, repo=REPO)
    st = pagelab.stage(base, "g1", "kinetics.csv", b64(X / "kinetics.csv"))
    assert pagelab.unstage(base, "g1", st["file"])["removed"] and "sources/kinetics.csv" not in pagelab.files(base, "g1")
    st = pagelab.stage(base, "g1", "dft-energies.csv", b64(X / "dft-energies.csv"))
    pagelab.table(base, "g1", st["file"], ANSWERS["dft-energies.csv"], write=True, repo=REPO)
    assert not pagelab.unstage(base, "g1", st["file"])["removed"]          # one a step names stays
    with pytest.raises(ScaleError, match="not a file under"):
        pagelab.unstage(base, "g1", "graph.json")


def test_a_bundles_document_of_an_older_schema_merges_moved_up_and_a_newer_one_is_refused(tmp_path, monkeypatch):
    """pagelab.bundle merges the scale-catal document a kg-bundle ships into a private graph: one pinning an older schema
    version is moved up to the private graph's (as scale graph migrate moves it), kept byte for byte under sources/
    with its rights, and the download rebuilds it on the command line; one pinning a newer version is refused, nothing
    of it kept."""
    from scale import graphparts
    base = tmp_path / "lab"
    made = pagelab.new(base, "g1", PROJECT, LAB, "public", "Seed", repo=REPO)
    pub = REPO / "graphs" / "methanol-synthesis-pre1966"
    old = graphparts.build(graphparts.subset(graphparts.read_parts(pub), ["10.1246-bcsj.29.587"]))
    old = {**old, "graph": {**old["graph"], "schema_version": "0.8.2"}}         # a bundle made under an older version
    assert old["graph"]["schema_version"] != made["schema_version"]
    text, rights_text = json.dumps(old), (pub / "rights.yaml").read_text()
    res = pagelab.bundle(base, "g1", "seed_v1.0.0.zip", text, rights_text, about={"bundle_id": "seed"}, repo=REPO)
    assert res["status"] == "merged" and res["migrated_from"] == old["graph"]["schema_version"]
    assert load_doc(base / "g1/graph.json")["graph"]["schema_version"] == made["schema_version"]
    step = json.loads((base / "g1/manifest.json").read_text())["steps"][-1]
    assert step["bundle"]["bundle_id"] == "seed" and (base / "g1" / step["file"]).read_text() == text
    assert "ex:msyn/source/10.1246-bcsj.29.587" in (base / "g1/rights.yaml").read_text()
    assert _rebuild(tmp_path, base, "g1", monkeypatch) == (base / "g1/graph.json").read_bytes()
    newer = {**old, "graph": {**old["graph"], "schema_version": "99.0.0"}}
    before = sorted(p.name for p in (base / "g1/sources").iterdir())
    with pytest.raises(ScaleError, match="newer than this schema's head"):
        pagelab.bundle(base, "g1", "newer.zip", json.dumps(newer), rights_text, repo=REPO)
    assert sorted(p.name for p in (base / "g1/sources").iterdir()) == before
    with pytest.raises(ScaleError, match="not a scale-catal document"):
        pagelab.bundle(base, "g1", "x.zip", json.dumps({"nodes": []}), "", repo=REPO)


def test_a_public_copy_is_made_anew_with_the_sources_the_reader_chose(tmp_path, monkeypatch):
    """Make public: a graph's access is fixed when it is made, so a private graph becomes public as a new copy made by
    its own steps with only the sources the reader chose; the original is untouched, a table of the reader's own data
    stays out unless chosen, and the copy's manifest rebuilds it."""
    base = tmp_path / "lab"
    pagelab.new(base, "mine", PROJECT, LAB, "institution", "Paper and my data", repo=REPO)
    st = pagelab.stage(base, "mine", "thermal-tests.csv", b64(X / "thermal-tests.csv"))
    assert pagelab.table(base, "mine", st["file"], ANSWERS["thermal-tests.csv"], write=True, repo=REPO)["status"] == "added"
    txt = tmp_path / "paper.txt"
    txt.write_text("[page 1]\nCO2 methanation over nickel (a synthetic example text). The conversion was 46.2 % at 300 C "
                   "and 10 bar over Ni-Al2O3, with CH4 the main product in every run of the series.\n")
    curate.start(tmp_path / "folder", text=txt, repo=REPO)
    folder = tmp_path / "folder"
    doc = load_doc(folder / "graph.json" if (folder / "graph.json").is_file() else next(folder.glob("*.graph.json")))
    assert pagelab.publication(base, "mine", "paper", doc, (folder / "rights.yaml").read_text(), {"file": "paper.txt"},
                               repo=REPO)["status"] == "merged"
    before = pagelab.files(base, "mine")
    steps = json.loads((base / "mine/manifest.json").read_text())["steps"]
    assert [s["step"] for s in steps] == ["new", "table", "graph"]
    # the paper alone: a new graph, public, the table's records not in it
    res = pagelab.public_copy(base, "mine", "mine-public", [2], repo=REPO)
    assert res["id"] == "mine-public" and res["steps"] == [2] and res["restricted"] == 0
    assert res["title"] == "Paper and my data (public)"
    pub = load_doc(base / "mine-public/graph.json")
    assert pub["graph"]["stewardship"]["access"] == "public"
    assert any(n["label"] == "Source" for n in pub["nodes"]) and not any(n["label"] == "Dataset" for n in pub["nodes"])
    man = json.loads((base / "mine-public/manifest.json").read_text())
    assert [s["step"] for s in man["steps"]] == ["new", "graph"] and "--access public" in man["steps"][0]["command"]
    assert man["steps"][1]["publication"]["curated"]["file"] == "paper.txt"
    assert not (base / "mine-public/sources/thermal-tests.csv").exists()
    assert _rebuild(tmp_path, base, "mine-public", monkeypatch) == (base / "mine-public/graph.json").read_bytes()
    # the original is untouched; still private
    assert pagelab.files(base, "mine") == before
    assert load_doc(base / "mine/graph.json")["graph"]["stewardship"]["access"] == "institution"
    # a paper curated into the private graph took its stewardship, as the explorer curates it: public in the copy
    st = load_doc(base / "mine/graph.json")["graph"]["stewardship"]
    txt.write_text(txt.read_text().replace("nickel", "cobalt"))
    curate.start(tmp_path / "bound", text=txt, repo=REPO, stewardship=dict(st))
    bound = load_doc(tmp_path / "bound/graph.json" if (tmp_path / "bound/graph.json").is_file() else next((tmp_path / "bound").glob("*.graph.json")))
    pagelab.new(base, "own", PROJECT, LAB, "institution", "Bound", repo=REPO)
    assert pagelab.publication(base, "own", "paper", bound, (tmp_path / "bound/rights.yaml").read_text(), {}, repo=REPO)["status"] == "merged"
    assert pagelab.public_copy(base, "own", "own-public", [1], repo=REPO)["restricted"] == 0
    assert load_doc(base / "own/graph.json")["graph"]["stewardship"]["access"] == "institution"
    assert _rebuild(tmp_path, base, "own-public", monkeypatch) == (base / "own-public/graph.json").read_bytes()
    # the table too, when the reader chooses it
    both = pagelab.public_copy(base, "mine", "mine-all", [1, 2], title="Everything", repo=REPO)
    assert both["title"] == "Everything" and any(n["label"] == "Dataset" for n in load_doc(base / "mine-all/graph.json")["nodes"])
    # refused, with nothing made: no step, a step out of range, the same id
    for bad, msg in (([], "at least one"), ([7], "steps 1 to 2"), ([0], "steps 1 to 2")):
        with pytest.raises(ScaleError, match=msg):
            pagelab.public_copy(base, "mine", "nope", bad, repo=REPO)
    with pytest.raises(ScaleError, match="another id"):
        pagelab.public_copy(base, "mine", "mine", [2], repo=REPO)
    assert not (base / "nope").exists()


def test_a_papers_supporting_files_are_read_as_its_pages_s1_s2_and_a_table_keeps_its_columns(tmp_path):
    import io
    import zipfile
    b64 = lambda b: base64.b64encode(b).decode()  # noqa: E731
    csv = pagelab.supporting(tmp_path, "rates.csv", b64(b"catalyst,T,rate\nPt/C,300,\n"), repo=REPO)
    assert csv["pages"] == ["catalyst,T,rate\nPt/C,300,\n"] and csv["sha256"] == hashlib.sha256(b"catalyst,T,rate\nPt/C,300,\n").hexdigest()
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:                # B2 is empty, so Excel leaves it out
        z.writestr("xl/worksheets/sheet1.xml", f"<worksheet {ns}><sheetData>"
                   '<row><c r="A1" t="inlineStr"><is><t>catalyst</t></is></c><c r="B1" t="inlineStr"><is><t>T</t></is></c>'
                   '<c r="C1" t="inlineStr"><is><t>rate</t></is></c></row>'
                   '<row><c r="A2" t="inlineStr"><is><t>Pt/C</t></is></c><c r="C2"><v>4.2</v></c></row></sheetData></worksheet>')
    xlsx = pagelab.supporting(tmp_path, "rates.xlsx", b64(buf.getvalue()), repo=REPO)
    assert xlsx["pages"] == ["## sheet1\ncatalyst | T | rate\nPt/C |  | 4.2"]
    assert "too long" in pagelab.supporting(tmp_path, "big.csv", b64(b"1,2\n" * 60_000), repo=REPO)["why"]
    assert pagelab.supporting(tmp_path, "film.mp4", b64(b"x"), repo=REPO)["why"]
    assert pagelab.supporting(tmp_path, "broken.xlsx", b64(b"not a zip"), repo=REPO)["why"].startswith("unreadable")
    assert pagelab.supporting(tmp_path, "blank.txt", b64(b" "), repo=REPO)["why"] == "it holds no text"
    assert not (tmp_path / ".supporting").exists()
    text = tmp_path / "p.txt"
    text.write_text("[page 1]\nThe paper.\n", encoding="utf-8")
    got = pagelab.add_supporting(text, [{"name": "si.pdf", "sha256": "a", "pages": ["one", "two"]}, csv], repo=REPO)
    assert [f["pages"] for f in got] == ["S1-S2", "S3"]
    # the same text as the page sends with a private copy (site/privatecopy.js)
    node = shutil.which("node")
    if node:
        script = (f"import {{ supportingText }} from {json.dumps((REPO / 'site/privatecopy.js').as_uri())};\n"
                  f"process.stdout.write(supportingText({json.dumps([{'name': 'si.pdf', 'pages': ['one', 'two']}, csv])}));")
        page = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
        assert text.read_text(encoding="utf-8") == "[page 1]\nThe paper.\n\n" + page.stdout, page.stderr
