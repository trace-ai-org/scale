"""`scale ask`: a fixed answer loop over SCALE's own executor (docs/answering.md, "scale ask"). The model is a stub here:
it writes plans and answers from what the loop gives it, so the tests check the loop, never a model."""

import json
import re

import pytest
from conftest import DRIVING_FORCE_EXAMPLES, REPO, as_project_data

from scale import ask as A
from scale.api import ScaleToolkit
from scale.egress import EgressDenied
from scale.util import ScaleError, load_doc, load_yaml

GRAPH = REPO / "graphs/methanol-synthesis-pre1966"
QUESTION = ("Which Cu-containing catalysts were tested for methanol synthesis at or below 300 °C and 100 atm, and what "
            "did they produce under those conditions?")
PLAN = {k: v for k, v in load_yaml(GRAPH / "use-cases/uc1-catalyst-search-by-conditions.yaml").items()
        if k != "use_case"}


@pytest.fixture(scope="module")
def tk(tmp_path_factory):
    return ScaleToolkit(workspace=tmp_path_factory.mktemp("ws"), repo=REPO)


def _block(x) -> str:
    return "```json\n" + json.dumps(x) + "\n```"


def _result_of(prompt: str) -> dict:
    return json.loads(re.findall(r"```json\n(.*?)\n```", prompt, re.S)[-1])


def answer_from_rows(prompt: str) -> str:
    """An answer a careful writer gives: one value claim per row, copied from the rows given."""
    res = _result_of(prompt)
    claims = []
    for row in res["rows"][:3]:
        v = row["values"]["test.temperature"]
        claims.append({"kind": "value", "record": row["bound"]["test"], "path": "temperature",
                       "value": {k: v[k] for k in ("value", "lower", "upper", "unit", "status", "as_reported") if k in v}, "cite": "auto"})
    return _block({"lead": "Copper-containing catalysts were tested under these conditions; their temperatures follow.",
                   "claims": claims, "limits": "Only what the rows report is stated."})


class Stub:
    """A model that answers from a script: each item is a reply, or a function of the last user message."""

    def __init__(self, *script):
        self.script, self.calls = list(script), []

    def __call__(self, messages):
        self.calls.append([dict(m) for m in messages])
        item = self.script.pop(0)
        return item(messages[-1]["content"]) if callable(item) else item


def test_a_valid_plan_gives_rows_and_an_answer_that_passes_the_check(tk):
    stub = Stub(_block(PLAN), answer_from_rows)
    out = A.ask(str(GRAPH), QUESTION, stub, toolkit=tk)
    assert out["answer_kind"] == "answered" and out["model_calls"] == 2
    assert out["attempts"][0]["status"] == "answered" and out["attempts"][0]["rows"] > 0
    assert out["check"]["passes"], out["check"]
    assert "| Record | What | Value as reported | Evidence |" in out["answer"]
    assert "**What was searched.**" in out["answer"] and out["search"] in ("hybrid", "keyword-only")
    assert out["result"]["status"] == "answered" and "rows" not in out["result"]
    # the plan writer saw the digest, the worked plans and the search hits; the answer writer the rows only
    first = stub.calls[0][-1]["content"]
    assert "CatalyticTest -USES_CATALYST-> CatalystSample" in first and "Worked plans" in first
    assert stub.calls[1][0]["content"] == A.ANSWER_SYSTEM and len(_result_of(stub.calls[1][-1]["content"])["rows"]) <= A.ROWS_SENT


def test_a_broken_plan_is_revised_with_the_explain_feedback(tk):
    broken = {**PLAN, "steps": [{**PLAN["steps"][0], "edge": "USES_CATALYTS"}] + PLAN["steps"][1:]}
    stub = Stub(_block(broken), _block(PLAN), answer_from_rows)
    out = A.ask(str(GRAPH), QUESTION, stub, toolkit=tk)
    assert [a["status"] for a in out["attempts"]][-1] == "answered" and len(out["attempts"]) == 2
    fb = out["attempts"][0]["feedback"]
    assert "USES_CATALYTS" in fb and "USES_CATALYST" in fb.replace("USES_CATALYTS", "")     # explain's did_you_mean
    revise = stub.calls[1][-1]["content"]
    assert "scale graph explain" in revise and fb in revise
    assert out["model_calls"] == 3 and out["check"]["passes"]


NOTHING = {"match": {"label": "Catalyst", "as": "c", "where": [{"prop": "name", "op": "contains", "value": "unobtainium"}]},
           "return": ["c.name"]}


def test_no_matching_record_is_an_absence_that_says_what_was_searched(tk):
    stub = Stub(_block(NOTHING), _block(NOTHING))      # the same plan again: the empty result stands
    out = A.ask(str(GRAPH), "Which unobtainium catalysts were tested?", stub, toolkit=tk, max_revisions=2)
    assert out["answer_kind"] == "absence" and out["model_calls"] == 2          # no answer-writing call
    assert out["attempts"][-1].get("kept") and out["result"]["status"] == "no_matching_record"
    assert "Not found by these routes" in out["answer"] and out["check"]["passes"], out["check"]
    assert '"value": "unobtainium"' in out["answer"] and f"search: {out['search']}" in out["answer"]
    assert not re.search(r"typical|usually|generally", out["answer"], re.I)


def test_model_calls_are_bounded(tk):
    bad = "I cannot write a plan."
    for revisions in (0, 1, 2):
        stub = Stub(*([bad] * (revisions + 1)))
        out = A.ask(str(GRAPH), QUESTION, stub, toolkit=tk, max_revisions=revisions)
        assert out["answer_kind"] == "unanswered" and out["model_calls"] == revisions + 1
    # the worst case: every revision used, then an answer that fails its check and one repair
    wrong = _block({"lead": "An answer.", "claims": [{"kind": "value", "record": "ex:nope", "path": "temperature",
                                                      "value": {"value": 1}, "cite": "auto"}]})
    stub = Stub(_block({**NOTHING, "limit": 5}), _block({**NOTHING, "limit": 6}), _block(PLAN), wrong, wrong)
    out = A.ask(str(GRAPH), QUESTION, stub, toolkit=tk, max_revisions=2)
    assert out["model_calls"] == len(stub.calls) == 5 == out["max_model_calls"]
    assert not out["check"]["passes"] and out["answer"].startswith("> The code check of this answer did not pass")


def test_a_non_public_graph_is_refused_before_any_model_call(tmp_path, monkeypatch):
    monkeypatch.delenv("SCALE_EGRESS_POLICY", raising=False)
    monkeypatch.delenv("SCALE_EGRESS_ENDPOINT", raising=False)
    doc = as_project_data(load_doc(DRIVING_FORCE_EXAMPLES / "photo.json"))
    stub = Stub()
    kit = ScaleToolkit(workspace=tmp_path, repo=REPO)
    with pytest.raises(EgressDenied, match="egress denied"):
        A.ask(doc, "Which tests were run?", stub, toolkit=kit)
    assert stub.calls == []
    res = kit.call("ask", {"document": doc, "question": "Which tests were run?"})
    assert "egress denied" in res["error"]


def test_the_code_side_steps_are_deterministic(tk):
    a = A.context(str(GRAPH), QUESTION, tk)
    b = A.context(str(GRAPH), QUESTION, ScaleToolkit(workspace=tk.workspace, repo=REPO))
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    assert a["worked_plans"][0]["from"] == "use-cases/uc1-catalyst-search-by-conditions.yaml"
    assert len(a["worked_plans"]) <= A.WORKED_PLANS and a["search"]["hits"]
    assert a["digest"]["labels"]["CatalyticTest"]["count"] > 0
    assert any(x.startswith("CatalyticTest -USES_CATALYST-> CatalystSample") for x in a["digest"]["links"])


def test_a_question_is_needed_and_the_reply_must_hold_json(tk):
    with pytest.raises(ScaleError, match="ask a question"):
        A.ask(str(GRAPH), " ", Stub(), toolkit=tk)
    assert A.extract_json('Here: {"a": 1} and more') == {"a": 1}
    with pytest.raises(ScaleError):
        A.extract_json("no json")


def test_an_earlier_empty_result_stands_when_a_revision_fails(tk):
    stub = Stub(_block(NOTHING), "no plan this time")
    out = A.ask(str(GRAPH), "Which unobtainium catalysts were tested?", stub, toolkit=tk, max_revisions=1)
    assert [a["status"] for a in out["attempts"]] == ["no_matching_record", "error"]
    assert out["answer_kind"] == "absence" and out["plan"]["match"] == NOTHING["match"]


def test_the_command_says_what_the_default_model_needs(capsys):
    import importlib.util
    if importlib.util.find_spec("anthropic") is not None:
        pytest.skip("the anthropic package is installed: the command would call the model")
    from scale.cli import main
    assert main(["--repo", str(REPO), "ask", str(GRAPH), "Which catalysts were tested?"]) == 2
    assert "pip install anthropic" in capsys.readouterr().err
