"""The automated re-reading of an upgraded curation (skills/upgrade-curation/scripts/reread.py): the checks code makes
on each value a model proposes, which hold without a model or an endpoint."""

import importlib.util
import subprocess
import sys

from conftest import REPO

SCRIPT = REPO / "skills/upgrade-curation/scripts/reread.py"
_spec = importlib.util.spec_from_file_location("reread", SCRIPT)
reread = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(reread)

DIMLESS = "list[value] [quantity fraction [dimensionless]] - The share of each reactant fed that the current consumes"


def test_a_dimensionless_property_refuses_a_unit_that_is_not_a_fraction():
    assert reread.unit_refusal(DIMLESS, "reactant_utilization", "stoic", "36 stoic at 0.2 A/cm2")
    assert reread.unit_refusal(DIMLESS, "reactant_utilization", "mol/s", "")
    for unit in ("%", "1", "", "fraction", "dimensionless"):
        assert reread.unit_refusal(DIMLESS, "reactant_utilization", unit, "a utilization of 70 %") is None


def test_a_stoichiometric_ratio_is_never_a_utilization():
    why = reread.unit_refusal("", "reactant_utilization", "%", "H2/O2 stoic of 50/50")
    assert why and "stoichiometric" in why
    assert reread.unit_refusal("", "stoichiometric_ratio", "1", "H2/O2 stoic of 1.5/2") is None


def test_a_p_prefixed_unit_goes_to_the_page_image():
    why = reread.unit_refusal("", "result_values", "pF/cm2", "about 20 pF /cm 2 as predicted")
    assert why and "prefix p" in why and "page-image" in why
    for unit in ("uF/cm2", "µF/cm2", "ppm", "psi", "Pa"):
        assert reread.unit_refusal("", "result_values", unit, "") is None


def test_an_answer_is_read_from_a_fenced_or_bare_json_object():
    assert reread.parse_json('```json\n{"ops": []}\n```') == {"ops": []}
    assert reread.parse_json('Here: {"ops": [{"op": "set_kind"}]} done') == {"ops": [{"op": "set_kind"}]}


def test_a_locator_gives_its_page():
    assert reread.page_of("p. 5, Table 2") == "5"
    assert reread.page_of("pp. S3, Fig. S2") == "S3"
    assert reread.page_of("Figure 3") is None


def test_a_locator_in_journal_page_numbers_goes_to_the_page_that_prints_its_table():
    pages = {"1": "Title and abstract", "7": "text\nTable 1. Faradaic efficiencies\nrow", "8": "Table 2. Cells"}
    assert reread.page_of("p. 2931, Table 1, row 1", pages) == "7"
    assert reread.page_of("p. 2932, Table 2", pages) == "8"
    assert reread.page_of("[page 7]", pages) == "7"
    assert reread.page_of("p. 2931", pages) == "2931"


def test_the_script_needs_an_endpoint_and_both_models():
    r = subprocess.run([sys.executable, str(SCRIPT), "--help"], capture_output=True, text=True)
    assert r.returncode == 0
    for opt in ("--api-base-url", "--model", "--checker", "--api-key-name", "--reuse-ops"):
        assert opt in r.stdout
    r = subprocess.run([sys.executable, str(SCRIPT), "x", "--upgraded", "u.json", "--report", "r.json"],
                       capture_output=True, text=True)
    assert r.returncode != 0 and "--api-base-url" in r.stderr
