"""Scientific review of key values (`scale review values --checks/--key/--template`; tools/valuecheck.py).

Fixtures: tools/tests/fixtures/review-quality/ (README there: source, licence, counterexample status). Machine
validation only reads a value against its own record's quotes; a value and quote copied together from the wrong table
column pass it. Only a person's check of the original makes a value `reviewed`."""

import csv
import json
import subprocess
import sys
import unicodedata

from conftest import REPO
from scale import valuecheck as vc
from scale.util import load_doc

FX = REPO / "tools" / "tests" / "fixtures" / "review-quality"
CLEAN = FX / "uq.clean.graph.json"
SLIP = FX / "uq.digit-slip.counterexample.json"
WRONG = FX / "uq.wrong-column.counterexample.json"
CHECKS = FX / "checks.correct.json"
CELLS = FX / "published-cells.csv"
MACE_FT = ("ex:pub/uq/10.1038-s41524-026-02051-8/mace-alkaline", "results.na_adsorbed_o2_finetuned")


def _cli(*args):
    run = subprocess.run([sys.executable, "-m", "scale.cli", "review", "values", *map(str, args)],
                         capture_output=True, text=True)
    return run


def _report(graph, *args):
    run = _cli(graph, "--format", "json", *args)
    return run.returncode, json.loads(run.stdout)


def _checks():
    return json.loads(CHECKS.read_text(encoding="utf-8"))["checks"]


def _write(tmp_path, entries, name="checks.json"):
    p = tmp_path / name
    p.write_text(json.dumps({"checks": entries}), encoding="utf-8")
    return p


def _status(sci, key=MACE_FT):
    return next(r for r in sci["rows"] if (r["record"], r["path"]) == key)


def _mace_ft_entry(read_value="1.40", **over):
    e = next(c for c in _checks() if (c["record"], c["path"]) == MACE_FT)
    return {**e, "read_value": read_value, **over}


# (a) clean control
def test_clean_control_strict_exit_0_and_every_key_value_reviewed():
    code, rep = _report(CLEAN, "--key", "results.*", "--checks", CHECKS, "--strict")
    sci = rep["scientific_review"]
    assert code == 0
    assert rep["counts"]["flag"] == 0
    assert sci["key_values"] == 18 and sci["counts"] == {"reviewed": 18, "held": 0, "rejected": 0}
    assert all(r["scientific_review"] == "reviewed" and r["machine_validation"] == "ok" for r in sci["rows"])
    assert sci["unmatched_checks"] == []


def test_clean_control_without_checks_is_ok_by_machine_but_every_key_value_held():
    code, rep = _report(CLEAN, "--key", "results.*", "--strict")
    assert rep["counts"]["flag"] == 0
    assert rep["scientific_review"]["counts"] == {"reviewed": 0, "held": 18, "rejected": 0}
    assert code == 1


# (b) digit slip still flags
def test_digit_slip_still_flagged_strict_exit_1_value_vs_evidence():
    code, rep = _report(SLIP, "--strict")
    assert code == 1
    assert rep["counts"]["flag"] == 1 and rep["checks_failed"]["value_vs_evidence"] == 1
    flagged = [r for r in rep["rows"] if r["outcome"] == "flag"]
    assert len(flagged) == 1 and flagged[0]["value"] == 14 and "value_vs_evidence" in flagged[0]["checks_failed"]


def test_digit_slip_with_scientific_review_is_held_by_the_machine_flag_even_with_a_correct_check():
    code, rep = _report(SLIP, "--key", "results.*", "--checks", CHECKS, "--strict")
    row = _status(rep["scientific_review"])
    assert code == 1 and row["machine_validation"] == "flag" and row["scientific_review"] == "held"
    assert "fix the record first" in row["why"]


# (c) wrong column
def test_wrong_column_passes_machine_validation_but_is_held_without_checks():
    code, rep = _report(WRONG, "--key", "results.*", "--strict")
    row = _status(rep["scientific_review"])
    assert rep["counts"] == {"ok": 18, "flag": 0, "unverifiable": 0}
    assert row["machine_validation"] == "ok" and row["scientific_review"] == "held" and row["value"] == 0.5
    assert code == 1


def test_wrong_column_is_rejected_by_a_reviewer_reading_1_40_for_mace_ft(tmp_path):
    checks = _write(tmp_path, [_mace_ft_entry("1.40")])
    code, rep = _report(WRONG, "--key", "results.*", "--checks", checks, "--strict")
    row = _status(rep["scientific_review"])
    assert row["machine_validation"] == "ok" and row["scientific_review"] == "rejected"
    assert "1.40" in row["why"] and "0.5" in row["why"]
    assert code == 1


def test_wrong_column_is_never_reviewed_until_the_record_holds_1_40(tmp_path):
    # the full set of independent checks read from the original: only the wrong-column record disagrees
    code, rep = _report(WRONG, "--key", "results.*", "--checks", CHECKS, "--strict")
    sci = rep["scientific_review"]
    assert code == 1 and sci["counts"] == {"reviewed": 17, "held": 0, "rejected": 1}
    assert _status(sci)["scientific_review"] == "rejected"
    # the same check agrees with the record only once it holds 1.40 (the clean graph)
    code, rep = _report(CLEAN, "--key", "results.*", "--checks", CHECKS, "--strict")
    assert code == 0 and _status(rep["scientific_review"])["scientific_review"] == "reviewed"


# (d) the published-cells oracle
def _mismatches(graph):
    doc = load_doc(graph)
    cells = list(csv.DictReader(CELLS.open(encoding="utf-8")))
    assert len(cells) == 4
    out = []
    for c in cells:
        node = next(n for n in doc["nodes"] if n["id"].endswith("/" + c["record_suffix"]))
        v = node["props"]["results"][c["property"]]
        if not vc._close(float(c["printed"]), float(v["value"])) or unicodedata.normalize("NFKC", v["unit"]) != unicodedata.normalize("NFKC", c["unit"]):
            out.append((c["record_suffix"], c["property"]))
    return out


def test_published_cells_oracle_one_mismatch_for_wrong_column_none_for_clean():
    assert _mismatches(CLEAN) == []
    assert _mismatches(WRONG) == [("mace-alkaline", "na_adsorbed_o2_finetuned")]


# (e) incomplete checks and agent reviewers stay held
def test_incomplete_check_stays_held(tmp_path):
    for field in ("row", "column", "basis", "read_value", "reviewer", "checked_on"):
        checks = _write(tmp_path, [_mace_ft_entry(**{field: ""})], f"c-{field}.json")
        code, rep = _report(CLEAN, "--key", "results.*", "--checks", checks, "--strict")
        row = _status(rep["scientific_review"])
        assert row["scientific_review"] == "held" and field in row["why"], field
        assert code == 1


def test_missing_field_key_stays_held(tmp_path):
    e = _mace_ft_entry("1.40")
    del e["basis"]
    code, rep = _report(CLEAN, "--key", "results.*", "--checks", _write(tmp_path, [e]))
    assert _status(rep["scientific_review"])["scientific_review"] == "held"


def test_agent_named_reviewer_stays_held(tmp_path):
    for name in ("claude[bot]", "Claude", "GPT-5", "review agent", "scale-agents bot"):
        checks = _write(tmp_path, [_mace_ft_entry("1.40", reviewer=name)])
        code, rep = _report(CLEAN, "--key", "results.*", "--checks", checks, "--strict")
        row = _status(rep["scientific_review"])
        assert row["scientific_review"] == "held" and "not a person" in row["why"], name
        assert code == 1


def test_a_range_or_two_checks_for_one_value_stay_held(tmp_path):
    code, rep = _report(CLEAN, "--key", "results.*", "--checks", _write(tmp_path, [_mace_ft_entry("1.3-1.5")]))
    assert _status(rep["scientific_review"])["scientific_review"] == "held"
    code, rep = _report(CLEAN, "--key", "results.*",
                        "--checks", _write(tmp_path, [_mace_ft_entry("1.40"), _mace_ft_entry("1.40")]))
    assert _status(rep["scientific_review"])["scientific_review"] == "held"


# (f) machine validation and scientific review are separate fields
def test_machine_validation_and_scientific_review_are_separate_fields():
    _, rep = _report(WRONG, "--key", "results.*")
    assert "counts" in rep and "scientific_review" in rep
    for r in rep["scientific_review"]["rows"]:
        assert {"machine_validation", "scientific_review"} <= set(r)
        assert r["machine_validation"] in ("ok", "flag", "unverifiable")
        assert r["scientific_review"] in ("reviewed", "held", "rejected")
    row = _status(rep["scientific_review"])
    assert (row["machine_validation"], row["scientific_review"]) == ("ok", "held")
    md = _cli(WRONG, "--key", "results.*", "--format", "markdown").stdout
    assert "# Scientific review (separate from machine validation)" in md


def test_without_the_options_nothing_changes_and_the_wrong_column_passes():
    run = _cli(WRONG, "--format", "json", "--strict")
    assert run.returncode == 0
    assert "scientific_review" not in json.loads(run.stdout)


def test_key_pattern_limits_the_values_and_template_is_blank(tmp_path):
    tpl = tmp_path / "t.json"
    code, rep = _report(CLEAN, "--key", "results.na_adsorbed_o2_f*", "--template", tpl)
    assert rep["scientific_review"]["key_values"] == 2 and code == 0
    entries = json.loads(tpl.read_text(encoding="utf-8"))["checks"]
    assert len(entries) == 2
    assert all(e[f] == "" for e in entries for f in ("reviewer", "checked_on", "row", "column", "basis", "read_value"))
    # a blank template never reviews anything
    _, rep = _report(CLEAN, "--key", "results.na_adsorbed_o2_f*", "--checks", tpl, "--strict")
    assert rep["scientific_review"]["counts"] == {"reviewed": 0, "held": 2, "rejected": 0}


def test_the_counterexamples_are_not_ingestible_graph_files():
    assert not SLIP.name.endswith(".graph.json") and not WRONG.name.endswith(".graph.json")
    assert "COUNTEREXAMPLE" in (FX / "README.md").read_text(encoding="utf-8")
