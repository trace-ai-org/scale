"""The digest's `non_catalytic_results` (tools/digest.py; issue #185): failed or aborted computational experiments and
before/after (pretrained/finetuned) comparisons of an Analysis or Computation, listed next to `negative_results`
(which stays the catalytic tests' list) and rendered in section 3, never as "inactive" and never as "None recorded".

Fixtures: tests/fixtures/digest-non-catalytic/ (plain `*.json.txt` files no tool reads as a document; its README).
The wrong-column and digit-slip graphs are deliberately wrong, not author claims, and are never ingested.
"""

import copy
import json
import shutil
from pathlib import Path

import pytest

from scale.digest import digest, digest_path, render

FIX = Path(__file__).parent / "fixtures" / "digest-non-catalytic"
NEVER = FIX / "counterexamples-never-ingest"
SRC_CHEM = "ex:pub/source/chem"
SRC_UQ = "ex:pub/source/10.1038-s41524-026-02051-8"
UQ = "ex:pub/uq/10.1038-s41524-026-02051-8/"


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def dig(doc: dict) -> dict:
    return digest(doc, [])


def pair_rows(d: dict, pair_part: str = "na_adsorbed_o2") -> dict:
    """The before/after rows (rule B) of the Na-O2* pair, by record name's first word (MACE, UMA)."""
    return {r["name"].split()[0]: r for r in d.get("non_catalytic_results", [])
            if "pair" in r and pair_part in str(r["pair"])}


def _stub(label="Analysis", **props) -> dict:
    return {"id": "ex:t/node", "label": label, "props": {"name": "stub", **props}}


def _doc(*nodes, links=()) -> dict:
    return {"graph": {"title": "stub", "schema_version": "0.8.4"}, "nodes": list(nodes), "links": list(links)}


def _val(v, unit="Å"):
    return {"status": "present", "value": v, "unit": unit, "as_reported": str(v)}


# ---- rule A: an aborted or failed non-catalytic run


@pytest.fixture(scope="module")
def chem():
    return dig(load(FIX / "chemreasoner.graph.json.txt"))


def test_aborted_experiment_is_listed_with_reason_and_source(chem):
    """EXPECT pass: the aborted Llama 2 evaluation (an Experiment) is listed with its status, the record's own
    status_reason and its source; the three completed-benchmark Experiments are not."""
    rows = [r for r in chem["non_catalytic_results"] if r.get("status")]
    assert len(rows) == 1
    r = rows[0]
    assert r["record"] == "ex:pub/chemreasoner/run/llama2" and r["label"] == "Experiment"
    assert r["status"] == "aborted"
    assert "instruction following was insufficient" in r["reason"]
    assert SRC_CHEM in r["sources"]


def test_aborted_experiment_is_not_called_inactive_in_the_markdown(chem):
    """EXPECT pass: section 3 shows the run with its reason, never says the run was inactive (the record's quoted
    reason says 'not an inactive catalyst'; that quoted denial is the only place the word may occur) and does not
    say 'None recorded' in section 3."""
    md = render(chem)
    sec3 = md.split("## 3.")[1].split("\n## ")[0]
    assert "Llama 2" in sec3 and "aborted" in sec3 and "instruction following" in sec3
    assert "None recorded" not in sec3
    assert "inactive" not in sec3.replace(r["reason"] if (r := chem["non_catalytic_results"][0]).get("reason") else "", "")
    assert chem["negative_results"] == []                  # the catalytic list is untouched: no CatalyticTest here


def test_failed_without_reason_says_reason_not_recorded():
    """EXPECT pass: a failed Computation with no status_reason is listed, reason 'reason not recorded'."""
    d = dig(_doc(_stub("Computation", experiment_status="failed")))
    (r,) = d["non_catalytic_results"]
    assert r["status"] == "failed" and r["label"] == "Computation" and r["reason"] == "reason not recorded"


def test_completed_and_planned_runs_are_not_listed():
    """EXPECT pass (control): completed, planned and unset statuses are not failures."""
    d = dig(_doc(_stub("Experiment", experiment_status="completed"), {**_stub("Computation", experiment_status="planned"),
                                                                       "id": "ex:t/2"}, {**_stub("Analysis"), "id": "ex:t/3"}))
    assert d.get("non_catalytic_results", []) == []


def test_aborted_catalytic_test_is_unchanged_and_not_duplicated():
    """EXPECT pass (control): an aborted CatalyticTest stays in negative_results exactly once and does not enter
    non_catalytic_results."""
    d = dig(_doc(_stub("CatalyticTest", experiment_status="aborted", status_reason="reactor leak")))
    assert [r["why"] for r in d["negative_results"]] == [["experiment aborted"]]
    assert d.get("non_catalytic_results", []) == []
    sec3 = render(d).split("## 3.")[1].split("\n## ")[0]
    assert sec3.count("experiment aborted") == 1


# ---- rule B: before/after comparisons


@pytest.fixture(scope="module")
def uq_doc():
    return load(FIX / "uq.clean.graph.json.txt")


@pytest.fixture(scope="module")
def uq(uq_doc):
    return dig(uq_doc)


def test_mace_and_uma_degradation_pairs_are_listed(uq):
    """EXPECT pass: MACE 0.00 -> 1.40 Å and UMA 0.00 -> 0.50 Å (pretrained -> finetuned, Na-O2*, alkaline) are listed
    with the unit, the reference AIMD, the source and direction 'not stated' (no structured direction exists)."""
    rows = pair_rows(uq)
    assert set(rows) == {"MACE", "UMA"}
    for name, (before, after) in {"MACE": (0.0, 1.4), "UMA": (0.0, 0.5)}.items():
        r = rows[name]
        assert (r["before"], r["after"], r["unit"]) == (before, after, "Å")
        assert r["direction"] == "not stated"
        assert any("AIMD" in x for x in r["reference"])
        assert SRC_UQ in r["sources"]
        assert r["as_reported"] and "0.00" in str(r["as_reported"])


def test_pair_carries_the_records_note_verbatim_and_no_zero_is_measured(uq, uq_doc):
    """EXPECT pass: `note` is the record's note word for word (it says the 0.00 is at printed precision, not a
    measured zero); the pair is never worded as a measured zero or an inactivity."""
    node = next(n for n in uq_doc["nodes"] if n["id"] == UQ + "mace-alkaline")
    r = pair_rows(uq)["MACE"]
    assert r["note"] == node["props"]["note"]
    assert "not a measured zero" in r["note"]
    sec3 = render(uq).split("## 3.")[1].split("\n## ")[0]
    assert "measured zero" not in sec3.replace(r["note"], "") and "inactive" not in sec3.replace(r["note"], "")


def test_rendered_markdown_lists_both_pairs_and_no_none_recorded(uq):
    """EXPECT pass: section 3 shows MACE 0.00 -> 1.40 and UMA 0.00 -> 0.50 with AIMD and 'not stated', and not 'None
    recorded', under a sub-heading of its own."""
    md = render(uq)
    sec3 = md.split("## 3.")[1].split("\n## ")[0]
    assert "None recorded" not in sec3
    assert "MACE" in sec3 and "UMA" in sec3 and "1.4" in sec3 and "0.5" in sec3 and "AIMD" in sec3
    assert "not stated" in sec3 and "Å" in sec3
    assert "\n### " in sec3


def test_other_suffix_pairs_are_listed_only_when_both_members_and_unit_agree(uq):
    """EXPECT pass: the subsurface Au-Au and neutral-interface pairs of the same graph are listed too (both members
    present, same unit); the relative-uncertainty pair is listed with its own unit, not mixed with the distances."""
    d = uq["non_catalytic_results"]
    assert any("subsurface_au_au" in str(r.get("pair")) for r in d)
    assert any("au_adsorbed_o2" in str(r.get("pair")) for r in d)


def test_pair_with_different_units_is_not_listed(uq_doc):
    """EXPECT pass: a pair whose two members carry different units is not a comparison and is not listed (the
    other pairs stay)."""
    doc = copy.deepcopy(uq_doc)
    n = next(n for n in doc["nodes"] if n["id"] == UQ + "mace-alkaline")
    n["props"]["results"]["na_adsorbed_o2_finetuned"]["unit"] = "nm"
    assert "MACE" not in pair_rows(dig(doc))
    assert "UMA" in pair_rows(dig(doc))


def test_pair_with_one_member_missing_is_not_listed(uq_doc):
    """EXPECT pass: a *_pretrained value without its *_finetuned partner is not listed."""
    doc = copy.deepcopy(uq_doc)
    n = next(n for n in doc["nodes"] if n["id"] == UQ + "uma-alkaline")
    del n["props"]["results"]["na_adsorbed_o2_finetuned"]
    assert "UMA" not in pair_rows(dig(doc))
    assert "MACE" in pair_rows(dig(doc))


def test_pair_with_a_member_not_present_is_not_listed():
    """EXPECT pass: a member whose status is not 'present' (not_reported) has no number to compare."""
    res = {"x_pretrained": _val(0.1), "x_finetuned": {"status": "not_reported", "missing_reason": "not_curated"}}
    assert dig(_doc(_stub("Analysis", results=res))).get("non_catalytic_results", []) == []


def test_pair_on_a_catalytic_test_stays_out_of_non_catalytic_results():
    """EXPECT pass (control): rule B reads only non-CatalyticTest records."""
    res = {"y_pretrained": _val(1.0, "%"), "y_finetuned": _val(2.0, "%")}
    assert dig(_doc(_stub("CatalyticTest", results=res))).get("non_catalytic_results", []) == []


# ---- nothing to report


def test_no_such_records_still_says_what_was_examined():
    """EXPECT pass: with no failed run and no pair the list is empty and section 3 says 'None recorded' naming the
    record types examined (Experiment, Analysis, Computation as well as CatalyticTest)."""
    d = dig(_doc(_stub("Experiment", experiment_status="completed")))
    assert d["non_catalytic_results"] == [] and d["negative_results"] == []
    sec3 = render(d).split("## 3.")[1].split("\n## ")[0]
    assert "None recorded" in sec3
    for label in ("CatalyticTest", "Experiment", "Analysis", "Computation"):
        assert label in sec3


def test_none_recorded_never_appears_when_the_list_is_not_empty(chem, uq):
    """EXPECT pass: the 'None recorded' text of section 3 is absent whenever non_catalytic_results has rows."""
    for d in (chem, uq):
        assert d["non_catalytic_results"]
        assert "None recorded" not in render(d).split("## 3.")[1].split("\n## ")[0]


def test_digest_path_on_a_graph_file_carries_the_field(tmp_path):
    """EXPECT pass: through digest_path (what `scale source digest <graph>` calls) the field and its rendering are
    there; the copy is named *.graph.json only here, in a temporary folder."""
    g = tmp_path / "chem.graph.json"
    shutil.copy(FIX / "chemreasoner.graph.json.txt", g)
    d, md = digest_path(g, None, references=[])
    assert d["non_catalytic_results"] and "Llama 2" in md


# ---- counterexamples: deliberately wrong graphs (not author claims; never ingested)


def test_wrong_column_graph_is_listed_as_recorded_and_not_treated_as_reviewed():
    """EXPECT pass, and the reason it is only a minimal check: the wrong-column graph records MACE FT 0.50 (UMA's
    value) with a quote that still matches. The digest reads the document, not the source, so it lists 0.00 -> 0.50
    as recorded; it must not check, correct or bless it. The digest therefore must not say the values are
    verified or reviewed: it only lists them, and its rendering keeps pointing to the review sheet. Whether such a
    value is right is the independent column check of the review workflow (outside this change)."""
    doc = load(NEVER / "uq.wrong-column.graph.json.txt")
    d = dig(doc)
    r = pair_rows(d)["MACE"]
    assert (r["before"], r["after"]) == (0.0, 0.5)            # as recorded, wrong: 1.40 in the published table
    md = render(d)
    assert "reviewed" not in md.lower().replace("who reviews", "") or "review sheet" in md
    assert "scale review values" in md                        # the pointer to the human review stays
    assert "verified" not in md.lower()
    assert doc["graph"]["data_status"] == "research_data"      # a derived curation, never an author claim


def test_digit_slip_graph_lists_the_recorded_14_and_does_not_correct_it():
    """EXPECT pass: the digit-slip graph records 14 (printed 1.40); the digest lists 14 as recorded. The value check
    (a different tool) is what flags it, not the digest's listing."""
    d = dig(load(NEVER / "uq.digit-slip.graph.json.txt"))
    assert pair_rows(d)["MACE"]["after"] == 14


def test_counterexample_files_are_never_picked_up_as_documents():
    """EXPECT pass: no *.json or *.graph.json under the fixture folder (tools read those as documents) and the
    counterexamples' README says they are deliberately wrong."""
    assert not list(FIX.rglob("*.json"))
    readme = (FIX / "README.md").read_text(encoding="utf-8")
    assert "deliberately wrong" in readme and "never to be" in readme and "not author claims" in readme
