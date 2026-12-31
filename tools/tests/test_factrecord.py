"""The fact record (tools/factrecord.py): what code accounts for, with a scripted model in place of a real one."""

import json
import re

import pytest

from scale import factrecord
from scale.factrecord import (Recorder, _label, as_folder, as_text, changed, cite_again, copied, fact_line, gaps, in_tables,
                              inventory, key_parts, layout_facts, main, noted, parse, picture_facts, printed, problem,
                              reference_list, reword, running_heads)

TEXT = """[page 1]
The Cu/ZnO catalyst was tested at 250 °C and 50 bar in a fixed-bed reactor.

The conversion reached 12.5 % after 3 h (Fig. 2), which suggests that zinc keeps the copper dispersed.

Earlier work reported 8 % on plain copper [14].

Correspondence should be addressed to the authors.
"""


@pytest.fixture()
def folder(tmp_path):
    (tmp_path / "work" / "texts").mkdir(parents=True)
    (tmp_path / "work" / "texts" / "p.txt").write_text(TEXT, encoding="utf-8")
    (tmp_path / "source.json").write_text(json.dumps({"doi": "10.1/x", "slug": "p", "metadata": {"title": "A test"}}))
    return tmp_path


class Scripted:
    def __init__(self, **answers):
        self.answers, self.tasks = answers, []

    def __call__(self, messages):
        task = messages[-1]["content"]
        self.tasks.append(task)
        for key, words in (("names", "List the names"), ("facts", "Write the facts of sentences"),
                           ("gaps", "The record misses these"), ("claims", "List every claim"),
                           ("missing", "A second reader listed"), ("thin", "leave something of it out"), ("check", "each with its facts"), ("lacks", "says the record lacks"), ("fixes", "A checker says")):
            if words in task:
                a = self.answers.get(key, "none")
                if isinstance(a, Exception):
                    raise a
                return a
        raise AssertionError(task[:200])


FACTS = """1.1 | C | Cu/ZnO | temperature | 250 | °C | catalytic test
1.2 | R | Cu/ZnO | conversion | 12.5 | % | 250 °C, 50 bar
1.3 | R* | Cu | conversion | 8 | % | ref 14
- 1.4 | boilerplate"""


def test_a_number_no_fact_holds_goes_back_once_and_is_reported_when_it_stays_out(folder):
    m = Scripted(names="Cu/ZnO | the catalyst | 1.1", facts=FACTS, gaps="1.1 | C | Cu/ZnO | pressure | 50 | bar | catalytic test")
    rec = Recorder(folder, m).run()
    sent = next(t for t in m.tasks if "The record misses these" in t)
    assert "1.1: numbers not recorded: 50" in sent and "1.2: numbers not recorded: 3" in sent and "1.4" not in sent.split("misses")[1]
    assert rec["not_captured"]["numbers"] == {"1.2": ["3"]} and rec["not_captured"]["sentences"] == []
    c = rec["counts"]
    assert (c["numbers"], c["numbers_in_facts"], c["numbers_not_captured"]) == (5, 4, 1)      # Fig. 2 and [14] are labels
    assert c["cited"] == 1 and rec["set_aside"] == {"1.4": "boilerplate"}
    assert json.loads((folder / "work/facts/record.json").read_text()) == json.loads(json.dumps(rec))


def test_a_value_its_sentence_does_not_print_is_sent_back_and_marked_when_it_stays(folder):
    m = Scripted(facts=FACTS.replace("250 | °C", "260 | °C"), gaps="none")
    rec = Recorder(folder, m).run()
    assert "do not print 260" in next(t for t in m.tasks if "The record misses these" in t)
    assert [f["value"] for f in rec["facts"] if "problem" in f] == ["260"]


def test_the_checker_corrects_drops_or_disputes(folder):
    m = Scripted(facts=FACTS, gaps="none", check="0: WRONG not the temperature\n1: WRONG other sample\n2: WRONG no such value",
                 fixes="0: 1.1 | C | Cu/ZnO | pressure | 50 | bar | test\n1: keep\n2: drop")
    rec = Recorder(folder, m).run()
    assert [f.get("check", "") for f in rec["facts"]] == ["corrected", "disputed: other sample"]
    assert rec["counts"]["dropped"] == 1 and rec["not_captured"]["sentences"] == ["1.3"]


def test_a_second_reading_adds_the_claim_the_record_lacks(folder):
    m = Scripted(facts=FACTS, claims="1.2 | zinc disperses copper | suggested",
                 missing="1.2 | K | Cu/ZnO | Zinc hinders sintering of copper | - | - | suggested; from the conversion")
    rec = Recorder(folder, m, second_claims=True).run()
    claim = next(f for f in rec["facts"] if f["type"] == "claim")
    assert claim["from"] == "second reading" and claim["strength"] == "suggested"
    assert rec["counts"]["second_reading"] == {"listed": 1, "added": 1}


def test_a_failed_call_is_named_and_its_sentences_are_not_captured(folder):
    rec = Recorder(folder, Scripted(facts=RuntimeError("no text")), gap_parts=0).run()
    assert rec["failed_calls"][0].startswith("facts1") and rec["not_captured"]["sentences"] == ["1.1", "1.2", "1.3", "1.4"]
    assert rec["counts"]["numbers_not_captured"] == 5


def test_parse_reads_ranges_marks_cited_and_refuses_unknown_sentences():
    known = {"1.1", "1.2", "1.3"}
    facts, aside, bad = parse("1.1-1.3 | K* | X | says so | - | - | shown; ref 2\n9.9 | R | X | y | 1 | V | -\n- 1.2 | repeat", known)
    assert facts[0]["sentences"] == ["1.1", "1.2", "1.3"] and facts[0]["cited"] and facts[0]["strength"] == "shown"
    assert aside == {"1.2": "repeat"} and len(bad) == 1
    assert parse(fact_line(facts[0]), known)[0] == facts


def test_a_copied_run_of_words_and_a_changed_sign_of_digits(folder):
    ix = inventory(folder)["index"]
    f = parse("1.2 | K | Cu/ZnO | which suggests that zinc keeps the copper dispersed | - | - | suggested", {"1.2"})[0][0]
    assert problem(f, ix).startswith("copied words") and copied("zinc keeps copper apart", ix.get("1.2")) is None


def test_numbers_that_only_label_are_not_listed():
    assert [p for p, _ in printed("As in Fig. 3 and Table 2 [12], the rate was 4.5 at 300 K (ref. 9).")] == ["4.5", "300"]


def test_methods_after_the_reference_list_are_kept():
    body = [(f"1.{i}", "The rate rose.") for i in range(1, 11)]
    refs = [("2.1", "References 1. A. B., J. Catal. 12, 3 (2001).")] + [(f"2.{i}", f"C. D., Science {i} (2010).") for i in range(2, 12)]
    methods = [(f"3.{i}", "The powder was dried.") for i in range(1, 11)]
    got = reference_list(body + refs + methods)
    assert {s for s, _ in refs} <= got and "3.5" not in got and "1.5" not in got


def test_code_writes_the_cells_and_points_and_lists_what_is_unexplained():
    inv = {"tables": {"tab1": {"caption": "", "page": "4", "header": ["Sample", "FE (%)", "j", "Ref"],
                               "rows": [["Cu", "43", "10", "This work"], ["Ag", "90", "-", "12"]]}},
           "figures": {"fig2": {"page": "3", "panels": [{"panel": "a", "read": {"series": [
               {"id": "s1", "markers": [{"x": -0.8, "y": 40}, {"x": -0.9, "y": 43}]}, {"id": "s2", "markers": [{"x": 1, "y": 2}]}]}},
               {"panel": "b", "refused": "no axes"}]}}}
    facts, left = layout_facts("T tab1 | subject | [0]\nT tab1 | cited | [3]\nT tab1 | [1] | CO faradaic efficiency | % | -\n"
                               "F fig2a:s1 | Cu | CO faradaic efficiency | % | potential | V vs RHE | 0.1 M KHCO3", inv)
    assert [(f["subject"], f["value"], f["cited"]) for f in facts if "table" in f] == [
        ("Cu", "43", False), ("Cu", "10", False), ("Ag", "90", True)]
    assert [f["points"] for f in facts if "figure" in f] == [[[-0.8, 40], [-0.9, 43]], [[1, 2]]]
    assert len(left) == 3 and "column [2] j" in left[0] and "fig2a:s2" in left[1] and "no axes" in left[2]


def test_the_record_reads_as_page_texts(folder, capsys):
    Recorder(folder, Scripted(names="Cu/ZnO | the catalyst | 1.1", facts=FACTS, gaps="none")).run()
    assert main(["text", str(folder)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("[page 1]") and "Result: Cu/ZnO: conversion = 12.5 %; 250 °C, 50 bar [p. 1]." in out
    assert "Result of a cited work" in out and "Correspondence" not in out
    assert as_text({"title": "t", "names": [], "facts": []}).count("[page") == 1
    assert gaps({"sentences": [], "references": set()}, [], {}) == ([], {})


def test_the_claude_client_caches_the_source_and_refuses_a_cut_answer():
    from types import SimpleNamespace as N

    from scale.factrecord import claude_client
    seen, stop = {}, ["end_turn"]

    class Stream:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get_final_message(self):
            return N(content=[N(type="thinking"), N(type="text", text="ok")], stop_reason=stop[0], usage=N(
                input_tokens=10, cache_read_input_tokens=90, cache_creation_input_tokens=None, output_tokens=5))

    def stream(**kw):
        seen.update(kw)
        return Stream()
    fake = N(messages=N(stream=stream), beta=N(messages=N(stream=stream)))
    call = claude_client("claude-haiku-5-5", "low", client=fake)
    ask = [{"role": "system", "content": "S"}, {"role": "user", "content": "U"}]
    assert call(ask) == "ok" and call.last.usage["prompt"] == 100 and call.last.usage["cached"] == 90
    assert seen["system"][0]["cache_control"] and seen["output_config"] == {"effort": "low"} and "fallbacks" not in seen
    stop[0] = "max_tokens"
    with pytest.raises(RuntimeError, match="max_tokens"):
        claude_client("claude-opus-5-6", client=fake)(ask)
    assert seen["fallbacks"] == "default"


def test_a_slipped_sentence_id_is_put_right_when_one_sentence_near_prints_the_value(folder):
    ix = inventory(folder)["index"]
    f = parse("1.3 | R | Cu/ZnO | conversion | 12.5 | % | 3 h", {"1.3"})[0][0]
    assert problem(f, ix) and cite_again(f, ix) and f["sentences"] == ["1.2"] and problem(f, ix) is None
    h = parse("1.2 | R | Cu/ZnO | conversion | 12.5 | % | 3 h", {"1.2"})[0][0]
    assert not cite_again(h, ix)                          # its sentence prints it: never moved
    g = parse("1.3 | R | Cu/ZnO | conversion | 99 | % | 3 h", {"1.3"})[0][0]
    assert not cite_again(g, ix) and "99" in problem(g, ix)


def test_the_numbers_of_a_running_head_are_set_aside():
    sents = [(f"{p}.1", f"Scientific Reports (2021) 11:11136 | https://doi.org/10.1038/s1 {p} The rate was 4{p}.5 at 300 K.")
             for p in range(1, 5)]
    heads = running_heads(sents)
    assert {"2021", "11136"} <= heads["2.1"] and "42.5" not in heads["2.1"]
    assert running_heads([("3.1", "3 Vol.:(0123456789) The rate was 5.")]) == {"3.1": {"3", "0123456789"}}


def test_a_statement_the_checker_misses_is_added(folder):
    m = Scripted(facts=FACTS, gaps="none", check="MISSING 1.1 | the reactor type",
                 lacks="1.1 | C | Cu/ZnO | reactor | fixed-bed | - | catalytic test")
    rec = Recorder(folder, m).run()
    assert rec["counts"]["found_missing"] == 1 and rec["facts"][-1]["value"] == "fixed-bed"
    assert "reactor type" in next(t for t in m.tasks if "says the record lacks" in t)


def test_what_an_image_shows_beside_its_points_is_recorded_as_read_by_eye():
    got = picture_facts("a | O | GDE | cracks across the surface | - | - | SEM\n- | C | SEM | scale bar | 30 | µm | -\nnone", "fig4", "5")
    assert [(f["picture"], f["value"], f["read"]) for f in got] == [("fig4a", None, "by eye, once"), ("fig4", "30", "by eye, once")]


def test_a_folder_made_from_a_record_gives_its_cells_and_points_to_a_curation(tmp_path):
    from conftest import REPO
    from scale.build import Builder
    from scale.figurerows import read_figures, summary
    from scale.lines import compile_lines
    base = {"type": "result", "cited": False, "context": "0.1 M KHCO3", "sentences": []}
    rec = {"title": "A test", "names": [], "facts": [
        {**base, "type": "condition", "subject": "Cu", "statement": "electrolyte", "value": "0.1", "unit": "M", "sentences": ["1.1"]},
        {**base, "subject": "Cu", "statement": "CO faradaic efficiency", "value": "43", "unit": "%", "table": "tab1:1:1", "page": "4"},
        {**base, "subject": "Cu", "statement": "CO faradaic efficiency", "value": None, "unit": "%", "figure": "fig2a:s1",
         "page": "3", "x": "potential", "x_unit": "V vs RHE", "points": [[-0.8, 40], [-0.9, 43.5]]}]}
    out = as_folder(rec, tmp_path / "w", REPO)
    readings = read_figures(out)
    assert "panel fig2a" in summary(readings) and "m2 (-0.9, 43.5)" in summary(readings)
    b = Builder(out, REPO)
    problems = compile_lines(b, """test/t1 CatalyticTest @1.2 | name="t1"; test_kind=activity
var/fe Variable @1.2 | name="CO faradaic efficiency"; scale=quantitative; quantity_kind=faradaic_efficiency
SERIES fig2a:s1 -> test/t1.result_values | variable=var/fe; unit=%; x="potential"; x_unit=V vs RHE; name="CO faradaic efficiency"
TABLE tab1:1 -> test/t1.result_values | 1=var/fe
""", readings)
    vals = [v["value"] for v in b.nodes[b.rid("test/t1")]["props"]["result_values"]]
    assert problems == [] and sorted(vals) == [40, 43, 43.5]


def test_an_axis_label_gives_its_unit_when_no_one_describes_the_series():
    assert _label("COCE (%)") == ["COCE", "%"] and _label("E / V vs RHE") == ["E", "V vs RHE"]
    assert _label("j (mA cm(geo)-2)") == ["j", "mA cm(geo)-2"] and _label("intensity") == ["intensity", "-"]


def test_the_checker_puts_a_wrong_citation_right_but_not_onto_a_sentence_without_the_value(folder):
    facts = FACTS.replace("- 1.4 | boilerplate", "1.4 | O | Cu/ZnO | stable in the test | - | - | -")
    rec = Recorder(folder, Scripted(facts=facts, gaps="none", check="3: CITE 1.2\n1: CITE 1.4")).run()
    assert [f["sentences"] for f in rec["facts"]] == [["1.1"], ["1.2"], ["1.3"], ["1.2"]]
    assert rec["counts"]["cited_again"] == 1


def test_one_call_reads_the_points_and_the_rest_of_an_image(folder, monkeypatch):
    from scale import rasterfigure
    d = folder / "work" / "figures" / "raster"
    d.mkdir(parents=True, exist_ok=True)
    listed = []
    for name in ("fig1", "fig2"):
        (d / f"{name}.png").write_bytes(b"x")
        (d / f"{name}.md").write_text(rasterfigure.PROMPT.format(job=name, caption="c"))
        listed.append({"job": name, "png": str(d / f"{name}.png")})
    (d / "jobs.json").write_text(json.dumps(listed))
    monkeypatch.setattr(rasterfigure, "jobs", lambda *a: listed)
    asked = []

    def reader(messages):
        asked.append(messages[0]["content"][0]["text"])
        return 'none "a micrograph"\n- | C | SEM | scale bar | 30 | µm | -' if "`fig2`" in asked[-1] else 's1 "Cu" 1 2 0.1'
    r = Recorder(folder, Scripted(facts=FACTS), figure_reader=reader, openai=True)
    assert len(asked) == 2 and [f["value"] for f in r.pictures] == ["30"]       # one reading each
    assert "|" not in (d / "fig2.r1.txt").read_text() and not (d / "fig2.r2.txt").is_file()


def test_a_plot_called_nothing_is_asked_for_once_more(folder, monkeypatch):
    from scale import rasterfigure
    d = folder / "work" / "figures" / "raster"
    d.mkdir(parents=True, exist_ok=True)
    (d / "fig1.png").write_bytes(b"x")
    (d / "fig1.md").write_text(rasterfigure.PROMPT.format(job="fig1", caption="c"))
    listed = [{"job": "fig1", "png": str(d / "fig1.png")}]
    (d / "jobs.json").write_text(json.dumps(listed))
    monkeypatch.setattr(rasterfigure, "jobs", lambda *a: listed)
    answers = ['none "a line plot of current versus potential"', 'series s1 "Cu" marker left #ff0000\ns1: 1 2; 3 4']
    Recorder(folder, Scripted(facts=FACTS), figure_reader=lambda m: answers.pop(0), openai=True)
    assert not answers and "s1: 1 2; 3 4" in (d / "fig1.r1.txt").read_text()


def test_a_correction_names_only_the_fields_that_change():
    f = parse("1.2 | R | Cu/ZnO | conversion | 12.5 | % | after 3 h", {"1.1", "1.2", "1.3"})[0][0]
    assert changed(f, "value=13 | context=after 4 h") == "1.2 | R | Cu/ZnO | conversion | 13 | % | after 4 h"
    whole = "1.2 | R | Cu | conversion | 12.5 | % | -"
    assert changed(f, whole) == whole and changed(f, "keep") == "keep"
    # the fields named with a colon, all of them or the first few of a whole line; a colon inside a plain line names nothing
    assert changed(f, "sentences: 1.3 | type: R | subject: Cu | statement: conversion | value: 13 | unit: - | context: -") == "1.3 | R | Cu | conversion | 13 | - | -"
    assert changed(f, "sentences: 1.3 | type: C | subject: Cu | pressure | 50 | bar | test: at 250 °C") == "1.3 | C | Cu | pressure | 50 | bar | test: at 250 °C"
    assert changed(f, "value: 13 | unit: K") == "1.2 | R | Cu/ZnO | conversion | 13 | K | after 3 h"
    odd = "1.2 | R | Cu | conversion | 12.5 | % | value: read off"
    assert changed(f, odd) == odd


def test_a_table_row_run_into_the_text_is_held_by_the_table_and_a_skipped_item_goes_back_once_more(folder):
    tables = {"tab1": {"page": "4", "rows": [["Cu", "1.5", "2.5", "3.5"], ["Ag", "4.5", "5.5", "6.5"]]}}
    sents = [("4.1", "Cu 1.5 2.5 3.5 Ag 4.5 5.5 6.5"), ("4.2", "The rate was 1.5 at 300 K, 2 bar, 5 h and 7 mL.")]
    assert in_tables(sents, tables) == {"4.1": []}
    m = Scripted(facts="1.1 | C | Cu/ZnO | temperature | 250 | °C | -", gaps="none")
    Recorder(folder, m, gap_parts=1).run()
    assert sum("The record misses these" in t for t in m.tasks) == 2


def test_a_reference_list_without_its_heading_is_found():
    body = [(f"1.{i}", f"The rate rose with temperature in run {i}.") for i in range(1, 21)]
    refs = [(f"2.{i}", f"[{i}] A.B. Smith, C. Jones, J. Catal. {i} (2018) 764–771, https://doi.org/10.1/x{i}.") for i in range(1, 16)]
    assert reference_list(body + refs) == {s for s, _ in refs} and reference_list(body) == set()


def test_digits_run_together_after_a_ten_are_not_a_power():
    from scale.sentences import numbers
    assert numbers("intensity 5 × 10^4567 counts and 3 K")


def test_a_sentence_whose_words_no_fact_holds_is_thin():
    from scale.factrecord import thin
    body = [("1.1", "The ink was sonicated for 30 min to disperse the agglomerated nanoparticles evenly before spraying onto paper."),
            ("1.2", "Copper gave ethylene with a high selectivity.")]
    fact = {"subject": "ink", "statement": "sonicated", "value": "30", "unit": "min", "context": "", "sentences": ["1.1"]}
    full = {"subject": "ink", "statement": "sonicated to disperse agglomerated nanoparticles evenly before spraying on paper", "value": "30",
            "unit": "min", "context": "", "sentences": ["1.1"]}
    copper = {"subject": "Copper", "statement": "high selectivity to ethylene", "value": None, "unit": None, "context": "", "sentences": ["1.2"]}
    assert list(thin(body, [fact, copper])) == ["1.1"] and "agglomerated" in thin(body, [fact, copper])["1.1"]
    assert thin(body, [full, copper]) == {} and thin(body, [fact, copper], but={"1.1"}) == {}


def test_a_curve_keeps_its_peaks():
    from scale.factrecord import shape
    v = [[k, 100.0 if k == 333 else 0.001 * k] for k in range(1000)]
    kept = shape(v)
    assert 333 in kept and 0 in kept and 999 in kept and len(kept) < 50
    assert shape(v[:20]) == list(range(20))


def test_a_thin_sentence_goes_back_with_its_facts_and_what_it_lacks_is_added(tmp_path, folder):
    m = Scripted(facts=FACTS, gaps="none", check="none", thin="1.1 | P | Cu/ZnO | reduced in hydrogen first | - | - | -")
    m2 = Recorder(folder, m)
    m2.body = [("1.1", "The Cu/ZnO catalyst underwent careful overnight reduction inside flowing hydrogen beforehand at 250 °C."), *m2.body[1:]]
    rec = m2.run()
    sent = next(t for t in m.tasks if "leave something of it out" in t)
    assert "has: C | Cu/ZnO | temperature" in sent and "hydrogen" in sent.split("in no fact:")[1]
    assert any(f.get("from") == "thin sentence" for f in rec["facts"]) and rec["counts"]["thin_sentences"] >= 1


def test_what_an_image_shows_is_kept_however_its_panel_is_written():
    got = picture_facts("R | Purge gas | N2:O2 ratio | 4:1 | - | -\npanel a | M | Al2O3 | scale bar | 50 | µm | SEM\n(b) | O | Fe2O3 | smooth lumps | - | - | -\n"
                        "a, b | O | both | porous | - | - | SEM\n- | C | SEM | voltage | 3 | kV | -\nseries s1: 1 2; 3 4\nnone \"a plot\"", "fig1", "4")
    assert [(f["picture"], f["value"]) for f in got] == [("fig1", "4:1"), ("fig1a", "50"), ("fig1b", None), ("fig1a", None), ("fig1", "3")]
    assert got[3]["context"] == "SEM; panels a, b"


def test_a_running_head_with_the_page_number_is_no_fact():
    from scale.factrecord import running_heads
    sents = [(f"{p}.1", f"Catalysts 2022, 12, 740 {p} of 15 {w} at {300 + p * 7} K.")
             for p, w in zip(range(2, 8), ("The rate rose", "In plasma, tar went", "Yields fell", "All samples lost mass", "No coke formed", "Ozone built up"))]
    heads = running_heads(sents)
    assert all({"2022", "12", "740", "15"} <= heads[f"{p}.1"] and str(300 + p * 7) not in heads[f"{p}.1"] for p in range(2, 8))


def test_the_ticks_of_an_axis_are_no_facts():
    from scale.factrecord import printed
    assert [n for n, _ in printed("Weight (%) 100 200 300 400 500 600 90 92 94 96 98 Temperature (°C) at 350 °C")] == ["350"]
    assert [n for n, _ in printed("The yields were 12 15 22 31 40 and 7")] == ["12", "15", "22", "31", "40", "7"]


def test_the_second_look_sees_the_image_and_the_notes(tmp_path, monkeypatch):
    from scale import factrecord as fr
    asked, r = [], fr.Recorder.__new__(fr.Recorder)
    r.folder, r.work, r.workers, r.measure, r.calls, r.failed, r.pictures, r.looks = tmp_path, tmp_path, 1, True, [], [], [], 2
    r.guard, r.turns = fr.threading.Lock(), {}
    (tmp_path / "work/figures/raster").mkdir(parents=True)
    monkeypatch.setattr(fr, "read_tables", lambda *a: None)
    monkeypatch.setattr(fr.rasterfigure, "jobs", lambda *a: None)
    monkeypatch.setattr(fr.figurerows, "read_figures", lambda *a: [])
    monkeypatch.setattr(fr.docmap, "load", lambda *a: {"figures": [{"key": "fig1", "page": 2}]})
    image = {"type": "image_url", "image_url": {"url": "x"}}
    monkeypatch.setattr(fr.rasterfigure, "read", lambda folder, look, n, **k: n == 1 and look is not None and not asked and look(
        [{"role": "user", "content": [image, {"type": "text", "text": "figure panel `fig1`"}]}]))
    said = iter(["a | M | powder | shape | cubes | - | SEM", "a | M | scale bar | length | 50 | nm | SEM\nnone"])

    def reader(messages):
        asked.append(messages[0]["content"])
        return next(said)
    r.read_panels(reader, True, 1)
    assert [f["value"] for f in r.pictures] == ["cubes", "50"]
    assert image in asked[1] and "cubes" in asked[1][-1]["text"]


def test_a_fact_written_as_a_list_item_is_a_fact():
    facts, aside, bad = parse("- 1.1 | R* | NTP | removal efficiency | 82 | % | ref 3\n* 1.2 | K | DBD | common method | - | - | shown\n- 1.3 | keywords",
                              {"1.1", "1.2", "1.3"})
    assert [(f["sentences"], f["cited"]) for f in facts] == [(["1.1"], True), (["1.2"], False)] and aside == {"1.3": "keywords"} and not bad


def test_a_sentence_set_aside_as_background_is_asked_for_again():
    from scale.factrecord import held_back
    body = [("1.1", "Biodegradation methods have limitations in decomposition time, energy efficiency and adsorption capacity."), ("1.2", "Jane Roe, Department of Chemistry, Example University, Springfield, Freedonia")]
    assert held_back(body, {"1.1": "general background", "1.2": "author affiliations"}) == {"1.1"}


def test_the_rows_of_a_table_run_into_the_text_are_not_read_a_second_time(folder, monkeypatch):
    from scale import factrecord as fr
    whole = fr.inventory
    monkeypatch.setattr(fr, "inventory", lambda f, *a: {**whole(f, *a), "in_tables": {"1.2": []}})
    m = Scripted(facts=FACTS.replace("1.2 | R | Cu/ZnO | conversion | 12.5 | % | 250 °C, 50 bar\n", ""), gaps="none",
                 check="MISSING 1.2 | the conversion\nMISSING 1.1 | the reactor type",
                 lacks="1.1 | C | Cu/ZnO | reactor | fixed-bed | - | test\n1.2 | R | Cu/ZnO | conversion | 12.5 | % | -")
    rec = Recorder(folder, m).run()
    assert "[1.2]" not in next(t for t in m.tasks if "each with its facts" in t)
    assert not any(f["sentences"] == ["1.2"] for f in rec["facts"]) and any(f["value"] == "fixed-bed" for f in rec["facts"])


def test_an_empty_answer_is_asked_for_again_and_a_lost_one_makes_the_record_incomplete(folder):
    class Once(Scripted):
        failed = 0

        def __call__(self, messages):
            if "Write the facts of sentences" in messages[-1]["content"] and self.failed < self.fails:
                self.failed += 1
                raise RuntimeError("m gave no text (finish_reason stop)")
            return super().__call__(messages)
    for fails, whole in ((1, True), (2, True), (6, False)):   # asked again, in halves, and then given up
        m = Once(facts=FACTS, gaps="none")
        m.fails = fails
        rec = Recorder(folder, m).run()
        assert rec["complete"] is whole and bool(rec["failed_calls"]) is not whole


def test_a_readers_remark_is_kept_as_a_fact_and_a_remark_on_the_reading_is_not():
    text = ('panel b\naxes x="a" y="b"\nseries s1 "x" curve left #000000\ns1: 1 2; 3 4\n'
            "- The barrier is highest on the second surface, about 1.7 eV above the start.\n"
            "The second image shows only panel b, whose left edge is cut off here.")
    got = picture_facts(noted(text), "fig2", "4")
    assert [(f["picture"], f["type"]) for f in got] == [("fig2b", "observation")] and "1.7 eV" in got[0]["statement"]
    assert noted(noted(text)) == noted(text)


def test_copied_words_are_put_otherwise_and_a_changed_number_is_refused():
    source = "The electrode was washed with ethanol and then dried inside another vacuum oven at 80 °C for 12 h before use."
    facts = [{"statement": "electrode was washed with ethanol and then dried inside another vacuum oven at 80 °C", "context": ""},
             {"statement": "washed with ethanol and then dried inside another vacuum oven at 80 °C for 12 h", "context": ""}, {"statement": "drying time", "context": "vacuum"}]
    asked = []

    def ask(task):
        asked.append(task)
        return "1. ethanol wash, then drying at 80 °C under vacuum\n2. vacuum drying after an ethanol wash: 80 °C, 13 h"
    assert reword(facts, source, ask) == 1
    assert facts[0]["statement"] == "ethanol wash, then drying at 80 °C under vacuum" and "problem" not in facts[0]
    assert facts[1]["statement"].endswith("12 h") and facts[1]["problem"].startswith("copied words")
    assert len(asked) == 2 and "drying time" not in asked[0]


def test_a_part_too_long_for_one_answer_is_asked_in_halves(folder):
    class Short(Scripted):
        def __call__(self, messages):
            task = messages[-1]["content"]
            if "Write the facts of sentences 1.1 to 1.4" in task:
                self.tasks.append(task)
                raise RuntimeError("m gave no text (finish_reason length)")
            return super().__call__(messages)
    m = Short(names="Cu/ZnO | the catalyst | 1.1", facts=FACTS)
    rec = Recorder(folder, m).run()
    asked = [t for t in m.tasks if "Write the facts of sentences" in t]
    assert any("1.1 to 1.2" in t for t in asked) and any("1.3 to 1.4" in t for t in asked)
    assert rec["complete"] and any(f["statement"] == "conversion" for f in rec["facts"])


def test_a_remark_that_names_its_panel_is_kept_and_a_heading_of_the_answer_is_not():
    got = noted("panel a\ns1: 1 2\nOther facts:\nPanel D: the scale bar reads 2 nm and bright spots are single atoms")
    assert got.splitlines()[:2] == ["panel a", "s1: 1 2"] and len(got.splitlines()) == 3
    fact = picture_facts(got, "fig2", "3")[0]
    assert fact["picture"] == "fig2d" and "2 nm" in fact["statement"]


def test_only_images_that_facts_cannot_stand_for_are_kept():
    def part(name, points=0, text="", unsettled=()):
        return {"key": "fig1", "name": name, "panel": name, "region": [0, 0, 1, 1], "points": points, "text": text, "unsettled": list(unsettled)}
    asked = []

    def ask(task):
        asked.append(task)
        return "1. micrograph\n2. scheme\n3. plot\n4. plot\n5. map\n7. spectrum\n8. fragment"
    keep, drop = key_parts([part("a", text="round particles"), part("b", text="a cell design"), part("c", 9, "rises"),
                            part("d", 9, "ten curves", ["curves lie on each other"]), part("e", 4, "a colour map"), part("f"),
                            part("g", text="something"), part("h", text="curves on a log axis"), part("i", text="tick labels only")], ask)
    assert {p["name"]: p["why"].split(":")[0] for p in keep} == {
        "a": "a micrograph", "d": "not settled", "e": "a map", "f": "not read", "g": "of no known kind", "h": "a spectrum without values"}
    assert [d["panel"] for d in drop] == ["b", "c", "i"] and len(asked) == 1


@pytest.mark.parametrize("said, read", [("Step\tCost\nx\t174 986\ny\t2.1 × 10^3", "by eye"), ("Step\tCost\tArea\nx\t6.81\t107\ny\t174 986\t2.1 × 10^3", "by eye"),
                                        ("Step\tCost\nx\t174 968\ny\t2.1 × 10^4", "refused")])
def test_a_table_read_from_its_picture_is_taken_with_its_numbers_set_otherwise_and_refused_with_others(tmp_path, monkeypatch, said, read):
    from scale import factrecord as fr
    (tmp_path / "work/texts").mkdir(parents=True)
    (tmp_path / "work/texts/p.txt").write_text("[page 1]\nTable 1. Costs. x 174986 and y 2.1 × 103 were found. 6.81 107 728.67\n")
    (tmp_path / "work/doc_map.json").write_text(json.dumps({"format": "scale-docmap/1", "figures": [], "tables": [{"key": "tab1", "page": "1", "pdf_page": 1}]}))
    monkeypatch.setattr(fr.figurerows, "_pdf_path", lambda *a: tmp_path / "p.pdf")
    monkeypatch.setattr(fr.sourcetext, "render_page", lambda *a: b"png")
    fr.read_tables(tmp_path, lambda messages: said)
    assert json.loads((tmp_path / "work/doc_map.json").read_text())["tables"][0]["read"] == read


def test_a_picture_note_with_a_field_too_many_is_put_in_place():
    f = factrecord.picture_facts("f | O | R | Cu-Se peak | maximum (red) | 2.2 | Å", "fig4", 6)[0]
    assert (f["subject"], f["statement"], f["value"], f["unit"], f["context"]) == ("Cu-Se peak", "maximum (red)", "2.2", "Å", "")
    f = factrecord.picture_facts("a | O | scheme | layer thickness | drawn to scale | 30 | µm", "fig1", 2)[0]
    assert (f["subject"], f["statement"], f["value"], f["unit"]) == ("scheme", "layer thickness: drawn to scale", "30", "µm")
    for line in ("a | O | O | label | red sphere | - | -", "a | R | Cu | size | 5 | nm | by eye", "a | R | Cu | size | 5 | 10 | -"):
        f = factrecord.picture_facts(line, "fig1", 2)[0]
        assert factrecord.in_place(f) == f and f["subject"] in ("O", "Cu")
    for value in ("3e5", "1:3", "below 1", "(111)", "47 (CO), 12 (CH4)"):    # "1" is how a reader writes no unit
        f = factrecord.picture_facts(f"a | R | Cu | conductivity | {value} | 1 | at 300 K", "fig1", 2)[0]
        assert (f["value"], f["unit"]) == (value, "1")
    f = factrecord.picture_facts("a | R | C | 1s peak | main | 284.8 | eV", "fig1", 2)[0]
    assert (f["subject"], f["value"], f["unit"]) == ("C", "284.8", "eV")
    f = factrecord.picture_facts("a | R | Cu | peak | maximum | 2.2 | dashed line", "fig1", 2)[0]
    assert (f["value"], f["unit"], f["context"]) == ("2.2", None, "dashed line")


def picture(subject, statement, value=None, unit=None, context="", key="fig2a"):
    return {"type": "observation", "cited": False, "subject": subject, "statement": statement, "value": value, "unit": unit,
            "context": context, "sentences": [], "picture": key, "page": "3", "read": "by eye, once"}


NAMES = ("Cu-300 | a catalyst | 1.1", "Cu-200 | a catalyst | 1.2", "Fe0 | iron metal | 1.3", "CuO + ZnO | a mixture | 1.4", "Co | cobalt | 1.5",
         "CO | a gas | 1.6", "Cu/C | a catalyst | 1.7")


def named(facts, *answers, names=NAMES, captions=None, drawn=()):
    asked, left = [], list(answers)

    def ask(jobs):
        asked.append(jobs)
        return [left.pop(0) if left else "" for _ in jobs]
    got, open_ = factrecord.name_samples(facts, list(names), {"fig2": "XANES of Cu-300 and Bi powder; Bi3+ peak"} if captions is None else captions,
                                         list(drawn), ask)
    return got, asked, open_


def test_a_picture_note_gets_the_sample_it_is_of():
    facts = [picture("the figure", "peaks near 40"), picture("dashed line", "highest value", "5", "eV"), picture("Cu-300", "smooth"),
             picture("upper trace", "flat"), picture("left peak", "sharp"), picture("O", "distribution", "even"), picture("top", "dark"),
             picture("Cu-300, Cu-200", "both flat")]
    got, asked, open_ = named(facts, "1 | Cu-300\n2 | cu-300 + Cu-200\n3 | Bi powder\n4 | Ni foam\n5 | Cu-200\n6 | -")
    assert [(f["subject"], f["statement"]) for f in got] == [
        ("Cu-300", "peaks near 40"), ("Cu-300, Cu-200", "highest value (dashed line)"), ("Cu-300", "smooth"),
        ("Bi powder", "upper trace: flat"), ("left peak", "sharp"),       # Ni foam stands nowhere: not taken
        ("Cu-200", "distribution (O)"), ("top", "dark"), ("Cu-300, Cu-200", "both flat")]
    assert got[1]["value"] == "5" and not open_ and len(asked) == 1
    assert "smooth" not in asked[0][0][1] and "both flat" not in asked[0][0][1]       # a note that names its samples is not asked


@pytest.mark.parametrize("subject, statement, answer", [
    ("Fe foil reference", "edge", "Fe0"), ("dashed line", "Fe foil reference", "Fe0"), ("trace", "flat", "none"), ("trace", "flat", "caption"),
    ("trace", "flat", "Bi3"), ("trace", "flat", "Cu"), ("trace", "CO adsorption", "Co2"), ("trace", "flat", "XANES of")])
def test_a_name_that_is_not_the_notes_own_is_not_taken(subject, statement, answer):
    got, _, _ = named([picture(subject, statement)], f"1 | {answer}")
    assert (got[0]["subject"], got[0]["statement"]) == (subject, statement) or answer == "XANES of" and got[0]["subject"] == "XANES of"


def test_a_sample_the_note_names_is_never_dropped():
    facts = [picture("Cu-300 (dashed)", "flat"), picture("left", "a"), picture("right", "b")]
    got, _, _ = named(facts, "1 | Cu-200\n2 | Cu-300\n3 | Cu-200")
    assert [f["subject"] for f in got] == ["Cu-300 (dashed)", "Cu-300", "Cu-200"]


def test_a_listed_name_wins_as_it_is_written():
    got, _, _ = named([picture("a", "x"), picture("b", "y"), picture("standard deviation bar", "z")], "1 | CuO + ZnO\n2 | CO\n3 | Cu-300")
    assert [f["subject"] for f in got] == ["CuO + ZnO", "CO", "Cu-300"]


def test_a_panel_the_picture_does_not_carry_is_kept():
    got, _, _ = named([picture("panel b", "flat", key="fig2"), picture("panel b", "flat", key="fig2b")], "1 | Cu-300\n2 | Cu-300")
    assert [f["statement"] for f in got] == ["panel b: flat", "flat"]


def test_an_answer_counts_for_its_own_call_only_and_a_gap_is_asked_again():
    facts = [picture("line", f"note {i}", key=f"fig{i // 40 + 1}") for i in range(61)]
    got, asked, open_ = named(facts, "\n".join(f"{k} | Cu-300" for k in range(1, 60)) + "\n60 |\n61 | Cu-200", "1 | Cu-200", "1 | Cu-200")
    assert [f["subject"] for f in got] == ["Cu-300"] * 59 + ["Cu-200"] * 2 and not open_
    assert [len(x) for x in asked] == [2, 1] and len({label for x in asked for label, _ in x}) == 3
    got, _, open_ = named(facts[:2], "1 | Cu-300")
    assert open_ == ["fig1"] and got[1]["subject"] == "line"


def test_the_series_of_another_figure_are_not_this_ones():
    drawn = [{"figure": k, "subject": n, "statement": "rate", "context": ""} for k, n in
             (("fig2a:s1", "own-1"), ("fig2@S1a:s1", "si-1"), ("fig21a:s1", "far-1"))]
    got, asked, _ = named([picture("x", "1a"), picture("y", "2b"), picture("z", "3c")], "1 | own-1\n2 | si-1\n3 | far-1", drawn=drawn)
    assert [f["subject"] for f in got] == ["own-1", "y", "z"]


def test_no_notes_ask_nothing():
    assert named([picture("Cu-300", "smooth")])[1] == [] and named([])[0] == []


def test_a_sample_in_one_of_its_states_is_a_name():
    facts = [picture("the figure", "rate falls after reduction"), picture("left", "a"), picture("right", "b"), picture("Cu-300 trace", "c")]
    got, _, _ = named(facts, "1 | Cu-300 H2-p\n2 | Cu-300 reduction\n3 | Cu-300 melted\n4 | Cu-300 H2-p + Cu-200 H2-p", names=(*NAMES, "H2-p | reduced in H2 | 2.1"))
    assert [f["subject"] for f in got] == ["Cu-300 H2-p", "left", "right", "Cu-300 H2-p, Cu-200 H2-p"]      # no figure word says melted


@pytest.mark.parametrize("subject, answer, caption", [
    ("Cu-300 (dashed)", "Cu-200", ""), ("Cu–300 (dashed)", "Cu-200", ""), ("Fe foil", "Cu foil", "Fe foil, Cu foil"),
    ("trace", "Cu", "rates of Cu‐300"), ("trace", "Cu", "rates of Cu−300"), ("trace", "Cu", "Cu·300"), ("the figure", "dashed line", "a dashed line")])
def test_what_the_note_or_the_figure_says_is_not_overruled(subject, answer, caption):
    facts = [picture("Cu-300", "smooth"), picture(subject, "flat with a dashed line")]      # the first says that Cu-300 is a sample
    got, _, _ = named(facts, f"1 | {answer}", captions={"fig2": caption}, names=(*NAMES, "- `Ni-1` | a catalyst | 1.8"))
    assert (got[1]["subject"], got[1]["statement"]) == (subject, "flat with a dashed line")


@pytest.mark.parametrize("answer, caption, subject", [
    ("Cu-300 used", "Used and fresh Cu-300", "Cu-300 used"), ("Cu-300 reduced", "H2-reduced Cu-300", "Cu-300 reduced"),
    ("Cu-300: reduced", "reduced Cu-300", "Cu-300: reduced"), ("Cu-300 and Cu-200", "", "Cu-300 and Cu-200"),
    ("CuO + ZnO + Cu-300", "", "CuO + ZnO, Cu-300"), ("Cu-300 | from the legend", "", "Cu-300"), ("Ni-1", "", "Ni-1"), ("cu–300", "", "Cu-300"),
    ("Cu-200 annealed", "", "Cu-200 annealed")])
def test_a_right_answer_is_taken_however_it_is_written(answer, caption, subject):
    names = (*(n for n in NAMES if "Cu-200" not in n), "Cu-200 | a catalyst annealed at 300 | 1.2", "- `Ni-1` | a catalyst | 1.8")
    got, _, _ = named([picture("the figure", "powder XRD pattern is flat")], f"1 | {answer}", captions={"fig2": caption}, names=names)
    assert got[0]["subject"] == subject


def test_a_note_written_again_takes_the_place_of_the_wrong_one():
    first = "panel a\ns1: 1 2; 3 4\na | O | Cu-300 | peak | 5 | eV | -\nb | O | Cu-200 | flat | - | - | -"
    assert factrecord.numbered(first).splitlines()[2:] == ["[n1] a | O | Cu-300 | peak | 5 | eV | -", "[n2] b | O | Cu-200 | flat | - | - | -"]
    now, rest = factrecord.rewritten(first, "[n1] - | O | Cu-300 | peak | 7 | eV | -\n- [n2]: b | O | Cu-200 | rises | - | - | -\n"
                                     "[n9] b | O | Ni | new | - | - | -\nn1 is wrong\ns2: 1 1; 2 2\nc | O | Co | more | - | - | -")
    assert now.splitlines() == ["panel a", "s1: 1 2; 3 4", "a | O | Cu-300 | peak | 7 | eV | -", "b | O | Cu-200 | rises | - | - | -"]
    assert rest.splitlines() == ["b | O | Ni | new | - | - | -", "n1 is wrong", "s2: 1 1; 2 2", "c | O | Co | more | - | - | -"]
    assert factrecord.rewritten("", "s1: 1 2") == ("", "s1: 1 2")
    long = "a | O | Cu-300 | three peaks at 1, 2 and 3 eV, the first the highest, and a flat tail from 4 to 9 eV | - | - | -"
    assert factrecord.rewritten(long, "[n1] a | O | Cu-300 | the second is the highest | - | - | -") == (
        long, "a | O | Cu-300 | the second is the highest | - | - | -")


def test_a_rewritten_note_never_costs_another_one():
    first = "a | O | Cu-300 | peak | 5 | eV | -\nb | O | Ag | flat | - | - | -"
    now, rest = factrecord.rewritten(first, "[n1] a | O | Cu-300 | peak | 7 | eV | -\n[n1] a | O | Cu-300 | shoulder | 9 | eV | -\n"
                                     "[n2] c | R | Au | scale bar | 5 | nm | -")
    assert now.splitlines() == ["a | O | Cu-300 | peak | 7 | eV | -", "b | O | Ag | flat | - | - | -"]
    assert rest.splitlines() == ["a | O | Cu-300 | shoulder | 9 | eV | -", "c | R | Au | scale bar | 5 | nm | -"]


@pytest.mark.parametrize("form", ["| [n1] | {} |", "**[n1]** {}", "1. [n1] {}", "[n1], [n2] {}", "- [n1]: {}", "n1 = {}", "`[n1] {}`"])
def test_a_numbered_note_is_read_in_the_forms_models_write(form):
    now, rest = factrecord.rewritten("a | O | Cu-300 | peak | 5 | eV | -", form.format("a | O | Cu-300 | peak | 7 | eV | -"))
    assert now.startswith("a | O | Cu-300 | peak | 7 | eV | -") and not rest
    assert factrecord.rewritten("a | O | Cu | x | - | - | -", "[n1] The bar reads 7 nm")[1] == "The bar reads 7 nm"
