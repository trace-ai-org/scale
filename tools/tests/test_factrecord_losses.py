"""The fact record: nothing is lost, altered or given away without the record saying so."""

import http.server
import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from scale import factrecord as fr
from scale import rasterfigure as rf
from scale.curate_lines import CutAnswer, chat_client
from scale.sentences import SentenceIndex
from test_factrecord import FACTS, Scripted, folder  # noqa: F401  (a fixture)

KNOWN = {f"{p}.{n}" for p in range(1, 4) for n in range(1, 6)}


def one(line):
    return fr.parse(line, KNOWN)[0][0]


@pytest.fixture()
def paper(tmp_path, monkeypatch):
    """A folder of one page with one table the map could not read, and what a reader makes of its picture."""
    def made(text, said=None, segments=None):
        (tmp_path / "work/texts").mkdir(parents=True, exist_ok=True)
        (tmp_path / "work/tables").mkdir(exist_ok=True)
        (tmp_path / "work/texts/p.txt").write_text(f"[page 1]\n{text}\n")
        table = {"key": "tab1", "page": "1", "pdf_page": 1, "caption": ""}
        if segments:
            table["segments"] = [{"tsv": f"work/tables/{n}.tsv"} for n in range(len(segments))]
            for n, s in enumerate(segments):
                (tmp_path / f"work/tables/{n}.tsv").write_text(s)
        (tmp_path / "work/doc_map.json").write_text(json.dumps({"format": "scale-docmap/1", "figures": [], "tables": [table]}))
        monkeypatch.setattr(fr.figurerows, "_pdf_path", lambda *a: tmp_path / "p.pdf")
        monkeypatch.setattr(fr.figurerows, "read_figures", lambda *a: {})
        monkeypatch.setattr(fr.sourcetext, "render_page", lambda *a: b"png")
        if said is not None:
            fr.read_tables(tmp_path, lambda m: said)
        return tmp_path
    return made


def served(chunk):
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n".encode())
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s, f"http://127.0.0.1:{s.server_port}/v1"


def test_a_failed_call_is_named_without_its_text(folder):  # noqa: F811
    rec = fr.Recorder(folder, Scripted(facts=RuntimeError("https://x: HTTP 400: b'the paper said this' sk-1")), gap_parts=0).run()
    assert rec["failed_calls"] == ["facts1: RuntimeError (HTTP 400)", *rec["failed_calls"][1:]] and "sk-1" not in json.dumps(rec)
    m = chat_client("http://127.0.0.1:9/v1", "m", "sk-SECRET\n", tries=1)
    with pytest.raises(Exception) as e:
        m([{"role": "user", "content": "x"}])
    assert "SECRET" not in str(e.value)


def test_a_call_a_busy_service_refused_is_made_again_and_the_record_is_whole(folder, monkeypatch):
    slept, left = [], {"facts": 2}
    monkeypatch.setattr(fr.time, "sleep", slept.append)

    class Busy(Scripted):
        def __call__(self, messages):
            if "Write the facts of sentences" in messages[-1]["content"] and left["facts"]:
                left["facts"] -= 1
                raise RuntimeError("https://x: HTTP 429: b'busy'")
            return super().__call__(messages)
    rec = fr.Recorder(folder, Busy(facts=FACTS), gap_parts=0).run()
    assert rec["complete"] and rec["facts"] and slept == [60, 120]


def test_a_service_that_stays_closed_is_waited_for_once_until_it_answers(folder, monkeypatch):
    slept, says = [], {"code": 429}
    monkeypatch.setattr(fr.time, "sleep", slept.append)

    def model(messages):
        if says["code"]:
            raise RuntimeError(f"https://x: HTTP {says['code']}: b'no'")
        return "yes"

    def other(messages):
        return model(messages)
    r = fr.Recorder(folder, model)

    def refused(m, code):
        with pytest.raises(RuntimeError, match=code):
            r.patient(m, [])
    for _ in range(3):
        refused(model, "429")
    assert slept == [60, 120, 300]
    refused(other, "429")                                # another model has a line of its own
    assert slept == [60, 120, 300] * 2
    says["code"] = 0
    assert r.patient(model, []) == "yes"
    says["code"] = 429
    refused(model, "429")                                # it answered in between: waited for again
    assert slept == [60, 120, 300] * 3
    says["code"] = 400
    refused(model, "400")
    r.patience, r.turns, says["code"] = 100, {}, 429
    refused(model, "429")                                # no longer than the run's patience
    assert slept == [60, 120, 300] * 3 + [60]


def test_a_refusal_said_inside_a_stream_is_one_too():
    e = RuntimeError("Overloaded")
    e.status_code, e.type = 200, "overloaded_error"
    assert fr.failure(e) == "RuntimeError (HTTP 529)" and fr.BUSY.search(fr.failure(e))


def test_calls_refused_together_do_not_each_wait_anew(folder, monkeypatch):
    slept, left, all_in = [], [4], threading.Barrier(4)
    monkeypatch.setattr(fr.time, "sleep", lambda s: (slept.append(s), threading.Event().wait(0.3)))

    def model(messages):
        if left[0] > 0:
            left[0] -= 1
            all_in.wait(5)
            raise RuntimeError("https://x: HTTP 429: b'busy'")
        return "yes"
    r = fr.Recorder(folder, model)
    with ThreadPoolExecutor(4) as pool:
        assert list(pool.map(lambda _: r.patient(model, []), range(4))) == ["yes"] * 4
    assert slept == [60]


def test_an_answer_cut_at_the_limit_is_not_a_whole_one():
    s, base = served({"choices": [{"delta": {"content": "a\nb"}, "finish_reason": "length"}]})
    try:
        assert chat_client(base, "m", None)([{"role": "user", "content": "x"}]) == "a\nb"
        with pytest.raises(CutAnswer) as e:
            chat_client(base, "m", None, whole=True)([{"role": "user", "content": "x"}])
        assert e.value.partial == "a\nb"
    finally:
        s.shutdown()


def test_the_whole_lines_of_a_cut_answer_count_and_the_record_is_incomplete(folder):  # noqa: F811
    cut = CutAnswer("m gave no whole answer (finish_reason length)", "1.1 | C | Cu/ZnO | pressure | 50 | bar | -\n1.2 | C | Cu/ZnO | ti")
    rec = fr.Recorder(folder, Scripted(facts=FACTS, gaps=cut)).run()
    assert "50" in [f["value"] for f in rec["facts"]] and not rec["complete"] and "gaps1: CutAnswer (length)" in rec["failed_calls"]


def test_a_second_run_keeps_what_the_first_saw_on_the_images(folder, monkeypatch):  # noqa: F811
    d = folder / "work/figures/raster"
    d.mkdir(parents=True)
    (d / "fig1.png").write_bytes(b"x")
    (d / "fig1.md").write_text(rf.PROMPT.format(job="fig1", caption="c"))
    (d / "jobs.json").write_text(json.dumps([{"job": "fig1", "figure": "fig1", "panel": "", "png": str(d / "fig1.png"), "region": [0, 0, 1, 1]}]))
    monkeypatch.setattr(rf, "jobs", lambda *a: None)
    asked = []

    def reader(m):
        asked.append(1)
        return 'series s1 "Cu" marker left\ns1: 1 2\n- | C | SEM | scale bar | 30 | nm | -'
    runs = [fr.Recorder(folder, Scripted(facts=FACTS), figure_reader=reader, openai=True) for _ in range(2)]
    assert len(asked) == 1 and runs[0].pictures == runs[1].pictures != [] and runs[0].parts == runs[1].parts != []
    (folder / "work/fact_answers/picture_fig1.json").unlink()        # read by something else, for its points only
    rec = fr.Recorder(folder, Scripted(facts=FACTS), figure_reader=reader, openai=True).run()
    assert any("points only" in x for x in rec["not_captured"]["tables_and_figures"])


def test_a_figure_with_a_panel_nobody_read_is_kept_whole(folder, monkeypatch):  # noqa: F811
    r = fr.Recorder(folder, Scripted())
    r.images, r.kept = "key", {"kept": [{"key": "fig1"}, {"key": "fig2"}]}
    r.inv["figures"] = {"fig1": {"panels": [{"panel": "a", "read": {"series": []}}, {"panel": "b", "refused": "an image"}]},
                        "fig2": {"panels": [{"panel": "a", "read": {"series": []}}]}}
    monkeypatch.setattr(fr.docmap, "load", lambda f: {"figures": [{"key": "fig1"}, {"key": "fig2"}]})
    monkeypatch.setattr(fr.figurestore, "only", lambda f, keep, drop: [p["key"] for p in keep])
    assert r.key_images() == ["fig1"]


def test_a_refused_fact_stays_when_another_fact_of_its_sentence_comes_back(folder):  # noqa: F811
    m = Scripted(facts=FACTS.replace("250 | °C", "260 | °C"), gaps="1.1 | C | reactor | bed type | fixed | - | -")
    rec = fr.Recorder(folder, m).run()
    assert [f["value"] for f in rec["facts"] if "problem" in f] == ["260"]


def test_lines_that_cannot_be_read_and_what_the_checker_misses_are_listed(folder):  # noqa: F811
    m = Scripted(facts=FACTS + "\n7.7 | R | alloy | hardness | 9 | GPa | -", check="MISSING 1.2: the time on stream")
    rec = fr.Recorder(folder, m).run()
    assert rec["not_captured"]["lines_not_read"] == ["7.7 | R | alloy | hardness | 9 | GPa | -"]
    assert rec["not_captured"]["reported_missing"] == ["1.2: the time on stream"]


def test_a_colon_after_a_panel_and_a_second_fence_change_nothing():
    text = '```\npanel a\nseries s1 "Cu" marker left\ns1: 1 2\n```\nHere is the rest of it:\n```\npanel b:\nseries s1 "Cu" marker left\ns1: 5 600\n```'
    got = rf.relettered(rf.unfenced(text))
    assert [(p["panel"], p["y"]) for p in rf.parse(got)["points"]] == [("a", 2), ("b", 600)] and "Here" not in got
    three = rf.parse("panel a\ns1: 1 2\npanel bottom right inset\ns1: 5 600")
    assert len({p["panel"] for p in three["points"]}) == 2 and not three["problems"]


def test_prose_that_cites_by_author_and_year_is_no_reference_list():
    prose = [(f"1.{n}", f"Smith et al. (201{n % 10}) reported a yield of 1{n} % on copper, 5, 7.") for n in range(20)]
    assert fr.reference_list(prose) == set()
    refs = [("2.1", "References")] + [(f"2.{n}", f"A. Smith, B. Jones, J. Catal. 2019, {n}, 34–40.") for n in range(2, 12)]
    after = [("3.1", "The powder was dried at 80 °C."), ("3.2", "It was then pressed."), ("3.3", "The cell was closed.")]
    got = fr.reference_list([*prose, *refs, *after])
    assert {s for s, _ in refs} <= got and not {s for s, _ in after} & got


def test_a_repeated_condition_is_no_running_head_and_settings_are_no_labels():
    sents = [(f"{p}.{n}", f"Sample {p}{n} was run in CO2-saturated 0.1 M KHCO3 solution.") for p in range(1, 5) for n in range(1, 9)]
    assert not any("0.1" in x for x in fr.running_heads(sents).values())
    def shown(t):
        return [x for x, _ in fr.printed(t)]
    assert shown("scanned with a step 0.02° in the range [300, 500] K") == ["0.02", "300", "500"]
    assert shown("as in step 2 and refs [12, 13] of Table 4") == []


def test_prose_full_of_a_tables_numbers_is_still_read():
    tables = {"tab1": {"page": "1", "rows": [["Cu", "43", "45", "50", "52", "60"]]}}
    row, prose = "Cu 43 45 50 52 60", "The efficiency was 43, 45, 50, 52 and 60 % at the five potentials."
    short = "Yields of 43, 45, 50, 52 and 60 % resulted at 275 °C."
    assert fr.in_tables([("1.1", row + " 7"), ("1.2", prose), ("1.3", short)], tables) == {"1.1": ["7"]}
    inv = {"sentences": [("1.1", row + " 7")], "references": set(), "in_tables": {"1.1": ["7"]}}
    assert fr.gaps(inv, [], {}) == ([], {"1.1": ["7"]})


def test_a_continued_table_keeps_its_own_header_and_a_wide_row_its_cells(paper):
    inv = fr.inventory(paper("Text.", segments=["Sample\tFE (%)\nCu\t43\n", "Sample\tFE (%)\nAg\t90\t7\n", "Sample\tj (mA)\nCu\t10\n"]))
    facts, _ = fr.layout_facts("", inv)
    assert [(f["subject"], f["statement"], f["value"], f["unit"]) for f in facts] == [
        ("Cu", "FE", "43", "%"), ("Ag", "FE", "90", "%"), ("Ag", "column 2", "7", None), ("Cu", "j", "10", "mA")]


def test_a_cell_the_page_does_not_print_is_marked_and_words_alone_must_be_the_pages(paper):
    good = [f"{10 + n}.5" for n in range(40)]
    d = paper("Table 1 " + " ".join(good), "Sample\tFE\n" + "\n".join(f"r\t{'99.9' if n == 7 else x}" for n, x in enumerate(good)))
    facts, _ = fr.layout_facts("", fr.inventory(d))
    assert [f["value"] for f in facts if "problem" in f] == ["99.9"] and {f["read"] for f in facts} == {"by eye"}
    assert not (fr.inventory(paper("Table 1 lists 5 samples", "Sample\tNote\nCu\tinvented words\nAg\tmore invention"))["tables"]["tab1"]["rows"])


def test_a_table_whose_call_failed_is_read_by_the_next_run(paper):
    d = paper("Table 1 gives 5.5 and 7.5.", "")
    assert "read" not in json.loads((d / "work/doc_map.json").read_text())["tables"][0]
    fr.read_tables(d, lambda m: "S\tv\na\t5.5\nb\t7.5")
    assert len(fr.inventory(d)["tables"]["tab1"]["rows"]) == 2


def test_a_dash_for_a_reference_is_none_and_a_product_is_no_unit():
    inv = {"tables": {"tab1": {"page": "1", "header": ["S", "FE", "Ref", "Selectivity (C2H4)"], "rows": [["Cu", "4", "–", "5"], ["Ag", "9", "12", "6"]]}},
           "figures": {}}
    facts, _ = fr.layout_facts("T tab1 | subject | [0]\nT tab1 | cited | [2]\nT tab1 | [1] | FE | % | -", inv)
    assert [f["cited"] for f in facts] == [False, False, True, True]
    assert facts[1]["unit"] is None and facts[1]["statement"] == "Selectivity (C2H4)"
    assert [fr._label(x)[1] for x in ("TOF (s-1)", "area (m2 g-1)", "Rate (10^-3 mol h-1)", "I (a.u.)")] == ["s-1", "m2 g-1", "10^-3 mol h-1", "a.u."]


def test_empty_fields_ranges_over_pages_and_named_corrections():
    f = one("1.2 | O | Cu | stable | | - | at 250 °C")
    assert (f["value"], f["unit"], f["context"]) == (None, None, "at 250 °C")
    assert fr._ids("1.4-2.2", KNOWN)[0] == ["1.4", "1.5", "2.1", "2.2"]
    was = one("1.2 | R | Cu | conversion | 12.5 | % | after 3 h | old")
    for said in ("value=13; unit=mol%", "value=13|unit=mol%", "Value=13, unit=mol%"):
        new = one(fr.changed(was, said))
        assert (new["value"], new["unit"], new["context"]) == ("13", "mol%", "after 3 h | old")
    assert one(fr.changed(was, "context=at 5 bar"))["context"] == "at 5 bar"


def test_a_new_wording_keeps_signs_and_units():
    source = "the potential was held on the copper foil electrode at -0.8 V for 12 h and then at 5 bar"
    for new, kept in (("copper foil kept at 0.8 V over 12 h", False), ("copper foil kept at -0.8 V over 12 min", False),
                      ("for 12 h, copper foil sat at -0.8 V", True)):
        f = {"statement": "potential was held on the copper foil electrode at -0.8 V for 12 h"}
        fr.reword([f], source, lambda t, new=new: f"1. {new}")
        assert (f["statement"] == new) is kept
    f = {"statement": "duration", "value": "the potential was held on the copper foil electrode"}
    assert fr.reword([f], source, lambda t: "none") == 1


def test_a_lost_minus_is_a_problem_and_a_right_citation_stays():
    ix = SentenceIndex("[page 1]\nThe potential was -0.8 V in the run of the cell.\n\nOn Cu it then rose further to 43 %.\n\nThe cell was cleaned.\n\n"
                       "For Ag, the CO faradaic efficiency was 43 % at 0.9 V in 0.1 M KHCO3 electrolyte.\n")
    assert "minus" in fr.problem(one("1.1 | C | cell | potential | 0.8 | V | -"), ix)
    assert fr.problem(one("1.1 | C | cell | potential | -0.8 | V | -"), ix) is None
    f = one("1.2 | R | Cu | CO faradaic efficiency | 43 | % | at 0.9 V, 0.1 M KHCO3 electrolyte")
    assert not fr.cite_again(f, ix) and f["sentences"] == ["1.2"]


def test_one_corrected_point_does_not_replace_the_series():
    got = fr.corrected('series s1 "Cu" curve left\ns1: 1 2; 2 4; 3 6; 4 8', "s1: 3 6.5")
    assert [(p["x"], p["y"]) for p in rf.parse(got)["points"]] == [(1, 2), (2, 4), (3, 6.5), (4, 8)]


def test_an_image_whose_kind_is_unknown_is_kept_however_the_kind_is_said():
    def part(points, text):
        return {"key": "fig1", "name": "p1", "panel": "a", "region": None, "points": points, "text": text, "unsettled": []}
    assert fr.key_parts([part(4, "a colour map")], lambda t: "")[0]
    assert fr.key_parts([part(0, "round particles")], lambda t: "1. SEM micrograph")[0][0]["why"] == "a micrograph"


def test_the_same_fact_from_two_places_rests_on_both(folder):  # noqa: F811
    rec = fr.Recorder(folder, Scripted(facts=FACTS + "\n1.1 | O | Cu | ran well | - | - | -\n1.2 | O | Cu | ran well | - | - | -")).run()
    assert [f["sentences"] for f in rec["facts"] if f["statement"] == "ran well"] == [["1.1", "1.2"]]


def test_a_folder_made_from_a_record_keeps_conditions_references_and_digits(tmp_path):
    from conftest import REPO
    base = {"type": "result", "subject": "Cu", "statement": "FE", "unit": "%", "sentences": []}
    rec = {"title": "T", "names": [], "facts": [
        {**base, "cited": True, "value": "43", "context": "at -0.9 V vs RHE; ref 12", "table": "tab1:1:1", "page": "4"},
        {**base, "cited": False, "value": None, "context": "", "figure": "fig1@7a:s1", "x": "E", "x_unit": "V", "points": [[1, 284.85]], "page": "7"}]}
    out = fr.as_folder(rec, tmp_path / "w", REPO)
    m = json.loads((out / "work/doc_map.json").read_text())
    assert "at -0.9 V vs RHE" in m["tables"][0]["caption"] and "ref 12" in (out / "work/tables/tab1.tsv").read_text()
    assert [f["key"] for f in m["figures"]] == ["fig1@7"] and "284.85" in fr.as_text(rec)


def test_the_command_says_when_a_record_is_incomplete(folder, monkeypatch, capsys):  # noqa: F811
    monkeypatch.setattr(fr, "client", lambda *a: Scripted(facts=FACTS, check=RuntimeError("HTTP 400")))
    assert fr.main(["run", str(folder), "--model", "m"]) == 1
    assert json.loads(capsys.readouterr().out)["complete"] is False
    assert not list((folder / "work/facts").glob("*.txt"))


def test_a_continued_row_of_words_is_no_header(paper):
    for row in ("Au\tn.d.\ttrace", "Flow rate\t30 mL/min\t2 h", "Ag\t43 a\t1.2 × 10-3"):
        inv = fr.inventory(paper("Text.", segments=["Sample\tFE (%)\tj (mA)\nCu\t43\t5\n", f"{row}\nAg\t90\t3\n"]))
        assert list(inv["tables"]) == ["tab1"] and len(inv["tables"]["tab1"]["rows"]) == 3
    inv = fr.inventory(paper("Text.", segments=["Sample\tFE (%)\nCu\t43\n", "Support\tkind\nAg\t90\n"]))
    assert any("may be a header" in x for x in fr.layout_facts("", inv)[1])


def test_a_half_that_is_cut_too_leaves_the_record_incomplete(folder):  # noqa: F811
    cut = CutAnswer("m gave no whole answer (finish_reason length)", "1.1 | C | Cu/ZnO | temperature | 250 | °C | -\n1.2 | C")
    rec = fr.Recorder(folder, Scripted(facts=cut)).run()
    assert not rec["complete"] and any(x.startswith("facts1a") for x in rec["failed_calls"])


def test_an_unrelated_fact_stands_for_nothing_that_was_refused(folder):  # noqa: F811
    m = Scripted(facts=FACTS + "\n1.2 | Claim | Cu/ZnO | stable | - | - | -\n1.2 | K | Cu/ZnO | zinc | zinc keeps the copper dispersed which suggests that zinc keeps the copper dispersed | - | suggested",
                 gaps="1.1 | C | Cu/ZnO | WHSV | 50 | bar | -", check="MISSING 1.2 | the time on stream\nMISSING 1.2 - zinc acts as spacer",
                 lacks="1.2 | C | Cu/ZnO | time on stream | 3 | h | -")
    rec = fr.Recorder(folder, m).run()
    assert any(f["statement"] == "zinc" and "problem" in f for f in rec["facts"])
    assert len(rec["not_captured"]["lines_not_read"]) == 1 and rec["not_captured"]["reported_missing"] == ["1.2: zinc acts as spacer"]


def test_points_put_right_are_found_by_their_place_not_their_spelling():
    def after(first, proof):
        got = fr.corrected(f'series s1 "Cu" curve left\ns1: {first}', proof)
        return [(p["x"], p["y"]) for p in rf.parse("\n".join(x for x in got.splitlines() if "unsettled" not in x))["points"]], got
    bars = '"Cu foil" 1; "Cu foam" 2; "Ag foil" 3; "Ag foam" 4; "Au foil" 5'
    assert after(bars, 's1: "Cu foam" 2.5')[0] == [("Cu foil", 1), ("Cu foam", 2.5), ("Ag foil", 3), ("Ag foam", 4), ("Au foil", 5)]
    assert after("-1.0 2; 2 4; 3 6; 4 8; 5 9; 6 9", "s1: −1 2.5\ns1: 7 11")[0] == [(-1, 2.5), (2, 4), (3, 6), (4, 8), (5, 9), (6, 9), (7, 11)]
    points, text = after("0 1; 1 5; 2 8; 1 -5; 0 -1", "s1: 1 -6")
    assert points == [(0, 1), (1, 5), (2, 8), (1, -5), (0, -1)] and "unsettled" in text


def test_a_range_is_no_minus_sign():
    ix = SentenceIndex("[page 1]\nThe particles of 3 -5 nm were small in every sample.\n")
    assert fr.problem(one("1.1 | R | Cu | size | 3..5 | nm | -"), ix) is None


def test_each_row_keeps_its_own_reference(tmp_path):
    from conftest import REPO
    inv = {"tables": {"tab1": {"page": "1", "header": ["S", "TOF (× 10-3 s-1)", "Ref"], "rows": [["Cu", "4", "12; 13"], ["Ag", "9", "This work"]]}}, "figures": {}}
    facts, _ = fr.layout_facts("T tab1 | subject | [0]\nT tab1 | cited | [2]\nT tab1 | [1] | TOF | s-1 | at 500 K", inv)
    out = fr.as_folder({"title": "T", "names": [], "facts": facts}, tmp_path / "w", REPO)
    caption = json.loads((out / "work/doc_map.json").read_text())["tables"][0]["caption"]
    rows = (out / "work/tables/tab1.tsv").read_text().splitlines()
    assert "ref" not in caption and "power of ten" in caption and "ref 12; 13" in rows[1] and "cited" not in rows[2]


def test_a_piece_whose_call_failed_is_read_by_the_next_run(folder, monkeypatch):  # noqa: F811
    d = folder / "work/figures/raster"
    d.mkdir(parents=True)
    for n in ("fig1", "a", "b"):
        (d / f"{n}.png").write_bytes(n.encode())
    (d / "fig1.md").write_text(rf.PROMPT.format(job="fig1", caption="c"))
    (d / "jobs.json").write_text(json.dumps([{"job": "fig1", "figure": "fig1", "panel": "", "png": str(d / "fig1.png"), "region": [0, 0, 1, 1],
                                              "pieces": [str(d / "a.png"), str(d / "b.png")]}]))
    monkeypatch.setattr(rf, "jobs", lambda *a: None)
    monkeypatch.setattr(rf, "part_content", lambda prompt, png, piece, openai: [{"type": "text", "text": piece.name}])
    monkeypatch.setattr(rf, "_joined", lambda png, pieces, places, texts, measure=True: "\n".join(texts))
    asked = []

    def reader(m):
        asked.append(m[0]["content"][0]["text"])
        if asked == ["a.png", "b.png"]:
            raise RuntimeError("HTTP 500")
        return f"panel {asked[-1][0]}\n{asked[-1][0]} | C | SEM | scale bar | 30 | nm | -"
    first = fr.Recorder(folder, Scripted(facts=FACTS), figure_reader=reader, openai=True, workers=1)
    again = fr.Recorder(folder, Scripted(facts=FACTS), figure_reader=reader, openai=True, workers=1)
    assert first.failed and not again.failed and asked == ["a.png", "b.png", "b.png"] and len(again.pictures) == 2


def test_no_part_of_the_record_repeats_the_source(folder):  # noqa: F811
    run = "which suggests that zinc keeps the copper dispersed"
    (folder / "work/facts").mkdir(parents=True)
    (folder / "work/facts/facts1.txt").write_text(run)
    m = Scripted(names=f"Cu/ZnO | {run} | 1.2", facts=FACTS.replace("boilerplate", run) + f"\n1.2 | Claim | Cu | {run} | - | - | -\n1.2 | K | Cu | {run} | - | - | -",
                 check=f"0: WRONG {run}\nMISSING 1.2 | {run}", reword="none")
    ask = m.__call__

    def model(messages):
        return "none" if "words in a row of a published text" in messages[-1]["content"] else ask(messages)
    rec = fr.Recorder(folder, model).run()
    for f in rec["facts"]:
        f["statement"] = "" if f.get("problem", "").startswith("copied words") else f["statement"]      # marked, and counted
    assert run not in json.dumps(rec) and rec["counts"]["copied_words"] == 1
    assert not list((folder / "work/facts").glob("*.txt"))


def test_a_doubtful_sample_marks_its_row_and_the_text_says_so(paper):
    good = [f"{10 + n}.5" for n in range(40)]
    d = paper("Table 1 Cu300 " + " ".join(good), "Sample\tFE\nCu350\t10.5\n" + "\n".join(f"r\t{x}" for x in good[1:]))
    facts, _ = fr.layout_facts("", fr.inventory(d))
    assert "problem" in facts[0] and "problem" not in facts[1]
    assert "doubtful" in fr.as_text({"title": "T", "names": [], "facts": facts[:1]})


def test_fields_run_together_and_slips_are_not_guessed_at():
    was = one("1.2 | R | Cu | conversion | 12.5 | % | after 3 h")
    assert one(fr.changed(was, "value: 13; unit: mol%"))["unit"] == one(fr.changed(was, "value=13 unit=mol%"))["unit"] == "mol%"
    assert one(fr.changed(was, "context=ref 3, value = 5 for Cu"))["value"] == "12.5"
    assert fr._ids("1.1-9.4", {f"{p}.{n}" for p in range(1, 10) for n in range(1, 9)})[0] == []
    facts, aside, bad = fr.parse("- 1.2 | Claim | Cu | zinc prevents sintering | - | - | suggested", KNOWN)
    assert not facts and not aside and len(bad) == 1
    assert [x for x, _ in fr.printed("a potential step 50 mV in step 2 of the run")] == ["50"]


def test_a_header_printed_again_is_known_by_its_first_cell():
    old = ["Sample", "FE (%)", "j (mA)"]
    assert fr._heads([["Sample", "298 K", "323 K"], ["Cu", "1.5", "2.5"]], old) and fr._heads([["Sample", "Phase", "Shape"], ["Cu", "fcc", "cube"]], old)
    assert fr._heads([["", "cubic", ""], ["Ag", "fcc", "4.09"]], ["", "Phase", "a (Å)"]) is None


def test_a_correction_that_cannot_be_joined_leaves_the_series_as_it_was():
    def after(first, proof):
        got = fr.corrected(f'series s1 "Cu" bar left\ns1: {first}', proof)
        return [(p["x"], p["y"]) for p in rf.parse("\n".join(x for x in got.splitlines() if "unsettled" not in x))["points"]], got
    assert after('"C#OH" 1; "CO" 2; "C" 3; "D" 4; "E" 5', 's1: "CO" 2.5')[0][:2] == [("C#OH", 1), ("CO", 2.5)]
    assert after('"Cu foil" 1 %; "Ag" 2 %; "C" 3 %; "D" 4 %', 's1: "Ag" 2.5 %')[0][:2] == [("Cu foil", 1), ("Ag", 2.5)]
    assert after("0 1; 1 5; 2 8; 3 9; 1 -5; 0 -1", "s1: 1 5.5; 1 -5.5")[0] == [(0, 1), (1, 5.5), (2, 8), (3, 9), (1, -5.5), (0, -1)]
    text = after("1; 2; 3; 4; 5", 's1: "C" 3.5')[1]
    assert "s1: 1; 2; 3; 4; 5" in text and "unsettled" in text


def test_a_fact_on_another_sample_stands_for_none(folder):  # noqa: F811
    m = Scripted(facts=FACTS.replace("250 | °C", "260 | °C"), gaps="1.1 | C | Ag | temperature | 250 | °C | catalytic test")
    assert ["260"] == [f["value"] for f in fr.Recorder(folder, m).run()["facts"] if "problem" in f]
    assert fr.akin("Cu/ZnO catalyst", "Cu/ZnO") and not fr.akin("Cu-300", "Cu-200")


def test_a_value_after_the_context_is_a_field():
    was = one("1.2 | R | Cu | conversion | 3 | % | after 3 h")
    got = one(fr.changed(was, "context=at 250 °C; value=12.5"))
    assert (got["value"], got["context"]) == ("12.5", "at 250 °C")


def test_a_panel_line_with_a_title_still_names_the_panel():
    got = rf.parse(fr.noted(rf.relettered("panel a\ns1: 1 2\npanel (b) XRD of Cu\ns1: 5 600")))
    assert [(p["panel"], p["y"]) for p in got["points"]] == [("a", 2), ("b", 600)]


def test_a_dispute_stays_one_and_a_place_holds_no_words_of_the_source():
    run = "zinc keeps the copper well dispersed on the support"
    f, note = {"statement": "x", "check": f"disputed: {run}"}, {"place": run, "statement": f"{run} | 1.2"}
    fr.reword([f, note], run, lambda t: "1. copper stays finely spread thanks to zinc")
    assert f["check"].startswith("disputed: copper") and run not in note["statement"]


def test_a_run_without_a_reader_keeps_what_was_seen_and_what_failed(folder):  # noqa: F811
    d = folder / "work/figures/raster"
    d.mkdir(parents=True)
    (folder / "work/fact_answers").mkdir()
    (d / "jobs.json").write_text(json.dumps([{"job": "fig1", "figure": "fig1"}]))
    (d / "fig1.r1.txt").write_text("none")
    (folder / "work/fact_answers/picture_fig1.json").write_text(json.dumps(
        {"lines": ["- | C | SEM | scale bar | 30 | nm | -"], "failed": True, "parts": [{"key": "fig1", "panel": "a", "unsettled": ["two curves"]}]}))
    rec = fr.Recorder(folder, Scripted(facts=FACTS), images="all").run()
    assert "30" in [f["value"] for f in rec["facts"]] and not rec["complete"]
    assert "fig1a: not settled: two curves" in rec["not_captured"]["tables_and_figures"]


def test_what_is_missing_keeps_its_sign_and_its_number(folder):  # noqa: F811
    m = Scripted(facts=FACTS, check="MISSING 1.3 | -0.8 V as the bias\nMISSING 1.3, 3.5 nm particles")
    assert fr.Recorder(folder, m).run()["not_captured"]["reported_missing"] == ["1.3: -0.8 V as the bias", "1.3: 3.5 nm particles"]


GROUPED = "Product\tPrice ($)\tV\n\t[$]\t[V]\n\t0.8\t4.7\nCO\t1.2\t6.9\n\t1.5\t9.1\n\t0.3\t0.4\nCHOH 3\t0.5\t0.6\n"


def test_a_row_without_a_name_gets_the_one_it_falls_under(paper):
    inv = fr.inventory(paper("Text.", segments=[GROUPED]))
    base = "T tab1 | subject | [0]\nT tab1 | [1] | price | $ | -\nT tab1 | [2] | voltage | V | -\n"
    facts, left = fr.layout_facts(base + "T tab1 | row 1 | header\nT tab1 | row 2 | CO\nT tab1 | rows 4-4 | CO\nT tab1 | row 5 | CH3OH", inv)
    assert [(f["subject"], f["value"]) for f in facts if f["statement"] == "price"] == [
        ("CO", "0.8"), ("CO", "1.2"), ("CO", "1.5"), ("CHOH 3", "0.3"), ("CHOH 3", "0.5")]
    assert left == ["tab1: row 1 is a header: [$] | [V]"]


def test_a_row_is_never_given_a_name_the_table_does_not_print_nor_dropped_as_a_header(paper):
    inv = fr.inventory(paper("Text.", segments=[GROUPED]))
    facts, left = fr.layout_facts("T tab1 | subject | [0]\nT tab1 | row 2 | Cu\nT tab1 | row 4 | header\nT tab1 | row 5 | -", inv)
    assert [f["subject"] for f in facts if f["statement"] == "V"] == ["row 1", "row 2", "CO", "row 4", "row 5", "CHOH 3"]
    assert "tab1: rows 1, 2, 4, 5: no name of their own, and none was given" in left


def test_the_missing_part_of_a_name_in_two_columns_is_filled(paper):
    inv = fr.inventory(paper("Text.", segments=["Cat\tE\tFE\nCu\t1.0\t40\n\t2.0\t50\n"]))
    facts, _ = fr.layout_facts("T tab1 | subject | [0]+[1]\nT tab1 | [2] | FE | % | -\nT tab1 | row 2 | Cu", inv)
    assert [f["subject"] for f in facts] == ["Cu, 1.0", "Cu, 2.0"]


def test_a_table_with_rows_run_together_is_read_from_the_page_and_kept_if_that_fails(paper):
    ran = "S\tj\tFE\nCu\t1.5\t10\nAg Au Pt\t2.5 3.5 4.5\t20 30 40\n"
    good = "S\tj\tFE\nCu\t1.5\t10\nAg\t2.5\t20\nAu\t3.5\t30\nPt\t4.5\t40"
    page = "Table 1 1.5 2.5 3.5 4.5 10 20 30 40"
    for said, rows in ((good, 4), ("S\tj\nCu\t77.7\nAg\t88.8", 2), ("", 2)):
        d = paper(page, segments=[ran])
        fr.read_tables(d, lambda m, said=said: said)
        assert len(fr.inventory(d)["tables"]["tab1"]["rows"]) == rows
    d = paper(page, segments=[ran])
    fr.read_tables(d, lambda m: "S\tj\tFE\nCu\t1.5\t10")                       # a reading that stopped short
    assert len(fr.inventory(d)["tables"]["tab1"]["rows"]) == 2 and any("run together" in x for x in fr.layout_facts("", fr.inventory(d))[1])
    d = paper(page, segments=[ran, "S\tj\tFE\nNi\t7.5\t70\n"])                    # a table of two pages is not read from one
    fr.read_tables(d, lambda m: good)
    assert "Ni" in [f["subject"] for f in fr.layout_facts("", fr.inventory(d))[0]]
    d, asked = paper(page, segments=["S\tj\nCu\t1.5 2.5 3.5\n"]), []         # one such cell is a list, not rows
    fr.read_tables(d, lambda m: asked.append(m) or "")
    assert not asked


def test_a_header_among_the_rows_is_said_with_the_cells_below_it_and_a_name_may_carry_a_footnotes_mark(paper):
    inv = fr.inventory(paper("Text.", segments=["Method\tNi(L)\tCo(L)\nX-ray\t1\t2\n\tNi(M)\tCo(M)\nDFT\t3\t4\n",
                                                "Cat\tFE\n[Co(L)]b\t5\n\t6\n"]))
    facts, left = fr.layout_facts("T tab1 | subject | [0]\nT tab1 | row 2 | header", inv)
    assert [(f["value"], "under the header" in f["context"] and f["context"].split("header ")[-1]) for f in facts if f["table"].startswith("tab1:")][:4] == [
        ("1", False), ("2", False), ("3", "Ni(M)"), ("4", "Co(M)")]
    assert fr._printed_as("[Co(L)]", ["[Co(L)]b", "[Co(M)]"]) == "[Co(L)]b" and fr._printed_as("Cu", ["Cua", "Ag"]) is None


@pytest.mark.parametrize("name, cells, printed", [
    ("Cu-120", ["Cu-210"], None), ("Cu2Ni1", ["Cu1Ni2"], None), ("0.5", ["-0.5"], None), ("A-1.5", ["A-15"], None), ("Cu+", ["Cu2+", "Cu-"], None),
    ("CH3OH", ["CHOH 3", "CH 4"], "CHOH 3"), ("C2H5OH", ["CHOH 3", "CHOH 2 5"], "CHOH 2 5"), ("CH₄", ["CH 4", "CH 2 4"], "CH 4"),
    ("Fe4Co1/CeO2", ["FeCo/CeO 4 1 2", "FeCo/CeO 3 1 2"], "FeCo/CeO 4 1 2"), ("Fe1Co4/CeO2", ["FeCo/CeO 4 1 2"], None), ("", ["Cu"], None)])
def test_a_rows_name_is_the_one_printed_and_no_other(name, cells, printed):
    assert fr._printed_as(name, cells) == printed


def test_the_rows_an_answer_names_are_read_however_they_are_listed(paper):
    inv = fr.inventory(paper("Text.", segments=["Cat\tFE\nCu\t1\n\t2\n\t3\n\t4\n\t5\n"]))
    for rows in ("rows [2], [3], [4], [5]", "rows 2-5", "Rows 2 to 5", "rows 2, 3 and 4-5"):
        facts, left = fr.layout_facts(f"T tab1 | subject | [0]\nT tab1 | [1] | FE | % | -\nT tab1 | {rows} | Cu\nT tab1 | row 3 | -", inv)
        assert [(f["subject"], f["statement"]) for f in facts] == [("Cu", "FE")] * 5 and not left, rows


def test_a_data_row_is_no_header_whatever_the_answer_says(paper):
    inv = fr.inventory(paper("Text.", segments=["Cat\tE\tFE\n\t–0.7\t–0.8\n\t+0.7\t(0.8)\nAg\tfcc\ttrace\nAu\t1\tx\n"]))
    facts, _ = fr.layout_facts("T tab1 | subject | [0]\n" + "\n".join(f"T tab1 | row {n} | header" for n in range(1, 5)), inv)
    assert len(facts) == 8


def test_two_blank_names_are_both_filled_and_the_groups_reference_goes_with_its_name(paper):
    inv = fr.inventory(paper("Text.", segments=["Cat\tSalt\tFE\tRef\nCu\tKOH\t40\t12\n\t\t50\t\nAg\t\t60\t\n"]))
    base = "T tab1 | subject | [0]+[1]\nT tab1 | [2] | FE | % | -\nT tab1 | cited | [3]\n"
    for said in ("T tab1 | row 2 | Cu\nT tab1 | row 2 | KOH", "T tab1 | row 2 | Cu, KOH", "T tab1 | row 2 | Cu + KOH"):
        facts, left = fr.layout_facts(base + said, inv)
        assert [(f["subject"], f["cited"]) for f in facts] == [("Cu, KOH", True), ("Cu, KOH", True), ("Ag", False)] and not left
