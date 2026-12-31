"""Intent-guided retrieval: several routes to the records an answer is about, reconciled by code, with what each route
found, what only one route found and whether the answer may claim to be complete (docs/answering.md, "Retrieval and
reconciliation").

A *route* is a query plan (its records are the ones a ``key`` variable binds, or a grouped plan's keys) or an evidence
search (its records are those the hits cite, and the other records citing the same quote, of a ``label``). Routes run on
one loaded document; ``combine`` unites, intersects or subtracts their records (an expression of route names), so no
model copies or compares lists of ids. Each record keeps the routes that found it and the evidence its rows cite.

What reconciliation never does: merge two records because their names, formulas or quotes look alike; average or pick
between conflicting values (they stay with their own rows); turn an empty or partial result into an absence. The
``completeness`` block says whether the answer may be read as exhaustive for the routes run, and why not: a route that
was truncated by its limit, could not decide a comparison or an absence, was a search (which ranks and stops at k), or
returned a status other than answered or no_matching_record. ``absence`` wording follows from it: "none recorded" only
when exhaustive, "not found by these routes" otherwise.

The answer *intent* (answer kind, grain, completeness obligation) is checked against the routes: an absence or an
exhaustive list needs at least two routes, one of them a structured plan; a count of records is counted by records.

Patterns (:data:`PATTERNS`) are a small library of parameterized plans compiled to ordinary query plans, inspectable and
editable before they run."""

from __future__ import annotations

import copy
import json
import re
from typing import Any, Callable

from . import pgraph_query
from .util import ScaleError

ANSWER_KINDS = ("lookup", "list", "count", "ranking", "comparison", "path", "explanation", "absence")
GRAINS = ("record", "result_entry", "source", "independent_work", "ordered_pair", "unordered_pair", "group")
COMPLETENESS = ("exact_lookup", "exhaustive", "discovery")
LISTED = 500


def check_intent(intent: Any) -> dict:
    """An answer intent's shape: answer_kind, grain and completeness from their vocabularies, entities and requirements
    lists. Returned normalized; an error names what is expected."""
    if intent is None:
        return {}
    if not isinstance(intent, dict):
        raise ScaleError("intent is an object: {answer_kind, grain, completeness, entities, requirements}")
    for k, allowed in (("answer_kind", ANSWER_KINDS), ("grain", GRAINS), ("completeness", COMPLETENESS)):
        if intent.get(k) is not None and intent[k] not in allowed:
            raise ScaleError(f"intent.{k} is one of {', '.join(allowed)}, not {intent[k]!r}")
    for k in ("entities", "requirements"):
        if intent.get(k) is not None and not isinstance(intent[k], list):
            raise ScaleError(f"intent.{k} is a list")
    return dict(intent)


def _check_routes(routes: Any) -> list[dict]:
    if not isinstance(routes, list) or not routes:
        raise ScaleError("routes is a non-empty list of {name, plan, key} or {name, search: {query, k}, label}")
    names = set()
    for r in routes:
        if not isinstance(r, dict) or not isinstance(r.get("name"), str) or not r["name"].strip():
            raise ScaleError(f"each route has a name: {r!r}")
        if r["name"] in names:
            raise ScaleError(f"two routes are named {r['name']!r}")
        names.add(r["name"])
        if ("plan" in r) == ("search" in r):
            raise ScaleError(f"the route {r['name']} is a plan (plan, key) or a search (search, label), one of them")
        if "plan" in r and not isinstance(r.get("key"), str):
            raise ScaleError(f"the route {r['name']} names in key the plan variable whose records it finds")
        if "plan" in r:
            plan = r["plan"] if isinstance(r["plan"], dict) else {}
            declared = {(plan.get("match") or {}).get("as", "self")} | {st.get("as") for st in plan.get("steps") or []
                                                                         if isinstance(st, dict) and st.get("as")}
            if r["key"] not in declared:
                raise ScaleError(f"the route {r['name']}: key {r['key']!r} is not a variable its plan binds outside a "
                                 f"pattern ({', '.join(sorted(map(str, declared)))})")
        if "search" in r and not (isinstance(r["search"], dict) and isinstance(r["search"].get("query"), str)
                                  and isinstance(r.get("label"), str)):
            raise ScaleError(f"the route {r['name']} searches {{query, k}} for records of a label (label)")
    return routes


def _evaluate(expr: Any, found: dict[str, set], names: list[str]) -> set:
    """``combine``: a route name, or {union | intersection: [expr, ...]}, {difference: [a, b]}."""
    if expr is None:
        return set().union(*found.values())
    if isinstance(expr, str):
        if expr not in found:
            raise ScaleError(f"combine names {expr!r}, which is not a route ({', '.join(names)})")
        return set(found[expr])
    if isinstance(expr, dict) and len(expr) == 1:
        op, args = next(iter(expr.items()))
        if op in ("union", "intersection") and isinstance(args, list) and args:
            sets = [_evaluate(a, found, names) for a in args]
            return set().union(*sets) if op == "union" else set.intersection(*sets)
        if op == "difference" and isinstance(args, list) and len(args) == 2:
            return _evaluate(args[0], found, names) - _evaluate(args[1], found, names)
    raise ScaleError("combine is a route name, or {union: [...]}, {intersection: [...]}, {difference: [a, b]}")


PURPOSEFUL = ("rests_on_retracted_source", "second_hand_only", "cites_later_source", "no_dated_source")


def _least_open(levels: list) -> str:
    """The least open of access levels (pgraph.OPENNESS); an unknown or missing one reads as the least open of all."""
    from .pgraph import OPENNESS
    worst = 0
    for lv in levels:
        worst = max(worst, OPENNESS.index(lv) if lv in OPENNESS else len(OPENNESS) - 1)
    return OPENNESS[worst]


def retrieve(doc: dict, spec: dict, routes: list[dict], combine: Any = None, intent: Any = None,
             search: Callable[..., dict] | None = None, evidence_index=None, graph=None, offset: int = 0,
             page_size: int = LISTED) -> dict:
    """Run ``routes`` on ``doc`` and reconcile their records (module docstring). ``search(query, k, mode,
    published_before)`` returns a search result (``scale_search``'s); ``evidence_index`` serves plans with text. A route
    with ``checks: <route>`` is an alternative route to the same records, whose disagreement with that route is a
    recall check; records come in pages (``offset``, ``page_size``)."""
    from . import pgraph
    intent = check_intent(intent)
    routes = _check_routes(routes)
    names = [r["name"] for r in routes]
    for r in routes:
        if r.get("checks") is not None and r["checks"] not in names or r.get("checks") == r["name"]:
            raise ScaleError(f"the route {r['name']} checks {r.get('checks')!r}, which is not another route")
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0 or isinstance(page_size, bool) \
            or not isinstance(page_size, int) or not 1 <= page_size <= 5000:
        raise ScaleError("offset is a whole number from 0, page_size from 1 to 5000")
    g = graph if graph is not None else pgraph_query.Graph(doc, spec)
    nodes = g.nodes
    found: dict[str, set] = {}
    evidence: dict[str, dict[str, list]] = {}           # record -> route -> [(source, locator)]
    described: dict[str, dict] = {}                     # a result entry's id -> its label and name
    reports = []
    access = [pgraph_query.document_access(doc, pgraph.embargo_today()).get("level")]

    def cite(rid: str, route: str, source: Any, locator: Any) -> None:
        cites = evidence.setdefault(rid, {}).setdefault(route, [])
        pair = [source, locator]
        if source and pair not in cites and len(cites) < 12:
            cites.append(pair)
    for r in routes:
        rep: dict[str, Any] = {"name": r["name"], "kind": "plan" if "plan" in r else "search",
                               **({"checks": r["checks"]} if r.get("checks") else {})}
        ids: set = set()
        why: list[str] = []
        if "plan" in r:
            plan = copy.deepcopy(r["plan"])
            res = pgraph_query.run(doc, spec, plan, evidence_index if plan.get("text") else None, g)
            access.append((res.get("access") or {}).get("level"))
            key = r["key"]
            if res.get("result_kind") == "groups":
                if key not in (plan.get("group_by") or []):
                    raise ScaleError(f"the route {r['name']} groups by {plan.get('group_by')}: its key must be one of them")
                ids = {gr["key"][key] for gr in res.get("groups") or [] if isinstance(gr["key"].get(key), str)}
            else:
                for row in res.get("rows") or []:
                    b = (row.get("bound") or {}).get(key)
                    if isinstance(b, dict) and b.get("record"):      # a result entry: its record and path
                        rid = f"{b['record']}#{b['path']}"
                        owner = (nodes.get(b["record"]) or {}).get("props") or {}
                        described[rid] = {"label": "result entry", "name": f"{owner.get('name')}: {b['path']}",
                                          "record": b["record"], "path": b["path"], **({"kind": b["kind"]} if b.get("kind") else {})}
                    elif isinstance(b, str):
                        rid = b
                    else:
                        continue
                    ids.add(rid)
                    for ev in row.get("evidence") or []:
                        cite(rid, r["name"], ev.get("source"), ev.get("locator"))
            cov = res.get("coverage") or {}
            ret = res.get("returned") or {}
            undecided = sum(st.get("absence_undecided", 0) + st.get("rows_not_evaluated", 0) for st in cov.get("steps") or [])
            lacking = {k: n for k, n in ((cov.get("excluded") or {}).get("by_reason") or {}).items() if k not in PURPOSEFUL}
            text = next((st for st in cov.get("steps") or [] if st.get("kind") == "text"), None)
            if ret.get("matched", 0) > ret.get("returned", 0):
                why.append(f"its limit kept {ret['returned']} of {ret['matched']} {ret.get('kind')}")
            if undecided:
                why.append(f"{undecided} rows could not be decided (a value missing or not comparable)")
            if lacking:
                why.append("records were left out for a value missing or not comparable ("
                           + ", ".join(f"{k} {n}" for k, n in sorted(lacking.items())) + ")")
            if cov.get("paths_cut"):
                why.append(f"a path stopped at its max hops with records further along ({cov['paths_cut']})")
            if text and text.get("hits", 0) >= text.get("k", 500):
                why.append(f"its text search returned its k={text['k']} hits; more may rank below")
            if res["status"] not in ("answered", "no_matching_record"):
                why.append(f"status {res['status']}")
            rep.update(status=res["status"], returned=ret, undecided=undecided, left_out=lacking)
            if res["status"] == "schema_gap":
                rep["schema_gaps"] = res.get("schema_gaps")
        else:
            if search is None:
                raise ScaleError(f"the route {r['name']} is a search, and no evidence index is available here")
            q = r["search"]
            k = int(q.get("k", 50))
            hits = search(q["query"], k, q.get("mode", "hybrid"), q.get("published_before"))
            access.append((hits.get("access") or {}).get("level") if hits.get("access") else None)
            label = r["label"]
            if label not in (spec.get("nodes") or {}):
                raise ScaleError(f"the route {r['name']} searches for records of {label!r}, which is not a declared label")
            for h in hits.get("hits") or []:
                for rec, loc in [(h.get("record"), h.get("locator"))] + [(a.get("record"), a.get("locator", h.get("locator")))
                                                                         for a in h.get("also") or []]:
                    lk = g.links.get(rec)
                    for c in ([lk["source"], lk["target"]] if lk else [rec] if rec in nodes else []):
                        if c in nodes and g.is_a(c, label):
                            ids.add(c)
                            cite(c, r["name"], h.get("source"), loc)
            n = len(hits.get("hits") or [])
            if n >= k:
                why.append(f"the search returned its k={k} hits; more may rank below")
            if n == 0:
                why.append("the search found no quote: the graph's quotes may not hold these words (a record without a "
                           "quote is never found by search)")
            rep.update(status="answered" if ids else "no_matching_record", hits=n, k=k)
        rep["found"] = len(ids)
        rep["complete"] = not why
        if why:
            rep["incomplete_because"] = why
        found[r["name"]] = ids
        reports.append(rep)
    chosen = _evaluate(combine, found, names)
    # disagreements, before any set operation: what a checking route found that its route did not, and the reverse
    disagreements = []
    for r in routes:
        if r.get("checks"):
            a, b = found[r["name"]], found[r["checks"]]
            if a != b:
                disagreements.append({"route": r["checks"], "checked_by": r["name"],
                                      "only_checked_by": sorted(a - b)[:LISTED], "only_route": sorted(b - a)[:LISTED],
                                      "counts": [len(a - b), len(b - a)]})
    union = set().union(*found.values())
    only = {nm: sorted(i for i in found[nm] if all(i not in found[o] for o in names if o != nm))
            for nm in names} if len(names) > 1 else {}
    records = []
    for rid in sorted(chosen):
        n = nodes.get(rid) or {}
        d = described.get(rid) or {"label": n.get("label"), "name": (n.get("props") or {}).get("name")}
        by = [nm for nm in names if rid in found[nm]]
        records.append({"id": rid, **d, "found_by": by,
                        "evidence": {nm: evidence.get(rid, {}).get(nm, []) for nm in by if evidence.get(rid, {}).get(nm)}})
    why_not = [f"{rep['name']}: {w}" for rep in reports for w in rep.get("incomplete_because") or []]
    exact = (intent or {}).get("completeness") == "exact_lookup"
    if not any(r.get("checks") for r in routes) and not exact:
        why_not.append("no route checks another's recall (add a second route with checks: <route>: another plan by "
                       "another path, or an evidence search)")
    if not any(rep["kind"] == "plan" for rep in reports):
        why_not.append("no structured plan: a search ranks records by their quotes; it never shows that one is absent")
    for d in disagreements:
        why_not.append(f"{d['checked_by']} and {d['route']} disagree ({d['counts'][0]} found only by {d['checked_by']}, "
                       f"{d['counts'][1]} only by {d['route']}): read them before deciding the answer")
    complete = all(rep["complete"] for rep in reports)
    exhaustive = not why_not
    completeness = {"routes_complete": complete, "exhaustive_for_these_routes": exhaustive, "why_not": why_not,
                    "absence_wording": ("none recorded in this graph" if exhaustive else
                                        "not found by these routes (not shown absent)")}
    checks = _check_intent_against(intent, routes, reports, records, nodes) if intent else []
    page = records[offset: offset + page_size]
    return {"intent": intent or None, "routes": reports, "combine": combine, "count": len(records),
            "records": page, "page": {"offset": offset, "records": len(page), "of": len(records),
                                      "next": {"offset": offset + len(page), "page_size": page_size}
                                      if offset + len(page) < len(records) else None},
            "union": len(union), "disagreements": disagreements, "only_found_by": {k: v[:LISTED] for k, v in only.items() if v},
            "completeness": completeness, "intent_checks": checks,
            "access": {"level": _least_open(access), "note": "the least open of the document's and the routes' answers"},
            "limitations": ["Records are reconciled by id only: two records with similar names are two records; values "
                            "stay with the rows that report them.",
                            "Completeness is for the routes run: it is never a guarantee of recall.",
                            "An absence in this graph is not an absence in the literature."]}


def _check_intent_against(intent: dict, routes: list[dict], reports: list[dict], records: list[dict], nodes: dict) -> list[str]:
    """What the routes leave unmet of the intent (shown, never enforced: the model or the reader decides)."""
    out = []
    kinds = {r["kind"] for r in reports}
    if intent.get("answer_kind") == "absence" or intent.get("completeness") == "exhaustive":
        if len(reports) < 2 or "plan" not in kinds:
            out.append("an absence or an exhaustive answer needs at least two routes, one of them a structured plan")
    grain = intent.get("grain")
    labels = {r["label"] for r in records}
    if grain == "source" and labels and labels != {"Source"}:
        out.append(f"the grain is source, but the records found are {', '.join(sorted(map(str, labels)))}: key the routes "
                   "on the source variable")
    if grain == "independent_work":
        out.append("independent works are not sources: say which sources report the same work (sibling patents, one "
                   "group's papers), or count sources and say so")
    for ent in intent.get("entities") or []:
        if isinstance(ent, dict) and ent.get("selected") and ent["selected"] not in nodes:
            out.append(f"the entity {ent.get('mention')!r} is grounded to {ent['selected']}, which the graph does not have")
    return out


# ------------------------------------------------------------------------------------------ patterns
def _p(name: str, params: dict, doc: str, build: Callable[..., dict]) -> dict:
    return {"name": name, "params": params, "description": doc, "build": build}


def _species_filter(var: str, ids: list[str]) -> dict:
    return {"from": var, "edge": "HAS_COMPONENT", "to": "ChemicalSpecies", "as": f"{var}_x",
            "where": [{"prop": "id", "op": "in", "value": ids}]}


def _tests_with(params):
    """A test counts when one catalyst it used holds every all_of species (all on that one catalyst) and one of the
    any_of; none_of holds over every catalyst of the test."""
    chain = [{"from": "test", "edge": "USES_CATALYST", "to": "CatalystSample", "as": "sample"},
             {"from": "sample", "edge": "HAS_FORMULATION", "to": "Catalyst", "as": "catalyst"}]
    one = chain + [{**_species_filter("catalyst", [x]), "as": f"has_{i}"} for i, x in enumerate(params.get("all_of") or [])]
    if params.get("any_of"):
        one.append({**_species_filter("catalyst", params["any_of"]), "as": "has_any"})
    plan_steps = [{"from": "test", "exists": one}] if len(one) > len(chain) else []
    if params.get("none_of"):
        plan_steps.append({"from": "test", "absent": chain + [_species_filter("catalyst", params["none_of"])]})
    return {"match": {"label": "CatalyticTest", "as": "test"}, "steps": plan_steps or chain,
            "return": ["test.name"], "evidence": True, "limit": 2000}


def _distinct_count(params):
    return {"match": {"label": params["label"], "as": "x"},
            "steps": [{"from": "x", "edge": params["edge"], "direction": params.get("direction", "out"),
                       **({"to": params["of"]} if params.get("of") else {}), "as": "y"}],
            "group_by": ["y" if params.get("by") == "target" else "x"],
            "aggregate": [{"fn": "count_distinct", "var": "x" if params.get("by") == "target" else "y", "as": "n"}],
            "order_by": [{"prop": "n", "desc": True}], "limit": int(params.get("limit", 2000))}


def _reachable(params):
    return {"match": {"id": params["start"], "as": "start"},
            "steps": [{"from": "start", "edge": params["edge"], "direction": params.get("direction", "out"),
                       "hops": {"min": int(params.get("min", 1)), "max": int(params.get("max", 32))},
                       **({"to": params["to"]} if params.get("to") else {}), "as": "reached"}],
            "return": ["reached.name"], "limit": 2000}


def _on_loop(params):
    return {"match": {"label": params.get("label", "Instrument"), "as": "unit"},
            "steps": [{"from": "unit", "edge": params.get("edge", "FEEDS_INTO"), "hops": {"min": 1, "max": int(params.get("max", 64))},
                       "as": "unit"}], "return": ["unit.name"], "limit": 2000}


def _without(params):
    return {"match": {"label": params["label"], "as": "x"},
            "steps": [{"from": "x", "absent": [{"edge": params["edge"], "direction": params.get("direction", "out"),
                                               **({"to": params["to"]} if params.get("to") else {}), "as": "y"}]}],
            "return": ["x.name"], "limit": 2000}


def _claims_about(params):
    return {"match": {"label": "Claim", "as": "claim"},
            "steps": [{"from": "claim", "edge": "ABOUT", "as": "about", "where": [{"prop": "id", "op": "in", "value": params["about"]}]},
                      {"from": "claim", "edge": ["SUPPORTS", "CONTRADICTS"], "direction": "in", "as": "by", "edge_as": "link",
                       "optional": True}],
            "return": ["claim.statement", "claim.claim_status", "link.type", "by.name"], "evidence": True, "limit": 2000}


PATTERNS = {p["name"]: p for p in [
    _p("tests_with_components", {"all_of": "species ids one catalyst of the test must hold together", "any_of": "species "
       "ids, one of them on that catalyst", "none_of": "species ids no catalyst of the test may contain"},
       "Catalytic tests by the components of their catalysts (all_of and any_of on one catalyst the test used; none_of "
       "over every catalyst of the test).", _tests_with),
    _p("distinct_count", {"label": "the records counted from", "edge": "the link type", "direction": "out|in|both",
                          "of": "the label at the other end (optional)", "by": "source (default) or target: whose "
                          "records are the groups", "limit": "groups kept"},
       "Distinct records at the other end of a link, per record (or per target with by: target), largest first.",
       _distinct_count),
    _p("reachable", {"start": "a record id", "edge": "the link type", "direction": "out|in|both", "min": "links, default 1",
                     "max": "links, default 32", "to": "label reached (optional)"},
       "Records reached from one record along a chain of links of any length (walks: a record also reached directly "
       "counts when a longer walk reaches it).", _reachable),
    _p("on_loop", {"label": "default Instrument (process units and reactors)", "edge": "default FEEDS_INTO", "max": "links"},
       "Records that reach themselves again along a link type (a recycle loop).", _on_loop),
    _p("without", {"label": "records kept", "edge": "the link type they must not have", "direction": "out|in|both",
                   "to": "label at the other end (optional)"},
       "Records with no link of a type (an absence decided only when it can be).", _without),
    _p("claims_about", {"about": "record ids the claims are ABOUT"},
       "Claims about given records with their status and the experiments or claims that support or contradict them.",
       _claims_about),
]}


def pattern(name: str | None = None, params: dict | None = None) -> dict:
    """The pattern library (no name), or one pattern compiled to a query plan with ``params``."""
    if name is None:
        return {"patterns": [{k: p[k] for k in ("name", "params", "description")} for p in PATTERNS.values()]}
    if name not in PATTERNS:
        raise ScaleError(f"no pattern {name!r}; patterns: {', '.join(PATTERNS)}")
    try:
        plan = PATTERNS[name]["build"](params or {})
    except KeyError as e:
        raise ScaleError(f"the pattern {name} needs {e.args[0]} ({PATTERNS[name]['params'].get(e.args[0], '')})") from None
    return {"pattern": name, "params": params or {}, "plan": plan,
            "note": "an ordinary query plan: read it, change it, then run it with scale_query (or as a route of scale_retrieve)"}


# ------------------------------------------------------------------------------------------ typed claims and their checks
CLAIM_KINDS = ("value", "relation", "count", "absence", "interpretation", "own")
VALUE_FIELDS = ("value", "lower", "upper", "unit", "bound", "status", "basis")
IDENTITY_FIELDS = ("kind", "target", "produced_by", "variable", "phase", "stream", "definition", "relative_to",
                   "normalized_by", "as_reported")       # a result's identity and context: checked when a claim states them


def _squash(t: Any) -> str:
    """Text as a citation check compares it: soft hyphens, line-break hyphens, page marks and spacing aside, and case
    aside except a chemical formula's (CO is never Co)."""
    import re
    from .passages import is_formula
    t = str(t or "").replace(chr(0xAD), "")
    t = re.sub(r"(\w)-\s+(\w)", r"\1\2", t)
    t = re.sub(r"[A-Za-z0-9]+", lambda m: m.group(0) if is_formula(m.group(0)) else m.group(0).lower(), t)
    return re.sub(r"\s+", " ", t.replace("|", " ")).strip()


def _locator_ok(cited: Any, have: Any) -> bool:
    """A cited locator names the evidence's locator: the same, or its first part up to a comma (p. 3 for 'p. 3, Table
    2'); never a page that merely starts with the same digits (p. 3 is not p. 31)."""
    c, h = _squash(cited), _squash(have)
    return bool(c) and (c == h or h.startswith(c + ",") or h.startswith(c + ";"))


def _entry(rec: dict, ptr: str) -> tuple[str, Any, Any] | None:
    from . import results
    for prop, v in (rec.get("props") or {}).items():
        for key, x in results.entries(v):
            if isinstance(x, dict) and results.pointer(prop, key, x) == ptr:
                return prop, key, x
    return None


SOURCE_RECORD = "bibliographic record"   # the locator of a Source's own fields (its date, kind, title) when it has no evidence
AUTO_CITES = 3          # cite: auto names at most this many of the evidence items (source and locator), first first


def _auto_cites(cites: Any, items: list[dict]) -> Any:
    """``cite: auto``: the citations are the evidence of what the claim is about, its first distinct sources and
    locators (no quote), so a writer never copies a locator by hand. Anything else is returned as given."""
    if cites != "auto":
        return cites
    out = []
    for it in items:
        if isinstance(it, dict) and it.get("source") and it.get("locator"):
            ct = {"source": it["source"], "locator": it["locator"]}
            if ct not in out:
                out.append(ct)
    return out[:AUTO_CITES]


def _check_cites(cites: Any, items: list[dict], what: str) -> list[str]:
    """Each citation's source and locator name one of ``items`` (the evidence of what the claim is about); a quoted
    phrase is in that item's quote (a quote withheld for copyright cannot be checked, and is said so)."""
    out = []
    if not cites:
        return [f"no citation: a factual claim cites the evidence of {what} (cite: auto takes it from the record)"]
    for c in cites if isinstance(cites, list) else [cites]:
        if not isinstance(c, dict) or not c.get("source") or not c.get("locator"):
            out.append(f"a citation names its source and locator: {c!r}")
            continue
        hits = [it for it in items if it.get("source") == c["source"] and _locator_ok(c.get("locator"), it.get("locator"))]
        if not hits:
            out.append(f"{c['source']} at {c.get('locator')!r} is not evidence of {what}")
            continue
        if c.get("quote"):
            quoted = [it for it in hits if it.get("quote")]
            if not quoted:
                out.append(f"unverifiable: the quote at {c.get('locator')!r} is withheld; the citation's source and locator hold")
            elif not any(_squash(c["quote"]) in _squash(it["quote"]) for it in quoted):
                out.append(f"the quoted words are not in the evidence of {what} at {c.get('locator')!r}")
    return out


REQUIRED = {"value": ("record", "value", "cite"), "relation": ("from", "edge", "to", "cite"), "count": ("value",),
            "absence": ("wording", "retrieve"), "interpretation": ("record", "status", "attributed_to", "cite"),
            "own": ("text", "note")}         # the answer's own computation (a conversion, a sum): labelled, not checked

# numbers in an answer's text that are not findings: years, pages, tables, figures, examples, runs, patent numbers
_NOT_FINDINGS = re.compile(r"(?:\b(?:p|pp|page|pages|table|tables|fig|figs|figure|figures|example|examples|run|runs|no|"
                           r"ref|eq|section|chapter|vol|part|bijlage)\.?\s*)(\d[\d,.\-–]*)", re.I)
_NUMBER = re.compile(r"(?<![\w./#:-])[-−]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?![\w/#:-]*\])")
_UNIT_AFTER = re.compile(r"\s*(?:%|°|K\b|atm|bar|MPa|kPa|psi|lb|kg|g\b|mg|L\b|l\b|ml|mL|cc|h\b|hr|min|s\b|mol|"
                         r"mmol|µ|μ|kcal|kJ|eV|cm|mm|nm|Å|m2|m²|ppm)")
# what a result was measured at: these stand beside its value without a claim of their own; another outcome of the test
# (its conversion beside its yield) never does
_CONDITIONS = frozenset(("temperature", "pressure", "pressure_gauge", "electrode_potential", "electric_potential", "applied_voltage",
                         "cell_voltage", "space_velocity", "space_time", "flow_rate", "feed_ratio", "ph", "irradiance", "wavelength",
                         "relative_humidity", "back_pressure", "rotational_frequency", "duration", "time_on_stream"))
# a label a source gives an experiment or a catalyst ("expt. 15", "catalyst 863"): never a decimal or a number with a unit
_LABELLED = re.compile(r"\b(?:expts?|experiments?|runs?|catalysts?|samples?)\.?\s*(?:no\.?\s*)?(\d+)\b(?![.,]\d)", re.I)
_PERCENT = re.compile(r"\s*per\s?cent\b", re.I)
_IDS = re.compile(r"(?:ex|scale|[a-z][a-z0-9-]*):[A-Za-z0-9_.\/#()\-–]+[A-Za-z0-9_)]")


# a sentence that says what the graph or its records do not hold: "the graph records only the year", "these links carry
# no outcome", "no record links them", "none of the 83 values qualify", "not recorded in the graph", "299 values have no
# basis": a statement about the graph's contents, not a source's finding ("only 40 % methanol", "no methanol formed")
_HOLDERS = r"(?:graph|records?|links?|values?|fields?|entries|sources?|tests?|claims?|hypothes[ie]s|notes?|samples?|catalysts?)"
_GRAPH_NEGATIVE = re.compile(
    r"\bgraph\s+(?:only\s+)?(?:records?|holds?|has|gives?|lists?|carries|contains|shows?|states?|stores?)\s+(?:only|no|nothing|neither)\b"
    r"|\bgraph\s+(?:does\s+not|doesn't|cannot|can't|has\s+no|holds\s+no)\b"
    r"|\b(?:not|never)\s+(?:recorded|curated|stated|given|held|captured|linked)\s+(?:in|by)\s+(?:the|this)\s+graph\b"
    r"|\bno\s+(?:record|link|test|source|claim|value|field|entry|note|date|basis|outcome|verdict)s?\s+(?:in\s+the\s+graph\s+)?(?:records?|links?|says?|states?|gives?|holds?|carries|points?|exists?|shows?|qualif\w*|reports?|is|are|was|were)\b"
    rf"|\b{_HOLDERS}\s+(?:only\s+)?(?:carry|carries|hold|holds|state|states|record|records|say|says|give|gives|have|has|contain|contains|store|stores)\s+(?:no|only|nothing|neither)\b"
    rf"|\b{_HOLDERS}\s+(?:do|does|did)\s+not\s+(?:say|state|record|give|hold|carry|have|contain|show)\b"
    rf"|\b{_HOLDERS}\s+only\s+(?:carry|hold|state|record|say|give|have|contain|show|list|name)s?\b"
    rf"|\bnone\s+of\s+(?:the|these|its|their)\s+(?:\d+\s+)?(?:\w+\s+){{0,3}}{_HOLDERS}\b",
    re.I)
_SOFTENED = re.compile(r"not found by (?:these|the|this|my|our)|(?:these|this|my|the) (?:routes?|searches|search|plans?|queries)"
                       r" (?:did not|didn't|found no|returned no|turned up no)|in the literature|not an absence|absence in "
                       r"this graph", re.I)


def negative_sentences(answer: str) -> list[str]:
    """The sentences of an answer that say something is not in the graph or its records ("the links carry no outcome",
    "the graph holds only years", "no test used nickel"), outside quotes and code: each needs a claim that backs it
    (an absence with its retrieval, a value whose status says it, an own reading labelled), or the wording "not found by
    these routes". Sentences already in that wording, and the general caution about the literature, are not listed.
    It reads words, not meaning: it lists some sentences that state a source's negative finding (no methanol formed),
    which a value or interpretation claim backs."""
    text = re.sub(r"```.*?```", " ", answer or "", flags=re.S)
    text = re.sub(r"“[^”]*”|\"[^\"\n]*\"", " ", text)                     # quoted words are the source's
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("|"):                                # a table row: its cells, not sentences
            continue
        line = line.lstrip("#>*- ").strip()
        for sent in re.split(r"(?<=[.!?;])\s+(?=[A-Z(\[])", line):
            sent = sent.strip()
            if len(sent) < 12 or _SOFTENED.search(sent):
                continue
            if _GRAPH_NEGATIVE.search(sent):
                out.append(sent if len(sent) <= 220 else sent[:219] + "…")
    return out


def _backs(says: str, sent: str) -> bool:
    a, b = _squash(says), _squash(sent)
    return bool(a) and (a in b or b in a or (len(a) > 30 and a[:60] in b))


def _numbers_of(v: Any) -> set[float]:
    out: set[float] = set()
    if isinstance(v, dict):
        for k in ("value", "lower", "upper"):
            if pgraph_query._is_number(v.get(k)):
                out.add(float(v[k]))
        for k in ("as_reported", "basis", "definition"):       # what it was measured at is told in its basis
            if isinstance(v.get(k), str):
                out |= {float(x) for x in re.findall(r"\d+(?:\.\d+)?", v[k].replace(",", ""))}
    elif pgraph_query._is_number(v):
        out.add(float(v))
    return out


def _numbers_in(text: str, small: bool = False) -> list[tuple[str, float]]:
    """The numbers a text reports, as written and read: not ids, years, pages, tables, patent numbers or list markers,
    nor (unless ``small``) a small count or ordinal without a unit."""
    plain = _IDS.sub(" ", text)
    plain = _NOT_FINDINGS.sub(" ", plain)
    plain = _LABELLED.sub(lambda m: m.group(0) if _UNIT_AFTER.match(plain, m.end()) or _PERCENT.match(plain, m.end()) else " ", plain)
    plain = re.sub(r"\b([A-Z][a-z]?)\([0-3]{3,4}\)", r"\1 ", plain)                       # a crystal face, Cu(211)
    plain = re.sub(r"\b(?:US|GB|DE|FR)\s*\d[\d, ]{4,}\w*", " ", plain)              # patent numbers
    plain = re.sub(r"\b10\.\d{4,9}[-/][^\s\]),;]+", " ", plain)                      # DOIs and source ids from them
    plain = re.sub(r"(?m)^\s*(?:\d+[.)]|[-*])\s", " ", plain)                          # list markers
    plain = re.sub(r"(\d)\s*[-–—]\s*(\d)", r"\1 \2", plain)                            # a range: two numbers
    found = []
    for m in _NUMBER.finditer(plain):
        raw = m.group(0).replace("−", "").lstrip("-")       # a sign or a range's dash: compared by size
        try:
            x = float(raw.replace(",", ""))
        except ValueError:
            continue
        if raw.isdigit() and len(raw) == 4 and 1700 <= x <= 2100:                     # a year
            continue
        if not small and raw.isdigit() and x < 10 and not _UNIT_AFTER.match(plain, m.end()):   # a small count or ordinal
            continue
        found.append((raw, x))
    return found


def _setting_numbers(nodes: dict, out: dict, rid: str) -> set[float]:
    """The numbers a record's result is told with: its own conditions (:data:`_CONDITIONS`: a test's temperature and pressure, never another outcome of it) and the
    composition of the catalyst it is of or used (the fraction each component's link states, and the catalyst's name)."""
    nums: set[float] = set()
    props = (nodes.get(rid) or {}).get("props") or {}
    for k, v in props.items():
        if k in _CONDITIONS:
            for x in v if isinstance(v, list) else [v]:
                if isinstance(x, dict):
                    nums |= _numbers_of(x)
    seen, todo = {rid}, [rid]
    while todo:
        i = todo.pop()
        if (nodes.get(i) or {}).get("label") in ("Catalyst", "CatalystSample"):
            nums |= {x for _, x in _numbers_in(str((nodes[i].get("props") or {}).get("name") or ""), small=True)}
        for e in out.get(i) or []:
            if e["type"] == "HAS_COMPONENT":
                nums |= _numbers_of((e.get("props") or {}).get("fraction"))
            elif e["type"] in ("USES_CATALYST", "EXAMINES", "HAS_FORMULATION") and e["target"] not in seen:
                seen.add(e["target"])
                todo.append(e["target"])
    return nums


def coverage(answer: str, claims: list[dict], doc: dict) -> dict:
    """What an answer's text states that no typed claim backs: the record ids it cites that no claim names, and the
    numbers it reports (not years, pages, tables, figures, examples or patent numbers) that no value, count or own claim
    holds, nor the statement of the claim or hypothesis an interpretation names (read from the graph, never from the
    answer), nor the conditions and catalyst composition recorded for the result a value or relation claim names. An
    interpretation's own sentence is held to its own statement. Each is listed; an answer whose every
    finding is claimed has none. It reads numbers, not their meaning: a number written another way (1.2 for 1,200) is
    listed, for the writer to claim or say is their own."""
    named: set[str] = set()
    nums: set[float] = set()
    stated: list[tuple[str, set[float]]] = []         # each interpretation's sentence, and the numbers of its statement
    nodes = {n["id"]: n for n in doc.get("nodes") or []}
    out: dict[str, list[dict]] = {}
    for e in doc.get("links") or []:
        out.setdefault(e["source"], []).append(e)
    for c in claims or []:
        if not isinstance(c, dict):
            continue
        if c.get("kind") in ("value", "relation"):
            nums |= _setting_numbers(nodes, out, str(c.get("record") or c.get("from")).split("#")[0])
        if c.get("kind") == "interpretation":
            said = ((nodes.get(str(c.get("record"))) or {}).get("props") or {}).get("statement")
            stated.append((c["says"] if isinstance(c.get("says"), str) else "",
                           {x for _, x in _numbers_in(said, small=True)} if isinstance(said, str) else set()))
        for k in ("record", "from", "to", "attributed_to"):
            if isinstance(c.get(k), str):
                named.add(c[k].split("#")[0])
        for ct in c.get("cite") or []:
            if isinstance(ct, dict) and isinstance(ct.get("source"), str):
                named.add(ct["source"])
        if c.get("kind") == "value":
            nums |= _numbers_of(c.get("value"))
        elif c.get("kind") == "count" and pgraph_query._is_number(c.get("value")):
            nums.add(float(c["value"]))
        elif c.get("kind") == "own" and isinstance(c.get("text"), str):
            nums |= {float(x) for x in re.findall(r"\d+(?:\.\d+)?", c["text"].replace(",", ""))}
            nums |= {float(c["value"])} if pgraph_query._is_number(c.get("value")) else set()
    text = answer or ""
    cited = sorted({m.group(0).rstrip(".,;") for m in _IDS.finditer(text)} & set(nodes))
    found = _numbers_in(text)

    def backed(x: float, by: set[float]) -> bool:
        return any(abs(abs(x) - abs(y)) <= 1e-9 * max(1, abs(y))
                   or (x >= 10 and x == int(x) and y != int(y) and x == round(abs(y))) for y in by)    # 15.2 told as 15
    # a sentence about a conclusion is held to that conclusion: another one's number does not back it
    uncovered = {raw for raw, x in found if not backed(x, nums | set().union(*(own for _, own in stated)))}
    uncovered |= {raw for says, own in stated for raw, x in _numbers_in(says) if not backed(x, nums | own)}
    unnamed = sorted(i for i in cited if i not in named)
    says = [c["says"] for c in claims or [] if isinstance(c, dict) and isinstance(c.get("says"), str)]
    negs = negative_sentences(text)
    unbacked = [n for n in negs if not any(_backs(x, n) for x in says)]
    return {"numbers": len(found), "numbers_not_claimed": sorted(uncovered), "records_cited": len(cited),
            "records_not_claimed": unnamed, "negative_statements": len(negs),
            "negative_statements_not_claimed": unbacked,
            "complete": not uncovered and not unnamed and not unbacked,
            "note": "every reported number and cited record of the answer should stand in a typed claim (a value as "
                    "reported, a count, an own computation labelled as such), and every sentence saying something is not "
                    "in the graph in a claim whose says quotes it (an absence with its retrieval, a value whose status "
                    "says it), or be worded 'not found by these routes'; listed ones are unchecked"}


def _value_at(rec: dict, path: str | None, ptr: str | None) -> tuple[Any, list[dict], str | None]:
    """The value a claim names and the evidence items it may cite: a result entry (record#pointer, or a path that
    selects one entry) cites only the items its evidence_ids name; a value with evidence_ids likewise; else the record's
    items. The third item is why the value cannot be read, or None."""
    items = list((rec.get("props") or {}).get("evidence") or [])
    if ptr:
        e = _entry(rec, ptr)
        if e is None:
            return None, items, f"{rec['id']} has no result entry {ptr}"
        v = e[2]
    else:
        v, sel = pgraph_query.lookup(rec, path or "")
        if sel is not None:
            if len(sel) != 1:
                return None, items, (f"{path} selects {len(sel)} entries: name one (record#entry, or a path to one entry)"
                                     if sel else f"{path} selects no entry")
            v = sel[0][1]
    ids = set(v.get("evidence_ids") or []) if isinstance(v, dict) else set()
    if ids:
        items = [ev for ev in items if ev.get("id") in ids]
    return v, items, None


def check_answer(doc: dict, spec: dict, claims: Any, search: Callable[..., dict] | None = None, graph=None,
                 evidence_index=None, answer: str | None = None) -> dict:
    """Check an answer's typed claims against the document: each a value (a record's or a result entry's value as
    reported), a relation (a link between two records), a count (recomputed from its plan or retrieval), an absence (its
    wording against a retrieval's completeness) or an interpretation (an authors' claim or hypothesis with its recorded
    status), each with citations. A verdict per claim (pass, fail, unverifiable) with its reasons. These are structural
    checks: they never show that a sentence's wording says what its evidence says."""
    if not isinstance(claims, list) or not claims:
        raise ScaleError("claims is a non-empty list of {kind, ...}: kinds " + ", ".join(CLAIM_KINDS))
    g = graph if graph is not None else pgraph_query.Graph(doc, spec)
    out = []
    for i, c in enumerate(claims):
        kind = c.get("kind") if isinstance(c, dict) else None
        reasons: list[str] = []
        resolved: Any = None
        if kind not in CLAIM_KINDS:
            out.append({"index": i, "kind": kind, "verdict": "fail", "reasons": [f"kind is one of {', '.join(CLAIM_KINDS)}"]})
            continue
        missing = [k for k in REQUIRED[kind] if c.get(k) in (None, "", [])]
        if kind == "value" and not c.get("path") and "#" not in str(c.get("record")):
            missing.append("path (or record#entry)")
        if kind == "count" and not ("plan" in c or "retrieve" in c):
            missing.append("plan or retrieve")
        if missing:
            out.append({"index": i, "kind": kind, "verdict": "fail", "reasons": [f"a {kind} claim states {', '.join(missing)}"]})
            continue
        if kind == "own":                           # the writer's own computation: shown as such, never checked
            out.append({"index": i, "kind": kind, "verdict": "own", "note": "the answer's own computation, labelled"})
            continue
        if kind == "value":
            rid, ptr = (c.get("record") or "").partition("#")[::2]
            rec = g.nodes.get(rid)
            if rec is None:
                reasons.append(f"the graph has no record {rid}")
            else:
                v, items, why = _value_at(rec, c.get("path"), ptr)
                if rec["label"] == "Source" and not items:   # a source's own bibliographic field: the record is its evidence
                    items = [{"source": rid, "locator": SOURCE_RECORD}]
                stated = c.get("value")
                if why:
                    reasons.append(why)
                elif not isinstance(stated, dict) or not any(k in stated for k in VALUE_FIELDS):
                    reasons.append("value states what was reported: {value | lower, upper, unit, bound, status}")
                elif v is None:
                    reasons.append(f"{rid} reports no {c.get('path')}")
                else:
                    unknown = sorted(set(stated) - set(VALUE_FIELDS) - set(IDENTITY_FIELDS))
                    if unknown:
                        reasons.append(f"fields a value claim cannot state: {', '.join(unknown)}")
                    for k in VALUE_FIELDS + IDENTITY_FIELDS:
                        if k in stated:
                            a_, b_ = stated[k], (v.get(k) if isinstance(v, dict) else (v if k == "value" else None))
                            if k == "as_reported":
                                same = _squash(a_) == _squash(b_)
                            elif pgraph_query._is_number(a_) and pgraph_query._is_number(b_):
                                same = float(a_) == float(b_)
                            else:
                                same = a_ == b_
                            if not same:
                                reasons.append(f"{k}: the claim says {a_!r}, the record {b_!r}")
                resolved = _auto_cites(c.get("cite"), items)
                reasons += _check_cites(resolved, items, c.get("record"))
        elif kind == "relation":
            types = g.edge_types(c.get("edge") or "")
            links = [lk for lk in g.out.get(c.get("from"), []) if lk["type"] in types and lk["target"] == c.get("to")]
            if not links:
                reasons.append(f"no {c.get('edge')} link from {c.get('from')} to {c.get('to')}")
            else:
                items = [ev for lk in links for ev in lk["props"].get("evidence") or []] \
                    or [ev for n in (c.get("from"), c.get("to")) for ev in (g.nodes[n]["props"].get("evidence") or [])]
                resolved = _auto_cites(c.get("cite"), items)
                reasons += _check_cites(resolved, items, f"{c.get('from')} {c.get('edge')} {c.get('to')}")
        elif kind == "count":
            got = None
            if "plan" in c:
                plan = c["plan"]
                res = pgraph_query.run(doc, spec, plan, evidence_index if isinstance(plan, dict) and plan.get("text") else None, g)
                var = c.get("var")
                if res["status"] not in ("answered", "no_matching_record"):
                    reasons.append(f"the plan's answer is {res['status']}: a count is not read from it"
                                   + (f" ({'; '.join(res.get('schema_gaps') or [])})" if res.get("schema_gaps") else ""))
                elif res.get("result_kind") == "groups":
                    if var is None:
                        got = res["returned"]["matched"]
                    elif var in (plan.get("group_by") or []):
                        got = len({json.dumps(gr["key"].get(var), default=str) for gr in res["groups"]})
                    else:
                        reasons.append(f"var {var!r} is not a group key: a count of groups names one of "
                                       f"{plan.get('group_by')} or none (an aggregate's number is a value of its group)")
                else:
                    declared = {plan["match"].get("as", "self")} | {st.get("as") for st in plan.get("steps") or []
                                                                    if isinstance(st, dict) and st.get("as")}
                    var = var or plan["match"].get("as", "self")
                    if var not in declared:
                        reasons.append(f"var {var!r} is not a variable the plan binds ({', '.join(sorted(map(str, declared)))})")
                    else:
                        got = len({json.dumps(r["bound"].get(var), sort_keys=True, default=str) for r in res["rows"]
                                   if r["bound"].get(var) is not None})
                if got is not None and res.get("returned", {}).get("matched", 0) > res.get("returned", {}).get("returned", 0):
                    reasons.append("the plan's limit cut its answer: the count is of a part")
            else:
                req = c["retrieve"]
                got = retrieve(doc, spec, req.get("routes"), req.get("combine"), req.get("intent"), search,
                               evidence_index, graph=g)["count"]
            if got is not None and got != c.get("value"):
                reasons.append(f"the claim counts {c.get('value')}, the graph {got}")
        elif kind == "absence":
            req = c.get("retrieve")
            if c.get("wording") not in ("none", "not_found"):
                reasons.append("an absence states its wording: none (the graph holds none) or not_found (these routes "
                               "found none)")
            elif not isinstance(req, dict):
                reasons.append("an absence names the retrieval it rests on (retrieve: {routes, ...})")
            else:
                intent = {k: v for k, v in (req.get("intent") or {}).items() if k != "completeness"}
                intent["answer_kind"] = "absence"       # an absence needs its checks, whatever intent the caller gave
                r = retrieve(doc, spec, req.get("routes"), req.get("combine"), intent, search, evidence_index, graph=g)
                if r["count"]:
                    reasons.append(f"the retrieval finds {r['count']} records: not an absence")
                elif c.get("wording") == "none" and not r["completeness"]["exhaustive_for_these_routes"]:
                    reasons.append("the claim says none, but the routes are not exhaustive: write 'not found by these "
                                   "routes' (" + "; ".join(r["completeness"]["why_not"][:3]) + ")")
        else:                                       # interpretation: an authors' claim or hypothesis, attributed
            rec = g.nodes.get(c.get("record"))
            if rec is None or rec["label"] not in ("Claim", "Hypothesis"):
                reasons.append(f"{c.get('record')} is not a Claim or Hypothesis of this graph")
            else:
                p = rec["props"]
                status = p.get("claim_status") if rec["label"] == "Claim" else p.get("hypothesis_status")
                if c["status"] != status:
                    reasons.append(f"status: the claim says {c['status']!r}, the record {status!r}")
                if not any(ev.get("source") == c["attributed_to"] for ev in p.get("evidence") or []):
                    reasons.append(f"{c['record']} is not reported in {c['attributed_to']}")
                own_ev = list(p.get("evidence") or [])
                resolved = _auto_cites(c.get("cite"), sorted(own_ev, key=lambda ev: ev.get("source") != c["attributed_to"]))
                reasons += _check_cites(resolved, list(p.get("evidence") or []), c.get("record"))
        verdict = "pass" if not reasons else ("unverifiable" if all(r.startswith("unverifiable") for r in reasons) else "fail")
        out.append({"index": i, "kind": kind, "verdict": verdict, **({"reasons": reasons} if reasons else {}),
                    **({"cite": resolved} if c.get("cite") == "auto" and isinstance(resolved, list) else {})})
    summary = {v: sum(1 for x in out if x["verdict"] == v) for v in ("pass", "fail", "unverifiable", "own")}
    resolved_claims = [({**c, "cite": r["cite"]} if isinstance(c, dict) and "cite" in r else c) for c, r in zip(claims, out)]
    cov = coverage(answer, resolved_claims, doc) if isinstance(answer, str) else None
    return {"claims": out, "summary": summary, **({"coverage": cov} if cov else {}),
            "note": "structural checks: the records, values, links, counts, completeness and citations a claim names; "
                    "whether its sentence says what the evidence says is a reader's judgment"}


# ------------------------------------------------------------------------------------------ an answer rendered from its claims
def _short_id(x: Any, prefix: str | None) -> str:
    s = str(x)
    return "~" + s[len(prefix):] if prefix and s.startswith(prefix) else s


def shown_value(v: Any) -> str:
    """A value object as reported: its reported text, else its value and unit, its range or bound, or its status."""
    if not isinstance(v, dict):
        return "" if v is None else str(v)
    if v.get("as_reported"):
        return str(v["as_reported"])
    if "value" in v:
        return f"{v['value']} {v.get('unit', '')}".strip()
    if "lower" in v or "upper" in v:               # a range, or a one-sided bound
        lo, hi = v.get("lower"), v.get("upper")
        return (f"{lo}–{hi}" if lo is not None and hi is not None else
                f"≥ {lo}" if lo is not None else f"≤ {hi}") + (f" {v['unit']}" if v.get("unit") else "")
    return str(v.get("status") or "").replace("_", " ")    # a status only (not reported, not applicable...)


def _cites(c: dict, prefix: str | None, rid: str | None = None) -> str:
    out = []
    for ct in c.get("cite") or []:
        if isinstance(ct, dict):
            out.append(f"[{_short_id(rid or ct.get('source'), prefix)}, {ct.get('locator')}]")
    return " ".join(dict.fromkeys(out))


def render_answer(doc: dict, claims: list[dict], lead: str, limits: str | None = None, short_ids: bool = False,
                  spec: dict | None = None, search: Callable[..., dict] | None = None, graph=None,
                  evidence_index=None, style: str = "table", result: dict | None = None,
                  lead_claims: list | None = None, counts: set | None = None) -> dict:
    """An answer written from its typed claims, so each fact is written once: the lead (the writer's own sentences),
    then the values as one table (record, what, the value as reported, its citation), the relations and counts, the
    authors' readings, what is missing (each absence in the wording its claim states) and the writer's own
    computations, then a Limits line. A claim's ``says`` is its sentence where it gives one. Ids are written in full
    (``short_ids`` shortens them against the graph's common prefix as ~, said once: in Markdown a pair of single tildes
    reads as a strikethrough, so only for text no Markdown renderer reads). A claim's ``cite: auto`` is filled from its record's evidence. With the
    schema (``spec``) the claims are checked as check_answer checks them, and the lead and Limits (the writer's own
    words) for numbers, records and absences no claim backs: returns {markdown, id_prefix, check}, where check holds
    the summary, each failing claim's reasons and that coverage, so one call writes and checks the answer.

    ``style="cited"`` writes the same claims in the cited form instead (:func:`cited_answer`): a prose lead, one bullet
    per point, a Limits line whose counts come from ``result`` and numbered sources; it returns {markdown, cited,
    check}, ``cited`` being the structure a page renders. ``counts`` are the numbers of the result itself (its rows and
    sources), which the Limits may state without a claim. The default, ``"table"``, is the form above."""
    if style not in ("table", "cited"):
        raise ScaleError(f"style is table or cited, not {style!r}")
    if not isinstance(claims, list) or not isinstance(lead, str) or not lead.strip():
        raise ScaleError("render an answer from a lead (its first one to three sentences) and a list of claims")
    check = None
    if spec is not None:
        rep = check_answer(doc, spec, claims, search, graph, evidence_index)
        claims = [({**c, "cite": r["cite"]} if isinstance(c, dict) and "cite" in r else c)
                  for c, r in zip(claims, rep["claims"])]
        own_words = [lead, limits or ""] + [c["says"] for c in claims if isinstance(c, dict) and isinstance(c.get("says"), str)
                                            and c.get("kind") != "own"]
        cov = coverage("\n\n".join(x for x in own_words if x), claims, doc)
        if counts and limits:                      # the result's own counts, in the Limits only
            rest = coverage("\n\n".join(x for x in [lead, *own_words[2:]] if x), claims, doc)["numbers_not_claimed"]
            cov["numbers_not_claimed"] = [x for x in cov["numbers_not_claimed"]
                                          if x in rest or float(x.replace(",", "")) not in counts]
            cov["complete"] = not any(cov[k] for k in ("numbers_not_claimed", "records_not_claimed",
                                                       "negative_statements_not_claimed"))
        check = {"summary": rep["summary"],
                 "failures": [{k: r[k] for k in ("index", "kind", "verdict", "reasons") if k in r}
                              for r in rep["claims"] if r["verdict"] in ("fail", "unverifiable")],
                 "own_words": {k: cov[k] for k in ("numbers_not_claimed", "records_not_claimed",
                                                   "negative_statements_not_claimed")},
                 "passes": not rep["summary"]["fail"] and cov["complete"],
                 "unverifiable": rep["summary"]["unverifiable"]}
    if style == "cited":
        cited = cited_answer(doc, claims, lead, limits, result=result, lead_claims=lead_claims)
        return {"markdown": cited_markdown(cited), "cited": cited, **({"check": check} if check else {})}
    nodes = {n["id"]: n for n in doc.get("nodes") or []}
    prefix = None
    if short_ids:
        from .modelview import choose_prefix
        prefix = choose_prefix({"ids": sorted(nodes)}, (doc.get("graph") or {}).get("graph_id"))
    name = lambda i: ((nodes.get(str(i).split("#")[0]) or {}).get("props") or {}).get("name") or ""   # noqa: E731
    lines = [lead.strip(), ""]
    values = [c for c in claims if isinstance(c, dict) and c.get("kind") == "value"]
    if values:
        lines += ["| Record | What | Value as reported | Evidence |", "|---|---|---|---|"]
        for c in values:
            v = c.get("value") or {}
            shown = shown_value(v)
            rid, _, ptr = str(c.get("record")).partition("#")
            what = c.get("path") or ptr or ""
            if v.get("kind") or v.get("target"):
                what += f" ({', '.join(str(x) for x in (v.get('kind'), _short_id(v.get('target'), prefix)) if x)})"
            lines.append(f"| {name(rid) or _short_id(rid, prefix)} | {what} | {shown} | {_cites(c, prefix, c.get('record'))} |")
        lines.append("")
        said = [c for c in values if isinstance(c.get("says"), str) and c["says"].strip()]
        if said:                                   # a value's own sentence (what it is, which record it belongs to)
            lines += [f"- {c['says'].strip()} {_cites(c, prefix, c.get('record'))}".rstrip() for c in said] + [""]
    for kind, title in (("relation", None), ("count", None)):
        for c in [c for c in claims if isinstance(c, dict) and c.get("kind") == kind]:
            if kind == "relation":
                text = c.get("says") or f"{name(c.get('from')) or _short_id(c.get('from'), prefix)} {c.get('edge')} " \
                                         f"{name(c.get('to')) or _short_id(c.get('to'), prefix)}"
                lines.append(f"- {text} {_cites(c, prefix, c.get('from'))}".rstrip())
            else:
                lines.append(f"- {c.get('says') or 'Count'}: {c.get('value')}" if not c.get("says") else f"- {c['says']}")
    interp = [c for c in claims if isinstance(c, dict) and c.get("kind") == "interpretation"]
    if interp:
        lines += ["", "**The authors' reading**", ""]
        for c in interp:
            stmt = c.get("says") or ((nodes.get(c.get("record")) or {}).get("props") or {}).get("statement") or name(c.get("record"))
            lines.append(f"- {stmt} ({c.get('status')}; {_short_id(c.get('attributed_to'), prefix)}) "
                         f"{_cites(c, prefix, c.get('record'))}".rstrip())
    absent = [c for c in claims if isinstance(c, dict) and c.get("kind") == "absence"]
    if absent:
        lines += ["", "**What is missing**", ""]
        for c in absent:
            text = c.get("says") or "No record matched."
            if c.get("wording") != "none" and "not found by" not in text.lower():
                text = f"Not found by these routes: {text}"
            lines.append(f"- {text}")
    own = [c for c in claims if isinstance(c, dict) and c.get("kind") == "own"]
    if own:
        lines += ["", "**My own computations**", ""] + [f"- {c.get('text')} ({c.get('note')})" for c in own]
    if limits:
        lines += ["", f"**Limits.** {limits.strip()}"]
    if prefix:
        lines += ["", f"(~ stands for {prefix})"]
    return {"markdown": "\n".join(lines) + "\n", "id_prefix": prefix, **({"check": check} if check else {})}


# ------------------------------------------------------------------------------------------ the cited form
TITLE_CHARS = 60        # a source's title in the numbered list, cut here (at a word) with an ellipsis
ABSENCE_REMINDER = "an absence is an absence in this graph, not in the literature"


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def limits_counts(result: dict | None) -> dict | None:
    """The counts the Limits line states, read from a query result (or its summary): its status, the rows (or groups)
    it returned, the candidates it excluded and the fields missing a context a comparison needs."""
    if not isinstance(result, dict):
        return None
    cov = result.get("coverage") or {}

    def total(key: str) -> int:
        x = result.get(key)
        if isinstance(x, int) and not isinstance(x, bool):
            return x
        c = cov.get(key) if isinstance(cov.get(key), dict) else {}
        return int(c.get("total", len(x) if isinstance(x, list) else 0))
    rows = result.get("row_count")
    if not isinstance(rows, int):
        rows = len(result.get("rows") or result.get("groups") or [])
    return {"status": result.get("status"), "rows": rows, "excluded": total("excluded"),
            "missing": total("missing_context")}


def limits_line(counts: dict | None) -> str:
    """``answered; 20 rows returned; no candidates excluded; 60 fields missing`` (empty without counts)."""
    if not counts:
        return ""
    ex, miss = counts.get("excluded") or 0, counts.get("missing") or 0
    return "; ".join([str(counts.get("status") or "unknown"), f"{_plural(counts.get('rows') or 0, 'row')} returned",
                      f"{_plural(ex, 'candidate')} excluded" if ex else "no candidates excluded",
                      f"{_plural(miss, 'field')} missing" if miss else "no fields missing"])


def short_title(t: str, n: int = TITLE_CHARS) -> str:
    t = re.sub(r"\s+", " ", str(t or "")).strip()
    if len(t) <= n:
        return t
    cut = t[:n - 1]
    return (cut.rsplit(" ", 1)[0] if " " in cut[n // 2:] else cut).rstrip(" ,;:.-") + " …"


def source_link(props: dict) -> str | None:
    """Where a source is online: its url, else its DOI as a doi.org link; None when it records neither (or a link that
    is not http or https)."""
    url = props.get("url")
    if isinstance(url, str) and re.match(r"https?://", url.strip(), re.I):
        return url.strip()
    doi = props.get("doi")
    if isinstance(doi, str) and doi.strip():
        d = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:)", "", doi.strip(), flags=re.I)
        return f"https://doi.org/{d}"
    return None


def _claim_record(c: dict) -> str | None:
    rid = c.get("record") if c.get("kind") in ("value", "interpretation") else c.get("from") if c.get("kind") == "relation" else None
    return str(rid).split("#")[0] if rid else None


def _claim_text(c: dict, name: Callable[[Any], str]) -> str:
    """A claim's sentence: its ``says``, else one written from what it states."""
    if isinstance(c.get("says"), str) and c["says"].strip():
        return c["says"].strip()
    kind = c.get("kind")
    if kind == "value":
        rid, _, ptr = str(c.get("record")).partition("#")
        what = (c.get("path") or ptr or "value").replace("_", " ")
        return f"{name(rid) or rid}: {what} {shown_value(c.get('value')).rstrip('. ')}."
    if kind == "relation":
        return f"{name(c.get('from')) or c.get('from')} {c.get('edge')} {name(c.get('to')) or c.get('to')}."
    if kind == "interpretation":
        return f"The source's authors state a {str(c.get('status') or 'claim').replace('_', ' ')} reading ({name(c.get('record')) or c.get('record')})."
    if kind == "count":
        return f"Count: {c.get('value')}."
    if kind == "absence":
        return "Not found by these routes."
    return str(c.get("text") or "")


def cited_answer(doc: dict, claims: list[dict], lead: str, limits: str | None = None, *, result: dict | None = None,
                 lead_claims: list | None = None) -> dict:
    """The cited form of an answer, as a structure (a page renders it; :func:`cited_markdown` writes it as Markdown):

    - ``lead``: the writer's prose with the citations of the claims it rests on (``lead_claims``, claim indexes; the
      first claim when none are named);
    - ``points``: one bullet per point, in order, each the sentences of its claims (``says``; claims sharing a ``point``
      make one bullet) with their citations; own computations apart (``own``), labelled as the writer's;
    - ``limits``: the counts read from ``result`` by code, the writer's own limits and the reminder that an absence is
      an absence in this graph, not in the literature;
    - ``sources``: one entry per citation number. Numbers are given by code, in order of first use, one per distinct
      (source, locator) the claims cite: the same source at two locators has two numbers. Each entry has the source's
      title (cut at :data:`TITLE_CHARS`), year, locator, its link (url, else DOI) and the record that cites it.

    An answer whose claims are all absences is the ``absence`` form: the lead says what was not found and by which
    routes; it has no bullets and no sources. Claims are rendered as given (their ``cite: auto`` already resolved:
    :func:`render_answer` does that and checks them)."""
    nodes = {n["id"]: n for n in doc.get("nodes") or []}
    props = lambda i: (nodes.get(str(i).split("#")[0]) or {}).get("props") or {}   # noqa: E731
    name = lambda i: props(i).get("name") or ""                                     # noqa: E731
    claims = [c for c in claims if isinstance(c, dict)]
    numbers: dict[tuple, int] = {}
    sources: list[dict] = []

    def number(c: dict) -> list[int]:
        out = []
        for ct in c.get("cite") if isinstance(c.get("cite"), list) else []:
            if not isinstance(ct, dict) or not ct.get("source"):
                continue
            key = (str(ct["source"]), str(ct.get("locator") or ""))
            if key not in numbers:
                p = props(key[0])
                numbers[key] = len(sources) + 1
                year = p.get("year") or (str(p.get("published_on") or p.get("date") or "")[:4] or None)
                sources.append({"n": numbers[key], "source": key[0], "record": _claim_record(c) or key[0],
                                "title": short_title(p.get("title") or p.get("name") or key[0]), "year": year,
                                "locator": key[1] or None, "url": source_link(p)})
            if numbers[key] not in out:
                out.append(numbers[key])
        return out

    absence = bool(claims) and all(c.get("kind") == "absence" for c in claims)
    picked = [i for i in (lead_claims if isinstance(lead_claims, list) else [0])
              if isinstance(i, int) and not isinstance(i, bool) and 0 <= i < len(claims)]
    lead_cites: list[int] = []
    if not absence:
        for i in picked:
            lead_cites += [n for n in number(claims[i]) if n not in lead_cites]
    points: list[dict] = []
    own: list[dict] = []
    by_point: dict[Any, dict] = {}
    for i, c in enumerate(claims):
        if c.get("kind") == "own":
            own.append({"text": str(c.get("text") or ""), "note": str(c.get("note") or "")})
            continue
        if absence:
            continue
        key = c.get("point", f"#{i}")
        cites = number(c)
        if isinstance(key, (str, int)) and key in by_point:
            pt = by_point[key]
            if isinstance(c.get("says"), str) and c["says"].strip():
                pt["text"] = f"{pt['text']} {c['says'].strip()}"
            pt["cites"] += [n for n in cites if n not in pt["cites"]]
            pt["claims"].append(i)
            continue
        pt = {"text": _claim_text(c, name), "cites": cites, "kind": c.get("kind"), "claims": [i]}
        points.append(pt)
        if isinstance(key, (str, int)):
            by_point[key] = pt
    counts = limits_counts(result)
    text = (limits or "").strip()
    full = limits_line(counts)
    if text:
        full = f"{full}. {text}" if full else text
    if "not in the literature" not in text.lower():
        full = (full.rstrip(" .;") + "; " + ABSENCE_REMINDER + ".") if full else ABSENCE_REMINDER[0].upper() + ABSENCE_REMINDER[1:] + "."
    elif not full.endswith((".", "!", "?")):
        full += "."
    return {"form": "absence" if absence else "answer",
            "lead": {"text": lead.strip(), "cites": lead_cites}, "points": points, "own": own,
            "limits": {"counts": counts, "line": limits_line(counts), "text": text, "full": full},
            "sources": sources if not absence else []}


def _nums(ns: list[int]) -> str:
    return f" [{', '.join(str(n) for n in ns)}]" if ns else ""


def _cell(x: Any) -> str:
    return re.sub(r"\s+", " ", str("" if x is None else x)).replace("|", "\\|").strip()


def how_markdown(how: dict) -> list[str]:
    """What "How it was answered" holds, as Markdown lines: the depth and model calls, each plan tried, the plan that
    ran, the evidence search and the second route."""
    lines = []
    head = [f"Depth: {how['depth']}" if how.get("depth") else "",
            (f"{_plural(how['model_calls'], 'model call')}" + (f" (at most {how['max_model_calls']})"
                                                               if how.get("max_model_calls") else ""))
            if how.get("model_calls") is not None else ""]
    if any(head):
        lines += ["; ".join(x for x in head if x) + ".", ""]
    for a in how.get("attempts") or []:
        what = (f"did not run ({a['error']})" if a.get("error") else f"{a.get('status')}, {_plural(a.get('rows') or 0, 'row')}"
                + ("; the same plan again, its result kept" if a.get("kept") else ""))
        lines.append(f"- Plan {a.get('n')}: {what}")
    if how.get("attempts"):
        lines.append("")
    ran = how.get("ran")
    lines += ["The query plan, run by SCALE's executor"
              + ((f" (status {ran['status']}; {_plural(ran.get('row_count') or 0, 'row')})" if ran else " (it did not run)")) + ":",
              "", "```json", json.dumps(how.get("plan"), ensure_ascii=False, indent=1), "```", ""]
    if how.get("read"):
        lines += [f"The answer was written from {how['read']}.", ""]
    srch = how.get("search") or {}
    if srch:
        lines += [f"The evidence search for the question (search: {srch.get('route')}) returned "
                  f"{_plural(srch.get('hits') or 0, 'passage')}, given to the plan writer as context.", ""]
    if how.get("second"):
        lines += [str(how["second"]), ""]
    return lines


def cited_markdown(cited: dict) -> str:
    """The cited form (:func:`cited_answer`) as Markdown: the lead, the bullets, the writer's own computations, the
    Limits line, the numbered sources, then "Data · N rows" and "How it was answered" folded (``<details>``), when the
    structure holds ``rows`` and ``how``. An absence has no sources, and its "How it was answered" is open."""
    lines = [cited["lead"]["text"] + _nums(cited["lead"]["cites"]), ""]
    if cited["points"]:
        lines += [f"- {p['text']}{_nums(p['cites'])}" for p in cited["points"]] + [""]
    for o in cited.get("own") or []:
        lines += [f"My own computation, not the sources': {o['text']}" + (f" ({o['note']})" if o.get("note") else ""), ""]
    lines += [f"**Limits:** {cited['limits']['full']}", ""]
    for s in cited["sources"]:
        where = ", ".join(x for x in (s["title"] + (f" ({s['year']})" if s.get("year") else ""), s.get("locator")) if x)
        lines.append(f"{s['n']}. {where}" + (f" [↗]({s['url']})" if s.get("url") else ""))
    if cited["sources"]:
        lines.append("")
    rows = cited.get("rows")
    if rows and rows.get("rows"):
        total = rows.get("row_count", len(rows["rows"]))
        lines += [f"<details><summary>Data · {_plural(total, 'row')}</summary>", "",
                  "| " + " | ".join(_cell(c) for c in rows["columns"]) + " |",
                  "|" + "---|" * len(rows["columns"])]
        lines += ["| " + " | ".join(_cell(x) for x in r) + " |" for r in rows["rows"]]
        if total > len(rows["rows"]):
            lines += ["", f"The first {len(rows['rows'])} of {total}."]
        lines += ["", "</details>", ""]
    how = cited.get("how")
    if how:
        lines += [f"<details{' open' if cited.get('form') == 'absence' else ''}><summary>How it was answered</summary>", ""]
        lines += how_markdown(how) + ["</details>", ""]
    return "\n".join(lines).rstrip("\n") + "\n"
