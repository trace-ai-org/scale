"""The review sheet's flags for slips the value-to-evidence checks let through (tools/valuecheck.py): a range whose
bounds or signs differ from its text, a composition recorded as a range, a power of ten with the wrong exponent, one
property's units differing only by a normalization basis, and a potential of the minority sign. Each is a flag for a
person, never a change to the record; each has a counterexample that must not flag."""

import copy

import pytest

from scale import valuecheck as vc


def _ev(quote: str) -> list[dict]:
    return [{"source": "ex:t/source/s", "locator": "p. 2", "kind": "text", "quote": quote}]


def _range(lower, upper, unit, as_reported=None, quote=None) -> dict:
    v = {"status": "present", "lower": lower, "upper": upper, "unit": unit}
    if as_reported:
        v["as_reported"] = as_reported
    return vc.check_value(v, _ev(quote or as_reported or ""))


def _doc(*records: tuple[str, dict]) -> dict:
    return {"graph": {"title": "t"}, "links": [],
            "nodes": [{"id": f"ex:t/test/{i}", "label": label, "props": {"name": f"run {i}", **props}}
                      for i, (label, props) in enumerate(records)]}


# 1. a range whose bounds or signs differ from its quote -----------------------------------------------------------

@pytest.mark.parametrize("printed", ["−20 to −10 °C", "-20 to -10 °C", "–20 to –10 °C", "−20–−10 °C", "−20 – −10 °C"])
@pytest.mark.parametrize("bounds", [(-10, 20), (10, 20)])
def test_a_range_that_lost_its_signs_is_flagged(printed, bounds):
    res = _range(*bounds, "°C", as_reported=printed)
    assert res["outcome"] == "flag" and res["checks_failed"] == ["range_vs_printed"], (printed, bounds, res)
    assert "signs" in res["problems"][0]


@pytest.mark.parametrize("printed", ["−20 to −10 °C", "-20 to -10 °C", "–20 to –10 °C", "−20–−10 °C"])
def test_a_range_with_its_signs_is_backed(printed):
    assert _range(-20, -10, "°C", as_reported=printed)["outcome"] == "ok"


def test_a_range_that_is_not_the_printed_one_is_flagged_but_one_assembled_from_printed_bounds_is_not():
    wrong = _range(250, 270, "°C", as_reported="250–260 °C")
    assert wrong["checks_failed"] == ["range_vs_printed"]
    assert _range(250, 260, "°C", as_reported="250–260 °C")["outcome"] == "ok"
    both = _range(320, 420, "°C", as_reported="Highest temperature 410-420°; Lowest temperature 320-370°")
    assert both["outcome"] == "ok"          # each bound is printed: a span the curator assembled, not a slip
    assert _range(0.005, 0.006, "cm2/s", as_reported="D = 0.5-0.6 × 10-2 cm2/sec")["outcome"] == "ok"
    assert _range(20000, 40000, "1/h", as_reported="20,000-40,000")["outcome"] == "ok"
    assert _range(8, 10, "drops", as_reported="8--10 drops")["outcome"] == "ok"           # OCR's "--" for a dash


def test_a_range_in_quotes_only_is_flagged_for_its_signs_and_otherwise_left_to_a_person():
    signs = _range(-10, 20, "°C", quote="the bed was cooled to between −20 and −10 °C")
    assert signs["checks_failed"] == ["range_vs_printed"]
    elsewhere = _range(5, 9, "h", quote="runs of 5 h and 9 h")
    assert elsewhere["outcome"] == "ok"                       # both bounds printed
    unprinted = _range(5, 9, "h", quote="several runs")
    assert unprinted["outcome"] == "unverifiable" and "by hand" in unprinted["notes"][0]


# 2. a two-part composition recorded as a range ---------------------------------------------------------------------

@pytest.mark.parametrize("lower,upper,unit,printed", [
    (8, 92, "%", "a feed of Ar/CO2 92–8 % v/v"),
    (1, 3, "1", "H2:N2 = 3:1"),
    (20, 80, "wt%", "an 80/20 wt% blend of the oxides"),
    (25, 75, "%", "H2/CO2 75-25"),
])
def test_a_composition_recorded_as_a_range_is_flagged(lower, upper, unit, printed):
    res = _range(lower, upper, unit, as_reported=printed)
    assert res["outcome"] == "flag" and res["checks_failed"] == ["range_is_composition"], (printed, res)


@pytest.mark.parametrize("lower,upper,unit,printed", [
    (25, 28, "wt%", "a Cu loading of 25–28 wt%"),           # a loading range
    (20, 80, "°C", "cooled 80–20 °C over 2 h"),              # a cooling ramp: parts sum to 100, larger first
    (40, 60, "%", "conversions of 40–60 %"),                 # sums to 100, no composition named
    (370, 550, "°C", "370 / 550 (Table V)"),                 # two temperatures: a composition has no such unit
])
def test_a_genuine_range_is_not_a_composition(lower, upper, unit, printed):
    res = _range(lower, upper, unit, as_reported=printed)
    assert "range_is_composition" not in res["checks_failed"], (printed, res)


# 3. a power of ten with the wrong exponent -------------------------------------------------------------------------

@pytest.mark.parametrize("value,printed", [
    (4.95e-5, "K = 4.95 × 10^5"), (4.95e-5, "K = 4.95 × 10⁵"), (4.95e5, "K = 4.95 × 10-5"), (4.95e5, "K = 4.95E-5"),
    (4.95e5, "K = 4.95 × 10⁻⁵"), (3.1e12, "D = 3.1 × 10^-12 m2/s"), (3.1e-11, "D = 3.1 × 10^-12 m2/s"),
    (4.95, "K = 4.95 × 10⁻⁵"),                                # the exponent lost: the mantissa alone was recorded
    (-4.95e-5, "K = 4.95 × 10⁻⁵"),                            # the whole signed value, not the magnitude
])
def test_a_value_with_a_printed_mantissa_but_not_its_exponent_is_flagged(value, printed):
    for v in ({"status": "present", "value": value, "unit": "1", "as_reported": printed.split("= ")[1]},
              {"status": "present", "value": value, "unit": "1"}):
        res = vc.check_value(v, _ev(printed))
        assert res["outcome"] == "flag" and "exponent_vs_printed" in res["checks_failed"], (value, printed, res)


@pytest.mark.parametrize("value,printed", [
    (4.95e-5, "K = 4.95 × 10⁻⁵"), (4.95e-5, "K = 4.95E-5"), (4.95e-5, "K = 4.95e-5"), (4.95e5, "K = 4.95 × 10^5"),
    (3.1e-12, "D = 3.1 × 10^-12 m2/s"), (3.1e-12, "D = 3.1 × 10^(−12) m2/s"), (-4.95e-5, "K = −4.95 × 10⁻⁵"),
    (4.95e-5, "Kp [× 10⁻⁵] | 4.95 | 3.20"),                    # a column header scales the printed number
    (4.95, "4.95 g of the oxide gave K = 4.95 × 10⁻⁵"),       # the mantissa is also printed on its own
])
def test_a_whole_printed_power_of_ten_is_backed(value, printed):
    res = vc.check_value({"status": "present", "value": value, "unit": "1"}, _ev(printed))
    assert res["outcome"] == "ok", (value, printed, res)


# 4. units that differ only by a normalization basis ---------------------------------------------------------------

@pytest.mark.parametrize("u1,u2", [("mol g_cat⁻¹ h⁻¹", "mol g_metal⁻¹ h⁻¹"), ("mA cm⁻²_geo", "mA cm⁻²_ECSA"),
                                   ("mol g^-1 h^-1", "mol gcat^-1 h^-1"), ("kmol/(h kg catalyst)", "kmol/(h kg Cu)")])
def test_units_differing_only_by_basis_are_flagged_and_kept(u1, u2):
    doc = _doc(*[("CatalyticTest", {"evidence": _ev(f"rate {x}"), "rate": {"status": "present", "value": x, "unit": u}})
                 for x, u in ((1.5, u1), (2.5, u1), (3.5, u2))])
    before = copy.deepcopy(doc)
    res = vc.check_document(doc)
    assert res["checks_failed"]["unit_basis_differs"] == 3 and all(r["outcome"] == "flag" for r in res["rows"])
    assert doc == before and {r["unit"] for r in res["rows"]} == {u1, u2}       # a flag, never a change
    assert u2 in res["rows"][0]["problems"][0]


@pytest.mark.parametrize("u1,u2,props", [
    ("mol g_cat⁻¹ h⁻¹", "mol g_cat⁻¹ h⁻¹", ("rate", "rate")),           # one unit
    ("mol g_cat⁻¹ h⁻¹", "mol g_metal⁻¹ h⁻¹", ("rate", "mass_rate")),   # two properties
    ("mA/cm2", "A/cm2", ("current_density", "current_density")),        # another unit, not another basis
])
def test_one_basis_or_two_properties_is_no_flag(u1, u2, props):
    doc = _doc(*[("CatalyticTest", {"evidence": _ev(f"rate {x}"), p: {"status": "present", "value": x, "unit": u}})
                 for x, u, p in ((1.5, u1, props[0]), (3.5, u2, props[1]))])
    assert vc.check_document(doc)["checks_failed"]["unit_basis_differs"] == 0


# 5. a potential of the minority sign -------------------------------------------------------------------------------

def _tests(potentials, quote="CO2 was reduced at −0.5, −0.7 and −0.9 V vs RHE", scales=None):
    return _doc(*[("CatalyticTest", {"evidence": _ev(quote), "reference_scale": (scales or ["rhe"] * 9)[i],
                                     "electrode_potential": {"status": "present", "value": x, "unit": "V"}})
                  for i, x in enumerate(potentials)])


def test_a_potential_of_the_minority_sign_printed_with_the_other_elsewhere_is_flagged():
    doc = _tests([-0.5, -0.7, -0.9, 0.7])
    before = copy.deepcopy(doc)
    res = vc.check_document(doc)
    flagged = [r for r in res["rows"] if "potential_sign_outlier" in r["checks_failed"]]
    assert [r["value"] for r in flagged] == [0.7] and "check the sign" in flagged[0]["problems"][-1]
    assert doc == before


@pytest.mark.parametrize("potentials,quote,scales", [
    ([-0.5, -0.7, -0.9, 0.3], None, None),                                # 0.3 is printed with no minus anywhere
    ([-0.5, -0.7, 0.5, 0.7], None, None),                                 # half and half: no outlier
    ([-0.5, -0.9, 0.7], "at −0.5, −0.7 and −0.9 V", None),                # three, a third of them positive
    ([-0.5, -0.7, -0.9, 0.7], None, ["rhe", "rhe", "rhe", "she"]),        # another scale: compared apart
])
def test_a_potential_sign_with_no_contrary_print_or_no_clear_majority_is_no_flag(potentials, quote, scales):
    res = vc.check_document(_tests(potentials, quote or "CO2 was reduced at −0.5, −0.7 and −0.9 V vs RHE", scales))
    assert res["checks_failed"]["potential_sign_outlier"] == 0


# the sheet --------------------------------------------------------------------------------------------------------

def test_the_sheet_names_each_flag_with_its_reason_and_shows_a_range():
    doc = _doc(("CatalyticTest", {"evidence": _ev("cooled to −20 to −10 °C"),
                                  "temperature": {"status": "present", "lower": -10, "upper": 20, "unit": "°C",
                                                  "as_reported": "−20 to −10 °C"}}))
    res = vc.check_document(doc)
    sheet = vc.review_sheet(res)
    assert res["counts"]["flag"] == 1 and res["checks_failed"]["range_vs_printed"] == 1
    assert f"`range_vs_printed` (1): {vc.REASONS['range_vs_printed']}" in sheet
    assert "-10 to 20 °C" in sheet and set(vc.REASONS) == set(vc.CHECKS)
    assert vc.scientific_review(res)["key_values"] == 0          # a range is not a key value of the scientific review
