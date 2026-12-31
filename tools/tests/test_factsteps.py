"""The fact record made step by step (tools/factsteps.py) and the page's part of it (site/facts.js)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from scale import factsteps
from scale.factrecord import Recorder
from scale.tests.test_factrecord import FACTS, Scripted, folder  # noqa: F401

FACTS_JS = Path(__file__).resolve().parents[2] / "site" / "facts.js"
ANSWERS = dict(names="Cu/ZnO | the catalyst | 1.1", facts=FACTS, gaps="1.1 | C | Cu/ZnO | pressure | 50 | bar | catalytic test",
               check="0: WRONG not the temperature\nMISSING 1.2 | three hours", fixes="0: keep",
               lacks="1.2 | C | Cu/ZnO | time on stream | 3 | h | 250 °C")


def played(steps, model):
    """The record, and the labels asked at each step."""
    asked, due = [], steps.step()
    while "ask" in due:
        asked.append([q["label"] for q in due["ask"]])
        got = {}
        for q in due["ask"]:
            try:
                got[q["id"]] = {"text": model([{"role": "system", "content": q["system"]}, {"role": "user", "content": q["user"]}])}
            except RuntimeError as e:
                got[q["id"]] = {"error": str(e)}
        due = steps.step(got)
    return due["record"], asked


def bare(rec):
    rec = {**rec, "not_captured": {k: v for k, v in rec["not_captured"].items() if k != "supporting_files"}}    # the steps' own note
    return {**rec, "calls": [c["label"] for c in rec["calls"]], "tokens": None}


def test_the_steps_make_the_recorders_own_record(folder, tmp_path_factory):  # noqa: F811
    other = tmp_path_factory.mktemp("o") / "s"
    shutil.copytree(folder, other)
    whole = Recorder(other, Scripted(**ANSWERS), part=2).run()
    m = Scripted(**ANSWERS)
    rec, asked = played(factsteps.Steps(folder, part=2), m)
    assert bare(rec) == bare(whole)
    assert asked[0] == ["names"] and asked[1] == ["facts1", "facts2"]          # the parts of a step are due together
    assert len(m.tasks) == sum(map(len, asked)) == len(whole["calls"])          # and no call is asked for twice


def test_a_copied_phrase_is_put_in_other_words_at_the_last_step(folder, tmp_path_factory):  # noqa: F811
    class Rewords(Scripted):
        def __call__(self, messages):
            if messages[0]["content"].startswith("You put short technical statements"):
                self.tasks.append("reword")
                return "1. zinc hinders sintering"
            return super().__call__(messages)
    copy = FACTS + "\n1.2 | K | Cu/ZnO | which suggests that zinc keeps the copper dispersed | - | - | suggested"
    answers = {**ANSWERS, "facts": copy, "fixes": "none"}
    other = tmp_path_factory.mktemp("o") / "s"
    shutil.copytree(folder, other)
    whole = Recorder(other, Rewords(**answers)).run()
    rec, asked = played(factsteps.Steps(folder), Rewords(**answers))
    assert asked[-1] == ["reword"] and bare(rec) == bare(whole)
    assert any(f["statement"] == "zinc hinders sintering" for f in rec["facts"])


def test_an_empty_answer_is_asked_for_once_more_and_then_named(folder):  # noqa: F811
    rec, asked = played(factsteps.Steps(folder, gap_parts=0), Scripted(facts=RuntimeError("the model gave no whole answer")))
    assert asked[1:3] == [["facts1"], ["facts1"]]
    assert rec["failed_calls"][0].startswith("facts1") and not rec["complete"]


def test_figures_are_listed_as_not_read_and_the_record_is_not_complete(folder):  # noqa: F811
    (folder / "work" / "doc_map.json").write_text(json.dumps({"format": "scale-docmap/1", "figures": [{"key": "fig2", "page": "1"}], "tables": []}))
    rec, asked = played(factsteps.Steps(folder), Scripted(**ANSWERS))
    assert rec["not_captured"]["tables_and_figures"] == ["fig2: figures were not read in this run"] and rec["complete"] is False
    assert not any(x.startswith("layout") for a in asked for x in a)


def test_a_table_the_code_cannot_read_is_transcribed_from_the_page_image(tmp_path):
    fitz = pytest.importorskip("pymupdf")
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "The two catalysts were tested at 250 C in a fixed-bed reactor for 3 h.")
    page.insert_text((72, 120), "Table 1. Conversion of the two catalysts.")
    page.insert_text((72, 140), "Cu 8.1 CuZn 12.5")
    doc.save(tmp_path / "p.pdf")
    lines = "1.1 | C | the catalysts | temperature | 250 | °C | -"
    for said, cells in ({"text": "Catalyst\tConversion (%)\nCu\t8.1\nCuZn\t12.5"}, 2), ({"error": "no images here"}, 0):
        d = tmp_path / f"s{cells}"
        steps = factsteps.start(d, tmp_path / "p.pdf")
        m = json.loads((d / "work/doc_map.json").read_text())
        assert [t["key"] for t in m["tables"]] == ["tab1"] and not m["tables"][0].get("segments")
        due = steps.step()["ask"]
        assert [(q["label"], q["role"]) for q in due] == [("tables", "look")] and due[0]["image"].startswith("iVBOR")
        assert json.loads((d / "work/doc_map.json").read_text()) == m                    # unanswered: nothing kept
        due = steps.step({due[0]["id"]: said})
        assert [q["label"] for q in due["ask"]] == ["names"]
        script = Scripted(facts=lines)

        def model(messages, script=script):
            if "say what the columns" in messages[-1]["content"].lower() or "# The tables" in messages[-1]["content"]:
                return "none"
            return script(messages)
        while "ask" in due:
            due = steps.step({q["id"]: {"text": model([{"role": "user", "content": q["user"]}])} for q in due["ask"]})
        rec = due["record"]
        assert rec["counts"]["table_facts"] == cells and bool(rec["failed_calls"]) == (not cells)
        assert rec["complete"] is bool(cells)


def test_a_pdf_is_started_without_a_network_and_its_empty_pages_are_named(tmp_path):
    fitz = pytest.importorskip("pymupdf")
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "The Cu/ZnO catalyst was tested at 250 C and 50 bar in a fixed-bed reactor.")
    doc.new_page()
    doc.save(tmp_path / "p.pdf")
    steps = factsteps.start(tmp_path / "s", tmp_path / "p.pdf")
    rec, _ = played(steps, Scripted(facts="1.1 | C | Cu/ZnO | temperature | 250 | °C | -"))
    assert rec["not_captured"]["pages_without_text"] == [2] and rec["complete"] is False
    blank = fitz.open()
    blank.new_page()
    blank.save(tmp_path / "scan.pdf")
    with pytest.raises(factsteps.ScaleError, match="no text layer"):
        factsteps.start(tmp_path / "s2", tmp_path / "scan.pdf")


def test_the_page_asks_again_only_when_the_provider_was_busy_and_keeps_what_it_has():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    script = f"""import {{ answerAll }} from {json.dumps(FACTS_JS.as_uri())};
const err = (status) => Object.assign(new Error("HTTP " + status), {{ status }});
const due = ["a", "b", "c", "d", "e", "f"].map((id) => ({{ id }})), waits = [], got = {{}}, tries = {{}};
let under = 0, most = 0;
const call = async (q) => {{ tries[q.id] = (tries[q.id] || 0) + 1; most = Math.max(most, ++under); await new Promise((r) => setTimeout(r, 5)); under--;
  if (q.id === "b" && tries.b < 3) throw err(429); return {{ text: q.id }}; }};
await answerAll(due, got, call, {{ wait: async (s) => waits.push(s) }});
const got2 = {{}}, n = {{}}; let why = "";
const bad = async (q) => {{ n[q.id] = (n[q.id] || 0) + 1; if (q.id === "b" && n.b === 1) throw err(401); return {{ text: q.id }}; }};
try {{ await answerAll(due, got2, bad); }} catch (e) {{ why = e.message; }}
const kept = Object.keys(got2).length;
await answerAll(due, got2, bad);
let halted = ""; try {{ await answerAll(due, {{}}, bad, {{ stopped: () => true }}); }} catch (e) {{ halted = e.message; }}
console.log(JSON.stringify({{ all: Object.keys(got).length, b: tries.b, waits, most, why, kept, end: Object.keys(got2).length, n, halted }}));"""
    run = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    r = json.loads(run.stdout.strip().splitlines()[-1])
    assert (r["all"], r["b"], r["waits"], r["most"]) == (6, 3, [4, 15], 4)
    assert r["why"] == "HTTP 401" and 0 < r["kept"] < 6 and r["end"] == 6
    assert r["n"]["b"] == 2 and all(v == 1 for k, v in r["n"].items() if k != "b")     # nothing answered is paid for twice
    assert r["halted"].startswith("Stopped")


def test_the_facts_worker_gets_no_key_and_the_page_says_where_the_text_goes():
    site = FACTS_JS.parent
    js, worker, page = (site / "explorer.js").read_text(), (site / "factsworker.js").read_text(), (site / "index.html").read_text()
    assert "ownKey" not in worker and "ownKey" not in FACTS_JS.read_text() and "fetch(" not in FACTS_JS.read_text()
    assert worker.count("fetch(") == 1 and 'fetch("py/scale-py.zip")' in worker
    row = page[page.index('id="facts-row"'):page.index("</details>", page.index('id="facts-row"'))]
    assert "The PDF" in row and "SCALE collects facts, not papers" in row and "do not replace the paper" in row
    facts = js[js.index("async function startFacts("):js.index("// The commons holds the source already")]
    send = (site / "sendfacts.js").read_text()
    assert "contribute" not in facts and facts.count("offerToSend(") == 1 and "aboutOf(rec, factsWho.crossref" in facts   # the record, not the file
    assert "pdf" not in send.lower().replace("neither the pdf nor its text", "") and "SCALE does not collect original papers" in page


def test_an_old_table_finders_grid_is_only_a_fallback(folder, monkeypatch):  # noqa: F811
    (folder / "work/tables").mkdir()
    (folder / "work/tables/tab1.tsv").write_text("Catalyst\tConversion (%)\nCu\t8\n")
    m = {"format": "scale-docmap/1", "figures": [], "tables": [{"key": "tab1", "page": "1", "pdf_page": 1, "segments": [{"tsv": "work/tables/tab1.tsv", "page": "1"}]}]}
    listed = folder / "work/doc_map.json"
    from scale import factrecord
    monkeypatch.setattr(factrecord.figurerows, "_pdf_path", lambda *a: folder / "p.pdf")
    monkeypatch.setattr(factrecord.sourcetext, "render_page", lambda *a: b"png")
    for finder, said, rows in (2, None, "8"), (1, {"text": "Catalyst\tConversion (%)\nCu\t8\nCu/ZnO\t12.5"}, "8 12.5"), (1, {"error": "no images"}, "8"):
        listed.write_text(json.dumps(m))
        (folder / "work/tables/tab1.tsv").write_text("Catalyst\tConversion (%)\nCu\t8\n")
        monkeypatch.setattr(factsteps, "_finder", lambda: finder)
        steps = factsteps.Steps(folder)
        due = steps.step()
        if said:
            assert [q["role"] for q in due["ask"]] == ["look"]
            due = steps.step({due["ask"][0]["id"]: said})
        assert [q["label"] for q in due["ask"]] == ["names"]
        t = steps.recorder.inv["tables"]["tab1"]
        assert " ".join(r[1] for r in t["rows"]) == rows and steps.short == (["tab1"] if said and "error" in said else [])


def test_a_table_nobody_read_leaves_the_record_incomplete(folder):  # noqa: F811
    (folder / "work/doc_map.json").write_text(json.dumps({"format": "scale-docmap/1", "figures": [], "tables": [
        {"key": "tab1", "page": "1", "pdf_page": 1, "read": "refused"}]}))
    script = Scripted(**ANSWERS)
    rec, _ = played(factsteps.Steps(folder), lambda m: "none" if "Say what each table column" in m[-1]["content"] else script(m))
    assert not rec["failed_calls"] and "tab1" in rec["not_captured"]["tables_and_figures"][0] and rec["complete"] is False
    assert rec["not_captured"]["supporting_files"]


def test_the_further_pages_of_a_table_are_kept_and_named(folder, monkeypatch):  # noqa: F811
    from scale import factrecord
    monkeypatch.setattr(factrecord.figurerows, "_pdf_path", lambda *a: folder / "p.pdf")
    monkeypatch.setattr(factrecord.sourcetext, "render_page", lambda *a: b"png")
    monkeypatch.setattr(factsteps, "_finder", lambda: 1)
    (folder / "work/tables").mkdir()
    segments = []
    for n, cell in ("1", "8"), ("2", "9"):
        (folder / f"work/tables/tab1.p{n}.tsv").write_text(f"Catalyst\tConversion (%)\nCu\t{cell}\n")
        segments.append({"tsv": f"work/tables/tab1.p{n}.tsv", "page": n})
    (folder / "work/doc_map.json").write_text(json.dumps({"format": "scale-docmap/1", "figures": [], "tables": [
        {"key": "tab1", "page": "1", "pdf_page": 1, "segments": segments}]}))
    steps = factsteps.Steps(folder)
    steps.step({steps.step()["ask"][0]["id"]: {"text": "Catalyst\tConversion (%)\nCu\t8\nCu/ZnO\t12.5"}})
    assert [r[1] for r in steps.recorder.inv["tables"]["tab1"]["rows"]] == ["8", "12.5", "9"] and steps.short == ["tab1"]


def test_a_cut_answer_keeps_its_whole_lines_and_every_try_is_counted(folder):  # noqa: F811
    use = {"model": "m", "prompt": 10, "completion": 5}
    due, asked = factsteps.Steps(folder), []
    step = due.step()
    script = Scripted(**{**ANSWERS, "check": "none"})
    while "ask" in step:
        got = {}
        for q in step["ask"]:
            asked.append(q["label"])
            text = script([{"role": "system", "content": q["system"]}, {"role": "user", "content": q["user"]}])
            got[q["id"]] = {"text": text, "usage": use}
            if q["label"].startswith("check"):
                got[q["id"]] = {"error": "the model gave no whole answer (max_tokens)", "partial": "0: WRONG not the temperature\n1: WR", "usage": use}
            elif q["label"] == "names" and asked.count("names") == 1:
                got[q["id"]] = {"error": "the model gave no whole answer (empty)", "usage": use}
        step = due.step(got)
    rec = step["record"]
    assert rec["counts"]["checker_flagged"] == 1 and sum(x.startswith("check") for x in asked) == 1 and not rec["complete"]
    assert next(c for c in rec["calls"] if c["label"] == "names")["completion"] == 10


@pytest.mark.parametrize("how", ["error", "answer"])            # the worker dies, or Python in it does
def test_stop_ends_a_wait_and_a_dead_worker_is_begun_again_from_the_answers(how):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    script = f"""import {{ answerAll, makeFacts, mayRetry }} from {json.dumps(FACTS_JS.as_uri())};
const out = {{}}, HOW = {json.dumps(how)}; let calls = 0, halt = false;
const busy = async () => {{ calls++; setTimeout(() => (halt = true), 20); throw Object.assign(new Error("busy"), {{ status: 429 }}); }};
const t = Date.now();
await answerAll([{{ id: "a" }}], {{}}, busy, {{ stopped: () => halt }}).catch((e) => (out.stop = e.message));
out.calls = calls; out.secs = (Date.now() - t) / 1000;
out.retry = [mayRetry({{ unreachable: true }}, false), mayRetry({{ unreachable: true }}, true), mayRetry({{ status: 400 }})];
let born = 0, die = true;
globalThis.Worker = class {{ constructor() {{ born++; this.have = null; }} terminate() {{}}
  postMessage(m) {{ setTimeout(() => {{
    if (m.op === "start") {{ this.have = {{}}; return this.onmessage({{ data: {{ id: m.id, ok: true, result: {{ ask: [{{ id: "a", label: "names" }}] }} }} }}); }}
    Object.assign(this.have, m.answers);
    if (die && this.have.b) {{ die = false; return HOW === "error" ? this.onerror({{ preventDefault() {{}}, message: "out of memory" }})
      : this.onmessage({{ data: {{ id: m.id, ok: false, error: "out of memory" }} }}); }}
    const next = !this.have.a ? "a" : !this.have.b ? "b" : null;
    this.onmessage({{ data: {{ id: m.id, ok: true, result: next ? {{ ask: [{{ id: next, label: "facts1" }}] }} : {{ record: {{ ok: true }} }} }} }}); }}, 1); }} }};
const paid = [];
const run = makeFacts({{ file: {{ arrayBuffer: async () => new ArrayBuffer(4) }}, name: "p.pdf", call: async (q) => {{ paid.push(q.id); return {{ text: q.id }}; }}, say() {{}} }});
out.died = await run.go().catch((e) => e.message); out.begun = run.begun();
out.record = await run.go(); out.paid = paid; out.born = born;
console.log(JSON.stringify(out));"""
    run = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    r = json.loads(run.stdout.strip().splitlines()[-1])
    assert r["stop"].startswith("Stopped") and r["calls"] == 1 and r["secs"] < 3 and r["retry"] == [False, True, False]
    assert "out of memory" in r["died"] and r["begun"] and r["record"] == {"ok": True} and r["paid"] == ["a", "b"] and r["born"] == 2


@pytest.mark.parametrize("status, message, change, unread", [
    (400, "content must be a string", False, True), (400, "this model does not support images", False, True), (None, "maximum context length", True, True),
    (400, "Your credit balance is too low to access the API", False, False), (404, "The model `x` does not exist", False, False), (401, "invalid x-api-key", False, False)])
def test_a_refused_picture_is_an_unread_table_and_an_account_error_stops(status, message, change, unread):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    js = (FACTS_JS.parent / "explorer.js").read_text(encoding="utf-8")
    code = js[js.index("async function factCall("):js.index("async function factAsk(")]
    script = f"""const factAsk = async () => {{ throw Object.assign(new Error({json.dumps(message)}), {{ status: {json.dumps(status)}, changeModel: {json.dumps(change)} }}); }};
{code}
console.log(await factCall("openai", {{ role: "look" }}).then((a) => !!a.error, () => false));"""
    run = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0 and run.stdout.strip() == json.dumps(unread), run.stderr


def test_the_page_names_the_licence_and_the_source_of_the_pdf_reader_it_loads():
    site = FACTS_JS.parent
    page, notice = (site / "index.html").read_text(encoding="utf-8"), (site.parent / "NOTICE").read_text(encoding="utf-8")
    assert '"pymupdf"' in (site / "factsworker.js").read_text(encoding="utf-8")
    part = page[page.index('id="facts-row"'):page.index('id="facts-start"')]
    for said in ("GNU AGPL", "https://github.com/pymupdf/PyMuPDF/tree/", "https://github.com/ArtifexSoftware/mupdf", "github.com/trace-ai-org/scale"):
        assert said in part
    assert "PyMuPDF" in notice and "GNU AGPL" in notice
