"""Intent-guided retrieval (docs/answering.md, "Retrieval and reconciliation"): routes reconciled by code, what only
one route found, whether an answer may be read as complete; and the pattern library."""

import pytest
from test_query_reasoning import doc, spec  # noqa: F401  (fixtures)

from scale import answering, pgraph_query
from scale.util import ScaleError

HAS_CU = {"name": "cu", "key": "c", "plan": {"match": {"label": "Catalyst", "as": "c"}, "steps": [
    {"from": "c", "edge": "HAS_COMPONENT", "as": "x", "where": [{"prop": "id", "op": "eq", "value": "ex:r/species/cu"}]}]}}
HAS_ZNO = {"name": "zno", "key": "c", "plan": {"match": {"label": "Catalyst", "as": "c"}, "steps": [
    {"from": "c", "edge": "HAS_COMPONENT", "as": "x", "where": [{"prop": "id", "op": "eq", "value": "ex:r/species/zno"}]}]}}


def ids(res):
    return [r["id"] for r in res["records"]]


def test_routes_are_combined_by_code_with_provenance(doc, spec):  # noqa: F811
    res = answering.retrieve(doc, spec, [HAS_CU, HAS_ZNO])
    assert ids(res) == ["ex:r/catalyst/cu", "ex:r/catalyst/cu-zno", "ex:r/catalyst/zno"]
    assert {r["id"]: r["found_by"] for r in res["records"]}["ex:r/catalyst/cu-zno"] == ["cu", "zno"]
    assert res["only_found_by"] == {"cu": ["ex:r/catalyst/cu"], "zno": ["ex:r/catalyst/zno"]}
    assert res["disagreements"] == []                       # two requirements, not one route checking another
    both = answering.retrieve(doc, spec, [HAS_CU, HAS_ZNO], {"intersection": ["cu", "zno"]})
    assert ids(both) == ["ex:r/catalyst/cu-zno"]
    only_cu = answering.retrieve(doc, spec, [HAS_CU, HAS_ZNO], {"difference": ["cu", "zno"]})
    assert ids(only_cu) == ["ex:r/catalyst/cu"]
    with pytest.raises(ScaleError, match="not a route"):
        answering.retrieve(doc, spec, [HAS_CU], "nope")


def test_completeness_says_why_an_answer_is_not_exhaustive(doc, spec):  # noqa: F811
    one = answering.retrieve(doc, spec, [HAS_CU])
    assert not one["completeness"]["exhaustive_for_these_routes"]
    assert one["completeness"]["absence_wording"] == "not found by these routes (not shown absent)"
    same = {**HAS_CU, "name": "cu2", "checks": "cu",
            "plan": {**HAS_CU["plan"], "steps": [{**HAS_CU["plan"]["steps"][0], "to": "ChemicalSpecies"}]}}
    agree = answering.retrieve(doc, spec, [HAS_CU, same])
    assert agree["completeness"] == {"routes_complete": True, "exhaustive_for_these_routes": True, "why_not": [],
                                     "absence_wording": "none recorded in this graph"}
    lookup = answering.retrieve(doc, spec, [HAS_CU], intent={"completeness": "exact_lookup"})
    assert lookup["completeness"]["exhaustive_for_these_routes"]          # one complete plan suffices for a lookup
    cut = {**same, "plan": {**same["plan"], "limit": 1}}
    res = answering.retrieve(doc, spec, [HAS_CU, cut])
    assert any("limit kept 1 of 2" in w for w in res["completeness"]["why_not"])


def test_a_search_route_finds_records_through_their_quotes(doc, spec):  # noqa: F811
    def search(q, k, mode, before):
        return {"hits": [{"record": "ex:r/sample/s3/has_formulation/ex:r/catalyst/cu", "source": "S", "locator": "p. 2",
                          "also": [{"record": "ex:r/catalyst/zno"}]}], "access": {"level": "public"}}
    res = answering.retrieve(doc, spec, [HAS_CU, {"name": "s", "label": "Catalyst", "checks": "cu",
                                                  "search": {"query": "copper", "k": 1}}], search=search)
    s_found = [r["id"] for r in res["records"] if "s" in r["found_by"]]
    assert s_found == ["ex:r/catalyst/cu", "ex:r/catalyst/zno"]           # a link's ends of the label, and also
    assert any("k=1" in w for w in res["completeness"]["why_not"])
    no_plan = answering.retrieve(doc, spec, [{"name": "s", "label": "Catalyst", "search": {"query": "x", "k": 5}}], search=search)
    assert any("no structured plan" in w for w in no_plan["completeness"]["why_not"])


def test_the_intent_is_checked_against_the_routes(doc, spec):  # noqa: F811
    res = answering.retrieve(doc, spec, [HAS_CU], intent={"answer_kind": "absence", "grain": "source"})
    assert any("at least two routes" in c for c in res["intent_checks"])
    assert any("grain is source" in c for c in res["intent_checks"])
    with pytest.raises(ScaleError, match="answer_kind is one of"):
        answering.retrieve(doc, spec, [HAS_CU], intent={"answer_kind": "guess"})


def test_a_route_states_a_key_its_plan_binds(doc, spec):  # noqa: F811
    with pytest.raises(ScaleError, match="key 'y' is not a variable"):
        answering.retrieve(doc, spec, [{**HAS_CU, "key": "y"}])
    grouped = {"name": "g", "key": "x", "plan": {**HAS_CU["plan"], "group_by": ["x"]}}
    assert ids(answering.retrieve(doc, spec, [grouped])) == ["ex:r/species/cu"]


def test_patterns_compile_to_plans_that_run(doc, spec):  # noqa: F811
    assert {p["name"] for p in answering.pattern()["patterns"]} >= {"tests_with_components", "reachable", "without"}
    plan = answering.pattern("tests_with_components", {"all_of": ["ex:r/species/cu"], "none_of": ["ex:r/species/zno"]})["plan"]
    res = pgraph_query.run(doc, spec, plan)
    assert sorted(r["bound"]["test"] for r in res["rows"]) == ["ex:r/test/t3"]
    reach = answering.pattern("reachable", {"start": "ex:r/unit/feed", "edge": "FEEDS_INTO"})["plan"]
    assert len(pgraph_query.run(doc, spec, reach)["rows"]) == 4
    with pytest.raises(ScaleError, match="needs start"):
        answering.pattern("reachable", {"edge": "FEEDS_INTO"})
    with pytest.raises(ScaleError, match="no pattern"):
        answering.pattern("nope")


# ------------------------------------------------------------------------------------------ review findings (milestones 1-3)
def test_a_disagreement_is_measured_before_any_set_operation(doc, spec):  # noqa: F811
    narrow = {"name": "narrow", "key": "c", "plan": {"match": {"label": "Catalyst", "as": "c",
              "where": [{"prop": "name", "op": "eq", "value": "cu"}]}}}
    wide = {**HAS_CU, "name": "wide", "checks": "narrow"}
    res = answering.retrieve(doc, spec, [narrow, wide], {"intersection": ["narrow", "wide"]})
    assert ids(res) == ["ex:r/catalyst/cu"]
    assert res["disagreements"][0]["only_checked_by"] == ["ex:r/catalyst/cu-zno"]
    assert not res["completeness"]["exhaustive_for_these_routes"]


def test_completeness_reads_exclusions_paths_and_text_saturation(doc, spec):  # noqa: F811
    hot = {"name": "hot", "key": "t", "plan": {"match": {"label": "CatalyticTest", "as": "t"},
           "where": [{"var": "t", "prop": "temperature", "op": "ge", "value": 280, "unit": "°C"}]}}
    res = answering.retrieve(doc, spec, [hot, {**hot, "name": "hot2", "checks": "hot"}])
    assert not res["completeness"]["routes_complete"]
    assert any("incompatible_unit" in w for w in res["completeness"]["why_not"])       # 530 K was not compared
    path = {"name": "p", "key": "reached", "plan": answering.pattern("reachable", {"start": "ex:r/unit/feed", "edge": "FEEDS_INTO",
                                                                             "max": 1})["plan"]}
    res = answering.retrieve(doc, spec, [path, {**path, "name": "p2", "checks": "p"}])
    assert any("max hops" in w for w in res["completeness"]["why_not"])
    nothing = answering.retrieve(doc, spec, [HAS_CU, {"name": "s", "label": "Catalyst", "checks": "cu",
                                                       "search": {"query": "x", "k": 5}}],
                                 search=lambda *a: {"hits": []})
    assert any("found no quote" in w for w in nothing["completeness"]["why_not"])


def test_result_entries_are_records_of_their_own(doc, spec):  # noqa: F811
    route = {"name": "e", "key": "v", "plan": {"match": {"label": "CatalyticTest", "as": "t"},
             "steps": [{"from": "t", "entries": "temperature", "as": "v"}]}}
    res = answering.retrieve(doc, spec, [route], intent={"grain": "result_entry", "completeness": "exact_lookup"})
    assert res["count"] == 3 and all("#" in r["id"] and r["label"] == "result entry" for r in res["records"])


def test_records_come_in_pages_and_access_is_the_least_open(doc, spec):  # noqa: F811
    first = answering.retrieve(doc, spec, [HAS_CU, HAS_ZNO], page_size=2)
    assert len(first["records"]) == 2 and first["page"]["next"] == {"offset": 2, "page_size": 2}
    assert ids(answering.retrieve(doc, spec, [HAS_CU, HAS_ZNO], offset=2, page_size=2)) == ["ex:r/catalyst/zno"]
    assert first["access"]["level"] == "institution"           # the fixture states no stewardship: fails closed
    assert answering._least_open(["public", "consortium"]) == "consortium"
    assert answering._least_open(["public", "unknown"]) == "institution"


def test_a_duplicate_quote_keeps_each_records_own_locator(doc, spec):  # noqa: F811
    def search(q, k, mode, before):
        return {"hits": [{"record": "ex:r/catalyst/cu", "source": "S", "locator": "p. 1",
                          "also": [{"record": "ex:r/catalyst/zno", "locator": "p. 9"}]}]}
    res = answering.retrieve(doc, spec, [{"name": "s", "label": "Catalyst", "search": {"query": "q", "k": 5}}], search=search)
    assert {r["id"]: r["evidence"]["s"] for r in res["records"]} == {"ex:r/catalyst/cu": [["S", "p. 1"]],
                                                                     "ex:r/catalyst/zno": [["S", "p. 9"]]}


def test_all_of_is_held_by_one_catalyst_not_split_across_two(doc, spec):  # noqa: F811
    import copy
    d = copy.deepcopy(doc)                                   # t3 also uses a zno-only sample
    d["nodes"].append({"id": "ex:r/sample/s9", "label": "CatalystSample", "props": {"name": "s9", "sample_kind": "batch"}})
    d["links"] += [{"id": "x/t3-s9", "source": "ex:r/test/t3", "target": "ex:r/sample/s9", "type": "USES_CATALYST", "props": {}},
                   {"id": "x/s9-zno", "source": "ex:r/sample/s9", "target": "ex:r/catalyst/zno", "type": "HAS_FORMULATION", "props": {}}]
    plan = answering.pattern("tests_with_components", {"all_of": ["ex:r/species/cu", "ex:r/species/zno"]})["plan"]
    assert sorted(r["bound"]["test"] for r in pgraph_query.run(d, spec, plan)["rows"]) == ["ex:r/test/t1", "ex:r/test/t2"]


# ------------------------------------------------------------------------------------------ typed claims (milestone 4)
S1 = "ex:r/source/a-1927"


def verdicts(res):
    return [c["verdict"] for c in res["claims"]]


def test_a_value_claim_is_checked_against_the_record_and_its_evidence(doc, spec):  # noqa: F811
    ok = {"kind": "value", "record": "ex:r/test/t1", "path": "temperature", "value": {"value": 250, "unit": "°C"},
          "cite": [{"source": S1, "locator": "p. 1"}]}
    wrong_number = {**ok, "value": {"value": 260, "unit": "°C"}}
    wrong_unit = {**ok, "value": {"value": 250, "unit": "K"}}
    wrong_place = {**ok, "cite": [{"source": S1, "locator": "p. 11"}]}            # p. 1 is not p. 11
    uncited = {k: v for k, v in ok.items() if k != "cite"}
    res = answering.check_answer(doc, spec, [ok, wrong_number, wrong_unit, wrong_place, uncited])
    assert verdicts(res) == ["pass", "fail", "fail", "fail", "fail"]
    assert "the claim says 260" in res["claims"][1]["reasons"][0]
    assert res["summary"] == {"pass": 1, "fail": 4, "unverifiable": 0, "own": 0}


def test_an_entry_claim_cites_only_that_entrys_evidence(doc, spec):  # noqa: F811
    import copy
    d = copy.deepcopy(doc)
    t1 = next(n for n in d["nodes"] if n["id"] == "ex:r/test/t1")
    t1["props"]["evidence"] = [{"source": S1, "locator": "Table 1", "id": "e1", "quote": "a yield of 40 per cent"},
                               {"source": S1, "locator": "Table 2", "id": "e2", "quote": "80 per cent"}]
    t1["props"]["result_values"] = [{"id": "a", "status": "present", "value": 40, "unit": "%", "kind": "yield", "evidence_ids": ["e1"]}]
    from scale import results
    ptr = results.pointer("result_values", 0, t1["props"]["result_values"][0])
    base = {"kind": "value", "record": f"ex:r/test/t1#{ptr}", "value": {"value": 40, "unit": "%"}}
    good = {**base, "cite": [{"source": S1, "locator": "Table 1", "quote": "yield of 40 per"}]}
    other_entry = {**base, "cite": [{"source": S1, "locator": "Table 2"}]}
    bad_quote = {**base, "cite": [{"source": S1, "locator": "Table 1", "quote": "a yield of 45"}]}
    assert verdicts(answering.check_answer(d, spec, [good, other_entry, bad_quote])) == ["pass", "fail", "fail"]


def test_relations_counts_absences_and_interpretations(doc, spec):  # noqa: F811
    rel = {"kind": "relation", "from": "ex:r/test/t2", "edge": "CONTROL_FOR", "to": "ex:r/test/t1",
           "cite": [{"source": "ex:r/source/b-1931", "locator": "p. 1"}]}
    no_rel = {**rel, "from": "ex:r/test/t3"}
    count = {"kind": "count", "value": 2, "var": "c", "plan": HAS_CU["plan"]}
    miscount = {**count, "value": 3}
    none = {"kind": "absence", "wording": "none", "retrieve": {"routes": [{
        "name": "x", "key": "c", "plan": {"match": {"label": "Catalyst", "as": "c", "where": [{"prop": "name", "op": "eq", "value": "nope"}]}}}]}}
    not_found = {**none, "wording": "not_found"}
    interp = {"kind": "interpretation", "record": "ex:r/claim/own", "status": "proposed", "attributed_to": S1,
              "cite": [{"source": S1, "locator": "p. 1"}]}
    misstatus = {**interp, "status": "supported"}
    res = answering.check_answer(doc, spec, [rel, no_rel, count, miscount, none, not_found, interp, misstatus])
    assert verdicts(res) == ["pass", "fail", "pass", "fail", "fail", "pass", "pass", "fail"]
    assert "write 'not found by these routes'" in res["claims"][4]["reasons"][0]


def test_a_withheld_quote_is_unverifiable_not_failed(doc, spec):  # noqa: F811
    c = {"kind": "value", "record": "ex:r/test/t1", "path": "temperature", "value": {"value": 250},
         "cite": [{"source": S1, "locator": "p. 1", "quote": "at 250 °C"}]}
    assert verdicts(answering.check_answer(doc, spec, [c])) == ["unverifiable"]


# ------------------------------------------------------------------------------------------ review findings (milestones 4-6)
def _entry_doc(doc):
    import copy
    d = copy.deepcopy(doc)
    t1 = next(n for n in d["nodes"] if n["id"] == "ex:r/test/t1")
    t1["props"]["evidence"] = [{"source": S1, "locator": "Table 1", "id": "e1", "quote": "a yield of 40 per cent"},
                               {"source": S1, "locator": "Table 2", "id": "e2", "quote": "yield 80"}]
    t1["props"]["result_values"] = [{"id": "a", "status": "present", "value": 40, "unit": "%", "kind": "product_yield",
                                     "target": "ex:r/species/cu", "evidence_ids": ["e1"]}]
    return d


def test_a_count_claim_names_what_it_counts_and_reads_only_a_decided_answer(doc, spec):  # noqa: F811
    plan = {"match": {"label": "CatalyticTest", "as": "t"}}
    res = answering.check_answer(doc, spec, [{"kind": "count", "value": 0, "var": "nope", "plan": plan},
                                             {"kind": "count", "value": 0, "plan": {"match": {"label": "Nonexistent", "as": "x"}}},
                                             {"kind": "count", "value": 3, "var": "t", "plan": plan}])
    assert verdicts(res) == ["fail", "fail", "pass"]
    grouped = {**plan, "group_by": ["t"], "aggregate": [{"fn": "count_distinct", "var": "t", "as": "n"}]}
    res = answering.check_answer(doc, spec, [{"kind": "count", "value": 1, "var": "n", "plan": grouped},
                                             {"kind": "count", "value": 3, "plan": grouped}])
    assert verdicts(res) == ["fail", "pass"]


def test_an_entry_named_by_a_path_cites_only_its_own_evidence_and_identity(doc, spec):  # noqa: F811
    d = _entry_doc(doc)
    base = {"kind": "value", "record": "ex:r/test/t1", "path": "result_values.a", "value": {"value": 40, "unit": "%"}}
    own = {**base, "cite": [{"source": S1, "locator": "Table 1"}]}
    other = {**base, "cite": [{"source": S1, "locator": "Table 2"}]}
    wrong_product = {**own, "value": {"value": 40, "unit": "%", "target": "ex:r/species/zno"}}
    wrong_kind = {**own, "value": {"value": 40, "unit": "%", "kind": "selectivity"}}
    unknown = {**own, "value": {"value": 40, "unit": "%", "assay": "GC"}}
    assert verdicts(answering.check_answer(d, spec, [own, other, wrong_product, wrong_kind, unknown])) == \
        ["pass", "fail", "fail", "fail", "fail"]


def test_an_absence_keeps_its_obligations_whatever_intent_it_carries(doc, spec):  # noqa: F811
    route = {"name": "x", "key": "c", "plan": {"match": {"label": "Catalyst", "as": "c",
                                                         "where": [{"prop": "name", "op": "eq", "value": "nope"}]}}}
    claim = {"kind": "absence", "wording": "none", "retrieve": {"routes": [route], "intent": {"completeness": "exact_lookup"}}}
    odd = {**claim, "wording": "none recorded in this graph"}
    assert verdicts(answering.check_answer(doc, spec, [claim, odd])) == ["fail", "fail"]


def test_required_fields_and_formula_case_in_quotes(doc, spec):  # noqa: F811
    import copy
    no_locator = {"kind": "value", "record": "ex:r/test/t1", "path": "temperature", "value": {"value": 250},
                  "cite": [{"source": S1}]}
    bare_interp = {"kind": "interpretation", "record": "ex:r/claim/own", "cite": [{"source": S1, "locator": "p. 1"}]}
    assert verdicts(answering.check_answer(doc, spec, [no_locator, bare_interp])) == ["fail", "fail"]
    d = copy.deepcopy(doc)
    t1 = next(n for n in d["nodes"] if n["id"] == "ex:r/test/t1")
    t1["props"]["evidence"] = [{"source": S1, "locator": "p. 1", "quote": "CO poisons the catalyst"}]
    co = {"kind": "value", "record": "ex:r/test/t1", "path": "temperature", "value": {"value": 250},
          "cite": [{"source": S1, "locator": "p. 1", "quote": "Co poisons the catalyst"}]}
    assert verdicts(answering.check_answer(d, spec, [co])) == ["fail"]          # cobalt is not carbon monoxide


def test_limit_ties_reads_an_extremum_by_its_number_not_its_record(doc, spec):  # noqa: F811
    import copy
    d = copy.deepcopy(doc)
    for n in d["nodes"]:
        if n["label"] == "CatalyticTest":
            n["props"]["temperature"] = {"status": "present", "value": 250, "unit": "°C"}
    plan = {"match": {"label": "CatalyticTest", "as": "t"}, "group_by": ["t"],
            "aggregate": [{"fn": "max", "var": "t", "prop": "temperature", "unit": "°C", "as": "temp"}],
            "order_by": [{"prop": "temp", "desc": True}], "limit": 1}
    assert len(pgraph_query.run(d, spec, {**plan, "limit_ties": True})["groups"]) == 3
    assert any("cut through a tie" in x for x in pgraph_query.run(d, spec, plan)["limitations"])


def test_an_interpretation_of_a_hypothesis_reads_its_hypothesis_status(doc, spec):  # noqa: F811
    import copy
    d = copy.deepcopy(doc)
    h = next(n for n in d["nodes"] if n["id"] == "ex:r/hypothesis/h1")
    h["props"]["hypothesis_status"] = "proposed"
    c = {"kind": "interpretation", "record": "ex:r/hypothesis/h1", "status": "proposed", "attributed_to": S1,
         "cite": [{"source": S1, "locator": "p. 1"}]}
    assert verdicts(answering.check_answer(d, spec, [c, {**c, "status": "supported"}])) == ["pass", "fail"]


# ------------------------------------------------------------------------------------------ coverage of an answer's text
def test_coverage_lists_the_numbers_and_records_no_claim_backs(doc, spec):  # noqa: F811
    claim = {"kind": "value", "record": "ex:r/test/t1", "path": "temperature", "value": {"value": 250, "unit": "°C"},
             "cite": [{"source": S1, "locator": "p. 1"}]}
    answer = ("The test [ex:r/test/t1, p. 1] ran at 250 °C (Table 3, US 1,625,924, 1927), giving 45 % methanol; "
              "test [ex:r/test/t2, p. 1] ran at 300 °C.\n1. a list item")
    res = answering.check_answer(doc, spec, [claim], answer=answer)
    cov = res["coverage"]
    assert cov["numbers_not_claimed"] == ["300", "45"]               # not the year, table, patent or list number
    assert cov["records_not_claimed"] == ["ex:r/test/t2"] and not cov["complete"]
    own = {"kind": "own", "text": "45 %", "note": "my reading of the figure"}
    more = {**claim, "record": "ex:r/test/t2", "value": {"value": 300, "unit": "°C"}, "cite": [{"source": "ex:r/source/b-1931", "locator": "p. 1"}]}
    res = answering.check_answer(doc, spec, [claim, own, more], answer=answer)
    assert res["coverage"]["complete"] and res["summary"]["own"] == 1
    assert [c["verdict"] for c in res["claims"]] == ["pass", "own", "pass"]


def test_a_number_of_the_conclusion_an_interpretation_names_is_backed(doc, spec):  # noqa: F811
    import copy
    d = copy.deepcopy(doc)
    h = next(n for n in d["nodes"] if n["id"] == "ex:r/hypothesis/h1")
    h["props"]["statement"] = "The yield peaks at 318-320 °C and 2 atm."
    d["nodes"].append({**copy.deepcopy(h), "id": "ex:r/hypothesis/h9", "props": {**h["props"], "statement": "It starts at 260 °C."}})

    def gaps(lead, *says):
        cs = [{"kind": "interpretation", "record": f"ex:r/hypothesis/{r}", "status": "proposed", "says": t} for r, t in says]
        return answering.coverage("\n\n".join([lead, *(c["says"] for c in cs)]), cs, d)["numbers_not_claimed"]
    peak, start = ("h1", "The authors put the peak at 318–320 °C and 2 atm."), ("h9", "They see it start at 260 °C.")
    assert gaps("It starts at 260 °C and peaks near 320 °C.", peak, start) == []
    assert gaps("It peaks at 330 °C.", peak) == ["330"]                              # no conclusion named holds it
    assert gaps("It starts at 260 °C.", peak) == ["260"]                             # one that is not named does not back it
    assert gaps("It has a peak.", ("h1", "The peak is at 260 °C."), start) == ["260"]    # nor does another one's number
    assert gaps("It has a peak.", ("h0", "The peak is at 320 °C.")) == ["320"]          # no such record


def test_the_conditions_and_composition_of_a_result_named_are_backed():
    def q(v, u):
        return {"status": "present", "value": v, "unit": u, "as_reported": f"{v} {u}"}
    d = {"nodes": [
        {"id": "ex:r/test/t", "label": "CatalyticTest", "props": {"name": "t", "temperature": q(275, "°C"), "yield": q(95, "%")}},
        {"id": "ex:r/test/u", "label": "CatalyticTest", "props": {"name": "u", "temperature": q(345, "°C"), "yield": q(30, "%")}},
        {"id": "ex:r/sample/s", "label": "CatalystSample", "props": {"name": "s"}},
        {"id": "ex:r/catalyst/c", "label": "Catalyst", "props": {"name": "copper-zinc oxide (Cu/Zn = 9.5)"}},
        {"id": "ex:r/species/zno", "label": "ChemicalSpecies", "props": {"name": "zinc oxide"}}],
        "links": [{"source": "ex:r/test/t", "type": "USES_CATALYST", "target": "ex:r/sample/s"},
                  {"source": "ex:r/sample/s", "type": "HAS_FORMULATION", "target": "ex:r/catalyst/c"},
                  {"source": "ex:r/catalyst/c", "type": "HAS_COMPONENT", "target": "ex:r/species/zno",
                   "props": {"fraction": q(0.1, "atom per atom Cu")}}]}
    claim = {"kind": "value", "record": "ex:r/test/t", "path": "yield", "value": q(95, "%")}
    said = "With 0.1 atom Zn per atom Cu (Cu/Zn = 9.5) it gave 95 % at 275 °C"
    assert answering.coverage(said, [claim], d)["numbers_not_claimed"] == []
    assert answering.coverage(said + ", and 30 % at 345 °C", [claim], d)["numbers_not_claimed"] == ["30", "345"]    # another test's
    # nor does another outcome of the same test stand without its claim: its conversion is no yield
    d["nodes"][0]["props"].update(conversion=q(88, "%"), result_values=[{"key": "s", "value": q(41, "%")}])
    assert answering.coverage("The yield was 88 % or 41 %, at 275 °C", [claim], d)["numbers_not_claimed"] == ["41", "88"]


def test_labels_rounding_and_a_values_basis_are_not_unclaimed_numbers():
    d = {"nodes": [{"id": "ex:r/test/t", "label": "CatalyticTest", "props": {"name": "t"}}], "links": []}
    claim = {"kind": "value", "record": "ex:r/test/t", "path": "yield",
             "value": {"value": 15.2, "unit": "%", "basis": "rate constant at 330 °C"}}
    said = "In expt. 15 and over catalyst 863, Cu(211) gave about 15 % (15.2 %) at 330 °C"
    assert answering.coverage(said, [claim], d)["numbers_not_claimed"] == []
    assert answering.coverage("It gave 16 % after 40 runs at 331 °C", [claim], d)["numbers_not_claimed"] == ["16", "331", "40"]
    for measured in ("With this catalyst 62.5 % was converted", "With this catalyst 62.5 mol% was converted", "With catalyst 62 mol% was converted",
                     "With this catalyst 62 percent was converted", "With this catalyst 62 per cent was converted", "Over the sample 480 K was needed",
                     "On Cu (450) K was needed"):
        assert len(answering.coverage(measured, [claim], d)["numbers_not_claimed"]) == 1, measured


def test_the_results_own_counts_may_stand_in_the_limits_only(doc, spec):  # noqa: F811
    d = doc
    s = next(n for n in d["nodes"] if n["label"] == "Source")
    claims = [{"kind": "own", "text": "A remark.", "note": "none"}]
    def check(lead, limits):
        return answering.render_answer(d, claims, lead, limits, spec=spec, style="cited", counts={345.0, 28.0})["check"]["own_words"]["numbers_not_claimed"]
    assert s and check("A lead.", "28 sources of 345 rows were read") == []
    assert check("It gave 345 units.", "345 rows were read") == ["345"]
    assert check("A lead.", "It reached 346 units") == ["346"]


def test_a_range_and_thousands_are_numbers_as_written(doc, spec):  # noqa: F811
    cov = answering.coverage("ran at 340–400 °C and 2,000 lb/in2", [{"kind": "own", "text": "340 400 2000", "note": "x"}], doc)
    assert cov["numbers_not_claimed"] == []


def test_a_sentence_saying_the_graph_lacks_something_needs_a_claim_or_softer_words(doc, spec):  # noqa: F811
    text = ("The graph records only the year of each patent. These links only say that two catalysts were compared. "
            "No test records the comparison. The catalyst gave only 40 % methanol. No methanol was formed. "
            "Not found by these routes: a nickel test at 1 atm. An absence in this graph is not an absence in the literature.\\n"
            "| table | the graph records only years |")
    negs = answering.negative_sentences(text)
    assert negs == ["The graph records only the year of each patent.",
                    "These links only say that two catalysts were compared.", "No test records the comparison."]
    absence = {"kind": "absence", "wording": "not_found", "says": "No test records the comparison.",
               "retrieve": {"routes": [{"name": "x", "key": "c", "plan": {"match": {"label": "Catalyst", "as": "c",
                            "where": [{"prop": "name", "op": "eq", "value": "nope"}]}}}]}}
    cov = answering.coverage(text, [absence], doc)
    assert cov["negative_statements"] == 3 and len(cov["negative_statements_not_claimed"]) == 2 and not cov["complete"]


# ------------------------------------------------------------------------------------------ token-light reading and writing
def test_a_summary_view_reads_a_result_in_a_few_hundred_tokens(doc, spec):  # noqa: F811
    from scale import modelview
    res = pgraph_query.run(doc, spec, {"match": {"label": "CatalyticTest", "as": "t"}, "return": ["t.temperature"],
                                       "evidence": True})
    s = modelview.pack_summary(res, rows=2)
    assert s["view"]["name"] == "summary" and s["returned"] == {"kind": "rows", "matched": 3, "returned": 3}
    assert s["distinct"] == {"t": 3} and len(s["rows"]) == 2 and "evidence" not in str(s["rows"])
    assert s["more"]["view"] == "model"
    g = modelview.pack_summary(pgraph_query.run(doc, spec, {**HAS_CU["plan"], "group_by": ["c"]}))
    assert g["result_kind"] == "groups" and g["more"] is None


def test_an_answer_rendered_from_its_claims_writes_each_fact_once_and_is_covered(doc, spec):  # noqa: F811
    claims = [{"kind": "value", "record": "ex:r/test/t1", "path": "temperature", "value": {"value": 250, "unit": "°C"},
               "cite": [{"source": S1, "locator": "p. 1"}]},
              {"kind": "absence", "wording": "not_found", "says": "No test above 900 °C was found.",
               "retrieve": {"routes": [HAS_CU]}},
              {"kind": "own", "text": "523 K", "note": "250 °C converted"}]
    r = answering.render_answer(doc, claims, "One test ran at 250 °C.", "Three tests in this graph.")
    md = r["markdown"]
    assert "| t1 | temperature | 250 °C | [ex:r/test/t1, p. 1]" in md and "~" not in md   # no ~: Markdown strikes ~a~
    short = answering.render_answer(doc, claims, "One test ran at 250 °C.", short_ids=True)
    assert short["markdown"].rstrip().endswith(f"(~ stands for {short['id_prefix']})")
    assert "Not found by these routes: No test above 900 °C was found." in md and "523 K (250 °C converted)" in md
    assert answering.coverage(md, claims + [{"kind": "own", "text": "900", "note": "a threshold"}], doc)["complete"]


def test_cite_auto_takes_the_records_own_evidence_and_passes(doc, spec):  # noqa: F811
    val = {"kind": "value", "record": "ex:r/test/t1", "path": "temperature", "value": {"value": 250, "unit": "°C"},
           "cite": "auto"}
    rel = {"kind": "relation", "from": "ex:r/test/t2", "edge": "CONTROL_FOR", "to": "ex:r/test/t1", "cite": "auto"}
    interp = {"kind": "interpretation", "record": "ex:r/claim/own", "status": "proposed", "attributed_to": S1,
              "cite": "auto"}
    wrong = {**val, "value": {"value": 260, "unit": "°C"}}               # auto cites; it never makes a wrong value right
    res = answering.check_answer(doc, spec, [val, rel, interp, wrong])
    assert verdicts(res) == ["pass", "pass", "pass", "fail"]
    assert res["claims"][0]["cite"] == [{"source": S1, "locator": "p. 1"}]
    assert all(c["source"] and c["locator"] for c in res["claims"][1]["cite"])
    assert "cite" not in answering.check_answer(doc, spec, [{**val, "cite": [{"source": S1, "locator": "p. 1"}]}])["claims"][0]


def test_render_answer_cites_and_checks_in_one_call(doc, spec):  # noqa: F811
    val = {"kind": "value", "record": "ex:r/test/t1", "path": "temperature", "value": {"value": 250, "unit": "°C"},
           "cite": "auto"}
    ok = answering.render_answer(doc, [val], "One test ran at 250 °C.", "Three tests in this graph.", spec=spec)
    assert ok["check"]["passes"] and ok["check"]["failures"] == [] and "p. 1]" in ok["markdown"]
    bad = answering.render_answer(doc, [val, {**val, "value": {"value": 260, "unit": "°C"}}],
                                  "One test ran at 250 °C, another at 480 °C.", "The graph holds no test above 500 °C.",
                                  spec=spec)
    chk = bad["check"]
    assert not chk["passes"] and [f["index"] for f in chk["failures"]] == [1]
    assert "480" in chk["own_words"]["numbers_not_claimed"]
    assert chk["own_words"]["negative_statements_not_claimed"]
    assert "check" not in answering.render_answer(doc, [val], "One test.")     # no schema: rendering alone


def test_the_query_command_prints_a_summary_unless_a_format_is_named(tmp_path, capsys):
    import json
    from conftest import REPO
    from scale.cli import main
    g = REPO / "domain/examples/scale-catal/product-measurement-examples/selectivity-basis.json"
    (tmp_path / "plan.json").write_text(json.dumps({"match": {"label": "CatalyticTest", "as": "t"}, "return": ["t.name"],
                                                    "evidence": True}))
    assert main(["--repo", str(REPO), "graph", "query", str(g), str(tmp_path / "plan.json")]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["view"]["name"] == "summary" and "evidence" not in json.dumps(out["rows"])
    assert main(["--repo", str(REPO), "graph", "query", str(g), str(tmp_path / "plan.json"), "--format", "model",
                 "--page-size", "1"]) == 0
    page = json.loads(capsys.readouterr().out)
    assert page["view"]["name"] == "model" and len(page["rows"]) == 1
    assert main(["--repo", str(REPO), "graph", "query", str(g), str(tmp_path / "plan.json"), "--format", "json"]) == 0
    assert "coverage" in json.loads(capsys.readouterr().out)


def test_the_render_command_writes_the_answer_and_exits_1_until_it_checks(tmp_path, capsys):
    import json
    from conftest import REPO
    from scale.cli import main
    g = REPO / "domain/examples/scale-catal/product-measurement-examples/selectivity-basis.json"
    doc = json.loads(g.read_text("utf-8"))
    t = next(n for n in doc["nodes"] if n["label"] == "CatalyticTest" and n["props"].get("evidence"))
    claims = [{"kind": "relation", "from": t["id"], "edge": e["type"], "to": e["target"], "cite": "auto"}
              for e in doc.get("edges") or doc.get("links") or [] if e.get("source") == t["id"]][:1]
    assert claims, "the example has a link from a test"
    (tmp_path / "c.json").write_text(json.dumps(claims))
    base = ["--repo", str(REPO), "graph", "render-answer", str(g), str(tmp_path / "c.json"), "--out", str(tmp_path / "a.md")]
    assert main(base + ["--lead", "The test is linked as shown."]) == 0
    assert "check: passes" in capsys.readouterr().err and (tmp_path / "a.md").read_text().startswith("The test")
    assert main(base + ["--lead", "The test ran 17 times at 480 K."]) == 1
    assert "480" in capsys.readouterr().err


def test_review_fixes_for_cite_auto_and_the_rendered_check(doc, spec):  # noqa: F811
    import copy
    # a claim's says is rendered, so its numbers are checked like the lead's
    count = {"kind": "count", "value": 2, "var": "c", "plan": HAS_CU["plan"], "says": "There are 999 catalysts."}
    r = answering.render_answer(doc, [count], "Copper catalysts.", spec=spec)
    assert not r["check"]["passes"] and "999" in r["check"]["own_words"]["numbers_not_claimed"]
    # an interpretation's auto citation names the source it is attributed to, whatever comes first
    d = copy.deepcopy(doc)
    cl = next(n for n in d["nodes"] if n["id"] == "ex:r/claim/own")
    S2 = "ex:r/source/b-1931"
    cl["props"]["evidence"] = [{"source": S2, "locator": f"p. {i}"} for i in (2, 3, 4)] + cl["props"]["evidence"]
    interp = {"kind": "interpretation", "record": "ex:r/claim/own", "status": "proposed", "attributed_to": S1, "cite": "auto"}
    res = answering.check_answer(d, spec, [interp])
    assert res["claims"][0]["verdict"] == "pass" and res["claims"][0]["cite"][0]["source"] == S1
    # an unverifiable claim is reported with the check, never a bare pass
    wq = {"kind": "value", "record": "ex:r/test/t1", "path": "temperature", "value": {"value": 250},
          "cite": [{"source": S1, "locator": "p. 1", "quote": "at 250 °C"}]}
    chk = answering.render_answer(doc, [wq], "One test.", spec=spec)["check"]
    assert chk["unverifiable"] == 1 and chk["failures"][0]["verdict"] == "unverifiable"
    # coverage reads the citations cite: auto resolved to
    val = {"kind": "value", "record": "ex:r/test/t1", "path": "temperature", "value": {"value": 250, "unit": "°C"},
           "cite": "auto"}
    cov = answering.check_answer(doc, spec, [val], answer=f"One test ran at 250 °C [{S1}, p. 1].")["coverage"]
    assert cov["records_not_claimed"] == []


def test_a_rendered_value_keeps_its_sentence_and_shows_a_bound_or_status(doc, spec):  # noqa: F811
    base = {"kind": "value", "record": "ex:r/test/t1", "path": "temperature", "cite": [{"source": S1, "locator": "p. 1"}]}
    claims = [{**base, "value": {"value": 250, "unit": "°C"}, "says": "The copper test ran hottest."},
              {**base, "value": {"lower": 200, "unit": "°C"}},
              {**base, "value": {"status": "not_reported"}}]
    md = answering.render_answer(doc, claims, "Lead.")["markdown"]
    assert "- The copper test ran hottest. [ex:r/test/t1" in md and "| ≥ 200 °C |" in md and "| not reported |" in md
    assert "None" not in md


def test_a_sources_own_year_is_cited_to_its_bibliographic_record(doc, spec):  # noqa: F811
    c = {"kind": "value", "record": S1, "path": "year", "value": {"value": 1927}, "cite": "auto"}
    res = answering.check_answer(doc, spec, [c, {**c, "value": {"value": 1928}}])
    assert verdicts(res) == ["pass", "fail"]
    assert res["claims"][0]["cite"] == [{"source": S1, "locator": answering.SOURCE_RECORD}]


# ------------------------------------------------------------------------------------------ the cited form
LONG = "Production of methanol and other carbon compounds by the catalytic hydrogenation of the oxides of carbon"
CITED_DOC = {"graph": {}, "nodes": [
    {"id": "ex:c/src/patent", "label": "Source", "props": {"title": "Catalyst for synthetic-methanol production",
                                                           "year": 1927, "doi": "10.1000/xyz.1"}},
    {"id": "ex:c/src/long", "label": "Source", "props": {"title": LONG, "year": 1932,
                                                         "url": "https://example.org/long"}},
    {"id": "ex:c/src/bare", "label": "Source", "props": {"name": "A report", "published_on": "1950-02-01"}},
    {"id": "ex:c/cat/fe", "label": "Catalyst", "props": {"name": "iron oxide"}},
    {"id": "ex:c/cat/ni", "label": "Catalyst", "props": {"name": "nickel oxide"}}], "links": []}
P1 = {"source": "ex:c/src/patent", "locator": "p. 1"}
P2 = {"source": "ex:c/src/patent", "locator": "p. 2"}
L2 = {"source": "ex:c/src/long", "locator": "p. 2"}
B3 = {"source": "ex:c/src/bare", "locator": "Table 3"}


def _val(rec, cite, says=None, **kw):
    return {"kind": "value", "record": rec, "path": "activity", "value": {"status": "reported", "as_reported": "inactive"},
            "cite": cite, **({"says": says} if says else {}), **kw}


def test_the_cited_form_numbers_citations_by_first_use():
    claims = [_val("ex:c/cat/fe", [L2, P1], "The 1932 source recommends avoiding iron."),
              _val("ex:c/cat/ni", [P1, P2], "The 1927 patent says nickel oxide gave only methane."),
              _val("ex:c/cat/fe", [B3, L2], "A report names it too.")]
    r = answering.render_answer(CITED_DOC, claims, "Iron and nickel oxides were reported inactive.", style="cited",
                                lead_claims=[1])
    c = r["cited"]
    # the lead takes claim 1's citations first, so the patent's p. 1 is [1]; then the bullets in order
    assert c["lead"]["cites"] == [1, 2]
    assert [p["cites"] for p in c["points"]] == [[3, 1], [1, 2], [4, 3]]
    # the same source at two locators has two numbers; each distinct (source, locator) one
    assert [(s["n"], s["source"], s["locator"]) for s in c["sources"]] == [
        (1, "ex:c/src/patent", "p. 1"), (2, "ex:c/src/patent", "p. 2"), (3, "ex:c/src/long", "p. 2"),
        (4, "ex:c/src/bare", "Table 3")]
    md = r["markdown"]
    assert md.startswith("Iron and nickel oxides were reported inactive. [1, 2]\n\n")
    assert "- The 1932 source recommends avoiding iron. [3, 1]\n" in md
    assert "\n1. Catalyst for synthetic-methanol production (1927), p. 1 [↗](https://doi.org/10.1000/xyz.1)\n" in md
    assert "\n2. Catalyst for synthetic-methanol production (1927), p. 2 [↗](https://doi.org/10.1000/xyz.1)\n" in md


def test_the_cited_form_links_truncates_and_dates_sources():
    claims = [_val("ex:c/cat/fe", [L2]), _val("ex:c/cat/ni", [B3])]
    c = answering.cited_answer(CITED_DOC, claims, "Lead.")
    long, bare = c["sources"]
    assert long["url"] == "https://example.org/long" and bare["url"] is None and bare["year"] == "1950"
    assert long["title"].endswith(" …") and len(long["title"]) <= answering.TITLE_CHARS + 1
    assert LONG.startswith(long["title"][:-2]) and not long["title"][:-2].endswith(" ")
    md = answering.cited_markdown(c)
    assert "2. A report (1950), Table 3\n" in md                     # no link when the source records none
    assert c["points"][0]["text"] == "iron oxide: activity inactive."   # a claim without says: written from its value
    assert answering.source_link({"doi": "https://doi.org/10.5/a"}) == "https://doi.org/10.5/a"
    assert answering.source_link({"url": "javascript:alert(1)"}) is None


def test_the_cited_form_states_the_results_counts_in_the_limits_line():
    res = {"status": "answered", "row_count": 20, "rows": [], "excluded": [],
           "coverage": {"excluded": {"total": 0}, "missing_context": {"total": 60}}, "missing_context": [{}] * 3}
    c = answering.cited_answer(CITED_DOC, [_val("ex:c/cat/fe", [P1], "x.")], "Lead.",
                               'The conditions are reported only as "normal conditions".', result=res)
    assert c["limits"]["line"] == "answered; 20 rows returned; no candidates excluded; 60 fields missing"
    assert c["limits"]["full"] == ('answered; 20 rows returned; no candidates excluded; 60 fields missing. The '
                                   'conditions are reported only as "normal conditions"; an absence is an absence in '
                                   'this graph, not in the literature.')
    one = answering.limits_line({"status": "answered", "rows": 1, "excluded": 1, "missing": 1})
    assert one == "answered; 1 row returned; 1 candidate excluded; 1 field missing"
    # no result: no counts, and the reminder still
    bare = answering.cited_answer(CITED_DOC, [_val("ex:c/cat/fe", [P1], "x.")], "Lead.")
    assert bare["limits"]["full"] == "An absence is an absence in this graph, not in the literature."


def test_the_cited_form_of_an_absence_and_of_points_and_own_work():
    absent = [{"kind": "absence", "wording": "not_found", "says": "Not found by these routes.",
               "retrieve": {"routes": []}}]
    c = answering.cited_answer(CITED_DOC, absent, "Not found by these routes: the plan matched no record.",
                               result={"status": "no_matching_record", "row_count": 0})
    assert c["form"] == "absence" and c["points"] == [] and c["sources"] == [] and c["lead"]["cites"] == []
    md = answering.cited_markdown({**c, "how": {"depth": "fast", "model_calls": 2, "plan": {"match": {}}}})
    assert "<details open><summary>How it was answered</summary>" in md and "\n1. " not in md
    # claims sharing a point make one bullet; an own computation is apart and labelled
    claims = [_val("ex:c/cat/fe", [P1], "Iron oxide was inactive.", point=1),
              _val("ex:c/cat/ni", [L2], "So was nickel oxide.", point=1),
              {"kind": "own", "text": "Two oxides in all", "note": "counted from the rows"}]
    c = answering.cited_answer(CITED_DOC, claims, "Lead.")
    assert [(p["text"], p["cites"]) for p in c["points"]] == [("Iron oxide was inactive. So was nickel oxide.", [1, 2])]
    md = answering.cited_markdown(c)
    assert "My own computation, not the sources': Two oxides in all (counted from the rows)" in md
    with pytest.raises(ScaleError, match="style is table or cited"):
        answering.render_answer(CITED_DOC, claims, "Lead.", style="prose")
