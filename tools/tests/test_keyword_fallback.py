"""Evidence search without numpy (a plain install): a pure-Python keyword index with the numpy index's words and BM25,
so search, a plan's text and retrieval still find quotes by their words, and say that vectors were not used."""

import pytest

from scale import passages
from scale.util import ScaleError

pytest.importorskip("numpy")
from test_graph_search_query import doc  # noqa: E402,F401  (fixture)


def no_numpy(monkeypatch):
    def refuse():
        raise ScaleError("vector search needs numpy: pip install numpy")
    monkeypatch.setattr(passages, "_np", refuse)


def test_keyword_search_without_numpy_ranks_as_the_numpy_index_does(doc, tmp_path, monkeypatch):  # noqa: F811
    full = passages.Index.build(passages.evidence_items(doc))
    want = [(h["id"], h["keyword"]) for h in full.search("copper catalyst methanol", k=5, mode="keyword")]
    no_numpy(monkeypatch)
    ix = passages.index_for(tmp_path / "none", doc)
    assert isinstance(ix, passages.KeywordIndex) and ix.keyword_only
    got = [(h["id"], h["keyword"]) for h in ix.search("copper catalyst methanol", k=5, mode="hybrid")]
    assert got == want                                       # the same words, the same BM25, the same order
    assert [h["id"] for h in ix.search("CO", k=5)] != [h["id"] for h in ix.search("Co", k=5)] or not ix.search("Co", k=5)


def test_a_search_says_when_it_ran_on_keywords_only(doc, tmp_path, monkeypatch):  # noqa: F811
    from scale.api import ScaleToolkit
    from scale.util import write_canonical
    write_canonical(tmp_path / "g.json", doc)
    no_numpy(monkeypatch)
    res = ScaleToolkit(workspace=tmp_path).call("search", {"path": "g.json", "query": "sulfur poisons copper", "k": 3})
    assert res["mode"] == "keyword" and "numpy is not installed" in res["note"] and res["hits"]


def test_a_text_plan_says_when_it_ran_on_keywords_only(doc, monkeypatch):  # noqa: F811
    from conftest import GRAPH_MANIFEST
    from scale import pgraph, pgraph_query
    spec = pgraph.load_spec(GRAPH_MANIFEST)
    no_numpy(monkeypatch)
    ix = passages.KeywordIndex(passages.evidence_items(doc))
    plan = {"match": {"label": "CatalyticTest", "as": "test"}, "text": {"query": "copper catalyst", "mode": "vector"}}
    res = pgraph_query.run(doc, spec, plan, ix)
    text = next(s for s in res["coverage"]["steps"] if s["kind"] == "text")
    assert text["mode"] == "keyword" and text["requested_mode"] == "vector"
    assert any("keywords only" in x for x in res["limitations"])
    assert res["search"] == "keyword-only"                      # which search ran, said at the top of the result
    assert "search" not in pgraph_query.run(doc, spec, {"match": {"label": "CatalyticTest", "as": "test"}})
