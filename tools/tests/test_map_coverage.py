"""Figures and tables of the document map that no value cites and no gap explains (tools/docmap.py coverage; scale
source check warns of them, never fails on them): a covered figure, an uncited table, a figure covered by a gap, a
figure listed as holding no values, a source with no map. The maps are written by hand: no PDF is needed."""

import json

from conftest import REPO
from scale import curate, docmap, layout
from scale.util import load_doc, write_canonical

SID = "ex:pub/source/paper"
MAP = {"format": docmap.FORMAT, "source": "paper", "not_mapped": [],
       "pdfs": [{"role": "article", "file": "paper.pdf", "sha256": "0" * 64, "pages": ["1", "6"]},
                {"role": "supporting_information", "file": "a.pdf", "sha256": "1" * 64, "pages": ["S1", "S2"]},
                {"role": "supporting_information", "file": "b.pdf", "sha256": "2" * 64, "pages": ["S3", "S3"]}],
       "figures": [{"key": "fig1", "id": "fig1", "label": "Figure 1", "page": "2", "caption_page": "2", "pdf": 0,
                    "kind": "vector", "region": [0.1, 0.1, 0.9, 0.5], "caption": "Figure 1. Conversion."},
                   {"key": "fig2", "id": "fig2", "label": "Figure 2", "page": "3", "caption_page": "3", "pdf": 0,
                    "kind": "raster", "region": [0.1, 0.1, 0.9, 0.5], "caption": "Figure 2. Micrographs."},
                   {"key": "fig3", "id": "fig3", "label": "Figure 3", "page": "4", "caption_page": "5", "pdf": 0,
                    "kind": "unmapped", "region": None, "caption": "Figure 3. Stability."},
                   {"key": "figS1@S1", "id": "figS1", "label": "Figure S1", "page": "S1", "caption_page": "S1",
                    "pdf": 1, "kind": "vector", "region": [0.1, 0.1, 0.9, 0.5], "caption": "Figure S1. XRD."},
                   {"key": "figS1@S3", "id": "figS1", "label": "Figure S1", "page": "S3", "caption_page": "S3",
                    "pdf": 2, "kind": "vector", "region": [0.1, 0.1, 0.9, 0.5], "caption": "Figure S1. Raman."}],
       "tables": [{"key": "tab1", "id": "tab1", "label": "Table 1", "page": "6", "caption_page": "6", "pdf": 0,
                   "mapped": True, "caption": "Table 1. Results.",
                   "segments": [{"page": "6", "tsv": "work/tables/tab1.tsv"}]}]}


def value(v, *ev):
    return {"status": "present", "value": v, "unit": "%", "evidence_ids": list(ev)}


def ev(i, locator, kind="figure"):
    return {"id": i, "source": SID, "locator": locator, "kind": kind}


def graph(*records):
    return {"graph": {}, "nodes": [{"id": SID, "label": "Source", "props": {}}, *records], "links": []}


def test_a_value_citing_a_figure_covers_it_and_an_uncited_table_is_warned_of():
    rec = {"id": "ex:pub/paper/test1", "label": "CatalyticTest",
           "props": {"conversion": value(12.5, "e1"), "evidence": [ev("e1", "p. 2, Figure 1b"),
                                                                   ev("e2", "p. 6, Table 1", "table")]}}
    out = docmap.coverage(MAP, graph(rec))
    keys = [u["key"] for u in out["uncovered"]]
    assert "fig1" not in keys and out["covered"]["values"] == 1
    # Table 1 is cited, but by no value: still uncovered, and the warning says it is cited otherwise
    assert "tab1" in keys
    tab = next(u for u in out["uncovered"] if u["key"] == "tab1")
    assert tab["cited_otherwise"] == 1 and tab["drawn"] == "grid"
    w = next(x for x in out["warnings"] if "map tab1" in x)
    assert w.startswith("Table 1 (map tab1, p. 6, grid): no value cites it") and "no_values" in w


def test_a_gap_or_a_no_values_mark_covers_a_figure():
    rec = {"id": "ex:pub/paper/test1", "label": "CatalyticTest",
           "props": {"selectivity": {"status": "not_reported", "missing_reason": "ambiguous_in_source",
                                     "note": "Fig. 3: the curves overlap", "evidence_ids": []},
                     "evidence": [ev("e1", "p. S1, Figure S1")]}}
    gap = {"id": "GAP-1", "kind": "extraction_error", "about": "Table 1, column 'Y' has no unit"}
    out = docmap.coverage(MAP, graph(rec), [gap], {"Figure 2": "TEM micrographs, no values"})
    keys = {u["key"] for u in out["uncovered"]}
    assert not {"fig2", "fig3", "tab1"} & keys
    assert out["covered"] == {"values": 0, "gaps": 3, "no_values": 1}
    # two SI files print Figure S1: the locator's page says which one the not_reported value's evidence names
    assert "figS1@S1" not in keys and "figS1@S3" in keys


def test_locators_name_ranges_supplementary_figures_and_plain_numbers_on_si_pages():
    assert docmap.refs("p. 4, Table 2, row 3") == {"tab2"}
    assert docmap.refs("Supplementary Figs. 3-5") == {"figS3", "figS4", "figS5"}
    assert docmap.refs("p. S5, Figure 3a") == {"figS3"}
    assert docmap.refs("Figures 2a,b and 4") == {"fig2", "fig4"}
    assert docmap.refs("p. 3, Fig. S2c") == {"figS2"}
    assert docmap.refs("p. 3, Methods") == set()
    assert docmap.refs("SI p. 3, Table 1") == {"tabS1"} and docmap.refs("p. 2, Tab. 2") == {"tab2"}
    assert docmap.refs("Fig. 2a–c and 5") == {"fig2", "fig5"}
    assert docmap.refs("Figure 2 shows no axis numbers") == {"fig2"}
    # a number after the list is a condition, not a figure: it never covers a figure nobody read
    assert docmap.refs("p. 4, Fig. 2, 5 wt% Cu") == {"fig2"}
    assert docmap.refs("p. 3, Table 1, 2nd row") == {"tab1"}
    assert docmap.refs("Figure 3 and 4 h on stream") == {"fig3"}


def test_a_value_without_evidence_ids_covers_only_its_records_one_evidence_item():
    one = {"id": "ex:pub/paper/a", "label": "CatalyticTest",
           "props": {"conversion": {"status": "present", "value": 1.0, "unit": "%"},
                     "evidence": [ev("e1", "p. 2, Figure 1")]}}
    several = {"id": "ex:pub/paper/b", "label": "CatalyticTest",
               "props": {"conversion": {"status": "present", "value": 2.0, "unit": "%"},
                         "evidence": [ev("e1", "p. 3, Figure 2"), ev("e2", "p. 6, Table 1", "table")]}}
    keys = {u["key"] for u in docmap.coverage(MAP, graph(one, several))["uncovered"]}
    assert "fig1" not in keys and {"fig2", "tab1"} <= keys


def _folder(tmp_path):
    (tmp_path / "paper.txt").write_text("[page 1]\nThe catalyst converted 12.5 % of the feed.\n", encoding="utf-8")
    res = curate.start(tmp_path / "w", text=tmp_path / "paper.txt", repo=REPO)
    return tmp_path / "w", tmp_path / "w" / res["graph"]


def test_source_check_warns_of_uncovered_map_items_and_never_fails_on_them(tmp_path):
    d, g = _folder(tmp_path)
    plain = curate.check(d, REPO)
    assert plain["ok"] and plain["coverage"] is None and not any("map " in w for w in plain["warnings"])
    (d / layout.SOURCE_MAP).write_text("{ not json")                 # an unreadable map: as if there were none
    assert curate.check(d, REPO)["coverage"] is None
    write_canonical(d / layout.SOURCE_MAP, MAP)
    out = curate.check(d, REPO)
    assert out["ok"] and out["coverage"]["items"] == 6 and len(out["coverage"]["uncovered"]) == 6
    assert sum("no value cites it" in w for w in out["warnings"]) == 6
    # the model curating through the agent tools sees them apart from the other warnings, which are cut at 20
    from scale.curation_tools import short_check
    assert len(short_check({**out, "warnings": ["w"] * 30})["uncovered_figures_and_tables"]) == 6
    (d / layout.SOURCE_REPORT).write_text(json.dumps({"result": "curated", "no_values": [
        {"item": "Figure 2", "reason": "micrographs"}, "fig3", "Figure S1 (p. S1)", "p. S3, Figure S1"]}))
    (d / layout.SOURCE_GAPS).mkdir(parents=True)
    (d / layout.SOURCE_GAPS / "GAP-1.json").write_text(json.dumps({"kind": "extraction_error",
                                                                    "about": "Table 1: no units"}))
    doc = load_doc(g)
    doc["nodes"].append({"id": "ex:pub/paper/test1", "label": "CatalyticTest", "props": {
        "conversion": value(12.5, "e1"),
        "evidence": [{"id": "e1", "source": doc["nodes"][0]["id"], "locator": "p. 2, Figure 1", "kind": "figure"}]}})
    write_canonical(g, doc)
    out = curate.check(d, REPO)
    assert out["coverage"]["uncovered"] == [] and out["coverage"]["covered"] == {"values": 1, "gaps": 1,
                                                                                  "no_values": 4}
