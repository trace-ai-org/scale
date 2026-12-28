"""The fixed-call curation driver (tools/curate_lines.py), with a scripted model in place of a real one, over a folder
started from a small PDF made here."""

import io
import json

import pytest

from conftest import REPO
from scale import curate, curate_lines
from scale.build import Builder
from scale.curate_lines import SECTIONS, curate_folder, fences
from test_document_map import grid

pymupdf = pytest.importorskip("pymupdf")

PROSE = "The Cu/ZnO catalyst was tested at 250 °C and 50 bar in a fixed-bed reactor."


@pytest.fixture()
def folder(tmp_path):
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((72, 72), PROSE, fontsize=10)
    p.insert_text((72, 110), "Table 1. Rates over the catalysts.", fontsize=8)
    grid(p, 120, [["Sample", "Conversion (%)", "k (x10-3 s-1)"], ["Cu", "12.5", "4.1"], ["CuZn", "8.1", "2.5"]])
    doc.save(tmp_path / "p.pdf")
    curate.start(tmp_path / "w", pdf=tmp_path / "p.pdf", repo=REPO)
    return tmp_path / "w"


class Scripted:
    """Answers each call by its task: the registry, a section, or a fix of a section."""

    def __init__(self, sid):
        s = self.sid = sid
        self.registry = f"## materials\ncatalyst/cu Catalyst @{s}\n## tests\n" \
                        f"test/t1 CatalyticTest @{s} | name=\"test at 250 °C\"; test_kind=activity\n## claims\n"
        self.sections = {
            "tests": f"test/t1 CatalyticTest @{s} | test_kind=activity\n.conditions.temperature = 250 °C @{s}\n"
                     f"> EXAMINES catalyst/cu @{s}",
            "results": ".conditions.rate_constant = tab1:2:2 s-1",                # no current record: a problem
            "claims": f"claim/c1 Claimm @{s}",                                    # stays wrong: left out
        }
        self.fixes = {"results": "1: USE test/t1\n1+: .conditions.rate_constant = tab1:2:2 s-1",
                      "claims": f"1: claim/c1 Claimm @{s}"}
        self.seen = []

    def __call__(self, messages):
        task = messages[-1]["content"].split("# Your task", 1)[1]
        self.seen.append(messages)
        if "List every record" in task:
            return "```\n" + self.registry + "```"
        for name in SECTIONS:
            if f"Lines of section **{name}**" in task:
                assert "line 1:" in task                                       # the problems, by line
                return "```\n" + self.fixes[name] + "\n```"
        if "Section **characterization**" in task:
            raise RuntimeError("the model gave no text")                    # a failed call
        for name in SECTIONS:
            if f"Section **{name}**" in task:
                return "```\n" + self.sections.get(name, "") + "\n```"
        raise AssertionError(task[:200])


def test_a_source_is_curated_by_registry_sections_and_fixes_and_a_line_that_stays_wrong_is_dropped(folder):
    sid = next(s for p in Builder(folder, REPO).tools.index().order for s in Builder(folder, REPO).tools.index().ids(p)
               if "250" in Builder(folder, REPO).tools.index().get(s))
    model = Scripted(sid)
    summary = curate_folder(folder, model, REPO, workers=2, fix_rounds=2)
    assert summary["written"] and summary["check_errors"] == [], summary
    assert list(summary["left_out"]) == ["claims"] and "Claimm" in summary["left_out"]["claims"][0]
    assert list(summary["failed"]) == ["characterization"] and "no text" in summary["failed"]["characterization"]
    labels = [c["label"] for c in summary["calls"]]
    assert labels[0] == "registry" and "registry.fix1" not in labels and set(SECTIONS) <= set(labels)
    assert {"results.fix1", "claims.fix1", "claims.fix2"} <= set(labels) and "tests.fix1" not in labels
    doc = json.loads(next(folder.glob("*.graph.json")).read_text())
    test = next(n for n in doc["nodes"] if n["id"].endswith("/test/t1"))
    assert test["props"]["conditions"]["rate_constant"]["value"] == 2.5e-3
    assert test["props"]["conditions"]["temperature"]["value"] == 250
    assert not any(n["label"] == "Claim" for n in doc["nodes"])
    cu = next(n for n in doc["nodes"] if n["id"].endswith("/catalyst/cu"))
    assert cu["props"]["name"] == "cu"                                              # a missing name: its id's words
    assert "# dropped: claim/c1 Claimm" in (folder / "work" / "lines" / "claims.lines").read_text()
    assert (folder / "work" / "lines" / "results.lines").read_text().startswith("USE test/t1")
    system, user = model.seen[0][0]["content"], model.seen[0][1]["content"]
    assert f"{sid} {PROSE}" in user and "row 2: CuZn | 8.1 | 2.5" in user           # numbered sentences and rows
    assert "CatalyticTest" in system and "What is not a value" in system
    assert "echem" not in system + user                                             # no one field's wording


def test_the_lines_are_taken_from_a_fenced_block():
    assert fences("Here you are:\n```text\na/b Catalyst\n```\nDone.") == "a/b Catalyst"
    assert fences("a/b Catalyst") == "a/b Catalyst"
    assert fences("``` Lines\na/b Catalyst\n```") == "a/b Catalyst"                  # a fence with a word after it
    assert fences("```\na/b Catalyst") == "a/b Catalyst"                                # a fence never closed


def test_a_number_no_value_cites_is_offered_again_and_a_value_the_checker_reads_as_wrong_goes_back(folder):
    ix = Builder(folder, REPO).tools.index()
    s = next(x for p in ix.order for x in ix.ids(p) if "250" in ix.get(x))
    asked = {}

    def model(messages):
        task = messages[-1]["content"].split("# Your task", 1)[-1]
        if "List every record" in task:
            return f"```\n## tests\ntest/t1 CatalyticTest @{s} | name=\"t1\"; test_kind=activity\n```"
        if "Section **tests**" in task:
            return f"```\nUSE test/t1\n.conditions.temperature = 250 °C @{s}\n```"
        if "Completeness" in task:
            asked["more"] = task
            return f"```\n{s} | test/t1 | conditions | pressure | 50 | bar | -\n{s} | reactor/r1 | conditions | x | 1 | K | -\n```"
        if "Lines of section **more1**" in task:
            asked["fix"] = task
            return "```\n2:\n```"                                             # the flagged value taken out
        return "```\n```"

    def checker(messages):
        lines = messages[-1]["content"].splitlines()
        return "\n".join(f"{ln.split('.')[0]}: WRONG the pressure is of the feed line" for ln in lines if "pressure" in ln) \
            or "none"

    summary = curate_folder(folder, model, REPO, workers=2, checker=checker, more_parts=1)
    assert "not cited: 50" in asked["more"] and "250" not in asked["more"].split("not cited:")[1]
    assert "value check:" in asked["fix"] and "conditions.pressure = 50 bar" in asked["fix"]
    assert summary["value_check"]["values"] == 2 and summary["value_check"]["flagged"] == 1
    assert list(summary["value_check"]["items"]) == ["more1"] and summary["written"], summary
    doc = json.loads(next(folder.glob("*.graph.json")).read_text())
    conditions = next(n for n in doc["nodes"] if n["id"].endswith("/test/t1"))["props"]["conditions"]
    assert set(conditions) == {"temperature"}


def test_a_fix_answer_replaces_drops_and_adds_lines_by_number():
    from scale.curate_lines import splice
    text = "a\nb\nc"
    assert splice(text, "2: B\n3:\n1+: a2") == "a\na2\nB\n# dropped by the fix: c"
    assert splice(text, "USE a/b\n.p = 1 %") == "USE a/b\n.p = 1 %"                  # the section written again
    assert splice(text, "no idea") == text


def test_a_fix_may_change_or_drop_only_the_lines_with_problems():
    from scale.curate_lines import splice
    text = "a/x A @1.1\n.p = 1 V @1.1\n.q = 2 V @1.2\n.r = 3 V @1.3"
    got = splice(text, "2:\n3: .q = 2 V @1.3\n4:\n4+: .s = 4 V @1.4", bad={3})
    assert got.splitlines() == ["a/x A @1.1", ".p = 1 V @1.1", ".q = 2 V @1.3", ".r = 3 V @1.3", ".s = 4 V @1.4"]


def test_completeness_rows_are_placed_by_the_label_of_their_record(folder):
    from scale.curate_lines import rows_to_lines
    from scale.lines import compile_lines
    b = Builder(folder, REPO)
    sid = next(s for p in b.tools.index().order for s in b.tools.index().ids(p) if "250" in b.tools.index().get(s))
    assert not compile_lines(b, f"test/t1 CatalyticTest @{sid} | name=\"t\"\nspecies/co ChemicalSpecies @{sid} | name=\"CO\"", {})
    got = rows_to_lines(b, f"""```
{sid} | test/t1 | temperature | - | 250 | °C | -
{sid} | test/t1 | faradaic_efficiency | fe_co | 50 | bar | species/co
{sid} | test/t1 | pressure_drop | dp | 50 | bar | -
{sid} | test/none | conditions | x | 1 | K | -
```""")
    assert "USE test/t1\n.temperature = 250 °C" in got
    assert ".faradaic_efficiency[fe_co] = 50 bar" in got and "target=species/co" in got
    assert ".conditions.dp = 50 bar" in got or ".result_values[dp]" in got      # a property the label lacks
    assert "# no record test/none" in got


def test_openai_is_told_the_longest_answer_by_the_name_it_takes(monkeypatch):
    sent = []

    def urlopen(req, timeout):
        sent.append(json.loads(req.data))
        return io.BytesIO(b'data: {"choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}]}\n\ndata: [DONE]\n')
    monkeypatch.setattr(curate_lines.urllib.request, "urlopen", urlopen)
    for base in ("https://api.openai.com/v1", "https://eu.api.openai.com/v1", "https://llm.example.edu/v1"):
        assert curate_lines.chat_client(base, "m", None, max_tokens=5)([{"role": "user", "content": "x"}]) == "ok"
    assert [("max_tokens" in b, "max_completion_tokens" in b) for b in sent] == [(False, True), (False, True), (True, False)]
