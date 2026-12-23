"""The graphs SCALE curates and shares (graphs/, graphs/README.md): every graph is a folder kept as parts that builds
and validates, quotes no text of a source in copyright and commits no source text."""

import pytest

from conftest import REPO, spec_of
from scale import graphparts as gp
from scale import commons, layout, pgraph, rights
from scale.util import load_doc, load_yaml

GRAPHS = REPO / layout.GRAPHS
FOLDERS = sorted(p for p in GRAPHS.iterdir() if gp.is_parts_folder(p))
METHANOL = GRAPHS / "methanol-synthesis-pre1966"


def test_the_graphs_are_the_commons_and_the_methanol_graph():
    assert [f.name for f in FOLDERS] == ["catal-commons", "methanol-synthesis-pre1966"]


REQUIRED = {"README.md", "header.json", "shared.json", "rights.yaml", "stewardship.yaml", "contributors.yaml",
            "questions.yaml", "literature"}
# sources/ holds no file until a source is added; rights/ and contributors/ hold one per contributed source
OPTIONAL = {"sources", "queries", "use-cases", "rights", "contributors"}


@pytest.mark.parametrize("folder", FOLDERS, ids=lambda f: f.name)
def test_every_graph_has_one_layout(folder):
    """Every graph folder has the same files, its parts in the folder itself (never in parts/); only catal-commons
    takes contributions (incoming/)."""
    have = {p.name for p in folder.iterdir() if not p.name.startswith(".") and not p.name.endswith(".graph.json")}
    allowed = REQUIRED | OPTIONAL | ({"incoming"} if folder.name == "catal-commons" else set())
    assert REQUIRED <= have, sorted(REQUIRED - have)
    assert have <= allowed, sorted(have - allowed)
    assert gp.parts_root(folder) == folder and (folder / "literature").is_dir()
    assert isinstance(load_yaml(folder / "contributors.yaml").get("contributions"), list)
    for p in (folder / "rights").glob("*"):                       # each named after the one source it is about
        assert p.suffix == ".yaml" and [s.rsplit("/", 1)[-1] for s in load_yaml(p)["sources"]] == [p.stem], p
    for p in (folder / "contributors").glob("*"):
        assert p.suffix == ".yaml" and [c["source"] for c in load_yaml(p)["contributions"]] == [p.stem], p


def test_catal_commons_holds_each_source_once():
    """The intake looks for a source before it folds it, on main and in the open contributions; two made at the same time
    under different slugs would both merge, since each adds files of its own. This finds them afterwards."""
    parts = gp.read_parts(REPO / layout.COMMONS)
    twice = {slug: [h["file"] for h in hits] for slug, part in parts["sources"].items()
             if len(hits := commons.find(part, parts)) > 1}
    assert not twice, twice


def test_catal_commons_pins_the_current_schema_version():
    """The graph explorer makes a contribution under the current schema, and the intake folds a graph only into a
    folder at its version or a newer one (commons.contribute): a commons left at an older version refuses every new
    contribution. So the commons moves with the schema: `scale schema bump` upgrades it for an additive change; after
    a breaking change's migration rule, `scale graph upgrade graphs/catal-commons --write`."""
    head = str(load_yaml(REPO / layout.DOMAIN / "graph" / "scale-catal.yaml")["version"])
    pinned = load_doc(REPO / layout.COMMONS / "header.json")["graph"]["schema_version"]
    assert pinned == head, (f"catal-commons pins {pinned}, the schema is {head}: run "
                            "`scale graph upgrade graphs/catal-commons --write`")


@pytest.mark.parametrize("folder", FOLDERS, ids=lambda f: f.name)
def test_every_graph_builds_validates_and_respects_each_sources_rights(folder):
    for f in ("rights.yaml", "stewardship.yaml", "README.md"):
        assert (folder / f).is_file(), f
    assert not list(folder.rglob("*.pdf")) and not (folder / "texts").exists()       # no source text is committed
    raw = load_yaml(folder / "rights.yaml")
    assert raw["limits"] == {"quote_chars": 0, "source_chars": 0}                   # no text of a source in copyright
    doc = load_doc(folder)
    assert doc["graph"]["stewardship"]["access"] == "public" and doc["graph"]["data_status"] == "research_data"
    rep = pgraph.validate(doc, spec_of(doc))
    assert rep.ok, rep.errors[:5]
    rr = rights.report(doc, rights.load_rights(folder / "rights.yaml"))
    assert rr["ok"] and rr["unlisted"] == [], rr["violations"][:5]
    assert all(r["quoted_items"] == 0 for r in rr["sources"].values() if r["class"] in rights.CAPPED)


def test_the_methanol_graph_keeps_public_domain_quotes_and_withholds_the_rest():
    doc = load_doc(METHANOL)
    parts = gp.read_parts(METHANOL)
    assert (len(parts["sources"]), len(parts["shared"]["nodes"]), len(doc["nodes"]), len(doc["links"])) == \
           (105, 261, 4866, 16584)
    rep = rights.report(doc, rights.load_rights(METHANOL / "rights.yaml"))["sources"]
    by_class = {}
    for r in rep.values():
        row = by_class.setdefault(r["class"], [0, 0, 0])
        row[0] += 1; row[1] += r["quoted_items"]; row[2] += r["withheld_items"]
    assert by_class["public_domain"][0] == 55 and by_class["public_domain"][1] > 10000
    assert by_class["in_copyright"][0] == 50 and by_class["in_copyright"][1] == 0 and by_class["in_copyright"][2] > 10000
    corpus = load_doc(METHANOL / "literature" / "sources.json")
    assert corpus["counts"]["in_scope"] == 105 and \
           {f"ex:msyn/source/{s['slug']}" for s in corpus["sources"] if s["status"] == "in_scope"} == \
           {p["source"] for p in parts["sources"].values()}
