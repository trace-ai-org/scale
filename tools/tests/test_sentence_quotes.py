"""scale.sentences and the curation tools' quotes taken from cited sentences ("7.3", "S12.4") instead of written."""

import html

import pytest
from conftest import REPO
from scale import curate, sentences
from scale.curation_tools import CurationTools
from scale.util import dump_yaml, load_yaml, match_text

LONG = ("Under the standard conditions used throughout this study, with a feed of H2/CO2/N2 in the ratio 3:1:1, "
        "a total pressure of 3 MPa and a constant space velocity, the copper catalyst gave "
        "42 % selectivity to methanol after some hours.")
TEXT = ("[page 1]\nResults. The copper catalyst (Fig. 2) was tested at 250 °C. The zinc catalyst gave 42 % "
        "selectivity to CO.\nThe hydrox-\nides were removed and the ﬁnal rate was 2.5 × 10⁻³ mol s−1. "
        "The second run ran at 500 K. A third sentence follows here.\n\n"
        f"[page 2]\n{LONG} The copper catalyst gave 31 % selectivity to CO.\n\n"
        "[page S1]\nSupporting information file: si.txt\nCalcined at 500 °C in air for 30 min. Then it was cooled "
        "to room temperature.\n\n")


def started(tmp_path, limits=None):
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "paper.txt").write_text(TEXT, encoding="utf-8")
    curate.start(tmp_path / "w", text=tmp_path / "paper.txt", repo=REPO)
    if limits is not None:
        r = tmp_path / "w" / "rights.yaml"
        data = load_yaml(r)
        data["limits"] = limits
        r.write_text(dump_yaml(data), encoding="utf-8")
    return CurationTools(tmp_path / "w", REPO, where="a test")


def claim(ct, name, **ev):
    sid = ct.info["source_id"]
    return {"id": f"{sid.replace('/source/', '/')}/claim/{name}", "label": "Claim",
            "props": {"name": name, "statement": "A statement in the curator's words.", "claim_kind": "conclusion",
                      "claim_status": "proposed", "evidence": [{"kind": "text", "source": sid, **ev}]}}


def ids(text):
    return [ln.split(" ", 1)[0] for ln in text.splitlines() if ln and not ln.startswith("[page")]


def test_sentence_ids_are_stable_and_name_supplementary_pages(tmp_path):
    ct = started(tmp_path)
    first = ct.call("read_pages", {"first": 1, "last": 2, "sentences": True})
    assert first == ct.call("read_pages", {"first": 1, "last": 2, "sentences": True})
    assert first == started(tmp_path / "again").call("read_pages", {"first": 1, "last": 2, "sentences": True})
    assert ids(first) == ["1.1", "1.2", "1.3", "1.4", "1.5", "2.1", "2.2", "S1.1", "S1.2"]
    assert "1.1 Results. The copper catalyst (Fig. 2) was tested at 250 °C." in first     # no break after "Fig."
    assert "1.4 The second run ran at 500 K." in first                                  # a unit is not an initial
    assert ids(ct.call("read_pages", {"first": 1, "last": 1, "sentences": True}))[-1] == "1.5"   # SI after the last
    assert "[page 2]\n" + LONG in ct.call("read_pages", {"first": 2, "last": 2})       # without sentences: as before
    res = ct.call("upsert", {"nodes": [claim(ct, "si", sentence="S1.1")]})
    assert res["quotes"][0]["locator"] == "p. S1"
    assert res["quotes"][0]["quote"].endswith("Calcined at 500 °C in air for 30 min.")


def test_a_cited_sentence_is_quoted_so_the_verbatim_check_finds_it(tmp_path):
    ct = started(tmp_path)
    res = ct.call("upsert", {"nodes": [claim(ct, "hyphen", sentence="1.3", locator="Results"),
                                       claim(ct, "span", sentence=["1.4", "1.5"])]})
    q = {r["record"].rsplit("/", 1)[1]: r for r in res["quotes"]}
    assert q["hyphen"]["quote"] == "The hydroxides were removed and the final rate was 2.5 × 10⁻³ mol s−1."
    assert q["hyphen"]["locator"] == "p. 1, Results"
    assert q["span"]["quote"] == "The second run ran at 500 K. A third sentence follows here."
    stored = ct.call("get_records", {"ids": [q["hyphen"]["record"]]})[0]["props"]["evidence"][0]
    assert "sentence" not in stored and stored["quote"] == q["hyphen"]["quote"]
    out = ct.call("check", {})
    assert out["quotes_checked_against_text"] and out["records"]["with_evidence"] == 2
    assert not [e for e in out["errors"] if "quote" in str(e).lower()]


def test_a_written_quote_works_as_before_and_a_quote_with_a_sentence_is_refused(tmp_path):
    ct = started(tmp_path)
    res = ct.call("upsert", {"nodes": [claim(ct, "own", locator="p. 1", quote="selectivity to CO")]})
    assert "quotes" not in res
    with pytest.raises(ValueError, match="quote or a sentence"):
        ct.call("upsert", {"nodes": [claim(ct, "both", sentence="1.2", quote="selectivity to CO", locator="p. 1")]})


@pytest.mark.parametrize("cited, why", [("1.9", "no sentence"), ("3.1", "no sentence"), ("1-2", "no sentence"),
                                         (["1.4", "2.1"], "one page"), (["1.3", "1.5"], "consecutive"),
                                         ([], "sentence id")])
def test_an_unknown_or_bad_sentence_is_an_error_and_nothing_is_written(tmp_path, cited, why):
    ct = started(tmp_path)
    before = ct.summary()
    with pytest.raises(ValueError, match=why):
        ct.call("upsert", {"nodes": [claim(ct, "ok", sentence="1.2"), claim(ct, "bad", sentence=cited)]})
    assert ct.summary() == before
    with pytest.raises(ValueError, match="page 2"):
        ct.call("upsert", {"nodes": [claim(ct, "elsewhere", sentence="1.2", locator="p. 2, Table 1")]})


def test_a_quote_is_trimmed_to_the_sources_cap(tmp_path):
    ct = started(tmp_path, limits={"quote_chars": 80})
    res = ct.call("upsert", {"nodes": [claim(ct, "long", sentence="2.1")]})["quotes"][0]
    assert len(res["quote"]) <= 80 and match_text(res["quote"]) in match_text(LONG)
    assert any("80 characters" in n for n in res["notes"])
    ct = started(tmp_path / "none", limits={"quote_chars": 0})
    res = ct.call("upsert", {"nodes": [claim(ct, "none", sentence="2.1")]})["quotes"][0]
    stored = ct.call("get_records", {"ids": [res["record"]]})[0]["props"]["evidence"][0]
    assert res["quote"] is None and "quote" not in stored and stored["locator"] == "p. 2"


def test_a_value_is_quoted_around_its_number_in_the_cited_sentence_only(tmp_path):
    ct = started(tmp_path)
    near = ct.call("upsert", {"nodes": [claim(ct, "near", sentence="2.1", around=42)]})["quotes"][0]
    assert "42 % selectivity to methanol" in near["quote"] and len(near["quote"]) < len(LONG)
    assert match_text(near["quote"]) in match_text(LONG) and "narrowed" in near["notes"][0]
    # 31 is printed in the next sentence, of another catalyst: never taken from it, the cited sentence kept whole
    miss = ct.call("upsert", {"nodes": [claim(ct, "miss", sentence="2.1", around=31)]})["quotes"][0]
    assert miss["quote"] == LONG and "not printed in sentence 2.1" in miss["notes"][0]
    # 42 % of the zinc catalyst (1.2) is not evidence for a copper value cited from 1.1
    other = ct.call("upsert", {"nodes": [claim(ct, "other", sentence="1.1", around=42)]})["quotes"][0]
    assert "zinc" not in other["quote"] and other["notes"]
    assert not [e for e in ct.call("check", {})["errors"] if "quote" in str(e).lower()]


def test_a_number_keeps_its_sign_and_its_power_of_ten():
    assert sentences.find_number("the rate was 2.5 × 10⁻³ mol s−1", 2.5e-3) is not None
    assert sentences.find_number("the rate was 2.5 × 10³ mol s−1", 2.5e-3) is None       # an exponent's sign counts
    assert sentences.find_number("the rate was 2.5 × 10^-3 mol", "2.5e-3") is not None
    assert sentences.find_number("the rate was 2.5E3 mol", 2.5e-3) is None
    assert sentences.find_number("it shifted by −0.42 V", -0.42) is not None
    assert sentences.find_number("it shifted by 0.42 V", -0.42) is None
    assert sentences.find_number("from 0.3-0.5 V", 0.5) is not None                       # a range dash, no sign
    assert sentences.find_number("from 0.3-0.5 V", -0.5) is None
    assert sentences.find_number("a yield of 142 %", 42) is None                           # not inside a number


def test_every_sentence_and_span_is_found_by_the_verbatim_check():
    table = "\n".join(f"Cu-{i} | {i * 10} | {i * 1.5:.1f} | 0.{i}5 | calcined" for i in range(1, 40))
    text = TEXT + f"[page 3]\nTable 2. Catalysts &amp; rates\n{table}\nThe e­ﬀect of Cu-\nZn is clear.\n"
    ix = sentences.SentenceIndex(text)
    whole = match_text(html.unescape(text))           # as rights.read_texts gives it to the check
    for page in ix.order:
        assert all(len(s) <= sentences.MAX_CHARS for s in ix.pages[page])
        got = [ix.get(i) for i in ix.ids(page)]
        assert all(match_text(s) in whole for s in got)
        assert match_text(ix.span(ix.ids(page))[1]) in whole
    assert ix.get(ix.ids("3")[-1]).endswith("calcined The effect of Cu-Zn is clear.")    # a table runs on: no stop
    assert ix.get("3.1").startswith("Table 2. Catalysts & rates")


def test_long_supplementary_pages_are_read_a_few_at_a_time_and_short_ones_follow_the_last_page(tmp_path):
    ct = started(tmp_path)
    assert "[page S1]" in ct.call("read_pages", {"first": 2, "last": 2})
    one = ct.call("read_pages", {"first": 1, "last": 1, "supplementary": True})
    assert one.startswith("[page S1]\n") and "Calcined at 500 °C" in one and "[page 2]" not in one
    assert ids(ct.call("read_pages", {"first": 1, "last": 9, "supplementary": True, "sentences": True})) == ["S1.1", "S1.2"]
    assert "S1-S1" in ct.call("read_pages", {"first": 5, "last": 6, "supplementary": True})
    ct.FOLLOW_CHARS = 10
    for by_sentence in (False, True):
        last = ct.call("read_pages", {"first": 2, "last": 2, "sentences": by_sentence})
        assert "[page 2]" in last and "[page S1]" not in last and "supplementary: true" in last
        assert "supplementary: true" not in ct.call("read_pages", {"first": 1, "last": 1, "sentences": by_sentence})
    assert "supplementary pages S1-S1" in ct.first()
