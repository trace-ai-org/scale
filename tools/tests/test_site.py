"""The static site (scale site build): the repository's graphs and their plans as data, and the scale package the
explorer runs in the browser, which works from its bundled data alone (no checkout), as a wheel does."""

import hashlib
import json
import re
import shutil
import subprocess
import sys
import zipfile

import pytest

from conftest import REPO
from scale import commons
from scale import graphparts as gp
from scale import site
from scale.cli import main


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("site") / "_site"
    return out, site.build(REPO, out)


def test_the_site_lists_the_curated_graphs(built):
    out, res = built
    entries = json.loads((out / "data/graphs.json").read_text())["graphs"]
    ids = [e["id"] for e in entries]
    assert ids == res["graphs"] and len(set(ids)) == len(ids)
    # the curated graphs, built from their parts; a parts folder with no source yet is left out (catal-commons is offered
    # from its start, so that its first source can be contributed), examples are not offered
    assert set(ids) == {g.name for g in (REPO / "graphs").iterdir() if gp.is_parts_folder(g)
                        and (g.name == "catal-commons" or any((gp.parts_root(g) / "sources").glob("*.json")))}
    assert "catal-commons" in ids
    assert "methanol-synthesis-pre1966" in ids
    # example questions (graphs/<id>/questions.yaml) go with their graph, for the explorer to offer
    meth = next(e for e in entries if e["id"] == "methanol-synthesis-pre1966")
    assert meth["questions"] and all(q["question"].endswith("?") for q in meth["questions"])
    for e in entries:
        doc = json.loads((out / e["path"]).read_text())
        assert (len(doc["nodes"]), len(doc["links"])) == (e["nodes"], e["links"]), e["id"]
    assert all(e["from"].startswith("graphs/") for e in entries)
    assert (out / "data/query-graph.md").read_text().lstrip().startswith("#")       # the skill, without its front matter
    for page in site.PAGES:
        assert (out / page).is_file(), page


def test_every_example_question_finds_evidence(built):
    """Each example question a graph offers finds quotes of that graph in the page's search (the reader's first look,
    before a model answers it)."""
    from scale.passages import Index, evidence_items, search_quotes
    out, _ = built
    for e in json.loads((out / "data/graphs.json").read_text())["graphs"]:
        if not e.get("questions"):
            continue
        ix = Index.build(evidence_items(json.loads((out / e["path"]).read_text())))
        for q in e["questions"]:
            hits = search_quotes(ix, q["question"], k=5)
            assert len(hits) == 5 and hits[0]["score"] > 0.3, (e["id"], q["question"])


QUESTIONS_JS = (REPO / "site/questions.js").as_uri()
BUNDLE_JS = (REPO / "site/bundle.js").as_uri()
ELECTRO = REPO / "tools/tests/fixtures/explorer-questions/co2rr-electro.json"


def node_or_skip():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    return node


def test_a_service_added_by_its_address_is_its_own_provider_and_only_https_or_this_computer():
    node = node_or_skip()
    js = (REPO / "site/explorer.js").read_text(encoding="utf-8")
    rule = js[js.index("const PROVIDERS = {"):js.index("// A question runs until the model answers")]
    saved = json.dumps([{"provider": "other:https://llm.saved.edu/v1", "key": "k"}, {"provider": "other:http://evil.example/v1"}, None])
    ok = ["https://llm.example.edu/v1/", "https://llm.example.edu/v1/chat/completions", "http://localhost:11434/v1", "https://other.edu/v1"]
    bad = ["", "llm.example.edu", "http://llm.example.edu/v1", "javascript:alert(1)", "https://u:p@llm.example.edu/v1",
           "https://llm.example.edu/v1?key=1", "http://localhost.example.edu/v1"]
    script = (f"const store = {{ get: () => {json.dumps(saved)} }};\n" + rule
              + f"const said = (t) => {{ try {{ return otherProvider(t); }} catch (e) {{ return e.message; }} }};"
              f"console.log(JSON.stringify({{ ok: {json.dumps(ok)}.map(said), bad: {json.dumps(bad)}.map(said), all: PROVIDERS, arc: PROVIDERS[otherProvider(Object.keys(KNOWN)[0])] }}));")
    run = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout)
    assert out["ok"] == ["other:https://llm.example.edu/v1"] * 2 + ["other:http://localhost:11434/v1", "other:https://other.edu/v1"]
    assert not any(said.startswith("other:") for said in out["bad"])
    assert "other:https://llm.saved.edu/v1" in out["all"] and "other:http://evil.example/v1" not in out["all"]
    assert out["all"]["other:https://llm.example.edu/v1"]["url"] == "https://llm.example.edu/v1/chat/completions"
    # every provider is https and names the host its key goes to; a service by its address streams its replies
    for name, p in out["all"].items():
        if "url" in p and not p.get("here"):
            assert p["url"].startswith("https://") and p["url"].split("/")[2] == p["host"], name
    assert out["arc"]["name"] == "Virginia Tech ARC" and out["arc"]["stream"] is True and out["arc"]["host"] == "llm-api.arc.vt.edu"
    # a key goes only to the provider it was saved for, also when the reader switches while a question runs
    assert js.count("if (provider !== ownProvider) throw") == 1 and 'if (ownProvider !== "anthropic") throw' in js
    assert "const sameKey = editing && editing.provider === provider;" in js


def test_a_model_not_up_to_a_paper_is_named_with_a_better_one_and_a_key_problem_is_not_blamed_on_it():
    node = node_or_skip()
    js = (REPO / "site/explorer.js").read_text(encoding="utf-8")
    code = (js[js.index("const PROVIDERS = {"):js.index("// A question runs until the model answers")]
            + js[js.index("const NEEDS = "):js.index("const FINISH_UP = ")] + js[js.index("async function chat("):js.index("let proposeText")])
    script = "const store = { get: () => '' }; let ownKey = 'k', ownProvider, ownModel, reply;\n" + code + """
globalThis.fetch = async () => new Response(JSON.stringify(reply[1]), { status: reply[0], headers: { "content-type": "application/json" } });
const arc = otherProvider(Object.keys(KNOWN)[0]), mine = otherProvider("https://llm.example.edu/v1"), out = {};
const set = (p, m) => { ownProvider = p; ownModel = m; };
const fails = async (status, body) => { reply = [status, body]; return chat(ownProvider, {}).catch((e) => ({ said: e.message, change: !!e.changeModel })); };
set(arc, "GLM-5.3"); out.small = modelNote(); out.context = await fails(400, { error: { message: "This model's maximum context length is 131072 tokens." } });
set(arc, "DeepSeek-V4.1-Flash"); out.good = modelNote();
set(mine, "tiny"); out.unknown = modelNote(); out.tools = await fails(400, { error: { message: "tool choice is not supported" } });
out.key = await fails(401, { detail: "Not authenticated" }); out.rate = await fails(429, { error: { message: "slow down" } });
set("anthropic", "claude-opus-5-6"); out.claude = modelNote();
console.log(JSON.stringify(out));
"""
    run = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout)
    assert out["small"]["warn"] and "use DeepSeek-V4.1-Flash" in out["small"]["text"]
    assert out["good"] is None and out["claude"] is None
    assert not out["unknown"]["warn"] and "large context window (200,000 tokens or more)" in out["unknown"]["text"]
    assert out["context"]["change"] and "no longer fit" in out["context"]["said"] and "DeepSeek-V4.1-Flash" in out["context"]["said"]
    assert out["tools"]["change"] and "call tools" in out["tools"]["said"]
    assert not out["key"]["change"] and "Not authenticated" in out["key"]["said"] and not out["rate"]["change"]


def test_a_curation_goes_on_until_the_model_says_it_is_done_and_a_streamed_reply_is_read_whole():
    node = node_or_skip()
    js = (REPO / "site/explorer.js").read_text(encoding="utf-8")
    code = (js[js.index("async function streamed("):js.index("// OpenAI's chat completions format, which every")]
            + js[js.index("const whole = (obj)"):js.index("\n", js.index("const whole = (obj)"))] + "\n"
            + js[js.index("async function modelLoop("):js.index("const OWN_OUTPUT")])
    script = code + """
const OWN_OUTPUT = 32000, PROVIDERS = { x: { limit: "max_tokens" } }, ownProvider = "x", ownModel = "m";
let replies, sent; const chat = async (p, body) => { sent.push(JSON.parse(JSON.stringify(body.messages))); return replies.shift(); };
const say = (content, finish_reason = "stop", tool_calls) => ({ choices: [{ message: { role: "assistant", content, ...(tool_calls ? { tool_calls } : {}) }, finish_reason }] });
const tool = (name) => say("", "tool_calls", [{ id: "1", type: "function", function: { name, arguments: "{}" } }]);
const go = async (list, carryOn) => { replies = list; sent = []; const r = await modelLoop({ system: "s", tools: [], first: "f", run: async () => "ok",
  stop: "done", carryOn, wrapUp: "w", stopNow: () => false, progress: () => {}, alive: () => true });
  return { stopped: r.stopped, done: !!r.stopInput, calls: r.calls, last: sent.at(-1).at(-1).content }; };
const out = {};
out.goesOn = await go([say("", "length"), say("I will read it."), tool("read_pages"), say("Now."), tool("done")], "go on");
out.givesUp = await go([say("", "length"), say("", "length"), say("", "length"), say("", "length"), tool("done")], "go on");
out.question = await go([say("The answer."), tool("done")], "");
const stream = (...parts) => new Response(new ReadableStream({ start(c) { for (const p of parts) c.enqueue(new TextEncoder().encode(p)); c.close(); } }));
const d = (o) => "data: " + JSON.stringify(o) + "\\n\\n", delta = (x, f = null) => ({ choices: [{ delta: x, finish_reason: f }] });
const args = d(delta({ tool_calls: [{ index: 0, function: { arguments: 'st":1}' } }] }, "tool_calls"));
out.streamed = await streamed(stream(d(delta({ role: "assistant", reasoning_content: "hm" })), d(delta({ content: "Hé" })),
  d(delta({ tool_calls: [{ index: 0, id: "a", function: { name: "read_pages", arguments: '{"fir' } }] })), args.slice(0, 30), args.slice(30),
  d({ choices: [], usage: { completion_tokens: 7 } }), "data: [DONE]\\n\\n"), "X");
out.broken = await streamed(stream(d(delta({ content: "half" }))), "X").catch((e) => e.message);
out.refused = await streamed(stream(d({ error: { message: "busy" } })), "X");
console.log(JSON.stringify(out));
"""
    run = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout)
    assert out["goesOn"]["done"] and not out["goesOn"]["stopped"] and out["goesOn"]["calls"] == 5
    assert not out["givesUp"]["done"] and out["givesUp"]["stopped"] == "the reply ran out of room" and out["givesUp"]["calls"] == 4
    assert "length limit" in out["givesUp"]["last"] and out["question"]["calls"] == 1 and not out["question"]["stopped"]
    choice = out["streamed"]["choices"][0]
    assert choice["message"]["content"] == "Hé" and choice["finish_reason"] == "tool_calls" and out["streamed"]["usage"]["completion_tokens"] == 7
    assert choice["message"]["tool_calls"] == [{"id": "a", "type": "function", "function": {"name": "read_pages", "arguments": '{"first":1}'}}]
    assert "broke off" in out["broken"] and out["refused"]["error"]["message"] == "busy"
    # a curation that recorded nothing beyond its source fails, before its graph is titled or added
    own = js[js.index("async function curateCore("):js.index("async function curateOwnKey(")]
    assert "carryOn: CARRY_ON" in own and own.index("curatedAny(") < own.index("graphTitle(")


def run_node(node, script, timeout=300):
    run = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=timeout)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def made_questions(node, paths):
    """site/questions.js run on each graph file: its made questions, twice, to see they are the same."""
    return run_node(node, f"import {{ makeQuestions }} from {json.dumps(QUESTIONS_JS)};\n"
                          "import { readFileSync } from 'node:fs';\n"
                          f"console.log(JSON.stringify({json.dumps([str(p) for p in paths])}.map((p) => {{\n"
                          "  const d = JSON.parse(readFileSync(p, 'utf8'));\n"
                          "  return { qs: makeQuestions(d), again: makeQuestions(d) }; })));")


def run_plans(doc_path, qs, tmp_path):
    """Each question's plan run by SCALE's query tool on the document, as the page's worker runs it (the same toolkit)."""
    from scale.api import ScaleToolkit
    work = tmp_path / f"work-{abs(hash(str(doc_path)))}"
    work.mkdir(exist_ok=True)
    shutil.copy(doc_path, work / "g.json")
    kit = ScaleToolkit(workspace=str(work))
    return [kit.call("query", {"path": "g.json", "plan": q["plan"], "view": "summary"}) for q in qs]


DIRECTIONS = {"condition effects", "roles and mechanism", "failure and stability", "comparison", "strength of evidence", "preparation",
              "conditions and outcomes"}


def offered(doc, qs, results, where):
    """Each made question follows one of the directions, the records it names are this graph's, as the graph names them,
    and its plan runs; the questions the page can offer are those whose plan returns the groups it needs
    (verifyQuestions, which stops at five), returned here."""
    names = {n["props"].get("name") for n in doc["nodes"]}
    out = []
    for q, r in zip(qs, results, strict=True):
        assert q["made"] and q["question"].endswith("?") and q["kind"] in DIRECTIONS and "records" not in q, (where, q)
        assert all(n.lower() in q["question"].lower() and n in names for n in q["names"]), (where, q)   # named from its records
        assert not r.get("error") and r.get("status"), (where, q["question"], r.get("error"))           # a plan that runs
        if r["status"] == "answered" and r["returned"]["matched"] >= q["least"]:
            out.append(q)
    return out


def public_example_documents():
    out = []
    for p in sorted((REPO / "domain/examples").rglob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(d, dict) and isinstance(d.get("nodes"), list) and isinstance(d.get("links"), list):
            out.append(p)
    return out


def test_every_graph_offers_its_own_questions_first_then_made_ones_its_plans_verify(built, tmp_path):
    """The explorer offers up to five questions for every graph (site/questions.js): the graph's own (questions.yaml)
    first, then ones made from its records, each offered only once its query plan, run by SCALE in the page, returns
    rows (verifyQuestions); no model is called and the same graph gives the same questions."""
    node = node_or_skip()
    out, _ = built
    js = (REPO / "site/explorer.js").read_text(encoding="utf-8")
    assert 'import { questionsFor, verifyQuestions } from "./questions.js";' in js and "questions.js" in site.PAGES
    # the plans run in the page's worker, by the query tool the model's plans run on
    assert 'verifyQuestions(g.doc, (plan) => rpc({ op: "call", tool: "query", args: { plan, view: "summary", path: file } })' in js
    for e in json.loads((out / "data/graphs.json").read_text())["graphs"]:
        path = out / e["path"]
        doc = json.loads(path.read_text())
        if not doc["nodes"]:
            continue
        made = made_questions(node, [path])[0]
        results = run_plans(path, made["qs"], tmp_path)
        verified_here = offered(doc, made["qs"], results, e["id"])
        assert verified_here, e["id"]
        # the page's verification keeps exactly the questions whose plan returns rows (one is made to return none here)
        answers = [{"status": r["status"], "returned": r["returned"]} for r in results]
        if answers:
            answers[0] = {"status": "no_matching_record", "returned": {"matched": 0}}
        script = (f"import {{ questionsFor, verifyQuestions }} from {json.dumps(QUESTIONS_JS)};\n"
                  "import { readFileSync } from 'node:fs';\n"
                  f"const e = JSON.parse(readFileSync({json.dumps(str(out / 'data/graphs.json'))}, 'utf8')).graphs"
                  f".find((g) => g.id === {json.dumps(e['id'])});\n"
                  f"const d = JSON.parse(readFileSync({json.dumps(str(path))}, 'utf8')), answers = {json.dumps(answers)};\n"
                  "let i = 0;\n"
                  "const verified = await verifyQuestions(d, async () => answers[i++]);\n"
                  "console.log(JSON.stringify([questionsFor(e, verified), questionsFor(e, verified), verified.map((q) => q.question)]));")
        qs, again, verified = run_node(node, script, 120)
        assert verified == [q["question"] for q in verified_here if q is not made["qs"][0]][:5]   # none without rows
        assert qs == again and 1 <= len(qs) <= 5, (e["id"], qs)                # the same each time, five at most
        assert len({q["question"] for q in qs}) == len(qs) and all(q["question"].endswith("?") for q in qs)
        own = [q["question"] for q in e.get("questions") or []][:5]
        assert [q["question"] for q in qs[: len(own)]] == own                     # the graph's own first
        assert all(q["question"] in verified for q in qs[len(own):])


def test_made_questions_are_each_graphs_own_and_verified_by_their_plans(tmp_path):
    """The same directions, each graph's own records: an electrochemical graph is asked how the potential changes the
    Faradaic efficiency and how its two metals compare, never about temperatures and pressures it does not record; a
    thermal graph about what its tests state; a graph whose tests carry no values gets no question about them, and a
    question whose records rest on a retracted source is made but not offered."""
    node = node_or_skip()
    methanol = tmp_path / "methanol.json"
    methanol.write_text(json.dumps(gp.build_folder(REPO / "graphs/methanol-synthesis-pre1966")))
    bare = json.loads(ELECTRO.read_text())                     # the electro fixture with its tests' values taken away
    for n in bare["nodes"]:
        for k in ("electrode_potential", "current_density", "faradaic_efficiency"):
            n["props"].pop(k, None)
    (tmp_path / "bare.json").write_text(json.dumps(bare))
    # the lifecycle example with only the test of its retracted source left
    gone = json.loads((REPO / "domain/examples/scale-catal/source-lifecycle/retracted-source.json").read_text())
    kept = "ex:exmpl/lifecycle-example/test/zno"
    gone["nodes"] = [n for n in gone["nodes"] if n["id"] != kept]
    gone["links"] = [e for e in gone["links"] if kept not in (e["source"], e["target"])]
    (tmp_path / "gone.json").write_text(json.dumps(gone))
    paths = [methanol, ELECTRO, tmp_path / "bare.json", tmp_path / "gone.json", *public_example_documents()]
    got = dict(zip(paths, made_questions(node, paths)))
    asked = {}
    for p, made in got.items():
        assert made["qs"] == made["again"], p                          # the same graph, the same questions
        asked[p] = [q["question"] for q in offered(json.loads(p.read_text()), made["qs"], run_plans(p, made["qs"], tmp_path), p.name)]
    tested = "Which catalysts were tested for the reaction CO + 2 H2 -> CH3OH, under what conditions and with what results?"
    assert tested in [q["question"] for q in got[tmp_path / "gone.json"]["qs"]] and tested not in asked[tmp_path / "gone.json"]
    # each graph its own: the methanol graph, the electro fixture and the thermal example share no question
    trio = [methanol, ELECTRO, REPO / "domain/examples/scale-catal/example.json"]
    assert all(asked[p] for p in trio)
    for a, b in ((0, 1), (1, 2), (0, 2)):
        assert not set(asked[trio[a]]) & set(asked[trio[b]])
    # one source: nothing is asked about sources agreeing
    electro = asked[ELECTRO]
    assert electro[0] == "How does electrode potential change the Faradaic efficiency in CO2 reduction to CO?"
    assert ("How do catalysts containing Ag compare with those containing Au for CO2 reduction to CO, at similar electrode "
            "potentials and current densities?") in electro
    assert not any(re.search(r"temperature|pressure", q, re.I) for q in electro)
    plan = got[ELECTRO]["qs"][0]["plan"]          # the plan that verified it asks for the values the question names
    assert {f["prop"] for f in plan["match"]["where"]} == {"electrode_potential", "faradaic_efficiency"}
    # the methanol graph fills in every direction, each question resting on three sources or more
    pairs = {q["kind"]: q for q in got[methanol]["qs"]}
    assert set(pairs) == DIRECTIONS - {"conditions and outcomes"} and all(q["plan"]["having"][0]["value"] == 3 for q in pairs.values())
    assert any(re.search(r"temperature|pressure", q) for q in asked[methanol]) and not any("Faradaic" in q for q in asked[methanol])
    # a condition's effect is asked of what the sources conclude, where several state it
    assert pairs["condition effects"]["question"] == ("What do the sources conclude about the effect of temperature on methanol "
                                                      "synthesis from carbon monoxide, and where do they disagree?")
    assert pairs["condition effects"]["plan"]["match"]["label"] == "Claim"
    # tests with no values: no question about them
    assert not any(q["kind"] in ("condition effects", "comparison") for q in got[tmp_path / "bare.json"]["qs"])


def test_made_questions_follow_what_several_sources_say_in_names_a_reader_knows(tmp_path):
    """In a graph of ten sources or more a question is about what three of them speak of, not what one long paper
    repeats; a reaction's names count as one reaction; a paper's own sample label is never asked about; carbon monoxide
    (CO) is not cobalt (Co)."""
    node = node_or_skip()
    nodes, links = [], []

    def add(i, label, **props):
        nodes.append({"id": i, "label": label, "props": {"name": i, **props}})

    def link(a, t, b):
        links.append({"source": a, "type": t, "target": b})
    for k in range(12):
        add(f"s{k}", "Source")
    add("rx1", "Reaction", name="CO2 reduction reaction (CO2RR)")
    add("rx2", "Reaction", name="Electrochemical CO2 reduction")
    add("rx3", "Reaction", name="Ethanol oxidation")
    for i, name in (("co", "CO"), ("cobalt", "Co"), ("cu", "Cu"), ("label", "Catalyst No. 1 zinc powder")):
        add(i, "ChemicalSpecies", name=name)
        add(f"cat-{i}", "Catalyst")
        if i != "co":
            link(f"cat-{i}", "HAS_COMPONENT", i)
    n = 0

    def test_of(source, rx, cat):
        nonlocal n
        n += 1
        add(f"t{n}", "CatalyticTest", test_kind="activity", driving_forces=["electro"],
            electrode_potential={"status": "present", "value": -n / 10, "unit": "V"}, faradaic_efficiency={"status": "present", "value": n, "unit": "%"})
        link(f"t{n}", "OF_REACTION", rx), link(f"t{n}", "USES_CATALYST", cat), link(f"t{n}", "REPORTED_IN", source)
    for _ in range(30):                                        # one paper, thirty tests of a reaction and a labelled sample
        test_of("s0", "rx3", "cat-label")
    for source, rx in (("s1", "rx1"), ("s2", "rx2"), ("s3", "rx2")):
        for _ in range(2):                                     # each catalyst at two potentials: a trend within the paper
            test_of(source, rx, "cat-cu"), test_of(source, rx, "cat-cobalt")
    for k, about in enumerate(["co"] * 5 + ["cu"] * 3 + ["label"] * 4):
        add(f"c{k}", "Claim", claim_kind="mechanism")
        link(f"c{k}", "ABOUT", about), link(f"c{k}", "REPORTED_IN", f"s{k}")
    path = tmp_path / "several.json"
    path.write_text(json.dumps({"nodes": nodes, "links": links}))
    qs = {q["kind"]: q for q in made_questions(node, [path])[0]["qs"]}
    effect = qs["condition effects"]
    assert effect["question"] == ("How does electrode potential change the Faradaic efficiency in electrochemical "
                                  "CO2 reduction within each study, and do the studies agree on the trend?")
    assert effect["plan"]["steps"][0]["where"] == [{"prop": "name", "op": "in", "value": ["Electrochemical CO2 reduction", "CO2 reduction reaction (CO2RR)"]}]
    assert qs["roles and mechanism"]["names"] == ["Cu"]
    assert sorted(qs["comparison"]["names"][:2]) == ["Co", "Cu"]
    assert not any("No. 1" in q["question"] or "thanol oxidation" in q["question"] for q in qs.values())
    # "a potential catalyst" says nothing of an electrode potential, and "Carbon" holds no calcium
    for k in range(4):
        add(f"p{k}", "Claim", statement="Copper is a potential catalyst for this reaction.")
        link(f"p{k}", "ABOUT", "rx2"), link(f"p{k}", "REPORTED_IN", f"s{k}")
    add("carbon", "ChemicalSpecies", name="Carbon")
    link("cat-cu", "HAS_COMPONENT", "carbon")
    path.write_text(json.dumps({"nodes": nodes, "links": links}))
    again = made_questions(node, [path])[0]["qs"]
    assert not any("conclude about" in q["question"] or "Carbon" in q["question"] for q in again)
    # two components that catalysts hold together, under other names of the one: what adding it does, never one kind against the other
    add("cuo", "ChemicalSpecies", name="copper(II) oxide"), add("cat-both", "Catalyst", name="a mixed oxide " + "of cobalt and copper " * 4)
    link("cat-both", "HAS_COMPONENT", "cuo"), link("cat-both", "HAS_COMPONENT", "cobalt")
    links[:] = [e for e in links if e["target"] != "cat-cu"]
    for source, rx in (("s1", "rx1"), ("s2", "rx2"), ("s3", "rx2")):
        for _ in range(2):
            test_of(source, rx, "cat-both")
    path.write_text(json.dumps({"nodes": nodes, "links": links}))
    x = next(q for q in made_questions(node, [path])[0]["qs"] if q["kind"] == "comparison")
    assert x["question"] == ("How does adding copper(II) oxide to catalysts containing Co change their activity and selectivity for "
                             "electrochemical CO2 reduction within each study, and how much of it is best?")


def test_an_offered_question_takes_the_route_a_typed_one_takes():
    """A click on an offered question puts it in the box and submits the form: the same route as a typed question (the
    reader's model writes a plan, the plan runs, the model answers from the rows), with no answer of its own."""
    js = (REPO / "site/explorer.js").read_text(encoding="utf-8")
    assert "showRecords" not in js and "answerRows" not in js and "modelAnswers" not in js
    click = js[js.index("function showExamples()"):js.index("function exampleKeys(")]
    assert '$("search-input").value = qs[Number(b.dataset.i)].question;' in click and '$("search-form").requestSubmit();' in click
    submit = js[js.index('$("search-form").onsubmit = (e) => {'):js.index('$("labels-btn").onclick')]
    assert "made" not in submit and "examplesOf" not in submit       # nothing tells an offered question from a typed one
    assert ("if (G.entry.noDocument) search(q);\n  else if (ownKey && G.loaded) askOwnKey(q);\n"
            "  else if (SERVICE && token && !G.entry.windowed) ask(q); else search(q);") in submit
    assert "export function answerRows" not in (REPO / "site/questions.js").read_text(encoding="utf-8")


def bundle_zip(src, tmp_path, name, *extra, document=True):
    """A kg-bundle of a public graph (scale graph export --to kg-bundle), zipped with its folder at the top; with
    document=False, as an earlier export made it: no scale-catal document (scale/, bundle.json's scale_document), resealed."""
    import shutil
    from scale import kgbundle
    folder = tmp_path / name
    assert main(["graph", "export", str(src), "--to", "kg-bundle", "--public", "--bundle-id", name, "--out", str(folder),
                 "--created", "2026-12-01T00:00:00Z", *extra]) == 0
    if not document:
        shutil.rmtree(folder / "scale")
        m = json.loads((folder / "bundle.json").read_text(encoding="utf-8"))
        del m["scale_document"]
        (folder / "bundle.json").write_text(json.dumps(m, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        kgbundle.seal(folder)
    z = tmp_path / f"{name}.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as f:
        for p in sorted(folder.rglob("*")):
            if p.is_file():
                f.write(p, f"{name}/{p.relative_to(folder).as_posix()}")
    return z


def test_a_bundle_window_is_answered_over_the_document_it_ships(tmp_path):
    """A bundle too large to draw at once is drawn a window at a time from its own graph; the scale-catal document it
    ships (--with-document) is loaded into the page's SCALE worker a few MB at a time, never as one text, its sha256
    checked there, so the model path runs over the whole bundle (G.loaded on every window, its file the document's) and
    the made questions are verified on it. A bundle without its document is searched, and the card says why no model was
    asked and how to export it with its document; it gets no made questions."""
    js = (REPO / "site/explorer.js").read_text(encoding="utf-8")
    worker = (REPO / "site/worker.js").read_text(encoding="utf-8")
    assert "if (b.document) loadDocument(bundle);" in js
    assert 'await rpc({ op: "open", name: file });' in js and 'rpc({ op: "append", name: file, bytes })' in js
    assert 'await rpc({ op: "close", name: file, sha256: d.sha256 });' in js
    assert "Object.assign(G, { file: bd.loaded.file, loaded: true, closedLevels: bd.loaded.levels });" in js
    assert 'op === "append"' in worker and "def file_sha256(name):" in worker and "its sha256 differs" in worker
    assert "if (!g.loaded || g.entry.noDocument || madeQuestions.has(g.doc)) return;" in js
    assert "noDocument: true" in js and "--to kg-bundle --with-document" in js
    node = node_or_skip()
    graph = REPO / "graphs/methanol-synthesis-pre1966"
    with_doc = bundle_zip(graph, tmp_path, "methanol-doc", "--with-document")
    without = bundle_zip(ELECTRO, tmp_path, "co2rr", document=False)
    script = (f"import {{ readBundle, streamDocument }} from {json.dumps(BUNDLE_JS)};\n"
              f"import {{ makeQuestions }} from {json.dumps(QUESTIONS_JS)};\n"
              f"import {{ closedLevels }} from {json.dumps((REPO / 'site/egress.js').as_uri())};\n"
              "import { readFileSync, writeFileSync } from 'node:fs';\n"
              "const open = async (z, whole) => { const buf = readFileSync(z);\n"
              "  return readBundle({ name: 'b.zip', arrayBuffer: async () => buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.length) }, () => {}, { whole }); };\n"
              f"const b = await open({json.dumps(str(with_doc))}, 1000), w = b.view(null, 0, 3000);\n"
              "const pieces = [];\n"
              "const r = await streamDocument(b.document, async (bytes) => { pieces.push(bytes.length);\n"
              "  writeFileSync(" + json.dumps(str(tmp_path / "streamed.json")) + ", bytes, { flag: 'a' }); }, () => {}, 1 << 20);\n"
              "const tested = w.doc.nodes.find((n) => n.label === 'CatalyticTest');\n"
              f"const n = await open({json.dumps(str(without))}, 5);\n"
              "console.log(JSON.stringify({ document: { ...b.document, bytes: undefined }, pieces, nodes: r.nodes, links: r.links,\n"
              "  levels: closedLevels(r.access), window: w.doc.graph.window, qs: makeQuestions(w.doc),\n"
              "  cited: [tested.props.scale_id, b.bundleIdOf(tested.props.scale_id), tested.id],\n"
              "  without: n.document, withoutWindow: !!n.view }));")
    got = run_node(node, script)
    manifest = json.loads((tmp_path / "methanol-doc/bundle.json").read_text())["scale_document"]
    streamed = (tmp_path / "streamed.json").read_bytes()
    # the document, read from the zip a piece at a time (1 MB here), is the one bundle.json names, byte for byte
    assert got["document"]["name"] == "scale/graph.json" and got["document"]["sha256"] == manifest["sha256"]
    assert hashlib.sha256(streamed).hexdigest() == manifest["sha256"] and len(got["pieces"]) > 1
    assert max(got["pieces"]) <= (1 << 20) + (1 << 17)
    doc = json.loads(streamed)
    assert (got["nodes"], got["links"]) == (len(doc["nodes"]), len(doc["links"])) and got["levels"] == []
    # a window's record is found again from the id SCALE's answers cite (its scale_id)
    assert got["cited"][1] == got["cited"][2] and got["window"]["total"] > got["window"]["records"]
    # the questions made from a window are verified on the whole document, the file the model's plans run on
    assert offered(doc, got["qs"], run_plans(tmp_path / "streamed.json", got["qs"], tmp_path), "methanol window") == got["qs"]
    # a bundle without its document: drawn and searched, never answered (noDocument), and the card says how to export it
    assert got["without"] is None and got["withoutWindow"]


def test_a_document_scale_cannot_hold_in_the_page_is_said_so_and_never_claimed_answered():
    """A bundle's document is said to be answered over only once SCALE in the page has read it and run a first query on
    it (the worker's load: ScaleToolkit.prepare), never once its bytes are stored. One larger than the measured limit
    (DOCUMENT_MAX_BYTES, stated in docs/kg-bundle-format.md) is not loaded; one SCALE runs out of memory for, or cannot
    read, is dropped. Either way the status and any answer card say so in plain words and how to have its questions
    answered (SCALE on the reader's machine), no question is offered, and a runner that fails is no verdict on the made
    questions (verifyQuestions throws it on, never an empty list)."""
    js = (REPO / "site/explorer.js").read_text(encoding="utf-8")
    worker = (REPO / "site/worker.js").read_text(encoding="utf-8")
    load = js[js.index("async function loadDocument(bd) {"):js.index("function windowRows(e) {")]
    # the size decision comes first; the claim only after the worker's load returned no error
    assert load.index("if (!documentFits(d.size))") < load.index('rpc({ op: "open", name: file })')
    assert load.index('rpc({ op: "close"') < load.index('const held = await rpc({ op: "load", name: file });') \
        < load.index("if (held.error) return fail(") < load.index("bd.loaded = {") < load.index("answered over the whole bundle")
    assert js.count("answered over the whole bundle") == 1 and "notAnsweredHere(" in load
    assert "function localScale(_bd) { return local.base ? \"\" : LOCAL_OFFER; }" in js   # offers Local SCALE unless connected
    # a graph opened whole: stored, read and queried by SCALE, and only then loaded
    put = js[js.index('await rpc({ op: "put", name: G.file, text })'):]
    assert put.index('rpc({ op: "load", name: g.file })') < put.index("g.loaded = true;") < put.index("if (G !== g || g.failed) return;")
    # questions: none for a graph SCALE does not answer here; a failed runner says why instead of offering nothing silently
    assert "if (B.failed || B.entry.notAnswered || (B.entry.windowed && bundle?.failed)) return [];" in js
    # a bundle small enough to draw whole whose document is too large: drawn from its own graph, never read as one text
    opened = js[js.index("async function openGraphFile(f) {"):js.index("const DOWNLOAD_ICON")]
    assert opened.index("b.document && !documentFits(b.document.size)") < opened.index("readBundleDocument(f)")
    assert "noDocument: true, notAnswered }" in opened and "No model was asked. ${esc(G.entry.notAnswered)}" in js
    verify = js[js.index("async function verifyExamples(g) {"):js.index("function showExamples() {")]
    assert "} catch (err) {" in verify and "g.loaded = false;" in verify and "status(g.failed)" in verify
    assert ".catch((err) => { if (outOfMemory(err.message)) throw err; return { error: err.message }; })" in verify
    assert "No model was asked. ${esc(bundle.failed)}" in js and "answerOutOfMemory()" in js
    # the worker's load: the toolkit's prepare, the file dropped when SCALE cannot hold it
    assert 'op === "load"' in worker and "r = _kit.prepare(name)" in worker and '(Path("/work") / name).unlink()' in worker
    node = node_or_skip()
    script = (f"import {{ DOCUMENT_MAX_BYTES, documentFits, notAnsweredHere, outOfMemory }} from {json.dumps(BUNDLE_JS)};\n"
              f"import {{ verifyQuestions }} from {json.dumps(QUESTIONS_JS)};\n"
              "import { readFileSync } from 'node:fs';\n"
              f"const doc = JSON.parse(readFileSync({json.dumps(str(ELECTRO))}, 'utf8'));\n"
              "let thrown = null;\n"
              "try { await verifyQuestions(doc, async () => { throw new Error('PythonError: MemoryError'); }); } catch (e) { thrown = e.message; }\n"
              "const errors = await verifyQuestions(doc, async () => ({ error: 'a plan of the wrong shape' }));\n"
              "console.log(JSON.stringify({ max: DOCUMENT_MAX_BYTES,\n"
              "  fits: [documentFits(DOCUMENT_MAX_BYTES), documentFits(DOCUMENT_MAX_BYTES + 1), documentFits(NaN), documentFits(undefined), documentFits(1)],\n"
              "  large: notAnsweredHere({ size: 1433e6, reason: 'too_large' }), memory: notAnsweredHere({ size: 327e6, reason: 'memory' }),\n"
              "  other: notAnsweredHere({ reason: 'unreadable', error: 'not a scale-catal document' }),\n"
              "  graph: notAnsweredHere({ reason: 'memory', what: 'this graph' }), hooked: notAnsweredHere({ reason: 'memory' }, 'Or answer it with SCALE on this machine.'),\n"
              "  oom: ['Traceback ...\\nMemoryError\\n', 'numpy.core._exceptions._ArrayMemoryError: Unable to allocate 1.01 GiB',\n"
              "        'RangeError: Aborted(OOM)', 'a plan of the wrong shape', '', '{\"error\": \"x\", \"reason\": \"memory\"}'].map(outOfMemory),\n"
              "  thrown, errors: errors.length }));")
    got = run_node(node, script)
    assert got["fits"] == [True, False, False, False, True]
    assert got["large"].startswith(f"The bundle's document (1,433 MB) is larger than SCALE in a browser page answers over "
                                   f"({round(got['max'] / 1e6):,} MB, measured), so its questions are not answered here")
    assert got["memory"].startswith("SCALE in this page ran out of memory reading or querying the bundle's document (327 MB), "
                                    "so its questions are not answered here: the windows and the search read the bundle's own graph.")
    assert got["other"].startswith("SCALE could not read the bundle's document (not a scale-catal document), so its questions")
    for m in (got["large"], got["memory"], got["other"]):
        assert 'uvx scale-catal ask scale/graph.json "your question"' in m and "answered over the whole bundle" not in m
    assert 'uvx scale-catal ask graph.json "your question"' in got["graph"] and "windows" not in got["graph"]
    assert got["hooked"].endswith(" Or answer it with SCALE on this machine.")
    assert got["oom"] == [True, True, True, False, False, True]
    assert got["thrown"] == "PythonError: MemoryError" and got["errors"] == 0
    # the limit the page applies is the one the documentation states, measured
    doc = (REPO / "docs/kg-bundle-format.md").read_text(encoding="utf-8")
    assert f"**{round(got['max'] / 1e6):,} MB**" in doc


def test_the_package_is_the_wheels(built):
    out, res = built
    with zipfile.ZipFile(out / site.PACKAGE_ZIP) as z:
        names = set(z.namelist())
        # the code and schemas stay small; the releases it bundles grow with every release, so they are not counted
        code = sum(i.compress_size for i in z.infolist() if not i.filename.startswith("scale/_data/releases/"))
    assert {"scale/api.py", "scale/passages.py", "scale/_data/domain/graph/scale-catal.yaml",
            "scale/_data/core/graph/kernel.yaml", "scale/_data/skills/query-graph/SKILL.md"} <= names
    # what a wheel leaves out (layout.BUNDLE_IGNORE), and no curated graph (the page reads graphs/ as data instead)
    assert not any(n.startswith(("scale/_data/examples/", "scale/_data/graphs/")) or n.split("/")[-1].startswith("test_") or n.endswith(".pyc")
                   for n in names)
    assert code < 5_000_000 and res["package_bytes"] > code


def test_the_package_runs_without_a_checkout(built, tmp_path):
    """Unpacked anywhere, it reads its schema from scale/_data and answers a plan, as the page does in Pyodide."""
    out, _ = built
    with zipfile.ZipFile(out / site.PACKAGE_ZIP) as z:
        z.extractall(tmp_path / "lib")
    work = tmp_path / "work"
    work.mkdir()
    graph = (out / "data/graphs/methanol-synthesis-pre1966.json").read_text()
    (work / "g.json").write_text(graph)
    sources = sum(n["label"] == "Source" for n in json.loads(graph)["nodes"])
    code = ("import json; from scale.api import ScaleToolkit; from scale import layout; "
            "k = ScaleToolkit(workspace='work'); "
            "r = k.call('query', {'path': 'g.json', 'plan': {'match': {'label': 'Source', 'as': 's'}, 'return': ['s.title']}}); "
            "print(json.dumps([r['status'], r['row_count'], str(layout.__file__)]))")
    proc = subprocess.run([sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, 'lib'); {code}"],
                          cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr
    status, rows, where = json.loads(proc.stdout)
    assert (status, rows) == ("answered", sources) and where.startswith(str(tmp_path / "lib"))


def test_the_cli_builds_the_site(tmp_path, capsys):
    assert main(["--repo", str(REPO), "site", "build", "--out", str(tmp_path / "s")]) == 0
    assert json.loads(capsys.readouterr().out)["graphs"]
    assert (tmp_path / "s/index.html").is_file() and (tmp_path / "s/.nojekyll").is_file()
    assert (tmp_path / "s/bundle.js").is_file()


# A small knowledge-graph bundle, as `scale graph export --to kg-bundle` writes one (docs/kg-bundle-format.md).
BUNDLE_GRAPH = {
    "directed": True, "multigraph": True, "graph": {"bundle_id": "tiny", "topic": "Tiny bundle", "version": "1.0.0"},
    "nodes": [
        {"id": "Publication:10.1/x", "label": "Publication", "props": {"title": "A paper", "year": 1930}},
        {"id": "CatalyticTest:t-1", "label": "CatalyticTest", "props": {
            "name": "test 1", "temperature": {"value": 573.15, "unit": "K", "as_reported": "300 °C"},
            "conditions": json.dumps({"operation": {"status": "present", "text_value": "closed circuit"}}),
            "_value_status": {"pressure": {"status": "not_reported", "missing_reason": "not_stated_in_source"}},
            "_evidence": [{"quote": "at 300 °C", "locator": {"page": 3, "section": "Figure 3", "figure": "Figure 3"},
                           "source_id": "10.1/x"}]}},
    ],
    "links": [{"id": "e:1", "source": "CatalyticTest:t-1", "target": "Publication:10.1/x", "type": "REPORTED_IN", "props": {}}],
}


def test_the_explorer_opens_a_knowledge_graph_bundle_zip(tmp_path):
    page = (REPO / "site/index.html").read_text()
    js = (REPO / "site/explorer.js").read_text()
    # the file button takes a bundle's zip as well as a graph file, and reads it with the page's bundle reader
    assert 'accept=".json,application/json,.zip,application/zip"' in page and "Open a graph or bundle" in page
    assert 'import { readBundle, readBundleDocument, streamDocument, documentFits, notAnsweredHere, outOfMemory } from "./bundle.js";' in js \
        and "bundle.js" in site.PAGES
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    z = tmp_path / "tiny_v1.0.0.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as f:      # the folder at the top, as the format ships it
        f.writestr("tiny_v1.0.0/bundle.json", json.dumps({"bundle_id": "tiny", "version": "1.0.0", "topic": "Tiny bundle",
                                                          "graph_file": "kg/graph.json"}))
        f.writestr("tiny_v1.0.0/kg/graph.json", json.dumps(BUNDLE_GRAPH))
        f.writestr("__MACOSX/tiny_v1.0.0/._bundle.json", "")
    script = (f"import {{ readBundle }} from {json.dumps((REPO / 'site/bundle.js').as_uri())};\n"
              f"import {{ readFileSync }} from 'node:fs';\n"
              f"const buf = readFileSync({json.dumps(str(z))});\n"
              "const file = { name: 'tiny_v1.0.0.zip', arrayBuffer: async () => buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.length) };\n"
              "console.log(JSON.stringify(await readBundle(file)));")
    run = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    b = json.loads(run.stdout)
    assert (b["title"], b["version"]) == ("Tiny bundle", "1.0.0")
    src, test = b["doc"]["nodes"]
    # a Publication is a source, hidden until asked for like any graph's sources; a value reads as reported
    assert src["label"] == "Source" and test["label"] == "CatalyticTest"
    p = test["props"]
    assert p["temperature"] == {"status": "present", "value": 573.15, "unit": "K", "as_reported": "300 °C"}
    assert p["conditions"] == {"operation": {"status": "present", "text_value": "closed circuit"}}
    assert p["pressure"] == {"status": "not_reported", "missing_reason": "not_stated_in_source"}
    assert p["evidence"] == [{"quote": "at 300 °C", "locator": "p. 3, section Figure 3", "source": "Publication:10.1/x"}]
    assert b["doc"]["links"][0]["type"] == "REPORTED_IN"
    # a zip that holds no bundle is refused, saying why
    with zipfile.ZipFile(tmp_path / "other.zip", "w") as f:
        f.writestr("notes.txt", "hello")
    run = subprocess.run([node, "--input-type=module", "-e", script.replace(str(z), str(tmp_path / "other.zip"))],
                         capture_output=True, text=True, timeout=60)
    assert run.returncode != 0 and "no bundle.json" in run.stderr
    # Open a graph or bundle reads the scale-catal document a bundle ships (--with-document), its digest checked; a
    # bundle with none has only its display graph
    doc_script = script.replace("readBundle }", "readBundleDocument }").replace("await readBundle(file)", "await readBundleDocument(file)")
    run = subprocess.run([node, "--input-type=module", "-e", doc_script], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0 and run.stdout.strip() == "null", run.stderr
    text = json.dumps({"graph": {"schema": "scale-catal"}, "nodes": [], "links": []})
    for digest, ok in ((hashlib.sha256(text.encode()).hexdigest(), True), ("0" * 64, False)):
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("tiny_v1.0.0/bundle.json", json.dumps({"bundle_id": "tiny", "scale_document": {
                "file": "scale/graph.json", "rights_file": "scale/rights.yaml", "sha256": digest}}))
            f.writestr("tiny_v1.0.0/scale/graph.json", text)
            f.writestr("tiny_v1.0.0/scale/rights.yaml", "sources: {}\n")
        run = subprocess.run([node, "--input-type=module", "-e", doc_script], capture_output=True, text=True, timeout=60)
        assert (run.returncode == 0) == ok, run.stderr
        if ok:
            got = json.loads(run.stdout)
            assert got["text"] == text and got["rights"] == "sources: {}\n" and got["name"] == "scale/graph.json"
        else:
            assert "sha256 differs" in run.stderr
    assert "(await readBundleDocument(f)).text" in (REPO / "site/explorer.js").read_text()
    assert '"bundle"' in (REPO / "site/worker.js").read_text()


def parts_bundle(path):
    """Six sources of two samples each, every sample made from the one species they all report; links before nodes,
    and a quote with braces and quotes in it, as the reader must take them."""
    nodes, links = [{"id": "ChemicalSpecies:water", "label": "ChemicalSpecies", "props": {"name": "water"}}], []
    for s in range(6):
        pub = f"Publication:10.1/s{s}"
        nodes.append({"id": pub, "label": "Publication", "props": {"title": f'Paper {s}: "{{a}} [b]"', "year": str(2000 + s)}})
        links.append({"id": f"w:{s}", "source": "ChemicalSpecies:water", "target": pub, "type": "REPORTED_IN", "props": {}})
        for r in range(2):
            rid = f"Sample:s{s}-{r}"
            nodes.append({"id": rid, "label": "Sample", "props": {"name": f"sample {s}.{r}"}})
            links += [{"id": f"r:{rid}", "source": rid, "target": pub, "type": "REPORTED_IN", "props": {}},
                      {"id": f"u:{rid}", "source": rid, "target": "ChemicalSpecies:water", "type": "HAS_INPUT", "props": {}}]
    graph = {"directed": True, "multigraph": True, "graph": {"topic": "Tiny bundle"}, "links": links, "nodes": nodes}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as f:
        f.writestr("tiny_v1.0.0/bundle.json", json.dumps({"bundle_id": "tiny", "version": "1.0.0", "topic": "Tiny bundle"}))
        f.writestr("tiny_v1.0.0/kg/graph.json", json.dumps(graph, indent=1))


def test_a_bundle_too_large_to_draw_at_once_is_drawn_a_window_at_a_time_and_searched_whole(tmp_path):
    js, page = (REPO / "site/explorer.js").read_text(), (REPO / "site/index.html").read_text()
    # the explorer draws a large bundle a window at a time (the arrows step through the whole graph, the width is the
    # reader's) and searches it whole; a large graph is drawn on a canvas and laid out off the page's thread
    assert "drawWindow" in js and 'id="window-next"' in js and 'id="window-width"' in js and "searchBundle" in js
    assert 'id="gx-canvas"' in page
    assert 'new Worker("layout.js")' in js and "layout.js" in site.PAGES
    assert "d3/7.9.0/" in (REPO / "site/layout.js").read_text()
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    parts_bundle(tmp_path / "tiny.zip")
    script = (f"import {{ readBundle }} from {json.dumps((REPO / 'site/bundle.js').as_uri())};\n"
              f"import {{ readFileSync }} from 'node:fs';\n"
              f"const buf = readFileSync({json.dumps(str(tmp_path / 'tiny.zip'))});\n"
              "const file = { name: 'tiny.zip', arrayBuffer: async () => buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.length) };\n"
              "const b = await readBundle(file, () => {}, { whole: 10 });\n"
              "console.log(JSON.stringify({ records: b.records, sources: b.sources, years: b.years, start: b.start,\n"
              "  near: b.around(b.start, 7), all: b.around(b.start, 100).records, hits: b.search('sample 3.1', 5),\n"
              "  windows: [0, 7, 13, 999].map((f) => { const w = b.view(null, f, 7); return [w.from, w.to, w.total, w.records, w.years]; }),\n"
              "  y2004: b.startOf(2004),\n"
              "  of: b.sourceOf('Sample:s3-1'), main: b.mainOf(2004) }));")
    run = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    b = json.loads(run.stdout)
    # 19 records, more than the 10 drawn at once: kept whole, each source with its records and year
    assert b["records"] == 19 and [s["year"] for s in b["sources"]] == list(range(2000, 2006)) and b["years"] == list(range(2000, 2006))
    assert b["sources"][0] == {"title": 'Paper 0: "{a} [b]"', "year": 2000, "records": 3}
    # around a source, up to 7 records: it and the source most like it (the same species, the nearest year); the
    # species every source reports brings in no sample of another source
    near = b["near"]
    assert (near["records"], near["sources"]) == (7, 2)
    assert sorted(n["id"] for n in near["doc"]["nodes"]) == ["ChemicalSpecies:water", "Publication:10.1/s0", "Publication:10.1/s1",
                                                             "Sample:s0-0", "Sample:s0-1", "Sample:s1-0", "Sample:s1-1"]
    assert len(near["doc"]["links"]) == 10              # four REPORTED_IN, four HAS_INPUT, the species in its two sources
    assert near["doc"]["graph"]["window"] == {"order": "around", "from": 0, "to": 7, "total": 19, "sources": 2, "records": 7,
                                              "years": [2000, 2001], "source": "Publication:10.1/s0",
                                              "title": 'Paper 0: "{a} [b]"', "year": 2000}
    assert {n["label"] for n in near["doc"]["nodes"] if n["id"].startswith("Publication:")} == {"Source"}
    assert b["all"] == 19                                # far enough, the whole graph
    # by year, windows of 7 records one after the other cover the whole graph; the species comes with each, as its
    # sources' samples use it; past the end, the last window
    assert b["windows"] == [[0, 7, 19, 7, [2000, 2001]], [7, 13, 19, 7, [2002, 2003]], [13, 19, 19, 7, [2004, 2005]],
                            [16, 19, 19, 4, [2005, 2005]]]
    assert b["y2004"] == 13
    # the search reads every record, drawn or not, and names each match's source
    assert b["hits"] == [{"record": "Sample:s3-1", "label": "Sample", "name": "sample 3.1", "text": "sample 3.1",
                          "source": 3, "sourceTitle": 'Paper 3: "{a} [b]"', "year": 2003}]
    assert (b["of"], b["main"]) == (3, 4)
    # read whole, the same bundle is one graph
    whole = subprocess.run([node, "--input-type=module", "-e", script.replace("{ whole: 10 }", "{}").replace(
        script[script.index("console.log"):], "console.log(JSON.stringify(b.doc.nodes.length));")], capture_output=True, text=True, timeout=60)
    assert whole.returncode == 0, whole.stderr
    assert json.loads(whole.stdout) == 19


def test_the_explorer_runs_scales_own_tools_and_sends_a_readers_key_only_to_their_provider():
    page = (REPO / "site/index.html").read_text()
    js = (REPO / "site/explorer.js").read_text()
    worker = (REPO / "site/worker.js").read_text()
    assert 'src="explorer.js"' in page and 'src="config.js"' in page
    assert "py/scale-py.zip" in worker and "ScaleToolkit" in worker
    # every script comes from a pinned version, and every script from a CDN is checked against its digest
    assert "pyodide/v0.26.4/" in worker and "d3/7.9.0/" in page
    cdn = re.findall(r'<script src="https://cdnjs[^>]*>', page)
    assert cdn and all('integrity="sha384-' in s and 'crossorigin="anonymous"' in s for s in cdn)
    # a signed-in reader's question goes to the service, which holds its own key; the service is never sent a reader's
    assert '"/ask"' in js and "@anthropic-ai/sdk" not in js
    service_call = js[js.index("async function call("):js.index("\n}\n", js.index("async function call("))]
    assert "ownKey" not in service_call and "worker.postMessage({ id, ...msg })" in js
    # a reader's own key is sent once, in the one request to Anthropic's API, by the query-graph skill the site carries
    assert js.count('"x-api-key"') == 1 and 'const ANTHROPIC = "https://api.anthropic.com/v1/messages"' in js
    # or, for any other provider, once as a bearer token to the chosen provider's chat completions endpoint, and never
    # carried over to another provider
    assert js.count("Bearer ${ownKey}") == 1 and js.count("fetch(p.url") == 1
    assert 'url: "https://api.openai.com/v1/chat/completions"' in js and 'url: "https://openrouter.ai/api/v1/chat/completions"' in js
    assert "(sameKey ? editing.key : \"\")" in js
    assert '"anthropic-dangerous-direct-browser-access": "true"' in js and 'fetch("data/query-graph.md")' in js
    # the reader's keys, a list with one in use, are kept in the tab unless the reader asks for this device, and
    # forgotten on request; a key saved before the list is moved into it and its old entries cleared
    assert 'store.set("scale-own-keys", ownKeys.length ? JSON.stringify(ownKeys) : "", ownKeep)' in js
    assert 'ownKeys = []; ownActive = ""' in js and 'store.set(k, "", false)' in js
    # a key not scoped to a workspace is sent with the workspace the reader gives
    assert '"anthropic-workspace-id": ownWorkspace' in js
    # the graph's type in its card is a link back to the graph on the canvas, as its schema is a link to the schema
    # "Curate a source" (one dialog for any source, which hands a publication to Curate) is a toolbar button like the
    # account's; the Visualization is gone
    assert 'id="add-open"' in page and ">Curate a source<" in page and "Add a source" not in page and 'id="curate-open"' not in page
    assert "viz-btn" not in page and "plotly" not in page.lower() and "Plotly" not in js
    # the Curate dialog is about a source (a paper, patent or report) and says what happens in four short points
    assert "<h2>Curate a source</h2>" in page and "Curate a publication" not in page and "<summary>More details</summary>" in page
    # the one-source page says "source" too
    one = (REPO / "site/publication.html").read_text()
    assert "<title>SCALE One Source</title>" in one and "publication" not in one.replace("publication.html", "").lower()
    # GitHub sign-in sits in the toolbar for every reader; viewing never needs it
    assert 'id="account-btn"' in page and "function renderAccount()" in js and "/auth/login?return=" in js
    assert "need no account" in js
    # a sign-in is one transaction of the tab that starts it: one place builds the sign-in address, carrying the page's
    # own address (its open graph, #g=…, included) and a nonce; a token is taken only with that tab's nonce
    for page_js in (js, (REPO / "site/app.js").read_text()):
        assert page_js.count("/auth/login?return=") == 1 and "&nonce=${n}" in page_js and "crypto.getRandomValues" in page_js
        # the reader's own graph and a job under way are kept in the tab, so a sign-in or a reload loses neither; the
        # service forgets a job's result only when the page says it has it
        assert '"scale-own"' in page_js and '"scale-job"' in page_js and "/done`" in page_js
        assert "tx.n !==" in page_js and "scale-signin-hash" not in page_js and "scale-signin-from" not in page_js
    assert "location.search + location.hash" in js and all(f'data-signin="{w}"' in js for w in ("toolbar", "curate", "search"))
    assert 'id="graph-show"' in js and "function showGraph()" in js and 'id="schema-toggle"' in js
    # the open graph's caret folds and unfolds its facts; the caret turns with the row's aria-expanded
    css = (REPO / "site/explorer.css").read_text()
    assert "folded = !folded" in js and 'aria-expanded="${open}"' in js and '[aria-expanded="true"] .gx-graph-caret' in css


def test_the_explorer_hides_whose_graph_it_is_until_asked_and_never_an_institution_a_source_names():
    """A graph's stewardship names a project and institutions (my-project and my-lab in a local graph), which say nothing
    of the science: the canvas leaves them out until their label or link type is picked. An institution anything else
    links to, or that the stewardship does not name, is drawn."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    js = (REPO / "site/explorer.js").read_text(encoding="utf-8")
    fn = js[js.index("function stewardRecords("):js.index("let G = null;")]
    ids = ["l:project/my-project", "l:org/my-lab", "l:org/partner", "l:org/maker", "l:c"]
    link = [("PARTICIPATES_IN", ids[1], ids[0]), ("PARTICIPATES_IN", ids[2], ids[0]), ("SUPPLIED_BY", ids[4], ids[3])]
    doc = {"graph": {"stewardship": {"project": ids[0], "contributed_by": [ids[1]]}},
           "nodes": [{"id": i} for i in ids[:4]] + [{"id": ids[4], "props": {"stewardship": {"contributed_by": [ids[2], ids[3]]}}}],
           "links": [{"type": t, "source": s, "target": o} for t, s, o in link]}
    graphs = [doc, {"nodes": [{"id": "a"}], "links": []}]
    for name in ("catal-commons", "methanol-synthesis-pre1966"):
        head, shared = (json.loads((REPO / "graphs" / name / f"{f}.json").read_text()) for f in ("header", "shared"))
        graphs.append({"graph": head["graph"], "nodes": shared["nodes"], "links": shared["links"]})
    run = subprocess.run([node, "-e", fn + "let t = ''; process.stdin.on('data', (d) => (t += d)).on('end', () => "
                          "console.log(JSON.stringify(JSON.parse(t).map((d) => [...stewardRecords(d)].sort()))));"],
                         input=json.dumps(graphs), capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout) == [sorted(ids[:3]), [], ["scale:org/scale-researchers", "scale:project/catal-commons"],
                                      ["scale:org/scale-researchers", "scale:project/methanol-synthesis-pre1966"]]
    drawn = js[js.index("function visible() {"):js.index("// A node's radius depends")]
    assert "S.kind !== n.label && S.rel !== STEWARD_EDGE" in drawn and "!steward(n)" in drawn


def test_the_site_publishes_the_leaderboard_with_how_it_scores(built):
    out, res = built
    board = json.loads((out / "data/leaderboard.json").read_text())
    assert board["commons"] == "graphs/catal-commons" and "√facts / 10" in board["formula"]
    assert all(r["score"] == round(sum(c["score"] for c in r["contributions"]), 4) for r in board["contributors"])
    assert set(board) == {"commons", "contributors", "recent", "scoring", "formula"} and res["contributors"] == len(board["contributors"])
    assert all(set(r) == {"rank", "github", "score", "nodes", "rels", "props", "first", "last", "contributions"}
               for r in board["contributors"])                   # no level, no count of sources
    # each contribution is named by its paper's title, with its DOI (or patent) as a link, never by its file's slug
    rows = [c for r in board["contributors"] for c in r["contributions"]]
    from scale import commons, rights
    folder = REPO / "graphs/catal-commons"
    pillai = commons._names(folder, "pillai-et-al-2023-interpretable-design-of-ir-free-trimetalli")
    held = {s.rsplit("/", 1)[-1]: e for s, e in rights.load_rights(folder / "rights.yaml").items()}
    assert rows and not any(rights.openly_available(held[c["source"]]) for c in rows)   # open access is not counted
    assert pillai["title"].startswith("Interpretable design of Ir-free trimetallic") and pillai["url"] == "https://doi.org/10.1038/s41467-023-36322-5"
    assert all(c["title"] != c["source"] and "&hellip;" not in c["title"] for c in rows)
    assert all(c["url"].startswith("https://") and c["ref"] for c in rows if "url" in c)
    # the card shows each contributor's nodes, rels and props and how the score is made, and no level
    js, css = (REPO / "site/explorer.js").read_text(), (REPO / "site/explorer.css").read_text()
    card = js[js.index("let boardData = null"):js.index("$(\"board-curate\").onclick")]
    # one table: rank, user, nodes, rels and props in columns of their own, and the score last
    assert "<th>Nodes</th><th>Rels</th><th>Props</th><th>Score</th></tr></thead>" in card and "boardData.formula" in card
    order = json.loads(re.search(r"const HOW = (\[.*?\]);", card).group(1))       # every rule has its place, the score first
    assert order[0] == "score" and sorted(order) == sorted(board["scoring"])
    assert 'id="board-curate">Curate a source</button>' in (REPO / "site/index.html").read_text()
    assert "level" not in card and "sources.length" not in card and ".gx-level" not in css


def test_a_readers_own_key_runs_unlimited_reads_the_conversation_from_the_cache_and_may_be_asked_to_answer_now():
    js = (REPO / "site" / "explorer.js").read_text(encoding="utf-8")
    loop = js[js.index("async function modelLoop("):js.index("const OWN_OUTPUT")]
    ask = js[js.index("async function askDeep("):js.index("const ANSWERED_EARLY")]
    # one loop for every provider and task; each turn moves the cache breakpoints to the newest results
    assert "markCache(messages);\n      const r = await claude(" in loop and "cache_control: { type: \"ephemeral\" }" in loop
    assert ".slice(-2)" in js[js.index("function markCache("):js.index("function markCache(") + 400]
    assert "read from the cache" in js and "prompt_tokens_details?.cached_tokens" in loop
    # no token budget, no turn limit and no tool result cut short: the model sees every row it asked for
    assert not re.search(r"OWN_TOKENS|OWN_TURNS|RESULT_CHARS|clip\(", js)
    assert "content = whole(await run(c.name, c.input));" in loop
    # the reader may ask to finish; the model is told so beside the last results, in both formats
    assert loop.count("if (out.stopped) results.push({ type: \"text\", text: wrapUp });") == 1
    assert "messages.push({ role: \"user\", content: wrapUp })" in loop and loop.count("!calls.length || last") == 1
    assert 'id="answer-now"' in ask and "stopNow: () => answerNow" in ask and "await modelLoop(" in ask


def test_a_readers_own_key_asks_in_the_fixed_loop_at_the_depth_the_slider_sets():
    js = (REPO / "site" / "explorer.js").read_text(encoding="utf-8")
    html = (REPO / "site" / "index.html").read_text(encoding="utf-8")
    fast = js[js.index("async function askOwnKey("):js.index("// Deep's tools:")]
    plain = js[js.index("async function plainReply("):js.index("async function askOwnKey(")]
    deep = js[js.index("async function askDeep("):js.index("const ANSWERED_EARLY")]
    # the slider beside the question box: three stops, Fast by default, keyboard reachable (a native range input)
    box = html[html.index('id="search-form"'):html.index('id="ownkey"')]
    assert '<input type="range" class="gx-depth-input" id="depth-input" min="0" max="2" step="1" value="0"' in box
    assert [m for m in re.findall(r'data-stop="(\d)" tabindex="-1">(\w+)<', box)] == [("0", "Fast"), ("1", "Thorough"), ("2", "Deep")]
    stops = js[js.index("const DEPTH_STOPS"):js.index("const DEPTH_KEY")]
    assert re.findall(r'id: "(\w+)", name: "(\w+)"', stops) == [("fast", "Fast"), ("thorough", "Thorough"), ("deep", "Deep")]
    assert "at most 5" in stops and "at most 7" in stops and "Slower" in stops and "model calls" in stops
    # each stop's tooltip, and the choice kept per reader on this device, every storage access in a try
    dial = js[js.index("const DEPTH_KEY"):js.index("function nextDepth(")]
    assert "input.title = " in dial and "aria-valuetext" in dial and "b.title = s.tip" in dial
    assert "try { localStorage.setItem(DEPTH_KEY, stop.id); } catch" in dial
    assert "try { saved = localStorage.getItem(DEPTH_KEY) || \"fast\"; } catch" in dial
    assert dial.count("localStorage") == 2
    # Fast and Thorough: the steps of scale ask in the worker (the toolkit's ask_step) at that depth; the provider gets
    # plain requests, no tools
    assert "async function askOwnKey(question, depth = depthAt().id)" in fast
    assert 'scale("ask_step", { question, depth })' in fast and 'scale("ask_step", { state: st, reply })' in fast
    assert "plainReply(provider, model, r.messages, use)" in fast
    assert not re.search(r"skillText|OWN_TOOLS|WORKING_HERE|modelLoop", fast) and "tools" not in plain
    assert "await claude(" in plain and "await chat(provider" in plain
    # the egress gate runs before the first step and again before every request to the provider
    assert fast.index("try { check(); } catch (err) { return egressCard(") < fast.index('scale("ask_step"')
    assert fast.index("check();                                            // egress") < fast.index("await plainReply(")
    # a graph made in this browser is never asked about with the reader's own key; a file's levels, and any question to
    # the service, still are
    assert "levels = ownKeyLevels()" in fast and "levels = ownKeyLevels()" in deep
    assert "levels = graphLevels()" in js[js.index("async function ask(question)"):js.index("function answerCard(")]
    node = shutil.which("node")
    if node:
        rule = js[js.index("const madeHere = "):js.index("function egressCard(")]
        script = ("let G; const labOf = (e) => (e && e.from === 'lab' ? {} : null), graphLevels = () => ['institution'];\n" + rule
                  + "console.log(JSON.stringify(['lab', 'own-key', '', 'service', 'graphs/x'].map((from) => {"
                  " G = { entry: { id: 'g', from } }; return ownKeyLevels(); })));")
        run = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
        assert run.returncode == 0, run.stderr
        assert json.loads(run.stdout) == [[], [], ["institution"], ["institution"], ["institution"]]
    # the card names the depth and the calls, and an absence or a failed check offers the next depth in one click
    assert "seen: new Set(out.records || [])" in fast and "out.attempts.map(" in fast
    assert "`${stop.name} · ${use.calls} model call" in fast and "(at most ${out.max_model_calls})" in fast
    assert 'out.answer_kind !== "answered" || !(out.check && out.check.passes)' in fast and "nextDepth(depth, question)" in fast
    nxt = js[js.index("function nextDepth("):js.index("async function plainReply(")]
    assert "setDepth(i + 1); askOwnKey(question);" in nxt
    card = js[js.index("function answerCard("):js.index("// ---", js.index("function answerCard("))]
    assert 'id="answer-next"' in card and "Try ${esc(r.next.name)}" in card and "answer-deep" not in js
    # Deep: the skill's tool loop, gated before every request, its tools the page's own and the toolkit's graph
    # computation once the worker's toolkit holds it
    assert 'if (depth === "deep") return askDeep(question);' in fast and "askOwnKey(q);" in js
    assert "await modelLoop(" in deep and "tools: await deepTools()" in deep and "skillText + WORKING_HERE" in deep
    assert "gate: check" in deep and "`Deep · ${r.calls} model call" in deep
    tools = js[js.index("async function deepTools("):js.index("async function askDeep(")]
    assert 'rpc({ op: "tools" })' in tools and '"scale_graph_compute"' in tools and "[...OWN_TOOLS, ...extra]" in tools
    assert 'if (name === "graph_compute") return scale("graph_compute", a);' in js
    worker = (REPO / "site" / "worker.js").read_text(encoding="utf-8")
    assert 'op === "tools"' in worker and "ScaleToolkit.schemas()" in worker
    loop = js[js.index("async function modelLoop("):js.index("const OWN_OUTPUT")]
    assert loop.count("out.calls += 1;") == 2


def test_a_readers_own_key_curates_a_pdf_in_the_browser_with_the_services_tools():
    js = (REPO / "site" / "explorer.js").read_text(encoding="utf-8")
    worker = (REPO / "site" / "worker.js").read_text(encoding="utf-8")
    page = (REPO / "site" / "index.html").read_text(encoding="utf-8")
    own = js[js.index("async function curateCore("):js.index("// The commons holds the source already")]
    # with a key set, Curate runs here; the service is used only without one
    assert 'if (curateMode() === "own") return curateOwnKey();' in js and 'ownKey ? "own" : SERVICE ? "service" : ""' in js
    # the PDF is read here by pdf.js, loaded only when needed and checked against its digests
    assert 'pdf.js/3.11.174/' in js and js.count("sha384-") >= 2 and "integrity: PDFJS_SRI[" in js
    # the model fills the graph with scale.curation_tools in Pyodide, by the same loop as questions, until done
    assert 'stop: "done"' in own and 'rpc({ op: "curate_call", tool, args })' in own and "await modelLoop(" in own
    assert "from scale.curation_tools import CurationTools, as_json" in worker and "curate.start(" in worker
    # the dialog names no single provider or model
    assert "Read by Claude" not in page and 'id="curate-terms"' in page
    # a PDF only; the statement of access is about sharing the knowledge derived from it; with a key the dialog
    # names no model or provider and says only what stays private
    assert 'id="curate-doi"' not in page and "text mining" not in page and "share the knowledge it reports" in page
    terms = js[js.index("function curateTerms("):js.index("async function curateAccount(")]
    # a curation says where it is (four stages, a bar) and about how long it has left
    prog = js[js.index("function curateProgress("):js.index("async function curateCore(")]
    assert "min left" in prog and "elapsed" in prog and 'id="cj-bar"' in prog and "st.tool = (tool, args, result)" in prog
    # Curate is grey until a PDF is given and the statement ticked
    sync = js[js.index("function syncCurate("):js.index("const pdfName")]
    assert '!$("curate-pdf").files[0]' in sync and '!$("curate-attest").checked' in sync
    # a graph curated here is contributed through the service, signed in with GitHub for the credit, in one click: a
    # reader signed out is signed in and the contribution goes on by itself when they come back; the pull request opens
    # with no second click
    contrib = js[js.index("async function contribute("):js.index("async function start(")]
    assert "curated_in_browser: true" in js and 'e.from === "own-key"' in js
    assert 'store.set(CONTRIB_PENDING, B.entry.id); signIn("contribute")' in contrib and 'call("POST", "/contribute", contribBody(B))' in contrib
    assert "store.take(CONTRIB_PENDING) === own.entry.id) contribute()" in js
    # a personal graph's card has the rows every graph's has; its Contribute button is a line of its own under them,
    # so that the title keeps its room
    rows = js[js.index("function renderGraphs("):js.index("function details(")]
    assert 'class="gx-graph-actions"' in rows
    assert 'sent ? "" : contribButton(false, canContribute(e));' in rows and '<div class="gx-graph-offer">${offer}</div>' in rows
    # without the service, Contribute downloads the graph with every quote withheld and opens GitHub's upload page for
    # catal-commons/incoming/, where the reader proposes it under their own login; the repository's intake folds it in
    gh = js[js.index("async function contributeOnGitHub("):js.index("async function contribute(")]
    assert "/upload/main/graphs/catal-commons/incoming" in gh and 'op: "contribution"' in gh and "download(file" in gh
    assert "commons.contribution(" in worker and commons.BROWSER_RIGHTS["quote_chars"] == 0
    # before it does, the page asks Crossref for each source's DOI (only the DOI is sent) and hands the answers to the
    # worker, which has no network: a source Crossref records under CC BY or in the public domain keeps its quotes
    assert "registry: await licenceRecords(B.doc)" in gh and "e.data.registry" in worker
    assert "commons.contribution(json.loads(text), json.loads(registry_json))" in worker
    # a source is curated under the schema catal-commons pins, written by the build, so that it folds in after a bump
    assert "version: commonsVersion" in js and 'version=a.get("version") or None' in worker
    # with the GitHub sign-in (service/github-login), one click: a sign-in window, then the page opens the pull request
    # itself, the graph attached (fork, branch, the file under incoming/, the pull request), and that window shows it;
    # the token lives in memory for that one contribution, never in the browser's storage; without the sign-in, the
    # graph downloads and GitHub's upload page opens
    tok = js[js.index("async function contributeWithToken("):js.index("async function contribute(")]
    assert all(x in tok for x in ("/forks", "/merge-upstream", "/git/trees", "/git/commits", "/git/refs",
                                  "graphs/catal-commons/incoming/", "/pulls"))
    assert 'const GH_API = "https://api.github.com"' in js and js.count("fetch(GH_API") == 1
    assert "if (!SERVICE || !madeHere(B.entry) && !B.receipt) return GH_LOGIN ? contributeAsking(B) : contributeOnGitHub();" in js
    assert "scale-github-token" not in js and 'id="gh-dialog"' not in page
    # the reader reviews the pull request on GitHub's page, the graph attached, and creates it; the page then marks it
    assert "/compare/main...${encodeURIComponent(me.login)}:${encodeURIComponent(branch)}?expand=1" in tok
    assert "win.location = compare" in tok and 'gh("POST", `/repos/${REPO}/pulls`' not in tok and "watchForPullRequest(" in tok
    assert "e.origin !== from" in js and "e.data.nonce !== nonce" in js
    assert "curated-download" not in js and "contrib-box" not in js and '["Visibility", visibilityText(e)' in js
    # every graph's card has the same lines: no Saved row, no contribution link on the Visibility line (the row's
    # Catal-Commons link shows the pull request, no mark whether it is downloaded)
    assert '["Saved",' not in js and '>contributed</a>' not in js
    # Visibility says who may read the graph (Public, Consortium, Team, Private), never the level's badge again
    assert "· access ${" not in js and '["Origin"' not in js
    # once a pull request to catal-commons exists, the label reads catal-commons and links it; the by-hand route
    # changes nothing, since only GitHub knows whether the file was uploaded
    assert ">Catal-Commons</a>" in rows and "sentToCommons()" in rows
    gh = js[js.index("async function contributeOnGitHub("):js.index("// With a GitHub sign-in")]
    assert "contributed(" not in gh and "download(file" in gh
    # a curated graph gets a concise title: the model's (done's title), else its source's, else the PDF's name
    assert "graphTitle(r.stopInput?.title, doc, f.name)" in js
    # when it is done, the dialog shows what was curated in a few numbers and what to do next
    done = js[js.index("function curateDone("):js.index("function curateReset(")]
    assert all(f'id="done-{k}"' in done for k in ("explore", "contrib", "again")) and "gx-done-stats" in done
    # the terms say who reads the text: the reader's provider, with their key, and no one else
    assert "<b>Private.</b>" in terms and "providerName()" in terms and "with your key, and to no one else" in terms


def test_the_built_pages_load_scripts_and_the_package_stamped_with_the_builds_digest(built):
    out, res = built
    stamp = res["stamp"]
    assert re.fullmatch(r"[0-9a-f]{12}", stamp)
    page, js, worker = ((out / n).read_text() for n in ("index.html", "explorer.js", "worker.js"))
    assert f'src="explorer.js?v={stamp}"' in page and f'href="explorer.css?v={stamp}"' in page
    assert f'new Worker("worker.js?v={stamp}")' in js and f'"./bundle.js?v={stamp}"' in js
    assert f'fetch("py/scale-py.zip?v={stamp}")' in worker


def test_the_build_names_the_schema_version_catal_commons_pins(built):
    out, _ = built
    header = json.loads((REPO / "graphs/catal-commons/header.json").read_text())
    assert json.loads((out / "data/graphs.json").read_text())["commons_schema_version"] == header["graph"]["schema_version"]


def test_the_answering_prompt_leaves_the_proposal_procedure_to_a_tool(built):
    """The page's prompt is the query-graph skill without its proposal procedure (fetched by proposal_procedure when a
    question asks what to do) and without the command-line route; the answering rules ask for two routes, typed
    absences, a Found by line and [record id, locator] citations, which the page checks."""
    out, _ = built
    answering = (out / "data/query-graph.md").read_text()
    propose = (out / "data/query-graph-propose.md").read_text()
    assert "call the proposal_procedure tool" in answering and "A proposal's layout" not in answering
    assert "scale gap from-query" not in answering and "## Rules" in answering
    assert "scale ask" not in answering and "## Procedure" in answering     # the command-line fast path is not the page's
    assert "**Propose, when the question asks what to do**" in propose and "A proposal's layout" in propose
    assert len(answering) < 0.6 * (len(answering) + len(propose))
    js = (REPO / "site/explorer.js").read_text()
    for part in ('name: "proposal_procedure"', 'fetch("data/query-graph-propose.md")', "at least two routes",
                 "**Found by:**", "**What is missing:**", "[record id, locator]", "function citeLinks", "Reference checks",
                 "returnedIds(res, seen)", 'view: "model"', "checklist: false", "page.next"):
        assert part in js, part
    assert "verified" not in js[js.index("function checksLine"):js.index("function checksLine") + 1500].replace(
        "never that the answer is verified", "")


def test_citations_become_links_and_the_page_checks_their_references(tmp_path):
    """An answer's [record id, locator] citations become links showing the quote; the reference checks flag an id
    the graph does not hold, a record no tool returned, and a quoted phrase that is not in the cited record's evidence
    (line-break hyphens, page marks, spacing and ellipses aside; a word split across two quotes still found)."""
    import shutil
    import subprocess
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    js = (REPO / "site/explorer.js").read_text()
    code = js[js.index("let idPrefix"):js.index("\n}\n", js.index("function checksLine")) + 3]
    harness = tmp_path / "t.js"
    harness.write_text("""
global.esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
global.idLinks = (h) => h;
global.drawnId = (id) => id; global.known = (id) => G.byId.has(id);     // a graph opened whole: its own ids
const src ={id: "ex:t/source/s", label: "Source", props: {title: "A study of copper catalysts", year: 1928, kind: "patent"}};
const rec = {id: "ex:t/test/1", label: "CatalyticTest", props: {name: "run 1", evidence: [
  {source: "ex:t/source/s", locator: "p. 3", quote: "sensitive to poison-"},
  {source: "ex:t/source/s", locator: "p. 3", quote: "ing by carbonyl at 400\\u00b0 C. | and later"}]}};
global.G = {doc: {nodes: [src, rec], links: []}, byId: new Map([[src.id, src], [rec.id, rec]])};
""" + code + """
const seen = new Set(["ex:t/test/1"]);
const ok = citeLinks('<p>It was \\u201csensitive to poisoning by carbonyl at 400\\u00b0C\\u201d [ex:t/test/1, p. 3].</p>', seen);
const bad = citeLinks('<p>Also \\u201cnot in the quote at all\\u201d [ex:t/test/1, p. 3]; and [ex:t/nope/2, p. 1]; [ex:t/source/s]; [ex:t/test/1, p. 9].</p>', seen);
const seen2 = new Set(); returnedIds({id_prefix: "ex:t/", rows: [{bound: {t: "~test/1"}}]}, seen2);
const tilde = citeLinks('<p>Run 1 [~test/1, p. 3].</p>', seen2);
console.log(JSON.stringify({ok: ok.checks, bad: bad.checks, html: ok.html, line: checksLine(ok.checks), tilde: tilde.checks, seen2: [...seen2]}));
""")
    out = json.loads(subprocess.run(["node", str(harness)], capture_output=True, text=True, check=True).stdout)
    assert out["ok"]["cited"] == 1 and not out["ok"]["quotesMissing"] and not out["ok"]["unknown"]
    assert 'class="gx-cite"' in out["html"] and "A study of copper catalysts · 1928 · patent · p. 3" in out["html"]
    assert "sensitive to poison-" in out["html"] and "all resolve" in out["line"] and "verified" not in out["line"]
    assert out["bad"]["unknown"] == ["ex:t/nope/2"] and out["bad"]["unreturned"] == ["ex:t/source/s"]
    assert len(out["bad"]["quotesMissing"]) == 1
    assert out["bad"]["locators"] == ["ex:t/test/1: p. 9"] and not out["ok"]["locators"]     # a page the evidence lacks
    # a model view shortens ids with ~ for its id_prefix: returned and cited ids are read in full
    assert out["seen2"] == ["ex:t/test/1"] and out["tilde"]["cited"] == 1 and not out["tilde"]["unknown"]


ANALYZE_PANEL = {"x": {"type": "quantity", "title": "T (°C)", "label": "T"},
                 "y": {"type": "quantity", "title": "X (%)", "label": "X"}, "series": ["a"], "facets": [], "points": [
                     {"id": "g::v", "record": "v", "x": {"type": "value", "value": 1, "unit": "°C"},
                      "y": {"type": "value", "value": 5, "uncertainty": 0.5, "unit": "%"}, "series": "a", "evidence": []},
                     {"id": "g::b", "record": "b", "x": {"type": "value", "value": 2, "unit": "°C"},
                      "y": {"type": "bound", "bound": "upper", "value": 1, "unit": "%"}, "series": "a", "evidence": []},
                     {"id": "g::r", "record": "r", "x": {"type": "range", "lower": 3, "upper": 4, "unit": "°C"},
                      "y": {"type": "value", "value": 2, "unit": "%"}, "series": "a", "evidence": []}]}


def test_the_analyze_view_draws_scale_plot_data_honestly_and_loads_vega_pinned():
    page = (REPO / "site/index.html").read_text()
    js = (REPO / "site/explorer.js").read_text()
    an = (REPO / "site/analyze.js").read_text()
    worker = (REPO / "site/worker.js").read_text()
    # an Analyze button beside the graph view opens the panel; its data is scale_plot_data, run in the worker
    assert 'id="analyze-open"' in page and 'id="analyze"' in page and "analyze.js" in site.PAGES
    assert '"./analyze.js"' in site.STAMPED["explorer.js"] and 'scale("plot_data", { suggest: true })' in js
    assert 'op === "table"' in worker and "plotdata.table_data" in worker
    # vega, vega-lite and vega-embed: pinned versions, checked against their digests, loaded only when a chart is drawn,
    # with a loader that fetches nothing (a chart's data is inline)
    assert all(f"/{v}/" in an for v in ("vega/5.30.0", "vega-lite/5.21.0", "vega-embed/6.26.0")) and an.count('"sha384-') == 3
    assert "crossOrigin" in an and "NO_LOADER" in an and "actions: false" in an
    # a linked file is attached in the inspector, read and digested here (crypto.subtle), sent nowhere
    assert "Attach local file" in js and "sha256Hex(buf)" in js and 'LINKED_FILE_LABELS = ["Dataset", "TimeSeries"]' in js
    # the reader's model gets a plot tool; the chart is drawn in the answer card, the model reads it in pages
    assert '{ name: "plot",' in js and 'view: "model"' in js and "r.charts" in js
    # condition filters read the values present from SCALE; the builder folds after a plot; many panels get a selector;
    # each chart lists its points in a keyboard-reachable table; the last chart of a graph is remembered in the tab
    assert "plotCall({ field:" in js and 'id="an-edit"' in js and "an-pick-" in js and "gx-an-table" in js
    assert "scale-analyze:${G.entry.id}" in js and 'e.key === "Escape"' in js and '"conditions"' in js
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    script = (f"import * as A from {json.dumps((REPO / 'site/analyze.js').as_uri())};\n"
              f"const p = {json.dumps(ANALYZE_PANEL)};\n"
              "const rows = A.rowsOf(p), spec = A.vegaSpec(p, { mark: 'line' });\n"
              "const count = A.vegaSpec({ ...p, y: { type: 'count', title: 'records' }, x: { type: 'category', title: 'k' }, "
              "buckets: [{ x: 'a', records: 2, sources: 1 }] });\n"
              "const hist = A.vegaSpec({ ...p, y: { type: 'count' }, histogram: { bins: [{ lo: 0, hi: 10, records: 3 }] } });\n"
              "console.log(JSON.stringify({ rows, layers: spec.layer.map((l) => [l.mark.type, l.transform ? "
              "l.transform[0].filter : null]), count: count.layer[0].data.values, hist: hist.layer[0].data.values, "
              "header: A.csvHeader('a,\"b,\"\"c\"\"\"\\n1,2'), via: A.specFrom({ label: 'L', x: 'v:' + "
              "JSON.stringify({ via: [{ edge: 'E', to: 'T' }], path: 'p' }), y: 'count' }), "
              "digest: [A.digestCheck('ABC', 'abc'), A.digestCheck('', 'abc'), A.digestCheck('x', 'abc')], "
              "shown: p.points.map((q) => A.shown(q.y)) }));")
    run = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout)
    v, b, r = out["rows"]
    assert (v["kind"], v["ylo"], v["yhi"]) == ("value", 4.5, 5.5)                    # an uncertainty is an error bar
    assert (b["kind"], b["marker"]) == ("bound", "triangle-down")                      # at most: an open triangle down
    assert (r["kind"], r["x"], r["x2"], r["xr"]) == ("range", 3, 4, True)              # a range: one end to the other
    assert ["rule", "datum.xr && !datum.yr"] in out["layers"] and ["point", "datum.kind === 'bound'"] in out["layers"]
    assert ["line", "datum.kind === 'value'"] in out["layers"]                         # a line joins values only
    assert out["count"] == [{"x": "a", "records": 2, "sources": 1, "series": ""}] and out["hist"][0]["records"] == 3
    assert out["header"] == ["a", 'b,"c"'] and out["via"]["x"] == {"via": [{"edge": "E", "to": "T"}], "path": "p"}
    assert out["digest"] == ["verified", "not_recorded", "mismatch"] and out["shown"] == ["5 ± 0.5 %", "≤ 1 %", "2 %"]


def test_curate_a_source_is_one_dialog_for_any_source_and_keeps_the_work(tmp_path):
    page = (REPO / "site/index.html").read_text()
    js = (REPO / "site/explorer.js").read_text()
    add = (REPO / "site/addsource.js").read_text()
    worker = (REPO / "site/worker.js").read_text()
    # one dialog: up to 5 files (.pdf, .csv, .xlsx, .txt); a graph or a bundle is opened by Open a graph or bundle, which
    # the dialog says, and a DOI is the command line's; one line on privacy
    assert 'id="add-dialog"' in page and 'id="add-file"' in page and "add-doi" not in page + add
    dialog = page[page.index('id="add-dialog"'):page.index('id="curate-dialog"')]
    assert 'accept=".pdf,.csv,.xlsx,.txt"' in dialog and "Up to 5 files at once (.pdf, .csv, .xlsx, .txt)" in dialog
    assert "Open a graph or bundle" in dialog and ".json" not in dialog and ".zip" not in dialog and "mergeItem" not in add
    # what it takes goes into a new local graph unless the reader picks another (Add more sources keeps the batch's)
    assert '<option value=""${pre ? "" : " selected"}>A new local graph</option>' in add and "moreInto = l.id" in add
    # a new graph is named by the paper's own title (its PDF's metadata when the page prints it, Crossref by DOI, else the
    # Source as curated), never by the file's name; a title the reader typed is kept
    assert "async function paperTitle(file, lookup = false)" in js and "function batchTitle()" in add and "stemOf" not in add
    assert "if (c.new && !B.typed && named) c.new.title = batchTitle();" in add and "await rename(l.id, batchTitle())" in add
    assert 'const pick = [src.title !== slug ? src.title : "", given' in js and "title = plainTitle(" in js
    assert "nothing is uploaded" in page and "until you press Contribute" in page     # a public one, signed in with GitHub
    assert "addsource.js" in site.PAGES and '"./addsource.js"' in site.STAMPED["explorer.js"]
    # what a file is, the Python router says (scale.addsource.detect, through scale.pagelab in the worker)
    assert 'op === "lab"' in worker and "from scale import pagelab" in worker and 'lab("detect"' in add
    assert all(f'"{f}"' in worker for f in ("detect", "stage", "table", "graph", "publication", "files", "restore"))
    # the mapping view: template and score, each role's column (a dropdown) and unit, the wide columns, the questions
    # (a date-time input, the assumptions ticked one by one, the units, the rights), the sheet and header row, what is
    # not read; nothing is added before the dry run says Ready; a binding pins the sheet it was read from
    for x in ('id="map-template"', "data-role=", 'type="datetime-local"', "data-assume=", "data-confirm=", 'id="q-rights"',
              'id="map-sheet"', 'id="map-header"', "Not read (", 'id="map-source"', "Add to the graph", "wide: one result per column"):
        assert x in add, x
    assert 'r.status === "dry_run"' in add and "write: false" in add and "write: true" in add and "o.sheet = r.sheet" in add
    # a new private graph's access is institution unless the reader chooses; public is never the default
    assert '<option value="institution" selected>Private</option><option value="public">Public</option>' in add
    # do not lose work: a working copy in IndexedDB (every call in try/catch), beforeunload, a
    # Download prompt after every add, one zip; the page says that browser storage can be cleared
    assert "indexedDB.open" in add and add.count("} catch { return") >= 3 and '"beforeunload"' in add
    assert "Download it." in add and "which the browser can clear" in add
    # the page uploads nothing: no request leaves addsource.js; a model sees a table's columns only through the egress
    # gate, after the reader asks and approves
    assert "fetch(" not in add and "XMLHttpRequest" not in add
    # a publication needs the reader's own key, names the provider its text goes to, and is curated into the private
    # graph chosen; a download reopens as a private graph; a changed reading asks again what was confirmed
    assert "env.key()" in add and "with your key, and to no" in add and "curateCore(file, el, bound, supporting)" in js
    assert "function reconfirm()" in add
    # what a curated paper is: its DOI read from its first pages, confirmed by Crossref (only the DOI sent), and its
    # PDF's sha256, given to curate.start in the worker (which has no network: the page's Crossref answer is handed
    # in); the Done card says what the paper is known by, and Contribute warns once about a paper catal-commons could
    # not recognize again (commons.unidentified)
    worker_js = (REPO / "site/worker.js").read_text(encoding="utf-8")
    assert "function doiCandidates(text)" in js and "async function identifySource(text)" in js and "api.crossref.org/works/" in js
    assert "...(who.doi ? { doi: who.doi } : {})" in js and "pdf_sha256: await fileSha256(f)" in js
    assert 'doi=a.get("doi") or None, text_sha256=a.get("pdf_sha256") or None' in worker_js and "lookup_optional=True" in worker_js
    assert "doi: e.data.doi || null, crossref: e.data.crossref || null, pdf_sha256: e.data.pdf_sha256 || null" in worker_js
    assert "function unrecognizable(doc)" in js and "${identityLine(doc)}" in js and "Press Contribute again to contribute anyway" in js
    # Open a graph or bundle reopens a private graph's download as the graph it was; the card's Download says what its
    # zip is and where the graph alone is
    assert "privateGraphIn(await readZip(new Uint8Array(await f.arrayBuffer())))" in js and "await addUI.reopen(pg)" in js
    assert "async function reopen(pg)" in add and "Download to keep: one zip" in js
    # Make public… on a private graph's card makes a public copy (pagelab.public_copy, allowed in the worker) of
    # the sources the reader ticks, none ticked at first
    html = (REPO / "site/index.html").read_text(encoding="utf-8")
    worker = (REPO / "site/worker.js").read_text(encoding="utf-8")
    assert "Make public…" in js
    # the form asks a title and Private or Public, never a project or a lab (placeholders Contribute leaves out)
    assert "add-advanced" not in add and "add-project" not in add and "project: DEFAULT_PROJECT, contributor: DEFAULT_LAB" in add
    assert 'lab("public_copy", { gid: id, new_gid: nid, steps, title })' in add and '"public_copy"' in worker
    assert 'i, on: false, what: "Paper"' in add and "on: true" not in add and 'on: false, what: "Data file"' in add
    assert 'id="public-dialog"' in html and 'id="public-steps"' in html and "new public copy" in add
    assert '["Visibility", visibilityText(e) + (L && accessKey(e) !== "public"' in js
    assert 'data-make-public="${esc(L.id)}"' in js and "addUI.makePublic(b.dataset.makePublic)" in js
    assert "egressGate(levels, provider" in js and "async function modelHelp(" in js and "egressApprove(levels, provider" in js
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    zpath = tmp_path / "t.zip"
    files = "[{ name: 'g/graph.json', data: enc.encode('{\"a\": 1}') }, { name: 'g/sources/é.csv', data: new Uint8Array([0, 255, 10]) }]"
    script = (f"import * as A from {json.dumps((REPO / 'site/addsource.js').as_uri())};\n"
              "import { writeFileSync } from 'node:fs';\n"
              "const enc = new TextEncoder();\n"
              f"const z = A.zipStore({files}), again = A.zipStore({files});\n"
              f"writeFileSync({json.dumps(str(zpath))}, z);\n"
              "const back = await A.readZip(z), m = (o) => enc.encode(JSON.stringify(o));\n"
              "const pg = A.privateGraphIn(new Map([['x/manifest.json', m({ manifest_version: 1, reproduce: {} })], ['x/graph.json', m({})], ['x/README.txt', m('r')]]));\n"
              "const bad = z.slice(); bad[bad.indexOf(0x61, 42)] ^= 1;\n"
              "const damaged = await A.readZip(bad).then(() => 'read', (e) => e.message);\n"
              "const notPg = A.privateGraphIn(new Map([['b/bundle.json', m({})], ['b/kg/graph.json', m({})]]));\n"
              "console.log(JSON.stringify({ damaged, back: [...back].map(([n, b]) => [n, [...b]]), pg: Object.keys(pg.files), notPg, noZip: await A.readZip(enc.encode('plain')),\n"
              "  same: Buffer.from(z).equals(Buffer.from(again)), crc: A.crc32(enc.encode('123456789')),\n"
              "  b64: A.b64ToText(A.bytesToB64(enc.encode('héllo'))), iso: A.isoUTC('2026-03-02T10:00'), bad: A.isoUTC('2026-03-02'),\n"
              "  local: A.localOf('2026-03-02T10:00:00Z'), id: A.labId('CO2RR Lab data!', () => 0.5),\n"
              "  opts: A.cleanOpts({ a: '', b: [], c: {}, d: ['x', 'x'], e: 0, f: { r: 'C' } }),\n"
              "  note: [A.pageNote(\"sheet 'FE' of 'A', 'FE'; give --sheet to choose another\"),\n"
              "         A.pageNote('the header row was found, not given: row 4; give --header-row to settle it')],\n"
              "  gaps: A.checklistGaps({ checklist: { a: { missing: 2 }, b: { missing: 3 } } }),\n"
              "  cells: A.cellsChecked({ verify: { datasets: [{ cells: 4 }, { cells: 5 }] } }),\n"
              "  readme: A.readme({ id: 'g', tool: 'scale-catal 0', schema: { version: '0.8.4' }, graph: { title: 'T', sha256: 'abc',\n"
              "    nodes: 1, links: 0, access: 'project' }, reproduce: { commands: ['scale data new graph.json'] } }) }));")
    run = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60,
                         env={"TZ": "UTC", "PATH": ""})
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout)
    with zipfile.ZipFile(zpath) as z:                 # a zip Python reads, its CRCs right, the same bytes every time
        assert z.testzip() is None and z.namelist() == ["g/graph.json", "g/sources/é.csv"]
        assert z.read("g/graph.json") == b'{"a": 1}' and z.read("g/sources/é.csv") == b"\x00\xff\n"
    assert out["same"] and out["crc"] == 0xCBF43926 and out["b64"] == "héllo"
    # the page reads its own download back: a private graph's folder (its README left out), never a bundle or another file
    assert out["back"] == [["g/graph.json", list(b'{"a": 1}')], ["g/sources/é.csv", [0, 255, 10]]]
    assert "damaged" in out["damaged"]                  # a byte changed after the download: refused by its checksum
    assert out["pg"] == ["manifest.json", "graph.json"] and out["notPg"] is None and out["noZip"] is None
    assert (out["iso"], out["bad"], out["local"]) == ("2026-03-02T10:00:00Z", "", "2026-03-02T10:00")
    assert re.fullmatch(r"co2rr-lab-data-[0-9a-z]{4}", out["id"])
    assert out["opts"] == {"d": ["x"], "e": 0, "f": {"r": "C"}}
    assert out["note"] == ["sheet 'FE' of 'A', 'FE': choose another sheet above",
                           "the header row was found, not given: row 4: set the header row above if it is another"]
    assert (out["gaps"], out["cells"]) == (5, 9)
    assert "scale data new graph.json" in out["readme"] and "browser can clear" in out["readme"] and "sha256 abc" in out["readme"]


def test_a_batch_takes_up_to_five_papers_and_tables_into_one_private_graph():
    page = (REPO / "site/index.html").read_text()
    js = (REPO / "site/explorer.js").read_text()
    add = (REPO / "site/addsource.js").read_text()
    # several files at once (the picker and a drop), at most MAX_BATCH, the others named as left out
    assert '<input type="file" id="add-file" multiple' in page and "export const MAX_BATCH = 5;" in add
    assert "files.slice(room)" in add and "left out" in add and 'data-remove="' in add
    # each file's kind (paper, table) and its state, one row each
    for x in ('paper: "paper"', 'table: "table"', 'confirm: "needs your confirmation"',
              '"needs key": "needs your key"', 'skipped: "skipped"', 'failed: "failed"'):
        assert x in add, x
    # one private graph made once; each table confirmed (or skipped), then papers in turn
    run = add[add.index("  async function run() {"):add.index("  function confirmTable(")]
    assert run.count("await target(c)") == 1
    assert run.index("confirmTable(l, it") < run.index("curateItem(l, it")
    assert "Skip this table" in add and 'finishTable("skipped", "skipped by you")' in add and "Paper ${n} of ${of}" in add
    # no key: papers wait for one, the rest goes in; with a key, one lawful-access statement for the papers
    assert 'settle(it, "needs key"' in add and 'id="batch-attest"' in add and "Tick the statement about the papers first" in add
    # a failure is that file's; a reload mid-batch names the files not added; the tab asks before it closes mid-batch
    assert 'settle(it, "failed"' in add and 'BATCH_NOTE = "scale-add-batch"' in add and "!unsaved().length && !B.running" in add
    assert "stopped before it ended" in js
    # the Curate dialog hands several files, or a data or graph file, to Curate a source; the board's button opens it
    assert "curateOrAdd(fs)" in js and "addUI.take(fs)" in js and '$("board-curate").onclick = () => { $("board-dialog").close(); addUI.open(); };' in js
    assert '<input type="file" id="curate-pdf" multiple' in page
    # what the batch takes, by extension; a graph or a bundle is pointed at the button that opens it
    node = shutil.which("node")
    if node:
        script = (f"import {{ refusal }} from {json.dumps((REPO / 'site/addsource.js').as_uri())};\n"
                  "console.log(JSON.stringify(['a.PDF', 'b.csv', 'c.xlsx', 'd.txt', 'g.json', 'b.zip', 'o.xls', 'n.md', 'x'].map(refusal)));")
        got = json.loads(subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60).stdout)
        assert got[:4] == [""] * 4 and all("Open a graph or bundle" in x for x in got[4:6]) and all(got[6:])


def test_supporting_files_go_with_their_paper_and_silicon_is_not_supporting_information():
    css = (REPO / "site/explorer.css").read_text(encoding="utf-8")
    assert "text-overflow: ellipsis" in css[css.index(".gx-keep-list small {"):].split("}")[0]    # a long PDF name fits
    assert "curating takes longer" in (REPO / "site/addsource.js").read_text(encoding="utf-8")
    node = node_or_skip()
    script = (f"import {{ refusal, supportRefusal, namedSupporting }} from {json.dumps((REPO / 'site/addsource.js').as_uri())};\n"
              "const n = (f, l) => l.map(f);\nconsole.log(JSON.stringify({ takes: n(supportRefusal, ['a.PDF', 'b.docx', 'c.csv', 'd.xlsx', 'e.md', 'f.tsv', 'g.txt']),"
              " not: n(supportRefusal, ['a.mp4', 'b.png', 'c.zip', 'd.doc', 'e.cif']), alone: n(refusal, ['a.mp4', 'b.docx']),"
              " si: n(namedSupporting, ['ja4c17915_si_001.pdf', '41467_2022_29926_MOESM1_ESM.pdf', '1-s2.0-S002-mmc1.pdf', 'Supplementary_Materials.pdf', 'Hitt 2021 SI.pdf', 'ESI-2.docx']),"
              " paper: n(namedSupporting, ['Pt on Si.pdf', 'CO2 on Si-supported Cu.pdf', 'Siahrostami 2020.pdf', 'support effects of TiO2.pdf', 'nature_si.pdf']) }));")
    run = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    got = json.loads(run.stdout)
    assert got["takes"] == [""] * 7 and all(got["not"])
    assert "video" in got["not"][0] and "picture" in got["not"][1] and "unpack" in got["not"][2]
    assert "video" in got["alone"][0] and "Add supporting files" in got["alone"][1]
    assert got["si"] == [True] * 6 and got["paper"] == [False] * 5


def test_a_private_graph_is_contributed_as_a_public_copy_its_reader_makes():
    """Every local graph has Contribute. A private one never goes as it is: its button opens the public copy's dialog
    (the sources ticked), and the copy is what is sent, by a second click. A graph opened from a file is copied with its
    header's access public; a record's own non-public access and an embargo stay, and then no copy is made."""
    js = (REPO / "site/explorer.js").read_text(encoding="utf-8")
    add = (REPO / "site/addsource.js").read_text(encoding="utf-8")
    fn = js[js.index("async function contribute(only = null) {"):js.index("async function contribute(only = null) {") + 2400]
    gate = "if (closed.length) return labOf(B.entry) ? addUI.makePublic(B.entry.id, { contribute: true }) : contributeOpened(B);"
    assert fn.index("graphLevels()") < fn.index(gate) < fn.index("contributeAsking(B)")
    dialog = add[add.index("  function publicDialog("):add.index("  // its pull request to catal-commons")]
    assert "go.onclick = () => { d.close(); env.contribute(r.entry); };" in dialog and "r.restricted" in dialog
    # the copy made is the one sent, whatever is opened meanwhile, and a copy ending late never arms another dialog
    assert "if (only && B.entry !== only)" in fn and "if (run !== publicRun) return;" in dialog
    assert "const offer = !active || !canOffer(e)" in js
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    src = js[js.index("function publicVersion("):js.index("function contributeOpened(")]
    script = (f"import {{ closedLevels, openness, todayISO }} from {json.dumps((REPO / 'site/egress.js').as_uri())};\n" + src
              + "const doc = (st, own) => ({ graph: { stewardship: st }, nodes: [{ id: 'a', props: own ? { stewardship: own } : {} }], links: [] });\n"
              "const t = (d) => { try { return closedLevels(publicVersion(d, 'T')); } catch (e) { return e.message; } };\n"
              "const d = doc({ access: 'institution', project: 'p' }), ok = t(d);\n"
              "console.log(JSON.stringify([ok, d.graph.stewardship.access, t(doc({ access: 'institution' }, { access: 'project' })),\n"
              " t(doc({ access: 'embargoed', embargo_until: '2999-01-01' })),\n"
              " t(doc({ access: 'embargoed', embargo_until: '2000-01-01', access_after_embargo: 'institution' }))]));")
    run = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    ok, original, held, embargo, lapsed = json.loads(run.stdout)
    assert ok == lapsed == [] and original == "institution" and "1 records state their own" in held and "embargo" in embargo


def test_analyze_is_the_toolbar_twin_of_curate_a_source():
    page = (REPO / "site/index.html").read_text()
    js = (REPO / "site/explorer.js").read_text()
    css = (REPO / "site/explorer.css").read_text()
    bar = page[page.index('<header class="gx-toolbar">'):page.index('<form class="gx-search"')]
    # right after Curate a source, the same class, its own chart icon, the panel it controls; the canvas button is gone
    assert bar.index('id="add-open"') < bar.index('id="analyze-open"') and bar.count('class="gx-curate-open"') == 2
    assert 'aria-controls="analyze"' in bar and 'aria-pressed="false"' in bar and "<span>Analyze</span>" in bar
    assert 'id="analyze-btn"' not in page and "analyze-btn" not in js
    # never a dead click: it says why when there is no graph, the graph is loading or holds no numbers
    assert "function analyzeWhyNot()" in js and 'b.setAttribute("aria-disabled", String(!!why))' in js
    assert "if (on && analyzeWhyNot()) { status(analyzeWhyNot()); return; }" in js
    # closing returns focus to it; at phone width both buttons are icons
    assert '$("analyze-close").onclick = () => { openAnalyze(false); $("analyze-open").focus(); };' in js
    assert ".gx-curate-open span" in css and '.gx-curate-open[aria-disabled="true"]' in css


def test_a_graphs_origin_and_its_visibility_are_two_facts_never_mixed(tmp_path):
    """The badge beside a graph's title says where it comes from (Commons, Example, Local); its details' Visibility says
    who may read it (Public, Consortium, Team, Private), read from its document whatever its origin; no word is shared."""
    js = (REPO / "site/explorer.js").read_text()
    css = (REPO / "site/explorer.css").read_text()
    table = js[js.index("const ORIGINS = {"):js.index("function originKey(")]
    origins = re.findall(r'label: "([^"]+)"', table)
    assert origins == ["Commons", "Example", "Local"] and table.count('tip: "Origin: ') == 3
    assert len(set(re.findall(r'colour: "([^"]+)"', table))) == 3 and '"curated"' not in js and "SCOPE =" not in js
    vis = js[js.index("const VISIBILITY = {"):js.index("const accessCache")]
    words = re.findall(r'^  \w+: \["([^"]+)"', vis, re.M)
    assert words == ["Public", "Consortium", "Team", "Private", "Private (unverified)"]
    assert not set(origins) & set(words) and "LEVELS" not in js and "levelOf" not in js and "levelBadge" not in js
    assert all(i in vis for i in ("GLOBE", "PEOPLE", "LOCK"))
    # one casing, as the table writes it; every badge carries its definition, and no mark of its own for a graph not downloaded
    assert "text-transform: uppercase" not in css[css.index(".gx-graph-scope {"):css.index(".gx-graph-detail")]
    assert 'title="${esc(tip)}' in js and "${DOWNLOAD_ICON}</button>${originBadge(e)}" in js and "originBadge(e)" in js
    assert "is-unsaved" not in js + css and "gx-badge-unsaved" not in js + css
    assert "`(${nth.get(e)}) ${e.title}`" in js
    # Contribute only on a local graph whose every record is public; the picker names origin and visibility apart
    assert 'const canContribute = (e) => canOffer(e) && accessKey(e) === "public";' in js
    assert 'const offer = !active || !canOffer(e) ? ""' in js and "SYNTHETIC_TIP" in js
    add = (REPO / "site/addsource.js").read_text()
    assert "(Local · ${esc(env.visibilityLabel(l.entry))})" in add
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    # the rules, run with the explorer's own functions and the egress module's closedLevels
    src = js[js.index("const ORIGINS = {"):js.index("const canContribute")] + js[js.index("const canContribute"):].split("\n", 1)[0]
    mod = tmp_path / "origins.mjs"
    mod.write_text(f"import {{ closedLevels }} from {json.dumps((REPO / 'site/egress.js').as_uri())};\n"
                   "const esc = (s) => String(s); let own = null, G = null; const labOf = () => null;\n"
                   "export function setOwn(o) { own = o; } export function setOpen(g) { G = g; }\n"
                   + src + "\nexport { originOf, accessKey, canContribute };\n")
    st = lambda **k: {"graph": {"stewardship": k} if k else {}, "nodes": [], "links": []}   # noqa: E731
    docs = {"public": st(access="public"), "project": st(access="project"), "consortium": st(access="consortium"),
            "institution": st(access="institution"), "none": st(),
            "embargoed": st(access="embargoed", embargo_until="2999-01-01", access_after_embargo="public"),
            "lifted": st(access="embargoed", embargo_until="2000-01-01", access_after_embargo="public"),
            "mixed": {**st(access="public"), "nodes": [{"id": "x", "label": "Sample", "props": {"stewardship": {"access": "project"}}}]}}
    script = (f"import * as M from {json.dumps(mod.as_uri())};\n"
              f"const docs = {json.dumps(docs)}, out = {{}};\n"
              "for (const [k, d] of Object.entries(docs)) { const e = { id: k, from: '' }; M.setOwn({ entry: e, doc: d });"
              " out[k] = [M.originOf(e)[3], M.accessKey(e), M.canContribute(e)]; }\n"
              "M.setOwn(null);\n"
              "const c = { id: 'catal-commons', from: 'graphs/catal-commons' }; out.commons = [M.originOf(c)[3], M.accessKey(c)];\n"
              "M.setOpen({ entry: c, doc: docs.mixed }); out.commonsOpen = [M.accessKey(c), M.canContribute(c)];\n"
              "out.example = M.originOf({ id: 'm', from: 'graphs/methanol' })[3];\n"
              "out.file = M.originOf({ id: 'f', from: '' })[3];\n"
              "out.synth = M.originOf({ id: 's', from: 'domain/x', data_status: 'synthetic_example' })[2];\n"
              "console.log(JSON.stringify(out));")
    run = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout)
    assert {k: out[k] for k in docs} == {
        "public": ["local", "public", True], "project": ["local", "project", False],
        "consortium": ["local", "consortium", False], "institution": ["local", "institution", False],
        "embargoed": ["local", "institution", False], "none": ["local", "institution", False],
        "lifted": ["local", "public", True], "mixed": ["local", "project", False]}
    # the commons is never contributed; its visibility is read from its document once open, unverified before
    assert out["commons"] == ["commons", "unverified"] and out["commonsOpen"] == ["project", False]
    assert out["example"] == "example" and out["file"] == "local" and "Synthetic" in out["synth"]


def test_the_readers_own_graph_is_renamed_from_its_card():
    """The reader's own graph, open, has a pencil on its card that turns its name into a field (Enter or Save renames,
    Escape or Cancel leaves it). A private graph made here is renamed in its file (pagelab.rename, through the worker's
    lab call), so its download and its contribution carry the name; a graph curated or opened here is renamed in the
    list and kept so in the tab, its file unchanged. The repository's graphs have no pencil."""
    js = (REPO / "site/explorer.js").read_text()
    add = (REPO / "site/addsource.js").read_text()
    assert "const canRename = (e) => !!(labOf(e) || (own && e === own.entry && !e.windowed));" in js
    rows = js[js.index("function renderGraphs("):js.index("function details(")]
    assert "if (renaming === e.id && canRename(e)) return renameRow(e, c, open);" in rows
    assert '(canDelete(e) ? deleteButton(e) : "") + (canRename(e) ? editButton(e) : "")' in rows and "wireRename(typing);" in rows
    rename = js[js.index("async function renameGraph("):js.index("function renameRow(")]
    assert "await addUI.rename(L.id, title);" in rename and "await openGraph(L.entry, L.text, L.doc);" in rename
    assert "e.renamed = true;" in rename and "store.set(OWN" in rename
    wire = js[js.index("function wireRename("):js.index("function wireRename(") + 900]
    assert 'ev.key === "Escape"' in wire and "f.onsubmit" in wire and "[data-rename-cancel]" in wire
    assert "renameDraft = input.value" in wire and "renameDraft ?? e.title" in js       # what was typed survives a redraw
    assert "another graph was opened" in rows
    assert "!own.entry.renamed && " in js                                  # a reader's name survives a reload
    assert 'await lab("rename", { gid: id, title });' in add and "contributed, busyWith, rename, labs };" in add
    lab_fns = re.search(r"_LAB_FNS = \{([^}]*)\}", (REPO / "site/worker.js").read_text()).group(1)
    assert '"rename"' in lab_fns                                             # the worker runs only the calls it lists


def test_a_graph_made_here_is_deleted_from_its_card():
    """A graph the reader made or curated, open, has a bin left of its pencil: it asks first, then drops the working
    copy and the worker's folder (or the tab's copy) and opens another graph. A file opened here and the repository's
    graphs have none; a graph a batch is adding to is kept, and one whose working copy stays is not said deleted."""
    js = (REPO / "site/explorer.js").read_text(encoding="utf-8")
    add = (REPO / "site/addsource.js").read_text(encoding="utf-8")
    fn = js[js.index("async function deleteGraph("):js.index("async function renameGraph(")]
    assert fn.index("addUI.busyWith(L.id)") < fn.index("if (!confirm(") < fn.index("await addUI.remove(L.id)")
    assert 'store.set(OWN, "")' in fn and "await openFromHash().catch(() => {});" in fn
    remove = add[add.index("async function remove("):add.index("// ---", add.index("async function remove("))]
    assert remove.index("await forget(id)") < remove.index("labs.delete(id)") < remove.index('lab("drop"')
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    rule = js[js.index("const canDelete = "):js.index("const deleteButton = ")]
    script = ("let own; const labOf = (e) => (e.from === 'lab' ? {} : null);\n" + rule
              + "console.log(JSON.stringify(['lab', 'own-key', 'service', '', 'graphs/x'].map((from) => {"
              " const e = { from }; own = { entry: e }; return canDelete(e); })));")
    run = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout) == [True, True, True, False, False]


def test_a_public_private_graph_is_contributed_signed_in_one_file_per_source():
    """Curate a source's graphs go to catal-commons only by Contribute, only when public, only signed in with GitHub, and
    as one file per source (the intake takes one source a file); the pull request is kept with the working copy."""
    js = (REPO / "site/explorer.js").read_text()
    worker = (REPO / "site/worker.js").read_text()
    add = (REPO / "site/addsource.js").read_text()
    contribute = js[js.index("async function contribute(only = null)"):js.index("async function contribute(only = null)") + 2400]
    assert "labOf(B.entry)" in contribute and "contributeAsking(B)" in contribute and "!GH_LOGIN" in contribute
    assert "if (!copies || nothingToAsk === B.entry.id) return contributeSignedIn(B);" in js   # no mailbox: straight on
    assert contribute.index("graphLevels()") < contribute.index("labOf(B.entry)")       # public only, checked first
    assert 'L.prUrl || !GH_LOGIN ? ""' in js
    # every source's file in one commit (trees of a few megabytes built one on another, then the commit and the
    # branch), never one request per file, which a contribution of many sources would pass GitHub's write limit with;
    # the pull request's description, carried in a URL, names the first few files
    tok = js[js.index("async function contributeWithToken("):js.index("async function contribute(")]
    assert "treeBatches(" in tok and "base_tree: tree" in tok and "/contents/" not in tok and "files.slice(0, LISTED)" in tok
    # the pull request says, source by source, whether its quotes are kept and why, never that every quote is withheld
    # because the source is in copyright when nobody found out
    assert "const registry = await licenceRecords(B.doc);" in tok and "quotesLine(files)" in tok
    assert "Every quote is withheld (${withheld}, kept as sha256 and length): the repository keeps no text" not in js
    node = shutil.which("node")
    if node:
        fn = js[js.index("function quotesLine("):js.index("async function contributeWithToken(")]
        files = [{"licence": "https://creativecommons.org/licenses/by/4.0", "kept": 12, "withheld": 0},
                 {"why": "Crossref records https://creativecommons.org/licenses/by-nc-nd/4.0 for its published text, "
                         "not the public domain or CC BY", "kept": 0, "withheld": 270}]
        script = fn + f"\nconst f = {json.dumps(files)};\nconsole.log(JSON.stringify([quotesLine(f), quotesLine([f[1]]), quotesLine([f[0]])]));"
        both, held, kept = json.loads(subprocess.run([node, "--input-type=module", "-e", script], capture_output=True,
                                                     text=True, timeout=60).stdout)
        assert both.startswith("12 quotes are kept for 1 source, and 270 withheld for 1 (kept as sha256 and length)")
        assert "For the other source: Crossref records https://creativecommons.org/licenses/by-nc-nd/4.0" in both
        assert held.startswith("Every quote is withheld (270)") and "For this source: Crossref records" in held
        assert kept.startswith("Every quote is kept (12)")
    node = shutil.which("node")
    if node:
        fn = js[js.index("const TREE_BYTES"):js.index("async function contributeWithToken(")]
        script = fn + ("\nconst f = (n, k) => Array.from({ length: n }, (_, i) => ({ path: `p${i}`, content: 'x'.repeat(k) }));"
                       "\nconsole.log(JSON.stringify([treeBatches(f(105, 220000)).map((b) => b.length),"
                       " treeBatches(f(2, 5000000)).map((b) => b.length), treeBatches([]).length]));")
        run = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
        batches, big, none = json.loads(run.stdout)
        assert sum(batches) == 105 and max(batches) * 220000 <= 4 << 20 and big == [1, 1] and none == 0
    assert "commons.contribution(" in worker
    assert 'prUrl: l.prUrl || ""' in add and "async function contributed(id, url)" in add


def test_each_pinned_schema_version_is_published_whole(built):
    """Two graphs of one version show the same schema: the page reads the version's own labels and link types, not
    those a graph happens to use."""
    from scale import pgraph
    out, _ = built
    data = json.loads((out / "data/graphs.json").read_text())
    versions = {e["schema_version"] for e in data["graphs"] if e.get("schema_version")} | {data["commons_schema_version"]}
    for v in versions - {None}:
        s = json.loads((out / f"data/schemas/{v}.json").read_text())
        spec = pgraph.load_spec(pgraph.spec_for(REPO, v, None, None))
        assert s["version"] == v and set(s["labels"]) == set(spec["nodes"]) and set(s["edges"]) == set(spec["edges"])
        used = json.loads((out / f"data/graphs/{next(e['id'] for e in data['graphs'] if e.get('schema_version') == v)}.json").read_text()) \
            if any(e.get("schema_version") == v for e in data["graphs"]) else None
        if used:
            assert {n["label"] for n in used["nodes"]} <= set(s["labels"])
    js = (REPO / "site/explorer.js").read_text()
    assert "data/schemas/" in js and "of ${nl} labels" in js and 'id="schema-all"' in js


def test_a_fixed_loop_answer_is_drawn_from_its_cited_structure():
    js = (REPO / "site" / "explorer.js").read_text(encoding="utf-8")
    css = (REPO / "site" / "explorer.css").read_text(encoding="utf-8")
    fast = js[js.index("async function askOwnKey("):js.index("// Deep's tools:")]
    card = js[js.index("function answerCard("):js.index("function citedCard(")]
    cited = js[js.index("function citedCard("):js.index("// ------------------------------------------------------------------------------------------ citations")]
    # the fixed loop hands the card the structure (never its Markdown to parse); other answers keep the Markdown path
    assert "cited: out.cited, check: out.check" in fast and "if (r.cited) return citedCard(r, cost);" in card
    assert "md(" not in cited and "marked" not in cited
    # lead and bullets in prose, each with citation anchors to the numbered sources
    assert '<p class="gx-cited-lead">${esc(c.lead?.text' in cited and "citedNums(c.lead?.cites, uid)" in cited
    assert '<ul class="gx-cited-points">' in cited and "citedNums(p.cites, uid)" in cited
    nums = js[js.index("function citedNums("):js.index("function citedCard(")]
    assert 'href="#${uid}-src-${Number(n)}" class="gx-cnum" data-n="${Number(n)}"' in nums
    # the Limits line, the numbered sources (title, year, locator; ↗ only to an http(s) link, opened safely)
    assert "<b>Limits:</b> ${esc(c.limits?.full" in cited
    assert '<ol class="gx-cited-sources">' in cited and 'id="${uid}-src-${Number(s.n)}"' in cited
    assert 'target="_blank" rel="noopener noreferrer"' in cited and "/^https?:\\/\\//i.test(" in cited and ">↗</a>" in cited
    assert 'data-goto="${esc(s.record || s.source)}"' in cited and "goTo(b.dataset.goto)" in cited
    # hovering a number lights its entry, clicking scrolls to it and marks it
    assert 'a.onmouseenter = () => entry(a.dataset.n)?.classList.add("is-hot")' in cited
    assert 'li.scrollIntoView({ block: "nearest", behavior: "smooth" })' in cited and ".is-picked" in css
    # Data and How it was answered folded in details; How open for an absence
    assert '<details class="gx-cited-data"><summary>Data · ${' in cited
    assert '<details class="gx-cited-how"${c.form === "absence"' in cited and '" open" : ""}><summary>How it was answered</summary>' in cited
    assert "how.second" in cited and "JSON.stringify(how.plan, null, 1)" in cited and "how.model_calls" in cited
    # every text from the graph or the model goes through esc
    for x in ("esc(p.text)", "esc(o.text)", "esc(o.note)", "esc(how.second)", "esc(c.limits?.full", "esc(x)", "esc(h)",
              "esc(JSON.stringify(how.plan, null, 1))", "esc(href(s.url))", "esc(s.title)", "esc(a.error ?",
              "esc(how.search.route)", "esc(how.ran.status)", "esc([`${s.title}"):
        assert x in cited, x


def test_the_answer_card_lies_over_the_graphs_panel_and_widens_from_its_right_edge():
    """The answer never covers the graph: it is laid over the graphs panel, at the panel's width at first, and its right
    edge drags it wider (remembered, with try/catch), a double-click giving back the panel's width."""
    page, css = (REPO / "site/index.html").read_text(), (REPO / "site/explorer.css").read_text()
    js = (REPO / "site/explorer.js").read_text()
    grid = page[page.index('<div class="gx-grid" id="grid">'):page.index('<aside class="gx-rail"')]
    assert 'id="card"' in grid and 'id="card-grip"' in grid                     # beside the panel, not in the canvas
    card = css[css.index("/* the answer card"):css.index(".gx-card-body table")]
    assert "left: 0; top: 0; bottom: 0;" in card and "var(--card-w, var(--rail-w, 280px))" in card
    assert "cursor: ew-resize" in card
    resize = js[js.index("(function cardResize()"):js.index("async function search(")]
    assert '"--card-w"' in resize and 'KEY = "gx-card-w"' in resize and resize.count("try {") >= 3
    assert 'addEventListener("dblclick"' in resize


def test_a_primary_button_keeps_its_colour_under_the_pointer():
    """Its label is white: the pale background .gx-btn takes on hover would hide it."""
    css = (REPO / "site/explorer.css").read_text(encoding="utf-8")
    assert css.index(".gx-btn:hover {") < css.index("\n.gx-btn-primary:hover { background: var(--link-ink);")


def test_a_key_saved_with_an_older_model_moves_to_the_newest_of_its_family():
    node = node_or_skip()
    js = (REPO / "site/explorer.js").read_text(encoding="utf-8")
    rule = js[js.index("const OWN_MODELS = "):js.index("let ownKeys = []")]
    script = ("const window = {}, $ = () => ({}), store = { get: () => '', set() {} };\n" + rule
              + "console.log(JSON.stringify([OWN_MODELS.map(([m]) => goodModel('anthropic', m)),"
              " ['claude-opus-5-5', 'claude-sonnet-5-5', 'claude-haiku-4-5', 'other', ''].map((m) => [goodModel('anthropic', m), freshModel('anthropic', m)]),"
              " freshModel('openai', 'claude-sonnet-5-5')]));")
    run = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    listed, moved, openai = json.loads(run.stdout)
    assert listed == [True] * 3 and openai == "gpt-5"
    assert [ok for ok, _ in moved] == [False] * 5
    assert [m.split("-")[1] for _, m in moved] == ["opus", "sonnet", "haiku", "opus", "opus"]
